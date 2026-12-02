"""Check the PSA schema files and prove PSA loads beside HR and Finance and seeds a demo practice (PSA-017, PSA-001).

    python3 blueprint/psa/check_ownership.py              # static: ownership.csv vs the CREATE TABLEs in schema.sql
    PGHOST=... python3 blueprint/psa/check_ownership.py --load
        # also: fresh database, core migrations, then hr, finance and psa schema.sql in that order;
        # fails on any load error, checks information_schema and the foreign keys against fk_targets.csv,
        # then a second fresh database: core migrations and core seed, blueprint/psa/migrate.sh twice,
        # blueprint/psa/seed.sh twice and the consultant rate query; rewrites blueprint/psa/load_check.md.

Static checks
  - ownership.csv has exactly one row per CREATE TABLE in schema.sql (in_schema_sql=yes), plus rows for tables
    PSA gave up to the shared core (in_schema_sql=no, status shared-core);
  - status is psa-owned, shared-core (owner_area named) or dropped (replacement and owner_area named);
  - a dropped table still in schema.sql names the item that removes it (transitional_until);
  - shared-core and dropped rows list the columns the shared table lacks (shared_table_missing_columns);
  - schema.sql is what build_schema.py makes from migrations/;
  - crosswalk.csv has a row for every PSA table, and every Workday table id in it is in the PSA knowledge base
    (kb/snapshot/psa/data_model/tables.csv);
  - the PSA rows of security/sensitivity/register.csv (SEC-004) use only the eight classes.
With --load
  - every statement loads (ON_ERROR_STOP), so no PSA statement fails with "already exists";
  - every PSA table created by schema.sql is in the psa schema; none is left in public; shared-core rows resolve
    to a core table outside psa;
  - fk_targets.csv has exactly one row per foreign key on a psa table, with the same current target, and names
    the target each key will point to;
  - every psa table has a COMMENT and every psa column exactly one row in security/sensitivity/register.csv;
  - migrations apply once (a second run applies 0), the seed is rerunnable with the counts in
    seed/expected_counts.csv, company, org_unit, event_log, worker, customer and approval_task each have one
    definition at most, and the rate query returns a bill rate and a cost rate for consultant PSA-0001.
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
CLASSES = {'public', 'internal', 'contact', 'employment', 'statutory', 'compensation', 'bank', 'special_category', 'gov_id'}
KB_TABLES = os.path.join(ROOT, 'kb', 'snapshot', 'psa', 'data_model', 'tables.csv')
REGISTER = os.path.join(ROOT, 'security', 'sensitivity', 'register.csv')


def psa_register():
    """PSA rows of the SEC-004 sensitivity register (owned by the Security module; PSA keeps its rows current)."""
    with open(REGISTER, newline='') as f:
        return [r for r in csv.DictReader(f) if r['area'] == 'psa']


def read_csv(name):
    with open(os.path.join(HERE, name), newline='') as f:
        return list(csv.DictReader(f))


def create_tables(sql):
    """Tables the migrations leave in place: each CREATE TABLE, less any a later migration drops (PSA-021)."""
    sql = re.sub(r'--[^\n]*', '', sql)
    sql = re.sub(r'\$(\w*)\$.*?\$\1\$', '', sql, flags=re.S)  # function bodies and DO blocks run elsewhere
    out = []
    for m in re.finditer(r'\b(create|drop)\s+table\s+(?:if\s+(?:not\s+)?exists\s+)?(?:psa\.)?"?(\w+)"?', sql, re.I):
        if m.group(1).lower() == 'create':
            out.append(m.group(2))
        elif m.group(2) in out:
            out.remove(m.group(2))
    return out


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
    sys.path.insert(0, HERE)
    import build_schema
    if open(schema_sql).read() != build_schema.build():
        errs.append('schema.sql is out of date with migrations/: run python3 blueprint/psa/build_schema.py')
    kb_ids = {r['table_id'] for r in csv.DictReader(open(KB_TABLES))}
    cw = read_csv('crosswalk.csv')
    errs += [f'crosswalk.csv has no row for {t}' for t in sorted(set(in_file) - {r['psa_table'] for r in cw})]
    errs += [f'crosswalk.csv names {r["psa_table"]}, which schema.sql does not create' for r in cw if r['psa_table'] not in in_file]
    for r in cw:
        if r['workday_table_id'] and r['workday_table_id'] not in kb_ids:
            errs.append(f'crosswalk.csv: Workday table {r["workday_table_id"]} ({r["psa_table"]}) is not in the PSA knowledge base')
        if not r['workday_table_id'] and r['relation'] != 'gap':
            errs.append(f'crosswalk.csv: {r["psa_table"]} has no Workday table, so its relation must be gap')
    errs += [f'register.csv: psa.{r["table"]}.{r["column"]} has class {r["sensitivity_class"]!r}, not one of the eight SEC-004 classes'
             for r in psa_register() if r['sensitivity_class'] not in CLASSES]
    return rows, errs


CORE_STEP = re.compile(r'/core/(migrate|seed)\.sh$')


def run(cmd, env, log):
    log.append('$ ' + ' '.join(cmd))
    p = subprocess.run(cmd, env=env, capture_output=True, text=True)
    out = (p.stdout + p.stderr).strip()
    # The core's own output lists its migrations and seed counts, which change with every core PR. Keep it out of
    # the committed load_check.md so a core change never makes this file stale; show it only when the step fails.
    if any(CORE_STEP.search(c) for c in cmd) and p.returncode == 0:
        out = 'ok (core output not recorded: it changes with every core migration)'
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
        return [f'createdb failed: {log[-1]}'], False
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
            return errs + [l for l in log if 'ERROR' in l], False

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
                fks.add((t, col, ('core' if rs == 'public' else rs) + '.' + rt))
        fk_rows = read_csv('fk_targets.csv')
        listed = {(r['table'], r['column'], r['references_now']) for r in fk_rows}
        errs += [f'fk_targets.csv is missing the foreign key {t}.{c} -> {ref}' for t, c, ref in sorted(fks - listed)]
        errs += [f'fk_targets.csv lists {t}.{c} -> {ref}, which the loaded schema does not have' for t, c, ref in sorted(listed - fks)]
        errs += [f'fk_targets.csv: {r["table"]}.{r["column"]} has no target' for r in fk_rows if not r['references_after']]

        no_comment = [l for l in sql("select c.relname from pg_class c where c.relnamespace = 'psa'::regnamespace "
                                     "and c.relkind = 'r' and obj_description(c.oid, 'pg_class') is null") if l]
        errs += [f'psa.{t} has no COMMENT naming the Workday table(s) it replaces' for t in no_comment]
        cols = {tuple(l.split('|')) for l in sql("select c.relname, a.attname from pg_attribute a join pg_class c on c.oid = a.attrelid "
                                                 "where c.relnamespace = 'psa'::regnamespace and c.relkind = 'r' "
                                                 "and a.attnum > 0 and not a.attisdropped") if l}
        sens = [(r['table'], r['column']) for r in psa_register()]
        errs += [f'security/sensitivity/register.csv has no class for psa.{t}.{c}' for t, c in sorted(cols - set(sens))]
        errs += [f'security/sensitivity/register.csv lists psa.{t}.{c}, which does not exist' for t, c in sorted(set(sens) - cols)]
        errs += [f'security/sensitivity/register.csv lists psa.{t}.{c} more than once' for t, c in sorted({x for x in sens if sens.count(x) > 1})]

        no_rls = [l for l in sql("select c.relname from pg_class c where c.relnamespace = 'psa'::regnamespace "
                                 "and c.relkind = 'r' and not c.relrowsecurity") if l]
        errs += [f'psa.{t} has row-level security off (deny by default, SEC-027)' for t in no_rls]

        counts = sql("select (select count(*) from information_schema.tables where table_schema = 'psa' and table_type = 'BASE TABLE'), "
                     "(select count(*) from information_schema.tables where table_schema = 'psa' and table_type = 'VIEW')")[0]
        n_tables, n_views = counts.split('|')
        summary = [
            f'psa schema: {n_tables} tables, {n_views} views; PSA tables outside psa: {len(outside)}',
            f'foreign keys on psa tables: {len(fks)} ({sum(1 for f in fks if f[2].startswith("core."))} to the shared core)',
            f'columns with a sensitivity class: {len(cols & set(sens))} of {len(cols)}',
        ]
    finally:
        subprocess.run(['dropdb', '--if-exists', db], env=env, capture_output=True)
    seed_errs, seed_log, seed_summary = migrate_and_seed(schema_dir, env)
    errs += seed_errs
    summary += seed_summary + ['result: ' + ('FAIL' if errs else 'pass')]

    with open(out_md, 'w') as f:
        f.write('# PSA load check (PSA-017, PSA-001)\n\n'
                'Generated by `blueprint/psa/check_ownership.py --load`. Do not edit by hand.\n\n'
                '## 1. Beside HR and Finance\n\n'
                'One empty Postgres: the shared core, then `blueprint/hr`, `blueprint/finance` and `blueprint/psa` '
                '`schema.sql` in that order, with `ON_ERROR_STOP` so any "already exists" error stops the run. '
                'Then `information_schema` and `pg_constraint` are compared with `ownership.csv`, `fk_targets.csv` and '
                'the PSA rows of `security/sensitivity/register.csv`.\n\n'
                '```\n' + '\n'.join(log) + '\n```\n\n'
                '## 2. Migrations and the demo practice\n\n'
                'A second empty Postgres: core migrations and the core demo organisation, then the PSA migrations and the '
                'PSA seed, each run twice to prove they are rerunnable, then the consultant rate query.\n\n'
                '```\n' + '\n'.join(seed_log) + '\n```\n\n'
                '```\n' + '\n'.join(summary) + '\n```\n')
    return errs, True


def migrate_and_seed(schema_dir, env):
    errs, shown = [], []
    db = 'psa_seed_check'
    q = ['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db]
    subprocess.run(['dropdb', '--if-exists', db], env=env, capture_output=True)
    rc, _ = run(['createdb', db], env, shown)
    if rc:
        return [f'createdb {db} failed: {shown[-1]}'], shown, []
    try:
        for s in (['bash', os.path.join(schema_dir, 'core', 'migrate.sh'), '-d', db],
                  ['bash', os.path.join(schema_dir, 'core', 'seed.sh'), '-d', db],
                  ['bash', os.path.join(schema_dir, 'psa', 'migrate.sh'), '-d', db],
                  ['bash', os.path.join(schema_dir, 'psa', 'migrate.sh'), '-d', db],
                  ['bash', os.path.join(schema_dir, 'psa', 'seed.sh'), '-d', db],
                  ['bash', os.path.join(schema_dir, 'psa', 'seed.sh'), '-d', db]):
            rc, _ = run(s, env, shown)
            if rc:
                errs.append(f'{" ".join(s[1:])} failed: {shown[-1]}')
                break
        if not errs and not shown[-1].endswith('psa seed counts match seed/expected_counts.csv'):
            errs.append('the second PSA seed run did not match seed/expected_counts.csv')
        if not errs and 'psa migrations: 0 applied' not in '\n'.join(shown):
            errs.append('a second blueprint/psa/migrate.sh run applied migrations again')
        rate = []
        if not errs:
            rc, out = run(q + ['-A', '-F', ' | ', '-v', 'worker_number=PSA-0001',
                               '-c', 'set search_path = psa, public', '-f', os.path.join(HERE, 'queries', 'consultant_rates.sql')],
                          env, shown)
            rate = [l for l in out.splitlines()[1:] if l.startswith('PSA-0001')]
            if rc or not rate or any(not x.strip() for x in rate[0].split(' | ')[4:6]):
                errs.append('the consultant rate query returned no bill rate and cost rate for PSA-0001')
        if not errs:  # PSA-010 and later behaviour tests, each on its own fresh database
            mark = len(shown)
            rc, out = run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', os.path.join(HERE, 'tests')], env, shown)
            raw = '\n'.join(shown[mark + 1:])
            summary = (re.findall(r'^(?:\d+ \w+(?:, )?)+.*$', raw, re.M) or ['no pytest summary'])[-1]
            summary = re.sub(r' in [\d.]+s.*$', '', summary)
            shown[mark:] = ['$ python -m pytest -q blueprint/psa/tests', summary]
            if rc or 'passed' not in summary or re.search(r'skipped|failed|error', summary):
                errs.append(f'blueprint/psa/tests did not all pass (a skip counts as a failure): {summary}')
        defs = []
        for line in subprocess.run(q + ['-A', '-t', '-F', '|', '-c',
                                        "select table_name, count(*) from information_schema.tables where table_name in "
                                        "('company','org_unit','event_log','worker','customer','approval_task') group by 1 order by 1"],
                                   env=env, capture_output=True, text=True).stdout.split():
            t, n = line.split('|')
            defs.append(f'{t} {n}')
            if int(n) > 1:
                errs.append(f'{t} is defined {n} times')
        errs += [f'{t} still exists after PSA-001' for t in ('worker', 'approval_task') if any(d.startswith(t + ' ') for d in defs)]
    finally:
        subprocess.run(['dropdb', '--if-exists', db], env=env, capture_output=True)
    log = [re.sub(re.escape(schema_dir.rstrip('/')) + '/', 'blueprint/', l) for l in shown]
    log = [re.sub(re.escape(HERE) + '/', 'blueprint/psa/', l) for l in log]
    log = [l for l in log if 'already exists, skipping' not in l]
    return errs, log, ['definitions of shared names (table count): ' + ', '.join(defs)]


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
        more, written = load_check(rows, os.path.abspath(a.schema_dir), a.out)
        errs += more
        print(f'load check written to {os.path.relpath(a.out, ROOT)}' if written else 'load failed: load_check.md not written')
    for e in errs:
        print(f'::error::{e}' if os.environ.get('GITHUB_ACTIONS') else f'ERROR: {e}')
    print('pass' if not errs else f'{len(errs)} problems')
    return 1 if errs else 0


if __name__ == '__main__':
    sys.exit(main())
