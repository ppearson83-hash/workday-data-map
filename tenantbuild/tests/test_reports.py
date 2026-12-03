"""TB-009 report library, offline: definitions in the engine's report shape for every package's report pack, field
names checked against the reporting catalog, a guided build checklist, a RaaS capture request that never names the
owner, and a check that records row counts and missing columns without copying a row."""
import gzip, importlib.util, json, os, re, sys
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from tb import cli, reports as R   # noqa: E402

CAT = R.catalogue()
PACKS = sorted(CAT["report_packs"])


def all_defs():
    return [d for p in PACKS for d in R.load(p)]


def test_every_package_report_pack_has_definitions_in_the_engine_shape():
    used = {p["report_pack"] for p in CAT["packages"] if p["report_pack"]}
    assert used <= set(PACKS)
    for pack in PACKS:
        defs = R.load(pack)
        assert defs, pack
        assert CAT["report_packs"][pack]["reports"] == [d["title"] for d in defs]
        for rel in CAT["report_packs"][pack]["definitions"]:
            assert rel.startswith(f"reports/{pack}/") and rel.endswith(".json")
    # every definition file on disk is listed, so none is silently skipped
    on_disk = {os.path.relpath(os.path.join(dp, f), HERE) for dp, _, fs in os.walk(R.REPORTS) for f in fs if f.endswith(".json")}
    assert on_disk == {rel for p in PACKS for rel in CAT["report_packs"][p]["definitions"]}
    names = [d["report_name"] for d in all_defs()]
    assert len(names) == len(set(names))


def test_proves_names_real_package_steps():
    steps = {f"{p['id']}.{s['id']}" for p in CAT["packages"] for s in p["steps"]}
    for d in all_defs():
        assert d["proves"] and set(d["proves"]) <= steps, d["report_name"]


def test_fields_and_domains_come_from_the_reporting_catalog():
    duckdb = pytest.importorskip("duckdb")
    rows = duckdb.connect().sql(
        f"select table_name || '.' || column_name, field, column_domains, len(ref_tables) > 0 "
        f"from '{os.path.join(ROOT, 'data', 'columns.parquet')}'").fetchall()
    cat = {k: (f, d, r) for k, f, d, r in rows}
    for d in all_defs():
        for c in d["columns"]:
            assert c["catalog"] in cat, (d["report_name"], c["catalog"])
            field, domains, ref = cat[c["catalog"]]
            assert c["field"] == field and c["domain"] in domains and c["reference_field"] == ref, (d["report_name"], c)
            assert c["path"] == d["primary_business_object"] and c["calculated_field"] is None
            # the checklist grants the integration user this domain, so it must be the narrow reporting one, never a
            # vendor service, development or payroll domain that happens to cover the field too
            assert not re.search(r"Service$|Development|Audits:|hiredscore|Beacon|Payroll|Affordable Care", c["domain"]), c
        assert d["columns"][0]["xml_alias"] == "workday_id"   # every report names each object it returns


def test_a_bad_definition_is_refused():
    good = R.load("jobs_reports")[0]
    for bad in ({**good, "report_name": "Jobs Report"}, {**good, "enable_as_web_service": False},
                {**good, "columns": [good["columns"][0], good["columns"][0]]}, {k: v for k, v in good.items() if k != "proves"}):
        with pytest.raises(R.ReportError):
            R.check_shape(bad, "x")


def test_checklist_lists_every_field_and_the_request_never_names_the_owner(tmp_path):
    for pack in PACKS:
        md = R.checklist(pack)
        for d in R.load(pack):
            assert f"`{d['report_name']}`" in md and f"`{d['data_source']}`" in md
            assert all(f"| {c['field']} | `{c['xml_alias']}` |" in md for c in d["columns"])
        req = R.capture_request(pack)
        assert [set(i) for i in req["items"]] == [{"name", "report", "params"}] * len(req["items"])
        assert all(i["report"].startswith("{{tenant:report_owner}}/TB_") for i in req["items"])
    assert cli.main(["cli", "reports", "hr_reports", str(tmp_path)]) == 0
    assert json.load(open(tmp_path / "capture-request.json"))["items"][0]["name"] == "tb_report_hr_active_workers"


def write_run(run, items):
    """A capture run as capture/bulk.py writes it: manifest.json plus gzipped JSON lines per item."""
    os.makedirs(run, exist_ok=True)
    manifest = []
    for name, status, rows in items:
        rec = {"name": name, "status": status}
        if status == "ok":
            fn = f"{name}.0.jsonl.gz"
            with gzip.open(os.path.join(run, fn), "wt") as f:
                f.write("".join(json.dumps(r) + "\n" for r in rows))
            rec["parts"] = [{"file": fn, "row_count": len(rows)}]
        else:
            rec["error"] = "HTTP 404: report not found"
        manifest.append(rec)
    json.dump({"items": manifest}, open(os.path.join(run, "manifest.json"), "w"))


def test_the_check_records_counts_and_columns_not_seen_but_no_rows(tmp_path):
    locs, orgs = R.load("foundation_reports")
    full = {c["xml_alias"]: "Fictional Site 1" for c in locs["columns"]}
    write_run(tmp_path / "run", [(R.item_name(locs), "ok", [full, full, full]),
                                 (R.item_name(orgs), "ok", [{"workday_id": "x1", "subtype": "Team"}])])
    rep = R.verify("foundation_reports", tmp_path / "run")
    by = {r["report_name"]: r for r in rep["reports"]}
    assert by[locs["report_name"]] == {"report_name": locs["report_name"], "proves": locs["proves"], "status": "ok",
                                       "row_count": 3, "columns_not_seen": []}
    # RaaS leaves blank values out: a column no row carries is listed, not failed
    assert by[orgs["report_name"]]["status"] == "ok" and "supervisory_manager" in by[orgs["report_name"]]["columns_not_seen"]
    assert rep["ok"] and "Fictional Site 1" not in json.dumps(rep) and "x1" not in json.dumps(rep)
    # an error, an empty report and a report not in the run each fail, and say so plainly
    write_run(tmp_path / "run2", [(R.item_name(locs), "error", None), (R.item_name(orgs), "ok", [])])
    rep2 = R.verify("foundation_reports", tmp_path / "run2")
    assert [r["status"] for r in rep2["reports"]] == ["error", "empty"] and not rep2["ok"]
    write_run(tmp_path / "run3", [])
    assert {r["status"] for r in R.verify("foundation_reports", tmp_path / "run3")["reports"]} == {"not_run"}


def test_check_results_never_land_in_the_repository(tmp_path):
    with pytest.raises(R.ReportError):
        R.write_private(os.path.join(HERE, "report-check.json"), {})
    R.write_private(str(tmp_path / "store" / "check.json"), {"ok": True})
    assert json.load(open(tmp_path / "store" / "check.json")) == {"ok": True}


def test_capture_fills_the_report_owner_from_the_private_setting():
    spec = importlib.util.spec_from_file_location("bulk", os.path.join(ROOT, "capture", "bulk.py"))
    bulk = importlib.util.module_from_spec(spec); spec.loader.exec_module(bulk)
    assert bulk.report_path("{{tenant:report_owner}}/TB_Foundation_Locations", {"report_owner": "owner1"}) == "owner1/TB_Foundation_Locations"
    assert bulk.report_path("someone/Report", {}) == "someone/Report"
    for path, s in (("{{tenant:report_owner}}/TB_X", {"report_owner": ""}), ("{{tenant:other}}/TB_X", {"report_owner": "o"}),
                    ("a/b/c", {}), ("../TB_X", {}), ("o/TB_X?format=xml", {}), ("o/TB_X#x", {}), ("o/..", {})):
        with pytest.raises(RuntimeError):
            bulk.report_path(path, s)


def test_every_pack_request_passes_the_capture_handoff_check():
    """Stage 1 of the capture workflow checks a request's shape before handing it over (.github/scripts/handoff.py)."""
    spec = importlib.util.spec_from_file_location("handoff", os.path.join(ROOT, ".github", "scripts", "handoff.py"))
    handoff = importlib.util.module_from_spec(spec); spec.loader.exec_module(handoff)
    for pack in PACKS:
        handoff._capture(R.capture_request(pack))
