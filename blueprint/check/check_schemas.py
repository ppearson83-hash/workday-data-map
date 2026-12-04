"""Load the shared core and the three blueprint schemas into Postgres and report every collision (HR-020, HR-001).

Usage (from the repo root, with PGHOST/PGPORT/PGUSER/PGPASSWORD pointing at an empty Postgres):
    python3 blueprint/check/check_schemas.py            # check, write the report, compare with the baseline
    blueprint/check/run.sh                              # same, but starts the CI Postgres image in Docker first

The shared core (blueprint/core/migrations/*.sql, HR-001) is applied first in every run: the area files
import it rather than redefining person, org_unit, company, event_log, outbox and the rest.

Three runs, each in a fresh database:
  1. alone     the core alone, then the core plus each schema.sql (pass, or the first failing statement with file and line)
  2. together  the core and all three applied to one database exactly as written (no schema, shared search_path)
  3. side by side  the core and each file loaded into its own Postgres schema (core, hr, finance, psa; each area
               sees the core through its search_path) so the catalog can be
               compared and every clashing name listed, not just the first one: tables, views, indexes,
               sequences, types and functions. psql reports the line where the failing statement ends.

It writes blueprint/check/collisions.md and collisions.json, then exits 1 if
  - a schema fails to load on its own (or side by side),
  - a collision key (kind:name@areas) is not in collision_baseline.txt (new clash), or a baseline entry
    no longer collides (remove it, so the baseline shrinks as clashes are fixed),
  - synonyms.csv names a table that its area does not define,
  - a file creates objects outside its own area schema (e.g. schema-qualified public.x),
  - the together run fails on a name the side-by-side comparison did not report.
Needs only the standard library and the psql client.
"""
import argparse, csv, difflib, json, os, re, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.join(ROOT, 'blueprint', 'check')
MODULES = ['hr', 'finance', 'psa']
AREAS = ['core'] + MODULES  # 'core' is blueprint/core/migrations, applied before every module
DB_PREFIX = 'bp_check_'
DISPLAY = {'core': 'blueprint/core/migrations/*.sql', **{m: f'blueprint/{m}/schema.sql' for m in MODULES}}


def psql(db, *args, sql=None, env_extra=None, check=True):
    env = dict(os.environ, **(env_extra or {}))
    cmd = ['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db, *args]
    if sql is not None:
        cmd += ['-c', sql]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        sys.exit(f'psql failed: {" ".join(cmd)}\n{r.stderr}')
    return r


def query_json(db, sql):
    r = psql(db, '-A', '-t', sql=f'select coalesce(json_agg(t), \'[]\') from ({sql}) t')
    return json.loads(r.stdout)


def fresh_db(name):
    psql('postgres', sql=f'drop database if exists {name}')
    psql('postgres', sql=f'create database {name}')


def drop_db(name):
    psql('postgres', sql=f'drop database if exists {name}')


ERR_RE = re.compile(r'^psql:(?P<file>.*?):(?P<line>\d+): (?:ERROR|FATAL|error):\s+(?P<msg>.*)$', re.M)


def dump_core(db):
    """Schema-only dump of the core schema and core_log (SEC-008 read loggers), privileges included, for spotting
    modules that add to, alter or drop core objects. Only the core step may change either schema."""
    r = subprocess.run(['pg_dump', '--schema-only', '-n', 'core', '-n', 'core_log', '-d', db], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'pg_dump failed: {r.stderr}')
    lines = [l for l in r.stdout.splitlines() if not l.startswith(('\\restrict', '\\unrestrict'))]
    # pg_dump -n leaves out extensions and their member objects, so list the extensions installed into either schema.
    return lines + [f'-- extensions: {core_extensions(db)}']


def core_extensions(db):
    return psql(db, '-A', '-t', sql="select string_agg(e.extname || ' in ' || n.nspname, ', ' order by 1) from pg_extension e "
                "join pg_namespace n on n.oid = e.extnamespace where n.nspname in ('core', 'core_log')").stdout.strip()


def apply_file(db, path, display, search_path=None):
    """Apply one SQL file; return None on success or {file, line, error} for the first failing statement."""
    env = {'PGOPTIONS': f'-c search_path={search_path}'} if search_path else None
    r = psql(db, '-f', path, env_extra=env, check=False)
    if r.returncode == 0:
        return None
    m = ERR_RE.search(r.stderr)
    if not m:
        return {'file': display, 'line': None, 'error': r.stderr.strip().splitlines()[-1] if r.stderr.strip() else f'exit {r.returncode}'}
    return {'file': display, 'line': int(m['line']), 'error': m['msg'].strip()}


# ---------- catalog queries (run against the side-by-side database) ----------
NOT_EXT = "not exists (select 1 from pg_depend d where d.objid = {oid} and d.deptype = 'e')"
SCHEMAS = "('core','hr','finance','psa')"

Q_RELATIONS = f"""
select n.nspname as area, c.relname as name,
  case c.relkind when 'r' then 'table' when 'p' then 'table' when 'v' then 'view' when 'm' then 'view'
                 when 'i' then 'index' when 'I' then 'index' when 'S' then 'sequence' when 'f' then 'table'
                 when 'c' then 'type' end as kind,
  coalesce(it.relname, st.relname) as owner_table
from pg_class c join pg_namespace n on n.oid = c.relnamespace
left join pg_index ix on ix.indexrelid = c.oid left join pg_class it on it.oid = ix.indrelid
left join pg_depend sd on c.relkind = 'S' and sd.objid = c.oid and sd.deptype in ('a','i') and sd.refobjsubid > 0
left join pg_class st on st.oid = sd.refobjid
where n.nspname in {SCHEMAS} and c.relkind in ('r','p','v','m','i','I','S','f','c')
  and {NOT_EXT.format(oid='c.oid')}"""

Q_TYPES = f"""
select n.nspname as area, t.typname as name,
  case when c.relkind in ('r','p','f') then 'table' when c.relkind in ('v','m') then 'view'
       else case t.typtype when 'e' then 'enum' when 'd' then 'domain' when 'c' then 'composite' when 'r' then 'range' end
  end as type_kind
from pg_type t join pg_namespace n on n.oid = t.typnamespace
left join pg_class c on c.oid = t.typrelid
where n.nspname in {SCHEMAS} and t.typelem = 0
  and t.typtype in ('e','d','c','r') and {NOT_EXT.format(oid='t.oid')}"""

Q_FUNCTIONS = f"""
select n.nspname as area, p.proname as name, pg_get_function_identity_arguments(p.oid) as args,
  pg_get_function_result(p.oid) as result
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname in {SCHEMAS} and {NOT_EXT.format(oid='p.oid')}
order by 1, 2, 3"""

Q_COLUMNS = f"""
select n.nspname as area, c.relname as table_name, a.attnum as pos, a.attname as column_name,
  format_type(a.atttypid, a.atttypmod) as data_type, a.attnotnull as not_null
from pg_attribute a join pg_class c on c.oid = a.attrelid join pg_namespace n on n.oid = c.relnamespace
where n.nspname in {SCHEMAS} and c.relkind in ('r','p','v','m','f') and a.attnum > 0 and not a.attisdropped"""

Q_FKEYS = f"""
select n.nspname as area, k.conname as name, c.relname as table_name, rc.relname as ref_table,
  pg_get_constraintdef(k.oid) as definition
from pg_constraint k join pg_class c on c.oid = k.conrelid join pg_namespace n on n.oid = c.relnamespace
join pg_class rc on rc.oid = k.confrelid
where n.nspname in {SCHEMAS} and k.contype = 'f'"""


def by_name(rows):
    out = {}
    for r in rows:
        out.setdefault(r['name'], []).append(r)
    return out


def collect(db):
    rels, types, funcs = query_json(db, Q_RELATIONS), query_json(db, Q_TYPES), query_json(db, Q_FUNCTIONS)
    cols, fks = query_json(db, Q_COLUMNS), query_json(db, Q_FKEYS)
    columns = {}
    for c in sorted(cols, key=lambda c: (c['area'], c['table_name'], c['pos'])):
        columns.setdefault((c['area'], c['table_name']), []).append(c)
    tables = {(r['area'], r['name']) for r in rels if r['kind'] in ('table', 'view')}

    collisions = []
    # Relations (tables, views, indexes, sequences) share one namespace per schema.
    rel_groups = {n: g for n, g in by_name(rels).items() if len({r['area'] for r in g}) > 1}
    clashing_tables = {n for n, g in rel_groups.items() if all(r['kind'] in ('table', 'view') for r in g)}
    for name, g in sorted(rel_groups.items()):
        kinds = sorted({r['kind'] for r in g})
        owners = {r['owner_table'] for r in g}
        if set(kinds) <= {'index', 'sequence'} and len(owners) == 1 and owners <= clashing_tables:
            continue  # implied by one clashing table (e.g. outbox_pkey, outbox_id_seq); goes away with it
        if 'type' in kinds and set(kinds) <= {'type', 'table', 'view'}:
            continue  # composite type vs composite, table or view: reported by the type check below
        kind = kinds[0] if len(kinds) == 1 else 'relation'
        sides = {}
        for r in sorted(g, key=lambda r: AREAS.index(r['area'])):
            side = {'kind': r['kind']}
            if r['kind'] in ('table', 'view'):
                side['columns'] = [f"{c['column_name']} {c['data_type']}{' not null' if c['not_null'] else ''}"
                                   for c in columns.get((r['area'], name), [])]
                side['referenced_by'] = sorted({f"{f['table_name']}.{f['name']}" for f in fks
                                                if f['area'] == r['area'] and f['ref_table'] == name})
            elif r['owner_table']:
                side['on'] = r['owner_table']
            sides[r['area']] = side
        collisions.append({'key': f'{kind}:{name}', 'kind': kind, 'name': name, 'sides': sides})
    # Types (enums, domains, composites, ranges). Tables and views also own a row type of the same name, so a
    # table in one area and an enum in another clash here too; table-vs-table pairs are covered above.
    for name, g in sorted(by_name(types).items()):
        if len({t['area'] for t in g}) > 1 and not all(t['type_kind'] in ('table', 'view') for t in g):
            collisions.append({'key': f'type:{name}', 'kind': 'type', 'name': name,
                               'sides': {t['area']: {'kind': t['type_kind']} for t in g}})
    # Functions: same name in two areas (Postgres would overload or replace them in one schema).
    for name, g in sorted(by_name(funcs).items()):
        if len({f['area'] for f in g}) > 1:
            collisions.append({'key': f'function:{name}', 'kind': 'function', 'name': name,
                               'sides': {a: {'signatures': '; '.join(sorted(f"{name}({f['args']}) returns {f['result']}"
                                                                         for f in g if f['area'] == a))}
                                         for a in {f['area'] for f in g}}})
    # Foreign key constraint names are unique per table in Postgres, not per schema, so they cannot clash.
    # The foreign keys that point at each clashing table are listed under it (referenced_by) instead.
    for c in collisions:
        c['sides'] = {a: c['sides'][a] for a in AREAS if a in c['sides']}
        # The areas are part of the key, so a third area joining a known clash is a new collision.
        c['key'] = f"{c['kind']}:{c['name']}@{','.join(c['sides'])}"
    return collisions, columns, tables


# core_log is the core's own schema for the SEC-008 read loggers (core 0053): kept out of the API. It is left out here because
# dump_core diffs it after every module step, so anything a module adds to it or changes in it is reported there.
Q_STRAY = f"""
select n.nspname as schema, c.relname as name from pg_class c join pg_namespace n on n.oid = c.relnamespace
where n.nspname not in {SCHEMAS[:-1]},'core_log','extensions','pg_catalog','information_schema','pg_toast')
  and n.nspname not like 'pg_temp%' and n.nspname not like 'pg_toast%' and {NOT_EXT.format(oid='c.oid')}
union all
select n.nspname, p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname not in {SCHEMAS[:-1]},'core_log','extensions','pg_catalog','information_schema') and {NOT_EXT.format(oid='p.oid')}
union all
select n.nspname, t.typname from pg_type t join pg_namespace n on n.oid = t.typnamespace
where n.nspname not in {SCHEMAS[:-1]},'core_log','extensions','pg_catalog','information_schema','pg_toast')
  and n.nspname not like 'pg_t%' and t.typrelid = 0 and t.typelem = 0 and {NOT_EXT.format(oid='t.oid')}
order by 1, 2"""


def load_synonyms(columns, tables):
    groups, errors = [], []
    with open(os.path.join(HERE, 'synonyms.csv'), newline='') as f:
        for row in csv.DictReader(f):
            g = {'concept': row['concept'], 'note': row.get('note', ''), 'sides': {}}
            for a in AREAS:
                for t in [x.strip() for x in (row.get(a) or '').split('|') if x.strip()]:
                    if (a, t) not in tables:
                        errors.append(f'synonyms.csv: {row["concept"]}: {a} has no table or view named {t}')
                        continue
                    g['sides'].setdefault(a, []).append(
                        {'table': t, 'columns': [c['column_name'] for c in columns.get((a, t), [])]})
            groups.append(g)
    return groups, errors


def read_baseline(path):
    keys = []
    with open(path) as f:
        for line in f:
            line = line.split('#', 1)[0].strip()
            if line:
                keys.append(line)
    return keys


# ---------- report ----------
def md_escape(s):
    return ' '.join(str(s).split()).replace('|', '\\|').replace('`', "'")


def write_report(result, md_path, json_path):
    with open(json_path, 'w') as f:
        json.dump(result, f, indent=1, sort_keys=False)
        f.write('\n')
    L = ['# Blueprint schema collisions', '',
         'Generated by `blueprint/check/check_schemas.py` (HR-020). Do not edit by hand: run `blueprint/check/run.sh`.', '',
         '## Each schema alone', '', 'The core alone, then the core plus each area file.', '', '| Area | File | Result |', '|---|---|---|']
    for a in AREAS:
        r = result['alone'][a]
        L.append(f"| {a} | {DISPLAY[a]} | " +
                 ('pass' if r is None else f"fails in {r['file']}, statement ending at line {r['line']}: {md_escape(r['error'])}") + ' |')
    t = result['together']
    L += ['', '## The core and all three in one database, as written', '',
          'Applied in the order ' + ', '.join(DISPLAY[a] for a in AREAS) + ' with no schema or search_path set.', '',
          ('Result: pass.' if t is None else f"Result: fails in {t['file']}, statement ending at line {t['line']}: `{t['error']}`"), '']
    s = result['side_by_side']
    L += ['## Collisions', '',
          'The core and each file loaded into its own Postgres schema (core, hr, finance, psa) and the catalogs compared. '
          'Indexes and sequences that only clash because their tables clash are left out. '
          'Foreign key names are unique per table in Postgres, so they cannot clash; the foreign keys pointing at '
          'each clashing table are listed under it.', '']
    if s['load_errors']:
        L += ['Side-by-side load failed, so this list is incomplete:', '']
        L += [f"- {e['file']} line {e['line']}: {e['error']}" for e in s['load_errors']] + ['']
    if s.get('core_changes'):
        L += ['Areas that change the core (drop, alter, re-grant or replace a core object):', '']
        for c in s['core_changes']:
            L += [f"- {c['file']}:"] + [f"  - `{md_escape(d)}`" for d in c['diff'][:10]]
        L.append('')
    cs = result['collisions']
    L += [(f'{len(cs)} collisions: ' + ', '.join(f"`{c['key']}`" for c in cs) + '.') if cs else 'No collisions.', '']
    for c in cs:
        areas = list(c['sides'])
        L += [f"### {c['kind']} `{c['name']}` ({', '.join(areas)})", '']
        if any('columns' in v for v in c['sides'].values()):
            cols = {a: c['sides'][a].get('columns', []) for a in areas}
            L += ['| # | ' + ' | '.join(areas) + ' |', '|---|' + '---|' * len(areas)]
            for i in range(max(len(v) for v in cols.values())):
                L.append(f'| {i + 1} | ' + ' | '.join(md_escape(cols[a][i]) if i < len(cols[a]) else '' for a in areas) + ' |')
            refs = [f"{a}: {', '.join(c['sides'][a]['referenced_by']) or 'none'}" for a in areas if 'referenced_by' in c['sides'][a]]
            L += ['', 'Referenced by (foreign keys that a merge has to repoint): ' + '; '.join(refs) + '.', '']
        else:
            for a in areas:
                L.append(f"- {a}: " + ', '.join(f'{k} {md_escape(v)}' for k, v in c['sides'][a].items()))
            L.append('')
    L += ['## Same concept, different names', '',
          'From `blueprint/check/synonyms.csv` (input for HR-001; `core` is the shared core). Columns listed in table order.', '']
    for g in result['synonyms']:
        L += [f"### {g['concept']}", ''] + ([g['note'], ''] if g['note'] else [])
        for a in AREAS:
            for t in g['sides'].get(a, []):
                L.append(f"- {a} `{t['table']}`: {', '.join(t['columns'])}")
            if a not in g['sides']:
                L.append(f'- {a}: no table')
        L.append('')
    b = result['baseline']
    L += ['## Baseline', '', f"`blueprint/check/collision_baseline.txt` lists {len(b['entries'])} known collisions. "
          'CI fails on a collision missing from it and on an entry that no longer collides, so the list can only shrink.', '']
    with open(md_path, 'w') as f:
        f.write('\n'.join(L).rstrip() + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--baseline', default=os.path.join(HERE, 'collision_baseline.txt'))
    ap.add_argument('--out-dir', default=HERE, help='where collisions.md/json go (default blueprint/check)')
    ap.add_argument('--schema-dir', default=os.path.join(ROOT, 'blueprint'),
                    help='folder holding hr/, finance/, psa/ schema.sql (default blueprint/)')
    ap.add_argument('--append', action='append', default=[], metavar='AREA=SQL',
                    help='append SQL to one area\'s schema before checking (used by CI to prove a new clash fails)')
    a = ap.parse_args()
    if not shutil.which('psql'):
        sys.exit('psql client not found')

    tmp = tempfile.mkdtemp(prefix='bp_check_')
    files, display = {}, {}  # area -> list of (temp path, display path), applied in order
    core_dir = os.path.join(a.schema_dir, 'core', 'migrations')
    sources = {'core': sorted(os.path.join(core_dir, f) for f in os.listdir(core_dir) if re.match(r'\d+.*\.sql$', f))}
    sources.update({m: [os.path.join(a.schema_dir, m, 'schema.sql')] for m in MODULES})
    for extra in a.append:
        if extra.partition('=')[0] not in AREAS:
            sys.exit(f'--append: unknown area {extra.partition("=")[0]!r} (use one of {", ".join(AREAS)})')
    for area in AREAS:
        files[area] = []
        for i, src in enumerate(sources[area]):
            sql = open(src).read()
            if i == len(sources[area]) - 1:
                for extra in a.append:
                    k, _, v = extra.partition('=')
                    if k == area:
                        sql += '\n' + v + '\n'
            dst = os.path.join(tmp, f'{area}_{i:03d}.sql')
            open(dst, 'w').write(sql)
            shown = os.path.relpath(src, ROOT) if os.path.abspath(src).startswith(ROOT + os.sep) else src
            files[area].append((dst, shown))
    display = DISPLAY
    extensions = sorted({m.lower() for fs in files.values() for p, _ in fs
                         for m in re.findall(r'create\s+extension\s+if\s+not\s+exists\s+"?(\w+)"?',
                                            re.sub(r'--[^\n]*', '', open(p).read()), re.I)})

    def apply_area(db, area, search_path=None):
        for path, shown in files[area]:
            err = apply_file(db, path, shown, search_path)
            if err:
                return err
        return None

    result = {'alone': {}, 'together': None, 'side_by_side': {'load_errors': []}}
    try:
        for area in AREAS:  # 1. alone: the core alone, then the core plus each module
            db = DB_PREFIX + area
            fresh_db(db)
            err = apply_area(db, 'core') if area != 'core' else None
            if err:
                err = dict(err, error=f"the core fails before {display[area]} is applied: {err['error']}")
            before = core_extensions(db)
            result['alone'][area] = err or apply_area(db, area)
            # The side-by-side run preinstalls every named extension into extensions, so `create extension if not
            # exists x schema core_log` is a no-op there; here, on a plain core, it would land in the core's schemas.
            if area != 'core' and not result['alone'][area] and core_extensions(db) != before:
                result.setdefault('alone_core_extensions', []).append(
                    {'area': area, 'file': display[area], 'diff': [f'-- extensions: {before}', f'+-- extensions: {core_extensions(db)}']})
            drop_db(db)
        db = DB_PREFIX + 'together'  # 2. together, as written
        fresh_db(db)
        for area in AREAS:
            err = apply_area(db, area)
            if err:
                result['together'] = err
                break
        drop_db(db)
        db = DB_PREFIX + 'side_by_side'  # 3. side by side
        fresh_db(db)
        psql(db, sql='create schema extensions; ' + ''.join(
            f'create extension if not exists "{e}" schema extensions; ' for e in extensions)
            + ''.join(f'create schema {s}; ' for s in AREAS))
        result['side_by_side']['core_changes'] = list(result.pop('alone_core_extensions', []))
        core_before = None
        for area in AREAS:
            path = f'{area},extensions' if area == 'core' else f'{area},core,extensions'
            err = apply_area(db, area, search_path=path)
            if err:
                result['side_by_side']['load_errors'].append(err)
            # A module that drops, alters, re-grants or replaces a core object changes the core schema itself,
            # which a name comparison cannot see (drop table outbox; create table outbox ... leaves one outbox).
            after = dump_core(db)
            if core_before is not None and after != core_before:
                diff = [l for l in difflib.unified_diff(core_before, after, lineterm='', n=0)
                        if l[:1] in '+-' and l[1:].strip() and not l.startswith(('+++', '---'))]
                result['side_by_side']['core_changes'].append({'area': area, 'file': display[area], 'diff': diff[:40]})
            core_before = after
        collisions, columns, tables = collect(db)
        stray = query_json(db, Q_STRAY)
        drop_db(db)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    synonyms, syn_errors = load_synonyms(columns, tables)
    baseline = read_baseline(a.baseline)
    current = [c['key'] for c in collisions]
    new = sorted(set(current) - set(baseline))
    stale = sorted(set(baseline) - set(current))
    dupes = sorted({k for k in baseline if baseline.count(k) > 1})
    result.update(collisions=collisions, synonyms=synonyms,
                  baseline={'entries': sorted(set(baseline)), 'new': new, 'stale': stale})
    os.makedirs(a.out_dir, exist_ok=True)
    write_report(result, os.path.join(a.out_dir, 'collisions.md'), os.path.join(a.out_dir, 'collisions.json'))

    problems = []
    for area in AREAS:
        r = result['alone'][area]
        print(f"{display[area]} {'alone' if area == 'core' else 'on the core'}: " + ('pass' if r is None else f"FAIL in {r['file']}, statement ending at line {r['line']}: {r['error']}"))
        if r:
            problems.append(f"{display[area]} does not load on its own (line {r['line']}: {r['error']})")
    t = result['together']
    print('core and all three together: ' + ('pass' if t is None else f"fails in {t['file']} line {t['line']}: {t['error']}"))
    if t:
        m = re.search(r'"([^"]+)" already exists', t['error'])
        if not m or m.group(1) not in {c['name'] for c in collisions}:
            problems.append(f"the together run fails on something the side-by-side comparison did not report: {t['error']}")
    problems += [f"object created outside the area schemas (schema-qualified?): {o['schema']}.{o['name']}" for o in stray]
    for c in result['side_by_side']['core_changes']:
        problems.append(f"{c['file']} changes core objects instead of building on them (first lines: {' | '.join(c['diff'][:3])})")
    for e in result['side_by_side']['load_errors']:
        problems.append(f"side-by-side load failed in {e['file']} line {e['line']}: {e['error']}")
    print(f'{len(current)} collisions: ' + ', '.join(current))
    problems += [f'new collision not in the baseline: {k} (resolve it, or add it to {os.path.relpath(a.baseline, ROOT)} with a reason)' for k in new]
    problems += [f'baseline entry no longer collides: {k} (remove it from {os.path.relpath(a.baseline, ROOT)})' for k in stale]
    problems += [f'baseline lists {k} more than once' for k in dupes]
    problems += syn_errors
    for p in problems:
        print(f'::error::{p}' if os.environ.get('GITHUB_ACTIONS') else f'ERROR: {p}')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
