"""Explicit public projection of one completed board snapshot.

Only the collection process accesses tmux. The credentialed uploader reads and
checks this projection using the single pinned source path.
"""
import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

from settings import (CLUSTER, CLUSTER_TITLE, CONTROL, ISSUES_DB, ISSUES_TABLE, SERVER, SERVER_GPU, SUBMIT_PREFIX, T, TRACK_FEED,
                      WSLHOST)

try:  # status notes ("状态说明"); a missing module leaves the job list as before
    import job_status_note as jsn
except Exception:  # pragma: no cover
    jsn = None

ET = ZoneInfo("America/New_York")
UNKNOWN = "未取得"
MARKER = "\n--- BOARDWEB-PROJECTION-2 ---\n"
WINDOW_FIELDS = ("window", "tool_model", "context_raw", "state", "current_task", "old_task",
                 "idle_seconds", "host", "task_source", "old_since", "attention",
                 "idle_reason", "state_source", "work_kind")
STATES = {"WORKING", "IDLE", "UNKNOWN", "EXITED", "SERVICE"}
UNVERIFIED_STATE = "待核实"
LOCAL_PROCESS_STATE = "本地进程"
_SLURM_ACTIVE_STATE_ZH = {
    "RUNNING": "运行",
    "COMPLETING": "运行",
    "PENDING": "排队",
    "CONFIGURING": "排队",
    "SUSPENDED": "暂停",
}
_SCHEDULER_ENDED_STATES = frozenset({
    "COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY",
    "PREEMPTED", "NODE_FAIL", "BOOT_FAIL", "DEADLINE", "ENDED",
})
_UNVERIFIED_CHECKS = frozenset({"队列不可用", "仅登记", "待核实"})


def _slurm_row_state(rec):
    """Map an active Slurm queue record to (display_zh, note_state); (None, None) if not active."""
    if not isinstance(rec, dict):
        return None, None
    st = str(rec.get("state") or "").upper()
    if st in ("RUNNING", "COMPLETING"):
        return "运行", "RUNNING"
    if st == "PENDING" and str(rec.get("reason") or "").startswith("JobHeld"):
        return "暂停", "PENDING"  # held by us, not waiting for resources
    if st == "PENDING":
        return ("等待" if str(rec.get("reason") or "").startswith("Dependency") else "排队"), "PENDING"
    if st == "CONFIGURING":
        return "排队", "PENDING"
    if st == "SUSPENDED":
        return "暂停", "RUNNING"
    return None, None


def _is_unverifiable_check(check):
    return check in _UNVERIFIED_CHECKS or str(check or "").startswith("待核实")


def _unverified_note(check):
    if check == "仅登记":
        return "状态待核实：只有核登记，未见对应进程，待核实"
    if check == "登记残留":
        return "状态待核实：核登记未见对应进程或作业，待核实"
    if check == "队列不可用":
        return "状态待核实：队列不可用，未能核实状态"
    return "状态待核实：未在当前队列或进程扫描中核实"


def stable_unverified_id(platform, j):
    """Deterministic registration/job key for an unverifiable row (stable across snapshots, safe for request_info)."""
    if isinstance(j, dict):
        if j.get("id") not in (None, ""):
            return str(j["id"])
        if j.get("slurm") not in (None, ""):
            return str(j["slurm"])
        if j.get("registered_array") not in (None, ""):
            return str(j["registered_array"])
        if j.get("pid") is not None:
            return f"pid:{j['pid']}"
        basis = str(j.get("registered") or j.get("name") or j.get("command") or "").strip()
        raw_name = str(j.get("name") or "row").strip()
    else:
        basis = ""
        raw_name = "row"
    digest = hashlib.sha256(f"{platform}\x00{basis}".encode("utf-8")).hexdigest()[:10]
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw_name).strip("_")[:24] or "row"
    return f"reg:{slug}-{digest}"


def _classify_cluster_job(j):
    """Single-source cluster job classifier shared by resource_sections() and collect_unverified_rows()."""
    raw_state = str(j.get("state") or "").upper()
    if raw_state in _SCHEDULER_ENDED_STATES:
        return "skip_ended", None, None, None
    disp_state, nstate = _slurm_row_state(j)
    if disp_state is None:
        return "unverified", UNVERIFIED_STATE, None, UNVERIFIED_STATE
    return "active", disp_state, nstate, "调度器"


def _classify_local_job(j, slurm_queue, finished_ids):
    """Single-source local job classifier shared by resource_sections() and collect_unverified_rows().

    Returns (action, disp_state, nstate, check_col, sid, sq) where action is one of:
    'slurm', 'local_process', 'unverified', 'skip_ended'.
    """
    sid = str(j["slurm"]) if j.get("slurm") not in (None, "") else None
    sq = slurm_queue.get(sid) if (sid and isinstance(slurm_queue.get(sid), dict)) else None
    sq_disp, sq_nstate = _slurm_row_state(sq) if sq else (None, None)
    if sq_disp is not None:
        # A job listed as active in the platform's Slurm queue is always shown with its Slurm state ("运行" for
        # RUNNING/COMPLETING), whatever the local PID match says.
        raw_check = j.get("check")
        check_col = "排队系统" if (not raw_check or raw_check == "登记残留" or _is_unverifiable_check(raw_check)) else raw_check
        return "slurm", sq_disp, sq_nstate, check_col, sid, sq
    raw_state = str(j.get("state") or "")
    raw_upper = raw_state.upper()
    if (raw_upper in _SCHEDULER_ENDED_STATES
            or (sid is not None and sid in finished_ids and j.get("pid") is None)
            or (raw_state == "已结束" and j.get("check") == "登记残留")):
        # Confirmed ended jobs appear in the recent-ended sections only.
        return "skip_ended", None, None, None, sid, None
    if sid is not None:
        # Slurm job absent from the current queue snapshot and not confirmed ended is never removed; keep it with
        # state "待核实" and surface it to list_incomplete_rows().
        check_col = j.get("check") if _is_unverifiable_check(j.get("check")) else UNVERIFIED_STATE
        return "unverified", UNVERIFIED_STATE, None, check_col, sid, None
    if j.get("pid") is not None:
        if raw_state == UNVERIFIED_STATE or _is_unverifiable_check(j.get("check")):
            check_col = j.get("check") or UNVERIFIED_STATE
            return "unverified", UNVERIFIED_STATE, None, check_col, None, None
        # A verified non-Slurm local PID process gets explicit local-process state ("本地进程") and is never counted under
        # Slurm "运行".
        disp_state = LOCAL_PROCESS_STATE if raw_state in ("", "运行", "RUNNING") else raw_state
        return "local_process", disp_state, "PROCESS", j.get("check"), None, None
    # Row without a Slurm queue match or PID cannot be verified; keep as "待核实".
    check_col = j.get("check") or UNVERIFIED_STATE
    return "unverified", UNVERIFIED_STATE, None, check_col, None, None


def collect_unverified_rows(s):
    """Single-source extractor of every snapshot row the renderer marks '待核实' (shared with MCP list_incomplete_rows)."""
    if not isinstance(s, dict):
        return []
    out = []
    for j in (s.get(CLUSTER) or {}).get("jobs") or []:
        if not isinstance(j, dict):
            continue
        action, disp_state, _, check_col = _classify_cluster_job(j)
        if action == "unverified":
            jid = stable_unverified_id(CLUSTER, j)
            out.append({
                "platform": CLUSTER,
                "job_id": jid,
                "name": str(j.get("name") or jid),
                "state": disp_state,
                "check": check_col,
                "note": _unverified_note(check_col),
                "needs_verify": True,
                "missing_fields": ["state"],
                "job": j,
            })
    for host, p in local_map(s).items():
        slurm_queue = p.get("slurm") or {}
        finished_ids = {
            str(f.get("id")) for f in (p.get("finished") or [])
            if isinstance(f, dict) and f.get("id") and f.get("state") in _SCHEDULER_ENDED_STATES
        }
        for j in p.get("jobs") or []:
            if not isinstance(j, dict):
                continue
            action, disp_state, _, check_col, _, _ = _classify_local_job(j, slurm_queue, finished_ids)
            if action == "unverified":
                jid = stable_unverified_id(host, j)
                out.append({
                    "platform": host,
                    "job_id": jid,
                    "name": str(j.get("name") or jid),
                    "state": disp_state,
                    "check": check_col,
                    "note": _unverified_note(check_col),
                    "needs_verify": True,
                    "missing_fields": ["state"],
                    "job": j,
                })
    return out


def incomplete_rows_input(sections):
    """Return flagged job-list rows whose state could not be established (待核实) for list_incomplete_rows()."""
    out = []
    for sec in sections or ():
        if sec.get("title") != "作业清单":
            continue
        for r in sec.get("rows") or ():
            if len(r) > 15 and r[11] == UNVERIFIED_STATE:
                out.append({
                    "name": r[0],
                    "platform": r[2],
                    "state": r[11],
                    "check": r[12],
                    "job_id": r[15],
                    "needs_verify": True,
                    "missing_fields": ["state"],
                })
    return out

# The control machine "/" is the WSL ext4.vhdx that lives on the control machine C:; its free space overlaps the
# control machine C:, so the web page hides it (the terminal board keeps it).
WEB_HIDDEN_DISKS = {(CONTROL, "/")}

SECTION_SPECS = {
    T('@CLUSTER_TITLE@ GPU 汇总'): (
        '资源', ['资源池', '空闲整卡', '整卡总数', '已核实空闲卡显存 GB', '已核实整卡显存 GB', '显存已核实卡数'],
        '五个 GPU 分区按节点去重，排除 MIG 实例。显存为已核实型号的标称 GB；空闲显存只计入可调度的未分配整卡。',
    ),
    T('@CLUSTER_TITLE@ GPU 分区'): (
        '资源', ['分区', '空闲整卡', '整卡总数', '已核实空闲卡显存 GB', '已核实整卡显存 GB', '显存已核实卡数'],
        '每个 GPU 分区单独计数，排除 MIG 实例。显存为已核实型号的标称 GB；空闲显存只计入可调度的未分配整卡。',
    ),
    T('@CLUSTER_TITLE@ 排队前景'): (
        '资源', ['分区', '排队作业', '排在前面', '近 1 小时同类启动', '等待 P90 分钟', '可立即启动', '样本足够'],
        '参考作业：CPU 分区 1 核 4 GB；GPU 分区 1 卡（显存 ≥ 23 GB）4 核 16 GB。排在前面 = 优先级不低于我们新作业起始分的排队作业。等待取近 1 小时同类作业从可排队到启动的 90% 分位。',
    ),
    T('@CLUSTER_TITLE@ 近期失败'): (
        '作业', ['作业', '名称', '状态', '已运行', '个数', '状态说明', '中文说明'],
        T('近 24 小时内结束的作业：失败（超时、内存不足等）、主动取消和成功完成。同一数组作业里名称和状态相同的任务合成一行，已运行取最长，个数为任务数。@SERVER@、@WSLHOST@ 上结束的作业接在 @CLUSTER_TITLE@ 行之后，作业号带机器名前缀（如 @SERVER@:1234）；结束状态未能核实的记为 ENDED：本地机器无记账，成败未核实。'),
    ),
    T('@CLUSTER_TITLE@ 调度状态'): (
        '资源', ['运行作业', '排队作业', '最久排队分钟', 'short 占用', '公平份额', '组份额值', '新作业起始分'],
        'short QOS 每人 1 个、最长 4 小时。排队满约 30 分钟转本地机器。',
    ),
    '每周订阅': (
        '用量', ['账户', '已用 %', '重置时间 · ET', '速度 · %/小时', '样本时间 · ET'],
        '空值表示本次未取得读数。',
    ),
    '用量曲线': (
        '用量', ['账户', '起点 · 秒', '采样 · 秒', '重置 · 秒', '实测 %', '预测 %', '误差带', '速度 · %/小时', '预计耗尽 · 秒', '预测方法'],
        '每周曲线的点在起点后的每个整点，5 小时曲线每 10 分钟一点；预测点从下一个格点起，最后一点在重置时刻。预测上下限 = 当前用量 ±（预测增量 × 误差带）。',
    ),
    '平台容量': (
        '资源', ['平台 / 分区', '空闲核', '总核', '空闲内存 GB', '总内存 GB', '覆盖情况'],
        T('@CLUSTER_TITLE@ 分区可能共享节点，各行单独读取。'),
    ),
    '本地磁盘': (
        '资源', ['机器', '磁盘', '已用 GB', '可用 GB', '余量'],
        '',
    ),
    '本地 GPU': (
        '资源', ['机器', '设备', '可用显存 GB', '总显存 GB', '状态'],
        '',
    ),
    T('@CLUSTER_TITLE@ GPU'): (
        '资源', ['分区 / 汇总', '显存门槛 GB', '空闲卡', '总卡数'],
        '每行统计达到相应显存门槛的卡。同一张卡可以满足多个门槛；gpu-combined 为汇总行。',
    ),
    '共享存储': (
        '资源', ['机器', '路径', '已用 GB', '可用 GB'],
        '',
    ),
    T('@CLUSTER_TITLE@ 调度器'): (
        '作业', ['作业 / 数组元素', '名称', '分区', '调度状态', '已运行', '时限', '请求核', '等待原因'],
        '每行对应一个调度器记录。运行时长除以时限只代表时限消耗。',
    ),
    '本地核登记': (
        '作业', ['机器', '核范围', '登记项目', '登记人', '登记时间 · ET', '登记状态'],
        '登记只能说明资源曾分配；任务是否仍在运行需要进程或作业证据。',
    ),
    '作业清单': (
        '作业', ['名称', '类型', '平台', '核数', '核号或节点', '内存 GB', '内存来源', '已运行秒', '时限秒', '进度', '预计剩余秒', '状态', '核对', '中文说明', '登记', '编号', '命令', '元素数', '在忙核数', '等待原因', '跟踪'],
        T('排队行的已运行秒是已经排队或等待的时长；状态“排队”是在等资源，“等待”是在等前置作业结束，等待原因写明等的是什么。同名、同分区、同状态的 @CLUSTER_TITLE@ 数组元素合并为一行：进度为各元素时隙之和，剩余取最慢的一个。本地作业的在忙核数是绑定核里此刻正在忙的核数（1 秒采样）。@CLUSTER_TITLE@ 来自调度器；本地来自每台机器的进程扫描，登记只用来补任务名并核对。进度取自已有运行记录和检查点。少于三个采样点时，预计剩余时间带 ~。'),
    ),
    '问题登记': (
        '作业', ['编号', '状态', '影响', '发现日期', '问题'],
        '第一行是合计，其余是影响报告数字或会中断运行、仍未解决的问题，先到期的在前。',
    ),
    '窗口任务登记': (
        '作业', ['窗口', '登记标题', '登记状态', '登记人', '登记时间 · ET'],
        '每个窗口保留时间最新的一项登记。已退出或重建窗口的旧登记仅作为历史。',
    ),
}


def et(epoch):
    return dt.datetime.fromtimestamp(epoch, ET).strftime("%m-%d %H:%M:%S") if epoch else UNKNOWN

def _slurm_seconds(text):
    """Seconds of a Slurm elapsed string ([D-]HH:MM:SS or MM:SS); -1 when unreadable."""
    try:
        days, _, clock = str(text).rpartition("-")
        parts = [int(x) for x in clock.split(":")]
        while len(parts) < 3:
            parts.insert(0, 0)
        return int(days or 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]
    except (ValueError, TypeError):
        return -1


def _ranges(nums):
    out, start, prev = [], None, None
    for n in sorted(set(nums)):
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(str(start) if start == prev else "%d-%d" % (start, prev))
            start = prev = n
    if start is not None:
        out.append(str(start) if start == prev else "%d-%d" % (start, prev))
    return ",".join(out)


def _record_end_ts(rec):
    """Actual finish epoch of an ended job record (float), or -1.0 when absent/unreadable."""
    if not isinstance(rec, dict):
        return -1.0
    val = rec.get("ended_at")
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    end_s = rec.get("end")
    if isinstance(end_s, str) and end_s:
        try:
            d = dt.datetime.fromisoformat(end_s.replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=ET)
            return d.timestamp()
        except ValueError:
            pass
    return -1.0


def _id_sort_num(base):
    return int(base) if isinstance(base, str) and base.isdigit() else -1


def _is_cluster_failure_state(state):
    return bool(state) and state not in ("COMPLETED", "CANCELLED", "ENDED")


def _ended_state_tier(state):
    if _is_cluster_failure_state(state):
        return 0
    if state == "CANCELLED":
        return 1
    if state == "ENDED":
        return 2
    return 3


def _unverified_ended_note(count, reason=None):
    why = str(reason or "").strip() or "本地机器无记账，成败未核实"
    return f"完成 --，失败 --（未核实 {int(count)}：{why}）"


def _local_ended_24h_summary(host_data):
    """Explicit 24h ended summary from collector's local finished ledger, using -- + reason for unverified exits."""
    if not isinstance(host_data, dict) or (host_data.get("error") and not host_data.get("queue_only")):
        return "近 24h 结束 --（主机采集失败）"
    fin = [r for r in (host_data.get("finished") or []) if isinstance(r, dict) and r.get("id")]
    total = len(fin)
    unv = completed = cancelled = failed = 0
    reasons = []
    for rec in fin:
        st = str(rec.get("state") or "").upper()
        if st == "ENDED" or rec.get("verified") is False:
            unv += 1
            if rec.get("note"):
                reasons.append(str(rec["note"]).strip())
        elif st == "COMPLETED":
            completed += 1
        elif st.startswith("CANCELLED"):
            cancelled += 1
        else:
            failed += 1
    if unv > 0:
        reason = "；".join(dict.fromkeys(r for r in reasons if r)) or "本地机器无记账，成败未核实"
        if completed == 0 and failed == 0 and cancelled == 0:
            return f"近 24h 结束 {total}（完成 --，失败 --，未核实 {unv}：{reason}）"
        parts = [
            f"完成 --（已核实 {completed}）" if completed else "完成 --",
            f"失败 --（已核实 {failed}）" if failed else "失败 --",
        ]
        if cancelled:
            parts.append(f"取消 {cancelled}")
        parts.append(f"未核实 {unv}：{reason}")
        return f"近 24h 结束 {total}（{'，'.join(parts)}）"
    parts = [f"完成 {completed}", f"失败 {failed}"]
    if cancelled:
        parts.append(f"取消 {cancelled}")
    return f"近 24h 结束 {total}（{'，'.join(parts)}）"


def group_ended(ended, members=None):
    """One row per (array job, name, state): array tasks that ended the same way share a row.
    The id lists the task indices, the elapsed is the longest, the last column counts the tasks.
    Groups are ordered by state tier (failures first) and newest maximum finish timestamp first.
    members, when given, receives one list of (host, job id, record) per row (for the status notes)."""
    groups = {}
    for f in ended:
        jid = str(f.get("id") or "")
        base, sep, task = jid.partition("_")
        key = (base if sep else jid, f.get("name"), f.get("state"))
        groups.setdefault(key, []).append((task if sep else None, f.get("elapsed"), jid, f))
    ordered = sorted(
        groups.items(),
        key=lambda item: (
            _ended_state_tier(item[0][2]),
            -max((_record_end_ts(r) for _, _, _, r in item[1]), default=-1.0),
            -_id_sort_num(item[0][0]),
        ),
    )
    rows = []
    for (base, name, state), group in ordered:
        tasks = [t for t, _, _, _ in group if t is not None]
        if len(group) == 1:
            ident = base + ("_" + tasks[0] if tasks else "")
        else:
            nums = [int(t) for t in tasks if t.isdigit()]
            other = [t for t in tasks if not t.isdigit()]
            ident = base + "_[" + ",".join(x for x in [_ranges(nums), *other] if x) + "]"
        longest = max((e for _, e, _, _ in group), key=_slurm_seconds)
        rows.append([ident, name, state, longest, len(group)])
        if members is not None:
            members.append([(CLUSTER, j, r) for _, _, j, r in group])
    return rows


# Marker on measured values taken from a shortened process scan.
PARTIAL_MARK = "（进程扫描不完整）"


def local_map(s):
    """The local host map normalised for every walk of the renderer: a missing local key, local=None or a non-dict local
    yield {}; hosts set to None are dropped, so no walk can raise on them. Errored hosts stay in the map (they render
    their error state); ended rows suppress them separately in local_ended_rows."""
    local = s.get("local") if isinstance(s, dict) else None
    if not isinstance(local, dict):
        return {}
    return {host: p for host, p in local.items() if isinstance(p, dict)}

def local_ended_rows(local, members=None):
    """Rows for jobs that ended on the local machines, appended after the cluster rows.

    Each local job id is prefixed with its machine (server:1234) so the cluster ids stay untouched. Rows are keyed by
    (machine, instance, job id) and never merge across instances; the array tasks of one job with the same name and
    state collapse into one row, as group_ended does for the cluster. Within each host, non-COMPLETED rows come first
    and groups are ordered newest-first by maximum finish timestamp. A job whose exit state could not be verified
    shows ENDED - the section note says why (本地机器无记账，成败未核实). Missing keys, None and hosts with an error simply add no
    rows. members, when given, receives one list of (host, job id, record) per row (for the status notes)."""
    local = local if isinstance(local, dict) else {}
    host_order = (SERVER, WSLHOST, CONTROL)
    host_rank = {h: i for i, h in enumerate(host_order)}
    groups = {}
    for host in host_order:
        group = local.get(host)
        # A missing key, a host set to None and a host marked with an error all add no rows: an errored host must
        # never keep showing a stale finished list from an earlier cycle. A host whose process read failed but whose
        # queue was read (queue_only) has a fresh finished list from that queue and keeps it.
        if not isinstance(group, dict) or (group.get("error") and not group.get("queue_only")):
            continue
        for rec in group.get("finished") or []:
            if not isinstance(rec, dict) or not rec.get("id"):
                continue
            jid = str(rec["id"])
            base, sep, task = jid.partition("_")
            key = (host, str(rec.get("instance") or "0"), base if sep else jid,
                   rec.get("name"), rec.get("state"))
            groups.setdefault(key, []).append((task if sep else None, rec.get("elapsed"), jid, rec))
    ordered = sorted(
        groups.items(),
        key=lambda item: (
            host_rank.get(item[0][0], len(host_order)),
            0 if item[0][4] != "COMPLETED" else 1,
            -max((_record_end_ts(r) for _, _, _, r in item[1]), default=-1.0),
            -_id_sort_num(item[0][2]),
        ),
    )
    rows, metas, mems = [], [], []
    for (host, inst, base, name, state), group in ordered:
        tasks = [t for t, _, _, _ in group if t is not None]
        if len(group) == 1:
            ident = f"{host}:{base}" + ("_" + tasks[0] if tasks else "")
        else:
            nums = [int(t) for t in tasks if t.isdigit()]
            other = [t for t in tasks if not t.isdigit()]
            ident = f"{host}:{base}_[{','.join(x for x in [_ranges(nums), *other] if x)}]"
        longest = max((e for _, e, _, _ in group), key=_slurm_seconds)
        rows.append([ident, name, state, longest, len(group)])
        metas.append((host, inst))
        mems.append([(host, j, r) for _, _, j, r in group])
    if members is not None:
        members.extend(mems)
    # Two Slurm instances of one machine sharing a job id would show the same ident: show both with their machine and
    # instance instead of merging them.
    owners = {}
    for ident, meta in zip((row[0] for row in rows), metas):
        owners.setdefault(ident, set()).add(meta)
    for row, meta in zip(rows, metas):
        if len(owners[row[0]]) > 1:
            row[0] = f"{meta[0]}:{meta[1]}:" + row[0].split(":", 1)[1]
    return rows


def gb(value):
    return round(value / 1e9, 1)

def registered_at(text, when):
    for fmt in ("%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            value=dt.datetime.strptime(text,fmt).replace(tzinfo=ET)
            if "%Y" not in fmt:
                value=value.replace(year=when.year)
                if value>when+dt.timedelta(days=1):value=value.replace(year=value.year-1)
            return value.timestamp()
        except (ValueError, TypeError):
            continue
    return None

def track_problem_zh(text):
    """One check.py PROBLEM line in Chinese; unknown forms keep the original wording."""
    t = re.sub(r"^(?:PROBLEM-NEW|SEEN-PROBLEM|PROBLEM)\s+", "", text)
    m = re.fullmatch(r"(\S+) may not finish: elapsed (\d+) min \+ (\d+) min left > 80% of limit (\d+) min", t)
    if m:
        return f"{m[1]} 可能在时限内跑不完：已跑 {m[2]} 分钟，按当前速度还要约 {m[3]} 分钟，超过时限 {m[4]} 分钟的 80%"
    m = re.fullmatch(r"progress not updated for (\d+) min \((.*)\)", t)
    if m:
        return f"进度文件 {m[1]} 分钟没更新（{m[2]}）"
    m = re.fullmatch(r"progress state failed \((.*)\)", t)
    if m:
        return f"进度文件写的状态是失败（{m[1]}）"
    m = re.fullmatch(r"(\S+) ended (\S+) exit (\S+)", t)
    if m:
        return f"{m[1]} 已结束：状态 {m[2]}，退出码 {m[3]}"
    m = re.fullmatch(r"feed (\S+) stale: (\d+) min old.*", t)
    if m:
        return f"采集数据 {m[1]} 已经 {m[2]} 分钟没更新（采集作业 {TRACK_FEED} 可能停了）"
    if t == "no log section in feed for this job":
        return "采集数据里没有这个作业的日志"
    return "（检查脚本原文）" + t


def track_text(s, host, jid, now):
    """The newest tracking check of one job as Chinese lines; None when no tracking window covers it."""
    if not jid:
        return None
    jid = str(jid)
    entry = None
    for k, v in (s.get("tracking") or {}).items():
        machine, _, key = k.partition("|")
        if machine == host and (jid == key or jid.startswith(key + "_")) and (entry is None or v["at"] > entry["at"]):
            entry = v
    if entry is None:
        return None
    at = dt.datetime.fromtimestamp(entry["at"], ET)
    other = re.compile(r"\b" + re.escape(jid.split("_")[0]) + r"_(\d+)\b")
    mine = [l for l in entry["lines"] if all(m[0] == jid for m in other.finditer(l))]
    problems = [track_problem_zh(l) for l in [*entry["common"], *mine] if "PROBLEM" in l]
    age = int((now - entry["at"]) // 60)
    lines = [f"{entry['window']} 在 {at:%H:%M} 查过" + (f"（之后 {age} 分钟没有再查）" if age > 25 else "")
             + (f"，发现 {len(problems)} 个问题" if problems else "，未发现问题")]
    lines += ["问题：" + p for p in problems]
    for l in mine:
        m = re.match(r"log (\S+) mtime (\d{2}):(\d{2}):(\d{2})Z, last line: ?(.*)", l)
        if m:
            utc = at.astimezone(dt.timezone.utc)
            w = utc.replace(hour=int(m[2]), minute=int(m[3]), second=int(m[4]))
            if w > utc + dt.timedelta(minutes=5):
                w -= dt.timedelta(days=1)
            ago = int((utc - w).total_seconds() // 60)
            when = f"{ago // 60} 小时 {ago % 60} 分钟前" if ago >= 60 else f"{ago} 分钟前"
            lines.append(f"日志 {m[1]} 最后一行（{w.astimezone(ET):%H:%M} 写入，查时已是 {when}）：" + (m[5] or "（空）"))
            continue
        m = re.match(r"\S*?([^/\s]+\.json): (\w+) (\d+)/(\S+) (\S+?)(?:, about (\d+) min left at the current rate)?, updated (\d+) min ago", l)
        if m:
            state = {"running": "运行中", "finished": "已完成", "failed": "失败"}.get(m[2], m[2])
            unit = {"slot": "时隙", "episode": "集", "update": "次更新", "evaluation": "次评估"}.get(m[5], m[5])
            lines.append(f"进度文件 {m[1]}：{state}，{m[3]}/{m[4]} {unit}" + (f"，按当前速度约还要 {m[6]} 分钟" if m[6] else "")
                         + f"，查时 {m[7]} 分钟前更新")
    return "\n".join(lines)[:900]


def _queue_progress(pf, el, host, sid, arrays):
    """Compute (progress_text, eta) from a progress file or array record; None if unavailable."""
    if pf:
        unit = {"slot": "时隙", "update": "次更新", "episode": "集", "evaluation": "次评估", "round": "轮", "seed": "个种子", "cell": "格"}.get(pf["unit"], pf["unit"] or "步")
        if pf.get("total") is None:
            return (f"已完成 {pf['done']} {unit}（总数还没定）", None)
        phase = pf.get("phase")
        label = "；".join(x for x in ((f"第 {phase[0]}/{phase[1]} 阶段" if phase else ""), pf.get("stage") or "") if x)
        text = f"{pf['done']}/{pf['total']} {unit}" + (f"（{label}）" if label else "")
        if pf.get("age") is not None and pf["age"] > 1800:
            text += f"（进度文件 {pf['age'] // 60} 分钟没更新）"
        # A phased run: this phase's remaining time from its own pace; each later phase is
        # estimated at the mean duration of the phases so far (this one projected to its end).
        later = 0
        if phase or pf.get("stage_elapsed") is not None:
            el = pf.get("stage_elapsed")
            if phase and phase[0] < phase[1] and pf["done"] and isinstance(el, (int, float)):
                full = el * pf["total"] / pf["done"]
                prior = pf.get("prior")
                mean = ((prior if isinstance(prior, (int, float)) and phase[0] > 1 else 0) + full) / (phase[0] if isinstance(prior, (int, float)) else 1)
                later = (phase[1] - phase[0]) * mean
        eta = "~" + str(int(el * (pf["total"] - pf["done"]) / pf["done"] + later)) if pf["done"] and isinstance(el, (int, float)) else None
        return (text, eta)
    base = str(sid or "").split("_")[0]
    a = (arrays.get(host) or {}).get(base) if "_" in str(sid or "") else None
    if a:
        text = f"{a['done']}/{a['total']} 个子任务已结束（{a['running']} 个在跑，{a['pending']} 个在排队）" + ("，在跑的已超过已结束子任务的平均耗时，估不出剩余" if a.get("over") else "")
        return (text, a.get("eta"))
    return None


def extra_progress(s, secs):
    """Progress for jobs the run-record reader cannot see.

    1. A standard progress file ($HOME/<progress_dir>/<SLURM_JOB_ID>.json: done, total, unit,
       stage, updated_at) gives "done/total unit"; remaining = elapsed x (total-done)/done.
    2. Otherwise a Slurm array gives "done/total 个子任务" from the board's own record of the
       array's tasks, remaining from the mean duration of ended tasks."""
    arrays = s.get("arrays") or {}
    groups = [(CLUSTER, s.get(CLUSTER) or {}), *local_map(s).items()]
    for host, group in groups:
        queue = group.get("slurm") or {}
        for j in group.get("jobs") or []:
            # A local row without a process is still shown when it is a Slurm job (a shell-only job, or one
            # whose program the process reader does not list): its progress file is read from the queue.
            if host != CLUSTER and j.get("pid") is None and not j.get("slurm"):
                continue
            if host == CLUSTER and j.get("state") != "RUNNING":
                continue
            if j.get("board_progress") not in (None, ("?", None), ["?", None]):
                continue
            sid = j.get("id") if host == CLUSTER else j.get("slurm")
            sq = queue.get(sid) or {} if host != CLUSTER and sid else {}
            pf = j.get("pfile") if host == CLUSTER else sq.get("pfile")
            el = secs(j.get("elapsed")) if host == CLUSTER else (j.get("elapsed") if j.get("elapsed") is not None else sq.get("elapsed"))
            prog = _queue_progress(pf, el, host, sid, arrays)
            if prog is not None:
                j["board_progress"] = prog


def other_use_rows(s):
    """What others use, one row per user and machine, and for the cluster our group and the whole cluster. These rows are never cut when the page has to shrink."""
    def row(name, host, cores, mem, text):
        return [name, "其他用户", host, cores, None, gb(mem) if mem is not None else None, "实测", None, None, None, None,
                LOCAL_PROCESS_STATE, "其他用户", text, None, None, None, 1, None, None, None]
    out = []
    for host, p in local_map(s).items():
        cards = {}
        for card in p.get("gpu") or []:
            for user in card.get("others") or []:
                cards.setdefault(user, []).append(str(card["id"]))
        use = p.get("other_use")
        if use is None:
            out.append(row("—", host, None, None, "这一分钟没有取得其他用户的占用"))
            continue
        for user, cores, mem, n, top in sorted(use, key=lambda u: -u[1])[:4]:
            gpu = cards.pop(user, None)
            out.append(row(user, host, cores, mem, f"{n} 个进程，最忙的是 {top}" + (f"，在用 GPU {'、'.join(gpu)}" if gpu else "")))
        for user, gpu in cards.items():
            out.append(row(user, host, 0, None, f"在用 GPU {'、'.join(gpu)}"))
        if len(use) > 4:
            rest = sorted(use, key=lambda u: -u[1])[4:]
            out.append(row(f"另外 {len(rest)} 人", host, round(sum(u[1] for u in rest), 1), sum(u[2] for u in rest), None))
        if not use and not cards:
            out.append(row("无", host, 0, None, "没有其他用户在跑程序"))
    usage = s[CLUSTER].get("usage")
    if usage:
        users = usage.get("group")
        if users is None:
            out.append(row("我们课题组", CLUSTER_TITLE, None, None, "这一分钟没有取得"))
        else:
            top = sorted(users.items(), key=lambda u: -u[1][0])
            out.append(row("我们课题组", CLUSTER_TITLE, sum(u[0] for u in users.values()), sum(u[1] for u in users.values()),
                           "、".join(f"{name.split('_')[0]} {u[0]} 核" for name, u in top[:5]) or "没有作业在跑"))
        c = usage.get("cluster")
        out.append(row("整个集群", CLUSTER_TITLE, c[0], c[2], f"共 {c[1]} 核，已用 {round(100 * c[0] / max(1, c[1]))}%；共 {gb(c[3])} GB 内存") if c
                   else row("整个集群", CLUSTER_TITLE, None, None, "这一分钟没有取得"))
    return out


def fold_held(rows, holds):
    """One short row per package that we hold (the page keeps them folded), with what it waits for."""
    held, rest = {}, []
    for r in rows:
        if r[11] != "暂停":
            rest.append(r)
            continue
        m = re.match(SUBMIT_PREFIX + r"_[0-9a-f]{8}", str(r[0]))
        held.setdefault((_row_platform_key(r[2]), m[0] if m else r[0]), []).append(r)
    for (plat, pack), group in held.items():
        ids = list(dict.fromkeys(re.findall(r"\d{3,}", " ".join(re.sub(r"_(\[[^\]]*\]|\d+)", "", str(r[15] or "")) for r in group))))
        why = holds.get(pack) or next((holds["%s:%s" % (plat, i)] for i in ids if "%s:%s" % (plat, i) in holds), None)
        waits = [r[7] for r in group if isinstance(r[7], (int, float))]
        main = next((g for g in group if "preflight" not in str(g[0]) and "series" not in str(g[0])), group[0])
        r = [None] * len(main)
        r[0], r[1], r[2], r[3] = main[0], main[1], CLUSTER_TITLE if plat == CLUSTER else plat, main[3]
        r[7], r[11], r[12] = max(waits, default=None), "暂停", main[12]
        r[13] = (main[13] or "")[:50] or None
        r[15], r[17], r[19] = "、".join(ids)[:60], sum(x[17] or 1 for x in group), "在等：" + why if why else "没有写明在等什么"
        rest.append(r)
    return rest


def issue_rows(db=ISSUES_DB, table=ISSUES_TABLE, keep=12):
    """Counts and the unsolved entries that touch numbers or can stop a run, next due first, from the optional issue
    register: a SQLite table with the columns id, state, affects, found_et, next_check and title_zh, only read. Empty
    when no register is configured or it cannot be read."""
    if not db:
        return []
    affects = dict(numbers="影响报告数字", crash="会中断运行")
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
        try:
            n = dict(con.execute("SELECT state, count(*) FROM %s GROUP BY state" % table))
            rows = con.execute("SELECT id, affects, substr(found_et,1,10), title_zh, coalesce(next_check,'') FROM " + table +
                               " WHERE state IN ('open','symptom_only') AND affects IN ('numbers','crash') "
                               "ORDER BY coalesce(next_check,'')='', next_check, id").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []
    if not n:
        return []
    live = n.get("open", 0) + n.get("symptom_only", 0)
    head = f"未解决 {live}，其中 {len(rows)} 个影响数字或会中断运行；已修待核实 {n.get('fixed_unverified', 0)}"
    return [["合计", None, None, None, head]] + [
        [i, f"期限 {due[5:16]}" if due else "未定期限", affects[a], d, t[:90]] for i, a, d, t, due in rows[:keep]]


def resource_sections(s, note_box=None):
    sections = []
    def table(title, rows):
        group, columns, note = SECTION_SPECS[title]
        sections.append(dict(group=group, title=title, columns=columns, rows=list(rows), note=note))

    usage=[]
    for account in ("Claude","Codex"):
        data=s.get(account.lower()+"_usage") or {}
        weekly=data if account=="Claude" else data.get("periods",{}).get("10080",{})
        trend=s.get("usage_trends",{}).get(account,{})
        reset=trend.get("reset") if account=="Claude" else weekly.get("reset")
        sampled=data.get("sampled_at") or data.get("captured")
        usage.append([account,weekly.get("percent"),et(reset) if reset else None,trend.get("rate"),et(sampled) if sampled else None])
    google=s.get("google_usage") or {}
    for account in sorted(google):
        g=google[account]; c=s.get("usage_charts",{}).get(account) or {}
        usage.append([account,g.get("percent"),et(g["reset"]) if g.get("reset") else None,c.get("rate"),et(g["sampled_at"]) if g.get("sampled_at") else None])
    table("每周订阅", usage)
    curves=[]
    for account in ("Claude","Codex",*sorted(google)):
        c=s.get("usage_charts",{}).get(account)
        if c:
            curves.append([account,c["start"],c["now"],c["reset"],c["actual"],c["fc"],c.get("band"),c["rate"],c["eta"],c["method"]])
    if curves:
        table("用量曲线", curves)
    platforms=[]
    for name,p in s[CLUSTER].get("parts", {}).items():
        if name=="gpu-combined":continue
        cpu=p.get("cpu"); mem=p.get("memory_mib")
        platforms.append([T("@CLUSTER_TITLE@ ")+name,cpu[1] if cpu else None,cpu[3] if cpu else None,gb(mem[1]*2**20) if mem else None,gb(sum(mem)*2**20) if mem else None,
                          f"{p['memory_missing']} 个节点未报告内存" if p.get("memory_missing") else "采集失败" if p.get("error") else "—"])
    if s[CLUSTER].get("error") or s[CLUSTER].get("queue_error"):
        platforms.append([T("@CLUSTER_TITLE@ 队列或平台采集"), None, None, None, None, "未取得完整数据"])
    disks=[];gpus=[]
    for host,p in local_map(s).items():
        mem=p.get("memory");cores=p.get("cpu");busy=p.get("busy")
        ended_24h = _local_ended_24h_summary(p)
        if p.get("error") and not p.get("queue_only"):
            cov = f"主机采集失败；{ended_24h}"
        else:
            base_cov = (
                # Partial or failed reads of this machine; absent when every read was complete.
                "".join(note + "；" for note in p.get("board_notes_zh") or []) +
                # What a new job can still get from the machine's own Slurm (cores handed out may sit idle).
                ("这一分钟没采到（多为机器过载超时），显示的是 %d 分钟前的数据；" % max(1, round(p["stale_age"] / 60)) if p.get("stale_age") else "") +
                ("可提交 %d 核（排队系统已分出 %d / %d 核）" % (p["slurm_cpu"]["idle"], p["slurm_cpu"]["alloc"], p["slurm_cpu"]["total"])
                 if isinstance(p.get("slurm_cpu"), dict) else "—")
            )
            cov = f"{base_cov}；{ended_24h}" if base_cov and base_cov != "—" else ended_24h
        platforms.append([host,cores-len(busy) if busy is not None and cores is not None else None,cores,gb(mem[1]) if mem else None,gb(p["memory_total"]) if p.get("memory_total") else None,cov])
        for mount, disk in (p.get("disks") or {}).items():
            if (host, mount) in WEB_HIDDEN_DISKS:
                continue
            if disk is None:
                disks.append([host, mount, None, None, "未取得"])
            else:
                used, free = disk
                status = "低于 50 GB" if free < 50e9 else "正常"
                sync = (p.get("md_sync") or {}).get(mount)
                if sync:
                    status += "；阵列同步中 %.1f%%" % sync[0]
                    if sync[1] is not None:
                        status += "，约 %d 时 %d 分后完成" % divmod(int(sync[1]), 60)
                disks.append([host, mount, gb(used), gb(free), status])
        for card in p.get("gpu", []):
            device = str(card["id"])
            if card.get("model"):
                device += " · " + card["model"]
            free = card.get("free", card["total"] - card["used"])
            # The local-model server on this card: asleep (model unloaded after 15 idle minutes,
            # reloaded on the next request) or loaded; and the card's utilisation.
            sleep = card.get("sleeping")
            util = card.get("util")
            state = "模型休眠中" if sleep is True else "模型已加载" if sleep is False else ""
            lane = card.get("lane")
            if lane is not None:
                # Name the window whose model runs here (its WINDOWS.tsv host says GPU-N).
                owners = [w for w, meta in (s.get("window_registry") or {}).items()
                          if re.match(T(r"\s*%s\s+(?:@SERVER_GPU@|GPU)[\s-]*%s\b") % (host, lane), str(meta.get("host")), re.I)]
                state = (owners[0] + " 的" if owners else "") + f"模型（{SERVER_GPU}-{lane}）" + (state[2:] if state else "")
            if isinstance(util, int):
                state += ("，" if state else "") + f"使用率 {util}%"
            if card.get("others"):
                # The server courtesy rule: the window on this card gets no new task while a free one exists.
                state += ("，" if state else "") + "其他用户 " + "、".join(card["others"]) + " 在用"
            gpus.append([host, device, gb(free), gb(card["total"]), state or None])
    table("平台容量", platforms)
    table("本地磁盘", disks)
    table("本地 GPU", gpus)
    cluster_gpus=[]
    for partition,part in s[CLUSTER].get("parts", {}).items():
        for threshold,counts in (part.get("gpu") or {}).items():
            if threshold.startswith("vram") and threshold[4:].isdigit():
                cluster_gpus.append([partition,int(threshold[4:]),counts.get("idle"),counts.get("total")])
    table(T("@CLUSTER_TITLE@ GPU"), cluster_gpus)
    summary = s[CLUSTER].get("gpu_summary", [None] * 5)
    table(T("@CLUSTER_TITLE@ GPU 汇总"), [["五分区整卡汇总（不含 MIG 实例）", *summary]])
    table(T("@CLUSTER_TITLE@ GPU 分区"), [[name, *part["gpu_vram"]] for name, part in s[CLUSTER].get("parts", {}).items()
                             if isinstance(part.get("gpu_vram"), list) and len(part["gpu_vram"]) == 5])
    work=s[CLUSTER].get("work")
    sched=s[CLUSTER].get("sched") or {}
    yes=lambda v: None if v is None else ("是" if v else "否")
    table(T("@CLUSTER_TITLE@ 排队前景"), [[r["part"],r["queued"],r["ahead"],r["n"],r["p90"],yes(r["now"]),yes(r["reliable"])] for r in sched.get("rows",[])])
    fail_members = []
    cluster_rows = group_ended(s[CLUSTER].get("failures",[])+s[CLUSTER].get("cancelled",[])+s[CLUSTER].get("finished",[]), fail_members)
    fail_rows = cluster_rows + local_ended_rows(s.get("local"), fail_members)
    table(T("@CLUSTER_TITLE@ 近期失败"), fail_rows)
    fail_section = sections[-1]
    table(T("@CLUSTER_TITLE@ 调度状态"), [[sched.get("running"),sched.get("pending"),sched.get("oldest_min"),sched.get("short_used"),sched.get("fairshare"),sched.get("level"),sched.get("score")]] if sched else [])
    table("共享存储", [[CLUSTER_TITLE,"/work",gb(work[0]),gb(work[1])]] if work else [])
    jobs=s[CLUSTER].get("jobs",[])
    # Array elements with the same name, partitions, state and reason share one
    # row (ids compressed, longest elapsed), so a large sweep stays under the upload size limit.
    sched_rows, sched_index = [], {}
    for j in jobs:
        row = [j["id"],j["name"],", ".join(j["partitions"]),j["state"],j["elapsed"],j["limit"],j.get("cores"),j.get("reason") if j["state"]=="PENDING" else None]
        key = tuple(row[1:4]) + (row[7],)
        if key not in sched_index:
            sched_index[key] = len(sched_rows)
            sched_rows.append([row, [str(j["id"])]])
            continue
        kept, ids = sched_rows[sched_index[key]]
        ids.append(str(j["id"]))
        def _sec(t):
            import re as _re2
            m = _re2.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)", str(t or ""))
            return int(m[1] or 0)*86400 + int(m[2] or 0)*3600 + int(m[3])*60 + int(m[4]) if m else 0
        if _sec(row[4]) > _sec(kept[4]):
            kept[4] = row[4]
    def ids_text(ids):
        if len(ids) == 1:
            return ids[0]
        bases = {i.split("_")[0] for i in ids}
        text = (bases.pop() + "_[" + ",".join(i.split("_", 1)[1] for i in ids if "_" in i) + "]") if len(bases) == 1 and all("_" in i for i in ids) else "、".join(ids)
        text = f"{text}（{len(ids)} 个）"
        return text if len(text) <= 160 else text[:150] + f"…（{len(ids)} 个）"
    table(T("@CLUSTER_TITLE@ 调度器"), ([ids_text(ids)] + row[1:] for row, ids in sched_rows))
    def secs(text):
        if not text or text in ("UNLIMITED", "INVALID", "NOT_SET"):
            return None
        days, _, rest = str(text).rpartition("-")
        parts = [int(x) for x in rest.split(":") if x.isdigit()]
        if not parts or len(parts) != len(rest.split(":")):
            return None
        while len(parts) < 3:
            parts.insert(0, 0)
        return (int(days) if days.isdigit() else 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]
    def memgb(text):
        import re as _re
        m = _re.fullmatch(r"([0-9.]+)([KMGT]?)", text or "")
        return gb(float(m[1]) * 1024 ** "BKMGT".find(m[2] or "M")) if m else None
    import re as _re
    def jkeys(host, *ids):
        # Identity of a scheduler job as a board row selector: "^job:<platform>:<id>$". An array member (1234_2) is
        # matched by its own id first, then by the array id (1234). Rows of this form never match a name or command,
        # so older readers treat them as ordinary patterns that match nothing.
        out = []
        for i in ids:
            i = str(i or "").strip()
            if i and i != "None":
                out += [i, i.split("_")[0]]
        return tuple("^job:%s:%s$" % (host, i) for i in dict.fromkeys(out))
    # Compile the description patterns once per pass: there are over 1,600 lines, more than the re module's cache
    # holds, so searching them by string recompiled every pattern for every job. Exact job rows
    # ("^job:<platform>:<id>$") go into a dict (the later line wins) and are skipped in the pattern search, where they
    # never match a name or command anyway. Job rows written as a pattern ("^job:server:1234(_[0-9]+)?$", one line for
    # every array element) never equalled a key and so never matched before; they are now tried against the job's own
    # "job:<platform>:<id>" after the exact rows. Among the job rows of one id the later line wins, except that a real
    # description beats a placeholder ("【待 <agent> 补】…", written for jobs the board showed as
    # undescribed).
    _desc_exact, _desc_jobre, _desc_re = {}, [], []
    for _n, _row in enumerate(s.get("job_desc") or []):
        _pat = str(_row[0])
        if _re.fullmatch(r"\^job:[\w.-]+:[\w.-]+\$", _pat):
            _desc_exact.setdefault(_pat.lower(), []).append((_n, _row))
            continue
        try:
            if _pat.startswith("^job:"):
                _desc_jobre.append((_n, _re.compile(_pat, _re.I), _row))
            else:
                _desc_re.append((_re.compile(_pat, _re.I), _row))
        except _re.error:
            pass
    def zh(*texts, key=()):
        hay = " ".join(t for t in texts if t)
        # A row bound to this exact platform + job id wins over every name pattern; the member id (1234_2) before the
        # array id (1234); on a tie the later row. Name patterns stay the fallback.
        if key:
            for want in key:
                hits = sorted(_desc_exact.get(want.lower(), []) +
                              [(n, r) for n, rx, r in _desc_jobre if rx.search(want[1:-1])], key=lambda h: h[0])
                real = [r for _, r in hits if not str(r[1]).startswith("【待")]
                row = real[-1] if real else hits[-1][1] if hits else None
                if row is not None:
                    return row[1] + ("（" + " ".join(x for x in row[2:4] if x) + "）" if len(row) > 2 and any(row[2:4]) else "")
        # Several lines can match one job. Take the line whose match is longest, i.e. the most specific one; on a tie
        # the newer (later) line wins. Each text is also tried alone, so an anchored line (^name$) matches the job
        # name.
        best, best_len = None, -1
        for rx, row in _desc_re:
            for one in (hay, *(t for t in texts if t)):
                m = rx.search(one)
                if m and len(m[0]) >= best_len:
                    best, best_len = row, len(m[0])
        if best is not None:
            row = best
            return row[1] + ("（" + " ".join(x for x in row[2:4] if x) + "）" if len(row) > 2 and any(row[2:4]) else "")
        return None
    from board_progress import populate, populate_stages
    populate(s)
    try:
        populate_stages(s)
    except Exception:
        pass
    try:
        extra_progress(s, secs)
    except Exception:
        pass
    jobrows = []
    now_ts = s.get("epoch") or 0
    note_recs, note_rows = [], []      # status notes: records for job_status_note, and the row each belongs to
    unverified_notes = {}              # Row id -> Chinese note for unverifiable ("待核实") rows
    def note_add(row, rec):
        if jsn is not None:
            note_recs.append(rec)
            note_rows.append(row)
    def parse_limit(value):
        return jsn.parse_clock(value) if jsn is not None else None
    for j in jobs:
        raw_state = str(j.get("state") or "").upper()
        action, disp_state, nstate, check_col = _classify_cluster_job(j)
        if action == "skip_ended":
            continue
        if action == "unverified":
            j["needs_verify"] = True
        used = j.get("mem_used")
        mem, src = (gb(used), "实测峰值") if used else (memgb(j.get("mem_req")), "申请") if j.get("mem_req") else (None, None)
        node_col = (f"{j['node']} (核 {j['cpu_ids']})" if j.get("node") and j.get("cpu_ids")
                    else j.get("cpu_ids") or j.get("node"))
        jobrows.append([j["name"], j.get("kind") or "仿真", T("@CLUSTER_TITLE@ ") + ", ".join(j["partitions"]),
                        int(j["cores"]) if str(j.get("cores")).isdecimal() else None, node_col, mem, src,
                        j.get("wait") if raw_state == "PENDING" else secs(j["elapsed"]), secs(j["limit"]), *j.get("board_progress", (None, None)),
                        disp_state, check_col,
                        zh(j["name"], j.get("script"), j.get("workdir"), key=jkeys(CLUSTER, j["id"])), None,
                        j["id"], " · ".join(x for x in (j.get("script"), "目录 " + j["workdir"] if j.get("workdir") else None) if x) or None, 1, None,
                        (j.get("wait_text") or ("排队原因 " + str(j.get("reason")))) if raw_state == "PENDING" else None,
                        track_text(s, CLUSTER, j["id"], s["epoch"])])
        bp = j.get("board_progress") or (None, None)
        base_id = str(j["id"]).split("_")[0]
        if nstate is not None:
            note_add(jobrows[-1], dict(
                key=T("@CLUSTER@:") + str(j["id"]), platform=CLUSTER, id=str(j["id"]), name=j["name"], state=nstate,
                elapsed_s=j.get("wait") if raw_state == "PENDING" else secs(j["elapsed"]), limit_s=secs(j["limit"]),
                scheduler=True, pfile=j.get("pfile"), progress_text=bp[0], progress_eta=bp[1],
                array=((s.get("arrays") or {}).get(CLUSTER) or {}).get(base_id) if "_" in str(j["id"]) else None,
                wait_text=j.get("wait_text")))
        else:
            unverified_notes[id(jobrows[-1])] = _unverified_note(check_col)
    def busy_in(spec, busy):
        # Busy cores (1-second /proc/stat sample) inside the job's bound core list.
        if not spec or busy is None:
            return None
        cores = set()
        for part in str(spec).split(","):
            m = _re.fullmatch(r"\s*(\d+)(?:-(\d+))?\s*", part)
            if not m:
                return None
            cores.update(range(int(m[1]), int(m[2] or m[1]) + 1))
        return len(cores & set(busy))
    for host, p in local_map(s).items():
        slurm_queue = p.get("slurm") or {}
        finished_ids = {
            str(f.get("id")) for f in (p.get("finished") or [])
            if isinstance(f, dict) and f.get("id") and f.get("state") in _SCHEDULER_ENDED_STATES
        }
        seen_slurm_ids = set()
        for j in p.get("jobs") or []:
            action, disp_state, nstate, check_col, sid, sq = _classify_local_job(j, slurm_queue, finished_ids)
            if action == "skip_ended" or check_col == "其他用户":  # other users: one summary row each (other_use_rows)
                continue
            if action == "slurm":
                seen_slurm_ids.add(sid)
            elif action == "unverified":
                j["needs_verify"] = True
            sq_disp = disp_state if action == "slurm" else None
            sq_nstate = nstate if action == "slurm" else None
            alloc_c = j.get("cores") or (sq.get("cpu_ids") if sq else None)
            used_c = j.get("used_cores")
            core_label = (f"{alloc_c}（实测核 {used_c}）" if alloc_c and used_c
                          else alloc_c or (f"实测核 {used_c}" if used_c else None))
            # A job built from a shortened process list (TRUNC) carries the marker on every measured value.
            partial = PARTIAL_MARK if j.get("partial") else ""
            if partial and used_c:
                core_label += partial
            registration = j.get("registered")
            if registration and j.get("registered_array") and j.get("since"):
                registration += " · 登记时间 " + j["since"]
            ncores = j.get("ncores") if j.get("ncores") is not None else (sq.get("cpus") if sq else None)
            elapsed_v = j.get("elapsed") if j.get("elapsed") is not None else ((sq.get("wait") if sq_nstate == "PENDING" else sq.get("elapsed")) if sq else None)
            limit_v = j.get("limit") if j.get("limit") is not None else (sq.get("limit") if sq else None)
            wait_v = j.get("wait_text") or (sq.get("wait_text") if sq and sq_nstate == "PENDING" else None)
            mem_v, mem_src = ((gb(j["rss"]), "实测" + partial) if j.get("rss")
                              else (memgb(sq.get("mem")), "申请") if (sq and sq.get("mem"))
                              else (None, None))
            unverified_reg_id = stable_unverified_id(host, j) if (action == "unverified" and not sid and not j.get("registered_array") and j.get("pid") is None) else None
            id_col = (" · ".join(x for x in (("Slurm 作业 " + sid if sid else
                                              "Slurm 数组 " + j["registered_array"] if j.get("registered_array") else None),
                                             None if j.get("pid") is None else "PID " + str(j["pid"]) + (f"（{j['procs']} 个进程）" if j.get("procs", 1) > 1 else "") + partial) if x)
                      or unverified_reg_id)
            desc_keys = ((jkeys(host, "pid:%s" % j["pid"]) if j.get("pid") is not None and not sid
                          else jkeys(host, unverified_reg_id) if unverified_reg_id else ())
                         + jkeys(host, sid, j.get("registered_array")))
            jobrows.append([j["name"], j.get("kind"), host, ncores, core_label,
                            mem_v, mem_src,
                            elapsed_v, limit_v, *j.get("board_progress", (None, None)),
                            disp_state, check_col,
                            ("本机其他用户的进程，不属于本项目，也不计入运行数" + ("；用 GPU %s" % j["gpu"] if j.get("gpu") is not None else "")) if check_col == "其他用户" else zh(j["name"], j.get("registered"), j.get("command"), key=desc_keys),
                            (registration[:400] + (" · 登记人 " + j["owner"] if j.get("owner") else "")) if registration else None,
                            id_col,
                            None if j.get("pid") is None else (j.get("command") or "")[:500], j.get("count") or 1,
                            (j["used_ncores"] if j.get("used_ncores") is not None
                             else (busy_in(alloc_c, p.get("busy")) if j.get("pid") is not None or sq_disp == "运行" else None)),
                            wait_v, track_text(s, host, sid, s["epoch"])])
            bp = j.get("board_progress") or (None, None)
            if nstate is not None:
                queued = sq or {}
                lkey = "%s:%s" % (host, sid) if sid else ("%s:pid%s" % (host, j["pid"]) if j.get("pid") is not None
                                                          else "%s:reg%d:%s" % (host, len(note_recs), j.get("name")))
                note_add(jobrows[-1], dict(
                    key=lkey, platform=host, id=sid, name=j.get("name"), state=nstate, elapsed_s=elapsed_v,
                    limit_s=limit_v, scheduler=bool(sid), pfile=queued.get("pfile"), progress_text=bp[0],
                    progress_eta=bp[1], wait_text=wait_v,
                    array=((s.get("arrays") or {}).get(host) or {}).get(str(sid).split("_")[0]) if sid and "_" in str(sid) else None))
            else:
                unverified_notes[id(jobrows[-1])] = _unverified_note(check_col)
        # Any active job present in the platform's Slurm queue but absent from p["jobs"] (e.g. local PID scan missed
        # it) is still shown directly from the Slurm queue.
        for sid_raw, sq in sorted(slurm_queue.items()):
            sid = str(sid_raw)
            if sid in seen_slurm_ids or not isinstance(sq, dict):
                continue
            sq_disp, sq_nstate = _slurm_row_state(sq)
            if sq_disp is None:
                continue
            name = sq.get("name") or sid
            alloc_c = sq.get("cpu_ids")
            q_samples = list(sq.get("used_psr") or ())
            q_active = [c for c, pc in q_samples if pc >= 1.0]
            q_all = [c for c, _ in q_samples]
            used_c = _ranges(q_active or q_all) if q_all else None
            core_label = (f"{alloc_c}（实测核 {used_c}）" if alloc_c and used_c
                          else alloc_c or (f"实测核 {used_c}" if used_c else None))
            elapsed_v = sq.get("wait") if sq_nstate == "PENDING" else sq.get("elapsed")
            limit_v = sq.get("limit")
            bp = _queue_progress(sq.get("pfile"), elapsed_v, host, sid, s.get("arrays") or {}) or (None, None)
            mem_v, mem_src = (memgb(sq.get("mem")), "申请") if sq.get("mem") else (None, None)
            cmd_v = "Slurm 作业 " + sid + (" · 目录 " + sq["workdir"] if sq.get("workdir") else "")
            busy_v = len(set(q_active)) if q_all else (busy_in(alloc_c, p.get("busy")) if sq_disp == "运行" else None)
            jobrows.append([name, sq.get("kind"), host, sq.get("cpus"), core_label,
                            mem_v, mem_src, elapsed_v, limit_v, bp[0], bp[1],
                            sq_disp, "排队系统",
                            zh(name, sq.get("workdir"), key=jkeys(host, sid)), None,
                            "Slurm 作业 " + sid, cmd_v[:500], sq.get("count", 1) if sq_nstate == "PENDING" else 1,
                            busy_v, sq.get("wait_text") if sq_nstate == "PENDING" else None,
                            track_text(s, host, sid, s["epoch"])])
            note_add(jobrows[-1], dict(
                key="%s:%s" % (host, sid), platform=host, id=sid, name=name, state=sq_nstate,
                elapsed_s=elapsed_v, limit_s=limit_v, scheduler=True, pfile=sq.get("pfile"),
                progress_text=bp[0], progress_eta=bp[1],
                wait_text=sq.get("wait_text") if sq_nstate == "PENDING" else None,
                array=((s.get("arrays") or {}).get(host) or {}).get(sid.split("_")[0]) if "_" in sid else None))
            seen_slurm_ids.add(sid)
    # Jobs that ended badly in the last 24 h appear only in cluster 近期失败, not 作业清单. Keep feeding their records to
    # job_status_note (row=None) so cluster 近期失败 retains full status notes.
    if jsn is not None:
        my_uid = (s.get(CLUSTER) or {}).get("my_uid")
        ended_src = []
        for f in (s[CLUSTER].get("failures") or []) + (s[CLUSTER].get("cancelled") or []):
            ended_src.append((CLUSTER, f))
        for host, p in local_map(s).items():
            if p.get("error") and not p.get("queue_only"):
                continue
            for f in p.get("finished") or []:
                if isinstance(f, dict) and f.get("state") in jsn.ENDED_STATES:
                    ended_src.append((host, f))
        ended_src.sort(key=lambda hf: -(hf[1].get("ended_at") or 0))
        for host, f in ended_src[:60]:
            jid = str(f.get("id") or "")
            if not jid:
                continue
            cluster_side = host == CLUSTER
            limit_s = parse_limit(f.get("limit")) if cluster_side else parse_limit(f.get("tlimit"))
            by = f.get("cancelled_by")
            by = "self" if by and my_uid and by == my_uid else by
            elapsed_s = secs(f.get("elapsed")) if isinstance(f.get("elapsed"), str) else f.get("elapsed")
            if isinstance(f.get("elapsed"), str) and not f["elapsed"].count(":"):
                elapsed_s = None
            note_add(None, dict(
                key="ended:%s:%s" % (host, jid), track_key="%s:%s" % (host, jid), platform=host, id=jid,
                name=f.get("name"), state=f["state"], elapsed_s=elapsed_s, limit_s=limit_s,
                ended=dict(exit=f.get("exit"), ended_at=f.get("ended_at"), limit_s=limit_s, reqmem=f.get("reqmem"),
                           cancelled_by=by, verified=f.get("verified", True), partition=f.get("partition"),
                           note=f.get("note"))))
    notes_by_row, notes_by_key = {}, {}
    if jsn is not None and note_recs:
        try:
            out = jsn.status_notes(note_recs, now_ts, (note_box or {}).get("state"))
            notes_by_key = out["details"]
            for row, rec in zip(note_rows, note_recs):
                if row is not None:
                    notes_by_row[id(row)] = out["details"][rec["key"]]
            if note_box is not None:
                note_box["state"] = out["state"]
        except Exception:
            notes_by_row, notes_by_key = {}, {}
    for rid, text in unverified_notes.items():
        notes_by_row[rid] = {"kind": "unverified", "flag": "needs_verify", "text": text}
    # Leftover registrations (job ended, CORES.tsv row not removed) are listed only so that their owner can remove
    # them: keep the job id and name and a short excerpt, so that dozens of them cannot push the payload over the
    # upload size limit.
    try:
        from job_type import job_type, held_ids
        for r in jobrows:
            r[1] = job_type(r[0], r[1])
            if r[11] == "暂停" and "被" in str(r[19] or ""):
                r[19] = "我们主动暂停"
        held_ids(jobrows)
        for r in jobrows:
            if r[11] == "暂停" and r[9]:
                r[9] = str(r[9]).replace("个在排队", "个已暂停")
    except Exception:
        pass
    lefts = [r for r in jobrows if r[12] == "登记残留"]
    for r in lefts:
        r[0] = " ".join(str(r[0] or "?").split()[:2])[:40]
        r[4] = None
        r[13] = (r[13] or "")[:60] or None
        r[14] = (r[14] or "")[:120] or None
    if len(lefts) > 40:
        extra = lefts[40:]
        jobrows = [r for r in jobrows if not any(r is x for x in extra)]
        jobrows.append(["其余 %d 条" % len(extra), None, extra[0][2], None, None, None, None, None, None, None, None,
                        UNVERIFIED_STATE, "登记残留", None, "、".join(str(x[0]).split()[0] for x in extra)[:200],
                        None, None, len(extra), None, None, None])
    # Many array elements or worker processes would exceed the upload size limit; group every Slurm array by
    # (platform, array_id) into a single row across all states with per-state task counts kept inside that row, while
    # keeping distinct non-array Slurm job IDs separate.
    merged, order = {}, []
    def scheduler_id(row):
        return _re.match(r"(?:Slurm (?:作业|数组) )?(\d+)(_|$| ·)", str(row[15] or ""))
    def _extract_array_indices(id_text):
        text = str(id_text or "")
        m = _re.match(r"^(Slurm (?:作业|数组) )?(\d+)_\[([0-9,\-]+)\](?: · .*)?$", text)
        if m:
            idxs = []
            for part in m[3].split(","):
                if "-" in part:
                    a, b = part.split("-", 1)
                    if a.isdigit() and b.isdigit():
                        idxs.extend(range(int(a), int(b) + 1))
                elif part.isdigit():
                    idxs.append(int(part))
            return (m[1] or "", m[2], idxs)
        m = _re.match(r"^(Slurm (?:作业|数组) )?(\d+)_(\d+)(?: · .*)?$", text)
        if m:
            return (m[1] or "", m[2], [int(m[3])])
        return None
    _ARRAY_STATE_PRIORITY = ("运行", "暂停", "排队", "等待", UNVERIFIED_STATE)
    _STATE_COUNT_LABELS = (
        ("运行", "个在跑"),
        ("排队", "个在排队"),
        ("等待", "个在等待"),
        ("暂停", "个已暂停"),
        (UNVERIFIED_STATE, "个待核实"),
    )
    for idx, r in enumerate(jobrows):
        scheduler = scheduler_id(r)
        if scheduler:
            if scheduler[2] == "_":
                k = (_row_platform_key(r[2]), scheduler[1], "array", True)
            else:
                k = (_row_platform_key(r[2]), scheduler[1], r[11], True)
        elif r[11] == LOCAL_PROCESS_STATE:
            # Merge repeated non-Slurm worker processes of the same (platform, name, state, check) (e.g. 128
            # other-user python workers on the server) so they cannot crowd out Slurm jobs.
            k = (r[2], r[0], r[11], r[12], False)
        else:
            # Keep distinct unverifiable ("待核实") / registration-only rows separate so every reg: key stays 1-to-1.
            k = (r[2], "__unv__", idx, False)
        if k not in merged:
            merged[k] = []
            order.append(k)
        merged[k].append(r)
    jobrows = []
    merged_notes = {}
    for k in order:
        all_rows = merged[k]
        group = all_rows
        trailing = []
        state_counts = {}
        if k[2] == "array":
            for x in all_rows:
                state_counts[x[11]] = state_counts.get(x[11], 0) + int(x[17])
            primary_state = next((st for st in _ARRAY_STATE_PRIORITY if state_counts.get(st)), all_rows[0][11])
            group = [r for r in all_rows if r[11] == primary_state]
            trailing = [r for r in all_rows if r[11] != primary_state]
        if len(group) == 1 and not trailing:
            jobrows.append(group[0])
            continue
        r = list(group[0])
        num = lambda i: [x[i] for x in group if isinstance(x[i], (int, float))]
        if str(r[2]).startswith(CLUSTER_TITLE):
            r[4] = f"{len({x[4] for x in group if x[4]})} 个节点" if any(x[4] for x in group) else None
        else:
            # Local array elements: list the core numbers themselves (allocated, then measured), not a node count.
            def cores_of(text):
                out = set()
                for part in str(text or "").split(","):
                    m = _re.fullmatch(r"\s*(\d+)(?:-(\d+))?\s*", part)
                    if m:
                        out.update(range(int(m[1]), int(m[2] or m[1]) + 1))
                return out
            def compact(cores):
                runs, prev = [], None
                for c in sorted(cores):
                    if prev is not None and c == prev + 1:
                        runs[-1][1] = c
                    else:
                        runs.append([c, c])
                    prev = c
                return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)
            alloc, used = set(), set()
            marked = any(PARTIAL_MARK in str(x[4] or "") for x in group)
            for x in group:
                lab = str(x[4] or "").replace(PARTIAL_MARK, "")
                m = _re.search(r"实测核 ([\d,\-]+)", lab)
                if m:
                    used |= cores_of(m[1])
                alloc |= cores_of(_re.sub(r"（?实测核 [\d,\-]+）?", "", lab))
            a, u = compact(alloc), compact(used)
            r[4] = f"{a}（实测核 {u}）" if a and u else a or (f"实测核 {u}" if u else None)
            if marked and r[4]:
                r[4] += PARTIAL_MARK
        r[5] = max(num(5)) if num(5) else None
        r[7] = max(num(7)) if num(7) else None
        r[8] = max(num(8)) if num(8) else None
        # Rows with a progress file of their own; "k/n 个子任务已结束" counts the array, not one row.
        parts = [m for m in (_re.match(r"(\d+)/([1-9]\d*) ([^（]*)", str(x[9] or "")) for x in group) if m and "个子任务" not in m[3]]
        known = len(parts)
        if len({(m[2], m[3]) for m in parts}) == 1:  # equal totals: the sum shows the mean
            summed = f"{sum(int(m[1]) for m in parts)}/{sum(int(m[2]) for m in parts)} {parts[0][3].strip()}"
        elif parts:
            summed = f"{round(100 * sum(int(m[1]) / int(m[2]) for m in parts) / known)}/100 %（在跑各行的平均）"
        else:
            summed = next((x[9] for x in group if x[9]), None)
        # Processes of one run report the same progress text; keep it unchanged.
        same = len({x[9] for x in group}) == 1
        r[9] = group[0][9] if same else (summed + (f"（{known}/{len(group)} 个有进度）" if known < len(group) else "")) if known else summed
        etas = [(int(str(x[10]).lstrip("~")), str(x[10]).startswith("~")) for x in group if x[10] is not None and str(x[10]).lstrip("~").isdecimal()]
        r[10] = ("~" if any(a for _, a in etas) else "") + str(max(e for e, _ in etas)) if etas else None
        if r[10] is not None and not r[10].startswith("~"):
            r[10] = int(r[10])
        r[14] = None
        def _compact_id_list(src_rows):
            s_ids = [str(x[15]) for x in src_rows]
            parsed = [_extract_array_indices(i) for i in s_ids]
            if all(parsed) and len({p[1] for p in parsed}) == 1:
                base_id = parsed[0][1]
                prefixes = [p[0] for p in parsed if p[0]]
                prefix = "Slurm 作业 " if any(p == "Slurm 作业 " for p in prefixes) else (prefixes[0] if prefixes else "")
                all_idxs = []
                for p in parsed:
                    all_idxs.extend(p[2])
                return f"{prefix}{base_id}_[{_ranges(all_idxs)}]"
            if len(s_ids) > 4 and all(_re.fullmatch(r"PID \d+", i) for i in s_ids):
                return f"{s_ids[0]} 等 {len(s_ids)} 个进程"
            return "、".join(s_ids)
        if trailing:
            # Retain each state's task ID set AND explicit state count inside 编号 (e.g. 1200_[0-19]（运行 20）；1200_[20-23]（排队 4）).
            ordered_states = [st for st in _ARRAY_STATE_PRIORITY if state_counts.get(st)]
            for st in state_counts:
                if st not in ordered_states and state_counts[st]:
                    ordered_states.append(st)
            state_id_parts = []
            for st in ordered_states:
                st_rows = [x for x in all_rows if x[11] == st]
                state_id_parts.append(f"{_compact_id_list(st_rows)}（{st} {state_counts[st]}）")
            r[15] = "；".join(state_id_parts)
        else:
            r[15] = _compact_id_list(group)
        r[15] = r[15][:300]
        # Keep 元素数 equal to the primary state's task count only (never add pending tasks onto a running count).
        r[17] = sum(x[17] for x in group)
        busy_vals = [x[18] for x in group if isinstance(x[18], int)]
        r[18] = (busy_vals[0] if len({x[4] for x in group}) == 1 else sum(busy_vals)) if busy_vals else None
        waits = list(dict.fromkeys(x[19] for x in group + trailing if x[19]))
        r[19] = "；".join(waits)[:300] or None
        # Elements checked in one pass share the header line; keep each distinct line once.
        tracks = list(dict.fromkeys(line for x in group + trailing if x[20] for line in x[20].split("\n")))
        r[20] = "\n".join(tracks)[:2400] or None
        state_summary = None
        if trailing:
            known_st = {st for st, _ in _STATE_COUNT_LABELS}
            parts = [f"{state_counts[st]} {lbl}" for st, lbl in _STATE_COUNT_LABELS if state_counts.get(st)]
            for st, cnt in state_counts.items():
                if st not in known_st and cnt:
                    parts.append(f"{cnt} 个{st}")
            state_summary = "，".join(parts)
            if r[9]:
                r9_str = str(r[9])
                # Ensure state_summary sits within the first 47 chars so EXTRA_FIT_STEPS cannot truncate it.
                if state_summary not in r9_str[:47]:
                    r[9] = f"{state_summary} · {r9_str}"
            else:
                r[9] = state_summary
        if r[11] == UNVERIFIED_STATE and not trailing:
            merged_notes[id(r)] = "共 %d 个：%s" % (len(group), _unverified_note(r[12]))
        elif state_summary:
            total_elems = sum(state_counts.values())
            merged_notes[id(r)] = f"共 {total_elems} 个元素：{state_summary}"
        elif jsn is not None and notes_by_row:
            merged_notes[id(r)] = jsn.group_note([notes_by_row.get(id(x)) for x in group])
        jobrows.append(r)
    # Keep Slurm active and unverifiable rows ahead of non-Slurm local-process rows so
    # background/other-user PIDs never sit in front of active Slurm jobs.
    jobrows.sort(key=lambda r: (1 if r[11] == LOCAL_PROCESS_STATE else 0, 1 if r[12] == "其他用户" else 0))
    # Status note ("状态说明") first in the last column, ahead of the tracking text; the page shows it in the job detail.
    for r in jobrows:
        text = merged_notes.get(id(r)) or (notes_by_row.get(id(r)) or {}).get("text")
        if text:
            r[20] = "状态说明：" + text + ("\n" + r[20] if r[20] else "")
    # "cluster 近期失败": the status note and the Chinese description of every job that ended badly, so the page can open
    # a detail panel on the row. Same note text as the job list (job_status_note); an unverified local end (ENDED)
    # gets its note here only. COMPLETED rows and rows without a note keep both cells empty.
    extra = []
    for row, mem in zip(fail_rows, fail_members):
        if jsn is None or row[2] not in jsn.ENDED_STATES + ("ENDED",):
            continue
        for host, jid, rec in mem:
            if "ended:%s:%s" % (host, jid) in notes_by_key:
                continue
            el = rec.get("elapsed")
            el = secs(el) if isinstance(el, str) and el.count(":") else el if isinstance(el, (int, float)) else None
            extra.append(dict(key="ended:%s:%s" % (host, jid), track_key="%s:%s" % (host, jid), platform=host, id=jid,
                              name=rec.get("name"), state=row[2], elapsed_s=el,
                              ended=dict(exit=rec.get("exit"), ended_at=rec.get("ended_at"), verified=rec.get("verified", True),
                                         note=rec.get("note"))))
    if extra:
        try:
            notes_by_key = dict(notes_by_key, **jsn.status_notes(extra, now_ts, (note_box or {}).get("state"))["details"])
        except Exception:
            pass
    first_at = {}      # a description that repeats is written once; later rows carry "=<row number of the first>"
    for n, (row, mem) in enumerate(zip(fail_rows, fail_members), 1):
        note = desc = None
        if jsn is not None and row[2] in jsn.ENDED_STATES + ("ENDED",):
            note = jsn.group_note([notes_by_key.get("ended:%s:%s" % (h, j)) for h, j, _ in mem]) or None
            for h, j, r in mem:
                desc = zh(r.get("name"), key=jkeys(h, j))
                if desc:
                    break
            if desc:
                desc = desc if len(desc) <= 160 else desc[:159] + "…"
                desc = "=%d" % first_at[desc] if desc in first_at else first_at.setdefault(desc, n) and desc
        if row[2] == "ENDED":
            reasons = [str(r.get("note")).strip() for _, _, r in mem if isinstance(r, dict) and r.get("note")]
            reason = "；".join(dict.fromkeys(r for r in reasons if r)) or "本地机器无记账，成败未核实"
            unv_tag = _unverified_ended_note(int(row[4]), reason)
            note = f"{note}；{unv_tag}" if (note and unv_tag not in note) else (note or unv_tag)
        row.extend([note, desc])
    fail_section["rows"] = fail_rows
    table("作业清单", fold_held(jobrows, s.get("holds") or {}) + other_use_rows(s))
    table("本地核登记", ([r["host"],(r["cores"] or "")[:40],(r["run"] or "")[:100],r["owner"],(r["since"] or "")[:40],"登记过期" if r.get("stale") else "已登记"] for r in s["cores"]))
    recent={}
    when=dt.datetime.fromtimestamp(s["epoch"],ET)
    for rec in s["tasks"]:
        stamp=registered_at(rec.get("since"),when)
        if stamp is not None and stamp>=recent.get(rec["window"],(0,None))[0]:
            recent[rec["window"]]=(stamp,rec)
    table("窗口任务登记", ([(str(rec.get(k))[:80] if k in ("task", "state") and rec.get(k) is not None else rec.get(k)) for k in ("window","task","state","owner","since")] for _,rec in sorted(recent.values(),key=lambda item:item[0],reverse=True)))
    issues = issue_rows()
    if issues:
        table("问题登记", issues)
    return sections


def project_window(source):
    idle = source.get("idle_minutes")
    return {
        "window": source["window_id"],
        "tool_model": source.get("model"),
        "context_raw": source.get("context"),
        "state": source["activity"],
        "current_task": source.get("current_task"),
        "old_task": source.get("previous_task"),
        "idle_seconds": None if idle is None else int(idle * 60),
        "host": source.get("host"),
        "task_source": source.get("task_source"),
        "old_since": source.get("previous_task_at"),
        "attention": source.get("attention"),
        "idle_reason": source.get("idle_reason"),
        "state_source": source.get("state_source"),
        "work_kind": source.get("work_kind"),
    }


def append_detail(legacy_text, snapshot, idle_state_path=None):
    # Import only in the producer; the uploader never opens an agent pane.
    from collector import collect_windows
    window_rows = collect_windows(snapshot, idle_state_path=idle_state_path)
    observed = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # Progress seen on the previous pass (status notes: "advancing", "last known progress"); owner-only file next to the board.
    note_path = Path(idle_state_path).parent / "STATUS_NOTE_STATE.json" if idle_state_path else None
    note_box = {}
    if note_path is not None:
        try:
            note_box["state"] = json.loads(note_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            note_box["state"] = {}
    detail = {
        "observed_at": observed,
        "sections": resource_sections(snapshot, note_box),
        "windows": [project_window(window) for window in window_rows],
    }
    # herdr agent groups: read-only; any failure leaves the key out and the board as before.
    try:
        import herdr_groups
        groups = herdr_groups.collect(str(Path(idle_state_path).parent / "HERDR_OBS.json") if idle_state_path else None)
        validate_herdr(groups)
        if groups:
            detail["herdr"] = groups
    except Exception:
        pass
    if note_path is not None and note_box.get("state"):
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=note_path.parent, prefix=".statusnote.",
                                             delete=False) as out:
                tmp = out.name
                out.write(json.dumps(note_box["state"], ensure_ascii=False, separators=(",", ":")))
            os.replace(tmp, note_path)
        except OSError:
            pass
    fit_payload(detail, legacy_text.rstrip())
    return legacy_text.rstrip() + MARKER + json.dumps(
        detail, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ) + "\n"


# The uploaded payload (this detail plus the ~7-8 KB board text) must stay under 64 KiB. With many running jobs the
# job list alone can pass that, so long free-text cells are shortened step by step until the detail fits; the shortest
# steps run only when needed. 55 KiB (was 52): the two new columns of "cluster 近期失败" (about 3.4 KB) must not push the
# job list into the harsher truncation steps (tracking text to 100 characters); the uploader still caps the whole
# payload at 64 KiB.
DETAIL_BUDGET = 55 * 1024
FIT_STEPS = (("作业清单", "跟踪", 600), ("作业清单", "命令", 200), ("作业清单", "跟踪", 300),
             ("作业清单", "中文说明", 160), ("作业清单", "命令", 100), ("作业清单", "跟踪", 150),
             (T("@CLUSTER_TITLE@ 近期失败"), "作业", 60), ("作业清单", "中文说明", 90), ("作业清单", "命令", 60),
             ("作业清单", "跟踪", 100), (T("@CLUSTER_TITLE@ 近期失败"), "中文说明", 90), (T("@CLUSTER_TITLE@ 近期失败"), "状态说明", 45))


def detail_bytes(detail):
    return len(json.dumps(detail, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())


# Sections the page does not display: over budget, their rows go first, before any visible text is cut.
UNSHOWN_SECTIONS = ("窗口任务登记", "本地核登记")


def fit_detail(detail, budget=DETAIL_BUDGET):
    for title in UNSHOWN_SECTIONS:
        if detail_bytes(detail) <= budget:
            return
        for section in detail["sections"]:
            if section.get("title") == title:
                section["rows"] = []
    for title, column, limit in FIT_STEPS:
        if detail_bytes(detail) <= budget:
            return
        for section in detail["sections"]:
            if section.get("title") != title or column not in section.get("columns", []):
                continue
            i = section["columns"].index(column)
            for row in section["rows"]:
                if title == T("@CLUSTER_TITLE@ 近期失败") and column == "状态说明" and len(row) > 2 and row[2] == "ENDED":
                    continue
                if isinstance(row[i], str) and len(row[i]) > limit:
                    row[i] = row[i][:limit - 1] + "…"


# fit_payload measures the final serialized payload (board text + detail, keys sorted, as the uploader builds it) and
# trims until it is at most PAYLOAD_BUDGET; titles, columns and notes are never touched, only cell text and row
# counts.
PAYLOAD_BUDGET = 60000
EXTRA_FIT_STEPS = (("作业清单", "编号", 120), ("作业清单", "核号或节点", 120), ("作业清单", "登记", 80),
                   ("作业清单", "进度", 48), ("作业清单", "中文说明", 70), ("作业清单", "命令", 48),
                   ("作业清单", "等待原因", 24), (T("@CLUSTER_TITLE@ 近期失败"), "中文说明", 60), (T("@CLUSTER_TITLE@ 近期失败"), "状态说明", 36),
                   (T("@CLUSTER_TITLE@ 近期失败"), "作业", 40), ("作业清单", "跟踪", 70), ("作业清单", "中文说明", 40),
                   ("作业清单", "命令", 24), ("作业清单", "核号或节点", 60))
# Shed optional free-text columns before ever reducing row counts, preserving every row and count.
CLEAR_TEXT_STEPS = ((T("@CLUSTER_TITLE@ 近期失败"), "中文说明"), (T("@CLUSTER_TITLE@ 近期失败"), "状态说明"),
                    ("作业清单", "跟踪"), ("作业清单", "命令"))
# Rows are capped first; the job descriptions go last, because a page without them is of little use.
PRE_CAP_STEPS = ((T("@CLUSTER_TITLE@ 近期失败"), 40), (T("@CLUSTER_TITLE@ 近期失败"), 25), (T("@CLUSTER_TITLE@ GPU"), 30),
                 ("作业清单", 60), ("作业清单", 45), ("作业清单", 38), ("作业清单", 30))
LAST_CLEAR_STEPS = (("作业清单", "中文说明"),)
# Last resort if row counts still exceed budget: platform-fair, count-preserving caps (never wipe cluster 近期失败 to 0).
ROW_CAP_STEPS = ((T("@CLUSTER_TITLE@ 近期失败"), 40), (T("@CLUSTER_TITLE@ 近期失败"), 25), (T("@CLUSTER_TITLE@ 近期失败"), 12),
                 (T("@CLUSTER_TITLE@ GPU"), 30), ("作业清单", 30), ("作业清单", 20), ("作业清单", 12))


CLUSTER_FAILURE_RESERVE = 10


def _row_platform_key(plat_cell):
    s = str(plat_cell or "")
    return CLUSTER if s.startswith(CLUSTER_TITLE) else s


def _row_state_counts(row):
    """Extract per-state task counts from a 作业清单 row, preserving independent state counts of mixed arrays."""
    counts = {}
    id_text = str(row[15] or "")
    for st, num in re.findall(r"（(运行|暂停|排队|等待|待核实) (\d+)）", id_text):
        counts[st] = counts.get(st, 0) + int(num)
    if len(counts) > 1:
        return counts
    prog_text = str(row[9] or "")
    label_to_state = {
        "个在跑": "运行",
        "个在排队": "排队",
        "个在等待": "等待",
        "个已暂停": "暂停",
        "个待核实": UNVERIFIED_STATE,
    }
    p_counts = {}
    for num, lbl in re.findall(r"(\d+)\s*(个在跑|个在排队|个在等待|个已暂停|个待核实)", prog_text):
        n = int(num)
        if n > 0:
            st = label_to_state[lbl]
            p_counts[st] = p_counts.get(st, 0) + n
    if len(p_counts) > 1:
        return p_counts
    return {row[11]: int(row[17])}


def _cap_fail_rows(rows, keep):
    """Cap cluster 近期失败 while unconditionally reserving the newest CLUSTER_FAILURE_RESERVE (10) cluster failure rows
    (rows are already ordered newest-first by actual finish time), then distributing remaining detail slots per
    platform and rolling up older rows by (platform, state)."""
    if len(rows) <= keep or keep <= 0:
        return rows
    def fail_plat(r):
        j = str(r[0] or "")
        return j.split(":", 1)[0] if ":" in j else CLUSTER

    orig_rank = {id(r): i for i, r in enumerate(rows)}
    by_plat = {}
    plat_order = []
    for r in rows:
        p = fail_plat(r)
        if p not in by_plat:
            by_plat[p] = []
            plat_order.append(p)
        by_plat[p].append(r)

    selected = []
    selected_ids = set()

    # Step 1: Unconditionally reserve the newest CLUSTER_FAILURE_RESERVE individual cluster failure rows first.
    cluster_failures = [
        r for r in by_plat.get(CLUSTER, [])
        if _is_cluster_failure_state(r[2]) and not str(r[0] or "").endswith("组")
    ]
    for r in cluster_failures[:CLUSTER_FAILURE_RESERVE]:
        selected.append(r)
        selected_ids.add(id(r))

    # Build remaining per-platform queues (non-COMPLETED before COMPLETED, already newest-first; exclude prior summary rows).
    queues = {
        p: [r for r in rs if id(r) not in selected_ids and not str(r[0] or "").endswith("组") and r[2] != "COMPLETED"]
           + [r for r in rs if id(r) not in selected_ids and not str(r[0] or "").endswith("组") and r[2] == "COMPLETED"]
        for p, rs in by_plat.items()
    }

    def build_summaries(sel_ids):
        rem_groups = {}
        rem_order = []
        for r in rows:
            if id(r) in sel_ids:
                continue
            k = (fail_plat(r), r[2])
            if k not in rem_groups:
                rem_groups[k] = []
                rem_order.append(k)
            rem_groups[k].append(r)
        out = []
        for p, st in rem_order:
            grp = rem_groups[(p, st)]
            if len(grp) == 1 and str(grp[0][0] or "").endswith("组"):
                out.append(grp[0])
                continue
            cnt = sum(int(x[4]) for x in grp)
            grp_cnt = 0
            for x in grp:
                m_g = re.search(r"其余 (\d+) 组$", str(x[0] or ""))
                grp_cnt += int(m_g.group(1)) if m_g else 1
            job_col = f"其余 {grp_cnt} 组" if p == CLUSTER else f"{p}:其余 {grp_cnt} 组"
            row = [job_col, f"其余 {cnt} 个任务", st, "", cnt]
            if len(grp[0]) > 5:
                extra = [None] * (len(grp[0]) - 5)
                if st == "ENDED":
                    extra[0] = _unverified_ended_note(cnt)
                row.extend(extra)
            out.append(row)
        return out

    # Step 2: Distribute remaining detail slots across platforms while reserving space for overflow summaries.
    idx_map = {p: 0 for p in plat_order}
    while True:
        progressed = False
        for p in plat_order:
            q = queues[p]
            if idx_map[p] >= len(q):
                continue
            cand = q[idx_map[p]]
            trial_ids = selected_ids | {id(cand)}
            summaries = build_summaries(trial_ids)
            if len(selected) + 1 + len(summaries) <= keep:
                selected.append(cand)
                selected_ids = trial_ids
                idx_map[p] += 1
                progressed = True
        if not progressed:
            break
    summaries = build_summaries(selected_ids)
    plat_rank = {p: i for i, p in enumerate(plat_order)}
    selected.sort(key=lambda r: (plat_rank.get(fail_plat(r), len(plat_order)), orig_rank.get(id(r), 0)))
    return selected + summaries


def _id_for_state(id_text, state):
    """Extract only the target state's task ID segment from a mixed-state 编号 cell (idempotent across rollups)."""
    text = str(id_text or "")
    if not text or not state:
        return text
    if "；" in text and f"（{state} " in text:
        for seg in text.split("；"):
            m = re.match(rf"^(.*?)（{re.escape(state)} \d+）$", seg)
            if m:
                return m.group(1)
    return text


def _rollup_job_rows(grp_items, state=None):
    """Combine overflow 作业清单 (row, count) items of one (platform, state) into one valid 21-col summary row."""
    if grp_items and not isinstance(grp_items[0], tuple):
        grp_items = [(x, int(x[17])) for x in grp_items]
    grp = [x for x, _ in grp_items]
    r = list(grp[0])
    total_cnt = sum(int(c) for _, c in grp_items)
    eff_state = state if state is not None else r[11]
    r[11] = eff_state
    r[0] = f"其余 {len(grp)} 项"
    r[4] = None
    r[5] = max((x[5] for x in grp if isinstance(x[5], (int, float))), default=None)
    r[7] = max((x[7] for x in grp if isinstance(x[7], (int, float))), default=None)
    r[8] = max((x[8] for x in grp if isinstance(x[8], (int, float))), default=None)
    r[9] = f"已合并 {len(grp)} 项（共 {total_cnt} 个）"
    r[10] = None
    r[13] = None
    r[14] = None
    ids = [_id_for_state(x[15], eff_state) for x in grp if x[15]]
    r[15] = "、".join(i for i in ids if i)[:80] or None
    r[16] = None
    r[17] = total_cnt
    busy_vals = [x[18] for x in grp if isinstance(x[18], int)]
    r[18] = sum(busy_vals) if busy_vals else None
    r[19] = "我们主动暂停" if eff_state == "暂停" else None
    r[20] = None
    return r


def _cap_job_rows(rows, keep):
    """The rows about other users always stay; held packages and the other rows are capped apart."""
    others = [r for r in rows if r[12] == "其他用户"]
    held = [r for r in rows if r[11] == "暂停"]
    if len(held) > max(12, keep // 2):
        n = max(12, keep // 2) - 1
        tail = held[n:]
        held = held[:n]
        for plat in dict.fromkeys(_row_platform_key(r[2]) for r in tail):  # one line per machine, so that its count stays right
            group = [r for r in tail if _row_platform_key(r[2]) == plat]
            held.append(_rollup_job_rows(group, state="暂停"))
            held[-1][0], held[-1][19] = "其余 %d 个包" % len(group), "网页放不下，只列出前 %d 个包" % n
    return _cap_live_rows([r for r in rows if r[12] != "其他用户" and r[11] != "暂停"], keep) + held + others


def _cap_live_rows(rows, keep):
    """Cap 作业清单 to at most `keep` rows with per-platform round-robin quotas and count-preserving
    (platform, state) rollups, keeping active Slurm and 待核实 rows ahead of non-Slurm 本地进程.
    Mixed-state array rows carry their per-state counts independently through overflow."""
    if len(rows) <= keep or keep <= 0:
        return rows
    tier_active = [r for r in rows if r[11] != LOCAL_PROCESS_STATE]
    tier_local = [r for r in rows if r[11] == LOCAL_PROCESS_STATE]
    tier_local.sort(key=lambda r: 1 if r[12] == "其他用户" else 0)

    if len(tier_active) <= keep:
        rem = keep - len(tier_active)
        if rem == 0 or not tier_local:
            return tier_active
        if len(tier_local) <= rem:
            return tier_active + tier_local
        kept_local = tier_local[: max(0, rem - 1)]
        overflow_local = tier_local[len(kept_local):]
        # Roll up overflow local processes by platform if room remains.
        if rem - len(kept_local) >= 1 and overflow_local:
            by_p = {}
            for r in overflow_local:
                by_p.setdefault(r[2], []).append(r)
            rolled = [_rollup_job_rows(g) for g in by_p.values()]
            return tier_active + kept_local + rolled[: rem - len(kept_local)]
        return tier_active + kept_local

    # Even active/unverified rows exceed `keep`: allocate per-platform round-robin quotas and roll up overflow.
    by_plat = {}
    plat_order = []
    for r in tier_active:
        p = _row_platform_key(r[2])
        if p not in by_plat:
            by_plat[p] = []
            plat_order.append(p)
        by_plat[p].append(r)

    def _state_pri(r):
        if r[11] == "运行":
            return 0
        if r[11] == UNVERIFIED_STATE:
            return 1
        return 3 if r[11] == "暂停" else 2

    queues = {p: sorted(rs, key=_state_pri) for p, rs in by_plat.items()}
    selected = []
    selected_ids = set()

    def build_overflow(sel_ids):
        groups = {}
        order_k = []
        for r in tier_active:
            if id(r) in sel_ids:
                continue
            plat = _row_platform_key(r[2])
            for st, cnt in _row_state_counts(r).items():
                k = (plat, st, r[1])
                if k not in groups:
                    groups[k] = []
                    order_k.append(k)
                groups[k].append((r, cnt))
        return [_rollup_job_rows(groups[k], state=k[1]) for k in order_k]

    idx_map = {p: 0 for p in plat_order}
    while True:
        progressed = False
        for p in plat_order:
            q = queues[p]
            if idx_map[p] >= len(q):
                continue
            cand = q[idx_map[p]]
            trial_ids = selected_ids | {id(cand)}
            ov = build_overflow(trial_ids)
            if len(selected) + 1 + len(ov) <= keep:
                selected.append(cand)
                selected_ids = trial_ids
                idx_map[p] += 1
                progressed = True
        if not progressed:
            break
    plat_rank = {p: i for i, p in enumerate(plat_order)}
    selected.sort(key=lambda r: plat_rank.get(_row_platform_key(r[2]), len(plat_order)))
    return selected + build_overflow(selected_ids)


def payload_bytes(detail, board_text):
    obj = {"schema": 2, "generated_at": "0000-00-00T00:00:00Z", "board_text": board_text}
    obj.update(detail)
    return len(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())


def fit_payload(detail, board_text, budget=PAYLOAD_BUDGET):
    """Trim long cells, shed optional text, then apply platform-fair count-preserving row caps until <= budget."""
    def over():
        return payload_bytes(detail, board_text) > budget

    for title in UNSHOWN_SECTIONS:
        if not over():
            return
        for section in detail["sections"]:
            if section.get("title") == title:
                section["rows"] = []
    for title, column, limit in FIT_STEPS + EXTRA_FIT_STEPS:
        if not over():
            return
        for section in detail["sections"]:
            if section.get("title") != title or column not in section.get("columns", []):
                continue
            i = section["columns"].index(column)
            for row in section["rows"]:
                if title == T("@CLUSTER_TITLE@ 近期失败") and column == "状态说明" and len(row) > 2 and row[2] == "ENDED":
                    continue
                if isinstance(row[i], str) and len(row[i]) > limit:
                    row[i] = row[i][:limit - 1] + "…"
    if over():
        for window in detail["windows"]:
            for key in ("old_task", "context_raw", "tool_model", "attention", "state_source", "old_since"):
                if isinstance(window.get(key), str) and len(window[key]) > 40:
                    window[key] = window[key][:39] + "…"
    for title, column in CLEAR_TEXT_STEPS:
        if not over():
            return
        for section in detail["sections"]:
            if section.get("title") != title or column not in section.get("columns", []):
                continue
            i = section["columns"].index(column)
            for row in section["rows"]:
                if title == T("@CLUSTER_TITLE@ 近期失败") and column == "状态说明" and len(row) > 2 and row[2] == "ENDED":
                    row[i] = _unverified_ended_note(int(row[4]))
                    continue
                row[i] = None
    for title, keep in PRE_CAP_STEPS:
        if not over():
            return
        for section in detail["sections"]:
            if section.get("title") != title or len(section["rows"]) <= keep:
                continue
            if title == T("@CLUSTER_TITLE@ 近期失败"):
                section["rows"] = _cap_fail_rows(section["rows"], keep)
            elif title == "作业清单":
                section["rows"] = _cap_job_rows(section["rows"], keep)
            else:
                del section["rows"][keep:]
    for title, column in LAST_CLEAR_STEPS:
        if not over():
            return
        for section in detail["sections"]:
            if section.get("title") != title or column not in section.get("columns", []):
                continue
            i = section["columns"].index(column)
            for row in section["rows"]:
                if title == T("@CLUSTER_TITLE@ 近期失败") and column == "状态说明" and len(row) > 2 and row[2] == "ENDED":
                    row[i] = _unverified_ended_note(int(row[4]))
                    continue
                row[i] = None
    for title, keep in ROW_CAP_STEPS:
        if not over():
            return
        for section in detail["sections"]:
            if section.get("title") != title or len(section["rows"]) <= keep:
                continue
            if title == T("@CLUSTER_TITLE@ 近期失败"):
                section["rows"] = _cap_fail_rows(section["rows"], keep)
            elif title == "作业清单":
                section["rows"] = _cap_job_rows(section["rows"], keep)
            else:
                del section["rows"][keep:]


HERDR_STATES = {"WORKING", "IDLE", "UNKNOWN"}


def validate_herdr(groups):
    """herdr agent groups (herdr_groups.py): optional, at most 8 groups of at most 16 rows. Row = [name, model, ctx_pct,
    used, limit, state, seconds, attention]."""
    if not isinstance(groups, list) or len(groups) > 8:
        raise ValueError("invalid herdr groups")
    labels = set()
    def text(value, limit, optional=True):
        if value is None and optional:
            return
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError("invalid herdr text")
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"group", "ws", "model", "rows"}:
            raise ValueError("invalid herdr group fields")
        text(group["group"], 40, False)
        text(group["ws"], 40, False)
        text(group["model"], 60)
        if group["group"] in labels or not isinstance(group["rows"], list) or len(group["rows"]) > 16:
            raise ValueError("invalid herdr group")
        labels.add(group["group"])
        names = set()
        for row in group["rows"]:
            if not isinstance(row, list) or len(row) != 8:
                raise ValueError("invalid herdr row")
            name, model, pct, used, limit, state, seconds, attention = row
            text(name, 40, False)
            if name in names or state not in HERDR_STATES:
                raise ValueError("invalid herdr row identity/state")
            names.add(name)
            text(model, 60)
            text(used, 12)
            text(limit, 12)
            text(attention, 80)
            if pct is not None and (type(pct) != int or not 0 <= pct <= 100):
                raise ValueError("invalid herdr context")
            if type(seconds) != int or seconds < 0:
                raise ValueError("invalid herdr duration")


def validate_detail(data):
    """Validate the field allowlist and completeness before publication."""
    if not isinstance(data, dict) or set(data) - {"herdr"} != {"sections", "windows", "observed_at"}:
        raise ValueError("invalid projection fields")
    if "herdr" in data:
        validate_herdr(data["herdr"])
    timestamp = data["observed_at"]
    instant = dt.datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    if instant.strftime("%Y-%m-%dT%H:%M:%SZ") != timestamp:
        raise ValueError("noncanonical observation timestamp")

    def scalar(value):
        return value is None or isinstance(value, str) or type(value) in (int, float) and math.isfinite(value)

    if not isinstance(data["sections"], list):
        raise ValueError("invalid section inventory")
    found = set()
    for part in data["sections"]:
        if not isinstance(part, dict) or set(part) != {"group", "title", "columns", "rows", "note"}:
            raise ValueError("invalid section fields")
        title = part["title"]
        if title in found or title not in SECTION_SPECS:
            raise ValueError("invalid section title")
        found.add(title)
        group, columns, _ = SECTION_SPECS[title]
        if title == T("@CLUSTER_TITLE@ 近期失败") and part["columns"] == columns[:5]:
            columns = columns[:5]      # five-column form written before 状态说明 / 中文说明 existed
        # The explanation may have another wording (written by an older or newer collector): that never stops the page.
        if (part["group"], part["columns"]) != (group, columns) or not isinstance(part["note"], str) or len(part["note"]) > 1000:
            raise ValueError("invalid section schema")
        if not isinstance(part["rows"], list):
            raise ValueError("invalid rows")
        for row in part["rows"]:
            if not isinstance(row, list) or len(row) != len(columns) or not all(map(scalar, row)):
                raise ValueError("invalid detail row")
    required = set(SECTION_SPECS) - {T("@CLUSTER_TITLE@ GPU 汇总"), T("@CLUSTER_TITLE@ GPU 分区"), T("@CLUSTER_TITLE@ 排队前景"), T("@CLUSTER_TITLE@ 调度状态"), T("@CLUSTER_TITLE@ 近期失败"), "问题登记"}
    if not required <= found:
        raise ValueError("incomplete section inventory")
    windows = data["windows"]
    if not isinstance(windows, list) or not windows:
        raise ValueError("missing window inventory")
    names = set()
    for window in windows:
        if not isinstance(window, dict) or set(window) != set(WINDOW_FIELDS):
            raise ValueError("invalid window fields")
        name = window["window"]
        if not isinstance(name, str) or not name.strip() or name in names or window["state"] not in STATES:
            raise ValueError("missing or conflicting window identity/state")
        names.add(name)
        for field, value in window.items():
            if field == "idle_seconds":
                if value is not None and (type(value) != int or value < 0):
                    raise ValueError("invalid idle duration")
            elif value is not None and not isinstance(value, str):
                raise ValueError("invalid window attribute")
    return instant


def write_projection(destination, legacy_text, snapshot):
    """Replace the owner-only web projection after a complete observation."""
    encoded = append_detail(legacy_text, snapshot, destination.parent / "WEB_IDLE_OBS.json")
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=destination.parent, prefix=".boardweb.", delete=False
    ) as output:
        try:
            output.write(encoded)
            output.flush()
            output.close()
            os.replace(output.name, destination)
        finally:
            try:
                os.unlink(output.name)
            except FileNotFoundError:
                pass
