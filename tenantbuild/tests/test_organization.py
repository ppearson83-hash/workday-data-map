"""TB-007 organisations: parent-first ordering, rejected orphans, schema-valid requests, read-back of manager-less status.
No network except the pinned Workday schema slice (cached outside the repo)."""
import json, os, sys
import xml.etree.ElementTree as ET
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from tb import client as C, runner, schemas, template as T   # noqa: E402
from tb.objects import organization as O                     # noqa: E402
from tb.xsd import Validator                                  # noqa: E402

ENV = '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body>{}</env:Body></env:Envelope>'
TMPL = T.load("organization")
HEAD = "Organisation ID,Name,Type,Subtype,Superior,Code,Primary location,Available from\n"


def org_xml(oid, name, typ, sub, superior=None, manager=False, location=None, staffing=None):
    sup = (f'<wd:Hierarchy_Data><wd:Superior_Organization_Reference><wd:ID wd:type="Organization_Reference_ID">{superior}</wd:ID>'
           '</wd:Superior_Organization_Reference></wd:Hierarchy_Data>') if superior else "<wd:Hierarchy_Data/>"
    mgr = '<wd:Manager_Reference><wd:ID wd:type="WID">m</wd:ID></wd:Manager_Reference>' if manager else ""
    if staffing is None and typ == "Supervisory":
        staffing = "Job Management"
    model = f"<wd:Staffing_Model>{staffing}</wd:Staffing_Model>" if staffing else ""
    loc = (f'<wd:Supervisory_Data>{model}<wd:Location_Reference><wd:ID wd:type="Location_ID">{location}</wd:ID></wd:Location_Reference>'
           '</wd:Supervisory_Data>') if location else (f"<wd:Supervisory_Data>{model}</wd:Supervisory_Data>" if model else "")
    return (f'<wd:Organization><wd:Organization_Reference><wd:ID wd:type="Organization_Reference_ID">{oid}</wd:ID></wd:Organization_Reference>'
            f'<wd:Organization_Data><wd:Reference_ID>{oid}</wd:Reference_ID><wd:Name>{name}</wd:Name>'
            f'<wd:Organization_Type_Reference><wd:ID wd:type="Organization_Type_ID">{typ}</wd:ID></wd:Organization_Type_Reference>'
            f'<wd:Organization_Subtype_Reference><wd:ID wd:type="Organization_Subtype_ID">{sub}</wd:ID></wd:Organization_Subtype_Reference>'
            f'{mgr}{sup}{loc}</wd:Organization_Data></wd:Organization>')


def get_response(*orgs):
    return ENV.format('<wd:Get_Organizations_Response xmlns:wd="urn:com.workday/bsvc"><wd:Response_Results><wd:Total_Pages>1'
                      f'</wd:Total_Pages></wd:Response_Results><wd:Response_Data>{"".join(orgs)}</wd:Response_Data>'
                      '</wd:Get_Organizations_Response>').encode()


def rows(text):
    return T.read(TMPL, HEAD + text)


def test_children_load_after_their_parent_whatever_the_file_order():
    r, rej = rows("C,Child,Supervisory,Department,B,,,\nB,Mid,Supervisory,Department,A,,,\nA,Top,Supervisory,Department,,,,\n")
    assert not rej
    order, rej = O.arrange(r, {})
    assert [x["values"]["org_id"] for x in order] == ["A", "B", "C"] and rej == []


def test_orphan_wrong_type_loop_and_child_of_rejected_parent_are_rejected_with_reasons():
    r, rej = rows("A,Top,Supervisory,Department,,,,\n"
                  "O,Orphan,Supervisory,Department,NOPE,,,\n"
                  "K,Kid of orphan,Supervisory,Department,O,,,\n"
                  "X,Wrong type,Cost centre,Cost centre,A,,,\n"
                  "L1,Loop 1,Supervisory,Department,L2,,,\n"
                  "L2,Loop 2,Supervisory,Department,L1,,,\n"
                  "S,Self,Supervisory,Department,S,,,\n"
                  "T,Tenant child,Supervisory,Department,IN_TENANT,,,\n"
                  "U,Tenant wrong type,Supervisory,Department,CC_TENANT,,,\n"
                  "R,Bad row,Supervisory,Nope sub,,,,1999-99-99\n"
                  "RK,Kid of bad row,Supervisory,Department,R,,,\n")
    assert [x["key"] for x in rej] == ["R"]
    existing = {"IN_TENANT": {"type": "Supervisory"}, "CC_TENANT": {"type": "Cost_Center"}}
    order, more = O.arrange(r, existing, {"R"})
    assert [x["values"]["org_id"] for x in order] == ["A", "T"]
    why = {x["key"]: x["errors"][0] for x in more}
    assert "neither in this file nor in the tenant" in why["O"]
    assert "its superior O is rejected" in why["K"]
    assert "is a Supervisory, not a Cost_Center" in why["X"]
    assert "loop" in why["L1"] and "loop" in why["L2"]
    assert "own superior" in why["S"]
    assert "Cost_Center in the tenant" in why["U"]
    assert "its superior R is rejected" in why["RK"]
    assert all(x["line"] for x in more)


def test_request_matches_workday_schema_and_the_client_accepts_the_alias():
    r, _ = rows("TB_SUP_ENG,Eng & Co,Supervisory,Department,TB_SUP_TOP,E1,TB_LON,\n")
    body = O.build(r[0]["values"], add_only=True)
    v = Validator(schemas.load("Human_Resources.Add_Update_Organization"))
    assert v.validate(ET.fromstring(f'<x xmlns:wd="{C.WD}">{body}</x>')[0]) == []
    assert "Eng &amp; Co" in body and "<wd:Organization_Type_Name>Supervisory</wd:Organization_Type_Name>" in body
    assert C.check_soap("Human_Resources", C.envelope(body), apply=True) == "write"
    with pytest.raises(C.Refused, match="preview"):
        C.check_soap("Human_Resources", C.envelope(body), apply=False)
    nested = C.envelope(f'<wd:Get_Organizations_Request>{body}</wd:Get_Organizations_Request>')
    with pytest.raises(C.Refused):
        C.check_soap("Human_Resources", nested, apply=False)
    read = O.read_body(ids=["A"])
    assert v.validate(ET.fromstring(f'<x xmlns:wd="{C.WD}">{read}</x>')[0]) == []


def test_parse_reads_type_superior_location_and_manager():
    recs, pages, seen = O.parse(get_response(org_xml("A", "Top", "Supervisory", "Department", manager=True),
                                             org_xml("B", "Kid", "Supervisory", "Department", "A", location="TB_LON")))
    assert pages == 1 and seen["Organization_Reference_ID"] == {"A", "B"}
    assert recs["A"]["manager_less"] is False and recs["B"]["manager_less"] is True
    assert recs["B"]["superior"] == "A" and recs["B"]["location"] == "TB_LON" and recs["B"]["type"] == "Supervisory"


class OrgFake:
    def __init__(self, apply, tenant):
        self.apply, self.tenant, self.sent, self.calls = apply, tenant, [], {"read": 0, "write": 0}

    def soap(self, svc, body):
        kind = C.check_soap(svc, C.envelope(body), self.apply)
        self.calls[kind] += 1
        if kind == "write":
            self.sent.append(body)
            d = ET.fromstring(f'<x xmlns:wd="{C.WD}">{body}</x>')[0].find(f"{{{C.WD}}}Organization_Data")
            g = lambda t: d.findtext(f".//{{{C.WD}}}{t}") or ""
            oid = g("Organization_Reference_ID")
            sup = d.find(f".//{{{C.WD}}}Superior_Organization_Reference/{{{C.WD}}}ID")
            loc = d.find(f".//{{{C.WD}}}Primary_Business_Site_Reference/{{{C.WD}}}ID")
            model = "Position Management" if g("Position_Management_Enabled") == "true" else "Job Management" if g("Job_Management_Enabled") == "true" else ""
            old = self.tenant.get(oid)
            if old is not None:   # Workday keeps the staffing model it was created with
                model = "Job Management" if "Job Management" in old else "Position Management" if "Position Management" in old else ""
            self.tenant[oid] = org_xml(oid, g("Organization_Name"), g("Organization_Type_Name").replace(" ", "_"),
                                       g("Organization_Subtype_Name").replace(" ", "_"), sup.text if sup is not None else None,
                                       location=loc.text if loc is not None else None, staffing=model)
            return 200, ENV.format('<wd:Organization_Reference xmlns:wd="urn:com.workday/bsvc"><wd:ID wd:type="WID">w</wd:ID>'
                                   '</wd:Organization_Reference>').encode()
        return 200, get_response(*self.tenant.values())


def run(tmp_path, apply, tenant, csv_text, name="o", step="supervisory_orgs", **kw):
    p = os.path.join(HERE, "tests", "fixtures", f"_org_{name}.csv")
    open(p, "w").write(HEAD + csv_text)
    try:
        f = OrgFake(apply, tenant)
        out = str(tmp_path / name)
        rc = runner.run(f, {"package": "foundation", "steps": [step],
                            "data": {step: os.path.relpath(p, HERE)}, **kw}, out, apply=apply)
        return rc, f, json.load(open(os.path.join(out, "report.json")))["steps"][0]
    finally:
        os.remove(p)


def test_apply_loads_parent_first_and_reads_back_each_org(tmp_path):
    rc, f, s = run(tmp_path, True, {}, "K,Kid,Supervisory,Department,P,,TB_LON,\nP,Parent,Supervisory,Department,,,,\n")
    assert rc == 0, s
    assert [i["key"] for i in s["items"]] == ["P", "K"] and all(i["verified"] for i in s["items"])
    assert "<wd:Organization_Reference_ID>P<" in f.sent[0] and len(f.sent) == 2


def test_an_org_with_a_manager_is_reported_not_rewritten(tmp_path):
    tenant = {"P": org_xml("P", "Parent", "Supervisory", "Department", manager=True)}
    rc, f, s = run(tmp_path, False, tenant, "P,Parent,Supervisory,Department,,,,\n")
    item = s["items"][0]
    assert item["action"] == "same" and any("manager_less" in w for w in item["warnings"])


def test_plan_rejects_an_orphan_and_never_writes(tmp_path):
    rc, f, s = run(tmp_path, False, {}, "K,Kid,Supervisory,Department,GONE,,,\n")
    assert rc == 1 and f.calls["write"] == 0
    assert s["rejected"][0]["key"] == "K" and "neither in this file nor in the tenant" in s["rejected"][0]["errors"][0]


# Security review of #292: updates to existing organisations, one type per step, unknown superior type, alias pinning.

def test_a_managed_org_is_never_renamed_or_moved_and_nothing_is_sent(tmp_path):
    tenant = {"REAL": org_xml("REAL", "Sales", "Supervisory", "Department", "TOP", manager=True),
              "TOP": org_xml("TOP", "Top", "Supervisory", "Department"), "TB_X": org_xml("TB_X", "X", "Supervisory", "Department")}
    rc, f, s = run(tmp_path, True, tenant, "REAL,Renamed,Supervisory,Department,TB_X,,,\n", update_existing=["REAL"])
    assert rc == 1 and f.calls["write"] == 0
    assert s["items"][0]["action"] == "blocked" and "has a manager" in s["items"][0]["reason"]


def test_moving_an_existing_org_under_a_new_superior_is_blocked(tmp_path):
    tenant = {"A": org_xml("A", "A", "Supervisory", "Department", "TOP"), "TOP": org_xml("TOP", "Top", "Supervisory", "Department"),
              "B": org_xml("B", "B", "Supervisory", "Department")}
    rc, f, s = run(tmp_path, True, tenant, "A,A,Supervisory,Department,B,,,\n", update_existing=["A"])
    assert f.calls["write"] == 0 and "reorganisation" in s["items"][0]["reason"]


def test_an_existing_org_changes_only_when_the_request_names_it(tmp_path):
    tenant = {"A": org_xml("A", "Old name", "Supervisory", "Department")}
    rc, f, s = run(tmp_path, True, dict(tenant), "A,New name,Supervisory,Department,,,,\n")
    assert f.calls["write"] == 0 and "update_existing" in s["items"][0]["reason"]
    rc, f, s = run(tmp_path, True, dict(tenant), "A,New name,Supervisory,Department,,,,\n", name="o2", update_existing=["A"])
    assert rc == 0 and f.calls["write"] == 1 and s["items"][0]["verified"]


def test_each_step_loads_one_organisation_type(tmp_path):
    rc, f, s = run(tmp_path, False, {}, "A,A,Supervisory,Department,,,,\nC,C,Cost centre,Cost centre,,,,\n")
    assert [r["key"] for r in s["rejected"]] == ["C"] and "only Supervisory" in s["rejected"][0]["errors"][0]
    r, rej = rows("R,R,Region,Region,,,,\n")   # Region organisations are out of TB-007's scope
    assert r == [] and "Type" in rej[0]["errors"][0]


def test_a_superior_whose_type_is_unknown_is_refused():
    r, _ = rows("K,Kid,Supervisory,Department,P,,,\n")
    order, rej = O.arrange(r, {"P": {"type": ""}})
    assert order == [] and "type is unknown" in rej[0]["errors"][0]


def test_built_request_never_carries_reorg_or_staffing_changes():
    r, _ = rows("TB_SUP_ENG,Eng,Supervisory,Department,TB_SUP_TOP,E1,TB_LON,\nCC,Cc,Cost centre,Cost centre,,,,\n")
    sup, cc = r[0]["values"], r[1]["values"]
    for body in (O.build(sup, add_only=False), O.build(cc, add_only=False), O.build(cc, add_only=True)):
        for bad in ("Frozen_Status", "Management_Enabled", "Container", "Manager", "Leader", "Role"):
            assert bad not in body, bad
    # Workday needs a staffing model to create a supervisory organisation and never lets it change: sent on create only
    created = O.build(sup, add_only=True)
    assert created.count("Management_Enabled>true<") == 1 and "<wd:Job_Management_Enabled>true</wd:Job_Management_Enabled>" in created
    for bad in ("Frozen_Status", "Container", "Manager", "Leader", "Role", "Position_Management"):
        assert bad not in created, bad
    pos = O.build({**sup, "staffing_model": "Position_Management"}, add_only=True)
    assert "<wd:Position_Management_Enabled>true</wd:Position_Management_Enabled>" in pos and "Job_Management" not in pos


def test_a_staffing_model_change_is_refused(tmp_path):
    tenant = {"A": org_xml("A", "A", "Supervisory", "Department", staffing="Position Management")}
    rc, f, s = run(tmp_path, True, tenant, "A,A,Supervisory,Department,,,,\n", update_existing=["A"])
    assert f.calls["write"] == 0 and "staffing model" in s["items"][0]["reason"]


def _ops(tmp_path, monkeypatch, alias, op):
    ops = json.load(open(C.OPS_PATH))
    ops["operations"].append({"operation": op, "tier": "rule_completed", "request_element": alias})
    p = tmp_path / "ops.json"; p.write_text(json.dumps(ops))
    monkeypatch.setattr(C, "OPS_PATH", str(p))


@pytest.mark.parametrize("alias,op,why", [
    ("Hire_Employee_Request", "Human_Resources.Put_Location", "ends in _Request"),
    ("Location_Data", "Human_Resources.Put_Location", "not one of the operation's elements"),
    ("Organization_Add_Update", "Human_Resources.Put_Location", "listed twice"),
    ("Location_Data", "Human_Resources.Get_Locations", "Get_ operation"),
    ("Hire_Data", "Staffing.Hire_Employee", "human_only"),
    ("Bad<x", "Human_Resources.Put_Location", "plain element name"),
])
def test_a_loose_request_element_refuses_every_request(tmp_path, monkeypatch, alias, op, why):
    _ops(tmp_path, monkeypatch, alias, op)
    with pytest.raises(C.Refused, match=why):
        C.check_soap("Human_Resources", C.envelope("<wd:Get_Locations_Request/>"), apply=False)


def test_an_alias_nested_in_an_alias_is_refused():
    r, _ = rows("A,A,Supervisory,Department,,,,\n")
    body = O.build(r[0]["values"], True)
    nested = body.replace("</wd:Organization_Data>", "</wd:Organization_Data><wd:Organization_Add_Update/>")
    with pytest.raises(C.Refused, match="another request"):
        C.check_soap("Human_Resources", C.envelope(nested), apply=True)


def test_an_unknown_staffing_model_reads_as_different_so_an_update_is_refused():
    recs, _, _ = O.parse(get_response(org_xml("A", "A", "Supervisory", "Department", staffing="Something New")))
    assert recs["A"]["staffing_model"] == "Something New"
    assert "staffing model" in O.refuse_update("A", recs["A"], O.desired({"name": "A", "type": "Supervisory"}), {"update_existing": ["A"]})
