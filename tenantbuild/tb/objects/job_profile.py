"""Job profile adapter: template values <-> Submit_Job_Profile / Get_Job_Profiles (TB-006).

Submit_Job_Profile carries Business_Process_Parameters, so it is a draft_only operation (SEC-002): every request
sends Auto_Complete=false and the client refuses one that does not. Effective_Date is sent but never compared.
"""
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from .common import VERSION, W, boolean, flag, get_body, ref, rid, text, total_pages, unsent

OWNED = ["job_code", "title", "summary", "family", "management_level", "job_category", "public_job", "inactive"]
SENT_REQ = {"Job_Code", "Effective_Date", "Job_Profile_Basic_Data"}
SENT_BASIC = {"Inactive", "Job_Title", "Job_Profile_Summary", "Public_Job", "Management_Level_Reference",
              "Job_Category_Reference", "Job_Family_Data"}
SYSTEM_BASIC = {"Include_Job_Code_in_Name", "Work_Shift_Required", "Critical_Job"}


def desired(v):
    return {"job_code": v.get("job_code") or v["job_profile_id"], "title": v.get("title") or "",
            "summary": v.get("summary") or "", "family": v.get("family") or "",
            "management_level": v.get("management_level") or "", "job_category": v.get("job_category") or "",
            "public_job": bool(v.get("public_job")), "inactive": bool(v.get("inactive"))}


def build(v, add_only):
    d = desired(v)
    basic = (f'<wd:Inactive>{boolean(d["inactive"])}</wd:Inactive><wd:Job_Title>{escape(d["title"])}</wd:Job_Title>'
             + (f'<wd:Job_Profile_Summary>{escape(d["summary"])}</wd:Job_Profile_Summary>' if d["summary"] else "")
             + f'<wd:Public_Job>{boolean(d["public_job"])}</wd:Public_Job>'
             + (ref("Management_Level_Reference", "Management_Level_ID", d["management_level"]) if d["management_level"] else "")
             + (ref("Job_Category_Reference", "Job_Category_ID", d["job_category"]) if d["job_category"] else "")
             + f'<wd:Job_Family_Data>{ref("Job_Family_Reference", "Job_Family_ID", d["family"])}</wd:Job_Family_Data>')
    return (f'<wd:Submit_Job_Profile_Request wd:Add_Only="{boolean(add_only)}" wd:version="{VERSION}">'
            f'<wd:Business_Process_Parameters><wd:Auto_Complete>false</wd:Auto_Complete><wd:Run_Now>true</wd:Run_Now>'
            f'</wd:Business_Process_Parameters>'
            f'<wd:Job_Profile_Data><wd:Job_Profile_Reference>{escape(v["job_profile_id"])}</wd:Job_Profile_Reference>'
            f'<wd:Job_Profile_Request_Data><wd:Job_Code>{escape(d["job_code"])}</wd:Job_Code>'
            f'<wd:Effective_Date>{escape(v.get("effective_date") or "2000-01-01")}</wd:Effective_Date>'
            f'<wd:Job_Profile_Basic_Data>{basic}</wd:Job_Profile_Basic_Data>'
            f'</wd:Job_Profile_Request_Data></wd:Job_Profile_Data></wd:Submit_Job_Profile_Request>')


def read_body(ids=None, page=1, count=100):
    return get_body("Get_Job_Profiles", "Job_Profile_Reference", "Job_Profile_ID", ids, page, count)


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    out, seen = {}, {}
    for p in root.iter(W("Job_Profile")):
        data = p.find(W("Job_Profile_Data"))
        req = data.find(W("Job_Profile_Request_Data")) if data is not None else None
        b = req.find(W("Job_Profile_Basic_Data")) if req is not None else None
        if b is None:
            continue
        key = rid(p, W("Job_Profile_Reference"), "Job_Profile_ID") or text(data, W("Job_Profile_Reference"))
        rec = {"job_code": text(req, W("Job_Code")), "title": text(b, W("Job_Title")),
               "summary": text(b, W("Job_Profile_Summary")),
               "family": rid(b.find(W("Job_Family_Data")), W("Job_Family_Reference"), "Job_Family_ID"),
               "management_level": rid(b, W("Management_Level_Reference"), "Management_Level_ID"),
               "job_category": rid(b, W("Job_Category_Reference"), "Job_Category_ID"),
               "public_job": flag(b, W("Public_Job")), "inactive": flag(b, W("Inactive"))}
        lost = unsent(req, SENT_REQ)
        lost.update(unsent(b, SENT_BASIC, SYSTEM_BASIC))
        if len(b.findall(W("Job_Family_Data"))) > 1:
            lost["more than one job family"] = len(b.findall(W("Job_Family_Data"))) - 1
        rec["_unowned"] = lost
        for field, id_type in (("family", "Job_Family_ID"), ("management_level", "Management_Level_ID"),
                               ("job_category", "Job_Category_ID")):
            if rec[field]:
                seen.setdefault(id_type, set()).add(rec[field])
        out[key] = rec
    return out, total_pages(root), seen
