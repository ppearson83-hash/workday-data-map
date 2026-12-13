"""Generate the Microsoft Fabric workspace items from the data model and a staging run (FAB-001).

    python3 fabric/build.py --staging <staging run folder> [--check]

Reads
  - a staging run (staging/writer.py: <run>/manifest.json and <run>/<schema>/<table>.parquet)
  - fabric/gold/*.sql        gold tables, in a SQL subset that runs in both Spark SQL and DuckDB
  - fabric/model/*.csv       gold column lineage and descriptions, relationships, DAX measures
  - security/sensitivity/register.csv   the class of every source column
  - the run's role_definition and role_class_grant tables (the core access model, SEC-005)

Writes (all generated; never edit by hand)
  - fabric/workspace/  items that fabric-cicd publishes: WorkdayLakehouse.Lakehouse, LoadStaging.Notebook,
                       Workforce.SemanticModel (TMDL, Direct Lake), plus parameter.yml
  - fabric/workspace/Workforce.Report  the Workforce report (FAB-003, PBIR) from fabric/model/report.json, bound to
                       the Workforce model by a relative path that fabric-cicd swaps for the published model
  - fabric/workspace/Finance.SemanticModel  the Finance model (FAB-004) from fabric/gold/finance and fabric/model/finance;
                       fabric/out/finance/ holds its model.json and lineage.csv
  - fabric/out/model.json      tables, columns, classes, row counts on the run, and what each role can see
  - fabric/out/report.json     the report's pages and fields, and which roles can use it (every field visible)
  - fabric/out/lineage.csv     gold column -> source column -> sensitivity class
  - fabric/out/onelake_roles.json   the lakehouse's OneLake data access roles (FAB-008, SEC-041): none. Default deny:
                       no Viewer reads bronze, silver or gold files or tables; people read only through the semantic
                       model, whose roles come from the core access model. deploy.py applies it and checks it.

It also runs the gold SQL in DuckDB against the run, so a SQL error, a column missing from model/columns.csv or a
column without a class fails here, not in Fabric. --check fails if the committed outputs differ from a fresh build.
"""
from __future__ import annotations

import argparse
import csv
import filecmp
import json
import re
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / 'fabric'
NS = uuid.UUID('6f1c4a52-9a57-4b8e-9d0e-1f0a3c7e2b11')  # lineage tags and logical ids are uuid5 under this
LAKEHOUSE, NOTEBOOK, MODEL = 'WorkdayLakehouse', 'LoadStaging', 'Workforce'
REPORT = 'Workforce'
EXPRESSION = f'DirectLake - {LAKEHOUSE}'
# Placeholders that parameter.yml swaps for the real ids at deploy time (fabric-cicd dynamic replacement).
WS_PLACEHOLDER = '00000000-0000-0000-0000-00000000f001'
LH_PLACEHOLDER = '00000000-0000-0000-0000-00000000f002'
CLASSES = ['public', 'internal', 'contact', 'employment', 'compensation', 'bank', 'statutory', 'special_category', 'gov_id']
PLATFORM_SCHEMA = 'https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json'


def tag(*parts) -> str:
    return str(uuid.uuid5(NS, '/'.join(parts)))


def render(sql: str, dialect: str, as_of: str | None = None) -> str:
    """Macros: {{date_add(d, n)}}, {{add_months(d, n)}}, {{days_between(a, b)}} and {{json_text(col, key)}} (the dialect differences) and {{as_of}}, the run's as_of date. With as_of
    None the {{as_of}} macro stays, and the notebook fills it from the manifest at load time."""
    def date_add(m):
        a, b = [x.strip() for x in m.group(1).rsplit(',', 1)]
        return f'date_add({a}, {b})' if dialect == 'spark' else f'({a} + {b})'
    sql = re.sub(r'\{\{date_add\((.*?)\)\}\}', date_add, sql)

    def add_months(m):   # {{add_months(d, n)}}: n whole months after date d, as a date
        a, b = [x.strip() for x in m.group(1).rsplit(',', 1)]
        if not re.fullmatch(r'-?\d+', b):
            raise SystemExit(f'add_months count {b!r} must be a whole number')
        return f'add_months({a}, {b})' if dialect == 'spark' else f"cast({a} + interval '{b}' month as date)"
    sql = re.sub(r'\{\{add_months\((.*?)\)\}\}', add_months, sql)

    def days_between(m):   # {{days_between(a, b)}}: whole days from date a to date b
        a, b = [x.strip() for x in m.group(1).rsplit(',', 1)]
        return f'datediff({b}, {a})' if dialect == 'spark' else f'({b} - {a})'
    sql = re.sub(r'\{\{days_between\((.*?)\)\}\}', days_between, sql)

    def json_text(m):   # {{json_text(col, key)}}: one key of a JSON text column, as text
        col, key = [x.strip() for x in m.group(1).rsplit(',', 1)]
        if not re.fullmatch(r'[a-z_][a-z0-9_]*', key):
            raise SystemExit(f'json_text key {key!r} must be a plain name')
        return (f"get_json_object({col}, '$.{key}')" if dialect == 'spark' else f"json_extract_string({col}, '$.{key}')")
    sql = re.sub(r'\{\{json_text\((.*?)\)\}\}', json_text, sql)
    if as_of is not None:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', as_of):
            raise SystemExit(f'as_of {as_of!r} is not a date')
        sql = sql.replace('{{as_of}}', f"date '{as_of}'")
    return sql


# The semantic models on the one lakehouse. Each has its own gold SQL folder, its own column, relationship and
# measure lists, and its own roles from the core access model:
#   Workforce  every core role. Rows (FAB-012): every table with an employment_id has its own filter, named in
#              'filters'; a table without one fails the build (deny by default), and so does a table with no
#              employment_id that is not named as shared.
#                current  dim_worker_current: the people in the viewer's scope today (sec_scope).
#                dated    the facts: every month of a person for a grant not tied to an org (sec_scope.full_history:
#                         self, all); for an org grant only the assignment slice and month pairs in sec_scope_month
#                         (slice_month_key), so a past team member or leaver shows for their time in the viewer's
#                         org and no other.
#                people   dim_worker (identity only): anyone in either scope table.
#              'scopes' are the per-viewer tables: hidden, shown to a viewer for their own rows of the role only.
#              'helpers' are gold tables the lakehouse keeps but the model never holds.
#   Finance    (FAB-004) only the roles whose core area is finance: a viewer holding no finance role is in no role of
#              the model, so sees nothing (default deny). Finance tables are business data (class internal), which a
#              finance role reads; any higher class still follows its core class grants. Rows: every table with a
#              company_id is filtered to the companies fin_sec_scope gives the viewer under that role, from the role
#              assignment's scope (all, or a company-type org unit and the company-type units below it). A table
#              without company_id must be named in 'shared' (the one chart of accounts), or the build fails. A model
#              that ends up with no role fails the build: Power BI shows every row of a model without roles.
#              'reads' is the one rule here not taken from role_class_grant: core grants classes of person data, and
#              finance tables are business data (internal); a finance-area role reads them, nothing else does.
#   PSA        (FAB-005) only the roles whose core area is psa. Columns follow core class grants alone (project_manager
#              reads internal: hours, never the compensation-class cost). Rows: every table with a project_id is
#              filtered to psa_sec_scope, which mirrors runs_project in PSA migration 0010; the worker name list is
#              the one shared table (the directory view core gives anyone signed in).
CURRENT = '[employment_id] IN CALCULATETABLE ( VALUES ( {scope}[employment_id] ), {who} )'
DATED = ('[employment_id] IN CALCULATETABLE ( VALUES ( {scope}[employment_id] ), {who}, {scope}[full_history] = TRUE () ) '
         '|| [slice_month_key] IN CALCULATETABLE ( VALUES ( sec_scope_month[slice_month_key] ), {who_sec_scope_month} )')
MODELS = [
    {'name': 'Workforce', 'gold': 'gold', 'spec': 'model', 'out': 'out', 'roles': 'all', 'reads': set(),
     'key': 'employment_id', 'scope': 'sec_scope', 'row_tables': None,
     'scopes': ['sec_scope', 'sec_scope_month', 'sec_hidden_month'], 'helpers': {'scope_month_base'},
     'shared': {'dim_company', 'dim_org_unit', 'dim_location', 'dim_job_profile', 'dim_date'},
     'filters': {
         'dim_worker_current': CURRENT,
         'dim_worker': CURRENT + ' || [employment_id] IN CALCULATETABLE ( VALUES ( sec_scope_month[employment_id] ), '
                                 '{who_sec_scope_month} )',
         'fact_assignment': DATED, 'fact_leave_request': DATED, 'fact_worker_event': DATED},
     'description': 'Workforce analytics on the gold tables (Direct Lake), with roles from the core access model.'},
    {'name': 'Finance', 'gold': 'gold/finance', 'spec': 'model/finance', 'out': 'out/finance', 'roles': 'finance',
     'reads': {'internal'}, 'key': 'company_id', 'scope': 'fin_sec_scope', 'row_tables': None,
     'shared': {'fin_dim_ledger_account'}, 'needs_schema': 'finance',
     # FAB-011: a company grant (fin_sec_scope row without cost_center_id) shows everything of the company. A
     # cost-centre grant shows only what is listed here: that centre's journal lines and the company's dimension rows.
     # Every other table ('*', the trial balance and any future fact) needs a company grant: deny by default.
     'filters': {
         '*': '[company_id] IN CALCULATETABLE ( VALUES ( {scope}[company_id] ), {who}, ISBLANK ( {scope}[cost_center_id] ) )',
         'fin_dim_company': '[company_id] IN CALCULATETABLE ( VALUES ( {scope}[company_id] ), {who} )',
         'fin_dim_fiscal_period': '[company_id] IN CALCULATETABLE ( VALUES ( {scope}[company_id] ), {who} )',
         'fin_fact_journal_line': '[company_id] IN CALCULATETABLE ( VALUES ( {scope}[company_id] ), {who}, '
                                  'ISBLANK ( {scope}[cost_center_id] ) ) || CONTAINS ( CALCULATETABLE ( {scope}, {who} ), '
                                  '{scope}[company_id], [company_id], {scope}[cost_center_id], [cost_center_id] )'},
     'description': 'Finance: trial balance, journal lines and period close status on the gold tables (Direct Lake), '
                    'with roles from the core access model and rows by company (FAB-004).'},
    {'name': 'PSA', 'gold': 'gold/psa', 'spec': 'model/psa', 'out': 'out/psa', 'roles': 'psa',
     'reads': set(), 'key': 'project_id', 'scope': 'psa_sec_scope', 'row_tables': None,
     'shared': {'psa_dim_worker'}, 'needs_schema': 'psa',
     'description': 'Professional services: hours, billable utilisation and cost by project, person and month on the '
                    'gold tables (Direct Lake), with roles from the core access model and rows by project (FAB-005).'},
]


def gold_specs(folder: Path | None = None):
    out = []
    for f in sorted((folder or HERE / 'gold').glob('*.sql')):
        name = f.stem.split('_', 1)[1]
        out.append((name, f.read_text()))
    return out


def read_csv(path: Path):
    with path.open(newline='') as f:
        return list(csv.DictReader(f))


def register():
    return {(r['area'], r['table'], r['column']): r['sensitivity_class']
            for r in read_csv(ROOT / 'security/sensitivity/register.csv')}


def load_run(con, run: Path):
    sys.path.insert(0, str(ROOT))
    from staging.validate import validate   # INT-029: the one contract check, every file's rows and sha256 included
    manifest = validate(run)
    for schema, s in manifest['schemas'].items():
        for t, e in s['tables'].items():
            con.execute(f"create view {schema}_{t} as select * from read_parquet('{(run / e['file']).as_posix()}')")
    return manifest


def tmdl_type(duck_type: str) -> str:
    t = duck_type.upper()
    if t.startswith('DECIMAL'):
        return 'decimal'
    if t in ('VARCHAR', 'UUID'):
        return 'string'
    if t in ('BIGINT', 'INTEGER', 'SMALLINT', 'TINYINT', 'HUGEINT'):
        return 'int64'
    if t in ('DOUBLE', 'FLOAT', 'REAL'):
        return 'double'
    if t == 'BOOLEAN':
        return 'boolean'
    if t == 'DATE' or t.startswith('TIMESTAMP'):
        return 'dateTime'
    raise SystemExit(f'no Power BI type for DuckDB type {duck_type}')


def q(name: str) -> str:
    return name if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) else "'" + name.replace("'", "''") + "'"


def build(run: Path, dest: Path):
    con = duckdb.connect()
    manifest = load_run(con, run)
    reg = register()
    # Gold tables in DuckDB, every model in order: proves the SQL, gives types and row counts.
    names = {}
    for m in MODELS:
        for name, sql in gold_specs(HERE / m['gold']):
            if name in names:
                raise SystemExit(f'fabric/build.py: gold table {name} is in both {names[name]} and {m["gold"]}')
            names[name] = m['gold']
            con.execute(f'create table {name} as {render(sql, "duckdb", manifest["as_of"])}')
    # FAB-012: the month rows and the dated scope are cut from dim_date, so the run date must be inside it
    if not con.execute(f"select count(*) from dim_date where date_key = date '{manifest['as_of']}'").fetchone()[0]:
        raise SystemExit(f'fabric/build.py: as_of {manifest["as_of"]} is outside dim_date; extend fabric/gold/06_dim_date.sql')
    plans = [plan_model(con, m, reg) for m in MODELS]
    workforce = plans[0]
    errors = []
    report = plan_report(json.loads((HERE / 'model/report.json').read_text()), workforce['tables'],
                         workforce['measures'], workforce['roles'], errors)
    if errors:
        raise SystemExit('fabric/build.py:\n  ' + '\n  '.join(errors))

    # 3. Write the items.
    ws = dest / 'workspace'
    if ws.exists():
        shutil.rmtree(ws)
    write_lakehouse(ws)
    write_notebook(ws)
    for p in plans:
        write_model(ws, p)
    write_report(ws, report)
    (ws / 'parameter.yml').write_text(PARAMETER_YML)
    # FAB-008: no OneLake data access role at all. The PUT replaces the whole set, so this also removes the lakehouse's
    # DefaultReader (every ReadAll holder). Admin, Member and Contributor keep access through Write: the deploy service
    # principal and the named admins in fabric/README.md, nobody else.
    (dest / 'out').mkdir(parents=True, exist_ok=True)
    (dest / 'out' / 'onelake_roles.json').write_text(json.dumps({'value': []}, indent=1) + '\n')
    (dest / 'out' / 'report.json').write_text(json.dumps({k: report[k] for k in ('name', 'audience', 'not_for', 'pages')},
                                                         indent=1, sort_keys=True) + '\n')
    for p in plans:
        out = dest / p['model']['out']
        out.mkdir(parents=True, exist_ok=True)
        model = {'run_id': manifest['run_id'], 'as_of': manifest['as_of'],
                 'tables': {t: {'rows': tb['rows'], 'columns': {c['name']: c['class'] for c in tb['columns']}}
                            for t, tb in p['tables'].items()},
                 'roles': p['roles']}
        (out / 'model.json').write_text(json.dumps(model, indent=1, sort_keys=True) + '\n')
        with (out / 'lineage.csv').open('w', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(['gold_table', 'gold_column', 'source', 'sensitivity_class'])
            for t, tb in p['tables'].items():
                for c in tb['columns']:
                    w.writerow([t, c['name'], c['source'], c['class']])
        p['json'] = model
    return workforce['json']


OUT_FILES = ['out/onelake_roles.json', 'out/report.json'] + [f'{m["out"]}/{f}' for m in MODELS
                                                              for f in ('model.json', 'lineage.csv')]


def plan_model(con, m, reg):
    """Check one model's gold columns against its column list and the register, and work out its roles."""
    spec_dir = HERE / m['spec']
    spec = {(r['table'], r['column']): r for r in read_csv(spec_dir / 'columns.csv')}
    rels = read_csv(spec_dir / 'relationships.csv')
    measures = read_csv(spec_dir / 'measures.csv')
    errors = []

    # 1. Columns: every gold column listed, with a class from the register.
    tables = {}
    scopes = m.get('scopes', [m['scope']])
    for name, _ in gold_specs(HERE / m['gold']):
        if name in m.get('helpers', set()):
            continue
        cols = [(r[0], r[1]) for r in con.execute(f'describe {name}').fetchall()]
        rows = con.execute(f'select count(*) from {name}').fetchone()[0]
        tables[name] = {'rows': rows, 'columns': []}
        for col, typ in cols:
            s = spec.get((name, col))
            if s is None:
                errors.append(f'{name}.{col}: add a row to fabric/{m["spec"]}/columns.csv (source, description)')
                continue
            cls = s['class']
            if not cls and s['source'] != 'derived':
                area, tbl, src_col = s['source'].split('.')
                cls = reg.get((area, tbl, src_col))
                if cls is None:
                    errors.append(f'{name}.{col}: source {s["source"]} has no class in security/sensitivity/register.csv')
            if cls not in CLASSES:
                errors.append(f'{name}.{col}: unknown or missing class {cls!r}')
            tables[name]['columns'].append({'name': col, 'type': tmdl_type(typ), 'class': cls, 'source': s['source'],
                                            'hidden': s['hidden'] == 'true', 'description': s['description']})
    for t in scopes:
        if t not in tables:
            errors.append(f'model {m["name"]}: its row scope table {t} is not in fabric/{m["gold"]}')
        elif not {'viewer_email', 'role_code'} <= {c['name'] for c in tables[t]['columns']}:
            errors.append(f'model {m["name"]}: scope table {t} needs viewer_email and role_code')
    for (t, c) in spec:
        if t not in tables or c not in [x['name'] for x in tables[t]['columns']]:
            errors.append(f'{t}.{c}: listed in fabric/{m["spec"]}/columns.csv but not produced by fabric/{m["gold"]}')
    for r in rels:
        for t, c in ((r['from_table'], r['from_column']), (r['to_table'], r['to_column'])):
            if (t, c) not in spec:
                errors.append(f'relationship column {t}.{c} does not exist')
    # Power BI refuses a measure whose name matches any column or other measure in the model, ignoring case.
    taken = {}
    for t, tb in tables.items():
        for c in tb['columns']:
            taken.setdefault(c['name'].lower(), f'column {t}.{c["name"]}')
    for ms in measures:
        clash = taken.get(ms['name'].lower())
        if clash:
            errors.append(f'measure {ms["table"]}[{ms["name"]}] clashes with {clash}: Power BI names ignore case, rename it')
        taken[ms['name'].lower()] = f'measure {ms["table"]}[{ms["name"]}]'
    if errors:
        raise SystemExit('fabric/build.py:\n  ' + '\n  '.join(errors))

    # 2. Roles from the core access model in the run: one Power BI role per core role the model admits.
    # An aggregate grant (SEC-050) gives totals through rpt_aggregate, never rows or columns, so it hides like no grant.
    grants = con.execute("select role_code, class from core_role_class_grant where access <> 'aggregate'").fetchall()
    roles_def = con.execute('select code, implicit_scope, description, area from core_role_definition order by code').fetchall()
    if m['roles'] != 'all':
        roles_def = [r for r in roles_def if r[3] == m['roles']]
        if not roles_def:
            raise SystemExit(f'fabric/build.py: model {m["name"]} has no {m["roles"]} role in the run: a model without '
                             'roles shows every row to anyone with Read, so refusing to build it')
    visible = {code: {'public'} | m['reads'] for code, _, _, _ in roles_def}
    for role, cls in grants:
        if role in visible:
            visible[role].add(cls)
    chain_tables = {r['from_table'] for r in rels} & {r['to_table'] for r in rels}
    scope, key = m['scope'], m['key']
    row_tables = m['row_tables'] or [t for t, tb in tables.items()
                                     if t not in scopes and key in [c['name'] for c in tb['columns']]]
    for t in m.get('filters', {}):
        if t != '*' and t not in row_tables:
            errors.append(f'model {m["name"]}: filters names {t}, which is not one of its filtered tables')
    if m['row_tables'] is None:
        for t in tables:
            if t not in scopes and t not in row_tables and t not in m.get('shared', set()):
                errors.append(f'model {m["name"]}: {t} has no {key} to filter rows by; add it, or name it as shared')
    if m.get('filters') and '*' not in m['filters']:
        for t in row_tables:
            if t not in m['filters']:
                errors.append(f'model {m["name"]}: {t} has a {key} but no row filter in MODELS; name one (deny by default)')
    if errors:
        raise SystemExit('fabric/build.py:\n  ' + '\n  '.join(errors))
    roles = []
    for code, implicit, desc, _ in roles_def:
        hidden_cols, hidden_tables = {}, []
        for t, tb in tables.items():
            if t in scopes:
                continue
            # Every column follows the role's class grants, keys included (FAB-010 found key columns of class
            # employment readable by all_staff: they reveal manager, org, job and location placement). A relationship
            # still works on a secured column as long as its table is not secured, so a table every column of which is
            # secured is hidden whole only when it is not in the middle of a relationship chain (Power BI refuses
            # table security that breaks a chain); otherwise each of its columns is hidden instead.
            secured = [c['name'] for c in tb['columns'] if c['class'] not in visible[code]]
            if secured and len(secured) == len(tb['columns']) and t not in chain_tables:
                hidden_tables.append(t)
            elif secured:
                hidden_cols[t] = secured
        # A relationship carries filters through a secured column, so a secured key still links its rows to the
        # table at the other end (a visual of worker name next to org name shows each person's org). Where either
        # end of a relationship is secured and both tables are visible, the far table is hidden whole; it must be a
        # leaf, never a filtered row table or a chain table, else the build refuses.
        changed = True
        while changed:
            changed = False
            for r in rels:
                ft, tt = r['from_table'], r['to_table']
                if ft in hidden_tables or tt in hidden_tables:
                    continue
                if (r['from_column'] not in hidden_cols.get(ft, []) and r['to_column'] not in hidden_cols.get(tt, [])):
                    continue
                pick = next((t for t in (tt, ft) if t not in chain_tables and t not in row_tables and t not in scopes), None)
                if pick is None:
                    changed = False      # report once and stop: another pass would add the same error again
                    errors.append(f'model {m["name"]}: role {code} cannot read the key of {ft}->{tt}, and neither '
                                  'table can be hidden whole (both are filtered or in a chain)')
                    break
                hidden_tables.append(pick)
                hidden_cols.pop(pick, None)
                changed = True
        if m['roles'] == 'all' and (implicit == 'all' or all(t in hidden_tables for t in row_tables)):
            row_filter = None
        else:
            row_filter = (f'[{key}] IN CALCULATETABLE ( VALUES ( {scope}[{key}] ), '
                          f'{scope}[viewer_email] = LOWER ( USERPRINCIPALNAME () ), {scope}[role_code] = "{code}" )')
        n_viewers = con.execute(f'select count(distinct viewer_email) from {scope} where role_code = ?', [code]).fetchone()[0]
        role = {'code': code, 'description': desc, 'classes': sorted(visible[code]), 'row_filter': row_filter,
                'hidden_tables': hidden_tables, 'hidden_columns': hidden_cols,
                'viewers_in_run': None if m['roles'] == 'all' and implicit == 'all' else n_viewers}
        if row_filter:
            role['row_tables'] = [t for t in row_tables if t not in hidden_tables]
            who = {'who' if t == scope else f'who_{t}':
                   f'{t}[viewer_email] = LOWER ( USERPRINCIPALNAME () ), {t}[role_code] = "{code}"' for t in scopes}
            fl = m.get('filters', {})
            role['table_filters'] = {t: fl.get(t, fl.get('*')).format(scope=scope, **who)
                                     for t in role['row_tables'] if fl}
        roles.append(role)
    if errors:
        raise SystemExit('fabric/build.py:\n  ' + '\n  '.join(errors))
    return {'model': m, 'tables': tables, 'rels': rels, 'measures': measures, 'roles': roles,
            'row_tables': row_tables, 'scopes': scopes}


def platform(item_type: str, name: str, description: str) -> str:
    return json.dumps({'$schema': PLATFORM_SCHEMA,
                       'metadata': {'type': item_type, 'displayName': name, 'description': description},
                       'config': {'version': '2.0', 'logicalId': tag('item', item_type, name)}}, indent=2) + '\n'


def write_lakehouse(ws: Path):
    d = ws / f'{LAKEHOUSE}.Lakehouse'
    d.mkdir(parents=True)
    (d / '.platform').write_text(platform('Lakehouse', LAKEHOUSE, 'Workday data map: bronze files, silver staging tables, gold star schema.'))
    (d / 'lakehouse.metadata.json').write_text('{}\n')


NOTEBOOK_HEAD = '''# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {
# META     "lakehouse": {
# META       "default_lakehouse": "%(lh)s",
# META       "default_lakehouse_name": "%(name)s",
# META       "default_lakehouse_workspace_id": "%(ws)s"
# META     }
# META   }
# META }
'''
CELL_META = '''
# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
'''

NOTEBOOK_PARAMS = '''# Parameters: the deploy passes run_id (the staging folder under Files/staging/).
run_id = "demo-seed"
'''

NOTEBOOK_BODY = '''# Generated by fabric/build.py (FAB-001). Do not edit in Fabric: change fabric/gold/*.sql or fabric/build.py.
# Silver: every table in the staging run's manifest becomes a Delta table <schema>_<table>, after checking each file's
# sha256 against the manifest. Gold: the star schema from fabric/gold, rebuilt in order. Then one audit row.
import datetime, hashlib, json

base = f"/lakehouse/default/Files/staging/{run_id}"
with open(f"{base}/manifest.json") as f:
    manifest = json.load(f)

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

loaded = {}
for schema, s in manifest["schemas"].items():
    for table, e in s["tables"].items():
        got = sha256(f"{base}/{e['file']}")
        if got != e["sha256"]:
            raise ValueError(f"{e['file']}: sha256 {got} does not match the manifest")
        df = spark.read.parquet(f"Files/staging/{run_id}/{e['file']}")
        if df.count() != e["rows"]:
            raise ValueError(f"{e['file']}: row count does not match the manifest")
        df.write.mode("overwrite").option("overwriteSchema", "true").format("delta").saveAsTable(f"{schema}_{table}")
        loaded[f"{schema}_{table}"] = e["rows"]

import re
if not re.fullmatch(r"\\d{4}-\\d{2}-\\d{2}", manifest["as_of"]):
    raise ValueError(f"manifest as_of {manifest['as_of']!r} is not a date")
GOLD = %(gold)s
gold_rows = {}
for name, sql, needs in GOLD:
    if needs and needs not in manifest["schemas"]:
        # never leave an earlier run's tables (and its row scope) behind: every model needs its area in the run
        raise ValueError(f"the staging run has no {needs} schema, which the {name} gold table needs")
    df = spark.sql(sql.replace("{{as_of}}", f"date '{manifest['as_of']}'"))
    df.write.mode("overwrite").option("overwriteSchema", "true").format("delta").saveAsTable(name)
    gold_rows[name] = spark.table(name).count()

audit = [(run_id, manifest["as_of"], datetime.datetime.utcnow().isoformat() + "Z", json.dumps(loaded), json.dumps(gold_rows))]
spark.createDataFrame(audit, "run_id string, as_of string, loaded_at string, silver_rows string, gold_rows string") \\
    .write.mode("append").format("delta").saveAsTable("etl_load_run")
print(json.dumps({"run_id": run_id, "silver_tables": len(loaded), "gold_rows": gold_rows}))
'''


def write_notebook(ws: Path):
    d = ws / f'{NOTEBOOK}.Notebook'
    d.mkdir(parents=True)
    (d / '.platform').write_text(platform('Notebook', NOTEBOOK, 'Load a staging run into silver Delta tables and rebuild the gold star schema.'))
    gold = '[\n' + ''.join(f'    ({name!r}, {render(sql, "spark")!r}, {m.get("needs_schema")!r}),\n'
                           for m in MODELS for name, sql in gold_specs(HERE / m['gold'])) + ']'
    text = (NOTEBOOK_HEAD % {'lh': LH_PLACEHOLDER, 'name': LAKEHOUSE, 'ws': WS_PLACEHOLDER}
            + '\n# PARAMETERS CELL ********************\n\n' + NOTEBOOK_PARAMS + CELL_META
            + '\n# CELL ********************\n\n' + NOTEBOOK_BODY % {'gold': gold} + CELL_META)
    (d / 'notebook-content.py').write_text(text)


def write_model(ws: Path, plan):
    m, tables, rels, measures, roles = plan['model'], plan['tables'], plan['rels'], plan['measures'], plan['roles']
    scopes = plan['scopes']
    d = ws / f'{m["name"]}.SemanticModel'
    (d / 'definition/tables').mkdir(parents=True)
    (d / 'definition/roles').mkdir(parents=True)
    (d / '.platform').write_text(platform('SemanticModel', m['name'], m['description']))
    (d / 'definition.pbism').write_text(json.dumps({'version': '4.0', 'settings': {}}, indent=2) + '\n')
    (d / 'definition/database.tmdl').write_text('database\n\tcompatibilityLevel: 1604\n')
    model = ['model Model', '\tculture: en-GB', '\tdefaultPowerBIDataSourceVersion: powerBI_V3',
             '\tsourceQueryCulture: en-GB', '\tdataAccessOptions', '\t\tlegacyRedirects', '\t\treturnErrorValuesAsNull', '']
    model += [f'ref table {t}' for t in tables] + [''] + [f'ref role {r["code"]}' for r in roles] + ['']
    (d / 'definition/model.tmdl').write_text('\n'.join(model))
    (d / 'definition/expressions.tmdl').write_text(
        f"expression '{EXPRESSION}' =\n\t\tlet\n"
        f'\t\t    Source = AzureStorage.DataLake("https://onelake.dfs.fabric.microsoft.com/{WS_PLACEHOLDER}/{LH_PLACEHOLDER}", '
        '[HierarchicalNavigation=true])\n\t\tin\n\t\t    Source\n'
        f'\tlineageTag: {tag("expression", EXPRESSION)}\n')
    by_table = {}
    for m in measures:
        by_table.setdefault(m['table'], []).append(m)
    for t, tb in tables.items():
        lines = [f'/// {t} (gold). {tb["rows"]} rows in the run this was built from.', f'table {t}',
                 f'\tlineageTag: {tag("table", t)}']
        if t in scopes:
            lines.append('\tisHidden')
        lines.append('')
        for m in by_table.get(t, []):
            lines += [f'\tmeasure {q(m["name"])} = {m["expression"]}', f'\t\tformatString: {m["format"]}',
                      f'\t\tlineageTag: {tag("measure", t, m["name"])}', '']
        for c in tb['columns']:
            lines.append(f'\t/// {c["description"]} Class: {c["class"]}. Source: {c["source"]}.')
            lines += [f'\tcolumn {q(c["name"])}', f'\t\tdataType: {c["type"]}']
            if c['hidden']:
                lines.append('\t\tisHidden')
            if c['type'] == 'dateTime':
                lines.append('\t\tformatString: yyyy-mm-dd')
            lines += [f'\t\tlineageTag: {tag("column", t, c["name"])}', '\t\tsummarizeBy: none',
                      f'\t\tsourceColumn: {c["name"]}', '',
                      f'\t\tannotation SensitivityClass = {c["class"]}', '']
        lines += [f'\tpartition {t} = entity', '\t\tmode: directLake', '\t\tsource',
                  f'\t\t\tentityName: {t}', f"\t\t\texpressionSource: '{EXPRESSION}'", '']
        (d / f'definition/tables/{t}.tmdl').write_text('\n'.join(lines))
    rl = []
    for r in rels:
        rl += [f'relationship {tag("rel", r["from_table"], r["from_column"], r["to_table"], r["to_column"])}']
        if r['state'] == 'inactive':
            rl.append('\tisActive: false')
        rl += [f'\tfromColumn: {r["from_table"]}.{r["from_column"]}', f'\ttoColumn: {r["to_table"]}.{r["to_column"]}', '']
    (d / 'definition/relationships.tmdl').write_text('\n'.join(rl))
    for r in roles:
        lines = [f'/// {r["description"]}. Classes it can see: {", ".join(r["classes"])}. Generated from the core access model.',
                 f'role {r["code"]}', '\tmodelPermission: read', '']
        perms = {}
        if r['row_filter']:
            for t in r.get('row_tables', plan['row_tables']):
                if t not in r['hidden_tables']:
                    perms[t] = {'filter': r.get('table_filters', {}).get(t, r['row_filter'])}
        # the viewer's own scope rows for this role only: rows of their other roles would show whom else they reach
        for scope in scopes:
            perms[scope] = {'filter': f'[viewer_email] = LOWER ( USERPRINCIPALNAME () ) && [role_code] = "{r["code"]}"'}
        for t in r['hidden_tables']:
            perms.setdefault(t, {})['table_none'] = True
        for t, cols in r['hidden_columns'].items():
            perms.setdefault(t, {})['cols'] = cols
        for t in sorted(perms):
            p = perms[t]
            lines.append(f'\ttablePermission {t}' + (f' = {p["filter"]}' if p.get('filter') else ''))
            if p.get('table_none'):
                lines.append('\t\tmetadataPermission: none')
            for c in p.get('cols', []):
                lines.append(f'\t\tcolumnPermission {c} = none')
            lines.append('')
        lines += [f'\tannotation ClassesVisible = {",".join(r["classes"])}', '']
        (d / f'definition/roles/{r["code"]}.tmdl').write_text('\n'.join(lines))


# ---------- the Workforce report (FAB-003) ----------
REPORT_SCHEMA = 'https://developer.microsoft.com/json-schemas/fabric/item/report'
VISUAL_ROLES = {'card': {'Values'}, 'lineChart': {'Category', 'Y'}, 'clusteredBarChart': {'Category', 'Y'},
                'clusteredColumnChart': {'Category', 'Y'}}
VALUE_ROLES = {'Values', 'Y'}   # these take measures only: a bare column would need an aggregation the spec does not say
FIELD = re.compile(r'^([a-z_]+)\[([^\]]+)\]$')
# DAX references: 'table'[name] or table[name], a bare [name], and a bare table name (COUNTROWS ( t ))
DAX_QUALIFIED = re.compile(r"(?:'([^']+)'|\b([A-Za-z_][A-Za-z0-9_]*))\s*\[([^\]]+)\]")
DAX_BARE = re.compile(r"(?<![A-Za-z0-9_'\]])\[([^\]]+)\]")
DAX_WORD = re.compile(r"'([^']+)'|\b([A-Za-z_][A-Za-z0-9_]*)\b")


def measure_reads(key, meas, cols, tables, errors, seen=()):
    """(tables, (table, column) pairs) a measure needs, following measures it calls. Power BI secures a measure
    whose home table, or any table or column it reads, the role cannot see, so all of them count. A reference this
    cannot resolve is an error, never skipped: the audience must not be wider than the truth."""
    if key in seen:
        errors.append(f'measure {key[0]}[{key[1]}] calls itself')
        return set(), set()
    expr = re.sub(r'"[^"]*"', '""', meas[key]['expression'])   # string literals are not references
    used_tables, used_cols = {key[0]}, set()
    for q, t, name in DAX_QUALIFIED.findall(expr):
        t = q or t
        if (t, name) in cols:
            used_tables.add(t); used_cols.add((t, name))
        elif (t, name) in meas:
            ts, cs = measure_reads((t, name), meas, cols, tables, errors, seen + (key,))
            used_tables |= ts; used_cols |= cs
        else:
            errors.append(f'measure {key[0]}[{key[1]}] reads {t}[{name}], which is not in the model')
    for name in DAX_BARE.findall(re.sub(DAX_QUALIFIED, '', expr)):
        hits = [m for m in meas if m[1] == name]
        if (key[0], name) in cols:
            used_cols.add((key[0], name))
        elif len(hits) == 1:
            ts, cs = measure_reads(hits[0], meas, cols, tables, errors, seen + (key,))
            used_tables |= ts; used_cols |= cs
        else:
            errors.append(f'measure {key[0]}[{key[1]}] reads [{name}]: qualify it as table[{name}]')
    for q, w in DAX_WORD.findall(re.sub(DAX_QUALIFIED, '', expr)):
        if (q or w) in tables:
            used_tables.add(q or w)
    return used_tables, used_cols


def plan_report(spec, tables, measures, roles, errors):
    """Check every field the report uses against the model and work out which roles can use it.

    A role can use the report when it sees every column a visual shows and every column the visual's measures read.
    Power BI hides a measure that reads a column the role cannot see, and a visual built on one shows an error, so a
    role that cannot see a field is not in the audience: the deploy shares the report with the audience only (FAB-007),
    and out/report.json lists what each other role is missing."""
    cols = {(t, c['name']): c for t, tb in tables.items() for c in tb['columns']}
    meas = {(m['table'], m['name']): m for m in measures}
    reads = {}   # field -> (tables, (table, column) pairs) it shows or its measure reads
    pages, page_ids = [], set()
    for pg in spec['pages']:
        if not re.fullmatch(r'[a-z_]{1,50}', pg['id']) or pg['id'] in page_ids:
            errors.append(f'report page id {pg["id"]!r} must be unique, lower case and at most 50 characters')
        page_ids.add(pg['id'])
        vis_ids, fields = set(), []
        for v in pg['visuals']:
            if not re.fullmatch(r'[a-z_]{1,50}', v['id']) or v['id'] in vis_ids:
                errors.append(f'report visual id {v["id"]!r} on {pg["id"]} must be unique, lower case and at most 50 characters')
            vis_ids.add(v['id'])
            allowed = VISUAL_ROLES.get(v['type'])
            if allowed is None or set(v['roles']) != allowed or not all(v['roles'].values()):
                errors.append(f'report visual {pg["id"]}/{v["id"]}: {v["type"]} takes {sorted(allowed or [])}, each filled')
            x, y, w, h = v['pos']
            if x < 0 or y < 0 or x + w > 1280 or y + h > 720:
                errors.append(f'report visual {pg["id"]}/{v["id"]} does not fit the 1280 x 720 page')
            for role, fs in v['roles'].items():
                for f in fs:
                    m = FIELD.match(f)
                    if not m:
                        errors.append(f'report field {f!r} must be table[column] or table[Measure]')
                        continue
                    key = (m.group(1), m.group(2))
                    if key in meas:
                        reads[f] = measure_reads(key, meas, cols, tables, errors)
                    elif key in cols:
                        if cols[key]['hidden']:
                            errors.append(f'report field {f} is hidden from report authors in fabric/model/columns.csv')
                        if role in VALUE_ROLES:
                            errors.append(f'report field {f} is a column in {role}: use a measure')
                        reads[f] = ({key[0]}, {key})
                    else:
                        errors.append(f'report field {f} is neither a column nor a measure of the Workforce model')
                        continue
                    fields.append(f)
        pages.append({'id': pg['id'], 'title': pg['title'], 'visuals': len(pg['visuals']), 'fields': sorted(set(fields))})
    audience, not_for = [], {}
    for r in roles:
        missing = sorted({f for f, (ts, cs) in reads.items()
                          if set(ts) & set(r['hidden_tables'])
                          or any(t in r['hidden_tables'] or c in r['hidden_columns'].get(t, []) for t, c in cs)})
        if missing:
            not_for[r['code']] = missing
        else:
            audience.append(r['code'])
    return {'name': spec['name'], 'description': spec['description'], 'spec': spec, 'audience': audience,
            'not_for': not_for, 'pages': pages, 'measures': {f'{t}[{n}]' for t, n in meas}}


def field_json(f, measures):
    t, name = FIELD.match(f).groups()
    kind = 'Measure' if f in measures else 'Column'
    return {'field': {kind: {'Expression': {'SourceRef': {'Entity': t}}, 'Property': name}},
            'queryRef': f'{t}.{name}', 'nativeQueryRef': name}


def query(v, measures):
    """The visual's fields; a time axis is sorted by date, oldest first, never by the measure."""
    q = {'queryState': {role: {'projections': [field_json(f, measures) for f in fs]} for role, fs in v['roles'].items()}}
    cat = v['roles'].get('Category', [])
    if cat and cat[0].startswith('dim_date['):
        q['sortDefinition'] = {'sort': [{'field': field_json(cat[0], measures)['field'], 'direction': 'Ascending'}],
                               'isDefaultSort': True}
    return q


def literal(text):
    return {'expr': {'Literal': {'Value': "'" + text.replace("'", "''") + "'"}}}


def write_report(ws: Path, report):
    """The report as a Power BI project report (PBIR): one folder per page and per visual, each a small JSON file."""
    d = ws / f'{REPORT}.Report'
    (d / 'definition/pages').mkdir(parents=True)
    dump = lambda p, obj: p.write_text(json.dumps(obj, indent=2) + '\n')
    (d / '.platform').write_text(platform('Report', REPORT, report['description']))
    dump(d / 'definition.pbir', {'$schema': f'{REPORT_SCHEMA}/definitionProperties/2.0.0/schema.json', 'version': '4.0',
                                 'datasetReference': {'byPath': {'path': f'../{MODEL}.SemanticModel'}}})
    dump(d / 'definition/version.json', {'$schema': f'{REPORT_SCHEMA}/definition/versionMetadata/1.0.0/schema.json',
                                         'version': '2.0.0'})
    dump(d / 'definition/report.json', {'$schema': f'{REPORT_SCHEMA}/definition/report/3.0.0/schema.json',
                                        'themeCollection': {}})
    spec = report['spec']
    dump(d / 'definition/pages/pages.json', {'$schema': f'{REPORT_SCHEMA}/definition/pagesMetadata/1.0.0/schema.json',
                                             'pageOrder': [p['id'] for p in spec['pages']],
                                             'activePageName': spec['pages'][0]['id']})
    for pg in spec['pages']:
        pd = d / 'definition/pages' / pg['id']
        (pd / 'visuals').mkdir(parents=True)
        dump(pd / 'page.json', {'$schema': f'{REPORT_SCHEMA}/definition/page/2.0.0/schema.json', 'name': pg['id'],
                                'displayName': pg['title'], 'displayOption': 'FitToPage', 'height': 720, 'width': 1280})
        for z, v in enumerate(pg['visuals']):
            x, y, w, h = v['pos']
            (pd / 'visuals' / v['id']).mkdir()
            dump(pd / 'visuals' / v['id'] / 'visual.json', {
                '$schema': f'{REPORT_SCHEMA}/definition/visualContainer/2.4.0/schema.json', 'name': v['id'],
                'position': {'x': x, 'y': y, 'z': z * 1000, 'width': w, 'height': h, 'tabOrder': z * 1000},
                'visual': {'visualType': v['type'],
                           'query': query(v, report['measures']),
                           'visualContainerObjects': {'title': [{'properties': {'show': {'expr': {'Literal': {'Value': 'true'}}},
                                                                                'text': literal(v['title'])}}]},
                           'drillFilterOtherVisuals': True}})


PARAMETER_YML = f'''# fabric-cicd find/replace (FAB-001). The generated items carry placeholder ids; at deploy fabric-cicd swaps them
# for the target workspace id and the id of the lakehouse it just published. Environment name: demo.
find_replace:
  - find_value: "{WS_PLACEHOLDER}"
    replace_value:
      demo: "$workspace.$id"
  - find_value: "{LH_PLACEHOLDER}"
    replace_value:
      demo: "$items.Lakehouse.{LAKEHOUSE}.$id"
'''


def same_tree(a: Path, b: Path) -> list[str]:
    diffs = []
    cmp = filecmp.dircmp(a, b)
    def walk(c, prefix=''):
        diffs.extend(prefix + x for x in c.left_only + c.right_only + c.diff_files)
        diffs.extend(prefix + x for x in c.funny_files)
        for name, sub in c.subdirs.items():
            walk(sub, prefix + name + '/')
    walk(cmp)
    return diffs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--staging', required=True, type=Path)
    ap.add_argument('--check', action='store_true', help='fail if fabric/workspace or fabric/out are stale')
    args = ap.parse_args(argv)
    if args.check:
        with tempfile.TemporaryDirectory() as tmp:
            build(args.staging, Path(tmp))
            stale = [f'workspace/{x}' for x in same_tree(HERE / 'workspace', Path(tmp) / 'workspace')]
            for f in OUT_FILES:
                if not (HERE / f).exists() or (HERE / f).read_bytes() != (Path(tmp) / f).read_bytes():
                    stale.append(f)
            if stale:
                sys.exit('fabric outputs are stale; run staging/fixture/build.sh then fabric/build.py --staging <run>:\n  '
                         + '\n  '.join(stale))
            print('fabric outputs are up to date')
            return
    model = build(args.staging, HERE)
    print(f"fabric: {len(MODELS)} models; Workforce {len(model['tables'])} gold tables, {len(model['roles'])} roles -> fabric/workspace")


if __name__ == '__main__':
    main()
