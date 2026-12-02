"""Tenant Build offline tests (TB-002..TB-005): no network, synthetic fixtures only."""
import csv, io, json, os, re, sys
import xml.etree.ElementTree as ET
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from tb import client as C, runner, template as T            # noqa: E402
from tb.objects import location                               # noqa: E402
from tb.xsd import Validator                                  # noqa: E402

FIX = os.path.join(HERE, "tests", "fixtures")
GET = open(os.path.join(FIX, "get_locations.xml"), "rb").read()


class Fake:
    """Stands in for the tenant: answers reads from the fixture, records writes, can echo a write into later reads."""

    def __init__(self, apply=False, readback=None):
        self.apply, self.sent, self.calls, self.readback = apply, [], {"read": 0, "write": 0}, readback

    def soap(self, svc, body):
        kind = C.check_soap(svc, C.envelope(body), self.apply)
        self.calls[kind] += 1
        if kind == "write":
            self.sent.append(body)
            return 200, b'<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><wd:Put_Location_Response xmlns:wd="urn:com.workday/bsvc"><wd:Location_Reference><wd:ID wd:type="WID">abc</wd:ID></wd:Location_Reference></wd:Put_Location_Response></env:Body></env:Envelope>'
        if "Request_References" in body and self.readback:
            return 200, self.readback(body)
        return 200, GET


def req(**kw):
    return {"package": "foundation", "steps": ["locations"], "data": {"locations": "tests/fixtures/locations.csv"}, **kw}


def report(out):
    return json.load(open(os.path.join(out, "report.json")))["steps"][0]


def test_template_rejects_bad_rows_with_reasons_and_keeps_the_rest():
    t = T.load("location")
    rows, rejects = T.read(t, open(os.path.join(FIX, "locations.csv")).read())
    assert [r["values"]["location_id"] for r in rows] == ["FX_HQ", "FX_SAME", "FX_NEW"]
    bad = {r["key"]: r["errors"] for r in rejects}
    assert any("Name: required" in e for e in bad["FX_BAD"])
    assert any("Usage: 'Spaceport'" in e for e in bad["FX_BAD"])
    assert any("Currency" in e for e in bad["FX_BAD"]) and any("Country" in e for e in bad["FX_BAD"])
    assert any("duplicate key FX_NEW" in e for e in bad["FX_NEW"])
    assert rows[2]["values"]["usage"] == ["BUSINESS SITE", "PAYROLL TAX"]
    assert rows[0]["values"]["hours"] == "Standard_Hours_40"   # default filled in


def test_template_header_errors_name_the_columns():
    with pytest.raises(ValueError, match="unknown column.*Colour.*missing required.*Name"):
        T.read(T.load("location"), "Location ID,Colour\nX,red\n")


def test_blank_template_and_guide_cover_every_column():
    t = T.load("location")
    head = next(csv.reader(io.StringIO(T.blank_csv(t))))
    assert head == [c["label"] for c in t["columns"]]
    g = T.guide_md(t)
    assert all(c["label"] in g for c in t["columns"])


def test_plan_creates_updates_skips_and_blocks_contact_loss(tmp_path):
    rc = runner.run(Fake(), req(), str(tmp_path), apply=False)
    s = report(tmp_path)
    acts = {i["key"]: i["action"] for i in s["items"]}
    assert acts == {"FX_HQ": "blocked", "FX_SAME": "same", "FX_NEW": "create"}
    hq = next(i for i in s["items"] if i["key"] == "FX_HQ")
    assert "Email_Address_Data" in hq["reason"] and hq["changes"]["name"]["to"] == "Fixture HQ renamed"
    assert len(s["rejected"]) == 2 and rc == 1   # blocked and rejected rows make the run not ok


def test_plan_never_writes(tmp_path):
    f = Fake()
    runner.run(f, req(allow_unowned_replace=True), str(tmp_path), apply=False)
    assert f.sent == [] and f.calls["write"] == 0
    assert {i["key"]: i["action"] for i in report(tmp_path)["items"]}["FX_HQ"] == "update"


def test_apply_writes_once_reads_back_and_chains_the_ledger(tmp_path):
    def back(body):   # the tenant now holds exactly what was planned for the requested key
        key = re.search(r'Location_ID">([^<]+)<', body).group(1)
        src = GET.decode().replace("FX_SAME", key)
        if key == "FX_NEW":
            src = src.replace("Fixture Same", "Fixture New").replace("2 Fixture Way", "3 Fixture Way").replace(
                '<wd:Location_Usage_Reference><wd:ID wd:type="Location_Usage_ID">BUSINESS SITE</wd:ID></wd:Location_Usage_Reference>\n<wd:Location_Type',
                '<wd:Location_Usage_Reference><wd:ID wd:type="Location_Usage_ID">BUSINESS SITE</wd:ID></wd:Location_Usage_Reference><wd:Location_Usage_Reference><wd:ID wd:type="Location_Usage_ID">PAYROLL TAX</wd:ID></wd:Location_Usage_Reference>\n<wd:Location_Type')
        return src.encode()
    f = Fake(apply=True, readback=back)
    runner.run(f, req(), str(tmp_path), apply=True)
    s = report(tmp_path)
    new = next(i for i in s["items"] if i["key"] == "FX_NEW")
    assert len(f.sent) == 1 and 'wd:Add_Only="true"' in f.sent[0]
    assert new["verified"] is True, new.get("readback_mismatch")
    lines = [json.loads(x) for x in open(tmp_path / "ledger.jsonl")]
    assert [x["event"] for x in lines] == ["sending", "sent", "verified"]
    assert lines[1]["prev_hash"] == lines[0]["hash"] and lines[2]["prev_hash"] == lines[1]["hash"]
    assert all("Fixture" not in json.dumps(x) for x in lines)   # keys and hashes only, no record values


def test_apply_flags_a_readback_that_differs(tmp_path):
    f = Fake(apply=True, readback=lambda body: GET.replace(b"FX_SAME", b"FX_NEW"))
    rc = runner.run(f, req(), str(tmp_path), apply=True)
    new = next(i for i in report(tmp_path)["items"] if i["key"] == "FX_NEW")
    assert new["verified"] is False and "address_line_1" in new["readback_mismatch"] and rc == 1


def test_write_budget_blocks_extra_writes(tmp_path):
    f = Fake(apply=True, readback=lambda body: GET)
    runner.run(f, req(max_writes=0), str(tmp_path), apply=True)
    assert f.sent == []
    assert "write budget" in next(i for i in report(tmp_path)["items"] if i["key"] == "FX_NEW")["reason"]


def test_client_refuses_writes_off_the_list_and_writes_in_preview():
    put = C.envelope(location.build({"location_id": "X", "name": "X", "usage": ["BUSINESS SITE"], "time_zone": "US/Central",
                                     "currency": "USD", "address_line_1": "a", "city": "b", "country": "US"}, True))
    assert C.check_soap("Human_Resources", put, apply=True) == "write"
    with pytest.raises(C.Refused, match="preview"):
        C.check_soap("Human_Resources", put, apply=False)
    hire = C.envelope('<wd:Hire_Employee_Request/>')
    with pytest.raises(C.Refused, match="not on tenantbuild/ops.json"):
        C.check_soap("Staffing", hire, apply=True)
    two = C.envelope('<wd:Get_Locations_Request/><wd:Put_Location_Request/>')
    with pytest.raises(C.Refused, match="exactly one"):
        C.check_soap("Human_Resources", two, apply=True)
    assert C.check_soap("Human_Resources", C.envelope('<wd:Get_Locations_Request/>'), apply=False) == "read"


def test_built_request_matches_workday_schema_and_validator_catches_order():
    v = Validator(open(os.path.join(HERE, "schemas", "Human_Resources.Put_Location.xsd")).read())
    vals = {"location_id": "X", "name": "X", "usage": ["BUSINESS SITE"], "type": "Local_Office", "hours": "Standard_Hours_40",
            "time_zone": "US/Central", "locale": "en_US", "currency": "USD", "address_line_1": "a", "address_line_2": "b",
            "city": "c", "region": "TX", "postal_code": "1", "country": "US", "inactive": False}
    body = location.build(vals, add_only=False)
    el = lambda b: ET.fromstring(f'<x xmlns:wd="urn:com.workday/bsvc">{b}</x>')[0]
    assert v.validate(el(body)) == []
    swapped = body.replace("<wd:Location_ID>X</wd:Location_ID><wd:Location_Name>X</wd:Location_Name>",
                           "<wd:Location_Name>X</wd:Location_Name><wd:Location_ID>X</wd:Location_ID>")
    assert v.validate(el(swapped))
    no_name = body.replace("<wd:Location_Name>X</wd:Location_Name>", "")
    assert any("Location_Name" in e for e in v.validate(el(no_name)))


def test_write_ops_are_tiered_and_never_human_only():
    sys.path.insert(0, ROOT)
    from security import check_policy as cp
    tiers = {r["operation"]: r["tier"] for r in cp.read_csv(cp.AUT / "workday_write_ops.csv")}
    for op in C.write_ops():
        assert tiers.get(op) in ("rule_completed", "draft_only"), op
        assert not cp.HUMAN_ONLY_NAME.search(op), op


def test_catalogue_is_a_dag_and_ready_steps_have_templates_and_demo_data():
    cat = runner.catalogue()
    ids = {p["id"] for p in cat["packages"]}
    for p in cat["packages"]:
        assert set(p["depends_on"]) <= ids
        for s in p["steps"]:
            assert s["method"] in ("api", "eib", "guided", "delivered") and s["status"] in ("ready", "next", "planned")
            if s["status"] == "ready" and s["method"] == "api":
                assert s["operation"] in C.write_ops()
            if s["status"] == "ready" and s["method"] == "eib":   # a person loads it: Tenant Build may never send it
                assert s["operation"] not in C.write_ops()
            if s["status"] == "ready" and (s["method"] != "guided" or s.get("template")):
                T.load(s["template"]); assert os.path.exists(os.path.join(HERE, s["demo"]))
        assert p["report_pack"] is None or p["report_pack"] in cat["report_packs"]
    order, done = [], set()
    while len(done) < len(ids):   # topological order exists (no cycles)
        nxt = [p["id"] for p in cat["packages"] if p["id"] not in done and set(p["depends_on"]) <= done]
        assert nxt, "dependency cycle"
        done.update(nxt); order += nxt


def test_demo_data_is_fictional():
    for p in runner.catalogue()["packages"]:
        for s in p["steps"]:
            if s.get("demo") and os.path.exists(os.path.join(HERE, s["demo"])):
                rows, rejects = T.read(T.load(s["template"]), open(os.path.join(HERE, s["demo"])).read())
                # the last key part (the record's own name) is a TB_ code or a "TB " name; a domain name is Workday's
                keys = [T.row_key(T.load(s["template"]), r["values"]).split(" | ")[-1] for r in rows]
                assert not rejects and rows and all(re.match(r"TB[_ ]", k) for k in keys)


def test_requests_name_a_fingerprint_never_a_tenant():
    for f in os.listdir(os.path.join(HERE, "requests")):
        r = json.load(open(os.path.join(HERE, "requests", f)))
        assert re.fullmatch(r"[0-9a-f]{12}", r["tenant"]), f


def test_client_refuses_a_smuggled_second_body_or_nested_request():
    smuggle = ('<?xml version="1.0"?><env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="urn:com.workday/bsvc">'
               '<env:Body><wd:Get_Locations_Request/></env:Body><env:Body><wd:Put_Worker_Request/></env:Body></env:Envelope>')
    with pytest.raises(C.Refused, match="exactly one Body"):
        C.check_soap("Human_Resources", smuggle, apply=False)
    header = smuggle.replace("<env:Body><wd:Put_Worker_Request/></env:Body>", "").replace("<env:Body>", "<env:Header/><env:Body>")
    with pytest.raises(C.Refused):
        C.check_soap("Human_Resources", header, apply=False)
    nested = C.envelope("<wd:Get_Locations_Request><wd:Put_Worker_Request/></wd:Get_Locations_Request>")
    with pytest.raises(C.Refused, match="another request"):
        C.check_soap("Human_Resources", nested, apply=False)


def test_discover_refuses_a_get_name_with_markup(tmp_path):
    from tb import discover
    items = discover.run(Fake(), {"items": [{"name": "x", "service": "Human_Resources", "get": "Get_X_Request/><wd:Put_Location"}]}, str(tmp_path))
    assert items[0]["status"] == "error" and "only reads" in items[0]["error"]


def test_update_is_blocked_when_the_location_holds_fields_the_template_does_not_send(tmp_path):
    extra = GET.replace(b"<wd:Inactive>0</wd:Inactive>\n<wd:Time_Profile_Reference><wd:ID wd:type=\"Time_Profile_ID\">Standard_Hours_40</wd:ID></wd:Time_Profile_Reference>\n<wd:Locale_Reference><wd:ID wd:type=\"Locale_ID\">en_US</wd:ID></wd:Locale_Reference>\n<wd:Time_Zone_Reference><wd:ID wd:type=\"Time_Zone_ID\">US/Central</wd:ID></wd:Time_Zone_Reference>\n<wd:Default_Currency_Reference><wd:ID wd:type=\"Currency_ID\">USD</wd:ID></wd:Default_Currency_Reference>\n<wd:Contact_Data><wd:Address_Data wd:Effective_Date=\"2000-01-01\">\n<wd:Country_Reference><wd:ID wd:type=\"ISO_3166-1_Alpha-2_Code\">US</wd:ID></wd:Country_Reference>\n<wd:Address_Line_Data wd:Type=\"ADDRESS_LINE_1\">2 Fixture Way",
                        b"<wd:Inactive>0</wd:Inactive><wd:Latitude>30.1</wd:Latitude>\n<wd:Time_Profile_Reference><wd:ID wd:type=\"Time_Profile_ID\">Standard_Hours_40</wd:ID></wd:Time_Profile_Reference>\n<wd:Locale_Reference><wd:ID wd:type=\"Locale_ID\">en_US</wd:ID></wd:Locale_Reference>\n<wd:Time_Zone_Reference><wd:ID wd:type=\"Time_Zone_ID\">US/Central</wd:ID></wd:Time_Zone_Reference>\n<wd:Default_Currency_Reference><wd:ID wd:type=\"Currency_ID\">USD</wd:ID></wd:Default_Currency_Reference>\n<wd:Contact_Data><wd:Address_Data wd:Effective_Date=\"2000-01-01\">\n<wd:Country_Reference><wd:ID wd:type=\"ISO_3166-1_Alpha-2_Code\">US</wd:ID></wd:Country_Reference>\n<wd:Address_Line_Data wd:Type=\"ADDRESS_LINE_1\">2 Fixture Way")
    assert extra != GET
    recs, _, _ = location.parse(extra)
    assert recs["FX_SAME"]["_unowned"] == {"Latitude": 1}
    class F(Fake):
        def soap(self, svc, body):
            C.check_soap(svc, C.envelope(body), False); return 200, extra
    csv_text = open(os.path.join(FIX, "locations.csv")).read().replace("FX_SAME,Fixture Same", "FX_SAME,Fixture Same renamed")
    p = tmp_path / "in.csv"; p.write_text(csv_text)
    os.makedirs(os.path.join(HERE, "tests", "fixtures", "tmp"), exist_ok=True)
    rel = os.path.join("tests", "fixtures", "tmp", "in.csv")
    open(os.path.join(HERE, rel), "w").write(csv_text)
    try:
        runner.run(F(), req(data={"locations": rel}), str(tmp_path / "o"), apply=False)
    finally:
        os.remove(os.path.join(HERE, rel)); os.rmdir(os.path.join(HERE, "tests", "fixtures", "tmp"))
    same = next(i for i in report(tmp_path / "o")["items"] if i["key"] == "FX_SAME")
    assert same["action"] == "blocked" and "Latitude" in same["reason"]


def test_a_mismatch_stops_the_step_before_the_next_write(tmp_path):
    csv_text = open(os.path.join(FIX, "locations.csv")).read() + "FX_NEW2,Second,Business site,Local office,US/Central,USD,9 Way,Austin,TX,78701,US\n"
    rel = os.path.join("tests", "fixtures", "two_new.csv")
    open(os.path.join(HERE, rel), "w").write(csv_text)
    try:
        f = Fake(apply=True, readback=lambda body: GET)   # read-back never finds the new record
        runner.run(f, req(data={"locations": rel}), str(tmp_path), apply=True)
    finally:
        os.remove(os.path.join(HERE, rel))
    acts = {i["key"]: i for i in report(tmp_path)["items"]}
    assert len(f.sent) == 1 and acts["FX_NEW"]["verified"] is False
    assert acts["FX_NEW2"]["action"] == "not_sent"


def test_data_path_must_stay_inside_tenantbuild(tmp_path):
    rc = runner.run(Fake(), req(data={"locations": "../security/autonomy/rules.csv"}), str(tmp_path), apply=False)
    s = report(tmp_path)
    assert rc == 1 and "inside tenantbuild" in s["result"]


def test_report_is_written_when_the_tenant_read_fails(tmp_path):
    class Down(Fake):
        def soap(self, svc, body):
            return 500, b'<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><env:Fault><faultstring>boom</faultstring></env:Fault></env:Body></env:Envelope>'
    rc = runner.run(Down(), req(), str(tmp_path), apply=False)
    assert rc == 1 and "read failed" in report(tmp_path)["result"]


def test_validator_rejects_elements_outside_the_workday_namespace():
    v = Validator(open(os.path.join(HERE, "schemas", "Human_Resources.Put_Location.xsd")).read())
    el = ET.fromstring('<wd:Put_Location_Request xmlns:wd="urn:com.workday/bsvc" xmlns:z="urn:x"><wd:Location_Data>'
                       '<wd:Location_Name>X</wd:Location_Name><z:Inactive>1</z:Inactive></wd:Location_Data></wd:Put_Location_Request>')
    assert v.validate(el)


# ---- jobs package (TB-006) ----
from tb.objects import job_family, job_family_group, job_profile   # noqa: E402

JOB_GETS = {op: open(os.path.join(FIX, f), "rb").read() for op, f in (
    ("Get_Job_Families", "get_job_families.xml"), ("Get_Job_Family_Groups", "get_job_family_groups.xml"),
    ("Get_Job_Profiles", "get_job_profiles.xml"))}


class JobsFake(Fake):
    def soap(self, svc, body):
        kind = C.check_soap(svc, C.envelope(body), self.apply)
        self.calls[kind] += 1
        if kind == "write":
            self.sent.append(body)
            return 200, b'<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><wd:R xmlns:wd="urn:com.workday/bsvc"><wd:ID wd:type="WID">w</wd:ID></wd:R></env:Body></env:Envelope>'
        op = C.root_operation(C.envelope(body)).replace("_Request", "")
        return 200, JOB_GETS[op]


def jobs_report(tmp_path, **kw):
    out = str(tmp_path / "o")
    rc = runner.run(JobsFake(), {"package": "jobs", **kw}, out)
    return rc, {s["step"]: s for s in json.load(open(os.path.join(out, "report.json")))["steps"]}, out


def test_jobs_plan_orders_families_first_and_blocks_profile_loss(tmp_path):
    rc, steps, out = jobs_report(tmp_path)
    assert list(steps) == ["job_families", "job_family_groups", "job_profiles"]
    fam = {i["key"]: i for i in steps["job_families"]["items"]}
    assert fam["TB_ENG"]["action"] == "update" and set(fam["TB_ENG"]["changes"]) == {"summary"}
    assert fam["TB_DATA"]["action"] == "blocked" and "job profiles in the family" in fam["TB_DATA"]["reason"]
    assert fam["TB_PEOPLE"]["action"] == "create"
    grp = {i["key"]: i for i in steps["job_family_groups"]["items"]}
    assert grp["TB_TECH"]["action"] == "update" and grp["TB_TECH"]["changes"]["families"]["to"] == ["TB_DATA", "TB_ENG"]
    prof = {i["key"]: i for i in steps["job_profiles"]["items"]}
    assert prof["TB_SWE"]["action"] == "same"
    assert prof["TB_ENG_MGR"]["action"] == "blocked" and "Job_Profile_Pay_Rate_Data" in prof["TB_ENG_MGR"]["reason"]
    assert prof["TB_ANALYST"]["action"] == "blocked" and "confirm_drafts" in prof["TB_ANALYST"]["reason"]
    assert rc == 1   # blocked rows fail the run
    _, steps, _ = jobs_report(tmp_path / "b", confirm_drafts=["TB_ANALYST"], steps=["job_profiles"])
    assert {i["key"]: i["action"] for i in steps["job_profiles"]["items"]}["TB_ANALYST"] == "create"


def test_job_requests_match_workday_schema():
    for mod, op, v in (
        (job_family, "Put_Job_Family", {"job_family_id": "TB_X", "name": "X", "summary": "S", "inactive": False}),
        (job_family_group, "Put_Job_Family_Group", {"job_family_group_id": "TB_G", "name": "G", "families": ["TB_X", "TB_Y"]}),
        (job_profile, "Submit_Job_Profile", {"job_profile_id": "TB_P", "title": "P", "family": "TB_X",
                                              "management_level": "6_Manager", "job_category": "Direct_Labor", "public_job": True})):
        xsd = Validator(open(os.path.join(HERE, "schemas", f"Human_Resources.{op}.xsd")).read())
        for add_only in (True, False):
            body = mod.build(v, add_only)
            assert xsd.validate(ET.fromstring(f'<x xmlns:wd="{location.WD}">{body}</x>')[0]) == [], (op, add_only)


def test_job_profile_round_trips_and_job_code_defaults_to_the_id():
    v = {"job_profile_id": "TB_SWE", "job_code": "", "title": "TB Software Engineer",
         "summary": "Designs, builds and supports product features.", "family": "TB_ENG",
         "management_level": "8_Individual_Contributor", "job_category": "", "public_job": True, "inactive": False}
    recs, _, seen = job_profile.parse(JOB_GETS["Get_Job_Profiles"])
    assert {k: recs["TB_SWE"][k] for k in job_profile.desired(v)} == job_profile.desired(v)
    assert recs["TB_SWE"]["_unowned"] == {}
    assert "6_Manager" in seen["Management_Level_ID"]


def test_draft_only_write_must_send_auto_complete_false():
    body = job_profile.build({"job_profile_id": "TB_P", "title": "P", "family": "TB_X"}, True)
    assert C.check_soap("Human_Resources", C.envelope(body), True) == "write"
    for bad in (body.replace("<wd:Auto_Complete>false</wd:Auto_Complete>", "<wd:Auto_Complete>true</wd:Auto_Complete>"),
                re.sub(r"<wd:Business_Process_Parameters>.*?</wd:Business_Process_Parameters>", "", body)):
        with pytest.raises(C.Refused):
            C.check_soap("Human_Resources", C.envelope(bad), True)


def test_ops_tiers_match_the_autonomy_list():
    sys.path.insert(0, ROOT)
    from security import check_policy as cp
    tiers = {r["operation"]: r["tier"] for r in cp.read_csv(cp.AUT / "workday_write_ops.csv")}
    for op, e in C.write_ops().items():
        assert e["tier"] == tiers[op], op


def test_a_draft_only_create_that_is_not_readable_yet_is_awaiting_not_failed(tmp_path):
    class Pending(JobsFake):
        def soap(self, svc, body):
            if "Get_Job_Profiles_Request" in body and "Request_References" in body:
                self.calls["read"] += 1
                return 500, b'<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><env:Fault><faultstring>Validation error occurred. Invalid ID value.  is not a valid ID value for type = Job_Profile_ID</faultstring></env:Fault></env:Body></env:Envelope>'
            return super().soap(svc, body)
    out = str(tmp_path / "o")
    rc = runner.run(Pending(apply=True), {"package": "jobs", "steps": ["job_profiles"], "apply": True,
                                          "confirm_drafts": ["TB_NEW1", "TB_NEW2"], "data": {"job_profiles": "tests/fixtures/job_profiles_new.csv"}}, out, apply=True)
    s = json.load(open(os.path.join(out, "report.json")))["steps"][0]
    assert s["counts"]["awaiting_process"] == 2 and s["counts"]["not_sent"] == 0 and rc == 0


def test_auto_complete_true_only_on_a_listed_demo_tenant(tmp_path, monkeypatch):
    body = job_profile.build({"job_profile_id": "TB_P", "title": "P", "family": "TB_X"}, True)
    auto = body.replace("<wd:Auto_Complete>false</wd:Auto_Complete>", "<wd:Auto_Complete>true</wd:Auto_Complete>")
    demo = sorted(C.demo_tenants("2026-12-01"))[0]   # pinned date: the test must not fail once the demo entry expires
    monkeypatch.setattr(C, "demo_tenants", lambda today=None: {demo})
    for k in C.RULE_SWITCH["R-SETUP-002"]:
        monkeypatch.delenv(k, raising=False)
    assert C.check_soap("Human_Resources", C.envelope(auto), True, demo) == "write"
    for fp in (None, "000000000000"):
        with pytest.raises(C.Refused):
            C.check_soap("Human_Resources", C.envelope(auto), True, fp)
    # put_location has no demo_auto_complete, so the demo list never widens it
    assert not C.auto_complete_allowed("Human_Resources.Put_Location", demo)
    out = str(tmp_path / "o")
    runner.run(JobsFake(), {"package": "jobs", "steps": ["job_profiles"], "tenant": demo}, out)
    reqs = open(os.path.join(out, "job_profiles.requests.xml")).read()
    assert "<wd:Auto_Complete>true</wd:Auto_Complete>" in reqs and "<wd:Auto_Complete>false</wd:Auto_Complete>" not in reqs


def test_auto_complete_guard_reads_the_parsed_element_not_text():
    body = job_profile.build({"job_profile_id": "TB_P", "title": "P", "family": "TB_X"}, True)
    good_bpp = "<wd:Business_Process_Parameters><wd:Auto_Complete>false</wd:Auto_Complete>"
    true_bpp = "<wd:Business_Process_Parameters><wd:Auto_Complete>true</wd:Auto_Complete>"
    tricks = [
        body.replace(good_bpp, f"<!-- {good_bpp}</wd:Business_Process_Parameters> -->{true_bpp}"),   # comment decoy
        body.replace(good_bpp, true_bpp).replace("<wd:Job_Title>", good_bpp + "</wd:Business_Process_Parameters><wd:Job_Title>"),
        body.replace("<wd:Auto_Complete>false</wd:Auto_Complete>", "<wd:Auto_Complete>false</wd:Auto_Complete><wd:Auto_Complete>true</wd:Auto_Complete>"),
    ]
    for t in tricks:
        with pytest.raises(C.Refused):
            C.check_soap("Human_Resources", C.envelope(t), True, "000000000000")


def test_true_flags_the_template_does_not_send_block_an_update():
    xml = JOB_GETS["Get_Job_Profiles"].replace(b"<wd:Work_Shift_Required>0<", b"<wd:Work_Shift_Required>1<")
    recs, _, _ = job_profile.parse(xml)
    assert recs["TB_SWE"]["_unowned"] == {"Work_Shift_Required": 1}


# ---- R-SETUP-002 follow-ups (Security review) ----
def test_kill_switch_and_expiry_turn_auto_complete_off():
    op, demo = "Human_Resources.Submit_Job_Profile", sorted(C.demo_tenants("2026-12-01"))[0]
    assert C.auto_complete_allowed(op, demo, env={}, today="2026-12-08")          # demo up to and including expires
    assert not C.auto_complete_allowed(op, demo, env={}, today="2026-12-09")      # expired entry is not demo
    for v in ("1", "true", "on", "yes"):
        assert not C.auto_complete_allowed(op, demo, env={"AUTONOMY_OFF_R_SETUP_002": v}, today="2026-12-01")
    assert C.auto_complete_allowed(op, demo, env={"AUTONOMY_OFF_R_SETUP_002": "false"}, today="2026-12-01")


def test_demo_auto_complete_is_tied_to_a_rule_that_applies_to_it():
    import csv
    rules = {r["rule_id"]: r for r in csv.DictReader(open(os.path.join(ROOT, "security", "autonomy", "rules.csv")))}
    tiers = {r["operation"]: r for r in csv.DictReader(open(os.path.join(ROOT, "security", "autonomy", "workday_write_ops.csv")))}
    for op, e in C.write_ops().items():
        if e.get("demo_auto_complete") or e.get("rule"):
            assert e.get("demo_auto_complete") and e["tier"] == "draft_only", op   # only draft_only ops take the exception
            assert e["rule"] in rules and e["rule"] in C.RULE_SWITCH, op
            applies = [x.strip() for x in rules[e["rule"]]["applies_to"].split("|")]
            assert f"tenantbuild:{op}" in applies, op
            assert rules[e["rule"]]["kill_switch"] in C.RULE_SWITCH[e["rule"]], op
            assert tiers[op]["tier"] == "draft_only" and e["rule"] in tiers[op]["why"], op
    # widening the exception to another operation needs a reviewed change to this line, not just to applies_to
    assert {op for op, e in C.write_ops().items() if e.get("demo_auto_complete")} == {"Human_Resources.Submit_Job_Profile"}
    for d in json.load(open(os.path.join(HERE, "ops.json")))["demo_tenants"]:
        assert re.fullmatch(r"[0-9a-f]{12}", d["fingerprint"]) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["expires"])


def test_runner_refuses_auto_complete_off_the_demo_list_and_logs_the_rule_on_it(tmp_path):
    other = runner.run(JobsFake(), {"package": "jobs", "steps": ["job_profiles"], "tenant": "000000000000",
                                    "confirm_drafts": ["TB_ANALYST"]}, str(tmp_path / "a"))
    reqs = open(os.path.join(str(tmp_path / "a"), "job_profiles.requests.xml")).read()
    assert "<wd:Auto_Complete>true</wd:Auto_Complete>" not in reqs and "<wd:Auto_Complete>false</wd:Auto_Complete>" in reqs
    s = json.load(open(os.path.join(str(tmp_path / "a"), "report.json")))["steps"][0]
    assert s["auto_complete"] is False
    demo = sorted(C.demo_tenants("2026-12-01"))[0]

    class DemoFake(JobsFake):   # the real client passes the configured tenant's fingerprint
        def soap(self, svc, body):
            if "Submit_Job_Profile_Request" in body:
                assert C.check_soap(svc, C.envelope(body), self.apply, demo) == "write"
                self.sent.append(body)
                return 200, b'<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><wd:R xmlns:wd="urn:com.workday/bsvc"><wd:ID wd:type="WID">w</wd:ID></wd:R></env:Body></env:Envelope>'
            return super().soap(svc, body)
    out = str(tmp_path / "b")
    import unittest.mock as um
    with um.patch.object(C, "demo_tenants", lambda today=None: {demo}):
        runner.run(DemoFake(apply=True), {"package": "jobs", "steps": ["job_profiles"], "tenant": demo, "apply": True}, out, apply=True)
    sent = [json.loads(l) for l in open(os.path.join(out, "ledger.jsonl")) if '"sent"' in l or '"sending"' in l]
    assert len(sent) >= 2 and all(r["rule"] == "R-SETUP-002" and r["rule_version"] == "1" and r["auto_complete"] for r in sent)
