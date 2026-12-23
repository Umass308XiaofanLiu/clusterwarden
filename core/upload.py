#!/usr/bin/env python3
"""Uploader of the board to a Cloudflare KV namespace.

Offline filter and digest comparison precede the live gate. seed and loop
are explicit live subcommands with local, reviewed gate files. The uploader
takes an exclusive flock for the lifetime of either subcommand, creates its
own PID file only while running and clears only its own PID entry. A tick
waits for the next five-minute slot, performs one bounded read/filter/digest
and skips when unchanged; when changed it re-runs the approved anonymous
redirect gate before the PUT. State (digest + source time) is persisted
atomically only after a 2xx reply with JSON success:true. Ambiguous
responses, timeouts, quota failures or invalid sources leave the last
committed state unchanged; a retry is scheduled on the next slot. Logs carry
UTC time, source time, digest and a safe reason/status - never the payload,
an auth value or a raw HTTP response.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone

import filter_board
import verify_access

from settings import DEPLOY_DIR, LOCK_DIR

WORKER_FILES = ('worker/wrangler.toml', 'worker/worker.mjs', 'worker/page.mjs')


class UploadError(Exception):
    pass


def utcnow_iso(now=None):
    return (now or datetime.now(timezone.utc)).strftime('%Y-%m-%dT%H:%M:%SZ')


def parse_iso(ts):
    return datetime.strptime(ts, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)


def canonical_utc(ts):
    """True when ts is a canonical, real UTC instant: it matches the shape,
    parses, and round-trips to the same string. Impossible dates such as
    Feb 30, which a lenient parser would normalize, are rejected."""
    if not isinstance(ts, str) or not re.fullmatch(
            r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z', ts):
        return False
    try:
        dt = parse_iso(ts)
    except ValueError:
        return False
    return dt.strftime('%Y-%m-%dT%H:%M:%SZ') == ts


# The one fixed, owner-only runtime root for the pinned destination lock. It
# is independent of the configurable state path and the PID path, so two
# contenders for the same account/namespace/key always share this one root.
LOCK_ROOT = LOCK_DIR


def _validate_lock_root(root):
    """Ensure the fixed lock root is a real, owner-only, no-symlink directory
    owned by this user, creating it if absent. A symlink, a non-directory, a
    foreign owner or non owner-only permissions are all refused before any
    lock is taken."""
    if os.path.islink(root):
        raise UploadError('lock root is a symlink')
    if os.path.exists(root):
        st = os.lstat(root)
        if not stat.S_ISDIR(st.st_mode):
            raise UploadError('lock root is not a directory')
        if st.st_uid != os.getuid():
            raise UploadError('lock root is not owned by this user')
        if stat.S_IMODE(st.st_mode) != 0o700:
            raise UploadError('lock root is not owner-only')
    else:
        os.makedirs(root, exist_ok=True)
        os.chmod(root, 0o700)


def destination_lock_path(config):
    """The one canonical destination lock, pinned to the fixed owner-only
    runtime root and independent of the state and PID paths. The lock name is
    the validated account, namespace and board-current key, so two contenders
    for the same destination always contend on this one lock regardless of
    their state or PID paths, and a production lock can never be omitted or
    caller-overridden."""
    _validate_lock_root(LOCK_ROOT)
    name = 'lock-%s-%s-%s.lock' % (config['account_id'],
                                   config['namespace_id'],
                                   config['kv_key'])
    return os.path.join(LOCK_ROOT, name)


def load_config(path):
    """Minimal flat TOML reader for the reviewed live.toml schema:
    key = "string" or key = integer, one per line, '#' comments."""
    cfg = {}
    with open(path, 'r', encoding='utf-8') as f:
        for ln in f:
            ln = ln.strip()
            if not ln or ln.startswith('#'):
                continue
            m = re.match(r'^([A-Za-z0-9_]+)\s*=\s*(.+)$', ln)
            if not m:
                raise UploadError('unparseable config line')
            key, val = m.group(1), m.group(2).strip()
            if val.startswith('"') and val.endswith('"') and len(val) >= 2:
                cfg[key] = val[1:-1]
            else:
                cfg[key] = int(val)
    if cfg.get('schema') != 1:
        raise UploadError('config schema mismatch')
    for k in ('board_path', 'ssh_hosts_file', 'account_id', 'namespace_id',
              'kv_key', 'api_token_file', 'hosts_inventory', 'gate_file',
              'seed_receipt', 'state_file'):
        if k not in cfg:
            raise UploadError('config missing key %s' % k)
    return cfg


def _worker_bytes(base_dir):
    """The exact bytes of the deploy files, read once. Both the release
    digest and the wrangler.toml parse use these same bytes, so the config
    that is pinned is the config that is hashed."""
    out = {}
    for rel in WORKER_FILES:
        with open(os.path.join(base_dir, rel), 'rb') as f:
            out[rel] = f.read()
    return out


def release_digest(base_dir):
    """SHA-256 over the (relative path, file sha256) pairs of the deploy
    files, in WORKER_FILES order. This is what the gate's
    code_release_sha256 pins."""
    data = _worker_bytes(base_dir)
    parts = ['%s %s' % (rel, hashlib.sha256(data[rel]).hexdigest())
             for rel in WORKER_FILES]
    return hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()


def load_wrangler(base_dir):
    """Parse the sealed Worker config from the same bytes the release digest
    covers. Returns the tomllib dict; raises UploadError when the file is
    missing or malformed."""
    import tomllib
    data = _worker_bytes(base_dir)['worker/wrangler.toml']
    try:
        return tomllib.loads(data.decode('utf-8'))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise UploadError('wrangler.toml is malformed: %s'
                          % e.__class__.__name__)


def worker_binding(base_dir):
    """Read the deploy set once and return (digest, wrangler_dict). Both are
    derived from that single byte set, so the binding that is checked is the
    binding that is pinned by the digest: a later, different read cannot
    supply a different namespace or host."""
    import tomllib
    data = _worker_bytes(base_dir)
    parts = ['%s %s' % (rel, hashlib.sha256(data[rel]).hexdigest())
             for rel in WORKER_FILES]
    digest = hashlib.sha256('\n'.join(parts).encode('utf-8')).hexdigest()
    try:
        wr = tomllib.loads(data['worker/wrangler.toml'].decode('utf-8'))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise UploadError('wrangler.toml is malformed: %s'
                          % e.__class__.__name__)
    return digest, wr


def load_gate(path):
    with open(path, 'r', encoding='utf-8') as f:
        gate = json.load(f)
    if gate.get('schema') != 1:
        raise UploadError('gate schema mismatch')
    for k in ('code_release_sha256', 'account_id', 'namespace_id',
              'worker_version', 'redirect_proof_sha256', 'board_path',
              'ssh_hosts_sha256', 'worker_host'):
        if k not in gate:
            raise UploadError('gate missing key %s' % k)
    return gate


def check_bindings(config, gate, inventory, base_dir, hosts_sha=None):
    """All proof/config/release bindings must match; the live destination is the dedicated board namespace and exact key.
    The board path and the SSH denylist are pinned to the reviewed release: any other value is refused. When hosts_sha
    is supplied it is the hash of the same bounded no-follow snapshot the payload was built from, so the denylist is
    not re-opened between verifying and using it."""
    # Read the deploy set once and derive both the release digest and the
    # parsed Worker config from that same byte set, so a later, different
    # read cannot supply a different namespace or host. The sealed config is
    # pinned to the gate and the uploader before any PUT: exactly one
    # BOARD_KV namespace whose id is the gate's and the uploader's namespace,
    # and a BOARD_HOST that is the gate's worker host and the sole active
    # host. A missing, malformed or mismatched config is refused even when
    # the release digest is correct.
    digest, wr = worker_binding(base_dir)
    if digest != gate['code_release_sha256']:
        raise UploadError('release digest does not match the gate')
    kv = wr.get('kv_namespaces', [])
    if len(kv) != 1 or kv[0].get('binding') != 'BOARD_KV':
        raise UploadError(
            'wrangler.toml must bind exactly one BOARD_KV namespace')
    if kv[0].get('id') != gate['namespace_id'] \
            or kv[0].get('id') != config['namespace_id']:
        raise UploadError(
            'wrangler KV namespace does not match the gate and uploader')
    board_host = wr.get('vars', {}).get('BOARD_HOST')
    if board_host != gate['worker_host']:
        raise UploadError('wrangler BOARD_HOST does not match the gate host')
    if inventory.get('active') != [board_host]:
        raise UploadError('wrangler BOARD_HOST is not the sole active host')
    if config['account_id'] != gate['account_id']:
        raise UploadError('account binding mismatch')
    if config['namespace_id'] != gate['namespace_id']:
        raise UploadError('namespace binding mismatch')
    if config['kv_key'] != 'board-current':
        raise UploadError('kv key is not the pinned board-current')
    if inventory.get('worker_version') != gate['worker_version']:
        raise UploadError('worker version binding mismatch')
    if config['board_path'] != gate['board_path']:
        raise UploadError('board_path is not the pinned release path')
    if hosts_sha is None:
        # Verify the denylist from one bounded, no-follow, regular-file
        # snapshot; the hash is of those exact bytes.
        _hosts, hosts_sha = filter_board.read_ssh_hosts(
            config['ssh_hosts_file'])
    if hosts_sha != gate['ssh_hosts_sha256']:
        raise UploadError('ssh denylist does not match the reviewed release')
    # The canonical Worker host is bound to the approved inventory: the
    # active host list is exactly the gate's recorded host.
    if inventory.get('active') != [gate['worker_host']]:
        raise UploadError(
            'inventory active hosts do not match the approved worker host')


def read_token(path):
    try:
        st = os.lstat(path)
    except OSError:
        raise UploadError('token file unreadable')
    if not stat.S_ISREG(st.st_mode):
        raise UploadError('token file is not a regular file')
    if stat.S_IMODE(st.st_mode) != 0o600:
        raise UploadError('token file is not owner-only 0600')
    with open(path, 'r', encoding='utf-8') as f:
        tok = f.read().strip()
    if not tok:
        raise UploadError('token file is empty')
    return tok


def kv_url(config):
    return ('https://api.cloudflare.com/client/v4/accounts/%s/'
            'storage/kv/namespaces/%s/values/%s'
            % (config['account_id'], config['namespace_id'], config['kv_key']))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise UploadError('redirect refused')


def real_adapter(url, method, body, headers, timeout=15):
    """TLS PUT with bounded timeout and no redirects. Returns (status,
    body_text); status None on timeout/transport failure."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except UploadError:
        raise
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')
    except (urllib.error.URLError, OSError):
        return None, None


def kv_put(config, payload, adapter):
    url = kv_url(config)
    token = read_token(config['api_token_file'])
    headers = {'Authorization': 'Bearer ' + token,
               'Content-Type': 'application/octet-stream'}
    return adapter(url, 'PUT', payload, headers)


def gate_only_timeouts(exc):
    """True only when the redirect gate failed and every listed problem is a
    probe without any HTTP answer (timeout / transport failure)."""
    text = str(exc.code if isinstance(exc.code, str) else '')
    prefix = 'redirect gate FAILED: '
    if not text.startswith(prefix):
        return False
    items = [p.strip() for p in text[len(prefix):].split('; ') if p.strip()]
    return bool(items) and all(p.endswith('-> timeout') or p.endswith('(status=-1)') for p in items)


def run_gate(config, gate, runner=subprocess.run, matrix_dir=None):
    """Re-run the approved anonymous redirect matrix and require its digest
    to equal the gate's recorded proof."""
    with open(config['hosts_inventory'], 'r', encoding='utf-8') as f:
        inventory = json.load(f)
    matrix_dir = matrix_dir or os.path.dirname(config['state_file'])
    os.makedirs(matrix_dir, exist_ok=True)
    matrix_path = os.path.join(matrix_dir, 'REDIRECTS.json')
    matrix = verify_access.verify_inventory(
        inventory, matrix_path, runner=runner)
    digest = verify_access.matrix_digest(matrix)
    if digest != gate['redirect_proof_sha256']:
        raise UploadError('redirect proof digest does not match the gate')
    return matrix_path


def load_state(path):
    if not os.path.exists(path):
        return None
    with open(path, 'r', encoding='utf-8') as f:
        st = json.load(f)
    if st.get('schema') != 1 or 'digest' not in st or 'source_utc' not in st:
        raise UploadError('state file malformed')
    return st


def commit_state(path, digest, source_utc, seed_digest=None,
                 seed_source_utc=None, resource_utc=None):
    st = {'schema': 1, 'digest': digest, 'source_utc': source_utc}
    if resource_utc is not None:
        st['resource_utc'] = resource_utc
    if seed_digest is not None:
        st['seed_digest'] = seed_digest
    if seed_source_utc is not None:
        st['seed_source_utc'] = seed_source_utc
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix='.state.')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(st, f, sort_keys=True)
            f.write('\n')
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def log_line(outcome, source_utc, digest, reason=''):
    print('%s %s source=%s digest=%s reason=%s'
          % (utcnow_iso(), outcome,
             source_utc or '-', digest or '-', reason or '-'), flush=True)


def hold_flag_path(config):
    return os.path.join(os.path.dirname(config['state_file']), 'HOLD')


def check_hold(config):
    """True while the hold flag exists: approved protection was lost and the operator has not re-proven the gate. No
    writes until the operator removes the flag by hand; the uploader never removes it itself."""
    return os.path.exists(hold_flag_path(config))


def write_hold(config, reason):
    d = os.path.dirname(config['state_file'])
    os.makedirs(d, exist_ok=True)
    with open(hold_flag_path(config), 'w', encoding='utf-8') as f:
        json.dump({'utc': utcnow_iso(), 'reason': reason},
                  f, sort_keys=True)
        f.write('\n')


def tick(config, hosts, adapter, runner=subprocess.run, now=None,
         hosts_sha=None):
    """One bounded read/filter/digest; skip when unchanged; re-run the gate
    before any PUT; commit state only on 2xx + success:true. While the
    protection hold flag exists, the tick makes no read, gate call or PUT.
    hosts_sha is the hash of the same denylist snapshot the payload was built
    from; when absent it is verified from one bounded no-follow open."""
    if check_hold(config):
        log_line('hold', None, None, 'protection hold flag present')
        return 'hold'
    state = load_state(config['state_file'])
    try:
        payload, digest, gen_iso, _counts = \
            filter_board.build_payload(config['board_path'], hosts)
    except filter_board.BoardError as e:
        log_line('invalid_source', None, None, e.__class__.__name__)
        return 'invalid_source'
    if state and state['digest'] == digest:
        log_line('skip_unchanged', gen_iso, digest)
        return 'skip_unchanged'
    resource_utc = json.loads(payload)['generated_at']
    if state and (parse_iso(gen_iso) <= parse_iso(state['source_utc']) or
                  parse_iso(resource_utc) < parse_iso(state.get('resource_utc', state['source_utc']))):
        log_line('reject_backwards', gen_iso, digest)
        return 'reject_backwards'
    try:
        gate = load_gate(config['gate_file'])
        with open(config['hosts_inventory'], 'r', encoding='utf-8') as f:
            inventory = json.load(f)
        if hosts_sha is None:
            # Verify the denylist from one bounded, no-follow, regular-file
            # snapshot; the payload above was built from the same bytes.
            _hosts, hosts_sha = filter_board.read_ssh_hosts(
                config['ssh_hosts_file'])
        check_bindings(config, gate, inventory,
                       DEPLOY_DIR,
                       hosts_sha=hosts_sha)
        run_gate(config, gate, runner=runner)
    except (UploadError, filter_board.BoardError, SystemExit, OSError) as e:
        if isinstance(e, SystemExit) and gate_only_timeouts(e):
            # Every problem was a probe that got no HTTP answer even after
            # retries: inconclusive, not a proven loss of protection. Nothing
            # is uploaded on this tick; the next tick re-runs the full gate.
            log_line('gate_inconclusive', gen_iso, digest, 'timeout')
            return 'gate_inconclusive'
        # A failed gate is a loss of approved protection: hold all further writes until the operator re-proves the
        # gate and removes the flag by hand.
        write_hold(config, type(e).__name__)
        log_line('gate_failed', gen_iso, digest, type(e).__name__)
        return 'gate_failed'
    status, body = kv_put(config, payload, adapter)
    if status is None:
        log_line('timeout', gen_iso, digest)
        return 'timeout'
    ok = False
    try:
        ok = json.loads(body).get('success') is True
    except (ValueError, AttributeError):
        ok = False
    if 200 <= status < 300 and ok:
        # A successful tick advances the current generation but preserves the
        # seed's immutable baseline fields, so a restart reconciles to the
        # same baseline.
        prev = load_state(config['state_file']) or {}
        commit_state(config['state_file'], digest, gen_iso,
                     seed_digest=prev.get('seed_digest'),
                     seed_source_utc=prev.get('seed_source_utc'), resource_utc=resource_utc)
        log_line('success', gen_iso, digest)
        return 'success'
    if 200 <= status < 300:
        log_line('false_success', gen_iso, digest, 'status=%d' % status)
        return 'false_success'
    if status == 429:
        log_line('quota', gen_iso, digest, 'status=429')
        return 'quota'
    if 500 <= status < 600:
        log_line('server_error', gen_iso, digest, 'status=%d' % status)
        return 'server_error'
    log_line('http_error', gen_iso, digest, 'status=%d' % status)
    return 'http_error'


def check_receipt(config, gate):
    """The loop requires a valid seed receipt matching the approved gate:
    status success, a 64-hex digest, a canonical UTC time, the pinned key,
    account/namespace bound to the gate, and the gate's own hash."""
    try:
        with open(config['seed_receipt'], 'r', encoding='utf-8') as f:
            rec = json.load(f)
    except (OSError, ValueError) as e:
        raise UploadError('seed receipt missing or malformed: %s'
                          % e.__class__.__name__)
    if rec.get('schema') != 1:
        raise UploadError('receipt schema mismatch')
    if rec.get('status') != 'success':
        raise UploadError('receipt status is not success')
    digest = rec.get('digest')
    if not (isinstance(digest, str)
            and re.fullmatch(r'[0-9a-f]{64}', digest)):
        raise UploadError('receipt digest is not a 64-hex SHA-256')
    # Both the receipt time and the source time must be real, canonical UTC
    # instants that round-trip; a missing or impossible date is refused.
    if not canonical_utc(rec.get('utc')):
        raise UploadError('receipt utc is not a canonical UTC instant')
    if not canonical_utc(rec.get('source_utc')):
        raise UploadError('receipt source_utc is not a canonical UTC instant')
    if rec.get('kv_key') != 'board-current':
        raise UploadError('receipt key is not the pinned board-current')
    if rec.get('account_id') != gate['account_id'] \
            or rec.get('namespace_id') != gate['namespace_id']:
        raise UploadError('receipt does not bind to the approved release')
    with open(config['gate_file'], 'rb') as f:
        gate_sha = hashlib.sha256(f.read()).hexdigest()
    if rec.get('gate_sha256') != gate_sha:
        raise UploadError('receipt does not match the approved gate')


def seed(config, adapter, runner=subprocess.run, now=None,
         lock_path=None, pid_path=None, base_dir=None):
    if check_hold(config):
        raise UploadError(
            'protection hold: writes stopped until the operator re-proves the gate')
    # One persistent lock across seed and loop; the seed holds it for the
    # whole write so a loop cannot start mid-seed.
    fd = acquire_lock(lock_path, pid_path) if lock_path else None
    try:
        gate = load_gate(config['gate_file'])
        with open(config['hosts_inventory'], 'r', encoding='utf-8') as f:
            inventory = json.load(f)
        # One bounded, no-follow, regular-file snapshot of the denylist: the
        # same bytes are hashed for the binding check and parsed for the
        # payload, so nothing is re-opened between verifying and using it.
        hosts, hosts_sha = filter_board.read_ssh_hosts(
            config['ssh_hosts_file'])
        check_bindings(config, gate, inventory,
                       base_dir or DEPLOY_DIR,
                       hosts_sha=hosts_sha)
        payload, digest, gen_iso, _counts = \
            filter_board.build_payload(config['board_path'], hosts)
        try:
            run_gate(config, gate, runner=runner)
        except (SystemExit, UploadError, OSError) as e:
            write_hold(config, type(e).__name__)
            raise UploadError('redirect gate failed: %s' % type(e).__name__)
        status, body = kv_put(config, payload, adapter)
        if status is None or not (200 <= status < 300) \
                or json.loads(body).get('success') is not True:
            # A failed or ambiguous reply leaves everything uncommitted.
            raise UploadError('seed PUT failed (status=%s)' % status)
        with open(config['gate_file'], 'rb') as f:
            gate_sha = hashlib.sha256(f.read()).hexdigest()
        # Commit the durable state first, retaining the seed's timestamp and
        # digest as the loop's immutable baseline; the first unchanged tick
        # then makes no PUT. Only afterwards is the receipt published as the
        # readiness marker. A crash between the two leaves the state without
        # a receipt, so loop entry refuses without a PUT.
        commit_state(config['state_file'], digest, gen_iso,
                     seed_digest=digest, seed_source_utc=gen_iso,
                     resource_utc=json.loads(payload)['generated_at'])
        receipt = {
            'schema': 1,
            'utc': utcnow_iso(now),
            'digest': digest,
            'source_utc': gen_iso,
            'account_id': config['account_id'],
            'namespace_id': config['namespace_id'],
            'kv_key': config['kv_key'],
            'gate_sha256': gate_sha,
            'status': 'success',
        }
        d = os.path.dirname(config['seed_receipt'])
        os.makedirs(d, exist_ok=True)
        rfd, tmp = tempfile.mkstemp(dir=d, prefix='.receipt.')
        with os.fdopen(rfd, 'w', encoding='utf-8') as f:
            json.dump(receipt, f, indent=1, sort_keys=True)
            f.write('\n')
        os.replace(tmp, config['seed_receipt'])
        log_line('success', gen_iso, digest, 'seed')
        return receipt
    finally:
        if fd is not None:
            release_lock(fd, pid_path)


def acquire_lock(lock_path, pid_path):
    """One persistent lock for the lifetime of seed or loop, shared by both
    modes, plus a separate owned PID marker. The lock file is never
    unlinked: its flock is the lock and it survives across runs. The PID
    marker is written by this process only and cleared only when it still
    carries this process's PID. Returns the open lock fd; raises
    UploadError when another uploader holds the lock."""
    d = os.path.dirname(lock_path)
    os.makedirs(d, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise UploadError('lock_held')
    pd = os.path.dirname(pid_path)
    os.makedirs(pd, exist_ok=True)
    with open(pid_path, 'w', encoding='ascii') as f:
        f.write('%d\n' % os.getpid())
    return fd


def release_lock(fd, pid_path):
    """Clear only this process's own PID entry; the lock file itself stays
    in place."""
    try:
        with open(pid_path, 'r', encoding='ascii') as f:
            content = f.read().strip()
        if content == str(os.getpid()):
            os.unlink(pid_path)
    except OSError:
        pass
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    except OSError:
        pass


def wait_for_slot(interval, now_fn, sleep):
    now = now_fn().timestamp()
    boundary = (int(now) // interval + 1) * interval
    delay = boundary - now
    if delay > 0:
        sleep(delay)


def run_loop(config, interval, lock_path, pid_path, adapter,
             runner=subprocess.run,
             now_fn=lambda: datetime.now(timezone.utc), sleep=time.sleep):
    gate = load_gate(config['gate_file'])
    with open(config['hosts_inventory'], 'r', encoding='utf-8') as f:
        inventory = json.load(f)
    # One bounded, no-follow, regular-file denylist snapshot for the whole
    # loop: the same bytes are hashed for the binding check and parsed for
    # every tick's payload, with no second open between verifying and using
    # it.
    hosts, hosts_sha = filter_board.read_ssh_hosts(config['ssh_hosts_file'])
    check_bindings(config, gate, inventory,
                   DEPLOY_DIR,
                   hosts_sha=hosts_sha)
    check_receipt(config, gate)
    # The loop's committed state must carry the seed's immutable baseline and
    # the receipt must reconcile to it; a state without a receipt (a crash
    # between the two commits) refuses loop startup without a PUT.
    st = load_state(config['state_file'])
    if st is None:
        raise UploadError('loop requires a committed seed baseline')
    with open(config['seed_receipt'], 'r', encoding='utf-8') as f:
        rec = json.load(f)
    if st.get('seed_digest') != rec.get('digest') \
            or st.get('seed_source_utc') != rec.get('source_utc'):
        raise UploadError(
            'seed receipt does not reconcile to the state baseline')
    if check_hold(config):
        raise UploadError(
            'protection hold: writes stopped until the operator re-proves the gate')
    fd = acquire_lock(lock_path, pid_path)
    try:
        while True:
            wait_for_slot(interval, now_fn, sleep)
            tick(config, hosts, adapter, runner=runner, hosts_sha=hosts_sha)
    finally:
        release_lock(fd, pid_path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('seed', 'loop'):
        p = sub.add_parser(name)
        p.add_argument('--config', required=True)
        p.add_argument('--gate', required=True)
        p.add_argument('--receipt', required=True)
        p.add_argument('--pid', required=True,
                       help='owned PID marker only; the persistent lock is '
                            'derived from the destination')
        if name == 'loop':
            p.add_argument('--interval', type=int, default=300)
    args = ap.parse_args(argv)
    config = load_config(args.config)
    config['gate_file'] = args.gate
    config['seed_receipt'] = args.receipt
    # The one canonical destination lock, derived from the validated account,
    # namespace and board-current key; it can never be omitted or overridden
    # by the caller. The PID path is only a marker.
    lock_path = destination_lock_path(config)
    try:
        if args.cmd == 'seed':
            seed(config, real_adapter, lock_path=lock_path,
                 pid_path=args.pid)
        else:
            run_loop(config, args.interval, lock_path, args.pid, real_adapter)
    except (UploadError, filter_board.BoardError, SystemExit) as e:
        log_line('failed', None, None, str(e))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
