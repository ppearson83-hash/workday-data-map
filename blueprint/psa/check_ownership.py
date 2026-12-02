"""Check PSA table ownership against blueprint/psa/schema.sql, and prove PSA loads beside HR and Finance (PSA-017).

    python3 blueprint/psa/check_ownership.py              # static: ownership.csv vs the CREATE TABLEs in schema.sql
    PGHOST=... python3 blueprint/psa/check_ownership.py --load
        # also: fresh database, core migrations, then hr, finance and psa schema.sql in that order;
        # fails on any load error, checks information_schema and the foreign keys against fk_targets.csv,
        # and rewrites blueprint/psa/load_check.md (the command and its output, committed).

Static checks
  - ownership.csv has exactly one row per CREATE TABLE in schema.sql (in_schema_sql=yes), plus rows for tables
    PSA gave up to the shared core (in_schema_sql=no, status shared-core);
  - status is psa-owned, shared-core (owner_area named) or dropped (replacement and owner_area named);
  - a dropped table still in schema.sql names the item that removes it (transitional_until);
  - shared-core and dropped rows list the columns the shared table lacks (shared_table_missing_columns).
With --load
  - every statement loads (ON_ERROR_STOP), so no PSA statement fails with "already exists";
  - every PSA table created by schema.sql is in the psa schema; none is left in public; shared-core rows resolve
    to a core table outside psa;
  - fk_targets.csv has exactly one row per foreign key on a psa table, with the same current target, and names
    the target each key will point to once the dropped tables go.
"""
import argparse
import csv
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
STATUSES = {'psa-owned', 'shared-core', 'dropped'}
AREAS = {'psa', 'core', 'hr', 'finance'}


def read_csv(name):
    with open(os.path.join(HERE, name), newline='') as f:
        return list(csv.DictReader(f))


def create_tables(sql):
    sql = re.sub(r'--[^\n]*', '', sql)
    return re.findall(r'\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?(?:psa\.)?"?(\w+)"?', sql, re.I)


def static_check(schema_sql):
    errs = []
    rows = read_csv('ownership.csv')
    names = [r['table'] for r in rows]
    dupes = sorted({n for n in names if names.count(n) > 1})
    errs += [f'ownership.csv lists {n} more than once' for n in dupes]
    in_file = create_tables(open(schema_sql).read())
    errs += [f'schema.sql creates {t} more than once' for t in sorted({t for t in in_file if in_file.count(t) > 1})]
    claimed = {r['table'] for r in rows if r['in_schema_sql'] == 'yes'}
    errs += [f'CREATE TABLE {t} in schema.sql has no ownership.csv row with in_schema_sql=yes' for t in sorted(set(in_file) - claimed)]
    errs += [f'ownership.csv says {t} is in schema.sql but there is no CREATE TABLE for it' for t in sorted(claimed - set(in_file))]
    for r in rows:
        t, st = r['table'], r['status']
        if st not in STATUSES:
            errs.append(f'{t}: status {st!r} is not one of {sorted(STATUSES)}')
        if r['in_schema_sql'] not in ('yes', 'no'):
            errs.append(f'{t}: in_schema_sql must be yes or no')
        if r['owner_area'] not in AREAS:
            errs.append(f'{t}: owner_area {r["owner_area"]!r} is not one of {sorted(AREAS)}')
        if st == 'psa-owned' and (r['owner_area'] != 'psa' or r['in_schema_sql'] != 'yes'):
            errs.append(f'{t}: a psa-owned table has owner_area psa and is in schema.sql')
        if st == 'shared-core' and (r['owner_area'] == 'psa' or r['in_schema_sql'] != 'no' or not r['replacement']):
            errs.append(f'{t}: a shared-core table names its core replacement and owning area and is not created by PSA')
        if st == 'dropped':
            if not r['replacement'] or r['owner_area'] == 'psa':
                errs.append(f'{t}: a dropped table names its replacement and the area that owns it')
            if r['in_schema_sql'] == 'yes' and not r['transitional_until']:
                errs.append(f'{t}: dropped but still created in schema.sql, so transitional_until must name the item that removes it')
        if st != 'psa-owned' and not r['shared_table_missing_columns']:
            errs.append(f'{t}: list the PSA columns the shared table lacks (or say none needed)')
    return rows, errs


def run(cmd, env, log):
    log.append('$ ' + ' '.join(cmd))
    p = subprocess.run(cmd, env=env, capture_output=True, text=True)
    out = (p.stdout + p.stderr).strip()
    if out:
        log.append(out)
    return p.returncode, p.stdout


def load_check(rows, schema_dir, out_md):
    errs, log = [], []
    db = 'psa_ownership_check'
    env = dict(os.environ)
    q = ['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db]
    subprocess.run(['dropdb', '--if-exists', db], env=env, capture_output=True)
    rc, _ = run(['createdb', db], env, log)
    if rc:
        return [f'createdb failed: {log[-1]}']
    try:
        steps = [['bash', os.path.join(schema_dir, 'core', 'migrate.sh'), '-d', db]] + \
                [q + ['-f', os.path.join(schema_dir, m, 'schema.sql')] for m in ('hr', 'finance', 'psa')]
        shown = []
        for s in steps:
            rc, _ = run(s, env, shown)
            if rc:
                errs.append(f'load failed: {shown[-1]}')
                break
        # Show paths relative to the repo whatever --schema-dir was, so the committed output is stable.
        log = [re.sub(re.escape(schema_dir.rstrip('/')) + '/', 'blueprint/', l) for l in shown]
        log = [l for l in log if 'already exists, skipping' not in l or 'extension' in l]
        if errs:
            return errs + [l for l in log if 'ERROR' in l]

        def sql(text):
            return subprocess.run(q + ['-A', '-t', '-F', '|', '-c', text], env=env, capture_output=True,
                                  text=True, check=True).stdout.split('\n')

        tables = {}
        for line in sql("select table_schema, table_name from information_schema.tables "
                        "where table_type = 'BASE TABLE' and table_schema not in ('pg_catalog','information_schema')"):
            if line:
                s, t = line.split('|')
                tables.setdefault(t, set()).add(s)
        in_psa = {t for t, ss in tables.items() if 'psa' in ss}
        expected = {r['table'] for r in rows if r['in_schema_sql'] == 'yes'}
        errs += [f'{t} is in ownership.csv as created by PSA but is not in the psa schema' for t in sorted(expected - in_psa)]
        errs += [f'psa schema has {t}, which ownership.csv does not list' for t in sorted(in_psa - expected)]
        for r in rows:
            if r['status'] == 'shared-core':
                core_table = r['replacement'].split()[-1]
                if not tables.get(core_table, set()) - {'psa'}:
                    errs.append(f'{r["table"]}: shared-core replacement {core_table} is not a core table outside psa')
        outside = sorted(f'{t} ({", ".join(sorted(tables[t] - {"psa"}))})' for t in expected if tables.get(t, set()) - {'psa'})
        errs += [f'PSA table outside the psa schema: {t}' for t in outside]

        fks = set()
        for line in sql("select c.relname, a.attname, rn.nspname, rc.relname from pg_constraint k "
                        "join pg_class c on c.oid = k.conrelid join pg_class rc on rc.oid = k.confrelid "
                        "join pg_namespace rn on rn.oid = rc.relnamespace "
                        "join pg_attribute a on a.attrelid = c.oid and a.attnum = k.conkey[1] "
                        "where c.relnamespace = 'psa'::regnamespace and k.contype = 'f'"):
            if line:
                t, col, rs, rt = line.split('|')
                fks.add((t, col, ('psa.' if rs == 'psa' else 'core.') + rt))
        fk_rows = read_csv('fk_targets.csv')
        listed = {(r['table'], r['column'], r['references_now']) for r in fk_rows}
        errs += [f'fk_targets.csv is missing the foreign key {t}.{c} -> {ref}' for t, c, ref in sorted(fks - listed)]
        errs += [f'fk_targets.csv lists {t}.{c} -> {ref}, which the loaded schema does not have' for t, c, ref in sorted(listed - fks)]
        errs += [f'fk_targets.csv: {r["table"]}.{r["column"]} has no target' for r in fk_rows if not r['references_after']]

        counts = sql("select (select count(*) from information_schema.tables where table_schema = 'psa' and table_type = 'BASE TABLE'), "
                     "(select count(*) from information_schema.tables where table_schema = 'psa' and table_type = 'VIEW')")[0]
        n_tables, n_views = counts.split('|')
        summary = [
            f'psa schema: {n_tables} tables, {n_views} views; PSA tables outside psa: {len(outside)}',
            f'foreign keys on psa tables: {len(fks)} ({sum(1 for f in fks if f[2].startswith("core."))} to the shared core)',
            'result: ' + ('FAIL' if errs else 'pass'),
        ]
    finally:
        subprocess.run(['dropdb', '--if-exists', db], env=env, capture_output=True)

    with open(out_md, 'w') as f:
        f.write('# PSA load check (PSA-017)\n\n'
                'Generated by `blueprint/psa/check_ownership.py --load`. Do not edit by hand.\n\n'
                'One empty Postgres: the shared core, then `blueprint/hr`, `blueprint/finance` and `blueprint/psa` '
                '`schema.sql` in that order, with `ON_ERROR_STOP` so any "already exists" error stops the run. '
                'Then `information_schema` and `pg_constraint` are compared with `ownership.csv` and `fk_targets.csv`.\n\n'
                '```\n' + '\n'.join(log) + '\n```\n\n'
                '```\n' + '\n'.join(summary) + '\n```\n')
    return errs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--load', action='store_true', help='also load core, hr, finance and psa into one fresh database')
    ap.add_argument('--schema-dir', default=os.path.join(ROOT, 'blueprint'),
                    help='folder holding core/, hr/, finance/, psa/ (default blueprint/; a copy with pgvector swapped out works too)')
    ap.add_argument('--out', default=os.path.join(HERE, 'load_check.md'))
    a = ap.parse_args()
    rows, errs = static_check(os.path.join(HERE, 'schema.sql'))
    n = {s: sum(r['status'] == s for r in rows) for s in sorted(STATUSES)}
    print(f'ownership.csv: {len(rows)} tables (' + ', '.join(f'{v} {k}' for k, v in n.items()) + ')')
    if a.load and not errs:
        errs += load_check(rows, os.path.abspath(a.schema_dir), a.out)
        print(f'load check written to {os.path.relpath(a.out, ROOT)}')
    for e in errs:
        print(f'::error::{e}' if os.environ.get('GITHUB_ACTIONS') else f'ERROR: {e}')
    print('pass' if not errs else f'{len(errs)} problems')
    return 1 if errs else 0


if __name__ == '__main__':
    sys.exit(main())
