"""Small XML helpers the object adapters share."""
from xml.sax.saxutils import escape

WD = "urn:com.workday/bsvc"
VERSION = "v45.0"


def W(t):
    return f"{{{WD}}}{t}"


def ref(tag, id_type, value):
    return f'<wd:{tag}><wd:ID wd:type="{id_type}">{escape(value)}</wd:ID></wd:{tag}>'


def get_body(op, ref_tag, id_type, ids=None, page=1, count=100):
    """Get_<op>_Request for every record (paged) or only the given IDs."""
    crit = ""
    if ids:
        crit = "<wd:Request_References>" + "".join(ref(ref_tag, id_type, i) for i in ids) + "</wd:Request_References>"
    return (f'<wd:{op}_Request wd:version="{VERSION}">{crit}<wd:Response_Filter><wd:Page>{int(page)}</wd:Page>'
            f'<wd:Count>{int(count)}</wd:Count></wd:Response_Filter></wd:{op}_Request>')


def rid(el, path, id_type):
    if el is None:
        return ""
    for r in el.findall(path):
        for i in r.findall(W("ID")):
            if i.get(W("type")) == id_type:
                return i.text or ""
    return ""


def rids(el, path, id_type):
    if el is None:
        return []
    return sorted(i.text for r in el.findall(path) for i in r.findall(W("ID")) if i.get(W("type")) == id_type)


def text(el, path):
    x = el.find(path) if el is not None else None
    return (x.text or "").strip() if x is not None else ""


def flag(el, path):
    return text(el, path) in ("1", "true")


def boolean(v):
    return "true" if v else "false"


def total_pages(root):
    p = root.find(f".//{W('Response_Results')}/{W('Total_Pages')}")
    return int(p.text) if p is not None and p.text else 1


def unsent(el, sent, system=()):
    """Children of el the adapter does not send: an update that replaces el would clear them."""
    out = {}
    for child in (el if el is not None else []):
        local = child.tag.split("}")[1]
        if local in sent or local in system:
            continue
        if (child.text or "").strip() in ("0", "false") and not len(child):
            continue   # a false flag holds nothing to lose
        out[local] = out.get(local, 0) + 1
    return out
