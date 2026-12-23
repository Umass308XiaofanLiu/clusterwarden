"""herdr agent groups for the web board's 窗口 card.

The agents run inside one herdr session (herdr.session) with one workspace per tool (herdr.groups). This module
reads that session READ-ONLY and returns one compact record per workspace:

    {"group": "Claude", "ws": "<workspace>", "model": <model most rows share or None>,
     "rows": [[name, model, ctx_pct, used, limit, state, seconds, attention], ...]}

- name, state and attention come from herdr's own agent list (`api snapshot`).
- model and context come from the bottom of each pane (`pane read`, the status line every tool draws);
  a row's model is None when it equals the group model, to keep the payload small.
- seconds = how long the agent has been in its current state. herdr gives no timestamps, only a
  state_change_seq, so this pass remembers when it first saw each (state, seq, session) in an
  owner-only file next to WEB_IDLE_OBS.json. The first sighting counts from that moment.

Never attaches, resizes, focuses or sends anything to a pane. Any failure returns [] and the
board shows no herdr groups (the rest of the board is unaffected).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from settings import HERDR_GROUPS, HERDR_SESSION

SESSION = HERDR_SESSION
GROUPS = HERDR_GROUPS
STATE_MAP = {"working": "WORKING", "busy": "WORKING", "running": "WORKING",
             "idle": "IDLE", "done": "IDLE", "blocked": "IDLE", "error": "IDLE", "unknown": "UNKNOWN"}
ATTENTION = {"blocked": "等待确认（herdr 报告 blocked）", "error": "出错（herdr 报告 error）"}
BUSY_MARKS = ("esc to interrupt", "esc to cancel", "esc interrupt", "Working (")
SNAPSHOT_TIMEOUT = 10
READ_TIMEOUT = 8
TOKEN = r"[\d.]+[kKM]"
EFFORT = r"(?:minimal|low|medium|high|xhigh|max|ultra)"

CLAUDE_MODEL = re.compile(r"\[([A-Za-z][^\]│·]*?)\s*·\s*(" + EFFORT + r")\]")
CLAUDE_CTX = re.compile(r"Context\s+(\d+)%\s*\((" + TOKEN + r")/(" + TOKEN + r")\)")
# "Context 22% used" may wrap after the percent when the pane is narrow (Codex wraps its own status line).
CODEX_LINE = re.compile(r"^\s*(\S.*?)\s+·\s+\S+(?:\s\S+)?\s+·\s+Context\s+(\d+)%(?!\s*left)")
CODEX_LEFT = re.compile(r"^\s*(\S.*?)\s+·.*?(\d+)%\s+context\s+left")
AGY_LINE = re.compile(r"^\s*\S+\s*·\s*(.+?)\s*·\s*(" + EFFORT + r")\s*│.*?(?:上下文|[Cc]ontext)\s*(\d+)%"
                      r"(?:\s*\((" + TOKEN + r")(?:/(" + TOKEN + r"))?)?")
OPENCODE_MODEL = re.compile(r"(?:Build|Plan)\s*·\s*([^,…·]+)")
OPENCODE_CTX = re.compile(r"(" + TOKEN + r")\s+\((\d+)%\)\s*$")


def _herdr():
    return shutil.which("herdr") or os.path.expanduser("~/.local/bin/herdr")


def _run(args, timeout):
    p = subprocess.run([_herdr(), "--session", SESSION, *args], capture_output=True, text=True,
                       timeout=timeout, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise RuntimeError("herdr exit %d" % p.returncode)
    return p.stdout


def snapshot():
    return json.loads(_run(["api", "snapshot"], SNAPSHOT_TIMEOUT))["result"]["snapshot"]


def read_pane(pane_id):
    try:
        return _run(["pane", "read", pane_id, "--source", "recent-unwrapped", "--lines", "40"], READ_TIMEOUT)
    except Exception:
        return ""


def _tok(text):
    return text.replace("K", "k") if text else None


def parse_footer(agent, text):
    """(model, ctx_pct, used, limit, busy_on_screen) from the bottom of one pane."""
    lines = [ln for ln in text.splitlines() if ln.strip()][-16:]
    model = pct = used = limit = None
    for ln in lines:
        if agent == "claude":
            m = CLAUDE_MODEL.search(ln)
            if m:
                model = m.group(1).strip() + " " + m.group(2)
            m = CLAUDE_CTX.search(ln)
            if m:
                pct, used, limit = int(m.group(1)), _tok(m.group(2)), _tok(m.group(3))
        elif agent == "codex":
            m = CODEX_LINE.search(ln)
            if m:
                model, pct = m.group(1).strip(), int(m.group(2))
            else:
                m = CODEX_LEFT.search(ln)
                if m:
                    model, pct = m.group(1).strip(), 100 - int(m.group(2))
        elif agent == "agy":
            m = AGY_LINE.search(ln)
            if m:
                model, pct = m.group(1).strip() + " " + m.group(2), int(m.group(3))
                used, limit = _tok(m.group(4)), _tok(m.group(5))
        elif agent == "opencode":
            m = OPENCODE_MODEL.search(ln)
            if m:
                model = m.group(1).strip().split(" ")[0]
            m = OPENCODE_CTX.search(ln)
            if m:
                used, pct = _tok(m.group(1)), int(m.group(2))
    busy = any(mark in ln for ln in lines for mark in BUSY_MARKS)
    if pct is not None and not 0 <= pct <= 100:
        pct = None
    return (model[:60] if model else None), pct, used, limit, busy


def _load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path, data):
    try:
        fd, tmp = tempfile.mkstemp(prefix=".herdrobs.", dir=os.path.dirname(path))
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        pass


def build(snap, screens, seen, now):
    """Pure part: snapshot + pane texts + remembered state -> (groups, new_seen)."""
    labels = {w["workspace_id"]: w["label"] for w in snap.get("workspaces", [])}
    by_ws = {}
    for a in snap.get("agents", []):
        by_ws.setdefault(labels.get(a.get("workspace_id")), []).append(a)
    groups, new_seen = [], {}
    for ws, label in GROUPS:
        agents = by_ws.get(ws) or []
        if not agents:
            continue
        rows = []
        for a in agents:
            name = str(a.get("name") or a.get("pane_id") or "?")[:40]
            status = str(a.get("agent_status") or "unknown")
            model, pct, used, limit, busy = parse_footer(a.get("agent"), screens.get(a.get("pane_id"), ""))
            state = STATE_MAP.get(status, "UNKNOWN")
            if state == "UNKNOWN" and busy:
                state = "WORKING"
            sess = (a.get("agent_session") or {}).get("value") or ""
            key = "%s|%s|%s" % (state, a.get("state_change_seq"), sess)
            pane = str(a.get("pane_id"))
            prev = seen.get(pane) if isinstance(seen.get(pane), dict) else {}
            since = prev.get("since") if prev.get("k") == key and isinstance(prev.get("since"), (int, float)) else now
            new_seen[pane] = {"k": key, "since": since}
            rows.append([name, model, pct, used, limit, state, max(0, int(now - since)), ATTENTION.get(status)])
        rows.sort(key=lambda r: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", r[0])])
        models = [r[1] for r in rows if r[1]]
        common = max(set(models), key=models.count) if models else None
        for r in rows:
            if r[1] == common:
                r[1] = None
        groups.append({"group": label, "ws": ws, "model": common, "rows": rows[:16]})
    return groups, new_seen


def collect(state_path=None):
    try:
        snap = snapshot()
        wanted = {ws for ws, _ in GROUPS}
        labels = {w["workspace_id"]: w["label"] for w in snap.get("workspaces", [])}
        panes = [a["pane_id"] for a in snap.get("agents", [])
                 if labels.get(a.get("workspace_id")) in wanted and a.get("pane_id")]
        with ThreadPoolExecutor(max_workers=8) as pool:
            screens = dict(zip(panes, pool.map(read_pane, panes)))
        seen = _load(state_path) if state_path else {}
        groups, new_seen = build(snap, screens, seen, time.time())
        if state_path:
            _save(state_path, new_seen)
        return groups
    except Exception:
        return []


if __name__ == "__main__":
    print(json.dumps(collect(), ensure_ascii=False, indent=1))
