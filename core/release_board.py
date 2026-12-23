#!/usr/bin/env python3
"""Release tool for the board (collector, uploader, board tools, Worker).

One command: pause the uploader, install the staged files, deploy the Worker
when its files changed, rebind gate.json / hosts.json / the redirect proof /
the first-upload receipt, verify with the LIVE uploader code, resume, and wait
for a real `success` line. Any failure rolls everything back.

  release_board.py --staged DIR [--staged-board PATH] [--accept-old-format]
                   [--dry-run [--scratch DIR]]

DIR mirrors the target paths (see docs/RELEASE.md):
  DIR/core/<files of core/, also core/tools/>   -> release.code_dir
  DIR/deploy/worker/<files of web/build.py>     -> paths.deploy_dir/worker
  DIR/tests/*.test.mjs   (optional node tests; they import ../worker/page.mjs)

Never prints tokens or account ids. Never deletes a directory.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from settings import CODE_DIR, DEPLOY_DIR, RELEASE_ARCHIVE, UPLOAD_UNIT

sys.dont_write_bytecode = True

HOME = Path.home()
UP = Path(DEPLOY_DIR)      # private files of the uploader + Worker deploy dir
CO = Path(CODE_DIR)        # installed copy of core/, run by the two services
ROOTS = {'core': CO, 'deploy': UP}
CORE_DIRS = ('.', 'tools', 'submit')
ARCH_ROOT = Path(RELEASE_ARCHIVE)
UNIT = UPLOAD_UNIT
WORKER_FILES = ('page.mjs', 'worker.mjs', 'wrangler.toml')   # == upload.WORKER_FILES
# Files of core/ that the collector does not use; a change of any other one needs a fresh board.
NOT_COLLECTOR = {'upload.py', 'filter_board.py', 'verify_access.py', 'release_board.py'}
ET = ZoneInfo('America/New_York')
EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+')


class Fail(Exception):
    pass


# ----------------------------------------------------------------- helpers
def now_et():
    return datetime.now(ET)


def utc_iso(ts=None):
    return (ts or datetime.now(timezone.utc)).strftime('%Y-%m-%dT%H:%M:%SZ')


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def short(h):
    return h[:12] if h else '-'


class Log:
    def __init__(self):
        self.fh = None

    def open(self, path):
        self.fh = open(path, 'a', encoding='utf-8')

    def __call__(self, msg):
        line = '[%s ET] %s' % (now_et().strftime('%H:%M:%S'), EMAIL.sub('<email>', msg))
        print(line, flush=True)
        if self.fh:
            self.fh.write(line + '\n')
            self.fh.flush()


log = Log()


def run(cmd, cwd=None, env=None, timeout=120, check=False):
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Fail('timeout after %ss: %s' % (timeout, ' '.join(map(str, cmd[:4]))))
    if check and p.returncode != 0:
        tail = EMAIL.sub('<email>', (p.stderr or p.stdout or '').strip()[-400:])
        raise Fail('command failed (%d): %s :: %s' % (p.returncode, ' '.join(map(str, cmd[:4])), tail))
    return p


def node_env():
    env = dict(os.environ)
    bins = sorted(glob.glob(str(HOME / '.nvm/versions/node/*/bin')))
    extra = [b for b in bins[-1:] if os.access(os.path.join(b, 'node'), os.X_OK)]
    extra.append(str(HOME / '.npm-global/bin'))
    env['PATH'] = ':'.join(extra + [env.get('PATH', '')])
    return env


def write_atomic(path, data, mode=None):
    path = Path(path)
    if mode is None:
        mode = (path.stat().st_mode & 0o777) if path.exists() else 0o600
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix='.rel.')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_json_str(text, key, new):
    """Replace one string value in raw JSON text; every other byte is kept."""
    pat = re.compile(r'("%s"\s*:\s*")([^"]*)(")' % re.escape(key))
    if len(pat.findall(text)) != 1:
        raise Fail('key %s not found exactly once' % key)
    return pat.sub(lambda m: m.group(1) + new + m.group(3), text)


def py_sub(code, *args, cwd=None, timeout=300):
    """Run python (no bytecode) and return CompletedProcess. The code gets the
    arguments in sys.argv[1:]."""
    return run([sys.executable, '-B', '-c', code] + [str(a) for a in args],
               cwd=cwd, timeout=timeout)


# python snippets that run against the uploader code (code) and the deploy folder (d) of a given tree
PY_BINDING = ("import sys; code,d=sys.argv[1:3]; sys.path.insert(0,code)\n"
              "import upload\n"
              "print(upload.worker_binding(d)[0])\n")
PY_DIGEST = ("import sys,json; sys.path.insert(0,sys.argv[1])\n"
             "import verify_access\n"
             "print(verify_access.matrix_digest(json.load(open(sys.argv[2]))))\n")
PY_BOARD = ("import sys,json\n"
            "d,board,hostsfile=sys.argv[1:4]; sys.path.insert(0,d)\n"
            "import filter_board\n"
            "try:\n"
            "    hosts,_=filter_board.read_ssh_hosts(hostsfile)\n"
            "    payload,digest,gen,counts=filter_board.build_payload(board,hosts)\n"
            "except BaseException as e:\n"
            "    print('%s: %s' % (type(e).__name__, str(e)[:300]), file=sys.stderr); sys.exit(3)\n"
            "print(json.dumps({'bytes':len(payload),'max':filter_board.MAX_PAYLOAD_BYTES,'gen':gen}))\n")
PY_CHECK = ("import sys,json,tempfile\n"
            "code,d,mode=sys.argv[1:4]; sys.path.insert(0,code)\n"
            "import upload\n"
            "try:\n"
            "    cfg=upload.load_config(d+'/live.toml')\n"
            "    gate=upload.load_gate(cfg['gate_file'])\n"
            "    if mode=='receipt':\n"
            "        upload.check_receipt(cfg,gate)\n"
            "    else:\n"
            "        inv=json.load(open(cfg['hosts_inventory']))\n"
            "        hosts,hsha=upload.filter_board.read_ssh_hosts(cfg['ssh_hosts_file'])\n"
            "        upload.check_bindings(cfg,gate,inv,d,hosts_sha=hsha)\n"
            "        if mode=='gate':\n"
            "            upload.run_gate(cfg,gate,matrix_dir=tempfile.mkdtemp(prefix='gatechk_'))\n"
            "except BaseException as e:\n"
            "    print('%s: %s' % (type(e).__name__, str(getattr(e,'code',e) if isinstance(e,SystemExit) else e)[:600]), file=sys.stderr); sys.exit(3)\n"
            "print('ok')\n")


def live_cfg():
    cfg = {}
    for ln in (UP / 'live.toml').read_text(encoding='utf-8').splitlines():
        m = re.match(r'^([A-Za-z0-9_]+)\s*=\s*"(.*)"\s*$', ln.strip())
        if m:
            cfg[m.group(1)] = m.group(2)
    return cfg


# ------------------------------------------------------------------ step 1
def scan_staged(staged):
    staged = Path(staged)
    if not staged.is_dir():
        raise Fail('staged dir not found: %s' % staged)
    items = []
    for entry in sorted(os.listdir(staged)):
        if entry == 'tests':
            continue
        if entry not in ROOTS:
            raise Fail('unexpected top-level entry in staged dir: %s (allowed: %s, tests)'
                       % (entry, ', '.join(ROOTS)))
    for rootname, live_root in ROOTS.items():
        base = staged / rootname
        if not base.is_dir():
            continue
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in ('__pycache__', '.wrangler')]
            rel_dir = os.path.relpath(dirpath, base)
            if rel_dir not in (CORE_DIRS if rootname == 'core' else ('.', 'worker')):
                raise Fail('unsupported staged subdirectory: %s/%s' % (rootname, rel_dir))
            for fn in sorted(files):
                if fn.endswith(('.pyc', '.bak')):
                    continue
                rel = fn if rel_dir == '.' else rel_dir + '/' + fn
                if rel_dir == 'worker' and fn not in WORKER_FILES:
                    raise Fail('unsupported staged worker file: %s' % fn)
                if rootname == 'deploy' and rel_dir == '.':
                    raise Fail('%s: only worker/ of the deploy folder can be staged; its other files are bound by this tool' % fn)
                sp = Path(dirpath) / fn
                lp = live_root / rel
                lsha = sha256_file(lp) if lp.is_file() else None
                ssha = sha256_file(sp)
                status = 'new' if lsha is None else ('same' if lsha == ssha else 'changed')
                items.append({'root': rootname, 'rel': rel, 'staged': sp, 'live': lp,
                              'lsha': lsha, 'ssha': ssha, 'status': status,
                              'bytes': sp.stat().st_size})
    if not items:
        raise Fail('staged dir contains no target files')
    return items


def show_items(items):
    log('step 1: live vs staged')
    for it in items:
        log('  %-8s %-46s live=%s staged=%s %7d B' % (
            it['status'].upper(), '%s/%s' % (it['root'], it['rel']),
            short(it['lsha']), short(it['ssha']), it['bytes']))


# ------------------------------------------------------------------ step 2
def build_merged(items, merged):
    """merged/<root>/... = live managed files overlaid with the staged ones;
    the tree the system will have after the install."""
    for rootname, live_root in ROOTS.items():
        dst = merged / rootname
        for sub in CORE_DIRS if rootname == 'core' else ('worker',):
            (dst / sub).mkdir(parents=True, exist_ok=True)
            if rootname == 'core' and (live_root / sub).is_dir():
                for p in (live_root / sub).iterdir():
                    if p.is_file() and p.suffix in ('.py', '.sh'):
                        shutil.copy2(p, dst / sub / p.name)
        if rootname == 'deploy':
            for fn in WORKER_FILES:
                lp = live_root / 'worker' / fn
                if lp.is_file():
                    shutil.copy2(lp, dst / 'worker' / fn)
    for it in items:
        if it['status'] != 'same':
            shutil.copy2(it['staged'], merged / it['root'] / it['rel'])


def preflight(items, merged, scratch, staged_dir, staged_board, accept_old):
    changed = [i for i in items if i['status'] != 'same']
    log('step 2: offline preflight')
    # 2a syntax
    for it in changed:
        sp, rel = it['staged'], it['rel']
        if rel.endswith('.py'):
            try:
                compile(sp.read_text(encoding='utf-8'), str(sp), 'exec')
            except SyntaxError as e:
                raise Fail('py_compile failed: %s line %s' % (rel, e.lineno))
        elif rel.endswith('.sh'):
            run(['bash', '-n', str(sp)], check=True)
        elif rel.endswith('.mjs'):
            run(['node', '--check', str(sp)], env=node_env(), check=True)
        elif rel.endswith('.toml'):
            try:
                tomllib.loads(sp.read_text(encoding='utf-8'))
            except tomllib.TOMLDecodeError as e:
                raise Fail('wrangler.toml does not parse: %s' % e)
    log('  syntax ok for %d changed file(s)' % len(changed))
    # 2b Worker config still bound to the gate (namespace, host)
    worker_changed = any(i['rel'].startswith('worker/') for i in changed)
    gate = json.loads((UP / 'gate.json').read_text(encoding='utf-8'))
    wr = tomllib.loads((merged / 'deploy/worker/wrangler.toml').read_text(encoding='utf-8'))
    kv = wr.get('kv_namespaces', [])
    if len(kv) != 1 or kv[0].get('binding') != 'BOARD_KV' or kv[0].get('id') != gate['namespace_id']:
        raise Fail('merged wrangler.toml KV binding does not match the gate namespace')
    if wr.get('vars', {}).get('BOARD_HOST') != gate['worker_host']:
        raise Fail('merged wrangler.toml BOARD_HOST does not match the gate host')
    log('  merged wrangler.toml still bound to the gate namespace and host')
    # 2c node tests / wrangler dry-run compile
    wdir = scratch / 'wrangler_check'
    (wdir / 'worker').mkdir(parents=True, exist_ok=True)
    for fn in WORKER_FILES:
        shutil.copy2(merged / 'deploy/worker' / fn, wdir / 'worker' / fn)
    if worker_changed:
        p = run(['npx', 'wrangler', 'deploy', '--dry-run', '--outdir', str(wdir / 'out')],
                cwd=wdir / 'worker', env=node_env(), timeout=180)
        if p.returncode != 0:
            raise Fail('wrangler deploy --dry-run failed: %s' % EMAIL.sub('<email>', (p.stdout + p.stderr)[-300:]))
        log('  wrangler deploy --dry-run compiles the staged Worker')
    tests = sorted(glob.glob(str(Path(staged_dir) / 'tests' / '*.test.mjs')))
    if tests:
        tdir = wdir / 'tests'
        tdir.mkdir(exist_ok=True)
        for t in tests:
            shutil.copy2(t, tdir / Path(t).name)
        p = run(['node', '--test', str(tdir)], env=node_env(), timeout=300)
        if p.returncode != 0:
            raise Fail('node tests failed:\n' + (p.stdout + p.stderr)[-800:])
        log('  node tests passed (%d file(s))' % len(tests))
    elif worker_changed:
        log('  NOTE: no tests/*.test.mjs staged; only node --check and the wrangler dry-run ran')
    # 2d board validation with the STAGED (merged) uploader code
    cfg = live_cfg()
    code = merged / 'core'
    collector_changed = any(i['root'] == 'core' and '/' not in i['rel'] and i['rel'] not in NOT_COLLECTOR for i in changed)
    boards = []
    if staged_board:
        boards.append(('staged board %s' % staged_board, Path(staged_board)))
    elif collector_changed:
        log('  NOTE: collector staged without --staged-board: its output is only validated after the install (step 7)')
    if accept_old or not collector_changed:
        boards.append(('current live BOARD.web.md', Path(cfg['board_path'])))
    for label, src in boards:
        if not src.is_file():
            raise Fail('%s not found: %s' % (label, src))
        tmpb = scratch / 'boards' / (re.sub(r'\W+', '_', label) + '.d')
        tmpb.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, tmpb / 'BOARD.web.md')       # build_payload keys on this name
        p = py_sub(PY_BOARD, code, tmpb / 'BOARD.web.md', cfg['ssh_hosts_file'])
        if p.returncode != 0:
            raise Fail('%s rejected by the staged uploader code: %s' % (label, p.stderr.strip()[-300:]))
        r = json.loads(p.stdout)
        if r['bytes'] >= r['max']:
            raise Fail('%s payload %d B >= MAX_PAYLOAD_BYTES %d' % (label, r['bytes'], r['max']))
        log('  %s accepted: payload %d B of %d (%.0f%%)' % (label, r['bytes'], r['max'], 100.0 * r['bytes'] / r['max']))
    # 2e the release digest the gate will have to pin
    p = py_sub(PY_BINDING, code, merged / 'deploy')
    if p.returncode != 0:
        raise Fail('worker_binding failed on the merged tree: %s' % p.stderr.strip()[-200:])
    new_digest = p.stdout.strip()
    log('  code_release_sha256 after install: %s (gate has %s)' % (short(new_digest), short(gate['code_release_sha256'])))
    return {'worker_changed': worker_changed, 'collector_changed': collector_changed, 'new_digest': new_digest}


# ------------------------------------------------------------------ step 3
def backup(items, dest):
    targets = [(i['root'], i['rel']) for i in items if i['status'] != 'same']
    extra = [('deploy', n) for n in ('gate.json', 'hosts.json', 'FIRST_UPLOAD.json', 'REDIRECTS.json')]
    manifest = []
    for root, rel in targets + extra:
        src = ROOTS[root] / rel
        if not src.is_file():
            manifest.append('%s/%s\t-\t(absent: new file)' % (root, rel))
            continue
        d = dest / root / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, d)
        manifest.append('%s/%s\t%s' % (root, rel, sha256_file(src)))
    (dest / 'before.sha256').write_text('\n'.join(manifest) + '\n', encoding='utf-8')
    return [(r, p) for r, p in targets] + extra


def new_backup_dir():
    day = now_et().strftime('%Y-%m-%d')
    hm = now_et().strftime('%H%M')
    base = ARCH_ROOT / day / ('board_release_' + hm)
    n, d = 1, base
    while d.exists():
        n += 1
        d = Path(str(base) + '_%d' % n)
    d.mkdir(parents=True)
    return d


# ---------------------------------------------------------- service control
def unit_active():
    return run(['systemctl', '--user', 'is-active', UNIT]).stdout.strip() == 'active'


def stop_uploads():
    run(['systemctl', '--user', 'stop', UNIT], check=True, timeout=60)
    if unit_active():
        raise Fail('uploader still active after stop')
    log('  uploader stopped (%s)' % UNIT)


def start_uploads():
    run(['systemctl', '--user', 'start', UNIT], check=True, timeout=60)
    log('  uploader started (%s)' % UNIT)


def journal_since(since_iso):
    out = run(['journalctl', '--user', '-u', UNIT, '-n', '500', '-o', 'cat', '--no-pager'], timeout=30).stdout
    rows = []
    for ln in out.splitlines():
        m = re.match(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (\w+) ?(.*)', ln)
        if m and m.group(1) >= since_iso:
            rows.append((m.group(1), m.group(2), m.group(3)))
    return rows


BAD = {'gate_failed', 'invalid_source', 'hold', 'failed', 'false_success', 'http_error'}


def wait_success(since_iso, timeout):
    log('  waiting up to %ds for an uploader `success` line' % timeout)
    end = time.time() + timeout
    seen = set()
    while time.time() < end:
        for ts, outcome, rest in journal_since(since_iso):
            if (ts, outcome) in seen:
                continue
            seen.add((ts, outcome))
            if outcome == 'success':
                log('  uploader: %s success %s' % (ts, rest[:60]))
                return
            if outcome in BAD:
                raise Fail('uploader reported %s: %s' % (outcome, rest[:200]))
            log('  uploader: %s %s (waiting)' % (ts, outcome))
        time.sleep(10)
    raise Fail('no uploader success line within %ds' % timeout)


# ------------------------------------------------------------------ Worker
def deployed_versions():
    p = run(['npx', 'wrangler', 'deployments', 'list'], cwd=UP / 'worker', env=node_env(), timeout=150)
    if p.returncode != 0:
        raise Fail('wrangler deployments list failed: %s' % EMAIL.sub('<email>', (p.stderr or p.stdout)[-200:]))
    ids = re.findall(r'Version\(s\):\s+\(\d+%\)\s+([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})', p.stdout)
    if not ids:
        raise Fail('no version id in wrangler deployments list')
    return ids[-1]


def wrangler_deploy(message):
    p = run(['npx', 'wrangler', 'deploy', '--message', message], cwd=UP / 'worker', env=node_env(), timeout=420)
    keep = [EMAIL.sub('<email>', l) for l in (p.stdout + p.stderr).splitlines()
            if re.search(r'Uploaded|Deployed|Version ID|workers\.dev|ERROR|Error', l)]
    for l in keep[:8]:
        log('  wrangler: ' + l.strip())
    if p.returncode != 0:
        raise Fail('wrangler deploy failed (%d)' % p.returncode)


# ------------------------------------------------------------------ rebind
def norm_rows(matrix):
    rows = []
    for r in matrix.get('rows', []):
        r = dict(r)
        r.pop('utc', None)
        rows.append(json.dumps(r, sort_keys=True))
    return sorted(rows)


def rebind(new_version, baseline_redirects, work):
    """Pin gate.json, hosts.json, the redirect proof and the receipt to the
    files and Worker version that are live now."""
    gate_p, hosts_p = UP / 'gate.json', UP / 'hosts.json'
    p = py_sub(PY_BINDING, CO, UP)
    if p.returncode != 0:
        raise Fail('worker_binding failed: %s' % p.stderr.strip()[-200:])
    digest = p.stdout.strip()
    gt = gate_p.read_text(encoding='utf-8')
    ht = hosts_p.read_text(encoding='utf-8')
    gt = set_json_str(gt, 'code_release_sha256', digest)
    gt = set_json_str(gt, 'worker_version', new_version)
    ht = set_json_str(ht, 'worker_version', new_version)
    write_atomic(hosts_p, ht.encode('utf-8'))
    write_atomic(gate_p, gt.encode('utf-8'))
    log('  rebound code_release_sha256=%s worker_version=%s (gate.json and hosts.json)' % (short(digest), new_version[:8]))
    out = work / 'REDIRECTS.new.json'
    p = run([sys.executable, '-B', str(CO / 'verify_access.py'), '--live',
             '--inventory', str(hosts_p), '--out', str(out)], timeout=900)
    if p.returncode != 0:
        raise Fail('verify_access --live failed: %s' % (p.stderr or p.stdout).strip()[-400:])
    new = json.loads(out.read_text(encoding='utf-8'))
    old = json.loads(baseline_redirects.read_text(encoding='utf-8'))
    ro, rn = norm_rows(old), norm_rows(new)
    if ro != rn:
        a, b = set(ro), set(rn)
        gone = [json.loads(x) for x in sorted(a - b)][:4]
        add = [json.loads(x) for x in sorted(b - a)][:4]
        def fmt(r):
            return '%s%s status=%s class=%s' % (r.get('host'), r.get('path'), r.get('status'), r.get('class'))
        raise Fail('access protection changed: %d row(s) differ (before: %s | after: %s); proof NOT re-pinned'
                   % (len(a ^ b), '; '.join(map(fmt, gone)) or '-', '; '.join(map(fmt, add)) or '-'))
    log('  verify_access --live: %d rows identical to the previous REDIRECTS.json (status/class/redirect)' % len(rn))
    p = py_sub(PY_DIGEST, CO, out)
    if p.returncode != 0:
        raise Fail('matrix_digest failed: %s' % p.stderr.strip()[-200:])
    proof = p.stdout.strip()
    gt = set_json_str(gate_p.read_text(encoding='utf-8'), 'redirect_proof_sha256', proof)
    write_atomic(gate_p, gt.encode('utf-8'))
    shutil.copy2(out, UP / 'REDIRECTS.json')
    log('  redirect_proof_sha256 re-pinned to %s' % short(proof))
    # the first-upload receipt pins the sha256 of gate.json; without this a
    # restart of the uploader refuses to start ("receipt does not match the gate")
    rec_p = UP / 'FIRST_UPLOAD.json'
    rt = set_json_str(rec_p.read_text(encoding='utf-8'), 'gate_sha256', sha256_file(gate_p))
    write_atomic(rec_p, rt.encode('utf-8'))
    log('  FIRST_UPLOAD.json gate_sha256 re-pinned to the new gate.json')
    for mode in ('receipt', 'bindings'):
        p = py_sub(PY_CHECK, CO, UP, mode)
        if p.returncode != 0:
            raise Fail('live uploader check_%s failed: %s' % (mode, p.stderr.strip()[-300:]))
    log('  live upload.check_receipt and check_bindings pass')
    p = py_sub(PY_CHECK, CO, UP, 'gate', timeout=900)
    if p.returncode != 0:
        raise Fail('live uploader redirect gate failed: %s' % p.stderr.strip()[-400:])
    log('  live upload.run_gate passes (digest equals the pinned proof)')


# ---------------------------------------------------------------- board wait
def wait_boards(board_path, since, count, timeout, code, work, hosts_file):
    log('  waiting up to %ds for %d fresh BOARD.web.md from the collector' % (timeout, count))
    end = time.time() + timeout
    seen_mtime, ok = since, 0
    while time.time() < end:
        try:
            mt = os.stat(board_path).st_mtime
        except OSError:
            mt = 0
        if mt > seen_mtime:
            seen_mtime = mt
            d = work / ('board_%d' % int(mt))
            d.mkdir(exist_ok=True)
            shutil.copy2(board_path, d / 'BOARD.web.md')
            p = py_sub(PY_BOARD, code, d / 'BOARD.web.md', hosts_file)
            if p.returncode != 0:
                raise Fail('fresh BOARD.web.md rejected by the live uploader code: %s' % p.stderr.strip()[-300:])
            r = json.loads(p.stdout)
            ok += 1
            log('  fresh board %d/%d accepted: payload %d B of %d' % (ok, count, r['bytes'], r['max']))
            if ok >= count:
                return
        time.sleep(5)
    raise Fail('collector wrote %d of %d fresh BOARD.web.md within %ds (projection failing?)' % (ok, count, timeout))


# ----------------------------------------------------------------- rollback
class Ctx:
    backup_dir = None
    files = []          # (root, rel) backed up
    touched = False     # anything live may have changed or been stopped
    stopped = False
    pre_version = None
    deployed = False
    was_active = True


def rollback(ctx, success_timeout):
    log('ROLLBACK: restoring %s' % ctx.backup_dir)
    try:
        if unit_active():
            stop_uploads()
        for root, rel in ctx.files:
            bk = ctx.backup_dir / root / rel
            live = ROOTS[root] / rel
            if bk.is_file():
                if not live.is_file() or sha256_file(live) != sha256_file(bk):
                    write_atomic(live, bk.read_bytes(), mode=bk.stat().st_mode & 0o777)
                    log('  restored %s/%s' % (root, rel))
            elif live.is_file():
                live.unlink()                       # a file this release created
                log('  removed new file %s/%s' % (root, rel))
        if ctx.deployed and ctx.pre_version:
            cur = deployed_versions()
            if cur != ctx.pre_version:
                p = run(['npx', 'wrangler', 'rollback', ctx.pre_version, '--yes', '--message',
                         'board release rollback'], cwd=UP / 'worker', env=node_env(), timeout=300)
                if p.returncode != 0 or deployed_versions() != ctx.pre_version:
                    raise Fail('wrangler rollback to %s failed' % ctx.pre_version[:8])
                log('  Worker rolled back to version %s' % ctx.pre_version[:8])
        p = py_sub(PY_CHECK, CO, UP, 'gate', timeout=900)
        if p.returncode != 0:
            raise Fail('restored state fails the live gate: %s' % p.stderr.strip()[-300:])
        p = py_sub(PY_CHECK, CO, UP, 'receipt')
        if p.returncode != 0:
            raise Fail('restored receipt check failed: %s' % p.stderr.strip()[-300:])
        log('  restored binding passes the live gate')
        hold = UP / 'HOLD'
        if hold.exists():
            dst = ctx.backup_dir / 'HOLD_after_failed_release.json'
            shutil.move(str(hold), str(dst))
            log('  HOLD flag written during the failed release moved to %s (gate re-proven)' % dst)
        t0 = utc_iso()
        if ctx.was_active:
            start_uploads()
            wait_success(t0, success_timeout)
        log('ROLLBACK COMPLETE: previous release is live again and uploads confirmed.')
        return True
    except BaseException as e:
        log('ROLLBACK FAILED: %s' % (e,))
        log('MANUAL: files are in %s ; uploader left stopped; see docs/RELEASE.md "Manual recovery".' % ctx.backup_dir)
        return False


# --------------------------------------------------------------------- main
def release(args, ctx):
    t_start = time.time()
    items = scan_staged(args.staged)
    show_items(items)
    changed = [i for i in items if i['status'] != 'same']
    if not changed:
        raise Fail('REFUSED: nothing changed (every staged file is identical to its live file)')
    dry = args.dry_run
    if dry:
        scratch = Path(args.scratch) if args.scratch else Path(tempfile.mkdtemp(prefix='board_release_dry_'))
        scratch.mkdir(parents=True, exist_ok=True)
        dest = scratch / 'backup'
        dest.mkdir(exist_ok=True)
        work = scratch / 'work'
    else:
        dest = new_backup_dir()
        scratch = dest / 'work'
        work = scratch
    work.mkdir(parents=True, exist_ok=True)
    log.open(dest / 'release.log')
    log('%s: staged=%s  backup/scratch=%s' % ('DRY-RUN' if dry else 'LIVE RELEASE', args.staged, dest))
    if (UP / 'HOLD').exists():
        raise Fail('a HOLD flag is present: check the sign-in of the page and remove the flag before a release')
    if not dry and not unit_active():
        raise Fail('%s is not active; start it and let it upload once before a release' % UNIT)

    merged = scratch / 'merged'
    build_merged(items, merged)
    plan = preflight(items, merged, scratch, args.staged, args.staged_board, args.accept_old_format)
    gate = json.loads((UP / 'gate.json').read_text(encoding='utf-8'))
    # live state facts that matter for the rebind and a later restart
    p = py_sub(PY_CHECK, CO, UP, 'receipt')
    receipt_ok = p.returncode == 0
    if not receipt_ok:
        log('  WARN: live FIRST_UPLOAD.json does not match live gate.json (%s) - a restart of the uploader would fail now; the rebind re-pins it'
            % p.stderr.strip()[-120:])
    try:
        pre_version = deployed_versions()
    except Fail as e:
        if not dry:
            raise
        pre_version = None
        log('  WARN (dry-run): cannot read Worker versions: %s' % e)
    if pre_version and pre_version != gate['worker_version']:
        msg = 'Worker live version %s differs from gate.json %s' % (pre_version[:8], gate['worker_version'][:8])
        if not dry:
            raise Fail(msg + ' - fix the binding first')
        log('  WARN: ' + msg)

    # step 3
    log('step 3: backup of live files')
    ctx.backup_dir = dest
    ctx.files = backup(items, dest)
    ctx.pre_version = pre_version
    (dest / 'staged.sha256').write_text(''.join('%s\t%s/%s\n' % (i['ssha'], i['root'], i['rel']) for i in items),
                                        encoding='utf-8')
    log('  %d file(s) backed up (before.sha256 written)' % len(ctx.files))

    # the plan
    log('PLAN%s:' % (' (dry-run: nothing below is executed)' if dry else ''))
    log('  4 pause   : systemctl --user stop %s (restarted at step 7; the uploader imports its Python once, so a restart is also what loads new uploader code)' % UNIT)
    log('  5 install : %d file(s): %s' % (len(changed), ', '.join('%s/%s' % (i['root'], i['rel']) for i in changed)))
    if plan['worker_changed']:
        log('  5 deploy  : npx wrangler deploy in %s/worker; new version id from `wrangler deployments list` (now %s)'
            % (UP, (pre_version or '?')[:8]))
    else:
        log('  5 deploy  : skipped (Worker files unchanged)')
    log('  6 rebind  : code_release_sha256 %s -> %s%s' % (short(gate['code_release_sha256']), short(plan['new_digest']),
                                                         '' if plan['worker_changed'] else ' (unchanged)'))
    log('              worker_version in gate.json AND hosts.json -> %s' %
        ('<new id from deploy>' if plan['worker_changed'] else 'unchanged'))
    log('              verify_access.py --live; rows must equal the previous REDIRECTS.json, then re-pin redirect_proof_sha256;')
    log('              re-pin FIRST_UPLOAD.json gate_sha256 (live receipt currently %s); check_receipt/check_bindings/run_gate on live code'
        % ('matches' if receipt_ok else 'DOES NOT match'))
    nfresh = 2 if plan['collector_changed'] else 1
    log('  7 verify  : wait for %d fresh BOARD.web.md and validate with the live uploader code; start uploader; wait for `success`' % nfresh)
    log('  8 rollback: on any failure restore the backup, %s, restore gate/hosts/receipt, restart, confirm `success`'
        % ('wrangler rollback to ' + (pre_version or '?')[:8] if plan['worker_changed'] else 'no Worker change to undo'))
    if dry:
        log('DRY-RUN DONE: no live file touched, no service touched. Scratch: %s' % scratch)
        return 0

    # ---- live execution
    ctx.touched = True
    log('step 4: pause uploads')
    stop_uploads()
    ctx.stopped = True
    baseline = work / 'REDIRECTS.before.json'
    shutil.copy2(UP / 'REDIRECTS.json', baseline)
    log('step 5: install')
    for it in changed:
        mode = (it['live'].stat().st_mode & 0o777) if it['live'].exists() else \
            (0o700 if it['rel'].endswith('.sh') else 0o600)
        write_atomic(it['live'], it['staged'].read_bytes(), mode=mode)
        log('  installed %s/%s' % (it['root'], it['rel']))
    t_install = time.time()
    new_version = gate['worker_version']
    if plan['worker_changed']:
        ctx.deployed = True
        wrangler_deploy('board release %s' % now_et().strftime('%Y%m%d-%H%M'))
        new_version = deployed_versions()
        if new_version == pre_version:
            raise Fail('wrangler deploy produced no new Worker version')
        log('  new Worker version %s' % new_version[:8])
        time.sleep(5)
    log('step 6: rebind')
    rebind(new_version, baseline, work)
    log('step 7: verify and resume')
    cfg = live_cfg()
    wait_boards(cfg['board_path'], t_install, nfresh, args.board_timeout, CO, work, cfg['ssh_hosts_file'])
    t0 = utc_iso()
    start_uploads()
    ctx.stopped = False
    wait_success(t0, args.upload_timeout)
    log('RELEASE OK in %d s. Backup: %s' % (time.time() - t_start, dest))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--staged', required=True, help='staged directory mirroring the target paths')
    ap.add_argument('--staged-board', help='BOARD.web.md built by the staged collector (validated with the staged uploader code)')
    ap.add_argument('--accept-old-format', action='store_true',
                    help='also validate the current live BOARD.web.md with the staged uploader copy even when the collector changes')
    ap.add_argument('--dry-run', action='store_true', help='steps 1-3 into a scratch dir and print the plan; touches nothing live')
    ap.add_argument('--scratch', help='scratch dir for --dry-run (default: new temp dir)')
    ap.add_argument('--board-timeout', type=int, default=300)
    ap.add_argument('--upload-timeout', type=int, default=480)
    args = ap.parse_args(argv)
    ctx = Ctx()
    try:
        rc = release(args, ctx)
        return rc
    except BaseException as e:      # Fail, KeyboardInterrupt, anything unexpected
        msg = str(e) if isinstance(e, Fail) else '%s: %s' % (type(e).__name__, e)
        log('FAIL: %s' % msg)
        if ctx.touched and not args.dry_run:
            ok = rollback(ctx, args.upload_timeout)
            return 1 if ok else 3
        log('no live change was made.')
        return 2 if msg.startswith('REFUSED') else 1


if __name__ == '__main__':
    sys.exit(main())
