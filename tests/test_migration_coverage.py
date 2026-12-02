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
    assert {'person', 'employment', 'assignment', 'position', 'compensation', 'leave_request'} <= set(hr)
    assert '*' not in {c for _, c in keys(con, 'hr')}


def test_hr_per_table_percentage_and_side_records(con):
    rows = con.execute("""select target_table, count(*) n, count(*) filter (where feed_type <> 'none') fed from mig
        where area = 'hr' and not generated group by 1""").fetchall()
    assert len(rows) >= 20 and all(0 <= fed <= n for _, n, fed in rows)
    assert any(fed for _, _, fed in rows)
    # a matched worker field comes from the worker's own sections, never a side record (MAP-031 HR_SIDE)
    paths = [p for p, in con.execute("select response_field from mig where area = 'hr' and feed_type = 'web_service'").fetchall()]
    assert paths and not any(re.search(mc.HR_SIDE, p) for p in paths)
    hire = con.execute("select response_field from mig where area = 'hr' and target_table = 'employment' and target_column = 'hire_date'").fetchone()[0]
    assert hire.endswith('/Worker_Status_Data/Hire_Date')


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
