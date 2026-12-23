#!/usr/bin/env python3
"""Access redirect gate.

probe_host() invokes a clean unauthenticated curl for each HTTPS path -
never follows redirects, never sends credentials. classify_response()
parses only the status and the redirect destination. verify_inventory()
rejects incomplete or mismatched inventories and writes a sanitized
redirect matrix: hostname/path, UTC, numeric status, login origin/path with
query and fragment removed, plus the inventory/config/version digests. No
Location query, cookie, raw response header or body ever reaches the output.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from urllib.parse import urlsplit

PATHS = ('/', '/api/board', '/app.js', '/style.css', '/robots.txt')
REDIRECT_STATUSES = (302, 303, 307, 308)
# A disabled host is verified non-serving only by a conclusive disposition:
# a documented disabled HTTP response (404 Not Found, 410 Gone). A transport,
# timeout or TLS failure (-1) or a curl failure with no status (-2) is
# INCONCLUSIVE - it proves the probe failed, not that the host is down - so it
# no longer counts as verified non-serving. Any redirect, 200 or generic
# denial still proves the host serves.
NON_SERVING_STATUSES = (404, 410)

CURL = ('curl', '-q', '--silent', '--show-error', '--noproxy', '*',
        '--proto', '=https', '--connect-timeout', '5', '--max-time', '12',
        '--dump-header', '-', '--output', '/dev/null')


def curl_cmd(url):
    return CURL + (url,)


def run_curl(url, runner=subprocess.run, attempts=3):
    """Retry a transport failure (-1) up to `attempts` times. A timeout proves
    nothing about the protection, so one network blip must not decide the gate.
    Any HTTP answer is returned at once and classified as before."""
    for attempt in range(attempts):
        result = _run_curl_once(url, runner)
        if result[0] != -1:
            return result
        if attempt + 1 < attempts and runner is subprocess.run:
            import time
            time.sleep(3)
    return result


def _run_curl_once(url, runner=subprocess.run):
    """One clean probe. Returns (status, location): status is the numeric
    HTTP status, -1 on timeout/transport failure, -2 on a curl failure;
    location is the raw Location header value or None."""
    try:
        p = runner(curl_cmd(url), capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return -1, None
    if p.returncode != 0:
        return -1, None
    m = re.search(r'^HTTP/\S+\s+(\d{3})', p.stdout, re.MULTILINE)
    status = int(m.group(1)) if m else -2
    location = None
    for ln in p.stdout.splitlines():
        if ln.lower().startswith('location:'):
            location = ln.split(':', 1)[1].strip()
    return status, location


def _has_traversal(path):
    """Conservatively True for raw or encoded traversal and ambiguous
    slash/backslash variants that could normalize a path out of the approved
    login route: a dot-segment (/. or /..), a backslash, or a percent-encoded
    dot or slash."""
    low = path.lower()
    if '\\' in path:
        return True
    if '%2e' in low or '%2f' in low:
        return True
    for seg in path.split('/'):
        if seg in ('.', '..'):
            return True
    return False


def strip_url(url):
    """(hostname, path) with query and fragment removed, or None. Only an
    HTTPS URL on the default port (implicit, or an explicit 443) is accepted:
    a nondefault or malformed port is not the approved origin. The hostname is
    the parsed DNS name only: any URL user-info (user:pass@) is stripped and
    never stored. A traversal or ambiguous path that could normalize out of
    the approved route is rejected, and a malformed port is rejected proof
    rather than an uncaught parser exception."""
    url = url.split('#', 1)[0].split('?', 1)[0]
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != 'https' or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port is not None and port != 443:
        return None
    if _has_traversal(parts.path):
        return None
    return parts.hostname, parts.path


def classify_response(status, location, login_host, login_path):
    """'ok' only for 302/303/307/308 with an HTTPS Location on the exact
    configured Access login host under the exact login path."""
    if status == -1:
        return 'timeout'
    if status in (401, 403):
        return 'status_401_403'
    if status == 200:
        return 'status_200'
    if status not in REDIRECT_STATUSES:
        return 'not_redirect'
    if not location:
        return 'not_redirect'
    parts = strip_url(location)
    if parts is None:
        return 'bad_location'
    host, path = parts
    if host != login_host:
        return 'wrong_origin'
    if not path.startswith(login_path):
        return 'wrong_path'
    return 'ok'


def probe_host(host, paths, login_host, login_path, runner=subprocess.run):
    """Probe every path on one host; return sanitized per-path rows."""
    out = []
    for p in paths:
        status, location = run_curl('https://%s%s' % (host, p), runner)
        row = {
            'host': host,
            'path': p,
            'utc': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'status': status,
            'class': classify_response(status, location, login_host, login_path),
        }
        # Location metadata is persisted only for an approved active redirect:
        # even a valid disabled-host 404 carrying a foreign Location must not
        # persist any Location data.
        if row['class'] == 'ok' and location:
            parts = strip_url(location)
            if parts:
                row['login_origin'] = parts[0]
                row['login_path'] = parts[1]
        out.append(row)
    return out



def verify_platform_robots(host, expected_digest, runner=subprocess.run):
    """This exception is limited to a pinned platform response on this host."""
    if not isinstance(expected_digest, str) or not re.fullmatch(
            r'[a-f0-9]{64}', expected_digest):
        return False
    cmd = tuple(x for x in CURL[:-4]) + (
        '--max-filesize', '4096', '--write-out', '\n%{http_code}',
        'https://%s/robots.txt' % host)
    # Retry a probe that got no complete answer (network blip); a complete
    # answer with a different body or status is final.
    for attempt in range(3):
        try:
            probe = runner(cmd, capture_output=True, timeout=20)
        except (subprocess.TimeoutExpired, OSError):
            probe = None
        if probe is not None and probe.returncode == 0:
            body, _, status = probe.stdout.rpartition(b'\n')
            return (status == b'200' and
                    hashlib.sha256(body).hexdigest() == expected_digest)
        if attempt < 2 and runner is subprocess.run:
            import time
            time.sleep(3)
    return False


def verify_inventory(inventory, out_path, runner=subprocess.run):
    """Reject incomplete or mismatched inventories; write the sanitized
    redirect matrix. Every active host must classify 'ok' on every path.
    Every disabled host needs a recorded reason and a verified non-serving
    result; a disabled host that still serves is a mismatch."""
    if inventory.get('schema') != 1:
        raise SystemExit('inventory schema mismatch')
    login_host = inventory['access_login_host']
    login_path = inventory['access_login_path']
    active = inventory.get('active', [])
    disabled = inventory.get('disabled', [])
    if not active:
        raise SystemExit('inventory has no active hosts')
    rows = []
    problems = []
    for host in active:
        for row in probe_host(host, PATHS, login_host, login_path, runner):
            rows.append(row)
            if row['class'] != 'ok':
                problems.append('%s%s -> %s' % (host, row['path'], row['class']))
    for d in disabled:
        host = d.get('host')
        if not host:
            problems.append('disabled entry without host')
            continue
        if not d.get('reason'):
            problems.append('disabled %s without recorded reason' % host)
        if not d.get('verified_not_serving'):
            problems.append('disabled %s not verified non-serving' % host)
            continue
        for row in probe_host(host, PATHS, login_host, login_path, runner):
            row = dict(row)
            row['disposition'] = 'disabled'
            rows.append(row)
            if (row['path'] == '/robots.txt' and row['status'] == 200 and
                    verify_platform_robots(host, d.get('platform_robots_sha256'), runner)):
                row['class'] = 'accepted_platform_robots'
                continue
            if row['status'] not in NON_SERVING_STATUSES:
                problems.append(
                    'disabled %s not verified non-serving on %s '
                    '(status=%d)' % (host, row['path'], row['status']))
    if problems:
        raise SystemExit('redirect gate FAILED: ' + '; '.join(problems))
    matrix = {
        'schema': 1,
        'utc': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'access_login_host': login_host,
        'access_login_path': login_path,
        'worker_version': inventory.get('worker_version'),
        'inventory_sha256': hashlib.sha256(
            json.dumps(inventory, sort_keys=True,
                       separators=(',', ':')).encode('utf-8')
        ).hexdigest(),
        'rows': rows,
    }
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(matrix, f, indent=1, sort_keys=True)
        f.write('\n')
    return matrix


def normalized_matrix(matrix):
    """The matrix without any wall-clock field, so the proof digest is stable
    across re-runs of the same redirect behavior."""
    m = dict(matrix)
    m.pop('utc', None)
    rows = []
    for r in m.get('rows', []):
        r = dict(r)
        r.pop('utc', None)
        rows.append(r)
    m['rows'] = rows
    return m


def matrix_digest(matrix):
    return hashlib.sha256(json.dumps(
        normalized_matrix(matrix), sort_keys=True,
        separators=(',', ':')).encode('utf-8')).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--live', action='store_true',
                    help='run the real unauthenticated curl matrix')
    ap.add_argument('--inventory', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    if not args.live:
        raise SystemExit('the live gate requires --live')
    with open(args.inventory, 'r', encoding='utf-8') as f:
        inventory = json.load(f)
    verify_inventory(inventory, args.out)
    print('redirect matrix written to %s' % args.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
