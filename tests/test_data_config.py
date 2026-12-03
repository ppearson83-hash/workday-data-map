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


def test_empty_tables_and_nothing_in_scope_are_skipped_never_green():
    rows, extra, audits, _ = st.build()
    extra = dict(extra, worker_record=[], report_field=[r for r in extra["report_field"] if r["used_by"] == "report"])
    res = by_id(run.run(rows, extra, st.AS_OF, audit_rows=audits))
    assert res["HC-D-019"]["status"] == "skipped" and "worker_record" in res["HC-D-019"]["reason"]
    cfg = {x["id"]: x for x in res["HC-C-023"]["rules"]}
    assert cfg["ASM-CFG-02"]["status"] == "skipped" and cfg["ASM-CFG-02"]["reason"] == "nothing in scope to check"


def test_unknown_objects_null_flags_and_blank_keys():
    rows, extra, _, _ = st.build()
    ids = [r["id"] for r in rows]
    extra = dict(extra)
    extra["org_object"] = [o for o in extra["org_object"] if o["object"] != "LOC-OLD"]  # 3 workers now on an unknown site
    extra["org_object"].append({"kind": "job_profile", "object": "JP-9", "active": None})
    recs = [dict(r) for r in extra["worker_record"]]
    recs[0]["person_key"], recs[1]["person_key"], recs[2]["person_key"] = " ", "", None  # blanks are not one person
    recs.append(dict(recs[10], worker="T9100", active=None))                             # same person, active unknown
    recs.append(dict(recs[11], worker="T9101", hired=None))                              # no hire date
    extra["worker_record"] = recs
    r = {x["id"]: x for x in engine.run_pack(run.engine_pack("data_config"), rows, st.AS_OF, extra=extra)["results"]}
    assert r["ASM-DQ-04"]["metric"] == 7
    loc = next(d for d in r["ASM-DQ-04"]["detail"] if d["measure"] == "location")
    assert (loc["inactive_objects"], loc["unknown_objects"]) == (0, 1)
    pairs = {d["measure"]: d["pairs"] for d in r["ASM-DQ-03"]["detail"]}
    assert sum(pairs.values()) == 4 and pairs["one record active"] == 2  # 2 planted + 2 added, none lost to NULL
    dates = {d["measure"]: d["records"] for d in r["ASM-DQ-02"]["detail"]}
    assert dates["no hire date"] == 1 and dates["duplicate person pairs"] == 4
    assert ids[0] not in json.dumps(r)


def test_page_sentences_hold_for_clean_and_partial_runs():
    rows, extra, audits, _ = st.build()
    clean = dict(extra, worker_record=[dict(r, terminated=None, original_hire="2020-01-01", age_at_hire=30,
                                            person_key=f"k{i}", active=1, hired="2020-01-01")
                                       for i, r in enumerate(extra["worker_record"])],
                 report_field=[r for r in extra["report_field"] if "Deprecated" not in r["field"] and "Do Not Use" not in r["field"]])
    del clean["org_object"]
    res = run.run(rows, clean, st.AS_OF, audit_rows=audits, pack_results={"HC-C-024": {"status": "red"}})
    page = pack_page.render(res, sample=True)
    assert "No duplicate people and no impossible dates" in page and "No report, calculated field or interface" in page
    assert "Retired objects were not checked" in page and "0 active workers" not in page
    assert "as scored by an earlier run of its pack" in page and "0 of 0 counted" not in page
    assert "3.0% of 134 records" in pack_page.sample()  # a share is printed as a share
