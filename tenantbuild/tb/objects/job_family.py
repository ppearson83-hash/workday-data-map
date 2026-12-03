"""Job family adapter: template values <-> Put_Job_Family / Get_Job_Families (TB-006).

Effective_Date is sent but never compared: Get_Job_Families reports the as-of date of the read, not the date sent.
"""
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from .common import VERSION, W, boolean, flag, get_body, ref, rid, text, total_pages, unsent

OWNED = ["name", "summary", "inactive"]
SENT = {"ID", "Effective_Date", "Name", "Summary", "Inactive"}


def desired(v):
    return {"name": v.get("name") or "", "summary": v.get("summary") or "", "inactive": bool(v.get("inactive"))}


def build(v, add_only):
    fid = v["job_family_id"]
    summary = f'<wd:Summary>{escape(v["summary"])}</wd:Summary>' if v.get("summary") else ""
    return (f'<wd:Put_Job_Family_Request wd:Add_Only="{boolean(add_only)}" wd:version="{VERSION}">'
            f'{"" if add_only else ref("Job_Family_Reference", "Job_Family_ID", fid)}'
            f'<wd:Job_Family_Data><wd:ID>{escape(fid)}</wd:ID>'
            f'<wd:Effective_Date>{escape(v.get("effective_date") or "2000-01-01")}</wd:Effective_Date>'
            f'<wd:Name>{escape(v["name"])}</wd:Name>{summary}<wd:Inactive>{boolean(v.get("inactive"))}</wd:Inactive>'
            f'</wd:Job_Family_Data></wd:Put_Job_Family_Request>')


def read_body(ids=None, page=1, count=100):
    return get_body("Get_Job_Families", "Job_Family_Reference", "Job_Family_ID", ids, page, count)


# Unowned fields that follow from other objects a package loads (a profile written into the family raises the count):
# the before-and-after comparison (TB-010) counts a change to these alone as a knock-on, not someone else's change.
DERIVED_UNOWNED = {"job profiles in the family"}


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    out = {}
    for f in root.iter(W("Job_Family")):
        d = f.find(W("Job_Family_Data"))
        if d is None:
            continue
        key = rid(f, W("Job_Family_Reference"), "Job_Family_ID") or text(d, W("ID"))
        rec = {"name": text(d, W("Name")), "summary": text(d, W("Summary")), "inactive": flag(d, W("Inactive"))}
        # job profiles in the family come from the job profile template; Put_Job_Family can replace that list
        rec["_unowned"] = {k if k != "Job_Profile_Data" else "job profiles in the family": n
                           for k, n in unsent(d, SENT).items()}
        out[key] = rec
    return out, total_pages(root), {"Job_Family_ID": set(out)}
