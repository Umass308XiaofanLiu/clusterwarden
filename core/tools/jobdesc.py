"""Job descriptions in JOB_DESC_zh.tsv.

One code path writes the file for every writer (the MCP tool write_description for the tracker agent and the CLI
jobdesc-add for the coordinator agent): same lock, same validator, same atomic write, same audit line.

Three kinds of board rows can be described, all by an exact row of the same shape:
  job      a running or pending scheduler job or array          ^job:<platform>:<id>$
  ended    a job the board keeps for 24 h after it ended badly   ^job:<platform>:<id>$  (same key; the board's ended
           list calls zh(name, key=jkeys(host, id)); the end states are job_status_note.ENDED_STATES)
  process  a resident process without a scheduler id (script, service, stand-alone run)   ^<process name>$ (anchored)
           The board matches a process row only by text (name, registration text, command; zh() gets no key and cannot
           tell hosts apart), so the key is the anchored process name; a same-named process on another host shares
           the row. A process is addressed as job id "proc:<name>" (for example proc:observer.py).

Everything the board shows is judged with the deployed board code itself (job_descriptions() of collect_board.py, zh()
and jkeys() of board_detail.py, audit() of filter_board.py), loaded read-only from the board directory."""
import ast
import builtins
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import textwrap
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.append(str(Path(__file__).resolve().parents[1]))       # core/: settings and the board modules
import settings  # noqa: E402
from settings import CLUSTER, CLUSTER_WORDS, CONTROL, MEMBERS, SERVER, T, TRACKER, TRIAGE_DIR, WSLHOST  # noqa: E402

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import snapshot as snap_mod                                    # noqa: E402
from snapshot import ROOT, PLATFORMS, base_of                  # noqa: E402

ET = ZoneInfo("America/New_York")
PLACEHOLDER = T("待 @COORDINATOR@ 补")      # default placeholder, used when no submitter is known
# Runs submitted by any member (windows.members) may be described by the tracker agent; text still comes only from the
# sources. The placeholder names the real submitter: "待 <submitter> 补".
OWNER_OK = MEMBERS
WINDOW_RE = re.compile(T(r"^(?:@TMUX_SESSION@:)?((?:claude|gemini|codex|opencode|cursor)_\d\d)(?![A-Za-z0-9])"))
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
UNTRANSLATED_BELOW = 0.30          # shown description with fewer CJK characters than this share of its letters = English
TRANSLATION_MIN = 0.50             # a translation must have at least this share of CJK among its letters
TRANSLATION_SUFFIX = "（译自 %s）"
STATES = ("失败", "疑似停滞", "已核实仍在推进", "接近时限", "证据待补")
BASE_RE = re.compile(r"【[^【】｜\t]{1,60}】[^｜\t]{1,100}｜目的 [^｜\t]{1,100}｜预期产出 [^｜\t]{1,160}")
SUFFIX_RE = re.compile(r"｜分诊 (%s)，见 (%s/[A-Za-z0-9_.\-]+_en\.md)" % ("|".join(STATES), re.escape(TRIAGE_DIR)))
EXTRA_BANS = [
    (re.compile(T(r"\b(@SERVER@|@WSLHOST@|@CONTROL@|@CLUSTER@)\s*[/:]"), re.I), "host name followed by / or :"),
    (re.compile(r"\b(ssh|scp|rsync|sftp|sacct|squeue|scontrol|sbatch|scancel|srun|tail|grep|python3?)\b", re.I),
     "command or tool name"),
    (re.compile(r"@"), "@"),
    (re.compile(r"\d+\s*/\s*\d+\s*(槽|轮|世界|个|步|slots?|cells?|rounds?)", re.I), "progress count"),
    (re.compile(r"预计|剩余|还要|还需|\bETA\b|分钟后|小时后", re.I), "remaining time or ETA"),
    (re.compile(r"\d+\s*(个)?\s*核|\bcores?\b|\bCPU_IDs\b", re.I), "core count"),
    (re.compile(r"\.ssh|secret|token|password", re.I), "sensitive path or word"),
    (re.compile(r"Traceback|Error:|Exception|\$ ", re.I), "raw log or command text"),
]
PLATFORM_WORDS = {SERVER: SERVER, WSLHOST: WSLHOST, CONTROL: CONTROL, CLUSTER: CLUSTER_WORDS}
LOCK_WAIT = 15
PROC_PREFIX = snap_mod.PROC_PREFIX
ID_RE = re.compile(r"\d+(?:_\d+)?|%s[A-Za-z0-9_.\-]{1,80}" % re.escape(PROC_PREFIX))
ID_HELP = "job id digits (array member 1234_2 is bound by its array id) or proc:<process name>"


class Refuse(Exception):
    """A write that did not happen. code 2 = correct 'no write' (other owner, ended, unchanged); 1 = error or unsafe;
    3 = HOLD after a write attempt (shared file not restored)."""

    def __init__(self, msg, code=1, **extra):
        super().__init__(msg)
        self.code, self.extra = code, extra


class Paths:
    """All locations in one place so that tests can point the same code at copies of the real files."""

    def __init__(self, **kw):
        board = snap_mod.BOARD_DIR
        self.tsv = board / "JOB_DESC_zh.tsv"
        self.lock = board / "JOB_DESC_zh.tsv.lock"
        self.audit = board / "JOBDESC_AUDIT.tsv"
        self.hist = snap_mod.HIST
        self.board_code = Path(__file__).resolve().parents[1]
        self.ssh_hosts = Path(settings.SSH_HOSTS_FILE)
        self.todo = board / "pulse1/TODO.tsv"
        self.handled = board / "pulse1/HANDLED.tsv"
        self.snapshot_file = None            # a frozen snapshot (tests); None = newest line of the history
        self.__dict__.update(kw)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def now_et(now=None):
    t = datetime.fromtimestamp(time.time() if now is None else now, ET)
    return t.strftime("%m-%d %H:%M ET")


def selector_for(platform, base):
    """Exact row key. Jobs (running or ended) are bound to platform + id. A process cannot be bound to a host (the board
    gives process rows no key), so its key is the anchored process name."""
    if base.startswith(PROC_PREFIX):
        return "^%s$" % re.escape(base[len(PROC_PREFIX):])
    return "^job:%s:%s$" % (platform, base)


GENERIC_PROGRAMS = re.compile(r"(python[\d.]*|bash|sh|dash|zsh|node|perl|ruby|java|rscript|sleep|watch|tmux|screen|ssh|tail|cat|"
                              r"srun|sbatch|sacct|squeue|scontrol|scancel|rsync|scp|sftp|grep)", re.I)


def process_name_problem(name):
    """Why a process cannot be described through the name key (None = it can): the key matches every process of that
    name, so an interpreter or shell name would describe unrelated programs; and the name must pass the same text bans as
    any description (a process called tail or python3 would be refused by them)."""
    if GENERIC_PROGRAMS.fullmatch(name or ""):
        return "%r is a generic program name; a name key would describe every such process" % name
    for rx, why in EXTRA_BANS:
        if rx.search(name or ""):
            return "the name contains a forbidden item (%s)" % why
    return None


def board_text_match(selector, texts):
    """The board's own text rule for a row without a key (board_detail.py zh()): the regex is searched, case-insensitive,
    in the joined texts and in each text alone."""
    hay = " ".join(t for t in texts if t)
    return any(re.search(selector, one, re.I) for one in (hay, *(t for t in texts if t)))


# ---------------------------------------------------------------- deployed board code (read-only)
_tools_cache = {}


_BUILTIN_NAMES = frozenset(dir(builtins))
_PROVIDED_NAMES = frozenset({"_re", "s"})       # bound by _board_funcs: the re module and the board state dict


def _names(node):
    """(loaded, stored) names inside node. Function arguments, imports and nested defs count as stored."""
    loads, stores = set(), set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            (loads if isinstance(n.ctx, ast.Load) else stores).add(n.id)
        elif isinstance(n, ast.arg):
            stores.add(n.arg)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stores.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            stores.update((a.asname or a.name.split(".")[0]) for a in n.names)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            stores.add(n.name)
    return loads, stores


def _free(node):
    loads, stores = _names(node)
    return loads - stores - _BUILTIN_NAMES


def _board_func_sources(detail):
    """(pre, srcs) from the deployed board_detail.py text: srcs = dedented source of jkeys() and zh(); pre = source of
    the statements of the enclosing body that come before them and set up names they read (the precompiled
    description patterns and the loop that fills them), or "" when the functions are self-contained. Only those
    statements are taken, never the rest of board_detail.py. A name the functions read that stays undefined is a
    Refuse."""
    tree = ast.parse(detail)
    found, parents = {}, {}
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            body = getattr(node, field, None)
            if isinstance(body, list):
                for st in body:
                    if isinstance(st, ast.FunctionDef) and st.name in ("zh", "jkeys"):
                        found[st.name] = st
                        parents[st.name] = body
    if "jkeys" not in found or "zh" not in found or "key=" not in ast.get_source_segment(detail, found["zh"]):
        raise Refuse("the deployed board consumer does not support run-bound rows (board_detail.py jkeys/zh key)")
    chosen = {}                                     # id(stmt) -> stmt, statements before a function that it depends on
    defined, wanted = set(), set()
    for name in ("jkeys", "zh"):
        func, body = found[name], parents[name]
        wanted |= _free(func) - _PROVIDED_NAMES
        before = body[:body.index(func)]
        interest = set(wanted)
        grew = True
        while grew:                                 # fixpoint: a taken statement may read names set by earlier ones
            grew = False
            for st in before:
                if id(st) in chosen:
                    continue
                loads, stores = _names(st)
                mutates = bool(loads & interest) and not isinstance(st, (ast.FunctionDef, ast.Import, ast.ImportFrom))
                if (stores & interest - _PROVIDED_NAMES) or mutates:
                    chosen[id(st)] = st
                    defined |= stores
                    interest |= (loads | stores) - _PROVIDED_NAMES - _BUILTIN_NAMES
                    wanted |= _free(st) - _PROVIDED_NAMES
                    grew = True
    missing = sorted(wanted - defined)
    if missing:
        raise Refuse("the deployed board_detail.py zh()/jkeys() read names this server cannot rebuild from the statements "
                     "before them: %s" % ", ".join(missing))
    ordered = sorted(chosen.values(), key=lambda st: (st.lineno, st.col_offset))
    pre = "\n".join(ast.unparse(st) for st in ordered)
    srcs = (textwrap.dedent(ast.get_source_segment(detail, found["jkeys"], padded=True)),
            textwrap.dedent(ast.get_source_segment(detail, found["zh"], padded=True)))
    return pre, srcs


def _trial_exec(pre, srcs):
    """Load the functions once with no rows; a NameError here means the loader above missed a dependency."""
    ns = {"_re": re, "s": {"job_desc": []}}
    try:
        exec(pre, ns)
        for src in srcs:
            exec(src, ns)
    except NameError as e:
        raise Refuse("the deployed board_detail.py zh()/jkeys() cannot be loaded on their own: %s" % e)



def deployed_tools(paths):
    """job_descriptions(), zh(), jkeys() and the public-board audit, taken from the installed board code."""
    code = paths.board_code
    key = tuple((code / n).stat().st_mtime_ns if (code / n).exists() else 0
                for n in ("collect_board.py", "board_detail.py", "filter_board.py", "job_status_note.py"))
    if _tools_cache.get("key") == key:
        return _tools_cache["tools"]
    web = (code / "collect_board.py").read_text(encoding="utf-8")
    m = re.search(r"\ndef job_descriptions\(board\):\n(?:(?:    .*|)\n)+", web)
    if not m:
        raise Refuse("deployed job_descriptions() not found in collect_board.py")
    ns = {"re": re}
    exec(m[0], ns)
    jd = ns["job_descriptions"]
    detail = (code / "board_detail.py").read_text(encoding="utf-8")
    pre, srcs = _board_func_sources(detail)
    _trial_exec(pre, srcs)
    sys.path.insert(0, str(code))
    import filter_board                                         # noqa: E402 (deployed public filter)
    hosts = filter_board.load_ssh_hosts(str(paths.ssh_hosts))
    tools = dict(jd=jd, pre=pre, zsrc=srcs, fb=filter_board, hosts=hosts, ended_states=_deployed_ended_states(code, detail))
    _tools_cache.update(key=key, tools=tools)
    return tools


def _deployed_ended_states(code, detail):
    """End states the deployed board lists as ended rows with a description column (job_status_note.ENDED_STATES), or
    () when the deployed board has no such rows (then ended runs cannot be written)."""
    # The ended list calls zh(name, key=jkeys(<host>, <id>)); the call is matched by shape, not by spelling.
    if not (all(t in detail for t in ("ended_src", "jsn.ENDED_STATES"))
            and re.search(r"\bzh\([^\n]*key=jkeys\(\w+, \w+\)\)", detail)):
        return ()
    path = code / "job_status_note.py"
    if not path.is_file():
        return ()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "ENDED_STATES" for t in node.targets):
            return tuple(ast.literal_eval(node.value))
    return ()


def ended_states_of(paths):
    try:
        return deployed_tools(paths)["ended_states"]
    except Refuse:
        return ()


def board_entries(snap, ended_states):
    """Every row the board shows a description for: jobs and processes, then the ended list."""
    return snap_mod.projection(snap) + snap_mod.ended_entries(snap, ended_states)


def identity(snap, platform, base, ended_states):
    """What platform + id names right now: dict(kind job|ended|process, members, entries). members carry id, name and
    state (a scheduler state, the end state, or PROCESS); empty = nothing of this identity is on the board."""
    entries = board_entries(snap, ended_states)
    if base.startswith(PROC_PREFIX):
        name = base[len(PROC_PREFIX):]
        ms = [dict(id=e["id"], name=e["name"], state="PROCESS") for e in entries
              if e["platform"] == platform and snap_mod.is_process(e) and e["name"] == name]
        return dict(kind="process", members=ms, entries=entries)
    live = snap_mod.members(snap, platform, base)
    if live:
        return dict(kind="job", members=live, entries=entries)
    ms = [dict(id=e["id"], name=e["name"], state=e["ended"]) for e in entries
          if e["platform"] == platform and e.get("ended") and base_of(e["id"]) == base]
    return dict(kind="ended", members=ms, entries=entries)


class _Board:
    def __init__(self, text):
        self.text = text

    def __truediv__(self, name):
        return self


def parse_rows(tools, text):
    jd = tools["jd"]
    jd.__globals__["read"] = lambda board: board.text
    return jd(_Board(text))


def _board_funcs(tools, rows):
    """A private copy of the deployed jkeys() and zh() bound to these rows (no state shared between calls)."""
    ns = {"_re": re, "s": {"job_desc": rows}}
    exec(tools.get("pre", ""), ns)
    for src in tools["zsrc"]:
        exec(src, ns)
    return ns["jkeys"], ns["zh"]


def render_all(tools, rows, entries):
    """Description shown for every board entry (None = empty), with the deployed zh()."""
    jkeys, zh = _board_funcs(tools, rows)
    return [zh(*e["texts"], key=jkeys(e["platform"], *e["ids"])) for e in entries]


def shown_author(text):
    """'description（author time）' -> author, or None."""
    if not text or not text.endswith("）") or "（" not in text:
        return None
    inner = text.rsplit("（", 1)[1][:-1].split()
    return inner[0] if inner else None


# ---------------------------------------------------------------- sources (submit record, TODO row, reference)
def _id_re(base):
    if base.startswith(PROC_PREFIX):                  # a process name: not inside a longer file or word
        return re.compile(r"(?<![A-Za-z0-9_.\-])%s(?![A-Za-z0-9_.\-])" % re.escape(base[len(PROC_PREFIX):]))
    return re.compile(r"(?<![\d])%s(?![\d])" % re.escape(base))


def placeholder_for(submitter=None):
    """'待 <submitter> 补'; falls back to PLACEHOLDER ('待 <coordinator> 补') when the submitter is unknown."""
    return "待 %s 补" % submitter if submitter in OWNER_OK else PLACEHOLDER


def window_name(text):
    """'<session>:claude_01' / 'claude_01 submits' / 'claude_01 -> codex_01' -> the first window name, else the text
    itself."""
    t = (text or "").strip()
    m = WINDOW_RE.match(t)
    return m[1] if m else (t or None)


def cjk_share(text):
    """Share of CJK characters among the letters of text (None when it has no letters)."""
    letters = [c for c in text if c.isalpha()]
    return None if not letters else sum(1 for c in letters if CJK_RE.match(c)) / len(letters)


def _names_platform(text, platform):
    return re.search(PLATFORM_WORDS[platform], text, re.I) is not None


def find_sources(paths, platform, base, reference=None):
    """Records that name this exact identity (platform word and job id in the same record or segment).

    Each source has: kind, ref, owner (None if the record does not say), when, usable (the text slot values may be
    copied from) and row_text. A TODO row is evidence for the run only through the segments of its note that name the
    id; its main columns count only if the id appears in them (a retry named in the note does not inherit the previous
    run's main item)."""
    idre = _id_re(base)
    out = []
    # TODO rows
    todo_text = Path(paths.todo).read_text(encoding="utf-8", errors="replace") if Path(paths.todo).is_file() else ""
    lines = todo_text.splitlines()
    cols = lines[0].split("\t") if lines else []
    for ln in lines[1:]:
        if not idre.search(ln):
            continue
        f = ln.split("\t")
        f += [""] * (len(cols) - len(f))
        row = dict(zip(cols, f))
        usable = []
        for name in ("item_zh", "condition_zh"):
            if idre.search(row.get(name, "")) and _names_platform(row.get(name, ""), platform):
                usable.append(row[name])
        for seg in re.split(r" \| ", row.get("note_zh", "")):
            if idre.search(seg) and _names_platform(seg, platform):
                usable.append(seg)
        owner_col = row.get("owner", "")
        primary = window_name(re.split(r"[;（(]", owner_col)[0]) if owner_col else None
        if not usable:
            continue                                   # the row mentions the id only in passing: not evidence
        out.append(dict(kind="TODO row", ref=row.get("id", "?"), owner=primary or None, when=row.get("last_checked_et", ""),
                        usable=" ".join(usable), attached=True, submit=False,
                        row_task_id=row.get("id") if any(idre.search(row.get(n, "")) for n in ("item_zh", "condition_zh")) else None))
    # HANDLED records: id, actor, time, text
    if Path(paths.handled).is_file():
        for ln in Path(paths.handled).read_text(encoding="utf-8", errors="replace").splitlines():
            if not idre.search(ln):
                continue
            f = ln.split("\t", 3)
            if len(f) < 4 or not _names_platform(f[3], platform):
                continue
            out.append(dict(kind="HANDLED record", ref=f[0], owner=window_name(f[1]), when=f[2], usable=f[3], attached=True,
                            submit=bool(re.search(r"submit", f[3], re.I)), row_task_id=None))
    # a reference named in the wake line (task file); counts only if it names the id
    if reference:
        rp = (ROOT / reference).resolve() if not str(reference).startswith("/") else Path(reference).resolve()
        if ROOT not in rp.parents or not rp.is_file():
            raise Refuse("reference %s is not a file inside the project" % reference)
        text = rp.read_text(encoding="utf-8", errors="replace")
        if idre.search(text):
            out.append(dict(kind="reference file", ref=str(rp.relative_to(ROOT)), owner=None, when="", usable=text[:20000],
                            attached=True, submit=False, row_task_id=None))
    return out


REGISTRATION = "CORES.tsv registration"


def registration_sources(ms_entries):
    """A resident process the board matched to a core registration (CORES.tsv row) of one of our windows: the
    registration text is a source and its owner column names the window. Unregistered processes have none."""
    out = []
    for e in ms_entries:
        if e.get("owner") in OWNER_OK and e.get("registered"):
            out.append(dict(kind=REGISTRATION, ref=e["platform"], owner=e["owner"], when="", usable=str(e["registered"]),
                            attached=True, submit=False, row_task_id=None))
    return out[:1]


def owner_info(sources):
    """Who submitted the run and what the tracker agent may copy. mode 'sources': a submit record or TODO row of one of
    our windows names the run, so slots may be copied from the sources, and the placeholder names that window. mode
    'placeholder_only': no such record exists (no source, or only records of non-window actors), so every slot must be
    the placeholder (the 'what' slot may also be the scheduler job name) and the placeholder is the coordinator
    agent's."""
    mine = [s for s in sources if s["owner"] in OWNER_OK and (s["submit"] or s["kind"] in ("TODO row", REGISTRATION))]
    if mine:
        first = ([s for s in mine if s["submit"]] or mine)[0]
        return dict(mode="sources", submitter=first["owner"], placeholder=placeholder_for(first["owner"]),
                    note="submitted/owned by %s (%s %s)" % (first["owner"], first["kind"], first["ref"]))
    if not sources:
        why = "no submit record, TODO row or reference names this exact run"
    else:
        owners = sorted({s["owner"] for s in sources if s["owner"]})
        why = "the sources name no submitting window (%s)" % (", ".join(owners) or "no owner")
    return dict(mode="placeholder_only", submitter=None, placeholder=PLACEHOLDER,
                note=why + "; write only the placeholder row (job name as 'what', placeholders in the other slots)")


def owner_verdict(sources):
    """(ok, text): ok means the slots may be copied from the sources (mode 'sources'); otherwise placeholder only."""
    info = owner_info(sources)
    return info["mode"] == "sources", info["note"]


# ---------------------------------------------------------------- the line
def _norm(text):
    return " ".join(str(text).split())


def build_description(task_id, what, why, output_path, usable_text, job_name, triage_status=None, triage_event=None,
                      row_task_ids=(), placeholder=PLACEHOLDER):
    """Base sentence per the approved template. Each slot is either the placeholder (naming the run's submitter, default
    the coordinator agent) or copied from a source."""
    PH = placeholder
    pool = _norm(usable_text)
    slots = {"task_id": task_id, "what": what, "why": why, "output_path": output_path}
    for k, v in slots.items():
        if not isinstance(v, str) or not v.strip():
            raise Refuse("slot %s is empty; write %r when the sources do not give it" % (k, PH))
        if re.search(r"[\t\r\n｜【】]", v):
            raise Refuse("slot %s contains a tab, newline or a reserved bracket/bar" % k)
    task_id, what, why, output_path = (s.strip() for s in (task_id, what, why, output_path))
    if task_id != PH and task_id not in row_task_ids and _norm(task_id) not in pool:
        raise Refuse("task id %r is not in any source that names this run; use %r" % (task_id, PH))
    if what != PH and what != job_name and _norm(what) not in pool:
        raise Refuse("'what' %r is neither the scheduler job name, nor text of a source for this run, nor %r" % (what, PH))
    for label, value in (("why", why), ("output_path", output_path)):
        if value != PH and _norm(value) not in pool:
            raise Refuse("%s %r is not text of a source for this run; use %r (an output path is copied only when a "
                         "source states it)" % (label, value, PH))
    desc = "【%s】%s｜目的 %s｜预期产出 %s" % (task_id, what, why, output_path)
    if triage_status or triage_event:
        if triage_status not in STATES:
            raise Refuse("triage status must be one of %s" % "、".join(STATES))
        if not triage_event or not re.fullmatch(r"[A-Za-z0-9_.\-]+", triage_event):
            raise Refuse("triage event id missing or malformed")
        desc += T("｜分诊 %s，见 @TRIAGE_DIR@/%s_en.md") % (triage_status, triage_event)
    return desc


def check_template(desc, paths, tools):
    m = SUFFIX_RE.search(desc)
    base_txt, suffix = (desc[:m.start()], desc[m.start():]) if m else (desc, "")
    if m and m.end() != len(desc):
        raise Refuse("the triage clause must be the last part of the description")
    if not BASE_RE.fullmatch(base_txt):
        raise Refuse("description must be 【任务编号】做什么｜目的 为何跑｜预期产出 输出路径 (+ optional ｜分诊 clause)")
    if len(base_txt) > 160 or len(suffix) > 100 or len(desc) > 260:
        raise Refuse("too long: base %d (max 160), clause %d (max 100), whole %d (max 260)" % (
            len(base_txt), len(suffix), len(desc)))
    if desc.count("｜分诊") > 1:
        raise Refuse("at most one triage clause")
    if m and not (ROOT / m[2]).is_file():
        raise Refuse("triage note %s does not exist" % m[2])
    for rx, why in EXTRA_BANS:
        if rx.search(desc):
            raise Refuse("description contains a forbidden item (%s): %r" % (why, rx.search(desc)[0]))


def check_free_text(desc):
    """Coordinator text: one line, no tabs; the public-board filter below still applies."""
    if not desc.strip() or re.search(r"[\t\r\n]", desc):
        raise Refuse("description must be one non-empty line without tabs")
    if len(desc) > 600:
        raise Refuse("description is %d characters; the board keeps 600" % len(desc))


# ---------------------------------------------------------------- candidate and checks
def _split_lines(text):
    return text.splitlines(keepends=True)


def candidate_for(pre, selector, author, desc, when):
    """The candidate TSV text: the preimage plus one appended row. Rows already in the file are never rewritten or
    moved, so a lock-free append by another writer cannot be lost. A newer row with the same exact selector wins in
    the deployed matcher (later row on a tie), so it supersedes the author's older one."""
    line = "\t".join((selector, desc, author, when))
    sep = "" if pre.endswith("\n") or not pre else "\n"
    return pre + sep + line + "\n", "append", len(_split_lines(pre))


def check_candidate(pre, cand, mode, idx, snap, entries, tools, selector, author, desc, target_pred, allow_other_change=False):
    """Byte diff, line shape, public filter, then the board render before and after (deployed code).
    target_pred(entry) -> True for the entries the new row must describe. Returns the entries' before/after."""
    if mode != "append":
        raise Refuse("only appends are allowed")
    pl, cl = _split_lines(pre), _split_lines(cand)
    sep = "" if pre.endswith("\n") or not pre else "\n"
    if len(cl) != len(pl) + 1 or cand[:len(pre) + len(sep)] != pre + sep or cl[-1] != cand[len(pre) + len(sep):]:
        raise Refuse("candidate is not the preimage plus one appended line")
    line = cl[idx].rstrip("\n")
    cols = line.split("\t")
    if len(cols) != 4 or "\r" in line or cols[0] != selector or cols[1] != desc or cols[2] != author:
        raise Refuse("row must have exactly four columns: selector, description, author, time")
    if not re.fullmatch(r"\d\d-\d\d \d\d:\d\d ET", cols[3]):
        raise Refuse("column 4 must look like 12-08 19:40 ET")
    try:
        re.compile(selector)
    except re.error as e:
        raise Refuse("selector is not a valid regex: %s" % e)
    hits = tools["fb"].audit(line, tools["hosts"])
    if hits:
        raise Refuse("public board filter would block this line: %s" % ",".join(hits))
    rows_pre, rows_cand = parse_rows(tools, pre), parse_rows(tools, cand)
    before = render_all(tools, rows_pre, entries)
    after = render_all(tools, rows_cand, entries)
    new_txt = desc[:600] + "（" + " ".join(x for x in (author[:40], cols[3][:40]) if x) + "）"
    changed = []
    for e, b, a in zip(entries, before, after):
        if target_pred(e):
            if a != new_txt:
                raise Refuse("after the write %s:%s would show %r, not the new row" % (e["platform"], e["id"], a))
            changed.append((e, b, a))
        elif b != a and not allow_other_change:
            raise Refuse("the write would change the description of %s:%s %s (row window or precedence)" % (
                e["platform"], e["id"], e["name"]))
    return before, after, changed


# ---------------------------------------------------------------- audit and the locked write
class _Lock:
    def __init__(self, path):
        self.path = Path(path)
        self.fh = None

    def __enter__(self):
        if self.path.is_symlink() or not self.path.is_file():
            raise Refuse("lock file %s is missing or a symlink" % self.path)
        self.fh = open(self.path, "a")
        deadline = time.time() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.time() > deadline:
                    self.fh.close()
                    raise Refuse("lock %s not acquired in %d s; another writer is active" % (self.path, LOCK_WAIT))
                time.sleep(0.3)

    def __exit__(self, *a):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


def read_tsv(paths):
    st = os.lstat(paths.tsv)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise Refuse("JOB_DESC_zh.tsv is not a regular file")
    return Path(paths.tsv).read_bytes()


def audit_line(paths, fields):
    """Append-only audit row, written under the same lock."""
    Path(paths.audit).parent.mkdir(parents=True, exist_ok=True)
    with open(paths.audit, "a", encoding="utf-8") as fh:
        fh.write("\t".join(str(f) for f in fields) + "\n")


def commit_bytes(paths, pre_b, cand_b):
    """Append the new row while holding the lock: one O_APPEND write after the checks. No temp file and no rename: a
    writer that still appends without the lock lands before or after this row and is never lost."""
    add = cand_b[len(pre_b):]
    fd = os.open(paths.tsv, os.O_WRONLY | os.O_APPEND)
    try:
        if os.write(fd, add) != len(add):
            raise Refuse("short write on JOB_DESC_zh.tsv", 3)
        os.fsync(fd)
    finally:
        os.close(fd)
    return add


def _snapshot(paths, now):
    raw, snap = snap_mod.load_snapshot(paths.snapshot_file, paths.hist)
    problems = snap_mod.coverage_problems(snap, now)
    return raw, snap, problems


# ---------------------------------------------------------------- the one write path
SUPERSEDABLE = (TRACKER,)        # the coordinator may supersede rows its delegate wrote, never another window's
BOARD_ROWS = 5000                      # job_descriptions() of the board keeps the newest 5000 rows
EVICT_MIN_AGE_H = 72                   # at submission with partial coverage: the row leaving that window must be older


def _row_age_h(when, now):
    """Age in hours of a row time column: 'MM-DD HH:MM ET' (current writers) or 'YYYY-MM-DD HH:MM EST/EDT' (old rows)."""
    ref = datetime.fromtimestamp(time.time() if now is None else now, ET)
    m = re.fullmatch(r"(\d\d)-(\d\d) (\d\d):(\d\d) ET", when or "")
    y = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d) E[SD]T", when or "")
    try:
        if m:
            t = datetime(ref.year, int(m[1]), int(m[2]), int(m[3]), int(m[4]), tzinfo=ET)
            if t > ref:
                t = t.replace(year=ref.year - 1)
        elif y:
            t = datetime(int(y[1]), int(y[2]), int(y[3]), int(y[4]), int(y[5]), tzinfo=ET)
        else:
            return None
    except ValueError:
        return None
    return (ref - t).total_seconds() / 3600


def evaluate(paths, platform, base, policy, at_submission, now, snap_override=None):
    """One look at the board, used for the preview and again under the lock: coverage, scheduler identity and
    state, members and the entries the new row must describe. Returns dict(snap, ms, entries, targets, relaxed)."""
    tools = deployed_tools(paths)
    raw, snap, _ = _snapshot(paths, now) if snap_override is None else snap_override
    detail = snap_mod.coverage_detail(snap, now)
    relaxed = []
    if at_submission:
        # Submission of a job the scheduler already confirms: other platforms' incomplete views and a partial
        # process scan of its own platform are tolerated, everything about its own queue and the age is not.
        keep = [d for d in detail if d[0] is None or (d[0] == platform and d[1] != "proc_scan_partial")]
        relaxed = [d[2] for d in detail if d not in keep]
        detail = keep
    if detail:
        raise Refuse("snapshot not usable: " + "; ".join(d[2] for d in detail), 1, problems=[d[2] for d in detail])
    ident = identity(snap, platform, base, tools["ended_states"])
    kind, ms, entries = ident["kind"], ident["members"], ident["entries"]
    if not ms:
        ended = snap_mod.ended_records(snap, platform, base)
        names = {e["name"] for e in ended}
        same = sorted({"%s:%s" % (j["platform"], base_of(j["id"])) for j in snap_mod.scheduler_jobs(snap) if j["name"] in names})
        if base.startswith(PROC_PREFIX):
            raise Refuse("%s:%s is not a running resident process without a scheduler id on %s in the snapshot" % (
                platform, base, platform), 2)
        raise Refuse("%s:%s is not running or pending in the snapshot, and the board does not list it as an ended job%s%s" % (
            platform, base, ("; ended record: " + " | ".join("%s %s %s ended %s" % (e["id"], e["name"], e["state"], e["end"])
                                                          for e in ended)) if ended else "",
            ("; the same name now belongs to %s, which this write must not touch" % ", ".join(same)) if same else ""),
            2, ended=ended)
    if kind != "job" and at_submission:
        raise Refuse("at-submission is for a job the scheduler has just accepted (running or pending)")
    if kind == "job":
        allowed = ("RUNNING",) if policy in ("opencode", "translator") else ("RUNNING", "PENDING")
    elif kind == "ended":
        allowed = tools["ended_states"]
    else:
        allowed = ("PROCESS",)
    bad = sorted({m["state"] for m in ms if m["state"] not in allowed})
    if bad:
        raise Refuse("%s:%s is %s in the scheduler; a write needs %s in every member" % (
            platform, base, ",".join(bad), "/".join(allowed)), 2)
    if len({m["name"] for m in ms}) != 1:
        raise Refuse("%s:%s members have different names %s" % (platform, base, sorted({m["name"] for m in ms})))
    keyset = _board_funcs(tools, [])[0]
    selector = selector_for(platform, base)
    if kind == "process":                 # the board matches a keyless row by text only: every row the regex reaches
        targets = [e for e in entries if board_text_match(selector, e["texts"])]
        stray = [e for e in targets if not (snap_mod.is_process(e) and e["name"] == ms[0]["name"])]
        if stray:
            raise Refuse("the key %s would also describe %s; no write" % (selector, ", ".join(
                "%s:%s %s" % (e["platform"], e["id"], e["name"]) for e in stray[:5])))
    else:
        targets = [e for e in entries if e["platform"] == platform and selector in keyset(e["platform"], *e["ids"])]
    if len(targets) < len(ms):
        raise Refuse("%s:%s: the board shows %d of %d members; keep the submission pending until the next board "
                     "refresh shows them" % (platform, base, len(targets), len(ms)), 1)
    return dict(snap=snap, ms=ms, entries=entries, targets=targets, relaxed=relaxed, tools=tools, kind=kind)


def write_row(paths, platform, job_id, desc, author, *, policy, sources=None, now=None, dry_run=False,
              at_submission=False, expect_shown=None):
    """Validate and append one run-bound row. policy 'opencode' (strict template, RUNNING jobs, ended jobs the board
    still lists, resident processes), 'translator' or 'coordinator'. Every write is an exact row: platform + job id
    for jobs, the anchored process name for a process. The snapshot, scheduler state and members are checked in the
    preview and again under the lock. Returns a result dict; raises Refuse."""
    if platform not in PLATFORMS:
        raise Refuse("platform must be one of %s" % ", ".join(PLATFORMS))
    if not ID_RE.fullmatch(str(job_id)):
        raise Refuse("job id must be " + ID_HELP)
    if at_submission and policy != "coordinator":
        raise Refuse("at-submission is for the coordinator CLI only")
    base = base_of(job_id)
    selector = selector_for(platform, base)
    tools = deployed_tools(paths)
    if base.startswith(PROC_PREFIX) and process_name_problem(base[len(PROC_PREFIX):]):
        raise Refuse("%s:%s cannot be described by name: %s" % (platform, base, process_name_problem(base[len(PROC_PREFIX):])), 2)
    if policy == "opencode":
        check_template(desc, paths, tools)
    else:
        check_free_text(desc)
    if policy == "translator":
        if expect_shown is None:
            raise Refuse("a translation write needs the shown text it replaces")
        for rx, why in EXTRA_BANS:
            if rx.search(desc):
                raise Refuse("description contains a forbidden item (%s): %r" % (why, rx.search(desc)[0]))

    def attempt(pre_b, ev):
        pre = pre_b.decode("utf-8")
        cand, mode, idx = candidate_for(pre, selector, author, desc, now_et(now))
        rows_pre = parse_rows(tools, pre)
        before = render_all(tools, rows_pre, ev["entries"])
        for e, b in zip(ev["entries"], before):
            if policy == "translator" and e in ev["targets"]:
                if b != expect_shown:
                    raise Refuse("%s:%s no longer shows the text this translation was made from; no write" % (
                        e["platform"], e["id"]), 2)
                continue
            if e in ev["targets"] and b is not None:
                a = shown_author(b)
                if a == author or (policy == "coordinator" and a in SUPERSEDABLE):
                    continue
                raise Refuse("%s:%s already shows a description by %s; no write (other owner)" % (
                    e["platform"], e["id"], a or "an unnamed author"), 2, shown_by=a)
        newest = [r for r in rows_pre if r[0] == selector]
        if newest and newest[-1][1] == desc and newest[-1][2:3] == [author]:
            raise Refuse("no change: the newest row of this run already has this description", 2)
        if ev["relaxed"] and len(rows_pre) >= BOARD_ROWS:                # the append pushes the oldest valid row out
            age = _row_age_h(rows_pre[0][3] if len(rows_pre[0]) > 3 else "", now)
            if age is None or age < EVICT_MIN_AGE_H:
                raise Refuse("coverage of other platforms is incomplete and the append would push out a row that is "
                             "not older than %d h (%s); retry when the board view is complete" % (
                                 EVICT_MIN_AGE_H, rows_pre[0][3] if len(rows_pre[0]) > 3 else "?"))
        check_candidate(pre, cand, mode, idx, ev["snap"], ev["entries"], tools, selector, author, desc,
                        lambda e: e in ev["targets"])
        return cand, mode, idx

    ev = evaluate(paths, platform, base, policy, at_submission, now)
    pre_b = read_tsv(paths)
    cand, mode, idx = attempt(pre_b, ev)                              # preview checks, no lock needed
    src_note = None
    if policy == "opencode":                                          # who submitted the run, after the board checks
        src_note = owner_info(sources or [])["note"]                   # no source: placeholder-only mode, never a refusal
    if dry_run:
        return dict(status="DRY_RUN", mode=mode, index=idx + 1, line=cand.splitlines()[idx], selector=selector,
                    snapshot_et=ev["snap"].get("ts_et"), source=src_note, members=len(ev["targets"]),
                    relaxed_coverage=ev["relaxed"])
    with _Lock(paths.lock):
        pre_b = read_tsv(paths)
        ev2 = evaluate(paths, platform, base, policy, at_submission, now)   # everything again under the lock
        cand, mode, idx = attempt(pre_b, ev2)
        cand_b = cand.encode("utf-8")
        add = commit_bytes(paths, pre_b, cand_b)
        written = read_tsv(paths)
        line = cand.splitlines()[idx]
        who = "%s:%s" % (platform, base)
        try:
            at = written.rfind(add)
            if not written.startswith(pre_b) or at < len(pre_b):
                raise Refuse("the file after the write does not consist of the old file plus the new row", 3)
            extra = written[len(pre_b):at] + written[at + len(add):]  # rows a lock-free writer added around ours
            before_ours = (pre_b + written[len(pre_b):at]).decode("utf-8")
            check_candidate(before_ours, before_ours + add.decode("utf-8"), "append", len(_split_lines(before_ours)), ev2["snap"],
                            ev2["entries"], tools, selector, author, desc, lambda e: e in ev2["targets"],
                            allow_other_change=bool(extra))
        except Refuse as e:
            audit_line(paths, (now_et(now), author, who, "HOLD", mode, idx + 1, "", str(e)))
            raise Refuse(T("HOLD after write: %s (shared file not restored; tell @COORDINATOR@)") % e, 3)
        audit_line(paths, (now_et(now), author, who, "PASS", mode, idx + 1, sha(written),
                           line.replace("\t", " | ") + (" | concurrent rows %d bytes" % len(extra) if extra else "")))
    return dict(status="WRITTEN", mode=mode, index=idx + 1, line=line, selector=selector, tsv_sha256=sha(written),
                snapshot_et=ev2["snap"].get("ts_et"), members=len(ev2["targets"]), source=src_note,
                relaxed_coverage=ev2["relaxed"], concurrent_bytes=len(extra))


# ---------------------------------------------------------------- tool-level functions (what the MCP server exposes)
def _result(fn):
    """Run fn and turn the outcome into a dict with ok and exit code; never raises."""
    try:
        out = fn()
        out.setdefault("ok", True)
        out["exit_code"] = 0
        return out
    except Refuse as e:
        status = "HOLD" if e.code == 3 else ("NO_WRITE" if e.code == 2 else "REFUSED")
        return dict(ok=False, status=status, reason=str(e), exit_code=e.code, **e.extra)


def _groups(paths, now):
    """The board rows grouped by identity: running or pending jobs and arrays (platform + id), ended jobs the board still
    lists (platform + id, same key), and resident processes without a scheduler id (platform + process name; id
    proc:<name>). Raises Refuse when the snapshot is stale or incomplete. Registration-only rows are not groups."""
    tools = deployed_tools(paths)
    raw, snap, problems = _snapshot(paths, now)
    if problems:
        raise Refuse("snapshot not usable: " + "; ".join(problems), 1, problems=problems)
    entries = board_entries(snap, tools["ended_states"])
    shown = render_all(tools, parse_rows(tools, read_tsv(paths).decode("utf-8")), entries)
    run_states = {(j["platform"], base_of(j["id"])): j["state"] for j in snap_mod.scheduler_jobs(snap)}
    groups = {}
    for e, d in zip(entries, shown):
        if e["texts"][0] is None:
            continue
        if snap_mod.is_process(e):
            key = (e["platform"], PROC_PREFIX + e["name"])
            kind, state = "process", "PROCESS"
        else:
            sid = next((str(i) for i in e["ids"] if i and str(i) != "None"), None)
            if sid is None:
                continue                                   # a registration-only row: no process, nothing to bind
            key = (e["platform"], base_of(sid))
            kind = "job" if key in run_states else "ended"
            state = run_states.get(key) or e.get("ended") or "ENDED"
        g = groups.setdefault(key, dict(platform=key[0], job_id=key[1], name=e["name"], kind=kind, members=0, described=0,
                                        states=set(), board_kind=e.get("kind") if kind == "process" else None, texts=[],
                                        ents=[]))
        g["members"] += 1
        g["described"] += d is not None
        g["states"].add(state)
        g["ents"].append(e)
        if d not in g["texts"]:
            g["texts"].append(d)
    for g in groups.values():
        g["state"] = ",".join(sorted(g.pop("states")))
    return snap, groups, entries


def _also_matches(g, entries):
    """Other board rows the process key of this group would also reach (other hosts running the same program name)."""
    sel = selector_for(g["platform"], g["job_id"])
    own = {id(e) for e in g["ents"]}
    return sorted({"%s:%s" % (e["platform"], e["name"]) for e in entries
                   if id(e) not in own and board_text_match(sel, e["texts"])})


def list_missing_descriptions(paths=None, now=None):
    """Board rows with an empty description, from a fresh snapshot: running scheduler jobs (kind job), jobs the board
    still lists after they ended badly (kind ended; state is the end state), and resident processes without a
    scheduler id (kind process; job_id is proc:<name>)."""
    paths = paths or Paths()

    def run():
        snap, groups, entries = _groups(paths, now)
        missing, skipped = [], []
        for g in groups.values():
            if g["described"] != 0 or not (g["kind"] != "job" or g["state"] == "RUNNING"):
                continue
            problem = process_name_problem(g["name"]) if g["kind"] == "process" else None
            if problem:
                skipped.append(dict(platform=g["platform"], name=g["name"], kind="process", reason=problem))
                continue
            item = dict(platform=g["platform"], job_id=g["job_id"], name=g["name"], kind=g["kind"], members=g["members"],
                        described=g["described"], state=g["state"])
            if g["kind"] == "process":
                item["board_kind"] = g["board_kind"]
                item["key"] = selector_for(g["platform"], g["job_id"])
                item["also_matches"] = _also_matches(g, entries)
            missing.append(item)
        return dict(snapshot_et=snap.get("ts_et"), snapshot_age_s=round((now or time.time()) - snap["epoch"]),
                    missing=missing, count=len(missing), skipped_processes=skipped,
                    note="job_sources(platform, job_id) shows which of them have a source you may copy from; an ended "
                         "job can be described only while the board still lists it (24 h)")

    return _result(run)


def _sources_for(paths, snap, platform, base, reference):
    """(identity, sources): the records naming this identity, plus for a resident process the registration of its
    core row when the board matched one to one of our windows."""
    ident = identity(snap, platform, base, ended_states_of(paths))
    srcs = find_sources(paths, platform, base, reference)
    if ident["kind"] == "process":
        own = {m["id"] for m in ident["members"]}
        srcs = registration_sources([e for e in ident["entries"] if e["platform"] == platform and e["id"] in own]) + srcs
    return ident, srcs


def job_sources(platform, job_id, reference=None, paths=None, now=None):
    """Submit record, TODO row and reference text that name this exact platform + job id (a running or ended job, or
    proc:<name> for a resident process), and the owner verdict."""
    paths = paths or Paths()

    def run():
        if platform not in PLATFORMS or not ID_RE.fullmatch(str(job_id)):
            raise Refuse("platform must be one of %s and %s" % (", ".join(PLATFORMS), ID_HELP))
        base = base_of(job_id)
        raw, snap, problems = _snapshot(paths, now)
        ident, srcs = _sources_for(paths, snap, platform, base, reference)
        info = owner_info(srcs)
        ok, why = info["mode"] == "sources", info["note"]
        ms = ident["members"]
        name = ms[0]["name"] if ms else None
        return dict(platform=platform, job_id=base, kind=ident["kind"], job_name=name,
                    state=sorted({m["state"] for m in ms}) or None, members=len(ms),
                    same_name_elsewhere=snap_mod.same_name_elsewhere(snap, name, platform, base) if name and ident["kind"] != "process" else [],
                    ended=snap_mod.ended_records(snap, platform, base), owner_ok=ok, owner_note=why,
                    write_mode=info["mode"], submitter=info["submitter"], placeholder=info["placeholder"],
                    snapshot_usable=not problems, snapshot_problems=problems,
                    sources=[dict(kind=s["kind"], ref=s["ref"], owner=s["owner"], when=s["when"], submit=s["submit"],
                                  usable_text=s["usable"][:1500]) for s in srcs])

    return _result(run)


def write_description(platform, job_id, task_id, what, why, output_path, triage_status=None, triage_event=None,
                      reference=None, dry_run=False, paths=None, now=None, author=TRACKER):
    """Build the template line for this run and write it (or only check it when dry_run)."""
    paths = paths or Paths()

    def run():
        if not ID_RE.fullmatch(str(job_id)) or platform not in PLATFORMS:
            raise Refuse("platform must be one of %s and %s" % (", ".join(PLATFORMS), ID_HELP))
        base = base_of(job_id)
        raw, snap, problems = _snapshot(paths, now)
        ident, srcs = _sources_for(paths, snap, platform, base, reference)
        info = owner_info(srcs)
        # placeholder-only mode (no submit record or TODO row of one of our windows): the sources give no text to copy
        pool = " ".join(s["usable"] for s in srcs) if info["mode"] == "sources" else ""
        row_ids = [s["row_task_id"] for s in srcs if s["row_task_id"]] if info["mode"] == "sources" else []
        ms = ident["members"]
        name = ms[0]["name"] if ms else ""
        if ms:
            desc = build_description(task_id, what, why, output_path, pool, name, triage_status, triage_event,
                                     row_ids, placeholder=info["placeholder"])
        else:                       # nothing of this identity on the board: write_row gives the real reason
            desc = build_description(PLACEHOLDER, PLACEHOLDER, PLACEHOLDER, PLACEHOLDER, "", "")
        return write_row(paths, platform, base, desc, author, policy="opencode", sources=srcs, now=now, dry_run=dry_run)

    return _result(run)


# ---------------------------------------------------------------- English rows: list and translate
_ID_TOKEN = re.compile(r"[A-Za-z0-9_./\-]+")


def identifiers_of(text):
    """Identifiers a translation must keep: tokens with a digit, an underscore or an inner / or ., and all-capital
    tokens of two or more letters (task ids, job ids, file names and paths, numbers, PASS markers)."""
    out = []
    for tok in _ID_TOKEN.findall(text):
        tok = tok.strip("./-")
        if not tok:
            continue
        inner = re.search(r"[A-Za-z0-9][./][A-Za-z0-9]", tok) is not None
        caps = re.fullmatch(r"[A-Z][A-Z0-9_\-]+", tok) is not None
        if re.search(r"\d", tok) or "_" in tok or inner or caps:
            if tok not in out:
                out.append(tok)
    return out


def _has_identifier(text, tok):
    return re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(tok), text) is not None


def split_shown(shown):
    """'description（author time）' -> (description, author)."""
    author = shown_author(shown)
    body = shown.rsplit("（", 1)[0] if author is not None else shown
    return body, author


def list_untranslated_descriptions(paths=None, now=None):
    """Rows (running jobs, ended jobs the board still lists, resident processes) whose shown description is mainly
    non-Chinese: fewer than 30% of its letters are CJK (the author and time suffix is not counted). Returns platform,
    job_id, name, kind, state, shown text and its author."""
    paths = paths or Paths()

    def run():
        snap, groups, _ = _groups(paths, now)
        items = []
        for g in groups.values():
            if (g["kind"] == "job" and g["state"] != "RUNNING") or len(g["texts"]) != 1 or g["texts"][0] is None:
                continue
            body, author = split_shown(g["texts"][0])
            share = cjk_share(body)
            if share is None or share >= UNTRANSLATED_BELOW:
                continue
            items.append(dict(platform=g["platform"], job_id=g["job_id"], name=g["name"], kind=g["kind"],
                              state=g["state"], shown_text=g["texts"][0],
                              author=author, cjk_share=round(share, 3), identifiers=identifiers_of(body)))
        return dict(snapshot_et=snap.get("ts_et"), snapshot_age_s=round((now or time.time()) - snap["epoch"]),
                    untranslated=items, count=len(items),
                    note="write_translation(platform, job_id, text_zh, dry_run=True) first; identifiers lists what "
                         "text_zh must keep")

    return _result(run)


def write_translation(platform, job_id, text_zh, dry_run=False, paths=None, now=None, author=TRACKER):
    """Replace the English description shown for one running run by a Chinese translation of it. The text must be Chinese
    (CJK >= 50% of its letters), pass the same bans as other rows, and keep every identifier of the shown original.
    The server appends the exact run-bound row by the tracker agent ending with （译自 <original author>）. This is the
    only path where the tracker agent supersedes a row written by another window."""
    paths = paths or Paths()

    def run():
        if not ID_RE.fullmatch(str(job_id)) or platform not in PLATFORMS:
            raise Refuse("platform must be one of %s and %s" % (", ".join(PLATFORMS), ID_HELP))
        if not isinstance(text_zh, str) or not text_zh.strip():
            raise Refuse("text_zh is empty")
        base = base_of(job_id)
        tools = deployed_tools(paths)
        ev = evaluate(paths, platform, base, "translator", False, now)       # fresh complete snapshot, RUNNING members
        rows = parse_rows(tools, read_tsv(paths).decode("utf-8"))
        shown_all = render_all(tools, rows, ev["entries"])
        texts = sorted({d for e, d in zip(ev["entries"], shown_all) if e in ev["targets"]}, key=str)
        if len(texts) != 1 or texts[0] is None:
            raise Refuse("%s:%s shows %s; a translation needs exactly one shown description (use write_description "
                         "for a run without one)" % (platform, base, "no description" if not texts or texts[0] is None
                                                     else "%d different descriptions" % len(texts)), 2)
        orig_shown = texts[0]
        orig, orig_author = split_shown(orig_shown)
        share = cjk_share(orig)
        if share is None or share >= UNTRANSLATED_BELOW:
            raise Refuse("the shown description is already mainly Chinese (%s CJK share %s); nothing to translate" % (
                "no letters," if share is None else "", "-" if share is None else "%.0f%%" % (share * 100)), 2)
        text = text_zh.strip()
        suffix = TRANSLATION_SUFFIX % (orig_author or "未署名")
        if text.endswith(suffix):
            text = text[:-len(suffix)].rstrip()
        if re.search(r"[\t\r\n]", text) or "译自" in text:
            raise Refuse("text_zh must be one line without tabs and without 译自 (the server adds %s)" % suffix)
        tshare = cjk_share(text)
        if tshare is None or tshare < TRANSLATION_MIN:
            raise Refuse("text_zh is not Chinese enough: CJK share %s of its letters, need at least %d%%" % (
                "-" if tshare is None else "%.0f%%" % (tshare * 100), TRANSLATION_MIN * 100))
        missing = [t for t in identifiers_of(orig) if not _has_identifier(text, t)]
        if missing:
            raise Refuse("text_zh drops identifiers of the original; keep every one exactly: %s" % ", ".join(missing))
        desc = text + suffix
        out = write_row(paths, platform, base, desc, author, policy="translator", now=now, dry_run=dry_run,
                        expect_shown=orig_shown)
        out["original"] = orig_shown
        out["original_author"] = orig_author
        return out

    return _result(run)


def jobdesc_status(paths=None, now=None):
    """Snapshot freshness and coverage, TSV facts, the audit tail, and whether the consumer supports bound rows."""
    paths = paths or Paths()

    def run():
        out = {}
        try:
            tools = deployed_tools(paths)
            out["consumer_supports_bound_rows"] = True
        except Refuse as e:
            out["consumer_supports_bound_rows"] = False
            out["consumer_problem"] = str(e)
            tools = None
        raw, snap, problems = _snapshot(paths, now)
        out.update(snapshot_et=snap.get("ts_et"), snapshot_age_s=round((now or time.time()) - snap["epoch"]),
                   snapshot_usable=not problems, snapshot_problems=problems)
        tsv_b = read_tsv(paths)
        text = tsv_b.decode("utf-8")
        rows = parse_rows(tools, text) if tools else []
        out.update(tsv_rows=len(text.splitlines()), tsv_valid_rows_in_window=len(rows), tsv_sha256=sha(tsv_b),
                   bound_rows=sum(1 for r in rows if r[0].startswith("^job:")))
        out["lock_file_ok"] = Path(paths.lock).is_file() and not Path(paths.lock).is_symlink()
        if tools:
            entries = board_entries(snap, tools["ended_states"])
            shown = render_all(tools, rows, entries)
            out["board_entries"] = len(entries)
            out["board_entries_without_description"] = sum(1 for d in shown if d is None)
        tail = []
        if Path(paths.audit).is_file():
            tail = Path(paths.audit).read_text(encoding="utf-8").splitlines()[-5:]
        out["audit_tail"] = tail
        return out

    return _result(run)
