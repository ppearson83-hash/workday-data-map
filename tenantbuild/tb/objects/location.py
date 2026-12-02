"""Location adapter: template values <-> Put_Location / Get_Locations (TB-004).

desired()   template values -> the comparable record Tenant Build owns
build()     template values -> Put_Location_Request body (element order follows schemas/Human_Resources.Put_Location.xsd)
parse()     Get_Locations response -> {location_id: comparable record + what the template does not own}
"""
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

WD = "urn:com.workday/bsvc"
W = lambda t: f"{{{WD}}}{t}"
VERSION = "v45.0"
# Location_Data children build() sends, and ones Workday fills in itself (never sent, never lost)
SENT = {"Location_ID", "Location_Name", "Location_Usage_Reference", "Location_Type_Reference", "Inactive",
        "Time_Profile_Reference", "Locale_Reference", "Time_Zone_Reference", "Default_Currency_Reference", "Contact_Data"}
SYSTEM = {"Integration_ID_Data", "Effective_Date"}
OWNED = ["name", "usage", "type", "hours", "time_zone", "locale", "currency", "address_line_1", "address_line_2",
         "city", "region", "postal_code", "country", "inactive"]


def ref(tag, id_type, value):
    return f'<wd:{tag}><wd:ID wd:type="{id_type}">{escape(value)}</wd:ID></wd:{tag}>'


def desired(v):
    return {k: (sorted(v[k]) if isinstance(v.get(k), list) else (v.get(k) or ("" if k != "inactive" else False))) for k in OWNED}


def build(v, add_only):
    loc_id = v["location_id"]
    lines = f'<wd:Address_Line_Data wd:Type="ADDRESS_LINE_1">{escape(v["address_line_1"])}</wd:Address_Line_Data>'
    if v.get("address_line_2"):
        lines += f'<wd:Address_Line_Data wd:Type="ADDRESS_LINE_2">{escape(v["address_line_2"])}</wd:Address_Line_Data>'
    region = ref("Country_Region_Reference", "ISO_3166-2_Country-Region_Code", f'{v["country"]}-{v["region"]}') if v.get("region") else ""
    postal = f'<wd:Postal_Code>{escape(v["postal_code"])}</wd:Postal_Code>' if v.get("postal_code") else ""
    address = (f'<wd:Address_Data wd:Effective_Date="2000-01-01">'
               f'{ref("Country_Reference", "ISO_3166-1_Alpha-2_Code", v["country"])}{lines}'
               f'<wd:Municipality>{escape(v["city"])}</wd:Municipality>{region}{postal}'
               f'<wd:Usage_Data wd:Public="true"><wd:Type_Data wd:Primary="true">'
               f'{ref("Type_Reference", "Communication_Usage_Type_ID", "BUSINESS")}</wd:Type_Data></wd:Usage_Data>'
               f'</wd:Address_Data>')
    usage = "".join(ref("Location_Usage_Reference", "Location_Usage_ID", u) for u in v["usage"])
    typ = ref("Location_Type_Reference", "Location_Type_ID", v["type"]) if v.get("type") else ""
    hours = ref("Time_Profile_Reference", "Time_Profile_ID", v["hours"]) if v.get("hours") else ""
    locale = ref("Locale_Reference", "Locale_ID", v["locale"]) if v.get("locale") else ""
    return (f'<wd:Put_Location_Request wd:Add_Only="{"true" if add_only else "false"}" wd:version="{VERSION}">'
            f'{"" if add_only else ref("Location_Reference", "Location_ID", loc_id)}'
            f'<wd:Location_Data><wd:Location_ID>{escape(loc_id)}</wd:Location_ID>'
            f'<wd:Location_Name>{escape(v["name"])}</wd:Location_Name>{usage}{typ}'
            f'<wd:Inactive>{"true" if v.get("inactive") else "false"}</wd:Inactive>{hours}{locale}'
            f'{ref("Time_Zone_Reference", "Time_Zone_ID", v["time_zone"])}'
            f'{ref("Default_Currency_Reference", "Currency_ID", v["currency"])}'
            f'<wd:Contact_Data>{address}</wd:Contact_Data></wd:Location_Data></wd:Put_Location_Request>')


def read_body(ids=None, page=1, count=100):
    crit = ""
    if ids:
        crit = "<wd:Request_References>" + "".join(
            f'<wd:Location_Reference><wd:ID wd:type="Location_ID">{escape(i)}</wd:ID></wd:Location_Reference>' for i in ids
        ) + "</wd:Request_References>"
    return (f'<wd:Get_Locations_Request wd:version="{VERSION}">{crit}<wd:Response_Filter><wd:Page>{page}</wd:Page>'
            f'<wd:Count>{count}</wd:Count></wd:Response_Filter></wd:Get_Locations_Request>')


def _id(el, path, id_type):
    if el is None:
        return ""
    for r in el.findall(path):
        for i in r.findall(W("ID")):
            if i.get(W("type")) == id_type:
                return i.text or ""
    return ""


def _ids(el, path, id_type):
    return sorted(i.text for r in el.findall(path) for i in r.findall(W("ID")) if i.get(W("type")) == id_type)


def _text(el, path):
    x = el.find(path) if el is not None else None
    return (x.text or "").strip() if x is not None else ""


def parse(xml_bytes):
    """Returns (records by location_id, total_pages, seen reference ids by type)."""
    root = ET.fromstring(xml_bytes)
    out, seen = {}, {}
    pages = root.find(f".//{W('Response_Results')}/{W('Total_Pages')}")
    for loc in root.iter(W("Location")):
        d = loc.find(W("Location_Data"))
        if d is None:
            continue
        addr = d.find(f"{W('Contact_Data')}/{W('Address_Data')}")
        lines = {a.get(W("Type")): (a.text or "") for a in (addr.findall(W("Address_Line_Data")) if addr is not None else [])}
        region = _id(addr, W("Country_Region_Reference"), "ISO_3166-2_Code")
        contact = d.find(W("Contact_Data"))
        rec = {
            "name": _text(d, W("Location_Name")),
            "usage": _ids(d, W("Location_Usage_Reference"), "Location_Usage_ID"),
            "type": _id(d, W("Location_Type_Reference"), "Location_Type_ID"),
            "hours": _id(d, W("Time_Profile_Reference"), "Time_Profile_ID"),
            "time_zone": _id(d, W("Time_Zone_Reference"), "Time_Zone_ID"),
            "locale": _id(d, W("Locale_Reference"), "Locale_ID"),
            "currency": _id(d, W("Default_Currency_Reference"), "Currency_ID"),
            "address_line_1": lines.get("ADDRESS_LINE_1", ""),
            "address_line_2": lines.get("ADDRESS_LINE_2", ""),
            "city": _text(addr, W("Municipality")),
            "region": region,
            "postal_code": _text(addr, W("Postal_Code")),
            "country": _id(addr, W("Country_Reference"), "ISO_3166-1_Alpha-2_Code"),
            "inactive": _text(d, W("Inactive")) in ("1", "true"),
        }
        # Contact items this template does not carry: Put_Location replaces Contact_Data (LESSONS.md), so they would be lost
        other = {k: len(contact.findall(W(k))) for k in ("Phone_Data", "Email_Address_Data", "Web_Address_Data", "Instant_Messenger_Data")} if contact is not None else {}
        other["Address_Data"] = max(0, len(contact.findall(W("Address_Data"))) - 1) if contact is not None else 0
        if addr is not None:
            for k in ("Submunicipality_Data", "Subregion_Data", "Country_City_Reference"):
                other[k] = len(addr.findall(W(k)))
            other["Address_Line_Data (line 3+)"] = sum(1 for t in lines if t not in ("ADDRESS_LINE_1", "ADDRESS_LINE_2"))
        # Location fields this template does not send: an update would clear them, so the plan blocks it
        for child in d:
            local = child.tag.split("}")[1]
            if local not in SENT and local not in SYSTEM:
                other[local] = other.get(local, 0) + 1
        rec["_unowned"] = {k: n for k, n in other.items() if n}
        for field, id_type in (("type", "Location_Type_ID"), ("hours", "Time_Profile_ID"), ("time_zone", "Time_Zone_ID"),
                               ("locale", "Locale_ID"), ("currency", "Currency_ID"), ("country", "ISO_3166-1_Alpha-2_Code")):
            if rec[field]:
                seen.setdefault(id_type, set()).add(rec[field])
        for u in rec["usage"]:
            seen.setdefault("Location_Usage_ID", set()).add(u)
        out[_text(d, W("Location_ID"))] = rec
    return out, int(pages.text) if pages is not None and pages.text else 1, seen
