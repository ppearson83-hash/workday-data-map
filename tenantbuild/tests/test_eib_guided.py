"""TB-008 offline tests: the hire EIB, the guided security checklist and both read-backs. Synthetic data only."""
import copy, gzip, json, os, re, sys
import xml.etree.ElementTree as ET
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from tb import client as C, eib, guided, runner, template as T   # noqa: E402
from tb.xsd import Validator                                      # noqa: E402

WD = "urn:com.workday/bsvc"
WORKERS = os.path.join(HERE, "demo", "hr_core", "workers.csv")


def worker_rows():
    t = T.load("worker")
    rows, rejects = T.read(t, open(WORKERS).read())
    assert rejects == []
    return t, rows


def test_worker_template_is_twelve_plain_columns():
    t, rows = worker_rows()
    assert len(t["columns"]) == 12
    assert open(WORKERS).readline().strip().split(",") == [c["label"] for c in t["columns"]]
    assert len(rows) == 4 and rows[0]["values"]["hire_reason"] == "Hire_Employee_Hire_Employee_New_Hire"


def test_every_eib_column_comes_from_the_template():
    t, _ = worker_rows()
    names = {c["name"] for c in t["columns"]}
    used = [f["column"] for f in t["eib"]["fields"] if "column" in f]
    assert set(used) == names and len(used) == len(names)


def test_eib_rows_match_workdays_hire_employee_schema():
    t, rows = worker_rows()
    v = Validator(open(os.path.join(HERE, "schemas", "Staffing.Hire_Employee.xsd")).read())
    for r in rows:
        x = eib.request_xml(t, r["values"])
        assert v.validate(ET.fromstring(f'<x xmlns:wd="{WD}">{x}</x>')[0]) == [], r["values"]["employee_id"]
    # the same check catches a field in the wrong place
    bad = copy.deepcopy(t)
    f = bad["eib"]["fields"]
    i = next(n for n, x in enumerate(f) if x["path"].endswith("/Hire_Date"))
    f[i]["path"] = f[i]["path"].replace("Hire_Employee_Data/Hire_Date", "Hire_Employee_Data/Hire_Employee_Event_Data/Hire_Date")
    x = eib.request_xml(bad, rows[0]["values"])
    assert v.validate(ET.fromstring(f'<x xmlns:wd="{WD}">{x}</x>')[0])


def test_eib_workbook_layout(tmp_path):
    from openpyxl import load_workbook
    t, rows = worker_rows()
    path = eib.write_xlsx(t, rows, str(tmp_path / "hire.xlsx"))
    wb = load_workbook(path)
    assert wb.sheetnames == ["Instructions", "Hire Employee"]
    ws = wb["Hire Employee"]
    grid = [[c.value for c in r] for r in ws.iter_rows()]
    assert grid[1][0] == "Spreadsheet Key*" and len(grid) == eib.HEADER_ROWS + 4
    paths = grid[4][1:]
    assert all(p.startswith("Hire_Employee_Request/") for p in paths)
    col = paths.index("Hire_Employee_Request/Hire_Employee_Data/Hire_Employee_Event_Data/Employee_ID") + 1
    assert [r[col] for r in grid[5:]] == ["TB_E001", "TB_E002", "TB_E003", "TB_E004"]
    assert [r[0] for r in grid[5:]] == ["1", "2", "3", "4"]
    auto = paths.index("Hire_Employee_Request/Business_Process_Parameters/Auto_Complete") + 1
    assert {r[auto] for r in grid[5:]} == {"N"}   # the hire goes through the tenant's own approvals
    text = " ".join(c.value or "" for c in wb["Instructions"]["A"])
    assert "Create EIB" in text and "Launch / Schedule Integration" in text and "human_only" in text


def test_cli_eib_writes_the_file(tmp_path):
    from tb import cli
    out = tmp_path / "w.xlsx"
    assert cli.main(["cli", "eib", "worker", WORKERS, str(out)]) == 0 and out.exists()


def worker_xml(emp, job="TB_SWE", org="TB_SUP_ENG"):
    return f'''<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body>
<wd:Get_Workers_Response xmlns:wd="{WD}"><wd:Response_Data><wd:Worker>
<wd:Worker_Reference><wd:ID wd:type="WID">w1</wd:ID><wd:ID wd:type="Employee_ID">{emp}</wd:ID></wd:Worker_Reference>
<wd:Worker_Data><wd:Worker_ID>{emp}</wd:Worker_ID>
<wd:Personal_Data><wd:Name_Data><wd:Legal_Name_Data><wd:Name_Detail_Data>
<wd:Country_Reference><wd:ID wd:type="ISO_3166-1_Alpha-2_Code">GB</wd:ID></wd:Country_Reference>
<wd:First_Name>Alex</wd:First_Name><wd:Last_Name>Example</wd:Last_Name></wd:Name_Detail_Data></wd:Legal_Name_Data></wd:Name_Data></wd:Personal_Data>
<wd:Employment_Data><wd:Worker_Job_Data><wd:Position_Data><wd:Position_ID>P-1</wd:Position_ID>
<wd:Job_Profile_Summary_Data><wd:Job_Profile_Reference><wd:ID wd:type="Job_Profile_ID">{job}</wd:ID></wd:Job_Profile_Reference></wd:Job_Profile_Summary_Data>
<wd:Business_Site_Summary_Data><wd:Location_Reference><wd:ID wd:type="Location_ID">TB_LON</wd:ID></wd:Location_Reference></wd:Business_Site_Summary_Data>
<wd:Worker_Type_Reference><wd:ID wd:type="Employee_Type_ID">Regular</wd:ID></wd:Worker_Type_Reference>
<wd:Position_Time_Type_Reference><wd:ID wd:type="Position_Time_Type_ID">Full_time</wd:ID></wd:Position_Time_Type_Reference>
</wd:Position_Data></wd:Worker_Job_Data>
<wd:Worker_Status_Data><wd:Hire_Date>2026-12-07-08:00</wd:Hire_Date>
<wd:Hire_Reason_Reference><wd:ID wd:type="General_Event_Subcategory_ID">Hire_Employee_Hire_Employee_New_Hire</wd:ID></wd:Hire_Reason_Reference></wd:Worker_Status_Data></wd:Employment_Data>
<wd:Organization_Data><wd:Worker_Organization_Data><wd:Organization_Reference><wd:ID wd:type="Organization_Reference_ID">{org}</wd:ID></wd:Organization_Reference></wd:Worker_Organization_Data></wd:Organization_Data>
</wd:Worker_Data></wd:Worker></wd:Response_Data></wd:Get_Workers_Response></env:Body></env:Envelope>'''.encode()


INVALID = (b'<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><env:Fault><faultcode>env:Client'
           b"</faultcode><faultstring>Validation error occurred. Invalid ID value. 'X' is not a valid ID value for type = "
           b"'Employee_ID'</faultstring></env:Fault></env:Body></env:Envelope>")


class WorkerFake:
    """TB_E001 hired as filed, TB_E002 hired into another job, the rest not hired yet."""

    def __init__(self, apply=False):
        self.apply, self.calls, self.bodies = apply, {"read": 0, "write": 0}, []

    def soap(self, svc, body):
        assert svc == "Human_Resources"
        kind = C.check_soap(svc, C.envelope(body), self.apply)
        self.calls[kind] += 1
        self.bodies.append(body)
        emp = re.search(r'Employee_ID">([^<]+)<', body).group(1)
        if emp == "TB_E001":
            return 200, worker_xml("TB_E001")
        if emp == "TB_E002":
            return 200, worker_xml("TB_E002", job="TB_SWE")
        return 500, INVALID


def hr_req(**kw):
    return {"package": "hr_core", "steps": ["workers"], **kw}


@pytest.mark.parametrize("cmd", ["plan", "apply"])
def test_eib_step_is_read_back_and_never_written(tmp_path, cmd):
    fake = WorkerFake(apply=cmd == "apply")
    rc = runner.run(fake, hr_req(), str(tmp_path), apply=cmd == "apply")
    rep = json.load(open(tmp_path / "report.json"))["steps"][0]
    assert fake.calls["write"] == 0 and fake.calls["read"] == 4
    assert all("<wd:Hire_Employee" not in b for b in fake.bodies)
    by = {i["key"]: i for i in rep["items"]}
    assert by["TB_E001"]["result"] == "landed"
    assert by["TB_E002"]["result"] == "differs" and set(by["TB_E002"]["differences"]) >= {"job_profile", "first_name"}
    assert by["TB_E003"]["result"] == "missing" and by["TB_E004"]["result"] == "missing"
    assert rep["counts"] == {"landed": 1, "differs": 1, "missing": 2, "read_error": 0, "not_read": 0}
    assert rc == 0   # not loaded yet is the normal answer before the file goes in


def test_eib_read_back_fails_when_expected_loaded(tmp_path):
    assert runner.run(WorkerFake(), hr_req(expect_loaded=True), str(tmp_path)) == 1


def test_worker_organisation_is_membership():
    from tb.objects import worker
    have = worker.parse(worker_xml("TB_E001"))[0]["TB_E001"]
    assert have["hire_date"] == "2026-12-07"
    t, rows = worker_rows()
    want = worker.desired(rows[0]["values"])
    assert worker.compare(want, have) == {}
    assert "supervisory_org" in worker.compare({**want, "supervisory_org": "TB_SUP_DATA"}, have)
    assert "position_id" in worker.compare({**want, "position_id": "P-2"}, have)


def test_read_back_body_matches_get_workers_order():
    from tb.objects import worker
    b = worker.read_body(ids=["TB_E001"])
    order = [m for m in re.findall(r"<wd:(Request_References|Response_Filter|Response_Group)>", b)]
    assert order == ["Request_References", "Response_Filter", "Response_Group"]
    with pytest.raises(ValueError):
        worker.read_body(ids=["A", "B"])


# --- guided security ------------------------------------------------------------------------------------------------

def test_guided_security_checklist_names_the_workday_tasks_in_order(tmp_path):
    md, req, rejects = guided.build("security")
    assert rejects == {}
    tasks = re.findall(r"Workday task \*\*(.+?)\*\*", md)
    assert tasks == ["Maintain Assignable Roles"] + ["Create Security Group"] * 3 + \
        ["Maintain Permissions for Security Group"] * 3 + ["Activate Pending Security Policy Changes"]
    assert "Job Information: View and Modify" in md and "Job Information: Get and Put" in md
    assert "Do not add members here." in md


def test_guided_read_back_request_is_read_only_capture():
    _, req, _ = guided.build("security")
    names = [i["name"] for i in req["items"]]
    assert names == ["tb_security_groups", "tb_domain_01", "tb_domain_02"]
    for it in req["items"]:
        assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", it["name"]) and it["query"].startswith("SELECT ")
        assert set(it) == {"name", "query"}


def write_csv(tmp_path, name, text):
    # data files must sit inside tenantbuild/, so tests write theirs under tests/fixtures/tmp_*
    d = os.path.join(HERE, "tests", "fixtures", f"tmp_{os.getpid()}")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    open(p, "w").write(text)
    return os.path.relpath(p, HERE)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    import shutil
    shutil.rmtree(os.path.join(HERE, "tests", "fixtures", f"tmp_{os.getpid()}"), ignore_errors=True)


def test_guided_rejects_rows_it_cannot_turn_into_safe_steps(tmp_path):
    g = write_csv(tmp_path, "g.csv", "Group name,Type,Role\nTB A,Role-based constrained,\nTB B,User-based,Some role\n"
                                     'TB "C",User-based,\nTB D,User-based,\n')
    d = write_csv(tmp_path, "d.csv", "Domain,Group name,Report and task access,Integration access\nJob Information,TB D,None,None\n"
                                     "Job Information,TB D,View only,\nJob Information,TB D,View only,\n")
    md, req, rejects = guided.build("security", {"security_groups": g, "domain_policies": d})
    errs = {r["key"] or r["line"]: r["errors"] for r in rejects["security_groups"]}
    assert errs["TB A"] == ["Role: required for a role-based group"]
    assert errs["TB B"] == ["Role: only role-based groups take a role"]
    assert any("TB \"C\"" in md for _ in [0]) is False   # the quoted name is rejected by the template, not written out
    dr = rejects["domain_policies"]
    assert any("no access given" in e for r in dr for e in r["errors"])
    assert any("duplicate key Job Information | TB D" in e for r in dr for e in r["errors"])
    assert md.count("Create Security Group") == 1   # only TB D is left


def capture_dir(tmp_path, items):
    d = tmp_path / "cap"
    d.mkdir()
    man = {"items": []}
    for name, rows in items.items():
        f = f"{name}.0.jsonl.gz"
        with gzip.open(d / f, "wt") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        man["items"].append({"name": name, "status": "ok", "parts": [{"file": f}]})
    (d / "manifest.json").write_text(json.dumps(man))
    return str(d)


def grp(name, kind, role=None, inactive=False):
    return {"displayID": name, "type": kind, "inactive": inactive,
            **({"assignableRole": {"descriptor": role, "id": "r"}} if role else {})}


def ids(*names):
    return [{"descriptor": n, "id": n.lower()} for n in names]


def test_guided_verify_reads_groups_and_active_policies(tmp_path):
    cap = guided.load_capture(capture_dir(tmp_path, {
        "tb_security_groups": [grp("TB HR Partner", "Role-Based Security Group (Constrained)", "TB HR Partner"),
                               grp("TB Job Architect", "Role-Based Security Group (Unconstrained)"),
                               grp("Someone Else", "User-Based Security Group")],
        "tb_domain_01": [{"displayID": "Job Information", "domainName": "Job Information", "policyIsActive": True,
                          "view_OnlySecurityGroups": ids("TB HR Partner", "Manager"),
                          "modifySecurityGroups": ids("TB Job Architect"),
                          "putSecurityGroups": ids("Integration Administrator"),
                          "get_OnlySecurityGroups": ids("TB Build Integrations")}],
    }))
    rep = guided.verify("security", cap)
    st = {s["step"]: {i["key"]: i for i in s["items"]} for s in rep["steps"]}
    g = st["security_groups"]
    assert g["TB HR Partner"]["result"] == "done"
    assert g["TB Job Architect"]["result"] == "differs" and "type" in g["TB Job Architect"]["differences"]
    assert g["TB Build Integrations"]["result"] == "missing"
    d = st["domain_policies"]
    assert d["Job Information | TB HR Partner"]["result"] == "done"
    assert d["Job Information | TB Job Architect"]["result"] == "done"
    assert d["Job Information | TB Build Integrations"]["differences"] == {"integration_access": {"from": "get", "to": "put"}}
    assert d["Worker Data: Public Worker Reports | TB HR Partner"]["result"] == "not_read"
    assert rep["ok"] is False


def test_guided_verify_passes_only_on_active_policy(tmp_path):
    groups = [grp("TB HR Partner", "Role-Based Security Group (Constrained)", "TB HR Partner"),
              grp("TB Job Architect", "User-Based Security Group"),
              grp("TB Build Integrations", "Integration System Security Group (Unconstrained)")]
    dom = {"tb_domain_01": [{"domainName": "Job Information", "policyIsActive": True,
                             "view_OnlySecurityGroups": ids("TB HR Partner"), "modifySecurityGroups": ids("TB Job Architect"),
                             "putSecurityGroups": ids("TB Build Integrations")}],
           "tb_domain_02": [{"domainName": "Worker Data: Public Worker Reports", "policyIsActive": True,
                             "view_OnlySecurityGroups": ids("TB HR Partner")}]}
    rep = guided.verify("security", guided.load_capture(capture_dir(tmp_path, {"tb_security_groups": groups, **dom})))
    assert rep["ok"] is True
    dom["tb_domain_02"][0]["policyIsActive"] = False
    (tmp_path / "cap").rename(tmp_path / "old")
    rep = guided.verify("security", guided.load_capture(capture_dir(tmp_path, {"tb_security_groups": groups, **dom})))
    assert rep["ok"] is False


def test_cli_guided_writes_checklist_and_request(tmp_path):
    from tb import cli
    assert cli.main(["cli", "guided", "security", str(tmp_path)]) == 0
    assert (tmp_path / "checklist.md").exists()
    assert json.load(open(tmp_path / "capture-request.json"))["items"]


def test_capture_handoff_accepts_the_read_back_request(tmp_path):
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), ".github", "scripts"))
    import handoff
    _, req, _ = guided.build("security")
    handoff._capture(req)


def test_composite_key_in_column_guide():
    assert "Domain + Group name" in T.guide_md(T.load("domain_security_policy"))


# --- review follow-ups ----------------------------------------------------------------------------------------------

def test_eib_cells_are_text_not_formulas(tmp_path):
    from openpyxl import load_workbook
    t, rows = worker_rows()
    rows[0]["values"]["first_name"] = '=HYPERLINK("http://x","y")'
    wb = load_workbook(eib.write_xlsx(t, rows, str(tmp_path / "f.xlsx")))
    cells = [c for r in wb["Hire Employee"].iter_rows(min_row=eib.HEADER_ROWS + 1) for c in r]
    assert all(c.data_type != "f" for c in cells)


class FlakyFake(WorkerFake):
    def soap(self, svc, body):
        if "TB_E003" in body:
            raise TimeoutError("read timed out")
        return super().soap(svc, body)


def test_eib_read_error_marks_the_row_not_the_run(tmp_path):
    runner.run(FlakyFake(), hr_req(), str(tmp_path))
    rep = json.load(open(tmp_path / "report.json"))
    by = {i["key"]: i["result"] for i in rep["steps"][0]["items"]}
    assert by["TB_E003"] == "read_error" and by["TB_E004"] == "missing" and "aborted" not in rep


def test_future_hire_is_read_as_of_its_hire_date():
    from tb.objects import worker
    assert worker.as_of({"hire_date": "2999-01-01"}) == "2999-01-01"
    assert worker.as_of({"hire_date": "2000-01-01"}) > "2000-01-01"
    b = worker.read_body(ids=["TB_E001"], as_of="2999-01-01")
    assert "<wd:Response_Filter><wd:As_Of_Effective_Date>2999-01-01</wd:As_Of_Effective_Date><wd:Page>" in b


def test_only_supervisory_organisations_count_when_typed():
    from tb.objects import worker
    x = worker_xml("TB_E001").replace(
        b"</wd:Organization_Reference></wd:Worker_Organization_Data>",
        b'</wd:Organization_Reference><wd:Organization_Data><wd:Organization_Type_Reference><wd:ID wd:type="Organization_Type_ID">'
        b"COST_CENTER</wd:ID></wd:Organization_Type_Reference></wd:Organization_Data></wd:Worker_Organization_Data>")
    assert worker.parse(x)[0]["TB_E001"]["_organizations"] == []


def test_activation_is_never_passed_by_the_read_back(tmp_path):
    rep = guided.verify("security", {})
    act = [s for s in rep["steps"] if s["step"] == "activate_policies"][0]
    assert act["items"][0]["result"] == "unconfirmed" and rep["needs_person"]


def test_string_flags_from_wql_are_read_as_flags(tmp_path):
    groups = [grp("TB Job Architect", "User-Based Security Group", inactive="true")]
    dom = {"tb_domain_01": [{"domainName": {"descriptor": "Job Information", "id": "d"}, "policyIsActive": "false",
                             "modifySecurityGroups": ids("TB Job Architect")}]}
    rep = guided.verify("security", guided.load_capture(capture_dir(tmp_path, {"tb_security_groups": groups, **dom})))
    st = {s["step"]: {i["key"]: i for i in s["items"]} for s in rep["steps"]}
    assert st["security_groups"]["TB Job Architect"]["differences"] == {"inactive": {"from": True, "to": False}}
    assert "policy" in st["domain_policies"]["Job Information | TB Job Architect"]["differences"]


def test_key_columns_refuse_the_key_separator():
    t = T.load("domain_security_policy")
    _, rejects = T.read(t, "Domain,Group name,Report and task access\nA | B,TB X,View only\n")
    assert rejects
