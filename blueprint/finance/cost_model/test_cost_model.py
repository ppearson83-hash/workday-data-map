"""FIN-004 acceptance checks for the running-cost model."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUTS = json.loads((HERE / "inputs.json").read_text())
MODEL = json.loads((HERE / "cost_model.json").read_text())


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
    for k, p in INPUTS["prices"].items():
        assert p["source"].startswith("https://"), k
        assert p["read_on"], k


def test_every_driver_is_measured_or_assumed():
    drivers = list(INPUTS["drivers"].values()) + [INPUTS["compute_by_band"]] + INPUTS["ai_processes"]["rows"]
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
    spec = importlib.util.spec_from_file_location("fin004_build", HERE / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    inputs = json.loads(json.dumps(INPUTS))
    inputs["ai_processes"]["ai_enabled"] = False
    m = build.Model(inputs).build()
    for b, base in zip(m["bands"], MODEL["bands"]):
        assert b["monthly_total"] == base["monthly_without_models"]
