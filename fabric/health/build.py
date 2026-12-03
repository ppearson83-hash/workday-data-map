"""Tenant health and usage model for a private Fabric workspace (FAB-006).

    python3 fabric/health/build.py data <health store> --out <private folder> [--activity <store or capture.json>]
    python3 fabric/health/build.py workspace [--check]

`data` reads a private health store (health/README.md: <store>/snapshots/*.json and <store>/findings/<run>/areas.json)
and, when given, the activity ledger (activity/README.md), and writes the model's tables as Parquet with a manifest to
<out>/<load id>/. That folder is tenant data: it is refused inside this repository or any git checkout, and refused
in GitHub Actions unless the store is marked synthetic (a SYNTHETIC file at its top), so the public repo's Actions
never read or upload a tenant's health (SEC-003).

`workspace` writes fabric/health/workspace/ from fabric/health/model.json: the HealthLakehouse lakehouse, the
LoadHealth notebook (loads one <load id> folder from Files/health/ into Delta tables) and the TenantHealth semantic
model (Direct Lake). It holds no data. --check fails if the committed folder differs from a fresh build.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / 'fabric/health'
_spec = importlib.util.spec_from_file_location('fabric_build_for_health', ROOT / 'fabric/build.py')
fb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fb)

SPEC = json.loads((HERE / 'model.json').read_text())
LAKEHOUSE, NOTEBOOK, MODEL = 'HealthLakehouse', 'LoadHealth', 'TenantHealth'
EXPRESSION = f'DirectLake - {LAKEHOUSE}'
WS_PLACEHOLDER = '00000000-0000-0000-0000-00000000f101'
LH_PLACEHOLDER = '00000000-0000-0000-0000-00000000f102'
# TIMESTAMPTZ is written to Parquet as adjusted to UTC, so Spark reads it as TimestampType, not TIMESTAMP_NTZ (which
# Direct Lake and the SQL endpoint do not take)
DUCK = {'string': 'VARCHAR', 'int64': 'BIGINT', 'double': 'DOUBLE', 'date': 'DATE', 'dateTime': 'TIMESTAMPTZ', 'boolean': 'BOOLEAN'}
HEALTH_TABLES = ('dim_area', 'dim_check', 'dim_run', 'fact_area_score', 'fact_check_result')
USAGE_TABLES = ('dim_agent', 'dim_api_client', 'fact_activity_daily')
LOAD_ID = re.compile(r'^[A-Za-z0-9_-]{1,80}$')
AGENT_KINDS = {'delegated', 'agent_process'}


# ---------- guards ----------
def in_git_checkout(path: Path) -> bool:
    """True when the folder is in this repo, or any folder above it (after following links) holds a .git."""
    d = Path(os.path.realpath(path))
    root = Path(os.path.realpath(ROOT))
    if d == root or root in d.parents:
        return True
    for p in [d, *d.parents]:
        if os.path.lexists(p / '.git'):
            return True
    return False


def guard(store: Path, out: Path):
    if in_git_checkout(out):
        raise SystemExit(f'refusing to write tenant health data inside a git checkout ({out}); use the private store')
    if os.environ.get('GITHUB_ACTIONS') and not (store / 'SYNTHETIC').is_file():
        raise SystemExit('refusing to read a tenant health store in GitHub Actions (SEC-003): run this on a private machine')


# ---------- data ----------
def _num(v, kind):
    if v is None or v == '':
        return None
    return int(round(v)) if kind == 'int64' else float(v)


def health_rows(store: Path) -> dict:
    catalogue = json.loads((ROOT / 'backlog/health/checks.json').read_text())
    areas = json.loads((ROOT / 'backlog/health/areas.json').read_text())
    area_of = {c: a['area'] for a in areas['areas'] for c in a['checks']}
    out = {'dim_area': [{'area': a['area'], 'title': a['title']} for a in areas['areas']],
           'dim_check': [{'check_id': c['id'], 'title': c['title'], 'area': area_of.get(c['id']), 'pillar': c['pillar'],
                          'severity': c['severity'], 'why_it_matters': c.get('why_it_matters'),
                          'business_risk': c.get('business_risk'), 'next_step': c.get('next_step')}
                         for c in catalogue['checks']],
           'dim_run': [], 'fact_area_score': [], 'fact_check_result': []}
    snaps = sorted((store / 'snapshots').glob('*.json'))
    if not snaps:
        raise SystemExit(f'{store}/snapshots holds no snapshot: run health/capture.py score or health/extract.py score first')
    for f in snaps:
        doc = json.loads(f.read_text())
        s, sc, sr = doc['snapshot'], doc.get('score') or {}, doc.get('score_runnable') or {}
        run = s['run_id']
        out['dim_run'].append({'run_id': run, 'as_of': s.get('as_of'), 'extracted_at': s.get('extracted_at'),
                               'mode': s.get('mode'), 'tenant_score': _num(sc.get('score'), 'int64'),
                               'tenant_band': sc.get('band'), 'tenant_coverage': _num(sc.get('coverage'), 'double'),
                               'runnable_score': _num(sr.get('score'), 'int64'), 'runnable_band': sr.get('band')})
        for cid, r in sorted(s['results'].items()):
            out['fact_check_result'].append({'run_id': run, 'check_id': cid, 'status': r.get('status'),
                                             'metric': _num(r.get('metric'), 'double'),
                                             'population': _num(r.get('population'), 'int64'),
                                             'failing': _num(r.get('failing'), 'int64'),
                                             'reason': r.get('detail') if r.get('status') not in ('green', 'amber', 'red') else None})
        fa = store / 'findings' / run / 'areas.json'
        if not fa.is_file():
            raise SystemExit(f'{fa} is missing: run python3 health/areas.py run {store}')
        for a in json.loads(fa.read_text())['summary']:
            out['fact_area_score'].append({'run_id': run, 'area': a['area'], 'score': _num(a.get('score'), 'int64'),
                                           'band': a.get('band'), 'coverage': _num(a.get('coverage'), 'double'),
                                           'red': a.get('red'), 'amber': a.get('amber'),
                                           'not_tested': a.get('not_tested'), 'new_red': a.get('new_red')})
    order = sorted(out['dim_run'], key=lambda r: (r['as_of'] or '', r['extracted_at'] or '', r['run_id']))
    for i, r in enumerate(order, 1):
        r['run_order'] = i
    return out


def utc_day(at: str) -> str:
    """The UTC date of an ISO time; a time with no offset is taken as UTC."""
    t = dt.datetime.fromisoformat(at.replace('Z', '+00:00'))
    if t.tzinfo is None:
        return t.date().isoformat()
    return t.astimezone(dt.timezone.utc).date().isoformat()


def activity_rows(source: Path) -> dict:
    sys.path.insert(0, str(ROOT))
    from activity.build import model
    if source.is_dir():
        from activity.ledger import capture_from_store
        cap = capture_from_store(source)
    else:
        cap = json.loads(source.read_text())
    if os.environ.get('GITHUB_ACTIONS') and not cap.get('synthetic'):
        raise SystemExit('refusing to read a tenant activity ledger in GitHub Actions (SEC-003): run this on a private machine')
    m = model(cap)
    agents = [{'agent': a['agent'], 'built_by': a.get('built_by'), 'status': a.get('status'), 'skills': a.get('skills'),
               'skills_enabled': len(a.get('skills_enabled') or []), 'skills_disabled': len(a.get('skills_disabled') or []),
               'registered_on': a.get('registered_on')} for a in m['agents']]
    clients = [{'api_client': c['api_client'], 'delivered': bool(c.get('delivered')), 'accounts': len(c.get('accounts') or []),
                'tokens': c.get('tokens'), 'non_expiring': c.get('non_expiring'), 'first_grant': c.get('first_grant'),
                'last_grant': c.get('last_grant')} for c in m['clients']]
    events, who = defaultdict(int), defaultdict(set)
    for account, tl in m['timelines'].items():
        for e in tl:
            if not e.get('at'):
                continue
            key = (utc_day(e['at']), e['kind'], e['source'], 'agent' if e['kind'] in AGENT_KINDS else 'person')
            events[key] += 1
            who[key].add(account)
    daily = [{'day': k[0], 'kind': k[1], 'source': k[2], 'channel': k[3], 'events': n, 'accounts': len(who[k])}
             for k, n in sorted(events.items())]
    return {'dim_agent': agents, 'dim_api_client': clients, 'fact_activity_daily': daily}


def check_rows(tables: dict):
    """Every table and column the spec names, and no other, before anything is written."""
    errors = []
    for t in tables:
        if t not in SPEC['tables']:
            continue
        spec = SPEC['tables'][t]
        names = [c[0] for c in spec['columns']]
        for i, r in enumerate(tables.get(t, [])):
            if set(r) != set(names):
                errors.append(f'{t} row {i}: columns {sorted(set(r) ^ set(names))} do not match fabric/health/model.json')
                break
    extra = set(tables) - set(SPEC['tables'])
    if extra:
        errors.append(f'tables not in fabric/health/model.json: {sorted(extra)}')
    if errors:
        raise SystemExit('\n'.join(errors))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def write_data(tables: dict, dest: Path, load_id: str) -> dict:
    import duckdb
    if not LOAD_ID.match(load_id):
        raise SystemExit(f'load id {load_id!r} must be letters, digits, - and _ only')
    check_rows(tables)
    d = dest / load_id
    if d.exists():
        raise SystemExit(f'{d} exists: pick another --load-id rather than overwrite a load')
    d.mkdir(parents=True)
    con = duckdb.connect()
    manifest = {'load_id': load_id, 'built_at': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                'tables': {}}
    for t in [t for t in SPEC['tables'] if t in tables]:   # a load without --activity leaves the usage tables as they are
        cols = SPEC['tables'][t]['columns']
        con.execute(f'create table {t} (' + ', '.join(f'"{c}" {DUCK[k]}' for c, k, _ in cols) + ')')
        rows = tables.get(t, [])
        if rows:
            con.executemany(f'insert into {t} values (' + ', '.join('?' * len(cols)) + ')',
                            [[r[c] for c, _, _ in cols] for r in rows])
        f = d / f'{t}.parquet'
        con.execute(f"copy {t} to '{f}' (format parquet)")
        manifest['tables'][t] = {'file': f.name, 'rows': len(rows), 'sha256': sha256(f)}
    (d / 'manifest.json').write_text(json.dumps(manifest, indent=1, sort_keys=True) + '\n')
    return manifest


# ---------- workspace (schema only) ----------
TMDL_TYPE = {'string': 'string', 'int64': 'int64', 'double': 'double', 'date': 'dateTime', 'dateTime': 'dateTime', 'boolean': 'boolean'}


def measure_refs_ok(errors):
    cols = {(t, c[0]) for t, s in SPEC['tables'].items() for c in s['columns']}
    names = {m[1] for m in SPEC['measures']}
    for t, name, _, expr in SPEC['measures']:
        if t not in SPEC['tables']:
            errors.append(f'measure {name}: table {t} is not in the model')
        for tb, col in re.findall(r'\b([a-z_]+)\[([^\]]+)\]', expr):
            if (tb, col) not in cols:
                errors.append(f'measure {name}: {tb}[{col}] is not a column of the model')
        for ref in re.findall(r'(?<![A-Za-z_\]])\[([^\]]+)\]', expr):
            if ref not in names:
                errors.append(f'measure {name}: [{ref}] is not a measure of the model')
    for ft, fc, tt, tc in SPEC['relationships']:
        for t, c in ((ft, fc), (tt, tc)):
            if (t, c) not in cols:
                errors.append(f'relationship {ft}.{fc} -> {tt}.{tc}: {t}.{c} is not in the model')


def write_workspace(ws: Path):
    errors = []
    if set(HEALTH_TABLES) | set(USAGE_TABLES) != set(SPEC['tables']):
        errors.append('every table in fabric/health/model.json must be in HEALTH_TABLES or USAGE_TABLES')
    measure_refs_ok(errors)
    if errors:
        raise SystemExit('\n'.join(errors))
    ws.mkdir(parents=True)
    lh = ws / f'{LAKEHOUSE}.Lakehouse'
    lh.mkdir()
    (lh / '.platform').write_text(fb.platform('Lakehouse', LAKEHOUSE, 'Private tenant health and usage tables (FAB-006).'))
    (lh / 'lakehouse.metadata.json').write_text('{}\n')

    nb = ws / f'{NOTEBOOK}.Notebook'
    nb.mkdir()
    (nb / '.platform').write_text(fb.platform('Notebook', NOTEBOOK, 'Load one health load folder into Delta tables.'))
    (nb / 'notebook-content.py').write_text(
        fb.NOTEBOOK_HEAD % {'lh': LH_PLACEHOLDER, 'name': LAKEHOUSE, 'ws': WS_PLACEHOLDER}
        + '\n# PARAMETERS CELL ********************\n\n' + NOTEBOOK_PARAMS + fb.CELL_META
        + '\n# CELL ********************\n\n' + NOTEBOOK_BODY % {'health': json.dumps(list(HEALTH_TABLES)), 'usage': json.dumps(list(USAGE_TABLES))} + fb.CELL_META)

    d = ws / f'{MODEL}.SemanticModel'
    (d / 'definition/tables').mkdir(parents=True)
    (d / '.platform').write_text(fb.platform('SemanticModel', MODEL, 'Tenant health score by area and Workday usage (FAB-006). Private workspace only.'))
    (d / 'definition.pbism').write_text(json.dumps({'version': '4.0', 'settings': {}}, indent=2) + '\n')
    (d / 'definition/database.tmdl').write_text('database\n\tcompatibilityLevel: 1604\n')
    model = ['model Model', '\tculture: en-GB', '\tdefaultPowerBIDataSourceVersion: powerBI_V3',
             '\tsourceQueryCulture: en-GB', '\tdataAccessOptions', '\t\tlegacyRedirects', '\t\treturnErrorValuesAsNull', '']
    model += [f'ref table {t}' for t in SPEC['tables']] + ['']
    (d / 'definition/model.tmdl').write_text('\n'.join(model))
    (d / 'definition/expressions.tmdl').write_text(
        f"expression '{EXPRESSION}' =\n\t\tlet\n"
        f'\t\t    Source = AzureStorage.DataLake("https://onelake.dfs.fabric.microsoft.com/{WS_PLACEHOLDER}/{LH_PLACEHOLDER}", '
        '[HierarchicalNavigation=true])\n\t\tin\n\t\t    Source\n'
        f'\tlineageTag: {fb.tag("health", "expression", EXPRESSION)}\n')
    by_table = defaultdict(list)
    for t, name, fmt, expr in SPEC['measures']:
        by_table[t].append((name, fmt, expr))
    keys = {(ft, fc) for ft, fc, _, _ in SPEC['relationships']}
    for t, spec in SPEC['tables'].items():
        lines = [f'/// {spec["description"]}', f'table {t}', f'\tlineageTag: {fb.tag("health", "table", t)}', '']
        for name, fmt, expr in by_table[t]:
            lines += [f'\tmeasure {fb.q(name)} = {expr}', f'\t\tformatString: {fmt}',
                      f'\t\tlineageTag: {fb.tag("health", "measure", t, name)}', '']
        for c, kind, desc in spec['columns']:
            lines += [f'\t/// {desc}', f'\tcolumn {fb.q(c)}', f'\t\tdataType: {TMDL_TYPE[kind]}']
            if (t, c) in keys:
                lines.append('\t\tisHidden')
            if kind in ('date', 'dateTime'):
                lines.append('\t\tformatString: yyyy-mm-dd')
            lines += [f'\t\tlineageTag: {fb.tag("health", "column", t, c)}', '\t\tsummarizeBy: none',
                      f'\t\tsourceColumn: {c}', '']
        lines += [f'\tpartition {t} = entity', '\t\tmode: directLake', '\t\tsource',
                  f'\t\t\tentityName: {t}', f"\t\t\texpressionSource: '{EXPRESSION}'", '']
        (d / f'definition/tables/{t}.tmdl').write_text('\n'.join(lines))
    rl = []
    for ft, fc, tt, tc in SPEC['relationships']:
        rl += [f'relationship {fb.tag("health", "rel", ft, fc, tt, tc)}', f'\tfromColumn: {ft}.{fc}', f'\ttoColumn: {tt}.{tc}', '']
    (d / 'definition/relationships.tmdl').write_text('\n'.join(rl))
    (ws / 'parameter.yml').write_text(PARAMETER_YML)


NOTEBOOK_PARAMS = '''# Parameters: the private deploy passes load_id (the folder under Files/health/).
load_id = "synthetic"
'''

NOTEBOOK_BODY = '''# Generated by fabric/health/build.py (FAB-006). Do not edit in Fabric: change fabric/health/model.json or build.py.
# Every table in the load's manifest becomes a Delta table, after checking each file's sha256 and row count.
import datetime, hashlib, json

HEALTH = %(health)s
USAGE = %(usage)s
base = f"/lakehouse/default/Files/health/{load_id}"
with open(f"{base}/manifest.json") as f:
    manifest = json.load(f)
# a load always carries the health tables; the usage tables come all together or not at all (then they are kept)
got = set(manifest["tables"])
if not set(HEALTH) <= got or got - set(HEALTH) not in (set(), set(USAGE)):
    raise ValueError("the load's tables do not match the model")

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

loaded = {}
for table, e in manifest["tables"].items():
    if sha256(f"{base}/{e['file']}") != e["sha256"]:
        raise ValueError(f"{e['file']}: sha256 does not match the manifest")
    df = spark.read.parquet(f"Files/health/{load_id}/{e['file']}")
    if df.count() != e["rows"]:
        raise ValueError(f"{e['file']}: row count does not match the manifest")
    df.write.mode("overwrite").option("overwriteSchema", "true").format("delta").saveAsTable(table)
    loaded[table] = e["rows"]

audit = [(load_id, datetime.datetime.utcnow().isoformat() + "Z", json.dumps(loaded))]
spark.createDataFrame(audit, "load_id string, loaded_at string, rows string") \\
    .write.mode("append").format("delta").saveAsTable("health_load_run")
print(json.dumps({"load_id": load_id, "tables": len(loaded)}))
'''

PARAMETER_YML = f'''# fabric-cicd find/replace (FAB-006). Environment name: private. The private workspace is separate from the demo
# Workforce workspace and is deployed from a private machine only, never from this repository's Actions.
find_replace:
  - find_value: "{WS_PLACEHOLDER}"
    replace_value:
      private: "$workspace.$id"
  - find_value: "{LH_PLACEHOLDER}"
    replace_value:
      private: "$items.Lakehouse.{LAKEHOUSE}.$id"
'''


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('data')
    p.add_argument('store', type=Path)
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--activity', type=Path, help='activity store folder or capture.json')
    p.add_argument('--load-id', help='folder name under --out (default: health-<newest extracted_at>)')
    w = sub.add_parser('workspace')
    w.add_argument('--check', action='store_true')
    args = ap.parse_args(argv)
    if args.cmd == 'workspace':
        if args.check:
            with tempfile.TemporaryDirectory() as tmp:
                write_workspace(Path(tmp) / 'ws')
                stale = fb.same_tree(HERE / 'workspace', Path(tmp) / 'ws') if (HERE / 'workspace').is_dir() else ['workspace']
                if stale:
                    sys.exit('fabric/health/workspace is stale; run python3 fabric/health/build.py workspace:\n  ' + '\n  '.join(stale))
            print('fabric/health/workspace is up to date')
            return
        shutil.rmtree(HERE / 'workspace', ignore_errors=True)
        write_workspace(HERE / 'workspace')
        print(f'fabric/health/workspace: {len(SPEC["tables"])} tables, {len(SPEC["measures"])} measures')
        return
    guard(args.store, args.out)
    tables = health_rows(args.store)
    tables.update(activity_rows(args.activity) if args.activity else {})
    newest = max((r['extracted_at'] or '' for r in tables['dim_run']), default='')
    load_id = args.load_id or 'health-' + re.sub(r'[^0-9A-Za-z]', '', newest)[:15]
    m = write_data(tables, args.out, load_id)
    print(f'{args.out / load_id}: ' + ', '.join(f'{t} {e["rows"]}' for t, e in m['tables'].items()))


if __name__ == '__main__':
    main()
