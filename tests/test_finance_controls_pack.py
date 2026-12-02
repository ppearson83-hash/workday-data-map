"""ASM-017: the Finance controls pack in the check catalogue, with read paths from the Finance knowledge base."""
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKS = {r["check_id"]: r for r in csv.DictReader(open(ROOT / "kb/library/assessment/checks.csv", encoding="utf-8"))}
KB_OPS = {r["op_id"]: r for r in csv.DictReader(open(ROOT / "kb/snapshot/finance/apis/operations.csv", encoding="utf-8"))}
FIN = {k: v for k, v in CHECKS.items() if v["pack"] == "Finance"}
NEW = [f"FIN-{n:02d}" for n in range(7, 17)]


def vals(cell):
    return [x.strip() for x in (cell or "").split("|") if x.strip()]


def test_at_least_eight_new_finance_checks_with_threshold_and_basis():
    assert len(NEW) >= 8 and all(k in FIN for k in NEW)
    for k in NEW:
        c = FIN[k]
        assert c["threshold"].strip() and c["threshold_basis"].strip() and c["insight"].endswith("?"), k
        assert re.match(r"(Benchmark|Regulation|Framework|Practice|Heuristic)\b", c["threshold_basis"]), k


def test_every_read_source_is_a_kb_get_operation_or_a_named_report():
    for k, c in FIN.items():
        ops = vals(c["op_ids"])
        for op in ops:
            if k in NEW or k in ("FIN-03", "FIN-04", "FIN-05"):
                assert op in KB_OPS, f"{k}: {op} is not an op_id in the Finance KB"
                assert KB_OPS[op]["kind"] == "get" and KB_OPS[op]["read_only"] == "True", f"{k}: {op} is not a read"
        reports = [s for s in vals(c["data_sources"]) if s.startswith("report:")]
        assert ops or reports or vals(c["data_sources"]), f"{k} names no read source"
        # a read_source in words that is not an operation must be backed by a report data source
        words = [w.strip() for w in c["read_source"].split(";") if w.strip()]
        loose = [w for w in words if w not in KB_OPS and not re.match(r"(WQL|financial_management|Financial_Management)", w)]
        if k in NEW and loose:
            assert reports, f"{k}: {loose} is not an operation, so it needs a report: data source"


def test_fin_03_04_05_are_corrected_from_the_finance_kb():
    for k in ("FIN-03", "FIN-04", "FIN-05"):
        c = FIN[k]
        assert "not in catalog" not in c["data_needed"].lower() or "KG-" in c["not_in_catalog"], k
        assert vals(c["op_ids"]) and all(o in KB_OPS for o in vals(c["op_ids"])), k
    assert "Financial_Management.Get_Ledger_Year_and_Ledger_Periods" in FIN["FIN-03"]["op_ids"]
    assert FIN["FIN-03"]["map_support_stated"] == "partial"
    assert "Financial_Management.Get_Reconciling_Items" in FIN["FIN-05"]["op_ids"]


def test_each_finance_check_says_what_history_it_needs():
    for k, c in FIN.items():
        assert c["history_needed"] in {"setup_only", "transactions", "event_history"}, k


def test_the_benchmark_basis_copy_matches_the_catalogue():
    basis = {r["check_id"]: r for r in csv.DictReader(open(ROOT / "assessment/benchmarks/catalogue_basis.csv", encoding="utf-8"))}
    assert set(basis) == set(CHECKS)
    for k, r in basis.items():
        assert (r["threshold"], r["threshold_basis"]) == (CHECKS[k]["threshold"], CHECKS[k]["threshold_basis"]), k
