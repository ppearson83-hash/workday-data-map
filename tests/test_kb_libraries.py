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
    assert len(checks) == 62 and len({c["check_id"] for c in checks}) == 62
    for c in checks:
        assert c["columns_resolved"] <= c["columns"] and c["op_ids_resolved"] <= c["op_ids"]
        assert c["computed"] in libraries.ORDER
    differ = {c["check_id"] for c in checks if c["computed"] != c["stated"]}
    listed = {i["message"].split(":")[0] for i in rep["issues"] if i["code"] == "map_support_differs"}
    assert differ == listed and rep["library"]["summary"]["disagreements"] == len(differ)
    by = {c["check_id"]: c for c in checks}
    assert by["ORG-01"]["computed"] == "supported" and by["ORG-01"]["columns_resolved"] == 3
    assert by["FIN-04"]["computed"] == "not_in_map"          # journals are not in the catalog
    assert by["PSA-02"]["stub_tables"]                        # project tables are stubs


def test_concepts_match_the_engines_own_check(reports):
    sys.path.insert(0, str(ROOT / "engine"))
    from ie import catalog
    import csv
    rows = list(csv.DictReader(open(ROOT / "kb" / "library" / "integration" / "concepts.csv", encoding="utf-8")))
    by = {}
    for r in rows:
        by.setdefault(r["concept_id"], []).append(r)
    engine_ok = {cid for cid, rs in by.items() if all(r["rank"] != "0" and catalog.column(*r["column_ref"].split(".", 1)) for r in rs)}
    s = reports["integration"]["library"]["summary"]
    assert s["concepts"] == len(by) == json.load(open(ROOT / "kb" / "library" / "integration" / "source.json"))["concepts"]
    assert s["resolved"] == len(engine_ok)
    assert s["resolved"] + s["partly_resolved"] + s["unresolved"] + s["no_workday_source"] == s["concepts"]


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
