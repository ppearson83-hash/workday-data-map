"""Job family group adapter: template values <-> Put_Job_Family_Group / Get_Job_Family_Groups (TB-006).

The families column is the group's whole membership. Groups and families share the Job_Family_ID reference type.
"""
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from .common import VERSION, W, boolean, flag, get_body, ref, rid, rids, text, total_pages, unsent

OWNED = ["name", "summary", "families", "inactive"]
SENT = {"ID", "Effective_Date", "Name", "Summary", "Inactive", "Job_Family_Data"}


def desired(v):
    return {"name": v.get("name") or "", "summary": v.get("summary") or "",
            "families": sorted(v.get("families") or []), "inactive": bool(v.get("inactive"))}


def build(v, add_only):
    gid = v["job_family_group_id"]
    summary = f'<wd:Summary>{escape(v["summary"])}</wd:Summary>' if v.get("summary") else ""
    fams = "".join(f'<wd:Job_Family_Data>{ref("Job_Family_Reference", "Job_Family_ID", f)}</wd:Job_Family_Data>'
                   for f in v.get("families") or [])
    return (f'<wd:Put_Job_Family_Group_Request wd:Add_Only="{boolean(add_only)}" wd:version="{VERSION}">'
            f'{"" if add_only else ref("Job_Family_Group_Reference", "Job_Family_ID", gid)}'
            f'<wd:Job_Family_Group_Data><wd:ID>{escape(gid)}</wd:ID>'
            f'<wd:Effective_Date>{escape(v.get("effective_date") or "2000-01-01")}</wd:Effective_Date>'
            f'<wd:Name>{escape(v["name"])}</wd:Name>{summary}<wd:Inactive>{boolean(v.get("inactive"))}</wd:Inactive>{fams}'
            f'</wd:Job_Family_Group_Data></wd:Put_Job_Family_Group_Request>')


def read_body(ids=None, page=1, count=100):
    return get_body("Get_Job_Family_Groups", "Job_Family_Group_Reference", "Job_Family_ID", ids, page, count)


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    out, fams = {}, set()
    for g in root.iter(W("Job_Family_Group")):
        d = g.find(W("Job_Family_Group_Data"))
        if d is None:
            continue
        key = rid(g, W("Job_Family_Group_Reference"), "Job_Family_ID") or text(d, W("ID"))
        members = rids(d, W("Job_Family_Data") + "/" + W("Job_Family_Reference"), "Job_Family_ID")
        fams.update(members)
        out[key] = {"name": text(d, W("Name")), "summary": text(d, W("Summary")), "families": members,
                    "inactive": flag(d, W("Inactive")), "_unowned": unsent(d, SENT)}
    return out, total_pages(root), {"Job_Family_ID": fams}
