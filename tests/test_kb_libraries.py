"""MAP-018: the assessment check catalogue and the integration concept library under the KB contract."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from kb import libraries, validate  # noqa: E402
from kb.keys import Resolver, check_format  # noqa: E402


@pytest.fixture(scope="module")
def resolver():
    return Resolver()


@pytest.fixture(scope="module")
def reports(resolver):
    out = {}
    for lib in libraries.LIBRARIES:
        d = libraries.kb_dir(lib)
        out[lib] = validate.validate(d, json.load(open(d / "kb_manifest.json")), resolver)
    return out


def test_contract_1_1_kinds():
    assert check_format("column_ref", "worker.hire_date") is None
    assert check_format("column_ref", "worker") and check_format("column_ref", "Worker.Hire_Date")
    for ok in ("wql:allActiveEmployees", "wql:any", "report:period_close", "external:release_notes"):
        assert check_format("source_ref", ok) is None, ok
    for bad in ("WQL allActiveEmployees", "report:Period Close", "tenant:x", "core_implementation_service_get_x"):
        assert check_format("source_ref", bad), bad
    assert check_format("typed_ref", "column:worker.hire_date") is None


def test_both_libraries_conform(reports):
    for lib, rep in reports.items():
        assert rep["contract_version"] == "1.1"
        assert rep["summary"]["errors"] == 0, [i for i in rep["issues"] if i["severity"] == "error"]
        fmt = sum(k["format_fail_rows"] for f in rep["files"] for k in f["keys"])
        assert fmt == 0, lib


def test_existing_kb_manifests_stay_on_1_0():
    for kb in ("hr", "psa", "finance"):
        assert json.load(open(ROOT / "kb" / "snapshot" / kb / "kb_manifest.json"))["contract_version"] == "1.0"


def test_every_check_has_counts_and_disagreements_are_listed(reports):
    rep = reports["assessment"]
    checks = rep["library"]["checks"]
    assert len(checks) == 72 and len({c["check_id"] for c in checks}) == 72
    for c in checks:
        assert c["columns_resolved"] <= c["columns"] and c["op_ids_resolved"] <= c["op_ids"]
        assert c["computed"] in libraries.ORDER
    differ = {c["check_id"] for c in checks if c["computed"] != c["stated"]}
    listed = {i["message"].split(":")[0] for i in rep["issues"] if i["code"] == "map_support_differs"}
    assert differ == listed and rep["library"]["summary"]["disagreements"] == len(differ)
    by = {c["check_id"]: c for c in checks}
    assert by["ORG-01"]["computed"] == "supported" and by["ORG-01"]["columns_resolved"] == 7   # 3 line + 4 project (ASM-021)
    assert by["FIN-04"]["computed"] == "not_in_map"          # journals are not in the catalog
    assert by["PSA-02"]["stub_tables"]                        # project tables are stubs


def test_concepts_match_the_engines_own_check(reports):
    """Count from concepts.yaml itself with the engine's catalog.column, independent of concepts.csv."""
    sys.path.insert(0, str(ROOT / "engine"))
    from ie import catalog
    try:
        import yaml
        concepts = yaml.safe_load(open(ROOT / "engine" / "knowledge" / "concepts.yaml"))
    except ImportError:   # the main pipeline has no YAML parser; source.json pins the CSV to the yaml's hash
        import csv
        concepts = {}
        for r in csv.DictReader(open(ROOT / "kb" / "library" / "integration" / "concepts.csv", encoding="utf-8")):
            c = concepts.setdefault(r["concept_id"], {"workday": []})
            if r["rank"] != "0":
                t, _, col = r["column_ref"].partition(".")
                c["workday"].append({"table": r["table_id"], "column": col})
    engine_ok = {cid for cid, c in concepts.items()
                 if c.get("workday") and all(s.get("table") and s.get("column") and catalog.column(s["table"], s["column"])
                                             for s in c["workday"])}
    no_source = {cid for cid, c in concepts.items() if not c.get("workday")}
    lib = reports["integration"]["library"]
    s = lib["summary"]
    assert s["concepts"] == len(concepts)
    assert {c["concept_id"] for c in lib["concepts"] if c["status"] == "resolved"} == engine_ok
    assert {c["concept_id"] for c in lib["concepts"] if c["status"] == "no_workday_source"} == no_source
    assert s["resolved"] + s["partly_resolved"] + s["unresolved"] + s["no_workday_source"] == s["concepts"]


def test_derived_checks_resolve_in_any_order_and_cycles_are_errors(resolver):
    base = dict(pack="x", check="x", tables="worker", column_refs="worker.hire_date", op_ids="", data_sources="wql:any",
                not_in_catalog="", derived_from="", map_support_stated="supported")
    rows = [dict(base, check_id="D2", tables="", column_refs="", derived_from="D1"),
            dict(base, check_id="D1", tables="", column_refs="", derived_from="P1"),
            dict(base, check_id="P1"),
            dict(base, check_id="C1", tables="", column_refs="", derived_from="C2"),
            dict(base, check_id="C2", tables="", column_refs="", derived_from="C1")]
    got = {c["check_id"]: (c["computed"], c.get("cycle", False)) for c in libraries.check_support(rows, resolver, {"worker": 99})}
    assert got["D2"] == ("supported", False) and got["D1"] == ("supported", False)
    assert got["C1"] == ("not_in_map", True) and got["C2"] == ("not_in_map", True)


def test_missing_library_file_is_reported_not_a_crash(tmp_path, resolver):
    import shutil
    d = tmp_path / "assessment"
    shutil.copytree(libraries.kb_dir("assessment"), d)
    (d / "checks.csv").unlink()
    rep = validate.validate(d, json.load(open(d / "kb_manifest.json")), resolver)
    assert any(i["code"] == "missing_file" for i in rep["issues"]) and "library" not in rep


def test_concept_copy_is_current():
    src = json.load(open(ROOT / "kb" / "library" / "integration" / "source.json"))
    got = hashlib.sha256((ROOT / src["master"]).read_bytes()).hexdigest()
    assert got == src["sha256"], "engine/knowledge/concepts.yaml changed: run python3 -m kb.integration_concepts and regenerate the manifest"


def test_published_checks_match_the_report(reports):
    import duckdb
    p = ROOT / "data" / "assessment_checks.parquet"
    if not p.exists():
        pytest.skip("run pipeline/run.sh first")
    got = dict(duckdb.sql(f"select check_id, map_support from '{p}'").fetchall())
    assert got == {c["check_id"]: c["computed"] for c in reports["assessment"]["library"]["checks"]}
    n = duckdb.sql(f"""select count(*) from '{p}' c cross join unnest(c.tables) as t(table_name)
                       join '{ROOT / 'data' / 'domains.parquet'}' d on d.table_name = t.table_name
                       where c.check_id = 'ORG-01'""").fetchall()[0][0]
    assert n > 0


# ---- ASM-006: the setup layer ----

def test_setup_layer_names_what_every_partial_check_is_missing(reports):
    lib = reports["assessment"]["library"]
    setup = {o["setup_id"]: o for o in lib["setup_objects"]}
    import csv
    rows = list(csv.DictReader(open(libraries.kb_dir("assessment") / "checks.csv", encoding="utf-8")))
    partial = [r for r in rows if r["map_support_stated"] == "partial" and not r["derived_from"]]
    assert len(partial) >= 20
    for r in partial:
        assert r["setup_needed"], r["check_id"]
    for c in lib["checks"]:
        for s in c["setup_needed"]:
            assert s in setup, (c["check_id"], s)
    for o in setup.values():
        assert o["evidence"] in libraries.EVIDENCE and o["source"] in ("catalog", "workday_docs", "inferred")
        assert o["read_path"]


def test_minimum_setup_objects_have_a_documented_read_path(reports):
    setup = {o["setup_id"]: o for o in reports["assessment"]["library"]["setup_objects"]}
    for need in ("compensation_grade_ranges", "bp_definitions_and_steps", "domain_security_policies", "bp_security_policies"):
        assert setup[need]["readable"], need
    # The Finance capture is the first evidenced read path, with its limits stated.
    dsp = setup["domain_security_policies"]
    assert dsp["evidence"] == "evidenced" and "truncated" in dsp["limits"]


def test_with_setup_never_lowers_support_and_lifts_the_count(reports):
    lib = reports["assessment"]["library"]
    for c in lib["checks"]:
        assert libraries.ORDER[c["with_setup"]] >= libraries.ORDER[c["computed"]], c["check_id"]
        if c["setup_gaps"]:
            assert c["with_setup"] != "supported" or c["computed"] == "supported", c["check_id"]
    s = lib["summary"]
    assert s["with_setup_supported"] > s["computed_supported"]


def test_with_setup_rules():
    setup = {"a": {"setup_id": "a", "evidence": "evidenced", "readable": True, "evidence_areas": ["all"]},
             "b": {"setup_id": "b", "evidence": "documented", "readable": True},
             "n": {"setup_id": "n", "evidence": "none", "readable": False}}
    base = dict(pack="p", tables=1, columns=0, derived_from=[])
    checks = [dict(base, check_id="X1", computed="partial"), dict(base, check_id="X2", computed="not_in_map"),
              dict(base, check_id="X3", computed="not_in_map"), dict(base, check_id="X4", computed="partial"),
              dict(base, check_id="X5", computed="partial"),
              dict(base, check_id="D", computed="partial", tables=0, derived_from=["X1", "X2"]),
              dict(base, check_id="E", computed="partial", tables=0, derived_from=["X1", "X3"])]
    libraries.with_setup(checks, {"X1": ["a"], "X2": ["a", "b"], "X3": ["n"], "X4": ["a", "n"], "X5": ["a", "typo"],
                                  "E": ["b"]}, setup)
    got = {c["check_id"]: (c["with_setup"], c["setup_basis"]) for c in checks}
    assert got == {"X1": ("supported", "evidenced"), "X2": ("supported", "documented"), "X3": ("not_in_map", ""),
                   "X4": ("partial", "evidenced"), "X5": ("partial", "evidenced"), "D": ("supported", ""),
                   "E": ("partial", "documented")}
    assert next(c for c in checks if c["check_id"] == "X5")["setup_gaps"] == ["typo"]


def test_finance_only_evidence_is_not_evidence_for_other_packs(reports):
    checks = {c["check_id"]: c for c in reports["assessment"]["library"]["checks"]}
    assert checks["SEC-03"]["setup_basis"] == "documented"      # BP security policies were read for Finance only
    assert checks["FIN-02"]["setup_basis"] == "evidenced"      # worktags were read for Finance


def test_unknown_setup_is_an_error(tmp_path, resolver):
    import shutil
    d = tmp_path / "assessment"
    shutil.copytree(libraries.kb_dir("assessment"), d)
    p = d / "checks.csv"
    p.write_text(p.read_text(encoding="utf-8").replace("compensation_grade_ranges", "no_such_setup", 1), encoding="utf-8")
    _, issues = libraries.assessment(d, resolver, ROOT / "data")
    assert any(i[2] == "unknown_setup" for i in issues)
