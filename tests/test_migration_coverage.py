"""MAP-009: data/migration_coverage.parquet covers every target column once and says what would feed it."""
import csv
import os
import re
import sys

import duckdb
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'pipeline'))
import migration_coverage as mc  # noqa: E402

M = os.path.join(ROOT, 'data', 'migration_coverage.parquet')


@pytest.fixture(scope='module')
def con():
    c = duckdb.connect()
    c.execute(f"create view mig as select * from read_parquet('{M}')")
    c.execute(f"create view fld as select * from read_parquet('{os.path.join(ROOT, 'data', 'api_fields.parquet')}')")
    c.execute(f"create view col as select * from read_parquet('{os.path.join(ROOT, 'data', 'columns.parquet')}')")
    return c


def keys(con, area):
    return {(t, c) for t, c in con.execute("select target_table, target_column from mig where area = ?", [area]).fetchall()}


def test_each_target_column_exactly_once(con):
    assert con.execute("select count(*) from (select area, target_table, target_column from mig group by all having count(*) > 1)").fetchone()[0] == 0
    fin = mc.sql_tables(open(mc.FIN_SQL, encoding='utf-8').read(), upper=False)
    assert keys(con, 'finance') == {(t, c) for t, cs in fin.items() for c in cs}
    psa = mc.sql_tables(open(mc.PSA_SQL, encoding='utf-8').read(), upper=True)
    assert len(psa) == len(re.findall(r'CREATE TABLE', open(mc.PSA_SQL, encoding='utf-8').read()))
    assert keys(con, 'psa') == {(t, c) for t, cs in psa.items() for c in cs}
    hr = mc.hr_tables()
    assert keys(con, 'hr') == {(t, c) for t, cs in hr.items() for c in cs}
    # MAP-031: blueprint/hr/schema.sql and the core tables whose comment names HR as owner ('owner: HR' or 'Owner: HR'),
    # with later ALTER TABLE ... ADD COLUMN and DROP TABLE applied
    assert {'person', 'employment', 'assignment', 'org_unit', 'position', 'time_off_request'} <= set(hr)
    assert 'preferred_given_name' in hr['person'] and 'person_sensitive' not in hr
    assert not {'bp_task', 'party', 'company', 'sod_rule'} & set(hr)


def test_allowed_values(con):
    assert {r[0] for r in con.execute("select distinct feed_type from mig").fetchall()} <= set(mc.FEEDS)
    assert {r[0] for r in con.execute("select distinct source from mig").fetchall()} == {'inferred'}
    assert {r[0] for r in con.execute("select distinct confidence from mig").fetchall()} <= {'medium', 'low'}


def test_psa_gaps_are_never_web_service(con):
    rows = con.execute("select target_table, feed_type from mig where area = 'psa' and target_table in "
                       "('timesheet', 'rate_card_line', 'billable_transaction') and not generated").fetchall()
    assert {t for t, _ in rows} == {'timesheet', 'rate_card_line', 'billable_transaction'}
    assert all(f in ('none', 'raas_report') for _, f in rows)


def test_web_service_rows_point_at_real_response_fields(con):
    bad = con.execute("""select count(*) from mig m where feed_type = 'web_service' and target_column <> '*'
        and not exists (select 1 from fld f where f.op_id = m.op_id and f.field_path = m.response_field)""").fetchone()[0]
    # Finance hand-map rows carry the FIN-017 path, which may be a request-side path for Put-only tables
    hand = con.execute("select count(*) from mig where feed_type = 'web_service' and confidence = 'medium' and area = 'finance'").fetchone()[0]
    assert bad <= hand


def test_data_lake_rows_use_dl_eligible(con):
    bad = con.execute("""select count(*) from mig m where feed_type = 'data_lake' and target_column <> '*' and not exists
        (select 1 from col c where c.table_name = m.workday_table and c.column_name = m.workday_column and c.dl_eligible = 'Yes')""").fetchone()[0]
    assert bad == 0


def test_finance_core_tables_are_matched(con):
    fed = {t for t, in con.execute("select distinct target_table from mig where area = 'finance' and feed_type = 'web_service'").fetchall()}
    assert {'journal', 'journal_line', 'asset'} <= fed


def test_sql_parser_handles_nested_parens():
    cols = mc.sql_tables("create table t (a int, b daterange, exclude using gist (a with =, daterange(b, b) with &&)\n);", upper=False)
    assert cols == {'t': ['a', 'b']}


@pytest.mark.parametrize('area', ['finance', 'hr'])
def test_migration_map_rows_are_real(con, area):
    """MAP-030, MAP-031: every hand-map row names a real target column and a real Workday field or Data Lake column."""
    fin = mc.sql_tables(open(mc.FIN_SQL, encoding='utf-8').read(), upper=False) if area == 'finance' else mc.hr_tables()
    with open(mc.FIN_MIG if area == 'finance' else mc.HR_MIG, newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert rows
    assert len({(r['target_table'], r['target_column']) for r in rows}) == len(rows)
    for r in rows:
        assert r['feed_type'] in mc.FEEDS, r
        # 'none' only to record a checked gap that a name match would otherwise fill wrongly
        assert r['feed_type'] != 'none' or r['note'].startswith('Checked:'), r
        assert r['target_table'] in fin, r
        assert r['target_column'] == '*' or r['target_column'] in fin[r['target_table']], r
        if r['feed_type'] == 'web_service':
            assert con.execute("select count(*) from fld where op_id = ? and field_path = ? and direction = 'response'",
                               [r['op_id'], r['response_field']]).fetchone()[0], r
        if r['feed_type'] == 'data_lake':
            assert con.execute("select count(*) from col where table_name = ? and column_name = ? and dl_eligible = 'Yes'",
                               [r['workday_table'], r['workday_column']]).fetchone()[0], r
    assert con.execute("select count(*) from mig where match_basis = 'hand_map' and confidence <> 'medium'").fetchone()[0] == 0


def test_no_finance_table_under_half_covered(con):
    """MAP-030: every Finance table is at least 50% fed, leaving out generated and set-by-system columns."""
    low = con.execute("""select target_table, count(*) filter (where feed_type not in ('none', 'defaulted')) / count(*) pct from mig
        where area = 'finance' and not generated and feed_type <> 'defaulted' group by 1 having pct < 0.5""").fetchall()
    assert low == []


def test_hr_per_table_percentage(con):
    """MAP-031: HR is column level, so the per-table percentage the Coverage view shows exists for every HR table that
    needs a Workday source."""
    rows = con.execute("""select target_table, count(*) filter (where feed_type not in ('none', 'defaulted')) fed,
        count(*) filter (where feed_type <> 'defaulted') need from mig where area = 'hr' and not generated group by 1""").fetchall()
    assert len(rows) >= 40 and con.execute("select count(*) from mig where area = 'hr' and target_column = '*'").fetchone()[0] == 0
    core = {t: (fed, need) for t, fed, need in rows}
    for t in ('person', 'employment', 'assignment', 'org_unit', 'position', 'job_profile', 'compensation'):
        fed, need = core[t]
        assert need and fed / need >= 0.5, (t, fed, need)


def test_hr_matches_use_the_records_own_sections(con):
    """From PR #275: a table's own read answers for it, and Get_Workers side records never feed a worker column."""
    def one(t, c):
        return con.execute("select feed_type, op_id, response_field from mig where area = 'hr' and target_table = ? and target_column = ?", [t, c]).fetchone()
    assert one('position', 'location_id')[1] == 'Staffing.Get_Positions'
    assert one('org_unit', 'name')[1] == 'Human_Resources.Get_Organizations'
    assert one('job_profile', 'active')[1] == 'Human_Resources.Get_Job_Profiles'
    assert one('employment', 'hire_date')[2].endswith('/Worker_Status_Data/Hire_Date')
    assert one('employment', 'status')[2].endswith('/Worker_Status_Data/Active')
    assert '/Salary_and_Hourly_Data/' in one('compensation', 'amount')[2]
    side = con.execute("""select count(*) from mig where area = 'hr' and match_basis = 'api_field'
        and regexp_matches(response_field, 'Background_Check|Employee_Review|Career_Data|Military_Service|Stock_Plan|Bonus_Plan|Allowance_Plan')""").fetchone()[0]
    assert side == 0


def test_finance_and_psa_counts_unchanged_by_map031(con):
    got = {(a, f): n for a, f, n in con.execute("select area, feed_type, count(*) from mig where area in ('finance', 'psa') and not generated group by 1, 2").fetchall()}
    # FIN-007 added 30 new-system columns (posting rules, refusals, sub-ledger events), all defaulted: 109 -> 139; FIN-007 follow-up last_attempt_at -> 140; FIN-010 AR payments, applications, proposals -> 176; FIN-011 AP origin, tolerance, capture, match -> 202; FIN-020 tax codes, rates, relay refusals -> 219; FIN-013 payroll imports, lines, exceptions, allocations -> 255; FIN-016 period seals, cutover reconciliations, lines, sign-offs -> 280; FIN-014 budget versions, operating and position budgets -> 298; FIN-012 payment runs, files, statements, policy and new statement/payment columns -> 349, then the release snapshot of supplier bank details, the detail read log and the statement file hash -> 355; FIN-009 close runs, tasks, task log, packs and the checklist setting -> 393, and two BIC columns fed from Workday (web_service 96 -> 98); FIN-022 commitments and budget overrides -> 411
    assert got == {('finance', 'data_lake'): 25, ('finance', 'defaulted'): 411, ('finance', 'none'): 12, ('finance', 'raas_report'): 5,
                   ('finance', 'web_service'): 98, ('psa', 'data_lake'): 27, ('psa', 'none'): 205, ('psa', 'raas_report'): 24, ('psa', 'web_service'): 78}
