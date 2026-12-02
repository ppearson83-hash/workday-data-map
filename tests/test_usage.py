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
    # AI-036: the shared header and footer, with links to the public site (the page is opened from a file)
    assert h.count('class="ds-topbar"') == 1 and h.count('class="ds-site-footer"') == 1 and "Module usage" in h
    assert 'href="https://workday-data-map.wdmap.workers.dev/#check"' in h and "never a customer's tenant data" not in h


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


# ---- Flex Credits (USE-009) ----
from usage import credits


@pytest.fixture(scope="module", autouse=True)
def _example_card():
    # module scope + autouse: runs before the module-scoped cap/m fixtures, so a developer's USAGE_RATECARD never leaks in
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("USAGE_RATECARD", raising=False)
        credits.load_card()
        yield
    credits.load_card()


def test_rate_card_api_rate_and_meters():
    assert credits.CARD["illustrative"]  # Workday's card is private; tests use the example
    assert credits.credits_for("api_requests", 25000) == 250  # example: 100 per 10,000
    assert credits.credits_for("payroll_missing_data", 100) == 40  # example: 4 per 10 records
    assert credits.meter_for("Recruiting Agent", {}) == "recruiting_grade"
    assert credits.meter_for("Sample Expense Agent", {}) is None


def test_credits_allowance_first_then_charged(cap):
    m = model.build_model(cap, contract={"api_allowance_calls": 100000, "pool_credits": 1000})
    c = m["credits"]
    api = next(l for l in c["lines"] if l["meter"] == "api_requests")
    calls = sum(api["units"])
    assert calls > 100000
    assert sum(api["point"]) == pytest.approx((calls - 100000) / 10000 * 100, rel=0.02)
    assert api["point"][0] == 0  # first month fits in the allowance
    assert c["api_allowance"]["basis"] == "contract"


def test_burn_down_runout_and_alerts(cap):
    m = model.build_model(cap, contract={"api_allowance_calls": 0, "pool_credits": 500, "price_per_credit": 2, "currency": "USD",
                                         "agent_meters": {"Sample Expense Agent": "selfservice_action"}})
    c = m["credits"]
    assert c["runout"]["point"] and c["runout"]["high"] <= c["runout"]["point"]
    assert [a["threshold"] for a in c["alerts"] if a["case"] == "point"] == [0.5, 0.8, 1.0]
    assert c["money"]["year_point"] == c["year"]["point"] * 2
    assert any(l["meter"] == "selfservice_action" for l in c["lines"]) and not c["unmapped_agents"]
    assert "4. Flex Credits" in page.render(m)


def test_credits_without_report_or_pool(cap):
    c0 = copy.deepcopy(cap)
    c0.pop("PCCActivityMonthlyTotalAPICount")
    c = model.build_model(c0)["credits"]
    assert not any(l["meter"] == "api_requests" for l in c["lines"])
    assert any("not in the plan" in n for n in c["notes"]) and any("No credit pool" in n for n in c["notes"])
    assert c["unmapped_agents"][0]["agent"] == "Sample Expense Agent"


def test_review_fixes_contract_edge_cases():
    import copy
    import pytest
    from usage import synthetic
    from usage.credits import plan
    from usage.model import build_model
    cap = copy.deepcopy(synthetic.build())
    cap.pop("headcount", None)
    m = build_model(cap, contract={"headcount": 100})
    assert m["api"]["headcount"] == 100
    # no API history at all: agents still planned over 12 months
    m2 = build_model(copy.deepcopy(synthetic.build()))
    m2["api"]["calls_forecast"] = None
    m2["api"]["proxy_forecast"] = {"months": []}
    from usage.credits import agent_monthly
    agents = sorted(agent_monthly(m2))
    assert agents
    p = plan(m2, {"pool_credits": 1, "agent_meters": {agents[0]: "selfservice_action"}})
    assert len(p["months"]) == 12 and p["year"]["point"] > 0
    with pytest.raises(ValueError):
        plan(m2, {"agent_meters": {agents[0]: "nope"}})
    # explicit zero allowance is a contract figure, not unknown
    p0 = plan(build_model(copy.deepcopy(synthetic.build())), {"api_allowance_calls": 0})
    assert p0["api_allowance"] == {"calls": 0, "basis": "contract"}


def test_build_refuses_contract_output_in_repo(tmp_path):
    import pytest
    from usage.build import ROOT, main
    import json as _json
    from usage import synthetic
    c = tmp_path / "c.json"
    c.write_text('{"pool_credits": 5}')
    cap = tmp_path / "cap.json"
    cap.write_text(_json.dumps(synthetic.build()))
    with pytest.raises(SystemExit):
        main([str(cap), "--out", str(ROOT / "docs/_x"), "--contract", str(c)])


def test_private_card_loaded_and_page_marks_example(tmp_path, cap):
    import json as _json
    card = _json.loads(credits.EXAMPLE.read_text())
    card.update(illustrative=False, version="vTEST")
    card["meters"][0]["credits"] = 7
    p = tmp_path / "card.json"
    p.write_text(_json.dumps(card))
    try:
        credits.load_card(p)
        assert credits.credits_for("api_requests", 10000) == 7
        html = page.render(model.build_model(cap))
        assert "vTEST" in html and "Illustrative rates" not in html
    finally:
        credits.load_card()
    assert "Illustrative rates" in page.render(model.build_model(cap))


def test_card_without_api_meter_or_hints(tmp_path, cap):
    import json as _json
    card = _json.loads(credits.EXAMPLE.read_text())
    card["meters"] = [x for x in card["meters"] if x["id"] != "api_requests"]
    card.pop("agent_meter_hints")
    p = tmp_path / "card.json"
    p.write_text(_json.dumps(card))
    try:
        credits.load_card(p)
        c = model.build_model(cap)["credits"]
        assert not any(l["meter"] == "api_requests" for l in c["lines"])
        assert any("no API meter" in n for n in c["notes"])
        page.render(model.build_model(cap))
    finally:
        credits.load_card()


# ---- Is this agent worth it (USE-010) ----
from usage import worth


def test_agent_worth_rows_and_verdicts(cap):
    w = model.build_model(cap, contract={"price_per_credit": 1, "agent_meters": {"Sample Expense Agent": "selfservice_action"}})["agent_worth"]
    rec = next(r for r in w["rows"] if r["agent"] == "Sample Recruiting Agent")
    assert rec["processes"][0]["process"] == "Job Application"
    pv = rec["people_started"]
    assert rec["units"] == {"low": round(pv * 0.2), "high": round(pv * 0.6)}
    assert rec["credits"]["high"] == round(credits.credits_for("recruiting_grade", pv * 0.6))
    assert rec["verdict"] in ("worth it", "not worth it", "depends")
    assert w["illustrative"]
    cheap = model.build_model(cap, contract={"price_per_credit": 0.0001})["agent_worth"]
    assert next(r for r in cheap["rows"] if r["agent"] == "Sample Recruiting Agent")["verdict"] == "worth it"
    dear = model.build_model(cap, contract={"price_per_credit": 1000})["agent_worth"]
    assert next(r for r in dear["rows"] if r["agent"] == "Sample Recruiting Agent")["verdict"] == "not worth it"


def test_agent_worth_without_price_or_meter(cap):
    w = model.build_model(cap)["agent_worth"]
    assert all(r["verdict"] == "needs price" for r in w["rows"])
    assert {"agent": "Sample Expense Agent", "status": "active", "reason": "no meter on the rate card"} in w["skipped"]
    html = page.render(model.build_model(cap))
    assert "5. Is this agent worth it" in html and "credits per hour saved" in html


def test_agent_worth_escapes_names(cap):
    c = copy.deepcopy(cap)
    for r in c["allAgentDefinitions"]["rows"]:
        if "Recruiting" in r["agent"]["descriptor"]:
            r["agent"]["descriptor"] += " <b>x</b>"
    html = page.render(model.build_model(c))
    assert "<b>x</b>" not in html and "&lt;b&gt;x" in html


def test_agent_worth_verdict_per_event_and_currency(cap):
    # example card: 3 credits per candidate graded; one event is worth 1.0 (2 min at 30/h) to 8.0 (8 min at 60/h)
    def verdict(contract):
        w = model.build_model(cap, contract=contract)["agent_worth"]
        return next(r for r in w["rows"] if r["agent"] == "Sample Recruiting Agent")["verdict"]
    assert verdict({"price_per_credit": 0.3}) == "worth it"        # 0.9 per event
    assert verdict({"price_per_credit": 1}) == "depends"           # 3 per event
    assert verdict({"price_per_credit": 5}) == "not worth it"      # 15 per event
    assert verdict({"price_per_credit": 0.3, "currency": "EUR"}) == "currencies differ"


# ---- API diet (USE-011) ----
def test_api_diet_fixes_and_pricing(cap):
    d = model.build_model(cap, contract={"api_allowance_calls": 0, "price_per_credit": 2, "currency": "USD"})["api_diet"]
    shares = sum(r["share"] for r in d["rows"])
    assert abs(shares - 1) < 0.01
    kinds = {(f["integration"], f["fix"].split()[0]) for f in d["fixes"]}
    assert ("Sample Badge Sync", "Load") in kinds and ("Sample Benefits Feed", "Fix") in kinds
    badge = next(f for f in d["fixes"] if f["integration"] == "Sample Badge Sync")
    row = next(r for r in d["rows"] if r["integration"] == "Sample Badge Sync")
    assert badge["calls_saved"]["high"] == pytest.approx(row["calls"]["high"] * 0.9, abs=2)
    assert badge["credits_saved"]["high"] == pytest.approx(badge["calls_saved"]["high"] / 10000 * 100, abs=1)  # example card, no allowance
    assert badge["money_saved"]["high"] == badge["credits_saved"]["high"] * 2
    assert d["apis"][0]["api"] == "Get_Workers" and "changes only" in d["apis"][0]["hint"]


def test_api_diet_inside_allowance_and_without_report(cap):
    d = model.build_model(cap, contract={"api_allowance_calls": 10**9})["api_diet"]
    assert all(f["credits_saved"] == {"low": 0, "high": 0} for f in d["fixes"])
    assert any("inside the allowance" in n for n in d["notes"])
    c0 = copy.deepcopy(cap)
    c0.pop("PCCActivityMonthlyTotalAPICount")
    m0 = model.build_model(c0)
    assert m0["api_diet"]["fixes"] == [] and "cannot be priced" in m0["api_diet"]["notes"][0]
    html = page.render(m0)
    assert "6. API diet" in html
    assert "6. API diet" in page.render(model.build_model(cap))


def test_api_diet_frequent_uses_yearly_rate(cap):
    c = copy.deepcopy(cap)
    c["allIntegrationEvents"]["rows"] = [r for r in c["allIntegrationEvents"]["rows"] if (r.get("actualStartDateAndTime") or "") >= "2026-06"]
    d = model.build_model(c, contract={"api_allowance_calls": 0})["api_diet"]
    assert any(f["integration"] == "Sample Badge Sync" and f["fix"].startswith("Load") for f in d["fixes"])


# ---- Daily snapshot ledger (USE-006) ----
def _snap(tmp_path, name, stamp, items):
    import gzip
    d = tmp_path / name; d.mkdir()
    man = []
    for snap_name, rows in items.items():
        with gzip.open(d / f"{snap_name}.jsonl.gz", "wt") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        man.append({"name": snap_name, "status": "ok", "file": f"{snap_name}.jsonl.gz", "mode": "events"})
    (d / "manifest.json").write_text(json.dumps({"schema": "wdmap-timeline/1", "captured_at": stamp, "items": man}))
    return d


def test_overlapping_snapshots_no_duplicate_events(tmp_path):
    s1 = {"sessionID": "s1", "sign_OnTime": "2026-12-01T09:00:00Z", "systemAccount1": "isu_a", "authenticationType": "OAuth 2.0"}
    s2 = {"sessionID": "s2", "sign_OnTime": "2026-12-02T09:00:00Z", "systemAccount1": "isu_a", "authenticationType": "OAuth 2.0"}
    bp = {"workdayID": "bp1", "dateAndTimeInitiated": "2026-12-01T10:00:00Z", "automaticallyInitiated": False}
    a = _snap(tmp_path, "20261201T0517_run1", "2026-12-01T05:17:00Z", {"sign_ons": [s1], "bp_events": [bp]})
    b = _snap(tmp_path, "20261202T0517_run2", "2026-12-02T05:17:00Z", {"sign_ons": [s1, s2], "bp_events": [bp]})
    cap = collect([a, b])
    assert len(cap["allSystemAccountSignons"]["rows"]) == 2
    assert len(cap["businessProcessTransactions"]["rows"]) == 1
    assert cap["captured_at"] == "2026-12-02T05:17:00Z"


def test_snapshot_row_keeps_bulk_fields(tmp_path):
    import gzip
    bulk = tmp_path / "bulk1"; bulk.mkdir()
    with gzip.open(bulk / "bp.0.jsonl.gz", "wt") as f:
        f.write(json.dumps({"workdayID": "bp1", "businessProcessType": {"descriptor": "Hire"}, "dateAndTimeInitiated": "2026-11-01T10:00:00Z"}) + "\n")
    (bulk / "manifest.json").write_text(json.dumps({"items": [{"name": "bp", "status": "ok", "source": "businessProcessTransactions",
        "parts": [{"file": "bp.0.jsonl.gz", "query": "SELECT workdayID FROM businessProcessTransactions"}]}]}))
    snap = _snap(tmp_path, "20261202T0517_run2", "2026-12-02T05:17:00Z",
                 {"bp_events": [{"workdayID": "bp1", "dateAndTimeInitiated": "2026-11-01T10:00:00Z", "automaticallyInitiated": True},
                                {"workdayID": "bp2", "dateAndTimeInitiated": "2026-12-01T10:00:00Z", "automaticallyInitiated": False}]})
    rows = {r["workdayID"]: r for r in collect([bulk, snap])["businessProcessTransactions"]["rows"]}
    assert len(rows) == 2 and rows["bp1"]["businessProcessType"] == {"descriptor": "Hire"} and rows["bp1"]["automaticallyInitiated"] is True
    ev = {"workdayID": "ie1", "actualStartDateAndTime": "2026-12-01T10:00:00Z"}
    a = _snap(tmp_path, "s_a", "2026-12-01T05:17:00Z", {"integration_events": [{**ev, "integrationEventStatus": "Processing"}]})
    b = _snap(tmp_path, "s_b", "2026-12-02T05:17:00Z", {"integration_events": [{**ev, "integrationEventStatus": "Completed"}]})
    assert collect([a, b])["allIntegrationEvents"]["rows"][0]["integrationEventStatus"] == "Completed"


def test_collect_snapshots_flag(tmp_path):
    from usage.collect import main
    store = tmp_path / "snapshots"; store.mkdir()
    s = {"sessionID": "s1", "sign_OnTime": "2026-12-01T09:00:00Z", "systemAccount1": "isu_a"}
    _snap(store, "20261201T0517_run1", "2026-12-01T05:17:00Z", {"sign_ons": [s]})
    _snap(store, "20261202T0517_run2", "2026-12-02T05:17:00Z", {"sign_ons": [s]})
    out = tmp_path / "cap.json"
    assert main(["--snapshots", str(store), "--out", str(out)]) == 0
    assert len(json.loads(out.read_text())["allSystemAccountSignons"]["rows"]) == 1


def test_signons_bulk_and_snapshot_match_and_keep_same_second(tmp_path):
    import gzip
    t, acct = "2026-12-01T09:00:00Z", {"descriptor": "isu_a"}
    base = {"sign_OnTime": t, "systemAccount1": acct, "authenticationType": "OAuth 2.0", "requestOriginator": "Web Service", "failedSignOn": False}
    bulk = tmp_path / "bulk1"; bulk.mkdir()
    with gzip.open(bulk / "so.0.jsonl.gz", "wt") as f:
        f.write(json.dumps(base) + "\n" + json.dumps(base) + "\n" + json.dumps({**base, "requestOriginator": "UI"}) + "\n")
    (bulk / "manifest.json").write_text(json.dumps({"captured_at": "2026-12-01T12:00:00Z", "items": [{"name": "so", "status": "ok",
        "source": "allSystemAccountSignons", "parts": [{"file": "so.0.jsonl.gz", "query": "SELECT x FROM allSystemAccountSignons"}]}]}))
    snap = _snap(tmp_path, "20261202T0517_run2", "2026-12-02T05:17:00Z", {"sign_ons": [{**base, "sessionID": "s1"}]})
    rows = collect([snap, bulk])["allSystemAccountSignons"]["rows"]
    assert len(rows) == 3  # two same-second sign-ons + one UI sign-on; the snapshot copy matched the first
    assert sum(1 for r in rows if r.get("sessionID") == "s1") == 1


def test_merge_order_by_capture_time_and_snapshot_metric_date(tmp_path):
    ev = {"workdayID": "ie1", "actualStartDateAndTime": "2026-11-20T10:00:00Z"}
    old = _snap(tmp_path, "20261120T0517_run7", "2026-11-20T05:17:00Z", {"integration_events": [{**ev, "integrationEventStatus": "Processing"}]})
    new = _snap(tmp_path, "20261202T0517_run9", "2026-12-02T05:17:00Z", {"integration_events": [{**ev, "integrationEventStatus": "Completed"}]})
    assert collect([new, old])["allIntegrationEvents"]["rows"][0]["integrationEventStatus"] == "Completed"
    m1 = _snap(tmp_path, "20261102T0517_run1", "2026-11-02T05:17:00Z", {"usage_metrics": [{"workdayID": "m1", "value": 5}]})
    m2 = _snap(tmp_path, "20261202T0517_run2", "2026-12-02T05:17:00Z", {"usage_metrics": [{"workdayID": "m1", "value": 9}]})
    rows = collect([m1, m2])["workdayUsageMetrics"]["rows"]
    assert sorted((r["metricDate"], r["value"]) for r in rows) == [("2026-10-31", 5), ("2026-11-30", 9)]


# ---- Daily credit meter (USE-013) ----
def test_credit_meter_daily_series_and_spike(cap):
    import datetime as dt
    c = copy.deepcopy(cap)
    end = dt.date.fromisoformat(c["captured_at"][:10]) - dt.timedelta(days=1)
    c["countOfAllAgentSessionsByDay"]["rows"] = [
        {"agent": {"descriptor": "Sample Recruiting Agent"}, "agentSessionStartDate": (end - dt.timedelta(days=i)).isoformat(),
         "countOfAgentSessions": 200 if i == 0 else 10} for i in range(30)]
    m = model.build_model(c)["credit_meter"]
    rec = next(x for x in m["meters"] if x["label"] == "Sample Recruiting Agent")
    assert rec["credits"][-1] == credits.credits_for("recruiting_grade", 200) and rec["credits"][-2] == credits.credits_for("recruiting_grade", 10)
    a = [x for x in m["alerts"] if x["meter"] == "recruiting_grade"]
    assert len(a) == 1 and a[0]["at"] == end.isoformat() and a[0]["source"] == "countOfAllAgentSessionsByDay" and a[0]["rows"] == 1
    assert a[0]["op"] == "alert" and a[0]["row_filter"]["agent"] == "Sample Recruiting Agent"
    api = next(x for x in m["meters"] if x["meter"] == "api_requests")
    assert sum(api["credits"]) > 0 and m["month_on_month"]
    assert "7. Daily credit meter" in page.render(model.build_model(c))


def test_credit_meter_alerts_file(tmp_path):
    from usage.build import main
    from usage import synthetic
    capf = tmp_path / "cap.json"
    capf.write_text(json.dumps(synthetic.build()))
    main([str(capf), "--out", str(tmp_path / "out")])
    assert (tmp_path / "out" / "credit_alerts.jsonl").exists()


def test_credit_meter_12_month_calibration_and_full_months(cap):
    c = copy.deepcopy(cap)
    c["PCCActivityMonthlyTotalAPICount"]["rows"] = [{"yearMonth": m, "totalCount": 30000} for m in model.months_back("2026-11", 23)]
    m = model.build_model(c)
    assert m["api"]["calls_forecast"]["basis"].startswith("api_activity_report (12+")
    assert any(x["meter"] == "api_requests" for x in m["credit_meter"]["meters"])
    c2 = copy.deepcopy(cap)
    c2["captured_at"] = "2026-08-31T06:00:00Z"
    mom = model.build_model(c2)["credit_meter"]["month_on_month"]
    assert all(x["from"] != "2026-06" for x in mom)


# ---- Heat map layers (USE-008) ----
def test_heat_layers_sources_and_retention(cap):
    c = copy.deepcopy(cap)
    months = model.build_model(c)["heat_map"]["months"]
    last = months[-1]
    c["allSystemAccountSignons"]["rows"] = [
        {"sign_OnTime": f"{last}-03T09:00:00Z", "systemAccount1": {"descriptor": "u1"}, "authenticationType": {"descriptor": "User Name Password"}},
        {"sign_OnTime": f"{last}-04T09:00:00Z", "systemAccount1": {"descriptor": "u1"}, "authenticationType": {"descriptor": "User Name Password"}},
        {"sign_OnTime": f"{last}-04T09:00:00Z", "systemAccount1": {"descriptor": "u2"}, "authenticationType": {"descriptor": "SAML"}},
        {"sign_OnTime": f"{last}-04T09:00:00Z", "systemAccount1": {"descriptor": "isu"}, "authenticationType": {"descriptor": "OAuth 2.0"}},
        {"sign_OnTime": f"{last}-05T09:00:00Z", "systemAccount1": {"descriptor": "u3"}, "failedSignOn": True}]
    c["indexedReportRunHistory"] = {"rows": [{"reportName": "Headcount", "startDateAndTime": f"{last}-02T08:00:00Z"},
                                             {"reportName": "Headcount", "startDateAndTime": f"{last}-03T08:00:00Z"},
                                             {"reportName": "Payroll", "startDateAndTime": f"{last}-03T08:00:00Z"}]}
    area, names = next(iter(model.feature_metrics(c)["areas"].items()))
    c["workdayUsageMetrics"] = {"rows": [{"name": names[0], "value": True, "metricDate": f"{last}-28"}]}
    m = model.build_model(c)
    layers = {l["layer"]: l for l in m["heat_map"]["layers"]}
    assert layers["People signing in"]["series"][-1] == 2
    assert layers["Report runs"]["series"][-1] == 3 and layers["Reports run"]["series"][-1] == 2
    assert layers[f"Usage metrics: {area}"]["series"][-1] == 1
    assert layers["People signing in"]["total_12m"] == 2 and layers["Reports run"]["total_12m"] == 2 and layers["Report runs"]["total_12m"] == 3
    assert all(l["source"] and l["retention"] for l in layers.values())
    html = page.render(m)
    assert "Other layers" in html and "indexedReportRunHistory" in html


def test_report_runs_accumulate_across_captures(tmp_path):
    import gzip
    dirs = []
    for i, (stamp, runs) in enumerate((("2026-06-01T00:00:00Z", ["2026-01-05", "2026-05-05"]), ("2026-11-01T00:00:00Z", ["2026-05-05", "2026-10-05"]))):
        d = tmp_path / f"run{i}"; d.mkdir()
        with gzip.open(d / "r.0.jsonl.gz", "wt") as f:
            f.write("".join(json.dumps({"reportName": "Headcount", "startDateAndTime": f"{x}T08:00:00Z"}) + "\n" for x in runs))
        (d / "manifest.json").write_text(json.dumps({"captured_at": stamp, "items": [{"name": "report_runs", "status": "ok",
            "query": "SELECT reportName FROM indexedReportRunHistory", "parts": [{"file": "r.0.jsonl.gz", "query": "SELECT reportName FROM indexedReportRunHistory"}]}]}))
        dirs.append(d)
    got = sorted(r["startDateAndTime"][:7] for r in collect(dirs)["indexedReportRunHistory"]["rows"])
    assert got == ["2026-01", "2026-05", "2026-10"]


# USE-007: order-form lines priced against the heat map
def test_order_form_prices_whole_lines(cap):
    from usage import orderform
    prices = json.loads((ROOT / "usage/orderform.example.json").read_text())
    m = model.build_model(cap, prices=prices)
    of = m["order_form"]
    v = {l["sku"]: l["verdict"] for l in of["lines"]}
    assert v["Workday Talent Management"] == "idle"           # only Talent Pipeline is in the tenant, and it is idle
    assert v["Workday Expenses"] == "falling"
    assert v["Workday HCM"] == "in_use" and v["Workday Inventory"] == "not_in_tenant"
    assert [u["sku"] for u in of["unmapped"]] == ["Sample Add-on Pack"]
    idle = next(p for p in m["proposals"] if p["id"] == "USE-L01")["value"]
    fall = next(p for p in m["proposals"] if p["rule"] == "falling_area")["value"]
    assert idle["low"] == 40000 and idle["basis"] == "illustrative" and idle["in_total"]
    assert fall["low"] == 15000 and fall["unit"] == "USD per year"
    assert m["rollup"]["in_total"] == [55000, 55000] and m["rollup"]["illustrative"]
    html = page.render(m)
    assert "8. Order form lines" in html and "Sample Add-on Pack" in html and "Illustrative prices" in html
    assert orderform.lookup("workday  financials") == orderform.lookup("Workday Financial Management")


def test_order_form_line_with_any_area_in_use_is_not_a_saving(cap):
    from usage import orderform
    hm = model.heat_map(cap)
    of = orderform.price({"currency": "GBP", "lines": [{"sku": "Mixed", "annual_price": 9000, "areas": ["Talent Pipeline", "Staffing"]},
                                                       {"sku": "Gone", "annual_price": 100, "areas": ["Grants Management"]}]}, hm)
    assert [l["verdict"] for l in of["lines"]] == ["in_use", "not_in_tenant"] and of["idle"] == 0
    assert of["lines"][1]["missing"] == ["Grants Management"]
    assert orderform.value(of, "idle")["basis"] == "not_priced"
    with pytest.raises(ValueError):
        orderform.price({"lines": [{"sku": "X", "annual_price": "lots"}]}, hm)


def test_sku_map_names_are_known_areas():
    m = json.loads((ROOT / "usage/sku_areas.json").read_text())
    assert m["version"] and all(isinstance(v, list) and v for v in m["skus"].values())
    assert all(t in m["skus"] for t in m["aliases"].values())


def test_order_form_odd_inputs_and_unlisted_areas(cap):
    from usage import orderform
    hm = copy.deepcopy(model.heat_map(cap))
    of = orderform.price({"currency": 840, "lines": [{"sku": "X", "annual_price": 1, "areas": "Expenses"}]}, hm)
    assert of["lines"][0]["verdict"] == "falling" and of["currency"] == "840"
    page.orderform_section(of)
    for bad in ({"lines": [None]}, {"lines": [{"sku": "X", "annual_price": 1, "areas": 5}]}, {"lines": [{"sku": "X", "annual_price": -1}]}):
        with pytest.raises(ValueError):
            orderform.price(bad, hm)
    # an area outside the functional area list (enabled None) never counts, matching the idle proposal
    next(a for a in hm["areas"] if a["area"] == "Talent Pipeline")["enabled"] = None
    of = orderform.price({"lines": [{"sku": "Workday Talent Management", "annual_price": 40000}]}, hm)
    assert of["lines"][0]["verdict"] == "not_in_tenant" and not of["lines"][0]["in_total"]


def test_country_payroll_is_not_hidden_by_shared_core(cap):
    from usage import orderform
    hm = {"areas": [{"area": "USA Payroll", "enabled": True, "state": "in_use"}, {"area": "Core Payroll", "enabled": True, "state": "in_use"},
                    {"area": "UK Payroll", "enabled": True, "state": "idle"}]}
    of = orderform.price({"lines": [{"sku": "Workday Payroll for UK", "annual_price": 20000}, {"sku": "Workday Payroll for US", "annual_price": 60000}]}, hm)
    assert [l["verdict"] for l in of["lines"]] == ["idle", "in_use"] and of["idle"] == 20000


def test_illustrative_value_is_badged(cap):
    m = model.build_model(cap, prices=json.loads((ROOT / "usage/orderform.example.json").read_text()))
    p = next(p for p in m["proposals"] if p["id"] == "USE-L01")
    assert "Illustrative prices" in page.insight(p)


# USE-012: renewal pack
def test_renewal_pool_states_case_and_range(cap, tmp_path):
    m = model.build_model(cap, prices=json.loads((ROOT / "usage/orderform.example.json").read_text()),
                          contract={"api_allowance_calls": 100000, "pool_credits": 1000, "price_per_credit": 2, "currency": "USD"})
    r = m["renewal"]
    y = m["credits"]["year"]
    pool = r["pool"]
    assert pool["case"] == "high" and pool["recommended"] >= y["high"] and pool["recommended"] % pool["block"] == 0
    assert pool["recommended"] - y["high"] < pool["block"] and pool["range"] == [round(y["low"]), round(y["high"])]
    assert pool["current_verdict"] == "smaller than needed" and pool["money"]["recommended"] == pool["recommended"] * 2
    assert [x["name"] for x in r["modules"]["idle"]] == ["Workday Talent Management"] and r["modules"]["falling_total"] == 15000
    assert "80% range" in r["headline"] and "sized for the high case" in r["headline"]
    html = page.render_renewal(m)
    assert "Recommendation:" in html and "Illustrative prices" in html and "Sample Add-on Pack" in html


def test_renewal_without_order_form_or_use(cap):
    c0 = copy.deepcopy(cap)
    c0.pop("PCCActivityMonthlyTotalAPICount")
    m = model.build_model(c0)
    r = m["renewal"]
    assert not r["modules"]["priced"] and r["modules"]["idle"][0]["name"] == "Talent Pipeline"
    assert r["pool"]["recommended"] == 0 and "no metered Flex Credit use" in r["headline"]
    assert "agents have no meter" in r["headline"] and "no pool is needed" not in r["headline"]  # use left out is not zero use
    assert r["headline"].startswith("1 functional area has no activity") and "1 functional area is falling" in r["headline"]
    assert "Not priced" in page.render_renewal(m)


def test_renewal_current_pool_verdicts():
    from usage import renewal
    cr = lambda high: {"year": {"low": high / 2, "point": high * 0.8, "high": high}, "pool": None, "rate_card": {}, "unmapped_agents": [],
                       "api_allowance": {"basis": "contract"}}
    def v(high, cur):
        c = cr(high); c["pool"] = cur
        return renewal.pool_advice(c, {"price_per_credit": 1})
    a = v(10001, 10500)
    assert a["recommended"] == 11000 and a["current_verdict"] == "about right" and a["gap"] == 499   # covers the high case
    assert v(10001, 9000)["current_verdict"] == "smaller than needed"
    assert v(10001, 12000)["current_verdict"] == "larger than needed"
    z = v(0, 500)
    assert z["current_verdict"] == "larger than needed" and "money" not in z
