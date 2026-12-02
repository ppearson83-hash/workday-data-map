"""MAP-007: data/chain.parquet, the one table -> process -> operation -> domain dataset. Run: python -m pytest kb/tests/test_chain.py"""
import csv
import gzip
import json

import duckdb
import pytest

from kb import keys, provenance as pv, snapshot
from kb.keys import REPO

DATA = REPO / "data"
CHAIN = f"'{DATA}/chain.parquet'"
REGISTRY = {r["bp_id"] for r in csv.DictReader(open(REPO / "kb" / "bp_registry.csv", encoding="utf-8"))}


def q(sql):
    return duckdb.sql(sql.replace("{c}", CHAIN).replace("{d}", str(DATA))).fetchall()


def test_columns():
    cols = {r[0] for r in q("describe select * from {c}")}
    need = {"table_id", "bp_id", "bp_access", "op_id", "domain_ids", "initiators", "approvers", "kb", "origin",
            "evidence_grade", "confidence", "source"} | {f"src_{h}" for h in pv.HOPS}
    assert need <= cols, need - cols


def test_ids_resolve():
    assert q("select count(*) from {c} where table_id is not null and table_id not in (select table_name from '{d}/tables.parquet')") == [(0,)]
    assert q("select count(*) from (select unnest(table_ids) t from {c}) where t not in (select table_name from '{d}/tables.parquet')") == [(0,)]
    bps = {b for (b,) in q("select distinct bp_id from {c} where bp_id is not null")}
    assert bps <= REGISTRY, sorted(bps - REGISTRY)[:10]


@pytest.mark.parametrize("kind,col,multi", [("table_id", "table_id", False), ("bp_id", "bp_id", False),
                                            ("op_id", "op_id", False), ("domain_id", "domain_ids", True)])
def test_key_columns_are_in_contract_format(kind, col, multi):
    sql = f"select distinct unnest({col}) from {{c}}" if multi else f"select distinct {col} from {{c}} where {col} is not null"
    bad = [v for (v,) in q(sql) if v is not None and keys.check_format(kind, v) is not None]
    assert bad == [], bad[:10]


@pytest.mark.parametrize("kb,file", [("psa", "psa_chain.csv"), ("finance", "finance_chain.csv"), ("hr", "data/bp_op_links.csv")])
def test_each_kb_slice_reproduces_its_chain_file(kb, file):
    rows = {f["path"]: f for f in snapshot.manifest(kb)["files"]}[file]["rows"]
    assert q(f"select count(*) from {{c}} where kb = '{kb}' and origin = 'kb_chain'") == [(rows,)]
    with_op = sum(1 for r in csv.DictReader(open(snapshot.path(kb, file), encoding="utf-8")) if r["op_id"])
    if kb != "hr":   # HR rows whose link was not found keep no operation, so only PSA and Finance compare op counts
        assert q(f"select count(op_id) from {{c}} where kb = '{kb}' and origin = 'kb_chain'") == [(with_op,)]


def test_kb_chain_rows_are_the_mcp_bundle_chain():
    bundle = json.load(gzip.open(REPO / "mcp" / "data" / "map.json.gz"))["chain"]
    got = dict(q("select id, evidence_grade from {c} where origin = 'kb_chain'"))
    assert got == {c["id"]: c["evidence_grade"] for c in bundle}


def test_process_files_are_views_of_the_chain():
    chain_t = set(q("select distinct bp_id, t from (select bp_id, unnest(table_ids) t from {c}) where bp_id is not null"))
    chain_o = set(q("select distinct bp_id, op_id from {c} where bp_id is not null and op_id is not null"))
    assert set(q("select bp_id, table_name from '{d}/process_tables.parquet'")) == chain_t
    assert set(q("select bp_id, op_id from '{d}/process_apis.parquet'")) == chain_o
    assert q("select count(*) from '{d}/processes.parquet' p where n_apis <> (select count(*) from '{d}/process_apis.parquet' a where a.bp_id = p.bp_id)") == [(0,)]


def test_trace_a_finance_process_in_one_query():
    rows = q("select kb, table_id, op_id, domain_ids from {c} where bp_id = 'expense_report_event'")
    assert rows and all(k in ("hr", "psa", "finance") for k, *_ in rows)
    assert any(t for _, t, _, _ in rows) and any(o for _, _, o, _ in rows) and any(d for *_, d in rows)


def test_chain_is_in_the_manifest():
    m = json.load(open(DATA / "manifest.json"))
    assert "chain.parquet" in json.dumps(m)


def test_process_link_files_have_no_blank_access_and_model_is_strict_json():
    assert q("select count(*) from '{d}/process_tables.parquet' where access is null or access = ''") == [(0,)]
    def no_nan(c):
        raise ValueError(f"{c} in data/process_model.json")
    json.loads((DATA / "process_model.json").read_text(), parse_constant=no_nan)
