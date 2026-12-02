"""USE: module usage heat map, proposals, AI split and API forecast, on synthetic data only."""
import copy
import json
from pathlib import Path

import pytest

from usage import build, model, page, synthetic
from usage.collect import collect

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def cap():
    return synthetic.build()


@pytest.fixture(scope="module")
def m(cap):
    return model.build_model(cap)


def test_heat_map_states(m):
    hm = m["heat_map"]
    assert len(hm["months"]) == 24 and hm["months"][-1] == "2026-11"
    st = {a["area"]: a["state"] for a in hm["areas"]}
    assert st["Talent Pipeline"] == "idle"          # switched on, has process types, no events
    assert st["Expenses"] == "falling"              # fell to 15% from September 2026
    assert st["Grants Management"] == "off" and st["Student Records"] == "off"
    assert st["Time Tracking"] == "in_use"
    tt = next(a for a in hm["areas"] if a["area"] == "Time Tracking")
    assert tt["events_12m"] == sum(tt["series"][-12:]) > 0


def test_proposals_have_found_why_todo_and_basis(m):
    ids = {p["id"] for p in m["proposals"]}
    assert {"USE-L01", "USE-L02", "USE-L03", "USE-L04", "USE-L05", "USE-L07"} <= ids
    for p in m["proposals"]:
        assert p["found"] and p["why"] and p["todo"]
        assert p["value"]["basis"] in {"contract", "heuristic", "third_party", "not_priced", "computed"}
    manual = [p for p in m["proposals"] if p["id"] == "USE-L03"]
    assert manual[0]["title"].endswith("Enter Time") and manual[0]["value"]["in_total"] is False
    assert m["rollup"]["in_total"] == [0, 0] and m["rollup"]["left_out"][1] > 0  # heuristics never count


def test_prices_put_idle_areas_in_total(cap):
    m = model.build_model(cap, prices={"Talent Pipeline": 12000})
    p = next(p for p in m["proposals"] if p["id"] == "USE-L01")
    assert p["value"]["basis"] == "contract" and m["rollup"]["in_total"] == [12000, 12000]


def test_ai_split(m):
    ai = m["ai"]
    assert ai["totals"]["agent"] > 0 and ai["by_agent"] == {"Sample Expense Agent": ai["totals"]["agent"]}
    assert abs(sum(ai["share_12m"].values()) - 1) < 0.01
    assert {a["agent"]: a["status"] for a in ai["agents"]} == {"Sample Expense Agent": "active", "Sample Recruiting Agent": "available"}


def test_forecast_seasonality_and_range(m):
    pf = m["api"]["proxy_forecast"]
    assert pf["confidence"] == "high" and len(pf["months"]) == 12 and pf["months"][0] == "2026-12"
    assert pf["seasonal"]["12"] > 1.15 and pf["seasonal"]["1"] > 1.1  # year-end peak in the synthetic data
    assert pf["total_low"] < pf["total"] < pf["total_high"]
    assert pf["total_high"] - pf["total"] >= 0.10 * pf["total"] - 1  # never narrower than the floor


def test_forecast_short_and_shifted_history():
    short = {f"2026-{i:02d}": 100 for i in range(1, 7)}
    f = model.forecast(short, "2026-06")
    assert f["confidence"] == "low" and f["total"] == pytest.approx(1200, rel=0.01)
    assert f["total_high"] - f["total"] >= 0.35 * f["total"] - 1
    hist = {m: 1000 for m in model.months_back("2026-05", 24)} | {m: 50 for m in model.months_back("2026-11", 6)}
    f = model.forecast(hist, "2026-11")
    assert f["level_shift"] and f["confidence"] == "low" and f["total"] < 2000
    assert model.forecast({}, "2026-11")["confidence"] == "none"


def test_calls_calibrated_from_api_activity_report(m, cap):
    cf = m["api"]["calls_forecast"]
    assert cf["basis"] == "api_activity_report x proxy shape" and len(cf["calibration_months"]) == 5
    assert cf["total_low"] < cf["total"] < cf["total_high"]
    assert m["api"]["entitlement"]["calls"] == 3500000  # 4,200 employees, third-party band


def test_api_over_entitlement(cap):
    c = copy.deepcopy(cap)
    for r in c["PCCActivityMonthlyTotalAPICount"]["rows"]:
        r["totalCount"] *= 40
    m = model.build_model(c)
    p = next(p for p in m["proposals"] if p["id"] == "USE-L06")
    assert "Flex Credits" in p["value"]["unit"] and p["value"]["basis"] == "third_party" and p["value"]["low"] > 0


def test_no_api_report_means_no_calls_forecast(cap):
    c = copy.deepcopy(cap)
    c.pop("PCCActivityMonthlyTotalAPICount")
    m = model.build_model(c)
    assert m["api"]["calls_forecast"] is None
    assert "not forecast yet" in page.render(m)


def test_page_renders(m):
    h = page.render(m)
    assert "Synthetic sample data" in h and "use-heat" in h and h.count('<article class="ds-insight') == len(m["proposals"])
    assert not __import__("re").search(r"#[0-9a-fA-F]{3,6}\b", page.EXTRA_CSS)  # design tokens only, no hex colours


def test_page_rejects_insight_without_why(m):
    with pytest.raises(ValueError):
        page.insight({"id": "x", "status": "info", "title": "t", "found": "f", "why": "", "todo": "d"})


def test_guard_refuses_real_output_in_repo(tmp_path):
    with pytest.raises(SystemExit):
        build.guard_out(ROOT / "usage" / "out", {"synthetic": False})
    build.guard_out(tmp_path, {"synthetic": False})  # outside the repo is fine


def test_collect_reads_manifest_and_metric_date(tmp_path):
    import gzip
    d = tmp_path / "run1"; d.mkdir()
    rows = [{"workdayID": "a", "name": "Uses Payroll", "value": 1}]
    with gzip.open(d / "m.0.jsonl.gz", "wt") as f:
        f.write("\n".join(json.dumps(r) for r in rows) + "\n")
    (d / "manifest.json").write_text(json.dumps({"items": [{"name": "usage_metrics_202611", "status": "ok", "source": "workdayUsageMetrics",
        "parts": [{"file": "m.0.jsonl.gz", "query": 'SELECT workdayID FROM workdayUsageMetrics(metricDate = "2026-11-30")'}]}]}))
    cap = collect([d])
    assert cap["workdayUsageMetrics"]["rows"][0]["metricDate"] == "2026-11-30"


def test_sources_and_levers_are_valid():
    src = json.loads((ROOT / "usage/sources.json").read_text())
    assert {s["status"] for s in src["sources"]} <= {"verified", "empty_in_demo", "needs_parameter"}
    lev = json.loads((ROOT / "usage/levers.json").read_text())
    assert len({l["id"] for l in lev["levers"]}) == len(lev["levers"])


def test_rolling_api_report_not_double_counted(tmp_path):
    import gzip
    dirs = []
    for i, v in enumerate((500000, 520000)):
        d = tmp_path / f"snap{i}"; d.mkdir()
        with gzip.open(d / "api.jsonl.gz", "wt") as f:
            f.write(json.dumps({"yearMonth": "2026-09", "totalCount": v}) + "\n")
        (d / "manifest.json").write_text(json.dumps({"captured_at": f"2026-12-0{i + 1}T05:00:00Z", "items": [
            {"name": "api_activity_monthly", "status": "ok", "file": "api.jsonl.gz"}]}))
        dirs.append(d)
    cap = collect(dirs)
    assert model.api_usage(cap)["authoritative"] == {"2026-09": 520000}  # latest snapshot wins


def test_partial_month_and_stopped_history():
    cap = {"captured_at": "2026-12-02T00:00:00Z", "PCCActivityMonthlyTotalAPICount": {"rows": [{"yearMonth": "2026-12", "totalCount": 30}]}}
    assert model.api_usage(cap)["authoritative"] == {}
    hist = {m: 100 for m in model.months_back("2026-05", 17)}
    f = model.forecast(hist, "2026-11")
    assert f["level_shift"] and f["total"] < 600  # stopped six months ago, not still running
