"""Part B: remaining-time estimates and time-limit warnings for board jobs.

Public functions (plain Python, JSON-serialisable results, for the MCP server to wrap):
    eta(platform, job_id)  -> dict   remaining time with an interval for one running job
    limit_risk()           -> list   running jobs whose predicted end exceeds their time limit

The snapshots are large (about 1 MB each), so they are reduced once to a compact index (<index_dir>/<day>.jsonl and
<day>.finished.json) that is extended incrementally.

The constants were calibrated by a backtest on eight days of real board history.
"""
from __future__ import annotations

import fcntl
import json
import math
import os
import re
import statistics
import time
from pathlib import Path

import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))       # core/: settings and the board modules
import settings  # noqa: E402
from settings import CLUSTER, CONTROL, SERVER, T, WSLHOST  # noqa: E402

BOARD_DIR = Path(settings.BOARD_DIR)
HISTORY_DIR = BOARD_DIR / "history"
INDEX_DIR = Path(os.environ.get("CLUSTERWARDEN_INDEX_DIR", settings.INDEX_DIR))

LOCAL_PLATFORMS = (SERVER, WSLHOST, CONTROL)
PLATFORMS = (CLUSTER,) + LOCAL_PLATFORMS
INDEX_DAYS = 9  # days of history the live index keeps in memory


# ---------------------------------------------------------------- parsing helpers

def parse_slurm_time(value):
    """Slurm elapsed/limit as seconds. Accepts int/float seconds, 'D-HH:MM:SS', 'HH:MM:SS', 'MM:SS'.

    None, '', 'UNLIMITED', 'INFINITE', 'Partition_Limit' and anything unreadable give None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s or s.upper() in ("UNLIMITED", "INFINITE", "NONE", "N/A", "PARTITION_LIMIT"):
        return None
    days = 0
    if "-" in s:
        d, _, s = s.partition("-")
        if not d.isdecimal():
            return None
        days = int(d)
    parts = s.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if len(nums) == 3:
        h, m, sec = nums
    elif len(nums) == 2:
        h, m, sec = 0.0, nums[0], nums[1]
    elif len(nums) == 1:
        h, m, sec = 0.0, nums[0], 0.0  # sbatch: a bare number is minutes
    else:
        return None
    return days * 86400 + h * 3600 + m * 60 + sec


def board_eta(value):
    """The board's own per-job ETA (second element of board_progress): '~73647' or 1278 -> (seconds, rough)."""
    if value is None:
        return None, False
    if isinstance(value, (int, float)):
        return float(value), False
    s = str(value).strip()
    rough = s.startswith("~")
    s = s.lstrip("~")
    return (float(s), rough) if re.fullmatch(r"\d+(\.\d+)?", s) else (None, False)


def family(name):
    """Method family of a job name: seed/index digits after the last underscore are dropped.

        'run_s1807' -> 'run_s', 'QUEUE_SMOKE' stays, 'run_c001' -> 'run_c'."""
    name = str(name or "")
    if "_" in name:
        head, _, tail = name.rpartition("_")
        tail = re.sub(r"\d+$", "", tail)
        return f"{head}_{tail}"
    return re.sub(r"\d+$", "", name) or name


def _pfile(pf):
    if not isinstance(pf, dict):
        return None
    ph = pf.get("phase")
    return {"done": pf.get("done"), "total": pf.get("total"), "unit": pf.get("unit"), "stage": pf.get("stage"),
            "phase": list(ph) if isinstance(ph, (list, tuple)) and len(ph) == 2 else None,
            "se": pf.get("stage_elapsed"), "prior": pf.get("prior"), "age": pf.get("age"),
            "state": pf.get("state")}


def snapshot_jobs(d):
    """Compact records of the RUNNING Slurm jobs in one board snapshot (all four platforms)."""
    t = d.get("epoch")
    out = []
    cluster = d.get(CLUSTER) or {}
    for j in cluster.get("jobs") or []:
        if j.get("state") != "RUNNING":
            continue
        bp = j.get("board_progress") or ["?", None]
        be, rough = board_eta(bp[1] if len(bp) > 1 else None)
        out.append({"t": t, "p": CLUSTER, "id": str(j.get("id")), "name": j.get("name"), "el": parse_slurm_time(j.get("elapsed")),
                    "lim": parse_slurm_time(j.get("limit")), "cpus": j.get("cores"), "part": (j.get("partitions") or [None])[0],
                    "bp": bp[0], "be": be, "br": rough, "pf": _pfile(j.get("pfile"))})
    for p in LOCAL_PLATFORMS:
        loc = (d.get("local") or {}).get(p) or {}
        rows = {}
        for j in loc.get("jobs") or []:
            if j.get("slurm"):
                rows[str(j["slurm"])] = j
        for jid, s in (loc.get("slurm") or {}).items():
            if s.get("state") != "RUNNING":
                continue
            j = rows.get(str(jid)) or {}
            bp = j.get("board_progress") or ["?", None]
            be, rough = board_eta(bp[1] if len(bp) > 1 else None)
            out.append({"t": t, "p": p, "id": str(jid), "name": s.get("name"), "el": parse_slurm_time(s.get("elapsed")),
                        "lim": parse_slurm_time(s.get("limit")), "cpus": s.get("cpus"), "part": None,
                        "bp": bp[0], "be": be, "br": rough, "pf": _pfile(s.get("pfile"))})
    return out


def snapshot_finished(d):
    """Finished-job records of one snapshot (final state and elapsed time are the ground truth of the backtest)."""
    t = d.get("epoch")
    out = []
    for j in (d.get(CLUSTER) or {}).get("finished") or []:
        out.append({"platform": CLUSTER, "id": str(j.get("id")), "name": j.get("name"), "state": j.get("state"),
                    "elapsed": parse_slurm_time(j.get("elapsed")), "instance": None, "ended_at": None, "verified": None,
                    "seen_at": t})
    for p in LOCAL_PLATFORMS:
        for j in ((d.get("local") or {}).get(p) or {}).get("finished") or []:
            out.append({"platform": p, "id": str(j.get("id")), "name": j.get("name"), "state": j.get("state"),
                        "elapsed": parse_slurm_time(j.get("elapsed")), "instance": j.get("instance"),
                        "ended_at": j.get("ended_at"), "verified": j.get("verified"), "seen_at": t})
    return out


# ---------------------------------------------------------------- incremental index

def _index_paths(day):
    return INDEX_DIR / f"{day}.jsonl", INDEX_DIR / f"{day}.finished.json"


def _offsets_path():
    return INDEX_DIR / "_offsets.json"


def update_index(days=None, max_seconds=None):
    """Extend the compact index with the history lines written since the last call.

    One lock serialises writers; a partial last line (append in progress) is left for the next call.
    Returns {day: new_snapshots}. Safe to call often: it only reads the new bytes."""
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    done = {}
    with open(INDEX_DIR / "_lock", "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            offsets = json.loads(_offsets_path().read_text()) if _offsets_path().is_file() else {}
        except (OSError, ValueError):
            offsets = {}
        files = sorted(HISTORY_DIR.glob("*.jsonl"))
        if days is not None:
            files = [f for f in files if f.stem in days]
        else:
            files = files[-INDEX_DAYS:]
        for f in files:
            day = f.stem
            series, fin_path = _index_paths(day)
            pos = offsets.get(day, 0)
            size = f.stat().st_size
            if size < pos:
                pos = 0  # history file replaced: rebuild this day
                series.unlink(missing_ok=True)
                fin_path.unlink(missing_ok=True)
            if size == pos:
                continue
            try:
                fin = json.loads(fin_path.read_text()) if fin_path.is_file() else {}
            except (OSError, ValueError):
                fin = {}
            n = 0
            with open(f, "rb") as src, open(series, "a") as dst:
                src.seek(pos)
                for line in src:
                    if not line.endswith(b"\n"):
                        break
                    pos += len(line)
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    n += 1
                    for rec in snapshot_jobs(d):
                        dst.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")
                    for rec in snapshot_finished(d):
                        key = f"{rec['platform']}:{rec['id']}:{rec.get('instance')}"
                        old = fin.get(key)
                        if old is None:
                            fin[key] = rec
                        elif rec["seen_at"] < old["seen_at"]:
                            old["seen_at"] = rec["seen_at"]
                    if max_seconds is not None and time.monotonic() - started > max_seconds:
                        break
            tmp = fin_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(fin, ensure_ascii=False))
            os.replace(tmp, fin_path)
            offsets[day] = pos
            tmp = _offsets_path().with_suffix(".tmp")
            tmp.write_text(json.dumps(offsets))
            os.replace(tmp, _offsets_path())
            done[day] = n
        fcntl.flock(lock, fcntl.LOCK_UN)
    return done


_cache = {"key": None, "series": None, "finished": None}


def load_index(days=None):
    """(series, finished): series[(platform, job_id)] = time-ordered records; finished = list of finished records."""
    files = sorted(INDEX_DIR.glob("2*.jsonl"))
    if days is not None:
        files = [f for f in files if f.stem in days]
    else:
        files = files[-INDEX_DAYS:]
    key = tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files)
    if days is None and _cache["key"] == key:
        return _cache["series"], _cache["finished"]
    series = {}
    for f in files:
        with open(f) as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                lst = series.setdefault((r["p"], r["id"]), [])
                if lst and lst[-1]["t"] == r["t"]:
                    continue  # the same snapshot indexed twice
                lst.append(r)
    finished = {}
    for f in files:
        fp = INDEX_DIR / f"{f.stem}.finished.json"
        if fp.is_file():
            for k, r in json.loads(fp.read_text()).items():
                old = finished.get(k)
                if old is None or r["seen_at"] < old["seen_at"]:
                    finished[k] = r
    out = (series, list(finished.values()))
    if days is None:
        _cache.update(key=key, series=out[0], finished=out[1])
    return out


# ---------------------------------------------------------------- estimators

def _quantile(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    pos = q * (len(xs) - 1)
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _stage_key(pf):
    return (tuple(pf["phase"]) if pf.get("phase") else None, pf.get("unit"), pf.get("total"))


def _lsq_slope(points):
    n = len(points)
    mt = sum(t for t, _ in points) / n
    md = sum(d for _, d in points) / n
    den = sum((t - mt) ** 2 for t, _ in points)
    if den <= 0:
        return None
    return sum((t - mt) * (d - md) for t, d in points) / den


LATER_WEIGHT = 0.1  # share of the mean phase duration assumed for each later phase (measured on the board history)


def own_pace(recs, window=7200.0, min_span=240.0, later_weight=None):
    """Remaining seconds from the job's own measured pace (snapshots up to the last one in recs).

    recs: time-ordered records of one running job. Uses the progress-file counts of the current phase:
    rate = least-squares slope of done against time over the last `window` seconds of the phase
    (falls back to done / stage_elapsed, the board's rule, when the phase is too young for a slope).
    Later phases count `later_weight` (default LATER_WEIGHT) of the mean phase duration seen so far: in the
    8-day history the last phases of multi-phase runs are short, so the board's rule of one full mean
    duration per later phase overestimates.
    Returns dict(remaining, stage_rem, later_full, basis) or dict(remaining=None, basis=<reason>)."""
    w = LATER_WEIGHT if later_weight is None else later_weight
    cur = recs[-1]
    pf = cur.get("pf")
    if not pf or not isinstance(pf.get("done"), int) or not isinstance(pf.get("total"), int) or pf["total"] <= 0:
        return {"remaining": None, "basis": "no progress file with a known total"}
    done, total = pf["done"], pf["total"]
    key = _stage_key(pf)
    # The board aggregates the per-process progress files of some jobs (for example '2 processes'); the counter then jumps
    # between different totals or goes back (2/35, 29/35, 2/27, 7/27, 2/27 ...) and is no measure of one task.
    # Refuse to extrapolate a counter whose total changed or whose done count went down inside one stage in the last 6 h.
    span = max(window, 6 * 3600)
    recent = [(r["pf"]["total"], r["pf"]["done"]) for r in recs
              if r["t"] >= cur["t"] - span and r.get("pf") and _stage_key(r["pf"]) == key and isinstance(r["pf"].get("done"), int)]
    changes = sum(1 for (t0, d0), (t1, d1) in zip(recent, recent[1:]) if t0 != t1 or d1 < d0)
    if changes:
        return {"remaining": None, "basis": "progress counter is not one steady task (total changed or done went back %d times in the last %d h)" % (
            changes, span // 3600)}
    seg = []
    for r in reversed(recs):
        q = r.get("pf")
        if not q or _stage_key(q) != key or not isinstance(q.get("done"), int):
            break
        if seg and q["done"] > seg[-1][1]:
            break  # counter went backwards in time: a reset, older points belong to an earlier segment
        seg.append((r["t"], q["done"]))
    seg.reverse()
    seg = [(t, d) for t, d in seg if t >= cur["t"] - window]
    rate, basis = None, ""
    if len(seg) >= 3 and seg[-1][0] - seg[0][0] >= min_span and seg[-1][1] > seg[0][1]:
        slope = _lsq_slope(seg)
        if slope and slope > 0:
            rate, basis = slope, "own pace (slope over the last %d min)" % round((seg[-1][0] - seg[0][0]) / 60)
    if rate is None:
        se = pf.get("se")
        if done > 0 and isinstance(se, (int, float)) and se > 0:
            rate, basis = done / se, "average pace of the phase"
        elif done > 0 and isinstance(cur.get("el"), (int, float)) and cur["el"] > 0 and not pf.get("phase"):
            rate, basis = done / cur["el"], "average pace since job start"
    if done >= total:
        stage_rem = 0.0
    elif rate:
        stage_rem = (total - done) / rate
    else:
        return {"remaining": None, "basis": "no pace yet (done = 0)"}
    later_full = 0.0
    ph = pf.get("phase")
    if ph and ph[0] < ph[1]:
        first = {}
        for r in recs:
            q = r.get("pf")
            if q and q.get("phase"):
                first.setdefault(q["phase"][0], r["t"])
        durs = [first[k + 1] - first[k] for k in sorted(first) if k + 1 in first and k < ph[0]]
        se = pf.get("se") if isinstance(pf.get("se"), (int, float)) else (cur["t"] - first.get(ph[0], cur["t"]))
        known = durs + [se + stage_rem]
        later_full = (ph[1] - ph[0]) * (sum(known) / len(known))
        basis += "; %d later phase(s) at %d%% of the mean phase duration" % (ph[1] - ph[0], round(100 * w))
    return {"remaining": stage_rem + w * later_full, "stage_rem": stage_rem, "later_full": later_full, "basis": basis}


def reference_runs(finished, platform, name, before_t):
    """Final elapsed seconds of earlier COMPLETED runs of the same method family on the same platform."""
    fam = family(name)
    out = []
    for f in finished:
        if f["platform"] != platform or f.get("state") != "COMPLETED" or not isinstance(f.get("elapsed"), (int, float)):
            continue
        if family(f["name"]) != fam:
            continue
        end = f.get("ended_at") or f.get("seen_at")
        if end is None or end > before_t:
            continue
        out.append(float(f["elapsed"]))
    return out


def reference_remaining(durations, elapsed, min_runs=3):
    """Remaining seconds given the run has already taken `elapsed`: median over reference runs that took longer.

    Returns (median, q10, q90, n_used) or None when fewer than min_runs references are still longer than the run
    (the run is already slower than the references: they say nothing about its end)."""
    if elapsed is None:
        return None
    cond = [d - elapsed for d in durations if d - elapsed > 0]
    if len(cond) < min_runs:
        return None
    return statistics.median(cond), _quantile(cond, 0.1), _quantile(cond, 0.9), len(cond)


def position(rec):
    """Progress position of a record in phase units: (phase_no - 1) + done / total, None when unknown."""
    pf = rec.get("pf")
    if not pf or not isinstance(pf.get("total"), int) or pf["total"] <= 0 or not isinstance(pf.get("done"), int):
        return None
    ph = pf.get("phase")
    return (ph[0] - 1 if ph else 0) + min(1.0, pf["done"] / pf["total"])


def phase_count(recs):
    """Number of phases a run reports (1 when it reports none)."""
    for r in reversed(recs):
        pf = r.get("pf")
        if pf and pf.get("phase"):
            return pf["phase"][1]
        if pf:
            return 1
    return None


def run_curve(recs):
    """Monotone (position, elapsed) curve of one run, or None when it has too few usable snapshots."""
    pts = []
    top = -1.0
    for r in recs:
        p = position(r)
        if p is None or r.get("el") is None:
            continue
        if p > top:  # keep the first time each new position is seen
            pts.append((p, float(r["el"])))
            top = p
    return pts if len(pts) >= 4 else None


def elapsed_at_position(curve, pos):
    """Elapsed seconds at which the run reached `pos`: linear between bracketing snapshots, None across a gap."""
    import bisect
    xs = [p for p, _ in curve]
    i = bisect.bisect_left(xs, pos)
    if i == len(xs):
        return None
    if i == 0:
        return curve[0][1] if xs[0] - pos <= 0.05 else None
    (p0, e0), (p1, e1) = curve[i - 1], curve[i]
    if p1 - p0 > 0.34:
        return None
    return e0 + (e1 - e0) * (pos - p0) / (p1 - p0) if p1 > p0 else e1


def shape_remaining(series, finished, platform, name, before_t, rec, scope="family", curves=None, min_runs=3):
    """Remaining seconds from the progress-time shape of earlier COMPLETED runs.

    Runs of one method slow down or speed up along their progress. For each reference run the share
    g_i of its total time that had passed when it was at the current position is read off its own series;
    remaining = elapsed * (1 / g - 1) with g the median over the references, so the job's own speed
    sets the scale and the references only supply the shape.
    scope 'family': same name family and platform; 'pooled': every run with the same number of phases.
    Returns dict(remaining, lo, hi, n, scope) or None (fewer than min_runs references cover the position)."""
    pos = position(rec)
    el = rec.get("el")
    if pos is None or not el or el <= 0:
        return None
    fam = family(name)
    k = None
    cur_phase = rec["pf"].get("phase")
    k = cur_phase[1] if cur_phase else 1
    gs = []
    for f in finished:
        if f.get("state") != "COMPLETED" or not isinstance(f.get("elapsed"), (int, float)) or f["elapsed"] <= 0:
            continue
        end = f.get("ended_at") or f.get("seen_at")
        if end is None or end > before_t:
            continue
        if scope == "family" and (f["platform"] != platform or family(f["name"]) != fam):
            continue
        key = (f["platform"], f["id"])
        if curves is not None and key in curves:
            curve, kk = curves[key]
        else:
            recs = series.get(key)
            curve = run_curve(recs) if recs else None
            kk = phase_count(recs) if recs else None
            if curves is not None:
                curves[key] = (curve, kk)
        if curve is None or kk != k:
            continue
        e = elapsed_at_position(curve, pos)
        if e is None or e <= 0:
            continue
        gs.append(min(1.0, e / f["elapsed"]))
    if len(gs) < min_runs:
        return None
    g, g_hi, g_lo = statistics.median(gs), _quantile(gs, 0.9), _quantile(gs, 0.1)
    if g < 0.02:
        return None
    rem = lambda x: el * (1.0 / max(x, 0.02) - 1.0)
    return {"remaining": rem(g), "lo": rem(g_hi), "hi": rem(g_lo), "n": len(gs), "scope": scope}


# ---------------------------------------------------------------- final estimate (the shipped algorithm)

# Calibrated on eight days of board history. bins of pos_norm = position / number of phases
POS_BINS = (0.0, 0.3, 0.6, 0.85, 1.01)
# single-phase runs: linear pace underestimates (per-slot cost grows along a run); factor = median(truth / linear)
CORR_SINGLE = (2.07, 1.67, 1.28, 1.0)
# truth / linear-pace remaining, 10th and 90th percentile by bin: the reported interval
RATIO_SINGLE = ((0.68, 3.23), (1.16, 2.88), (0.77, 1.72), (0.51, 1.49))
RATIO_MULTI = ((1.2, 10.0), (0.48, 3.70), (0.44, 2.87), (0.85, 2.16))
STALE_PROGRESS_S = 1800  # the board's own rule: no update for 30 min = stale
OVERHEAD_S = 600  # a finished-counter job still needs this long to close (floor of the upper bound)


def _bin(x):
    for i in range(len(POS_BINS) - 1):
        if POS_BINS[i] <= x < POS_BINS[i + 1]:
            return i
    return len(POS_BINS) - 2


def estimate_record(recs, finished=None, series=None):
    """Remaining time with an interval for the job whose time-ordered snapshot records are `recs`.

    Own measured pace (own_pace) corrected by progress position for single-phase runs; the interval is the
    10th-90th percentile band of truth/prediction measured in the backtest. A job without a usable progress file
    falls back to the earlier COMPLETED runs of its family (low confidence) when at least three exist.
    Returns dict(remaining_s, lo_s, hi_s, method, confidence, basis, position) or dict(remaining_s=None, reason=...)."""
    cur = recs[-1]
    pf = cur.get("pf")
    if pf and isinstance(pf.get("age"), (int, float)) and pf["age"] > STALE_PROGRESS_S:
        return {"remaining_s": None, "reason": "progress file not updated for %d min: no honest estimate" % (pf["age"] // 60)}
    if pf and pf.get("state") in ("finished", "failed"):
        return {"remaining_s": None, "reason": "progress file says the run is %s" % pf["state"]}
    op = own_pace(recs)
    pos = position(cur)
    if op["remaining"] is None:
        if finished is not None and cur.get("el"):
            durs = reference_runs(finished, cur["p"], cur.get("name"), cur["t"])
            ref = reference_remaining(durs, cur["el"])
            if ref:
                return {"remaining_s": ref[0], "lo_s": ref[1], "hi_s": ref[2], "method": "earlier runs of the same family",
                        "confidence": "low", "basis": "%d earlier completed runs of %s that took longer than this run so far" % (ref[3], family(cur.get("name"))),
                        "position": None}
        return {"remaining_s": None, "reason": op["basis"]}
    ph = pf.get("phase")
    k = ph[1] if ph else 1
    pn = (pos / k) if pos is not None else 0.0
    b = _bin(pn)
    pred = op["remaining"]
    if k == 1:
        point, (qlo, qhi) = pred * CORR_SINGLE[b], RATIO_SINGLE[b]
    else:
        point, (qlo, qhi) = pred, RATIO_MULTI[b]
    lo = min(point, pred * qlo)
    hi = max(point + OVERHEAD_S, pred * qhi)
    conf = "medium" if pn >= 0.3 else "low"
    return {"remaining_s": point, "lo_s": lo, "hi_s": hi, "method": "own pace" + (" with progress-position correction" if k == 1 else ""),
            "confidence": conf, "basis": op["basis"], "position": round(pn, 3), "phases": k}


# ---------------------------------------------------------------- public API

WARN_PERSIST = 5  # consecutive snapshots (about 10 min) on which the optimistic bound must overrun the limit
LIVE_MAX_AGE_S = 900  # a board snapshot older than this is reported as stale
RUNNING_GAP_S = 600  # a job counts as running when it is in a snapshot at most this much older than the newest one


def _fmt_dur(s):
    if s is None:
        return "unknown"
    neg = s < 0
    s = abs(int(round(s)))
    h, m = divmod(s // 60, 60)
    txt = "%dh %02dmin" % (h, m) if h else "%dmin" % m
    return ("-" if neg else "") + txt


def _et(epoch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    d = datetime.fromtimestamp(epoch, ZoneInfo("America/New_York"))
    return d.strftime("%Y-%m-%d %H:%M ") + d.tzname()


def _live():
    """Refresh the index from the history files and return (series, finished, latest_snapshot_epoch)."""
    try:
        update_index(max_seconds=30)
    except OSError:
        pass  # keep serving the index we have; the snapshot age below tells the caller how old it is
    series, finished = load_index()
    latest = max((recs[-1]["t"] for recs in series.values() if recs and recs[-1].get("t")), default=None)
    return series, finished, latest


def _progress_view(pf):
    if not pf:
        return None
    out = {k: pf.get(k) for k in ("done", "total", "unit", "stage")}
    out["phase"] = pf.get("phase")
    out["file_age_s"] = pf.get("age")
    return out


def eta(platform, job_id):
    """Remaining time with an interval for one job. platform: a machine name of the settings; job_id as on the board
    (array tasks like '1234_2').

    Returns a JSON-serialisable dict. Keys: found, running, summary (always); for a running job with an estimate also
    remaining_s, remaining_low_s, remaining_high_s (80% band), predicted_end_et, method, confidence, basis, progress,
    elapsed_s, limit_s, margin_to_limit_s, board_eta_s (what the board shows), snapshot_et, snapshot_age_s.
    remaining_s is None, with a reason in summary, when no honest estimate exists (no progress file, stale file...)."""
    platform = str(platform).lower().strip()
    job_id = str(job_id).strip()
    series, finished, latest = _live()
    recs = series.get((platform, job_id))
    fin = [f for f in finished if f["platform"] == platform and f["id"] == job_id]
    if not recs:
        if fin:
            f = fin[0]
            return {"found": True, "running": False, "platform": platform, "job_id": job_id, "name": f.get("name"),
                    "state": f.get("state"), "elapsed_s": f.get("elapsed"),
                    "summary": "%s %s is not running: state %s after %s." % (platform, job_id, f.get("state"), _fmt_dur(f.get("elapsed")))}
        return {"found": False, "running": False, "platform": platform, "job_id": job_id,
                "summary": "%s %s was not seen as a running job in the board history of the last %d days." % (platform, job_id, INDEX_DAYS)}
    cur = recs[-1]
    base = {"found": True, "platform": platform, "job_id": job_id, "name": cur.get("name")}
    if latest is None or cur["t"] < latest - RUNNING_GAP_S:
        f = fin[0] if fin else None
        base.update(running=False, last_seen_et=_et(cur["t"]), state=f.get("state") if f else None,
                    elapsed_s=f.get("elapsed") if f else cur.get("el"))
        base["summary"] = "%s %s (%s) is no longer running (last seen %s)%s." % (
            platform, job_id, cur.get("name"), _et(cur["t"]), ", final state %s after %s" % (f["state"], _fmt_dur(f["elapsed"])) if f else "")
        return base
    est = estimate_record(recs, finished)
    age = latest - cur["t"]
    base.update(running=True, elapsed_s=cur.get("el"), limit_s=cur.get("lim"), snapshot_et=_et(cur["t"]),
                snapshot_age_s=round(time.time() - cur["t"]), progress=_progress_view(cur.get("pf")),
                board_eta_s=cur.get("be"), board_eta_rough=cur.get("br"), board_label=cur.get("bp"))
    stale = (" (board snapshot is %d min old)" % ((time.time() - cur["t"]) // 60)) if time.time() - cur["t"] > LIVE_MAX_AGE_S else ""
    head = "%s %s (%s)" % (platform, job_id, cur.get("name"))
    if est.get("remaining_s") is None:
        base.update(remaining_s=None, remaining_low_s=None, remaining_high_s=None, method=None, confidence=None, reason=est.get("reason"))
        base["summary"] = "%s: no remaining-time estimate: %s.%s" % (head, est.get("reason"), stale)
        return base
    end = cur["t"] + est["remaining_s"]
    base.update(remaining_s=round(est["remaining_s"]), remaining_low_s=round(est["lo_s"]), remaining_high_s=round(est["hi_s"]),
                predicted_end_et=_et(end), predicted_end_range_et=[_et(cur["t"] + est["lo_s"]), _et(cur["t"] + est["hi_s"])],
                method=est["method"], confidence=est["confidence"], basis=est["basis"], position=est.get("position"))
    if cur.get("lim") and cur.get("el") is not None:
        base["margin_to_limit_s"] = round(cur["lim"] - cur["el"] - est["remaining_s"])
        base["margin_to_limit_optimistic_s"] = round(cur["lim"] - cur["el"] - est["lo_s"])
    lim_txt = ""
    if cur.get("lim") and cur.get("el") is not None:
        m = base["margin_to_limit_s"]
        lim_txt = " Time limit %s, %s %s." % (_fmt_dur(cur["lim"]), "margin" if m >= 0 else "OVERRUNS by", _fmt_dur(abs(m)))
    bt = (" Board shows %s%s." % ("about " if cur.get("br") else "", _fmt_dur(cur["be"]))) if cur.get("be") is not None else ""
    base["summary"] = "%s: about %s left (80%% range %s to %s), predicted end %s; %s confidence, %s.%s%s%s" % (
        head, _fmt_dur(est["remaining_s"]), _fmt_dur(est["lo_s"]), _fmt_dur(est["hi_s"]), _et(end), est["confidence"],
        est["method"], lim_txt, bt, stale)
    return base


def limit_risk_overview():
    """All running jobs checked against their time limit. Returns dict(summary, snapshot_et, checked, unchecked, items)."""
    series, finished, latest = _live()
    if latest is None:
        return {"summary": "No board history available.", "items": [], "checked": 0, "unchecked": {}}
    running = [recs for recs in series.values() if recs and recs[-1]["t"] >= latest - RUNNING_GAP_S]
    items, unchecked = [], {"no_time_limit": 0, "no_progress_file_or_no_estimate": 0, "too_young_under_10min": 0}
    checked = 0
    for recs in running:
        cur = recs[-1]
        if not cur.get("lim"):
            unchecked["no_time_limit"] += 1
            continue
        if cur.get("el") is None or cur["el"] < 600:
            unchecked["too_young_under_10min"] += 1
            continue
        last = [estimate_record(recs[: len(recs) - k]) for k in range(WARN_PERSIST - 1, -1, -1)] if len(recs) >= WARN_PERSIST else [estimate_record(recs)]
        now = last[-1]
        if now.get("remaining_s") is None:
            # no honest estimate: warn only on elapsed time (90% of the limit used, on 5 snapshots in a row)
            if len(recs) >= WARN_PERSIST and recs[-WARN_PERSIST]["el"] is not None and recs[-WARN_PERSIST]["el"] >= 0.9 * cur["lim"]:
                can_ext = cur["p"] != CLUSTER
                items.append({"platform": cur["p"], "job_id": cur["id"], "name": cur.get("name"), "level": "warning", "elapsed_s": round(cur["el"]),
                              "limit_s": round(cur["lim"]), "time_left_s": round(cur["lim"] - cur["el"]), "predicted_remaining_s": None,
                              "optimistic_remaining_s": None, "expected_overrun_s": None, "optimistic_overrun_s": None, "confidence": None,
                              "limit_can_be_extended": can_ext, "snapshot_et": _et(cur["t"]),
                              "summary": "%s %s (%s): WARNING: no remaining-time estimate (%s) and %d%% of the %s limit is used, %s left%s." % (
                                  cur["p"], cur["id"], cur.get("name"), now.get("reason"), round(100 * cur["el"] / cur["lim"]), _fmt_dur(cur["lim"]),
                                  _fmt_dur(cur["lim"] - cur["el"]), "" if can_ext else T("; the limit cannot be extended on @CLUSTER_TITLE@: resubmit or checkpoint now"))})
                checked += 1
            else:
                unchecked["no_progress_file_or_no_estimate"] += 1
            continue
        checked += 1
        lim, el = cur["lim"], cur["el"]
        over_point = el + now["remaining_s"] - lim
        persisted = len(last) >= WARN_PERSIST and all(
            e.get("lo_s") is not None and recs[len(recs) - WARN_PERSIST + i]["el"] + e["lo_s"] > lim for i, e in enumerate(last))
        if persisted:
            level = "warning"
        elif over_point > 0 and cur["p"] == CLUSTER:
            level = "watch"
        else:
            continue
        plat = cur["p"]
        can_ext = plat != CLUSTER
        item = {"platform": plat, "job_id": cur["id"], "name": cur.get("name"), "level": level, "elapsed_s": round(el), "limit_s": round(lim),
                "time_left_s": round(lim - el), "predicted_remaining_s": round(now["remaining_s"]),
                "optimistic_remaining_s": round(now["lo_s"]), "expected_overrun_s": round(over_point),
                "optimistic_overrun_s": round(el + now["lo_s"] - lim), "confidence": now["confidence"],
                "limit_can_be_extended": can_ext, "snapshot_et": _et(cur["t"])}
        item["summary"] = "%s %s (%s): %s. Limit %s, %s elapsed; predicted %s more (optimistic %s) so it %s by about %s%s." % (
            plat, cur["id"], cur.get("name"), "WARNING: even the optimistic estimate overruns the limit" if level == "warning"
            else "watch: the central estimate overruns the limit", _fmt_dur(lim), _fmt_dur(el), _fmt_dur(now["remaining_s"]),
            _fmt_dur(now["lo_s"]), "overruns", _fmt_dur(over_point),
            T("; the limit cannot be extended on @CLUSTER_TITLE@: resubmit or checkpoint now") if not can_ext else "; local limit can be extended with scontrol")
        items.append(item)
    items.sort(key=lambda x: (x["platform"] != CLUSTER, x["level"] != "warning", -(x["expected_overrun_s"] or 0)))
    n_w = sum(i["level"] == "warning" for i in items)
    n_wt = len(items) - n_w
    age_min = (time.time() - latest) // 60
    summary = T("%d running job(s) with a time limit checked (snapshot %s%s): %d warning, %d watch (@CLUSTER_TITLE@ only). Not checked: %s.") % (
        checked, _et(latest), ", %d min old" % age_min if time.time() - latest > LIVE_MAX_AGE_S else "", n_w, n_wt,
        ", ".join("%d %s" % (v, k.replace("_", " ")) for k, v in unchecked.items() if v) or "none")
    return {"summary": summary, "snapshot_et": _et(latest), "snapshot_age_s": round(time.time() - latest), "checked": checked,
            "unchecked": unchecked, "n_warning": n_w, "n_watch": n_wt, "items": items}


def limit_risk():
    """Running jobs whose predicted end exceeds their time limit: a list of dicts (empty when none), each with a summary.

    level 'warning': even the optimistic estimate (10th percentile of the backtested error band) overruns the limit on
    5 snapshots in a row (about 10 min), or, for a job with no honest estimate, 90% of the limit is used; backtest: 18
    false alarms in 673 completed local jobs, no miss in 8 timeouts. level 'watch' (cluster only): the central
    estimate overruns the limit but the warning rule has not fired. Use limit_risk_overview() for the counts of jobs
    checked and not checked."""
    return limit_risk_overview()["items"]
