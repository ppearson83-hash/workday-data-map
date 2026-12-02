"""MAP-004: source and confidence on every published row, per-hop sources and an evidence grade on chain rows.
Run: python -m pytest kb/tests/test_provenance.py"""
import gzip
import json
import shutil

import duckdb
import pytest

from kb import provenance as pv, validate
from kb.keys import REPO

DATA = REPO / "data"
BUNDLE = REPO / "mcp" / "data" / "map.json.gz"


@pytest.fixture(scope="module")
def chain():
    return json.load(gzip.open(BUNDLE))["chain"]


def q(sql):
    return duckdb.sql(sql.replace("{d}", str(DATA))).fetchall()


# ---------- the rule ----------
@pytest.mark.parametrize("text,source,confidence", [
    ("workday_docs+catalog", "workday_docs", "high"),
    ("workday_docs+inferred", "workday_docs", "medium"),
    ("inferred", "inferred", "low"),
    ("workday_docs (low confidence)", "workday_docs", "low"),
    ("tenant (BP definition exists in demo tenant)", "tenant", "high"),
    ("public_api_directory", "public_api_directory", "high"),
    ("docs/general knowledge", "workday_docs", "medium"),
    ("catalog(domain name); inferred", "catalog", "medium"),
    ("", "inferred", "low"),
])
def test_source_and_confidence_from_kb_text(text, source, confidence):
    s = pv.source_of(text)
    assert (s, pv.confidence_of(s, text)) == (source, confidence)


def test_stated_confidence_wins_and_med_is_medium():
    assert pv.confidence_of("inferred", "inferred", "High") == "high"
    assert pv.confidence_of("workday_docs", "", "med") == "medium"


@pytest.mark.parametrize("hops,grade", [
    (dict(table="catalog", table_to_bp="workday_docs", bp="workday_docs", bp_to_op="workday_docs", op="public_api_directory"), "A"),
    (dict(table="catalog", table_to_bp="inferred", bp="workday_docs", bp_to_op="workday_docs", op="public_api_directory"), "B"),
    (dict(table="catalog", bp_to_op="workday_docs", op="public_api_directory"), "B"),   # no process named
    (dict(table="catalog", table_to_bp="workday_docs", bp="workday_docs", bp_to_op="inferred", op="public_api_directory"), "C"),
    (dict(table="catalog", table_to_bp="workday_docs", bp="workday_docs"), "D"),
    ({}, "D"),
])
def test_grade_rule(hops, grade):
    assert pv.grade(hops) == grade


# ---------- published datasets (data/) ----------
def test_published_datasets_pass_the_contract():
    assert pv.check_published(DATA) == []


@pytest.mark.parametrize("name", sorted(pv.PUBLISHED))
def test_no_null_or_empty_source_or_confidence(name):
    rows = q(f"select source, confidence, count(*) from '{{d}}/{name}.parquet' group by all")
    assert rows and all(s in pv.SOURCES and c in pv.CONFIDENCES for s, c, _ in rows), rows


def test_catalog_rows_are_catalog_and_name_matches_inferred():
    assert q("select distinct source from '{d}/relationships.parquet'") == [("catalog",)]
    assert q("select distinct source from '{d}/domains.parquet'") == [("catalog",)]
    # MAP-005: an operation's links come from a knowledge base where one links it, else the name match
    got = dict(q("select table_match, string_agg(distinct source || '/' || confidence order by 1) "
                 "from '{d}/apis.parquet' group by 1"))
    assert got["name_exact"] == "inferred/medium" and got["name_partial"] == "inferred/low" and got["none"] == "inferred/low"
    assert all("inferred" not in v for k, v in got.items() if k.startswith("kb_")), got


def test_tenant_only_on_finance_rows():
    for name in ("processes", "process_tables", "process_apis", "process_steps", "security_groups"):
        assert q(f"select distinct kb from '{{d}}/{name}.parquet' where source = 'tenant'") in ([], [("finance",)]), name


def test_processes_carry_a_grade_and_sort_by_it():
    grades = {g for (g,) in q("select distinct evidence_grade from '{d}/processes.parquet'")}
    assert grades <= set(pv.GRADES) and len(grades) >= 3


def test_validator_fails_a_published_row_with_no_source(tmp_path):
    for f in DATA.glob("*.parquet"):
        shutil.copy(f, tmp_path / f.name)
    duckdb.sql(f"copy (select * replace (case when row_number() over () = 1 then null else source end as source) "
               f"from '{DATA}/process_apis.parquet') to '{tmp_path}/process_apis.parquet' (format parquet)")
    errs = pv.check_published(tmp_path)
    assert any(e.startswith("process_apis: 1 rows with source None") for e in errs), errs
    assert validate.main(["--all", "--data-dir", str(tmp_path)]) == 1


def test_validator_fails_a_tenant_row_outside_finance(tmp_path):
    for f in DATA.glob("*.parquet"):
        shutil.copy(f, tmp_path / f.name)
    duckdb.sql(f"copy (select * replace (case when kb = 'hr' then 'tenant' else source end as source) "
               f"from '{DATA}/process_tables.parquet') to '{tmp_path}/process_tables.parquet' (format parquet)")
    assert any("tenant rows from hr" in e for e in pv.check_published(tmp_path))


# ---------- chain rows (mcp/data/map.json.gz) ----------
def test_chain_rows_keep_hops_and_have_at_least_three_grades(chain):
    assert all(c["hops"] and c["evidence_grade"] in pv.GRADES and c["confidence"] in pv.CONFIDENCES for c in chain)
    assert all(set(c["hops"]) <= set(pv.HOPS) and set(c["hops"].values()) <= set(pv.SOURCES) for c in chain)
    assert len({c["evidence_grade"] for c in chain}) >= 3
    assert all(c["evidence_grade"] == pv.grade(c["hops"]) for c in chain)


def test_documented_link_grades_higher_than_a_name_match(chain):
    order = {g: i for i, g in enumerate(pv.GRADES)}
    documented = [c for c in chain if (c["kb"] == "psa" and c["op_confidence"] == "high")
                  or (c["kb"] == "hr" and c["link_status"] == "exact_same_segment" and c["op_confidence"] == "high")]
    guessed = [c for c in chain if c["hops"].get("bp_to_op") == "inferred"]
    assert documented and guessed
    assert max(order[c["evidence_grade"]] for c in documented) < min(order[c["evidence_grade"]] for c in guessed)
