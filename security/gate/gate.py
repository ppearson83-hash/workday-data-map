#!/usr/bin/env python3
"""SEC-014: the production gate. Print each check as pass or fail with its evidence; exit non-zero on any fail.

    python3 security/gate/gate.py --db <db>                       scan for the service-role key, record it, print the checks
    python3 security/gate/gate.py --db <db> --record-backup pitr --taken-at 2026-12-04T02:00:00Z
                                                                  record a backup the provider took (or 'dump')
    python3 security/gate/gate.py --scan-only [paths...]          scan only, no database (CI)

The checks live in the database (core_gate_checks(), core migration 0061), so marking a database production with a
failing check is refused there, not here. This script adds the one check the database cannot make: that no
Supabase service-role key (a JWT whose role is service_role, or an sb_secret_ key) is in the built front end or in
an agent's tool configuration. It prints file names only, never a key.

Run it as the database owner (it records evidence). Exit 0 when every check passes, 1 when any fails, 2 on a usage
or connection error.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
from datetime import datetime

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
# What a browser or an agent is given: the published site, the Worker, and every agent's tool layer and config.
SCAN = ('public', 'worker', 'mcp', 'ask', 'apps', 'index.html', 'app.js', 'wrangler.jsonc')
SKIP_DIRS = {'node_modules', '.git', '__pycache__', 'test', 'tests'}
TEXT = ('.js', '.mjs', '.cjs', '.ts', '.json', '.jsonc', '.html', '.htm', '.toml', '.yaml', '.yml', '.env', '.txt', '.md')
JWT = re.compile(r'eyJ[A-Za-z0-9_-]{8,}\.(eyJ[A-Za-z0-9_-]{8,})\.[A-Za-z0-9_-]{8,}')
SECRET = re.compile(r'\bsb_secret_[A-Za-z0-9_-]{16,}')


def jwt_role(payload):
    try:
        return json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4))).get('role')
    except (ValueError, json.JSONDecodeError, AttributeError):
        return None


def files(paths):
    for p in paths:
        full = p if os.path.isabs(p) else os.path.join(ROOT, p)
        if os.path.isfile(full):
            yield full
        for d, dirs, names in os.walk(full):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            for n in names:
                if n.endswith(TEXT) or n.startswith('.env'):
                    yield os.path.join(d, n)


def scan(paths=SCAN):
    """(files scanned, [files holding a service-role key]). Reads each file as text; never returns a key."""
    seen, found = 0, []
    for f in files(paths):
        try:
            with open(f, encoding='utf-8', errors='replace') as fh:
                text = fh.read()
        except OSError:
            continue
        seen += 1
        if SECRET.search(text) or any(jwt_role(m.group(1)) == 'service_role' for m in JWT.finditer(text)):
            found.append(os.path.relpath(f, ROOT))
    return seen, found


def psql(db, sql):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-F', '\t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', sql],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'psql failed')
    return r.stdout.strip()


def record(db, kind, ok, detail, at=None):
    payload = json.dumps(detail).replace("'", "''")
    when = f", '{at}'::timestamptz" if at else ''
    psql(db, f"insert into gate_evidence (kind, ok, detail{', at' if at else ''}) values ('{kind}', {str(ok).lower()}, '{payload}'::jsonb{when})")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--db', help='database (psql -d)')
    ap.add_argument('--record-backup', choices=['pitr', 'dump'], help='record a backup the provider or a job took')
    ap.add_argument('--taken-at', help='when that backup was taken (ISO 8601, with a zone)')
    ap.add_argument('--scan-only', nargs='*', metavar='PATH', help='only scan these paths (default: the shipped front end and agent configs)')
    a = ap.parse_args(argv)

    if a.scan_only is not None:
        seen, found = scan(a.scan_only or SCAN)
        print(f"secret_key: {'FAIL' if found else 'pass'}: {seen} files scanned" + (f"; key in {', '.join(found)}" if found else ''))
        return 1 if found else 0
    if not a.db:
        ap.error('--db is required unless --scan-only')
    try:
        if a.record_backup:
            if not a.taken_at:
                ap.error('--record-backup needs --taken-at')
            at = datetime.fromisoformat(a.taken_at.replace('Z', '+00:00'))
            if at.tzinfo is None:
                ap.error('--taken-at needs a time zone')
            record(a.db, 'backup', True, {'method': a.record_backup}, at.isoformat())
        seen, found = scan()
        record(a.db, 'key_scan', not found, {'files': seen, 'found_in': found})
        rows = [line.split('\t') for line in psql(a.db, 'select check_name, pass, evidence from core_gate_checks()').splitlines() if line]
        tier = psql(a.db, 'select name || \' (\' || tier || \')\' from environment_gate')
    except RuntimeError as e:
        print(f'gate could not run: {e}', file=sys.stderr)
        return 2
    print(f'production gate for {tier}')
    for name, ok, evidence in rows:
        print(f"  {'pass' if ok == 't' else 'FAIL'}  {name:<22} {evidence}")
    failing = [r[0] for r in rows if r[1] != 't']
    print(f"{len(rows) - len(failing)} of {len(rows)} checks pass" + (f"; failing: {', '.join(failing)}" if failing else ''))
    return 1 if failing else 0


if __name__ == '__main__':
    sys.exit(main())
