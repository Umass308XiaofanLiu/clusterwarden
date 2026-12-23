"""Synthetic answers of ssh, bash, tmux and herdr for the demo. Every machine, job and agent here is invented.

demo/bin holds one small wrapper per program; demo/run.py puts that folder first on PATH, so the collector runs unchanged
and reads this file's output instead of real machines. The times are relative to now, so the demo page always looks current.
"""
import datetime as dt
import json
import sys
import time

NOW = time.time()
GIB = 2 ** 30


def iso(minutes_ago):
    return dt.datetime.fromtimestamp(NOW - 60 * minutes_ago).strftime("%Y-%m-%dT%H:%M:%S")


def progress(key, done, total, unit, minutes, stage="main loop", no=1, count=1):
    return json.dumps(dict(slurm_job=key, unit=unit, done=done, total=total, state="running", updated_at=NOW - 40,
                           started_at=NOW - 60 * minutes, stage=stage, stage_no=no, stage_count=count,
                           stage_started_at=NOW - 60 * minutes))


# ------------------------------------------------------------------ the shared cluster: "@@ section" blocks
CPU_NODES = {"cpu": (40, 64, 9), "cpu-preempt": (60, 64, 21), "arm": (8, 80, 30), "arm-preempt": (8, 80, 44)}
GPU_NODES = {"gpu": (6, "a100", 4, 80), "gpu-preempt": (10, "l40s", 4, 48), "gpu-long": (3, "a100", 4, 80),
             "gpu-highmem": (2, "h100", 8, 80), "arm-gpu": (2, "gh200", 1, 96)}
RUNNING = [("5001_0", "sweep_lr_cpu", "cpu-preempt", 95, 720, 8, 34), ("5001_1", "sweep_lr_cpu", "cpu-preempt", 95, 720, 8, 41),
           ("5001_2", "sweep_lr_cpu", "arm-preempt", 80, 720, 8, 29), ("5010", "train_large_gpu", "gpu", 610, 700, 8, 88)]
WAITING = [("5001_3", "sweep_lr_cpu", "cpu-preempt", 8, "Resources"), ("5020", "evaluate_large", "gpu", 4, "Dependency"),
           ("5030", "sweep_batch_size", "cpu", 8, "JobHeldUser")]


def cluster():
    out = []

    def block(name, lines):
        out.extend([f"@@ {name}", *lines, "@@ END 0"])
    for part, (n, cores, idle) in CPU_NODES.items():
        block(f"part:{part}", [f"{part}-n{i:02d}|{cores - (idle if i % 2 else 0)}/{idle if i % 2 else 0}/0/{cores}|"
                               f"{180000 if i % 2 else 20000}|256000|avx2|(null)|{'mix' if i % 2 else 'alloc'}" for i in range(n)])
    gres = []
    for part, (n, model, cards, vram) in GPU_NODES.items():
        rows = []
        for i in range(n):
            used = cards - (1 if i == 0 else 0)
            state = "mix" if i == 0 else "alloc"
            rows.append(f"{part}-n{i:02d}|48/16/0/64|300000|512000|{model},{model}-{vram}g,vram{vram}|gpu:{model}:{cards}|{state}")
            gres.append(f"{part}-n{i:02d}|gpu:{model}:{cards}|gpu:{model}:{used}|{model},{model}-{vram}g,vram{vram}|{state}")
        block(f"part:{part}", rows)
    block("gres", gres)
    clock = lambda m: f"{m // 60}:{m % 60:02d}:00"
    block("queue", [f"{j}|{p}|{n}|RUNNING|{clock(m)}|{clock(lim)}|None|{iso(m + 5)}|{c}|(null)" for j, n, p, m, lim, c, _ in RUNNING]
          + [f"{j}|{p}|{n}|PENDING|0:00|12:00:00|{r}|{iso(70)}|{c}|{'afterok:5010(unfulfilled)' if r == 'Dependency' else '(null)'}"
             for j, n, p, c, r in WAITING])
    block("myuid", ["1000"])
    block("accounting", [f"4990|preprocess|COMPLETED|00:42:10|{iso(300)}|0:0|04:00:00|16G|cpu",
                         f"4991|train_small|TIMEOUT|04:00:12|{iso(200)}|0:0|04:00:00|32G|cpu-preempt"])
    block("array_done", ["5001_0|RUNNING", "5001_1|RUNNING", "5001_2|RUNNING", "5001_3|PENDING"])
    block("work", ["Filesystem 1-blocks Used Available Capacity Mounted", f"store {10240 * GIB} {6200 * GIB} {4040 * GIB} 61% /work/example"])
    block("sprio", ["cpu|5900", "cpu|5100", "gpu|7000", "gpu|6800", "cpu-preempt|4200"])
    block("share", ["|0.420000|0.91", "alice|0.420000|0.91"])
    block("groupuse", ["alice|cpu=32,mem=128G,node=4,billing=32", "bob|cpu=64,mem=256G,node=1,billing=64"])
    block("clusteruse", [f"{part}-n{i:02d}|{cores - idle}/{idle}/0/{cores}|256000|180000" for part, (n, cores, idle) in CPU_NODES.items() for i in range(n)])
    block("shortq", [])
    block("starts", [f"{p}|{iso(w + 20)}|{iso(20)}|{4 if g else 1}|{'gres/gpu=1' if g else 'cpu=1'}"
                     for p, g in (("cpu", 0), ("cpu-preempt", 0), ("gpu", 1), ("gpu-preempt", 1)) for w in range(1, 13)])
    block("jobres", [f"{j}|{9000 + i}|{p}-n01|32G|{c}|/home/alice/project/run.sh|/work/example/runs" for i, (j, n, p, m, lim, c, _) in enumerate(RUNNING)])
    block("jobmem", [f"{9000 + i}.batch|{11 + 3 * i}G" for i in range(len(RUNNING))])
    block("progress", [f"PG {j} " + progress(j, d, 100, "epoch", m) for j, n, p, m, lim, c, d in RUNNING])
    block("jobcpus", [])
    return out


# ------------------------------------------------------------------ the three local machines
MACHINES = {
    "atlas": dict(cores=256, mem=2000, disks={"/home": (300, 70), "/data": (8100, 34000)}, gpus=("rocm", 4, 64, [51, 2, 0, 38]),
                  jobs=[("310_0", 9310, "train_medium", 24, "160G", 420, 46, 80, "update"), ("310_1", 9311, "train_medium", 24, "160G", 420, 39, 80, "update"),
                        ("322", 322, "evaluate_medium", 16, "64G", 55, 210, 400, "episode")],
                  waiting=[("330_[0-3]", 330, "sweep_seed", 16, "64G", "Resources")]),
    "bench": dict(cores=104, mem=220, disks={"/mnt/d": (9000, 2100), "/mnt/c": (1500, 400)}, gpus=("nvidia", 2, 24, [12, 0]),
                  jobs=[("77", 77, "ablation_no_memory", 32, "96G", 180, 130, 600, "slot")], waiting=[]),
    "desk": dict(cores=52, mem=210, disks={"/": (640, 320), "/mnt/d": (6400, 4700)}, gpus=("nvidia", 2, 48, [0, 3]), jobs=[], waiting=[]),
}


def pids(host):
    base = {"atlas": 40000, "bench": 50000, "desk": 60000}[host]
    for i, job in enumerate(MACHINES[host]["jobs"]):
        for k in range(4):
            yield base + 10 * i + k, job, k


def local(host):
    m = MACHINES[host]
    busy = sum(j[3] for j in m["jobs"])
    out = [f"NPROC {m['cores']}", f"LOAD {busy + 1.5} {busy + 1.1}", *(f"BUSY {i}" for i in range(busy)), "CPU_SAMPLE OK"]
    used = 20 + sum(int(j[4][:-1]) * 3 // 5 for j in m["jobs"])
    out.append(f"MEM {m['mem'] * GIB} {used * GIB} {(m['mem'] - used) * GIB}")
    out += [f"DISK {p} {u * GIB} {f * GIB}" for p, (u, f) in m["disks"].items()]
    kind, count, size, fill = m["gpus"]
    for i in range(count):
        if kind == "rocm":
            out += [f"ROCM GPU[{i}]\t\t: VRAM Total Memory (B): {size * GIB}", f"ROCM GPU[{i}]\t\t: VRAM Total Used Memory (B): {fill[i] * GIB}"]
        else:
            out.append(f"NVIDIA_FB {i}, {fill[i] * 1024}, {size * 1024}, {(size - fill[i]) * 1024}, NVIDIA RTX 6000")
        out.append(f"GPUUSE {i}, {87 if fill[i] > 5 else 0}")
    out += [*(["OUSE carol 1250 9437184 3 python"] if host == "atlas" else []), "OUSE_OK"]
    for pid, job, k in pids(host):
        cpu = 100 * job[3] / 4
        out += [f"PROC {pid}|{cpu:.1f}|{8 * 2 ** 20}|0-{m['cores'] - 1}|python",
                f"JOB {pid}|1|{job[5] * 60}|{cpu:.1f}|{8 * 2 ** 20}|0-{m['cores'] - 1}|python|python -m mysim.run --job {job[2]}",
                f"PSR {pid} {k}", f"SJOB {pid} {job[1]}"]
    return out


def slurm(host):
    m = MACHINES[host]
    busy = sum(j[3] for j in m["jobs"])
    clock = lambda t: f"{t // 60}:{t % 60:02d}:00"
    out = [f"SQ {key}|{name}|RUNNING|{clock(t)}|UNLIMITED|{c}|{mem}|alice|/home/alice/project|{uid}|None|{iso(t + 1)}|(null)"
           for key, uid, name, c, mem, t, *_ in m["jobs"]]
    out += [f"SQ {key}|{name}|PENDING|0:00|UNLIMITED|{c}|{mem}|alice|/home/alice/project|{uid}|{why}|{iso(25)}|(null)"
            for key, uid, name, c, mem, why in m["waiting"]]
    first = 0
    for key, uid, name, c, mem, t, done, total, unit in m["jobs"]:
        out += [f"PG {key} " + progress(key, done, total, unit, t), f"SC {key} {first}-{first + c - 1}"]
        first += c
    alloc = sum(int(j[4][:-1]) * 1024 for j in m["jobs"])
    out.append(f"SM NodeName={host} CPUAlloc={busy} CPUTot={m['cores']} RealMemory={m['mem'] * 1024} AllocMem={alloc}")
    return out + [f"SI {host} {busy}/{m['cores'] - busy}/0/{m['cores']} 0", "SQ_OK"]


def simkind(host):
    if host == "hpc":
        return [*(f"SK {j[0]} 1" for j in (*RUNNING, *WAITING)), "SIMKIND_OK"]
    return [*(f"SIMPY {pid} 1" for pid, _, _ in pids(host)), *(f"SK {j[0]} 1" for j in MACHINES[host]["waiting"]), "SIMKIND_OK"]


def machine(host, script):
    if "SIMKIND_OK" in script:
        return simkind(host)
    if "SQ_OK" in script:
        return slurm(host)
    if "@@ END" in script:
        return cluster()
    return local(host) if "CPU_SAMPLE" in script else []


# ------------------------------------------------------------------ the agent windows
CLAUDE = "⏺ {text}\n{busy}\n❯ \n[Opus 5.6 · high] │ Context {pct}% ({used}k/1.0M)\n"
WINDOWS = [
    ("claude_01", "claude", CLAUDE.format(text="Checked the queue.", busy="✻ Working… (3m 12s · esc to interrupt)", pct=21, used=210)),
    ("claude_02", "claude", CLAUDE.format(text="The plan is written.", busy="", pct=8, used=80)),
    ("codex_01", "codex", "• Working (2m 10s • esc to interrupt)\n› Ask for a change\n  GPT-6.3 Astra high · ~/project · Context 34% used\n"),
    ("gemini_01", "agy", "Done.\n>\n~/project · Gemini 4 Neon · high │ context 12% (120k/1.0M)\n"),
    ("opencode_01", "opencode", "Checked 6 jobs.\n  esc interrupt\n  Build · MiniMax-M4 local · 41.2K (21%)  ctrl+p commands\n"),
]


NO_PROCESS = "4194999"      # above the largest process id of Linux, so no real process of this machine is looked at


def tmux(args):
    if args[0] == "display-message":
        return [NO_PROCESS] if "pane_pid" in args[-1] else ["150 60"]
    if args[0] == "list-windows":
        fields = args[args.index("-F") + 1].split("\t")
        rows = [dict(window_index=str(i), window_name=n, pane_current_command=t, window_activity=str(int(NOW - 30)), pane_pid=NO_PROCESS,
                     pane_id=f"%{i}", pane_in_mode="0") for i, (n, t, _) in enumerate(WINDOWS)]
        return ["\t".join(r.get(f[2:-1], "") for f in fields) for r in rows]
    if args[0] == "list-panes":
        fields = args[args.index("-F") + 1].split("\t")
        rows = [dict(window_id=f"@{i}", pane_id=f"%{i}", pane_pid=NO_PROCESS, pane_dead="0", pane_active="1", pane_current_command=t,
                     window_name=n) for i, (n, t, _) in enumerate(WINDOWS)]
        return ["\t".join(r.get(f[2:-1], "") for f in fields) for r in rows]
    if args[0] == "capture-pane":
        return WINDOWS[int(args[args.index("-t") + 1].lstrip("%").split(":")[-1])][2].splitlines()
    return []


def herdr(args):
    if args[2:4] == ["api", "snapshot"]:
        agents = [dict(name=f"review_{i}", pane_id=f"p{i}", workspace_id="w1", agent="codex", agent_status=s, state_change_seq=i)
                  for i, s in enumerate(("working", "idle", "idle"), 1)]
        return [json.dumps({"result": {"snapshot": {"workspaces": [{"workspace_id": "w1", "label": "reviewers"}], "agents": agents}}})]
    return ["  GPT-6.3 Astra high · ~/project · Context 18% used"]


def main():
    program, args = sys.argv[1], sys.argv[2:]
    if program == "tmux":
        lines = tmux(args)
    elif program == "herdr":
        lines = herdr(args)
    else:
        script = sys.stdin.read() if not sys.stdin.isatty() else ""
        host = "desk" if program == "bash" else next((h for h in ("hpc", "atlas", "bench") if any(h in a for a in args[:8])), "")
        lines = machine(host, script) if host else []
    print("\n".join(lines))


main()
