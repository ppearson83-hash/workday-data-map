"""ASM-015: what-if scenarios recompute findings at organisation level, inside the privacy rules."""
import json, pathlib, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "scenarios"))
sys.path.insert(0, str(ROOT / "assessment"))
import scenario  # noqa: E402
import engine, synthetic  # noqa: E402

ROWS, _ = synthetic.build()
IDS = {r["id"] for r in ROWS}


def _no_people(s):
    text = json.dumps(s)
    leaked = [i for i in IDS if f'"{i}"' in text]
    assert not leaked, leaked[:3]
    assert "remove" not in scenario.render_md(s).lower()


def test_span_recomputes_when_the_target_changes():
    big = [dict(r, id=f"{r['id']}-{k}", manager=f"{r['manager']}-{k}" if r.get("manager") else None, combined_span=None)
           for k in range(4) for r in ROWS]      # four times over: the small tenant's totals are held back (ASM-030)
    m = [scenario.span(big, t)["scenario_finding"]["metric"] for t in (3, 5, 8)]
    assert None not in m and m[0] <= m[1] <= m[2] and m[0] < m[2]
    s = scenario.span(ROWS, 5)
    assert s["baseline"]["id"] == "ASM-ORG-01" and s["scenario_finding"]["id"] == "SCN-SPAN"
    with pytest.raises(ValueError):
        scenario.span(ROWS, 1)


def _annotate(managers):
    return [{"team": r["id"], "kind": "player_coach", "reason": "Leads client delivery as well as the team",
             "author": "HR Partner", "date": "2026-11-20"} for r in managers]


DERIVED = engine.derive(engine.normalise(ROWS))


def test_scenario_findings_carry_no_status_from_the_old_thresholds():
    for s in (scenario.span(ROWS, 7), scenario.pay_range(ROWS, 0.9, 1.1)):
        assert "status" not in s["scenario_finding"] and "status" in s["baseline"]


def test_inputs_sit_on_a_coarse_grid():
    for bad in ((0.87, 1.1), (0.9, 1.13), (0.9, float("inf")), (float("nan"), 1.1)):
        with pytest.raises(ValueError):
            scenario.pay_range(ROWS, *bad)
    with pytest.raises(ValueError):
        scenario.remediation(ROWS, 0.025)
    with pytest.raises(ValueError):
        scenario.span(ROWS, True)


def test_costs_are_rounded_to_thousands():
    s = scenario.pay_range(ROWS, 0.95, 1.05)
    for d in s["by_grade"]:
        assert d["cost_to_floor"] is None or d["cost_to_floor"] % 1000 == 0
    assert s["budget"].get("cost_to_floor", 0) % 1000 == 0


def test_scenarios_are_organisation_level_with_no_ids_or_roles():
    for s in (scenario.span(ROWS, 5), scenario.pay_range(ROWS, 0.95, 1.05), scenario.remediation(ROWS, 0.02)):
        _no_people(s)
        assert "evidence" not in json.dumps(s)
    md = scenario.render_md(scenario.span(ROWS, 5))
    assert md.index("## Key insights") < md.index("| Layer")
    assert "never names a team, a manager or a role" in md


def _gap_rows(n=12, gap=0.1):
    rows = []
    for i in range(n):
        f = i % 2
        rows.append(dict(id=f"W{i}", manager=None, org="O", mlevel=8, profile="P", family="F1", is_manager=0, grade="G1",
                         grade_profile="GP", compa_ratio=1.0, penetration=0.5, base_pay=50000 * ((1 - gap) if f else 1),
                         fte=1, gender="F" if f else "M", hire_date="2019-01-01", location="L", rating=3))
    return rows


def test_remediation_budget_meets_the_target_gap():
    rows = _gap_rows(12, 0.1)
    s = scenario.remediation(rows, 0.02)
    assert s["women_raised"] == 6 and s["budget"] == pytest.approx(6 * (0.98 * 50000 - 45000), abs=100)
    assert s["headline_median_gap"]["before"] == pytest.approx(0.1)
    assert s["headline_median_gap"]["after"] == pytest.approx(0.02)
    assert "women paid less" in scenario.render_md(s)


def _two_cats(n_a, n_b, women=8, men=8):
    """Two grades: n_a and n_b women in each sit 10% below the men."""
    rows = []
    for g, low in (("GA", n_a), ("GB", n_b)):
        for i in range(women + men):
            f = i < women
            pay = 45000 if f and i < low else 50000
            rows.append(dict(id=f"{g}{i}", manager=None, org="O", mlevel=8, profile="P", family="F1", is_manager=0, grade=g,
                             grade_profile="GP", compa_ratio=1.0, penetration=0.5, base_pay=pay, fte=1,
                             gender="F" if f else "M", hire_date="2019-01-01", location="L", rating=3))
    return rows


def test_remediation_hides_small_counts_and_budgets():
    s = scenario.remediation(_gap_rows(12, 0.1), 0.02, min_cohort=7)  # 6 women: under the cohort
    assert s["categories_adjusted"] == 0 and s["categories_not_assessed"] == 1 and "budget" not in s
    md = scenario.render_md(s)
    assert "fewer than 7 women or 7 men" in md


def test_the_total_count_never_isolates_a_small_category():
    s = scenario.remediation(_two_cats(5, 7), 0.02)  # medians below the line in both, 5 and 7 raised
    shown = [c for c in s["by_category"] if c["women_raised"] is not None]
    if s.get("women_raised") is not None:
        held = s["women_raised"] - sum(c["women_raised"] for c in shown)
        assert held == 0 or held >= engine.MIN_COHORT
    for c in s["by_category"]:
        assert (c["women_raised"] is None) == (c["cost"] is None)


def test_the_cli_writes_markdown_and_json(tmp_path, capsys):
    path = tmp_path / "x.tsv"
    with open(path, "w") as f:
        f.write("\t".join(engine.SCHEMA) + "\n")
        for r in ROWS:
            f.write("\t".join("" if r.get(k) is None else str(r[k]) for k in engine.SCHEMA) + "\n")
    g = ["--guard-store", str(tmp_path / "store")]
    scenario.main([str(path), "range", "0.9", "1.1"] + g)
    assert "# Scenario: a 0.90-1.10 compa-ratio range" in capsys.readouterr().out
    scenario.main([str(path), "span", "6", "--format", "json"] + g)
    assert json.loads(capsys.readouterr().out)["target_span"] == 6
    for bad in (["range", "0.9"], ["span", "6.5"], ["range", "0.9", "inf"], ["span", "6", "7"],
                ["range", "0.9", "1.1", "--annotations", "x.json"]):
        with pytest.raises(SystemExit):
            scenario.main([str(path)] + bad + g)
    with pytest.raises(SystemExit):  # the guard is not optional on the command line
        scenario.main([str(path), "range", "0.9", "1.1"])


def test_span_counts_project_span_and_annotations_never_change_a_figure():
    s = scenario.span(ROWS, 8)
    assert s["project_span_in_extract"] and s["note"] is None
    line_only = scenario.span([dict(r, project_span=None, combined_span=None) for r in ROWS], 8)
    assert line_only["scenario_finding"]["metric"] > s["scenario_finding"]["metric"], "project span lifts some teams"
    for d in s["by_layer"]:
        if None not in (d["below_target"], d["below_on_line_span"]):
            assert d["below_target"] <= d["below_on_line_span"] - (d["lifted_by_project_span"] or 0)
    below = [r for r in DERIVED if 0 < (r.get("span") or 0) < 8 and (r.get("project_span") or 0) < 8
             and (r.get("combined_span") or 0) < 8]
    for anns in (below[:1], below):  # one team or many: stepping the target cannot reveal where an annotated team sits
        for t in (6, 8, 10):
            a, p = scenario.span(ROWS, t, annotations=_annotate(anns)), scenario.span(ROWS, t)
            assert a["scenario_finding"] == p["scenario_finding"] and a["by_layer"] == p["by_layer"]
            assert a["annotations_given"] == len(anns)
    assert "never changes a figure" in scenario.render_md(scenario.span(ROWS, 8, annotations=_annotate(below[:1])))


def test_range_uses_the_rw01_population_and_costs_only_whole_grades():
    wide, narrow = scenario.pay_range(ROWS, 0.8, 1.2), scenario.pay_range(ROWS, 0.95, 1.05)
    assert wide["scenario_finding"]["metric"] == wide["baseline"]["metric"]  # same definition, same population
    assert wide["scenario_finding"]["population"] == wide["baseline"]["population"]
    assert narrow["scenario_finding"]["metric"] > wide["scenario_finding"]["metric"]
    shown = [d for d in narrow["by_grade"] if d["cost_to_floor"]]
    assert all(d["below_floor"] >= engine.MIN_COHORT for d in shown)
    assert narrow["budget"].get("cost_to_floor", 0) == pytest.approx(sum(d["cost_to_floor"] for d in shown), abs=1000)
    with pytest.raises(ValueError):
        scenario.pay_range(ROWS, 1.1, 1.2)


def test_unpriced_people_change_no_population_and_are_counted_from_k():
    plus = lambda n: [dict(r) for r in ROWS] + [dict(ROWS[-1], id=f"NP{i}", manager=None, compa_ratio=0.7, base_pay=None)
                                               for i in range(n)]
    one, six = scenario.pay_range(plus(1), 0.9, 1.1), scenario.pay_range(plus(6), 0.9, 1.1)
    assert one["scenario_finding"]["population"] == one["baseline"]["population"]
    assert "unpriced" not in one["budget"]
    assert "6 people have a compa-ratio but no usable base pay" in six["budget"]["unpriced"]


def test_held_back_categories_stay_out_of_every_total():
    for gapv in (0.02, 0.03, 0.05):
        s = scenario.remediation(_two_cats(3, 7), gapv)  # category GA raises 3 women, GB raises 7
        shown = [c for c in s["by_category"] if c["cost"] is not None]
        assert all(c["women_raised"] >= engine.MIN_COHORT for c in shown)
        assert s.get("women_raised") in (None, sum(c["women_raised"] for c in shown))
        assert s.get("budget", 0) == pytest.approx(sum(c["cost"] for c in shown), abs=1000)
        held = [c for c in s["by_category"] if c["cost"] is None]
        assert all(c["women_raised"] is None for c in held)
        assert s.get("categories_held_back", 0) == len(held)


def test_the_after_gap_moves_only_with_shown_categories():
    rows = _gap_rows(12, 0.4)
    assert scenario.remediation(rows, 0.02)["headline_median_gap"]["after"] < 0.4
    few = [dict(r) for r in rows]
    for r in few:
        if r["id"] in ("W1", "W3", "W5"):
            r["base_pay"] = 50000  # three women at the line, three far below it: three raised, held back
    t = scenario.remediation(few, 0.02)
    assert "budget" not in t and t["headline_median_gap"]["after"] == t["headline_median_gap"]["before"]
    assert "moves from" not in scenario.render_md(t)
