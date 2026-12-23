"""Check the final web page, that is the payload the uploader builds from BOARD.web.md after every cut.

The page can lose text that every source table still has, so this module reads the end product, not the sources. The
payload is rebuilt in a separate process with the uploader's own sealed code. Read-only; no ssh, no Slurm, no web
request."""
import json
import os
import re
import subprocess
import time
import tomllib
from datetime import datetime
from pathlib import Path

import snapshot as S

import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))       # core/: settings and the board modules
import settings  # noqa: E402
from settings import CLUSTER, CLUSTER_TITLE  # noqa: E402

CORE = Path(__file__).resolve().parents[1]
UPLOADER = Path(settings.DEPLOY_DIR)
MAX_UPLOAD_AGE = 600        # seconds; an upload runs every 120 s
MAX_PAGE_AGE = 600          # seconds; the collector writes the page every minute
GRACE = 1800                # seconds a job may run or wait before a missing progress or description is reported
SIZE_WARN = 63000           # bytes; the collector trims to 60000, the uploader refuses above 65536
PLACEHOLDER = re.compile(r"待\s+[A-Za-z0-9_]+\s+补")
STATES = ("运行", "暂停", "排队", "等待", "待核实")
_BUILD = (
    "import sys,json; sys.path.insert(0, sys.argv[1]); import filter_board as F\n"
    "try:\n"
    " hosts = F.read_ssh_hosts(sys.argv[3])[0]\n"
    " p, d, src, _ = F.build_payload(sys.argv[2], hosts)\n"
    " print(json.dumps({'digest': d, 'source_utc': src, 'bytes': len(p), 'page': json.loads(p)}))\n"
    "except F.BoardError as e:\n"
    " print(json.dumps({'error': str(e)}))\n")


def epoch(utc):
    return datetime.fromisoformat(str(utc).replace("Z", "+00:00")).timestamp()


def build_page(uploader=UPLOADER, board_path=None):
    """The page as the uploader builds it, or {'error': reason} when the uploader would refuse it."""
    conf = tomllib.loads((Path(uploader) / "live.toml").read_text(encoding="utf-8"))
    run = subprocess.run(["/usr/bin/python3", "-B", "-c", _BUILD, str(CORE), str(board_path or conf["board_path"]),
                          conf["ssh_hosts_file"]], capture_output=True, text=True, timeout=60)
    if run.returncode != 0:
        return {"error": "page build failed: " + (run.stderr.strip().splitlines() or ["no message"])[-1][:200]}
    return json.loads(run.stdout)


def snapshot_near(when, hist_dir=None):
    """Newest history snapshot not later than `when` (the page is written just after its snapshot)."""
    path = sorted(Path(hist_dir or S.HIST).glob("*.jsonl"))[-1]
    with open(path, "rb") as fh:
        fh.seek(max(0, os.path.getsize(path) - S.TAIL_BYTES))
        lines = fh.read().split(b"\n")
    for raw in reversed(lines):
        if raw.startswith(b"{"):
            try:
                snap = json.loads(raw)
            except ValueError:
                continue
            if float(snap.get("epoch") or 0) <= when + 5:
                return snap
    raise S.SnapshotError("no snapshot for the time of the page")


def tasks_in(job_id):
    """1200_[0-3,7%2] -> 5; 1200_4 or 1200 -> 1."""
    m = re.search(r"_\[([0-9,\-]+)", str(job_id))
    if not m:
        return 1
    n = 0
    for part in m[1].split(","):
        a, _, b = part.partition("-")
        if a.isdigit():
            n += int(b) - int(a) + 1 if b.isdigit() else 1
    return n


def queue_of(snap, plat):
    """{scheduler id: record} of our jobs in the queue of one platform (any state)."""
    if plat == CLUSTER:
        u = snap.get(CLUSTER) or {}
        out = {str(j["id"]): j for j in (u.get("pending") or []) if isinstance(j, dict) and j.get("id")}
        out.update({str(j["id"]): j for j in (u.get("jobs") or []) if j.get("id")})
        return out
    return {str(k): v for k, v in (((snap.get("local") or {}).get(plat) or {}).get("slurm") or {}).items()}


def queue_counts(snap, plat):
    c = {"running": 0, "waiting": 0}
    for jid, j in queue_of(snap, plat).items():
        run = str(j.get("state") or "").upper() in ("RUNNING", "COMPLETING")
        c["running" if run else "waiting"] += tasks_in(jid)
    return c


def row_counts(row):
    """Tasks per state of one page row; an array in several states carries them in 编号 as （运行 20）."""
    c = {}
    for st, n in re.findall(r"（(运行|暂停|排队|等待|待核实) (\d+)）", str(row.get("编号") or "")):
        c[st] = c.get(st, 0) + int(n)
    if len(c) < 2:
        labels = {"个在跑": "运行", "个在排队": "排队", "个在等待": "等待", "个已暂停": "暂停", "个待核实": "待核实"}
        p = {}
        for n, lab in re.findall(r"(\d+)\s*(个在跑|个在排队|个在等待|个已暂停|个待核实)", str(row.get("进度") or "")):
            p[labels[lab]] = p.get(labels[lab], 0) + int(n)
        c = p if len(p) > 1 else {row.get("状态"): int(row.get("元素数") or 1)}
    return c


def platform_of(cell):
    return CLUSTER if str(cell or "").startswith(CLUSTER_TITLE) else str(cell or "")


def check(describe, snap=None, page=None, unavailable=None, now=None, uploader=UPLOADER):
    """describe(platform, base id, name) -> text in the description table or None.
    unavailable(platform, base id) -> True when a missing progress is already declared as not obtainable."""
    now = time.time() if now is None else now
    page = build_page(uploader) if page is None else page
    problems = []

    def add(kind, text, rows=()):
        rows = list(rows)
        problems.append({"kind": kind, "text": text, "count": len(rows) or 1, "rows": rows[:12]})

    state_file = Path(uploader) / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    upload_age = round(now - state_file.stat().st_mtime)
    if (Path(uploader) / "HOLD").exists():
        add("upload_hold", "HOLD flag present: uploads are stopped until access protection is proved again")
    if upload_age > MAX_UPLOAD_AGE:
        add("upload_old", "last successful upload is %d min old" % (upload_age // 60))
    out = {"ok": True, "exit_code": 0, "upload_age_s": upload_age, "problems": problems}
    if page.get("error"):
        add("page_refused", "the uploader refuses the page: " + page["error"])
        return out
    observed = epoch(page["source_utc"])
    out.update(page_time_et=datetime.fromtimestamp(observed, S_ET).strftime("%m-%d %H:%M:%S ET"),
               page_bytes=page["bytes"], is_uploaded_page=page["digest"] == state.get("digest"))
    if now - observed > MAX_PAGE_AGE:
        add("page_old", "the page was written %d min ago: the collector does not run" % ((now - observed) // 60))
    if page["bytes"] > SIZE_WARN:
        add("page_size", "%d bytes, the uploader refuses above 65536" % page["bytes"])

    if snap is None:
        snap = snapshot_near(observed)
    bad = {}
    for plat, _, text in S.coverage_detail(snap, float(snap["epoch"])):
        bad.setdefault(plat, []).append(text)
    out["platforms_not_compared"] = bad
    rows = []
    for sec in page["page"]["sections"]:
        if sec["title"] == "作业清单":
            rows = [dict(zip(sec["columns"], r)) for r in sec["rows"]]
    names = {(p, S.base_of(j)): str(rec.get("name") or "") for p in S.PLATFORMS for j, rec in queue_of(snap, p).items()}

    counts = {}
    for plat in S.PLATFORMS:
        real, shown = queue_counts(snap, plat), {"running": 0, "waiting": 0}
        for r in rows:
            if platform_of(r["平台"]) == plat and r["状态"] in STATES and r["核对"] in ("排队系统", "调度器"):
                for st, n in row_counts(r).items():
                    if st != "待核实":
                        shown["running" if st == "运行" else "waiting"] += n
        counts[plat] = {"queue": real, "page": shown}
        if real != shown and plat not in bad and None not in bad:
            add("row_count", "%s: queue has %d running and %d waiting tasks, the page shows %d and %d" % (
                plat, real["running"], real["waiting"], shown["running"], shown["waiting"]))
    out["counts"] = counts

    lost, missing, placeholder, progress, merged = [], [], [], [], 0
    for r in rows:
        m = re.search(r"(\d+)", str(r["编号"] or ""))
        if r["状态"] not in ("运行", "排队", "等待", "暂停") or not m:
            continue
        if re.fullmatch(r"其余 \d+ (项|个包)", str(r["名称"])):
            merged += 1
            continue
        plat, base = platform_of(r["平台"]), m[1]
        ident = "%s:%s %s" % (plat, base, r["名称"])
        old = isinstance(r["已运行秒"], (int, float)) and r["已运行秒"] >= GRACE
        text = r["中文说明"]
        if not text:
            source = describe(plat, base, names.get((plat, base)) or r["名称"])
            if source:
                lost.append(ident)
            elif old:
                missing.append(ident)
        elif PLACEHOLDER.search(text):
            placeholder.append(ident)
        if r["状态"] == "运行" and old and not re.search(r"\d+\s*/\s*\d+|\d\s*%", str(r["进度"] or "")):
            if not (unavailable and unavailable(plat, base)):
                progress.append(ident)
    if lost:
        add("description_lost", "%d job rows lost the description that the table has" % len(lost), lost)
    if missing:
        add("description_missing", "%d job rows older than 30 min have no description in the table" % len(missing), missing)
    if progress:
        add("progress_missing", "%d jobs running over 30 min show no progress" % len(progress), progress)
    out.update(job_rows=len(rows), merged_rows=merged, placeholder_descriptions=placeholder[:12],
               problem_count=len(problems))
    return out


S_ET = __import__("zoneinfo").ZoneInfo("America/New_York")
RESEND = 6 * 3600           # seconds before a problem that stays is sent again


def notify(result, state_path, send, now=None):
    """One line to the coordinator agent for problems that are new or grew into new rows, repeated only after 6 hours."""
    now = time.time() if now is None else now
    state_path = Path(state_path)
    try:
        sent = json.loads(state_path.read_text(encoding="utf-8"))["sent"]
    except (OSError, ValueError, KeyError):
        sent = {}
    current, fresh = {}, []
    for p in result["problems"]:
        old = sent.get(p["kind"])
        new_rows = set(p["rows"]) - set((old or {}).get("rows") or [])
        if old is None or new_rows or now - old["at"] >= RESEND:
            fresh.append(p)
            current[p["kind"]] = {"at": now, "rows": p["rows"]}
        else:
            current[p["kind"]] = old
    delivery = None
    if fresh:
        line = "BOARD PAGE CHECK %s: " % result.get("page_time_et", "") + "; ".join(
            p["text"] + (" (" + ", ".join(x.split(" ")[0] for x in p["rows"][:6]) + ")" if p["rows"] else "") for p in fresh)
        delivery = send(line)
        if delivery.get("returncode") != 0:
            return {"status": "DELIVER_FAILED", "delivery": delivery}
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"checked_at": now, "sent": current}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, state_path)
    return {"status": "SENT" if fresh else "NOTHING_NEW", "sent_kinds": [p["kind"] for p in fresh]}
