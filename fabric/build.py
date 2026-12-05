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
    """Two macros: {{date_add(d, n)}} (the one dialect difference) and {{as_of}}, the run's as_of date. With as_of
    None the {{as_of}} macro stays, and the notebook fills it from the manifest at load time."""
    def date_add(m):
        a, b = [x.strip() for x in m.group(1).rsplit(',', 1)]
        return f'date_add({a}, {b})' if dialect == 'spark' else f'({a} + {b})'
    sql = re.sub(r'\{\{date_add\((.*?)\)\}\}', date_add, sql)
    if as_of is not None:
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', as_of):
            raise SystemExit(f'as_of {as_of!r} is not a date')
        sql = sql.replace('{{as_of}}', f"date '{as_of}'")
    return sql


def gold_specs():
    out = []
    for f in sorted((HERE / 'gold').glob('*.sql')):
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
    spec = {(r['table'], r['column']): r for r in read_csv(HERE / 'model/columns.csv')}
    rels = read_csv(HERE / 'model/relationships.csv')
    measures = read_csv(HERE / 'model/measures.csv')
    errors = []

    # 1. Gold tables in DuckDB: proves the SQL, gives types and row counts.
    tables = {}
    for name, sql in gold_specs():
        con.execute(f'create table {name} as {render(sql, "duckdb", manifest["as_of"])}')
        cols = [(r[0], r[1]) for r in con.execute(f'describe {name}').fetchall()]
        rows = con.execute(f'select count(*) from {name}').fetchone()[0]
        tables[name] = {'rows': rows, 'columns': []}
        for col, typ in cols:
            s = spec.get((name, col))
            if s is None:
                errors.append(f'{name}.{col}: add a row to fabric/model/columns.csv (source, description)')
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
    for (t, c) in spec:
        if t not in tables or c not in [x['name'] for x in tables[t]['columns']]:
            errors.append(f'{t}.{c}: listed in fabric/model/columns.csv but not produced by fabric/gold')
    for r in rels:
        for t, c in ((r['from_table'], r['from_column']), (r['to_table'], r['to_column'])):
            if (t, c) not in spec:
                errors.append(f'relationship column {t}.{c} does not exist')
    # Power BI refuses a measure whose name matches any column or other measure in the model, ignoring case.
    taken = {}
    for t, tb in tables.items():
        for c in tb['columns']:
            taken.setdefault(c['name'].lower(), f'column {t}.{c["name"]}')
    for m in measures:
        clash = taken.get(m['name'].lower())
        if clash:
            errors.append(f'measure {m["table"]}[{m["name"]}] clashes with {clash}: Power BI names ignore case, rename it')
        taken[m['name'].lower()] = f'measure {m["table"]}[{m["name"]}]'
    if errors:
        raise SystemExit('fabric/build.py:\n  ' + '\n  '.join(errors))

    # 2. Roles from the core access model in the run: one Power BI role per core role.
    # An aggregate grant (SEC-050) gives totals through rpt_aggregate, never rows or columns, so it hides like no grant.
    grants = con.execute("select role_code, class from core_role_class_grant where access <> 'aggregate'").fetchall()
    roles_def = con.execute('select code, implicit_scope, description from core_role_definition order by code').fetchall()
    visible = {code: {'public'} for code, _, _ in roles_def}
    for role, cls in grants:
        visible.setdefault(role, {'public'}).add(cls)
    rel_cols = {(r[t + '_table'], r[t + '_column']) for r in rels for t in ('from', 'to')}
    roles = []
    for code, implicit, desc in roles_def:
        hidden_cols, hidden_tables = {}, []
        for t, tb in tables.items():
            if t == 'sec_scope':
                continue
            # Keys stay visible: they are hidden from report authors anyway, carry no personal detail beyond an
            # opaque id, and relationships need them. Everything else follows the role's class grants.
            secured = [c['name'] for c in tb['columns']
                       if c['class'] not in visible[code] and not (c['hidden'] and c['name'].endswith('_id'))]
            if secured and len(secured) == len([c for c in tb['columns'] if not (c['hidden'] and c['name'].endswith('_id'))]):
                hidden_tables.append(t)
            elif secured:
                hidden_cols[t] = secured
        for t, cols in hidden_cols.items():
            for c in cols:
                if (t, c) in rel_cols:
                    errors.append(f'role {code} hides {t}.{c}, which a relationship uses: relate on an _id key instead')
        if implicit == 'all' or 'dim_worker' in hidden_tables:
            row_filter = None
        else:
            row_filter = ('[employment_id] IN CALCULATETABLE ( VALUES ( sec_scope[employment_id] ), '
                          f'sec_scope[viewer_email] = LOWER ( USERPRINCIPALNAME () ), sec_scope[role_code] = "{code}" )')
        n_viewers = con.execute('select count(distinct viewer_email) from sec_scope where role_code = ?', [code]).fetchone()[0]
        roles.append({'code': code, 'description': desc, 'classes': sorted(visible[code]), 'row_filter': row_filter,
                      'hidden_tables': hidden_tables, 'hidden_columns': hidden_cols,
                      'viewers_in_run': None if implicit == 'all' else n_viewers})
    report = plan_report(json.loads((HERE / 'model/report.json').read_text()), tables, measures, roles, errors)
    if errors:
        raise SystemExit('fabric/build.py:\n  ' + '\n  '.join(errors))

    # 3. Write the items.
    ws = dest / 'workspace'
    if ws.exists():
        shutil.rmtree(ws)
    write_lakehouse(ws)
    write_notebook(ws)
    write_model(ws, tables, rels, measures, roles)
    write_report(ws, report)
    (ws / 'parameter.yml').write_text(PARAMETER_YML)
    out = dest / 'out'
    out.mkdir(parents=True, exist_ok=True)
    model = {'run_id': manifest['run_id'], 'as_of': manifest['as_of'],
             'tables': {t: {'rows': tb['rows'], 'columns': {c['name']: c['class'] for c in tb['columns']}}
                        for t, tb in tables.items()},
             'roles': roles}
    (out / 'model.json').write_text(json.dumps(model, indent=1, sort_keys=True) + '\n')
    # FAB-008: no OneLake data access role at all. The PUT replaces the whole set, so this also removes the lakehouse's
    # DefaultReader (every ReadAll holder). Admin, Member and Contributor keep access through Write: the deploy service
    # principal and the named admins in fabric/README.md, nobody else.
    (out / 'onelake_roles.json').write_text(json.dumps({'value': []}, indent=1) + '\n')
    (out / 'report.json').write_text(json.dumps({k: report[k] for k in ('name', 'audience', 'not_for', 'pages')},
                                                indent=1, sort_keys=True) + '\n')
    with (out / 'lineage.csv').open('w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['gold_table', 'gold_column', 'source', 'sensitivity_class'])
        for t, tb in tables.items():
            for c in tb['columns']:
                w.writerow([t, c['name'], c['source'], c['class']])
    return model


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
for name, sql in GOLD:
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
    gold = '[\n' + ''.join(f'    ({name!r}, {render(sql, "spark")!r}),\n' for name, sql in gold_specs()) + ']'
    text = (NOTEBOOK_HEAD % {'lh': LH_PLACEHOLDER, 'name': LAKEHOUSE, 'ws': WS_PLACEHOLDER}
            + '\n# PARAMETERS CELL ********************\n\n' + NOTEBOOK_PARAMS + CELL_META
            + '\n# CELL ********************\n\n' + NOTEBOOK_BODY % {'gold': gold} + CELL_META)
    (d / 'notebook-content.py').write_text(text)


def write_model(ws: Path, tables, rels, measures, roles):
    d = ws / f'{MODEL}.SemanticModel'
    (d / 'definition/tables').mkdir(parents=True)
    (d / 'definition/roles').mkdir(parents=True)
    (d / '.platform').write_text(platform('SemanticModel', MODEL, 'Workforce analytics on the gold tables (Direct Lake), with roles from the core access model.'))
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
        if t == 'sec_scope':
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
        if r['row_filter'] and 'dim_worker' not in r['hidden_tables']:
            perms['dim_worker'] = {'filter': r['row_filter']}
        perms['sec_scope'] = {'filter': '[viewer_email] = LOWER ( USERPRINCIPALNAME () )'}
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
            for f in ('model.json', 'lineage.csv', 'onelake_roles.json', 'report.json'):
                if not (HERE / 'out' / f).exists() or (HERE / 'out' / f).read_bytes() != (Path(tmp) / 'out' / f).read_bytes():
                    stale.append(f'out/{f}')
            if stale:
                sys.exit('fabric outputs are stale; run staging/fixture/build.sh then fabric/build.py --staging <run>:\n  '
                         + '\n  '.join(stale))
            print('fabric outputs are up to date')
            return
    model = build(args.staging, HERE)
    print(f"fabric: {len(model['tables'])} gold tables, {len(model['roles'])} roles -> fabric/workspace")


if __name__ == '__main__':
    main()
