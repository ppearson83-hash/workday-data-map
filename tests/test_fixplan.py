"""ASM-008: a fix plan per people-side finding, built from the map chain."""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "assessment" / "fixplan"))
import plan  # noqa: E402

if not (ROOT / "data" / "chain.parquet").exists():
    pytest.skip("run pipeline/run.sh first", allow_module_level=True)

PACK = json.load(open(ROOT / "assessment" / "packs" / "people.json"))
FIXES = json.load(open(ROOT / "assessment" / "fixplan" / "fixes.json"))
ORG_OBJECTS = {"supervisory_organization", "location"}


def all_red():
    return {"as_of": "2026-12-01", "results": [
        {"id": c["id"], "title": c["title"], "pack": c["pack"], "status": "red", "metric": 0.5,
         "catalogue_ref": c.get("catalogue_ref"), "why_it_matters": c["why_it_matters"], "fix_hint": c["fix_hint"],
         "evidence": ["a1b2c3"], "detail": [{"org": "Sales", "n": 7}]}
        for c in PACK["checks"]]}


@pytest.fixture(scope="module")
def doc():
    return plan.build(all_red())


def test_every_people_check_gets_a_plan_from_the_map(doc):
    assert {p["finding"] for p in doc["plans"]} == {c["id"] for c in PACK["checks"]}
    for p in doc["plans"]:
        assert p["steps"], p["finding"]
        for s in p["steps"]:
            assert s["object"] and s["bp_id"] and s["op_id"] and s["chain_id"], (p["finding"], s)
            assert s["role"] and all(not r.startswith("(") for r in s["role"]), (p["finding"], s)
            assert s["evidence"] in ("evidenced", "inferred")
            assert (s["evidence"] == "inferred") == bool(s["inferred_hops"]), (p["finding"], s)


def test_plans_state_inferred_steps(doc):
    md = plan.markdown(doc)
    assert sum(p["inferred_steps"] for p in doc["plans"]) > 0
    assert md.count("Evidence: inferred") == sum(p["inferred_steps"] for p in doc["plans"])


def test_no_plan_drafts_a_termination_job_change_or_list_of_people(doc):
    forbidden = set(FIXES["forbidden_bps"])
    assert {"termination", "change_job"} <= forbidden
    text = json.dumps(doc)
    for p in doc["plans"]:
        for s in p["steps"]:
            assert s["bp_id"] not in forbidden and "Terminate" not in s["op_id"] and "Change_Job" not in s["op_id"]
            assert s["op_id"] not in FIXES["forbidden_ops"] and "Request_Compensation_Change" not in s["op_id"], (p["finding"], s)
    assert not re.search(r"\b(terminate|dismiss|fire|lay off|make redundant)\b", text, re.I)
    assert "a1b2c3" not in text and "Sales" not in text      # no evidence ids or detail rows copied


def test_org_design_plans_stop_at_the_organisation_with_consultation(doc):
    for p in doc["plans"]:
        if p["pack"] != "org_design":
            continue
        assert {s["object"] for s in p["steps"]} <= ORG_OBJECTS, p["finding"]
        if FIXES["fixes"][p["finding"]]["consultation"]:
            assert p["consultation"] and "consult" in p["consultation"]
    assert all(doc_p["consultation"] for doc_p in doc["plans"] if doc_p["finding"] in ("ASM-ORG-01", "ASM-ORG-02", "ASM-ORG-04", "ASM-ORG-05"))


def test_role_comes_from_the_map_not_the_manager_by_default(doc):
    # Reorganisation is started by HR Partner, HR Administrator or Organization Administrator in the map, not a manager.
    reorg = next(s for p in doc["plans"] for s in p["steps"] if s["bp_id"] == "reorganization")
    assert "Manager" not in reorg["role"] and "HR Partner" in reorg["role"]


def test_refuses_forbidden_or_unmapped_processes():
    bad = copy.deepcopy(FIXES)
    bad["fixes"]["ASM-ORG-02"]["steps"][0].update(bp_id="termination", op_id="Staffing.Terminate_Employee", object="worker")
    with pytest.raises(plan.FixPlanError, match="per-person"):
        plan.build(all_red(), fixes=bad)
    bad = copy.deepcopy(FIXES)
    bad["fixes"]["ASM-ORG-02"]["steps"][0].update(op_id="Human_Resources.No_Such_Operation")
    with pytest.raises(plan.FixPlanError, match="no chain row"):
        plan.build(all_red(), fixes=bad)


def test_refuses_a_per_person_operation_under_an_allowed_process():
    bad = copy.deepcopy(FIXES)
    bad["fixes"]["ASM-RW-01"]["steps"][0].update(op_id="Compensation.Request_Compensation_Change", object="position")
    with pytest.raises(plan.FixPlanError, match="per-person operation"):
        plan.build(all_red(), fixes=bad)


def test_self_service_step_is_started_by_the_worker_only(doc):
    s = next(s for p in doc["plans"] for s in p["steps"] if s["op_id"] == "Human_Resources.Change_Personal_Information")
    assert s["role"] == ["Employee As Self"]


def test_chain_row_is_chosen_by_object():
    a = {"id": "b", "evidence_grade": "A", "table_ids": ["worker"]}
    b = {"id": "a", "evidence_grade": "C", "table_ids": ["position"]}
    assert plan.pick_row([a, b], "position") is b and plan.pick_row([a, b], "location") is None


def test_only_red_and_amber_people_findings():
    res = all_red()
    res["results"][0]["status"] = "green"
    res["results"].append({"id": "ASM-SEC-01", "pack": "security", "status": "red", "title": "x"})
    ids = {p["finding"] for p in plan.build(res)["plans"]}
    assert res["results"][0]["id"] not in ids and "ASM-SEC-01" not in ids


def test_explorer_trace_query_returns_the_step(doc):
    import duckdb
    s = doc["plans"][0]["steps"][0]
    sql = s["explorer"]["sql"].replace("from chain", f"from read_parquet('{ROOT / 'data' / 'chain.parquet'}')")
    rows = duckdb.sql(sql).fetchall()
    assert len(rows) == 1 and rows[0][2] == s["op_id"]


def test_html_page_draws_each_step_as_a_chain(doc):
    page = plan.html_page(doc)
    assert page.startswith("<!doctype html>") and page.count('class="step"') == sum(len(p["steps"]) for p in doc["plans"])
    assert "Consultation duty" in page and "Who may start it" in page and 'class="hop inf"' in page
