"""FAB-003: the Workforce report (PBIR) generated from fabric/model/report.json.

Every field resolves to the Workforce model; the report goes only to roles that can see every field it uses; a
manager's numbers cover only their own org tree. The tree check needs STAGING_RUN; the rest are file-only."""
import copy
import importlib.util
import json
import os
import re
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('fabric_build_report', ROOT / 'fabric/build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

RUN = Path(os.environ['STAGING_RUN']) if os.environ.get('STAGING_RUN') else None
needs_run = pytest.mark.skipif(RUN is None, reason='set STAGING_RUN to a staging run folder')
RP = ROOT / 'fabric/workspace/Workforce.Report'
SM = ROOT / 'fabric/workspace/Workforce.SemanticModel/definition'
MODEL = json.loads((ROOT / 'fabric/out/model.json').read_text())
OUT = json.loads((ROOT / 'fabric/out/report.json').read_text())
SPEC = json.loads((ROOT / 'fabric/model/report.json').read_text())
SCHEMA = 'https://developer.microsoft.com/json-schemas/fabric/item/report/'


def visuals():
    for v in sorted(RP.glob('definition/pages/*/visuals/*/visual.json')):
        yield v, json.loads(v.read_text())


def model_fields():
    """{(table, name): 'Column' | 'Measure'} from the generated TMDL."""
    out = {}
    for f in SM.glob('tables/*.tmdl'):
        text = f.read_text()
        for m in re.finditer(r'^\tcolumn (\S+)$', text, re.M):
            out[(f.stem, m.group(1))] = 'Column'
        for m in re.finditer(r"^\tmeasure '?([^'=]+?)'? =", text, re.M):
            out[(f.stem, m.group(1))] = 'Measure'
    return out


def test_the_report_is_bound_to_the_workforce_model_by_path_and_lists_every_page():
    pbir = json.loads((RP / 'definition.pbir').read_text())
    assert pbir['datasetReference'] == {'byPath': {'path': '../Workforce.SemanticModel'}}   # fabric-cicd swaps it at deploy
    meta = json.loads((RP / '.platform').read_text())['metadata']
    assert meta['type'] == 'Report' and meta['displayName'] == 'Workforce'
    pages = json.loads((RP / 'definition/pages/pages.json').read_text())
    assert pages['pageOrder'] == [p['id'] for p in SPEC['pages']]
    assert {p.name for p in (RP / 'definition/pages').iterdir() if p.is_dir()} == set(pages['pageOrder'])
    for f in RP.rglob('*'):
        if f.is_file() and f.suffix in ('.json', '.pbir') and f.name != '.platform':
            assert json.loads(f.read_text())['$schema'].startswith(SCHEMA), f


def test_every_field_in_every_visual_is_in_the_model_with_the_right_kind():
    fields = model_fields()
    n = 0
    for path, v in visuals():
        for role, state in v['visual']['query']['queryState'].items():
            for p in state['projections']:
                kind, body = next(iter(p['field'].items()))
                key = (body['Expression']['SourceRef']['Entity'], body['Property'])
                assert fields.get(key) == kind, (path, key, kind)
                assert p['queryRef'] == f'{key[0]}.{key[1]}'
                n += 1
    assert n == sum(len(fs) for pg in SPEC['pages'] for v in pg['visuals'] for fs in v['roles'].values())


def tables_cols_measures():
    import csv
    tables = {t: {'columns': [{'name': c, 'hidden': c.endswith('_id')} for c in tb['columns']]}
              for t, tb in MODEL['tables'].items()}
    measures = list(csv.DictReader((ROOT / 'fabric/model/measures.csv').open()))
    return tables, measures


def test_no_visual_uses_a_field_its_audience_cannot_see():
    """The report is shared with the audience only; each audience role sees every table and column a visual shows or
    its measure reads (following measures it calls)."""
    roles = {r['code']: r for r in MODEL['roles']}
    tables, measures = tables_cols_measures()
    cols = {(t, c['name']) for t, tb in tables.items() for c in tb['columns']}
    meas = {(m['table'], m['name']): m for m in measures}
    for path, v in visuals():
        for state in v['visual']['query']['queryState'].values():
            for p in state['projections']:
                kind, body = next(iter(p['field'].items()))
                key = (body['Expression']['SourceRef']['Entity'], body['Property'])
                errors = []
                ts, cs = build.measure_reads(key, meas, cols, tables, errors) if kind == 'Measure' else ({key[0]}, {key})
                assert not errors
                for code in OUT['audience']:
                    r = roles[code]
                    assert not set(ts) & set(r['hidden_tables']), (code, path, ts)
                    for rt, rc in cs:
                        assert rc not in r['hidden_columns'].get(rt, []), (code, path, rt, rc)
    # managers and HR use it; the directory role and roles with no worker access never get it
    assert {'manager', 'hr_partner', 'hr_admin'} <= set(OUT['audience'])
    assert {'all_staff', 'billing_admin', 'invoice_approver', 'security_admin'} <= set(OUT['not_for'])
    assert set(OUT['audience']) | set(OUT['not_for']) == set(roles) and not set(OUT['audience']) & set(OUT['not_for'])
    # every audience role is filtered to rows it may see, unless its scope is everyone
    for code in OUT['audience']:
        assert roles[code]['row_filter'] or roles[code]['viewers_in_run'] is None or code == 'hr_admin', code


@pytest.mark.parametrize('expr', [
    "DISTINCTCOUNT ( 'fact_leave_request'[leave_reason] )",            # quoted table name
    "SUMX ( fact_leave_request, [leave_reason] )",                     # bare column of the home table
    "dim_worker_current[Secret] + 0",                                  # a measure that calls a measure
])
def test_the_audience_follows_every_kind_of_dax_reference(expr):
    """A manager may not see leave_reason or date_of_birth, so any measure reading them takes manager out."""
    tables, measures = tables_cols_measures()
    measures = measures + [{'table': 'fact_leave_request', 'name': 'Probe', 'format': '0', 'expression': expr},
                           {'table': 'dim_worker_current', 'name': 'Secret', 'format': '0', 'expression': 'MAX ( dim_worker_current[date_of_birth] )'}]
    spec = {'name': 'x', 'description': 'x', 'pages': [{'id': 'p', 'title': 'p', 'visuals': [
        {'id': 'v', 'type': 'card', 'title': 't', 'pos': [0, 0, 10, 10], 'roles': {'Values': ['fact_leave_request[Probe]']}}]}]}
    errors = []
    out = build.plan_report(spec, tables, measures, MODEL['roles'], errors)
    assert not errors and 'manager' in out['not_for'], (errors, out['audience'])


def test_a_measure_on_a_hidden_table_keeps_that_role_out():
    tables, measures = tables_cols_measures()
    measures = measures + [{'table': 'dim_date', 'name': 'Requests', 'format': '0', 'expression': 'COUNTROWS ( fact_leave_request )'}]
    spec = {'name': 'x', 'description': 'x', 'pages': [{'id': 'p', 'title': 'p', 'visuals': [
        {'id': 'v', 'type': 'card', 'title': 't', 'pos': [0, 0, 10, 10], 'roles': {'Values': ['dim_date[Requests]']}}]}]}
    errors = []
    out = build.plan_report(spec, tables, measures, MODEL['roles'], errors)
    assert not errors and 'all_staff' in out['not_for'] and 'manager' in out['audience']


@pytest.mark.parametrize('change,needle', [
    (lambda s: s['pages'][0]['visuals'][0]['roles'].update(Values=['dim_worker[date_of_birth_typo]']), 'neither a column nor a measure'),
    (lambda s: s['pages'][0]['visuals'][0]['roles'].update(Values=['dim_worker[employment_id]']), 'hidden from report authors'),
    (lambda s: s['pages'][0]['visuals'][0].update(type='pieChart'), 'takes'),
    (lambda s: s['pages'][0]['visuals'][0].update(pos=[1200, 0, 200, 100]), 'does not fit'),
    (lambda s: s['pages'][1].update(id=s['pages'][0]['id']), 'must be unique'),
    (lambda s: s['pages'][0]['visuals'][0]['roles'].update(Values=['Headcount']), 'must be table[column]'),
    (lambda s: s['pages'][0]['visuals'][0]['roles'].update(Values=['dim_org_unit[org_name]']), 'use a measure'),
    (lambda s: s['pages'][0]['visuals'][2]['roles'].pop('Y'), 'each filled'),
])
def test_the_build_refuses_a_bad_report_spec(change, needle):
    bad = copy.deepcopy(SPEC)
    change(bad)
    tables, measures = tables_cols_measures()
    errors = []
    build.plan_report(bad, tables, measures, MODEL['roles'], errors)
    assert any(needle in e for e in errors), errors


@needs_run
def test_a_manager_sees_only_their_own_org_tree():
    """The report's org visuals, worked out under one manager's row filters: every org with a headcount, in any month,
    is in that manager's tree. (The fixture has no leave requests, so leave is covered by the same dated filter only.)"""
    con = duckdb.connect()
    build.load_run(con, RUN)
    for name, sql in build.gold_specs():
        con.execute(f'create table {name} as {build.render(sql, "duckdb", "2026-12-01")}')
    # a manager below the top of the tree, so a leak to a sibling or parent org would show
    viewer, n_orgs = con.execute("""select s.viewer_email, count(distinct w.supervisory_org_id) from sec_scope s
        join dim_worker_current w using (employment_id) where s.role_code = 'manager'
        group by 1 having count(*) < (select count(*) from dim_worker_current) / 2 order by 2 desc, 1 limit 1""").fetchone()
    assert n_orgs >= 2
    roots = [r[0] for r in con.execute("""select r.org_unit_id from core_role_assignment r
        join core_assignment a on a.position_id = r.position_id and a.valid_during_to is null
        join core_employment e on e.id = a.employment_id join core_person p on p.id = e.person_id
        where r.role_code = 'manager' and lower(p.work_email) = ?
          and r.valid_during_from <= date '2026-12-01' and (r.valid_during_to is null or r.valid_during_to > date '2026-12-01')""",
                                       [viewer]).fetchall()]
    tree = {r[0] for r in con.execute(f"""select descendant_id from core_org_closure
        where ancestor_id in ({','.join('?' * len(roots))})""", roots).fetchall()}
    # what the manager role's fact_assignment filter keeps: a manager's grant is on an org, so only the dated pairs
    headcount_orgs = {r[0] for r in con.execute("""select a.supervisory_org_id from fact_assignment a
        where (a.employment_id, a.month_start) in (select employment_id, month_start from sec_scope_month
                                                   where viewer_email = ? and role_code = 'manager')
           or a.employment_id in (select employment_id from sec_scope
                                  where viewer_email = ? and role_code = 'manager' and full_history)""",
                                                [viewer, viewer]).fetchall()}
    assert headcount_orgs and headcount_orgs <= tree
    # Power BI applies exactly this: the manager role filters every table that names a person, and the report adds
    # no filter of its own that could widen or narrow it
    role = (SM / 'roles/manager.tmdl').read_text()
    who = lambda t: f'{t}[viewer_email] = LOWER ( USERPRINCIPALNAME () ), {t}[role_code] = "manager"'
    dated = build.DATED.format(scope='sec_scope', who=who('sec_scope'), who_sec_scope_month=who('sec_scope_month'))
    for t in ('fact_assignment', 'fact_leave_request', 'fact_worker_event'):
        assert f'tablePermission {t} = {dated}\n' in role, t
    for f in RP.rglob('*.json'):
        assert 'filterConfig' not in json.loads(f.read_text()), f
    everyone = {r[0] for r in con.execute('select distinct supervisory_org_id from fact_assignment where supervisory_org_id is not null').fetchall()}
    assert everyone - tree   # the check means something: there are orgs this manager must not see
