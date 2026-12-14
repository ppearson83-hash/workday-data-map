#!/usr/bin/env python3
"""SEC-015 exit guarantee: prove an export restores on stock Postgres, away from the hosting platform.

    python3 security/exit/restore_check.py --export <export folder> --server <connection> [--leak-suite] [--keep]

--server is where to restore: a database name on the server the PG* variables point at, a URI or key=value pairs
(only the server part is used; the restored database gets a new name). It must be a plain PostgreSQL server: the
check refuses one that carries the hosting platform's roles (supabase_admin), since passing there proves nothing.

In order:
  1. every file's sha256 and every Parquet file's row count against manifest.json;
  2. roles.sql (group roles, no logins), a new database from template0, and only the extensions the manifest lists
     that ship with PostgreSQL itself (contrib). An extension the platform adds is not created: if the dump needs it,
     the load fails and so does the check;
  3. dump.sql, stopping at the first error;
  4. the restored tables against the manifest: the same set of tables, the same row counts, the same content
     checksum for every table;
  5. the audit chain (SEC-007): it verifies end to end and ends at the head and sequence the manifest recorded;
  6. smoke tests: a signed-in person reads their own row through the application role and nobody else's pay, and
     the headcount view answers;
  7. with --leak-suite, the SEC-005 leak suite (blueprint/core/tests/test_access.py) on the restored copy.
Prints one line per check and exits 0 when all passed, 1 when any failed, 2 on a usage or connection error. The
restored database is dropped unless --keep is given.
"""
import argparse
import json
import os
import secrets
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'gate'))
sys.path.insert(0, os.path.join(HERE, '..', 'audit'))
import verify_chain  # noqa: E402
from conn import ConnError, connect, psql, redact, run  # noqa: E402
import export as ex  # noqa: E402

# Extensions that ship with PostgreSQL (contrib), which any stock server can create. plpgsql is always there.
STOCK_EXTENSIONS = {'plpgsql', 'btree_gist', 'btree_gin', 'pgcrypto', 'pg_trgm', 'citext', 'uuid-ossp', 'hstore', 'ltree',
                    'unaccent', 'tablefunc', 'fuzzystrmatch', 'intarray', 'pg_stat_statements'}
PLATFORM_ROLES = ('supabase_admin', 'supabase_auth_admin', 'supabase_storage_admin')


def check_files(folder, m):
    problems = []
    for what in ('dump', 'roles'):
        path = os.path.join(folder, m[what]['file'])
        if not os.path.isfile(path):
            problems.append(f"{m[what]['file']} is missing")
        elif ex.sha256_file(path) != m[what]['sha256']:
            problems.append(f"{m[what]['file']} does not match its checksum in the manifest")
    import pyarrow.parquet as pq
    for t in m['tables']:
        path = os.path.join(folder, t['file'])
        if not os.path.isfile(path):
            problems.append(f"{t['file']} is missing")
            continue
        if ex.sha256_file(path) != t['file_sha256']:
            problems.append(f"{t['file']} does not match its checksum in the manifest")
            continue
        rows = pq.read_metadata(path).num_rows if t['columns'] else 0
        if rows != t['rows']:
            problems.append(f"{t['file']} holds {rows} rows, the manifest says {t['rows']}")
    listed = {t['file'] for t in m['tables']}
    extra = sorted(f'parquet/{f}' for f in os.listdir(os.path.join(folder, 'parquet')) if f'parquet/{f}' not in listed)
    if extra:
        problems.append('files the manifest does not list: ' + ', '.join(extra[:5]))
    return problems


def restore(folder, m, name):
    """Roles, a clean database, stock extensions, then the dump. Returns the extensions left out."""
    run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', 'postgres', '-f', os.path.join(folder, m['roles']['file'])])
    run(['createdb', '-T', 'template0', name])
    left_out = []
    for e in m['extensions']:
        if e['name'] == 'plpgsql':
            continue
        if e['name'] not in STOCK_EXTENSIONS:
            left_out.append(e['name'])
            continue
        # In the schema it had, when that schema is the application's own or public; otherwise where the dump puts it.
        schema = e['schema'] if e['schema'] in m['schemas'] or e['schema'] == 'public' else None
        if schema is None:
            psql(name, f"create schema if not exists {ex.quote(e['schema'])}")
            schema = e['schema']
        psql(name, f"create extension if not exists {ex.quote(e['name'])} with schema {ex.quote(schema)}")
    run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', os.path.join(folder, m['dump']['file'])])
    # SEC-049: on a plain server, nobody but the owner may create temporary objects (blueprint/core/README.md).
    roles = [r for r in ('core_app',) if r in m['roles']['names']]
    psql(name, f"revoke temporary on database {ex.quote(name)} from public" + ''.join(f', {ex.quote(r)}' for r in roles))
    return left_out


def compare(name, m):
    problems = []
    want = {(t['schema'], t['table']): t for t in m['tables']}
    got = {(s, t): cols for s, t, cols in ex.tables(name, m['schemas'])}
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing:
        problems.append('tables in the manifest and not restored: ' + ', '.join('.'.join(k) for k in missing[:10]))
    if extra:
        problems.append('tables restored that the manifest does not list: ' + ', '.join('.'.join(k) for k in extra[:10]))
    differ = []
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        for key in sorted(set(want) & set(got)):
            t = want[key]
            path = os.path.join(tmp, 't.csv')
            content = ex.table_csv(name, key[0], key[1], path)
            rows = int(psql(name, f'select count(*) from {ex.quote(key[0])}.{ex.quote(key[1])}'))
            if rows != t['rows'] or content != t['content_sha256']:
                differ.append(f"{key[0]}.{key[1]} ({rows} rows, manifest {t['rows']}"
                              + ('' if content == t['content_sha256'] else ', content differs') + ')')
    if differ:
        problems.append(f'{len(differ)} table(s) differ from the manifest: ' + ', '.join(differ[:10]))
    return problems, len(set(want) & set(got))


def chain(name, m):
    head = m.get('audit_chain')
    if head is None:
        return [], 'no audit chain in this export'
    try:
        w = verify_chain.verify_db(name)
    except (verify_chain.Broken, ConnectionError) as e:
        return [f'restored audit chain: {redact(str(e))[:300]}'], None
    got = psql(name, "select encode(row_hash, 'hex') || '|' || seq from public.audit_chain order by seq desc limit 1")
    got = (got.split('|')[0], int(got.split('|')[1])) if got else (None, 0)
    if got != (head['head_hash'], head['seq']):
        return [f"restored chain ends at seq {got[1]}, the manifest recorded seq {head['seq']}"], None
    return [], f"{w.count} links verified, head at seq {got[1]} as recorded"


def smoke(name, m):
    """A signed-in person, through the application role, on the restored copy. Rolled back: nothing is changed."""
    if 'core_app' not in m['roles']['names'] or psql(name, "select to_regclass('public.worker_current') is not null") != 't':
        return [], 'not a core database: skipped'
    problems = []
    script = """begin;
      create temp table smoke_pick on commit drop as
        select w.person_id as me, (select w2.person_id from worker_current w2 where w2.person_id <> w.person_id
                                    and w2.status = 'active' order by w2.person_id limit 1) as other
        from worker_current w where w.status = 'active' order by w.person_id limit 1;
      update person p set auth_user_id = gen_random_uuid() from smoke_pick s where p.id = s.me and p.auth_user_id is null;
      select set_config('request.jwt.claims', json_build_object('sub', p.auth_user_id)::text, true),
             set_config('smoke.me', s.me::text, true), set_config('smoke.other', s.other::text, true)
        from smoke_pick s join person p on p.id = s.me;
      set local role core_app;
      select 'own|' || count(*) from person where id = current_setting('smoke.me')::uuid;
      select 'own_job|' || count(*) from employment where person_id = current_setting('smoke.me')::uuid;
      select 'other_pay|' || count(*) from compensation c join employment e on e.id = c.employment_id
       where e.person_id = current_setting('smoke.other')::uuid;
      select 'session|' || case when core_person_id() = current_setting('smoke.me')::uuid then 'ok' else 'none' end;
      reset role;
      select 'headcount|' || count(*) from worker_current where status in ('active', 'on_leave');
      rollback;"""
    out = run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', '-'], input=script)
    got = dict(line.split('|', 1) for line in out.splitlines() if '|' in line and not line.startswith('{'))
    if got.get('own') != '1' or got.get('own_job', '0') == '0':
        problems.append('smoke: a signed-in person cannot read their own record through core_app')
    if got.get('other_pay') != '0':
        problems.append("smoke: a person with no role reads someone else's pay")
    if got.get('session') != 'ok':
        problems.append('smoke: the token claims do not resolve to a person')
    if got.get('headcount', '0') == '0':
        problems.append('smoke: the headcount view returns nobody')
    return problems, f"own record readable, another person's pay not, headcount {got.get('headcount')}"


def leak_suite(name):
    env = {**os.environ, 'CORE_LEAK_DB': name}
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                        os.path.join(ROOT, 'blueprint', 'core', 'tests', 'test_access.py')],
                       capture_output=True, text=True, env=env, cwd=ROOT)
    tail = (r.stdout.strip().splitlines() or ['no output'])[-1]
    return ([] if r.returncode == 0 else [f'leak suite on the restored copy: {redact(tail)[:300]}']), tail


def check(folder, server, leak=False, keep=False):
    with open(os.path.join(folder, 'manifest.json')) as f:
        m = json.load(f)
    if m.get('format') != ex.FORMAT:
        raise ConnError(f"manifest format {m.get('format')} is not one this script reads ({ex.FORMAT})")
    connect(server)
    report = []

    def step(label, problems, note=None):
        report.append({'check': label, 'ok': not problems, 'problems': problems, 'note': note})
        print(f"{'PASS' if not problems else 'FAIL'}  {label}" + (f': {note}' if note and not problems else ''))
        for p in problems:
            print(f'      {p}')
        return not problems

    platform = psql('postgres', "select string_agg(rolname, ', ') from pg_roles where rolname in ("
                                + ', '.join(repr(r) for r in PLATFORM_ROLES) + ')')
    version = psql('postgres', "select current_setting('server_version')")
    if not step('target is plain PostgreSQL', [f'this server has the hosting platform\'s roles ({platform}); restore somewhere else']
                if platform else [], f'server {version}'):
        return False, report
    if not step('files match the manifest', check_files(folder, m), f"{m['table_count']} tables, dump.sql and roles.sql"):
        return False, report
    name = f'exit_check_{secrets.token_hex(4)}'
    try:
        try:
            left_out = restore(folder, m, name)
            ok = step('restores with stock extensions only', [],
                      'created ' + (', '.join(e['name'] for e in m['extensions'] if e['name'] in STOCK_EXTENSIONS - {'plpgsql'}) or 'none')
                      + (f"; not created (not stock): {', '.join(left_out)}" if left_out else ''))
        except ConnError as e:
            ok = step('restores with stock extensions only', [str(e)])
        if not ok:
            return False, report
        problems, n = compare(name, m)
        step('every table, row count and content checksum', problems, f"{n} tables, {m['rows']} rows")
        problems, note = chain(name, m)
        step('audit chain verifies and ends at the recorded head', problems, note)
        problems, note = smoke(name, m)
        step('smoke tests', problems, note)
        if leak:
            problems, note = leak_suite(name)
            step('leak suite (SEC-005) on the restored copy', problems, note)
        return all(r['ok'] for r in report), report
    finally:
        if keep:
            print(f'kept the restored database {name}')
        else:
            try:
                run(['dropdb', '--if-exists', '--force', name])
            except ConnError:
                pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--export', required=True, help='the export folder (the one holding manifest.json)')
    ap.add_argument('--server', default='postgres', help='where to restore: a database name, a URI or key=value pairs')
    ap.add_argument('--leak-suite', action='store_true', help='also run the SEC-005 leak suite on the restored copy')
    ap.add_argument('--keep', action='store_true', help='keep the restored database')
    a = ap.parse_args(argv)
    try:
        ok, _ = check(a.export, a.server, a.leak_suite, a.keep)
    except (ConnError, OSError, ValueError, KeyError) as e:
        print(f'restore check could not run: {redact(str(e))}', file=sys.stderr)
        return 2
    print('exit restore check: ' + ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
