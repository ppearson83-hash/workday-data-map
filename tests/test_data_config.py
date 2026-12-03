"""TH-010: the data quality and configuration integrity pack joins existing rules and adds none of its own."""
import csv, json, pathlib, re, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "health" / "dataconfig")]
import pack_run as run  # noqa: E402
import sample_tenant as st  # noqa: E402
import pack_page  # noqa: E402
from pack_run import engine, na  # noqa: E402

SETUP = {r["setup_id"] for r in csv.DictReader(open(ROOT / "kb/library/assessment/setup_objects.csv", encoding="utf-8"))}


@pytest.fixture(scope="module")
def sample():
    rows, extra, audits, call = st.build()
    return run.run(rows, extra, st.AS_OF, audit_rows=audits, call=call, salt="t")


def by_id(res):
    return {r["id"]: r for r in res["results"]}


def test_pack_covers_the_th010_checks_with_references_only():
    ids = [c["id"] for c in run.PACK["checks"]]
    assert ids == ["HC-D-019", "HC-D-020", "HC-C-023", "HC-C-024", "HC-C-027", "HC-C-028", "HC-C-029", "HC-C-030"]
    for c in run.PACK["checks"]:
        assert set(c) <= {"id", "source", "rules", "pack", "setup_object"}  # no SQL, no thresholds, no rows
        assert c["id"] in run.CATALOGUE


def test_hc_d_019_and_020_are_the_engine_dq_rules_not_copies(sample):
    refs = {c["id"]: c.get("rules") for c in run.PACK["checks"]}
    cats = {cid: {run.rule(r)["catalogue_ref"] for r in refs[cid]} for cid in ("HC-D-019", "HC-D-020")}
    assert cats == {"HC-D-019": {"DQ-01"}, "HC-D-020": {"DQ-02", "DQ-04"}}
    assert ["people", "ASM-DQ-01"] in refs["HC-D-020"]  # the people pack's own rule, the one team sheets use
    # the status is the engine's own result for those rules
    rows, extra, _, _ = st.build()
    eng = {r["id"]: r for p in ("people", "data_config") for r in engine.run_pack(run.engine_pack(p), rows, st.AS_OF, extra=extra)["results"]}
    for cid in ("HC-D-019", "HC-D-020", "HC-C-023"):
        for x in by_id(sample)[cid]["rules"]:
            assert (x["status"], x["metric"]) == (eng[x["id"]]["status"], eng[x["id"]]["metric"])
    # no SQL anywhere in the joined pack or its code
    assert "SELECT" not in (ROOT / "health/dataconfig/pack.json").read_text()
    assert "SELECT" not in (ROOT / "health/dataconfig/pack_run.py").read_text()


def test_every_planted_finding_is_found_exactly(sample):
    res = by_id(sample)
    assert {k: r["status"] for k, r in res.items()} == st.PLANTED
    rules = {x["id"]: (x["status"], x["metric"]) for r in sample["results"] for x in r.get("rules", [])}
    for rid, want in st.RULES.items():
        assert rules[rid] == want
    assert run.health_results(sample)["HC-C-028"] == {"status": "red"}


def test_native_audits_import_through_th002_with_config_only(sample):
    src = (ROOT / "assessment/controls/native_audit.py").read_text()
    assert not re.search(r"HC-[CDI]-\d{3}|Tenant Analyzer|Calculated Field|Condition Rule|Organization", src)
    audits = {e["id"]: e for e in run.AUDITS["checks"]}
    for cid in ("HC-C-028", "HC-C-029", "HC-C-030"):
        assert set(audits[cid]) <= {"id", "reports", "columns", "notes"}
        a = by_id(sample)[cid]["audit"]
        assert a["rule_type"] == "NativeAudit" and all(r["status"] == "read" for r in a["reports"])
        assert na.check_stored(a) is a  # stored form: ids and hashes only
    names = {r["report"] for cid in ("HC-C-028", "HC-C-029", "HC-C-030") for r in by_id(sample)[cid]["audit"]["reports"]}
    assert {"Tenant Analyzer Validations", "Calculated Field Exception Audit", "Condition Rule Exception Audit",
            "Organization Exception Audit"} <= names
    # a passed Tenant Analyzer validation is not a finding
    assert by_id(sample)["HC-C-030"]["audit"]["counts"] == {"Critical": 0, "Warning": 5, "Information": 1}


def test_configuration_findings_link_to_asm006_setup_objects(sample):
    for c in run.PACK["checks"]:
        assert c.get("setup_object") is None or c["setup_object"] in SETUP
    for e in run.AUDITS["checks"]:
        for r in e["reports"]:
            assert r.get("setup_object") is None or r["setup_object"] in SETUP, r["name"]
    linked = {r["name"]: r.get("setup_object") for e in run.AUDITS["checks"] for r in e["reports"]}
    for cid in ("HC-C-027", "HC-C-028", "HC-C-029"):
        for f in by_id(sample)[cid]["audit"]["findings"]:
            assert f["setup_object"] == linked[f["report"]]
    assert {f["setup_object"] for f in by_id(sample)["HC-C-027"]["audit"]["findings"]} == {"bp_definitions_and_steps"}
    bad = dict(by_id(sample)["HC-C-027"]["audit"])
    bad["findings"] = [dict(bad["findings"][0], setup_object="Planted Person-One")]
    with pytest.raises(ValueError):
        na.check_stored(bad)


def test_a_missing_table_is_skipped_never_green():
    rows, extra, audits, call = st.build()
    del extra["report_field"], extra["org_object"]
    res = by_id(run.run(rows, extra, st.AS_OF, audit_rows=audits))
    assert res["HC-C-023"]["status"] == "skipped" and "report_field" in res["HC-C-023"]["reason"]
    assert res["HC-D-020"]["status"] == "skipped"  # ASM-DQ-01 ran, ASM-DQ-04 could not: not green
    assert res["HC-C-024"]["status"] == "skipped"  # no call and no pack run
    assert run.health_results({"results": [dict(res["HC-C-023"])]})["HC-C-023"]["status"] == "skipped"


def test_results_and_page_hold_no_worker_id_or_person_key(sample):
    rows, extra, _, _ = st.build()
    secret = {r["id"] for r in rows} | {r["person_key"] for r in extra["worker_record"]} | \
             {r["report"] for r in extra["report_field"]}
    text = json.dumps(sample) + pack_page.render(sample, sample=True)
    assert not [s for s in secret if re.search(rf"\b{re.escape(s)}\b", text)]
    assert "Synthetic:" not in json.dumps(sample)  # Workday's problem text never stored


def test_every_check_and_chart_carries_why_and_what_to_do(sample):
    for r in sample["results"]:
        assert r["why_it_matters"] and r["next_step"]
    with pytest.raises(pack_page.MissingInsight if hasattr(pack_page, "MissingInsight") else ValueError):
        pack_page.chart("x", "", "found", "", "do", "")
    page = pack_page.render(sample, sample=True)
    assert page.count('class="ds-chart ds-card"') == 5 and page.count("ds-insight--") >= 8


def test_sample_page_is_current():
    assert (ROOT / "health/dataconfig/sample.html").read_text() == pack_page.sample()


def test_engine_refuses_bad_extra_values():
    rows = st.build()[0]
    with pytest.raises(ValueError):
        engine.run_pack(run.engine_pack("data_config"), rows, st.AS_OF, extra={"assignment": [{"worker": "W0001", "kind": "team", "object": "X"}]})
    with pytest.raises(ValueError):
        engine.run_pack(run.engine_pack("data_config"), rows, st.AS_OF,
                        extra={"worker_record": [{"worker": "W0001", "hired": "2020-01-01", "person_key": "W0002", "active": 1}]})
