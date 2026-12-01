"""Tests for the KB contract tooling (MAP-002). Run: python -m pytest kb/tests"""
import csv
import json
import shutil
from pathlib import Path

import pytest

from kb import gen_manifest, snapshot, validate
from kb.keys import REPO, Resolver, bp_id_from_name, check_format

FIXTURE = REPO / "kb" / "tests" / "fixtures" / "broken_kb"
FIXTURE_CFG = REPO / "kb" / "tests" / "fixtures" / "broken_kb.config.json"
SCHEMA = json.load(open(REPO / "kb" / "schema" / "kb_manifest.schema.json"))
HR_KB = snapshot.kb_dir("hr")
PSA_KB = snapshot.kb_dir("psa")


@pytest.fixture(scope="module")
def resolver():
    return Resolver()


@pytest.fixture
def kb_copy(tmp_path):
    d = tmp_path / "kb"
    shutil.copytree(FIXTURE, d)
    return d


def run(kb_dir, tmp_path):
    out = tmp_path / "report"
    code = validate.main([str(kb_dir), "--report-dir", str(out)])
    return code, json.load(open(out / "fixture.json")), (out / "fixture.md").read_text()


def key_stats(rep, path, column):
    f = next(f for f in rep["files"] if f["path"] == path)
    return next(k for k in f["keys"] if k["column"] == column)


# --- the broken fixture ---------------------------------------------------

def test_fixture_reports_the_broken_join_key(kb_copy, tmp_path):
    code, rep, md = run(kb_copy, tmp_path)
    assert code == 1
    st = key_stats(rep, "data_model/tables.csv", "table_id")
    assert st["unresolved_rows"] == 1
    assert st["unresolved_examples"] == [{"value": "workerr", "count": 1}]
    errors = [i for i in rep["issues"] if i["severity"] == "error"]
    assert [(i["file"], i["code"]) for i in errors] == [("data_model/tables.csv", "key_unresolved")]
    assert "`workerr` (unresolved, 1x)" in md


def test_fixing_the_key_makes_the_fixture_pass(kb_copy, tmp_path):
    p = kb_copy / "data_model" / "tables.csv"
    p.write_text(p.read_text().replace("workerr,Worker (typo)", "job_profile,Job Profile"))
    gen_manifest.main([str(FIXTURE_CFG), str(kb_copy)])
    code, rep, _ = run(kb_copy, tmp_path)
    assert code == 0, rep["issues"]


def test_badly_formatted_op_id_is_a_format_error(kb_copy, tmp_path):
    p = kb_copy / "apis" / "operations.csv"
    p.write_text(p.read_text().replace("Staffing.Hire_Employee", "op:Hire_Employee"))
    gen_manifest.main([str(FIXTURE_CFG), str(kb_copy)])
    _, rep, _ = run(kb_copy, tmp_path)
    st = key_stats(rep, "apis/operations.csv", "op_id")
    assert st["format_fail_rows"] == 1
    assert st["format_fail_examples"][0]["value"] == "op:Hire_Employee"


def test_edited_file_without_new_manifest_is_reported(kb_copy, tmp_path):
    p = kb_copy / "data_model" / "tables.csv"
    p.write_text(p.read_text() + "job_profile,Job Profile,,catalog\n")
    _, rep, _ = run(kb_copy, tmp_path)
    codes = {(i["file"], i["code"]) for i in rep["issues"]}
    assert ("data_model/tables.csv", "row_count_mismatch") in codes
    assert ("data_model/tables.csv", "sha256_mismatch") in codes


def test_report_is_deterministic(kb_copy, tmp_path):
    a = run(kb_copy, tmp_path / "a")[2]
    b = run(kb_copy, tmp_path / "b")[2]
    assert a == b


def test_committed_fixture_manifest_is_current(tmp_path):
    fresh = gen_manifest.generate(FIXTURE_CFG, FIXTURE)
    assert fresh == json.load(open(FIXTURE / "kb_manifest.json"))


# --- formats --------------------------------------------------------------

@pytest.mark.parametrize("kind,value,ok", [
    ("table_id", "customer_contract_line", True), ("table_id", "1099_adjustment", True),
    ("table_id", "Customer_Contract_Line", False), ("table_id", "table:worker", False),
    ("bp_id", "hire", True), ("bp_id", "customer_contract_event", True), ("bp_id", "Create Job Requisition", False),
    ("op_id", "Resource_Management.Submit_Project", True), ("op_id", "Staffing.Hire_Employee", True),
    ("op_id", "Revenue_Management.Put_Multiple-Element_Revenue_Allocation", True),
    ("op_id", "op:Create_Job_Requisition", False), ("op_id", "Recruiting: Create_Job_Requisition", False),
    ("op_id", "accountsPayable.GET /accountsPayable/v1/supplierInvoiceRequests", False),
    ("domain_id", "Process: Project Billing - View", True), ("domain_id", "domain:Worker Data: Public Worker Reports", False),
    ("domain_id", " Worker Data", False), ("domain_id", "A | B", False),
    ("typed_ref", "table:worker", True), ("typed_ref", "bp:hire", True), ("typed_ref", "bp:Hire", False),
    ("typed_ref", "worker", False),
])
def test_formats(kind, value, ok):
    assert (check_format(kind, value) is None) == ok


def test_bp_id_from_name():
    assert bp_id_from_name("Create Job Requisition") == "create_job_requisition"
    assert bp_id_from_name("Benefit Change (Benefit Event)") == "benefit_change"
    assert bp_id_from_name("Reorganization / Assign Superior") == "reorganization"


def test_resolution(resolver):
    assert resolver.resolves("table_id", "worker")
    assert not resolver.resolves("table_id", "workerr")
    assert resolver.resolves("op_id", "Resource_Management.Submit_Project")
    assert resolver.resolves("op_id", "Projects.create_projects_plan_phases")   # REST op, catalog name
    assert not resolver.resolves("op_id", "Resource_Management.Put_Project_Role")
    assert resolver.resolves("domain_id", "Worker Data: Public Worker Reports")
    assert resolver.resolves("bp_id", "customer_contract_event")


# --- contract artefacts ---------------------------------------------------

@pytest.mark.parametrize("name", snapshot.KBS)
def test_committed_manifests_match_schema(name):
    jsonschema = pytest.importorskip("jsonschema")
    m = snapshot.manifest(name)
    jsonschema.Draft202012Validator(SCHEMA).validate(m)


def test_fixture_manifest_matches_schema():
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.Draft202012Validator(SCHEMA).validate(json.load(open(FIXTURE / "kb_manifest.json")))


def read_csv(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def test_alias_table_has_no_duplicates_and_resolves():
    aliases = read_csv(REPO / "kb" / "bp_aliases.csv")
    registry = {r["bp_id"] for r in read_csv(REPO / "kb" / "bp_registry.csv")}
    keys = [(r["source_kb"], r["alias"]) for r in aliases]
    assert len(keys) == len(set(keys))
    assert all(r["canonical_bp_id"] in registry for r in aliases)
    # an alias that is itself canonical must map to itself
    assert all(r["canonical_bp_id"] == r["alias"] for r in aliases if r["alias"] in registry)
    assert all(check_format("bp_id", b) is None for b in registry)


def test_alias_table_covers_hr_and_psa():
    aliases = {(r["source_kb"], r["alias"]) for r in read_csv(REPO / "kb" / "bp_aliases.csv")}
    psa = {r["alias_bp_id"] for r in read_csv(PSA_KB / "bp_aliases.csv")}
    hr = {r["bp_name"] for r in read_csv(HR_KB / "data" / "business_processes_hr.csv")}
    assert {a for a in psa if ("psa", a) not in aliases} == set()
    assert {a for a in hr if ("hr", a) not in aliases} == set()


# --- MAP-017: every snapshot conforms, so CI gates on content -----------------

@pytest.mark.parametrize("kb", snapshot.KBS)
def test_snapshot_has_no_content_errors(kb):
    assert validate.main([kb]) == 0


def test_hr_bp_names_carry_canonical_ids(resolver):
    rows = read_csv(HR_KB / "data" / "business_processes_hr.csv")
    assert all(r["bp_id"] in resolver.bps for r in rows)
    assert len({r["bp_id"] for r in rows}) == len(rows)


def test_unresolved_typed_domain_is_a_warning(resolver):
    recs = [{"src": "domain:Not A Catalog Domain"}, {"src": "table:worker"}]
    st = validate.check_key(recs, {"column": "src", "kind": "typed_ref"}, resolver)
    assert st["unresolved_rows"] == 1 and st["unresolved_soft_rows"] == 1
    st = validate.check_key([{"src": "op:Staffing.No_Such_Op"}], {"column": "src", "kind": "typed_ref"}, resolver)
    assert st["unresolved_rows"] == 1 and st["unresolved_soft_rows"] == 0


def test_conform_is_idempotent_on_the_snapshot(tmp_path):
    """kb.conform on an already conformed KB changes nothing."""
    from kb import conform
    for kb, fn in (("hr", conform.conform_hr), ("psa", conform.conform_psa)):
        d = tmp_path / kb
        shutil.copytree(snapshot.kb_dir(kb), d)
        before = {p: p.read_bytes() for p in d.rglob("*") if p.is_file()}
        if kb == "hr":   # the graph nodes file stays out of the snapshot; conform needs one
            (d / "data" / "kb_graph_nodes.csv").write_text("id,type,label,attributes\n")
            before[d / "data" / "kb_graph_nodes.csv"] = (d / "data" / "kb_graph_nodes.csv").read_bytes()
        fn(d)
        after = {p: p.read_bytes() for p in d.rglob("*") if p.is_file()}
        changed = sorted(str(p.relative_to(d)) for p in after if after[p] != before.get(p))
        assert changed == [], (kb, changed)
