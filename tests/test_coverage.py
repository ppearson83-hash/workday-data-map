"""MAP-003: coverage and evidence scorecard per area, read from the published data."""
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parent.parent
COV = ROOT / "data" / "coverage.parquet"
AREAS = ROOT / "data" / "coverage_areas.parquet"


@pytest.fixture(scope="module")
def con():
    if not COV.exists():
        pytest.skip("run pipeline/run.sh first")
    return duckdb.connect()


def test_every_catalog_table_once(con):
    n, d = con.execute(f"select count(*), count(distinct table_name) from '{COV}'").fetchone()
    tables = con.execute(f"select count(*) from '{ROOT / 'data' / 'tables.parquet'}'").fetchone()[0]
    assert n == d == tables == 1250


def test_stub_rule_matches_columns(con):
    bad = con.execute(f"""
        select c.table_name from '{COV}' c
        join (select table_name, count(*) n from '{ROOT / 'data' / 'columns.parquet'}' group by 1) k using (table_name)
        where c.n_columns <> k.n or c.is_stub <> (k.n <= 3)""").fetchall()
    assert bad == []


def test_area_rows_match_table_rows(con):
    rows = con.execute(f"""
        select a.area, a.tables, a.stub_tables, a.api_tables, a.kb_tables,
               count(*), sum(c.is_stub::int), sum(c.has_api::int), sum(c.in_own_kb::int)
        from '{AREAS}' a join '{COV}' c using (area)
        group by all""").fetchall()
    assert {r[0] for r in rows} == {"HR", "Finance", "PSA"}
    for r in rows:
        assert r[1:5] == r[5:9], r[0]


def test_finance_named_stubs_and_no_journal(con):
    got = dict(con.execute(f"select table_name, is_stub from '{COV}' where area = 'Finance' "
                           "and table_name in ('bank_statement', 'ledger_period_status')").fetchall())
    assert got == {"bank_statement": True, "ledger_period_status": True}
    assert con.execute(f"select count(*) from '{COV}' where table_name ilike '%journal%'").fetchone()[0] == 0


def test_evidence_and_kb_fields(con):
    for area, kb, loaded, evidence, live in con.execute(
            f"select area, kb, kb_loaded, evidence_file, live_read from '{AREAS}'").fetchall():
        assert (ROOT / evidence).exists(), evidence
        assert live
        if loaded:
            assert (ROOT / "kb" / "reports" / f"{kb}.json").exists()
    live = dict(con.execute(f"select area, live_read_rows from '{AREAS}'").fetchall())
    assert live["Finance"] > 0 and live["HR"] == 0 and live["PSA"] == 0
