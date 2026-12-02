"""Workday schema helpers (TB-002). Stdlib only.

subset(): cut the types one operation needs out of a service WSDL. tb/schemas.py runs it at run time on the WSDL
Workday publishes; no slice is kept in the repository (TB-012).
Validator: checks a built request against that XSD: element names, order, required elements, and no unknown
elements. It covers the parts of XML Schema Workday's WSDL uses (sequence, choice, element ref/type, complexContent
extension, simpleContent); attributes and value facets are not checked.
"""
import re
import xml.etree.ElementTree as ET

XS = "http://www.w3.org/2001/XMLSchema"
WD = "urn:com.workday/bsvc"
Q = lambda t: f"{{{XS}}}{t}"


def _local(qname):
    return qname.split(":", 1)[1] if qname and ":" in qname else qname


def subset(wsdl_bytes, elements):
    """Return an xsd:schema string holding `elements` and every type they reach."""
    root = ET.fromstring(wsdl_bytes)
    schema = root.find(f".//{Q('schema')}")
    els = {e.get("name"): e for e in schema.findall(Q("element"))}
    types = {t.get("name"): t for t in list(schema.findall(Q("complexType"))) + list(schema.findall(Q("simpleType")))}
    keep_e, keep_t, todo = set(), set(), [("e", n) for n in elements]
    while todo:
        kind, name = todo.pop()
        node = (els if kind == "e" else types).get(name)
        if node is None or name in (keep_e if kind == "e" else keep_t):
            continue
        (keep_e if kind == "e" else keep_t).add(name)
        for d in node.iter():
            for attr, k in (("type", "t"), ("base", "t"), ("ref", "e"), ("itemType", "t")):
                v = d.get(attr)
                if v and v.startswith("wd:"):
                    todo.append((k, _local(v)))
    ET.register_namespace("xsd", XS); ET.register_namespace("wd", WD)
    out = ET.Element(Q("schema"), {"targetNamespace": WD, "elementFormDefault": "qualified", "attributeFormDefault": "qualified"})
    for n in sorted(keep_e):
        out.append(els[n])
    for n in sorted(keep_t):
        out.append(types[n])
    for d in out.iter():   # documentation is long and not needed to validate
        for a in [c for c in list(d) if c.tag == Q("annotation")]:
            d.remove(a)
    return ET.tostring(out, encoding="unicode")


def operations(wsdl_bytes, pattern):
    """Names of the WSDL's operations matching a regex, e.g. which write operations exist for job profiles."""
    root = ET.fromstring(wsdl_bytes)
    names = {o.get("name") for o in root.iter("{http://schemas.xmlsoap.org/wsdl/}operation") if o.get("name")}
    return sorted(n for n in names if re.search(pattern, n))


class Validator:
    def __init__(self, xsd_text):
        s = ET.fromstring(xsd_text)
        self.els = {e.get("name"): e for e in s.findall(Q("element"))}
        self.types = {t.get("name"): t for t in s.findall(Q("complexType"))}

    def validate(self, el):
        """Errors for element `el` (an ET element in the wd namespace) against its global declaration."""
        foreign = sorted({x.tag for x in el.iter() if not x.tag.startswith(f"{{{WD}}}")})
        if foreign:
            return [f"elements outside the Workday namespace: {foreign}"]
        name = el.tag.split("}")[1]
        if name not in self.els:
            return [f"{name}: not a declared element"]
        errs = []
        self._check(el, self.els[name], name, errs)
        return errs

    def _type_of(self, decl):
        t = decl.get("type")
        if t and t.startswith("wd:"):
            return self.types.get(_local(t))
        return decl.find(Q("complexType"))

    def _particles(self, ctype):
        """The content model of a complex type as a list of ('seq'|'choice', node), following extension bases."""
        if ctype is None:
            return []
        cc = ctype.find(Q("complexContent"))
        if cc is not None:
            ext = cc.find(Q("extension"))
            ext = ext if ext is not None else cc.find(Q("restriction"))
            base = self.types.get(_local(ext.get("base", ""))) if ext is not None else None
            own = [c for c in ext if c.tag in (Q("sequence"), Q("choice"))] if ext is not None else []
            return self._particles(base) + own
        return [c for c in ctype if c.tag in (Q("sequence"), Q("choice"))]

    def _check(self, el, decl, path, errs):
        ctype = self._type_of(decl)
        if ctype is None or ctype.find(Q("simpleContent")) is not None:
            if len(el):
                errs.append(f"{path}: takes a value, not child elements")
            return
        kids = list(el)
        i = 0
        for group in self._particles(ctype):
            i = self._match(group, kids, i, path, errs)
        for k in kids[i:]:
            errs.append(f"{path}: unexpected or out-of-order element {k.tag.split('}')[1]}")

    def _decl(self, d):
        if d.get("ref"):
            return _local(d.get("ref")), self.els.get(_local(d.get("ref")))
        return d.get("name"), d

    def _match(self, group, kids, i, path, errs):
        lo = int(group.get("minOccurs", "1"))
        if group.tag == Q("choice"):
            names = {}
            for d in group:
                if d.tag == Q("element"):
                    n, decl = self._decl(d); names[n] = decl
            hit = 0
            while i < len(kids) and kids[i].tag.split("}")[1] in names:
                n = kids[i].tag.split("}")[1]
                if names[n] is not None:
                    self._check(kids[i], names[n], f"{path}/{n}", errs)
                i += 1; hit += 1
            if hit == 0 and lo > 0 and all(int(d.get("minOccurs", "1")) > 0 for d in group if d.tag == Q("element")):
                errs.append(f"{path}: needs one of {sorted(names)}")
            return i
        for d in group:
            if d.tag in (Q("sequence"), Q("choice")):
                i = self._match(d, kids, i, path, errs); continue
            if d.tag != Q("element"):
                continue
            n, decl = self._decl(d)
            mn = int(d.get("minOccurs", "1")); mx = d.get("maxOccurs", "1")
            mx = 10 ** 9 if mx == "unbounded" else int(mx)
            c = 0
            while i < len(kids) and kids[i].tag.split("}")[1] == n and c < mx:
                if decl is not None:
                    self._check(kids[i], decl, f"{path}/{n}", errs)
                i += 1; c += 1
            if c < mn and lo > 0:
                errs.append(f"{path}: missing required element {n}")
        return i
