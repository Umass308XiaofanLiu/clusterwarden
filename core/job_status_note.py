"""Job status notes ("状态说明"): one short Chinese line per job, computed by program.

Pure functions, no I/O, no scheduler or ssh calls. Used by board_detail.py (the web projection, refreshed on
every board pass) and meant to be wrapped by the board MCP server.

    status_notes(jobs, now, state=None) -> {"notes": {key: str}, "details": {key: dict}, "state": dict}
    status_note(job, now, prev=None)    -> {"text": str, "kind": str, "flag": str, "track": dict|None}
    group_note(results)                 -> str      one line for several merged rows (array elements)

INPUT  jobs: list of job records (plain dicts; unknown or missing fields mean "not known", never an error)
    key         str   unique id of the job, e.g. "server:1234", "cluster:1234_4"   (required)
    track_key   str   optional: key under which the job's progress is kept in `state` (default key); an ended job
                      gets the key of its running time here, so "last known progress" is found
    platform    str   "the cluster" | "the server" | "the WSL host" | "the control machine"
    id, name    str
    state       str   RUNNING, COMPLETING, PENDING, one of FAILED CANCELLED TIMEOUT OUT_OF_MEMORY PREEMPTED NODE_FAIL
                      (ended), ENDED (ended, outcome not verified), PROCESS (a local process that is not a scheduler
                      job), LEFTOVER (a core registration without any process or job)
    elapsed_s   number|None  seconds run (a pending job: seconds waited)
    limit_s     number|None  time limit in seconds, None = no limit / unknown
    scheduler   bool  True when the job belongs to a scheduler (a progress file is then possible)
    pfile       dict|None   parsed progress file: done, total (None while unknown), unit, stage, state
                            (running|finished|failed), age (seconds since updated_at), phase [no, count]
    progress_text str|None, progress_eta None|int|"~int"|str   what the board itself shows for progress / remaining
    array       dict|None   board's array count: done, total, running, pending, over
    wait_text   str|None    why a pending job waits
    ended       dict|None   ended jobs only: exit (Slurm "code:signal" text), ended_at (epoch), limit_s, reqmem,
                            cancelled_by ("self" | "<uid>" | None), verified (bool), partition, note
    n           int   number of elements the row stands for (default 1)
    state (the second argument) is the dict returned by the previous call ({} the first time); it carries each running
    job's last progress between board passes, so "advancing" and "last known progress" can be told.
    now         epoch seconds.

OUTPUT notes[key]  one line, at most NOTE_MAX (60) characters, Chinese, factual. Unknown facts are written as
                   "原因未记录" (reason) or left out; nothing is guessed.
       details[key] {"kind": running|pending|ended|registration|process, "flag": advancing|stuck|stale|no_progress|
                     waiting|phase_change|ended|..., "text": same line}
       state       new state, to be passed to the next call (pruned after 48 h, JSON-serialisable).
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
NOTE_MAX = 60
STALE_S = 1800            # same as the board: a progress file older than this counts as not updated
STUCK_S = 1800            # no increase of "done" for this long while the file is fresh
PHASE_NOTE_S = 3600       # how long a new phase is mentioned
STATE_KEEP_S = 48 * 3600
ENDED_STATES = ("FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "PREEMPTED", "NODE_FAIL")
STATE_ZH = {"FAILED": "失败", "CANCELLED": "取消", "TIMEOUT": "超时", "OUT_OF_MEMORY": "内存不足",
            "PREEMPTED": "被抢占", "NODE_FAIL": "节点故障"}
UNIT_ZH = {"slot": "时隙", "update": "次更新", "episode": "集", "evaluation": "次评估", "round": "轮",
           "seed": "个种子", "cell": "格"}


# ---------------------------------------------------------------- small helpers

def parse_clock(value):
    """Slurm duration ([D-]HH:MM:SS, MM:SS) or seconds as seconds; None for UNLIMITED/unreadable."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text or not re.fullmatch(r"(?:\d+-)?(?:\d+:){1,2}\d+(?:\.\d+)?", text):
        return None
    days, _, rest = text.rpartition("-")
    parts = [float(x) for x in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0.0)
    return (int(days) if days else 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def fmt_dur(sec):
    sec = int(max(0, sec))
    if sec < 90:
        return "%d 秒" % sec
    if sec < 5400:
        return "%d 分钟" % round(sec / 60)
    if sec < 2 * 86400:
        h, m = divmod(sec // 60, 60)
        return "%d 小时 %d 分钟" % (h, m) if m else "%d 小时" % h
    d, rest = divmod(sec, 86400)
    return "%d 天 %d 小时" % (d, rest // 3600)


def fmt_ago(sec):
    return "刚刚" if sec < 60 else fmt_dur(sec) + "前"


def fmt_clock(epoch, now):
    when = datetime.fromtimestamp(epoch, ET)
    today = datetime.fromtimestamp(now, ET)
    text = when.strftime("%H:%M") if when.date() == today.date() else when.strftime("%m-%d %H:%M")
    return text + " " + when.strftime("%Z")


def _compose(parts, limit=NOTE_MAX):
    """Join parts (highest priority first) with ；, adding a part only while the line stays within limit."""
    out = ""
    for part in parts:
        if not part:
            continue
        candidate = part if not out else out + "；" + part
        if len(candidate) <= limit:
            out = candidate
        elif not out:
            out = part[:limit - 1] + "…"
    return out


def _unit(pf):
    return UNIT_ZH.get(pf.get("unit"), pf.get("unit") or "步")


# ---------------------------------------------------------------- progress tracking between passes

def _track(job, now, prev):
    """Update the per-job progress track from the current progress file; None without a usable file."""
    pf = job.get("pfile")
    if not isinstance(pf, dict) or pf.get("done") is None:
        return None
    age = pf.get("age")
    updated = now - age if isinstance(age, (int, float)) else None
    t = {"done": pf["done"], "total": pf.get("total"), "unit": pf.get("unit"), "stage": pf.get("stage"),
         "phase": list(pf["phase"]) if pf.get("phase") else None, "seen_at": now, "pf_updated_at": updated,
         "changed_at": None, "delta": None, "total_changed_at": None, "phase_changed_at": None}
    if isinstance(prev, dict) and prev.get("done") is not None:
        for key in ("changed_at", "delta", "total_changed_at", "phase_changed_at"):
            t[key] = prev.get(key)
        if t["phase"] != prev.get("phase"):
            t["phase_changed_at"] = now
            t["changed_at"], t["delta"] = now, None
        elif pf["done"] > prev["done"]:
            t["changed_at"], t["delta"] = (updated if updated is not None else now), pf["done"] - prev["done"]
        elif pf["done"] < prev["done"]:
            t["changed_at"], t["delta"] = now, None       # counter restarted
        if prev.get("total") is not None and pf.get("total") != prev.get("total"):
            t["total_changed_at"] = now
    return t


def _eta_reason(job, pf, track, now):
    """Why the board shows no remaining time, from facts the board has; None when it shows one."""
    eta = job.get("progress_eta")
    if eta not in (None, "", "?"):
        return None
    array = job.get("array")
    if array and not pf:
        if array.get("over"):
            return "在跑的已超过已结束子任务均值，估不出剩余"
        return "没有已结束子任务可参照，不给剩余时间"
    if not pf:
        text = job.get("progress_text")
        if text and text != "?":
            return "进度来自检查点记录，样本不足，不给剩余时间"
        return None
    if pf.get("total") is None:
        return "总数未定，不给剩余时间"
    if track and track.get("total_changed_at") and now - track["total_changed_at"] < PHASE_NOTE_S:
        return "进度总数在变，不给剩余时间"
    if not pf.get("done"):
        return "刚开始，样本不足，不给剩余时间"
    return "采样不足，不给剩余时间"


# ---------------------------------------------------------------- running / pending jobs

def _running(job, now, prev):
    pf = job.get("pfile") if isinstance(job.get("pfile"), dict) else None
    track = _track(job, now, prev)
    elapsed = job.get("elapsed_s")
    ran = "已运行 " + fmt_dur(elapsed) if isinstance(elapsed, (int, float)) else None
    limit = job.get("limit_s")
    near = (isinstance(elapsed, (int, float)) and limit and elapsed / limit >= 0.85
            and "已用时限 %d%%" % round(100 * elapsed / limit))
    array = job.get("array")
    if pf:
        age = pf.get("age")
        state = pf.get("state")
        eta_reason = _eta_reason(job, pf, track, now)
        if state == "finished":
            text = _compose(["进度文件标记已完成，作业尚未退出", "文件 %s更新" % fmt_ago(age) if age is not None else None, near])
            return text, "running", "finished", track
        if state == "failed":
            text = _compose(["进度文件标记为失败，作业仍在运行", "文件 %s更新" % fmt_ago(age) if age is not None else None, near])
            return text, "running", "failed", track
        if age is None:
            return _compose(["进度文件没有更新时间", eta_reason, near]), "running", "no_progress", track
        if age > STALE_S:
            counted = "%s/%s" % (pf["done"], pf["total"]) if pf.get("total") is not None else "%s" % pf["done"]
            text = _compose(["进度文件 %s未更新（%s，%s）" % (fmt_dur(age), fmt_clock(now - age, now), counted),
                             "剩余时间不可靠", near, ran])
            return text, "running", "stale", track
        parts = []
        flag = "waiting_sample"
        if track and track.get("phase_changed_at") and now - track["phase_changed_at"] < PHASE_NOTE_S and pf.get("phase"):
            parts.append("进入第 %d/%d 阶段，进度重新计数" % tuple(pf["phase"]))
            flag = "phase_change"
        changed = track.get("changed_at") if track else None
        if changed is not None and now - changed <= STUCK_S:
            delta = track.get("delta")
            parts.append("推进中" + ("：上次 +%s %s（%s）" % (delta, _unit(pf), fmt_ago(now - changed)) if delta else ""))
            flag = flag if flag == "phase_change" else "advancing"
        elif changed is not None:
            parts.append("已 %s无进度增加" % fmt_dur(now - changed))
            flag = "stuck"
        else:
            parts.append("刚开始跟踪，尚无前次读数对比")
        parts.append("进度文件 %s更新" % fmt_ago(age))
        parts.append(eta_reason)
        parts.append(near)
        return _compose(parts), "running", flag, track
    # no usable progress file
    if not job.get("scheduler", True) or job.get("state") == "PROCESS":
        return _compose(["未写进度文件（不是排队系统作业），无进度与剩余时间", ran]), "process", "no_progress", None
    if array:
        text = "数组 %s/%s 个子任务已结束，%s 在跑" % (array.get("done"), array.get("total"), array.get("running"))
        return _compose([text, _eta_reason(job, None, None, now), near]), "running", "array", None
    reason = _eta_reason(job, None, None, now)
    if reason:
        return _compose(["未写进度文件", reason, ran, near]), "running", "no_progress", None
    return _compose(["未写进度文件，无进度与剩余时间", ran, near]), "running", "no_progress", None


def _pending(job, now):
    waited = job.get("elapsed_s")
    parts = ["排队中" + ("，已等 " + fmt_dur(waited) if isinstance(waited, (int, float)) else "")]
    wait = job.get("wait_text")
    parts.append(("原因：" + str(wait)) if wait else "等待原因未记录")
    return _compose(parts), "pending", "waiting", None


# ---------------------------------------------------------------- ended jobs

def _exit_parts(code):
    """'1:0' -> (1, 0); None when unreadable."""
    m = re.fullmatch(r"\s*(\d+)(?::(\d+))?\s*", str(code or ""))
    return (int(m[1]), int(m[2] or 0)) if m else None


def ended_reason(job):
    """The reason part of an ended job's note, from what the scheduler recorded; "原因未记录" when it recorded none."""
    state = job.get("state")
    ended = job.get("ended") or {}
    exit_parts = _exit_parts(ended.get("exit"))
    limit = ended.get("limit_s") if ended.get("limit_s") is not None else job.get("limit_s")
    if state == "TIMEOUT":
        return "超过时限被终止" + ("（时限 %s）" % fmt_dur(limit) if limit else "")
    if state == "OUT_OF_MEMORY":
        return "内存不足被终止" + ("（申请 %s）" % ended["reqmem"] if ended.get("reqmem") else "")
    if state == "CANCELLED":
        by = ended.get("cancelled_by")
        if by == "self":
            return "被本人取消（scancel）"
        if by:
            return "被用户 uid %s 取消" % by
        return "已取消，取消者原因未记录"
    if state == "PREEMPTED":
        return "被更高优先级作业抢占"
    if state == "NODE_FAIL":
        return "所在节点故障"
    if state == "FAILED":
        if exit_parts is None:
            return "作业失败，退出码未记录"
        code, sig = exit_parts
        return "作业失败，退出码 %d" % code + ("，被信号 %d 终止" % sig if sig else "")
    if state == "ENDED":
        return "已结束，成败未核实（本地无记账）"
    return "状态 %s，原因未记录" % state


def _ended(job, now, prev):
    ended = job.get("ended") or {}
    reason = ended_reason(job)
    elapsed = job.get("elapsed_s")
    parts = [reason]
    if ended.get("ended_at"):
        parts.append("结束 " + fmt_clock(ended["ended_at"], now))
    if isinstance(elapsed, (int, float)):
        parts.append("已运行 " + fmt_dur(elapsed))
    if isinstance(prev, dict) and prev.get("done") is not None:
        done, total = prev["done"], prev.get("total")
        when = prev.get("pf_updated_at") or prev.get("seen_at")
        parts.append("最后进度 %s%s" % ("%s/%s" % (done, total) if total is not None else done,
                                        "（%s）" % fmt_clock(when, now) if when else ""))
    else:
        parts.append("最后进度未记录")
    return _compose(parts), "ended", "ended", None


# ---------------------------------------------------------------- public API

def status_note(job, now, prev=None):
    """One job -> {"text", "kind", "flag", "track"}; track is the new progress track for a running job (or None)."""
    state = job.get("state")
    if state in ENDED_STATES or state == "ENDED":
        text, kind, flag, track = _ended(job, now, prev)
    elif state == "PENDING":
        text, kind, flag, track = _pending(job, now)
    elif state == "LEFTOVER":
        text, kind, flag, track = "核登记残留：未见对应进程或作业", "registration", "leftover", None
    elif state == "REGISTERED":
        text, kind, flag, track = "只有核登记，未见对应进程", "registration", "registered_only", None
    else:
        text, kind, flag, track = _running(job, now, prev)
    return {"text": text, "kind": kind, "flag": flag, "track": track}


def group_note(results):
    """One line for several rows merged into one (array elements, worker processes). results: status_note() dicts."""
    results = [r for r in results if r]
    if not results:
        return ""
    if len(results) == 1:
        return results[0]["text"]
    n = len(results)
    kinds = Counter(r["kind"] for r in results)
    if kinds.get("ended") == n:
        reasons = Counter(r["text"].split("；")[0] for r in results)
        top = "、".join("%s×%d" % (text, c) if len(reasons) > 1 else text for text, c in reasons.most_common(2))
        return _compose(["共 %d 个：%s" % (n, top)])
    flags = Counter(r["flag"] for r in results if r["kind"] in ("running", "process"))
    pend = kinds.get("pending", 0)
    parts = []
    if flags:
        names = (("advancing", "推进中"), ("phase_change", "刚换阶段"), ("waiting_sample", "刚开始跟踪"),
                 ("stuck", "超 30 分钟无增加"), ("stale", "进度文件超 30 分钟未更新"),
                 ("finished", "进度文件已完成"), ("failed", "进度文件标失败"),
                 ("no_progress", "未写进度文件"), ("array", "按数组计数"))
        parts = ["%d 个%s" % (flags[k], zh) for k, zh in names if flags.get(k)]
        parts.append("共 %d 个在跑" % sum(flags.values()))
    if pend:
        parts.append("%d 个排队" % pend)
    return _compose(["%d 个元素：" % n + "，".join(parts[:-1] if len(parts) > 1 else parts)] if parts else ["共 %d 个" % n])


def status_notes(jobs, now, state=None):
    """Notes for a list of job records (see the module docstring); returns {"notes", "details", "state"}."""
    old = (state or {}).get("jobs") or {}
    new = {k: dict(v) for k, v in old.items() if isinstance(v, dict) and now - (v.get("seen_at") or 0) < STATE_KEEP_S}
    notes, details = {}, {}
    for job in jobs:
        key = job.get("key")
        if not key:
            continue
        tk = job.get("track_key") or key
        res = status_note(job, now, old.get(tk))
        if res["track"]:
            new[tk] = res["track"]
        notes[key] = res["text"]
        details[key] = {"kind": res["kind"], "flag": res["flag"], "text": res["text"]}
    return {"notes": notes, "details": details, "state": {"jobs": new}}
