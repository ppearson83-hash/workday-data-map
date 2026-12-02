"""FIN-004 acceptance checks for the running-cost model."""
import importlib.util
import json
import subprocess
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


def test_free_models_cost_nothing():
    """The owner's no-paid-services setting: every process on the free Workers AI tier."""
    calls = json.loads(json.dumps(CALLS))
    calls["model_use"] = "free"
    m = load_build().Model(INPUTS, calls).build()
    for b, base in zip(m["bands"], MODEL["bands"]):
        assert b["monthly_total"] == base["monthly_without_models"]
    assert {p["tier"] for p in m["model_calls"]["processes"]} <= {"free", "none"}


def test_every_process_has_a_known_tier_and_every_tier_a_sourced_price():
    for r in CALLS["rows"]:
        assert r["tier"] in CALLS["tiers"], r["process"]
    for k, t in CALLS["tiers"].items():
        assert t["price"] is None or t["price"] in CALLS["prices"], k
    assert CALLS["model_use"] in CALLS["model_use_options"]


def test_no_workday_price():
    """No figure in the model may come from Workday pricing (not public, and not ours to publish)."""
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
