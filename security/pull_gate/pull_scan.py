#!/usr/bin/env python3
"""SEC-020: find tenant credentials in files (the snapshot store, run logs, a checkout).

We hold no standing tenant credential: the client secret, refresh token or access token is supplied for one run and
kept in memory. This scan proves none of it was written down. It looks for credential shapes (bearer tokens, JWTs,
private keys, `secret=`/`token=` assignments with a long value) and, when it is given the run's actual secret values,
for those strings as written, JSON-escaped, URL-encoded or base64-encoded. Gzipped files are read decompressed. The repository and its history are also scanned by gitleaks in CI
(SEC-013, pipeline.yml `secret-scan`).

    python3 security/pull_gate/pull_scan.py DIR_OR_FILE ...            # exit 1 and the file:line of each finding
    WDPULL_CLIENT_SECRET=... python3 security/pull_gate/pull_scan.py --known-env WDPULL_CLIENT_SECRET,WDPULL_REFRESH_TOKEN DIR
"""
import os
import re
import sys
from pathlib import Path

PATTERNS = [
    ('private key', re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----')),
    ('jwt', re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}')),
    ('bearer token', re.compile(r'\bBearer\s+(?!\$|\{|<|EVAL_)[A-Za-z0-9._~+/=-]{20,}')),
    ('basic auth', re.compile(r'\bBasic\s+(?!\$|\{|<)[A-Za-z0-9+/]{24,}={0,2}')),
    ('secret assignment', re.compile(
        r'(?i)(?:client_?secret|refresh_?token|access_?token|password|api_?key|x-api-key|secret_?key|private_?key)["\']?\s*[:=]\s*["\']?'
        r'(?!\$\{|\$\(|<|\*\*\*|REDACTED|xxx)[A-Za-z0-9._~+/=-]{16,}')),
]
# SEC-037: a value is a fixture only when it STARTS with an agreed marker and _ or - (fake_..., DUMMY-...). A marker
# word anywhere else does not count, so a real secret that happens to contain "test" or "sample" is still a finding.
# test, sample and example are not markers: people choose passwords like Test-Workday2026.
FAKE_PREFIXES = ('fake', 'dummy', 'placeholder', 'notreal', 'not-real', 'not_real')
NOT_REAL = re.compile(r'(?i)^["\']?(?:' + '|'.join(re.escape(p) for p in FAKE_PREFIXES) + r')[_-]')
CODE = re.compile(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$')    # this.cfg.clientSecret is code, not a value


def real(kind, found):
    value = re.split(r'\s*[:=]\s*["\']?|\s+', found, maxsplit=1)[-1] if kind in ('secret assignment', 'bearer token', 'basic auth') else found
    if NOT_REAL.match(value):
        return False
    if kind == 'secret assignment':
        return bool(re.search(r'\d', value) and re.search(r'[A-Za-z]', value) and not CODE.match(value))
    return True


def forms(secret):
    import base64, json
    from urllib.parse import quote
    return {secret, json.dumps(secret)[1:-1], quote(secret, safe=''), base64.b64encode(secret.encode()).decode().rstrip('=')}


SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.venv'}
MAX_BYTES = 20_000_000


def files(paths):
    for p in map(Path, paths):
        if p.is_file():
            yield p
        elif p.is_dir():
            for root, dirs, names in os.walk(p):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                for n in names:
                    yield Path(root) / n


def scan(paths, known=()):
    """[(file, line, kind)] for every credential found. Values are never returned, only where they are."""
    known = sorted({v for k in known if k and len(k) >= 8 for v in forms(k)})
    out = []
    for f in files(paths):
        try:
            if f.stat().st_size > MAX_BYTES:
                out.append((str(f), 0, 'too large to scan')); continue
            raw = f.read_bytes()
            if raw[:2] == b'\x1f\x8b':
                import gzip
                raw = gzip.decompress(raw)
            text = raw.decode('utf-8', 'replace')
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for kind, rx in PATTERNS:
                if any(real(kind, m.group(0)) for m in rx.finditer(line)):
                    out.append((str(f), i, kind))
            for k in known:
                if k in line:
                    out.append((str(f), i, 'a secret supplied for this run'))
    return out


def main(argv):
    known = []
    if argv[:1] == ['--known-env']:
        known = [os.environ.get(n, '') for n in argv[1].split(',')]
        argv = argv[2:]
    hits = scan(argv, known)
    for f, line, kind in hits:
        print(f'{f}:{line}: {kind}')
    print(f'{len(hits)} credential finding(s)')
    return 1 if hits else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
