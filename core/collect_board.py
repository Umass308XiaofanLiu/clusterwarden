import concurrent.futures
import datetime as dt
import fcntl
import hashlib
import select
import signal
import time
import json
import os
from pathlib import Path
import re
import stat
import statistics
import sqlite3
import subprocess
import sys
import textwrap
import unicodedata
from zoneinfo import ZoneInfo

import settings
from settings import (ARM_GPU_PARTITION, ARM_GPU_TITLE, CLAUDE_LANES, CLUSTER, CLUSTER_TITLE, CLUSTER_USER, CONTROL,
                      CPU_PARTITIONS, DISKS, DISPLAY_WINDOW, LANE_PORTS, SERVER, SERVER_GPU, SERVER_SLURM,
                      SERVER_SSH, SERVER_TITLE, SIM_WORDS, T, TMUX_SESSION, TRACK_LOG, TRACK_ROOT, WSLHOST,
                      X86_GPU_PARTITIONS)

ROOT = Path(settings.BOARD_DIR)
ET = ZoneInfo("America/New_York")
X86_GPU_PARTS = X86_GPU_PARTITIONS
GPU_PARTS = (*X86_GPU_PARTS, ARM_GPU_PARTITION)
PARTS = (*CPU_PARTITIONS, *GPU_PARTS)
GPU_NAMES = GPU_PARTS + ("gpu-combined",)
HOSTS = (SERVER, WSLHOST, CONTROL)
HOST_TITLES = {SERVER: SERVER_TITLE, WSLHOST: WSLHOST, CONTROL: CONTROL}
USAGE_TIMEOUT = 2
CODEX_TAIL_LIMIT = 2 * 1024 * 1024
WEEK = 7 * 24 * 3600
USAGE_HISTORY_LIMIT = 64 * 1024
USAGE_ACCOUNTS = ("Claude", "Codex")
# A Claude weekly reading counts as current only while the window it came from called the API within this many
# seconds. A busy day adds about 3 points an hour, so an hour-old reading is at most a few points low; when no window
# called within the hour the board says the value is old instead of showing it as current.
CLAUDE_FRESH_S = 3600
FAIL_STATES = {"TIMEOUT", "FAILED", "OUT_OF_MEMORY", "PREEMPTED", "NODE_FAIL", "CANCELLED"}
UTF_ESC = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-T"]

# Step marks, shared by LOCAL, SLURM and SIMKIND: "@T <step> <ms since the script started>" before each step, so a
# read that runs past its limit names the step it was in (command() reads the last mark of the partial output) and a
# slow read logs how long each step took. The parsers ignore these lines.
STEP = r"""
rb_us() { local t=${EPOCHREALTIME:-}; t=${t/./}; t=${t/,/}
    if [ -n "$t" ]; then RB_US=$((10#$t)); else RB_US=$((SECONDS * 1000000)); fi; }
rb_us; rb_t0=$RB_US
step() { rb_us; printf '@T %s %s\n' "$1" "$(( (RB_US - rb_t0) / 1000 ))"; }
"""

# Progress files in the package folder of a running job: many row scripts write <package>/.../progress.json and not
# the shared folders. rbpack PREFIX reads lines "KEY UID NEED STDOUT" of the running jobs and prints one line "KEY
# json" per record. A file named by an answer (JOB_OVERRIDES.tsv, passed in RB_ANS as "KEY PATH" lines) is printed as
# "PA KEY json" and wins. For a job with NEED=1 (nothing in the shared folders) the folder above "/logs/" of its
# StdOut is searched: files changed in the last 40 minutes, at most 6 levels deep, each package once, stopped after
# RB_PK_BUDGET seconds (default 4) or RB_PK_ENTRIES entries.
PACK = r"""
read -r -d '' RB_PACK_PY <<'PKPY' || true
import json, os, re, sys, time
prefix = sys.argv[1]
t0 = time.monotonic()
end = t0 + float(os.environ.get("RB_PK_BUDGET", "4"))
cap = int(os.environ.get("RB_PK_ENTRIES", "40000"))
KEEP = ("slurm_job", "unit", "done", "total", "state", "updated_at", "started_at", "stage", "stage_no", "stage_count", "stage_started_at")
SKIP = re.compile(r"graph|ckpt|shadow_ckpt|\.")
now, seen, stop = time.time(), 0, None

def load(path):
    try:
        if os.path.islink(path) or os.path.getsize(path) > 65536:
            return None
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return {k: d[k] for k in KEEP if k in d} if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None

def fresh_files(root):
    # [(mtime, path)] of the progress files changed in the last 40 minutes, newest first.
    global seen, stop
    out, level = [], [root]
    for depth in range(1, 7):
        deeper = []
        for folder in level:
            if stop:
                return sorted(out, reverse=True)
            try:
                with os.scandir(folder) as it:
                    for e in it:
                        seen += 1
                        if seen > cap or time.monotonic() > end:
                            stop = "cap" if seen > cap else "deadline"
                            break
                        if e.name == "progress.json":
                            if e.is_file(follow_symlinks=False) and now - e.stat().st_mtime < 2400:
                                out.append((e.stat().st_mtime, e.path))
                        elif depth < 6 and not SKIP.match(e.name) and ".interrupted" not in e.name and e.is_dir(follow_symlinks=False):
                            deeper.append(e.path)
            except OSError:
                continue
        level = deeper
    return sorted(out, reverse=True)

def series_units(root):
    # (finished, all) units of a comparator series package: installed results against SERIES_MANIFEST.tsv.
    try:
        with open(root + "/SERIES_MANIFEST.tsv", encoding="utf-8") as fh:
            rows = [line.rstrip("\n").split("\t") for line in fh]
        head = rows[0]
        paths = []
        for r in rows[1:]:
            d = dict(zip(head, r))
            base = "%s/%s" % (root, d["series_relpath"])
            paths += ["%s/round_%d/seed_%s/result.json" % (base, k, d["seed"]) for k in range(int(d["rounds"]))]
    except (OSError, ValueError, KeyError, IndexError):
        return None
    return (sum(os.path.isfile(x) for x in paths), len(paths)) if 0 < len(paths) <= 2000 else None

def say(tag, key, rec, path):
    if os.environ.get("RB_PK_SHOW"):  # dry run only
        print("PKFILE %s %s" % (key, path), flush=True)
    print(prefix + tag + key + " " + json.dumps(rec, separators=(",", ":")), flush=True)

answers = dict(x.split(None, 1) for x in os.environ.get("RB_ANS", "").splitlines() if len(x.split(None, 1)) == 2)
want = {}
for line in sys.stdin:
    f = line.rstrip().split(None, 3)
    if len(f) != 4:
        continue
    key, uid, need, out = f
    path = answers.get(key) or answers.get(key.split("_")[0])
    rec = load(path.strip()) if path else None
    if rec and str(rec.get("slurm_job")) in (key, uid):
        say("PA ", key, rec, path.strip())
        continue
    root, mark, _ = out.partition("/logs/")
    if need == "1" and mark and root.startswith("/") and root.count("/") >= 5:
        want.setdefault(root, []).append((key, uid))
for root, jobs in want.items():
    if stop:
        break
    found = {}
    for mtime, path in fresh_files(root)[:400]:
        rec = load(path)
        if rec:
            found.setdefault(str(rec.get("slurm_job")), []).append((mtime, path, rec))
    for key, uid in jobs:
        recs = found.get(key) or found.get(uid)
        if not recs:
            continue
        # A writer reports at least every 10 minutes; a file that stands still beside a newer one belongs to a phase that is over.
        live = [r for r in recs if r[0] >= recs[0][0] - 900]
        inside = recs[0][1][len(root) + 1:]
        units = series_units(root) if inside.startswith("series_work/") else None
        if units:
            new = recs[0][2]
            m = re.search(r"round_(\d+)/seed_(\d+)/", inside)
            # Escapes, because an older python3 under LC_ALL=C damages other text: "round %s world %s", "units", "newest:".
            name = "\u7b2c %s \u8f6e\u4e16\u754c %s" % m.groups() if m else "/".join(inside.split("/")[2:-1])[:40]
            say("PG ", key, dict(slurm_job=key, unit="\u4e2a\u5355\u5143", done=units[0], total=units[1], state="running", updated_at=new.get("updated_at"),
                                 stage="\u6700\u65b0\uff1a%s %s/%s %s" % (name, new.get("done"), new.get("total"), new.get("unit"))), recs[0][1])
            continue
        running = [r for r in live if r[2].get("state") == "running"] or recs[:1]
        for r in running[:64]:
            say("PG ", key, r[2], r[1])
if stop:
    print("PGNOTE package search stopped (%s) after %.1f s, %d entries" % (stop, time.monotonic() - t0, seen), flush=True)
PKPY
rbpack() { command -v python3 >/dev/null 2>&1 && timeout -k 1 "$(( ${RB_PK_BUDGET:-4} + 3 ))" python3 -c "$RB_PACK_PY" "$1" 2>/dev/null; return 0; }
"""

# Fixed remote script, one SSH connection. Every command is informational.
CLUSTER_PROBE = PACK + T(r"""
export LC_ALL=C TZ=America/New_York SLURM_TIME_FORMAT=standard
unset SLURM_BITSTR_LEN
emit() {
    printf '@@ %s\n' "$1"; shift
    if timeout 20 "$@" 2>&1; then rc=0; else rc=$?; fi
    printf '@@ END %s\n' "$rc"
}
for p in @CLUSTER_PARTITIONS@; do
    emit "part:$p" sinfo -h -N -p "$p" -o '%N|%C|%e|%m|%f|%G|%t'
done
emit gres sinfo -h -N -p @CLUSTER_GPU_PARTITIONS@ -O 'NodeList:0|,Gres:0|,GresUsed:0|,Features:0|,StateCompact:0'
printf '@@ queue\n'
q=$(timeout 20 squeue --array -h -u "$USER" -o '%i|%P|%j|%T|%M|%l|%r|%V|%C|%E' 2>&1)
rc=$?
printf '%s\n@@ END %s\n' "$q" "$rc"
# Status notes: ExitCode, Timelimit, ReqMem and Partition after the first five fields; "CANCELLED by <uid>" in State
# says who cancelled, and myuid lets the parser tell our own scancel from another user's.
emit myuid id -u
emit accounting sacct -X -P -n -u "$USER" -S now-24hours -o JobID,JobName,State,Elapsed,End,ExitCode,Timelimit,ReqMem,Partition
if [ "$rc" -eq 0 ]; then
    arrays=$(printf '%s\n' "$q" | awk -F'[_|]' '$1 ~ /^[0-9]+$/ && $2 ~ /^[0-9]+$/ {print $1}' | sort -u | paste -sd, -)
    if [ -n "$arrays" ]; then
        emit array_done sacct -X -P -n -j "$arrays" -o JobID,State
    fi
fi
emit work df -B1 -P @CLUSTER_WORK@
emit sprio sprio -h -o '%r|%Y'
emit share sshare -h -P -a -A @CLUSTER_ACCOUNT@ -o User,FairShare,LevelFS
emit groupuse squeue -h -A @CLUSTER_ACCOUNT@ -t R -O 'UserName:0|,tres-alloc:0'
emit clusteruse sinfo -h -N -O 'NodeList:0|,CPUsState:0|,Memory:0|,AllocMem:0'
emit shortq squeue -h -u "$USER" -q short -o '%i'
emit starts sacct -a -X -n -P -S now-1hours -E now -s R,CD,F,TO,PR,CA,NF,OOM -o Partition,Eligible,Start,AllocCPUS,AllocTRES
emit jobres squeue --array -h -u "$USER" -o '%i|%A|%N|%m|%C|%o|%Z'
ids=$(timeout 20 squeue --array -h -u "$USER" -t R -o '%A' 2>/dev/null | head -200 | paste -sd, -)
if [ -n "$ids" ]; then emit jobmem sstat -a -n -P -j "$ids" -o JobID,MaxRSS; fi
# Progress files (docs in README, "Progress files"), named by the Slurm key (array "A_T", else the job id; pooled
# "<key>-<pid>"), under <cluster.work>/<progress_dir> or $HOME/<progress_dir>.
printf '@@ progress\n'
# A run may keep its progress files in "<its work directory>/progress": read there too.
have=" "
while read -r k z; do
    case "$k" in *[!0-9_]*|"") continue;; esac
    w=""
    case "$z" in /*) if [ -d "$z/progress" ] && [ "$(readlink -f "$z/progress")" != "$(readlink -f @CLUSTER_WORK@/@PROGRESS_DIR@)" ]; then w="$z/progress"; fi;; esac
    set -- @CLUSTER_WORK@/@PROGRESS_DIR@/"$k".json @CLUSTER_WORK@/@PROGRESS_DIR@/"$k"-*.json "$HOME/@PROGRESS_DIR@/$k.json"
    if [ -n "$w" ]; then set -- "$@" "$w/$k.json" "$w/$k"-*.json; fi
    for f in "$@"; do
        if [ -f "$f" ] && [ ! -L "$f" ] && [ "$(stat -c %s "$f")" -lt 4096 ]; then printf '%s %s\n' "$k" "$(tr -d '\n' < "$f")"; have="$have$k "; fi
    done
done < <(timeout 20 squeue --array -h -u "$USER" -t R -o '%i %Z' 2>/dev/null | head -400)
timeout 20 squeue --array -h -u "$USER" -t R -O 'JobArrayID:40,JobID:20,StdOut:400' 2>/dev/null | head -400 | while read -r k u o; do
    case "$have" in *" $k "*) n=0;; *) n=1;; esac
    printf '%s %s %s %s\n' "$k" "$u" "$n" "$o"
done | rbpack ""
printf '@@ END 0\n'
printf '@@ jobcpus\n'
timeout 20 squeue --array -h -u "$USER" -t R -o '%i' 2>/dev/null | head -200 | while read -r rid; do
    case "$rid" in *[!0-9_]*|"") continue;; esac
    cids=$(timeout 5 scontrol show job -d "$rid" 2>/dev/null | sed -n 's/.*CPU_IDs=\([^ ]*\).*/\1/p' | paste -sd, -)
    if [ -n "$cids" ]; then printf '%s %s\n' "$rid" "$cids"; fi
done
printf '@@ END 0\n'
""")

LOCAL = r"""
export LC_ALL=C
""" + STEP + r"""
step cpu
getconf _NPROCESSORS_ONLN | sed 's/^/NPROC /'
awk '{print "LOAD", $1, $2}' /proc/loadavg
{ cat /proc/stat; sleep 1; echo PHASE2; cat /proc/stat; } | awk '
BEGIN { phase=1 }
/^PHASE2$/ { phase=2; next }
/^cpu[0-9]+ / {
    core=substr($1,4); idle=$5+$6; total=0
    for (i=2; i<=9 && i<=NF; i++) total+=$i
    if (phase==1) { all[core]=total; quiet[core]=idle }
    else if (core in all && total>all[core] && 2*(idle-quiet[core])<total-all[core]) print "BUSY",core
}
END { if (phase==2) print "CPU_SAMPLE OK" }'
free -b | awk '/^Mem:/ {print "MEM", $2, $3, $7}'
for path in "$@"; do
    if data=$(df -B1 -P "$path" 2>&1); then
        printf '%s\n' "$data" | awk -v p="$path" 'NR==2 {print "DISK",p,$3,$4}'
        # A software RAID under this mount that is still syncing: percent and minutes left.
        dev=$(printf '%s\n' "$data" | awk 'NR==2 {print $1}'); dev=${dev##*/}
        if [ -r /proc/mdstat ] && [ -n "$dev" ]; then
            awk -v d="$dev" -v p="$path" '$1==d {f=1; next} (f && ($0 ~ /^md/ || $0 ~ /^$/)) {f=0}
                (f && $0 ~ /(recovery|resync|reshape|check) *=/) {
                    pc=""; fm="-"
                    if (match($0, /[0-9.]+%/)) pc=substr($0, RSTART, RLENGTH-1)
                    if (match($0, /finish=[0-9.]+min/)) fm=substr($0, RSTART+7, RLENGTH-10)
                    if (pc != "") print "MDSYNC", p, pc, fm }' /proc/mdstat
        fi
    else printf 'DISKERR %s %s\n' "$path" "$data"; fi
done
step gpu
gpu=
if [ -x /usr/lib/wsl/lib/nvidia-smi ]; then gpu=/usr/lib/wsl/lib/nvidia-smi
elif command -v nvidia-smi >/dev/null 2>&1; then gpu=nvidia-smi
elif command -v nvidia-smi.exe >/dev/null 2>&1; then gpu=nvidia-smi.exe
elif [ -x /mnt/c/Windows/System32/nvidia-smi.exe ]; then gpu=/mnt/c/Windows/System32/nvidia-smi.exe; fi
if [ -n "$gpu" ]; then
    # nvidia-smi on the WSL host sometimes hangs up to ~50 s and ignores timeout's TERM, which dropped the whole WSL
    # host read. The query now runs detached and writes a cache; this step waits at most 8 s and then shows the cache
    # if it is at most 5 min old.
    gcache=/tmp/resboard_gpu_$(id -u).txt; glock=$gcache.lock
    gnow=$(date +%s)
    if [ ! -e "$glock" ] || [ $(( gnow - $(stat -c %Y "$glock" 2>/dev/null || echo 0) )) -gt 180 ]; then
        touch "$glock"
        setsid -f bash -c 'g=$1; c=$2; l=$3
            if d=$(timeout -k 5 120 "$g" --query-gpu=index,memory.used,memory.total,memory.free,name --format=csv,noheader,nounits 2>/dev/null) && [ -n "$d" ]; then
                u=$(timeout -k 5 120 "$g" --query-gpu=index,utilization.gpu --format=csv,noheader,nounits 2>/dev/null || true)
                { printf "%s\n" "$d" | sed "s/^/NVIDIA_FB /"; [ -n "$u" ] && printf "%s\n" "$u" | sed "s/^/GPUUSE /"; } > "$c.tmp" && mv -f "$c.tmp" "$c"
            fi
            rm -f "$l"' _ "$gpu" "$gcache" "$glock" </dev/null >/dev/null 2>&1 || rm -f "$glock"
    fi
    for _ in 1 2 3 4 5 6 7 8; do [ -e "$glock" ] || break; sleep 1; done
    if [ -s "$gcache" ] && [ $(( $(date +%s) - $(stat -c %Y "$gcache") )) -le 300 ]; then cat "$gcache"
    else printf 'GPUERR NVIDIA memory query failed or stale\n'; fi
elif command -v rocm-smi >/dev/null 2>&1; then
    if data=$(timeout 5 rocm-smi --showmeminfo vram 2>&1); then
        printf '%s\n' "$data" | awk '/^GPU\[/ && /VRAM (Total |Total Used |Used )Memory/ {print "ROCM", $0}'
        timeout 5 rocm-smi --showuse 2>/dev/null | sed -n 's/^GPU\[\([0-9]*\)\].*GPU use (%): *\([0-9]*\).*/GPUUSE \1, \2/p'
        # Which card each process really uses: HIP_VISIBLE_DEVICES=N is NOT rocm-smi's GPU[N] on every AMD server, so
        # the card is read from the driver.
        timeout 5 rocm-smi --showpidgpus 2>/dev/null | awk '/^PID [0-9]+ is using 1 DRM/ {pid=$2; getline; if ($1 ~ /^[0-9]+$/) print "GPUPID", pid, $1}' |
            while read -r tag pid card; do
                printf '%s %s %s\n' "$tag" "$pid" "$card"
                # A card another login user (uid >= 1000, not ours) is using (the server courtesy rule).
                u=$(stat -c %u "/proc/$pid" 2>/dev/null)
                if [ -n "$u" ] && [ "$u" -ge 1000 ] && [ "$u" != "$(id -u)" ]; then
                    printf 'GPUOTHER %s %s %s\n' "$pid" "$card" "$(stat -c %U "/proc/$pid" 2>/dev/null)"
                fi
            done
    else printf 'GPUERR %s\n' "$data"; fi
else printf 'GPUERR no GPU memory tool\n'; fi
# Per-process reads use shell builtins only: the former loop started about nine programs per process (awk, tr, cut,
# sed, head, stat, id), about 2,700 for the server's 300 listed processes, and at load ~300 on 256 threads the read
# ran past its 45 s limit every minute. pstat PID sets PA (Cpus_allowed_list) and PU (effective uid) from
# /proc/PID/status.
pstat() {
    PA=; PU=
    local k v r
    while IFS=$'\t' read -r k v r; do
        case "$k" in
            Cpus_allowed_list:) PA=$v;;
            Uid:) PU=${r%%$'\t'*};;
        esac
    done 2>/dev/null < "/proc/$1/status"
}
step procs
ps -eo pid=,pcpu=,rss=,comm= --sort=-pcpu |
    awk '$4 ~ /^python([0-9.]+)?$/ && n++ < 20' |
    while read -r pid pcpu rss comm; do
        pstat "$pid"
        printf 'PROC %s|%s|%s|%s|%s\n' "$pid" "$pcpu" "$rss" "$PA" "$comm"
    done
step others
# What the other login users of this machine take: user, % of one core, KiB, processes, top program.
# Accounts of people start at 1000; a container's programs run as root and count when they are python.
ps -eo uid=,user:32=,pcpu=,rss=,comm= --sort=-pcpu |
    awk -v me="$EUID" '$1 != me && $1 != 65534 && ($1 >= 1000 || $5 ~ /^python/) {c[$2]+=$3; m[$2]+=$4; n[$2]++; if (!($2 in t)) t[$2]=$5}
        END {for (u in c) if (c[u] >= 5 || m[u] >= 1048576) printf "OUSE %s %.0f %.0f %d %s\n", u, c[u], m[u], n[u], t[u]; print "OUSE_OK"}'
step jobs
# Stop listing processes once the read has run RB_JOBS_DEADLINE seconds (default 15, below every caller's
# limit), so a slow machine still shows its CPU, memory, disks and queue; the TRUNC line says where it stopped.
rb_jd=${RB_JOBS_DEADLINE:-15}
ps -eo pid=,ppid=,etimes=,pcpu=,rss=,psr=,comm=,args= --sort=-pcpu |
    awk '$7 ~ /^(python[0-9.]*|llama-server|vllm|julia|MATLAB|matlab)$/ && n++ < 300' |
    { n=0
    while read -r pid ppid et pcpu rss psr comm args; do
        if [ "$SECONDS" -ge "$rb_jd" ]; then printf 'TRUNC jobs listed %s, stopped at %s s\n' "$n" "$SECONDS"; break; fi
        n=$((n + 1))
        pstat "$pid"
        a=${args//|//}; a=${a//$'\t'/ }
        printf 'JOB %s|%s|%s|%s|%s|%s|%s|%s\n' "$pid" "$ppid" "$et" "$pcpu" "$rss" "$PA" "$comm" "${a:0:400}"
        case "$psr" in ''|*[!0-9]*) ;; *) printf 'PSR %s %s\n' "$pid" "$psr" ;; esac
        # The local Slurm job this process runs in (user-space Slurm does not pin cores).
        sj=
        e=
        while IFS= read -r -d '' e || [ -n "$e" ]; do
            case "$e" in SLURM_JOB_ID=*) v=${e#SLURM_JOB_ID=}; case "$v" in ''|*[!0-9]*) ;; *) sj=$v; break;; esac;; esac
        done 2>/dev/null < "/proc/$pid/environ"
        if [ -n "$sj" ]; then printf 'SJOB %s %s\n' "$pid" "$sj"; fi
        # A process of another login user (uid >= 1000, not ours) is not one of our jobs.
        if [ -n "$PU" ] && [ "$PU" -ge 1000 ] && [ "$PU" != "$EUID" ]; then printf 'OTHER %s\n' "$pid"; fi
    done; }
step end
"""

# Read-only queue of a machine's own Slurm (the server: user-space Slurm in ~/slurm).
SLURM = r"""
export LC_ALL=C PATH="$HOME/slurm/bin:$PATH"
""" + STEP + PACK + T(r"""
if ! command -v squeue >/dev/null 2>&1; then echo "SLURMERR no squeue"; exit 0; fi
# The server runs a second Slurm instance whose state lives on /data. Each instance is read in turn; the queue counts
# as read when at least one instance answered. SI lines carry the instance number so the capacity of one machine seen
# by two instances is not counted twice.
# rbpg KEY FILE: add one progress file (a regular file, not a link, under 4096
# bytes, newlines removed) to the current job's lines JB, with shell builtins only. Returns 1 when a cap or the
# deadline stops the read.
rbpg() {
    local body
    [ -f "$2" ] && [ ! -L "$2" ] || return 0
    if [ "$pg_n" -ge "$pg_max" ] || [ "$pg_b" -ge "$pg_maxb" ]; then pg_stop=cap; return 1; fi
    if [ "$SECONDS" -ge "$pg_end" ]; then pg_stop=deadline; return 1; fi
    body=
    IFS= read -r -d '' -N 4096 body 2>/dev/null < "$2"
    [ "${#body}" -lt 4096 ] || return 0
    body=${body//$'\n'/}
    pg_n=$((pg_n + 1)); pg_b=$((pg_b + ${#body}))
    JB+="PG $1 $body"$'\n'
}
oneslurm() {
inst=$1
step queue
if out=$(timeout 15 squeue -h -o '%i|%j|%T|%M|%l|%C|%m|%u|%Z|%A|%r|%V|%E' 2>&1); then
    printf '%s\n' "$out" | sed '/^$/d; s/^/SQ /'
    # Progress directories: $HOME/<progress_dir> and, on the server, the /data one. A directory that resolves to one
    # already read is skipped, so a link from one to the other does not count a file twice.
    pdirs=""
    # The WSL host has the /work folder of the cluster as well, and the run code writes there when it exists.
    for d in "$HOME/@PROGRESS_DIR@" @SERVER_DATA@/@PROGRESS_DIR@ @CLUSTER_WORK@/@PROGRESS_DIR@; do
        r=$(readlink -f "$d" 2>/dev/null) || continue
        [ -d "$r" ] || continue
        case " $pdirs " in *" $r "*) continue;; esac
        pdirs="$pdirs $r"
    done
    # Progress files of the running jobs only. The server's /data directory held 9,939 files: the former loop listed
    # the whole directory once per running job (the "<key>-*" pattern) and started two programs (stat, tr) per file it
    # printed. Now each shared directory is listed once, its pooled "<key>-<pid>.json" files are matched to the
    # running keys in the shell, the files are read with builtins, and the read stops at RB_PG_MAX_FILES files,
    # RB_PG_MAX_BYTES bytes or after RB_PG_BUDGET seconds. A job is printed only with all its files; a PGNOTE line
    # marks progress incomplete, while the queue, cores and nodes below are still read.
    step progress
    run=$(printf '%s\n' "$out" | awk -F'|' '$3=="RUNNING" {print $1, $10, $9}' | head -400)
    pg_max=${RB_PG_MAX_FILES:-800}; pg_maxb=${RB_PG_MAX_BYTES:-1048576}; pg_end=$((SECONDS + ${RB_PG_BUDGET:-10}))
    pg_n=0; pg_b=0; pg_jobs=0; pg_all=0; pg_stop=; pg_have=" "
    declare -A WANT=() POOL=()
    while read -r k u z; do
        case "$k$u" in *[!0-9_]*|"") continue;; esac
        WANT[$k]=1; pg_all=$((pg_all + 1))
    done <<< "$run"
    for d in $pdirs; do
        for f in "$d"/*-*.json; do
            b=${f##*/}; p=${b%%-*}
            case "$p" in ''|*[!0-9_]*) continue;; esac
            if [ -n "${WANT[$p]:-}" ]; then POOL[$d|$p]+="$f"$'\n'; fi
        done
    done
    while read -r k u z; do
        case "$k$u" in *[!0-9_]*|"") continue;; esac
        [ -z "$pg_stop" ] || break
        JB=
        # A run may keep its progress files in "<its work directory>/progress".
        dl=$pdirs; own=
        case "$z" in /*) if [ -d "$z/progress" ]; then r=$(readlink -f "$z/progress"); case " $pdirs " in *" $r "*) ;; *) dl="$pdirs $r"; own=$r;; esac; fi;; esac
        for d in $dl; do
            rbpg "$k" "$d/$k.json" || break
            if [ "$d" = "$own" ]; then
                for f in "$d/$k"-*.json; do rbpg "$k" "$f" || break 2; done
            else
                while IFS= read -r f; do
                    [ -n "$f" ] || continue
                    rbpg "$k" "$f" || break 2
                done <<< "${POOL[$d|$k]:-}"
            fi
            # A job that is not an array task has one id (%i = %A): its file is read once, not twice.
            if [ "$u" != "$k" ]; then rbpg "$k" "$d/$u.json" || break; fi
        done
        [ -z "$pg_stop" ] || break
        printf '%s' "$JB"
        [ -z "$JB" ] || pg_have="$pg_have$k "
        pg_jobs=$((pg_jobs + 1))
    done <<< "$run"
    timeout 10 squeue -h -t R -O 'JobArrayID:40,JobID:20,StdOut:400' 2>/dev/null | head -400 | while read -r k u o; do
        case "$pg_have" in *" $k "*) n=0;; *) n=1;; esac
        printf '%s %s %s %s\n' "$k" "$u" "$n" "$o"
    done | rbpack ""
    if [ -n "$pg_stop" ]; then
        printf 'PGNOTE progress incomplete (%s): %s of %s running jobs read, %s files, %s bytes, %s s\n' \
            "$pg_stop" "$pg_jobs" "$pg_all" "$pg_n" "$pg_b" "$SECONDS"
    fi
    step cores
    # All running jobs (the server had ~240; with 200 the rest fell back to the process's own CPU range). 231 jobs
    # took 5.8 s at load 260. Stop at RB_SC_DEADLINE seconds into the read (default 30) so the node lines below still
    # arrive within the server's 45 s limit; jobs after the cut show no core numbers (SCNOTE).
    rb_sd=${RB_SC_DEADLINE:-30}
    printf '%s\n' "$out" | awk -F'|' '$3=="RUNNING" {print $1}' | head -400 | while read -r rid; do
        case "$rid" in *[!0-9_]*|"") continue;; esac
        if [ "$SECONDS" -ge "$rb_sd" ]; then printf 'SCNOTE core read stopped at %s s\n' "$SECONDS"; break; fi
        cids=$(timeout 5 scontrol show job -d "$rid" 2>/dev/null | sed -n 's/.*CPU_IDs=\([^ ]*\).*/\1/p' | paste -sd, -)
        if [ -n "$cids" ]; then printf 'SC %s %s\n' "$rid" "$cids"; fi
        pids=$(timeout 5 scontrol listpids "$rid" 2>/dev/null | awk 'NR>1 && $1 ~ /^[0-9]+$/ {print $1}' | paste -sd, -)
        if [ -n "$pids" ]; then
            ps -o psr=,pcpu= -p "$pids" 2>/dev/null | awk -v id="$rid" '$1 ~ /^[0-9]+$/ {printf "SP %s %s %s\n", id, $1, $2}'
        fi
    done
    # Cores the queue has handed out per node (allocated/idle/other/total): what a new job can still get, which
    # differs from the measured idle cores when running jobs hold cores they do not use. Use the same controller as
    # this squeue. OS MemAvailable includes reserved memory.
    step nodes
    timeout 10 scontrol show node -o 2>/dev/null | sed 's/^/SM /'
    timeout 10 sinfo -h -N -o '%N %C' 2>/dev/null | sort -u | sed "s/^/SI /; s/\$/ $inst/"
    return 0
else printf 'SLURMERR %s\n' "$(printf '%s' "$out" | head -1)"; return 1; fi
}
# The old server instance (~/slurm) was retired; asking its stopped controller cost 10 s per read. Where the /data
# instance exists only it is read.
ok=0
c=@SERVER_SLURM@/etc/slurm.conf
if [ -f "$c" ]; then export SLURM_CONF=$c; oneslurm 1 && ok=1
else unset SLURM_CONF; oneslurm 0 && ok=1; fi
if [ "$ok" = 1 ]; then echo "SQ_OK"; fi
step end
""")


def tidy(value):
    return "".join(c for c in UTF_ESC.sub("", str(value)) if c.isprintable())


def why(value):
    return tidy(next((line.strip() for line in value.splitlines() if line.strip()), "no detail"))[:150]

# Simulation or script (read-only): a job counts as a simulation when the Python file it runs, a module beside that
# file which it imports, or its batch script uses the simulation package (names.sim_package). Importing only its
# progress writer (<package>.runner.progress) does not count. "bash -s procs" also checks running Python processes
# (the local machines); without it only the queue's batch scripts are checked (the cluster).
SIMKIND = r"""
export LC_ALL=C PATH="$HOME/slurm/bin:$PATH"
""" + STEP + T(r"""
declare -A SIMSEEN SCRSEEN
RB_HOME=$PWD
# The helpers set R (verdict) and PYE (entry file) instead of printing, and the loops read from process substitutions,
# so they run in this shell and the SIMSEEN/SCRSEEN caches hold. Formerly each call ran in a $() subshell that dropped
# its cache entry, and every one of the server's ~200 Python processes and ~200 queue rows repeated the full grep
# chain of its file; the read ran past 45 s.
simuses() {
    local f=$1 d g m
    if [ -n "${SIMSEEN[$f]:-}" ]; then R=${SIMSEEN[$f]}; return; fi
    if [ ! -f "$f" ] || [ "$(stat -L -c %s "$f" 2>/dev/null || echo 0)" -gt 4000000 ]; then SIMSEEN[$f]="?"; R="?"; return; fi
    d=$(dirname "$f")
    SIMSEEN[$f]=0
    while read -r g; do
        if [ -f "$g" ] && grep -E '@SIM_PACKAGE@' "$g" 2>/dev/null | grep -vqE '@SIM_PACKAGE@\.runner\.progress'; then SIMSEEN[$f]=1; break; fi
    done < <(printf '%s\n' "$f"; grep -oE '^[[:space:]]*(from|import)[[:space:]]+[A-Za-z_][A-Za-z0-9_]*' "$f" 2>/dev/null |
             awk '{print $NF}' | sort -u | head -50 | while read -r m; do
                 if [ -f "$d/$m.py" ]; then printf '%s\n' "$d/$m.py"; fi
                 if [ -f "$d/$m/__init__.py" ]; then printf '%s\n' "$d/$m/__init__.py"; fi; done)
    R=${SIMSEEN[$f]}
}
pyentry() {
    local a
    PYE=
    while IFS= read -r -d '' a; do
        case "$a" in
            -m|-c) return;;
            # A relative path is resolved against the process's working directory by entering it (no program).
            *.py) case "$a" in
                      /*) PYE=$a;;
                      *) if cd -P "/proc/$1/cwd" 2>/dev/null; then PYE="$PWD/$a"; cd -P "$RB_HOME" 2>/dev/null
                         else PYE="/$a"; fi;;
                  esac; return;;
        esac
    done 2>/dev/null < "/proc/$1/cmdline"
}
scriptuses() {
    local s=$1 w=$2 p f any=0 key="$1|$2"
    if [ -n "${SCRSEEN[$key]:-}" ]; then R=${SCRSEEN[$key]}; return; fi
    if [ ! -f "$s" ] || [ "$(stat -L -c %s "$s" 2>/dev/null || echo 0)" -gt 1000000 ]; then SCRSEEN[$key]="?"; R="?"; return; fi
    if grep -E '@SIM_PACKAGE@' "$s" 2>/dev/null | grep -vqE '@SIM_PACKAGE@\.runner\.progress'; then SCRSEEN[$key]=1; R=1; return; fi
    for p in $(grep -oE '[A-Za-z0-9_./${}-]+\.py\b' "$s" 2>/dev/null | sort -u | head -20); do
        case "$p" in *'$'*) continue;; /*) f=$p;; *) f="$w/$p"; [ -f "$f" ] || f="$(dirname "$s")/$p";; esac
        simuses "$f"
        case "$R" in 1) SCRSEEN[$key]=1; R=1; return;; 0) any=1;; esac
    done
    if [ "$any" = 1 ]; then SCRSEEN[$key]=0; R=0; else SCRSEEN[$key]="?"; R="?"; fi
}
# Deadlines in seconds since the read started (below every caller's limit): the process check stops at
# RB_SIMPY_DEADLINE (12), the queue check at RB_SK_DEADLINE (18); a SIMNOTE line says where. Rows not checked
# show as unknown, as a "?" verdict does today.
rb_pd=${RB_SIMPY_DEADLINE:-12}; rb_kd=${RB_SK_DEADLINE:-18}
if [ "${1:-}" = procs ]; then
    # Only our own processes: another user's process is shown as "其他用户" whatever it runs, and on the server (343
    # Python processes, ~100 of another user, load ~260) checking them all ran past 45 s.
    step simpy
    while read -r pid; do
        if [ "$SECONDS" -ge "$rb_pd" ]; then printf 'SIMNOTE process check stopped at %s s\n' "$SECONDS"; break; fi
        pyentry "$pid"
        if [ -n "$PYE" ]; then simuses "$PYE"; printf 'SIMPY %s %s\n' "$pid" "$R"; fi
    done < <(ps -u "$(id -u)" -o pid=,comm= | awk '$2 ~ /^python[0-9.]*$/ {print $1}' | head -600)
    step simqueue
    # The server: only the /data instance since the old one was retired.
    if [ -f @SERVER_SLURM@/etc/slurm.conf ]; then
        q=$(SLURM_CONF=@SERVER_SLURM@/etc/slurm.conf timeout 10 squeue -h -o '%i|%o|%Z' 2>/dev/null) || q=""
    else
        q=$(timeout 10 squeue -h -o '%i|%o|%Z' 2>/dev/null) || q=""
    fi
else
    step simqueue
    q=$(timeout 15 squeue --array -h -u "$USER" -o '%i|%o|%Z' 2>/dev/null) || q=""
fi
step simscripts
while IFS='|' read -r i o z; do
    if [ -n "$i" ]; then
        if [ "$SECONDS" -ge "$rb_kd" ]; then printf 'SIMNOTE queue check stopped at %s s\n' "$SECONDS"; break; fi
        scriptuses "$o" "$z"; printf 'SK %s %s\n' "$i" "$R"
    fi
done < <(printf '%s\n' "$q" | head -800)
step end
echo "SIMKIND_OK"
""")


def simkind_data(raw, error):
    """Simulation verdicts from the SIMKIND probe: ({pid: "1"/"0"}, {queue job id: "1"/"0"}); unknown ones left out."""
    pids, jobs = {}, {}
    if error or "SIMKIND_OK" not in raw.splitlines():
        return pids, jobs
    for line in raw.splitlines():
        f = line.split()
        if len(f) != 3 or f[2] not in ("0", "1"):
            continue
        if f[0] == "SIMPY" and f[1].isdecimal():
            pids[int(f[1])] = f[2]
        elif f[0] == "SK" and re.fullmatch(r"[0-9]+(?:_[0-9]+|_\[[0-9,%-]+\])?", f[1]):
            jobs[f[1]] = f[2]
    return pids, jobs


def command(args, script=None, *, timeout=20):
    try:
        result = subprocess.run(["timeout", str(timeout), *args], input=script, text=True,
                                errors="replace", capture_output=True, timeout=timeout + 1)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "", why(str(exc))
    if result.returncode != 0:
        detail = result.stderr or result.stdout
        return "", (f"timeout ({timeout}s){last_step(result.stdout)}" if result.returncode == 124
                    else f"exit {result.returncode}: {why(detail)}")
    return result.stdout, None


def step_marks(out):
    """The "@T <step> <ms>" marks of a probe's output (STEP), in order."""
    marks = []
    for line in (out or "").splitlines():
        f = line.split()
        if len(f) == 3 and f[0] == "@T" and re.fullmatch(r"[a-z]{1,20}", f[1]) and f[2].isdecimal():
            marks.append((f[1], int(f[2])))
    return marks


def last_step(out):
    """' in step jobs (started at 3.2 s)' for a read cut off by its time limit; '' without step marks."""
    marks = step_marks(out)
    return f" in step {marks[-1][0]} (started at {marks[-1][1] / 1000:.1f} s)" if marks else ""


def step_report(out):
    """'cpu 1.0 s, gpu 3.2 s, ..., total 23.4 s' from the step marks of a finished read; '' without them."""
    marks = step_marks(out)
    if len(marks) < 2:
        return ""
    parts = [f"{a} {(tb - ta) / 1000:.1f} s" for (a, ta), (_, tb) in zip(marks, marks[1:]) if a != "end"]
    return ", ".join(parts + [f"total {marks[-1][1] / 1000:.1f} s"])


PARTIAL_PREFIXES = ("TRUNC ", "PGNOTE ", "SCNOTE ", "SIMNOTE ")
SLOW_READ_MS = 20000


def read(path):
    try:
        return path.read_text()
    except FileNotFoundError:
        return ""


def atom(path, content):
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(content, encoding="utf-8")
    os.replace(temp, path)


def parse_timestamp(text, now=None):
    try:
        value = dt.datetime.fromisoformat(text.strip())
        return (value if value.tzinfo is not None else value.replace(tzinfo=ET)).timestamp()
    except ValueError:
        if now is None:
            return None
        try:
            value = dt.datetime.strptime(text.strip(), "%m-%d %H:%M").replace(year=now.year, tzinfo=ET)
            if value > now + dt.timedelta(days=1):
                value = value.replace(year=now.year - 1)
            return value.timestamp()
        except ValueError:
            return None


def seconds(text):
    match = re.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)", text)
    if not match:
        return None
    d, h, m, s = (int(v or 0) for v in match.groups())
    return 86400 * d + 3600 * h + 60 * m + s


def elapsed(value):
    if value is None:
        return "-"
    mins = max(0, int(value) // 60)
    return f"{mins // 60}h{mins % 60:02}m" if mins >= 60 else f"{mins}m"


def tasks_and_cores(board):
    tasks, reservations = [], []
    for line in read(board / "TASKS.tsv").splitlines():
        fields = line.split("\t")
        if len(fields) >= 4 and fields[0] != "window":
            tasks.append(dict(window=fields[0], task=fields[1], since=fields[2],
                              owner=fields[3], state=fields[4].upper() if len(fields) > 4 else ""))
    # host<TAB>cores<TAB>run<TAB>owner<TAB>since_ET[<TAB>state][<TAB>kind]
    # kind is the 7th column (sim|train|rehearsal|tool); old 5/6-field rows have none.
    for line in read(board / "CORES.tsv").splitlines():
        fields = line.split("\t")
        if len(fields) >= 5 and fields[0] != "host":
            host, cores, run, owner, since = fields[:5]
            state = fields[5].strip().upper() if len(fields) > 5 else ""
            kind = fields[6].strip().lower() if len(fields) > 6 else ""
            reservations.append(dict(host=host.lower(), cores=cores, run=run, owner=owner,
                                     since=since, state=state, kind=kind))
    return tasks, reservations


def job_descriptions(board):
    # pattern<TAB>Chinese description<TAB>author<TAB>time_ET; pattern is a case-insensitive regex matched against a
    # job's name, registration text, script and command. board_detail.py takes the longest match, the later line on a
    # tie. The file only grows. It used to keep only the NEWEST 400 lines, which dropped descriptions of long-running
    # jobs once 400 newer lines were added. board_detail.py now compiles each pattern once and looks up exact
    # "^job:<platform>:<id>$" rows in a dict, so every line is kept (5000 is only a safety cap).
    rows = []
    for line in read(board / "JOB_DESC_zh.tsv").splitlines():
        fields = line.split("\t")
        if len(fields) >= 2 and fields[0].strip() and fields[0] != "pattern" and not fields[0].startswith("#"):
            try:
                re.compile(fields[0])
            except re.error:
                continue
            rows.append([fields[0], fields[1][:600], *(f[:40] for f in fields[2:4])])
    return rows[-5000:]


def hold_reasons(board):
    """What each package we hold waits for: {"<submit.job_prefix>_<8 hex>" or "<platform>:<job id>": text} from HOLDS_zh.tsv
    (key<TAB>what it waits for<TAB>author<TAB>time ET; the later line wins)."""
    rows = (line.split("\t") for line in read(board / "HOLDS_zh.tsv").splitlines())
    return {f[0].strip(): f[1].strip()[:80] for f in rows if len(f) >= 2 and f[0].strip() and f[1].strip()}


TRACKING_ROOT = Path(TRACK_ROOT)


def tracking_status(now):
    """Latest tracking check of each tracked job.

    Reads the last block of every <track_root>/<window>/<track_log> (read-only; the
    windows append to it every 10 minutes) and returns {"<machine>|<job key>": dict(window, at, lines,
    common)}, keeping the newest check of each job. lines = the job's section, common = feed-level
    problems of that check (they apply to every job in it). Never raises."""
    out = {}
    try:
        logs = sorted(TRACKING_ROOT.glob("*/" + TRACK_LOG))
    except OSError:
        return out
    for path in logs:
        window = path.parent.parent.name
        if not re.fullmatch(r"(?:27b|claude|codex|gemini|cursor)_[0-9]{2}", window):
            continue
        try:
            with path.open("rb") as fh:
                fh.seek(max(0, path.stat().st_size - 200_000))
                text = fh.read().decode("utf-8", "replace")
        except OSError:
            continue
        start = text.rfind("\n##### ")
        block = text[start + 1:] if start >= 0 else text if text.startswith("##### ") else ""
        head = re.match(r"##### (\d{2})-(\d{2}) (\d{2}):(\d{2}) E[SD]T", block)
        if not head:
            continue
        mo, day, hh, mm = map(int, head.groups())
        try:
            at = dt.datetime(now.astimezone(ET).year, mo, day, hh, mm, tzinfo=ET)
        except ValueError:
            continue
        if at > now + dt.timedelta(days=1):
            at = at.replace(year=at.year - 1)
        common, key, machine = [], None, None
        for line in block.splitlines()[1:]:
            sec = re.match(r"== (\S+) \[(\w+)\]", line)
            if sec:
                key, machine = sec[1], sec[2].lower()
                prev = out.get(f"{machine}|{key}")
                if prev and prev["at"] >= at.timestamp():
                    key = None
                    continue
                out[f"{machine}|{key}"] = dict(window=window, at=at.timestamp(), lines=[], common=common)
            elif key and line.startswith("  "):
                out[f"{machine}|{key}"]["lines"].append(line.strip()[:300])
            elif key is None and machine is None and "PROBLEM" in line:
                common.append(line.strip()[:300])
    return out


HISTORY_READ_DAYS = 1
HISTORY_READ_WINDOW_S = HISTORY_READ_DAYS * 86400
HISTORY_EPOCH_PREFIX_RE = re.compile(
    r'^\{"ts_utc":"[^"]*","ts_et":"[^"]*","hour_et":"[^"]*","epoch":(-?\d+(?:\.\d+)?),'
)


def _history_snapshot_epoch(snap):
    if not isinstance(snap, dict):
        return None
    ep = snap.get("epoch")
    if isinstance(ep, (int, float)) and not isinstance(ep, bool):
        return float(ep)
    ts_utc = snap.get("ts_utc")
    if isinstance(ts_utc, str) and ts_utc:
        return parse_timestamp(ts_utc.replace("Z", "+00:00"))
    return None


def load_history(history, now):
    """Read-only streaming loader for the last 1 day of history snapshots.

    Streams daily JSONL files line by line from the local date of (now - 24 h)
    through now.date() (DST-safe across 23-hour spring-forward days) and keeps
    snapshots within the last 24 h (falling back to the newest prior line in
    that file window only when no snapshot falls within 24 h so
    `previous = snapshots[-1]` remains available). Never deletes or mutates
    history files; any retention change is handled separately.
    """
    snapshots = []
    tz = now.tzinfo or ET
    date_ceil = now.date()
    cutoff = now.timestamp() - HISTORY_READ_WINDOW_S
    date_floor = dt.datetime.fromtimestamp(cutoff, tz=tz).date()
    last_older_line = None
    for path in sorted(history.glob("????-??-??.jsonl")):
        try:
            date = dt.date.fromisoformat(path.stem)
        except ValueError:
            continue
        if date < date_floor or date > date_ceil:
            continue
        try:
            with path.open(encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    match = HISTORY_EPOCH_PREFIX_RE.match(line[:256])
                    if match is not None and float(match.group(1)) < cutoff:
                        last_older_line = line
                        continue
                    try:
                        snap = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    ep = _history_snapshot_epoch(snap)
                    if ep is not None and ep < cutoff:
                        last_older_line = line
                        continue
                    snapshots.append(snap)
        except FileNotFoundError:
            continue
    if not snapshots and last_older_line is not None:
        try:
            snapshots.append(json.loads(last_older_line))
        except json.JSONDecodeError:
            pass
    return snapshots


def window_kind(name):
    if name.lower().startswith(("27b_", "mm_", "ds_")):
        return 1
    if name.startswith(("claude_", "codex_")) or name == DISPLAY_WINDOW:
        return 0
    return 2


def busy_marker(marker, lines):
    # A busy hint is a dedicated status line, not a marker quoted inside transcript prose.
    target = marker.lower()
    for line in lines:
        text = line.strip().lower()
        if target not in text:
            continue
        rest = text.replace(target, "", 1).strip(" \u00a0·-—:|()")
        if len(rest) <= 10:
            return True
    return False


def classify(name, tool, pane):
    region = UTF_ESC.sub("", pane)
    lines = region.splitlines()
    footer = "\n".join(lines[-6:])
    model, context, lane_host = "n/a", "n/a", ""
    state = "IDLE"
    if "claude" in tool or name in CLAUDE_LANES:
        # The status lines can be pushed above the last six lines (extra prompt
        # or notice lines); then take the last occurrence in the whole pane.
        match = re.search(r"\[((?:Opus|Sonnet|Haiku|Fable) [^\]]+)\]", footer) \
            or ([None] + re.findall(r"\[((?:Opus|Sonnet|Haiku|Fable) [^\]]+)\]", region))[-1:][0] and \
            list(re.finditer(r"\[((?:Opus|Sonnet|Haiku|Fable) [^\]]+)\]", region))[-1]
        ctx = re.search(r"Context (\d+%) \(([^)]+)\)", footer) \
            or (list(re.finditer(r"Context (\d+%) \(([^)]+)\)", region)) or [None])[-1]
        if ctx:
            context = f"{ctx[1]} ({ctx[2]})"
        if "esc to interrupt" in region and re.search(r"(?m)^\s*[✶✻✽✳⏺∗✢✦✧✼✹✴✸][ \u00a0]+\S", region):
            state = "WORKING"
    elif "codex" in tool:
        # Footer "GPT-6.1 Terra high": version, optional variant name (Terra, Sol, Luna, Astra), effort.
        match = re.search(r"((?i:GPT)-[0-9][\w.\-]*(?:\s+(?!(?i:low|medium|high|xhigh|max|ultra)\b)[A-Z][a-z]+)?(?:\s+(?i:low|medium|high|xhigh|max|ultra))?)", footer)
        if re.search(r"(?m)^\s*[•●]\s*(?:Working \(|Compacting context \()", region):
            state = "WORKING"
    elif name.startswith(("27b_", "mm_", "opencode")) or "opencode" in tool:
        match = re.search(r"((?:Qwen|GLM|DeepSeek|MiniMax|Gemma)[\w.\-]*(?:\s+[0-9][\w.\-]*)?)", footer, re.I)
        oc_effort = None
        if not match:
            # OpenCode 2.x footer: "<agent> auto · <model name> <provider> · <effort>", e.g.
            # "Planner auto · Gemini 4 Neon Google · high".
            # The pane is padded with blank lines, so search the last non-empty lines, not the last six lines.
            tail = "\n".join([line for line in lines if line.strip()][-8:])
            two = re.search(r"·\s*((?:Gemini|Claude|GPT)[\w.\- ]*?)(?:\s+(?:Google|Anthropic|OpenAI))?\s*·\s*"
                            r"(low|medium|high|xhigh|max)\b", tail)
            if two:
                match, oc_effort = two, two[2]
        ctx = re.search(r"\d+(?:\.\d+)?[KkMm] \(\d+%\)", footer) \
            or re.search(r"\d+(?:\.\d+)?[KkMm] \(\d+%\)", "\n".join([l for l in lines if l.strip()][-8:]))
        if ctx:
            context = ctx[0]
        host = re.search(T(r"(@SERVER_TITLE@ @SERVER_GPU@\s*\d+|@WSLHOST@ (?:WSL )?GPU\s*\d+|GPU\s*\d+[^\n]*?on @CONTROL@)"), footer, re.I)
        if host:
            lane_host = host[0]
        if "esc interrupt" in footer:
            state = "WORKING"
    elif name.startswith("gemini") or tool == "agy":
        # The footer ends "auto · <model> · <effort>", e.g. "Gemini 4 Neon" or "Claude Sonnet 5.5";
        # an agy pane has blank rows under it, so the footer is the last non-blank lines.
        agy_footer = "\n".join([line for line in lines if line.strip()][-6:])
        match = re.search(r"·\s*((?:Gemini|Claude|GPT)[^·\n]*?)\s*·\s*(?:low|medium|high|xhigh|max)\b", agy_footer, re.I) \
            or re.search(r"(Gemini [\w.\-]+(?:\s+(?:Flash|Pro)(?:\s+Lite)?)?)", footer, re.I) \
            or re.search(r"(Gemini [\w.\-]+(?:\s+(?:Flash|Pro)(?:\s+Lite)?)?)", region, re.I)
        if busy_marker("esc to cancel", lines) or busy_marker("Running command", lines):
            state = "WORKING"
    elif "cursor" in tool:
        match = re.search(r"(?mi)^\s*(Auto|Composer[\w.\- ]*|(?:Claude|GPT|Gemini)[\w.\- ]+)\s*·", footer) \
            or re.search(r"(?mi)^\s*(Auto|Composer[\w.\- ]*|(?:Claude|GPT|Gemini)[\w.\- ]+)\s*·", region)
        ctx = re.search(r"·\s*(\d+(?:\.\d+)?)\s*%", footer) or re.search(r"·\s*(\d+(?:\.\d+)?)\s*%", region)
        if ctx:
            context = f"{ctx[1]}%"
        # Cursor prints "ctrl+c to stop" on the same line as "→ Add a follow-up",
        # and shows a Braille spinner line while working; both mean WORKING.
        cursor_working = False
        for line in lines:
            text = line.strip()
            if text.lower().endswith("ctrl+c to stop"):
                cursor_working = True
            elif re.search(r"[\u2800-\u28ff][\u2800-\u28ff \u00a0]*"
                           r"(?:Thinking|Reading|Running|Writing|Searching|Editing|Applying"
                           r"|Executing|Compacting|Generating)\b", text, re.I):
                cursor_working = True
        if cursor_working or busy_marker("ctrl+c to stop", lines) or busy_marker("esc to cancel", lines) \
                or busy_marker("esc to interrupt", lines) or busy_marker("Running command", lines):
            state = "WORKING"
    else:
        match = None
    screen_effort = None
    if match:
        model = match[1]
        if name.startswith(("27b_", "mm_", "opencode")) or "opencode" in tool:
            model = f"{model} {oc_effort}" if oc_effort else model
        # The statusline wrapper prints "[Opus 5.5 · high]": the session's live effort level.
        if ("claude" in tool or name in CLAUDE_LANES) and (shown := re.fullmatch(r"(.+?) · (low|medium|high|xhigh|max)", model)):
            model, screen_effort = shown[1], shown[2]
    return dict(name=name, tool=tool, model=model, context=context, state=state, lane_host=lane_host,
                screen_effort=screen_effort)


def claude_call_time(rec, now):
    """When the pane's session last had an API response. The status file has no response time, so this is a proxy from
    its turn record: an idle session's last response came at the end of its last turn (turn.end, else turn.since); a
    working session gets responses throughout its turn, and its status line is rendered every 15 s only while the pane
    is alive, so its render time ts stands for the call time (a dead pane stops rendering and its ts grows old).
    Without a turn record the call time is unknown and the reading is not used."""
    turn = rec.get("turn")
    if not isinstance(turn, dict):
        return None
    if turn.get("state") == "WORKING":
        stamp = rec.get("ts")
    elif turn.get("state") == "IDLE":
        stamp = turn.get("end") if turn.get("end") is not None else turn.get("since")
    else:
        return None
    if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or stamp <= 0:
        return None
    return min(float(stamp), float(now))


def claude_status_readings(state_dir, now):
    """The weekly readings Claude Code passed to each Claude pane's status line, from the status-<pane>.json files that
    ~/.claude/statusline/hud_effort.mjs writes (seven_day = rate_limits.seven_day of the session's latest API
    response, with its exact reset epoch). A missing, half-written or corrupt file is skipped; a reading whose week
    has already reset (resets_at <= now) belongs to the old week and is dropped."""
    readings = []
    try:
        paths = sorted(Path(state_dir).glob("status-*.json"))
    except OSError:
        return readings
    for path in paths:
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("tool") != "claude" or not isinstance(rec.get("seven_day"), dict):
            continue
        pct, reset_at = rec["seven_day"].get("pct"), rec["seven_day"].get("resets_at")
        if (isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 <= pct <= 100
                or isinstance(reset_at, bool) or not isinstance(reset_at, (int, float))
                or not now < reset_at <= now + WEEK + 3600):
            continue
        call_at = claude_call_time(rec, now)
        if call_at is None:
            continue
        pane = rec["pane"] if isinstance(rec.get("pane"), str) else "%" + path.stem[len("status-"):]
        readings.append(dict(percent=int(pct + 0.5), reset_at=int(reset_at), call_at=call_at, pane=pane))
    return readings


def claude_week_reading(readings, now, names=None):
    """One Claude weekly reading from all panes' status readings, never chosen by render time. The week is that of the
    newest call (reset epochs within 300 s count as one week), so after a weekly reset, or when the account moves its
    reset, a higher reading of the old week cannot win. Within that week usage only grows, so the highest reading
    among the panes that called within CLAUDE_FRESH_S is the account's newest state (ties: the newer call). When no
    pane called within that window, the highest reading of the newest call's week is returned with stale=True."""
    if not readings:
        return None
    anchor = max(readings, key=lambda r: (r["call_at"], r["percent"]))
    stale = now - anchor["call_at"] > CLAUDE_FRESH_S
    week = [r for r in readings if abs(r["reset_at"] - anchor["reset_at"]) <= 300
            and (stale or now - r["call_at"] <= CLAUDE_FRESH_S)]
    pick = max(week, key=lambda r: (r["percent"], r["call_at"]))
    left = max(0, int(pick["reset_at"] - now))
    call = dt.datetime.fromtimestamp(pick["call_at"], ET)
    return dict(percent=pick["percent"], reset=f"{left // 86400}d {left % 86400 // 3600}h {left % 3600 // 60}m",
                reset_at=pick["reset_at"], sampled=call.strftime("%H:%M"), captured=int(pick["call_at"]),
                call_at=int(pick["call_at"]), source=(names or {}).get(pick["pane"], pick["pane"]), stale=stale,
                probe=pick["pane"] == CLAUDE_PROBE_PANE, fresh_s=CLAUDE_FRESH_S, week_readings=len(week),
                readings=len(readings))


# Background Claude /usage probe: `claude -p "/usage"` makes no model call and prints the account's weekly figure, so
# the reading stays current when every Claude window is idle. It takes about 25 s, so a detached process runs it and
# writes CLAUDE_PROBE_DIR/usage.json; a board pass only reads that cache and starts a new probe when the cache is
# older than CLAUDE_PROBE_EVERY_S. The status-file readings stay as the supplement.
CLAUDE_PROBE_PANE = "probe"
CLAUDE_PROBE_EVERY_S = 120
CLAUDE_PROBE_FRESH_S = 1800
CLAUDE_PROBE_DIR = Path.home() / ".cache" / "resboard_claude"
CLAUDE_PROBE_SCRIPT = r"""
import datetime as dt, glob, json, os, re, signal, subprocess, sys, time, fcntl, shutil
from zoneinfo import ZoneInfo
work, log = sys.argv[1], sys.argv[2]
def note(text):
    try:
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now(ZoneInfo('America/New_York')):%Y-%m-%d %H:%M:%S} claude usage probe: {text}\n")
    except OSError:
        pass
lock = os.open(os.path.join(work, "probe.lock"), os.O_RDWR | os.O_CREAT, 0o600)
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(0)
exe = shutil.which("claude") or (sorted(glob.glob(os.path.expanduser("~/.nvm/versions/node/*/bin/claude"))) or [None])[-1]
if not exe:
    note("claude executable not found"); sys.exit(1)
proc = subprocess.Popen([exe, "--no-session-persistence", "-p", "/usage", "--model", "claude-haiku-5-5"], cwd=work,
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        start_new_session=True)
try:
    out = proc.communicate(timeout=60)[0].decode("utf-8", "replace")
except subprocess.TimeoutExpired:
    os.killpg(proc.pid, signal.SIGKILL); proc.wait(); note("timed out after 60 s"); sys.exit(1)
now = time.time()
m = re.search(r"Current week \(all models\):\s*(\d{1,3}(?:\.\d+)?)% used[^\n]*?\bresets\s+([A-Z][a-z]{2})\s+(\d{1,2}),\s*"
              r"(\d{1,2})(?::(\d{2}))?\s*([ap]m)\s*\(America/New_York\)", out)
if not m:
    note("no weekly line in output: " + " | ".join(out.split("\n")[:3])[:200]); sys.exit(1)
pct = float(m[1])
hour = int(m[4]) % 12 + (12 if m[6] == "pm" else 0)
reset = None
for year in (dt.datetime.fromtimestamp(now, ZoneInfo("America/New_York")).year + k for k in (0, 1)):
    try:
        cand = dt.datetime.strptime(f"{year} {m[2]} {m[3]}", "%Y %b %d").replace(
            hour=hour, minute=int(m[5] or 0), tzinfo=ZoneInfo("America/New_York")).timestamp()
    except ValueError:
        continue
    if now < cand <= now + 8 * 86400:
        reset = int(cand); break
if reset is None or not 0 <= pct <= 100:
    note("weekly line out of range: " + m[0][:120]); sys.exit(1)
tmp = os.path.join(work, "usage.json.tmp")
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(dict(percent=pct, reset_at=reset, probed_at=int(now), raw_line=m[0]), f)
os.replace(tmp, os.path.join(work, "usage.json"))
"""


def claude_probe_start(now):
    """Start the detached /usage probe when the cache is older than CLAUDE_PROBE_EVERY_S and no probe is running or was
    started within that time (a failed probe is retried at the same pace). Never waits for the probe."""
    work = CLAUDE_PROBE_DIR
    work.mkdir(parents=True, exist_ok=True)
    for name in ("usage.json", "attempt"):
        try:
            if now - (work / name).stat().st_mtime < CLAUDE_PROBE_EVERY_S:
                return False
        except OSError:
            pass
    fd = os.open(work / "probe.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    finally:
        os.close(fd)
    (work / "attempt").write_text(str(int(now)), encoding="utf-8")
    with open(work / "probe.out", "ab") as out:
        subprocess.Popen([sys.executable, "-c", CLAUDE_PROBE_SCRIPT, str(work), str(ROOT / "resboard_loop.log")],
                         cwd=work, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    return True


def claude_probe_reading(now):
    """The cached /usage probe as one more weekly reading, or None when it is missing, older than
    CLAUDE_PROBE_FRESH_S or belongs to a week that has already reset."""
    try:
        rec = json.loads((CLAUDE_PROBE_DIR / "usage.json").read_text(encoding="utf-8"))
        pct, reset_at, probed = float(rec["percent"]), int(rec["reset_at"]), float(rec["probed_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not 0 <= pct <= 100 or probed > now + 60 or now - probed > CLAUDE_PROBE_FRESH_S or reset_at <= now:
        return None
    return dict(percent=int(pct + 0.5), reset_at=reset_at, call_at=min(probed, now), pane=CLAUDE_PROBE_PANE)


def claude_usage_now(names):
    """The board's Claude weekly reading (read from the status files, so it needs no tmux)."""
    now = time.time()
    readings = claude_status_readings(Path.home() / ".local/state/agent-state", now)
    try:
        claude_probe_start(now)
        probe = claude_probe_reading(now)
    except Exception as exc:
        print(f"claude usage probe: {exc!r}", file=sys.stderr)
        probe = None
    if probe is not None:
        readings.append(probe)
    return claude_week_reading(readings, now, names)


def claude_source_text(claude, now, chinese):
    """Where the Claude weekly number came from and how old its call is."""
    minutes = int(max(0, now - claude["call_at"]) // 60)
    limit = int(claude.get("fresh_s", CLAUDE_FRESH_S) // 60)
    if claude.get("probe"):
        text = f"来自 后台查询，查询于 {minutes} 分钟前" if chinese else f"from background query, queried {minutes}m ago"
        return text + ("；数据旧" if chinese and claude.get("stale") else "; stale" if claude.get("stale") else "")
    if chinese:
        text = f"来自 {claude.get('source', '?')}，调用于 {minutes} 分钟前"
        return text + (f"；{limit} 分钟内无窗口调用，数据旧" if claude.get("stale") else "")
    text = f"from {claude.get('source', '?')}, last call {minutes}m ago"
    return text + (f"; no window called within {limit}m: stale" if claude.get("stale") else "")


def proc_start_epoch(pid):
    # The epoch at which the process started: btime + starttime/HZ from /proc/<pid>/stat.
    # The pane pid changes when the pane process is respawned, so this is the
    # window incarnation start.
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as stream:
            parts = stream.read().split()
        starttime = int(parts[21])
        with open("/proc/stat", encoding="ascii") as stream:
            btime = next(int(line.split()[1]) for line in stream if line.startswith("btime "))
    except (OSError, IndexError, StopIteration, ValueError):
        return None
    return btime + starttime / os.sysconf("SC_CLK_TCK")


CLAUDE_MODEL_IDS = {"opus 5.5": "claude-opus-5-5", "fable 5.2": "claude-fable-5-2", "sonnet 5.5": "claude-sonnet-5-5",
                    "haiku 5.5": "claude-haiku-5-5", "fable 5.1": "claude-fable-5-1"}


def claude_compact_windows():
    try:
        settings = json.loads((Path.home() / ".claude/settings.json").read_text())
    except (OSError, ValueError):
        return {}
    return {model: value["autoCompactWindow"] for model, value in (settings.get("modelSettings") or {}).items()
            if isinstance(value, dict) and type(value.get("autoCompactWindow")) is int}


def token_count(text):
    match = re.fullmatch(r"([\d.]+)\s*([kKmM]?)", text.strip())
    if not match:
        return None
    return float(match[1]) * {"": 1, "k": 1e3, "m": 1e6}[match[2].lower()]


def claude_session_context(pane_pid, children):
    """Context used by a Claude window when its status lines are not on screen. The window's process records its session
    in ~/.claude/sessions/<pid>.json; the last main-thread reply in that session's transcript carries the tokens it
    was sent with. Matches the status line exactly."""
    home = Path.home()
    for pid in [pane_pid, *descendants(pane_pid, children)]:
        try:
            sid = json.loads((home / ".claude" / "sessions" / f"{pid}.json").read_text()).get("sessionId")
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(sid, str) or not re.fullmatch(r"[0-9a-f-]{36}", sid):
            continue
        for path in (home / ".claude" / "projects").glob(f"*/{sid}.jsonl"):
            try:
                with path.open("rb") as stream:
                    size = stream.seek(0, 2)
                    stream.seek(max(0, size - 2_000_000))
                    lines = stream.read().splitlines()
            except OSError:
                continue
            for line in reversed(lines):
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                message = record.get("message") if isinstance(record, dict) else None
                usage = message.get("usage") if isinstance(message, dict) else None
                if record.get("type") == "assistant" and isinstance(usage, dict) and not record.get("isSidechain"):
                    used = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                                           "cache_creation_input_tokens"))
                    return used if used > 0 else None
        return None
    return None


def claude_compact_context(window):
    """Claude context relative to the auto-compact window from settings.json (else the model window)."""
    if "claude" not in window.get("tool", "") and window.get("name") not in CLAUDE_LANES:
        return
    match = re.fullmatch(r"\d+% \(([\d.]+\s*[kKmM]?)/([\d.]+\s*[kKmM]?)\)", window.get("context", ""))
    if not match:
        return
    used, full = token_count(match[1]), token_count(match[2])
    model_id = CLAUDE_MODEL_IDS.get(re.sub(r"\s*\(.*", "", window.get("model", "")).strip().lower())
    limit = claude_compact_windows().get(model_id) or full
    if used is None or not limit:
        return
    window["context"] = context_text(used, limit, "压缩" if model_id in claude_compact_windows() else "上限")


def agent_log_state(name, tool, pid, pane_id):
    try:
        here = str(Path(sys.argv[1]).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import collector
        return collector.log_state({"pane_pid": pid, "pane_dead": "0", "window_name": name, "pane_id": pane_id,
                                    "pane_current_command": tool}, int(time.time()))
    except Exception:
        return None


def collect_windows(pool):
    stdout, error = command(
        ["tmux", "list-windows", "-t", TMUX_SESSION, "-F",
         "#{window_index}\t#{window_name}\t#{pane_current_command}\t#{window_activity}\t#{pane_pid}\t#{pane_id}"],
        timeout=USAGE_TIMEOUT)
    if error:
        return [], error, claude_usage_now({}), None
    children = proc_children()
    panes = []
    for line in stdout.splitlines():
        index, name, tool, activity, pid, pane_id = line.split("\t", 5)
        job = pool.submit(command, ["tmux", "capture-pane", "-p", "-S", "-16", "-t", f"{TMUX_SESSION}:{index}"],
                          timeout=USAGE_TIMEOUT)
        codex_job = pool.submit(codex_window_context, index, children) if "codex" in tool else None
        panes.append((index, name, tool, int(activity) if activity.isascii() and activity.isdigit() else 0,
                      pid, pane_id, job, codex_job))
    windows = []
    codex_usage_jobs = []
    for index, name, tool, activity, pid, pane_id, job, codex_job in panes:
        screen, error = job.result()
        if error:
            windows.append(dict(name=name, tool=tool, model="n/a", context="n/a",
                                state="UNAVAILABLE", error=error, lane_host="",
                                incarnation_start=None))
        else:
            # An agy pane keeps many blank rows under its footer: drop them before taking the last rows.
            shown = screen.rstrip() if (name.startswith(("gemini", "opencode")) or tool in ("agy", "opencode")) else screen
            if name.startswith("opencode") or tool == "opencode":
                # OpenCode 2.x pads its home screen with ~30 blank rows between the prompt box and the version line.
                shown = "\n".join(line for line in shown.splitlines() if line.strip())
            window = classify(name, tool, "\n".join(shown.splitlines()[-16:]))
            window["_sig"] = screen_signature(screen)
            # The lifecycle-hook record (else the agent's own session record) decides
            # working/idle and since when; the screen rules stay for windows without either.
            logged = agent_log_state(name, tool, pid, pane_id)
            if logged:
                window["state"], window["_log_since"], window["_sig"] = logged[0], logged[1], None
            screen_effort = window.pop("screen_effort", None)
            status = status_line_record(pane_id, pid, children)
            if status and status.get("tool") == "claude" and ("claude" in tool or name in CLAUDE_LANES):
                if status.get("model_name"):
                    window["model"] = status["model_name"]
                screen_effort = status.get("effort") or screen_effort
                used, size = status.get("context_used"), status.get("context_size")
                if type(used) is int and type(size) is int and size > 0:
                    window["context"] = f"{round(used / size * 100)}% ({used / 1000:.1f}k/{size / 1000:.1f}k)"
            if codex_job is not None:
                used, path = codex_job.result()
                window["codex_path"] = path
                flag = codex_compact_flag(int(pid), children) if pid.isdigit() else None
                if used is not None:
                    # The window's own -c model_auto_compact_token_limit lowers the line below the default 90 %.
                    window["context"] = context_text(used[0], min(used[1], flag) if flag else used[1], "压缩")
                elif flag and (shown := re.search(r"Context (\d{1,3})% used", screen)):
                    # No token_count event yet (fresh session): the footer percentage is relative to the same line.
                    window["context"] = context_text(int(shown[1]) / 100 * flag, flag, "压缩")
            if ("claude" in tool or name in CLAUDE_LANES) and window.get("context") == "n/a" and pid.isdigit():
                if used := claude_session_context(int(pid), children):
                    # Same form as the status line (all Claude windows here run with a 1M context).
                    window["context"] = f"{round(used / 10000)}% ({round(used / 1000)}k/1.0M)"
            claude_compact_context(window)
            if "claude" in tool or name in CLAUDE_LANES:
                if effort := screen_effort or (claude_effort(int(pid), children) if pid.isdigit() else None):
                    window["model"] = f"{window['model']} {effort}"
            if name.startswith("gemini") or tool == "agy":
                got = gemini_window_context(index, children)
                agy_status = status if status and status.get("tool") == "agy" else None
                effort = None
                if agy_status and agy_status.get("model_name"):
                    window["model"], effort = agy_status["model_name"], agy_status.get("effort")
                elif got and (found := re.search(r"\((Low|Medium|High|Minimal)\)", got[2] or "")):
                    effort = found[1].lower()
                compact = agy_compact_override(int(pid), children) if pid.isdigit() else None
                if got:
                    # The conversation DB holds the context of the turns actually run.
                    window["context"] = context_text(got[0], compact or got[1], "压缩" if compact else "上限")
                elif agy_status and type(agy_status.get("context_size")) is int and agy_status["context_size"] > 0:
                    # AGY_CLI_AUTO_COMPACT_OVERRIDE (set at launch) is the line the window really compacts at.
                    window["context"] = context_text(agy_status.get("context_used") or 0,
                                                     compact or agy_status["context_size"], "压缩" if compact else "上限")
                if effort:
                    window["model"] = f"{window['model']} {effort}"
            if name.startswith(("27b_", "mm_", "opencode")) or "opencode" in tool:
                # A config format this code does not know must leave the window as read from the screen, never stop
                # the whole board.
                for step in (opencode_config_fallback, opencode_compact_context):
                    try:
                        step(window, int(pid) if pid.isdigit() else 0, children)
                    except Exception as exc:
                        print(f"opencode window {name}: {step.__name__}: {exc!r}", file=sys.stderr)
            window["incarnation_start"] = proc_start_epoch(int(pid)) if pid.isdigit() else None
            windows.append(window)
        if "codex" in tool:
            codex_usage_jobs.append(pool.submit(codex_window_usage, index, children))
    # The footer scrape took only windows whose tmux command reads "claude" and whose footer kept the Usage line
    # within its last 6 rows, i.e. mostly idle windows with an old reading. The status files of all Claude panes carry
    # each session's own latest reading; the window name is shown as the source.
    newest = claude_usage_now({pane_id: name for _, name, _, _, _, pane_id, _, _ in panes})
    codex_usage = max((usage for usage in (job.result() for job in codex_usage_jobs) if usage is not None),
                      key=lambda usage: usage.get("sampled_at") or 0, default=None)
    return sorted(windows, key=lambda w: (window_kind(w["name"]), w["name"])), None, newest, codex_usage


def codex_tail_lines(stream):
    start = end = stream.seek(0, os.SEEK_END)
    floor = max(0, end - CODEX_TAIL_LIMIT)
    partial = b""
    seen_newline = False
    while start > floor:
        size = min(128 * 1024, start - floor)
        start -= size
        stream.seek(start)
        parts = (stream.read(size) + partial).split(b"\n")
        partial = parts[0]
        if not seen_newline and len(parts) > 1:
            parts.pop()  # Discard the unfinished last record, including an empty suffix.
            seen_newline = True
        yield from reversed(parts[1:])
    if start == 0 and seen_newline:
        yield partial


def codex_limits(stream):
    for line in codex_tail_lines(stream):
        if b'"rate_limits"' not in line:
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict) or event.get("type") != "event_msg":
            continue
        payload = event.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != "token_count":
            continue
        limits = payload.get("rate_limits")
        if isinstance(limits, dict) and limits.get("limit_id") in (None, "codex"):
            sampled_at = None
            raw_timestamp = event.get("timestamp")
            if isinstance(raw_timestamp, str):
                try:
                    stamp = dt.datetime.fromisoformat(raw_timestamp)
                    if stamp.tzinfo is not None:
                        sampled_at = stamp.timestamp()
                except (ValueError, OverflowError, OSError):
                    pass
            return limits, sampled_at
    return None


def status_line_record(pane_id, pane_pid, children):
    """The record the Claude and agy status-line scripts write on every refresh:
    ~/.local/state/agent-state/status-<pane>.json with model, effort and context from the tool's own status-line data.
    Used only when the agent process it names still runs in this pane."""
    if not pane_id.startswith("%") or not pane_pid.isdigit():
        return None
    try:
        rec = json.loads((Path.home() / ".local/state/agent-state" / f"status-{pane_id[1:]}.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or type(rec.get("pid")) is not int:
        return None
    if rec["pid"] not in descendants(int(pane_pid), children):
        return None
    return rec


def codex_compact_flag(pane_pid, children):
    """Auto-compact limit of a Codex window: -c model_auto_compact_token_limit=N on its command line, else the
    same key in the profile file named by -p NAME (~/.codex/NAME.config.toml), else None."""
    for pid in descendants(pane_pid, children):
        try:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if not args or "codex" not in Path(args[0]).name:
            continue
        for arg in args:
            found = re.fullmatch(r"model_auto_compact_token_limit=(\d+)", arg)
            if found and int(found[1]) > 0:
                return int(found[1])
        profile = args[args.index("-p") + 1] if "-p" in args[:-1] else None
        if profile and re.fullmatch(r"[\w.-]+", profile):
            try:
                import tomllib
                limit = tomllib.loads((Path.home() / ".codex" / f"{profile}.config.toml").read_text()).get(
                    "model_auto_compact_token_limit")
            except (OSError, ValueError):
                limit = None
            if type(limit) is int and limit > 0:
                return limit
    return None


def codex_context_used(stream):
    # Last token_count event: context used = last-turn input tokens / model_context_window.
    for line in codex_tail_lines(stream):
        if b'"token_count"' not in line:
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict) or event.get("type") != "event_msg":
            continue
        payload = event.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != "token_count":
            continue
        info = payload.get("info")
        if not isinstance(info, dict):
            continue
        last = info.get("last_token_usage")
        window = info.get("model_context_window")
        if isinstance(last, dict) and type(window) is int and window > 0:
            input_tokens = last.get("input_tokens")
            if type(input_tokens) is int and input_tokens >= 0:
                # Codex auto-compacts at 90% of the full window; model_context_window reports 95% of it (observed:
                # 258,400 -> compaction near 244.8K; 475,000 -> 450K).
                return input_tokens, window * 0.90 / 0.95
    return None


def proc_children():
    children = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", encoding="ascii", errors="replace") as stream:
                parts = stream.read().split()
            children.setdefault(int(parts[3]), []).append(int(parts[0]))
        except (OSError, IndexError, ValueError):
            continue
    return children


def find_rollout_for_pid(pane_pid, children):
    # The pane pid and every descendant, then the first rollout file any of them holds open.
    pids, stack = {pane_pid}, [pane_pid]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in pids:
                pids.add(child)
                stack.append(child)
    # A Codex process can hold several rollouts open; the current session is the one written last.
    found = set()
    for pid in sorted(pids):
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            if ".codex/sessions/" in target and "rollout-" in target and target.endswith(".jsonl"):
                found.add(target)
    def written(path):
        try:
            return os.stat(path).st_mtime
        except OSError:
            return -1.0
    return max(found, key=written) if found else None


def find_resumed_rollout(pane_pid, children):
    """`codex resume --remote <socket> <thread id>`: the app-server daemon holds the rollout,
    so locate it by the thread id on the window's own command line (newest matching file)."""
    pids, stack = {pane_pid}, [pane_pid]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in pids:
                pids.add(child)
                stack.append(child)
    for pid in sorted(pids):
        try:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        words = [a.decode(errors="replace") for a in args]
        if "resume" not in words:
            continue
        ids = [w for w in words if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", w)]
        if len(ids) != 1:
            continue
        matches = list((Path.home() / ".codex/sessions").glob(f"*/*/*/rollout-*-{ids[0]}*.jsonl"))
        if matches:
            return str(max(matches, key=lambda p: p.stat().st_mtime))
    return None


def codex_window_context(index, children):
    stdout, error = command(["tmux", "display-message", "-p", "-t", f"{TMUX_SESSION}:{index}", "#{pane_pid}"],
                            timeout=USAGE_TIMEOUT)
    if error or not stdout.strip().isdigit():
        return None
    path = find_rollout_for_pid(int(stdout.strip()), children) or find_resumed_rollout(int(stdout.strip()), children)
    if path is None:
        return (None, None)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return (None, path)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            return (None, path)
        used = codex_context_used(stream)
    return (used, path) if used is not None else (None, path)


def context_text(used, limit, kind):
    """Uniform context text: 'P% (used/limit kind)', kind = 压缩 (auto-compact line) or 上限 (model window)."""
    def short(n):
        return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.1f}k"
    return f"{used / limit * 100:.0f}% ({short(used)}/{short(limit)} {kind})"


def descendants(pid, children):
    seen, stack = [pid], [pid]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in seen:
                seen.append(child)
                stack.append(child)
    return seen


def claude_effort(pane_pid, children):
    """Effort of the latest reply in the Claude session transcript; else the --effort start flag."""
    for pid in descendants(pane_pid, children):
        try:
            if Path(f"/proc/{pid}/comm").read_text().strip() != "claude":
                continue
            args = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        flag = args[args.index("--effort") + 1] if "--effort" in args[:-1] else None
        try:
            session = json.loads((Path.home() / f".claude/sessions/{pid}.json").read_text()).get("sessionId")
            found = list((Path.home() / ".claude/projects").glob(f"*/{session}.jsonl")) if session else []
            if found:
                with open(found[0], "rb") as stream:
                    stream.seek(max(0, stream.seek(0, os.SEEK_END) - 512 * 1024))
                    # A reply records "effort"; a later /effort command only leaves its confirmation line.
                    hits = re.findall(rb'"effort":"([a-z]+)"|Set effort level to ([a-z]+)', stream.read())
                if hits:
                    return (hits[-1][0] or hits[-1][1]).decode()
        except (OSError, ValueError):
            pass
        return flag
    return None


def agy_compact_override(pane_pid, children):
    """Auto-compact line of an agy window, set at launch in AGY_CLI_AUTO_COMPACT_OVERRIDE (for example 300K), else None."""
    for pid in descendants(pane_pid, children):
        try:
            env = Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        for item in env:
            found = re.fullmatch(r"AGY_CLI_AUTO_COMPACT_OVERRIDE=(\d+(?:\.\d+)?)([KkMm]?)", item)
            if found:
                return int(float(found[1]) * {"": 1, "k": 1000, "m": 1000000}[found[2].lower()])
    return None


def opencode_config_fallback(window, pane_pid, children):
    """A fresh OpenCode session (home screen) prints no token count, and OpenCode 1.x also no footer model: take
    the model name from the lane's OPENCODE_CONFIG (a "provider/key" string in 1.x) and show 0 used."""
    if window.get("model") in (None, "", "n/a"):
        for pid in descendants(pane_pid, children):
            try:
                env = dict(item.split("=", 1) for item in
                           Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace").split("\0") if "=" in item)
                config = json.loads(Path(env["OPENCODE_CONFIG"]).read_text())
                prov, key = config["model"].split("/", 1)
                name = config["provider"][prov]["models"][key]["name"]
            except (OSError, KeyError, ValueError, AttributeError):
                continue
            found = re.search(r"((?:Qwen|GLM|DeepSeek|MiniMax|Gemma)[\w.\-]*(?:\s+[0-9][\w.\-]*)?)", name, re.I)
            if found:
                window["model"] = found[1]
            break
    if window.get("model") not in (None, "", "n/a") and window.get("context") in (None, "", "n/a") \
            and window.get("state") != "WORKING":
        window["context"] = "0.0K (0%)"
    # OpenCode 2.x prints "14.5K (9%)": add the model's limit.context from the lane config so the page can draw it.
    shown = re.fullmatch(r"([\d.]+)([KkMm]) \((\d+)%\)", window.get("context") or "")
    if shown:
        for pid in descendants(pane_pid, children):
            try:
                env = dict(item.split("=", 1) for item in
                           Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace").split("\0") if "=" in item)
                config = json.loads(Path(env["OPENCODE_CONFIG"]).read_text())
                chosen = config["model"]
                spec = None
                if isinstance(chosen, str) and "/" in chosen:
                    # A "provider/key" string (OpenCode 1.x style) with the models under "providers" or "provider".
                    prov_name, model_key = chosen.split("/", 1)
                    spec = (((config.get("providers") or config.get("provider") or {}).get(prov_name) or {})
                            .get("models") or {}).get(model_key)
                    if not (isinstance(spec, dict) and (spec.get("limit") or {}).get("context")):
                        continue
                elif isinstance(chosen, dict):
                    spec = config["providers"][chosen["providerID"]]["models"][chosen["model"]] \
                        if chosen["providerID"] in (config.get("providers") or {}) else None
                if spec is None:
                    spec = next(m for p in config["providers"].values() for k, m in p.get("models", {}).items()
                                if k == chosen["model"] and (m.get("limit") or {}).get("context"))
                limit, compact = spec["limit"]["context"], spec["limit"].get("input")
            except (OSError, KeyError, ValueError, TypeError, StopIteration):
                continue
            used = float(shown[1]) * (1e6 if shown[2] in "Mm" else 1e3)
            # The footer percentage is used / limit.context; OpenCode compacts at limit.input (the "压缩线" in its sidebar).
            if limit and abs(used / limit * 100 - int(shown[3])) <= 1.5:
                window["context"] = context_text(used, compact, "压缩") if compact else context_text(used, limit, "上限")
            break


def opencode_compact_context(window, pane_pid, children):
    """OpenCode compacts at limit.input - min(20000, output limit) (else context - output); limits from the
    lane's OPENCODE_CONFIG, model matched by the footer name (rule read from the opencode 1.18 binary)."""
    match = re.match(r"([\d.]+)([KkMm])", window.get("context", ""))
    if not match:
        return
    used = float(match[1]) * (1e6 if match[2] in "Mm" else 1e3)
    for pid in descendants(pane_pid, children):
        try:
            env = dict(item.split("=", 1) for item in
                       Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace").split("\0") if "=" in item)
        except OSError:
            continue
        if "OPENCODE_CONFIG" not in env:
            continue
        try:
            config = json.loads(Path(env["OPENCODE_CONFIG"]).read_text())
        except (OSError, ValueError):
            return
        models = {f"{prov}/{key}": spec for prov, body in (config.get("provider") or {}).items()
                  for key, spec in (body.get("models") or {}).items() if isinstance(spec, dict)}
        # The footer percentage is used / limit.context: pick the model whose window reproduces it.
        shown = re.search(r"\((\d+)%\)", window["context"])
        fits = [m for m in models.values() if (m.get("limit") or {}).get("context") and shown
                and abs(used / m["limit"]["context"] * 100 - int(shown[1])) <= 1]
        chosen = config.get("model") if isinstance(config.get("model"), str) else ""  # OpenCode 2.x: a dict, not a name
        spec = models.get(chosen) if models.get(chosen) in fits else (fits[0] if fits else None)
        limit = (spec or {}).get("limit") or {}
        context, output, inputs = limit.get("context"), limit.get("output") or 0, limit.get("input")
        if not context:
            return
        line = inputs - min(20000, output) if inputs else context - output
        if line > 0:
            window["context"] = context_text(used, line, "压缩")
        return


def codex_rollout_used(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            return None
        return codex_context_used(stream)


def codex_window_usage(index, children):
    # The weekly rate-limit event from the rollout file the codex pane has open.
    stdout, error = command(["tmux", "display-message", "-p", "-t", f"{TMUX_SESSION}:{index}", "#{pane_pid}"],
                            timeout=USAGE_TIMEOUT)
    if error or not stdout.strip().isdigit():
        return None
    path = find_rollout_for_pid(int(stdout.strip()), children)
    if path is None:
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            return None
        quota = codex_limits(stream)
    if quota is None:
        return None
    limits, sampled_at = quota
    periods = {}
    for slot in ("primary", "secondary"):
        item = limits.get(slot)
        if not isinstance(item, dict):
            continue
        minutes, percent, reset = (item.get(key) for key in ("window_minutes", "used_percent", "resets_at"))
        if (type(minutes) is int and minutes == 10080
                and type(percent) in (int, float) and 0 <= percent <= 100
                and type(reset) is int and 0 < reset < 253402214400):
            periods[str(minutes)] = dict(percent=percent, reset=reset)
    if not periods:
        return None
    return dict(periods=periods, sampled_at=sampled_at)


def pb_read_varint(data, pos):
    result, shift = 0, 0
    while pos < len(data):
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
    return None, pos


def pb_parse(data):
    # field_number -> list of (wire_type, value); stops at the first malformed tag.
    fields, pos = {}, 0
    while pos < len(data):
        tag, pos = pb_read_varint(data, pos)
        if tag is None or tag < 1:
            break
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value, pos = pb_read_varint(data, pos)
        elif wire == 1:
            value, pos = data[pos:pos + 8], pos + 8
        elif wire == 2:
            length, pos = pb_read_varint(data, pos)
            if length is None or length < 0 or pos + length > len(data):
                break
            value, pos = data[pos:pos + length], pos + length
        elif wire == 5:
            value, pos = data[pos:pos + 4], pos + 4
        else:
            break
        if value is not None:
            fields.setdefault(number, []).append((wire, value))
    return fields


def pb_get_path(data, path):
    # Walk nested messages; return the raw value of the last field in the path.
    current = data
    for number in path[:-1]:
        entries = pb_parse(current).get(number)
        if not entries or entries[0][0] != 2:
            return None
        current = entries[0][1]
    entries = pb_parse(current).get(path[-1])
    return entries[0][1] if entries else None


def find_gemini_db(pane_pid, children):
    # The Antigravity conversation DB the window's agy process has open.
    pids, stack = {pane_pid}, [pane_pid]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in pids:
                pids.add(child)
                stack.append(child)
    # An idle agy holds only its presence lock, presence/<conversation id>.lock; the
    # conversation DB of that id is conversations/<id>.db.
    presence = None
    for pid in sorted(pids):
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            if ".gemini/antigravity-cli/conversations/" in target and target.endswith(".db"):
                return target
            held = re.search(r"\.gemini/antigravity-cli/presence/([0-9a-f-]{36})\.lock$", target)
            if held and presence is None:
                db = Path(target).parent.parent / "conversations" / f"{held[1]}.db"
                if db.is_file():
                    presence = str(db)
    return presence


def gemini_window_context(index, children):
    """Antigravity context used: gen_metadata field 1.9.10 holds {1: tokens in context, 4: window} (checked: the
    per-category breakdown in 1.9.10.3 sums to field 1). The agy process keeps the DB open only while working, so an
    idle window falls back to the newest conversation DB."""
    stdout, error = command(["tmux", "display-message", "-p", "-t", f"{TMUX_SESSION}:{index}", "#{pane_pid}"],
                            timeout=USAGE_TIMEOUT)
    if error or not stdout.strip().isdigit():
        return None
    # Each window remembers the DB its agy process last held open (keyed by window and pane
    # process), so two idle windows no longer both fall back to the newest DB of either.
    key = f"{index}:{stdout.strip()}"
    memory = Path.home() / ".cache" / "resboard_agy" / "window_db.json"
    try:
        known = json.loads(memory.read_text(encoding="utf-8"))
        if not isinstance(known, dict):
            known = {}
    except (OSError, ValueError):
        known = {}
    path = find_gemini_db(int(stdout.strip()), children)
    if path is not None and known.get(key) != path:
        known = {k: v for k, v in known.items() if k.split(":")[0] != str(index)}
        known[key] = path
        try:
            memory.parent.mkdir(parents=True, exist_ok=True)
            spare = memory.with_suffix(f".{os.getpid()}.tmp")
            spare.write_text(json.dumps(known), encoding="utf-8")
            os.replace(spare, memory)
        except OSError:
            pass
    if path is None:
        path = known.get(key)
        if path is None or not os.path.isfile(path):
            return None
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = connection.execute(
                "SELECT data FROM gen_metadata ORDER BY rowid DESC LIMIT 1").fetchone()
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return None
    if not row or not isinstance(row[0], (bytes, bytearray)):
        return None
    nested = pb_get_path(bytes(row[0]), [1, 9, 10])
    if not isinstance(nested, (bytes, bytearray)):
        return None
    fields = pb_parse(nested)
    used = next((v for w, v in fields.get(1, []) if w == 0), None)
    window = next((v for w, v in fields.get(4, []) if w == 0), None)
    if type(used) is not int or type(window) is not int or window <= 0:
        return None
    label = pb_get_path(bytes(row[0]), [1, 21])
    return used, window, label.decode(errors="replace") if isinstance(label, (bytes, bytearray)) else None


def blocks(stdout):
    result = {}
    name = None
    for line in stdout.splitlines():
        if line.startswith("@@ END ") and name is not None:
            message = "\n".join(lines)
            result[name] = (message, None) if line[7:] == "0" else ("", f"exit {line[7:]}: {why(message)}")
            name = None
        elif line.startswith("@@ "):
            name = line[3:]
            lines = []
        elif name is not None:
            lines.append(line)
    return result


def gpu_count(text):
    return sum(int(item) for item in re.findall(r"(?:^|,)gpu(?::[^:,()]+)?:(\d+)(?=[,(]|$)", text))


def gpu_models(text):
    """Typed Slurm GRES only. Keep a real :0 distinct from a missing reading."""
    counts = {}
    for term in re.sub(r"\([^()]*\)", "", text).split(","):
        if not term.startswith("gpu"):
            continue
        match = re.fullmatch(r"gpu:([a-zA-Z0-9_.-]+):(\d+)", term)
        if not match:
            return None
        model, count = match.groups()
        counts[model] = counts.get(model, 0) + int(count)
    return counts or None


# Nominal memory of GPU models in GB. The constraint for a 24 GB M40 or L4 is 23; it is not its nominal capacity. New
# models stay unverified.
NOMINAL_VRAM_GB = {"1080_ti": 11, "2080_ti": 11, "a16": 16, "a4000": 16,
                   "a40": 48, "h100": 80, "h200_nvl": 143, "l4": 24, "l40s": 48,
                   "m40": 24, "rtx_8000": 48, "titan_x": 12}


def nominal_vram(model, features, homogeneous):
    tags = set(features.split(","))
    if model in {"a100", "v100"}:
        variants = [gb for gb in ((40, 80) if model == "a100" else (16, 32))
                    if f"{model}-{gb}g" in tags]
        if not homogeneous or len(variants) != 1:
            return None
        nominal = variants[0]
    else:
        nominal = NOMINAL_VRAM_GB.get(model)
    # Contradictory or changed inventory must not silently use the old label.
    advertised = [int(tag[4:]) for tag in tags if re.fullmatch(r"vram\d+", tag)]
    expected = 23 if model in {"m40", "l4"} else nominal
    return nominal if homogeneous and advertised and max(advertised) == expected else None


def cluster_whole_gpu_summary(raw, error, only=None):
    """Five partition node union (or the nodes in `only`), retaining only calibrated whole-card capacity."""
    missing = [None] * 5
    if error or not raw.strip():
        return missing
    nodes = {}
    for line in raw.splitlines():
        fields = tuple(field.strip() for field in line.split("|"))
        if len(fields) != 5 or not all(fields) or (fields[0] in nodes and nodes[fields[0]] != fields):
            return missing
        nodes[fields[0]] = fields
    if only is not None:
        nodes = {name: fields for name, fields in nodes.items() if name in only}
    total = idle = covered = total_gb = idle_gb = 0
    idle_known = True
    covered_idle_known = True
    for _, configured, allocated, features, state in nodes.values():
        inventory = gpu_models(configured)
        if inventory is None:
            return missing
        usage = gpu_models(allocated)
        eligible = bool(re.fullmatch(r"(?:idle|mix|alloc)-?", state))
        valid_usage = usage is not None and all(m in inventory and n <= inventory[m] for m, n in usage.items())
        for model, count in inventory.items():
            if re.search(r"(?:^|[_.-])(?:mig(?:[_.-]|$)|\d+g\.\d+gb(?:$|[_.-]))", model, re.I):
                continue
            total += count
            free = count - usage[model] if eligible and valid_usage and model in usage else 0
            unknown = eligible and (not valid_usage or model not in usage)
            idle_known &= not unknown
            idle += free
            nominal = nominal_vram(model, features, len(inventory) == 1)
            if nominal is not None:
                covered += count
                total_gb += count * nominal
                idle_gb += free * nominal
                covered_idle_known &= not unknown
    return [idle if idle_known else None, total,
            idle_gb if covered and covered_idle_known else None,
            total_gb if covered else None, covered]


def cluster_parts(groups):
    parts = {}
    gres, gres_error = groups.get("gres", ("", "missing GRES-use section"))
    used = {}
    for line in gres.splitlines():
        full = line.split("|")
        fields = [full[0], full[2]] if len(full) == 5 else line.split(maxsplit=1)
        if len(fields) == 2:
            used[fields[0]] = gpu_count(fields[1])
    gpu_sections = [groups.get(f"part:{part}", ("", f"missing {part} data")) for part in X86_GPU_PARTS]
    gpu_union = ("\n".join(data for data, _ in gpu_sections),
                 next((error for _, error in gpu_sections if error), None))
    for name in (*PARTS, "gpu-combined"):
        data, error = (gpu_union if name == "gpu-combined"
                       else groups.get(f"part:{name}", ("", "missing partition section")))
        if error:
            parts[name] = {"error": error}
            continue
        cpus = [0] * 4
        memory_used = memory_free = mem_known = 0
        features = {}
        gpu_unknown = False
        gpu_free = gpu_total = 0
        nodes = set()
        for line in data.splitlines():
            f = line.split("|")
            if len(f) != 7 or not re.fullmatch(r"\d+/\d+/\d+/\d+", f[1]) or f[0] in nodes:
                continue
            node, count, free, total, tags, hardware, state = f
            nodes.add(node)
            cpus = [a + int(b) for a, b in zip(cpus, count.split("/"))]
            if free.isdecimal() and total.isdecimal():
                memory_free += int(free)
                memory_used += max(0, int(total) - int(free))
                mem_known += 1
            if name not in GPU_NAMES:
                continue
            gpus = gpu_count(hardware)
            if not gpus:
                continue
            if node not in used:
                gpu_unknown = True
            # Down/drained/reserved/unresponsive nodes do not contribute idle devices.
            eligible = bool(re.fullmatch(r"(?:idle|mix|alloc)-?", state))
            idle = max(0, gpus - used.get(node, gpus)) if eligible else 0
            gpu_free += idle
            gpu_total += gpus
            for label in re.findall(r"(?:^|,)(vram\d+)(?=,|$)", tags) or ["unclassified"]:
                bucket = features.setdefault(label, {"idle": 0, "total": 0})
                bucket["total"] += gpus
                bucket["idle"] += idle
        if data.strip() and not nodes:
            parts[name] = {"error": "unrecognized sinfo data"}
            continue
        parts[name] = dict(cpu=cpus, memory_mib=[memory_used, memory_free] if mem_known or not nodes else None,
                           memory_missing=len(nodes) - mem_known, gpu=features,
                           gpu_cards=[gpu_free, gpu_total],
                            gpu_error=(gres_error or "missing per-node GPU usage") if
                            name in GPU_NAMES and (gres_error or gpu_unknown) else None)
        if name in GPU_PARTS:
            parts[name]["gpu_vram"] = cluster_whole_gpu_summary(gres, gres_error, only=nodes)
    return parts


# Queue outlook per partition. Reference job: CPU partitions 1 core, 4 GB; GPU partitions 1 card with vram >= 23 GB, 4
# cores, 16 GB. A new normal-QOS job scores partition 5000 + job size 100 + 500 x our FairShare (age 0).
SCHED_REF_CPU_MIB, SCHED_REF_GPU_MIB, SCHED_REF_GPU_CORES, SCHED_REF_VRAM = 4096, 16384, 4, 23


def cluster_usage(g):
    """Cores and memory in use: every user of our group, and the whole cluster. None = not read."""
    out = {"group": None, "cluster": None}
    text, error = g.get("groupuse", ("", "missing"))
    if not error:
        users = {}
        for line in text.splitlines():
            user, _, tres = line.partition("|")
            cpu, mem = re.search(r"(?:^|,)cpu=(\d+)", tres), re.search(r"(?:^|,)mem=([0-9.]+)([KMGT]?)", tres)
            if user.strip() and cpu:
                u = users.setdefault(user.strip()[:40], [0, 0])
                u[0] += int(cpu[1])
                u[1] += int(float(mem[1]) * 1024 ** ("KMGT".find(mem[2] or "M") + 1)) if mem else 0
        out["group"] = users
    text, error = g.get("clusteruse", ("", "missing"))
    nodes = {}
    for line in text.splitlines() if not error else ():
        f = [x.strip() for x in line.split("|")]
        cpu = re.fullmatch(r"(\d+)/\d+/\d+/(\d+)", f[1]) if len(f) == 4 else None
        if cpu and f[2].isdecimal() and f[3].isdecimal():
            nodes[f[0]] = (int(cpu[1]), int(cpu[2]), int(f[3]) * 2 ** 20, int(f[2]) * 2 ** 20)
    if nodes:
        out["cluster"] = [sum(x) for x in zip(*nodes.values())]
    return out


def cluster_sched(g, now, jobs, pending):
    share, share_error = g.get("share", ("", "missing sshare section"))
    fairshare = level = None
    for line in share.splitlines():
        f = line.split("|")
        if len(f) != 3:
            continue
        if not f[0] and level is None:
            level = float(f[2]) if re.fullmatch(r"[0-9.]+", f[2]) else None
        elif os.environ.get("CLUSTER_USER", CLUSTER_USER) in (f[0], f[0].split("_")[0]) and re.fullmatch(r"[0-9.]+", f[1]):
            fairshare = float(f[1])
    score = 5000 + 100 + round(500 * fairshare) if fairshare is not None else None
    prio, prio_error = g.get("sprio", ("", "missing sprio section"))
    queued, ahead = {}, {}
    if not prio_error:
        for line in prio.splitlines():
            f = line.split("|")
            if len(f) != 2 or not f[1].strip().isdecimal():
                continue
            part = f[0].strip()
            queued[part] = queued.get(part, 0) + 1
            if score is not None and int(f[1]) >= score:
                ahead[part] = ahead.get(part, 0) + 1
    starts, starts_error = g.get("starts", ("", "missing sacct starts section"))
    waits = {}
    if not starts_error:
        for line in starts.splitlines():
            f = line.split("|")
            if len(f) != 5 or not f[3].isdecimal():
                continue
            began, eligible = parse_timestamp(f[2]), parse_timestamp(f[1])
            if began is None or eligible is None or not 0 <= now.timestamp() - began <= 3600:
                continue
            cards = re.search(r"gres/gpu=(\d+)", f[4])
            cards = int(cards[1]) if cards else 0
            for part in f[0].split(","):
                if part in GPU_PARTS and cards != 1 or part not in GPU_PARTS and (cards or int(f[3]) > 8):
                    continue
                waits.setdefault(part, []).append(max(0.0, began - eligible) / 60)
    gres = {}
    for line in g.get("gres", ("", None))[0].splitlines():
        f = [x.strip() for x in line.split("|")]
        if len(f) == 5:
            gres[f[0]] = f
    rows = []
    for part in PARTS:
        data, error = g.get(f"part:{part}", ("", "missing"))
        fits = False
        for line in ("" if error else data).splitlines():
            f = line.split("|")
            if len(f) != 7 or not re.fullmatch(r"\d+/\d+/\d+/\d+", f[1]) or not f[2].isdecimal():
                continue
            if not re.fullmatch(r"(?:idle|mix)-?", f[6]):
                continue
            idle_cores, free_mib = int(f[1].split("/")[1]), int(f[2])
            if part not in GPU_PARTS:
                fits |= idle_cores >= 1 and free_mib >= SCHED_REF_CPU_MIB
                continue
            node = gres.get(f[0])
            if not node or idle_cores < SCHED_REF_GPU_CORES or free_mib < SCHED_REF_GPU_MIB:
                continue
            vram = [int(t[4:]) for t in node[3].split(",") if re.fullmatch(r"vram\d+", t)]
            fits |= bool(vram) and max(vram) >= SCHED_REF_VRAM and gpu_count(node[1]) > gpu_count(node[2])
        n_ahead = ahead.get(part, 0) if score is not None and not prio_error else None
        sample = sorted(waits.get(part, [])) if not starts_error else None
        now_start = None if error or n_ahead is None else bool(fits and n_ahead == 0)
        p90 = sample[max(0, -(-len(sample) * 9 // 10) - 1)] if sample else None
        rows.append(dict(part=part, queued=queued.get(part, 0) if not prio_error else None, ahead=n_ahead,
                         n=len(sample) if sample is not None else None,
                         p90=round(p90, 1) if p90 is not None else None, now=now_start,
                         reliable=bool(sample) and len(sample) >= 10))
    shortq, short_error = g.get("shortq", ("", "missing"))
    running = sum(1 for j in jobs if j["state"] == "RUNNING")
    oldest = pending[0]["wait"] if pending and pending[0]["wait"] is not None else None
    return dict(rows=rows, running=running, pending=len(pending),
                oldest_min=round(oldest / 60, 1) if oldest is not None else None,
                short_used=None if short_error else len([x for x in shortq.splitlines() if x.strip()]),
                fairshare=fairshare, level=level, score=score,
                error=share_error or prio_error or starts_error)


def cluster_data(raw, error, sim, now):
    if error:
        return {"error": error}
    g = blocks(raw)
    parts = cluster_parts(g)
    queue, queue_error = g.get("queue", ("", "missing squeue section"))
    jobs, states = [], {}
    for line in queue.splitlines():
        f = line.split("|", 9)
        if len(f) not in (8, 9, 10):
            continue
        jid, partitions, name, state, used, lim, reason, submit = f[:8]
        cores = f[8] if len(f) >= 9 and f[8].isdecimal() else "-"
        dep = f[9] if len(f) == 10 and f[9] not in ("", "(null)") else None
        if not state or not jid:
            continue
        states[state] = states.get(state, 0) + 1
        submitted = parse_timestamp(submit, now)
        wait = max(0, int(now.timestamp() - submitted)) if submitted is not None and state == "PENDING" else None
        used_s, lim_s = seconds(used), seconds(lim)
        pct = 100 * used_s / lim_s if state == "RUNNING" and used_s is not None and lim_s else None
        jobs.append(dict(id=jid, partitions=[p.rstrip("*") for p in partitions.split(",")], name=name, state=state,
                         elapsed=used, limit=lim, reason=reason, wait=wait, pct=pct, cores=cores, dep=dep))
    names = {}
    for j in jobs:
        names.setdefault(j["id"].split("_")[0], j["name"])
    for j in jobs:
        j["dep_text"] = dep_text(j["dep"], names) if j["state"] == "PENDING" and is_dependency(j["reason"]) else None
        j["wait_text"] = (j["dep_text"] or reason_zh(j["reason"])) if j["state"] == "PENDING" else None
    if queue.strip() and not jobs and not queue_error:
        queue_error = "unrecognized squeue data"
    pending = sorted((j for j in jobs if j["state"] == "PENDING"),
                     key=lambda j: -(j["wait"] if j["wait"] is not None else -1))
    near = [j for j in jobs if j["pct"] is not None and j["pct"] >= 85]
    accounting, accounting_error = g.get("accounting", ("", "missing sacct section"))
    failures, cancelled, finished = [], [], []
    for line in accounting.splitlines():
        f = line.split("|")
        if len(f) < 5:
            continue
        jid, name, state, used, end = f[:5]
        # "CANCELLED by 12345": the uid that cancelled (status notes); a plain "CANCELLED" records nobody.
        by = re.fullmatch(r"CANCELLED by (\d+)", state.strip())
        by = by[1] if by else None
        state = state.split()[0].rstrip("+") if state else ""
        ended = parse_timestamp(end)
        if state == "COMPLETED" and ended is not None and now.timestamp() - 86400 <= ended <= now.timestamp():
            finished.append(dict(id=jid, name=name, state=state, elapsed=used))
        if state in FAIL_STATES and ended is not None and now.timestamp() - 86400 <= ended <= now.timestamp():
            # A cancellation is our own scancel (e.g. the slower copy of a dual-track row), not a failure.
            extra = dict(ended_at=ended, cancelled_by=by,
                         exit=f[5] if len(f) > 5 and f[5] else None,
                         limit=f[6] if len(f) > 6 and f[6] else None,
                         reqmem=f[7] if len(f) > 7 and f[7] else None,
                         partition=f[8] if len(f) > 8 and f[8] else None)
            (cancelled if state == "CANCELLED" else failures).append(dict(id=jid, name=name, state=state, elapsed=used, **extra))
    completed, array_all = {}, {}
    array_done, array_error = g.get("array_done", ("", None))
    for line in array_done.splitlines():
        f = line.split("|")
        match = re.fullmatch(r"(\d+)_([0-9]+)", f[0])
        if match:
            array_all.setdefault(match[1], set()).add(match[2])
        if match and len(f) > 1 and f[1] == "COMPLETED":
            completed.setdefault(match[1], set()).add(match[2])
    disk, disk_error = g.get("work", ("", "missing df section"))
    fields = disk.splitlines()[-1].split() if disk.strip() else ()
    space = [int(fields[2]), int(fields[3])] if len(fields) >= 4 and all(x.isdecimal() for x in fields[2:4]) else None
    gpu_summary = cluster_whole_gpu_summary(*g.get("gres", ("", "unavailable")))
    by_id, real = {j["id"]: j for j in jobs}, {}
    for line in g.get("jobres", ("", None))[0].splitlines():
        f = line.split("|")
        if len(f) == 7 and f[0] in by_id:
            by_id[f[0]].update(node=f[2] or None, mem_req=f[3] or None, script=f[5][:300] or None, workdir=f[6][:300] or None)
            # Simulation or script, as for the local machines.
            by_id[f[0]]["kind"] = job_kind("", " ".join(x for x in (by_id[f[0]].get("name"), f[5], f[6]) if x), [(sim or {}).get(f[0])])
            real[f[1]] = f[0]
    for line in g.get("jobmem", ("", None))[0].splitlines():
        f = line.split("|")
        if len(f) >= 2 and (m := re.fullmatch(r"([0-9.]+)([KMGT]?)", f[1].strip())):
            base = real.get(f[0].split(".")[0])
            if base in by_id:
                used = float(m[1]) * 1024 ** "_KMGT".find(m[2] or "_")
                by_id[base]["mem_used"] = max(by_id[base].get("mem_used") or 0, int(used))
    bodies, answered = {}, {}
    for line in g.get("progress", ("", None))[0].splitlines():
        k, _, body = line.partition(" ")
        into = answered if k == "PA" else bodies
        if k in ("PA", "PG"):
            k, _, body = body.partition(" ")
        into.setdefault(k, []).append(body)
    bodies.update(answered)  # a file named by an answer wins
    for k, found in bodies.items():
        if k in by_id:
            by_id[k]["pfile"] = progress_files(found, k, None, now)
    for line in g.get("jobcpus", ("", None))[0].splitlines():
        k, _, cids = line.partition(" ")
        if k in by_id and cids.strip():
            by_id[k]["cpu_ids"] = cids.strip()[:80]
    sched = cluster_sched(g, now, jobs, pending)
    my_uid = (g.get("myuid", ("", None))[0] or "").strip()
    return dict(parts=parts, usage=cluster_usage(g), gpu_summary=gpu_summary, sched=sched, jobs=jobs, states=states, pending=pending, near=near, failures=failures, cancelled=cancelled, finished=finished,
                my_uid=my_uid if my_uid.isdecimal() else None,
                queue_error=queue_error, accounting_error=accounting_error, array_error=array_error,
                completed={k: len(v) for k, v in completed.items()}, completed_ids={k: sorted(v) for k, v in array_all.items()}, work=space,
                disk_error=disk_error or ("unrecognized df data" if space is None else None))


def core_set(spec):
    cores = set()
    for term in spec.split(","):
        bounds = term.strip().split("-", 1)
        if not bounds or not all(x.isdecimal() and len(x) <= 4 for x in bounds):
            continue
        first, last = int(bounds[0]), int(bounds[-1])
        cores.update(range(first, last + 1))
    return cores


def compact_cores(cores):
    blocks = []
    for n in sorted(cores):
        if blocks and n == blocks[-1][-1] + 1:
            blocks[-1][-1] = n
        else:
            blocks.append([n, n])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in blocks) or "-"


# The llama-server of each local-model lane, reached through local ports (control.model_ports). Only /props is read:
# it reports is_sleeping without queueing a task, so it neither wakes the server nor resets its idle clock. /slots
# queues a task and must not be polled.


def lane_cards(host, lane):
    # The card(s) a lane's server runs on: by the measured process-to-card map when the host has one (the server),
    # else by the same number (the WSL host: one server per card, CUDA order = nvidia-smi).
    cards = (host or {}).get("gpu", []) if isinstance(host, dict) else []
    if any("lane" in card for card in cards):
        return [card for card in cards if card.get("lane") == lane]
    return [card for card in cards if str(card["id"]) == lane]


def lane_sleep(local):
    import urllib.request

    def props(port):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/props", timeout=2) as reply:
                return json.loads(reply.read(1 << 20))
        except Exception:
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(LANE_PORTS)) as pool:
        replies = list(pool.map(props, LANE_PORTS))
    for reply in replies:
        if not isinstance(reply, dict) or not isinstance(reply.get("is_sleeping"), bool):
            continue
        match = re.fullmatch(T(r"qwen[\w.-]*-(@SERVER@|@WSLHOST@)-([0-9])"), str(reply.get("model_alias")))
        host = local.get(match[1]) if match else None
        for card in lane_cards(host, match[2]) if match else []:
            card["sleeping"] = reply["is_sleeping"]


def local_data(raw, error, name):
    if error:
        return {"error": error}
    d = dict(cpu=None, load=None, busy=None, memory=None, disks={}, disk_errors={}, md_sync={},
             gpu=[], gpu_error=None, procs=[], jobs_raw=[])
    busy, amd, util, pidgpu, gpuother = [], {}, {}, {}, {}
    for line in raw.splitlines():
        kind, _, value = line.partition(" ")
        fields = value.split()
        if kind == "NPROC" and value.isdecimal():
            d["cpu"] = int(value)
        elif kind == "LOAD" and len(fields) == 2:
            d["load"] = fields
        elif kind == "MEM" and len(fields) == 3 and all(x.isdecimal() for x in fields):
            d["memory"] = [int(fields[1]), int(fields[2])]
            d["memory_total"] = int(fields[0])
        elif kind == "BUSY" and value.isdecimal():
            busy.append(int(value))
        elif kind == "CPU_SAMPLE" and value == "OK":
            d["busy"] = sorted(set(busy))
        elif kind == "DISK" and len(fields) == 3 and all(x.isdecimal() for x in fields[1:]):
            d["disks"][fields[0]] = [int(fields[1]), int(fields[2])]
        elif kind == "MDSYNC" and len(fields) == 3 and re.fullmatch(r"[0-9.]+", fields[1]):
            d["md_sync"][fields[0]] = [float(fields[1]),
                                       float(fields[2]) if re.fullmatch(r"[0-9.]+", fields[2]) else None]
        elif kind == "DISKERR" and len(fields) >= 2:
            d["disk_errors"][fields[0]] = " ".join(fields[1:])
        elif kind == "NVIDIA":
            f = [word.strip() for word in value.split(",")]
            if len(f) == 3 and all(x.isdecimal() for x in f):
                d["gpu"].append(dict(id=f[0], used=int(f[1]) * 2**20, total=int(f[2]) * 2**20))
        elif kind == "NVIDIA_FB":
            fields = [field.strip() for field in value.split(",", 4)]
            if len(fields) == 5 and all(re.fullmatch(r"[0-9]{1,9}", field) for field in fields[:4]):
                index, used, total, free, model = fields
                used, total, free = (int(count) * 2**20 for count in (used, total, free))
                if total > 0 and free <= total and used <= total:
                    card = dict(id=index, used=used, total=total, free=free)
                    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .()+_/-]{0,79}", model):
                        card["model"] = model
                    d["gpu"].append(card)
        elif kind == "ROCM":
            match = re.search(r"GPU\[(\d+)\].*VRAM (Total Used|Total|Used) Memory.*?:\s*(\d+)", value)
            if match:
                amd.setdefault(match[1], {})[match[2].split()[-1]] = int(match[3])
        elif kind == "GPUUSE":
            f = [word.strip() for word in value.split(",")]
            if len(f) == 2 and all(re.fullmatch(r"[0-9]{1,3}", x) for x in f) and int(f[1]) <= 100:
                util[f[0]] = int(f[1])
        elif kind == "GPUPID" and len(fields) == 2 and all(x.isdecimal() for x in fields):
            pidgpu[int(fields[0])] = fields[1]
        elif kind == "GPUOTHER" and len(fields) == 3 and fields[0].isdecimal() and fields[1].isdecimal() \
                and re.fullmatch(r"[A-Za-z0-9._-]{1,32}", fields[2]):
            gpuother.setdefault(fields[1], set()).add(fields[2])
            pidgpu[int(fields[0])] = fields[1]
        elif kind == "GPUERR":
            d["gpu_error"] = value
        elif kind == "PROC":
            f = value.split("|")
            if len(f) == 5:
                pid, pcpu, rss, affinity, program = f
                if (re.fullmatch(r"[0-9]+", pid) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", pcpu)
                        and re.fullmatch(r"[0-9]+", rss) and re.fullmatch(r"[0-9,-]*", affinity)
                        and re.fullmatch(r"python[0-9.]*", program)):
                    d["procs"].append(dict(pid=pid, pcpu=pcpu, rss_kib=int(rss),
                                           affinity=affinity, program=program))
        elif kind == "JOB":
            f = value.split("|", 7)
            if (len(f) == 8 and all(re.fullmatch(r"[0-9]+", x) for x in (f[0], f[1], f[2], f[4]))
                    and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", f[3]) and re.fullmatch(r"[0-9,-]*", f[5])):
                d["jobs_raw"].append(dict(pid=int(f[0]), ppid=int(f[1]), etime=int(f[2]), pcpu=float(f[3]),
                                          rss_kib=int(f[4]), affinity=f[5], program=f[6], args=f[7]))
        elif kind == "SJOB" and len(fields) == 2 and all(x.isdecimal() for x in fields):
            d.setdefault("slurm_pid", {})[int(fields[0])] = fields[1]
        elif kind == "PSR" and len(fields) == 2 and all(x.isdecimal() for x in fields):
            d.setdefault("pid_psr", {})[int(fields[0])] = int(fields[1])
        elif kind == "OTHER" and len(fields) == 1 and fields[0].isdecimal():
            d.setdefault("other_pids", []).append(int(fields[0]))
        elif kind == "OUSE_OK":
            d.setdefault("other_use", [])
        elif kind == "OUSE" and len(fields) == 5 and all(x.isdecimal() for x in fields[1:4]):
            d.setdefault("other_use", []).append([fields[0][:40], round(int(fields[1]) / 100, 1), int(fields[2]) * 1024,
                                                  int(fields[3]), fields[4][:30]])
        elif kind == "TRUNC":
            # The process list stopped at its deadline: sums over the listed processes (measured cores, RSS, worker
            # counts, unregistered cores) are partial and are marked so on the board.
            d["proc_scan_partial"] = tidy(value)[:200]
    if d["cpu"] is None or d["busy"] is None:
        return {"error": "local CPU probe incomplete"}
    for disk in DISKS[name]:
        if disk not in d["disks"] and disk not in d["disk_errors"]:
            d["disk_errors"][disk] = "no df data"
    d["gpu"] += [dict(id=card, used=g["Used"], total=g["Total"]) for card, g in amd.items()
                 if "Used" in g and "Total" in g]
    for card in d["gpu"]:
        if str(card["id"]) in util:
            card["util"] = util[str(card["id"])]
        if str(card["id"]) in gpuother:
            card["others"] = sorted(gpuother[str(card["id"])])
    d["pid_gpu"] = {str(pid): card for pid, card in pidgpu.items()}
    # A local-model lane is named by its server's device number (alias qwen...-<server>-N, the window's "GPU-N");
    # record on each card the lane whose server process really runs there.
    for job in d["jobs_raw"]:
        lane = re.search(T(r"--alias \S*-(?:@SERVER@|@WSLHOST@)-([0-9])\b"), job["args"]) if job["program"] == "llama-server" else None
        card_id = pidgpu.get(job["pid"])
        if lane and card_id is not None:
            for card in d["gpu"]:
                if str(card["id"]) == card_id:
                    card["lane"] = lane[1]
    if not d["gpu"] and not d["gpu_error"]:
        d["gpu_error"] = "no device memory readings"
    return d


def drop_auto_notes(lines):
    """Remove text an idle agent CLI adds on its own: Codex writes a "↳ Recap:"
    summary (with indented continuation lines) about half an hour after a turn
    ends, and a "Model changed to" note when the model is switched. Neither is
    work, so neither may count as a screen change."""
    out, indent = [], None
    for line in lines:
        stripped = line.lstrip()
        if indent is not None and stripped and len(line) - len(stripped) > indent \
                and not stripped.startswith(('›', '•', '■', '❯')):
            continue
        indent = None
        if stripped.startswith('↳ Recap:'):
            indent = len(line) - len(stripped)
            continue
        if stripped.startswith('• Model changed to '):
            continue
        out.append(line)
    return out


def screen_signature(screen):
    """Hash of the pane text without the bottom status lines, with every digit
    masked, so clocks, timers, token and percent counters do not count as a
    change. A different signature means new transcript output on screen."""
    lines = [UTF_ESC.sub("", line).rstrip() for line in screen.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    body = "\n".join(drop_auto_notes(lines)[:-6])
    # "r2:" marks the signature rule; a signature from an older rule is not compared.
    return "r2:" + hashlib.sha256(re.sub(r"\d", "#", body).encode("utf-8", "replace")).hexdigest()[:16]


def screen_activity(windows, board, now):
    """A window whose on-screen transcript changed since the previous tick is
    working even when its busy marker is not visible (between tool calls, a
    marker scrolled away). WINDOW_SCREEN.json keeps the last signature and the
    time it last changed."""
    path = board / "WINDOW_SCREEN.json"
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        old = {}
    new = {}
    for window in windows:
        sig = window.pop("_sig", None)
        name = window["name"]
        if sig is None:
            if name in old:
                new[name] = old[name]
            continue
        prev = old.get(name) or {}
        changed = str(prev.get("sig") or "").startswith("r2:") and prev.get("sig") != sig
        changed_at = now.timestamp() if changed else prev.get("changed_at")
        new[name] = dict(sig=sig, changed_at=changed_at, seen_at=now.timestamp())
        if changed and window.get("state") == "IDLE":
            window["state"] = "WORKING"
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(new, sort_keys=True))
        os.replace(tmp, path)
    except OSError:
        pass


def elapsed_history(windows, snapshots, now):
    for window in windows:
        since = window.pop("_log_since", None)
        if since is not None and window["state"] == "IDLE":
            window["idle_s"] = max(0, now.timestamp() - since)
            continue
        if window["state"] != "IDLE":
            window["idle_s"] = None
            continue
        start = now.timestamp()
        for previous in reversed(snapshots):
            if previous.get("windows_error"):
                continue
            old = next((r for r in previous.get("windows", []) if r["name"] == window["name"]), None)
            if old and old["state"] == "UNAVAILABLE":
                continue
            if not old or old["state"] != "IDLE":
                break
            if previous.get("epoch") is not None:
                start = previous["epoch"]
            else:
                parsed = parse_timestamp(previous.get("ts_utc", "").replace("Z", "+00:00"))
                if parsed is not None:
                    start = parsed
        window["idle_s"] = max(0, now.timestamp() - start)


def annotate_cores(local, reservations, previous, now):
    prev_cores = {(c["host"], c["cores"], c["run"]): c for c in (previous or {}).get("cores", [])}
    for name, data in local.items():
        this_host = [c for c in reservations if c["host"] == name]
        # Registrations name array parents, while squeue lists their elements.
        # Keep the last observed scheduler name with the same registration through outages.
        array_names = {sid.split("_", 1)[0]: job["name"] for sid, job in
                       (data.get("slurm") or {}).items() if "_" in sid}
        for run in this_host:
            old = prev_cores.get((name, run["cores"], run["run"]), {})
            names = dict(old.get("slurm_arrays", {})) if old.get("since") == run["since"] else {}
            ids = reg_slurm_ids(run)
            if len(ids) == 1 and re.search(r"\barray\b|数组", run["run"], re.I):
                names.setdefault(next(iter(ids)), run["run"])
            names.update({sid: array_names[sid] for sid in ids if sid in array_names})
            if names:
                run["slurm_arrays"] = names
        if "error" in data:
            for run in this_host:
                if run.get("state") == "RESERVED":
                    continue
                old = prev_cores.get((name, run["cores"], run["run"]), {})
                if old.get("since") == run["since"]:
                    run["idle_since"] = old.get("idle_since")
                    # An outage cannot supply a second observation of a new anomaly.
                    if old.get("stale_streak", 0) >= 2:
                        run["stale_streak"] = old["stale_streak"]
            if data.get("queue_only"):
                # No process list, so only the queue's jobs and the registrations naming a Slurm job (judged against
                # the queue) are listed; a core registration without a job id cannot be checked without processes and
                # is not called left over.
                data["jobs"] = local_jobs(data, [r for r in this_host if reg_slurm_ids(r)])
            continue
        busy = set(data["busy"])
        covered = set()
        proc = data["procs"]
        for run in this_host:
            cores = core_set(run["cores"])
            covered.update(cores)
            old = prev_cores.get((name, run["cores"], run["run"]), {})
            if run.get("state") != "RESERVED" and cores and not cores & busy:
                since = parse_timestamp(run["since"], now)
                previous_epoch = (previous or {}).get("epoch", now.timestamp())
                # A reservation must exist continuously through the sampled interval.
                old_start = old.get("idle_since") if since is None or since <= previous_epoch else None
                run["idle_since"] = old_start if old_start is not None else now.timestamp()
            else:
                run["idle_since"] = None
            run["stale"] = (run["idle_since"] is not None and now.timestamp() - run["idle_since"] > 600)
            run["stale_streak"] = (old.get("stale_streak", 0) + 1) if run["stale"] else 0
        # Cores of a local Slurm job are the scheduler's: pinned ones count as covered, and on a machine whose Slurm
        # does not pin (the server) its allocated CPUs are taken off the uncovered busy count.
        spid = data.get("slurm_pid") or {}
        queue = data.get("slurm") or {}
        unpinned_ids = set()
        for p in data.get("jobs_raw") or []:
            if p["pid"] in spid:
                affinity = core_set(p["affinity"])
                if affinity and len(affinity) < data["cpu"]:
                    covered.update(affinity)
                else:
                    unpinned_ids.add(spid[p["pid"]])
        data["unregistered_busy"] = sorted(busy - covered)
        data["slurm_unpinned_cpus"] = sum((queue.get(i) or {}).get("cpus") or 0 for i in unpinned_ids)
        data["jobs"] = local_jobs(data, this_host)
        for p in proc:
            affinity = core_set(p["affinity"])
            p["pinned"] = bool(affinity and len(affinity) < data["cpu"])
            p["unregistered"] = p["pinned"] and not affinity <= covered and p["pid"] not in spid


def leading_cores(spec):
    """Core numbers at the start of a CORES.tsv cell such as '118-119 + GPU5 (GPU)'."""
    head = re.match(r"\s*([0-9][0-9,\s-]*)", spec or "")
    # "1 CPU/16384M" and "3 cores, 8549M" give a core count, not core number 1 or 3.
    if not head or re.match(r"\s*(?:x\s*)?(?:cores?|cpus?|threads?|核)\b", spec[head.end():], re.IGNORECASE):
        return set()
    return core_set(head[1].replace(" ", ""))


def job_kind(program, args, verdicts=()):
    """服务 / 仿真 / 脚本. verdicts are the SIMKIND probe's answers for the job ("1" = uses the simulation package, "0" = does
    not); any "1" makes it a simulation, only "0"s make it a script, and with no answer the command words decide
    (fallback)."""
    text = args.lower()
    if program in ("llama-server", "vllm") or "llama" in text and "server" in text:
        return "服务"
    verdicts = [v for v in verdicts if v in ("0", "1")]
    if verdicts:
        return "仿真" if "1" in verdicts else "脚本"
    if re.search(SIM_WORDS, text):
        return "仿真"
    return "脚本"


def job_name(program, args):
    words = args.split()
    for flag in ("--alias", "-m", "--model"):
        if program in ("llama-server", "vllm") and flag in words[:-1]:
            return Path(words[words.index(flag) + 1]).name[:60]
    if "-m" in words[:-1]:
        module = words[words.index("-m") + 1]
        rest = [w for w in words[words.index("-m") + 2:] if not w.startswith("-")][:1]
        return " ".join([module, *(Path(w).name for w in rest)])[:60]
    for word in words[1:]:
        if word.endswith((".py", ".sh", ".gguf")):
            return Path(word).name[:60]
    return Path(words[0]).name[:60] if words else program


def slurm_cpu(raw, error):
    """Cores of a machine's own Slurm: (allocated, idle, total) summed over its nodes; None when unread."""
    if error or "SQ_OK" not in raw.splitlines():
        return None
    # Nodes are summed within one Slurm instance. Several instances on one machine (the server: old in ~/slurm, new on
    # /data) see the same cores: their allocations add up, the total is the largest instance's, and what is left idle
    # is that total minus all allocations.
    inst = {}
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) in (3, 4) and parts[0] == "SI":
            counts = parts[2].split("/")
            if len(counts) == 4 and all(c.isdecimal() for c in counts):
                a = inst.setdefault(parts[3] if len(parts) == 4 else "0", [0, 0, 0])
                a[0] += int(counts[0]); a[1] += int(counts[1]); a[2] += int(counts[3])
    if not inst:
        return None
    if len(inst) == 1:
        alloc, idle, total = next(iter(inst.values()))
    else:
        alloc = sum(a[0] for a in inst.values())
        total = max(a[2] for a in inst.values())
        idle = max(0, total - alloc)
    return {"alloc": alloc, "idle": idle, "total": total}


def slurm_memory(raw, error):
    """Read the actual scheduled node capacity in MiB for these single-node local hosts."""
    if error or "SQ_OK" not in raw.splitlines():
        return None
    nodes = [line for line in raw.splitlines() if line.startswith("SM ")]
    if len(nodes) != 1:
        return None
    fields = dict(re.findall(r"(\w+)=(\S+)", nodes[0]))
    real, alloc = fields.get("RealMemory", ""), fields.get("AllocMem", "")
    if not (real.isdecimal() and alloc.isdecimal() and int(real) > 0):
        return None
    return {"real_mib": int(real), "alloc_mib": int(alloc)}


def slurm_data(raw, error, now=None):
    """Jobs in a machine's own Slurm queue, by job id; None when the queue could not be read."""
    if error or "SQ_OK" not in raw.splitlines():
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    jobs, pfiles, answered, sc_cpus, sp_used = {}, {}, {}, {}, {}
    for line in raw.splitlines():
        if line.startswith("PA "):  # a file named by an answer: it wins over the shared folders
            u, _, body = line[3:].partition(" ")
            answered.setdefault(u, []).append(body)
            continue
        if line.startswith("PG "):
            u, _, body = line[3:].partition(" ")
            pfiles.setdefault(u, []).append(body)
            continue
        if line.startswith("SC "):
            rid, _, cids = line[3:].partition(" ")
            if rid and cids.strip():
                sc_cpus[rid] = cids.strip()[:80]
            continue
        if line.startswith("SP "):
            f = line[3:].split()
            if len(f) == 3 and f[1].isdecimal() and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", f[2]):
                sp_used.setdefault(f[0], []).append((int(f[1]), float(f[2])))
            continue
        if not line.startswith("SQ "):
            continue
        f = line[3:].split("|")
        # f[9] (%A) is the unique job id, the SLURM_JOB_ID an array task's processes carry (533_1 -> 534).
        # A pending array prints as one line "536_[15-44%5]": it is kept with its task count.
        if len(f) in (9, 10, 13) and re.fullmatch(r"[0-9]+(?:_[0-9]+|_\[[0-9,%-]+\])?", f[0]):
            submitted = parse_timestamp(f[11], now) if len(f) == 13 else None
            jobs[f[0]] = dict(id=f[0], name=f[1][:60], state=f[2], elapsed=seconds(f[3]), limit=seconds(f[4]),
                              cpus=int(f[5]) if f[5].isdecimal() else None, mem=f[6], user=f[7], workdir=f[8][:300],
                              uid=f[9] if len(f) >= 10 and f[9].isdecimal() else None,
                              reason=f[10] if len(f) == 13 else None,
                              wait=max(0, int(now.timestamp() - submitted)) if submitted is not None and f[2] == "PENDING" else None,
                              dep=f[12] if len(f) == 13 and f[12] not in ("", "(null)") else None,
                              count=array_count(f[0]))
    pfiles.update(answered)
    names = {}
    for j in jobs.values():
        names.setdefault(j["id"].split("_")[0], j["name"])
    unusable = []
    for j in jobs.values():
        j["dep_text"] = dep_text(j["dep"], names) if j["state"] == "PENDING" and is_dependency(j["reason"]) else None
        j["wait_text"] = (j["dep_text"] or reason_zh(j["reason"])) if j["state"] == "PENDING" and j.get("reason") is not None else None
        if j["id"] in pfiles:
            j["pfile"] = progress_files(pfiles[j["id"]], j["id"], j.get("uid"), now)
            if j["pfile"] is None:
                unusable.append(j["id"])
        if j["id"] in sc_cpus:
            j["cpu_ids"] = sc_cpus[j["id"]]
        if j["id"] in sp_used:
            j["used_psr"] = sp_used[j["id"]]
    if unusable:
        # The job is shown as without a progress file, as before; the loop log names it.
        print(f"{dt.datetime.now(ET):%Y-%m-%d %H:%M:%S} progress file not usable (format or job key), skipped: "
              + " ".join(sorted(unusable)[:10]) + (f" and {len(unusable) - 10} more" if len(unusable) > 10 else ""),
              file=sys.stderr)
    return jobs


def progress_file(body, keys, now):
    """One progress record; None when it does not follow the format.

    Fields: slurm_job, unit, done, total (null until known), state running|finished|failed, updated_at as epoch
    seconds. The record's job must be one of keys."""
    try:
        d = json.loads(body)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    done, total = d.get("done"), d.get("total")
    if type(done) is not int or done < 0 or (total is not None and (type(total) is not int or total <= 0 or done > total)):
        return None
    if str(d.get("slurm_job", d.get("job"))) not in keys:
        return None
    up = d.get("updated_at")
    if isinstance(up, (int, float)):
        age = int(now.timestamp() - up)
    else:
        parsed = parse_timestamp(str(up or ""), now)
        age = int(now.timestamp() - parsed) if parsed is not None else None
    # Optional phase fields: stage_no of stage_count, and when this phase began, so a long preparation phase shows its
    # own count instead of 0 of the final phase.
    no, count = d.get("stage_no"), d.get("stage_count")
    # Epoch seconds or ISO text, as for updated_at.
    since, started = (parse_timestamp(v, now) if isinstance(v, str) else v for v in (d.get("stage_started_at"), d.get("started_at")))
    phase = (no, count) if type(no) is int and type(count) is int and 1 <= no <= count <= 20 else None
    # Time spent in the earlier phases (this phase's start minus the run's start), for the remaining-time estimate.
    prior = (since - started if isinstance(since, (int, float)) and isinstance(started, (int, float))
             and 0 <= since - started < 400 * 86400 else None)
    since = now.timestamp() - since if isinstance(since, (int, float)) and 0 <= now.timestamp() - since < 400 * 86400 else None
    return dict(done=done, total=total, unit=str(d.get("unit") or "")[:20], stage=str(d.get("stage") or "")[:80],
                state=str(d.get("state") or "running")[:10], age=age, phase=phase, stage_elapsed=since, prior=prior)


def progress_files(bodies, key, uid, now):
    """Merge the records of one job (pooled writers: one file per process) into one."""
    keys = {str(key), str(uid)}
    recs = [r for r in (progress_file(b, keys, now) for b in bodies) if r]
    if not recs:
        return None
    if len(recs) == 1:
        return recs[0]
    totals = [r["total"] for r in recs]
    ages = [r["age"] for r in recs if r["age"] is not None]
    same = all((r["unit"], r["stage"], r["phase"]) == (recs[0]["unit"], recs[0]["stage"], recs[0]["phase"]) for r in recs)
    spans = [r["stage_elapsed"] for r in recs if r["stage_elapsed"] is not None]
    return dict(done=sum(r["done"] for r in recs), total=sum(totals) if None not in totals else None,
                unit=recs[0]["unit"], stage=(recs[0]["stage"] + " · " if same and recs[0]["stage"] else "") + f"{len(recs)} 个进程",
                state="running", age=max(ages) if ages else None, phase=recs[0]["phase"] if same else None,
                stage_elapsed=max(spans) if same and spans else None,
                prior=max((r["prior"] for r in recs if r.get("prior") is not None), default=None) if same else None)


def array_count(jid):
    """Tasks in a pending array line ("536_[15-44%5]" -> 30); 1 for a single job or task."""
    m = re.fullmatch(r"[0-9]+_\[([0-9,-]+)(?:%[0-9]+)?\]", jid)
    if not m:
        return 1
    n = 0
    for part in m[1].split(","):
        a, _, b = part.partition("-")
        n += int(b or a) - int(a) + 1 if a.isdecimal() and (b or a).isdecimal() else 1
    return n


def is_dependency(reason):
    return bool(reason) and reason.startswith("Dependency")


REASON_ZH = {"Resources": "等资源（空闲核、内存或显卡不够，或已到本机核数上限）",
             "Priority": "等资源，前面还有优先级更高的作业",
             "JobArrayTaskLimit": "数组同时运行数到了上限", "BeginTime": "还没到指定的开始时间",
             "ReqNodeNotAvail": "需要的节点暂不可用", "QOSMaxJobsPerUserLimit": "QOS 每人作业数到了上限",
             "QOSMaxCpuPerUserLimit": "QOS 每人核数到了上限", "PartitionTimeLimit": "时限超过分区上限",
             "JobHeldUser": "被提交者暂停", "JobHeldAdmin": "被管理员暂停"}


def reason_zh(reason):
    if not reason or reason == "None":
        return "刚提交，调度器还没排到"
    if reason in REASON_ZH:
        return REASON_ZH[reason]
    if reason.startswith(("AssocGrp", "AssocMax")):
        return "组配额到了上限（" + reason + "）"
    return reason


DEP_ZH = {"afterok": "成功结束", "afterany": "结束", "afternotok": "失败结束", "after": "开始", "aftercorr": "对应子任务成功结束",
          "singleton": "同名作业结束"}


def dep_text(dep, names):
    """'afterok:559_*(unfulfilled)' -> '作业 559（PREP）全部成功结束'."""
    if not dep:
        return "前置作业"
    parts = []
    for kind, jid, task in re.findall(r"(after\w*|singleton):?([0-9]*)(_[0-9*]+)?", dep):
        if kind == "singleton":
            parts.append("同名作业结束")
            continue
        if not jid:
            continue
        who = "作业 " + jid + ("（" + names[jid] + "）" if names.get(jid) else "")
        parts.append(who + ("全部" if task == "_*" else "") + DEP_ZH.get(kind, kind))
    return "、".join(parts) or dep


SLURM_STATE = {"RUNNING": "运行", "COMPLETING": "运行", "PENDING": "排队", "CONFIGURING": "排队", "SUSPENDED": "暂停"}


def reg_slurm_ids(run):
    """Local Slurm job ids a CORES.tsv row names, e.g. 'slurm local (job 134; preflight 133 PASS)' -> {'134'}."""
    text = run.get("run", "")
    ids = set(re.findall(r"\bjob\s+([0-9]+)\b", run.get("cores", "") + " " + text, re.IGNORECASE))
    host = run.get("host", "").lower()
    if host in HOSTS:
        match = re.match(rf"^\s*{re.escape(host)}\s+(\d+)\b", text, re.IGNORECASE)
        if match:
            ids.add(match[1])
        # Rows are written as "<job id> <job name> (...)", sometimes after the end state ("CANCELLED <job id> <job
        # name>")
        match = re.match(r"^\s*(?:(?:CANCELLED|FAILED|COMPLETED|TIMEOUT|ENDED|DONE)\s+)?(\d{2,})\s+[A-Za-z]",
                         text, re.IGNORECASE)
        if match:
            ids.add(match[1])
        # ... or as "<job name> <job id> (...)"
        match = re.match(r"^\s*[A-Za-z][\w.-]*\s+(\d{5,})\b", text)
        if match:
            ids.add(match[1])
    return ids


def local_jobs(data, runs):
    """Group observed processes into jobs (a process under another kept one merges into it) and
    cross-check them with CORES.tsv: process without registration -> unregistered; registration
    without any process on its cores -> leftover. A process inside a local Slurm job belongs to that
    job, and a registration naming a job id is matched against the machine's Slurm queue."""
    raw = data.get("jobs_raw") or []
    ncpu = data.get("cpu") or 0
    queue = data.get("slurm")  # None: the queue was not read
    spid = data.get("slurm_pid") or {}
    others = set(data.get("other_pids") or [])
    noise = re.compile(r"mcp|language.?server|pylsp|jedi|resboard|board_detail|collector\.py|upload\.py|"
                       r"tmux-peer|unattended|networkd|ipykernel|pip |pytest", re.I)
    def keep(p):
        if noise.search(p["args"]):
            return False
        pinned = bool(core_set(p["affinity"])) and len(core_set(p["affinity"])) < ncpu
        return (p["program"] in ("llama-server", "vllm") or p["pcpu"] >= 5 or p["rss_kib"] >= 2 ** 20
                or (pinned and p["pcpu"] >= 1) or p["pid"] in spid)
    kept = {p["pid"]: p for p in raw if keep(p)}
    parent = {p["pid"]: p["ppid"] for p in raw}
    def root(pid):
        top, seen = pid, set()
        while parent.get(top) in kept and top not in seen and spid.get(parent[top]) == spid.get(pid):
            seen.add(top)
            top = parent[top]
        return top
    groups = {}
    for pid, p in kept.items():
        # All processes of one local Slurm job form one job, related by parentage or not.
        groups.setdefault(("slurm", spid[pid]) if pid in spid else root(pid), []).append(p)
    by_id = {}
    for r in runs:
        for i in reg_slurm_ids(r):
            by_id.setdefault(i, r)
    jobs = []
    for key, members in groups.items():
        inside = {m["pid"] for m in members}
        head = kept[key] if not isinstance(key, tuple) else min(members, key=lambda m: (m["ppid"] in inside, m["pid"]))
        top = head["pid"]
        cores = set().union(*(core_set(m["affinity"]) for m in members))
        pinned = bool(cores) and len(cores) < ncpu
        sid = key[1] if isinstance(key, tuple) else None
        sq = (queue or {}).get(sid) if sid else None
        reg = by_id.get(sid) or by_id.get((sid or "").split("_", 1)[0])
        regs = [reg] if reg else []
        # A Slurm job is matched to registrations by its id only: its process may narrow its own CPU range
        # (some run on nearly all cores), which must not attach it to an unrelated row by core overlap.
        regs += [r for r in runs if pinned and not sid and not reg_slurm_ids(r) and leading_cores(r["cores"]) & cores and r not in regs]
        service = head["program"] in ("llama-server", "vllm")
        foreign = top in others and not sid
        simpy, simjob = data.get("simpy") or {}, data.get("simjob") or {}
        verdicts = [simpy[m["pid"]] for m in members if m["pid"] in simpy] + ([simjob[sid]] if sid in simjob else [])
        if not verdicts:
            # No file verdict: every member's command words count, not only the head's.
            verdicts = ["1" if job_kind("", m["args"]) == "仿真" else "0" for m in members] if len(members) > 1 else []
        pid_psr = data.get("pid_psr") or {}
        samples = [(pid_psr[m["pid"]], m["pcpu"]) for m in members if m["pid"] in pid_psr] + list((sq or {}).get("used_psr") or ())
        active_psr = {c for c, pc in samples if pc >= 1.0}
        all_psr = {c for c, _ in samples}
        used_cores = compact_cores(active_psr or all_psr) if all_psr else None
        used_ncores = len(active_psr) if all_psr else None
        alloc_cores = (sq or {}).get("cpu_ids") or (compact_cores(cores) if pinned else None)
        jobs.append(dict(pid=top, kind="其他用户" if foreign else job_kind(head["program"], head["args"], verdicts),
                         # A Slurm job is named as in its queue (for example TRAIN1full), which JOB_DESC_zh.tsv lines match.
                         name=(sq or {}).get("name") or job_name(head["program"], head["args"]),
                         command=head["args"][:300], cores=alloc_cores,
                         ncores=(sq or {}).get("cpus") or (len(cores) if pinned else None), procs=len(members),
                         used_cores=used_cores, used_ncores=used_ncores,
                         pcpu=round(sum(m["pcpu"] for m in members), 1), rss=sum(m["rss_kib"] for m in members) * 1024,
                         elapsed=(sq or {}).get("elapsed") or max(m["etime"] for m in members),
                         limit=(sq or {}).get("limit"), slurm=sid,
                         port=(re.findall(r"--port[ =]([0-9]+)", head["args"]) or [None])[0] if service else None,
                         registered=regs[0]["run"] if regs else None, owner=regs[0].get("owner") if regs else None,
                         # A Slurm job's cores come from the scheduler: it needs no CORES.tsv row.
                         gpu=next(((data.get("pid_gpu") or {}).get(str(m["pid"])) for m in members
                                   if str(m["pid"]) in (data.get("pid_gpu") or {})), None) if foreign else None,
                         check="其他用户" if foreign else "已登记" if regs else "排队系统" if sid else "常驻服务" if service else ("未登记" if pinned else "未绑核")))
    if data.get("proc_scan_partial"):
        # These jobs were built from a shortened process list.
        for j in jobs:
            j["partial"] = True
    seen_ids = {j["slurm"] for j in jobs if j.get("slurm")}
    # A queued job, or a running one whose processes this probe cannot see (the control machine runs them in another
    # WSL distro), is still a job of the machine's scheduler.
    for sid, sq in sorted((queue or {}).items()):
        if sid in seen_ids or sq["state"] not in SLURM_STATE:
            continue
        reg = by_id.get(sid) or by_id.get(sid.split("_", 1)[0])
        pend = sq["state"] == "PENDING"
        state = ("等待" if is_dependency(sq.get("reason")) else "排队") if pend else SLURM_STATE[sq["state"]]
        q_samples = list(sq.get("used_psr") or ())
        q_active = {c for c, pc in q_samples if pc >= 1.0}
        q_all = {c for c, _ in q_samples}
        jobs.append(dict(pid=None, state=state, kind=job_kind("", sq["name"] + " " + sq["workdir"], [(data.get("simjob") or {}).get(sid)]),
                         name=sq["name"], command="Slurm 作业 " + sid + (" · 目录 " + sq["workdir"] if sq["workdir"] else ""),
                         cores=sq.get("cpu_ids"), ncores=sq["cpus"], procs=0, pcpu=None, rss=None,
                         used_cores=compact_cores(q_active or q_all) if q_all else None,
                         used_ncores=len(q_active) if q_all else None,
                         elapsed=sq.get("wait") if pend else sq["elapsed"],
                         limit=sq["limit"], slurm=sid, registered=reg["run"] if reg else None,
                         owner=reg.get("owner") if reg else None, check="已登记" if reg else "排队系统",
                         wait_text=sq.get("wait_text") if pend else None, count=sq.get("count", 1) if pend else 1))
        seen_ids.add(sid)
    live_parents = {sid.split("_", 1)[0] for sid in seen_ids}
    matched = {id(r) for j in jobs for r in runs if j["registered"] == r["run"]}
    # A model server started without core pinning still matches its registration by port ("port 1250").
    ports = {j["port"] for j in jobs if j["kind"] == "服务" and j.get("port")}
    matched |= {id(r) for r in runs
                if any(re.search(r"\bport[ :=]*" + p + r"\b", r["run"]) for p in ports)}
    # A row for several servers names a port range ("ports 18080-18086").
    matched |= {id(r) for r in runs for m in [re.search(r"\bports\s+([0-9]+)-([0-9]+)\b", r["run"])]
                if m and any(int(m.group(1)) <= int(p) <= int(m.group(2)) for p in ports)}
    for r in runs:
        ids = reg_slurm_ids(r)
        if ids and r.get("slurm_arrays"):
            observed = queue is not None and r.get("host") not in STALE_QUEUES
            for sid, name in r["slurm_arrays"].items():
                if sid in live_parents:
                    continue
                jobs.append(dict(pid=None, kind=None, name=name, command=r["run"], cores=None,
                                 ncores=None, procs=0, pcpu=None, rss=None, elapsed=None,
                                 registered_array=sid, registered=r["run"], owner=r.get("owner"), since=r.get("since"),
                                 state="已结束" if observed else "待核实",
                                 check="登记残留" if observed else "队列不可用"))
        elif id(r) not in matched and (ids or not any(leading_cores(r["cores"]) & core_set(j["cores"] or "") for j in jobs)):
            # A named Slurm job that is no longer in the queue has ended: its registration is left over.
            gone = bool(ids) and queue is not None and not ids & set(queue)
            check = "登记残留" if gone or r.get("stale") or leading_cores(r["cores"]) else "仅登记"
            if check == "登记残留" and not ids and not r.get("stale") and data.get("proc_scan_partial"):
                # Finding A: "no process on these cores" rests on a shortened process list, so it is not a verdict.
                check = "待核实（进程扫描不完整）"
            jobs.append(dict(pid=None, kind=None, name=" ".join(r["run"].split()[:2])[:40] or "?", command=r["run"], cores=r["cores"],
                             ncores=len(leading_cores(r["cores"])) or None, procs=0, pcpu=None, rss=None, elapsed=None,
                             registered=r["run"], owner=r.get("owner"), since=r.get("since"),
                             check=check))
    # Local model servers are infrastructure, not jobs: they only serve to match their registrations above.
    return [j for j in jobs if j["kind"] != "服务"]


def core_pid(run):
    match = re.search(r"\(pid\s+(\d+)", run.get("run", ""), re.IGNORECASE)
    return int(match[1]) if match else None


def dead_core_pids(reservations, server):
    # (host, pid) pairs whose process is gone. The control machine is checked via /proc; the server/the WSL host via a
    # read-only ssh ps. A failed check is not a death.
    dead = set()
    by_host = {}
    for run in reservations:
        pid = core_pid(run)
        if pid is None or run["host"] == CLUSTER:
            continue
        by_host.setdefault(run["host"], set()).add(pid)
    for pid in by_host.pop(CONTROL, ()):
        if not os.path.exists(f"/proc/{pid}"):
            dead.add((CONTROL, pid))
    if not by_host:
        return dead
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        jobs = {}
        for host, pids in by_host.items():
            target = server if host == SERVER else host
            for pid in pids:
                jobs[pool.submit(command, [*SSH, target, f"ps -p {pid} -o pid="],
                                 timeout=8)] = (host, pid)
        for job in concurrent.futures.as_completed(jobs):
            host, pid = jobs[job]
            stdout, error = job.result()
            if error is None:
                if stdout.strip() != str(pid):
                    dead.add((host, pid))
            elif error == "exit 1: no detail":
                # ps -p <pid> -o pid= exits 1 with no output exactly when the
                # pid is gone (confirmed absence). Any other failure (ssh
                # transport, timeout, a ps error message) is an unknown, not a
                # death, so it is left unmarked.
                dead.add((host, pid))
    return dead


def disk_stops(local, cluster):
    result = []
    for host, data in local.items():
        for disk, (_, free) in data.get("disks", {}).items():
            if free < 50_000_000_000:
                result.append((f"{host}:{disk}", f"{free / 1e9:.1f} GB free < 50 GB"))
    if cluster.get("work") and cluster["work"][1] < 50_000_000_000:
        result.append((T("@CLUSTER@:/work"), f"{cluster['work'][1] / 1e9:.1f} GB free < 50 GB"))
    return result


def alert_input_unavailable(alert_key, snapshot):
    kind, _, key = alert_key.partition(":")
    cluster, local = snapshot[CLUSTER], snapshot["local"]
    if kind in ("PENDING", "NEAR_LIMIT"):
        return cluster.get("error") or cluster.get("queue_error")
    if kind == "FAILED":
        return cluster.get("error") or cluster.get("accounting_error")
    if kind == "IDLE_LANES":
        return snapshot.get("windows_error") or any(
            window_kind(w["name"]) == 1 and w["state"] == "UNAVAILABLE"
            for w in snapshot["windows"]
        )
    host, _, target = key.partition(":")
    if kind == "DISK":
        if host == CLUSTER:
            return cluster.get("work") is None
        return target not in local.get(host, {}).get("disks", {})
    if kind == "STALE_CORES":
        registered = [row for row in snapshot["cores"] if row["host"] == host and row["cores"] == target]
        if local.get(host, {}).get("busy") is None and (not registered or any(row.get("state") != "RESERVED" for row in registered)):
            return True
        # A window outage (UNAVAILABLE or missing owner) cannot clear an active alert.
        for row in registered:
            window = next((w for w in snapshot["windows"] if w["name"] == core_owner(row)), None)
            if window is None or window["state"] == "UNAVAILABLE":
                return True
        return False
    return False


def core_owner(run):
    # The owning window is the first run token when it is a window name, else the owner.
    first = run["run"].split(None, 1)[0] if run.get("run") else ""
    if first.startswith(("27b_", "claude_", "codex_", "gemini_", "cursor_")):
        return first
    return run.get("owner", "")


def core_task_token(run):
    # The task token is the run after the window name, or the whole run when the first token is not a window.
    tokens = run.get("run", "").split()
    if not tokens:
        return ""
    if tokens[0].startswith(("27b_", "claude_", "codex_", "gemini_", "cursor_")):
        return " ".join(tokens[1:])
    return run.get("run", "")


def task_matches(task_id, token):
    # Word-boundary prefix match in either direction, so a round suffix does not hide the base task.
    if not task_id or not token:
        return False
    return (task_id == token or task_id.startswith(token + " ")
            or token.startswith(task_id + " "))


def match_task(run, owner, tasks):
    # The reservation matches its own task row, not merely the window's latest row.
    token = core_task_token(run)
    best = None
    for task in tasks:
        if task["window"] != owner or (token and not task_matches(task["task"], token)):
            continue
        best = task
    return best


def leading_token(state):
    return state.split(None, 1)[0] if state else ""


DELIVERED_CLOSED = {"DONE", "DELIVERED", "ACCEPTED", "CLOSED", "CANCELLED", "SUPERSEDED"}


def stale_core_alert(run, windows, tasks):
    owner = core_owner(run)
    window = next((w for w in windows if w["name"] == owner), None)
    # (a) the owning window is observed idle; an outage (UNAVAILABLE/missing) is not idle.
    if window is not None and window["state"] == "IDLE":
        return True
    # (b) the matching task is delivered/closed while the core row is still registered.
    task = match_task(run, owner, tasks)
    return task is not None and leading_token(task["state"]) in DELIVERED_CLOSED


def alerts(snapshot, previous, reported_failures):
    cluster, now = snapshot[CLUSTER], snapshot["epoch"]
    anomalies = {}
    idle = [w["name"] for w in snapshot["windows"] if window_kind(w["name"]) == 1
            and w["state"] == "IDLE" and w["idle_s"] >= 1800]
    if len(idle) > 3:
        anomalies["IDLE_LANES", "local"] = f"{len(idle)} lanes idle >=30m: {' '.join(idle)}"
    for job in cluster.get("pending", []):
        # Waiting for an upstream job is by design, not a slow queue.
        if job["wait"] is not None and job["wait"] >= 1800 and not is_dependency(job["reason"]):
            anomalies["PENDING", job["id"]] = f"{elapsed(job['wait'])} {job['reason']}"
    for job in cluster.get("near", []):
        anomalies["NEAR_LIMIT", job["id"]] = f"{job['pct']:.1f}% of {job['limit']}"
    for key, reason in snapshot["disks_below_floor"]:
        anomalies["DISK", key] = f"STOP_NEW_ROWS {reason}"
    for run in snapshot["cores"]:
        if run.get("state") != "RESERVED" and run.get("stale") and run.get("stale_streak", 0) >= 2:
            if stale_core_alert(run, snapshot["windows"], snapshot["tasks"]):
                anomalies["STALE_CORES", f"{run['host']}:{run['cores']}"] = run["run"]
    previous = previous or {}
    active = {key for key in previous.get("active", []) if not key.startswith("FAILED:")}
    last = previous.get("alert_last", {})
    log = []
    for job in sorted(cluster.get("failures", []), key=lambda j: (j["id"], j["state"])):
        pair = (job["id"], job["state"])
        if pair not in reported_failures:
            detail = f"{job['state']} {job['name']} elapsed {job['elapsed']}"
            log.append(f"{snapshot['ts_et']} FAILED {tidy(job['id'])} {tidy(detail)[:200]}")
            reported_failures.add(pair)
    # A missing observation cannot clear an active alert or advance its send time.
    snapshot["alert_last"] = {key: last.get(key, 0) for key in sorted(active)
                              if alert_input_unavailable(key, snapshot)}
    for (kind, key), detail in sorted(anomalies.items()):
        k = f"{kind}:{key}"
        sent = last.get(k, 0)
        if k not in active or now - sent >= 3600:
            log.append(f"{snapshot['ts_et']} {kind} {tidy(key)} {tidy(detail)[:200]}")
            sent = now
        snapshot["alert_last"][k] = sent
    snapshot["active"] = list(snapshot["alert_last"])
    return log


def record_alerts(board, snapshot, previous):
    path = board / "ALERT_STATE.json"
    with (board / ".alert-state.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.loads(read(path) or "{}")
        failures = {tuple(pair) for pair in state.get("failed", [])}
        with (board / "ALERTS.log").open("a+", encoding="utf-8", errors="replace") as stream:
            info = os.fstat(stream.fileno())
            inode = [info.st_dev, info.st_ino]
            offset = state.get("log_offset", 0)
            if inode != state.get("log_inode") or not 0 <= offset <= info.st_size:
                offset = 0
            # Import the legacy log and recover any append made before publishing the state.
            stream.seek(offset)
            for line in stream:
                fields = line.split(maxsplit=6)
                if len(fields) >= 6 and fields[3] == "FAILED" and fields[5] in FAIL_STATES:
                    failures.add((fields[4], fields[5]))
            log = alerts(snapshot, previous, failures)
            if log:
                stream.write("\n".join(log) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            receipt = dict(failed=sorted(failures), log_inode=inode,
                           log_offset=os.fstat(stream.fileno()).st_size)
        if receipt != state:
            atom(path, json.dumps(receipt, separators=(",", ":")) + "\n")
    return log


def width(text):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in ("F", "W") else 1
               for c in text)


def crop(value, max_width):
    text = tidy(value)
    if width(text) <= max_width:
        return text
    used = 0
    for index, char in enumerate(text):
        used += width(char)
        if used > max_width - 1:
            return text[:index] + "…"
    return text


def row(values, widths):
    cells = [crop(v, w) for v, w in zip(values, widths)]
    return " | ".join(v + " " * (w - width(v)) for v, w in zip(cells, widths)).rstrip()


def unavailable(reason, chinese=False):
    return ("暂不可用：" if chinese else "UNAVAILABLE ") + tidy(reason or "no result")


def pair(values, unit):
    return "/".join(f"{v * unit / 1e9:.1f}" for v in values) if values is not None else "-"


def host_cpu(data):
    if "error" in data:
        return None
    used = len(data["busy"])
    return [used, max(0, data["cpu"] - used), data["cpu"]]


def local_gpus(data, chinese=False):
    if data["gpu_error"]:
        return unavailable(data["gpu_error"], chinese)
    return ", ".join(f"{card['id']}:{pair([card['used'], card.get('free', card['total'] - card['used'])], 1)}"
                     for card in data["gpu"])


def slurm_gpus(partition, chinese=False):
    if partition.get("gpu_error"):
        return unavailable(partition["gpu_error"], chinese)
    return ", ".join(f"{k}:{v['idle']}/{v['total']}" for k, v in sorted(partition["gpu"].items(), key=lambda item: int(item[0][4:]) if item[0].startswith("vram") else 0)) or "-"


def usage_history_rows(tail):
    for line in tail.splitlines():
        fields = line.split(b"\t")
        if len(fields) != 4:
            continue
        stamp, account, percent, reset = fields
        if account not in (b"Claude", b"Codex"):
            continue
        try:
            stamp, percent, reset = int(stamp), float(percent), int(reset)
        except ValueError:
            continue
        if 0 <= percent <= 100 and 0 < reset - stamp <= WEEK:
            yield stamp, account.decode("ascii"), percent, reset


def quota_account_scope():
    """Opaque account identity: a hash of the account id in the login file. A credential refresh rewrites the file but
    keeps the account id, so the weekly trend survives it. Only a switch of account changes it."""
    config = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    try:
        account = json.loads((config / "auth.json").read_bytes())["tokens"]["account_id"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(account, str) or not account:
        return None
    return hashlib.sha256(account.encode()).hexdigest()[:24]


def codex_account_sample():
    """Query the current user's read-only account endpoint; no thread or model turn."""
    limit = time.monotonic() + 12
    proc = None
    try:
        proc = subprocess.Popen(
            ["codex", "app-server", "--listen", "stdio://"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            bufsize=0, start_new_session=True)
        pending = bytearray()
        def send(message):
            proc.stdin.write(json.dumps(message).encode() + b"\n")

        def request(method, params, index):
            send({"method": method, "params": params, "id": index})
            while time.monotonic() < limit:
                if b"\n" not in pending:
                    if not select.select([proc.stdout], [], [], max(0, limit-time.monotonic()))[0]:
                        break
                    block = os.read(proc.stdout.fileno(), 8192)
                    if not block or len(pending) + len(block) > 262144:
                        break
                    pending.extend(block)
                    continue
                line, _, tail = pending.partition(b"\n")
                pending[:] = tail
                reply = json.loads(line)
                if reply.get("id") == index:
                    return reply.get("result")
            return None

        if not request("initialize", {"clientInfo": {"name": "resboard_readonly", "version": "1"}}, 1):
            return None
        send({"method":"initialized","params":{}})
        result = request("account/rateLimits/read", {}, 2)
        if not isinstance(result, dict):
            return None
        by_id = result.get("rateLimitsByLimitId")
        info = by_id.get("codex") if isinstance(by_id, dict) else result.get("rateLimits")
        if not isinstance(info, dict) or info.get("limitId") not in (None,"codex"):
            return None
        stamp = int(time.time())
        for window in (info.get("primary"), info.get("secondary")):
            if not isinstance(window,dict) or window.get("windowDurationMins") != 10080:
                continue
            used, reset = window.get("usedPercent"), window.get("resetsAt")
            if (type(used) in (float,int) and 0 <= used <= 100 and type(reset) is int
                    and 0 < reset-stamp <= WEEK):
                return stamp, float(used), reset
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    finally:
        if proc is not None:
            proc.stdin.close()
            proc.stdout.close()
            # Terminate this probe's isolated group even when the parent exited
            # before its final helper. No preexisting server is in this group.
            for signum in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, signum)
                except ProcessLookupError:
                    break
                if signum == signal.SIGTERM:
                    try:
                        proc.wait(timeout=.8)
                    except subprocess.TimeoutExpired:
                        pass
            proc.wait()


def codex_weekly_usage(path, scope, sample, now):
    """Keep only genuine account probes in a dedicated ledger; old synthetic history is ignored."""
    now = int(now)
    valid = lambda row: (row is not None and 0 < row[0] <= now < row[2] <= row[0]+WEEK
                         and 0 <= row[1] <= 100)
    sample = sample if valid(sample) else None
    rows = []
    history = []  # every valid row of the ledger tail, any scope: the trend is keyed by the reset time
    if scope:
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise OSError("invalid weekly history")
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                size = os.fstat(fd).st_size
                start = max(0, size-USAGE_HISTORY_LIMIT)
                tail = os.pread(fd, size-start, start)
                if start:
                    tail = tail.partition(b"\n")[2]
                complete, _, unfinished = tail.rpartition(b"\n")
                for line in complete.splitlines():
                    parts = line.split(b"\t")
                    if len(parts) != 4:
                        continue
                    try:
                        row = int(parts[1]),float(parts[2]),int(parts[3])
                    except ValueError:
                        continue
                    if not valid(row):
                        continue
                    history.append(row)
                    if parts[0] == scope.encode("ascii"):
                        rows.append(row)
                if sample and (not rows or sample[0] > max(r[0] for r in rows)):
                    stamp, used, reset = sample
                    blob = (b"\n" if unfinished else b"") + f"{scope}\t{stamp}\t{used}\t{reset}\n".encode()
                    if os.write(fd, blob) != len(blob):
                        raise OSError("incomplete weekly sample")
            finally:
                os.close(fd)
        except OSError:
            rows = []
            history = []
    if sample:
        rows.append(sample)
        history.append(sample)
    if not rows:
        return {"error":"no_record"}, (None, None), None
    stamp, used, reset = max(rows, key=lambda row: row[0])
    source = "account_api" if sample and sample[0] == stamp else "verified_history"
    usage = {"periods":{"10080":{"percent":used,"reset":reset}}, "sampled_at":stamp, "source":source}
    # Same week (same reset second) across login-file scopes: a scope changes whenever Codex rewrites auth.json
    # (a token refresh), which used to restart the trend for an hour. The reset second identifies the week.
    readings = {t:p for t,p,r in history if r == reset and now-86400 <= t <= stamp}
    trend = None
    if (now-stamp <= 600 and len(readings) >= 3 and max(readings)-min(readings) >= 3600
            and len(set(readings.values())) > 1):
        rate = statistics.linear_regression([(t-stamp)/3600 for t in readings], list(readings.values())).slope
        if rate > 0:
            trend = dict(rate=rate, average=False, reset=reset, pace=used-(stamp-(reset-WEEK))/WEEK*100,
                         distinct_samples=len(readings),span_seconds=max(readings)-min(readings))
    return usage, (source,stamp), trend


def hud_seconds(countdown):
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(number) * units[unit] for number, unit in re.findall(r"([0-9]+)([dhms])", countdown))


def claude_reset(claude, previous, now):
    # HUD 0.0.11 shows whole hours above a day and rounded-up minutes below it.
    # Keep a stable, approximate weekly key across countdown quantization and pane repaint lag.
    if claude.get("reset_at") is not None:
        # The status files give the exact reset epoch; the same-week rule below still maps it onto the key that the
        # history already uses for this week.
        estimate = claude["reset_at"]
        remaining = min(estimate - now, WEEK)
    else:
        remaining = hud_seconds(claude["reset"])
        estimate = claude["captured"] + remaining
    if not 0 < remaining <= WEEK:
        return None
    if previous:
        _, _, last_percent, last_reset = previous
        # The HUD floors to whole hours, so the true reset lies in [estimate, estimate + 1 h]; the
        # account's reset time can also move by some minutes. Treat up to 2 h early as the same week.
        if last_reset > now and -7200 <= estimate - last_reset <= 3600:
            return last_reset
        # The account's reset can move earlier. A stale pane can only make the estimate later, never earlier, so an
        # earlier estimate is the account's new reset and starts a new key.
        if estimate > last_reset and remaining < WEEK - 86400 and claude["percent"] >= last_percent:
            return None
    return min(estimate, now + WEEK) if estimate > now else None


def usage_drop_start(points):
    """Time of the first reading after the last drop of 3 points or more (a manual quota reset), else None."""
    points = sorted(points)
    cut = max((i for i in range(1, len(points)) if points[i - 1][1] - points[i][1] >= 3), default=0)
    return points[cut][0] if cut else None


def usage_trend(rows, account, now, percent, reset, start=None):
    readings = {stamp: used for stamp, name, used, end in rows
                if name == account and end == reset and max(now - 86400, reset - WEEK, start or 0) <= stamp <= now}
    readings[now] = percent
    if start:  # the quota was reset by hand inside this window: count from the reset
        hours = (now - start) / 3600
        pace = percent - (now - start) / (reset - start) * 100 if reset > start else None
    else:
        hours = (now - (reset - WEEK)) / 3600
        pace = percent - hours / 168 * 100
    average = now - min(readings) < 3600
    if average:
        rate = percent / hours if hours > 0 else None
    else:
        rate = statistics.linear_regression([(stamp - now) / 3600 for stamp in readings],
                                            list(readings.values())).slope
    return dict(rate=rate, average=average, reset=reset, pace=pace)


def usage_chart_readings(board, scope):
    """Read-only tails of the two usage ledgers for the weekly chart (appends are whole lines)."""
    def tail(path, limit=1 << 19):
        try:
            with open(path, "rb") as f:
                size = f.seek(0, 2)
                start = max(0, size - limit)
                f.seek(start)
                data = f.read()
        except OSError:
            return b""
        if start:
            data = data.partition(b"\n")[2]
        return data.rpartition(b"\n")[0]
    out = {"Claude": [], "Codex": []}
    for stamp, account, pct, reset in usage_history_rows(tail(board / "USAGE_HISTORY.tsv")):
        if account == "Claude":
            out["Claude"].append((stamp, pct, reset))
    if scope:
        for line in tail(board / "CODEX_VERIFIED_WEEKLY.tsv").splitlines():
            parts = line.split(b"\t")
            # Any login-file scope: a token refresh changes the scope but not the account's week; the chart
            # keeps only the readings of the current week (same reset) below.
            if len(parts) != 4:
                continue
            try:
                stamp, pct, reset = int(parts[1]), float(parts[2]), int(parts[3])
            except ValueError:
                continue
            if 0 <= pct <= 100 and 0 < reset - stamp <= WEEK:
                out["Codex"].append((stamp, pct, reset))
    if out["Codex"]:
        current = max(out["Codex"])[2]
        out["Codex"] = sorted({stamp: (stamp, pct, reset) for stamp, pct, reset in out["Codex"]
                               if abs(reset - current) < 6 * 3600}.values())
    for rows in out.values():
        rows.sort()
    return out


def usage_chart(readings, now, reset, used, start=None):
    """Hourly weekly-usage curve and forecast.

    Forecast: an hour-of-day profile of past consumption (exponential weights, half-life one day,
    smoothed over neighbouring hours), scaled so that it reproduces the last 24 hours; with less
    than two days of covered hours, the last-24-hour average rate. The band widens the forecast
    increments by the day-to-day spread of the profile ratio (at least 25 %)."""
    now = int(now)
    start = start or reset - WEEK  # a top-up restarts the count: the caller passes its time
    same = lambda a, b: abs(a - b) < 6 * 3600
    inc, cov = {}, {}
    prev = None
    for stamp, pct, r in readings:
        if stamp > now:
            break
        if prev and same(prev[2], r) and stamp > prev[0] and 0 <= pct - prev[1] and stamp - prev[0] <= 6 * 3600:
            t1, gap, d = prev[0], stamp - prev[0], pct - prev[1]
            h = t1 - t1 % 3600
            while h < stamp:
                part = min(h + 3600, stamp) - max(h, t1)
                inc[h] = inc.get(h, 0.0) + d * part / gap
                if gap <= 3 * 3600:
                    cov[h] = cov.get(h, 0) + part
                h += 3600
        prev = (stamp, pct, r)
    hod = lambda h: dt.datetime.fromtimestamp(h, ET).hour
    current = now - now % 3600
    full = {h: inc.get(h, 0.0) * 3600 / c for h, c in cov.items() if c >= 2700 and h < current}
    week = [(t, p) for t, p, r in readings if same(r, reset) and start - 600 <= t <= now]
    # Rate over the last 24 hours, or since the reset when the week is younger.
    begin = max(start, now - 86400)
    before = [p for t, p in week if t <= begin]
    if begin == start:
        base, since = 0.0, start
    elif before:
        base, since = before[-1], begin
    elif week:
        since, base = week[0]
    else:
        base, since = used, now
    hours = (now - since) / 3600
    rate = (used - base) / hours if hours >= 0.5 else None
    raw, weight = [0.0] * 24, [0.0] * 24
    for h, v in full.items():
        w = 0.5 ** ((now - h) / 86400)
        raw[hod(h)] += w * v
        weight[hod(h)] += w
    profile = None
    if len(full) >= 48 and all(weight):
        raw = [a / b for a, b in zip(raw, weight)]
        profile = [0.25 * raw[i - 1] + 0.5 * raw[i] + 0.25 * raw[(i + 1) % 24] for i in range(24)]
    scale, band = 1.0, 0.5
    if profile:
        expected = 0.0
        t = since
        while t < now:
            nt = min(now, t - t % 3600 + 3600)
            expected += profile[hod(t - t % 3600)] * (nt - t) / 3600
            t = nt
        if expected > 0.05:
            scale = min(5.0, max(0.2, (used - base) / expected))
        days = {}
        for h, v in full.items():
            day = dt.datetime.fromtimestamp(h, ET).date()
            a, e, n = days.get(day, (0.0, 0.0, 0))
            days[day] = (a + v, e + profile[hod(h)], n + 1)
        ratios = [a / e for a, e, n in days.values() if n >= 20 and e > 0.05]
        if len(ratios) >= 2 and statistics.mean(ratios) > 0:
            band = statistics.pstdev(ratios) / statistics.mean(ratios)
        band = min(0.8, max(0.25, band))
    elif rate is None:
        return None
    grid = start - start % 3600 + 3600
    actual = []
    i = 0
    for g in range(grid, now + 1, 3600):
        while i < len(week) and week[i][0] <= g:
            i += 1
        actual.append(week[i - 1][1] if i else None)
    mid = lo = hi = float(used)
    fc, fl, fh = [], [], []
    eta = None
    t = now
    while t < reset:
        nt = min(reset, t - t % 3600 + 3600)
        step = (scale * profile[hod(t - t % 3600)] if profile else max(rate, 0.0)) * (nt - t) / 3600
        if eta is None and mid < 100 <= mid + step and step > 0:
            eta = t + (100 - mid) / step * (nt - t)
        mid, lo, hi = mid + step, lo + step * (1 - band), hi + step * (1 + band)
        fc.append(mid); fl.append(lo); fh.append(hi)
        t = nt
    # Exhaustion time also beyond the reset, with the same hourly model (up to 60 days).
    while eta is None and t < now + 60 * 86400:
        nt = t - t % 3600 + 3600
        step = (scale * profile[hod(t - t % 3600)] if profile else max(rate, 0.0)) * (nt - t) / 3600
        if step <= 0 and not profile:
            break
        if mid < 100 <= mid + step and step > 0:
            eta = t + (100 - mid) / step * (nt - t)
        mid += step
        t = nt
    text = lambda values: ",".join("" if v is None else f"{v:.1f}".rstrip("0").rstrip(".") for v in values)
    method = (f"按一天各钟点的用量节奏（{len(full) / 24:.1f} 天记录，越近权重越大），"
              f"最近 24 小时用量是节奏的 {scale:.2f} 倍" if profile else "按最近 24 小时平均速度（记录不足两天）")
    return dict(start=start, now=now, reset=reset, actual=text(actual), fc=text(fc), lo=text(fl), hi=text(fh),
                rate=rate, method=method, eta=int(eta) if eta else None, band=band)

GOOGLE_GROUPS = (("Gemini", "gemini models"), ("Claude", "claude and gpt models"))
GOOGLE_PERIODS = (("5小时", "five hour limit remaining", 5 * 3600), ("本周", "weekly limit remaining", WEEK))
GOOGLE_LEDGER_LIMIT = 1 << 20


def google_quota_sample():
    """Google (Antigravity) quota from the CLI's /usage command: no model turn, no window keys.

    Prints one tab-separated line per group and period: group, limit, remaining %, reset (UTC)."""
    home = Path.home()
    work = home / ".cache" / "resboard_agy"
    proc = None
    try:
        work.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            [str(home / ".local/bin/agy"), "-p", "/usage", "--print-timeout", "20s",
             "--log-file", str(work / "agy.log")],
            cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True)
        out = proc.communicate(timeout=30)[0].decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
    stamp = int(time.time())
    groups = {label: name for name, label in GOOGLE_GROUPS}
    periods = {label: (name, length) for name, label, length in GOOGLE_PERIODS}
    sample = {}
    for line in out.splitlines():
        fields = [f.strip() for f in line.split("\t")]
        if len(fields) < 3:
            continue
        group, period = groups.get(fields[0].lower()), periods.get(fields[1].lower())
        if not group or not period or not re.fullmatch(r"(100|[0-9]{1,2})(\.[0-9]+)?%", fields[2]):
            continue
        reset = None
        if len(fields) > 3:
            try:
                reset = int(dt.datetime.strptime(fields[3], "%Y-%m-%dT%H:%M:%SZ")
                            .replace(tzinfo=dt.timezone.utc).timestamp())
            except ValueError:
                reset = None
            if reset is not None and not 0 < reset - stamp <= period[1]:
                reset = None
            elif reset is not None and reset - stamp >= period[1] - 180:
                # /usage reports "now + window length" while no window has started: that is no reset time.
                reset = None
        sample[f"Google {group} {period[0]}"] = (round(100 - float(fields[2][:-1]), 2), reset)
    return (stamp, sample) if sample else None


def google_quota(path, sample, now):
    """Google ledger GOOGLE_QUOTA.tsv (time, account, used %, reset; reset empty while the window has not
    started). A probe is appended when a value changes or 15 minutes after the last row of that account.
    Returns {account: [(time, used, reset), ...]} in time order, including the current probe."""
    names = {f"Google {g} {p}" for g, _ in GOOGLE_GROUPS for p, _, _ in GOOGLE_PERIODS}
    rows = {name: [] for name in names}
    now = int(now)
    try:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("Google quota ledger requires a regular file")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            size = os.fstat(fd).st_size
            start = max(0, size - GOOGLE_LEDGER_LIMIT)
            tail = os.pread(fd, size - start, start)
            if start:
                tail = tail.partition(b"\n")[2]
            complete, _, pending = tail.rpartition(b"\n")
            for line in complete.splitlines():
                fields = line.decode("utf-8", "replace").split("\t")
                if len(fields) != 4 or fields[1] not in names:
                    continue
                try:
                    stamp, used = int(fields[0]), float(fields[2])
                    reset = int(fields[3]) if fields[3] else None
                except ValueError:
                    continue
                if 0 <= used <= 100 and stamp <= now:
                    rows[fields[1]].append((stamp, used, reset))
            if sample:
                stamp, values = sample
                blob = []
                for name, (used, reset) in sorted(values.items()):
                    last = rows[name][-1] if rows[name] else None
                    if last is None or last[1:] != (used, reset) or stamp - last[0] >= 900:
                        blob.append(f"{stamp}\t{name}\t{used:g}\t{reset or ''}\n")
                if blob:
                    prefix = (b"time\taccount\tused_pct\treset_time\n" if size == 0
                              else b"\n" if pending else b"")
                    data = prefix + "".join(blob).encode("utf-8")
                    if os.write(fd, data) != len(data):
                        raise OSError("short Google quota write")
        finally:
            os.close(fd)
    except OSError as exc:
        print(f"Google quota ledger: {exc}", file=sys.stderr)
    if sample:
        stamp, values = sample
        for name, (used, reset) in values.items():
            if not rows[name] or rows[name][-1][0] < stamp:
                rows[name].append((stamp, used, reset))
    for series in rows.values():
        series.sort(key=lambda row: row[0])
    return rows


def usage_chart_short(readings, now, reset, used, period, step=600):
    """Curve of a short rolling window (the Google 5-hour limit) on a 10-minute grid.

    The window starts at its first use, so usage is 0 at the start. Forecast: the slope of the last
    60 minutes when they hold at least 20 minutes of readings, otherwise the average since the start;
    the band is +-50 %."""
    now = int(now)
    start = reset - period
    same = [(t, p) for t, p, r in readings if r is not None and abs(r - reset) < 600 and start - 60 <= t <= now]
    grid = start - start % step + step
    actual, i = [], 0
    for g in range(grid, now + 1, step):
        while i < len(same) and same[i][0] <= g:
            i += 1
        actual.append(same[i - 1][1] if i else None)
    recent = [(t, p) for t, p in same if t >= now - 3600] + [(now, used)]
    if recent[-1][0] - recent[0][0] >= 1200 and len({t for t, _ in recent}) >= 3:
        rate = statistics.linear_regression([(t - now) / 3600 for t, _ in recent], [p for _, p in recent]).slope
        method = "按最近 1 小时的速度"
    elif now - start >= 600:
        rate = used / ((now - start) / 3600)
        method = "按本窗口开始以来的平均速度"
    else:
        return None
    rate, band = max(rate, 0.0), 0.5
    # The limit stops use at 100 %: the forecast ends once even its lower bound is full (the page clamps).
    fc, fl, fh = [], [], []
    t = now - now % step + step
    while True:
        t = min(t, reset)
        inc = rate * (t - now) / 3600
        fc.append(used + inc); fl.append(used + inc * (1 - band)); fh.append(used + inc * (1 + band))
        if t >= reset or fl[-1] >= 100:
            break
        t += step
    eta = now + (100 - used) / rate * 3600 if rate > 0 and used < 100 else None
    text = lambda values: ",".join("" if v is None else f"{v:.1f}".rstrip("0").rstrip(".") for v in values)
    return dict(start=start, now=now, reset=reset, actual=text(actual), fc=text(fc), lo=text(fl), hi=text(fh),
                rate=rate, method=method, eta=int(eta) if eta else None, band=band)


def google_usage(rows, now):
    """Latest reading and curve of each Google account; an elapsed window is reported as expired."""
    usage, charts = {}, {}
    now = int(now)
    for name, series in rows.items():
        if not series:
            continue
        stamp, used, reset = series[-1]
        period = next(length for p, _, length in GOOGLE_PERIODS if name.endswith(" " + p))
        usage[name] = dict(percent=used, reset=reset, sampled_at=stamp,
                           expired=reset is not None and reset <= now)
        if reset is None or reset <= now or now - stamp > 1800:
            continue
        # A drop of 3 points or more is a top-up or a reset, not negative use: chart only what follows the last one.
        cut = max((i for i in range(1, len(series)) if series[i - 1][1] - series[i][1] >= 3), default=0)
        series = series[cut:]
        topup = series[0][0] if cut else None  # time of the first reading after the top-up
        # Rows written while no window was running have no reset time; the curve code compares reset times.
        series = [row for row in series if row[2] is not None]
        try:
            if period == WEEK:
                # Until the ledger holds half an hour of readings, the average since the window start.
                chart = (usage_chart(series, now, reset, used, topup)
                         or usage_chart_short(series, now, reset, used, period, 3600))
            else:
                chart = usage_chart_short(series, now, reset, used, period)
        except (ValueError, ZeroDivisionError, TypeError, statistics.StatisticsError) as exc:
            print(f"Google chart {name}: {exc}", file=sys.stderr)
            chart = None
        if chart and (chart.get("rate") or 0) >= 0:
            charts[name] = chart
    return usage, charts


def google_text_lines(s, chinese):
    """One text line per Google group for the terminal boards."""
    usage = s.get("google_usage") or {}
    lines = []
    for group, _ in GOOGLE_GROUPS:
        parts = []
        for period, _, _ in GOOGLE_PERIODS:
            u = usage.get(f"Google {group} {period}")
            label = period if chinese else {"5小时": "5h", "本周": "weekly"}[period]
            if not u:
                parts.append(f"{label} " + ("读不到" if chinese else "unreadable"))
                continue
            left = (u["reset"] - s["epoch"]) if u["reset"] else None
            reset = ("已到期" if chinese else "expired") if u["expired"] else (
                ("距重置 " if chinese else "reset in ") + (usage_duration(left) if left and left >= 86400
                                                          else f"{int(left // 3600)}h{int(left % 3600 // 60):02d}m")
                if left else ("未开始计时" if chinese else "not started"))
            parts.append(f"{label} {u['percent']:g}%  {reset}")
        age = max((u["sampled_at"] for k, u in usage.items() if k.startswith(f"Google {group} ")), default=None)
        stale = ""
        if age is not None and s["epoch"] - age > 600:
            stale = f"  （读数 {int((s['epoch'] - age) // 60)} 分钟前）" if chinese else f"  (sample age {int((s['epoch'] - age) // 60)}m)"
        title = f"Google {group} 组" if chinese else f"Google {group} group"
        lines.append(f"{title}  " + " | ".join(parts) + stale)
    return lines


def record_usage_history(path, s):
    now = int(s["epoch"])
    claude = s.get("claude_usage")
    if not claude:
        return {}
    try:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("usage history requires a regular file")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            size = os.fstat(fd).st_size
            start = max(0, size - USAGE_HISTORY_LIMIT)
            tail = os.pread(fd, size - start, start)
            if start:
                tail = tail.partition(b"\n")[2]
            complete, sep, pending = tail.rpartition(b"\n")
            rows = list(usage_history_rows(complete)) if sep else []
            last = max((r for r in rows if r[1] == "Claude" and r[0] <= now), default=None)
            resets = (claude_reset(claude, last, now),)
            trends = {}
            append = []
            for account, source, reset in zip(("Claude",), (claude,), resets):
                if reset is None or not 0 < reset - now <= WEEK:
                    continue
                used = source["percent"]
                points = [(r[0], r[2]) for r in rows if r[1] == account and r[3] == reset and r[0] <= now]
                points.append((now, used))
                trends[account] = usage_trend(rows, account, now, used, reset, usage_drop_start(points))
                append.append(f"{now}\t{account}\t{used}\t{reset}\n")
            if append:
                prefix = b"time\tsubscription\tused_pct\treset_time\n" if size == 0 else b"\n" if pending else b""
                blob = prefix + "".join(append).encode("ascii")
                if os.write(fd, blob) != len(blob):
                    raise OSError("short usage history write")
            return trends
        finally:
            os.close(fd)
    except OSError:
        s["usage_history_error"] = True
        return {}


def usage_duration(seconds):
    if seconds >= 10000 * 86400:
        return ">9999d"
    hours = max(0, int(seconds // 3600))
    return f"{hours // 24}d{hours % 24:02d}h"


def usage_rows(s, chinese):
    def missing(reason):
        zh, en = USAGE_REASONS[reason]
        return f"读不到（{zh}）" if chinese else f"unreadable ({en})"

    def age_minutes(timestamp, zh, en):
        if timestamp is None:
            return "-"
        minutes = int(max(0, s["epoch"] - timestamp) // 60)
        return f"{zh if chinese else en} {minutes}m"

    claude = s.get("claude_usage")
    raw_codex = s.get("codex_usage", {})
    codex = raw_codex.get("periods", {}).get("10080")
    sampled_at = raw_codex.get("sampled_at")
    age = "-"
    if codex:
        age = (age_minutes(sampled_at, "样本龄", "sample age")
               if sampled_at is not None and 0 < sampled_at <= s["epoch"] else missing("event_time"))
    if codex and codex["reset"] <= s["epoch"]:
        codex = None
        codex_reason = "expired"
    else:
        codex_reason = raw_codex.get("error", "no_record")
    if claude and claude.get("call_at") is not None:
        # The source window and the age of its call, and "stale" when no window called lately.
        observed = claude_source_text(claude, s["epoch"], chinese)
    else:
        observed = age_minutes(claude["captured"] if claude else None, "HUD截屏龄", "HUD capture age")
    window = "每周" if chinese else "weekly"
    lines = []
    for account, sample, age_label, reason in (
            ("Claude", claude, observed, "status"),
            ("Codex", codex, age, codex_reason)):
        if sample is None:
            lines.append(f"{account} {window}  {missing(reason)}  {age_label}")
            continue
        used = sample["percent"]
        reset_label = "距重置：" if chinese else "reset in: "
        exact = account == "Claude" and sample.get("reset_at") is not None
        reset = (sample["reset"] - s["epoch"] if account == "Codex"
                 else sample["reset_at"] - s["epoch"] if exact else hud_seconds(sample["reset"]))
        reset_display = usage_duration(reset)
        if account == "Claude" and not exact:
            reset_display = ("≈" if chinese else "~") + reset_display
        shown = f"{used:g}%"
        if account == "Claude" and sample.get("call_at") is not None:
            # Source and call age stand next to the number (the row end can be cut off).
            shown += f"（{age_label}）" if chinese else f" ({age_label})"
            age_label = ""
        td = s.get("usage_trends", {}).get(account)
        if not td:
            reason = "samples" if account == "Codex" else ("history" if s.get("usage_history_error") else "countdown")
            reset_text = reset_display if 0 < reset <= WEEK else missing("countdown")
            lines.append("  ".join(filter(None, (f"{account} {window}", shown, missing(reason),
                                                 reset_label + reset_text, age_label))))
            continue
        rate = td["rate"]
        pace = td["pace"]
        ahead = ("超前" if pace >= 0 else "落后") if chinese else ("ahead" if pace >= 0 else "behind")
        sign = "+" if pace >= 0 else ("−" if chinese else "-")
        pace_text = f"{ahead}{sign}{abs(pace):.0f}%"
        increments = []
        if rate is None:
            speed = eta_text = missing("week_start")
            projections = ""
        else:
            average = ("(周均)" if chinese else "(week avg)") if td["average"] else ""
            speed = f"{rate:.1f}%/h{average}" if abs(rate) < 1000 else f"{rate:.2g}%/h{average}"
            for hours in (1, 6, 12, 24):
                inc = rate * hours
                number = f"{inc:+.0f}" if abs(inc) < 1000 else f"{inc:+.2g}"
                full = ("（满）" if chinese else "(full)") if used + inc > 100 else ""
                increments.append((hours, inc, number, full))
            projections = ("·" if chinese else " | ").join(
                f"+{hours}h {number}%{full}" for hours, _, number, full in increments)
            basis = (("（按周均速度）" if chinese else " (week avg pace)") if td["average"]
                     else ("（按最近 24 小时速度）" if chinese else " (last 24h pace)"))
            if rate <= 0:
                eta_text = ("不会用完" if chinese else "no exhaustion") + basis
            else:
                eta = (100 - used) / rate * 3600
                before_reset = eta < td["reset"] - s["epoch"]
                eta_text = usage_duration(eta) + ((" ⚠" if chinese else " !") if before_reset else "") + basis
        eta_label = "到100%：" if chinese else "to 100%: "
        leading = (f"{account} {window}", shown, speed)
        row = "  ".join(filter(None, (*leading, projections, eta_label + eta_text,
                                      reset_label + reset_display, pace_text, age_label)))
        if chinese and width(row) > ZH_COLUMNS:
            # Compress the four horizon labels together, retaining their order and every flag.
            compact = "·".join(
                f"{number if abs(inc) < 1000 else f'{inc:+.0e}'.replace('e+0', 'e')}%{full}"
                for _, inc, number, full in increments)
            if compact:
                compact = "+1/6/12/24h:" + compact
            row = " ".join(filter(None, (*leading, compact, "满" + eta_text,
                                         "重置" + reset_display, pace_text, age_label)))
            if width(row) > ZH_COLUMNS:
                row = re.sub(r"e\+0?(?=[1-9])", "e", row)
                row = row.replace("（满）", "(满)").replace("+1/6/12/24h:", "1/6/12/24h:")
                row = row.replace("读不到（事件时间无效）", "读不到（无事件时间）")
        lines.append(row)
    return lines


def usage_rows_zh(s):
    """Two-line usage blocks, one blank line between the two subscriptions."""
    def missing(reason):
        zh, _ = USAGE_REASONS[reason]
        return f"读不到（{zh}）"

    claude = s.get("claude_usage")
    raw_codex = s.get("codex_usage", {})
    codex = raw_codex.get("periods", {}).get("10080")
    sampled_at = raw_codex.get("sampled_at")
    if codex and codex["reset"] <= s["epoch"]:
        codex = None
        codex_reason = "expired"
    else:
        codex_reason = raw_codex.get("error", "no_record")
    lines = []
    for account, sample, reason, timestamp in (
            ("Claude", claude, "status",
             claude["captured"] if claude else None),
            ("Codex", codex, codex_reason, sampled_at)):
        if lines:
            lines.append("")
        if sample is None:
            lines.append(f"{account} 每周  {missing(reason)}")
            lines.append(f"  速度 {missing(reason)}")
            continue
        used = sample["percent"]
        exact = account == "Claude" and sample.get("reset_at") is not None
        reset = (sample["reset"] - s["epoch"] if account == "Codex"
                 else sample["reset_at"] - s["epoch"] if exact else hud_seconds(sample["reset"]))
        reset_display = usage_duration(reset)
        if account == "Claude" and not exact:
            reset_display = "≈" + reset_display
        stale = ""
        shown = f"{used:g}%"
        if account == "Claude" and sample.get("call_at") is not None:
            # Source window and call age next to the number; "数据旧" when no window called lately.
            shown += f"（{claude_source_text(sample, s['epoch'], True)}）"
        elif (timestamp is not None and 0 < timestamp <= s["epoch"]
                and s["epoch"] - timestamp > 600):
            stale = "（数据旧）"
        td = s.get("usage_trends", {}).get(account)
        if not td:
            reason = "samples" if account == "Codex" else ("history" if s.get("usage_history_error") else "countdown")
            reset_text = reset_display if 0 < reset <= WEEK else missing("countdown")
            lines.append(f"{account} 每周 {shown}   距重置：{reset_text}{stale}")
            lines.append(f"  {missing(reason)}")
            continue
        rate = td["rate"]
        pace = td["pace"]
        ahead = "超前" if pace >= 0 else "落后"
        sign = "+" if pace >= 0 else "−"
        pace_text = f"{ahead} {sign}{abs(pace):.0f}%"
        if rate is None:
            speed = missing("week_start")
            projections = ""
            eta_text = missing("week_start")
        else:
            average = "（周均）" if td["average"] else ""
            speed = f"{rate:.1f}%/h{average}" if abs(rate) < 1000 else f"{rate:.2g}%/h{average}"
            parts = []
            for hours in (1, 6, 12, 24):
                inc = rate * hours
                number = f"{inc:+.0f}" if abs(inc) < 1000 else f"{inc:+.2g}"
                full = "（满）" if used + inc > 100 else ""
                parts.append(f"+{hours}h {number}%{full}")
            projections = " · ".join(parts)
            basis = "（按周均速度）" if td["average"] else "（按最近 3 小时速度）"
            if rate <= 0:
                eta_text = "不会用完" + basis
            else:
                eta = (100 - used) / rate * 3600
                before_reset = eta < td["reset"] - s["epoch"]
                eta_text = usage_duration(eta) + (" ⚠" if before_reset else "") + basis
        lines.append(f"{account} 每周 {shown}   到 100%：{eta_text}   距重置：{reset_display}{stale}")
        line2 = f"  速度 {speed}   {pace_text}"
        if projections:
            line2 += f"   {projections}"
        lines.append(line2)
    if s.get("google_usage"):
        lines.append("")
        lines.extend(google_text_lines(s, True))
    # The Codex usage source (s["codex_source"]) is kept in the board log/snapshot only and no longer printed on
    # screen.
    return lines


def render_md(s):
    windows, u, loc = s["windows"], s[CLUSTER], s["local"]
    idle_lanes = [w["name"] for w in windows if window_kind(w["name"]) == 1 and w["state"] == "IDLE"]
    idle_strong = [w["name"] for w in windows if window_kind(w["name"]) == 0 and w["state"] == "IDLE"]
    idle_cores = [f"{host} {host_cpu(loc[host])[1]}" if host_cpu(loc[host]) else f"{host} UNAVAILABLE"
                  for host in HOSTS]
    parts = u.get("parts", {})
    cluster_idle = [f"{p} {parts[p]['cpu'][1]}" if p in parts and "cpu" in parts[p] else f"{p} UNAVAILABLE"
                  for p in PARTS[:2]]
    pending = u.get("pending", [])
    queue_err = u.get("error") or u.get("queue_error")
    acct_err = u.get("error") or u.get("accounting_error")
    summary = [
        f"# Resource board  {s['ts_et']}", "", "WEEKLY SUBSCRIPTION USAGE",
        *("  " + values for values in usage_rows(s, False)),
        *("  " + values for values in (google_text_lines(s, False) if s.get("google_usage") else [])), "", "SUMMARY",
        f"  idle local lanes : {len(idle_lanes)} {' '.join(idle_lanes)}",
        f"  idle strong win  : {len(idle_strong)} {' '.join(idle_strong)}",
        "  idle local cores : " + " | ".join(idle_cores),
        T("  @CLUSTER@ idle cpu   : ") + " | ".join(cluster_idle),
        "  pending / longest: " + (unavailable(queue_err) if queue_err else
          f"{len(pending)} / {elapsed(pending[0]['wait']) if pending else '-'}"),
        "  NEAR_LIMIT / fail: " + (unavailable(queue_err) if queue_err else str(len(u.get("near", []))))
        + " / " + (unavailable(acct_err) if acct_err else f"{len(u.get('failures', []))} (24h COMPLETED {len(u.get('finished', []))})"),
        "  STOP_NEW_ROWS    : " + (", ".join(k.replace(":", " ") + " " + v for k, v in s["disks_below_floor"]) or "no known disk below floor"),
    ]
    rows_windows = [row(("window", "tool / model", "context", "state", "task", "idle"), (13, 28, 22, 12, 30, 9))]
    if s["windows_error"]:
        rows_windows = [unavailable(s["windows_error"])]
    for w in windows:
        rows_windows.append(row((w["name"], f"{w['tool']} {w['model']} {w['lane_host']}", w["context"],
                                 w["state"], w["task"], elapsed(w["idle_s"])), (13, 28, 22, 12, 30, 9)))
        if w.get("error"):
            rows_windows.append(f"  {w['name']}: " + unavailable(w["error"]))
    cluster = []
    if u.get("error"):
        cluster.append(unavailable(u["error"]))
    else:
        cluster += ["partition | CPU alloc/idle/other/total | memory used/free GB | GPU idle/total (overlapping features)"]
        for p in PARTS:
            d = parts[p]
            if d.get("error"):
                cluster.append(f"  {p}: " + unavailable(d["error"]))
            else:
                memory = pair(d["memory_mib"], 2**20)
                suffix = f" ({d['memory_missing']} nodes unreported)" if d["memory_missing"] else ""
                cluster.append(f"  {p:<22} {'/'.join(map(str, d['cpu']))} | {memory}{suffix}")
                if p in GPU_PARTS:
                    cluster += textwrap.wrap(slurm_gpus(d), width=145, initial_indent="    ", subsequent_indent="    ")
        cluster.append("  /work used/free GB: " + (unavailable(u["disk_error"]) if u["disk_error"] else pair(u["work"], 1)))
        if queue_err:
            cluster.append("  squeue: " + unavailable(queue_err))
        else:
            cluster.append("  our jobs: " + (" ".join(f"{key}={n}" for key, n in sorted(u["states"].items())) or "none"))
            cluster.append("  longest PENDING (wait/reason):")
            cluster.extend(f"    {j['id']} {elapsed(j['wait'])} {j['reason']}" for j in pending[:10])
            cluster.extend(f"    NEAR_LIMIT {j['id']} {j['name']} {j['elapsed']}/{j['limit']} {j['pct']:.1f}%"
                         for j in u["near"])
        if acct_err:
            cluster.append("  sacct: " + unavailable(acct_err))
        else:
            completed_n = len(u.get("finished", []))
            cancelled_n = len(u.get("cancelled", []))
            cluster.append(
                f"  last-24h COMPLETED ({completed_n}), failures ({len(u['failures'])})"
                + (f", cancelled ({cancelled_n})" if cancelled_n else "")
                + ":"
            )
            cluster.extend(f"    {f['id']} {f['name']} {f['state']} {f['elapsed']}" for f in u["failures"][:12])
    local = []
    for host in HOSTS:
        d = loc[host]
        if d.get("error"):
            local.append(f"  {host}: " + unavailable(d["error"]))
            if d.get("queue_only"):
                # The queue was read, so its jobs and cores are still shown.
                when = hhmm(d.get("local_last_good"))
                # A queue replayed from the cache is named with its read time and age.
                cached_at = d.get("slurm_cached_at")
                queue_text = ("queue read OK" if cached_at is None else
                              f"queue from cache read {hhmm(cached_at)} ({max(0, int(s['epoch'] - cached_at))} s old)")
                local.append("    local process data unavailable" + (f" since {when}" if when else "")
                             + f"; {queue_text}: {sum(j.get('slurm') is not None for j in d.get('jobs') or [])} Slurm jobs"
                             + (f", Slurm cores idle/alloc/total {d['slurm_cpu']['idle']}/{d['slurm_cpu']['alloc']}/"
                                f"{d['slurm_cpu']['total']}" if isinstance(d.get("slurm_cpu"), dict) else ""))
                local.extend("    " + note for note in d.get("board_notes_en") or [])
            continue
        local.append(f"  {host}: CPU busy/idle/total {'/'.join(map(str, host_cpu(d)))} "
                     f"load1/5 {'/'.join(d['load'] or ['-'])} memory used/free GB {pair(d['memory'], 1)}")
        for disk in DISKS[host]:
            value = (pair(d["disks"][disk], 1) if disk in d["disks"]
                     else unavailable(d["disk_errors"][disk]))
            local.append(f"    {disk} disk used/free GB {value}")
        local += textwrap.wrap("GPU memory used/free GB " + local_gpus(d), width=145,
                                initial_indent="    ", subsequent_indent="    ")
        if host == SERVER and d["gpu_error"]:
            lanes = sorted({w["lane_host"] for w in windows if w["lane_host"].startswith(SERVER_TITLE)})
            local.append("    GPU lane assignments: " + (", ".join(lanes) or "none visible"))
        # The marker precedes the core list, which the line crop may cut.
        local.append("    unregistered busy cores " + ("(process scan incomplete) " if d.get("proc_scan_partial") else "")
                     + compact_cores(d["unregistered_busy"]))
        local.extend("    " + note for note in d.get("board_notes_en") or [])
    core = [f"  {c['host']} {c['cores']} {c['run']} owner={c['owner']} since={c['since']} elapsed={c.get('elapsed', '-')}"
            + (" RESERVED" if c.get("state") == "RESERVED" else " STALE" if c.get("stale") else "")
            for c in s["cores"]] or ["  (no pinned rows)"]
    process = []
    for host, d in loc.items():
        process.extend(f"  {host} pid={p['pid']} CPU={p['pcpu']}% RSS={p['rss_kib']}KiB "
                       f"affinity={p['affinity'] or '-'} {'UNREGISTERED ' if p['unregistered'] else ''}{p['program']}"
                       for p in d.get("procs", []) if "program" in p and "rss_kib" in p)
    groups = [(T("WINDOWS (tmux @TMUX_SESSION@)"), rows_windows), (T("@CLUSTER_UPPER@ (read-only)"), cluster),
              ("LOCAL MACHINES", local), ("CORE MAP (CORES.tsv)", core), ("TOP PYTHON", process)]
    lines = [crop(line, 174) for line in summary]
    # Allocate finite fair budgets, each section retains its heading. All details remain in history even when the
    # readable board reaches the ceiling.
    limits = [3000, 1840, 1540, 600, 350]
    for (title, rows), limit in zip(groups, limits):
        lines += ["", title]
        used = 0
        for line in rows:
            line = crop(line, 150)
            if used + len(line) + 1 > limit - 35:
                lines.append("  ... see history for full rows")
                break
            lines.append(line)
            used += len(line) + 1
    return "\n".join(lines).encode("ascii", "replace")[:8191].decode("ascii").rstrip() + "\n"


ZH_ROWS = 82
ZH_COLUMNS = 130
USAGE_REASONS = {
    "samples": ("有效样本不足或太旧", "insufficient or stale measured samples"),
    "hud": ("HUD未显示", "HUD omitted"),
    "status": ("各窗口状态文件里没有本周读数", "no current-week reading in the pane status files"),
    "tmux": ("窗口不可用", "tmux unavailable"),
    "no_file": ("无记录文件", "no rollout file"),
    "no_record": ("记录缺字段", "quota fields missing"),
    "read": ("读取失败", "read failed"),
    "timeout": ("读取超时", "timed out"),
    "expired": ("窗口已过期", "quota window expired"),
    "history": ("用量历史暂不可用", "usage history unavailable"),
    "countdown": ("重置未确认", "reset unconfirmed"),
    "week_start": ("本周刚开始", "weekly window just started"),
    "event_time": ("事件时间无效", "quota event time unavailable"),
}
OPERATIONS_WINDOWS = {"mover", "resboard"}
ALERT_LABELS = {
    "IDLE_LANES": "空闲窗口", "PENDING": "排队超时", "NEAR_LIMIT": "快到时限",
    "FAILED": "作业失败", "DISK": "停止提交", "STALE_CORES": "空闲预留核",
}
FAIL_LABELS = {
    "TIMEOUT": "超时", "FAILED": "失败", "OUT_OF_MEMORY": "内存不足",
    "PREEMPTED": "被抢占", "NODE_FAIL": "节点故障", "CANCELLED": "已取消",
}
RESOURCE_WIDTHS = (21, 14, 15, 26, 37)
JOB_WIDTHS = (11, 25, 6, 16, 6, 18)
WINDOW_WIDTHS = (10, 21, 17, 10, 16, 9)


def plain_row(values, widths):
    cells = [crop(v, w) for v, w in zip(values, widths)]
    return "  ".join(v + " " * (w - width(v)) for v, w in zip(cells, widths)).rstrip()


def wrap_chunks(value, max_width):
    # Split a cell into chunks that each fit the column; no "..." truncation.
    # Parenthesised markers are atomic: they move to the next line whole.
    text = tidy(value)
    if width(text) <= max_width:
        return [text]
    segments = re.findall(r"（[^（）]*）|\([^()]*\)|\[[^\[\]]*\]|.", text, re.S)
    chunks, current, used = [], "", 0
    for segment in segments:
        w = width(segment)
        if used + w > max_width and current:
            chunks.append(current)
            current, used = "", 0
        current += segment
        used += w
    if current:
        chunks.append(current)
    return chunks


def row_lines(values, widths):
    # A data row: cells that do not fit wrap onto continuation lines.
    cells = [tidy(v) for v in values]
    if all(width(cell) <= w for cell, w in zip(cells, widths)):
        return [plain_row(cells, widths)]
    chunks = [wrap_chunks(cell, w) if width(cell) > w else [cell]
              for cell, w in zip(cells, widths)]
    lines = []
    for i in range(max(len(chunk) for chunk in chunks)):
        lines.append(plain_row([chunk[i] if i < len(chunk) else "" for chunk in chunks], widths))
    return lines


def band(label):
    line = "════ " + label
    return line + "═" * max(0, 79 - width(line))


def known(value):
    return value if value and value.lower() not in {"n/a", "unknown"} else "-"


def window_registry(board):
    registry = {}
    for line in read(board / "WINDOWS.tsv").splitlines():
        fields = [field.strip() for field in line.split("\t")]
        if len(fields) == 6 and fields[0] not in ("", "window"):
            name, _, model, effort, host, _ = fields
            registry[name] = dict(model=model, effort=effort, host=host)
    return registry


def mover_status(board):
    # The first line is the mover's display text. Remaining lines are history.
    try:
        with (board / "MOVER_STATUS.txt").open(encoding="utf-8") as stream:
            return stream.readline().removesuffix("\n") or "搬运：-"
    except FileNotFoundError:
        return "搬运：-"


def copy_mode_guard(board):
    # A frozen board is the resboard pane stuck in tmux copy-mode: the screen
    # keeps an old frame while the loop writes new ones. If the pane has been in
    # copy-mode for more than 10 minutes, cancel it before redrawing.
    stdout, error = command(["tmux", "list-windows", "-t", TMUX_SESSION, "-F",
                             "#{window_index}\t#{window_name}\t#{pane_in_mode}"],
                            timeout=USAGE_TIMEOUT)
    if error:
        return
    now_epoch = dt.datetime.now(ET).timestamp()
    for line in stdout.splitlines():
        fields = line.split("\t", 2)
        if len(fields) != 3 or fields[1] != "resboard":
            continue
        index, _, in_mode = fields
        state = board / ".copy-mode-since"
        if in_mode == "1":
            raw = read(state).strip()
            if not raw.isdigit():
                atom(state, str(int(now_epoch)))
            elif now_epoch - int(raw) > 600:
                command(["tmux", "send-keys", "-t", f"{TMUX_SESSION}:{index}", "-X", "cancel"],
                        timeout=USAGE_TIMEOUT)
        elif state.exists():
            state.unlink()


def resboard_pane_size():
    # The (width, height) of the tmux pane "<session>:resboard", or (None, None) when it cannot be measured.
    stdout, error = command(["tmux", "list-windows", "-t", TMUX_SESSION, "-F",
                             "#{window_index}\t#{window_name}"], timeout=USAGE_TIMEOUT)
    if error:
        return None, None
    for line in stdout.splitlines():
        index, sep, name = line.partition("\t")
        if not sep or name != "resboard":
            continue
        size, size_error = command(["tmux", "display-message", "-p", "-t", f"{TMUX_SESSION}:{index}",
                                    "#{pane_width} #{pane_height}"], timeout=USAGE_TIMEOUT)
        if size_error:
            return None, None
        parts = size.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            return int(parts[0]), int(parts[1])
        return None, None
    return None, None


def alert_counts(s):
    counts = {}
    for key in s.get("active", []):
        kind = key.partition(":")[0]
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def memory_cell(pair_values, unit, total=None):
    if pair_values is None:
        return "-"
    used, free = pair_values
    total = used + free if total is None else total
    return f"{free * unit / 1e9:.0f} / {total * unit / 1e9:.0f}"


def free_disk(disks, path, label):
    return f"{label} {disks[path][1] / 1e9:.0f}" if path in disks else f"{label} -"


def lane_gpu_cell(host, registry):
    cards = {}
    for meta in registry.values():
        match = re.fullmatch(T(r"(@SERVER@|@WSLHOST@|@CONTROL@) (@SERVER_GPU@|(?:WSL )?GPU)[ -]?(\d+)"),
                             meta["host"], re.IGNORECASE)
        if match and match[1].lower() == host:
            cards[match[3]] = match[2].upper()
    if not cards:
        return "-"
    label = T(" @SERVER_GPU@") if set(cards.values()) == {SERVER_GPU} else ""
    return f"{len(cards)} 张{label} 给本地模型"


def zh_resources(s):
    u, local = s[CLUSTER], s["local"]
    lines = [band("资源（空闲 / 总数）"), plain_row(
        ("平台", "CPU 核", "内存 GB", "磁盘空闲 GB", "GPU（≥23 GB 卡）"), RESOURCE_WIDTHS)]
    work = free_disk({"/work": u["work"]} if u.get("work") else {}, "/work", "/work")
    for part in (*PARTS[:4], "gpu-combined", ARM_GPU_PARTITION):
        d = u.get("parts", {}).get(part, {})
        combined = part == "gpu-combined"
        name = (f"{CLUSTER_TITLE} GPU（{len(X86_GPU_PARTS)} 分区）" if combined
                else ARM_GPU_TITLE if part == ARM_GPU_PARTITION else f"{CLUSTER_TITLE} {part}")
        cpu = f"{d['cpu'][1]} / {d['cpu'][3]}" if "cpu" in d else "-"
        gpu = "-"
        if (combined or part == ARM_GPU_PARTITION) and "cpu" in d and not d.get("gpu_error"):
            feature = d["gpu"].get("vram23", {"idle": 0, "total": 0})
            gpu = f"{feature['idle']} / {feature['total']} 空闲"
        cells = (cpu, memory_cell(d.get("memory_mib"), 2**20),
                 work if part == "cpu" else "同上", gpu)
        lines.append(plain_row((name, *cells), RESOURCE_WIDTHS))
    labels = {"/": "WSL", "/mnt/d": "D:", "/mnt/c": "C:", "/home": "/home", "/data": "/data"}
    for host in HOSTS:
        d = local[host]
        counts = host_cpu(d)
        cpu = f"{counts[1]} / {counts[2]}" if counts else "-"
        disks = " · ".join(free_disk(d.get("disks", {}), p, labels[p]) for p in DISKS[host])
        lines.append(plain_row((HOST_TITLES[host], cpu, memory_cell(d.get("memory"), 1, d.get("memory_total")),
                                disks, lane_gpu_cell(host, s.get("window_registry", {}))), RESOURCE_WIDTHS))
    return lines


def array_rows(jobs, completed):
    groups = {}
    for job in jobs:
        match = re.fullmatch(r"(\d+)_\d+(?:\+\d+)?", job["id"])
        key = match[1] if match else job["id"]
        group = groups.setdefault(key, dict(id=key, array=False, partitions={}, tasks={}))
        group["array"] |= bool(match)
        group["partitions"].update(dict.fromkeys(filter(None, job["partitions"])))
        group["tasks"].setdefault(job["id"], job)
    for group in groups.values():
        tasks = list(group.pop("tasks").values())
        group["running"] = [j for j in tasks if j["state"] == "RUNNING"]
        group["pending"] = [j for j in tasks if j["state"] == "PENDING"]
        group["first"] = tasks[0]
        group["done"] = completed.get(group["id"], 0)
    return groups.values()


def clock_minutes(value):
    if value is None:
        return "-"
    mins = max(0, int(value)) // 60
    return f"{mins // 60}:{mins % 60:02d}"


def job_widths(rows, header):
    natural = [max(map(width, values)) for values in zip(header, *rows)]
    widths = list(JOB_WIDTHS)
    for col in (0, 2, 3, 4):
        widths[col] = max(widths[col], natural[col])
    # The name column takes all remaining budget; what still does not fit wraps
    # onto continuation lines, and the state/time/progress columns are never cut.
    budget = ZH_COLUMNS - 2 * (len(widths) - 1) - (sum(widths) - widths[1])
    widths[1] = max(widths[1], min(natural[1], budget))
    excess = sum(widths) + 2 * (len(widths) - 1) - ZH_COLUMNS
    for col, minimum in ((5, width(header[5])), (2, natural[2]),
                         (3, natural[3]), (4, natural[4]), (0, width(header[0]))):
        cut = min(max(0, excess), widths[col] - minimum)
        widths[col] -= cut
        excess -= cut
    return widths


def resolve_job_name(name, job_id, include_id):
    # The name is not cropped here; row_lines wraps it onto continuation lines.
    if not include_id:
        return name
    return name + f" [{job_id}]"


def task_key(t):
    # Task key: (window, normalized task_id). The normalized task_id drops
    # parenthetical annotations (from the first "(" onward) and collapses
    # whitespace, so "COPY1 r4 (NOGO ...)" and "COPY1 r4" are one task.
    base = t["task"].split("(", 1)[0]
    return (t["window"].strip().lower(), " ".join(base.split()))


def since_key(since):
    # "MM-DD HH:MM" -> comparable tuple; unparseable -> (0, 0, 0, 0).
    try:
        date_part, time_part = since.split()
        month, day = date_part.split("-")
        hour, minute = time_part.split(":")
        return (int(month), int(day), int(hour), int(minute))
    except (ValueError, AttributeError):
        return (0, 0, 0, 0)


def latest_tasks(tasks):
    # The latest row per task key (max since; on a tie the later file row wins).
    latest = {}
    for t in tasks:
        key = task_key(t)
        cur = latest.get(key)
        if cur is None or since_key(t["since"]) >= since_key(cur["since"]):
            latest[key] = t
    return latest


def latest_by_window(tasks):
    # The latest row per window (max since); the window table shows one task per window.
    latest = {}
    for t in tasks:
        window = t["window"].strip().lower()
        cur = latest.get(window)
        if cur is None or since_key(t["since"]) >= since_key(cur["since"]):
            latest[window] = t
    return latest


def infer_kind(run):
    # Best-effort classification of a core run that has no registered kind.
    # Terminal-only tests go to group B even when the name also carries a
    # training keyword (e.g. "TRAIN1 direct (tests)").
    text = run.lower()
    if any(k in text for k in ("rehearsal", "演练", "smoke", "rehearse", "dry-run", "dryrun")):
        return "rehearsal"
    if re.search(r"\b(tests?|pytest|unittest)\b", text):
        return "tool"
    if any(k in text for k in ("fit", "train", "teach", "warm", "sched", "replay")):
        return "train"
    if any(k in text for k in ("sim", "episode", "rollout")):
        return "sim"
    return "tool"


def zh_jobs(s):
    u = s[CLUSTER]
    local = s["local"]
    counts = {"在跑": 0, "排队": 0, "待跑": 0, "预留": 0}
    body_a, body_b, body_c = [], [], []
    foot, diagnostics = [], []
    error = u.get("error") or u.get("queue_error")
    # Partial or failed reads of a local machine.
    for host in HOSTS:
        diagnostics.extend(HOST_TITLES[host] + "：" + note for note in local[host].get("board_notes_zh") or [])
    if error:
        diagnostics.append(T("@CLUSTER_TITLE@：") + unavailable(error, True))
    else:
        owners = {t["task"]: t["owner"] for t in s["tasks"]}
        groups = list(array_rows(u["jobs"], u.get("completed", {})))
        names = {}
        for group in groups:
            key = group["first"]["name"]
            names[key] = names.get(key, 0) + 1
        for g in sorted(groups, key=lambda group: (not group["running"],
                           -max((j["wait"] or 0 for j in group["pending"]), default=0))):
            running, pending = g["running"], g["pending"]
            if running:
                j = max(running, key=lambda j: j["pct"] if j["pct"] is not None else -1)
                state, duration = "在跑", seconds(j["elapsed"])
            elif pending:
                j = max(pending, key=lambda j: j["wait"] or 0)
                state, duration = "排队", j["wait"]
            else:
                j = g["first"]
                state, duration = j["state"], None
            if state in counts:
                counts[state] += 1
            progress = f"{j['pct']:.0f}%" if j["pct"] is not None else "-"
            if g["array"]:
                done = "?" if u.get("array_error") else g["done"]
                progress = f"{len(running)}/{len(pending)}/{done}"
            display_name = resolve_job_name(j["name"], g["id"], g["array"] or names[g["first"]["name"]] > 1)
            body_a.append((T("@CLUSTER_TITLE@ ") + ",".join(g["partitions"]), display_name, state,
                           f"{clock_minutes(duration)} / {clock_minutes(seconds(j['limit']))}",
                           progress, owners.get(j["name"], "-")))
    now_dt = dt.datetime.fromtimestamp(s["epoch"], ET)
    dead = {tuple(pair) for pair in s.get("dead_pids", [])}
    latest = latest_tasks(s["tasks"])
    # The job-name column is widened to 38 display columns. This keeps the state column at r6+2 = 8 and shows the
    # confirmed-missing marker as 已结束? (7 display columns, no full-width brackets) so it fits. All other columns keep
    # the r6 widths. No wrapping (C4).
    widths = list(JOB_WIDTHS)
    widths[1] = 38
    widths[2] = 8

    def stale_mark(since):
        # A source line older than 2 h without an update is marked "（旧）" on the same line.
        since_epoch = parse_timestamp(since, now_dt)
        return "（旧）" if since_epoch is not None and s["epoch"] - since_epoch > 7200 else ""

    def with_stale(name_text, since):
        # Reserve space for the （旧） marker before cropping the name, so the marker is always visible even on a long
        # name.
        stale = stale_mark(since)
        if not stale:
            return name_text
        return crop(name_text, widths[1] - width(stale)) + stale

    for host in HOSTS:
        title, data = HOST_TITLES[host], local[host]
        for run in s["cores"]:
            if run["host"] == host:
                name = re.sub(r"\s*\(pid\s+\d+[^)]*\)\s*$", "", run["run"], flags=re.IGNORECASE)
                suffix = f"（核 {run['cores']}）"
                kind = run.get("kind") or infer_kind(run["run"])
                inferred = not run.get("kind")
                if kind == "rehearsal":
                    mark = "（演练）" + ("（推断）" if inferred else "")
                else:
                    mark = "（推断）" if inferred else ""
                label = with_stale(name + suffix + mark, run["since"])
                gone = (run["host"], core_pid(run)) in dead
                state = ("预留" if run.get("state") == "RESERVED"
                         else "已结束?" if gone else "在跑")
                row = (title, label, state,
                       f"{clock_minutes(seconds(run.get('elapsed', '-')))} / -", "-", run["owner"])
                (body_a if kind in ("sim", "train", "rehearsal") else body_b).append(row)
                if state in counts:
                    counts[state] += 1
        for t in latest.values():
            if leading_token(t["state"]) == "QUEUED" and t["window"].strip().lower() == host:
                body_c.append((title, with_stale(t["task"], t["since"]), "待跑", "-", "-", t["owner"]))
                counts["待跑"] += 1
    for t in latest.values():
        if leading_token(t["state"]) == "QUEUED" and t["window"].strip().lower() not in HOSTS:
            body_c.append(("未定", with_stale(t["task"], t["since"]), "待跑", "-", "-", t["owner"]))
            counts["待跑"] += 1
    # Live Slurm jobs from s["local"][host]["jobs"] (RUNNING/PENDING, not 登记残留) are listed first, before the
    # registration leftovers; the job id leads the name so the 38-column crop can never cut it off. Only the stale
    # rows after them may be truncated by section_preview.
    body_live = []

    def live_secs(value):
        # elapsed is int seconds from the queue, or an etime string from a
        # process; limit/wait are int seconds. seconds() parses etime strings.
        if value is None:
            return None
        return value if isinstance(value, int) else seconds(value)

    for host in HOSTS:
        title = HOST_TITLES[host]
        for j in local[host].get("jobs") or []:
            sid = j.get("slurm")
            if not sid or j.get("check") in ("登记残留", "队列不可用"):
                continue
            state = j.get("state") or ("在跑" if j.get("pid") is not None else None)
            if state not in ("在跑", "运行", "排队", "等待"):
                continue
            body_live.append((title, f"{sid} {j['name']}", state,
                              f"{clock_minutes(live_secs(j.get('elapsed')))} / "
                              f"{clock_minutes(live_secs(j.get('limit')))}",
                              "-", known(j.get("owner"))))

    busy = []
    for host in HOSTS:
        d = local[host]
        ncores = max(0, len(d.get("unregistered_busy", [])) - (d.get("slurm_unpinned_cpus") or 0))
        if ncores:
            nproc = sum(bool(p.get("unregistered")) for p in d.get("procs", []))
            processes = f"{nproc} 个进程 " if nproc else ""
            busy.append(f"{HOST_TITLES[host]} {processes}{ncores} 核"
                        + ("（进程扫描不完整）" if d.get("proc_scan_partial") else ""))
    foot.append("未登记占用：" + (" · ".join(busy) or "无"))
    accounting = u.get("error") or u.get("accounting_error")
    if accounting:
        foot.append("最近 24 小时完成/失败 " + unavailable(accounting, True))
    else:
        failures = u.get("failures", [])
        completed_n = len(u.get("finished", []))
        gone = len(u.get("cancelled", []))
        prefix = (
            f"最近 24 小时完成 {completed_n} 项，失败 {len(failures)} 项"
            + (f"（另有主动取消 {gone} 项）" if gone else "")
            + "："
        )
        entries = [f"{f['id']} {FAIL_LABELS[f['state']]}" for f in failures[:5]]
        shown = len(entries)
        while True:
            suffix = "…（其余见 BOARD.md）" if shown < len(failures) else ""
            detail = prefix + ("、".join(entries[:shown]) or ("无" if not failures else "")) + suffix
            if width(detail) <= ZH_COLUMNS or not shown:
                break
            shown -= 1
        foot.append(detail)
    # ONE "作业" section with ONE header row; the three kinds (simulation/training, terminal commands, pending) are
    # separated only by a single blank line, like the window section. No wrapping: a name that does not fit is cut
    # with "…" (the （旧） marker is reserved, item 1).
    header = ("平台", "作业", "状态", "已运行 / 时限", "进度", "负责")
    header_line = plain_row(header, widths)
    bodies = [[plain_row(row, widths) for row in rows] for rows in (body_live, body_a, body_b, body_c)]
    return bodies, header_line, diagnostics, foot


def window_group(name, host):
    if name.startswith("claude") or name == DISPLAY_WINDOW:
        return 0
    if name.startswith("codex"):
        return 1
    if name.lower().startswith(("27b_", "mm_", "ds_")):
        return 2
    return 3


def zh_windows(s):
    windows = [w for w in s["windows"] if w["name"] not in OPERATIONS_WINDOWS]
    busy = sum(w["state"] == "WORKING" for w in windows)
    idle = sum(w["state"] == "IDLE" for w in windows)
    groups = [[] for _ in range(4)]
    registry = s.get("window_registry", {})
    missing_context = []
    missing_registry = []
    for window in windows:
        state = window["state"]
        label = ("忙" if state == "WORKING" else f"空闲 {int(window['idle_s'] // 60)} 分"
                 if state == "IDLE" else "-")
        meta = registry.get(window["name"])

        def registry_field(key, label_name):
            # A missing registry row or an empty field is unavailable; a literal
            # "-" in the file is a valid "none" value and is not flagged.
            if meta is None:
                missing_registry.append((window["name"], label_name, "无注册行"))
                return "-"
            raw = meta.get(key) or ""
            if raw == "":
                missing_registry.append((window["name"], label_name, "字段空"))
                return "-"
            return known(raw)

        parsed_model = known(window.get("model", "n/a"))
        model = parsed_model if parsed_model != "-" else registry_field("model", "模型")
        effort = registry_field("effort", "effort")
        host = registry_field("host", "机器")
        model_effort = f"{model} / {effort}" if model != "-" or effort != "-" else "-"
        context_match = re.search(r"(\d+(?:\.\d+)?)%", window["context"])
        if context_match:
            percent = float(context_match[1])
            context = f"{percent:g}%" + (" ⚠" if percent >= 80 else "")
            if "（估）" in window["context"]:
                context += "（估）"
        else:
            context = "--"
            missing_context.append((window["name"],
                                    "无日志" if window["name"].startswith("codex")
                                    else "未校准" if window["name"].startswith("gemini") else "无"))
        row = (window["name"], model_effort, host, label, known(window["task"]), context)
        # Match the existing 30-minute idle-lane threshold and keep assigned tasks visible.
        merge_name = (window["name"] if window_kind(window["name"]) == 1 and state == "IDLE"
                      and window["idle_s"] >= 1800 and row[4] == "-" else None)
        groups[window_group(window["name"], host)].append((row, merge_name))
    # Fixed r6 column widths; the state/idle column is widened by 2 so the idle time is never cut. It widens the task
    # column to 26. No wrapping: long cells are cropped with "…". (The r4 dynamic widening and wrapping are removed.)
    widths = (WINDOW_WIDTHS[0], WINDOW_WIDTHS[1], WINDOW_WIDTHS[2],
              WINDOW_WIDTHS[3] + 2, 26, WINDOW_WIDTHS[5])
    header = ("窗口", "模型 / effort", "机器", "状态", "任务", "上下文")
    head = [band(f"窗口（忙 {busy} · 空闲 {idle}）"), plain_row(header, widths)]
    diagnostics = []
    if s["windows_error"]:
        diagnostics.append(unavailable(s["windows_error"], True))
    if missing_context:
        diagnostics.append("上下文 --：" + "、".join(f"{name}（{reason}）" for name, reason in missing_context))
    if missing_registry:
        grouped = {}
        for name, field, reason in missing_registry:
            grouped.setdefault(name, []).append((field, reason))
        parts = []
        for name, entries in grouped.items():
            fields = "/".join(entry[0] for entry in entries)
            reasons = "、".join(sorted({entry[1] for entry in entries}))
            parts.append(f"{name} {fields}（{reasons}）")
        diagnostics.append("注册缺：" + "、".join(parts))
    return head, [group for group in groups if group], widths, diagnostics


def merge_idle_windows(rows):
    """Merge idle-lane rows into one row; rows are (values, merge_name) pairs and
    the result is (values, number of original rows each line represents)."""
    prefix = "空闲："
    names = []
    for _, name in rows:
        if name and width(prefix + "、".join([*names, name])) <= ZH_COLUMNS:
            names.append(name)
    if len(names) < 2:
        return [(values, 1) for values, _ in rows]
    merged = set(names)
    merged_values = (prefix + "、".join(names), "-", "-", "-", "-", "-")
    return ([(values, 1) for values, name in rows if name not in merged]
            + [(merged_values, len(names))])


def section_preview(rows, limit):
    if len(rows) <= limit:
        return [line for line, _ in rows], []
    visible = [line for line, _ in rows[:limit - 1]]
    omitted = sum(count for _, count in rows[limit - 1:])
    return visible, [f"另有 {omitted} 行未显示"]


def fit_window_groups(groups, budget):
    """Show whole groups in order, then a partial group, within a line budget.

    The budget counts window rows, the blank line before every group after the
    first, and one omission notice. Returns (shown groups, notice lines)."""
    total = sum(len(group) for group in groups) + max(0, len(groups) - 1)
    if total <= budget:
        return groups, []
    shown, rows, blanks, count = [], 0, 0, 0
    for group in groups:
        extra_blank = 1 if shown else 0
        if rows + len(group) + blanks + extra_blank + 1 <= budget:
            shown.append(group)
            rows += len(group)
            blanks += extra_blank
            count += sum(c for _, c in group)
        else:
            room = budget - 1 - rows - blanks - extra_blank
            if room > 0:
                shown.append(group[:room])
                rows += room
                blanks += extra_blank
                count += sum(c for _, c in group[:room])
            break
    omitted = sum(c for group in groups for _, c in group) - count
    return shown, [f"另有 {omitted} 行未显示"]


def render_zh(s, *, compact=False, height=ZH_ROWS, columns=ZH_COLUMNS):
    counts = alert_counts(s)
    resources = zh_resources(s)
    job_bodies, job_header_line, job_diagnostics, job_footer = zh_jobs(s)
    windows, win_groups, win_widths, win_diagnostics = zh_windows(s)
    usage = [band("用量"), *usage_rows_zh(s)]
    extra_jobs = [] if compact else job_footer
    job_body_rows = [line for rows in job_bodies for line in rows]
    # (line, count, kind index) entries; the kind index marks only a kind's
    # first line so the compact fallback can re-attach the single 作业 header
    # and the blank separators between kinds.
    job_body_entries = []
    for kind_index, rows in enumerate(job_bodies):
        for position, line in enumerate(rows):
            job_body_entries.append((line, 1 if position == 0 else 0,
                                     kind_index if position == 0 else None))

    def job_full_block():
        # One "作业" band, one header row, kinds separated by a single blank line (only between non-empty kinds).
        lines = [band("作业"), job_header_line]
        non_empty = [rows for rows in job_bodies if rows]
        for index, rows in enumerate(non_empty):
            if index:
                lines.append("")
            lines.extend(rows)
        return lines

    def render_group(group):
        # No wrapping; each window row is a single cropped line.
        return [(plain_row(values, win_widths), count) for values, count in group]

    def group_rows(groups):
        rows = []
        for index, group in enumerate(groups):
            if index:
                rows.append("")
            rows.extend(line for line, _ in group)
        return rows

    def layout(rendered_groups, *, job_block, job_notice=(), win_notice=()):
        # No title line; C5: no window footnote lines.
        return [
            *usage, "", *resources, "",
            *job_block, *job_diagnostics, *extra_jobs, *job_notice, "",
            *windows, *group_rows(rendered_groups), *win_notice,
        ]

    lines = layout([render_group(group) for group in win_groups], job_block=job_full_block())
    if compact and len(lines) > height:
        merged_groups = [merge_idle_windows(group) for group in win_groups]
        rendered_merged = [render_group(group) for group in merged_groups]
        lines = layout(rendered_merged, job_block=job_full_block())
        if len(lines) > height:
            # The base counts the single 作业 band and header, BOTH blank separators between the three kinds (the
            # layout emits one separator per kind boundary), and the blank line the layout adds after the job
            # block.
            separators = max(0, sum(1 for rows in job_bodies if rows) - 1)
            base = len(layout([], job_block=[band("作业"), job_header_line, *[""] * separators]))
            room = height - base
            win_lines = sum(len(group) for group in rendered_merged) + max(0, len(rendered_merged) - 1)
            if room < bool(job_body_rows) + bool(rendered_merged):
                raise ValueError("board height cannot fit the section headers and omission notices")
            # Share available rows between sections, giving any unused space to the other table.
            job_limit = min(len(job_body_rows), max(room // 2, room - win_lines))
            shown_jobs, job_notice = section_preview(
                [(line, count) for line, count, _ in job_body_entries], job_limit)
            # Re-attach the single 作业 band and header, keeping the blank
            # separator before each kept kind's first line.
            job_block = [band("作业"), job_header_line]
            seen_kind = False
            for index, line in enumerate(shown_jobs):
                kind_index = job_body_entries[index][2]
                if kind_index is not None:
                    if seen_kind:
                        job_block.append("")
                    seen_kind = True
                job_block.append(line)
            shown_groups, win_notice = fit_window_groups(rendered_merged, room - job_limit)
            lines = layout(shown_groups, job_block=job_block, job_notice=job_notice, win_notice=win_notice)
    lines = [crop(line, columns) for line in lines]
    if not compact:
        lines.append("其余见 BOARD_zh_full.txt")
        mover = s.get("mover_status", "搬运：-")
        alert = "告警：" + (" · ".join(f"{ALERT_LABELS.get(k, k)} {n}" for k, n in sorted(counts.items())) or "无")
        lines.append(mover if width(mover) <= columns else crop(mover, columns))
        lines.append(crop(alert, columns))
    return "\n".join(lines) + "\n"


STALE_HOSTS = {}
STALE_QUEUES = set()
# A local machine whose LOCAL read failed with no usable fallback: host -> (error, epoch of the last good read or
# None). The board then shows that machine's queue from its Slurm read.
LOCAL_FAILURES = {}
# A local machine whose queue shown this minute is the cached copy of an earlier read: host -> epoch of that read (the
# cache file's mtime). Such a queue is shown with its age and never ends a job.
STALE_QUEUE_AT = {}
COLLECT_CACHE = Path.home() / ".cache" / "resboard_collect"


def keep_last_good(kind, host, result, now=None):
    """A local machine's read that failed (most often a timeout while the machine is overloaded) falls back
    to the last good read of the same kind if it is at most 10 minutes old, so the machine does not vanish
    from the board for a minute. The fallback is recorded in STALE_HOSTS and shown on the board."""
    out, err = result
    path = COLLECT_CACHE / f"{host}.{kind}.out"
    now = time.time() if now is None else now
    if out and not err:
        try:
            COLLECT_CACHE.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(out)
            os.replace(tmp, path)
        except OSError:
            pass
        log_read_notes(kind, host, out)
        return result
    print(f"{dt.datetime.now(ET):%Y-%m-%d %H:%M:%S} {host} {kind} read failed: {err}", file=sys.stderr)
    last_good = None
    try:
        last_good = path.stat().st_mtime
        age = now - last_good
        if age <= 600:
            STALE_HOSTS[host] = max(STALE_HOSTS.get(host, 0), int(age))
            if kind == "slurm":
                STALE_QUEUES.add(host)
                STALE_QUEUE_AT[host] = last_good
            return path.read_text(), None
    except OSError:
        pass
    if kind == "local":
        LOCAL_FAILURES[host] = (tidy(err), last_good)
    return result


def read_notes(out, prefixes=PARTIAL_PREFIXES, limit=3):
    """The partial-read notes of a remote read, cleaned and shortened, at most `limit` of them."""
    return [tidy(line.strip())[:200] for line in (out or "").splitlines() if line.startswith(prefixes)][:limit]


def hhmm(epoch):
    return dt.datetime.fromtimestamp(epoch, ET).strftime("%H:%M") if epoch else None


def local_note_zh(error, last_good):
    """Board note for a machine whose process read failed while its queue was read."""
    when = hhmm(last_good)
    return ("本机进程数据不可用（" + tidy(error)[:80] + (f"；最后成功 {when}" if when else "")
            + "），作业和核取自排队系统")


def trunc_note_zh(text):
    m = re.fullmatch(r"jobs listed (\d+), stopped at (\d+) s", text or "")
    where = f"只列出 {m[1]} 个进程，在 {m[2]} 秒处停止" if m else tidy(text)[:120]
    return f"进程扫描不完整（{where}）：实测核、内存和进程数是部分值，已标“进程扫描不完整”"


def queue_note_zh(line):
    m = re.fullmatch(r"PGNOTE progress incomplete \((cap|deadline)\): (\d+) of (\d+) running jobs read, .*", line)
    if m:
        return (f"进度文件只读了一部分（{'达到读取上限' if m[1] == 'cap' else '到了读取时限'}）："
                f"{m[2]} / {m[3]} 个在跑作业读到进度，其余作业不显示进度")
    m = re.fullmatch(r"PGNOTE package search stopped \((?:cap|deadline)\) after .*", line)
    if m:
        return "作业目录里的进度文件没有搜完（到了读取上限），部分作业可能不显示进度"
    m = re.fullmatch(r"SCNOTE core read stopped at (\d+) s", line)
    if m:
        return f"排队系统的核读取在 {m[1]} 秒处停止：之后的作业没有核编号和实测核"
    return "排队读取不完整：" + line


def cached_queue_notes(read_at, now_epoch):
    """(English, Chinese) note for a queue replayed from the cache of an earlier read."""
    when, age = hhmm(read_at), max(0, int(now_epoch - read_at))
    return (f"queue from cache read {when} ({age} s old): job states unconfirmed since {when}; no job ends from it",
            f"排队数据取自 {when} 的缓存（{age} 秒前）：作业状态自 {when} 起未确认，不据此记作业结束")


def unconfirmed_notes(jobs):
    """(English, Chinese) note for jobs seen running after the cached queue was read but absent from it: they are
    neither shown as running nor recorded as ended until a fresh queue read decides."""
    shown = jobs[:5]
    more = len(jobs) - len(shown)
    en = ", ".join(f"{jid} (last seen {hhmm(at)})" for jid, at in shown) + (f" and {more} more" if more else "")
    zh = "、".join(f"{jid}（最后见到 {hhmm(at)}）" for jid, at in shown) + (f" 等 {len(jobs)} 个" if more else "")
    return (f"not in the cached queue, state unconfirmed (not recorded as ended): {en}",
            f"缓存的排队视图中没有、状态未确认（不记为结束）：作业 {zh}")


def log_read_notes(kind, host, out):
    """A read that stopped a step early (cap or deadline) or ran slowly says so in the loop log, with the time of each
    step. The data it did read is used as usual. Shared by the local machines (through keep_last_good) and the
    cluster's SIMKIND read."""
    try:
        notes = [line.strip() for line in out.splitlines() if line.startswith(PARTIAL_PREFIXES)]
        marks = step_marks(out)
        if notes or (marks and marks[-1][1] >= SLOW_READ_MS):
            print(f"{dt.datetime.now(ET):%Y-%m-%d %H:%M:%S} {host} {kind} read "
                  + ("partial: " + "; ".join(tidy(n)[:200] for n in notes[:4]) if notes else "slow")
                  + (f" ({step_report(out)})" if marks else ""), file=sys.stderr)
    except Exception:  # a log note must never stop a board refresh
        pass


def progress_answers(board, host):
    """'export RB_ANS=...' line: the progress files named by answers for this machine (JOB_OVERRIDES.tsv), '' when none."""
    try:
        rows = [line.split("\t") for line in (board / "JOB_OVERRIDES.tsv").read_text(encoding="utf-8").splitlines()]
    except (OSError, ValueError):
        return ""
    found = [f"{r[1]} {r[3]}" for r in rows if len(r) > 3 and r[0] == host and re.fullmatch(r"\d+(?:_\d+)?", r[1])
             and re.fullmatch(r"/[A-Za-z0-9_./+=-]+\.json", r[3]) and ".." not in r[3]]
    return "export RB_ANS='" + "\n".join(found[-200:]) + "'\n" if found else ""


def collect(script, board):
    # Launch independent reads together, with per-source timeouts.
    server = os.environ.get("RESBOARD_SERVER", SERVER_SSH)
    if not re.fullmatch(r"(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9][A-Za-z0-9.-]*", server):
        raise ValueError(T("invalid @SERVER_TITLE@ SSH host"))
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        # The cluster: about 28 s with 225 running jobs, so it gets a longer limit.
        cluster = pool.submit(command, [*SSH, CLUSTER, "bash -s"], progress_answers(board, CLUSTER) + CLUSTER_PROBE, timeout=90)
        local = {
            # The server: about 12 s at normal load; under a load spike (load1 about 1800) it ran past 20 s and the
            # machine dropped off the board, so it gets a longer limit.
            SERVER: pool.submit(command, [*SSH, server, "bash -s " + " ".join(DISKS[SERVER])], LOCAL, timeout=45),
            WSLHOST: pool.submit(command, [*SSH, WSLHOST, "wsl bash -s " + " ".join(DISKS[WSLHOST])], LOCAL),
            CONTROL: pool.submit(command, ["bash", "-s", "--", *DISKS[CONTROL]], LOCAL),
        }
        # Each machine's own Slurm, read-only.
        slurm = {
            SERVER: pool.submit(command, [*SSH, server, "bash -s"], progress_answers(board, SERVER) + SLURM, timeout=45),
            WSLHOST: pool.submit(command, [*SSH, WSLHOST, "wsl bash -s"], progress_answers(board, WSLHOST) + SLURM),
            CONTROL: pool.submit(command, ["bash", "-s"], SLURM),
        }
        simkind = {
            SERVER: pool.submit(command, [*SSH, server, "bash -s procs"], SIMKIND, timeout=45),
            WSLHOST: pool.submit(command, [*SSH, WSLHOST, "wsl bash -s procs"], SIMKIND, timeout=25),
            CONTROL: pool.submit(command, ["bash", "-s", "procs"], SIMKIND, timeout=25),
        }
        cluster_sim = pool.submit(command, [*SSH, CLUSTER, "bash -s"], SIMKIND, timeout=25)
        windows, win_error, claude, codex_rollout = collect_windows(pool)
        raw = {name: keep_last_good("local", name, job.result()) for name, job in local.items()}
        for name, job in slurm.items():
            out, err = keep_last_good("slurm", name, job.result())
            raw[name] = (*raw[name], (out.replace("\0", ""), err),
                         simkind_data(*keep_last_good("simkind", name, simkind[name].result())))
        # The cluster's SIMKIND read has no last-good fallback (unchanged); only its notes are logged like the
        # others'.
        cluster_sim_out, cluster_sim_err = cluster_sim.result()
        if not cluster_sim_err:
            log_read_notes("simkind", CLUSTER, cluster_sim_out)
        return ((*cluster.result(), simkind_data(cluster_sim_out, cluster_sim_err)[1]), raw, windows, win_error, claude,
                codex_rollout)


def task_age(since, now):
    seconds_ = max(0, now.timestamp() - since)
    if seconds_ >= 3600:
        return f"{int(seconds_ // 3600)}h"
    return f"{int(seconds_ // 60)}m"


def incarnation_task(row, start, now):
    # A task row belongs to the current window incarnation only when its since
    # is not before the pane process start (120 s tolerance). When the pane
    # start or the task timestamp is unavailable the incarnation cannot be
    # verified, so the row is dropped and the board shows the fallback "-".
    if row is None or start is None:
        return None
    since = parse_timestamp(row["since"], now)
    if since is None or since < start - 120:
        return None
    return row


def array_tasks(jid):
    """'536_14' -> ('536', {14}); '536_[43-44,47%5]' -> ('536', {43, 44, 47}); a plain job -> None."""
    m = re.fullmatch(r"([0-9]+)_([0-9]+)", jid)
    if m:
        return m[1], {int(m[2])}
    m = re.fullmatch(r"([0-9]+)_\[([0-9,-]+)(?:%[0-9]+)?\]", jid)
    if not m:
        return None
    tasks = set()
    for part in m[2].split(","):
        a, _, b = part.partition("-")
        if a.isdecimal() and (b or a).isdecimal() and int(b or a) - int(a) < 100000:
            tasks.update(range(int(a), int(b or a) + 1))
    return m[1], tasks


def array_progress(board, cluster, local, now):
    """Count finished tasks of each Slurm array from what the board has seen.

    The local machines keep no Slurm accounting, so a task that has left the queue after being seen running or pending
    counts as ended (success or not). The cluster adds its accounted COMPLETED tasks. Durations are the last elapsed
    time seen running. State lives in ARRAY_STATE.json next to the board."""
    path = board / "ARRAY_STATE.json"
    try:
        state = json.loads(path.read_text()) if path.is_file() else {}
    except (OSError, ValueError):
        state = {}
    stamp = now.timestamp()
    views = {}
    for j in cluster.get("jobs") or []:
        views.setdefault(CLUSTER, []).append((j["id"], j["state"], seconds(j.get("elapsed") or "")))
    for name, group in local.items():
        for jid, j in (group.get("slurm") or {}).items():
            views.setdefault(name, []).append((jid, j["state"], j.get("elapsed")))
    out = {}
    for host, rows in views.items():
        hs = state.setdefault(host, {})
        now_run, now_pend = {}, {}
        for jid, st, el in rows:
            parsed = array_tasks(jid)
            if not parsed:
                continue
            base, tasks = parsed
            rec = hs.setdefault(base, {"tasks": [], "dur": {}, "first": stamp})
            rec["tasks"] = sorted(set(rec["tasks"]) | tasks)
            rec["last"] = stamp
            if st == "RUNNING":
                now_run.setdefault(base, set()).update(tasks)
                if isinstance(el, (int, float)):
                    for t in tasks:
                        rec["dur"][str(t)] = el
            else:
                now_pend.setdefault(base, set()).update(tasks)
        if host == CLUSTER:
            for base, ids in (cluster.get("completed_ids") or {}).items():
                if base in hs:
                    hs[base]["tasks"] = sorted(set(hs[base]["tasks"]) | {int(i) for i in ids})
        for base, rec in hs.items():
            run, pend = now_run.get(base, set()), now_pend.get(base, set())
            if not run and not pend:
                continue
            seen = set(rec["tasks"])
            if len(seen) < 2:
                continue
            ended = seen - run - pend
            durs = [rec["dur"][str(t)] for t in ended if str(t) in rec["dur"]]
            eta, over = None, False
            if durs and run and not pend and all(rec["dur"].get(str(t), 0) >= sum(durs) / len(durs) for t in run):
                over = True  # every running task is already past the mean: no honest estimate
            elif durs and run:
                mean = sum(durs) / len(durs)
                left = sum(max(0.1 * mean, mean - rec["dur"].get(str(t), 0)) for t in run) + mean * len(pend)
                eta = "~" + str(int(left / len(run)))
            out.setdefault(host, {})[base] = dict(done=len(ended), total=len(seen), running=len(run), pending=len(pend), eta=eta, over=over)
        for base in [b for b, r in hs.items() if stamp - r.get("last", 0) > 2 * 86400]:
            del hs[base]
    atom(path, json.dumps(state, separators=(",", ":")))
    return out


def server_jobcomp_tail(lines=400):
    """Tail of the job completion log of the server's Slurm, read through the ssh channel of the collector.

    Read-only (tail, never a copy, never a write): <server.slurm_root>/state/jobcomp.log. None when the machine or
    the file cannot be reached, so every caller degrades to unverified exit states."""
    server = os.environ.get("RESBOARD_SERVER", SERVER_SSH)
    out, err = command([*SSH, server,
                        f"tail -n {int(lines)} {SERVER_SLURM}/state/jobcomp.log 2>/dev/null"],
                       timeout=25)
    return out if out and not err else None


def local_finished(board, local, previous_snapshots, now, jobcomp_tail=None):
    """Jobs that ended on the local machines in the last 24 h, keyed by (machine, instance, job id).

    A job ends when it leaves its machine's queue: the history snapshots of the last 24 h plus the current queue show
    it was there, the current queue shows it is not (the history never records a terminal state - vanishing is the
    only end signal). A host whose queue is None (unreadable) contributes NO ended jobs that minute - an unreadable
    queue never means "everything ended". Exit states: (1) a job whose queue entry already shows a terminal state is
    captured as verified; (2) every server job-comp line whose EndTime lies in the window is an ended server job
    even if it never appeared in the history (some ran for seconds and were never snapshotted); (3) everything else -
    the WSL host, the control machine, or an unmatched server job - shows ENDED, never COMPLETED: 本地机器无记账，成败未核实.
    jobcomp_tail overrides the tail text (offline tests pass the delivered copy); None reads the production file
    through the collector's server channel. State lives in LOCAL_FINISHED.json next to the board (48 h retention,
    atom() like ARRAY_STATE.json)."""
    path = board / "LOCAL_FINISHED.json"
    try:
        state = json.loads(path.read_text()) if path.is_file() else {}
    except (OSError, ValueError):
        state = {}
    seen, done = state.get("seen") or {}, state.get("done") or {}
    stamp = now.timestamp()
    floor = stamp - 86400          # 24 h window for ended jobs
    keep = stamp - 48 * 3600       # 48 h retention for the seen map
    terminal = FAIL_STATES | {"COMPLETED"}

    # The server's only live Slurm controller is the one under server.slurm_root, and the jobcomp sidecar is that same
    # controller: its instance id is FIXED at 1 and is never probed on the collector host. If a snapshot group ever
    # carries an explicit instance label, the label wins (the actual remote-queue instance is carried through
    # collection and history). Every other machine reads one queue: instance 0. Rows never merge across instances, so
    # the instance is part of every state key.
    def instance_of(host, group=None):
        if host == SERVER:
            label = (group or {}).get("instance")
            return str(label) if label not in (None, "") else "1"
        return "0"

    def group_of(host):
        return local.get(host) if isinstance(local, dict) else None

    def snap_epoch(snap):
        if isinstance(snap, dict) and isinstance(snap.get("epoch"), (int, float)):
            return float(snap["epoch"])
        return None

    def queue_of(source, host):
        group = (source or {}).get(host)
        queue = group.get("slurm") if isinstance(group, dict) else None
        return queue if isinstance(queue, dict) else None

    def cached_at_of(group):
        """The read time of a queue view replayed from the collect cache, None for a view read in its own cycle. A cached
        view counts as an observation at its read time, never at `now`."""
        at = group.get("slurm_cached_at") if isinstance(group, dict) else None
        return float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else None

    readable = {host: queue_of(local, host) for host in (SERVER, WSLHOST)}
    cached = {host: cached_at_of(group_of(host)) for host in readable}
    unconfirmed = {}
    # Jobs still in a readable queue: refresh the last sighting; a queue entry that already shows a terminal state is
    # a captured exit state (the WSL host has no other record of it). A cached view refreshes no sighting (its read is
    # older than `now`); its terminal entries keep their read time.
    for host, queue in readable.items():
        if queue is None:
            continue
        inst = instance_of(host, group_of(host))
        for jid, job in queue.items():
            if not isinstance(job, dict):
                continue
            if job.get("state") in ("RUNNING", "PENDING"):
                if cached[host] is None:
                    seen[f"{host}:{inst}:{jid}"] = {"name": job.get("name"), "state": job.get("state"),
                                                    "elapsed": job.get("elapsed"), "at": stamp}
            elif job.get("state") in terminal:
                key = f"{host}:{inst}:{jid}"
                done.setdefault(key, {"host": host, "instance": inst, "jid": jid,
                                      "name": job.get("name"), "state": job.get("state"),
                                      "elapsed": job.get("elapsed"),
                                      "ended_at": stamp if cached[host] is None else cached[host],
                                      "verified": True, "start": "unknown", "end": None, "note": None})
    # Disappearance over history: ended_at = the first snapshot in which the job is absent after its last sighting (a
    # job gone since the last history snapshot ends at `now`). Each historical queue lives under that snapshot's OWN
    # local map. Queues are compared as canonical task identities through the shipped array_tasks parser: an array
    # line that merely splits (1200_[0-11%2] -> 1200_0, 1200_1, 1200_[2-11%2], all 12 tasks still present)
    # ends nothing, while a task that really vanished yields exactly one row for that task. Elapsed prefers the newest
    # sighting: the persisted seen record (it can hold a newer observation than the history slice), then the
    # historical job dict.
    history = sorted((s for s in (previous_snapshots or []) if snap_epoch(s) is not None), key=snap_epoch)

    def universe(queue):
        """The canonical task identities one queue view holds: array lines expand to their tasks."""
        ids = set()
        for jid in queue or {}:
            parsed = array_tasks(jid) if isinstance(jid, str) else None
            if parsed:
                base, tasks = parsed
                ids.update(f"{base}_{t}" for t in tasks)
            else:
                ids.add(jid)
        return ids

    for host, queue in readable.items():
        if queue is None:
            continue
        inst = instance_of(host, group_of(host))
        # Keep the controller instance with EVERY observation. Each historical queue is read together with the
        # instance label of ITS OWN snapshot; canonical tasks are compared only within the same controller; a job
        # counts as gone only when it is absent from a readable view of that same controller (the current queue for
        # the current instance, that controller's newest readable view otherwise); and an ENDED record is written
        # under the instance the job was observed on, never under the current group's instance. instance_of keeps the
        # fixed identity for the jobcomp source and the documented default for unlabelled snapshots. A historical view
        # that was replayed from the cache is dated at its own read time (slurm_cached_at), not at its snapshot's
        # epoch, so a cached absence can only count as disappearance evidence when that read is newer than the last
        # sighting.
        views = []                            # (at, queue, universe, view instance)
        for s in history:
            at = snap_epoch(s)
            local_view = s.get("local") if isinstance(s, dict) else None
            group = local_view.get(host) if isinstance(local_view, dict) else None
            at = cached_at_of(group) if cached_at_of(group) is not None else at
            if at < floor:
                continue
            q = group.get("slurm") if isinstance(group, dict) else None
            if q is not None:
                views.append((at, q, universe(q), instance_of(host, group)))
        latest = {}                           # newest readable view per instance
        for at, _q, u, vinst in views:
            if vinst not in latest or at >= latest[vinst][0]:
                latest[vinst] = (at, u)
        last_seen = {}
        for at, q, _u, vinst in views:
            for jid, job in q.items():
                if isinstance(job, dict) and job.get("state") in ("RUNNING", "PENDING"):
                    if (vinst, jid) not in last_seen or at >= last_seen[(vinst, jid)][1]:
                        last_seen[(vinst, jid)] = (job, at)
        current = universe(queue)
        for (vinst, jid), (job, last_at) in last_seen.items():
            parsed = array_tasks(jid) if isinstance(jid, str) else None
            tasks = {f"{parsed[0]}_{t}" for t in parsed[1]} if parsed else {jid}
            present = current if vinst == inst else latest[vinst][1]
            gone = tasks - present
            if not gone:
                continue                      # tasks still in a readable view: not ended
            vviews = [(at, u) for at, _q, u, vi in views if vi == vinst]
            for task in sorted(gone):
                absent = [at for at, u in vviews if at > last_at and task not in u]
                # The view that shows the task gone: this cycle's queue (read now, or at its cache time)
                # for the current instance, that controller's newest view otherwise.
                ref_at = (stamp if cached[host] is None else cached[host]) if vinst == inst else latest[vinst][0]
                ended_at = min(absent) if absent else ref_at
                key = f"{host}:{vinst}:{task}"
                if key in done:
                    continue                  # already recorded (the jobcomp pass below still wins)
                if not absent and ref_at <= last_at:
                    # Only a view read before the last sighting says it is gone: a stale or cached
                    # view never ends a job. It stays unconfirmed until a fresh read decides.
                    unconfirmed.setdefault(host, []).append((task, last_at))
                    continue
                elapsed = job.get("elapsed")
                for seen_key in (key, f"{host}:{vinst}:{jid}"):
                    rec = seen.get(seen_key)
                    if isinstance(rec, dict) and rec.get("elapsed") is not None:
                        elapsed = rec.get("elapsed")
                        break
                done[key] = {"host": host, "instance": vinst, "jid": task, "name": job.get("name"),
                             "state": "ENDED", "elapsed": elapsed, "ended_at": ended_at,
                             "verified": False, "start": "unknown", "end": None,
                             "note": "本地机器无记账，成败未核实"}
    for host, jobs in unconfirmed.items():
        if isinstance(group_of(host), dict):
            group_of(host)["queue_unconfirmed"] = sorted(jobs, key=lambda item: (-item[1], str(item[0])))
    # The server exit states from the job-compilation log tail (verified source). One line per job, space-separated
    # Key=Value; values hold spaces only in UserId/GroupId, so every field is read with a \bKey=(\S+) regex, never by
    # splitting on whitespace. Array tasks carry ArrayJobId and ArrayTaskId; they are reported as <base>_<task>
    # exactly as the queue shows them. Times have no zone and are the server local = US Eastern.
    if jobcomp_tail is None:
        try:
            jobcomp_tail = server_jobcomp_tail()
        except Exception:
            jobcomp_tail = None
    if jobcomp_tail:
        user = os.environ.get("RESBOARD_SERVER", SERVER_SSH).split("@", 1)[0]
        fields = re.compile(r"\b(JobId|ArrayJobId|ArrayTaskId|Name|JobState|StartTime|EndTime|UserId|ExitCode|TimeLimit|Partition)=(\S+)")
        inst = instance_of(SERVER)
        for line in jobcomp_tail.splitlines():
            got = dict(fields.findall(line))
            if not got.get("JobId"):
                continue
            owner = got.get("UserId")
            if owner and not owner.startswith(user + "("):
                continue                      # another user's job: not ours to report
            if got.get("ArrayJobId") and got.get("ArrayTaskId"):
                jid = f"{got['ArrayJobId']}_{got['ArrayTaskId']}"
            else:
                jid = got["JobId"]
            end = got.get("EndTime")
            if not end or end == "(null)":
                continue                      # still running in the accounting's view
            try:
                ended_at = dt.datetime.fromisoformat(end).replace(tzinfo=ET).timestamp()
            except ValueError:
                continue
            if not floor <= ended_at <= stamp:
                continue                      # outside the 24 h window
            key = f"{SERVER}:{inst}:{jid}"
            elapsed = (seen.get(key) or {}).get("elapsed")
            if not elapsed:
                start = got.get("StartTime")
                try:
                    seconds = dt.datetime.fromisoformat(end).replace(tzinfo=ET).timestamp() \
                        - dt.datetime.fromisoformat(start).replace(tzinfo=ET).timestamp()
                    seconds = max(0, int(seconds))
                    elapsed = "%d-%02d:%02d:%02d" % (seconds // 86400, seconds % 86400 // 3600,
                                                     seconds % 3600 // 60, seconds % 60) \
                        if seconds >= 86400 else "%02d:%02d:%02d" % (seconds // 3600, seconds % 3600 // 60,
                                                                     seconds % 60)
                except (ValueError, TypeError):
                    elapsed = None
            done[key] = {"host": SERVER, "instance": inst, "jid": jid, "name": got.get("Name"),
                         "state": got.get("JobState") or "ENDED", "elapsed": elapsed,
                         "ended_at": ended_at, "verified": True,
                         "start": got.get("StartTime"), "end": got.get("EndTime"), "note": None,
                         "exit": got.get("ExitCode"), "tlimit": got.get("TimeLimit"), "partition": got.get("Partition")}
    # Keep only now-86400 <= ended_at <= now; prune stale sightings (48 h retention).
    done = {k: v for k, v in done.items() if isinstance(v, dict) and floor <= (v.get("ended_at") or 0) <= stamp}
    seen = {k: v for k, v in seen.items() if isinstance(v, dict) and (v.get("at") or 0) >= keep}
    atom(path, json.dumps({"seen": seen, "done": done}, separators=(",", ":")))
    out = {}
    for key, rec in done.items():
        host = key.split(":", 1)[0]
        if host not in readable or readable[host] is None:
            continue                          # an unreadable or absent host contributes no rows
        out.setdefault(host, []).append({"id": rec.get("jid"), "name": rec.get("name"),
                                         "state": rec.get("state"), "elapsed": rec.get("elapsed"),
                                         "instance": rec.get("instance", "0"),
                                         "ended_at": rec.get("ended_at"),
                                         "verified": bool(rec.get("verified")),
                                         "start": rec.get("start"), "end": rec.get("end"),
                                         "note": rec.get("note"), "exit": rec.get("exit"),
                                         "tlimit": rec.get("tlimit"), "partition": rec.get("partition")})
    for rows in out.values():
        rows.sort(key=lambda r: -(r.get("ended_at") or 0))
    return out


def main(board, script):
    board.mkdir(parents=True, exist_ok=True)
    history = board / "history"
    history.mkdir(exist_ok=True)
    copy_mode_guard(board)
    remote_data, locals_raw, windows, windows_error, claude_usage, codex_rollout = collect(script, board)
    with concurrent.futures.ThreadPoolExecutor(1) as google_pool:
        google_job = google_pool.submit(google_quota_sample)
        scope = quota_account_scope()
        codex_sample = codex_account_sample()
        if quota_account_scope() != scope:
            scope, codex_sample = None, None
        google_sample = google_job.result()
    now = dt.datetime.now(ET)
    snapshots = load_history(history, now)
    previous = snapshots[-1] if snapshots else None
    tasks, reservations = tasks_and_cores(board)
    latest_win = latest_by_window(tasks)
    for window in windows:
        # A task row belongs to the current window incarnation only when its
        # since is not before the pane process start (120 s tolerance); a stale
        # row of a closed incarnation shows the fallback "-".
        row = incarnation_task(latest_win.get(window["name"].strip().lower()),
                               window.get("incarnation_start"), now)
        if row is None or not row["task"] or row["task"] == "-":
            window["task"] = "-"
        else:
            since = parse_timestamp(row["since"], now)
            window["task"] = row["task"] + (f"（{task_age(since, now)}）" if since is not None else "")
    screen_activity(windows, board, now)
    elapsed_history(windows, snapshots, now)
    cluster = cluster_data(*remote_data, now)
    local = {name: local_data(data[0], data[1], name) for name, data in locals_raw.items()}
    for name, data in locals_raw.items():
        if "error" in local[name]:
            # The process read failed but the queue may still be readable; then the machine shows its queue, jobs and
            # Slurm cores with a note, and is unavailable only if both failed.
            queue = slurm_data(*data[2], now)
            if queue is not None:
                last_good = LOCAL_FAILURES.get(name, (None, None))[1]
                local[name].update(queue_only=True, slurm=queue, slurm_cpu=slurm_cpu(*data[2]),
                                   slurm_memory=slurm_memory(*data[2]), local_last_good=last_good)
                local[name]["simpy"], local[name]["simjob"] = data[3]
                local[name]["board_notes_zh"] = [local_note_zh(local[name]["error"], last_good)]
        else:
            local[name]["slurm"] = slurm_data(*data[2], now)
            local[name]["simpy"], local[name]["simjob"] = data[3]
            local[name]["slurm_cpu"] = slurm_cpu(*data[2])
            local[name]["slurm_memory"] = slurm_memory(*data[2])
            # Name each process's job as the queue shows it (array task 533_1, not its unique id 534).
            alias = {j["uid"]: k for k, j in (local[name]["slurm"] or {}).items() if j.get("uid")}
            if alias and local[name].get("slurm_pid"):
                local[name]["slurm_pid"] = {pid: alias.get(v, v) for pid, v in local[name]["slurm_pid"].items()}
        # A shortened process list or queue read is named on the board, not only in the log. The keys exist only when
        # there is something to say, so a complete read renders as before.
        notes = []
        if local[name].get("slurm") is not None and STALE_QUEUE_AT.get(name) is not None:
            # The queue shown is the cached copy of an earlier read.
            local[name]["slurm_cached_at"] = STALE_QUEUE_AT[name]
            notes.append(cached_queue_notes(STALE_QUEUE_AT[name], now.timestamp()))
        if local[name].get("proc_scan_partial"):
            notes.append(("process scan incomplete (" + local[name]["proc_scan_partial"]
                          + "): measured cores, RSS and worker counts are partial",
                          trunc_note_zh(local[name]["proc_scan_partial"])))
        if local[name].get("slurm") is not None:
            notes += [(line, queue_note_zh(line)) for line in read_notes(data[2][0], ("PGNOTE ", "SCNOTE "))]
        if notes:
            local[name]["board_notes_en"] = [en for en, _ in notes]
            local[name]["board_notes_zh"] = local[name].get("board_notes_zh", []) + [zh for _, zh in notes]
    annotate_cores(local, reservations, previous, now)
    try:
        lane_sleep(local)
    except Exception:
        pass
    try:
        arrays = array_progress(board, cluster, local, now)
    except Exception as exc:  # progress must never stop a board refresh
        print(f"array progress: {exc}", file=sys.stderr)
        arrays = {}
    # Jobs that ended on the local machines in the last 24 h (the server exit states from the jobcomp log tail; the
    # WSL host and unmatched jobs stay ENDED-unverified). Never stops the refresh.
    try:
        finished = local_finished(board, local, snapshots, now)
    except Exception as exc:
        print(f"local finished: {exc}", file=sys.stderr)
        finished = {}
    for name, group in local.items():
        if isinstance(group, dict):
            group["finished"] = finished.get(name, [])
            if group.get("queue_unconfirmed"):
                en, zh = unconfirmed_notes(group["queue_unconfirmed"])
                group["board_notes_en"] = group.get("board_notes_en", []) + [en]
                group["board_notes_zh"] = group.get("board_notes_zh", []) + [zh]
    server = os.environ.get("RESBOARD_SERVER", SERVER_SSH)
    dead_pids = dead_core_pids(reservations, server)
    codex_usage, codex_source, codex_trend = codex_weekly_usage(
        board / "CODEX_VERIFIED_WEEKLY.tsv", scope, codex_sample, now.timestamp())
    snapshot = dict(ts_utc=now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    ts_et=now.strftime("%Y-%m-%d %H:%M:%S %Z"), hour_et=now.strftime("%H:%M %Z"),
                    epoch=now.timestamp(), windows=windows, windows_error=windows_error,
                    **{CLUSTER: cluster}, local=local, tasks=tasks, cores=reservations, job_desc=job_descriptions(board), holds=hold_reasons(board),
                    claude_usage=claude_usage, codex_usage=codex_usage,
                    disks_below_floor=disk_stops(local, cluster))
    snapshot["arrays"] = arrays
    for host, age in STALE_HOSTS.items():
        if isinstance(local.get(host), dict):
            local[host]["stale_age"] = age
    try:
        snapshot["tracking"] = tracking_status(now)
    except Exception:
        snapshot["tracking"] = {}
    snapshot["codex_source"] = codex_source
    snapshot["dead_pids"] = [[host, pid] for host, pid in sorted(dead_pids)]
    snapshot["usage_trends"] = record_usage_history(board / "USAGE_HISTORY.tsv", snapshot)
    if codex_trend is not None:
        snapshot["usage_trends"]["Codex"] = codex_trend
    charts = {}
    try:
        ledgers = usage_chart_readings(board, scope)
        codex_week = (codex_usage or {}).get("periods", {}).get("10080", {})
        for account, weekly, reset in (
                ("Claude", claude_usage or {}, snapshot["usage_trends"].get("Claude", {}).get("reset")),
                ("Codex", codex_week, codex_week.get("reset"))):
            if reset and weekly.get("percent") is not None and 0 < reset - now.timestamp() <= WEEK:
                series, cstart = ledgers.get(account, []), None
                if account == "Claude":  # a manual quota reset inside the window: chart only what follows it
                    cstart = usage_drop_start([(t, p) for t, p, r in series
                                               if abs(r - reset) < 6 * 3600 and t <= now.timestamp()]
                                              + [(now.timestamp(), weekly["percent"])])
                    if cstart:
                        series = [row for row in series if row[0] >= cstart]
                chart = usage_chart(series, now.timestamp(), reset, weekly["percent"], cstart)
                if chart:
                    charts[account] = chart
                    if chart["rate"] is not None and account in snapshot["usage_trends"]:
                        snapshot["usage_trends"][account]["rate"] = chart["rate"]
    except Exception as exc:  # the chart must never stop a board refresh
        print(f"usage chart: {exc}", file=sys.stderr)
    try:
        google_rows = google_quota(board / "GOOGLE_QUOTA.tsv", google_sample, now.timestamp())
        snapshot["google_usage"], google_charts = google_usage(google_rows, now.timestamp())
        charts.update(google_charts)
    except Exception as exc:  # the Google quota must never stop a board refresh
        print(f"Google quota: {exc}", file=sys.stderr)
        snapshot["google_usage"] = {}
    snapshot["usage_charts"] = charts
    new_alerts = record_alerts(board, snapshot, previous)
    snapshot["window_registry"] = window_registry(board)
    snapshot["mover_status"] = mover_status(board)
    # The on-screen (compact) frame is fitted to the measured resboard pane whenever the pane is smaller than the
    # design geometry; the 130-column cap and 82-row height are kept at the 133-column geometry. The full render keeps
    # the design geometry.
    pane_width, pane_height = resboard_pane_size()
    fit_columns = min(ZH_COLUMNS, pane_width) if pane_width else ZH_COLUMNS
    fit_height = min(ZH_ROWS, pane_height) if pane_height else ZH_ROWS
    md, zh_full = render_md(snapshot), render_zh(snapshot)
    zh = render_zh(snapshot, compact=True, height=fit_height, columns=fit_columns)
    atom(board / "BOARD.md", md)
    # Source and web projection share this resource snapshot. One failed web
    # observation leaves the last complete projection in place.
    try:
        sys.path.insert(0, str(Path(script).resolve().parent))
        from board_detail import write_projection
        write_projection(board / "BOARD.web.md", md, snapshot)
    except Exception as exc:
        print("BOARD.web.md retained; projection failed:", type(exc).__name__, file=sys.stderr)
    atom(board / "BOARD_zh_full.txt", zh_full)
    atom(board / "BOARD_zh.txt", zh)
    daily = history / f"{now.date().isoformat()}.jsonl"
    with daily.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"BOARD.md {len(md.encode())} bytes, BOARD_zh.txt max display width "
          f"{max(map(width, zh.splitlines()))}, rows {len(zh.splitlines())}, "
          f"windows {len(windows)}, alerts {len(new_alerts)}")


script, args = __file__, sys.argv[1:]
# No program started from here (ssh above all) may read the caller's input.
os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
if len(args) > 2 or (args and args[0] != "once"):
    sys.exit("usage: collect_board.py once [board_dir]")
main(Path(args[1]) if len(args) == 2 else ROOT, script)
