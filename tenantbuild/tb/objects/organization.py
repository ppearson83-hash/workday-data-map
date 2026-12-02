"""Organisation adapter: template values <-> Add_Update_Organization / Get_Organizations (TB-007).

Workday names this request element Organization_Add_Update (not <Operation>_Request); ops.json lists it as the
operation's request_element so the client's guard accepts it. Type, subtype and visibility are sent by name; Workday
reports type and subtype back as IDs (the same words with _ for spaces).

arrange() orders the rows parent first and rejects a row whose superior is missing, of another type, or part of a loop.
manager_less is checked on read-back only: Tenant Build never assigns a manager (a human_only role assignment), so an
organisation that has one is reported, never changed. refuse_update() blocks any update to an organisation with a
manager, any move to a new superior, and any update the request does not name in update_existing.
"""
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from .common import VERSION, W, ref, rid, text, total_pages

OWNED = ["name", "type", "subtype", "superior", "code", "location", "staffing_model"]
STAFFING = {"Job Management": "Job_Management", "Position Management": "Position_Management"}
READBACK_ONLY = ("manager_less",)


def _name(wd_id):
    return wd_id.replace("_", " ")


def desired(v):
    return {"name": v.get("name") or "", "type": v.get("type") or "", "subtype": v.get("subtype") or "",
            "superior": v.get("superior") or "", "code": v.get("code") or "", "location": v.get("location") or "",
            "staffing_model": _staffing(v), "manager_less": True}


def _staffing(v):
    """A supervisory organisation's staffing model (Job_Management unless the row says otherwise); "" for other types."""
    return (v.get("staffing_model") or "Job_Management") if v.get("type") == "Supervisory" else ""


def build(v, add_only):
    sup = ref("Superior_Organization_Reference", "Organization_Reference_ID", v["superior"]) if v.get("superior") else ""
    code = f'<wd:Organization_Code>{escape(v["code"])}</wd:Organization_Code>' if v.get("code") else ""
    site = ref("Primary_Business_Site_Reference", "Location_ID", v["location"]) if v.get("location") else ""
    date = escape(v.get("availability_date") or "2000-01-01")
    # Workday needs a staffing model to create a supervisory organisation and never lets it change, so it is sent only
    # on a create, only for a supervisory organisation, and only as one of the two fixed elements (security review #292).
    model = _staffing(v) if add_only else ""
    staffing = {"Job_Management": "<wd:Job_Management_Enabled>true</wd:Job_Management_Enabled>",
                "Position_Management": "<wd:Position_Management_Enabled>true</wd:Position_Management_Enabled>"}.get(model, "")
    return (f'<wd:Organization_Add_Update wd:version="{VERSION}"><wd:Organization_Data wd:Effective_Date="{date}">'
            f'<wd:Organization_Reference_ID>{escape(v["org_id"])}</wd:Organization_Reference_ID>'
            f'<wd:Organization_Name>{escape(v["name"])}</wd:Organization_Name>'
            f'<wd:Availability_Date>{date}</wd:Availability_Date>{code}{staffing}{sup}'
            f'<wd:Organization_Type_Reference><wd:Organization_Type_Name>{escape(_name(v["type"]))}</wd:Organization_Type_Name></wd:Organization_Type_Reference>'
            f'<wd:Organization_Subtype_Reference><wd:Organization_Subtype_Name>{escape(_name(v["subtype"]))}</wd:Organization_Subtype_Name></wd:Organization_Subtype_Reference>'
            '<wd:Organization_Visibility_Reference><wd:Organization_Visibility_Name>Everyone</wd:Organization_Visibility_Name></wd:Organization_Visibility_Reference>'
            f'{site}</wd:Organization_Data></wd:Organization_Add_Update>')


def read_body(ids=None, page=1, count=200):
    crit = ""
    if ids:
        crit = "<wd:Request_References>" + "".join(ref("Organization_Reference", "Organization_Reference_ID", i) for i in ids) + "</wd:Request_References>"
    return (f'<wd:Get_Organizations_Request wd:version="{VERSION}">{crit}<wd:Response_Filter><wd:Page>{int(page)}</wd:Page>'
            f'<wd:Count>{int(count)}</wd:Count></wd:Response_Filter>'
            '<wd:Response_Group><wd:Include_Hierarchy_Data>true</wd:Include_Hierarchy_Data>'
            '<wd:Include_Supervisory_Data>true</wd:Include_Supervisory_Data></wd:Response_Group>'
            '</wd:Get_Organizations_Request>')


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    out = {}
    for o in root.iter(W("Organization")):
        d = o.find(W("Organization_Data"))
        if d is None:
            continue
        key = rid(o, W("Organization_Reference"), "Organization_Reference_ID") or text(d, W("Reference_ID"))
        h = d.find(W("Hierarchy_Data"))
        sup = d.find(W("Supervisory_Data"))
        out[key] = {"name": text(d, W("Name")), "type": rid(d, W("Organization_Type_Reference"), "Organization_Type_ID"),
                    "subtype": rid(d, W("Organization_Subtype_Reference"), "Organization_Subtype_ID"),
                    "superior": rid(h, W("Superior_Organization_Reference"), "Organization_Reference_ID"),
                    "code": text(d, W("Organization_Code")),
                    "location": rid(sup, W("Location_Reference"), "Location_ID") if sup is not None else "",
                    "staffing_model": STAFFING.get(text(sup, W("Staffing_Model")), text(sup, W("Staffing_Model"))) if sup is not None else "",
                    "manager_less": d.find(W("Manager_Reference")) is None,
                    "inactive": text(d, W("Inactive")) in ("1", "true")}
    return out, total_pages(root), {"Organization_Reference_ID": set(out)}


def refuse_update(key, have, want, opts):
    """Why an update to an existing organisation is not sent, or None. Tenant Build only creates organisations and
    changes ones the request names: renaming or moving a team that has a manager, or moving any organisation under a
    new superior, is a reorganisation that goes through Workday's business process with people (security review #292)."""
    if have.get("manager_less") is False:
        return ("this organisation has a manager, so a change to it is a reorganisation that people make in Workday; "
                "Tenant Build does not send it")
    if have.get("staffing_model", "") != want.get("staffing_model", ""):
        return "Workday never lets an organisation's staffing model change"
    if have.get("superior", "") != want.get("superior", ""):
        return (f"moving an existing organisation from superior {have.get('superior') or '(none)'} to "
                f"{want.get('superior') or '(none)'} is a reorganisation that people make in Workday")
    if key not in (opts.get("update_existing") or []):
        return ("this organisation already exists. Tenant Build changes an existing organisation only when the request "
                "names it in update_existing (check it is one Tenant Build loaded)")
    return None


def arrange(rows, existing, rejected=()):
    """(rows parent first, rejects). A superior must be in this file or already in the tenant, of the same type.
    rejected: keys the template check already rejected, so a child of one says so."""
    by_id = {r["values"]["org_id"]: r for r in rows}
    order, state, rejects = [], {}, []

    def reason(r):
        v, sup = r["values"], r["values"].get("superior")
        if not sup:
            return None
        if sup == v["org_id"]:
            return "is its own superior"
        if sup in by_id:
            if by_id[sup]["values"]["type"] != v["type"]:
                return f"superior {sup} is a {by_id[sup]['values']['type']}, not a {v['type']}"
            return None
        if sup in existing:
            t = existing[sup].get("type")
            if not t:
                return f"superior {sup} is in the tenant but its type is unknown, so it may be in another hierarchy"
            if t.lower() != v["type"].lower():
                return f"superior {sup} is a {t} in the tenant, not a {v['type']}"
            return None
        if sup in rejected:
            return f"its superior {sup} is rejected"
        return f"superior {sup} is neither in this file nor in the tenant"

    bad = {}
    for k, r in by_id.items():
        why = reason(r)
        if why:
            bad[k] = why

    def visit(k, path):
        if state.get(k) == "done" or k in bad:
            return
        if state.get(k) == "visiting":
            for p in path[path.index(k):]:
                bad.setdefault(p, "is part of a superior loop: " + " -> ".join(path[path.index(k):] + [k]))
            return
        state[k] = "visiting"
        sup = by_id[k]["values"].get("superior")
        if sup in by_id:
            visit(sup, path + [k])
            if sup in bad:
                bad.setdefault(k, f"its superior {sup} is rejected")
        state[k] = "done"
        if k not in bad:
            order.append(by_id[k])

    for k in by_id:
        visit(k, [])
    order = [r for r in order if r["values"]["org_id"] not in bad]
    rejects = [{"line": by_id[k]["line"], "key": k, "errors": [f"Superior: {why}"]} for k, why in bad.items()]
    return order, sorted(rejects, key=lambda x: x["line"])
