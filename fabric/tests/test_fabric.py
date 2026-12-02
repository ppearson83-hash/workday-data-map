"""FAB-001: the generated Fabric items and the gold layer, checked against the synthetic staging run.

Needs STAGING_RUN (CI builds it with staging/fixture/build.sh); the file-only checks run without it.
"""
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name, path):
    # Unique module names: a bare `import build` would shadow other tests' build modules in the same pytest run.
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build = _load('fabric_build', ROOT / 'fabric/build.py')

RUN = Path(os.environ['STAGING_RUN']) if os.environ.get('STAGING_RUN') else None
needs_run = pytest.mark.skipif(RUN is None, reason='set STAGING_RUN to a staging run folder')
WS = ROOT / 'fabric/workspace'
SM = WS / 'Workforce.SemanticModel/definition'
MODEL = json.loads((ROOT / 'fabric/out/model.json').read_text())


@pytest.fixture(scope='module')
def gold():
    con = duckdb.connect()
    build.load_run(con, RUN)
    for name, sql in build.gold_specs():
        con.execute(f'create table {name} as {build.render(sql, "duckdb", "2026-12-01")}')
    return con


@needs_run
def test_outputs_are_up_to_date():
    build.main(['--staging', str(RUN), '--check'])


@needs_run
def test_every_worker_counted_and_headcount_as_of(gold):
    # One row per employment: the 209 base people plus the HR-023 cases in the core seed (25 people, 27 employments:
    # a rehire and a person with two jobs have two each). See blueprint/core/seed/cases.json.
    assert gold.execute('select count(*) from dim_worker').fetchone()[0] == 236
    # The Headcount measure's logic, as of the run's as_of date. Of the 27 case employments, three have no
    # assignment on that date: the leaver's, the rehire's first one and the pre-hire's. 209 + 24 = 233.
    # The measure counts employments: the person with two concurrent jobs is in it twice, so it is one more than the
    # 232 people cases.json gives for late 2026.
    n = gold.execute("""select count(distinct employment_id) from fact_assignment
        where valid_from <= date '2026-12-01' and (valid_to is null or valid_to > date '2026-12-01')""").fetchone()[0]
    assert n == 233
    people = gold.execute("""select count(distinct w.person_id) from fact_assignment a join dim_worker w using (employment_id)
        where a.valid_from <= date '2026-12-01' and (a.valid_to is null or a.valid_to > date '2026-12-01')""").fetchone()[0]
    assert people == 232
    # The FTE measure's logic on the same date: part-time, term-time and the corrected 0.8 make it differ from both.
    fte = gold.execute("""select sum(fte) from fact_assignment
        where valid_from <= date '2026-12-01' and (valid_to is null or valid_to > date '2026-12-01')""").fetchone()[0]
    assert float(fte) == 231.15
    assert gold.execute('select count(*) from dim_worker where date_of_birth is null').fetchone()[0] == 0


@needs_run
def test_row_security_mirrors_the_core_model(gold):
    def seen(email, role):
        return gold.execute('select count(*) from sec_scope where viewer_email = ? and role_code = ?', [email, role]).fetchone()[0]
    # Everyone sees exactly their own employments as employee_self: one each, except the two people in the core
    # seed's HR-023 cases who have two (the rehire and the person with two concurrent jobs).
    assert gold.execute("""select count(*) from sec_scope s join dim_worker w using (employment_id)
        where s.role_code = 'employee_self' and lower(w.work_email) <> s.viewer_email""").fetchone()[0] == 0
    assert gold.execute("""select viewer_email, count(*) from sec_scope where role_code = 'employee_self'
        group by viewer_email having count(*) <> 1 order by 1""").fetchall() == [
        ('person221@demo.invalid', 2), ('person222@demo.invalid', 2)]
    # HR admin and payroll (scope all) see every employment: 209 base and 27 from the cases.
    assert seen('person2@demo.invalid', 'hr_admin') == 236
    assert seen('person4@demo.invalid', 'payroll_admin') == 236
    # The top org's manager sees the whole tree below; a manager never gains anyone outside their subtree.
    top = gold.execute("""select lower(p.work_email) from dim_org_unit o join core_assignment a on a.position_id = o.manager_position_id
        join core_employment e on e.id = a.employment_id join core_person p on p.id = e.person_id
        where o.org_type = 'supervisory' and o.parent_org_unit_id is null""").fetchone()[0]
    # 233: every employment with an assignment on the as_of date. The leaver's, the rehire's first and the pre-hire's
    # have none, so they sit in no org and a manager scope does not reach them.
    assert seen(top, 'manager') == 233
    outside = gold.execute("""select count(*) from sec_scope s
        join core_role_assignment r on r.role_code = 'manager'
        join core_assignment ha on ha.position_id = r.position_id and ha.valid_during_to is null
        join core_employment he on he.id = ha.employment_id join core_person hp on hp.id = he.person_id
             and lower(hp.work_email) = s.viewer_email
        join dim_worker w on w.employment_id = s.employment_id
        where s.role_code = 'manager' and not exists (select 1 from core_role_assignment r2
            join core_assignment ha2 on ha2.position_id = r2.position_id and ha2.employment_id = he.id
            join core_org_closure k on k.ancestor_id = r2.org_unit_id and k.descendant_id = w.supervisory_org_id
            where r2.role_code = 'manager')""").fetchone()[0]
    assert outside == 0
    # Nobody without a role assignment appears under a non-implicit role.
    assert gold.execute("select count(*) from sec_scope where role_code = 'project_manager'").fetchone()[0] == 0


def roles():
    return {r['code']: r for r in MODEL['roles']}


def test_column_security_follows_class_grants():
    r = roles()
    assert 'date_of_birth' in r['manager']['hidden_columns']['dim_worker']
    assert 'leave_reason' in r['manager']['hidden_columns']['fact_leave_request']
    assert 'leave_reason' in r['hr_partner']['hidden_columns']['fact_leave_request']
    assert r['hr_admin']['hidden_columns'] == {} and r['hr_admin']['hidden_tables'] == []
    assert 'dim_worker' in r['security_admin']['hidden_tables']
    assert {'fact_assignment', 'fact_leave_request'} <= set(r['all_staff']['hidden_tables'])
    for code, role in r.items():
        for t, cols in role['hidden_columns'].items():
            for c in cols:
                assert MODEL['tables'][t]['columns'][c] not in role['classes'], (code, t, c)
        for t, tb in MODEL['tables'].items():
            if t in role['hidden_tables'] or t == 'sec_scope':
                continue
            for c, cls in tb['columns'].items():
                if cls not in role['classes'] and not c.endswith('_id'):
                    assert c in role['hidden_columns'].get(t, []), f'{code} can see {t}.{c} ({cls})'


def test_every_role_file_filters_rows_or_is_directory_only():
    for code, role in roles().items():
        text = (SM / f'roles/{code}.tmdl').read_text()
        assert 'tablePermission sec_scope = [viewer_email] = LOWER ( USERPRINCIPALNAME () )' in text
        if role['row_filter']:
            assert f'sec_scope[role_code] = "{code}"' in text
        else:
            assert code == 'all_staff' or 'dim_worker' in role['hidden_tables'], code


def test_tmdl_references_resolve():
    tables = {p.stem: p.read_text() for p in (SM / 'tables').glob('*.tmdl')}
    assert set(tables) == set(MODEL['tables'])
    model = (SM / 'model.tmdl').read_text()
    for t in tables:
        assert f'ref table {t}' in model
        assert f'entityName: {t}' in tables[t]
    for m in re.finditer(r'(fromColumn|toColumn): (\w+)\.(\w+)', (SM / 'relationships.tmdl').read_text()):
        assert f'\tcolumn {m.group(3)}\n' in tables[m.group(2)], m.group(0)
    for f in SM.rglob('*.tmdl'):
        for line in f.read_text().splitlines():
            assert not line.startswith(' '), f'{f.name}: TMDL indents with tabs'


def test_notebook_carries_the_gold_sql_for_spark():
    nb = (WS / 'LoadStaging.Notebook/notebook-content.py').read_text()
    assert nb.startswith('# Fabric notebook source')
    assert '{{date_add' not in nb and 'date_add(date' in nb
    assert '{{as_of}}' in nb and 'sql.replace("{{as_of}}"' in nb
    for name, _ in build.gold_specs():
        assert f"('{name}'," in nb
    compile(nb, 'notebook-content.py', 'exec')


def test_platform_files_and_placeholders():
    for p in WS.glob('*/.platform'):
        meta = json.loads(p.read_text())
        assert p.parent.name == f"{meta['metadata']['displayName']}.{meta['metadata']['type']}"
    param = (WS / 'parameter.yml').read_text()
    for ph in (build.WS_PLACEHOLDER, build.LH_PLACEHOLDER):
        assert ph in param


def test_no_tenant_data_in_outputs():
    text = '\n'.join(p.read_text() for p in WS.rglob('*') if p.is_file()) + (ROOT / 'fabric/out/model.json').read_text()
    assert 'myworkday.com' not in text and '@' not in text.replace('@demo.invalid', '')


def test_no_role_hides_a_relationship_column_or_filters_a_hidden_table():
    import csv
    rels = list(csv.DictReader((ROOT / 'fabric/model/relationships.csv').open()))
    rel_cols = {(r[t + '_table'], r[t + '_column']) for r in rels for t in ('from', 'to')}
    for code, role in roles().items():
        for t, cols in role['hidden_columns'].items():
            assert not rel_cols & {(t, c) for c in cols}, code
        text = (SM / f'roles/{code}.tmdl').read_text()
        for t in role['hidden_tables']:
            assert f'tablePermission {t} =' not in text, (code, t)


def test_deploy_refuses_anything_but_synthetic(tmp_path):
    deploy = _load('fabric_deploy', ROOT / 'fabric/deploy.py')
    def run(manifest):
        (tmp_path / 'manifest.json').write_text(json.dumps(manifest))
        with pytest.raises(SystemExit) as e:
            deploy.main(['--staging', str(tmp_path)])
        return str(e.value)
    assert 'refusing' in run({'run_id': 'x', 'schemas': {}})
    assert 'refusing' in run({'run_id': 'x', 'schemas': {'core': {'source': 'synthetic:a', 'tables': {
        'person': {'source': 'workday:capture/1'}}}}})
    assert 'missing environment' in run({'run_id': 'x', 'schemas': {'core': {'source': 'synthetic:a', 'tables': {
        'person': {'source': 'synthetic:a'}}}}})
