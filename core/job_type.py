"""Type of a job on the board: 仿真 = formal runs; 测试 = smokes, short tests, static tests, preflights, speed and move
tests; 脚本 = the rest. The submission record decides: its field `run_type` (formal | test | script) when it is there,
else the rule below for older records."""
import json
import re
from pathlib import Path

from settings import FORMAL_STAGES, SUBMIT_PREFIX, SUBMIT_RECORDS, TEST_STAGES

RECORDS = Path(SUBMIT_RECORDS)
RUN_TYPE_ZH = {"formal": "仿真", "test": "测试", "script": "脚本"}
TEST_STAGE = re.compile(TEST_STAGES)
# Stages that build something formal runs use, although their package was submitted in mode "smoke".
FORMAL_PART = re.compile(FORMAL_STAGES)
TEST_TEXT = re.compile(r"测试|检查|核对|诊断|试跑|冒烟")
TEST_NAME = re.compile(r"pytest|smoke|preflight|(^|[^a-z])tests?([^a-z]|$)", re.I)
_cache = {}


def record_of(name, records=RECORDS):
    """The submission record named in a job name '<prefix>_<8 hex>_<stage>_<family>'; {} when there is none."""
    m = re.match(SUBMIT_PREFIX + r"_([0-9a-f]{8})_", str(name or ""))
    if not m:
        return {}
    path = Path(records) / f"sub-{m[1]}.json"
    try:
        stamp = path.stat().st_mtime_ns
        if _cache.get(path, (None,))[0] != stamp:
            _cache[path] = (stamp, json.loads(path.read_text(encoding="utf-8")))
        return _cache[path][1]
    except (OSError, ValueError):
        return {}


def stage_of(name, record):
    rest = str(name)[len(SUBMIT_PREFIX + "_") + 9:]
    stages = [s for s in (record.get("expected_stages") or record.get("argv_by_stage") or ()) if rest.startswith(str(s))]
    return max(stages, key=len) if stages else rest.split("_")[0]


def job_type(name, kind, record=None):
    """仿真 / 测试 / 脚本; other kinds (服务, 其他用户, None) pass through unchanged."""
    if kind not in ("仿真", "脚本"):
        return kind
    rec = record_of(name) if record is None else record
    if not rec:
        return "测试" if TEST_NAME.search(str(name or "")) else kind
    if rec.get("run_type") in RUN_TYPE_ZH:
        return RUN_TYPE_ZH[rec["run_type"]]
    stage = stage_of(name, rec)
    if TEST_STAGE.search(stage):
        return "测试"
    if rec.get("mode") == "formal":
        return "仿真"
    return "仿真" if FORMAL_PART.search(stage) and not TEST_TEXT.search(str(rec.get("desc_zh") or "")) else "测试"


def held_ids(rows, held="暂停"):
    """(platform, base job id) of the rows we hold, and of every row that waits for one of them, at any distance.
    Rewrites state and reason of the waiting ones in place; column numbers are those of 作业清单."""
    base = lambda r: (str(r[2] or "").split()[0], (re.search(r"\d+", str(r[15] or "")) or [""])[0])
    ids = {base(r) for r in rows if r[11] == held}
    changed = True
    while changed:
        changed = False
        for r in rows:
            if r[11] != "等待":
                continue
            hit = next((j for j in re.findall(r"作业 (\d+)", str(r[19] or "")) if (base(r)[0], j) in ids), None)
            if hit:
                r[11], r[19] = held, f"前置作业 {hit} 被我们主动暂停"
                ids.add(base(r))
                changed = True
    return ids
