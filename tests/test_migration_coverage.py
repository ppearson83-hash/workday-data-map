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
    # MAP-031: the shared core migrations and the HR module schema, including columns added by later migrations
    assert {'person', 'employment', 'assignment', 'time_off_request', 'bp_task'} <= set(hr)
    assert 'fallback_reason' in hr['bp_task'] and 'preferred_given_name' in hr['person']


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
    assert len(rows) >= 70 and con.execute("select count(*) from mig where area = 'hr' and target_column = '*'").fetchone()[0] == 0
    core = {t: (fed, need) for t, fed, need in rows}
    for t in ('person', 'employment', 'assignment', 'org_unit', 'position', 'job_profile', 'compensation'):
        fed, need = core[t]
        assert need and fed / need >= 0.5, (t, fed, need)
