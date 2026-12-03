import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment"))
from controls import engine, report  # noqa: E402

PACK = json.loads((ROOT / "assessment/packs/controls.json").read_text())
FIX = ROOT / "tests/fixtures/controls_capture"


def run():
    res = engine.run_pack(PACK, FIX)
    return res, {r["id"]: r for r in res["results"]}


def test_pack_is_well_formed():
    for c in PACK["checks"]:
        assert c["coverage"]["level"] in ("full", "partial", "not_answerable") and c["coverage"]["limits"]
        assert len(c["why_it_matters"]) > 40 and len(c["fix_hint"]) > 20 and c["basis"]["source"]
        assert c["green_max"] <= c["amber_max"]


def test_rows_read_and_capture_limits_are_reported():
    res, _ = run()
    assert res["rows_read"]["domain_permissions.csv"] == 7 and res["rows_read"]["bp_policies.csv"] == 3
    assert res["capture_limits"][0]["truncated_rows"] == 1


def test_planted_cases_are_found_with_source_rows():
    _, r = run()
    assert r["CTL-SEC-01"]["status"] == "red"
    assert {e["group_name"] for e in r["CTL-SEC-01"]["evidence"]} == {"AP Clerk"}
    assert r["CTL-SEC-01"]["evidence"][0]["record_row"] == "domain_permissions.csv:2"
    assert r["CTL-SEC-03"]["metric"] == 1 and r["CTL-SEC-03"]["status"] == "amber"
    assert {e["group_name"] for e in r["CTL-SEC-05"]["evidence"]} == {"Platform Admins Implementers", "System Administrator"}
    assert [e["definition_name"] for e in r["CTL-BP-04a"]["evidence"]] == ["Customer Refund Event (Default Definition)"]
    assert [(e["group_name"], e["bp_name"]) for e in r["CTL-BP-04b"]["evidence"]] == [("Accountant", "Accounting Journal Event")]
    assert r["CTL-BP-04b"]["examples"] == ["Accountant can start and approve Accounting Journal Event"]
    assert r["CTL-BP-04b"]["metric"] == 1 and r["CTL-BP-04b"]["unit"].startswith("money process lets")


def test_rule_completed_events_are_controlled_and_bare_ones_are_findings():
    _, r = run()
    x = r["CTL-BP-04d"]
    assert x["metric"] == 1 and x["population"] == 3 and x["status"] == "red"
    assert [e["event_ref"] for e in x["evidence"]] == ["TE-3"]  # a rule step with no rule id is no control
    assert {d["control"] for d in x["detail"]} == {"controlled step: completed by rule R-TIME-001 v1",
                                                   "controlled step: approved by a named person", "no rule and no approver"}


def test_integration_put_rights_count_as_record_and_pay(tmp_path):
    import shutil
    for f in FIX.glob("*.csv"):
        shutil.copy(f, tmp_path)
    with open(tmp_path / "domain_permissions.csv", "a") as fh:
        fh.write("Supplier Accounts,Process: Supplier Invoice - Core,Settlement System,,,Y,Y,synthetic\n"
                 "Banking and Settlement,Process: Settlement,Settlement System,,,Y,Y,synthetic\n")
    groups = {e["group_name"] for e in {x["id"]: x for x in engine.run_pack(PACK, tmp_path)["results"]}["CTL-SEC-01"]["evidence"]}
    assert groups == {"AP Clerk", "Settlement System"}


def test_missing_capture_file_is_not_answerable(tmp_path):
    import shutil
    shutil.copy(FIX / "domain_permissions.csv", tmp_path)
    (tmp_path / "bp_policies.csv").write_text("")  # empty file is skipped
    res = {x["id"]: x for x in engine.run_pack(PACK, tmp_path)["results"]}
    assert res["CTL-BP-04a"]["status"] == "not_answerable" and res["CTL-SEC-01"]["status"] == "red"


def test_rule_completed_steps_are_policy_needed_not_findings():
    _, r = run()
    assert r["CTL-BP-04c"]["status"] == "policy_needed" and r["CTL-BP-04c"]["metric"] == 1


def test_partial_and_unanswerable_checks_never_pass():
    _, r = run()
    assert r["CTL-PLT-06"]["status"] == "not_answerable"
    clean = json.loads(json.dumps(PACK))
    for c in clean["checks"]:
        c["green_max"] = c["amber_max"] = 10 ** 6  # everything would be green
    res = {x["id"]: x for x in engine.run_pack(clean, FIX)["results"]}
    for cid, x in res.items():
        level = next(c for c in clean["checks"] if c["id"] == cid)["coverage"]["level"]
        if level != "full":
            assert x["status"] != "green", cid


def test_reports_render_insights_limits_and_evidence():
    res, _ = run()
    md, page = report.render_md(res), report.render_html(res)
    assert md.index("## Key insights") < md.index("CTL-SEC-01, catalogue")
    assert "What the capture cannot show" in page and "domain_permissions.csv:2" in page and "<main>" in page
    assert "<!doctype" not in report.render_html(res, fragment=True)
