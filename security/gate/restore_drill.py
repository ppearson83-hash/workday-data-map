#!/usr/bin/env python3
"""SEC-014: back up and restore-drill a database, proving the backup that is kept restores to the same data.

    python3 security/gate/restore_drill.py --db <source> --out <dir>     take a backup into <dir> (kept), then drill it
    python3 security/gate/restore_drill.py --db <source> --dump <file>   drill a dump already recorded as a backup

--out writes <dir>/<db>-<UTC time>.dump (pg_dump -Fc) and records it as a backup: its path, sha256, the row count of
every table and the audit chain head at the time, read in the same snapshot as the dump. Point <dir> somewhere that
outlives the run (not a temporary directory): the backup check counts it as the backup that was kept.

--dump finds the backup row whose sha256 matches the file (recorded by --out, or by gate.py --record-backup dump
--file). It then restores the file into a new scratch database on the source's server and compares:
  * the row count of every table in the core schemas with the counts recorded with that backup (when it has them), and
  * the audit chain (SEC-007): the restored chain must verify end to end and end at the head recorded with the backup,
    or, for a backup recorded without one, at a link the source still holds (the backup is a prefix of today's chain).
It records the result as gate_evidence kind 'restore_drill' naming the backup (counts and hashes only, never rows),
drops the scratch database and exits 0 when the drill passed, 1 when it failed, 2 on a usage or connection error.

--db may be a name, a URI or key=value pairs; the password goes to the client tools through the environment, never
on a command line, and error text is redacted (conn.py). Run it as the database owner (it writes gate_evidence).
"""
import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'audit'))
import verify_chain  # noqa: E402
from conn import ConnError, connect, psql, redact, run  # noqa: E402

SCHEMAS = ('public', 'core_log', 'psa')


def counts(db, snap=None):
    """{schema.table: rows} for every ordinary table in the schemas the core and the areas use (in snap, when given)."""
    tables = psql(db, "select n.nspname || '.' || c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                      f"where c.relkind = 'r' and n.nspname in ({', '.join(repr(s) for s in SCHEMAS)}) order by 1")
    names = [t for t in tables.splitlines() if t]
    if not names:
        return {}
    union = ' union all '.join(f"select '{t}', count(*) from {quote(t)}" for t in names)
    out = in_snapshot(db, snap, union) if snap else psql(db, union)
    return {k: int(v) for k, v in (line.split('|') for line in out.splitlines() if '|' in line)}


def quote(qualified):
    return '.'.join('"' + p.replace('"', '""') + '"' for p in qualified.split('.'))


def head(db, snap=None):
    sql = "select encode(row_hash, 'hex') || '|' || seq from audit_chain order by seq desc limit 1"
    got = (in_snapshot(db, snap, sql) if snap else psql(db, sql)).strip()
    return (got.split('|')[0], int(got.split('|')[1])) if got else (None, 0)


def in_snapshot(db, snap, sql):
    script = f"begin isolation level repeatable read read only;\nset transaction snapshot '{snap}';\n{sql};\ncommit;\n"
    return run(['psql', '-X', '-q', '-A', '-t', '-F', '|', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', '-'], input=script).strip()


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def record(db, kind, ok, detail, at=None):
    payload = json.dumps(detail).replace("'", "''")
    cols, vals = 'kind, ok, detail', f"'{kind}', {str(ok).lower()}, '{payload}'::jsonb"
    if at:
        cols, vals = cols + ', at', vals + f", '{at}'::timestamptz"
    return int(psql(db, f'insert into gate_evidence ({cols}) values ({vals}) returning id').splitlines()[0])


def take_backup(source, out_dir):
    """pg_dump into out_dir, with the counts and chain head from the same snapshot; record it. Returns the backup row."""
    os.makedirs(out_dir, exist_ok=True)
    taken = datetime.now(timezone.utc)
    path = os.path.abspath(os.path.join(out_dir, f"{source}-{taken.strftime('%Y%m%dT%H%M%SZ')}.dump"))
    # One snapshot for the counts, the head and the dump: export it from a session held open while pg_dump runs.
    holder = subprocess.Popen(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', source],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        holder.stdin.write('begin isolation level repeatable read read only;\nselect pg_export_snapshot();\n')
        holder.stdin.flush()
        snap = holder.stdout.readline().strip()
        if not snap:
            raise ConnError('could not open a snapshot: ' + redact(holder.stderr.read()[-300:]))
        run(['pg_dump', '-Fc', f'--snapshot={snap}', '-f', path, '-d', source])
        tables = counts(source, snap)
        h, seq = head(source, snap)
    finally:
        holder.stdin.close()
        holder.wait()
    detail = {'method': 'dump', 'artifact': path, 'sha256': sha256(path), 'counts': tables,
              'rows': sum(tables.values()), 'chain_head': h, 'chain_seq': seq}
    bid = record(source, 'backup', True, detail, taken.isoformat())
    return {'id': bid, **detail}


def find_backup(source, digest):
    got = psql(source, "select jsonb_build_object('id', id) || detail from gate_evidence "
                       f"where kind = 'backup' and ok and detail ->> 'sha256' = '{digest}' order by id desc limit 1")
    return json.loads(got) if got else None


def drill(source, dump=None, out=None, keep=False):
    """Restore a recorded backup into a scratch database and compare. Returns (ok, detail)."""
    if (dump is None) == (out is None):
        raise ConnError('give --out (take a backup now) or --dump (drill a recorded backup)')
    backup = take_backup(source, out) if out else find_backup(source, sha256(dump))
    problems = []
    if backup is None:
        problems.append('this dump is not a recorded backup (record it with gate.py --record-backup dump --file)')
        detail = {'backup_id': None, 'dump': os.path.basename(dump), 'problems': problems}
        record(source, 'restore_drill', False, detail)
        return False, detail
    path = backup['artifact'] if out else dump
    scratch = f'restore_drill_{secrets.token_hex(4)}'
    run(['createdb', scratch])
    try:
        restored, got_counts, got_head, chain = True, {}, (None, 0), None
        try:
            run(['pg_restore', '--exit-on-error', '--no-owner', '-d', scratch, path])
        except ConnError as e:
            restored = False
            problems.append(f'pg_restore: {e}')
        if restored:
            got_counts, got_head = counts(scratch), head(scratch)
        want = backup.get('counts')
        differ = []
        if want is not None:
            differ = sorted(t for t in set(want) | set(got_counts) if want.get(t) != got_counts.get(t))
            if differ:
                problems.append(f'{len(differ)} table(s) differ from the backup\'s recorded counts: ' + ', '.join(differ[:10]))
        if restored:
            try:
                w = verify_chain.verify_db(scratch)
                chain = {'links': w.count, 'head': w.head if w.count else None}
            except (verify_chain.Broken, ConnectionError) as e:
                problems.append(f'restored audit chain: {redact(str(e))[:300]}')
            if chain is not None:
                if backup.get('chain_head') is not None or 'chain_seq' in backup:
                    if (got_head[0], got_head[1]) != (backup.get('chain_head'), backup.get('chain_seq', 0)):
                        problems.append(f"restored chain ends at seq {got_head[1]}, the backup recorded seq {backup.get('chain_seq')}")
                elif got_head[0] and psql(source, f"select count(*) from audit_chain where seq = {int(got_head[1])} "
                                                  f"and encode(row_hash, 'hex') = '{got_head[0]}'") != '1':
                    problems.append('the restored chain is not a prefix of this database\'s chain')
        detail = {'backup_id': backup['id'], 'tables': len(got_counts), 'rows': sum(got_counts.values()),
                  'tables_differing': len(differ), 'counts_compared': want is not None, 'restored_chain': chain,
                  'problems': problems}
        ok = not problems
        record(source, 'restore_drill', ok, detail)
        return ok, detail
    finally:
        if not keep:
            try:
                run(['dropdb', '--if-exists', scratch])
            except ConnError:
                pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--db', required=True, help='the source database: a name, a URI or key=value pairs')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--out', help='take a backup now and keep it in this directory, then drill it')
    g.add_argument('--dump', help='drill this pg_dump -Fc file, already recorded as a backup')
    ap.add_argument('--keep', action='store_true', help='keep the scratch database (for a look after a failure)')
    a = ap.parse_args(argv)
    try:
        source = connect(a.db)
        ok, detail = drill(source, a.dump, a.out, a.keep)
    except (ConnError, OSError) as e:
        print(f'restore drill could not run: {redact(str(e))}', file=sys.stderr)
        return 2
    print(f"restore drill: {'PASS' if ok else 'FAIL'}: backup {detail.get('backup_id')}, {detail.get('tables', 0)} tables, "
          f"{detail.get('rows', 0)} rows, {detail.get('tables_differing', 0)} differing")
    for p in detail['problems']:
        print(f'  {p}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
