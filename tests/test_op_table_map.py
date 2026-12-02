"""MAP-005: the scored, sourced operation -> table map and its unmapped worklist."""
import csv
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SNAP = ROOT / "kb" / "snapshot"
M = pd.read_parquet(DATA / "op_table_map.parquet")
U = pd.read_parquet(DATA / "op_unmapped.parquet")
A = pd.read_parquet(DATA / "apis.parquet")


def rows(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def catalog_name(op_id):
    from kb import keys
    r = keys.Resolver(data_dir=DATA)
    return r.ops.get(r.op_key(op_id))


def test_every_operation_is_mapped_or_on_the_worklist_never_both():
    mapped, todo = set(M.name), set(U.name)
    assert len(A) == 3362
    assert not mapped & todo
    assert mapped | todo == set(A.name)
    assert U.name.is_unique


def test_one_row_per_link_and_origin_with_allowed_values():
    assert not M.duplicated(["name", "table_name", "access", "kb"]).any()
    assert M.access.isin(["read", "write"]).all()
    assert M.source.isin(["catalog", "public_api_directory", "tenant", "workday_docs", "inferred"]).all()
    assert (M.source != "tenant").all()
    assert M.confidence.isin(["high", "medium", "low"]).all()
    assert M.score.between(0, 1).all()
    tables = set(pd.read_parquet(DATA / "tables.parquet").table_name)
    assert set(M.table_name) <= tables


def test_curated_kb_links_appear_with_their_access_and_a_documented_source():
    from kb import keys
    res = keys.Resolver(data_dir=DATA)
    have = {(r.name, r.table_name, r.access): r.source for r in M.itertuples() if r.kb != "catalog"}
    for kb, path in (("psa", SNAP / "psa/apis/op_table_map.csv"), ("finance", SNAP / "finance/apis/op_table_map.csv")):
        for r in rows(path):
            name = res.ops[res.op_key(r["op_id"])]
            key = (name, r["table_id"], r["access"])
            assert key in have, f"{kb} link {key} missing"
            assert have[key] != "inferred"
    # HR: every exact process -> operation link whose process names tables shows up, with a documented source
    xwalk = {r["bp_id"] for r in rows(SNAP / "hr/data/crosswalk.csv") if r["facet"] == "data" and r["table"]}
    hr = M[M.kb == "hr"]
    for r in rows(SNAP / "hr/data/bp_op_links.csv"):
        if r["status"].startswith("exact") and r["bp_id"] in xwalk:
            name = res.ops[res.op_key(r["op_id"])]
            got = hr[hr.name == name]
            assert len(got), f"HR exact link {r['bp_id']} -> {r['op_id']} has no table rows"
            assert (got.source == "workday_docs").all()


def test_kb_links_replace_the_name_match_for_the_operations_they_cover():
    kb_ops = set(M[M.kb != "catalog"].name)
    assert not kb_ops & set(M[M.kb == "catalog"].name)


def test_apis_tables_agree_with_the_map():
    links = M.groupby("name").table_name.apply(lambda s: sorted(set(s))).to_dict()
    for r in A.itertuples():
        assert list(r.tables) == links.get(r.name, []), r.name
    assert set(A[A.tables.str.len() == 0].name) == set(U.name)


def test_hand_checked_sample_and_stated_precision():
    sample = rows(ROOT / "pipeline/review/op_table_inferred_sample.csv")
    assert len(sample) == 50
    assert all(r["correct"] in ("yes", "no") for r in sample)
    assert all(r["match_method"] in ("name_exact", "name_partial") for r in sample)
    precision = sum(r["correct"] == "yes" for r in sample) / len(sample)
    readme = (ROOT / "pipeline/README_op_table_map.md").read_text()
    assert f"{precision:.0%}" in readme, "README must state the measured precision of the sample"


def test_worklist_reasons_and_segment_counts_sum_to_total():
    assert U.reason.isin(["no_table_name", "weak_name_match"]).all()
    assert U.groupby("segment").size().sum() == len(U)
    weak = U[U.reason == "weak_name_match"]
    assert weak.candidate_table.notna().all()
