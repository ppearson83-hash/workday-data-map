"""ASM-022: each people-side finding priced as a yearly range, with a stay, fix or leave verdict."""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "assessment"))
sys.path.insert(0, str(ROOT / "assessment" / "pricing"))
import engine, synthetic  # noqa: E402
import price  # noqa: E402

PACK = json.load(open(ROOT / "assessment" / "packs" / "people.json"))
LIB = json.load(open(ROOT / "assessment" / "pricing" / "library.json"))


@pytest.fixture(scope="module")
def run():
    rows = synthetic.build()[0]
    results = engine.run_pack(PACK, rows, "2026-12-01", salt="fixed")
    return results, rows


@pytest.fixture(scope="module")
def doc(run):
    return price.build(*run)


def test_every_people_check_has_a_library_entry():
    for c in PACK["checks"]:
        e = LIB["entries"][c["id"]]
        assert e["verdict"] in price.VERDICTS
        assert (e["formula"] in price.FORMULAS and e["rule"] and e["basis"]) if e.get("formula") else e["not_priced"]


def test_every_finding_has_a_verdict_and_a_price_or_a_reason(doc, run):
    shown = {r["id"] for r in run[0]["results"] if r["status"] in ("red", "amber")}
    assert {f["finding"] for f in doc["findings"]} == shown and shown
    for f in doc["findings"]:
        assert f["verdict"] in price.VERDICTS and f["verdict_label"]
        if f["priced"]:
            assert 0 <= f["low"] <= f["high"] and f["formula"] and f["inputs"] and f["rule"]
        else:
            assert f["not_priced"]
    assert any(f["priced"] for f in doc["findings"])


def test_heuristic_or_ill_fitting_estimates_are_shown_but_left_out(doc):
    r = doc["rollup"]
    inc = [f for f in doc["findings"] if f["priced"] and f["in_total"]]
    exc = [f for f in doc["findings"] if f["priced"] and not f["in_total"]]
    assert exc, "the synthetic organisation (134) is below the pay transparency population, so PE-02 is left out"
    assert all(f["excluded_because"] for f in exc)
    assert r["staying_low"] + r["fixing_low"] == sum(f["low"] for f in inc)
    assert r["staying_high"] + r["fixing_high"] == sum(f["high"] for f in inc)
    for f in inc + exc:
        assert f["low"] == f["staying_low"] + f["fixing_low"] and f["high"] == f["staying_high"] + f["fixing_high"]
    assert r["excluded_high"] == sum(f["high"] for f in exc) and r["excluded_findings"] == len(exc)
    assert "left out of those totals" in price.markdown(doc)


def test_heuristic_pricing_rule_is_left_out(run):
    results, rows = run
    res = copy.deepcopy(results)
    for r in res["results"]:
        if r["id"] == "ASM-ORG-01":
            r["status"] = "red"
    lib = copy.deepcopy(LIB)
    lib["entries"]["ASM-ORG-01"]["params"]["span_max"] = 50     # all managers, enough to price
    f = next(f for f in price.build(res, rows, lib)["findings"] if f["finding"] == "ASM-ORG-01")
    assert f["priced"] and not f["in_total"] and "heuristic" in f["excluded_because"]


def test_leave_needs_evidence_or_defaults_to_fix(run):
    results, rows = run
    lib = copy.deepcopy(LIB)
    lib["entries"]["ASM-RW-02"]["verdict"] = "leave"
    f = next(f for f in price.build(results, rows, lib)["findings"] if f["finding"] == "ASM-RW-02")
    assert f["verdict"] == "fix_config" and "without evidence" in f["verdict_note"]
    lib["entries"]["ASM-RW-02"]["verdict_evidence"] = ["Workday cannot hold more than one range per grade profile (test)"]
    d = price.build(results, rows, lib)
    f = next(f for f in d["findings"] if f["finding"] == "ASM-RW-02")
    assert f["verdict"] == "leave" and f["verdict_evidence"]
    assert d["rollup"]["leave_recovers_high"] == f["staying_high"]      # leaving stops the staying cost, not the pay lift
    lib["entries"]["ASM-RW-02"]["verdict_evidence"] = [""]
    f = next(f for f in price.build(results, rows, lib)["findings"] if f["finding"] == "ASM-RW-02")
    assert f["verdict"] == "fix_config"


def test_no_estimate_is_posts_or_people_to_remove(doc):
    text = re.sub(r"(No figure is a count of|No entry may express a saving as) posts or people to remove", "",
                  json.dumps(doc) + price.markdown(doc) + price.html_page(doc) + json.dumps(LIB))   # the stated rule itself
    assert not re.search(r"\b(posts?|roles?|heads?|headcount|people|FTEs?|jobs?) (to|you could) (remove|cut|eliminate|lose)\b"
                         r"|\bredundanc|\bdismiss|\blay ?offs?\b|\bheadcount reduction", text, re.I)
    for f in doc["findings"]:
        assert not any(re.search(r"remove|cut|reduc", k) for k in f.get("inputs", {}))


def test_rerun_gives_the_same_figures(run):
    a = price.build(*run)
    results2 = engine.run_pack(PACK, synthetic.build()[0], "2026-12-01", salt="other")
    b = price.build(results2, synthetic.build()[0])
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_inputs_are_group_sums_over_a_cohort(doc):
    counts = 0
    for f in doc["findings"]:
        for k, v in f.get("inputs", {}).items():
            if k.endswith("_people") or k in ("managers", "people_to_lift", "peers_to_lift", "lower_paid_people"):
                assert v >= price.MIN_COHORT, (f["finding"], k)      # every pay sum covers a cohort, never one person
                counts += 1
    assert counts


def test_small_groups_are_not_priced(run):
    results, rows = run
    f = next(f for f in price.build(results, rows)["findings"] if f["finding"] == "ASM-ORG-02")
    assert not f["priced"] and "Fewer than 5 people" in f["not_priced"]


def test_range_solved_from_compa_and_penetration():
    import sqlite3
    db = engine.load(engine.derive(engine.normalise([
        dict(id=f"W{i}", manager="", org="A", mlevel=5, profile="P", family="F", is_manager=0, grade="G", grade_profile="GP",
             compa_ratio=c, penetration=p, base_pay=pay, fte=1.0, gender="F", hire_date="2020-01-01", location="L", rating=3)
        # range 80-120 around a 100 midpoint: pay 70 is penetration -0.25, pay 130 is 1.25
        for i, (c, p, pay) in enumerate([(0.7, -0.25, 70.0)] * 5 + [(1.3, 1.25, 130.0)] * 5)])))
    out = price.range_shortfall(db, {}, {})
    assert out["inputs"] == {"lift_people": 5, "lift_pay_total": 50, "above_people": 5, "above_pay_total": 50}
    assert isinstance(db, sqlite3.Connection)


def test_pay_definition_follows_the_owner_decision(doc):
    assert "hr#3" in doc["pay_definition"] and "lower bound" in doc["pay_definition"]


def test_html_page_fits_and_escapes(doc):
    page = price.html_page(doc)
    assert page.startswith("<!doctype html>") and "Staying as you are costs a year" in page and "<script>alert" not in page


def _worker(i, **k):
    base = dict(id=f"W{i:03d}", manager="", org="A", mlevel=5, profile="P", family="F", is_manager=0, grade="G",
                grade_profile="GP", compa_ratio=1.0, penetration=0.5, base_pay=50000.0, fte=1.0, gender="F",
                hire_date="2015-01-01", location="L", rating=3)
    return dict(base, **k)


def test_new_hire_median_needs_a_cohort_of_hires():
    rows = [_worker(i) for i in range(5)] + [_worker(9, base_pay=61234.0, hire_date="2026-01-01")]
    db = engine.load(engine.derive(engine.normalise(rows)))
    with pytest.raises(price.NotPriced, match="recent hires"):
        price.lift_to_new_hire_median(db, {"recent_years": 2}, {"_as_of": "2026-12-01"})


def test_overlapping_manager_groups_are_priced_disjoint():
    # 5 managers of one and 1 manager of two: with both findings shown, the narrow-span one prices managers of two only,
    # so the two published sums cannot be subtracted to isolate one manager's pay.
    rows, i = [], 0
    for m in range(6):
        rows.append(_worker(i, is_manager=1, base_pay=100000.0)); boss = rows[-1]["id"]; i += 1
        for _ in range(1 if m < 5 else 2):
            rows.append(_worker(i, manager=boss)); i += 1
    db = engine.load(engine.derive(engine.normalise(rows)))
    p = dict(LIB["entries"]["ASM-ORG-01"]["params"])
    with pytest.raises(price.NotPriced):
        price.manager_time_share(db, p, {"_shown": {"ASM-ORG-01", "ASM-ORG-02"}})
    assert price.manager_time_share(db, p, {"_shown": {"ASM-ORG-01"}})["inputs"]["managers"] == 6


def test_overlapping_findings_count_once(run):
    results, rows = run
    lib = copy.deepcopy(LIB)
    res = copy.deepcopy(results)
    # make RW-01 priceable by lowering its floor so some compa-ratios fall below it, and say it overlaps RW-02
    lib["entries"]["ASM-RW-01"]["params"]["floor"] = 1.05
    for r in res["results"]:
        if r["id"] == "ASM-RW-01":
            r["status"] = "amber"
    d = price.build(res, rows, lib)
    f = {x["finding"]: x for x in d["findings"]}
    assert f["ASM-RW-01"]["priced"] and not f["ASM-RW-01"]["in_total"] and "ASM-RW-02" in f["ASM-RW-01"]["excluded_because"]
    assert f["ASM-RW-02"]["in_total"]


def test_results_must_match_the_extract(run):
    results, rows = run
    with pytest.raises(ValueError, match="extract"):
        price.build(results, rows[:-1])
