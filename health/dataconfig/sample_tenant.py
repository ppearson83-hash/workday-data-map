#!/usr/bin/env python3
"""A made-up tenant for the data quality and configuration integrity pack (TH-010). No tenant data.

build() gives the people extract (assessment/synthetic.py), the extra tables the engine rules read, the rows of
the delivered audits and a fixture call for the runner check, each with planted findings (PLANTED) that the tests
expect to be found exactly. Every name, id and text below is invented.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent / "assessment"), str(HERE.parent)]
import synthetic as people  # noqa: E402  (assessment/synthetic.py: this module is named apart from it on purpose)
import runner  # noqa: E402

AS_OF = "2026-12-01"

# What each check should find in the sample, and why
PLANTED = {
    "HC-D-019": "red",    # 2 end before they start, 1 hired before the original hire, 1 under 16 at hire, 1 hire still to come, 2 duplicate pairs
    "HC-D-020": "amber",  # ASM-DQ-01 amber on the people extract, 7 workers on 3 inactive objects
    "HC-C-023": "red",    # 3 reports and 1 integration on deprecated fields
    "HC-C-024": "amber",  # 1 disabled account still owns custom reports
    "HC-C-027": "green",  # 2 Warning rows
    "HC-C-028": "red",    # 1 Critical calculated field
    "HC-C-029": "amber",  # 22 Warning rows
    "HC-C-030": "green",  # 4 failed validations and 2 tasks with data errors; passed validations are skipped
}
RULES = {"ASM-DQ-02": ("red", 7), "ASM-DQ-03": ("red", 1), "ASM-DQ-04": ("amber", 7), "ASM-CFG-01": ("amber", 3),
         "ASM-CFG-02": ("red", 1)}


def worker_records(ids: list[str]) -> list[dict]:
    out = []
    for i, w in enumerate(ids):
        year = 2010 + i % 15
        out.append({"worker": w, "hired": f"{year}-03-01", "original_hire": f"{year}-03-01", "terminated": None,
                    "age_at_hire": 22 + i % 30, "person_key": f"pk-{i:04d}", "active": 1})
    # impossible dates
    out[3]["terminated"] = "2011-01-31"            # ends before it starts (hired 2013)
    out[4]["terminated"] = "2013-06-30"            # hired 2014
    out[5]["original_hire"] = "2016-09-01"         # hired 2015, before the original hire
    out[6]["age_at_hire"] = 15                     # under 16 at hire
    out[7]["hired"] = "2027-01-04"                 # active, hire still to come
    # terminated records, two of them a second record of someone still here (duplicates)
    out.append({"worker": "T9001", "hired": "2012-05-01", "original_hire": "2012-05-01", "terminated": "2019-08-31",
                "age_at_hire": 30, "person_key": "pk-9001", "active": 0})
    out.append({"worker": "T9002", "hired": "2018-02-01", "original_hire": "2018-02-01", "terminated": "2021-03-31",
                "age_at_hire": 41, "person_key": out[20]["person_key"], "active": 0})       # one record active
    out.append({"worker": "T9003", "hired": "2022-07-01", "original_hire": "2022-07-01", "terminated": None,
                "age_at_hire": 35, "person_key": out[30]["person_key"], "active": 1})       # both active
    return out


def assignments(ids: list[str]) -> tuple[list[dict], list[dict]]:
    kinds = {"cost_center": ["CC-100", "CC-200", "CC-300", "CC-310"], "location": ["LOC-LON", "LOC-NYC", "LOC-OLD"],
             "supervisory_organization": ["ORG-A", "ORG-B", "ORG-C"], "job_profile": ["JP-1", "JP-2", "JP-3", "JP-9"]}
    rows = []
    for i, w in enumerate(ids):
        for kind, objs in kinds.items():
            rows.append({"worker": w, "kind": kind, "object": objs[i % (len(objs) - 1)]})  # last object unused so far
    # 7 workers on 3 inactive objects: 3 on a closed cost centre, 3 at a closed site, 1 on a retired profile
    for i in range(3):
        rows.append({"worker": ids[40 + i], "kind": "cost_center", "object": "CC-310"})
    for i in range(3):
        rows.append({"worker": ids[50 + i], "kind": "location", "object": "LOC-OLD"})
    rows.append({"worker": ids[60], "kind": "job_profile", "object": "JP-9"})
    objects = [{"kind": k, "object": o, "active": 0 if o in ("CC-310", "LOC-OLD", "JP-9") else 1}
               for k, objs in kinds.items() for o in objs]
    return rows, objects


def report_fields() -> list[dict]:
    rows = []
    for n in range(1, 25):
        rows.append({"report": f"Sample Report {n:02d}", "field": "Worker", "used_by": "report"})
        rows.append({"report": f"Sample Report {n:02d}", "field": "Hire Date", "used_by": "report"})
    for n in (3, 9, 17):
        rows.append({"report": f"Sample Report {n:02d}", "field": "External Pay Group - Do Not Use", "used_by": "report"})
    rows.append({"report": "Sample Calc Field Years", "field": "Hire Date", "used_by": "calculated_field"})
    for n in range(1, 7):
        rows.append({"report": f"Sample Outbound {n}", "field": "Worker", "used_by": "integration"})
    rows.append({"report": "Sample Outbound 4", "field": "Legacy Bank Code (Deprecated)", "used_by": "integration"})
    rows.append({"report": "Sample Web Service Headcount", "field": "Worker", "used_by": "web_service"})
    return rows


def audit_rows() -> dict:
    def row(obj, sev, problem, solution, **kw):
        return dict({"Object": obj, "Severity": sev, "Problem": problem, "Solution": solution}, **kw)
    return {
        "HC-C-027": {"business_process_exception_audit": [
            row("Sample Process One", "Warning", "Synthetic: a step routes to a role nobody holds.", "Assign the role."),
            row("Sample Process Two", "Warning", "Synthetic: a condition on a step is not valid.", "Edit the condition."),
            row("Sample Process Three", "Information", "Synthetic: a notification has no recipients.", "Add a recipient.")]},
        "HC-C-028": {
            "calculated_field_exception_audit": [
                row("Sample CF Tenure", "Critical", "Synthetic: the field reads a field that was deleted.", "Repoint or retire it."),
                row("Sample CF Bonus Flag", "Warning", "Synthetic: the field is not used anywhere.", "Retire it.")],
            "report_specific_calculated_field_exception_audit": [
                row("Sample RSCF Age Band", "Warning", "Synthetic: the field duplicates a tenant-wide field.", "Use the tenant field.")],
            "condition_rule_exception_audit": [
                row("Sample Rule Over Limit", "Warning", "Synthetic: the rule compares text with a number.", "Fix the comparison.")],
            "benefits_condition_rule_exception_audit": []},
        "HC-C-029": {
            "organization_exception_audit": [row(f"Sample Org {n}", "Warning", "Synthetic: the organisation has no manager.",
                                                 "Assign a manager or inactivate it.") for n in range(1, 15)],
            "organization_type_exception_audit": [],
            "organization_assignment_exception_audit": [row(f"Sample Position {n}", "Warning",
                                                            "Synthetic: the default cost centre is inactive.",
                                                            "Change the default assignment.") for n in range(1, 7)],
            "hierarchies_with_duplicates": [row("Sample Hierarchy", "Warning", "Synthetic: an organisation sits in it twice.",
                                                "Remove the duplicate."),
                                            row("Sample Hierarchy 2", "Warning", "Synthetic: an organisation sits in it twice.",
                                                "Remove the duplicate.")]},
        "HC-C-030": {
            "tenant_analyzer_validations": [
                row("Sample Validation 1", "Warning", "Synthetic: an absence plan has no eligibility rule.", "Add one.", Result="Failed"),
                row("Sample Validation 2", "Warning", "Synthetic: a pay component has no costing.", "Add costing.", Result="Failed"),
                row("Sample Validation 3", "Information", "Synthetic: a report has no description.", "Describe it.", Result="Failed"),
                row("Sample Validation 4", "Warning", "Synthetic: passed.", "None.", Result="Passed"),
                row("Sample Validation 5", "Warning", "Synthetic: a time-off type is not on a plan.", "Add it.", Result="Failed")],
            "implementation_task_with_data_errors": [
                {"Implementation Task": "Sample Task 1", "Problem": "Synthetic: 3 rows did not load.", "Solution": "Reload them."},
                {"Implementation Task": "Sample Task 2", "Problem": "Synthetic: a reference id is missing.", "Solution": "Add it."}]},
    }


def pack_call():
    """Answers the runner check HC-C-024 (health/packs/area_reporting.json): 18 owner accounts, 1 disabled."""
    return runner.fixture_call({"responses": [
        {"tool": "tenant_wql_query", "match": "accountDisabledOrExpired", "total": 1, "rows": [{"workdayID": "SYN-ACCT-1"}]},
        {"tool": "tenant_wql_query", "match": "customReports is not empty", "total": 18, "rows": []}]})


def build():
    """(people rows, extra tables, audit rows, pack call)."""
    rows = people.build()[0]
    ids = [r["id"] for r in rows]
    assign, objects = assignments(ids)
    extra = {"worker_record": worker_records(ids), "assignment": assign, "org_object": objects,
             "report_field": report_fields()}
    return rows, extra, audit_rows(), pack_call()
