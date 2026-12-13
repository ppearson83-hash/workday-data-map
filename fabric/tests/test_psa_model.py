"""FAB-005: the PSA semantic model, checked against the synthetic staging run.

Needs STAGING_RUN (CI builds it with staging/fixture/build.sh); the file-only checks run without it.
"""
import importlib.util
import json
import os
import re
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('fabric_build_psa', ROOT / 'fabric/build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

RUN = Path(os.environ['STAGING_RUN']) if os.environ.get('STAGING_RUN') else None
needs_run = pytest.mark.skipif(RUN is None, reason='set STAGING_RUN to a staging run folder')
SM = ROOT / 'fabric/workspace/PSA.SemanticModel/definition'
MODEL = json.loads((ROOT / 'fabric/out/psa/model.json').read_text())


@pytest.fixture(scope='module')
def gold():
    con = duckdb.connect()
    build.load_run(con, RUN)
    for m in build.MODELS:
        for name, sql in build.gold_specs(ROOT / 'fabric' / m['gold']):
            con.execute(f'create table {name} as {build.render(sql, "duckdb", "2026-12-01")}')
    return con


@needs_run
def test_hours_by_person_and_month_match_recorded_time(gold):
    """Utilisation reads the project ledger; its hours equal the approved time entries, person by person and month."""
    want = gold.execute("""select employment_id, cast(date_trunc('month', work_date) as date), sum(hours),
        sum(case when is_billable then hours else 0 end)
        from psa_time_entry where status = 'approved' group by all order by all""").fetchall()
    got = gold.execute("""select employment_id, month_start, sum(hours), sum(billable_hours) from psa_fact_hours
        group by all order by all""").fetchall()
    assert got == want and len(got) > 0
    assert gold.execute('select sum(hours) from psa_fact_hours').fetchone()[0] == 14175


def test_project_manager_never_sees_cost():
    roles = {r['code']: r for r in MODEL['roles']}
    assert set(roles) == {'project_manager', 'billing_admin'}
    assert MODEL['tables']['psa_fact_hours']['columns']['cost_amount'] == 'compensation'
    pm = roles['project_manager']
    assert 'compensation' not in pm['classes']
    assert pm['hidden_columns'] == {'psa_fact_hours': ['cost_amount']}
    # its key is employment class, which the role lacks, and a relationship would link hours to names through it
    assert pm['hidden_tables'] == ['psa_dim_worker']
    text = (SM / 'roles/project_manager.tmdl').read_text()
    assert 'columnPermission cost_amount = none' in text
    # billing_admin has no scope in runs_project and no internal grant: it sees no PSA table at all
    assert set(roles['billing_admin']['hidden_tables']) == {'psa_dim_project', 'psa_dim_worker', 'psa_fact_hours'}


def test_every_project_table_is_filtered():
    text = (SM / 'roles/project_manager.tmdl').read_text()
    for t in ('psa_dim_project', 'psa_fact_hours'):
        assert re.search(rf'tablePermission {t} = \[project_id\] IN CALCULATETABLE .*psa_sec_scope\[role_code\] = "project_manager"', text), t
    assert 'tablePermission psa_sec_scope = [viewer_email] = LOWER ( USERPRINCIPALNAME () )' in text


@needs_run
def test_scope_mirrors_runs_project(gold):
    # each project's manager sees exactly the projects they manage, unless they are also a resource manager
    rm = {r[0] for r in gold.execute("""select lower(p.work_email) from psa_staffing_role s join core_person p on p.id = s.person_id
        where s.role = 'resource_manager'""").fetchall()}
    assert rm
    for email in rm:
        n = gold.execute('select count(*) from psa_sec_scope where viewer_email = ?', [email]).fetchone()[0]
        assert n == gold.execute('select count(*) from psa_dim_project').fetchone()[0]
    rows = gold.execute("""select lower(p.work_email), count(*) from psa_project j join core_person p on p.id = j.manager_person_id
        group by 1""").fetchall()
    for email, managed in rows:
        if email in rm:
            continue
        got = gold.execute('select count(*) from psa_sec_scope where viewer_email = ?', [email]).fetchone()[0]
        assert got == managed, email
    # a manager sees only their projects' hours
    email = next(e for e, _ in rows if e not in rm)
    seen = gold.execute("""select count(distinct project_id) from psa_fact_hours where project_id in
        (select project_id from psa_sec_scope where viewer_email = ? and role_code = 'project_manager')""", [email]).fetchone()[0]
    mine = gold.execute("""select count(distinct h.project_id) from psa_fact_hours h join psa_project j on j.id = h.project_id
        join core_person p on p.id = j.manager_person_id where lower(p.work_email) = ?""", [email]).fetchone()[0]
    assert seen == mine


def test_every_gold_column_has_a_class():
    for t, tb in MODEL['tables'].items():
        for c, cls in tb['columns'].items():
            assert cls in build.CLASSES, (t, c, cls)


def test_no_psa_role_ever_sees_cost():
    for r in MODEL['roles']:
        hidden = r['hidden_columns'].get('psa_fact_hours', [])
        assert 'cost_amount' in hidden or 'psa_fact_hours' in r['hidden_tables'], r['code']


@needs_run
@pytest.mark.parametrize('scope, org, want', [
    ('all', None, 'all'), ('org', 'project_org', 'org'), ('org_subtree', 'project_org', 'subtree'),
    ('org', None, 'own'), ('self', None, 0), ('segment', None, 0)])
def test_core_project_manager_role_scopes(gold, scope, org, want):
    """The core project_manager role branches of runs_project: all, org, org_subtree, and a null org unit, which
    means the position's own supervisory org."""
    pos, email, own_org = gold.execute("""select a.position_id, lower(p.work_email), a.supervisory_org_id from core_assignment a
        join core_employment e on e.id = a.employment_id join core_person p on p.id = e.person_id
        where p.work_email is not null and e.status = 'active' and a.recorded_during_to is null and a.valid_during_to is null
        and a.position_id is not null and a.valid_during_from <= date '2026-12-01'
        and p.id not in (select manager_person_id from psa_project) and p.id not in (select person_id from psa_staffing_role)
        order by p.work_email limit 1""").fetchone()
    project_org = gold.execute('select org_unit_id from psa_project where org_unit_id is not null order by code limit 1').fetchone()[0]
    parent = gold.execute('select parent_id from core_org_unit where id = ?', [project_org]).fetchone()[0]
    unit = {'project_org': project_org, 'parent': parent, None: None}[org]
    expect = {
        'all': gold.execute('select count(*) from psa_project').fetchone()[0],
        'org': gold.execute('select count(*) from psa_project where org_unit_id = ?', [project_org]).fetchone()[0],
        'subtree': gold.execute("""select count(*) from psa_project p join core_org_closure k on k.descendant_id = p.org_unit_id
                                   where k.ancestor_id = ?""", [project_org]).fetchone()[0],
        'own': gold.execute('select count(*) from psa_project where org_unit_id = ?', [own_org]).fetchone()[0],
    }.get(want, want)
    con = duckdb.connect()
    build.load_run(con, RUN)
    lit = lambda v: 'null' if v is None else "'" + v.replace("'", "''") + "'"
    ra = (RUN / 'core/role_assignment.parquet').as_posix()
    con.execute(f"""create or replace view core_role_assignment as select * from read_parquet('{ra}') union all
        select 'x', {lit(pos)}, 'project_manager', {lit(scope)}, {lit(unit)}, null, date '2020-01-01', null""")
    sql = dict(build.gold_specs(ROOT / 'fabric/gold/psa'))['psa_sec_scope']
    got = con.execute(f"select count(*) from ({build.render(sql, 'duckdb', '2026-12-01')}) s where viewer_email = ?",
                      [email]).fetchone()[0]
    assert got == expect and (want == 0 or got > 0 or want == 'own')
