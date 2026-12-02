"""MAP-006: the knowledge base reconciliation report."""
import csv
from pathlib import Path

from kb import reconcile

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "kb" / "reports"
SNAP = ROOT / "kb" / "snapshot"


def load():
    with open(REPORTS / "reconcile.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def ids(kb, rel, col):
    with open(SNAP / kb / rel, newline="", encoding="utf-8") as f:
        return {r[col] for r in csv.DictReader(f)}


def test_rerun_is_byte_identical(tmp_path):
    reconcile.main(["--report-dir", str(tmp_path)])
    for name in ("reconcile.csv", "reconcile.md"):
        assert (tmp_path / name).read_bytes() == (REPORTS / name).read_bytes(), f"{name} is stale: run python -m kb.reconcile"


def test_every_table_in_two_kbs_is_listed_side_by_side():
    hr = ids("hr", "data/hr_tables.csv", "table")
    psa = ids("psa", "data_model/tables.csv", "table_id")
    fin = ids("finance", "data_model/tables.csv", "table_id")
    rows = [r for r in load() if r["base_type"] == "table_area"]
    got = lambda a, b: {r["key"] for r in rows if (r["kb_a"], r["kb_b"]) == (a, b)}
    assert got("hr", "psa") == hr & psa
    assert got("hr", "finance") == hr & fin
    assert got("psa", "finance") == psa & fin
    assert all(r["value_a"] and r["value_b"] for r in rows)


def test_rows_carry_type_both_values_sources_and_files():
    rows = load()
    assert rows
    for r in rows:
        assert r["type"] in reconcile.TYPES and r["base_type"] in reconcile.TYPES[:-1]
        assert r["status"] in ("conflict", "overlap")
        assert r["kb_a"] != r["kb_b"]
        for side in ("a", "b"):
            kb, rel = r[f"file_{side}"].split("/", 1)
            assert kb == r[f"kb_{side}"] and (SNAP / kb / rel).exists(), r[f"file_{side}"]
            assert r[f"source_{side}"] in ("catalog", "public_api_directory", "tenant", "workday_docs", "inferred")
        assert r["proposed_resolution"] == ""
        assert int(r["inbound_links"]) >= 0


def test_tenant_values_are_withheld_and_typed():
    for r in load():
        for side in ("a", "b"):
            if r[f"source_{side}"] == "tenant":
                assert r[f"value_{side}"] == reconcile.WITHHELD
        if r["status"] == "conflict" and {r["source_a"], r["source_b"]} == {"tenant", "inferred"}:
            assert r["type"] == "tenant_vs_inferred"
        if r["type"] == "tenant_vs_inferred":
            assert "finance" in (r["kb_a"], r["kb_b"])


def test_summary_states_totals_and_five_top_conflicts():
    md = (REPORTS / "reconcile.md").read_text()
    rows = [r for r in load() if r["status"] == "conflict"]
    for t in reconcile.TYPES:
        n = sum(r["type"] == t for r in rows)
        assert f"| {t} | {n} |" in md
    top = md.split("## Five highest-impact conflicts")[1]
    assert sum(1 for line in top.splitlines() if line.startswith("| ") and line[2].isdigit()) == 5


def test_placeholders_are_not_groups_and_group_kind_rows_are_unique():
    import csv
    rows = list(csv.DictReader(open(ROOT / "kb/reports/reconcile.csv", newline="", encoding="utf-8")))
    assert not any("Functional partner role for" in (r["value_a"] + r["value_b"]) for r in rows)
    keys = [(r["type"], r["key"], r["aspect"], r["kb_a"], r["kb_b"]) for r in rows]
    assert len(keys) == len(set(keys))
