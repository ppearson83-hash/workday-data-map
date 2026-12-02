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
    if schema not in schemas:
        raise InvalidSpec(f'schema {schema} not in components.schemas')

    def deref(s, seen=()):
        """Follow $ref and merge allOf parts. Returns (schema, refs followed)."""
        while isinstance(s, dict) and '$ref' in s:
            name = s['$ref'].rsplit('/', 1)[1]
            if name in seen:
                raise InvalidSpec(f'schema {name} refers to itself; recursive structures cannot be one flat record')
            seen = seen + (name,)
            s = schemas.get(name) or {}
        s = dict(s or {})
        if s.get('allOf'):
            props, req = {}, list(s.get('required') or [])
            for part in s['allOf']:
                p, seen2 = deref(part, seen)
                props.update(p.get('properties') or {})
                req += p.get('required') or []
            s = {**s, 'type': 'object', 'properties': {**props, **(s.get('properties') or {})}, 'required': req}
            s.pop('allOf')
        return s, seen

    fields = []

    def add(f, prop, required, note=None):
        f.update(field_type(prop, required))
        notes = [n for n in (f.pop('unsure', None), note) if n]
        if notes:
            f['unsure'] = '; '.join(notes)
        fields.append(f)

    def walk(s, path, required, seen):
        s, seen = deref(s, seen)
        req = set(s.get('required') or [])
        for key, prop in (s.get('properties') or {}).items():
            prop, pseen = deref(prop, seen)
            p = f'{path}.{key}' if path else key
            fid = snake(p.replace('.', '_')) if path else snake(key)
            f = {'id': fid, 'name': p, 'seq': len(fields) + 1, 'json_path': p}
            kind = otype(prop)
            if prop.get('oneOf') or prop.get('anyOf'):
                add(f, {**prop, 'type': 'string'}, required and key in req, 'oneOf/anyOf: alternatives not converted; check which shape the supplier means')
            elif kind == 'object' and prop.get('properties'):
                walk(prop, p, required and key in req, pseen)
            elif kind == 'object':
                add(f, {**prop, 'type': 'string'}, required and key in req, 'free-form object (no fixed properties); check what the supplier expects here')
            elif kind == 'array':
                item, iseen = deref(prop.get('items') or {}, pseen)
                sel = deref((item.get('properties') or {}).get('type') or {}, iseen)[0]
                if item.get('properties') and sel.get('enum'):
                    pick = f"{key}[type={sel['enum'][0]}]"
                    for sk, sp in item['properties'].items():
                        if sk == 'type':
                            continue
                        sp = deref(sp, iseen)[0]
                        sub = f'{path}.{pick}.{sk}' if path else f'{pick}.{sk}'
                        g = {'id': snake(f"{key}_{sel['enum'][0]}_{sk}"), 'name': sub, 'seq': len(fields) + 1, 'json_path': sub}
                        note = f"{key} is a list: took the element with type {sel['enum'][0]!r}; check which the supplier means"
                        if otype(sp) in ('object', 'array'):
                            note += f'; {sk} is itself structured and was not expanded'
                            sp = {**sp, 'type': 'string'}
                        add(g, sp, required and key in req and sk in set(item.get('required') or []), note)
                    continue
                note = f'{key} is a list; the engine sends one value, check which element the supplier means'
                if otype(item) in ('object', 'array'):
                    note += '; its elements are structured and were not expanded'
                    item = {**item, 'type': 'string'}
                add(f, item, required and key in req, note)
            else:
                add(f, prop, required and key in req)

    walk(schemas[schema], '', True, (schema,))
    return finish(base, 'json', {'id': record_id, 'name': schema, 'occurs': occurs}, fields)


def otype(prop):
    t = prop.get('type')
    if isinstance(t, list):        # OpenAPI 3.1: type: [string, "null"]
        t = next((x for x in t if x != 'null'), None)
    if t is None and prop.get('properties'):
        t = 'object'
    return t


def field_type(prop, required):
    out = {}
    t = otype(prop)
    if prop.get('enum'):
        out['type'] = 'enum'
        out['allowed'] = [{'code': str(v).lower() if isinstance(v, bool) else str(v)} for v in prop['enum'] if v is not None]
    else:
        fmt = prop.get('format') if prop.get('format') in ('date', 'date-time') else None
        out['type'] = OA_TYPES.get((t, fmt)) or OA_TYPES.get((t, None)) or 'string'
        if t not in ('string', 'integer', 'number', 'boolean'):
            out['unsure'] = f'type {t!r} not a scalar the engine sends; assumed string'
    if prop.get('maxLength'):
        out['max_length'] = int(prop['maxLength'])
    if prop.get('format') == 'date':
        out['format'] = 'YYYY-MM-DD'
    out['required'] = 'M' if required else 'O'
    if prop.get('description'):
        out['description'] = ' '.join(str(prop['description']).split())
    return out


# ---------------------------------------------------------------- XSD
XSD_TYPES = {'string': 'string', 'normalizedString': 'string', 'token': 'string', 'date': 'date', 'dateTime': 'datetime',
             'int': 'integer', 'integer': 'integer', 'long': 'integer', 'short': 'integer', 'nonNegativeInteger': 'integer',
             'positiveInteger': 'integer', 'decimal': 'decimal', 'double': 'decimal', 'float': 'decimal', 'boolean': 'boolean'}
XSD_NS = 'http://www.w3.org/2001/XMLSchema'


def from_xsd(text, element, base, occurs='per_worker'):
    """element: the repeating record element (e.g. Member). The element that contains it becomes format.root."""
    root = etree.fromstring(gated(text, 'sample.xsd').encode(), etree.XMLParser(resolve_entities=False, no_network=True))
    named = lambda tag: {e.get('name'): e for e in root.findall(XS + tag) if e.get('name')}   # global declarations only
    simple, complex_, groups, globals_ = named('simpleType'), named('complexType'), named('group'), named('element')

    def qn(e, attr):
        """(local name, is the XML Schema namespace) for a type/ref/base attribute."""
        v = e.get(attr) or ''
        if ':' in v:
            pre, local = v.split(':', 1)
            return local, e.nsmap.get(pre) == XSD_NS
        return v, e.nsmap.get(None) == XSD_NS and v in XSD_TYPES

    cands = [e for e in root.iter(XS + 'element') if e.get('name') == element and e.get('maxOccurs', '1') != '1']
    cands = cands or [e for e in root.iter(XS + 'element') if e.get('name') == element]
    if len(cands) != 1:
        raise InvalidSpec(f'element {element}: {len(cands)} declarations found; need exactly one repeating declaration')
    rec = cands[0]
    ct_of_rec = next(rec.iterancestors(XS + 'complexType'), None)
    parent = next(rec.iterancestors(XS + 'element'), None)
    if parent is None and ct_of_rec is not None and ct_of_rec.get('name'):
        parent = next((e for e in root.iter(XS + 'element') if qn(e, 'type')[0] == ct_of_rec.get('name')), None)
    fields, attrs = [], []

    def resolve(e):
        """The element declaration a ref= points to, else e itself."""
        if e.get('ref'):
            g = globals_.get(qn(e, 'ref')[0])
            if g is None:
                raise InvalidSpec(f"element ref {e.get('ref')} not declared in this schema")
            return g
        return e

    def ctype(e):
        t, builtin = qn(e, 'type')
        if t and not builtin and t in complex_:
            return complex_[t]
        return e.find(XS + 'complexType')

    def particles(node, seen, optional=False, choice=False):
        """(element, optional, in_choice) for element particles of a type, following sequence/all/choice, group refs
        and complexContent extension (base type first)."""
        for n in node:
            opt = optional or n.get('minOccurs') == '0'
            if n.tag == XS + 'element':
                yield n, opt, choice
            elif n.tag in (XS + 'sequence', XS + 'all'):
                yield from particles(n, seen, opt, choice)
            elif n.tag == XS + 'choice':
                yield from particles(n, seen, opt, True)
            elif n.tag == XS + 'group' and n.get('ref'):
                g = groups.get(qn(n, 'ref')[0])
                if g is None:
                    raise InvalidSpec(f"group {n.get('ref')} not declared in this schema")
                yield from particles(g, seen, opt, choice)
            elif n.tag in (XS + 'complexContent',):
                yield from particles(n, seen, opt, choice)
            elif n.tag in (XS + 'extension', XS + 'restriction') and n.getparent().tag == XS + 'complexContent':
                b, builtin = qn(n, 'base')
                if n.tag == XS + 'extension' and not builtin and b in complex_:
                    if b in seen:
                        raise InvalidSpec(f'type {b} extends itself')
                    yield from particles(complex_[b], seen + (b,), opt, choice)
                yield from particles(n, seen, opt, choice)
            elif n.tag == XS + 'attribute':
                attrs.append(n.get('name') or n.get('ref'))

    def is_structured(ct):
        return ct is not None and ct.find(XS + 'simpleContent') is None and any(True for _ in particles(ct, ()))

    def walk(e, path, required, seen):
        ct = ctype(e)
        for child, opt, choice in list(particles(ct, ())) if ct is not None else []:
            decl = resolve(child)
            name = decl.get('name')
            p = f'{path}/{name}' if path else name
            req = required and not opt and child.get('minOccurs', '1') != '0' and not choice
            cct = ctype(decl)
            key = cct.get('name') if cct is not None and cct.get('name') else id(cct)
            if is_structured(cct):
                if key in seen:
                    raise InvalidSpec(f'{p}: type refers to itself; recursive structures cannot be one flat record')
                walk(decl, p, req, seen + (key,))
                continue
            f = {'id': snake(p.replace('/', '_')), 'name': name, 'seq': len(fields) + 1, 'xml_path': p}
            f.update(xsd_type(decl, simple, qn, cct))
            f['required'] = 'M' if req else 'O'
            notes = [f.pop('unsure')] if f.get('unsure') else []
            if choice:
                notes.append('one of an xs:choice: say when the supplier wants this option')
            if child.get('maxOccurs', decl.get('maxOccurs', '1')) != '1':
                notes.append(f"{name} may repeat (maxOccurs {child.get('maxOccurs', decl.get('maxOccurs'))}); the engine sends one")
            if notes:
                f['unsure'] = '; '.join(notes)
            doc = decl.find(f'{XS}annotation/{XS}documentation')
            if doc is not None and ''.join(doc.itertext()).strip():
                f['description'] = ' '.join(''.join(doc.itertext()).split())
            fields.append(f)

    rec_ct = ctype(rec)
    walk(rec, '', True, (rec_ct.get('name') if rec_ct is not None and rec_ct.get('name') else id(rec_ct),))
    # the record's own attributes: those whose nearest enclosing type is the record's type
    rec_attrs = [a.get('name') or a.get('ref') for a in rec_ct.iter(XS + 'attribute')
                 if next(a.iterancestors(XS + 'complexType')) is rec_ct] if rec_ct is not None else []
    if not fields:
        raise InvalidSpec(f'element {element} has no child elements to convert')
    b = copy.deepcopy(base)
    b['format'] = {**(b.get('format') or {}), 'root': parent.get('name') if parent is not None else 'records'}
    if parent is None:
        b['supplier'] = {**b.get('supplier', {}), 'source_notes': (str((b.get('supplier') or {}).get('source_notes') or '')
                         + f' UNSURE: no element contains {element}; root assumed "records".').strip()}
    if rec_attrs:   # the runtime writes elements only; say so rather than drop them silently
        sup = b.setdefault('supplier', {})
        sup['source_notes'] = (str(sup.get('source_notes') or '') + f" NOT CONVERTED: attributes "
                               f"{', '.join(sorted(set(rec_attrs)))} (the engine writes XML elements only; add them by hand).").strip()
    return finish(b, 'xml', {'id': snake(element), 'name': element, 'occurs': occurs, 'xml_element': element}, fields)


def xsd_type(e, simple, qn, cct=None):
    out = {}
    st = e.find(XS + 'simpleType')
    t, builtin = qn(e, 'type')
    if st is None and not builtin and t in simple:
        st = simple[t]
    if cct is not None and cct.find(XS + 'simpleContent') is not None:   # text with attributes: use the text's type
        ext = cct.find(f'{XS}simpleContent/*')
        t, builtin = qn(ext, 'base')
        if not builtin and t in simple:
            st = simple[t]
        out['unsure'] = 'element carries attributes as well as a value; only the value is sent'
    for _ in range(10):            # a named simple type may restrict another named simple type
        if st is None:
            break
        r = st.find(XS + 'restriction')
        if r is None:
            out['unsure'] = 'simple type is a list or union; assumed string'
            t, builtin = 'string', True
            break
        enums = [x.get('value') for x in r.iter(XS + 'enumeration')]
        ml = r.find(XS + 'maxLength') if r.find(XS + 'maxLength') is not None else r.find(XS + 'length')
        if enums and 'allowed' not in out:
            out['type'] = 'enum'
            out['allowed'] = [{'code': v} for v in enums]
        if ml is not None and 'max_length' not in out:
            out['max_length'] = int(ml.get('value'))
        pat = r.find(XS + 'pattern')
        if pat is not None and 'format' not in out:
            out['format'] = pat.get('value')
        t, builtin = qn(r, 'base')
        st = None if builtin or t not in simple else simple[t]
    if 'type' not in out:
        out['type'] = XSD_TYPES.get(t, 'string') if (builtin or not t) else 'string'
        if t and (t not in XSD_TYPES or not builtin):
            out['unsure'] = '; '.join(x for x in (out.get('unsure'), f'XSD type {t} not recognised; assumed string') if x)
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
    known = {a for v in COLS.values() for a in v}
    hi = next((i for i, r in enumerate(rows) if sum(1 for c in r if c.strip().lower() in known) >= 2), None)
    if hi is None:
        raise InvalidSpec('no header row found: the field table needs column headings such as Field Name and Type')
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
        if col['required'] is None:
            unsure.append('the table has no status column; assumed optional')
        elif req is None:
            unsure.append(f"status {get(r, 'required')!r} not recognised; assumed optional")
        f['required'] = req or 'O'
        if f['required'] == 'C':
            if get(r, 'condition'):
                f['condition'] = get(r, 'condition')
            else:
                unsure.append('conditional, but the table gives no condition')
        av = get(r, 'allowed')
        # codes are separated by | or new lines; with code=meaning pairs, a ';' or ',' separates codes only when a
        # 'code=' follows it; bare code lists split on ';' or ','
        if re.search(r'[|\n]', av):
            sep = r'[|\n]'
        elif '=' in av:
            sep = r'[;,]\s*(?=[^=;,\s]{0,12}=)'
        else:
            sep = r'[;,]'
        codes = [c.strip() for c in re.split(sep, av) if c.strip()]
        if '=' in av and any('=' not in c for c in codes):
            unsure.append('code list mixes code=meaning and bare codes; check the split')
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
