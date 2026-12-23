"""Read the tmux window list and the public task labels the agents set themselves. Terminal text stays local.

Register a short public title at task start or handoff:
    python collector.py claim --pane %10 --task 'refresh test'
Repeat a claim to renew its lease. Close it with done --pane %10 --expect TITLE.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
import unicodedata
from zoneinfo import ZoneInfo

from settings import COORDINATOR, T, TMUX_SESSION

OPTION = '@resboard_task'
SHELLS = {'sh', 'bash', 'zsh', 'fish', 'dash', 'ksh'}
FIELDS = ('window_id', 'pane_id', 'pane_pid', 'pane_dead', 'pane_active',
          'pane_current_command', '@resboard_task', 'window_name')
FORMAT = '\t'.join('#{' + key + '}' for key in FIELDS)


def tmux(*args):
    try:
        return subprocess.run(['tmux', *args], check=True, capture_output=True,
                              encoding='utf-8', errors='replace', timeout=3).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('tmux read/write failed') from exc


def roster(session):
    rows = []
    for line in tmux('list-panes', '-s', '-t', '=' + session, '-F', FORMAT).splitlines():
        parts = line.split('\t')
        if len(parts) != len(FIELDS):
            raise ValueError('malformed tmux roster')
        rows.append(dict(zip(FIELDS, parts)))
    if not rows:
        raise RuntimeError('tmux roster empty')
    return rows


def proc_info(pid):
    try:
        # Field 2 (comm) can itself contain spaces or parentheses.
        parts = Path('/proc', pid, 'stat').read_text().rsplit(')', 1)[1].split()
        return {'start_ticks': int(parts[19]), 'pgrp': int(parts[2]),
                'fg_pgrp': int(parts[5])}
    except (IndexError, OSError, ValueError):
        return {}


def incarnation(pane, info):
    if 'start_ticks' in info:
        return [pane['pane_id'], pane['pane_pid'], info['start_ticks']]
    return None


def record(pane):
    value = pane[OPTION]
    if not value or len(value) > 8192:
        return {}
    try:
        obj = json.loads(base64.b64decode(value, validate=True))
        return obj if isinstance(obj, dict) else {}
    except (ValueError, UnicodeError):
        return {}


def valid_label(value):
    return (isinstance(value, str) and 0 < len(value) <= 160
            and value == value.strip() and all(unicodedata.category(c)[0] != 'C' for c in value))


def utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec='seconds')

def registration_time(text, epoch):
    if not isinstance(text, str):
        return 0
    anchor = datetime.fromtimestamp(epoch, ZoneInfo('America/New_York'))
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%m-%d %H:%M'):
        try:
            if fmt.startswith('%Y'):
                when = datetime.strptime(text, fmt).replace(tzinfo=anchor.tzinfo)
            else:
                when = datetime.strptime(f'{anchor.year}-{text}', '%Y-'+fmt).replace(tzinfo=anchor.tzinfo)
                if when.timestamp() > anchor.timestamp()+86400:
                    when = when.replace(year=when.year-1)
            return when.timestamp()
        except ValueError:
            continue
    return 0


def update_task(session, target, title, expected, lease):
    if not re.fullmatch(r'%[0-9]+', target):
        raise ValueError('use the exact tmux pane ID, such as %10')
    if title is not None and not valid_label(title):
        raise ValueError('a public, single-line task title of 1 to 160 characters is required')
    runtime = Path('/run/user', str(os.getuid()))
    if not runtime.is_dir():
        runtime = Path(tempfile.gettempdir()) / f'board-task-{os.getuid()}'
        runtime.mkdir(mode=0o700, exist_ok=True)
        st = runtime.lstat()
        if not runtime.is_dir() or runtime.is_symlink() or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise RuntimeError('unsafe lock directory')
    fd = os.open(runtime / 'board-task.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pane = next((p for p in roster(session) if p['pane_id'] == target), None)
        if pane is None or pane['pane_dead'] == '1':
            raise ValueError('pane is not live in requested session')
        identity = incarnation(pane, proc_info(pane['pane_pid']))
        if identity is None:
            raise RuntimeError('pane identity unavailable')
        old = record(pane)
        if old.get('identity') != identity:
            old = {}
        previous = old.get('current')
        if expected is not None and previous != expected:
            raise ValueError('task changed before update')
        if title is None and not previous:
            return
        now = int(time.time())
        if previous and previous != title:
            old['previous'] = previous
            old['previous_at'] = utc(now)
        old.update(identity=identity, current=title, renewed=now, expires=now+lease)
        encoded = base64.b64encode(json.dumps(old, ensure_ascii=False).encode()).decode()
        tmux('set-option', '-p', '-t', target, OPTION, encoded)


def activity(pane, info):
    name = pane['window_name']
    cmd = pane['pane_current_command'].lower()
    if pane['pane_dead'] == '1':
        return 'EXITED'
    if name == 'resboard':
        start = tmux('display-message', '-p', '-t', pane['pane_id'], '#{pane_start_command}')
        if re.search(r'resboard_[a-zA-Z0-9_]+\.sh\b', start):
            return 'SERVICE'
    agent = (name.startswith(('claude_', 'codex_', '27b_', 'cursor_', 'gemini_'))
             or cmd in {'claude', 'codex', 'opencode', 'cursor-agent', 'agy', 'gemini'})
    if not agent:
        if cmd in SHELLS and info.get('fg_pgrp', -1) > 0:
            if info['pgrp'] != info['fg_pgrp']:
                return 'WORKING'
            # A shell script awaiting a child and an idle interactive shell can
            # both be foreground. Require a shell prompt to declare it idle.
            lines = tmux('capture-pane', '-p', '-t', pane['pane_id']).rstrip().splitlines()
            return 'IDLE' if lines and re.search(r'[$#%❯>]\s*$', lines[-1]) else 'UNKNOWN'
        return 'WORKING' if cmd and cmd not in SHELLS and info.get('fg_pgrp', -1) > 0 else 'UNKNOWN'
    screen = tmux('capture-pane', '-p', '-t', pane['pane_id'])
    lines = [s.strip() for s in screen.splitlines() if s.strip()][-18:]
    footer = '\n'.join(lines)
    # Busy hints take precedence over an input widget which many agents
    # continue displaying during a turn. Require dedicated client UI markers.
    if 'codex' in cmd or name.startswith('codex_'):
        if re.search(r'^[•●]\s*[^\n]*\(\d+[^()\n]{0,42}esc to interrupt\)\s*$', footer, re.M|re.I):
            return 'WORKING'
        return 'IDLE' if any(s.startswith('›') for s in lines[-6:]) else 'UNKNOWN'
    if 'claude' in cmd or name.startswith('claude_'):
        if 'esc to interrupt' in footer.lower() and re.search(r'^[·*✶✻✽✳∗✢✦✧✼✹✴✸✷]\s*\S', footer, re.M):
            return 'WORKING'
        if 'esc to interrupt' in footer.lower():
            return 'UNKNOWN'
        return 'IDLE' if re.search(r'^❯(?:\s|$)', '\n'.join(lines[-9:]), re.M) else 'UNKNOWN'
    if 'opencode' in cmd or name.startswith('27b_'):
        last = '\n'.join(lines[-5:]).lower()
        return 'WORKING' if 'esc interrupt' in last else ('IDLE' if 'ctrl+p commands' in last else 'UNKNOWN')
    if 'cursor' in cmd or name.startswith('cursor_'):
        if re.search(r'(ctrl\+c to stop|esc to (?:cancel|interrupt))\s*$', footer, re.M|re.I):
            return 'WORKING'
        return 'IDLE' if '→ Add a follow-up' in '\n'.join(lines[-5:]) else 'UNKNOWN'
    if re.search(r'^.{0,4}(?:esc to cancel|Running command)\s*$', footer, re.M|re.I):
        return 'WORKING'
    return 'IDLE' if re.search(r'^>\s*$', '\n'.join(lines[-5:]), re.M) else 'UNKNOWN'


ATTENTION = (
    # (reason, pattern) on the bottom of an agent screen that is not working.
    # A pattern needs dialog structure (option list, cancel hint or a status
    # glyph at the line start), so ordinary transcript prose does not match.
    ('额度用完', re.compile(r'^\W{0,3}\s*(?:You.ve hit your (?:usage )?limit|.*usage limit reached'
                           r'|Claude usage limit|.*(?:quota exceeded|rate limit exceeded))', re.I | re.M)),
    ('等待选择模型', re.compile(r'keep current model', re.I)),
    ('等待确认', re.compile(r'(?:^\W{0,3}\s*(?:1\.\s*(?:Yes|Allow|Approve|Run)\b|Allow once|Allow always)'
                           r'|Would you like to (?:run|make|apply)|Do you want to (?:proceed|make|create|allow|run)'
                           r'|Permission required|Waiting for (?:user )?(?:confirmation|approval)'
                           r'|Allow execution|Apply this change\?|Run this command\?)', re.I | re.M)),
)


def composer_visible(name, cmd, lines):
    """The tool's normal input box is on screen (a numbered option list under
    the prompt glyph is a dialog, not the input box)."""
    tail = lambda n: '\n'.join(lines[-n:])
    if 'codex' in cmd or name.startswith('codex_'):
        return bool(re.search(r'^\s*›(?!\s*\d+\.)', tail(7), re.M))
    if 'claude' in cmd or name.startswith('claude_'):
        return bool(re.search(r'^\s*❯(?!\s*\d+\.)', tail(10), re.M))
    if 'opencode' in cmd or name.startswith('27b_'):
        return 'ctrl+p commands' in tail(5).lower()
    if 'cursor' in cmd or name.startswith('cursor_'):
        return '→ Add a follow-up' in tail(7)
    return bool(re.search(r'^\s*>(?!\s*\d+\.)(?:\s|$)', tail(7), re.M))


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


def screen_check(pane):
    """Signature of the agent transcript (bottom 8 non-empty lines, composer and
    status bar, removed; digits masked so clocks and counters do not count)
    and the dialog that blocks the agent, if any."""
    screen = tmux('capture-pane', '-p', '-t', pane['pane_id'])
    lines = [s.rstrip() for s in screen.splitlines() if s.strip()]
    body = '\n'.join(drop_auto_notes(lines)[:-8])
    # "r2:" marks the signature rule; a signature from an older rule is not compared.
    sig = 'r2:' + hashlib.sha256(re.sub(r'\d', '#', body).encode('utf-8', 'replace')).hexdigest()[:16]
    bottom = '\n'.join(s.strip() for s in lines[-14:])
    attention = None
    for reason, pattern in ATTENTION:
        m = pattern.search(bottom)
        if m:
            attention = reason
            again = re.search(r'try again (?:at|in) ([^.\n]{1,24})|resets? (?:at |in )?([^.\n·]{1,24})', bottom, re.I)
            if reason == '额度用完' and again:
                attention += '（提示 ' + (again[1] or again[2]).strip() + ' 后再试）'
            break
    composer = composer_visible(pane['window_name'], pane['pane_current_command'].lower(), lines)
    return sig, attention, composer


# ---- Working / idle from each agent's own session record (exact, no screen guessing) ----
HOME = Path.home()
OPENCODE_DB = HOME / '.local/share/opencode/opencode.db'
_opencode_cache = {}


def descendants(pid, depth=3):
    """The pane's process and its descendants (agent CLIs run under a wrapper)."""
    out, level = [pid], [pid]
    for _ in range(depth):
        nxt = []
        for p in level:
            try:
                kids = Path(f'/proc/{p}/task/{p}/children').read_text().split()
            except OSError:
                kids = []
            nxt += [int(k) for k in kids if k.isdigit()]
        out += nxt
        level = nxt
    return out


def claude_log_state(pane, pids):
    """Claude Code keeps ~/.claude/sessions/<pid>.json with status busy/idle/shell
    and the time that status started."""
    for pid in pids:
        path = HOME / '.claude/sessions' / f'{pid}.json'
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        status, since = data.get('status'), data.get('statusUpdatedAt')
        if data.get('pid') != pid or status not in ('busy', 'idle', 'shell') or not isinstance(since, (int, float)):
            continue
        return ('IDLE' if status == 'idle' else 'WORKING', since / 1000, 'Claude 会话状态文件')
    return None


def codex_log_state(pane, pids):
    """Codex appends task_started / task_complete / turn_aborted to the rollout
    file the process holds open; the last one of them is the current state."""
    files = set()
    for pid in pids:
        try:
            for fd in os.listdir(f'/proc/{pid}/fd'):
                try:
                    target = os.readlink(f'/proc/{pid}/fd/{fd}')
                except OSError:
                    continue
                if '/.codex/sessions/' in target and target.endswith('.jsonl'):
                    files.add(target)
        except OSError:
            continue
        # "codex resume --remote ... <session id>" holds no file itself: find it by id.
        try:
            args = Path(f'/proc/{pid}/cmdline').read_bytes().decode('utf-8', 'replace')
        except OSError:
            continue
        if 'resume' in args:
            for sid in re.findall(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', args):
                files.update(str(p) for p in (HOME / '.codex/sessions').glob(f'*/*/*/rollout-*{sid}*.jsonl'))
    best = None
    for name in files:
        try:
            size = os.path.getsize(name)
            with open(name, 'rb') as f:
                for chunk in (1 << 18, 1 << 22):
                    f.seek(max(0, size - chunk))
                    tail = f.read().decode('utf-8', 'replace')
                    hits = re.findall(r'\{"timestamp":"([^"]+)"[^\n]*?"payload":\{"type":"(task_started|task_complete|turn_aborted)"', tail)
                    if hits or size <= chunk:
                        break
        except OSError:
            continue
        if hits:
            stamp, kind = hits[-1]
            when = datetime.fromisoformat(stamp.replace('Z', '+00:00')).timestamp()
            if best is None or when > best[1]:
                best = ('WORKING' if kind == 'task_started' else 'IDLE', when, 'Codex 会话日志')
    return best


def opencode_states():
    """Latest top-level session per model alias in opencode's SQLite store:
    an assistant message with time.completed means idle since then."""
    import sqlite3
    states = {}
    try:
        db = sqlite3.connect(f'file:{OPENCODE_DB}?mode=ro', uri=True, timeout=3)
        try:
            sessions = db.execute('select id from session where parent_id is null '
                                  'order by time_updated desc limit 80').fetchall()
            for (sid,) in sessions:
                row = db.execute('select data, time_created from message where session_id=? '
                                 'order by time_created desc limit 1', (sid,)).fetchone()
                if not row:
                    continue
                data = json.loads(row[0])
                model = data.get('modelID') or (data.get('model') or {}).get('modelID')
                provider = data.get('providerID') or (data.get('model') or {}).get('providerID')
                key = f'{provider}/{model}'
                if not model or key in states:
                    continue
                done = (data.get('time') or {}).get('completed')
                if data.get('role') == 'assistant' and done:
                    states[key] = ('IDLE', done / 1000, 'opencode 会话记录')
                else:
                    states[key] = ('WORKING', row[1] / 1000, 'opencode 会话记录')
        finally:
            db.close()
    except Exception:
        return {}
    return states


def opencode_db_state(pids, now):
    """OpenCode 2.x keeps its sessions in OPENCODE_DB (table session_v2, read only; the credential
    tables are never read). The window works while the main session or any sub-agent session became
    busy after it last became idle; the duration starts at the earliest such busy start. Otherwise it
    is idle since the last session went idle. A busy session not updated for 20 minutes is ignored."""
    import sqlite3
    for pid in pids:
        try:
            env = dict(i.split('=', 1) for i in Path(f'/proc/{pid}/environ').read_bytes().decode('utf-8', 'replace').split('\0') if '=' in i)
        except OSError:
            continue
        db = env.get('OPENCODE_DB')
        if not db or not Path(db).is_file():
            continue
        con = sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=2)
        try:
            rows = con.execute('select time_busy, time_idle, time_updated from session_v2 '
                               'where time_archived is null and time_updated > ?', ((now - 2 * 86400) * 1000,)).fetchall()
        finally:
            con.close()
        busy = [b for b, i, u in rows if b and (i is None or b > i) and u and u > (now - 1200) * 1000]
        if busy:
            return 'WORKING', min(busy) / 1000, 'OpenCode 会话记录'
        idle = [i for b, i, u in rows if i]
        if idle:
            return 'IDLE', max(idle) / 1000, 'OpenCode 会话记录'
    return None


def opencode_log_state(pane, pids, now):
    try:
        got = opencode_db_state(pids, now)
    except Exception:
        got = None
    if got:
        return got
    cached = _opencode_cache.get('at')
    if cached != now:
        _opencode_cache.clear()
        _opencode_cache.update(at=now, states=opencode_states())
    for pid in pids:
        try:
            args = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        args = [a.decode('utf-8', 'replace') for a in args]
        if not any(a.endswith('opencode') for a in args[:1]):
            continue
        model = next((args[i + 1] for i, a in enumerate(args[:-1]) if a in ('-m', '--model')), None)
        if model:
            return _opencode_cache['states'].get(model)
    return None


HOOK_DIR = HOME / '.local/state/agent-state'
HOOK_MARK = {'claude': 'claude', 'codex': 'codex', 'opencode': 'opencode', 'cursor': 'cursor-agent', 'agy': 'agy'}
_btime = []


def start_epoch(pid):
    if not _btime:
        _btime.append(next(int(l.split()[1]) for l in Path('/proc/stat').read_text().splitlines() if l.startswith('btime ')))
    ticks = proc_info(str(pid)).get('start_ticks')
    return None if ticks is None else _btime[0] + ticks / os.sysconf('SC_CLK_TCK')


def hook_state(pane, pids, tool):
    """(state, since, record) written by ~/.local/bin/agent-state-hook, which every
    agent CLI calls from its lifecycle hooks. A record counts only when a lifecycle
    hook fired after the agent now running in the pane was started."""
    try:
        rec = json.loads((HOOK_DIR / ('pane-%s.json' % pane['pane_id'].lstrip('%'))).read_text())
    except (OSError, ValueError):
        return None
    mark, starts = HOOK_MARK[tool], []
    for pid in pids:
        try:
            argv = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')[:2]
        except OSError:
            continue
        if any(mark in a.decode(errors='replace').rsplit('/', 1)[-1] for a in argv):
            t = start_epoch(pid)
            if t is not None:
                starts.append(t)
    life, work, since = rec.get('lifecycle_ts'), rec.get('work_ts'), rec.get('since')
    # Trusted only once this agent run has reported a real hook event and at least
    # one start of work, so a tool whose start event never fires cannot look idle.
    if (rec.get('tool') != tool or rec.get('state') not in ('WORKING', 'IDLE') or not starts
            or not all(isinstance(v, (int, float)) for v in (life, work, since))
            or min(life, work) < min(starts) - 1):
        return None
    return rec['state'], since, rec


def agy_child_starts(pids):
    """Start epochs of the live processes that an agy process itself started (its
    own children: shell commands, test runs). agy keeps no long-lived children of
    its own while it has nothing running."""
    starts = []
    for pid in pids:
        try:
            argv = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')[:2]
            if not any(a.decode(errors='replace').rsplit('/', 1)[-1] == 'agy' for a in argv):
                continue
            # agy forks from many of its threads; each thread lists its own children.
            kids = [k for t in Path(f'/proc/{pid}/task').iterdir()
                    for k in (t / 'children').read_text().split()]
        except OSError:
            continue
        for kid in kids:
            t = start_epoch(kid) if kid.isdigit() else None
            if t is not None:
                starts.append(t)
    return starts


def log_state(pane, now):
    """(state, since, source). First choice: the lifecycle-hook record. Until a
    window has been restarted with its hooks, the agent's own session record
    (Claude, Codex, opencode); None leaves the screen rules (agy, Cursor)."""
    if not pane['pane_pid'].isdigit() or pane['pane_dead'] == '1':
        return None
    name, cmd = pane['window_name'], pane['pane_current_command'].lower()
    pids = descendants(int(pane['pane_pid']))
    if 'claude' in cmd or name.startswith('claude_'):
        tool, fallback = 'claude', lambda: claude_log_state(pane, pids)
    elif 'codex' in cmd or name.startswith('codex_'):
        tool, fallback = 'codex', lambda: codex_log_state(pane, pids)
    elif 'opencode' in cmd or name.startswith(('27b_', 'mm_', 'opencode_')):
        tool, fallback = 'opencode', lambda: opencode_log_state(pane, pids, now)
    elif 'cursor' in cmd or name.startswith('cursor_'):
        tool, fallback = 'cursor', lambda: None
    elif 'agy' in cmd or name.startswith('gemini_'):
        tool, fallback = 'agy', lambda: None
    else:
        return None
    hooked = hook_state(pane, pids, tool)
    if not hooked:
        return fallback()
    state, since, rec = hooked
    if tool == 'agy' and state == 'IDLE':
        # agy fires Stop at the end of every model turn, also while the commands and
        # helper runs it started in the background (tests, jobs) are still running; a
        # new turn begins only when one of them reports back. Live child processes of
        # the agy process therefore mean the window is working, not idle.
        child_starts = agy_child_starts(pids)
        if child_starts:
            return 'WORKING', min(child_starts), '工具钩子 + agy 后台命令'
    if tool == 'codex' and state == 'WORKING':
        # Codex fires no Stop hook when a turn ends on a usage-limit error; its own
        # session log then records task_complete after the hook's last event.
        own = codex_log_state(pane, pids)
        if own and own[0] == 'IDLE' and own[1] > rec['ts']:
            return own[0], own[1], '工具钩子 + Codex 会话日志'
    if tool == 'claude':
        # Claude fires no hook when Esc interrupts a turn, and none when a turn starts
        # from a background notice; its own status file covers both cases.
        own = claude_log_state(pane, pids)
        if own and own[0] != state and own[1] > rec['ts'] + 2:
            return own[0], own[1], '工具钩子 + Claude 状态文件'
    return state, since, '工具钩子即时记录'


def sample_pane(pane, now):
    info = proc_info(pane['pane_pid']) if pane['pane_pid'].isdigit() else {}
    identity = incarnation(pane, info)
    try:
        logged = log_state(pane, now)
    except Exception:
        logged = None
    try:
        state = logged[0] if logged else activity(pane, info)
    except RuntimeError:
        state = 'UNKNOWN'
    sig = attention = composer = None
    name = pane['window_name']
    if state in ('IDLE', 'UNKNOWN') and pane['pane_dead'] != '1' and name.startswith(('claude_', 'codex_', '27b_', 'cursor_', 'gemini_')):
        try:
            sig, attention, composer = screen_check(pane)
        except RuntimeError:
            pass
        if logged:
            # The session record decides the state; the screen only shows dialogs.
            sig = composer = None
    reg = record(pane)
    current = reg.get('current')
    previous = reg.get('previous')
    previous_at = reg.get('previous_at') if isinstance(reg.get('previous_at'), str) else None
    expires = reg.get('expires')
    live = identity and reg.get('identity') == identity and isinstance(expires, int) and now < expires and state in ('WORKING','SERVICE')
    if valid_label(current) and not live:
        previous, current = current, None
        previous_at = utc(reg['renewed']) if isinstance(reg.get('renewed'), int) and 0 < reg['renewed'] <= now else None
    return {'pane_id': pane['pane_id'], 'activity': state,
            '_start_ticks': info.get('start_ticks'), '_renewed': reg.get('renewed', 0) if reg.get('identity') == identity else 0,
            'current_task': current if live and valid_label(current) else None,
            'previous_task': previous if valid_label(previous) else None,
            'previous_task_at': previous_at, '_sig': sig, '_composer': composer, 'attention': attention,
            '_log_since': logged[1] if logged else None,
            'state_source': logged[2] if logged else '屏幕比较'}


def read_dispatch(path):
    # Ignore an in-progress append without a final newline. Refuse partial
    # history if the file exceeds the bound (a later close may be missing).
    with Path(path).open('rb') as f:
        raw = f.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError('task registry is too large')
    rows = []
    for line in raw.rpartition(b'\n')[0].decode('utf-8').splitlines():
        fields = line.split('\t')
        if len(fields) >= 5 and fields[0] != 'window':
            rows.append(dict(zip(('window','task','since','owner','state'),fields[:5])))
    return rows


def observed_idle(path, session, boot, now, idle_identities, unknown=()):
    """Persist only the current run of confirmed idle observations, per incarnation."""
    path = Path(path)
    durations = {}
    mode = os.O_NOFOLLOW | os.O_CLOEXEC
    scope = [session, boot]
    if boot is None:
        return durations
    def private_file(fd):
        st = os.fstat(fd)
        return stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077
    try:
        lock_fd = os.open(str(path) + '.lock', mode | os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(lock_fd, 'r+') as lock:
            if not private_file(lock.fileno()):
                return {}
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous = {}
            try:
                fd = os.open(path, mode | os.O_RDONLY | os.O_NONBLOCK)
                with os.fdopen(fd, encoding='utf-8') as f:
                    if not private_file(f.fileno()):
                        return {}
                    previous = json.loads(f.read(512 * 1024))
            except (FileNotFoundError, ValueError, UnicodeError):
                pass
            if not isinstance(previous, dict) or previous.get('scope') != scope:
                previous = {}
            previous_time = previous.get('observed')
            if isinstance(previous_time, (int,float)) and now <= previous_time:
                # A slower concurrent collection must not overwrite newer evidence.
                return {}
            prior = previous.get('windows', {})
            recent = isinstance(previous_time,(int,float)) and now - previous_time <= 390
            windows = {}
            for win, identity in idle_identities.items():
                old = prior.get(win) if recent and isinstance(prior,dict) else None
                since = now
                if isinstance(old, dict) and old.get('identity') == identity:
                    first = old.get('since')
                    if isinstance(first, (int,float)) and 0 < first <= previous_time:
                        since = first
                windows[win] = {'identity': identity, 'since': since}
                durations[win] = int((now-since)//60)
            # An undetermined sample (e.g. a spinner frame or dialog the rules miss) keeps the
            # running clock instead of restarting it; no duration is published for it.
            for win in unknown:
                old = prior.get(win) if recent and isinstance(prior,dict) else None
                if win not in windows and isinstance(old, dict):
                    windows[win] = old
            pending = None
            try:
                with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, prefix='.'+path.name+'-',
                                                 delete=False, encoding='utf-8') as f:
                    pending = f.name
                    json.dump(dict(scope=scope, observed=now, windows=windows), f, separators=(',',':'))
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(pending, path)
                pending = None
            finally:
                if pending:
                    Path(pending).unlink(missing_ok=True)
    except OSError:
        # Publish the observed state even when its duration cannot be verified.
        return {}
    return durations


def screen_changes(grouped, idle_state_path, now):
    """An IDLE or UNKNOWN agent whose transcript changed since the previous
    collection is working (between tool calls, or its busy marker scrolled
    away). Signatures persist next to the idle-state file, one per pane."""
    if idle_state_path is None:
        return
    path = Path(idle_state_path).with_name('window_screen_web.json')
    try:
        old = json.loads(path.read_text())
        old = old if isinstance(old, dict) and 0 < now - old.get('_observed', 0) <= 390 else {}
    except (OSError, ValueError):
        old = {}
    new = {'_observed': now}
    for members in grouped.values():
        for pane, sample in members:
            sig = sample.get('_sig')
            if not sig:
                continue
            new[pane['pane_id']] = sig
            if not str(old.get(pane['pane_id']) or '').startswith('r2:'):
                continue
            if old.get(pane['pane_id']) != sig:
                sample['activity'] = 'WORKING'
                sample['attention'] = None
            elif old.get(pane['pane_id']) == sig and not sample.get('attention') and sample.get('_composer') is False:
                # Unchanged for a whole interval with no input box: some dialog
                # or screen the rules do not know is in front of the agent.
                sample['attention'] = '未识别的画面（看不到空输入框）'
    try:
        tmp = path.with_name('.' + path.name + '.tmp')
        tmp.write_text(json.dumps(new))
        os.replace(tmp, path)
    except OSError:
        pass


IDLE_CLASSES = {'A': '在等作业或别的窗口', 'B': '已交付，等下一步', 'C': '卡住或等人决定',
                'D': '还有没做完的事或未读消息', 'E': '看不出原因'}
IDLE_SOURCES = {'4B': '4B 判断', 'tasks_wait': '任务登记为 WAIT', 'rule_unread': '有未读消息',
                'rule_owed_by_' + COORDINATOR.replace('_', ''): T('在等 @COORDINATOR@ 回复')}
IDLE_ACTIONS = {'nudge': '已自动催一次', 'wake': T('已叫醒 @COORDINATOR@'), 'already_woken_this_stretch': T('已叫醒过 @COORDINATOR@'),
                'wait_nudge_gap': '催过一次，等间隔', 'would_nudge': '影子模式：本会催一次'}


def idle_reasons(board_dir, now):
    """Latest verdict of the idle watcher per window, read-only from its log; only a line younger than 12 minutes
    counts. No model call here."""
    path = Path(board_dir) / 'gate' / 'IDLE_LOG.jsonl'
    try:
        with path.open('rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 65536))
            tail = f.read().decode('utf-8', 'replace')
    except OSError:
        return {}
    for line in reversed(tail.strip().splitlines()):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get('epoch'), (int, float)):
            continue
        if not 0 <= now - entry['epoch'] <= 720:
            return {}
        reasons = {}
        for w in entry.get('windows') or []:
            cls = w.get('cls') if isinstance(w, dict) else None
            if cls not in IDLE_CLASSES or not isinstance(w.get('window'), str):
                continue
            basis = IDLE_SOURCES.get(w.get('cls_source'), '规则判断')
            probs = w.get('probs')
            if w.get('cls_source') == '4B' and isinstance(probs, dict) and isinstance(probs.get(cls), (int, float)):
                basis += '，把握 %d%%' % round(probs[cls] * 100)
            text = cls + ' ' + IDLE_CLASSES[cls] + '（' + basis + '）'
            if w.get('action') in IDLE_ACTIONS:
                text += ' · ' + IDLE_ACTIONS[w['action']]
            reasons[w['window']] = text[:160]
        return reasons
    return {}


def work_kind(row, local):
    """For a WORKING local-model window: is its model generating, or is the window waiting
    on a command (a script it started, e.g. a 50-minute tracking loop) while the model idles?
    Read from the utilisation of the window's own GPU in this same collection; None when the
    window is not a local-model lane, not WORKING, or its GPU reading is missing."""
    if row.get('activity') != 'WORKING' or not str(row.get('window_id', '')).startswith('27b_'):
        return None
    match = re.match(T(r'\s*(@SERVER@|@WSLHOST@|@CONTROL@)\s+(?:@SERVER_GPU@|(?:WSL )?GPU)[\s-]*(\d+)'), str(row.get('host') or ''), re.I)
    data = local.get(match[1].lower()) if match else None
    if not isinstance(data, dict):
        return None
    cards = data.get('gpu') or []
    # The lane number (the device number the model server sees) may differ from rocm-smi's card number; the board
    # records each card's lane from the process that runs on it.
    mapped = any('lane' in card for card in cards)
    for card in cards:
        if (card.get('lane') if mapped else str(card.get('id'))) == match[2] and isinstance(card.get('util'), int):
            return '模型在生成' if card['util'] >= 10 else '等命令中'
    return None


def collect_windows(snapshot, session=TMUX_SESSION, tasks_path=None, idle_state_path=None):
    """One row per window; an unavailable roster raises, never masquerades as empty."""
    panes = roster(session)
    now = time.time()
    grouped = {}
    priority = {'WORKING': 5, 'UNKNOWN': 4, 'SERVICE': 3, 'IDLE': 2, 'EXITED': 1}
    with ThreadPoolExecutor(max_workers=5) as pool:
        sampled = list(pool.map(sample_pane, panes, [now]*len(panes)))
    for pane, sample in zip(panes, sampled):
        grouped.setdefault(pane['window_id'], []).append((pane, sample))
    snaps = {r['name']: r for r in snapshot.get('windows', [])}
    try:
        boot = next(int(line.split()[1]) for line in Path('/proc/stat').read_text().splitlines() if line.startswith('btime '))
    except (OSError, StopIteration, ValueError):
        boot = None
    trusted = True
    if tasks_path is None:
        tasks = snapshot.get('tasks', [])
        trusted = 0 <= now - snapshot.get('epoch',0) <= 360
    else:
        try:
            tasks = read_dispatch(tasks_path)
        except (OSError, UnicodeError, ValueError):
            tasks = snapshot.get('tasks', [])
            trusted = False
    registrations = {}
    history = {}
    for r in tasks:
        stamp = registration_time(r.get('since'), snapshot.get('epoch', now))
        if r.get('task') and r['task'] != '-' and stamp and stamp >= registrations.get(r['window'], (0, {}))[0]:
            before = registrations.get(r['window'])
            if before and before[1]['task'] != r['task']:
                history[r['window']] = before
            registrations[r['window']] = (stamp, r)
        elif stamp and r.get('task') and r['task']!='-' and registrations.get(r['window'], (0,{}))[1].get('task') != r['task']:
            if stamp >= history.get(r['window'], (0,{}))[0]:
                history[r['window']] = (stamp, r)
    screen_changes(grouped, idle_state_path, now)
    result = []
    idle_identities = {}
    unknown = []
    for win, members in grouped.items():
        # A plain shell pane beside the agent CLI in an agent-named window is not the agent: it has no input box and
        # an unchanged screen, which would otherwise read as UNKNOWN / needs-action and outrank the agent's own IDLE
        # row.
        agent_named = members[0][0]['window_name'].startswith(('claude_', 'codex_', '27b_', 'cursor_', 'gemini_'))
        shell_only = lambda item: item[0]['pane_current_command'].lower() in SHELLS
        rowset = [m for m in members if not (agent_named and shell_only(m))] or members
        pane, row = max(rowset, key=lambda item:(priority[item[1]['activity']],
                       bool(item[1]['current_task']), item[0]['pane_active']=='1'))
        if row['activity'] in ('IDLE', 'WORKING') and all(sample.get('_start_ticks') is not None for _, sample in members):
            identity = sorted([p['pane_id'],p['pane_pid'],s['_start_ticks']] for p,s in members)
            # IDLE keeps its original identity so running idle clocks survive this change;
            # a WORKING run gets a distinct identity, so either state change restarts the clock.
            idle_identities[win] = identity if row['activity'] == 'IDLE' else ['WORKING'] + identity
        elif row['activity'] == 'UNKNOWN':
            unknown.append(win)
        name = pane['window_name']
        meta = snaps.get(name, {})
        reg = snapshot.get('window_registry', {}).get(name, {})
        stamp,historic = registrations.get(name, (0, {}))
        row.pop('_sig', None)
        row.pop('_composer', None)
        if row['activity'] == 'WORKING':
            row['attention'] = None
        started = row.pop('_start_ticks')
        renewed = row.pop('_renewed')
        started_at = boot + started/os.sysconf('SC_CLK_TCK') if boot and started is not None else None
        dispatch = (trusted and not row['current_task'] and len(members)==1 and row['activity']=='WORKING'
                    and started_at is not None and started_at <= stamp
                    and 0 <= now-stamp <= 15*60 and isinstance(renewed,int) and stamp>renewed
                    and valid_label(historic.get('task')) and historic.get('state','').upper().split()[:1] in (['WORKING'], ['RUNNING'], ['ACTIVE']))
        if row['activity'] == 'SERVICE' and not row['current_task']:
            row['current_task'] = 'Resource board collection'
            source = 'service'
        elif dispatch:
            row['current_task'] = historic['task']
            source = 'recent dispatch + observed work'
        else:
            source = 'pane registration' if row['current_task'] else None
        if historic.get('task') == row['current_task']:
            historic = history.get(name,(0,{}))[1]
        if not row['previous_task'] and historic.get('task') != row['current_task']:
            row['previous_task'] = historic.get('task')
            row['previous_task_at'] = historic.get('since')
        row.update(window_id=name, tmux_window_id=win, task_source=source,
                   model=meta.get('model') or reg.get('model'), host=reg.get('host') or meta.get('lane_host'),
                   effort=reg.get('effort'), context=meta.get('context'),
                   idle_minutes=None)
        result.append(row)
    if idle_state_path is not None:
        durations = observed_idle(idle_state_path, session, boot, now, idle_identities, unknown)
        for row in result:
            row['idle_minutes'] = durations.get(row['tmux_window_id'])
            since = row.get('_log_since')
            if since is not None and row['activity'] in ('IDLE', 'WORKING') and 0 <= now - since:
                row['idle_minutes'] = (now - since) / 60
        reasons = idle_reasons(Path(idle_state_path).parent, now)
        for row in result:
            if row['activity'] != 'WORKING':
                row['idle_reason'] = reasons.get(row['window_id'])
    for row in result:
        row.pop('_log_since', None)
        row['work_kind'] = work_kind(row, snapshot.get('local') or {})
    return sorted(result, key=lambda row:(row['window_id'], row['tmux_window_id']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='action', required=True)
    for name in ('claim','done'):
        p = subs.add_parser(name)
        p.add_argument('--pane', default=os.environ.get('TMUX_PANE'))
        p.add_argument('--session', default=TMUX_SESSION)
        p.add_argument('--expect', help='only change the task if this is the current title')
        if name == 'claim':
            p.add_argument('--task', required=True)
            p.add_argument('--lease-minutes', type=int, default=30)
    args = parser.parse_args()
    if not args.pane:
        parser.error('--pane is required outside tmux')
    lease = getattr(args, 'lease_minutes', 30)
    if not 1 <= lease <= 1440:
        parser.error('lease must be between 1 and 1440 minutes')
    update_task(args.session, args.pane, getattr(args, 'task', None), args.expect, lease*60)


if __name__ == '__main__':
    main()
