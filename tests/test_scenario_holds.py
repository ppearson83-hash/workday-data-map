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

    def ever_held(self):
        return set()

    def published_before(self, family, ids):
        return False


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


def _grade(prefix, grade, n, **at):
    """n people in a grade; at maps a compa-ratio to how many of them sit at it (the rest at 1.0)."""
    out, i = [], 0
    for cr, m in at.items():
        out += [_row(f"{prefix}{i + j}", grade=grade, compa_ratio=float(cr.replace("_", "."))) for j in range(m)]
        i += m
    return out + [_row(f"{prefix}{i + j}", grade=grade) for j in range(n - i)]


def test_held_small_parts_are_not_pinned_by_the_total():
    """Security review H1: 4 below in G1 and 4 above in G2 are held; G3's 10 shown and a total of 18 would pin both."""
    rows = _grade("a", "G1", 10, **{"0_8": 4}) + _grade("b", "G2", 10, **{"1_2": 4}) + _grade("c", "G3", 20, **{"0_8": 10})
    s = scenario.pay_range(rows, 0.9, 1.1)
    by = {d["grade"]: d for d in s["by_grade"]}
    assert by["G1"]["below_floor"] is None and by["G2"]["above_ceiling"] is None
    assert by["G3"]["below_floor"] is None or s["scenario_finding"].get("metric") is None


def test_a_second_run_cannot_undo_a_secondary_hold(tmp_path):
    """Security review H2: what one run held stays held when the next run's people for it changed."""
    rows = (_grade("a", "A", 10, **{"0_8": 3}) + _grade("b", "B", 20, **{"0_8": 10})
            + _grade("c", "C", 20, **{"1_2": 6, "1_12": 6}))
    log = guard.QueryLog(tmp_path / "s", FP)
    one = scenario.pay_range(rows, 0.85, 1.15, guard=log)
    two = scenario.pay_range(rows, 0.85, 1.10, guard=log)
    h1 = {(d["grade"], c) for d in one["by_grade"] for c in ("below_floor", "above_ceiling") if d[c] is None}
    h2 = {(d["grade"], c) for d in two["by_grade"] for c in ("below_floor", "above_ceiling") if d[c] is None}
    assert ("A", "below_floor") in h1 and ("A", "below_floor") in h2
    changed = {("C", "above_ceiling")}     # 6 more people above the lower ceiling: a different group
    assert (h1 & changed) <= h2, "a part held by the first run stays held in the second"
    for run in (one, two):
        f = run["scenario_finding"]
        if f.get("metric") is not None:
            shown = {(d["grade"], c): d[c] for d in run["by_grade"] for c in ("below_floor", "above_ceiling") if d[c] is not None}
            assert round(f["metric"] * f["population"]) - sum(shown.values()) != 3, "A's 3 is never the difference"


def test_a_count_worked_out_within_a_row_is_held():
    """Security review M3: n 7 with 6 below and none above says 1 is inside the range."""
    rows = _grade("a", "G1", 7, **{"0_8": 6}) + _grade("b", "G2", 30, **{"0_8": 10, "1_2": 10})
    s = scenario.pay_range(rows, 0.9, 1.1)
    g1 = next(d for d in s["by_grade"] if d["grade"] == "G1")
    assert g1["below_floor"] is None and g1["above_ceiling"] is None
    everyone = _grade("a", "G1", 6, **{"0_8": 6}) + _grade("b", "G2", 30, **{"0_8": 10, "1_2": 10})
    g1 = next(d for d in scenario.pay_range(everyone, 0.9, 1.1)["by_grade"] if d["grade"] == "G1")
    assert g1["below_floor"] is None, "everyone in a grade below the floor is said of each of them"


def _inside_ranges(s):
    """A reader's brute force: every held part is 0..n, each row's parts fit in n, and the parts add up to the total.
    Returns each row's possible inside-the-range counts."""
    import itertools
    f = s["scenario_finding"]
    rows = s["by_grade"]
    total = round(f["metric"] * f["population"])
    hidden = f["population"] - sum(d["n"] for d in rows)
    opts = []
    for d in rows:
        b = [d["below_floor"]] if d["below_floor"] is not None else range(d["n"] + 1)
        a = [d["above_ceiling"]] if d["above_ceiling"] is not None else range(d["n"] + 1)
        opts.append(sorted({x + y for x in b for y in a if x + y <= d["n"]}))
    out = [set() for _ in rows]
    for combo in itertools.product(*opts):
        rest = total - sum(combo)
        if 0 <= rest <= hidden:
            for i, o in enumerate(combo):
                out[i].add(rows[i]["n"] - o)
    return out


def test_the_row_limit_cannot_narrow_an_implied_count():
    """Security review P3: G1 n=7 (6 below), G2 n=6 (all below), G3 shown 0/0, total 12 left inside at most 1."""
    rows = _grade("a", "G1", 7, **{"0_8": 6}) + _grade("b", "G2", 6, **{"0_8": 6}) + _grade("c", "G3", 20)
    s = scenario.pay_range(rows, 0.9, 1.1)
    if s["scenario_finding"].get("metric") is None:
        return
    for d, inside in zip(s["by_grade"], _inside_ranges(s)):
        if d["below_floor"] is None or d["above_ceiling"] is None:
            assert max(inside) - min(inside) >= K - 1, (d["grade"], sorted(inside))


def test_no_held_row_on_the_sample_tenant_is_narrowed():
    for lo, hi in ((0.8, 1.2), (0.85, 1.15), (0.9, 1.1), (0.95, 1.05)):
        s = scenario.pay_range(ROWS, lo, hi)
        if s["scenario_finding"].get("metric") is None:
            continue
        for d, inside in zip(s["by_grade"], _inside_ranges(s)):
            if d["below_floor"] is None or d["above_ceiling"] is None:
                assert max(inside) - min(inside) >= K - 1, (lo, hi, d["grade"], sorted(inside))


def _reader(s):
    """A reader who knows the total, the shown parts, each held part is 0..n, and a row's parts fit in its n.
    For each row with a hold: the possible below, above and inside counts."""
    f = s["scenario_finding"]
    rows = s["by_grade"]
    total = round(f["metric"] * f["population"])
    hidden = f["population"] - sum(d["n"] for d in rows)
    pairs = []
    for d in rows:
        b = [d["below_floor"]] if d["below_floor"] is not None else range(d["n"] + 1)
        a = [d["above_ceiling"]] if d["above_ceiling"] is not None else range(d["n"] + 1)
        pairs.append([(x, y) for x in b for y in a if x + y <= d["n"]])
    sums = [{x + y for x, y in p} for p in pairs]
    out = []
    for i, d in enumerate(rows):
        reach = set(range(hidden + 1))
        for j, sj in enumerate(sums):
            if j != i:
                reach = {r + v for r in reach for v in sj if r + v <= total}
        ok = [(x, y) for x, y in pairs[i] if total - x - y in reach]
        out.append((d, {x for x, _ in ok}, {y for _, y in ok}, {d["n"] - x - y for x, y in ok}))
    return out


def test_random_small_tenants_never_narrow_a_held_row():
    """Security review: random tenants of 3 grades of 5 to 9 people at 0.90 to 1.10."""
    import random
    rnd = random.Random(30)
    for t in range(150):
        rows = []
        for g in range(3):
            for i in range(rnd.randint(5, 9)):
                rows.append(_row(f"t{t}g{g}p{i}", grade=f"G{g}", compa_ratio=rnd.choice([0.8, 1.0, 1.0, 1.2])))
        s = scenario.pay_range(rows, 0.9, 1.1)
        if s["scenario_finding"].get("metric") is None:
            continue
        for d, below, above, inside in _reader(s):
            if d["below_floor"] is not None and d["above_ceiling"] is not None:
                continue
            full = set(range(d["n"] + 1))
            for name, got in (("below", below), ("above", above), ("inside", inside)):
                if (name == "below" and d["below_floor"] is not None) or (name == "above" and d["above_ceiling"] is not None):
                    continue
                assert got == full or max(got) - min(got) >= K - 1, (t, d["grade"], name, sorted(got))
