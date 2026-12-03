"""ASM-028: scenarios and rerun differences drawn as charts, each with why it matters and what to do."""
import json, pathlib, re, subprocess, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "scenarios"))
import page  # noqa: E402

SAMPLE = ROOT / "assessment/sample/whatif.html"


@pytest.fixture(scope="module")
def built():
    runs, diff = page.sample()
    return runs, diff, page.render(runs, diff, sample=True)


def test_the_committed_sample_is_current(built):
    assert SAMPLE.read_text() == built[2], "rerun: python3 assessment/scenarios/page.py --sample > assessment/sample/whatif.html"


def test_the_page_shows_all_four_views(built):
    html = built[2]
    for title in ("Teams below a span of 6, by layer", "Yearly cost of lifting everyone to the floor, by grade",
                  "Headline median pay gap, before and after", "What changed between"):
        assert title in html, title
    for state in ("New 2", "Resolved 2", "Withheld 9"):
        assert state in html, state


def test_every_chart_says_why_it_matters_and_what_to_do(built):
    html = built[2]
    charts = html.count('<figure class="ds-chart')
    assert charts >= 7
    figures = re.findall(r'<figure class="ds-chart.*?</figure>', html, flags=re.S)
    assert len(figures) == charts
    for f in figures:
        assert "ds-chart__takeaway" in f, f[:200]
        assert "Why it matters" in f or "WHY IT MATTERS" in f.upper(), f[:200]
        assert "What to do" in f or "WHAT TO DO" in f.upper(), f[:200]


def test_a_chart_or_card_without_its_insight_is_refused():
    with pytest.raises(page.MissingInsight):
        page.chart("t", "s", "takeaway", "", "do this", "<svg/>")
    with pytest.raises(page.MissingInsight):
        page.chart("t", "s", "", "why", "do this", "<svg/>")
    with pytest.raises(page.MissingInsight):
        page.insight("warning", "t", "found", "why", "")


def test_no_worker_manager_or_check_id_reaches_the_page(built):
    import synthetic
    rows, _ = synthetic.build()
    text = re.sub(r"<style>.*?</style>|<script>.*?</script>", "", built[2], flags=re.S)
    for r in rows:
        assert re.search(rf"\b{re.escape(r['id'])}\b", text) is None, r["id"]
    assert "ASM-" not in text and "SCN-" not in text


def test_a_customer_page_says_it_is_private_and_the_cli_draws_files(tmp_path, built):
    runs, diff, _ = built
    paths = []
    for i, r in enumerate(runs):
        p = tmp_path / f"s{i}.json"
        p.write_text(json.dumps(r))
        paths += ["--scenario", str(p)]
    d = tmp_path / "d.json"
    d.write_text(json.dumps(diff))
    out = subprocess.run([sys.executable, str(ROOT / "assessment/scenarios/page.py"), *paths, "--diff", str(d)],
                         capture_output=True, text=True, check=True).stdout
    assert "keep it in the private store" in out and "Synthetic sample tenant" not in out
    r = subprocess.run([sys.executable, str(ROOT / "assessment/scenarios/page.py")], capture_output=True, text=True)
    assert r.returncode != 0


def _range(**budget):
    return {"scenario": "range", "low": 0.9, "high": 1.1, "baseline": {"metric": 0.07}, "scenario_finding": {"metric": 0.13, "population": 40},
            "by_grade": [{"grade": "Band 7 Senior", "n": 20, "below_floor": 6, "above_ceiling": 2, "cost_to_floor": 30000},
                         {"grade": "Band 8", "n": 20, "below_floor": 5, "above_ceiling": 1, "cost_to_floor": 20000}],
            "budget": budget}


def test_a_held_range_total_holds_its_grade_costs_too():
    html = page.render([_range(note="the total is held back", grades_held_back=2)])
    assert "Yearly cost of lifting everyone" not in html and "30,000" not in html and "20,000" not in html
    assert "held back held back" not in html


def test_the_range_names_the_whole_grade_and_the_held_grades():
    html = page.render([_range(cost_to_floor=50000, share_of_base_pay_bill=0.01, grades_held_back=1)])
    assert "grade Band 7 Senior carries the most" in html and "1 grade held back" in html


def test_remediation_without_a_budget_does_not_claim_an_after_gap():
    s = {"scenario": "remediation", "target_gap": 0.02, "headline_median_gap": {"before": 0.06, "after": 0.06},
         "categories_adjusted": 2, "categories_not_assessed": 0, "min_cohort": 5, "categories_held_back": 2,
         "by_category": [{"category": "G1 / X", "n": 12, "women_raised": None, "cost": None}], "note": "held back"}
    html = page.render([s])
    assert "not modelled" in html and "to +6.0%" not in html and "+6.0%" in html and "pts" not in html


def test_rerun_takeaway_lists_moves_by_direction(built):
    assert "towards risk, managers with narrow spans (+4.5 pts), managers with wide spans (+1)" in built[2]
