"""FIN-017: request and response fields of the essential Finance operations, read from Workday's published service schemas.

    python3 blueprint/finance/api_fields/extract.py <schema_dir> <kb_dir> <out_csv>

<schema_dir> holds <Service>.xsd and <Service>.wsdl (v45.2) for each service, and v46.0/<Service>.* for the
operations that v45.2 does not have yet, downloaded from Workday's public API
directory (community.workday.com/sites/default/files/file-hosting/productionapi/<Service>/v45.2/). They are not
committed: only field names, paths, types and occurrence come out, never a value (SEC-003).
The essential operations are the SOAP operations named in the 'Essential operations' table of
blueprint/finance/apis.md that resolve in <kb_dir>/apis/operations.csv, plus EXTRA_OPS. The same input gives the same bytes.
"""
import csv
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

VERSION = 'v45.2'
FALLBACK = 'v46.0'  # operations added after v45.2 (Get_Fiscal_Years, Put_Fiscal_Year) are read from <schema_dir>/v46.0/
XS = '{http://www.w3.org/2001/XMLSchema}'
WS = '{http://schemas.xmlsoap.org/wsdl/}'
MAX_DEPTH = 8
VERB = r'(?:Get|Put|Submit|Import|Register|Place|Transfer|Dispose|Adjust|Update|Bulk_Import)'
# Operations outside the apis.md list that a known gap names as its close (KG-02: position budgets).
EXTRA_OPS = ['Financial_Management.Get_Position_Budgets']
FIELDS = ['op_id', 'direction', 'field_path', 'depth', 'kind', 'xsd_type', 'min_occurs', 'max_occurs', 'required', 'in_choice',
          'source']
SOURCE = 'public_api_directory (published service schema {v})'


def strip(q):
    return (q or '').split(':')[-1]


def essential_ops(apis_md, ops_csv):
    sec = apis_md.split('## Essential operations')[1].split('\n## ')[0]
    names = {n.rstrip('_') for n in re.findall(r'\b(' + VERB + r'_[A-Za-z_]+)', sec)}
    with open(ops_csv, newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    found = sorted({r['op_id'] for r in rows if r['protocol'] == 'SOAP' and (r['operation'] in names or r['op_id'] in EXTRA_OPS)})
    unresolved = sorted(names - {r['operation'] for r in rows if r['protocol'] == 'SOAP'})
    return found, unresolved


class Schema:
    def __init__(self, xsd, wsdl):
        root = ET.parse(xsd).getroot()
        self.elements = {e.get('name'): strip(e.get('type')) for e in root.findall(XS + 'element')}
        self.complex = {e.get('name'): e for e in root.findall(XS + 'complexType')}
        self.simple = {e.get('name'): e for e in root.findall(XS + 'simpleType')}
        w = ET.parse(wsdl).getroot()
        msg = {m.get('name'): strip(m.find(WS + 'part').get('element')) for m in w.findall(WS + 'message') if m.find(WS + 'part') is not None}
        self.ops = {}
        for pt in w.findall(WS + 'portType'):
            for o in pt.findall(WS + 'operation'):
                i, out = o.find(WS + 'input'), o.find(WS + 'output')
                self.ops[o.get('name')] = (msg.get(strip(i.get('message'))) if i is not None else None,
                                           msg.get(strip(out.get('message'))) if out is not None else None)

    def simple_type(self, el):
        """Base type of an element's inline or named simple type, with length or digits when the schema gives them."""
        t = strip(el.get('type'))
        node = self.simple.get(t) if t else el.find(XS + 'simpleType')
        if node is None:
            return t
        r = node.find('.//' + XS + 'restriction')
        base = strip(r.get('base')) if r is not None else ''
        facets = {strip(c.tag.split('}')[1]): c.get('value') for c in (r if r is not None else [])}
        if 'totalDigits' in facets:
            base += f"({facets['totalDigits']},{facets.get('fractionDigits', '0')})"
        elif 'maxLength' in facets:
            base += f"({facets['maxLength']})"
        n = sum(1 for _ in node.iter(XS + 'enumeration'))
        return base + (f' enum[{n}]' if n else '')

    def children(self, tname):
        """(element or attribute node, in_choice) in document order, extension bases first."""
        ct = self.complex.get(tname)
        if ct is None:
            return
        for ext in ct.iter(XS + 'extension'):
            base = strip(ext.get('base'))
            if base in self.complex:
                yield from self.children(base)
        yield from self._walk(ct, False)

    def _walk(self, node, in_choice):
        for c in node:
            tag = c.tag.split('}')[1]
            if tag == 'element':
                yield c, in_choice
            elif tag == 'attribute':
                yield c, False
            elif tag in ('sequence', 'all', 'complexContent', 'simpleContent', 'extension', 'restriction'):
                yield from self._walk(c, in_choice)
            elif tag == 'choice':
                yield from self._walk(c, True)


def flatten(sch, op_id, direction, root_type, version):
    rows = []

    def walk(tname, path, depth, stack):
        for c, in_choice in sch.children(tname):
            is_attr = c.tag == XS + 'attribute'
            name = c.get('name') or strip(c.get('ref'))
            if not name:
                continue
            fpath = f"{path}/{'@' if is_attr else ''}{name}"
            t = strip(c.get('type'))
            if is_attr:
                mn, mx = ('1' if c.get('use') == 'required' else '0'), '1'
            else:
                mn, mx = c.get('minOccurs', '1'), c.get('maxOccurs', '1')
            if t.endswith('ObjectType'):
                kind, xtype = 'reference', t[:-len('ObjectType')] + '_Reference'
            elif t in sch.complex:
                kind, xtype = 'group', t
            else:
                kind, xtype = ('attribute' if is_attr else 'value'), sch.simple_type(c)
            rows.append(dict(op_id=op_id, direction=direction, field_path=fpath, depth=depth, kind=kind,
                             xsd_type=xtype, min_occurs=mn, max_occurs='n' if mx == 'unbounded' else mx,
                             required='True' if mn != '0' and not in_choice else 'False', in_choice=str(in_choice),
                             source=SOURCE.format(v=version)))
            if kind == 'group':
                if t in stack or depth >= MAX_DEPTH:
                    rows[-1]['kind'] = 'group (not expanded: repeats a parent)' if t in stack else 'group (not expanded: depth limit)'
                else:
                    walk(t, fpath, depth + 1, stack | {t})

    walk(root_type, '', 1, {root_type})
    return rows


def main(argv):
    sdir, kb, out = Path(argv[0]), Path(argv[1]), Path(argv[2])
    repo = Path(__file__).resolve().parents[3]
    ops, unresolved = essential_ops((repo / 'blueprint/finance/apis.md').read_text(encoding='utf-8'), kb / 'apis/operations.csv')
    schemas, rows, missing = {}, [], []
    for op_id in ops:
        svc, op = op_id.split('.', 1)
        found = None
        for version, d in ((VERSION, sdir), (FALLBACK, sdir / FALLBACK)):
            key = (svc, version)
            if key not in schemas:
                schemas[key] = Schema(d / f'{svc}.xsd', d / f'{svc}.wsdl') if (d / f'{svc}.wsdl').exists() else None
            if schemas[key] and op in schemas[key].ops:
                found = version, schemas[key]
                break
        if not found:
            missing.append(op_id)
            continue
        version, sch = found
        for direction, el in zip(('request', 'response'), sch.ops[op]):
            if el:
                rows.extend(flatten(sch, op_id, direction, sch.elements[el], version))
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    print(f'{len(rows)} fields for {len(ops) - len(missing)} operations; in neither the {VERSION} nor the {FALLBACK} WSDL: {missing}; '
          f'names in apis.md with no SOAP operation: {unresolved}')


if __name__ == '__main__':
    main(sys.argv[1:])
