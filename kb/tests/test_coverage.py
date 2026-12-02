"""MAP-023: coverage matrix, not-known reasons and the tenant-group build rule. Run: python -m pytest kb/tests"""
import csv
import gzip
import json
import shutil

import pytest

from kb import coverage, snapshot, validate
from kb.keys import REPO

FIXTURE = REPO / "kb" / "tests" / "fixtures" / "tenant_guard"


def by_fact(kb):
    return {e["fact_type"]: e for e in coverage.matrix(kb, snapshot.kb_dir(kb))}


def test_finance_matrix_counts_match_bp_security():
    rows = list(csv.DictReader(open(snapshot.path("finance", "security/bp_security.csv"), encoding="utf-8")))
    m = by_fact("finance")
    assert m["approve_groups"]["rows"] == sum(1 for r in rows if r["approving_groups"]) == 0
    assert m["approve_groups"]["of"] == m["initiate_groups"]["of"] == len(rows)
    assert m["initiate_groups"]["rows"] == sum(1 for r in rows if r["initiating_groups"]) == 92
    assert m["approve_groups"]["status"] == m["view_groups"]["status"] == "gap"
    assert m["approve_groups"]["reason"] == m["view_groups"]["reason"] == "no_documentation_source"


@pytest.mark.parametrize("kb", snapshot.KBS)
def test_every_fact_type_in_the_committed_report(kb):
    rep = json.load(open(REPO / "kb" / "reports" / f"{kb}.json"))
    assert [e["fact_type"] for e in rep["coverage"]] == list(coverage.FACT_TYPES)
    assert rep["summary"]["coverage_gaps"] == len(rep["coverage_gaps"])
    md = open(REPO / "kb" / "reports" / f"{kb}.md").read()
    assert f"{rep['summary']['errors']} contract errors, {rep['summary']['coverage_gaps']} coverage gaps" in md


def test_finance_report_names_the_gaps():
    rep = json.load(open(REPO / "kb" / "reports" / "finance.json"))
    assert "approve groups: no documentation source" in rep["coverage_gaps"]
    assert "view groups: no documentation source" in rep["coverage_gaps"]


def test_a_fact_type_dropping_to_zero_fails():
    rep = {"coverage": [{"fact_type": "initiate_groups", "rows": 0}, {"fact_type": "approve_groups", "rows": 0}]}
    prev = {"coverage": [{"fact_type": "initiate_groups", "rows": 92}, {"fact_type": "approve_groups", "rows": 0}]}
    assert validate.coverage_regressions(rep, prev) == ["initiate_groups"]
    assert validate.coverage_regressions(rep, None) == []
    assert "coverage_regression" in validate.INTEGRITY


def test_regression_turns_validate_red(tmp_path):
    """Validate finance into a report dir whose committed report claims approve groups had rows."""
    rep = json.load(open(REPO / "kb" / "reports" / "finance.json"))
    for e in rep["coverage"]:
        if e["fact_type"] == "approve_groups":
            e["rows"] = 5
    (tmp_path / "finance.json").write_text(json.dumps(rep))
    assert validate.main(["finance", "--report-dir", str(tmp_path), "--fail-on", "integrity"]) == 1
    out = json.load(open(tmp_path / "finance.json"))
    assert any(i["code"] == "coverage_regression" for i in out["issues"])


@pytest.mark.parametrize("kb", snapshot.KBS)
def test_process_status_has_a_reason_for_every_not_known(kb):
    for bp, facts in coverage.process_status(kb, snapshot.kb_dir(kb)).items():
        for fact, v in facts.items():
            assert v["status"] in ("known", "not_known"), (bp, fact)
            if v["status"] == "not_known":
                assert v["reason"] in coverage.REASONS, (bp, fact)


# ---------------------------------------------------------------- tenant guard (SEC-003)
@pytest.mark.parametrize("kb", snapshot.KBS)
def test_no_tenant_only_approve_or_view_groups_in_snapshot(kb):
    assert coverage.tenant_group_violations(kb, snapshot.kb_dir(kb)) == []


def test_no_tenant_only_approve_or_view_groups_in_bundle():
    B = json.loads(gzip.open(REPO / "mcp" / "data" / "map.json.gz").read())
    assert coverage.bundle_violations(B) == []


def test_tenant_guard_fixture_is_clean():
    """A reviewer adds a row with approving_groups filled and source 'tenant' to this fixture: the build goes red."""
    assert coverage.tenant_group_violations("finance", FIXTURE / "finance") == []


def test_tenant_guard_catches_a_tenant_row(tmp_path):
    d = tmp_path / "finance"
    shutil.copytree(FIXTURE / "finance", d)
    with open(d / "security" / "bp_security.csv", "a", encoding="utf-8") as f:
        f.write("account_certification_event,,,,,Accountant | Controller,tenant,False,True\n")
    bad = coverage.tenant_group_violations("finance", d)
    assert len(bad) == 1 and "account_certification_event" in bad[0]


def test_tenant_guard_catches_a_tenant_column(tmp_path):
    d = tmp_path / "finance"
    shutil.copytree(FIXTURE / "finance", d)
    p = d / "security" / "bp_security.csv"
    rows = list(csv.reader(open(p, encoding="utf-8")))
    rows[0].append("tenant_approval_groups")
    rows[1].append("Cost Center Manager")
    rows[2].append("")
    csv.writer(open(p, "w", newline="", encoding="utf-8"), lineterminator="\n").writerows(rows)
    assert any("tenant_approval_groups" in v for v in coverage.tenant_group_violations("finance", d))


def test_bundle_guard_catches_a_tenant_row():
    B = {"business_processes": [{"id": "finance/x", "kb": "finance", "approvers": ["Controller"], "viewers": [],
                                 "groups_source": "inferred", "in_workday_docs": False}]}
    assert coverage.bundle_violations(B) == ["finance/x: approve/view groups from a tenant-only source"]
