"""AI-032: the schema the model sees is current, and every golden reference query runs and passes both guards."""
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals" / "nl2sql"))
sys.path.insert(0, str(ROOT / "pipeline"))

import nl2sql_schema  # noqa: E402
import run as nl_eval  # noqa: E402


def test_schema_is_current():
    want = nl2sql_schema.render(nl2sql_schema.build())
    got = (ROOT / "nl2sql" / "schema.mjs").read_text()
    assert got == want, "nl2sql/schema.mjs is stale: run python3 pipeline/nl2sql_schema.py"


def test_views_match_the_explorer():
    app = (ROOT / "app.js").read_text()
    for v in nl2sql_schema.VIEWS:
        assert f"'{v}'" in app or f"{v}:" in app, f"{v} is not a table app.js loads"


def test_golden_reference_queries_pass():
    assert nl_eval.main([]) == 0


@pytest.mark.parametrize("sql", [
    "select * from 'data/tables.parquet'",
    "select * from read_parquet('data/tables.parquet')",
    "select * from tbl, 'x.csv'",
    "select * from information_schema.tables",
    "select * from duckdb_settings()",
    "select $$'$$ as a, * from tbl, read_csv('x.csv') --'",
    'select * from tbl, "read_csv"(\'x.csv\')',
    "select * from tbl, test_all_types()",
    "select * from query('select 1')",
    "select 1; select 2",
    "drop table tbl",
])
def test_browser_gate_refuses(sql):
    assert nl_eval.vet(nl_eval.connect(), [sql])[0]["ok"] is False


def test_browser_gate_allows_ctes_and_unnest():
    con = nl_eval.connect()
    ok = ["with t as (select * from tbl) select table_name, unnest(domains) as d from t limit 3",
          "select unnest(tables) from hc"]
    assert all(v["ok"] for v in nl_eval.vet(con, ok))
