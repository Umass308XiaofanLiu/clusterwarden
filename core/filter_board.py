#!/usr/bin/env python3
"""Content filter of the public board.

Reads one bounded, strict UTF-8 snapshot of the resource board, parses its
generation header, sanitizes banned content, audits the outgoing text and
builds the canonical KV payload. Local only: no network, no source logs, no
board-adjacent files. The CLI `validate` runs entirely in memory and reports
counts / hash / time only.
"""
import board_detail

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
from datetime import datetime, timedelta, timezone

MAX_SOURCE_BYTES = 1024 * 1024
MAX_PAYLOAD_BYTES = 64 * 1024
FUTURE_TOLERANCE_S = 300
PAST_TOLERANCE_S = 7 * 86400

HEADER_RE = re.compile(
    r'^#\s*Resource board\s+(\d{4})-(\d{2})-(\d{2})\s+'
    r'(\d{2}):(\d{2}):(\d{2})\s+(EST|EDT)\s*$')
UTC_OFFSET_H = {'EST': -5, 'EDT': -4}

ANSI_CSI = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')
ANSI_OSC = re.compile(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)')
ANSI_FE = re.compile(r'\x1b[@-Z\\-_]')

TOKEN_RES = (
    re.compile(r'\bolp_[A-Za-z0-9_\-]{4,}\b'),
    re.compile(r'\bsk-[A-Za-z0-9_\-]{10,}\b'),
    re.compile(r'\bsk_(?:live|test)_[A-Za-z0-9]{10,}\b'),
    re.compile(r'\bgh[pous]_[A-Za-z0-9]{16,}\b'),
    re.compile(r'\bgithub_pat_[A-Za-z0-9_]{16,}\b'),
    re.compile(r'\bxox[baprs]-[A-Za-z0-9\-]{10,}\b'),
    re.compile(r'\bAKIA[A-Z0-9]{12,}\b'),
    re.compile(r'\bAIza[A-Za-z0-9_\-]{20,}\b'),
    re.compile(r'\bhf_[A-Za-z0-9]{16,}\b'),
    re.compile(r'\bglpat-[A-Za-z0-9_\-]{10,}\b'),
)
JWT_RE = re.compile(r'\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]*\b')
BEARER_RE = re.compile(r'\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}', re.IGNORECASE)
AUTH_RE = re.compile(r'\b(?:Proxy[- ])?Authorization\s*[:=]\s*\S+', re.IGNORECASE)
SET_COOKIE_RE = re.compile(r'\bSet-Cookie\s*[:=]\s*\S+', re.IGNORECASE)
COOKIE_RE = re.compile(r'\bCookie\s*[:=]\s*\S+', re.IGNORECASE)
# A pinned session identifier with its value. The value is either a quoted
# string (double or single, with escaped quotes and embedded spaces) or a bare
# token, so a JSON value such as "PHPSESSID": "abc123" is redacted whole, not
# just the equals-assignment form.
SESSION_RE = re.compile(
    r"\b(?:connect\.sid|PHPSESSID|JSESSIONID|session|sid|csrf[-_]?token)"
    r"(?:\"|')?\s*[:=]\s*"
    r"(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|\S+)",
    re.IGNORECASE)
# A dotted remote destination of the form host.example.test:/path (a dotted
# host immediately followed by a colon and a slash path). Ordinary local
# dotted filenames (no colon-slash) are not matched.
SCP_REMOTE_RE = re.compile(
    r'\b[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?'
    r'(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?)+:/\S*')
# A named secret assignment. The value is either a quoted string (double or
# single, with escaped quotes and embedded spaces) or a bare token, so a JSON
# value such as "password": "my secret value" is redacted whole without
# retaining any secret bytes.
SECRET_RE = re.compile(
    r"\b(?:password|passwd|pwd|secret|api[-_]?key|apikey|access[-_]?key|"
    r"private[-_]?key|auth[-_]?token|credential|token)s?(?:\"|')?\s*[:=]\s*"
    r"(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|\S+)",
    re.IGNORECASE)
EMAIL_RE = re.compile(r'\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b')
LINK_RE = re.compile(r'\[[^\]]*\]\(([^)]*)\)')
SSH_CMD_RE = re.compile(r'\b(?:ssh|scp|rsync|rsh|sftp|ssh-copy-id)\b')
DOTTED_RE = re.compile(
    r'\b[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?'
    r'(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?)+\b')
IPV4_RE = re.compile(r'\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}'
                     r'(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b')
IPV6_DOUBLE_RE = re.compile(r'\b[0-9a-fA-F]*:(?:[0-9a-fA-F]{0,4}:)*[0-9a-fA-F]*::'
                            r'(?:[0-9a-fA-F]{0,4}:)*[0-9a-fA-F]*\b')
IPV6_FULL_RE = re.compile(r'\b(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}\b')
USER_AT_RE = re.compile(r'\b[A-Za-z0-9._\-]+@([A-Za-z0-9._:\-]+)\b')


class BoardError(Exception):
    pass


def read_board(path):
    """Return (text, header_line, source_sha256) from one allowlisted regular
    file. One descriptor opened O_NOFOLLOW|O_NONBLOCK: the fstat that proves
    the file is a regular file runs before any read, so a FIFO or other
    nonregular source is refused without blocking, and the bounded read
    describes that same open file, so a swap between the check and the read
    cannot invalidate either. Fails closed on a symlink, a missing file, an
    oversized file or invalid UTF-8."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as e:
        raise BoardError('unreadable source: %s' % e.__class__.__name__)
    try:
        st = os.fstat(fd)
    except OSError as e:
        os.close(fd)
        raise BoardError('unreadable source: %s' % e.__class__.__name__)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise BoardError('source is not a regular file (symlink or other)')
    if st.st_size > MAX_SOURCE_BYTES:
        os.close(fd)
        raise BoardError('source exceeds the bounded read limit')
    with os.fdopen(fd, 'rb') as f:
        raw = f.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise BoardError('source exceeds the bounded read limit')
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise BoardError('source is not valid UTF-8')
    lines = text.split('\n')
    header = lines[0] if lines else ''
    return text, header, hashlib.sha256(raw).hexdigest()


def parse_generation(header, now=None):
    """Parse `# Resource board  YYYY-MM-DD HH:MM:SS EST|EDT`. EST is UTC-05,
    EDT is UTC-04, so fall-back hours stay unambiguous. Fails closed on a
    missing, invalid or implausibly future/old timestamp."""
    m = HEADER_RE.match(header.strip())
    if not m:
        raise BoardError('missing or invalid generation header')
    y, mo, d, hh, mm, ss, zone = m.groups()
    try:
        naive = datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss))
    except ValueError:
        raise BoardError('invalid generation timestamp')
    utc = naive - timedelta(hours=UTC_OFFSET_H[zone])
    utc = utc.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    if utc > now + timedelta(seconds=FUTURE_TOLERANCE_S):
        raise BoardError('implausibly future generation timestamp')
    if utc < now - timedelta(seconds=PAST_TOLERANCE_S):
        raise BoardError('implausibly old generation timestamp')
    return utc


def normalize(text):
    """Line endings to LF; terminal escapes, C0 controls (keep \\n and \\t)
    and invisible format characters removed."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = ANSI_OSC.sub('', text)
    text = ANSI_CSI.sub('', text)
    text = ANSI_FE.sub('', text)
    out = []
    for ch in text:
        if ch in '\n\t':
            out.append(ch)
        elif ord(ch) < 0x20:
            continue
        elif unicodedata.category(ch) == 'Cf':
            continue
        else:
            out.append(ch)
    return ''.join(out)


def inspection_copy(line):
    """A bounded percent/entity-decoded copy for screening encoded forms."""
    t = line
    t = t.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    t = t.replace('&quot;', '"').replace('&apos;', "'").replace('&#39;', "'")
    t = re.sub(r'&#x([0-9a-fA-F]{2,4});',
               lambda m: chr(int(m.group(1), 16)), t)
    t = re.sub(r'&#([0-9]{2,5});', lambda m: chr(int(m.group(1))), t)
    t = re.sub(r'%([0-9a-fA-F]{2})', lambda m: chr(int(m.group(1), 16)), t)
    return t


def _is_ip(tok):
    if IPV4_RE.fullmatch(tok):
        return True
    if '::' in tok and IPV6_DOUBLE_RE.fullmatch(tok):
        return True
    if IPV6_FULL_RE.fullmatch(tok):
        return True
    return False


def _host_re(ssh_hosts):
    if ssh_hosts:
        alts = '|'.join(re.escape(h) for h in sorted(ssh_hosts, key=len, reverse=True))
        return re.compile(r'\b(?:%s)\b' % alts, re.IGNORECASE)
    return None


def _endpoint_span(tok, host_re):
    """True if a bare token is an SSH endpoint form (alias, dotted host, IP)."""
    if host_re and host_re.fullmatch(tok):
        return True
    if DOTTED_RE.fullmatch(tok):
        return True
    if _is_ip(tok):
        return True
    return False


def detect(line, ssh_hosts):
    """Return (spans, line_level) where spans is a list of (start, end, cat)
    and line_level is True when the whole line must be redacted."""
    host_re = _host_re(ssh_hosts)
    alts = ''
    if host_re:
        alts = '|'.join(re.escape(h) for h in
                        sorted(ssh_hosts, key=len, reverse=True))
    spans = []

    def add(s, e, cat):
        if e > s:
            spans.append((s, e, cat))

    for m in LINK_RE.finditer(line):
        add(m.start(), m.end(), 'linkdest')
    for rx in TOKEN_RES:
        for m in rx.finditer(line):
            add(m.start(), m.end(), 'token')
    for m in JWT_RE.finditer(line):
        add(m.start(), m.end(), 'jwt')
    for m in EMAIL_RE.finditer(line):
        add(m.start(), m.end(), 'email')
    for m in SECRET_RE.finditer(line):
        # A named assignment is redacted regardless of the value's character mix: a value of digits only is as
        # sensitive as any other.
        add(m.start(), m.end(), 'secret')
    for m in SESSION_RE.finditer(line):
        add(m.start(), m.end(), 'cookie')
    for m in USER_AT_RE.finditer(line):
        target = m.group(1)
        if host_re and host_re.fullmatch(target.split(':')[0]):
            add(m.start(), m.end(), 'ssh')
        elif DOTTED_RE.fullmatch(target.split(':')[0]) or _is_ip(target.split(':')[0]):
            add(m.start(), m.end(), 'ssh')
    if host_re:
        hp = re.compile(r'\b(%s):(\d{1,5}|/)\b' % alts, re.IGNORECASE)
        for m in hp.finditer(line):
            add(m.start(), m.end(), 'ssh')
        for m in DOTTED_RE.finditer(line):
            rest = line[m.end():]
            pm = re.match(r':\d{1,5}\b', rest)
            if pm:
                add(m.start(), m.end() + len(pm.group(0)), 'ssh')
        for m in IPV4_RE.finditer(line):
            rest = line[m.end():]
            pm = re.match(r':\d{1,5}\b', rest)
            if pm:
                add(m.start(), m.end() + len(pm.group(0)), 'ssh')
    for m in IPV6_DOUBLE_RE.finditer(line):
        add(m.start(), m.end(), 'ssh')
    for cm in SSH_CMD_RE.finditer(line):
        cmd = cm.group(0).lower()
        # For ssh/rsh/ssh-copy-id the destination follows the option
        # arguments, so any non-option token in an endpoint form (dotted
        # host, alias, IP, user@host) is a destination or an option value
        # naming an endpoint and is redacted. For scp/rsync/sftp the first
        # argument may be a local file name, so a bare dotted token there
        # is not an endpoint.
        host_first = cmd in ('ssh', 'rsh', 'ssh-copy-id')
        rest = line[cm.end():]
        for tok in re.finditer(r'\S+', rest):
            t = tok.group(0)
            if t.startswith('-'):
                continue
            s, e = cm.end() + tok.start(), cm.end() + tok.end()
            if '@' in t:
                target = t.partition('@')[2]
                base = target.split(':', 1)[0]
                if (host_re and host_re.fullmatch(base)) \
                        or DOTTED_RE.fullmatch(base) or _is_ip(base):
                    add(s, e, 'ssh')
            elif host_re and host_re.fullmatch(t):
                add(s, e, 'ssh')
            elif host_re and re.match(r'^%s:(\d{1,5}|/)' % alts, t, re.IGNORECASE):
                add(s, e, 'ssh')
            elif _is_ip(t):
                add(s, e, 'ssh')
            elif _is_ip(t.split(':', 1)[0]) and ':' in t:
                add(s, e, 'ssh')
            elif host_first and DOTTED_RE.fullmatch(t):
                add(s, e, 'ssh')
    # A dotted remote destination (host.example.test:/path) is an endpoint
    # regardless of the command, so it is redacted even after ordinary SCP
    # options; ordinary local dotted filenames carry no colon-slash and are
    # left intact.
    for m in SCP_REMOTE_RE.finditer(line):
        add(m.start(), m.end(), 'ssh')
    line_level = False
    for rx in (BEARER_RE, AUTH_RE, SET_COOKIE_RE, COOKIE_RE):
        if rx.search(line):
            line_level = True
            break
    return spans, line_level


def _merge(spans):
    spans = sorted(spans)
    merged = []
    for s, e, cat in spans:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e), merged[-1][2])
        else:
            merged.append((s, e, cat))
    return merged


def sanitize(text, ssh_hosts):
    """Return (clean_text, counts). Redacts matched spans as
    [REDACTED:<cat>]; header-like lines (bearer/authorization/cookie headers)
    are redacted whole, including indented continuations. A hit that appears
    only in a percent/entity-decoded inspection copy redacts its whole line."""
    text = normalize(text)
    lines = text.split('\n')
    counts = {}
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        spans, line_level = detect(line, ssh_hosts)
        dec = inspection_copy(line)
        dec_spans, dec_level = detect(dec, ssh_hosts)
        if line_level or dec_level or (dec_spans and not spans):
            cat = 'line'
            for name, rx in (('bearer', BEARER_RE), ('bearer', AUTH_RE),
                             ('cookie', SET_COOKIE_RE), ('cookie', COOKIE_RE)):
                if rx.search(line) or rx.search(dec):
                    cat = name
                    break
            counts[cat] = counts.get(cat, 0) + 1
            out.append('[REDACTED:%s]' % cat)
            j = i + 1
            while j < len(lines) and lines[j][:1] in (' ', '\t'):
                out.append('[REDACTED:%s]' % cat)
                counts[cat] = counts.get(cat, 0) + 1
                j += 1
            i = j
            continue
        if spans:
            merged = _merge(spans)
            parts = []
            pos = 0
            for s, e, cat in merged:
                parts.append(line[pos:s])
                parts.append('[REDACTED:%s]' % cat)
                counts[cat] = counts.get(cat, 0) + 1
                pos = e
            parts.append(line[pos:])
            out.append(''.join(parts))
        else:
            out.append(line)
        i += 1
    return '\n'.join(out), counts


def _ssh_endpoint(line, host_re, alts):
    """True when the line carries an SSH endpoint form: a denylist alias (with
    an optional port or trailing slash), a dotted host or IPv4 address with a
    port, an IPv6 address, a user@endpoint, or an ssh/rsh/ssh-copy-id command
    whose non-option arguments are endpoint forms. Mirrors the sanitizer's
    precision so ordinary domains and URLs are not flagged."""
    if host_re:
        if re.search(r'\b(%s)(:\d{1,5}|/)\b' % alts, line, re.IGNORECASE):
            return True
    for m in DOTTED_RE.finditer(line):
        if re.match(r':\d{1,5}\b', line[m.end():]):
            return True
    for m in IPV4_RE.finditer(line):
        if re.match(r':\d{1,5}\b', line[m.end():]):
            return True
    if IPV6_DOUBLE_RE.search(line) or IPV6_FULL_RE.search(line):
        return True
    for m in USER_AT_RE.finditer(line):
        target = m.group(1).split(':', 1)[0]
        if (host_re and host_re.fullmatch(target)) \
                or DOTTED_RE.fullmatch(target) or _is_ip(target):
            return True
    for cm in SSH_CMD_RE.finditer(line):
        if cm.group(0).lower() not in ('ssh', 'rsh', 'ssh-copy-id'):
            continue
        for tok in re.finditer(r'\S+', line[cm.end():]):
            t = tok.group(0)
            if t.startswith('-'):
                continue
            base = (t.partition('@')[2] if '@' in t else t).split(':', 1)[0]
            if (host_re and host_re.fullmatch(base)) \
                    or DOTTED_RE.fullmatch(base) or _is_ip(base):
                return True
    # A dotted remote destination (host.example.test:/path) is an endpoint in
    # its own right, independent of the sanitizer's command-token logic.
    if SCP_REMOTE_RE.search(line):
        return True
    return False


def audit(text, ssh_hosts):
    """Independent fail-closed detector over the exact outgoing text and its
    inspection forms. It delegates to neither the detect function nor the
    sanitize function: it re-scans every banned category itself, including
    the passed-in SSH aliases, so a sanitizer miss cannot also blind the
    audit. Returns the sorted list of categories still present; any hit
    blocks the write."""
    hits = set()
    host_re = _host_re(ssh_hosts)
    alts = ''
    if host_re:
        alts = '|'.join(re.escape(h) for h in
                        sorted(ssh_hosts, key=len, reverse=True))
    for form in (text, inspection_copy(text)):
        for ln in form.split('\n'):
            if any(rx.search(ln) for rx in (BEARER_RE, AUTH_RE,
                                            SET_COOKIE_RE, COOKIE_RE)):
                hits.add('line')
            for rx in TOKEN_RES:
                if rx.search(ln):
                    hits.add('token')
            if JWT_RE.search(ln):
                hits.add('jwt')
            if EMAIL_RE.search(ln):
                hits.add('email')
            if SECRET_RE.search(ln):
                hits.add('secret')
            if SESSION_RE.search(ln):
                hits.add('cookie')
            if LINK_RE.search(ln):
                hits.add('linkdest')
            if _ssh_endpoint(ln, host_re, alts):
                hits.add('ssh')
    return sorted(hits)


def build_payload_from(text, header, _src_sha, ssh_hosts):
    """Build the payload from one already-read snapshot. Canonical UTF-8
    JSON, sorted keys, stable separators; the byte limit is validated and
    the SHA-256 is over the exact bytes. The source timestamp is part of
    the content, so an advanced timestamp changes the digest."""
    gen = parse_generation(header)
    legacy, marker, document = text.partition(board_detail.MARKER)
    clean, counts = sanitize(legacy, ssh_hosts)
    hits = audit(clean, ssh_hosts)
    if hits:
        raise BoardError('audit hits remain after sanitize: %s' % ','.join(hits))
    generated_at = gen.strftime('%Y-%m-%dT%H:%M:%SZ')
    obj = {'schema': 1, 'generated_at': generated_at, 'board_text': clean}
    source_utc = generated_at
    if marker:
        try:
            detail = json.loads(document)
            observed = board_detail.validate_detail(detail)
            if observed < gen or observed > datetime.now(timezone.utc) + timedelta(seconds=FUTURE_TOLERANCE_S):
                raise ValueError('implausible observation time')
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
            raise BoardError('invalid detail projection') from exc

        def clean_cell(value):
            if not isinstance(value, str):
                return value
            # Preserve multiline auth/cookie continuation handling. Perform
            # an independent audit after redaction and newline flattening.
            clean_value, marks = sanitize(value, ssh_hosts)
            for key, count in marks.items():
                counts[key] = counts.get(key, 0) + count
            clean_value = ' '.join(clean_value.splitlines()).replace('\t', ' ')
            if audit(clean_value, ssh_hosts):
                raise BoardError('residual redaction hit in detail field')
            return clean_value

        for window in detail['windows']:
            for key in board_detail.WINDOW_FIELDS:
                window[key] = clean_cell(window[key])
        for section in detail['sections']:
            section['note'] = clean_cell(section['note'])
            section['rows'] = [[clean_cell(value) for value in row] for row in section['rows']]
        for group in detail.get('herdr', []):
            for key in ('group', 'ws', 'model'):
                group[key] = clean_cell(group[key])
            group['rows'] = [[clean_cell(value) for value in row] for row in group['rows']]
        try:
            board_detail.validate_detail(detail)  # redacted aliases must still be unique
        except (ValueError, KeyError, TypeError) as exc:
            raise BoardError('invalid sanitized window inventory') from exc
        obj.update(schema=2, **detail)
        source_utc = detail['observed_at']
    payload = json.dumps(obj, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=False).encode('utf-8')
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise BoardError('payload exceeds the 64 KiB byte limit')
    return payload, hashlib.sha256(payload).hexdigest(), \
        source_utc, counts


def build_payload(source, ssh_hosts):
    """Read the source once and build the payload from that single
    snapshot."""
    text, header, src_sha = read_board(source)
    if os.path.basename(source) == "BOARD.web.md" and board_detail.MARKER not in text:
        raise BoardError("missing required detail projection")
    return build_payload_from(text, header, src_sha, ssh_hosts)


def read_ssh_hosts(path):
    """One bounded, no-follow, nonblocking open of the SSH denylist. The
    fstat proves a regular file before any byte is read, and the very same
    bytes are hashed and parsed, so a swap between verifying and using cannot
    supply unpinned bytes. Returns (hosts, sha256)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as e:
        raise BoardError('unreadable denylist: %s' % e.__class__.__name__)
    try:
        st = os.fstat(fd)
    except OSError as e:
        os.close(fd)
        raise BoardError('unreadable denylist: %s' % e.__class__.__name__)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise BoardError('denylist is not a regular file (symlink or other)')
    with os.fdopen(fd, 'rb') as f:
        raw = f.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise BoardError('denylist exceeds the bounded read limit')
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise BoardError('denylist is not valid UTF-8')
    hosts = []
    for ln in text.split('\n'):
        ln = ln.strip()
        if not ln or ln.startswith('#'):
            continue
        hosts.append(ln)
    return hosts, hashlib.sha256(raw).hexdigest()


def load_ssh_hosts(path):
    """The parsed denylist hosts (the CLI path); the uploader uses
    read_ssh_hosts so it can also pin the exact bytes by hash."""
    return read_ssh_hosts(path)[0]


def cmd_validate(args):
    try:
        hosts = load_ssh_hosts(args.ssh_hosts)
        # One read of the source; the source hash, the payload digest and
        # the wire bytes all come from this single snapshot.
        text, header, src_sha = read_board(args.source)
        if args.filter_only:
            gen_iso = 'n/a (filter-only)'
        else:
            gen_iso = parse_generation(header).strftime('%Y-%m-%dT%H:%M:%SZ')
        clean, counts = sanitize(text, hosts)
        hits = audit(clean, hosts)
        if args.filter_only:
            digest = hashlib.sha256(clean.encode('utf-8')).hexdigest()
            size = len(clean.encode('utf-8'))
        else:
            payload, digest, gen_iso, counts = build_payload_from(
                text, header, src_sha, hosts)
            size = len(payload)
    except BoardError as e:
        print('FAIL %s' % e)
        return 2
    print('source_sha256=%s' % src_sha)
    print('generation_utc=%s' % gen_iso)
    for cat in sorted(counts):
        print('redacted_%s=%d' % (cat, counts[cat]))
    print('digest=%s' % digest)
    print('bytes=%d' % size)
    if hits:
        print('FAIL audit hits: %s' % ','.join(hits))
        return 1
    print('PASS')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    v = sub.add_parser('validate', help='in-memory check, no network')
    v.add_argument('--source', required=True)
    v.add_argument('--ssh-hosts', required=True)
    v.add_argument('--filter-only', action='store_true',
                   help='skip generation parsing (alternate layouts)')
    v.set_defaults(fn=cmd_validate)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == '__main__':
    sys.exit(main())
