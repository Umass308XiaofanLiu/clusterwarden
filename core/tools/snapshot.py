"""Board snapshot access for the board tools (read-only; local mirrors only).

The collector appends one full board snapshot per minute to <board_dir>/history/<date>.jsonl. This module reads the
newest complete line, judges whether it is fresh and complete enough to act on, and lists the scheduler jobs it
shows. No ssh, no Slurm, no writes.
"""
import glob
import json
import os
import time
from pathlib import Path

import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))       # core/: settings and the board modules
import settings  # noqa: E402
from settings import CLUSTER, CONTROL, SERVER, T, WSLHOST  # noqa: E402

ROOT = Path(settings.PROJECT_ROOT)
BOARD_DIR = Path(settings.BOARD_DIR)
HIST = BOARD_DIR / "history"
PLATFORMS = (SERVER, WSLHOST, CONTROL, CLUSTER)
MAX_AGE = 600                      # seconds; a snapshot older than this is stale
TAIL_BYTES = 12_000_000            # a snapshot line is about 1.1 MB; read the tail of the newest history file


class SnapshotError(Exception):
    pass


PROC_PREFIX = "proc:"              # id of a resident process without a scheduler id: "proc:<process name>"


def base_of(job_id):
    """1234_2 -> 1234 (array member -> array id); a process id proc:<name> stays as it is."""
    job_id = str(job_id)
    return job_id if job_id.startswith(PROC_PREFIX) else job_id.split("_")[0]


def newest_snapshot(hist_dir=None):
    """Raw bytes of the newest complete snapshot line."""
    files = sorted(glob.glob(str(Path(hist_dir or HIST) / "*.jsonl")))
    if not files:
        raise SnapshotError("no board history file")
    path = files[-1]
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        fh.seek(max(0, size - TAIL_BYTES))
        data = fh.read()
    for raw in reversed(data.split(b"\n")):
        if raw.startswith(b"{"):
            try:
                json.loads(raw)
                return raw
            except ValueError:
                continue
    raise SnapshotError("no complete snapshot line in " + path)


def load_snapshot(path=None, hist_dir=None):
    """(raw bytes, parsed dict). `path` names a frozen snapshot file (one JSON line)."""
    raw = Path(path).read_bytes().strip() if path else newest_snapshot(hist_dir)
    return raw, json.loads(raw)


def coverage_detail(snap, now=None):
    """Reasons why this snapshot must not be used to write a description, as (platform or None, marker, text); empty list =
    fresh and complete. Age problems have platform None.

    Every platform is checked, because the board matcher spans all platforms (name patterns, the newest-rows window):
    a missing or cached view of any platform can hide a same-name job or a job whose text would change. Markers are
    those of the deployed collector: error, queue_only, slurm_cached_at (queue served from a cache), stale_age
    (machine read fell back to its last good read), proc_scan_partial, queue_unconfirmed; for the cluster error,
    queue_error and array_error."""
    now = time.time() if now is None else now
    out = []
    epoch = snap.get("epoch")
    if not epoch:
        return [(None, "epoch", "snapshot has no epoch")]
    age = now - float(epoch)
    if age > MAX_AGE:
        out.append((None, "age", "snapshot is %d s old (limit %d s; taken %s)" % (age, MAX_AGE, snap.get("ts_et"))))
    if age < -60:
        out.append((None, "age", "snapshot time is %d s in the future" % -age))
    local = snap.get("local") or {}
    for host in PLATFORMS:
        if host == CLUSTER:
            u = snap.get(CLUSTER)
            if not isinstance(u, dict):
                out.append((CLUSTER, "missing", T("@CLUSTER@ is missing from the snapshot")))
                continue
            for key in ("error", "queue_error", "array_error"):
                if u.get(key):
                    out.append((CLUSTER, key, T("@CLUSTER@ %s: %s") % (key, str(u[key])[:120])))
            if not isinstance(u.get("jobs"), list) or not isinstance(u.get("pending"), list):
                out.append((CLUSTER, "missing", T("@CLUSTER@ job lists missing")))
            continue
        p = local.get(host)
        if not isinstance(p, dict):
            out.append((host, "missing", "%s is missing from the snapshot" % host))
            continue
        if p.get("error"):
            out.append((host, "error", "%s read failed: %s" % (host, str(p["error"])[:120])))
        if p.get("queue_only"):
            out.append((host, "queue_only", "%s: only the queue was read (process read failed)" % host))
        if not isinstance(p.get("slurm"), dict):
            out.append((host, "no_queue", "%s: no queue data" % host))
        if p.get("slurm_cached_at") is not None:
            out.append((host, "slurm_cached_at", "%s: queue is a cached copy read %d s before the snapshot" % (
                host, float(epoch) - float(p["slurm_cached_at"]))))
        if p.get("stale_age"):
            out.append((host, "stale_age", "%s: read fell back to the last good read (%s s old)" % (host, p["stale_age"])))
        if p.get("proc_scan_partial"):
            out.append((host, "proc_scan_partial", "%s: process scan incomplete" % host))
        if p.get("queue_unconfirmed"):
            out.append((host, "queue_unconfirmed", "%s: queue absence unconfirmed" % host))
    return out


def coverage_problems(snap, now=None):
    """Texts of coverage_detail(); empty list = fresh and complete on all four platforms."""
    return [d[2] for d in coverage_detail(snap, now)]


def scheduler_jobs(snap):
    """Scheduler rows (running and pending) on every platform. id is the scheduler id (array member 1234_2)."""
    out = []
    for host, p in (snap.get("local") or {}).items():
        if isinstance(p, dict):
            for jid, j in (p.get("slurm") or {}).items():
                out.append(dict(platform=host, id=str(j.get("id") or jid), name=str(j.get("name") or ""),
                                state=str(j.get("state") or "")))
    u = snap.get(CLUSTER) or {}
    for key in ("jobs", "pending"):
        for j in u.get(key) or []:
            out.append(dict(platform=CLUSTER, id=str(j.get("id")), name=str(j.get("name") or ""),
                            state=str(j.get("state") or "")))
    return out


def projection(snap):
    """Every job and process the board shows a description for, with the raw fields the board matcher sees and the ids
    it binds by (the same ones board_detail.py passes to jkeys()). A row with a live process but neither a scheduler
    id nor a registered array has pid set and slurm None: a resident process (board kinds 脚本, 服务, 仿真 ...)."""
    out = []
    for host, p in (snap.get("local") or {}).items():
        if not isinstance(p, dict):
            continue
        for j in p.get("jobs") or []:
            if j.get("check") == "其他用户":
                continue
            ids = (j.get("slurm"), j.get("registered_array"))
            out.append(dict(platform=host, ids=ids, id=str(j.get("slurm") or j.get("registered_array") or "pid" + str(j.get("pid"))),
                            name=j.get("name") or "", texts=(j.get("name"), j.get("registered"), j.get("command")),
                            elapsed=j.get("elapsed"), pid=j.get("pid"), slurm=j.get("slurm"), kind=j.get("kind"),
                            owner=j.get("owner"), registered=j.get("registered"), command=j.get("command")))
    for j in (snap.get(CLUSTER) or {}).get("jobs") or []:
        out.append(dict(platform=CLUSTER, ids=(j.get("id"),), id=str(j.get("id")), name=j.get("name") or "",
                        texts=(j.get("name"), j.get("script"), j.get("workdir")), elapsed=j.get("elapsed")))
    return out


def is_process(e):
    """A live resident process of ours without any scheduler id (not an ended record, not a registration-only row)."""
    return (e.get("ended") is None and e.get("pid") is not None and not e.get("slurm")
            and not e["ids"][1] and bool(e.get("name")))


def ended_entries(snap, ended_states):
    """The ended jobs the board lists with a description column (board_detail.py: cluster failures and cancelled, the
    local machines' finished lists, only the states of job_status_note.ENDED_STATES, newest 60 by ended_at; a host
    that failed its read without a usable queue adds none). Same shape as projection(): texts=(name,), ids=(job id,)."""
    src = []
    u = snap.get(CLUSTER) or {}
    for f in (u.get("failures") or []) + (u.get("cancelled") or []):
        src.append((CLUSTER, f))
    for host, p in (snap.get("local") or {}).items():
        if not isinstance(p, dict) or (p.get("error") and not p.get("queue_only")):
            continue
        for f in p.get("finished") or []:
            if isinstance(f, dict) and f.get("state") in ended_states:
                src.append((host, f))
    src.sort(key=lambda hf: -((hf[1] or {}).get("ended_at") or 0))
    out = []
    for host, f in src[:60]:
        jid = str(f.get("id") or "")
        if not jid:
            continue
        out.append(dict(platform=host, ids=(jid,), id=jid, name=f.get("name") or jid, texts=(f.get("name"),),
                        elapsed=f.get("elapsed"), ended=str(f["state"]), ended_at=f.get("ended_at")))
    return out


def ended_records(snap, platform, base):
    """Ended runs of this identity: the board's LOCAL_FINISHED mirror, the snapshot's finished lists, cluster failures."""
    out, seen = [], set()
    try:
        done = json.loads((BOARD_DIR / "LOCAL_FINISHED.json").read_text(encoding="utf-8")).get("done") or {}
    except (OSError, ValueError):
        done = {}
    for v in done.values():
        if isinstance(v, dict) and str(v.get("host")) == platform and base_of(v.get("jid", "")) == base:
            out.append(dict(id=str(v["jid"]), name=str(v.get("name")), state=str(v.get("state")),
                            end=str(v.get("end") or v.get("ended_at"))))
    if platform == CLUSTER:
        u = snap.get(CLUSTER) or {}
        for key in ("failures", "cancelled", "finished"):
            for j in u.get(key) or []:
                if isinstance(j, dict) and base_of(j.get("id", "")) == base:
                    out.append(dict(id=str(j["id"]), name=str(j.get("name")), state=str(j.get("state") or key),
                                    end=str(j.get("end") or j.get("ended_at") or "")))
    else:
        for j in ((snap.get("local") or {}).get(platform) or {}).get("finished") or []:
            if isinstance(j, dict) and base_of(j.get("id", "")) == base:
                out.append(dict(id=str(j["id"]), name=str(j.get("name")), state=str(j.get("state")),
                                end=str(j.get("end") or j.get("ended_at"))))
    uniq = []
    for r in out:
        k = (r["id"], r["state"], r["end"])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    return uniq


def members(snap, platform, base):
    """Scheduler rows of one identity (a single job, or every member of one array)."""
    return [j for j in scheduler_jobs(snap) if j["platform"] == platform and base_of(j["id"]) == base]


def same_name_elsewhere(snap, name, platform, base):
    """Other live scheduler identities that carry the same job name (name re-use between runs)."""
    return sorted({"%s:%s" % (j["platform"], base_of(j["id"])) for j in scheduler_jobs(snap)
                   if j["name"] == name and (j["platform"], base_of(j["id"])) != (platform, base)})
