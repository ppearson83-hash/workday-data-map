#!/usr/bin/env python3
"""SEC-015 exit guarantee: one command exports everything in open formats.

    python3 security/exit/export.py --db <source> --out <dir>

Writes into <dir>/<db>-<UTC time>/ (a new folder each run):
  dump.sql              a plain pg_dump of every application schema (no owners; grants and row security kept;
                        its CREATE SCHEMA lines made IF NOT EXISTS so it loads into a database that has public)
  roles.sql             the group roles those grants and policies name, as NOLOGIN roles with no password
  parquet/<schema>.<table>.parquet   every table, one file each, every column as text exactly as Postgres prints it
  manifest.json         every table with its group, row count, a checksum of its content and of its Parquet file; the
                        checksums of dump.sql and roles.sql; the audit chain head; the extensions installed; versions
The folder and every file in it are readable by the user who ran the export only (0700 / 0600): they hold the whole
database, bank details, special category data and the stored secrets included.

Everything is read in one snapshot (the dump, the tables and the chain head), so the manifest describes exactly what
the dump holds. No table is left out: the list comes from the catalog, and security/exit/restore_check.py fails if the
restored database has a table the manifest lacks, or the other way round.

What is exported: every schema except Postgres's own and the hosting platform's (Supabase's auth, storage, realtime
and the like: sign-in accounts live with the identity provider and are re-linked on the new host, see
docs/EXIT_RUNBOOK.md). Pass --schema to name schemas yourself.

Erasure (SEC-011): the export reads the live tables, so a person erased before the export is as absent from it as
from the database: the values are gone and only the chain's digests remain. An export is a copy like a backup: keep
it no longer than a backup, and re-apply the erasure register to anything restored from an older one.

--db may be a name, a URI or key=value pairs; the password goes to the client tools through the environment, never
on a command line, and error text is redacted (security/gate/conn.py). Run it as the database owner.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'gate'))
from conn import ConnError, connect, psql, redact, run  # noqa: E402

FORMAT = 1
# Schemas that belong to Postgres or to the hosting platform, never to the application.
PLATFORM_SCHEMAS = ('auth', 'storage', 'realtime', 'extensions', 'graphql', 'graphql_public', 'vault', 'pgbouncer',
                    'net', 'cron', 'pgsodium', 'pgsodium_masks', 'supabase_functions', 'supabase_migrations', '_realtime',
                    '_analytics', 'pgtle')
# Which group a table belongs to, first match wins (the backlog row's list: event log, audit logs, policy tables,
# documents, projections). A table in none of the first four is a projection.
GROUPS = (
    ('event_log', re.compile(r'^(event_log|event_detail|outbox)$')),
    ('audit', re.compile(r'^(sod_audit|audit_.*|read_log|read_query|aggregate_log|erasure_.*|gate_evidence|agent_run|'
                         r'agent_tool_call|.*_open|load_batch.*|core_schema_migration|.*_schema_migration)$')),
    ('policy', re.compile(r'^(autonomy_.*|sod_(rule|duty|role_duty|agent_duty|override)|role_.*|sensitivity_.*|'
                          r'catalog_.*|bp_definition|bp_action_policy|bp_decision_hook|approval_setting|hr_event_setting|'
                          r'hr_people_rule|service_account|model_budget|environment_gate|event_reason_code|rpt_metric|'
                          r'.*_reason|checklist_template|leave_plan|merit_budget_hook)$')),
    ('documents', re.compile(r'^(.*receipt.*|.*document.*|.*attachment.*)$')),
)


def group_of(table):
    for name, pat in GROUPS:
        if pat.match(table):
            return name
    return 'projection'


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def schemas(db, wanted=None):
    got = psql(db, "select nspname from pg_namespace where nspname !~ '^pg_' and nspname <> 'information_schema' order by 1").splitlines()
    if wanted:
        missing = sorted(set(wanted) - set(got))
        if missing:
            raise ConnError('no such schema: ' + ', '.join(missing))
        return sorted(wanted)
    return [s for s in got if s not in PLATFORM_SCHEMAS and not s.startswith('supabase_')]


def tables(db, names, snap=None):
    """[(schema, table, [columns])] for every ordinary or partitioned table in the schemas, partitions folded in."""
    lit = ', '.join("'" + s.replace("'", "''") + "'" for s in names)
    sql = f"""select n.nspname, c.relname, coalesce((select string_agg(a.attname, chr(9) order by a.attnum) from pg_attribute a
                where a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped), '')
              from pg_class c join pg_namespace n on n.oid = c.relnamespace
              where c.relkind in ('r', 'p') and not c.relispartition and n.nspname in ({lit}) order by 1, 2"""
    out = in_snapshot(db, snap, sql) if snap else psql(db, sql)
    return [(p[0], p[1], p[2].split('\t') if p[2] else []) for p in (line.split('|') for line in out.splitlines() if line)]


def in_snapshot(db, snap, sql, stdout=None):
    script = f"begin isolation level repeatable read read only;\nset transaction snapshot '{snap}';\n{sql};\ncommit;\n"
    cmd = ['psql', '-X', '-q', '-A', '-t', '-F', '|', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', '-']
    if stdout is None:
        return run(cmd, input=script).strip()
    r = subprocess.run(cmd, input=script.encode(), stdout=stdout, stderr=subprocess.PIPE)
    if r.returncode:
        lines = [ln for ln in r.stderr.decode(errors='replace').splitlines() if ln.strip()]
        raise ConnError(f'psql failed (exit {r.returncode}): {redact(lines[-1] if lines else "no message")[:300]}')
    return None


def copy_sql(schema, table):
    """The table as CSV in a fixed order (the row's text, byte order), so the same rows always give the same bytes."""
    return (f'copy (select t.* from {quote(schema)}.{quote(table)} t order by (t::text) collate "C") '
            'to stdout with (format csv, header true)')


def table_csv(db, schema, table, path, snap=None):
    with open(path, 'wb') as f:
        if snap:
            in_snapshot(db, snap, copy_sql(schema, table), stdout=f)
        else:
            r = subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', copy_sql(schema, table)],
                               stdout=f, stderr=subprocess.PIPE)
            if r.returncode:
                lines = [ln for ln in r.stderr.decode(errors='replace').splitlines() if ln.strip()]
                raise ConnError(f'psql failed (exit {r.returncode}): {redact(lines[-1] if lines else "no message")[:300]}')
    return sha256_file(path)


def csv_to_parquet(csv_path, columns, out_path):
    """Every column as text, NULL kept apart from the empty string. Returns the row count."""
    import pyarrow as pa
    import pyarrow.csv as pc
    import pyarrow.parquet as pq
    if not columns:                                    # a table with no columns holds nothing to write
        pq.write_table(pa.table({}), out_path)
        return 0
    size = os.path.getsize(csv_path)
    t = pc.read_csv(csv_path,
                    read_options=pc.ReadOptions(block_size=max(1 << 20, size + 1024)),
                    parse_options=pc.ParseOptions(newlines_in_values=True),
                    convert_options=pc.ConvertOptions(column_types={c: pa.string() for c in columns}, null_values=[''],
                                                      strings_can_be_null=True, quoted_strings_can_be_null=False))
    pq.write_table(t, out_path, compression='zstd')
    return t.num_rows


def loadable(dump, names):
    """pg_dump -n writes CREATE SCHEMA for each schema, which fails for one that exists already (public always does,
    and so does a schema an extension was put in first). Make those lines IF NOT EXISTS, and nothing else."""
    want = {f'CREATE SCHEMA {n};\n' for n in names} | {f'CREATE SCHEMA {quote(n)};\n' for n in names}
    tmp = dump + '.tmp'
    with open(dump, encoding='utf-8', newline='') as src, open(tmp, 'w', encoding='utf-8', newline='') as out:
        for line in src:
            out.write(line.replace('CREATE SCHEMA ', 'CREATE SCHEMA IF NOT EXISTS ', 1) if line in want else line)
    os.replace(tmp, dump)


def chain_head(db, snap, names):
    if 'public' not in names or in_snapshot(db, snap, "select to_regclass('public.audit_chain') is not null") != 't':
        return None
    got = in_snapshot(db, snap, "select encode(row_hash, 'hex') || '|' || seq from public.audit_chain order by seq desc limit 1")
    return {'head_hash': got.split('|')[0], 'seq': int(got.split('|')[1])} if got else {'head_hash': None, 'seq': 0}


def roles_sql(db, names):
    """NOLOGIN roles for every role a grant or a policy in the exported schemas names, and the memberships among them.
    No password and no login: who may sign in is the new host's to decide."""
    lit = ', '.join("'" + s.replace("'", "''") + "'" for s in names)
    sql = f"""with ns as (select oid from pg_namespace where nspname in ({lit})),
      acl as (select (aclexplode(c.relacl)).grantee from pg_class c where c.relnamespace in (select oid from ns)
              union select (aclexplode(a.attacl)).grantee from pg_attribute a join pg_class c on c.oid = a.attrelid
                     where c.relnamespace in (select oid from ns) and a.attacl is not null
              union select (aclexplode(p.proacl)).grantee from pg_proc p where p.pronamespace in (select oid from ns)
              union select (aclexplode(n.nspacl)).grantee from pg_namespace n where n.oid in (select oid from ns)
              union select (aclexplode(t.typacl)).grantee from pg_type t where t.typnamespace in (select oid from ns)
              union select (aclexplode(d.defaclacl)).grantee from pg_default_acl d where d.defaclnamespace in (select oid from ns)
              union select unnest(pol.polroles) from pg_policy pol join pg_class c on c.oid = pol.polrelid
                     where c.relnamespace in (select oid from ns)),
      named as (select r.oid, r.rolname from pg_roles r where r.oid in (select grantee from acl) and r.oid <> 0
                  and r.rolname !~ '^pg_' and not r.rolsuper),
      -- Group roles those roles are members of, or that are members of them, so a grant through a group still works.
      grp as (select r.oid, r.rolname from pg_roles r where not r.rolcanlogin and not r.rolsuper and r.rolname !~ '^pg_'
                and (exists (select 1 from pg_auth_members m join named x on x.oid = m.member where m.roleid = r.oid)
                     or exists (select 1 from pg_auth_members m join named x on x.oid = m.roleid where m.member = r.oid))),
      every as (select * from named union select * from grp)
      select 'role|' || rolname from every
      union all
      select 'member|' || g.rolname || '|' || m2.rolname from pg_auth_members m
        join every g on g.oid = m.roleid join every m2 on m2.oid = m.member
      order by 1"""
    roles, members = [], []
    for line in psql(db, sql).splitlines():
        p = line.split('|')
        (roles if p[0] == 'role' else members).append(p[1:])
    out = ['-- SEC-015: the roles the exported grants and row-security policies name. NOLOGIN, no password: create the',
           '-- logins of the new host yourself and grant them these (docs/EXIT_RUNBOOK.md). Safe to run twice.']
    for (r,) in roles:
        lit_r = "'" + r.replace("'", "''") + "'"
        out.append(f"do $$ begin if not exists (select 1 from pg_roles where rolname = {lit_r}) then "
                   f"create role {quote(r)} nologin; end if; end $$;")
    for g, m in members:
        out.append(f'grant {quote(g)} to {quote(m)};')
    return '\n'.join(out) + '\n', [r for (r,) in roles]


def export(source, out_dir, wanted=None):
    """The export holds the whole database (bank details, special category data, the audit salts), so every folder
    and file it writes is for the user who runs it only: 0700 folders, 0600 files, whatever the caller's umask."""
    old_umask = os.umask(0o077)
    try:
        return _export(source, out_dir, wanted)
    finally:
        os.umask(old_umask)


def _export(source, out_dir, wanted=None):
    taken = datetime.now(timezone.utc)
    safe = re.sub(r'[^A-Za-z0-9_.-]', '_', source).lstrip('.') or 'db'
    dest = os.path.abspath(os.path.join(out_dir, f"{safe}-{taken.strftime('%Y%m%dT%H%M%SZ')}"))
    os.makedirs(os.path.join(dest, 'parquet'), mode=0o700)
    os.chmod(dest, 0o700)
    names = schemas(source, wanted)
    if not names:
        raise ConnError('no application schema to export')
    # One snapshot for the dump, every table and the chain head: export it from a session held open meanwhile.
    holder = subprocess.Popen(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', source],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    entries = []
    try:
        holder.stdin.write('begin isolation level repeatable read read only;\nselect pg_export_snapshot();\n')
        holder.stdin.flush()
        snap = holder.stdout.readline().strip()
        if not snap:
            raise ConnError('could not open a snapshot: ' + redact(holder.stderr.read()[-300:]))
        dump = os.path.join(dest, 'dump.sql')
        run(['pg_dump', '-Fp', '--no-owner', f'--snapshot={snap}', '-f', dump, '-d', source]
            + [a for s in names for a in ('-n', s)])
        loadable(dump, names)
        head = chain_head(source, snap, names)
        erasures = (int(in_snapshot(source, snap, 'select count(*) from public.erasure_register'))
                    if in_snapshot(source, snap, "select to_regclass('public.erasure_register') is not null") == 't' else None)
        with tempfile.TemporaryDirectory() as tmp:
            for schema, table, columns in tables(source, names, snap):
                csv_path = os.path.join(tmp, 't.csv')
                content = table_csv(source, schema, table, csv_path, snap)
                rel = f'parquet/{schema}.{table}.parquet'
                rows = csv_to_parquet(csv_path, columns, os.path.join(dest, rel))
                entries.append({'schema': schema, 'table': table, 'group': group_of(table), 'columns': columns, 'rows': rows,
                                'content_sha256': content, 'file': rel, 'file_sha256': sha256_file(os.path.join(dest, rel))})
        ext = [dict(zip(('name', 'version', 'schema'), line.split('|'))) for line in in_snapshot(source, snap,
               "select e.extname, e.extversion, n.nspname from pg_extension e join pg_namespace n on n.oid = e.extnamespace "
               "order by 1").splitlines() if line]
        server = in_snapshot(source, snap, "select current_setting('server_version')")
    finally:
        holder.stdin.close()
        holder.wait()
    text, roles = roles_sql(source, names)
    with open(os.path.join(dest, 'roles.sql'), 'w') as f:
        f.write(text)
    manifest = {
        'format': FORMAT, 'taken_at': taken.isoformat(), 'source_server_version': server, 'schemas': names,
        'content_checksum': 'sha256 of: ' + copy_sql('<schema>', '<table>'),
        'dump': {'file': 'dump.sql', 'sha256': sha256_file(dump), 'bytes': os.path.getsize(dump)},
        'roles': {'file': 'roles.sql', 'sha256': sha256_file(os.path.join(dest, 'roles.sql')), 'names': roles},
        'extensions': ext, 'audit_chain': head, 'erasures_registered': erasures,
        'tables': entries, 'table_count': len(entries), 'rows': sum(e['rows'] for e in entries),
        'groups': {g: sum(1 for e in entries if e['group'] == g) for g in sorted({e['group'] for e in entries})},
    }
    with open(os.path.join(dest, 'manifest.json'), 'w') as f:
        json.dump(manifest, f, indent=1)
        f.write('\n')
    return dest, manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--db', required=True, help='the source database: a name, a URI or key=value pairs')
    ap.add_argument('--out', required=True, help='the folder to write the export folder into')
    ap.add_argument('--schema', action='append', help='export only this schema (repeat); default: every application schema')
    a = ap.parse_args(argv)
    try:
        source = connect(a.db)
        dest, m = export(source, a.out, a.schema)
    except (ConnError, OSError) as e:
        print(f'export could not run: {redact(str(e))}', file=sys.stderr)
        return 2
    head = m['audit_chain'] or {}
    print(f"exported {m['table_count']} tables, {m['rows']} rows from schemas {', '.join(m['schemas'])} to {dest}")
    print(f"  groups: {', '.join(f'{k} {v}' for k, v in m['groups'].items())}")
    print(f"  audit chain head: seq {head.get('seq')} {head.get('head_hash')}")
    print(f"  dump.sql sha256 {m['dump']['sha256']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
