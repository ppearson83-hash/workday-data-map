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
    # MAP-031: HR is column by column too, from blueprint/hr/schema.sql and the core tables HR owns
    hr = mc.hr_tables()
    assert keys(con, 'hr') == {(t, c) for t, cs in hr.items() for c in cs}
    assert '*' not in {c for _, c in keys(con, 'hr')}
    # scope from the DDL text itself, not from hr_tables(): every core table whose comment names HR as owner, in
    # either spelling, and every table of blueprint/hr/schema.sql
    core = ''.join(open(os.path.join(mc.CORE_SQL, f), encoding='utf-8').read() for f in sorted(os.listdir(mc.CORE_SQL)))
    owned = set(re.findall(r"comment on table (\w+) is '[^']*?owner: ?HR\b", core, re.I))
    hr_sql = set(re.findall(r'create table (\w+)', open(mc.HR_SQL[0], encoding='utf-8').read(), re.I))
    assert {'org_unit', 'org_closure', 'person', 'employment', 'position'} <= owned
    sys.path.insert(0, os.path.join(ROOT, 'security', 'sensitivity'))
    import columns as C
    live = {t for a, _, t, _ in C.all_columns() if a == 'core'}   # a later migration may drop a table (person_sensitive)
    assert (owned & live) | hr_sql == set(hr)
    # every HR KB target table that the schema has
    with open(mc.HR_MAP, newline='', encoding='utf-8') as f:
        named = {w for r in csv.DictReader(f) for w in re.findall(r'[a-z_]+', r['target_table'])}
    assert named & set(hr) <= {t for t, _ in keys(con, 'hr')}


def test_hr_per_table_percentage_and_side_records(con):
    rows = con.execute("""select target_table, count(*) n, count(*) filter (where feed_type <> 'none') fed from mig
        where area = 'hr' and not generated group by 1""").fetchall()
    assert len(rows) >= 20 and all(0 <= fed <= n for _, n, fed in rows)
    assert any(fed for _, _, fed in rows)
    def one(t, c):
        return con.execute("select feed_type, op_id, response_field from mig where area = 'hr' and target_table = ? and target_column = ?", [t, c]).fetchone()
    # the worker's own sections, not side records (HR_SIDE): a plan's currency or a development item's status
    assert one('employment', 'hire_date')[2].endswith('/Worker_Status_Data/Hire_Date')
    assert '/Salary_and_Hourly_Data/' in one('compensation', 'amount')[2]
    assert one('employment', 'status')[0] == 'none'
    # a table's own operation answers for it: a position's location comes from the position, not a worker in it
    assert one('position', 'location_id')[1] == 'Staffing.Get_Positions'
    assert one('org_unit', 'name')[1] == 'Human_Resources.Get_Organizations'
    assert one('job_profile', 'active')[1] != 'Human_Resources.Get_Workers'
    # the worker's satellites named only inside the worker row's parentheses still get a source
    fed = {t for t, in con.execute("select distinct target_table from mig where area = 'hr' and feed_type <> 'none'").fetchall()}
    assert {'person_contact', 'person_identity', 'person_statutory'} <= fed
    # system columns are generated, not gaps
    gen = dict(con.execute("select target_table || '.' || target_column, generated from mig where area = 'hr'").fetchall())
    assert gen['leave_request.submit_event_id'] and gen['person.auth_user_id']


def test_finance_and_psa_counts_unchanged_by_map031(con):
    got = dict(con.execute("""select area, count(*) filter (where feed_type <> 'none' and not generated) from mig
        where area in ('finance', 'psa') group by 1""").fetchall())
    assert got == {'finance': 78, 'psa': 129}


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
