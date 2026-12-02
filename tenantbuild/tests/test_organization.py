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


def org_xml(oid, name, typ, sub, superior=None, manager=False, location=None):
    sup = (f'<wd:Hierarchy_Data><wd:Superior_Organization_Reference><wd:ID wd:type="Organization_Reference_ID">{superior}</wd:ID>'
           '</wd:Superior_Organization_Reference></wd:Hierarchy_Data>') if superior else "<wd:Hierarchy_Data/>"
    mgr = '<wd:Manager_Reference><wd:ID wd:type="WID">m</wd:ID></wd:Manager_Reference>' if manager else ""
    loc = (f'<wd:Supervisory_Data><wd:Location_Reference><wd:ID wd:type="Location_ID">{location}</wd:ID></wd:Location_Reference>'
           '</wd:Supervisory_Data>') if location else ""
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
            self.tenant[oid] = org_xml(oid, g("Organization_Name"), g("Organization_Type_Name").replace(" ", "_"),
                                       g("Organization_Subtype_Name").replace(" ", "_"), sup.text if sup is not None else None,
                                       location=loc.text if loc is not None else None)
            return 200, ENV.format('<wd:Organization_Reference xmlns:wd="urn:com.workday/bsvc"><wd:ID wd:type="WID">w</wd:ID>'
                                   '</wd:Organization_Reference>').encode()
        return 200, get_response(*self.tenant.values())


def run(tmp_path, apply, tenant, csv_text, name="o"):
    p = os.path.join(HERE, "tests", "fixtures", f"_org_{name}.csv")
    open(p, "w").write(HEAD + csv_text)
    try:
        f = OrgFake(apply, tenant)
        out = str(tmp_path / name)
        rc = runner.run(f, {"package": "foundation", "steps": ["supervisory_orgs"],
                            "data": {"supervisory_orgs": os.path.relpath(p, HERE)}}, out, apply=apply)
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
