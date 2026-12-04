#!/usr/bin/env python3
"""SEC-014: the production gate. Print each check as pass or fail with its evidence; exit non-zero on any fail.

    python3 security/gate/gate.py --db <db>                       scan for secret keys, record it, print the checks
    python3 security/gate/gate.py --db <db> --record-backup pitr --artifact <provider backup id> --taken-at <ISO time>
    python3 security/gate/gate.py --db <db> --record-backup dump --file <dump> --taken-at <ISO time>
                                                                  record a backup the provider or a job kept
    python3 security/gate/gate.py --scan-only [paths...]          scan only, no database (CI)

The checks live in the database (core_gate_checks(), core migration 0061), so marking a database production with a
failing check is refused there, not here. This script adds the one check the database cannot make: that no secret
key is in the built front end or in an agent's tool configuration. It reads every text file under the scanned paths
(binary files aside) for a Supabase service-role key (a JWT whose role is service_role, or an sb_secret_ key), a
Postgres URI with a password, and a JWT secret or service-role key assigned to a variable. A missing path, or a
scan that reads no file, fails. It records the commit scanned and prints file names only, never a key.

--db may be a name, a URI or key=value pairs (conn.py: the password reaches psql through the environment). Run it
as the database owner (it records evidence). Exit 0 when every check passes, 1 when any fails, 2 on a usage or
connection error.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from conn import ConnError, connect, psql, redact  # noqa: E402

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
# What a browser or an agent is given: the published site, the Worker, and every agent's tool layer and config.
SCAN = ('public', 'worker', 'mcp', 'ask', 'apps', 'index.html', 'app.js', 'wrangler.jsonc')
SKIP_DIRS = {'node_modules', '.git', '__pycache__'}
JWT = re.compile(r'eyJ[A-Za-z0-9_-]{8,}\.(eyJ[A-Za-z0-9_-]{8,})\.[A-Za-z0-9_-]{8,}')
SECRETS = (
    re.compile(r'\bsb_secret_[A-Za-z0-9_-]{16,}'),
    # A Postgres URI with a password to a named host: not a placeholder password (${VAR}, <password>, ***) and not a
    # local or variable host (localhost, ${PGHOST}: the local runners' own throwaway logins).
    re.compile(r'postgres(?:ql)?://[^:/\s@\'"]+:(?![$<*{%])[^@\s\'"]+@(?![$<{%]|localhost\b|127\.0\.0\.1)'),
    re.compile(r'(?:JWT_SECRET|SERVICE_ROLE_KEY|SERVICE_KEY)["\']?\s*[:=]\s*["\']?[A-Za-z0-9+/=_.-]{32,}', re.I),
)


def jwt_role(payload):
    try:
        return json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4))).get('role')
    except (ValueError, json.JSONDecodeError, AttributeError):
        return None


def files(paths, missing):
    for p in paths:
        full = p if os.path.isabs(p) else os.path.join(ROOT, p)
        if not os.path.exists(full):
            missing.append(p)
        elif os.path.isfile(full):
            yield full
        else:
            for d, dirs, names in os.walk(full):
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
                for n in names:
                    f = os.path.join(d, n)
                    if os.path.isfile(f) and not os.path.islink(f):
                        yield f


def scan(paths=SCAN):
    """(files read, [files holding a key], [paths missing]). Never returns a key."""
    seen, found, missing = 0, [], []
    for f in files(paths, missing):
        try:
            with open(f, 'rb') as fh:
                raw = fh.read()
        except OSError:
            continue
        if b'\0' in raw[:8192]:
            continue   # binary
        text = raw.decode('utf-8', errors='replace')
        seen += 1
        if any(p.search(text) for p in SECRETS) or any(jwt_role(m.group(1)) == 'service_role' for m in JWT.finditer(text)):
            found.append(os.path.relpath(f, ROOT))
    return seen, found, missing


def commit():
    r = subprocess.run(['git', '-C', ROOT, 'rev-parse', 'HEAD'], capture_output=True, text=True)
    if r.returncode:
        return None
    dirty = subprocess.run(['git', '-C', ROOT, 'status', '--porcelain', '--untracked-files=no'], capture_output=True, text=True)
    return r.stdout.strip() + ('+changes' if dirty.stdout.strip() else '')


def scan_result(paths):
    seen, found, missing = scan(paths)
    ok = not found and not missing and seen > 0
    line = f"secret_key: {'pass' if ok else 'FAIL'}: {seen} files read"
    if found:
        line += '; key in ' + ', '.join(found)
    if missing:
        line += '; missing ' + ', '.join(missing)
    detail = {'files': seen, 'found_in': found, 'missing': missing, 'commit': commit(),
              'paths': list(paths), 'public_built': os.path.isdir(os.path.join(ROOT, 'public'))}
    return ok, line, detail


def record(db, kind, ok, detail, at=None):
    payload = json.dumps(detail).replace("'", "''")
    when = f", '{at}'::timestamptz" if at else ''
    psql(db, f"insert into gate_evidence (kind, ok, detail{', at' if at else ''}) values ('{kind}', {str(ok).lower()}, '{payload}'::jsonb{when})")


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--db', help='database: a name, a URI or key=value pairs')
    ap.add_argument('--record-backup', choices=['pitr', 'dump'], help='record a backup the provider or a job kept')
    ap.add_argument('--artifact', help='pitr: the provider\'s backup or restore point id')
    ap.add_argument('--file', help='dump: the dump file that was kept (its sha256 is recorded)')
    ap.add_argument('--taken-at', help='when that backup was taken (ISO 8601, with a zone; not in the future)')
    ap.add_argument('--scan', nargs='+', metavar='PATH', help='paths to scan with --db (default: the shipped front end and agent configs)')
    ap.add_argument('--scan-only', nargs='*', metavar='PATH', help='only scan these paths (default: as --scan)')
    a = ap.parse_args(argv)

    if a.scan_only is not None:
        ok, line, _ = scan_result(a.scan_only or SCAN)
        print(line)
        return 0 if ok else 1
    if not a.db:
        ap.error('--db is required unless --scan-only')
    backup = None
    if a.record_backup:
        if not a.taken_at:
            ap.error('--record-backup needs --taken-at')
        at = datetime.fromisoformat(a.taken_at.replace('Z', '+00:00'))
        if at.tzinfo is None:
            ap.error('--taken-at needs a time zone')
        if at > datetime.now(timezone.utc) + timedelta(minutes=5):
            ap.error('--taken-at is in the future')
        if a.record_backup == 'pitr':
            if not (a.artifact or '').strip():
                ap.error('--record-backup pitr needs --artifact, the provider\'s backup id')
            backup = ({'method': 'pitr', 'artifact': a.artifact.strip()}, at)
        else:
            if not a.file or not os.path.isfile(a.file):
                ap.error('--record-backup dump needs --file, the dump that was kept')
            backup = ({'method': 'dump', 'artifact': os.path.abspath(a.file), 'sha256': sha256(a.file)}, at)
    try:
        db = connect(a.db)
        if backup:
            record(db, 'backup', True, backup[0], backup[1].isoformat())
        ok, line, detail = scan_result(a.scan or SCAN)
        record(db, 'key_scan', ok, detail)
        rows = [r.split('\t') for r in psql(db, 'select check_name, pass, evidence from core_gate_checks()', sep='\t').splitlines() if r]
        tier = psql(db, "select name || ' (' || tier || ')' from environment_gate")
    except (ConnError, OSError) as e:
        print(f'gate could not run: {redact(str(e))}', file=sys.stderr)
        return 2
    print(f'production gate for {tier}')
    for name, passed, evidence in rows:
        print(f"  {'pass' if passed == 't' else 'FAIL'}  {name:<22} {evidence}")
    failing = [r[0] for r in rows if r[1] != 't']
    print(f"{len(rows) - len(failing)} of {len(rows)} checks pass" + (f"; failing: {', '.join(failing)}" if failing else ''))
    return 1 if failing else 0


if __name__ == '__main__':
    sys.exit(main())
