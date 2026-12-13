"""FAB-004: the Finance semantic model, checked against the synthetic staging run.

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
spec = importlib.util.spec_from_file_location('fabric_build_fin', ROOT / 'fabric/build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

RUN = Path(os.environ['STAGING_RUN']) if os.environ.get('STAGING_RUN') else None
needs_run = pytest.mark.skipif(RUN is None, reason='set STAGING_RUN to a staging run folder')
SM = ROOT / 'fabric/workspace/Finance.SemanticModel/definition'
MODEL = json.loads((ROOT / 'fabric/out/finance/model.json').read_text())
FINANCE = next(m for m in build.MODELS if m['name'] == 'Finance')
# staging/fixture: the finance seed's company DEMO-SVC posts three journals (six lines) in December 2026.
# POS-000006 approves invoices for DEMO-SVC; POS-000007 is a revenue accountant over DEMO-HOLD, which has no rows.
SVC = '5eed0000-0000-4000-8000-000000000001'


@pytest.fixture(scope='module')
def gold():
    con = duckdb.connect()
    build.load_run(con, RUN)
    for m in build.MODELS:
        for name, sql in build.gold_specs(ROOT / 'fabric' / m['gold']):
            con.execute(f'create table {name} as {build.render(sql, "duckdb", "2026-12-01")}')
    return con


@needs_run
def test_trial_balance_equals_the_journal_lines(gold):
    want = gold.execute("""select j.company_id, j.fiscal_period_id, l.ledger_account_id, sum(l.debit), sum(l.credit)
        from finance_journal_line l join finance_journal j on j.id = l.journal_id group by all order by all""").fetchall()
    got = gold.execute("""select company_id, fiscal_period_id, ledger_account_id, debit, credit
        from fin_fact_trial_balance order by all""").fetchall()
    assert got == want and len(got) == 5
    # and the source's own derived trial_balance agrees
    src = gold.execute("""select company_id, fiscal_period_id, ledger_account_id, debit, credit
        from finance_trial_balance where debit <> 0 or credit <> 0 order by all""").fetchall()
    assert got == src
    d, c, b = gold.execute('select sum(debit), sum(credit), sum(balance) from fin_fact_trial_balance').fetchone()
    assert d == c == 17850 and b == 0


@needs_run
def test_staging_loads_the_finance_silver_tables(gold):
    for t in ('journal', 'journal_line', 'ledger_account', 'fiscal_period', 'trial_balance'):
        assert gold.execute(f'select count(*) from finance_{t}').fetchone()[0] > 0, t


def test_every_gold_column_has_a_class():
    for t, tb in MODEL['tables'].items():
        for c, cls in tb['columns'].items():
            assert cls in build.CLASSES, (t, c, cls)


def test_only_finance_roles_are_in_the_model():
    codes = {r['code'] for r in MODEL['roles']}
    assert codes == {'invoice_approver', 'revenue_accountant'}
    assert {p.stem for p in (SM / 'roles').glob('*.tmdl')} == codes
    # an HR or directory role is not in the Finance model at all: its holders see nothing there (default deny)
    for hr in ('all_staff', 'hr_admin', 'employee_self', 'manager'):
        assert not (SM / f'roles/{hr}.tmdl').exists()


def test_every_company_table_is_filtered_in_every_role():
    company_tables = {t for t, tb in MODEL['tables'].items() if 'company_id' in tb['columns'] and t != 'fin_sec_scope'}
    assert company_tables == {'fin_dim_company', 'fin_dim_fiscal_period', 'fin_fact_journal_line', 'fin_fact_trial_balance'}
    for r in MODEL['roles']:
        text = (SM / f'roles/{r["code"]}.tmdl').read_text()
        assert 'tablePermission fin_sec_scope = [viewer_email] = LOWER ( USERPRINCIPALNAME () )' in text
        for t in company_tables:
            assert re.search(rf'tablePermission {t} = \[company_id\] IN CALCULATETABLE .*fin_sec_scope\[role_code\] = "{r["code"]}"',
                             text), (r['code'], t)


def visible(gold, email, role, table):
    """The role's row filter on that table, as Power BI applies it, in SQL: company rows give a whole company; a
    cost-centre row (FAB-011) gives that centre's journal lines and the company's dimension rows, never the trial
    balance."""
    whole = f"""select company_id from fin_sec_scope where viewer_email = '{email}' and role_code = '{role}'
                and cost_center_id is null"""
    anyrow = f"select company_id from fin_sec_scope where viewer_email = '{email}' and role_code = '{role}'"
    if table == 'fin_fact_trial_balance':
        cond = f'company_id in ({whole})'
    elif table == 'fin_fact_journal_line':
        cond = f"""company_id in ({whole}) or exists (select 1 from fin_sec_scope s where s.viewer_email = '{email}'
                   and s.role_code = '{role}' and s.company_id = t.company_id and s.cost_center_id = t.cost_center_id)"""
    else:
        cond = f'company_id in ({anyrow})'
    return gold.execute(f'select count(*) from {table} t where {cond}').fetchone()[0]


@needs_run
def test_rows_follow_the_company_scope(gold):
    scope = gold.execute("""select viewer_email, role_code, company_id, cost_center_id from fin_sec_scope
        order by role_code, cost_center_id nulls first""").fetchall()
    hold = gold.execute("select id from core_company where code = 'DEMO-HOLD'").fetchone()[0]
    cc900 = gold.execute("select id from core_org_unit where org_type = 'cost_center' and code = 'CC900'").fetchone()[0]
    assert [(r, c, cc) for _, r, c, cc in scope] == [
        ('invoice_approver', SVC, None), ('invoice_approver', SVC, cc900), ('revenue_accountant', hold, None)]
    approver, cc_reader, accountant = scope[0][0], scope[1][0], scope[2][0]
    assert approver != cc_reader
    assert visible(gold, approver, 'invoice_approver', 'fin_fact_journal_line') == 6
    assert visible(gold, approver, 'invoice_approver', 'fin_fact_trial_balance') == 5
    assert visible(gold, approver, 'invoice_approver', 'fin_dim_company') == 1
    # the same person under a role they do not hold, and the accountant over a company with no rows: nothing
    assert visible(gold, approver, 'revenue_accountant', 'fin_fact_journal_line') == 0
    for t in ('fin_fact_journal_line', 'fin_fact_trial_balance', 'fin_dim_fiscal_period'):
        assert visible(gold, accountant, 'revenue_accountant', t) == 0
    # someone with no finance role is in no row of the scope
    assert gold.execute("select count(*) from fin_sec_scope where role_code not in ('invoice_approver', 'revenue_accountant')").fetchone()[0] == 0


@needs_run
def test_a_cost_centre_reader_sees_only_that_centres_lines(gold):
    """FAB-011: a finance persona sees only its companies and cost centres."""
    cc_reader = gold.execute("select viewer_email from fin_sec_scope where cost_center_id is not null").fetchone()[0]
    assert visible(gold, cc_reader, 'invoice_approver', 'fin_fact_journal_line') == 2
    # lines are matched through the cost_center dimension value's org unit, never by code
    assert gold.execute("""select count(*) from fin_fact_journal_line l join core_org_unit u on u.id = l.cost_center_id
        where l.cost_center = 'CC900' and u.code = 'CC900'""").fetchone()[0] == 2
    assert visible(gold, cc_reader, 'invoice_approver', 'fin_fact_trial_balance') == 0
    assert visible(gold, cc_reader, 'invoice_approver', 'fin_dim_company') == 1


def test_role_files_carry_the_cost_centre_filters():
    for r in MODEL['roles']:
        text = (SM / f'roles/{r["code"]}.tmdl').read_text()
        tb = re.search(r'tablePermission fin_fact_trial_balance = (.*)', text).group(1)
        jl = re.search(r'tablePermission fin_fact_journal_line = (.*)', text).group(1)
        assert 'ISBLANK ( fin_sec_scope[cost_center_id] )' in tb and 'CONTAINS' not in tb
        assert 'CONTAINS ( CALCULATETABLE ( fin_sec_scope,' in jl and f'fin_sec_scope[role_code] = "{r["code"]}"' in jl


@needs_run
def test_scope_is_from_core_role_assignments(gold):
    """fin_sec_scope only ever names finance-area roles that core assigns to a position the viewer holds."""
    bad = gold.execute("""select s.* from fin_sec_scope s where not exists (
        select 1 from core_role_assignment r join core_role_definition d on d.code = r.role_code
        where r.role_code = s.role_code and d.area = 'finance')""").fetchall()
    assert bad == []


def test_measures_and_relationships_resolve():
    rels = (SM / 'relationships.tmdl').read_text()
    for m in re.finditer(r'(fromColumn|toColumn): (\w+)\.(\w+)', rels):
        assert m.group(3) in MODEL['tables'][m.group(2)]['columns'], m.group(0)
    assert (ROOT / 'fabric/workspace/Finance.SemanticModel/.platform').exists()


@needs_run
@pytest.mark.parametrize('scope, org, want', [
    ('org', None, 0),                     # null org unit = the position's supervisory org: no company
    ('org', 'supervisory', 0),            # a supervisory org inside a company is not enough
    ('org', 'cost_center', 0),            # nor a cost centre (that gives the centre only, FAB-011)
    ('org_subtree', 'supervisory', 0),    # nor a subtree of supervisory orgs, whatever their company_id
    ('org', 'company', 1),
    ('org_subtree', 'company', 1),        # DEMO-SVC has no company below it
    ('all', None, 6),                     # every company in core
])
def test_only_company_units_give_a_company(gold, scope, org, want):
    """As core's fin_controls_company: a finance role reaches a company only through a company-type org unit."""
    pos = gold.execute("""select a.position_id from core_assignment a join core_employment e on e.id = a.employment_id
        join core_person p on p.id = e.person_id where p.work_email is not null and e.status = 'active'
        and a.recorded_during_to is null and a.valid_during_to is null
        and a.position_id not in (select position_id from core_role_assignment) limit 1""").fetchone()[0]
    unit = None if org is None else gold.execute(
        "select id from core_org_unit where org_type = ? order by code <> 'DEMO-SVC', code limit 1", [org]).fetchone()[0]
    con = duckdb.connect()
    build.load_run(con, RUN)
    lit = lambda v: 'null' if v is None else "'" + v.replace("'", "''") + "'"
    ra = (RUN / 'core/role_assignment.parquet').as_posix()
    con.execute(f"""create or replace view core_role_assignment as select * from read_parquet('{ra}') union all
        select 'x', {lit(pos)}, 'invoice_approver', {lit(scope)}, {lit(unit)}, null, date '2020-01-01', null""")
    sql = dict(build.gold_specs(ROOT / 'fabric/gold/finance'))['fin_sec_scope']
    rows = con.execute(f"""select count(distinct company_id) from ({build.render(sql, 'duckdb', '2026-12-01')}) s
        where role_code = 'invoice_approver' and cost_center_id is null and viewer_email = (select lower(p.work_email) from core_assignment a
        join core_employment e on e.id = a.employment_id join core_person p on p.id = e.person_id
        where a.position_id = ? and a.recorded_during_to is null and a.valid_during_to is null limit 1)""", [pos]).fetchone()[0]
    assert rows == want


@needs_run
def test_build_refuses_an_unfiltered_table_or_a_model_without_roles(gold):
    reg = build.register()
    with pytest.raises(SystemExit, match='no nobody role'):
        build.plan_model(gold, dict(FINANCE, roles='nobody'), reg)
    with pytest.raises(SystemExit, match='fin_dim_ledger_account has no company_id'):
        build.plan_model(gold, dict(FINANCE, shared=set()), reg)


def test_cost_centre_rows_are_denied_by_default():
    """A table not named in the Finance filters needs a whole-company grant; a filters key must name a real table."""
    fl = next(m for m in build.MODELS if m['name'] == 'Finance')['filters']
    assert 'ISBLANK' in fl['*'] and 'CONTAINS' not in fl['*']
    assert set(fl) == {'*', 'fin_dim_company', 'fin_dim_fiscal_period', 'fin_fact_journal_line'}
    assert 'fin_fact_trial_balance' not in fl


@needs_run
def test_a_filters_key_for_a_missing_table_fails(gold):
    bad = dict(FINANCE, filters=dict(FINANCE['filters'], fin_fact_gone='[company_id] IN {scope}'))
    with pytest.raises(SystemExit, match='fin_fact_gone'):
        build.plan_model(gold, bad, build.register())
