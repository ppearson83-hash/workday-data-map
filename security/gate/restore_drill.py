#!/usr/bin/env python3
"""SEC-014: the restore drill. Restore the latest backup into a scratch database and prove it is the same data.

    python3 security/gate/restore_drill.py --db <source>                 dump the source now, then restore that dump
    python3 security/gate/restore_drill.py --db <source> --dump <file>   restore a dump the backup job wrote (pg_dump -Fc)

It restores into a new scratch database on the same server, then compares:
  * the row count of every table in the core schema(s) of the source with the restored copy, and
  * the audit chain (SEC-007): the restored chain must verify end to end (security/audit/verify_chain.py) and contain
    the source's head hash, so no event was lost or changed.
It records the result as gate_evidence kind 'restore_drill' in the source (counts and hashes only, never rows), drops
the scratch database and exits 0 when the drill passed, 1 when it failed, 2 on a usage or connection error. When the
dump was made here, it also records it as a 'backup' with method 'pg_dump (restore drill)'.

Run it as the database owner (it writes gate_evidence, which only the owner may). PGHOST/PGUSER/PGPASSWORD as usual.
"""
import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'audit'))
import verify_chain  # noqa: E402

SCHEMAS = ('public', 'core_log', 'psa')


def psql(db, sql):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', sql],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'psql failed')
    return r.stdout.strip()


def counts(db):
    """{schema.table: rows} for every ordinary table in the schemas the core and the areas use."""
    tables = psql(db, "select n.nspname || '.' || c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                      f"where c.relkind = 'r' and n.nspname in ({', '.join(repr(s) for s in SCHEMAS)}) order by 1")
    names = [t for t in tables.splitlines() if t]
    if not names:
        return {}
    union = ' union all '.join(f"select '{t}', count(*) from {quote(t)}" for t in names)
    return {k: int(v) for k, v in (line.split('|') for line in psql(db, union).splitlines() if line)}


def quote(qualified):
    return '.'.join('"' + p.replace('"', '""') + '"' for p in qualified.split('.'))


def head(db):
    got = psql(db, "select encode(row_hash, 'hex') || '|' || seq from audit_chain order by seq desc limit 1")
    return tuple(got.split('|')) if got else (None, '0')


def record(db, kind, ok, detail):
    payload = json.dumps(detail).replace("'", "''")
    psql(db, f"insert into gate_evidence (kind, ok, detail) values ('{kind}', {str(ok).lower()}, '{payload}'::jsonb)")


def drill(source, dump=None, keep=False):
    scratch = f'restore_drill_{secrets.token_hex(4)}'
    made_dump = dump is None
    with tempfile.TemporaryDirectory() as d:
        # The source is read in one snapshot by pg_dump; the counts and head are taken just before it, and the drill
        # compares against those, so a busy source must be quiet for the drill (or pass --dump of a known backup).
        src_counts, (src_head, src_seq) = counts(source), head(source)
        taken = datetime.now(timezone.utc)
        if made_dump:
            dump = os.path.join(d, 'source.dump')
            subprocess.run(['pg_dump', '-Fc', '-f', dump, '-d', source], check=True, capture_output=True)
        subprocess.run(['createdb', scratch], check=True, capture_output=True)
        try:
            r = subprocess.run(['pg_restore', '--exit-on-error', '-d', scratch, dump], capture_output=True, text=True)
            problems = []
            if r.returncode:
                problems.append('pg_restore failed: ' + (r.stderr.strip().splitlines() or ['?'])[-1][:300])
                got_counts, got_head = {}, (None, '0')
            else:
                got_counts, got_head = counts(scratch), head(scratch)
            differ = sorted(t for t in set(src_counts) | set(got_counts) if src_counts.get(t) != got_counts.get(t))
            if differ:
                problems.append(f'{len(differ)} table(s) differ in rows: ' + ', '.join(differ[:10]))
            chain = None
            if not r.returncode:
                try:
                    w = verify_chain.verify_db(scratch, anchors=[src_head] if src_head else [])
                    chain = {'links': w.count, 'head': w.head}
                except verify_chain.Broken as e:
                    problems.append(f'restored audit chain: {e}')
            detail = {'tables': len(src_counts), 'rows': sum(src_counts.values()), 'tables_differing': len(differ),
                      'source_head': src_head, 'source_seq': int(src_seq), 'restored_chain': chain,
                      'dump': 'made by the drill' if made_dump else os.path.basename(dump), 'problems': problems}
            ok = not problems
            if made_dump:
                record(source, 'backup', not r.returncode, {'method': 'pg_dump (restore drill)', 'taken_at': taken.isoformat()})
            record(source, 'restore_drill', ok, detail)
            return ok, detail
        finally:
            if not keep:
                subprocess.run(['dropdb', '--if-exists', scratch], capture_output=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--db', required=True, help='the source database (psql -d)')
    ap.add_argument('--dump', help='a pg_dump -Fc file to restore instead of dumping the source now')
    ap.add_argument('--keep', action='store_true', help='keep the scratch database (for a look after a failure)')
    a = ap.parse_args(argv)
    try:
        ok, detail = drill(a.db, a.dump, a.keep)
    except (RuntimeError, subprocess.CalledProcessError, OSError) as e:
        print(f'restore drill could not run: {e}', file=sys.stderr)
        return 2
    print(f"restore drill: {'PASS' if ok else 'FAIL'}: {detail['tables']} tables, {detail['rows']} rows, "
          f"{detail['tables_differing']} differing; chain head {detail['source_head'] or 'empty'}")
    for p in detail['problems']:
        print(f'  {p}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
