"""Ingest adapters (INT-002): machine-readable supplier specs to an Interface Spec Model (schemas/interface_spec.md).

    from_openapi(text, schema, base)   OpenAPI 3 (YAML or JSON): one component schema becomes one JSON record
    from_xsd(text, element, base)      XML Schema: one repeating element becomes one XML record
    from_field_table(text, base)       CSV field table (a supplier's field list), for csv or fixed-width files

base holds what a machine spec doesn't say (spec_id, supplier, direction, purpose, transport, population, and the
csv/fixed format options); the adapter fills format.type and records. Every source text goes through the SEC-022
gate first in strict mode: a spec describes fields, so any real-looking person in it stops the conversion.
Anything the adapter had to guess is marked `unsure: <reason>` on the field for a person to check, like the PDF route.
"""
import copy, csv, io, json, re
import yaml
from lxml import etree
from . import ingest, specmodel

XS = '{http://www.w3.org/2001/XMLSchema}'


class InvalidSpec(ValueError):
    pass


def snake(name):
    s = re.sub(r'^urn:.*:', '', str(name))
    s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', s)
    s = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', s)
    s = re.sub(r'[^A-Za-z0-9]+', '_', s).strip('_').lower()
    return s if re.match(r'[a-z]', s or '') else f'f_{s}'


def finish(base, fmt_type, record, fields):
    spec = copy.deepcopy(base)
    spec['format'] = {**(spec.get('format') or {}), 'type': fmt_type}
    seen = {}
    for f in fields:                                   # ids must be unique within the record
        n = seen.get(f['id'], 0)
        seen[f['id']] = n + 1
        if n:
            f['id'] = f"{f['id']}_{n + 1}"
    spec['records'] = [{**record, 'fields': fields}]
    problems = specmodel.validate(spec)
    if problems:
        raise InvalidSpec('converted spec is not valid:\n- ' + '\n- '.join(problems))
    return spec


def gated(text, name):
    safe, _ = ingest.prepare(text, name, strict=True)
    return safe


# ---------------------------------------------------------------- OpenAPI
OA_TYPES = {('string', None): 'string', ('string', 'date'): 'date', ('string', 'date-time'): 'datetime',
            ('integer', None): 'integer', ('number', None): 'decimal', ('boolean', None): 'boolean'}


def from_openapi(text, schema, base, record_id='record', occurs='per_worker'):
    doc = yaml.safe_load(gated(text, 'sample.yaml'))
    schemas = (doc.get('components') or {}).get('schemas') or {}

    def deref(s):
        while isinstance(s, dict) and '$ref' in s:
            s = schemas[s['$ref'].rsplit('/', 1)[1]]
        return s or {}

    fields = []

    def walk(s, path, required):
        s = deref(s)
        req = set(s.get('required') or [])
        for key, prop in (s.get('properties') or {}).items():
            prop = deref(prop)
            p = f'{path}.{key}' if path else key
            if prop.get('type') == 'object' or 'properties' in prop:
                walk(prop, p, required and key in req)
                continue
            f = {'id': snake(p.split('.')[-1] if not path else p.replace('.', '_')), 'name': p, 'seq': len(fields) + 1, 'json_path': p}
            if prop.get('type') == 'array':
                item = deref(prop.get('items'))
                sel = deref((item.get('properties') or {}).get('type'))
                if 'properties' in item and sel.get('enum'):
                    pick = f"{key}[type={sel['enum'][0]}]"
                    for sk, sp in item['properties'].items():
                        if sk == 'type':
                            continue
                        sp = deref(sp)
                        sub = f'{path}.{pick}.{sk}' if path else f'{pick}.{sk}'
                        g = {'id': snake(f"{key}_{sel['enum'][0]}_{sk}"), 'name': sub, 'seq': len(fields) + 1, 'json_path': sub}
                        g.update(field_type(sp, sk in set(item.get('required') or []) and required and key in req))
                        g['unsure'] = f"{key} is a list: took the element with type {sel['enum'][0]!r}; check which the supplier means"
                        fields.append(g)
                    continue
                f['unsure'] = f'{key} is a list; the engine sends one value, check which element the supplier means'
                prop = item
            f.update(field_type(prop, required and key in req))
            fields.append(f)

    walk(schemas[schema], '', True)
    return finish(base, 'json', {'id': record_id, 'name': schema, 'occurs': occurs}, fields)


def field_type(prop, required):
    out = {}
    if prop.get('enum'):
        out['type'] = 'enum'
        out['allowed'] = [{'code': str(v).lower() if isinstance(v, bool) else str(v)} for v in prop['enum']]
    else:
        t = OA_TYPES.get((prop.get('type'), prop.get('format') if prop.get('format') in ('date', 'date-time') else None))
        out['type'] = t or 'string'
    if prop.get('maxLength'):
        out['max_length'] = int(prop['maxLength'])
    if prop.get('format') == 'date':
        out['format'] = 'YYYY-MM-DD'
    out['required'] = 'M' if required else 'O'
    if prop.get('description'):
        out['description'] = ' '.join(str(prop['description']).split())
    if not prop.get('type') and not prop.get('enum'):
        out['unsure'] = 'no type given; assumed string'
    return out


# ---------------------------------------------------------------- XSD
XSD_TYPES = {'string': 'string', 'normalizedString': 'string', 'token': 'string', 'date': 'date', 'dateTime': 'datetime',
             'int': 'integer', 'integer': 'integer', 'long': 'integer', 'short': 'integer', 'nonNegativeInteger': 'integer',
             'positiveInteger': 'integer', 'decimal': 'decimal', 'double': 'decimal', 'float': 'decimal', 'boolean': 'boolean'}


def from_xsd(text, element, base, occurs='per_worker'):
    """element: the repeating record element (e.g. Member). Its parent element becomes format.root."""
    root = etree.fromstring(gated(text, 'sample.xsd').encode(), etree.XMLParser(resolve_entities=False, no_network=True))
    simple = {e.get('name'): e for e in root.iter(XS + 'simpleType') if e.get('name')}
    complex_ = {e.get('name'): e for e in root.iter(XS + 'complexType') if e.get('name')}
    els = [e for e in root.iter(XS + 'element') if e.get('name') == element]
    if not els:
        raise InvalidSpec(f'element {element} not in the schema')
    rec = els[0]
    parent = next((a for a in rec.iterancestors(XS + 'element')), None)
    if parent is None:   # referenced from a named complex type: find the element that uses it
        ct = next(rec.iterancestors(XS + 'complexType'), None)
        parent = next((e for e in root.iter(XS + 'element') if ct is not None and e.get('type', '').split(':')[-1] == ct.get('name')), None)
    fields = []

    def ctype(e):
        if e.get('type') and e.get('type').split(':')[-1] in complex_:
            return complex_[e.get('type').split(':')[-1]]
        return e.find(XS + 'complexType')

    def children(ct):
        """Element declarations directly in this type's sequence/all/choice groups (not inside nested elements)."""
        for node in ct:
            if node.tag == XS + 'element':
                yield node
            elif node.tag in (XS + 'sequence', XS + 'all', XS + 'choice', XS + 'complexContent', XS + 'extension'):
                yield from children(node)

    def walk(e, path, required):
        ct = ctype(e)
        for child in children(ct) if ct is not None else []:
            name = child.get('name') or (child.get('ref') or '').split(':')[-1]
            p = f'{path}/{name}' if path else name
            req = required and child.get('minOccurs', '1') != '0'
            if ctype(child) is not None and ctype(child).find('.//' + XS + 'element') is not None:
                walk(child, p, req)
                continue
            f = {'id': snake(p.replace('/', '_')), 'name': name, 'seq': len(fields) + 1, 'xml_path': p}
            f.update(xsd_type(child, simple))
            f['required'] = 'M' if req else 'O'
            if child.get('maxOccurs', '1') != '1':
                f['unsure'] = f"{name} may repeat (maxOccurs {child.get('maxOccurs')}); the engine sends one"
            doc = child.find(f'{XS}annotation/{XS}documentation')
            if doc is not None and (doc.text or '').strip():
                f['description'] = ' '.join(doc.text.split())
            fields.append(f)

    walk(rec, '', True)
    attrs = [a.get('name') for a in (ctype(rec).iter(XS + 'attribute') if ctype(rec) is not None else [])]
    b = copy.deepcopy(base)
    b['format'] = {**(b.get('format') or {}), 'root': parent.get('name') if parent is not None else 'records'}
    if attrs:   # the runtime writes elements only; say so rather than drop them silently
        sup = b.setdefault('supplier', {})
        sup['source_notes'] = (str(sup.get('source_notes') or '') + f" NOT CONVERTED: {element} attributes "
                               f"{', '.join(attrs)} (the engine writes XML elements only; add them by hand).").strip()
    return finish(b, 'xml', {'id': snake(element), 'name': element, 'occurs': occurs, 'xml_element': element}, fields)


def xsd_type(e, simple):
    out = {}
    st = e.find(XS + 'simpleType')
    t = (e.get('type') or '').split(':')[-1]
    if st is None and t in simple:
        st = simple[t]
    if st is not None:
        r = st.find(XS + 'restriction')
        t = (r.get('base') or '').split(':')[-1] if r is not None else 'string'
        enums = [x.get('value') for x in r.iter(XS + 'enumeration')] if r is not None else []
        ml = r.find(XS + 'maxLength') if r is not None else None
        if ml is None and r is not None:
            ml = r.find(XS + 'length')
        if enums:
            out['type'] = 'enum'
            out['allowed'] = [{'code': v} for v in enums]
        if ml is not None:
            out['max_length'] = int(ml.get('value'))
        pat = r.find(XS + 'pattern') if r is not None else None
        if pat is not None:
            out['format'] = pat.get('value')
    if 'type' not in out:
        out['type'] = XSD_TYPES.get(t, 'string')
        if t and t not in XSD_TYPES:
            out['unsure'] = f'XSD type {t} not recognised; assumed string'
    if out['type'] == 'date':
        out.setdefault('format', 'YYYY-MM-DD')
    return out


# ---------------------------------------------------------------- CSV field table
COLS = {'seq': ('seq', 'field no', 'field number', 'no', 'order', '#'),
        'name': ('field name', 'name', 'field', 'column', 'column name'),
        'required': ('status', 'mandatory', 'required', 'm/c/o', 'usage'),
        'type': ('type', 'data type', 'datatype'),
        'max_length': ('max length', 'length', 'max', 'size'),
        'start': ('start', 'start position', 'from', 'position'),
        'format': ('format',),
        'allowed': ('allowed values', 'values', 'valid values', 'codes'),
        'condition': ('condition', 'conditional on', 'notes on status'),
        'description': ('description', 'notes', 'definition')}
TABLE_TYPES = {'text': 'string', 'string': 'string', 'alphanumeric': 'string', 'char': 'string', 'varchar': 'string',
               'integer': 'integer', 'int': 'integer', 'number': 'integer', 'numeric': 'integer', 'decimal': 'decimal',
               'amount': 'decimal', 'money': 'decimal', 'date': 'date', 'datetime': 'datetime', 'timestamp': 'datetime',
               'boolean': 'boolean', 'yes/no': 'boolean', 'code': 'enum', 'enum': 'enum', 'list': 'enum'}
REQ = {'m': 'M', 'mandatory': 'M', 'required': 'M', 'y': 'M', 'yes': 'M', 'o': 'O', 'optional': 'O', 'n': 'O', 'no': 'O',
       'c': 'C', 'conditional': 'C'}


def from_field_table(text, base, record_id='detail', occurs='per_worker'):
    rows = list(csv.reader(io.StringIO(gated(text, 'sample.csv'))))
    hi = next(i for i, r in enumerate(rows) if sum(1 for c in r if c.strip().lower() in {a for v in COLS.values() for a in v}) >= 2)
    head = [c.strip().lower() for c in rows[hi]]
    col = {k: next((head.index(a) for a in al if a in head), None) for k, al in COLS.items()}
    if col['name'] is None:
        raise InvalidSpec('field table has no field name column')
    fixed = (base.get('format') or {}).get('type') == 'fixed'
    get = lambda r, k: (r[col[k]].strip() if col[k] is not None and col[k] < len(r) else '')
    fields = []
    for r in rows[hi + 1:]:
        if not get(r, 'name'):
            continue
        f = {'id': snake(get(r, 'name')), 'name': get(r, 'name')}
        f['seq'] = int(get(r, 'seq')) if get(r, 'seq').isdigit() else len(fields) + 1
        raw = get(r, 'type').lower()
        f['type'] = TABLE_TYPES.get(raw, 'string')
        unsure = [] if raw in TABLE_TYPES else [f"type {get(r, 'type')!r} not recognised; assumed string"]
        if get(r, 'max_length').isdigit():
            f['max_length'] = int(get(r, 'max_length'))
        if get(r, 'format'):
            f['format'] = get(r, 'format')
        req = REQ.get(re.split(r'[\s(]', get(r, 'required').lower() or 'o')[0])
        if req is None:
            unsure.append(f"status {get(r, 'required')!r} not recognised; assumed optional")
        f['required'] = req or 'O'
        if f['required'] == 'C':
            if get(r, 'condition'):
                f['condition'] = get(r, 'condition')
            else:
                unsure.append('conditional, but the table gives no condition')
        av = get(r, 'allowed')
        # codes are separated by | or new lines; a ';' separates codes only when a 'code=' follows it
        codes = [c.strip() for c in re.split(r'[|\n]' if re.search(r'[|\n]', av) else r';\s*(?=[^=;\s]{0,12}=)', av) if c.strip()]
        if codes:
            f['allowed'] = [dict(zip(('code', 'meaning'), [x.strip() for x in c.split('=', 1)])) for c in codes]
        elif f['type'] == 'enum':
            f['type'] = 'string'
            unsure.append('coded field with no codes listed')
        if get(r, 'description'):
            f['description'] = ' '.join(get(r, 'description').split())
        if fixed:
            if get(r, 'start').isdigit() and f.get('max_length'):
                f['position'] = {'start': int(get(r, 'start')), 'length': f['max_length']}
            else:
                unsure.append('fixed width needs a start and a length')
        if unsure:
            f['unsure'] = '; '.join(unsure)
        fields.append(f)
    fields.sort(key=lambda f: f['seq'])
    return finish(base, (base.get('format') or {}).get('type', 'csv'), {'id': record_id, 'name': record_id, 'occurs': occurs}, fields)


# ---------------------------------------------------------------- batch
INGEST = __import__('os').path.join(__import__('os').path.dirname(__file__), '..', 'ingest')


def convert(c, folder=INGEST):
    import os
    rd = lambda rel: open(os.path.join(folder, rel), encoding='utf-8').read()
    base = yaml.safe_load(rd(c['base']))
    if c['kind'] == 'openapi':
        return from_openapi(rd(c['source']), c['schema'], base, c.get('record', 'record'), c.get('occurs', 'per_worker'))
    if c['kind'] == 'xsd':
        return from_xsd(rd(c['source']), c['element'], base, c.get('occurs', 'per_worker'))
    if c['kind'] == 'field_table':
        return from_field_table(rd(c['source']), base, c.get('record', 'detail'), c.get('occurs', 'per_worker'))
    raise InvalidSpec(f"unknown kind {c['kind']}")


def dump(spec):
    return ('# Generated by ie.adapters (INT-002) from a machine-readable supplier spec. Do not edit: change the source\n'
            '# or the adapter and run `python3 -m ie convert-all`. Fields marked unsure need a person to check.\n'
            + yaml.safe_dump(spec, sort_keys=False, allow_unicode=True, width=120))


def convert_all(folder=INGEST):
    import os
    out = []
    for c in yaml.safe_load(open(os.path.join(folder, 'conversions.yaml'))):
        p = os.path.join(folder, c['out'])
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'w', encoding='utf-8').write(dump(convert(c, folder)))
        out.append(p)
    return out


COMPARED = ('name', 'type', 'required', 'max_length', 'format', 'allowed', 'condition', 'json_path', 'xml_path',
            'position', 'default', 'description', 'value', 'aggregate')


def differences(converted, hand):
    """{field seq: {key: [converted, hand]}} for the keys a supplier spec states. id and concept are left out: they
    are our naming and our interpretation, never in a supplier's spec. unsure is left out: it is a review marker."""
    out = {}
    for rc, rh in zip(converted['records'], hand['records']):
        fc = {f['seq']: f for f in rc['fields']}
        fh = {f['seq']: f for f in rh['fields']}
        for seq in sorted(set(fc) | set(fh)):
            a, b = fc.get(seq, {}), fh.get(seq, {})
            d = {k: [a.get(k), b.get(k)] for k in COMPARED if a.get(k) != b.get(k)}
            if d:
                out[f"{rh['id']}.{seq} {b.get('name') or a.get('name')}"] = d
    return out
