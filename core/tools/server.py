#!/usr/bin/env python3
"""Board MCP server (stdio) for the tracker agent.

Every tool is plain tested Python (jobdesc.py, snapshot.py, ...); this file only publishes them. The tracker agent
calls the tools and explains the results; it does no arithmetic and edits no shared file itself.

Add a tool: write a function with type hints and a docstring (they become the tool's schema and help text), then
register it in the REGISTRY section below, for example (Part B and C modules):
    from eta import eta, limit_risk          ->  register(eta); register(limit_risk)
    from usage import usage_forecast         ->  register(usage_forecast)
Part B/C functions are registered at the end (eta, limit_risk, limit_risk_overview, usage_forecast).
Run:  <venv>/bin/python server.py        (stdio transport; opencode.json starts it)
"""
import datetime as _dt
import fcntl as _fcntl
import hashlib as _hashlib
import importlib.util as _importlib_util
import json as _json
import math as _math
import os as _os
import re as _re
import subprocess as _subprocess
import sys
import tempfile as _tempfile
import time as _time
from pathlib import Path
from zoneinfo import ZoneInfo as _ZoneInfo

sys.path.append(str(Path(__file__).resolve().parents[1]))       # core/: settings and the board modules
from settings import (CLUSTER, CLUSTER_WORK, CONTROL, COORDINATOR, DELIVER_COMMAND, INFO_REQ_DIR, PROGRESS_DIR,
                      SERVER, T, TRACKER, WSLHOST)

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp.server.mcpserver import MCPServer                       # noqa: E402  (mcp 2.x; v1 name was FastMCP)

import jobdesc as J                                              # noqa: E402
import pagecheck as _page                                        # noqa: E402
import snapshot as _snap_mod                                     # noqa: E402

mcp = MCPServer("board", instructions=(
    "Read-only views of the resource board plus controlled writers for job descriptions and declared-info "
    "requests/overrides. All numbers and decisions are computed by the tools; report their results as given and say "
    "when a tool refused and why."))

REGISTRY = []


def register(fn, name=None):
    """Publish a function as an MCP tool (name defaults to the function name)."""
    REGISTRY.append(fn)
    mcp.add_tool(fn, name=name or fn.__name__, description=T(fn.__doc__))
    return fn


# ------------------------------------------------------------------ Part A: job descriptions
def list_missing_descriptions() -> dict:
    """Board rows whose description is empty, taken from a fresh and complete board snapshot. Each item has kind:
    job (running Slurm job or array, platform + id), ended (a job the board still lists for 24 h after it failed,
    timed out, was cancelled and so on; state is the end state; same platform + id) or process (a resident process
    without a scheduler id, for example a script or service; job_id is proc:<process name>, key is the anchored name,
    also_matches lists other hosts running the same program name). If the snapshot is stale or any platform is
    incomplete the result is ok=false with the reason and no list."""
    return J.list_missing_descriptions()


def job_sources(platform: str, job_id: str, reference: str | None = None) -> dict:
    """Records that name this exact run (platform @SERVER@|@WSLHOST@|@CONTROL@|@CLUSTER@ and job or array id, running or ended; or
    proc:<name> for a resident process, whose core registration owner counts as submitter): submit record,
    TODO row, an optional reference file path from the wake line. Also the job's name, its state, other live jobs
    with the same name, ended runs of this id, who submitted it (submitter), whether text may be copied from the
    sources (write_mode "sources") or only the placeholder row may be written (write_mode "placeholder_only"), and
    the exact placeholder text to use (placeholder, 待 <submitter> 补)."""
    return J.job_sources(platform, job_id, reference)


def write_description(platform: str, job_id: str, task_id: str, what: str, why: str, output_path: str,
                      triage_status: str | None = None, triage_event: str | None = None,
                      reference: str | None = None, dry_run: bool = False) -> dict:
    """Write the board description of one run. The server builds the template line
    【task_id】what｜目的 why｜预期产出 output_path (+ optional ｜分诊 status，见 note), binds it to platform + job id, takes the
    shared lock and appends it (existing rows are never rewritten). Every slot is copied from job_sources text, the
    scheduler job name (the 'what' slot only), or the placeholder that job_sources gives (待 <submitter> 补; 待 @COORDINATOR@ 补
    when the submitter is unknown). When the sources lack an item, write the placeholder for that slot. Refuses with the
    reason if the snapshot is stale or incomplete, the run is neither running, nor an ended job the board still lists,
    nor a resident process, or the board already shows a description by another window (use the translation tools for
    English rows). For a process, job_id is proc:<name> and the row key is the anchored process name; for a process
    without a registered owner, write the placeholder row (what = the process name). dry_run=true checks without
    writing."""
    return J.write_description(platform, job_id, task_id, what, why, output_path, triage_status, triage_event,
                               reference, dry_run)


def list_untranslated_descriptions() -> dict:
    """Rows (running jobs, ended jobs the board still lists, resident processes) whose shown board description is mainly
    non-Chinese (fewer than 30% of its letters are CJK). Each item has platform, job_id, name, kind, state, shown_text,
    author (who wrote the shown text), cjk_share and the identifiers a translation must keep. Same snapshot rules as
    list_missing_descriptions."""
    return J.list_untranslated_descriptions()


def write_translation(platform: str, job_id: str, text_zh: str, dry_run: bool = False) -> dict:
    """Replace the English description shown for one run (platform + job id; running, ended or proc:<name>) by your
    Chinese translation.
    text_zh must be Chinese (at least 50% CJK among its letters), keep every identifier of the shown original exactly
    (task ids, job ids, file names, paths, numbers), and contain no command names, host names followed by / or :,
    progress counts, ETA or core counts. Do not add （译自 ...）: the server appends it, naming the original author.
    Refuses with the missing identifiers or the failed check. dry_run=true checks without writing."""
    return J.write_translation(platform, job_id, text_zh, dry_run)


def jobdesc_status() -> dict:
    """Board snapshot age and coverage, JOB_DESC_zh.tsv facts (rows, bound rows, sha256), board entries without a
    description, whether the board consumer supports run-bound rows, and the last audit lines."""
    return J.jobdesc_status()


register(list_missing_descriptions)
register(job_sources)
register(write_description)
register(list_untranslated_descriptions)
register(write_translation)
register(jobdesc_status)

# ------------------------------------------------------------------ Part B (eta.py) and Part C (usage.py)
# Functions are published as delivered; the wrappers below only add the tool descriptions the model sees.
import eta as _eta                                               # noqa: E402
import usage as _usage                                           # noqa: E402


def eta(platform: str, job_id: str) -> dict:
    """Remaining time with an 80% interval for one running job (platform @CLUSTER@|@SERVER@|@WSLHOST@|@CONTROL@; job id as on the
    board, array members like 1234_2). remaining_s is null with the reason in summary when no honest estimate exists."""
    return _eta.eta(platform, job_id)


def limit_risk() -> dict:
    """Running jobs whose predicted end exceeds their time limit. Returns an object: items (a list, empty when none,
    each item with its own summary), count (number of items) and summary (one line). Items have level warning or watch."""
    items = _eta.limit_risk()
    n = len(items)
    return {"items": items, "count": n,
            "summary": ("%d job(s) at risk" % n) if n else "no running job at risk"}


def limit_risk_overview() -> dict:
    """All running jobs checked against their time limit: summary, snapshot time, counts checked/unchecked, items."""
    return _eta.limit_risk_overview()


def usage_forecast(provider: str) -> dict:
    """Usage forecast (display only) for provider Claude, Codex or Gemini, from the board ledgers."""
    return _usage.usage_forecast(provider)


register(eta)
register(limit_risk)
register(limit_risk_overview)
register(usage_forecast)

# ------------------------------------------------------------------ Part D: board info requests
_ET = _ZoneInfo("America/New_York")
_INFO_REQ_SCHEMA = T("@SCHEMA_PREFIX@-board-info-answer/1")
_REASK_AFTER_S = 3600
_PLACEHOLDER_RE = _re.compile(r"待\s+[A-Za-z0-9_]+\s+补")
_SAFE_ABS_PATH_RE = _re.compile(r"/[A-Za-z0-9_./-]+\Z")
_OVERRIDES_HEADER = [
    "platform", "job_id", "job_type", "progress_file", "expected_cores",
    "expected_mem_gb", "owner", "purpose", "unavailable_reason", "updated_by", "updated_et",
]
_FORBIDDEN_MEASURED_KEYS = frozenset({
    "cores_in_use", "used_cores", "busy_cores", "cpu_used", "used_ncores",
    "memory_in_use", "memory_in_use_gb", "mem_used", "rss", "rss_gb",
    "progress", "progress_fraction", "progress_done", "progress_total",
    "done", "total", "remaining_time", "remaining_s", "eta", "eta_s",
})
_ANSWER_ALLOWED_KEYS = frozenset({
    "schema", "platform", "job_id", "job_name",
    "task_id", "what", "why", "output_path", "description_zh",
    "job_type", "progress_file", "expected_cores", "expected_mem_gb",
    "owner", "purpose", "unavailable_reason",
})


def _info_req_dir(override_dir=None) -> Path:
    if override_dir is not None:
        return Path(override_dir)
    env = _os.environ.get("CLUSTERWARDEN_INFO_REQ_DIR")
    return Path(env) if env else J.ROOT / INFO_REQ_DIR


def _overrides_path(paths=None, override_path=None) -> Path:
    if override_path is not None:
        return Path(override_path)
    env = _os.environ.get("CLUSTERWARDEN_OVERRIDES_PATH")
    if env:
        return Path(env)
    p = paths or J.Paths()
    return Path(p.tsv).parent / "JOB_OVERRIDES.tsv"


def _safe_id(job_id: str) -> str:
    return _re.sub(r"[^A-Za-z0-9_.-]+", "_", str(job_id))


def _answer_file_path(platform: str, job_id: str, info_dir=None) -> Path:
    return _info_req_dir(info_dir) / f"{platform}_{_safe_id(job_id)}.json"


def _status_file_path(info_dir=None) -> Path:
    return _info_req_dir(info_dir) / "STATUS.json"


def _fmt_hhmm_et(ts=None) -> str:
    return _dt.datetime.fromtimestamp(_time.time() if ts is None else ts, _ET).strftime("%H:%M ET")


def _fmt_stamp_et(ts=None) -> str:
    return _dt.datetime.fromtimestamp(_time.time() if ts is None else ts, _ET).strftime("%m-%d %H:%M ET")


def _read_overrides_map(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        return {}
    out = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    header = None
    for raw in lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        cols = raw.split("\t")
        if header is None and cols[0] == "platform":
            header = cols
            continue
        if header is None:
            header = list(_OVERRIDES_HEADER)
        rec = {k: (cols[i].strip() if i < len(cols) else "") for i, k in enumerate(header)}
        if rec.get("platform") and rec.get("job_id"):
            out[(rec["platform"], rec["job_id"])] = rec
    return out


def _write_override_row(path: Path, row_dict: dict) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.parent / f".{path.name}.lock"
    with open(lock_path, "a", encoding="utf-8") as lfh:
        _fcntl.flock(lfh, _fcntl.LOCK_EX)
        try:
            existing = []
            if path.is_file() and not path.is_symlink():
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                header = None
                for raw in lines:
                    if not raw.strip() or raw.lstrip().startswith("#"):
                        continue
                    cols = raw.split("\t")
                    if header is None and cols[0] == "platform":
                        header = cols
                        continue
                    if header is None:
                        header = list(_OVERRIDES_HEADER)
                    existing.append({k: (cols[i].strip() if i < len(cols) else "") for i, k in enumerate(header)})
            key = (row_dict["platform"], row_dict["job_id"])
            updated = []
            replaced = False
            for rec in existing:
                if (rec.get("platform"), rec.get("job_id")) == key:
                    merged = dict(rec)
                    for k, v in row_dict.items():
                        if v != "" and v is not None:
                            merged[k] = str(v)
                    updated.append(merged)
                    replaced = True
                else:
                    updated.append(rec)
            if not replaced:
                updated.append({k: ("" if row_dict.get(k) is None else str(row_dict.get(k))) for k in _OVERRIDES_HEADER})
            buf = ["\t".join(_OVERRIDES_HEADER)]
            for rec in updated:
                buf.append("\t".join(str(rec.get(k, "")).replace("\t", " ").replace("\n", " ") for k in _OVERRIDES_HEADER))
            text = "\n".join(buf) + "\n"
            fd, tmp = _tempfile.mkstemp(dir=path.parent, prefix=".overrides-")
            try:
                with _os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                    fh.flush()
                    _os.fsync(fh.fileno())
                _os.replace(tmp, path)
            finally:
                try:
                    _os.unlink(tmp)
                except FileNotFoundError:
                    pass
            return next(r for r in updated if (r.get("platform"), r.get("job_id")) == key)
        finally:
            _fcntl.flock(lfh, _fcntl.LOCK_UN)


def _load_status_doc(status_path: Path) -> dict:
    if status_path.is_symlink() or not status_path.is_file():
        return {"schema": T("@SCHEMA_PREFIX@-board-info-status/1"), "requests": {}}
    try:
        doc = _json.loads(status_path.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("requests"), dict):
            return doc
    except (OSError, ValueError):
        pass
    return {"schema": T("@SCHEMA_PREFIX@-board-info-status/1"), "requests": {}}


def _save_status_doc(status_path: Path, doc: dict) -> None:
    status_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = _tempfile.mkstemp(dir=status_path.parent, prefix=".status-")
    try:
        with _os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(_json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            fh.flush()
            _os.fsync(fh.fileno())
        _os.replace(tmp, status_path)
    finally:
        try:
            _os.unlink(tmp)
        except FileNotFoundError:
            pass


_compiled_patterns = {}


def _compiled(text):
    """Compiled row pattern, None when invalid. re keeps only 512 patterns; the table has 3,500, so every search compiled
    its pattern again and one listing took over 2 minutes."""
    if text not in _compiled_patterns:
        try:
            _compiled_patterns[text] = _re.compile(text, _re.I)
        except _re.error:
            _compiled_patterns[text] = None
    return _compiled_patterns[text]


def _find_desc_match(tools, rows, plat: str, name: str, keys: tuple, extra_texts=()):
    """Mirror board_detail.py:zh() and return (shown_text, source_detail)."""
    texts = tuple(t for t in (name, *extra_texts) if t)
    hay = " ".join(texts)
    if keys:
        for want in keys:
            hits = [(idx, row) for idx, row in enumerate(rows, 1) if row[0].lower() == want.lower()]
            if hits:
                idx, row = hits[-1]
                shown = row[1] + ("（" + " ".join(x for x in row[2:4] if x) + "）" if len(row) > 2 and any(row[2:4]) else "")
                return shown, f"JOB_DESC_zh.tsv row {idx} (selector {row[0]})"
    best = None
    best_len = -1
    for idx, row in enumerate(rows, 1):
        pattern = _compiled(row[0])
        for one in (hay, *texts) if pattern else ():
            m = pattern.search(one)
            if m and len(m[0]) >= best_len:
                best = (idx, row)
                best_len = len(m[0])
    if best is not None:
        idx, row = best
        shown = row[1] + ("（" + " ".join(x for x in row[2:4] if x) + "）" if len(row) > 2 and any(row[2:4]) else "")
        return shown, f"JOB_DESC_zh.tsv row {idx} (pattern {row[0]})"
    return None, f"JOB_DESC_zh.tsv (no match; expected selector {keys[0] if keys else '^' + _re.escape(name) + '$'})"


_PID_PREFIX = "pid:"
_REG_PREFIX = "reg:"
_board_detail_cache = {}


def _load_board_detail_mod(paths, board_detail_path=None):
    """Load board_detail.py (single source for '待核实' classification) without writing bytecode."""
    bd_path = Path(board_detail_path) if board_detail_path is not None else (Path(paths.board_code) / "board_detail.py")
    st = bd_path.stat()
    key = (str(bd_path.resolve()), st.st_mtime_ns, st.st_size)
    cached = _board_detail_cache.get(key)
    if cached is not None:
        return cached
    spec = _importlib_util.spec_from_file_location("_board_detail_shared", str(bd_path))
    if spec is None or spec.loader is None:
        raise J.Refuse(f"cannot load board_detail module from {bd_path}")
    mod = _importlib_util.module_from_spec(spec)
    prev_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    parent = str(bd_path.parent)
    added = parent not in sys.path
    if added:
        sys.path.insert(0, parent)
    try:
        spec.loader.exec_module(mod)
    finally:
        if added:
            try:
                sys.path.remove(parent)
            except ValueError:
                pass
        sys.dont_write_bytecode = prev_dont_write
    _board_detail_cache.clear()
    _board_detail_cache[key] = mod
    return mod


def _summarize_member_provenance(members, id_fn, val_fn) -> str:
    """Summarize collector values across grouped array members while preserving every member id."""
    if len(members) == 1:
        return f"{id_fn(members[0])}={val_fn(members[0])}"
    buckets = {}
    for m in members:
        buckets.setdefault(val_fn(m), []).append(id_fn(m))
    return "; ".join(f"[{','.join(mids)}]: {val}" for val, mids in buckets.items())


def _unavail_covers(raw_ur: str, field_name: str) -> bool:
    """True when unavailable_reason explains why field_name cannot exist.
    Structured form ('field1: reason；field2: reason') matches named fields; plain text covers any non-desc gap."""
    txt = (raw_ur or "").strip()
    if not txt:
        return False
    parts = [p.strip() for p in txt.split("；") if p.strip()]
    structured = [p.split(":", 1)[0].strip() for p in parts if ":" in p and _re.fullmatch(r"[a-z_]{2,32}", p.split(":", 1)[0].strip())]
    if structured:
        return field_name in structured
    return True


def _write_bound_description(paths, platform: str, job_id_str: str, desc: str, author: str,
                             *, policy: str, now_ts: float, require_active_job: bool = False) -> dict:
    """Append an exact ^job:<platform>:<id>$ description row to JOB_DESC_zh.tsv using jobdesc's exact lock,
    public-board filter, O_APPEND commit, and audit log. Used for instance-bound non-Slurm pid:<pid> processes,
    active Slurm arrays containing COMPLETING members alongside RUNNING members, and local live processes carrying a
    Slurm job id absent from squeue."""
    selector = f"^job:{platform}:{job_id_str}$"
    tools = J.deployed_tools(paths)
    if require_active_job:
        _, snap = _snap_mod.load_snapshot(paths.snapshot_file, paths.hist)
        problems = _snap_mod.coverage_problems(snap, now_ts)
        if problems:
            raise J.Refuse("snapshot not usable: " + "; ".join(problems), 1)
        ms = _snap_mod.members(snap, platform, job_id_str)
        states = {str(m.get("state") or "").upper() for m in ms}
        active_sched = bool(ms) and (states <= {"RUNNING", "COMPLETING", "PENDING"}) and bool(states & {"RUNNING", "PENDING"})
        active_local_proc = False
        if not active_sched and platform in (SERVER, WSLHOST, CONTROL):
            loc_jobs = ((snap.get("local") or {}).get(platform) or {}).get("jobs") or []
            active_local_proc = any(
                j.get("pid") is not None and j.get("slurm") and J.base_of(str(j["slurm"])) == job_id_str
                for j in loc_jobs
            )
        if not active_sched and not active_local_proc:
            raise J.Refuse(f"{platform}:{job_id_str} is not an active running/pending job in the snapshot", 2)
    if policy == "opencode":
        J.check_template(desc, paths, tools)
    else:
        J.check_free_text(desc)

    def _check_and_build(pre_b: bytes):
        pre = pre_b.decode("utf-8")
        cand, mode, idx = J.candidate_for(pre, selector, author, desc, J.now_et(now_ts))
        rows_pre = J.parse_rows(tools, pre)
        newest = [r for r in rows_pre if r[0] == selector]
        if newest and newest[-1][1] == desc and newest[-1][2:3] == [author]:
            raise J.Refuse("no change: the newest row of this run already has this description", 2)
        line = cand.splitlines()[idx]
        pub_cols = "\t".join(line.split("\t")[1:])
        hits = tools["fb"].audit(pub_cols, tools["hosts"])
        if hits:
            raise J.Refuse("public board filter would block this line: " + ",".join(hits))
        return cand, mode, idx, line

    pre_b = J.read_tsv(paths)
    _check_and_build(pre_b)
    with J._Lock(paths.lock):
        pre_b = J.read_tsv(paths)
        cand, mode, idx, line = _check_and_build(pre_b)
        add = J.commit_bytes(paths, pre_b, cand.encode("utf-8"))
        written = J.read_tsv(paths)
        at = written.rfind(add)
        if not written.startswith(pre_b) or at < len(pre_b):
            J.audit_line(paths, (J.now_et(now_ts), author, f"{platform}:{job_id_str}", "HOLD", mode, idx + 1, "", "post-write mismatch"))
            raise J.Refuse("HOLD after write: post-write file mismatch", 3)
        J.audit_line(paths, (J.now_et(now_ts), author, f"{platform}:{job_id_str}", "PASS", mode, idx + 1, J.sha(written),
                             line.replace("\t", " | ")))
    return {
        "status": "WRITTEN",
        "mode": mode,
        "index": idx + 1,
        "line": line,
        "selector": selector,
        "tsv_sha256": J.sha(written),
    }


_ASK_AFTER_S = 1800          # a job may run or wait this long before its missing progress or description is asked for
_ASK_PROCESS_AFTER_S = 3600  # a process without a scheduler id is asked for only when it stays


def _fields_to_ask(platform, job_id, name, missing, age_s, state_unverified):
    """(fields worth a question, {field: why not asked}). Most questions of the first version were about programs that
    ran for seconds, or about the remaining time, which an answer file may not even contain."""
    ask, skipped = [], {}
    age = float(age_s) if isinstance(age_s, (int, float)) else None
    process = job_id.startswith(_PID_PREFIX) or job_id.startswith(J.PROC_PREFIX)
    for f in missing:
        if state_unverified:
            ask.append(f)
        elif f == "remaining_time":
            skipped[f] = "computed from the progress file; no answer can give it"
        elif process and name.startswith("["):
            skipped[f] = "an ended program that its parent has not cleared yet"
        elif process and platform == CONTROL:
            skipped[f] = T("local program on @CONTROL@, not a run")
        elif process and f != "description":
            skipped[f] = "a process without a scheduler id has no declared cores, memory or progress"
        elif process and (age is None or age < _ASK_PROCESS_AFTER_S):
            skipped[f] = "process younger than 60 min"
        elif f in ("progress", "description") and age is not None and age < _ASK_AFTER_S:
            skipped[f] = "job younger than 30 min; looked up again at the next check"
        else:
            ask.append(f)
    return ask, skipped


def _oldest(records, field):
    """Largest age in seconds among the records (seconds, or Slurm text like 1-02:03:04); None when no record has one."""
    ages = []
    for r in records:
        v = r.get(field)
        if isinstance(v, str) and ":" in v:
            days, _, rest = v.rpartition("-")
            v = int(days or 0) * 86400 + sum(int(x) * 60 ** i for i, x in enumerate(reversed(rest.split(":"))))
        if isinstance(v, (int, float)):
            ages.append(v)
    return max(ages) if ages else None


def _live_keys(snap):
    """{platform: (scheduler base ids in the queue, process ids seen)} of one snapshot."""
    out = {}
    for plat in J.PLATFORMS:
        ids = {J.base_of(k) for k in _page.queue_of(snap, plat)}
        pids = set()
        if plat != CLUSTER:
            for j in ((snap.get("local") or {}).get(plat) or {}).get("jobs") or []:
                if j.get("slurm"):
                    ids.add(J.base_of(str(j["slurm"])))
                if j.get("pid") is not None:
                    pids.add(str(j["pid"]))
        out[plat] = (ids, pids)
    return out


def _close_ended_requests_impl(paths=None, now=None, info_dir=None, dry_run=False) -> dict:
    """Set the status of open questions to closed when the job or process has ended. Changes STATUS.json only."""
    paths = paths or J.Paths()
    now_ts = _time.time() if now is None else now
    try:
        _, snap = _snap_mod.load_snapshot(paths.snapshot_file, paths.hist)
    except _snap_mod.SnapshotError as exc:
        return {"ok": False, "status": "REFUSED", "reason": str(exc), "exit_code": 1}
    bad = {}
    for plat, _marker, text in _snap_mod.coverage_detail(snap, now_ts):
        bad.setdefault(plat, []).append(text)
    if None in bad:
        return {"ok": False, "status": "REFUSED", "reason": "; ".join(bad[None]), "exit_code": 1}
    taken = float(snap["epoch"])
    live = _live_keys(snap)
    req_dir = _info_req_dir(info_dir)
    status_path = _status_file_path(req_dir)
    closed, kept = [], {}
    with open(req_dir / ".STATUS.lock", "a", encoding="utf-8") as lfh:
        _fcntl.flock(lfh, _fcntl.LOCK_EX)
        try:
            doc = _load_status_doc(status_path)
            for key, rec in doc["requests"].items():
                if not isinstance(rec, dict) or rec.get("status") not in ("open", "reasked", "overdue"):
                    continue
                plat, jid = str(rec.get("platform")), str(rec.get("job_id"))
                why = None
                if plat not in live:
                    why = "unknown platform"
                elif plat in bad:
                    why = "platform not fully read"
                elif float(rec.get("requested_at_epoch") or 0) >= taken:
                    why = "asked after the snapshot"
                elif jid.startswith(_PID_PREFIX):
                    if jid[len(_PID_PREFIX):] in live[plat][1]:
                        why = "process still there"
                    else:
                        reason = "process no longer in the full process scan"
                elif _re.fullmatch(r"\d+(_\S+)?", jid):
                    if J.base_of(jid) in live[plat][0]:
                        why = "job still in the queue"
                    else:
                        reason = "job no longer in the scheduler queue"
                else:
                    why = "id is neither a job nor a process"
                if why:
                    kept[why] = kept.get(why, 0) + 1
                    continue
                closed.append(key)
                rec.update(status_before_close=rec["status"], status="closed", closed_reason=reason,
                           closed_at_epoch=now_ts, closed_at_et=_fmt_stamp_et(now_ts), closed_snapshot_et=snap.get("ts_et"))
            if closed and not dry_run:
                _save_status_doc(status_path, doc)
        finally:
            _fcntl.flock(lfh, _fcntl.LOCK_UN)
    return {"ok": True, "exit_code": 0, "status": "DRY_RUN" if dry_run else "CLOSED", "snapshot_et": snap.get("ts_et"),
            "closed_count": len(closed), "closed": closed[:20], "still_open_count": sum(kept.values()), "still_open": kept}


def _list_incomplete_rows_impl(paths=None, now=None, overrides_path=None, info_dir=None,
                               board_detail_path=None) -> dict:
    paths = paths or J.Paths()
    now_ts = _time.time() if now is None else now
    try:
        tools = J.deployed_tools(paths)
        bd_mod = _load_board_detail_mod(paths, board_detail_path=board_detail_path)
        _, snap = _snap_mod.load_snapshot(paths.snapshot_file, paths.hist)
        problems = _snap_mod.coverage_problems(snap, now_ts)
        if problems:
            return {"ok": False, "status": "REFUSED", "reason": "snapshot not usable: " + "; ".join(problems),
                    "problems": problems, "exit_code": 1}
        tsv_text = J.read_tsv(paths).decode("utf-8")
        desc_rows = J.parse_rows(tools, tsv_text)
    except J.Refuse as exc:
        return {"ok": False, "status": "REFUSED", "reason": str(exc), "exit_code": exc.code}

    unverified_rows = bd_mod.collect_unverified_rows(snap) if hasattr(bd_mod, "collect_unverified_rows") else []
    unverified_job_ids = {id(u["job"]) for u in unverified_rows if isinstance(u, dict) and u.get("job") is not None}

    ov_path = _overrides_path(paths, overrides_path)
    overrides = _read_overrides_map(ov_path)
    st_path = _status_file_path(info_dir)
    status_doc = _load_status_doc(st_path)
    all_reqs = {
        k: v for k, v in (status_doc.get("requests") or {}).items()
        if isinstance(v, dict)
    }
    open_reqs = {
        k: v for k, v in all_reqs.items()
        if v.get("status") in ("open", "reasked", "overdue")
    }
    jkeys = J._board_funcs(tools, desc_rows)[0]

    incomplete = []
    not_asked = []
    checked = {CLUSTER: 0, SERVER: 0, WSLHOST: 0, CONTROL: 0}
    seen_keys = set()

    def _inspect_row(plat: str, jid: str, name: str, state: str, kind_raw, core_ok: bool, core_src: str,
                     mem_ok: bool, mem_src: str, prog_ok: bool, prog_src: str, eta_ok: bool, eta_src: str,
                     desc_keys: tuple, desc_texts: tuple, kind_src: str,
                     member_ids: list | None = None, check_progress: bool = True,
                     member_desc_ok: bool = False, state_unverified: bool = False,
                     state_src: str | None = None, age_s=None):
        is_proc = jid.startswith(J.PROC_PREFIX) or jid.startswith(_PID_PREFIX) or jid.startswith(_REG_PREFIX)
        base = jid if is_proc else J.base_of(jid)
        dedup_key = (plat, jid)
        if dedup_key in seen_keys:
            return
        seen_keys.add(dedup_key)
        checked[plat] += 1

        ov = overrides.get((plat, jid)) or overrides.get((plat, base)) or {}
        if not ov and member_ids:
            for mid in member_ids:
                if (plat, mid) in overrides:
                    ov = overrides[(plat, mid)]
                    break
        ur = ov.get("unavailable_reason") or ""
        desc_shown, desc_src = _find_desc_match(tools, desc_rows, plat, name, desc_keys, desc_texts)
        if not desc_shown and member_desc_ok:
            desc_shown = "(per-member descriptions)"
            desc_src = f"JOB_DESC_zh.tsv (all members matched: {member_ids})"
        elif member_ids and len(member_ids) > 1:
            desc_src = f"{desc_src}; members={member_ids}"

        # Separate source registration from measurement availability. prog_ok / eta_ok come ONLY from
        # collector-populated snapshot fields (board_progress / pfile), never from the mere declaration of
        # progress_file in JOB_OVERRIDES.tsv.
        ov_pf = (ov.get("progress_file") or "").strip()
        declared_sources = {}
        if ov_pf:
            declared_sources["progress_file"] = ov_pf
        if prog_ok:
            prog_source_state = "collected"
        elif _unavail_covers(ur, "progress"):
            prog_source_state = "unavailable"
        elif ov_pf:
            prog_source_state = "declared_awaiting_collector"
        else:
            prog_source_state = "undeclared"

        resolved_kind = kind_raw if kind_raw not in (None, "", "其他", "other") else (ov.get("job_type") or None)
        missing = []
        if state_unverified and not _unavail_covers(ur, "state"):
            missing.append("state")
        if not resolved_kind and not _unavail_covers(ur, "job_type"):
            missing.append("job_type")
        if not core_ok and not ov.get("expected_cores") and not _unavail_covers(ur, "core_binding"):
            missing.append("core_binding")
        if not mem_ok and not ov.get("expected_mem_gb") and not _unavail_covers(ur, "memory"):
            missing.append("memory")
        if check_progress and state != "PENDING":
            if not prog_ok and not _unavail_covers(ur, "progress"):
                missing.append("progress")
            if not eta_ok and not _unavail_covers(ur, "remaining_time"):
                missing.append("remaining_time")
        if not desc_shown or _PLACEHOLDER_RE.search(desc_shown):
            missing.append("description")

        if not missing:
            return
        # Ask only for what nobody but the submitter can tell. An answer already written stays listed.
        ask, skipped = _fields_to_ask(plat, jid, name, missing, age_s, state_unverified)
        if not ask:
            answered = _answer_file_path(plat, jid, info_dir)
            rec = all_reqs.get(f"{plat}:{jid}") or {}
            if not (rec.get("status") in ("open", "reasked", "overdue") and answered.is_file()):
                not_asked.append({"platform": plat, "job_id": jid, "name": name, "fields": skipped})
                return
            ask = missing
        missing = ask
        req = open_reqs.get(f"{plat}:{jid}") or open_reqs.get(f"{plat}:{base}")
        applied_rec = all_reqs.get(f"{plat}:{jid}") or all_reqs.get(f"{plat}:{base}")
        if not (isinstance(applied_rec, dict) and applied_rec.get("status") == "applied"):
            applied_rec = None
        prog_src_full = f"{prog_src}; override={ov_path}"
        if ov_pf and not prog_ok:
            prog_src_full += f"; declared_progress_file={ov_pf!r} (awaiting collector sample)"
        item = {
            "platform": plat,
            "job_id": jid,
            "name": name,
            "state": state,
            "missing_fields": missing,
            "declared_sources": declared_sources,
            "progress_source_state": prog_source_state,
            "sources": {
                **({"state": state_src} if state_src is not None else {}),
                "job_type": f"{kind_src}; override={ov_path}",
                "core_binding": f"{core_src}; override={ov_path}",
                "memory": f"{mem_src}; override={ov_path}",
                "progress": prog_src_full,
                "remaining_time": f"{eta_src}; override={ov_path}",
                "description": desc_src,
            },
            "open_request": (
                {
                    "status": req.get("status"),
                    "requested_at_et": req.get("requested_at_et"),
                    "overdue": bool(req.get("overdue")),
                    "answer_path": req.get("answer_path"),
                } if req else None
            ),
            "applied_request": (
                {
                    "status": applied_rec.get("status"),
                    "applied_at_et": applied_rec.get("applied_at_et"),
                    "applied_answer_sha256": applied_rec.get("applied_answer_sha256"),
                    "answer_path": applied_rec.get("answer_path"),
                } if applied_rec else None
            ),
        }
        if member_ids and (len(member_ids) > 1 or member_ids[0] != jid):
            item["member_ids"] = member_ids
        incomplete.append(item)

    # 1. the cluster live jobs (RUNNING / COMPLETING / PENDING), grouped by array base ID to match the displayed board
    # row while preserving member-specific provenance in field sources.
    cluster_groups = {}
    cluster_order = []
    for j in (snap.get(CLUSTER) or {}).get("jobs") or []:
        if id(j) in unverified_job_ids:
            continue
        st = str(j.get("state") or "").upper()
        if st not in ("RUNNING", "COMPLETING", "PENDING"):
            continue
        jid = str(j.get("id") or "")
        if not jid:
            continue
        base_id = J.base_of(jid)
        if base_id not in cluster_groups:
            cluster_groups[base_id] = []
            cluster_order.append(base_id)
        cluster_groups[base_id].append(j)

    cluster_arrays = (snap.get("arrays") or {}).get(CLUSTER) or {}
    for base_id in cluster_order:
        grp = cluster_groups[base_id]
        mids = [str(m["id"]) for m in grp]
        is_array = len(grp) > 1 or any("_" in mid for mid in mids)
        name = str(grp[0].get("name") or base_id)
        states = [str(m.get("state") or "").upper() for m in grp]
        agg_state = "RUNNING" if any(st in ("RUNNING", "COMPLETING") for st in states) else "PENDING"
        running_ms = [m for m in grp if str(m.get("state") or "").upper() == "RUNNING"]
        kind_vals = [m.get("kind") for m in grp if m.get("kind") not in (None, "", "其他", "other")]
        kind_raw = kind_vals[0] if kind_vals else None
        cores_ok = all((str(m.get("cores") or "").isdecimal() and int(m["cores"]) > 0) or bool(m.get("cpu_ids")) for m in grp)
        mem_ok = all((m.get("mem_used") is not None) or (m.get("mem_req") is not None) for m in grp)
        arr_info = cluster_arrays.get(base_id) if is_array else None
        if running_ms:
            prog_ok = any(((m.get("board_progress") or (None, None))[0] not in (None, "", "?")) or bool(m.get("pfile")) for m in running_ms) or bool(arr_info)
            eta_ok = any((m.get("board_progress") or (None, None))[1] is not None for m in running_ms) or (isinstance(arr_info, dict) and arr_info.get("eta") is not None)
        else:
            prog_ok = True
            eta_ok = True
        desc_texts = tuple(dict.fromkeys(x for m in grp for x in (m.get("script"), m.get("workdir")) if x))
        member_desc_ok = False
        if is_array:
            member_desc_ok = all(
                bool(_find_desc_match(tools, desc_rows, CLUSTER, str(m.get("name") or name),
                                      jkeys(CLUSTER, str(m["id"])), (m.get("script"), m.get("workdir")))[0])
                for m in grp
            )
        _inspect_row(
            plat=CLUSTER, jid=base_id, name=name, state=agg_state, kind_raw=kind_raw,
            core_ok=cores_ok,
            core_src=T("@CLUSTER@.jobs[] ") + _summarize_member_provenance(
                grp, lambda m: str(m["id"]), lambda m: f"cores={m.get('cores')!r},cpu_ids={m.get('cpu_ids')!r}"),
            mem_ok=mem_ok,
            mem_src=T("@CLUSTER@.jobs[] ") + _summarize_member_provenance(
                grp, lambda m: str(m["id"]), lambda m: f"mem_used={m.get('mem_used')!r},mem_req={m.get('mem_req')!r}"),
            prog_ok=prog_ok,
            prog_src=(T("@CLUSTER@.jobs[] ") + _summarize_member_provenance(
                grp, lambda m: str(m["id"]),
                lambda m: f"state={m.get('state')},bp0={(m.get('board_progress') or (None, None))[0]!r},pfile={m.get('pfile')!r}")
                + (f"; arrays.{CLUSTER}[{base_id}]={arr_info!r}" if arr_info else "")
                + f" ({CLUSTER_WORK}/{PROGRESS_DIR}/{base_id}.json)"),
            eta_ok=eta_ok,
            eta_src=(T("@CLUSTER@.jobs[] ") + _summarize_member_provenance(
                grp, lambda m: str(m["id"]),
                lambda m: f"bp1={(m.get('board_progress') or (None, None))[1]!r}")
                + " (progress-file rate / eta.py)"),
            desc_keys=jkeys(CLUSTER, base_id),
            desc_texts=desc_texts,
            kind_src=T("@CLUSTER@.jobs[] ") + _summarize_member_provenance(
                grp, lambda m: str(m["id"]), lambda m: f"kind={m.get('kind')!r}"),
            member_ids=mids if is_array else None,
            check_progress=bool(running_ms),
            member_desc_ok=member_desc_ok,
            age_s=_oldest(running_ms or grp, "elapsed" if running_ms else "wait"),
        )

    # 2. Local machines: live jobs (Slurm arrays grouped by base ID) & individual non-Slurm processes
    local = snap.get("local") or {}
    for host in (SERVER, WSLHOST, CONTROL):
        p = local.get(host) or {}
        if p.get("error") and not p.get("queue_only"):
            continue
        slurm_map = p.get("slurm") or {}
        host_arrays = (snap.get("arrays") or {}).get(host) or {}
        slurm_groups = {}
        slurm_order = []
        non_slurm_jobs = []
        for j in p.get("jobs") or []:
            if j.get("check") == "其他用户" or id(j) in unverified_job_ids:
                continue
            sid = j.get("slurm")
            lstate = j.get("state")
            if j.get("pid") is not None:
                st = "RUNNING" if sid else "PROCESS"
            elif lstate in ("排队", "等待", "PENDING"):
                st = "PENDING"
            elif lstate in ("运行", "RUNNING") and sid:
                st = "RUNNING"
            else:
                continue
            if sid:
                base_id = J.base_of(str(sid))
                if base_id not in slurm_groups:
                    slurm_groups[base_id] = []
                    slurm_order.append(base_id)
                slurm_groups[base_id].append((j, st))
            else:
                non_slurm_jobs.append((j, st))

        for base_id in slurm_order:
            grp_pairs = slurm_groups[base_id]
            grp = [j for j, _ in grp_pairs]
            mids = [str(j["slurm"]) for j in grp]
            is_array = len(grp) > 1 or any("_" in mid for mid in mids)
            name = str(grp[0].get("name") or base_id)
            agg_state = "RUNNING" if any(st == "RUNNING" for _, st in grp_pairs) else "PENDING"
            running_ms = [j for j, st in grp_pairs if st == "RUNNING"]
            kind_vals = [j.get("kind") for j in grp if j.get("kind") not in (None, "", "其他", "other")]
            kind_raw = kind_vals[0] if kind_vals else None
            core_ok = all((j.get("check") != "未绑核") and bool(j.get("cores") or j.get("ncores") or j.get("slurm")) for j in grp)
            mem_ok = all((j.get("rss") is not None) or (j.get("mem_req") is not None)
                         or bool((slurm_map.get(str(j["slurm"])) or {}).get("mem")) for j in grp)
            arr_info = host_arrays.get(base_id) if is_array else None
            if running_ms:
                prog_ok = any(
                    ((j.get("board_progress") or (None, None))[0] not in (None, "", "?"))
                    or bool((slurm_map.get(str(j["slurm"])) or {}).get("pfile") or j.get("pfile"))
                    for j in running_ms
                ) or bool(arr_info)
                eta_ok = any((j.get("board_progress") or (None, None))[1] is not None for j in running_ms) or (isinstance(arr_info, dict) and arr_info.get("eta") is not None)
            else:
                prog_ok = True
                eta_ok = True
            desc_texts = tuple(dict.fromkeys(x for j in grp for x in (j.get("registered"), j.get("command")) if x))
            member_desc_ok = False
            if is_array:
                member_desc_ok = all(
                    bool(_find_desc_match(tools, desc_rows, host, str(j.get("name") or name),
                                          jkeys(host, str(j["slurm"])), (j.get("registered"), j.get("command")))[0])
                    for j in grp
                )
            _inspect_row(
                plat=host, jid=base_id, name=name, state=agg_state, kind_raw=kind_raw,
                core_ok=core_ok,
                core_src=f"local.{host}.jobs[] " + _summarize_member_provenance(
                    grp, lambda j: str(j["slurm"]),
                    lambda j: f"cores={j.get('cores')!r},ncores={j.get('ncores')!r},check={j.get('check')!r}"),
                mem_ok=mem_ok,
                mem_src=f"local.{host}.jobs[] " + _summarize_member_provenance(
                    grp, lambda j: str(j["slurm"]),
                    lambda j: f"rss={j.get('rss')!r},mem_req={j.get('mem_req')!r}"),
                prog_ok=prog_ok,
                prog_src=(f"local.{host}.jobs[] " + _summarize_member_provenance(
                    grp, lambda j: str(j["slurm"]),
                    lambda j: f"bp0={(j.get('board_progress') or (None, None))[0]!r},pfile={(slurm_map.get(str(j['slurm'])) or {}).get('pfile') or j.get('pfile')!r}")
                    + f" ($HOME/{PROGRESS_DIR}/{base_id}.json)"),
                eta_ok=eta_ok,
                eta_src=(f"local.{host}.jobs[] " + _summarize_member_provenance(
                    grp, lambda j: str(j["slurm"]),
                    lambda j: f"bp1={(j.get('board_progress') or (None, None))[1]!r}")
                    + " (progress-file rate / eta.py)"),
                desc_keys=jkeys(host, base_id),
                desc_texts=desc_texts,
                kind_src=f"local.{host}.jobs[] " + _summarize_member_provenance(
                    grp, lambda j: str(j["slurm"]), lambda j: f"kind={j.get('kind')!r}"),
                member_ids=mids if is_array else None,
                check_progress=bool(running_ms),
                member_desc_ok=member_desc_ok,
                age_s=(_oldest(running_ms, "elapsed") if running_ms else
                       _oldest([slurm_map.get(str(j["slurm"])) or {} for j in grp], "wait")),
            )

        for j, st in non_slurm_jobs:
            name = str(j.get("name") or f"pid{j.get('pid')}")
            # non-Slurm live processes carry platform + pid:<pid> identity so distinct same-name processes never
            # collapse into one request, override, or description target.
            jid = f"{_PID_PREFIX}{j['pid']}" if j.get("pid") is not None else f"{J.PROC_PREFIX}{name}"
            bp = j.get("board_progress") or (None, None)
            pfile = j.get("pfile")
            core_ok = (j.get("check") != "未绑核") and bool(j.get("cores") or j.get("ncores"))
            mem_ok = (j.get("rss") is not None) or (j.get("mem_req") is not None)
            prog_ok = (bp[0] not in (None, "", "?")) or bool(pfile)
            eta_ok = bp[1] is not None
            keys = jkeys(host, jid) if jid.startswith(_PID_PREFIX) else ()
            prog_hint = f"$HOME/{PROGRESS_DIR}/{host}-{j.get('pid')}.json"
            _inspect_row(
                plat=host, jid=jid, name=name, state=st, kind_raw=j.get("kind"),
                core_ok=core_ok,
                core_src=f"local.{host}.jobs[].cores={j.get('cores')!r}, ncores={j.get('ncores')!r}, check={j.get('check')!r}",
                mem_ok=mem_ok,
                mem_src=f"local.{host}.jobs[].rss={j.get('rss')!r}, mem_req={j.get('mem_req')!r}",
                prog_ok=prog_ok,
                prog_src=f"local.{host}.jobs[].board_progress[0]={bp[0]!r}, pfile={pfile!r} ({prog_hint})",
                eta_ok=eta_ok,
                eta_src=f"local.{host}.jobs[].board_progress[1]={bp[1]!r} (progress-file rate / eta.py)",
                desc_keys=keys,
                desc_texts=(j.get("registered"), j.get("command")),
                kind_src=f"local.{host}.jobs[].kind={j.get('kind')!r}",
                age_s=j.get("elapsed"),
            )

    # 3. Unverified ('待核实') rows extracted via board_detail.collect_unverified_rows()
    for u in unverified_rows:
        plat = u["platform"]
        if plat not in checked:
            continue
        j = u.get("job") or {}
        if j.get("check") == "其他用户":
            continue
        jid = str(u["job_id"])
        name = str(u.get("name") or jid)
        check_col = u.get("check")
        note = u.get("note") or ""
        bp = j.get("board_progress") or (None, None)
        pfile = j.get("pfile")
        if plat == CLUSTER:
            core_ok = (str(j.get("cores") or "").isdecimal() and int(j["cores"]) > 0) or bool(j.get("cpu_ids"))
            mem_ok = (j.get("mem_used") is not None) or (j.get("mem_req") is not None)
            desc_texts = tuple(x for x in (j.get("script"), j.get("workdir")) if x)
            src_prefix = T("@CLUSTER@.jobs[]")
            core_src = f"{src_prefix}.cores={j.get('cores')!r}, cpu_ids={j.get('cpu_ids')!r}"
            mem_src = f"{src_prefix}.mem_used={j.get('mem_used')!r}, mem_req={j.get('mem_req')!r}"
        else:
            core_ok = (j.get("check") != "未绑核") and bool(j.get("cores") or j.get("ncores"))
            mem_ok = (j.get("rss") is not None) or (j.get("mem_req") is not None)
            desc_texts = tuple(x for x in (j.get("registered"), j.get("command")) if x)
            src_prefix = f"local.{plat}.jobs[]"
            core_src = f"{src_prefix}.cores={j.get('cores')!r}, ncores={j.get('ncores')!r}, check={check_col!r}"
            mem_src = f"{src_prefix}.rss={j.get('rss')!r}, mem_req={j.get('mem_req')!r}"
        prog_ok = (bp[0] not in (None, "", "?")) or bool(pfile)
        eta_ok = bp[1] is not None
        _inspect_row(
            plat=plat, jid=jid, name=name, state=u["state"], kind_raw=j.get("kind"),
            core_ok=core_ok, core_src=core_src,
            mem_ok=mem_ok, mem_src=mem_src,
            prog_ok=prog_ok,
            prog_src=f"{src_prefix}.board_progress[0]={bp[0]!r}, pfile={pfile!r}",
            eta_ok=eta_ok,
            eta_src=f"{src_prefix}.board_progress[1]={bp[1]!r}",
            desc_keys=jkeys(plat, jid),
            desc_texts=desc_texts,
            kind_src=f"{src_prefix}.kind={j.get('kind')!r}",
            check_progress=False,
            state_unverified=True,
            state_src=f"board_detail.collect_unverified_rows(): state={u['state']!r}, check={check_col!r} ({note})",
        )

    return {
        "ok": True,
        "exit_code": 0,
        "snapshot_et": snap.get("ts_et"),
        "snapshot_age_s": round(now_ts - (snap.get("epoch") or now_ts)),
        "checked_by_platform": checked,
        "count": len(incomplete),
        "incomplete": incomplete,
        "not_asked_count": len(not_asked),
        "not_asked": not_asked[:20],
    }


def _answer_template(platform: str, job_id: str, job_name: str) -> dict:
    return {
        "schema": _INFO_REQ_SCHEMA,
        "platform": platform,
        "job_id": job_id,
        "job_name": job_name,
        "task_id": "",
        "what": job_name,
        "why": "",
        "output_path": "",
        "job_type": "",
        "progress_file": "",
        "expected_cores": None,
        "expected_mem_gb": None,
        "owner": COORDINATOR,
        "purpose": "",
        "unavailable_reason": "",
    }


def _send_line(sender: str, recipient: str, text: str) -> dict:
    cmd = [DELIVER_COMMAND, "--from", sender, "--to", recipient, "--text", text]
    proc = _subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    return {
        "command": cmd,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def _request_info_impl(platform: str, job_id: str, *, paths=None, now=None, overrides_path=None,
                       info_dir=None, sender=None, deliver_fn=None, board_detail_path=None) -> dict:
    if platform not in J.PLATFORMS:
        return {"ok": False, "status": "REFUSED", "reason": f"platform must be one of {', '.join(J.PLATFORMS)}", "exit_code": 1}
    if not str(job_id).strip():
        return {"ok": False, "status": "REFUSED", "reason": "job_id is required", "exit_code": 1}

    now_ts = _time.time() if now is None else now
    listing = _list_incomplete_rows_impl(
        paths=paths, now=now_ts, overrides_path=overrides_path, info_dir=info_dir,
        board_detail_path=board_detail_path,
    )
    if not listing.get("ok"):
        return listing

    job_id_str = str(job_id)
    is_proc = job_id_str.startswith(J.PROC_PREFIX) or job_id_str.startswith(_PID_PREFIX) or job_id_str.startswith(_REG_PREFIX)
    base = job_id_str if is_proc else J.base_of(job_id_str)
    match = next(
        (r for r in listing["incomplete"]
         if r["platform"] == platform and (
             r["job_id"] == job_id_str or r["job_id"] == base or job_id_str in (r.get("member_ids") or [])
         )),
        None,
    )
    if match is None:
        return {
            "ok": True,
            "status": "NO_REQUEST_NEEDED",
            "platform": platform,
            "job_id": job_id_str,
            "reason": "row is either complete or not a live job/process of ours in the current snapshot",
            "exit_code": 0,
        }

    canon_id = match["job_id"]
    req_key = f"{platform}:{canon_id}"
    req_dir = _info_req_dir(info_dir)
    req_dir.mkdir(parents=True, exist_ok=True)
    status_path = _status_file_path(req_dir)
    ans_path = _answer_file_path(platform, canon_id, req_dir)
    lock_path = req_dir / ".STATUS.lock"
    sender_ep = sender or _os.environ.get("CLUSTERWARDEN_SENDER", T("@TMUX_SESSION@:@TRACKER@"))
    send_fn = deliver_fn or _send_line
    tpl = _answer_template(platform, canon_id, match["name"])

    with open(lock_path, "a", encoding="utf-8") as lfh:
        _fcntl.flock(lfh, _fcntl.LOCK_EX)
        try:
            doc = _load_status_doc(status_path)
            reqs = doc.setdefault("requests", {})
            existing = reqs.get(req_key)
            if isinstance(existing, dict) and existing.get("status") == "applied":
                decl_pf = bool((match.get("declared_sources") or {}).get("progress_file"))
                decl_covered = {"progress", "remaining_time"} if decl_pf else set()
                unaddressed = [f for f in match["missing_fields"] if f not in decl_covered]
                if not unaddressed:
                    return {
                        "ok": True,
                        "status": "SOURCE_DECLARED",
                        "platform": platform,
                        "job_id": canon_id,
                        "missing_fields": match["missing_fields"],
                        "declared_sources": match.get("declared_sources") or {},
                        "applied_at_et": existing.get("applied_at_et"),
                        "applied_answer_sha256": existing.get("applied_answer_sha256"),
                        "answer_path": existing.get("answer_path") or str(ans_path),
                        "reason": "declared source already applied from coordinator answer; awaiting collector measurement (not resending)",
                        "exit_code": 0,
                    }
            if isinstance(existing, dict) and existing.get("status") in ("open", "reasked", "overdue"):
                age_s = now_ts - float(existing.get("requested_at_epoch") or now_ts)
                if age_s < _REASK_AFTER_S:
                    return {
                        "ok": True,
                        "status": "ALREADY_OPEN",
                        "platform": platform,
                        "job_id": canon_id,
                        "requested_at_et": existing.get("requested_at_et"),
                        "age_s": round(age_s),
                        "overdue": bool(existing.get("overdue")),
                        "answer_path": existing.get("answer_path"),
                        "answer_template": tpl,
                        "exit_code": 0,
                    }
                if existing.get("reasked"):
                    existing["overdue"] = True
                    existing["status"] = "overdue"
                    _save_status_doc(status_path, doc)
                    return {
                        "ok": True,
                        "status": "OVERDUE",
                        "platform": platform,
                        "job_id": canon_id,
                        "requested_at_et": existing.get("requested_at_et"),
                        "reasked_at_et": existing.get("reasked_at_et"),
                        "age_s": round(age_s),
                        "overdue": True,
                        "answer_path": existing.get("answer_path"),
                        "reason": "already re-asked once after 60 min; flagged overdue, not resending",
                        "exit_code": 0,
                    }
                # First wake at or after 60 minutes without an answer: re-ask once, then flag overdue.
                msg = (
                    f"INFO_REQ RE-ASK {req_key} ({match['name']}) missing={','.join(match['missing_fields'])} "
                    f"(first asked {existing.get('requested_at_et')}) -> write declared-only JSON "
                    f"(schema {_INFO_REQ_SCHEMA}; keys: schema,platform,job_id,task_id,what,why,output_path,"
                    f"job_type,progress_file,expected_cores,expected_mem_gb,owner,purpose,unavailable_reason; "
                    f"no measured usage) at {ans_path}"
                )
                delivery = send_fn(sender_ep, T("@TMUX_SESSION@:@COORDINATOR@"), msg)
                if delivery.get("returncode") != 0:
                    return {
                        "ok": False,
                        "status": "DELIVER_FAILED",
                        "platform": platform,
                        "job_id": canon_id,
                        "delivery": delivery,
                        "exit_code": 1,
                    }
                existing["reasked"] = True
                existing["reasked_at_epoch"] = now_ts
                existing["reasked_at_et"] = _fmt_hhmm_et(now_ts)
                existing["overdue"] = True
                existing["overdue_at_et"] = _fmt_hhmm_et(now_ts)
                existing["status"] = "overdue"
                existing["missing_fields"] = match["missing_fields"]
                _save_status_doc(status_path, doc)
                return {
                    "ok": True,
                    "status": "REASKED_OVERDUE",
                    "platform": platform,
                    "job_id": canon_id,
                    "requested_at_et": existing.get("requested_at_et"),
                    "reasked_at_et": existing["reasked_at_et"],
                    "overdue": True,
                    "answer_path": str(ans_path),
                    "status_path": str(status_path),
                    "delivery": delivery,
                    "answer_template": tpl,
                    "exit_code": 0,
                }

            # New request
            when_et = _fmt_hhmm_et(now_ts)
            msg = (
                f"INFO_REQ {req_key} ({match['name']}) missing={','.join(match['missing_fields'])} -> "
                f"write declared-only JSON (schema {_INFO_REQ_SCHEMA}; keys: schema,platform,job_id,task_id,"
                f"what,why,output_path,job_type,progress_file,expected_cores,expected_mem_gb,owner,purpose,"
                f"unavailable_reason; no measured usage) at {ans_path}"
            )
            delivery = send_fn(sender_ep, T("@TMUX_SESSION@:@COORDINATOR@"), msg)
            if delivery.get("returncode") != 0:
                return {
                    "ok": False,
                    "status": "DELIVER_FAILED",
                    "platform": platform,
                    "job_id": canon_id,
                    "delivery": delivery,
                    "exit_code": 1,
                }
            reqs[req_key] = {
                "platform": platform,
                "job_id": canon_id,
                "name": match["name"],
                "missing_fields": match["missing_fields"],
                "answer_path": str(ans_path),
                "requested_at_epoch": now_ts,
                "requested_at_et": when_et,
                "reasked": False,
                "reasked_at_epoch": None,
                "reasked_at_et": None,
                "overdue": False,
                "status": "open",
            }
            _save_status_doc(status_path, doc)
            return {
                "ok": True,
                "status": "REQUESTED",
                "platform": platform,
                "job_id": canon_id,
                "name": match["name"],
                "missing_fields": match["missing_fields"],
                "requested_at_et": when_et,
                "answer_path": str(ans_path),
                "status_path": str(status_path),
                "delivery": delivery,
                "answer_template": tpl,
                "exit_code": 0,
            }
        finally:
            _fcntl.flock(lfh, _fcntl.LOCK_UN)


def _validate_answer_doc(doc: dict, platform: str, job_id: str) -> tuple[bool, str]:
    if not isinstance(doc, dict):
        return False, "answer file must contain a JSON object"
    if "schema" in doc and doc.get("schema") != _INFO_REQ_SCHEMA:
        return False, f"answer schema must be {_INFO_REQ_SCHEMA!r}"
    if "platform" in doc and doc.get("platform") != platform:
        return False, f"answer platform {doc.get('platform')!r} does not match {platform!r}"
    if "job_id" in doc and str(doc.get("job_id") or "") != str(job_id):
        return False, f"answer job_id {doc.get('job_id')!r} does not match {job_id!r}"
    forbidden = sorted(k for k in doc if k in _FORBIDDEN_MEASURED_KEYS and doc[k] is not None)
    if forbidden:
        return False, "the declared-only rule forbids measured-usage fields in answer file: " + ", ".join(forbidden)
    unknown = sorted(k for k in doc if k not in _ANSWER_ALLOWED_KEYS)
    if unknown:
        return False, "unknown field(s) outside answer template: " + ", ".join(unknown)
    for str_key, max_len in (
        ("job_name", 120), ("task_id", 80), ("what", 200), ("why", 300), ("output_path", 240),
        ("description_zh", 600), ("job_type", 30), ("owner", 40), ("purpose", 300),
    ):
        val = doc.get(str_key)
        if val is not None:
            if not isinstance(val, str):
                return False, f"{str_key} must be a string or null"
            if _re.search(r"[\t\r\n]", val):
                return False, f"{str_key} must not contain tabs or newlines"
            if len(val) > max_len:
                return False, f"{str_key} exceeds max length {max_len}"
    ur = doc.get("unavailable_reason")
    if ur is not None:
        if isinstance(ur, str):
            if _re.search(r"[\t\r\n]", ur):
                return False, "unavailable_reason must not contain tabs or newlines"
            if len(ur) > 300:
                return False, "unavailable_reason exceeds max length 300"
        elif isinstance(ur, dict):
            for rk, rv in ur.items():
                if not isinstance(rk, str) or not isinstance(rv, str):
                    return False, "unavailable_reason dict keys and values must be strings"
                if _re.search(r"[\t\r\n]", rk) or _re.search(r"[\t\r\n]", rv):
                    return False, "unavailable_reason dict entries must not contain tabs or newlines"
                if len(rk) > 40 or len(rv) > 300:
                    return False, f"unavailable_reason[{rk!r}] exceeds max length"
        else:
            return False, "unavailable_reason must be a string, object of field->reason strings, or null"
    pf = doc.get("progress_file")
    if pf not in (None, ""):
        if not isinstance(pf, str) or not _SAFE_ABS_PATH_RE.fullmatch(pf) or ".." in Path(pf).parts:
            return False, "progress_file must be a clean absolute path without '..'"
    ec = doc.get("expected_cores")
    if ec is not None:
        if type(ec) is not int or ec <= 0 or ec > 1024:
            return False, "expected_cores must be an integer in 1..1024"
    em = doc.get("expected_mem_gb")
    if em is not None:
        if type(em) not in (int, float) or not _math.isfinite(em) or em <= 0 or em > 4096:
            return False, "expected_mem_gb must be a finite number in (0, 4096]"
    return True, ""


def _apply_info_impl(platform: str, job_id: str, *, paths=None, now=None, overrides_path=None, info_dir=None) -> dict:
    if platform not in J.PLATFORMS:
        return {"ok": False, "status": "REFUSED", "reason": f"platform must be one of {', '.join(J.PLATFORMS)}", "exit_code": 1}
    job_id_str = str(job_id).strip()
    if not job_id_str:
        return {"ok": False, "status": "REFUSED", "reason": "job_id is required", "exit_code": 1}

    paths = paths or J.Paths()
    now_ts = _time.time() if now is None else now
    req_dir = _info_req_dir(info_dir)
    is_proc_id = job_id_str.startswith(J.PROC_PREFIX) or job_id_str.startswith(_PID_PREFIX)
    ans_path = _answer_file_path(platform, job_id_str, req_dir)
    if (ans_path.is_symlink() or not ans_path.is_file()) and not is_proc_id and "_" in job_id_str:
        base_id = J.base_of(job_id_str)
        base_ans = _answer_file_path(platform, base_id, req_dir)
        if not base_ans.is_symlink() and base_ans.is_file():
            job_id_str = base_id
            ans_path = base_ans
    if ans_path.is_symlink() or not ans_path.is_file():
        return {
            "ok": False,
            "status": "NO_ANSWER_FILE",
            "platform": platform,
            "job_id": job_id_str,
            "answer_path": str(ans_path),
            "reason": f"answer file does not exist: {ans_path}",
            "exit_code": 2,
        }
    try:
        raw_text = ans_path.read_text(encoding="utf-8")
        doc = _json.loads(raw_text)
    except (OSError, ValueError) as exc:
        return {"ok": False, "status": "INVALID_ANSWER", "reason": f"cannot parse answer JSON: {exc}", "exit_code": 1}

    valid, err = _validate_answer_doc(doc, platform, job_id_str)
    if not valid:
        return {"ok": False, "status": "INVALID_ANSWER", "reason": err, "answer_path": str(ans_path), "exit_code": 1}

    ans_sha = _hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    status_path = _status_file_path(req_dir)
    ov_path = _overrides_path(paths, overrides_path)
    st_pre = _load_status_doc(status_path)
    prev_entry = (st_pre.get("requests") or {}).get(f"{platform}:{job_id_str}")
    if (isinstance(prev_entry, dict) and prev_entry.get("status") == "applied"
            and prev_entry.get("applied_answer_sha256") == ans_sha
            and (platform, job_id_str) in _read_overrides_map(ov_path)):
        return {
            "ok": True,
            "status": "UNCHANGED",
            "platform": platform,
            "job_id": job_id_str,
            "answer_path": str(ans_path),
            "answer_sha256": ans_sha,
            "overrides_path": str(ov_path),
            "reason": "exact answer digest already applied",
            "exit_code": 0,
        }

    # 1. Write description through the existing write_description / write_row path (or instance-bound
    # ^job:<platform>:pid:<pid>$ via the exact same lock/filter/O_APPEND/audit path for non-Slurm processes).
    desc_result = None
    owner = (doc.get("owner") or COORDINATOR).strip() or COORDINATOR
    ph = J.placeholder_for(owner if owner in J.OWNER_OK else COORDINATOR)
    job_name = (doc.get("job_name") or "").strip() or (
        job_id_str[len(J.PROC_PREFIX):] if job_id_str.startswith(J.PROC_PREFIX) else job_id_str
    )
    has_slots = any((doc.get(k) or "").strip() for k in ("task_id", "what", "why", "output_path"))
    has_free = bool((doc.get("description_zh") or "").strip())
    is_pid_id = job_id_str.startswith(_PID_PREFIX)

    if has_slots:
        task_id = (doc.get("task_id") or "").strip() or ph
        what = (doc.get("what") or "").strip() or job_name
        why = (doc.get("why") or "").strip() or ph
        output_path = (doc.get("output_path") or "").strip() or ph
        ref_rel = None
        try:
            ref_rel = str(ans_path.resolve().relative_to(J.ROOT))
        except ValueError:
            ref_rel = None
        if is_pid_id:
            try:
                desc = J.build_description(
                    task_id, what, why, output_path, raw_text, job_name,
                    row_task_ids=[task_id] if task_id != ph else (),
                    placeholder=ph,
                )
                desc_result = J._result(lambda: _write_bound_description(
                    paths, platform, job_id_str, desc, TRACKER, policy="opencode", now_ts=now_ts,
                ))
                if not desc_result.get("ok") and desc_result.get("status") == "REFUSED":
                    coord_author = owner if owner in J.OWNER_OK else COORDINATOR
                    coord_desc = f"【{task_id}】{what}｜目的 {why}｜预期产出 {output_path}"[:600]
                    desc_result = J._result(lambda: _write_bound_description(
                        paths, platform, job_id_str, coord_desc, coord_author, policy="coordinator", now_ts=now_ts,
                    ))
            except J.Refuse as exc:
                desc_result = {"ok": False, "status": "REFUSED", "reason": str(exc), "exit_code": exc.code}
        else:
            desc_result = J.write_description(
                platform, job_id_str, task_id, what, why, output_path,
                reference=ref_rel, dry_run=False, paths=paths, now=now_ts, author=TRACKER,
            )
            reason_l = str(desc_result.get("reason") or "")
            mixed_state_no_write = (
                not desc_result.get("ok")
                and desc_result.get("status") == "NO_WRITE"
                and (
                    ("in the scheduler; a write needs" in reason_l and ("COMPLETING" in reason_l or "PENDING" in reason_l))
                    or ("is not running or pending in the snapshot" in reason_l and platform in (SERVER, WSLHOST, CONTROL))
                )
            )
            if not desc_result.get("ok") and (desc_result.get("status") == "REFUSED" or mixed_state_no_write):
                try:
                    base = J.base_of(job_id_str)
                    desc = J.build_description(
                        task_id, what, why, output_path, raw_text, job_name,
                        row_task_ids=[task_id] if task_id != ph else (),
                        placeholder=ph,
                    )
                    ans_source = [{
                        "kind": "INFO_REQ answer",
                        "ref": ref_rel or str(ans_path),
                        "owner": owner if owner in J.OWNER_OK else COORDINATOR,
                        "when": _fmt_stamp_et(now_ts),
                        "usable": raw_text,
                        "attached": True,
                        "submit": True,
                        "row_task_id": task_id if task_id != ph else None,
                    }]
                    if not mixed_state_no_write:
                        desc_result = J._result(lambda: J.write_row(
                            paths, platform, base, desc, TRACKER,
                            policy="opencode", sources=ans_source, now=now_ts, dry_run=False,
                        ))
                    if not desc_result.get("ok") and (desc_result.get("status") == "REFUSED" or "PENDING" in str(desc_result.get("reason") or "")):
                        coord_author = owner if owner in J.OWNER_OK else COORDINATOR
                        coord_desc = f"【{task_id}】{what}｜目的 {why}｜预期产出 {output_path}"[:600]
                        desc_result = J._result(lambda: J.write_row(
                            paths, platform, base, coord_desc, coord_author,
                            policy="coordinator", sources=ans_source, now=now_ts, dry_run=False,
                        ))
                    reason_now = str(desc_result.get("reason") or "")
                    if not desc_result.get("ok") and (
                        "COMPLETING" in reason_now
                        or ("is not running or pending in the snapshot" in reason_now and platform in (SERVER, WSLHOST, CONTROL))
                    ):
                        desc_result = J._result(lambda: _write_bound_description(
                            paths, platform, base, desc, TRACKER,
                            policy="opencode", now_ts=now_ts, require_active_job=True,
                        ))
                        if not desc_result.get("ok") and desc_result.get("status") == "REFUSED":
                            coord_author = owner if owner in J.OWNER_OK else COORDINATOR
                            coord_desc = f"【{task_id}】{what}｜目的 {why}｜预期产出 {output_path}"[:600]
                            desc_result = J._result(lambda: _write_bound_description(
                                paths, platform, base, coord_desc, coord_author,
                                policy="coordinator", now_ts=now_ts, require_active_job=True,
                            ))
                except J.Refuse as exc:
                    desc_result = {"ok": False, "status": "REFUSED", "reason": str(exc), "exit_code": exc.code}
    elif has_free:
        free_text = doc["description_zh"].strip()
        try:
            for rx, why_ban in J.EXTRA_BANS:
                if rx.search(free_text):
                    raise J.Refuse(f"description_zh contains a forbidden item ({why_ban}): {rx.search(free_text)[0]!r}")
            coord_author = owner if owner in J.OWNER_OK else COORDINATOR
            if is_pid_id:
                desc_result = J._result(lambda: _write_bound_description(
                    paths, platform, job_id_str, free_text, coord_author, policy="coordinator", now_ts=now_ts,
                ))
            else:
                base = J.base_of(job_id_str)
                desc_result = J._result(lambda: J.write_row(
                    paths, platform, base, free_text, coord_author,
                    policy="coordinator", now=now_ts, dry_run=False,
                ))
                reason_now = str(desc_result.get("reason") or "")
                if not desc_result.get("ok") and (
                    "COMPLETING" in reason_now
                    or ("is not running or pending in the snapshot" in reason_now and platform in (SERVER, WSLHOST, CONTROL))
                ):
                    desc_result = J._result(lambda: _write_bound_description(
                        paths, platform, base, free_text, coord_author,
                        policy="coordinator", now_ts=now_ts, require_active_job=True,
                    ))
        except J.Refuse as exc:
            desc_result = {"ok": False, "status": "REFUSED", "reason": str(exc), "exit_code": exc.code}

    # 2. Write declared non-measured overrides into JOB_OVERRIDES.tsv beside JOB_DESC_zh.tsv.
    raw_ur = doc.get("unavailable_reason")
    if isinstance(raw_ur, dict):
        ur_str = "；".join(f"{k.strip()}: {v.strip()}" for k, v in raw_ur.items() if str(v).strip())
    else:
        ur_str = (raw_ur or "").strip()
    ov_fields = {
        "job_type": (doc.get("job_type") or "").strip(),
        "progress_file": (doc.get("progress_file") or "").strip(),
        "expected_cores": "" if doc.get("expected_cores") is None else str(doc["expected_cores"]),
        "expected_mem_gb": "" if doc.get("expected_mem_gb") is None else str(doc["expected_mem_gb"]),
        "owner": (doc.get("owner") or "").strip(),
        "purpose": (doc.get("purpose") or "").strip(),
        "unavailable_reason": ur_str,
    }
    overrides_written = None
    if any(ov_fields.values()) or not ov_path.is_file():
        overrides_written = _write_override_row(ov_path, {
            "platform": platform,
            "job_id": job_id_str,
            **ov_fields,
            "updated_by": TRACKER,
            "updated_et": _fmt_stamp_et(now_ts),
        })

    # 3. Close any open request (and record applied answer digest for idempotency) in STATUS.json.
    lock_path = req_dir / ".STATUS.lock"
    req_closed = False
    if req_dir.is_dir():
        with open(lock_path, "a", encoding="utf-8") as lfh:
            _fcntl.flock(lfh, _fcntl.LOCK_EX)
            try:
                st_doc = _load_status_doc(status_path)
                req_key = f"{platform}:{job_id_str}"
                reqs_map = st_doc.setdefault("requests", {})
                entry = reqs_map.get(req_key)
                if not isinstance(entry, dict):
                    entry = {"platform": platform, "job_id": job_id_str, "answer_path": str(ans_path)}
                    reqs_map[req_key] = entry
                else:
                    req_closed = entry.get("status") in ("open", "reasked", "overdue")
                entry["status"] = "applied"
                entry["overdue"] = False
                entry["applied_at_epoch"] = now_ts
                entry["applied_at_et"] = _fmt_hhmm_et(now_ts)
                entry["applied_answer_sha256"] = ans_sha
                _save_status_doc(status_path, st_doc)
            finally:
                _fcntl.flock(lfh, _fcntl.LOCK_UN)

    return {
        "ok": True,
        "status": "APPLIED",
        "platform": platform,
        "job_id": job_id_str,
        "answer_path": str(ans_path),
        "answer_sha256": ans_sha,
        "overrides_path": str(ov_path),
        "overrides_written": overrides_written,
        "description_result": desc_result,
        "request_closed": req_closed,
        "exit_code": 0,
    }


def list_incomplete_rows() -> dict:
    """Inspect every live board row of ours across @CLUSTER@, @SERVER@, @WSLHOST@ and @CONTROL@ for missing fields:
    job_type (missing or '其他'), core_binding (unbound / missing cores), memory (missing measured and requested),
    progress (missing / '?'), remaining_time (missing ETA on running rows), or description (empty or placeholder
    '待 ... 补'). Returns platform, job_id, name, state, missing_fields, exact board sources for each field, and any
    open request state."""
    return _list_incomplete_rows_impl()


def request_info(platform: str, job_id: str) -> dict:
    """Send one line to @TMUX_SESSION@:@COORDINATOR@ requesting declared missing fields for a live incomplete board row
    (platform @CLUSTER@|@SERVER@|@WSLHOST@|@CONTROL@ and scheduler job_id or pid:<pid> for non-Slurm processes), naming the answer
    JSON path under @INFO_REQ_DIR@/ and its declared-only template (never measured usage).
    Enforces at most one open request per row; re-asks once after 60 minutes without an answer and flags the request
    overdue in STATUS.json."""
    return _request_info_impl(platform, job_id)


def apply_info(platform: str, job_id: str) -> dict:
    """Read and validate @INFO_REQ_DIR@/<platform>_<job_id>.json against schema @SCHEMA_PREFIX@-board-info-answer/1
    (rejecting any measured-usage field), skip unchanged already-applied answer digests, write description
    fields through the existing write_description/write_row path (using ^job:<platform>:pid:<pid>$ for non-Slurm
    instances so legacy name patterns stay subordinate), write declared metadata (job_type, progress_file,
    expected_cores, expected_mem_gb, owner, purpose, unavailable_reason) into JOB_OVERRIDES.tsv beside JOB_DESC_zh.tsv,
    and close the open request in STATUS.json."""
    return _apply_info_impl(platform, job_id)


register(list_incomplete_rows)
register(request_info)


def close_ended_requests(dry_run: bool = False) -> dict:
    """Set every open info request whose job or process has ended to status closed in STATUS.json (nothing is deleted and
    nothing is sent). A request stays open when its platform was not fully read or its job is still there; still_open
    gives the reasons and counts. dry_run=true only counts."""
    return _close_ended_requests_impl(dry_run=dry_run)


def _page_lookups(paths=None):
    """Description and declared-unavailable lookups for the page check, from the live tables."""
    paths = paths or J.Paths()
    tools = J.deployed_tools(paths)
    rows = J.parse_rows(tools, J.read_tsv(paths).decode("utf-8"))
    jkeys = J._board_funcs(tools, rows)[0]
    overrides = _read_overrides_map(_overrides_path(paths))
    return (lambda plat, base, name: _find_desc_match(tools, rows, plat, name, jkeys(plat, base))[0],
            lambda plat, base: _unavail_covers((overrides.get((plat, base)) or {}).get("unavailable_reason") or "", "progress"))


def check_final_page(send: bool = True) -> dict:
    """Check the final web page exactly as it is uploaded, after every cut to the size limit: descriptions lost although
    the table has them (description_lost) or absent in the table (description_missing), jobs running over 30 min without
    progress, running and waiting tasks per platform against the queue in the board snapshot, page size, page age and
    time of the last successful upload. With send=true new problems go to @COORDINATOR@ in one line; the same problem is
    sent again only after 6 hours. problem_count 0 means the page is in order."""
    describe, unavailable = _page_lookups()
    result = _page.check(describe, unavailable=unavailable)
    if send:
        result["message"] = _page.notify(
            result, J.ROOT / T("@PAGECHECK_DIR@/STATUS.json"),
            lambda line: _send_line(_os.environ.get("CLUSTERWARDEN_SENDER", T("@TMUX_SESSION@:@TRACKER@")), T("@TMUX_SESSION@:@COORDINATOR@"), line))
    return result


register(close_ended_requests)
register(check_final_page)
register(apply_info)

if __name__ == "__main__":
    mcp.run(transport="stdio")
