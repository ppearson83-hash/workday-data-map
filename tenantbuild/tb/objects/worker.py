"""Worker adapter for the hire EIB's read-back (TB-008). Read only: hiring is human_only (SEC-002), so there is no build().

Get_Workers is asked for one Employee_ID at a time: Workday faults the whole request when any ID in it does not exist
yet, and "not there yet" is the normal answer before the EIB is loaded.
"""
import datetime
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from .common import VERSION, W, rid, text

OWNED = ["first_name", "last_name", "name_country", "hire_date", "hire_reason", "supervisory_org", "position_id",
         "job_profile", "location", "worker_type", "time_type"]


def desired(v):
    return {k: (v.get(k) or "") for k in OWNED}


def as_of(v):
    """Read as of the hire date when it is in the future: a hire dated next week shows no job data today."""
    today = datetime.date.today().isoformat()
    return max(v.get("hire_date") or today, today)


def read_body(ids=None, page=1, count=100, as_of=None):
    if not ids or len(ids) != 1:
        raise ValueError("workers are read one Employee_ID at a time")
    return (f'<wd:Get_Workers_Request wd:version="{VERSION}"><wd:Request_References><wd:Worker_Reference>'
            f'<wd:ID wd:type="Employee_ID">{escape(ids[0])}</wd:ID></wd:Worker_Reference></wd:Request_References>'
            '<wd:Response_Filter>' + (f'<wd:As_Of_Effective_Date>{escape(as_of)}</wd:As_Of_Effective_Date>' if as_of else '') +
            f'<wd:Page>{int(page)}</wd:Page><wd:Count>{int(count)}</wd:Count></wd:Response_Filter>'
            '<wd:Response_Group><wd:Include_Reference>true</wd:Include_Reference>'
            '<wd:Include_Personal_Information>true</wd:Include_Personal_Information>'
            '<wd:Include_Employment_Information>true</wd:Include_Employment_Information>'
            '<wd:Include_Organizations>true</wd:Include_Organizations></wd:Response_Group></wd:Get_Workers_Request>')


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    out = {}
    for w in root.iter(W("Worker")):
        d = w.find(W("Worker_Data"))
        if d is None:
            continue
        key = rid(w, W("Worker_Reference"), "Employee_ID") or text(d, W("Worker_ID"))
        name = d.find(f"{W('Personal_Data')}/{W('Name_Data')}/{W('Legal_Name_Data')}/{W('Name_Detail_Data')}")
        emp = d.find(W("Employment_Data"))
        pos = emp.find(f"{W('Worker_Job_Data')}/{W('Position_Data')}") if emp is not None else None
        status = emp.find(W("Worker_Status_Data")) if emp is not None else None
        orgs = supervisory_orgs(d)
        out[key] = {
            "first_name": text(name, W("First_Name")), "last_name": text(name, W("Last_Name")),
            "name_country": rid(name, W("Country_Reference"), "ISO_3166-1_Alpha-2_Code"),
            "hire_date": text(status, W("Hire_Date"))[:10],
            "hire_reason": rid(status, W("Hire_Reason_Reference"), "General_Event_Subcategory_ID"),
            "position_id": text(pos, W("Position_ID")),
            "job_profile": rid(pos.find(W("Job_Profile_Summary_Data")) if pos is not None else None, W("Job_Profile_Reference"), "Job_Profile_ID"),
            "location": rid(pos.find(W("Business_Site_Summary_Data")) if pos is not None else None, W("Location_Reference"), "Location_ID"),
            "worker_type": rid(pos, W("Worker_Type_Reference"), "Employee_Type_ID"),
            "time_type": rid(pos, W("Position_Time_Type_Reference"), "Position_Time_Type_ID"),
            "_organizations": orgs,
        }
    return out, 1, {}


def supervisory_orgs(d):
    """Organisation reference IDs of the worker's supervisory organisations. Where Workday gives no organisation type
    the worker's organisations are all kept (looser: an ID shared with a company or cost centre would also pass)."""
    typed, untyped = set(), set()
    for wo in d.iter(W("Worker_Organization_Data")):
        ids = {i.text for i in wo.iter(W("ID")) if i.get(W("type")) == "Organization_Reference_ID" and i.text}
        types = {(i.text or "").upper() for i in wo.iter(W("ID")) if i.get(W("type")) == "Organization_Type_ID"}
        if types:
            if "SUPERVISORY" in types:
                typed |= ids
        else:
            untyped |= ids
    return sorted(typed | untyped)


def compare(want, have):
    """Fields that differ. The organisation passes when the worker belongs to it; an empty position ID in the file
    means the hire was into a job management team, so whatever position Workday made is fine."""
    out = {}
    for k, v in want.items():
        if k == "supervisory_org":
            if v not in have.get("_organizations", []):
                out[k] = {"from": have.get("_organizations"), "to": v}
        elif k == "position_id" and not v:
            continue
        elif have.get(k) != v:
            out[k] = {"from": have.get(k), "to": v}
    return out
