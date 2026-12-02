"""FIN-004 acceptance checks for the running-cost model."""
import importlib.util
import json
import subprocess

import pytest
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUTS = json.loads((HERE / "inputs.json").read_text())
MODEL = json.loads((HERE / "cost_model.json").read_text())
CALLS = json.loads((HERE / "model_calls.json").read_text())


def load_build():
    spec = importlib.util.spec_from_file_location("fin004_build", HERE / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    return build


def test_outputs_match_inputs():
    r = subprocess.run([sys.executable, str(HERE / "build.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_four_bands_with_monthly_and_annual_totals():
    assert [b["headcount"] for b in MODEL["bands"]] == [200, 500, 1000, 2000]
    for b in MODEL["bands"]:
        assert b["monthly_total"] > 0 and b["annual_total"] > 0


def test_totals_equal_the_sum_of_lines():
    for b in MODEL["bands"]:
        assert round(sum(l["monthly"] for l in b["lines"]), 2) == b["monthly_total"]
        assert round(b["monthly_total"] * 12, 2) == b["annual_total"]
        models = next(l["monthly"] for l in b["lines"] if l["line"] == "model_calls")
        assert round(sum(p["monthly"] for p in b["model_calls_by_process"]), 2) == models
        assert round(b["monthly_total"] - models, 2) == b["monthly_without_models"]


def test_every_price_is_sourced_and_dated():
    for k, p in {**INPUTS["prices"], **CALLS["prices"]}.items():
        assert p["source"].startswith("https://"), k
        assert p["read_on"], k


def test_every_driver_is_measured_or_assumed():
    drivers = list(INPUTS["drivers"].values()) + [INPUTS["compute_by_band"]] + CALLS["rows"]
    for rung in INPUTS["rungs"].values():
        drivers += list(rung.get("drivers", {}).values())
    for d in drivers:
        assert d["status"] in ("measured", "assumed"), d


def test_no_band_uses_an_unsuitable_tier():
    unsuitable = set(INPUTS["unsuitable_for_production"])
    assert not unsuitable & set(INPUTS["stack"].values())


def test_each_band_names_its_next_limit():
    for b in MODEL["bands"]:
        assert b["next_limit"]["headcount"] > b["headcount"]
        assert b["next_limit"]["limit"]


def test_ladder_rungs_present():
    assert set(MODEL["rungs"]) == {"assessment_run", "integration_build", "integration_run_month", "module_alongside", "migration"}


def test_owner_figures_are_never_invented():
    o = INPUTS["owner_inputs"]
    for b in MODEL["bands"]:
        if o["operating_staff_cost_per_month"] is None:
            assert b["not_included"]["operating_staff"] is None
        if o["workday_subscription_per_employee_year"] is None:
            assert b["not_included"]["workday_comparison_per_year"] is None


def test_no_model_scenario_costs_only_infrastructure():
    calls = json.loads(json.dumps(CALLS))
    calls["model_use"] = "none"
    m = load_build().Model(INPUTS, calls).build()
    for b, base in zip(m["bands"], MODEL["bands"]):
        assert b["monthly_total"] == base["monthly_without_models"]


def with_use(use):
    calls = json.loads(json.dumps(CALLS))
    calls["model_use"] = use
    return calls


def test_free_models_cost_only_neurons_over_the_free_allowance():
    """The owner's no-paid-services setting: every process on the free Workers AI tier, which is free up to
    30 x the daily neuron allowance; only the excess is charged."""
    m = load_build().Model(INPUTS, with_use("free")).build()
    assert {p["tier"] for p in m["model_calls"]["processes"]} <= {"free", "none"}
    k = CALLS["workers_ai"]["neurons_per_million_tokens"]["value"]
    allowed = CALLS["prices"]["workers_ai_free_neurons_per_day"]["value"] * CALLS["workers_ai"]["days_per_month"]["value"]
    rate = CALLS["prices"]["workers_ai_neurons_overage"]["value"]
    exceeded = []
    for b, base, fa in zip(m["bands"], MODEL["bands"], MODEL["workers_ai_free_allowance"]["by_band"]):
        h = b["headcount"]
        neurons = sum(r["instances"] * (h if r["per"] == "employee_month" else 1) * r["calls_per_instance"]
                      * ((r["input"] + r["cache_write"] + r["cache_read"]) * k["input"] + r["output"] * k["output"]) / 1e6
                      for r in CALLS["rows"] if r["tier"] != "none")
        charge = round(max(0, neurons - allowed) / 1000 * rate + 1e-9, 2)
        assert fa["neurons_per_month"] == round(neurons) and fa["exceeded"] == (neurons > allowed)
        assert fa["over_allowance_charge"] == charge
        by = dict((p["process"], p["monthly"]) for p in b["model_calls_by_process"])
        assert by.pop("workers_ai_over_allowance") == charge and set(by.values()) == {0.0}
        assert b["monthly_total"] == round(base["monthly_without_models"] + charge, 2)
        exceeded.append(fa["exceeded"])
    assert any(exceeded), "no band passes the free allowance, so the overage is never exercised"


@pytest.mark.parametrize("use", ["free", "none"])
def test_rungs_pay_nothing_for_models_under_free_and_none(use):
    m = load_build().Model(INPUTS, with_use(use)).build()
    for k, r in m["rungs"].items():
        if k == "module_alongside":
            assert all(b["finance_model_calls"] == 0 for b in r["by_band"]), use
        else:
            assert r["model_calls"] == 0, (use, k)


def test_rung_models_map_to_tiers():
    build = load_build()
    model = build.Model(INPUTS, CALLS)
    assert model.tier_of_model("claude_haiku_5_5") == "small"
    assert model.tier_of_model("claude_opus_5_5") == "large"
    with pytest.raises(ValueError):
        model.tier_of_model("gpt_unknown")


def test_invalid_model_use_and_unknown_tier_are_refused():
    build = load_build()
    with pytest.raises(ValueError, match="model_use"):
        build.Model(INPUTS, with_use("cheap")).build()
    calls = json.loads(json.dumps(CALLS))
    calls["rows"][0]["tier"] = "huge"
    with pytest.raises(ValueError, match="unknown tier"):
        build.Model(INPUTS, calls).build()


def test_every_process_has_a_known_tier_and_every_tier_a_sourced_price():
    for r in CALLS["rows"]:
        assert r["tier"] in CALLS["tiers"], r["process"]
    for k, t in CALLS["tiers"].items():
        assert t["price"] is None or t["price"] in CALLS["prices"], k
    assert CALLS["model_use"] in CALLS["model_use_options"]


def test_no_workday_price():
    """No figure in the model may come from Workday pricing (not public, and not ours to publish)."""
    assert INPUTS["owner_inputs"]["workday_subscription_per_employee_year"] is None
    assert INPUTS["owner_inputs"]["workday_partner_fees_per_year"] is None
    for b in MODEL["bands"]:
        assert b["not_included"]["workday_comparison_per_year"] is None
    for name in ("inputs.json", "model_calls.json"):
        data = json.loads((HERE / name).read_text())
        prices = {**data.get("prices", {})}
        for k, p in prices.items():
            assert "workday" not in k.lower() and "workday" not in p["source"].lower(), (name, k)


def test_measured_beside_assumed_and_flagged_over_tolerance():
    build = load_build()
    measured = {"processes": {"psa/enter_time": {"runs": 2, "input_tokens_per_run": 2500, "output_tokens_per_run": 300},
                              "hr/hire": {"runs": 1, "input_tokens_per_run": 1000, "output_tokens_per_run": 100}}}
    mc = build.Model(INPUTS, CALLS).model_calls(measured)
    by = {p["process"]: p for p in mc["processes"]}
    assert by["time_entry"]["difference"] == 0 and by["time_entry"]["outside_tolerance"] is False
    assert by["hire"]["outside_tolerance"] is True
    assert by["month_end_close"]["measured_per_instance"] is None
    for p in mc["processes"]:
        if p["price"]:
            assert p["price_source"].startswith("https://") and p["price_read_on"]


def compare(measured_in, measured_out, meta=None, process="psa/enter_time", calls=CALLS):
    measured = {"processes": {process: {"runs": 1, "input_tokens_per_run": measured_in, "output_tokens_per_run": measured_out}}}
    if meta:
        measured["meta"] = meta
    mc = load_build().Model(INPUTS, calls).model_calls(measured)
    return next(p for p in mc["processes"] if p["trace_process"] == process)


def test_difference_is_cost_weighted():
    """time_entry assumes 2,500 in / 300 out at the small tier; 2,200 in / 600 out has the same token sum but
    costs 30% more, so it is flagged."""
    row = compare(2200, 600)
    assert row["tier"] == "small" and row["comparison"].startswith("cost-weighted")
    assert row["difference"] == 0.3 and row["outside_tolerance"] is True


def test_exactly_the_tolerance_is_not_flagged():
    row = compare(2500, 500)  # 250 + 250 against 250 + 150 at the small tier's prices: +25% exactly
    assert row["difference"] == CALLS["tolerance"] and row["outside_tolerance"] is False


def test_free_tier_compares_input_and_output_separately():
    row = compare(2500, 400, calls=with_use("free"))
    assert row["comparison"] == "input and output separately"
    assert row["difference_by"] == {"input_tokens": 0, "output_tokens": 0.3333} and row["outside_tolerance"] is True
    assert compare(2600, 330, calls=with_use("free"))["outside_tolerance"] is False


def test_no_model_tier_shows_no_assumed_tokens_or_comparison():
    row = compare(2200, 600, calls=with_use("none"))
    assert row["assumed_per_instance"] is None and row["comparison"] is None
    assert row["difference"] is None and row["outside_tolerance"] is None


def test_stand_in_measurements_are_shown_but_not_compared():
    row = compare(1200, 300, meta={"stand_in": True})
    assert row["measured_per_instance"] == {"input_tokens": 1200, "output_tokens": 300}
    assert row["comparison"] == "stand-in, not compared"
    assert row["difference"] is None and row["outside_tolerance"] is None
    measured = json.loads((HERE / "measured.json").read_text())
    if measured["meta"].get("stand_in"):
        for p in MODEL["model_calls"]["processes"]:
            assert p["outside_tolerance"] is None, p["process"]
