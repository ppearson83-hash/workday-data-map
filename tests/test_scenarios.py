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
    m = [scenario.span(ROWS, t)["scenario_finding"]["metric"] for t in (3, 5, 8)]
    assert m[0] <= m[1] <= m[2] and m[0] < m[2]
    s = scenario.span(ROWS, 5)
    assert s["baseline"]["id"] == "ASM-ORG-01" and s["scenario_finding"]["id"] == "SCN-SPAN"
    with pytest.raises(ValueError):
        scenario.span(ROWS, 1)


def test_span_honours_project_span_and_annotations():
    s = scenario.span(ROWS, 8)
    assert s["project_span_in_extract"] and s["note"] is None
    lifted = sum(d["lifted_by_project_span"] or 0 for d in s["by_layer"])
    assert lifted > 0
    for d in s["by_layer"]:
        assert d["below_target"] <= d["below_on_line_span"] - (d["lifted_by_project_span"] or 0)
    # annotate the managers below the target: they are kept and the metric falls
    managers = [r for r in engine.derive(engine.normalise(ROWS)) if 0 < (r.get("span") or 0) < 8]
    anns = [{"team": r["id"], "kind": "player_coach", "reason": "Leads client delivery as well as the team",
             "author": "HR Partner", "date": "2026-11-20"} for r in managers]
    t = scenario.span(ROWS, 8, annotations=anns)
    assert t["annotated_teams"] > 0
    assert t["scenario_finding"]["metric"] < s["scenario_finding"]["metric"]


def test_scenarios_are_organisation_level_with_no_ids_or_roles():
    for s in (scenario.span(ROWS, 5), scenario.pay_range(ROWS, 0.95, 1.05), scenario.remediation(ROWS, 0.02)):
        _no_people(s)
        assert "evidence" not in json.dumps(s)
    md = scenario.render_md(scenario.span(ROWS, 5))
    assert md.index("## Key insights") < md.index("| Layer")
    assert "never names a team, a manager or a role" in md


def test_range_recomputes_and_holds_back_small_costs():
    wide, narrow = scenario.pay_range(ROWS, 0.8, 1.2), scenario.pay_range(ROWS, 0.95, 1.05)
    assert narrow["scenario_finding"]["metric"] > wide["scenario_finding"]["metric"]
    for d in narrow["by_grade"]:
        if d["below_floor"] == 0:
            assert d["cost_to_floor"] == 0
        elif d.get("cost_to_floor") is not None:
            assert d["below_floor"] >= engine.MIN_COHORT
    shown = sum(d["cost_to_floor"] or 0 for d in narrow["by_grade"])
    if "cost_to_floor" in narrow["budget"]:
        held = narrow["budget"]["people_below_floor"] - sum(d["below_floor"] for d in narrow["by_grade"] if d.get("cost_to_floor"))
        assert held == 0 or held >= engine.MIN_COHORT  # total minus shown never isolates a small group
    assert shown <= narrow["budget"].get("cost_to_floor", shown)
    with pytest.raises(ValueError):
        scenario.pay_range(ROWS, 1.1, 1.2)


def test_the_complement_never_isolates_a_small_group():
    log = []
    rows = [{"n": 3, "cost": None}, {"n": 6, "cost": 100}, {"n": 9, "cost": 200}]
    assert scenario._complement(rows, "n", "cost", 18, 5, log, "T")
    assert rows[1]["cost"] is None and rows[2]["cost"] == 200 and log
    rows = [{"n": 3, "cost": None}, {"n": 6, "cost": 100}]
    assert not scenario._complement(rows, "n", "cost", 10, 5, [], "T") or rows[1]["cost"] is None
    # a group the engine suppressed whole (absent from the rows) still counts as held back
    rows = [{"n": 6, "cost": 100}, {"n": 7, "cost": 200}]
    assert scenario._complement(rows, "n", "cost", 15, 5, [], "T")
    assert rows[0]["cost"] is None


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


def test_remediation_hides_small_counts_and_budgets():
    s = scenario.remediation(_gap_rows(12, 0.1), 0.02, min_cohort=7)  # 6 women: under the cohort
    assert s["categories_adjusted"] == 0 and s["categories_not_assessed"] == 1 and "budget" not in s
    rows = _gap_rows(12, 0.1)
    for r in rows:
        if r["gender"] == "F" and r["id"] not in ("W1", "W3"):
            r["base_pay"] = 49500  # only two women sit below the line
    s = scenario.remediation(rows, 0.02)
    assert all(c["women_raised"] is None and c.get("cost") is None for c in s["by_category"])
    assert "budget" not in s and "fewer than 5" in scenario.render_md(s)


def test_the_cli_writes_markdown_and_json(tmp_path, capsys):
    path = tmp_path / "x.tsv"
    with open(path, "w") as f:
        f.write("\t".join(engine.SCHEMA) + "\n")
        for r in ROWS:
            f.write("\t".join("" if r.get(k) is None else str(r[k]) for k in engine.SCHEMA) + "\n")
    scenario.main([str(path), "range", "0.9", "1.1"])
    assert "# Scenario: a 0.90-1.10 compa-ratio range" in capsys.readouterr().out
    scenario.main([str(path), "span", "6", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["target_span"] == 6
