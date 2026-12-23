"""Read native campaign evidence for the resource board. No writes to campaigns."""
import concurrent.futures
import datetime
import json
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

try:
    from settings import CLUSTER, CLUSTER_WORK, CLUSTER_WORK_ALIAS, CONTROL, SERVER, SERVER_SSH, SIM_PACKAGE, WSLHOST
except ImportError:  # this file also sends itself to the other machines, which need no settings
    pass

LIMIT = 2 * 1024 * 1024
CKPT = re.compile(r"ckpt_(\d+)_s(\d+)\.sha256\Z")
RUN = re.compile(r"cmp-[A-Za-z0-9_-]+\.(\d{6})\.s\d+\Z")
SAFE = re.compile(r"/[A-Za-z0-9_./-]+\Z")
SSH = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=4"]
UNKNOWN = ("?", None)


def document(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
            return {}
        with path.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
        return json.loads(raw) if len(raw) <= LIMIT else {}
    except (OSError, ValueError):
        return {}


def project(run, params, sealed, checkpoints):
    total = params.get("T")
    total = total if type(total) is int and total > 0 else None
    progress = run.get("progress") or {}
    slot = progress.get("slot")
    samples = {s: t for s, t in checkpoints}
    if type(slot) is int and slot >= 0:
        try:
            stamp = datetime.datetime.fromisoformat(progress["updated_at"].replace("Z", "+00:00"))
            samples.setdefault(slot, stamp.timestamp())
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    observed = [s for s in (slot, *samples) if type(s) is int and s >= 0]
    if sealed and total:
        observed.append(total)
    if not observed:
        return UNKNOWN
    done = max(observed)
    if total and done > total:
        return UNKNOWN
    label = f"{done}/{total} 时隙" if total else f"{done} 时隙"
    if not total:
        return label, None
    if done == total:
        return label, 0
    last = (run.get("attempts") or [{}])[-1]
    start = last.get("start_slot")
    # A resumed row has its own start slot. Never divide a fresh attempt's
    # wall time by progress inherited from earlier attempts.
    rate = None
    points = sorted((s, t) for s, t in samples.items() if start is None or s >= start)
    if len(points) >= 2:
        a, b = points[max(0, len(points) - 3)], points[-1]
        if b[1] > a[1]:
            rate = (b[1] - a[1]) / (b[0] - a[0])
    wall = last.get("wall_s")
    if rate is None and type(start) is int and type(slot) is int and slot > start and isinstance(wall, (int, float)) and wall > 0:
        rate = wall / (slot - start)
    if rate is None:
        # At the first observation after a resume, earlier checkpoints are the
        # only measured rate. Use the last interval and mark the ETA rough.
        previous = sorted((s, t) for s, t in checkpoints if type(start) is int and s <= start)
        if len(previous) >= 2:
            a, b = previous[-2:]
            if b[0] > a[0] and b[1] > a[1]:
                rate = (b[1] - a[1]) / (b[0] - a[0])
    if rate is None:
        return label, None
    eta = round((total - done) * rate)
    return label, f"~{eta}" if len(points) < 3 else eta


def local_row(campaign, task):
    matches = [p for p in (Path(campaign) / "runs").glob(f"cmp-*.{task:06d}.s*") if RUN.fullmatch(p.name)]
    if len(matches) != 1:
        return UNKNOWN
    root = matches[0]
    points = []
    for p in (root / "ckpt").glob("ckpt_*_s*.sha256"):
        m = CKPT.fullmatch(p.name)
        if m and p.with_suffix(".npz").is_file():
            points.append((int(m[2]), p.stat().st_mtime))
    return project(document(root / "run.json"), document(root / "params_effective.json"),
                   (root / "DONE").is_file(), points)


def safe_local(reqs):
    out = []
    for path, task in reqs:
        try:
            out.append(local_row(path, task))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
            out.append(UNKNOWN)
    return out


def locator(host, job):
    if host == CLUSTER:
        script = Path(job.get("script") or "")
        match = re.fullmatch(r"\d+_(\d{1,6})", str(job.get("id")))
        if not match or script.parent.name != "packet" or script.parent.parent.name != "tree":
            return None
        campaign, task = str(script.parent.parent / "campaign"), int(match[1])
        # The scheduler may show the storage under a second path.
        campaign = campaign.replace(CLUSTER_WORK_ALIAS + "/", CLUSTER_WORK + "/", 1)
    else:
        args = shlex.split(job.get("command") or "")
        if not any(args[i:i+3] == ["-m", SIM_PACKAGE, "run"] for i in range(len(args))):
            return None
        campaign = args[args.index("--campaign")+1]
        token = args[args.index("--task")+1]
        if not re.fullmatch(r"\d{1,6}", token):
            return None
        task = int(token)
    if not SAFE.fullmatch(campaign) or ".." in Path(campaign).parts:
        return None
    return campaign, task


def cluster_rows(reqs):
    # Only stat runs on the login node. Transfer bounded, named JSON via SFTP.
    globs = []
    for campaign, task in reqs:
        root = f"{campaign}/runs/cmp-*.{task:06d}.s*"
        globs.extend(root + "/" + rel for rel in ("run.json", "params_effective.json", "DONE", "ckpt/ckpt_*_s*.sha256", "ckpt/ckpt_*_s*.npz"))
    stat = subprocess.run(["ssh", *SSH, CLUSTER, "stat -c '%Y %s %n' -- " + " ".join(globs)],
                          capture_output=True, text=True, timeout=15)
    files = {}
    for line in stat.stdout.splitlines():
        stamp, size, name = line.split(" ", 2)
        if SAFE.fullmatch(name):
            files[Path(name)] = (int(stamp), int(size))
    with tempfile.TemporaryDirectory(prefix="board-progress-") as tmp:
        downloads = {p: Path(tmp)/str(i) for i, (p, (_, n)) in enumerate(files.items())
                     if p.name in ("run.json", "params_effective.json") and 0 < n <= LIMIT}
        if downloads:
            subprocess.run(["sftp", *SSH, "-q", "-b", "-", CLUSTER], capture_output=True,
                           input="".join(f"-get {p} {dst}\n" for p,dst in downloads.items()), text=True, timeout=25)
        result = []
        for campaign, task in reqs:
            roots = {p.parent for p in files if p.parent.parent == Path(campaign)/"runs"
                     and RUN.fullmatch(p.parent.name) and int(RUN.fullmatch(p.parent.name)[1]) == task}
            if len(roots) != 1:
                result.append(UNKNOWN)
                continue
            root = roots.pop()
            docs = [document(downloads[p]) if p in downloads else {} for p in (root/"run.json", root/"params_effective.json")]
            points = [(int(CKPT.fullmatch(p.name)[2]), stamp) for p, (stamp, _) in files.items()
                      if p.parent == root/"ckpt" and CKPT.fullmatch(p.name) and p.with_suffix(".npz") in files]
            try:
                result.append(project(*docs, root/"DONE" in files, points))
            except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
                result.append(UNKNOWN)
        return result


def read_host(host, reqs):
    if host == CONTROL:
        return safe_local(reqs)
    if host == CLUSTER:
        return cluster_rows(reqs)
    target = os.environ.get("RESBOARD_SERVER", SERVER_SSH) if host == SERVER else WSLHOST
    if not re.fullmatch(r"(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9][A-Za-z0-9.-]*", target):
        return []
    remote = "python3 -B -" if host == SERVER else "wsl python3 -B -"
    source = Path(__file__).read_text() + "\nprint(json.dumps(safe_local(" + repr(reqs) + ")))\n"
    data = subprocess.run(["ssh", *SSH, target, remote], input=source, capture_output=True,
                          text=True, timeout=15, check=True)
    return json.loads(data.stdout)


def populate(snapshot):
    pending = {}
    for host, group in [(CLUSTER, snapshot[CLUSTER]), *snapshot["local"].items()]:
        if host not in (CLUSTER, CONTROL, WSLHOST, SERVER):
            continue
        for job in group.get("jobs") or []:
            running = job.get("state") == "RUNNING" if host == CLUSTER else job.get("pid") is not None
            if not running:
                continue
            job["board_progress"] = UNKNOWN
            try:
                location = locator(host, job)
            except (ValueError, IndexError):
                continue
            if location:
                pending.setdefault(host, {}).setdefault(location, []).append(job)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as workers:
        futures = {workers.submit(read_host, host, list(rows)): rows for host, rows in pending.items()}
        for future, rows in futures.items():
            try:
                values = future.result()
                if len(values) == len(rows):
                    for jobs, value in zip(rows.values(), values):
                        if isinstance(value, (list, tuple)) and len(value) == 2:
                            for job in jobs:
                                job["board_progress"] = value
            except (OSError, subprocess.SubprocessError, ValueError, TypeError):
                continue


# ---- Stage progress of generation campaigns ---- Layout: <root>/CAMPAIGN.json, g00N/s<seed>/label_ref.json (one per
# seed), g00N/COVERAGE.json (coverage passed), <root>/STOP_MENU.json (stopped), g00N/fit/FIT.json (fit written),
# g00N/DECISION.json (CONTINUE / PASS / STOP). Only existence and the decision word are read.
MAX_GEN = 5


def stage_root(job):
    try:
        args = shlex.split(job.get("command") or "")
    except ValueError:
        return None
    root = None
    if "--job" in args and args.index("--job") + 1 < len(args):
        root = str(Path(args[args.index("--job") + 1]).parent)
    else:
        for i, a in enumerate(args):
            if a.endswith("/campaign.py") and i + 2 < len(args):
                root = args[i + 2]
                break
    if not root or not SAFE.fullmatch(root) or ".." in Path(root).parts:
        return None
    return root


def stage_scan(roots):
    out = {}
    for root in roots:
        r = Path(root)
        if not (r / "CAMPAIGN.json").is_file():
            continue
        gens = sorted(p for p in r.glob("g[0-9][0-9][0-9]") if p.is_dir())
        if not gens:
            out[root] = {"gen": 0}
            continue
        g = gens[-1]
        seeds = [p for p in g.glob("s*") if p.is_dir()]
        decision = None
        try:
            if (g / "DECISION.json").is_file() and (g / "DECISION.json").stat().st_size <= 65536:
                text = (g / "DECISION.json").read_text()
                m = re.search(r"\b(CONTINUE|PASS|STOP)\b", text)
                decision = m[1] if m else "?"
        except OSError:
            decision = "?"
        out[root] = {"gen": int(g.name[1:]), "seeds": len(seeds),
                     "labels": sum((p / "label_ref.json").is_file() for p in seeds),
                     "coverage": (g / "COVERAGE.json").is_file(), "stop_menu": (r / "STOP_MENU.json").is_file(),
                     "fit": (g / "fit" / "FIT.json").is_file(), "decision": decision}
    return out


def stage_text(st):
    """'done/total 步（detail）'. One generation = one step per seed label, then
    coverage, fit and validation; total assumes the maximum of MAX_GEN
    generations. A PASS / STOP end or a coverage stop counts as complete, so the
    bar reaches 100% when the campaign ends early."""
    gen, seeds = st.get("gen", 0), st.get("seeds") or 12
    per = seeds + 3
    total = per * MAX_GEN
    if not gen:
        return "0/%d 步（准备中；最多 %d 代）" % (total, MAX_GEN)
    labels = "采标签 %d/%d" % (st["labels"], st["seeds"])
    done = (gen - 1) * per + min(st["labels"], seeds)
    if st["stop_menu"]:
        return "%d/%d 步（第%d代已停：覆盖检查未过；%s）" % (total, total, gen, labels)
    if st["decision"] in ("PASS", "STOP"):
        return "%d/%d 步（第%d代验证结论 %s，已结束）" % (total, total, gen, st["decision"])
    if st["decision"]:
        done += 3
        what = "验证结论 " + st["decision"] + "，进入下一代"
    elif st["fit"]:
        done += 2
        what = "验证中"
    elif st["coverage"]:
        done += 1
        what = "拟合中"
    elif st["seeds"] and st["labels"] >= st["seeds"]:
        what = "覆盖检查中"
    else:
        what = "采标签中"
    return "%d/%d 步（第%d代%s；%s；按最多 %d 代计）" % (done, total, gen, what, labels, MAX_GEN)


def stage_host(host, roots):
    if host == CONTROL:
        return stage_scan(roots)
    target = os.environ.get("RESBOARD_SERVER", SERVER_SSH) if host == SERVER else WSLHOST
    remote = "python3 -B -" if host == SERVER else "wsl python3 -B -"
    source = Path(__file__).read_text() + "\nprint(json.dumps(stage_scan(" + repr(sorted(roots)) + ")))\n"
    data = subprocess.run(["ssh", *SSH, target, remote], input=source, capture_output=True,
                          text=True, timeout=15, check=True)
    return json.loads(data.stdout)


def populate_stages(snapshot):
    """Fill board_progress for running local jobs of a generation campaign that
    the slot reader could not place. Failures leave the row unknown."""
    want = {}
    for host, group in snapshot["local"].items():
        if host not in (CONTROL, WSLHOST, SERVER):
            continue
        for job in group.get("jobs") or []:
            if job.get("pid") is None or job.get("board_progress", UNKNOWN) not in (UNKNOWN, None):
                continue
            root = stage_root(job)
            if root:
                want.setdefault(host, {}).setdefault(root, []).append(job)
    for host, roots in want.items():
        try:
            found = stage_host(host, list(roots))
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        for root, jobs in roots.items():
            if root in found:
                for job in jobs:
                    job["board_progress"] = (stage_text(found[root]), None)
