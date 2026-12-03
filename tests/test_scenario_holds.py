"""ASM-030: scenario outputs hold back small counts, and the parts a shown or held total would give away."""
import json, pathlib, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
for p in ("assessment", "assessment/scenarios", "assessment/guard"):
    sys.path.insert(0, str(ROOT / p))
import engine, guard, scenario, synthetic  # noqa: E402

ROWS, _ = synthetic.build()
K = engine.MIN_COHORT
FP = "b" * 64


def _row(i, **k):
    base = dict(id=f"X{i}", manager=None, org="O", mlevel=8, profile="P", family="F1", is_manager=0, grade="G1",
                grade_profile="GP", compa_ratio=1.0, penetration=0.5, base_pay=50000, fte=1, gender="M",
                hire_date="2019-01-01", location="L", rating=3)
    base.update(k)
    return base


COUNTS = {"span": ("below_on_line_span", "lifted_by_project_span", "below_target"), "range": ("below_floor", "above_ceiling")}


def _outputs():
    for t in range(3, 11):
        yield scenario.span(ROWS, t)
    for lo, hi in ((0.8, 1.2), (0.85, 1.15), (0.9, 1.1), (0.95, 1.05)):
        yield scenario.pay_range(ROWS, lo, hi)


def test_no_count_of_one_to_four_is_shown():
    for s in _outputs():
        rows = s.get("by_layer") or s.get("by_grade")
        for d in rows:
            for c in COUNTS[s["scenario"]]:
                assert d[c] is None or d[c] == 0 or d[c] >= K, (s["scenario"], c, d[c])


def test_what_is_held_never_adds_up_to_fewer_than_k_under_a_shown_total():
    for s in _outputs():
        f = s["scenario_finding"]
        if f.get("metric") is None:
            continue
        total = round(f["metric"] * f["population"])
        rows = s.get("by_layer") or s.get("by_grade")
        parts = ("below_target",) if s["scenario"] == "span" else ("below_floor", "above_ceiling")
        shown = sum(d[c] for d in rows for c in parts if d[c] is not None)
        held = any(d[c] is None for d in rows for c in parts) or sum(d["n"] for d in rows) < f["population"]
        if held:
            assert total - shown >= K or not any(d[c] is not None for d in rows for c in parts), (s["scenario"], total, shown)


def test_one_suppressed_grade_cannot_be_found_by_subtraction():
    rows = ([_row(i, grade="G1", compa_ratio=0.7 if i < 6 else 1.0) for i in range(20)]
            + [_row(100 + i, grade="G2", compa_ratio=1.0) for i in range(8)]     # held with G3 (secondary suppression)
            + [_row(150 + i, grade="G4", compa_ratio=1.0) for i in range(20)]
            + [_row(200 + i, grade="G3", compa_ratio=0.7 if i < 2 else 1.0) for i in range(3)])   # 3 people: suppressed
    s = scenario.pay_range(rows, 0.9, 1.1)
    by = {d["grade"]: d for d in s["by_grade"]}
    assert "G3" not in by and "G2" not in by and by["G1"]["below_floor"] is None, "G1's 6 is held so G3's 2 cannot be read"
    total = round(s["scenario_finding"]["metric"] * s["scenario_finding"]["population"])
    shown = sum(d[c] or 0 for d in by.values() for c in ("below_floor", "above_ceiling"))
    assert total - shown >= K, "G3's two below the floor are not the difference"
    assert any(e["reason"].startswith("secondary hold") for e in s["suppression_log"])


class _HoldTotals:
    """A guard that holds back only the totals, as a real one does when a total moved by fewer than k people."""
    k = K

    def lock(self):
        import contextlib
        return contextlib.nullcontext()

    def screen(self, cells):
        return {c for c in cells if c.endswith(".total")}

    def record(self, *a):
        pass


def test_a_held_total_holds_its_parts():
    rows = [_row(i, grade=f"G{i % 2}", compa_ratio=0.8) for i in range(20)] + [_row(100 + i, grade=f"G{i % 2}") for i in range(20)]
    assert all(d["cost_to_floor"] for d in scenario.pay_range(rows, 0.9, 1.1)["by_grade"])
    s = scenario.pay_range(rows, 0.9, 1.1, guard=_HoldTotals())
    assert "cost_to_floor" not in s["budget"] and all(d["cost_to_floor"] is None for d in s["by_grade"])
    r = scenario.remediation(ROWS, 0.0, guard=_HoldTotals())
    assert "budget" not in r and all(d["cost"] is None and d["women_raised"] is None for d in r["by_category"])
    assert r["headline_median_gap"]["after"] == r["headline_median_gap"]["before"]


def test_markdown_says_held_back_never_none():
    for s in _outputs():
        md = scenario.render_md(s)
        assert "None" not in md
