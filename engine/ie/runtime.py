"""Generic runtime: executes mapping.yaml against a Workday RaaS JSON extract and writes the supplier file.
No per-supplier code: the same function runs every integration (serverless job, iPaaS step, or CLI)."""
import json, re, uuid
from decimal import Decimal, InvalidOperation
from lxml import etree
from . import transforms


def raw(entry, alias):
    v = entry.get(alias, '')
    if isinstance(v, list):
        v = v[0] if v else ''
    if isinstance(v, dict):
        v = v.get('Descriptor', v.get('descriptor', ''))
    return '' if v is None else str(v)


def layout(spec):
    """Split the spec's records into header records, the one repeating detail record and trailer records (INT-004).
    A record that occurs once is a header if it comes before the detail record, a trailer if after."""
    recs = spec['records']
    det = [i for i, r in enumerate(recs) if r.get('occurs', 'per_worker') != 'once']
    if len(det) != 1:
        raise ValueError(f"spec {spec['spec_id']}: needs exactly one repeating (detail) record, found {len(det)}")
    return recs[:det[0]], recs[det[0]], recs[det[0] + 1:]


def record_rows(mapping, rec_id):
    return sorted([r for r in mapping['fields'] if r['record'] == rec_id], key=lambda r: r['seq'] or 0)


def aggregates(spec, mapping, entries, params):
    """Trailer/header counts and control totals, computed from the detail rows as they are written to the file
    (after each detail field's transform), so the trailer always agrees with the details it sits under."""
    _, det, _ = layout(spec)
    drows = {r['field_id']: r for r in record_rows(mapping, det['id'])}
    out = {}
    for r in mapping['fields']:
        s = r['source']
        if s['kind'] != 'aggregate':
            continue
        if s['fn'] == 'count':
            out[(r['record'], r['field_id'])] = str(len(entries))
        elif s['fn'] == 'sum':
            total = Decimal(0)
            for e in entries:
                v = field_value(drows[s['of']], e, params)
                try:
                    total += Decimal(v) if v != '' else 0
                except InvalidOperation:
                    pass   # not a number: XSLT twin skips it the same way; the validator reports the detail value
            out[(r['record'], r['field_id'])] = str(total)
        else:
            raise ValueError(f"unknown aggregate {s['fn']}")
    return out


# FIN-012: 'input' reads a key of a hand-off another module gives the run (a payment run, not a Workday report),
# exactly as 'workday' reads a report column.
INPUT_KINDS = ('workday', 'input')

OVERRIDE = '__delta_fields__'   # a delta leaver (ie.delta): final values for the fields it names


def field_value(row, entry, params, agg=None):
    s = row['source']
    if OVERRIDE in entry:
        if row['field_id'] in entry[OVERRIDE]:
            return entry[OVERRIDE][row['field_id']]
        if s['kind'] in INPUT_KINDS:
            return ''   # a leaver carries only the fields the spec's delta.leaver names
    if s['kind'] == 'aggregate':
        return transforms.apply(row['transform'], (agg or {}).get((row['record'], row['field_id']), ''))
    if s['kind'] in INPUT_KINDS:
        v = raw(entry, row['alias'])
    elif s['kind'] == 'parameter':
        v = str(params.get(s['name'], ''))
    elif s['kind'] == 'constant':
        v = str(s.get('value', ''))
    else:
        v = ''
    return transforms.apply(row['transform'], v)


def csv_cell(v, delim, q):
    if any(c in v for c in (delim, q, '\r', '\n')):
        return q + v.replace(q, q + q) + q
    return v


def json_keys(path):
    """'a.b' -> [a, b]; SCIM-style URN prefixes ('urn:...:2.0:User.x') stay one key."""
    if path.startswith('urn:') and ':User.' in path:
        head, rest = path.split(':User.', 1)
        return [head + ':User'] + rest.split('.')
    return path.split('.')


def step(cur, k):
    """'emails[type=work]' selects (or creates) the element of list 'emails' whose type is 'work'."""
    if '[' in k:
        name, cond = k[:-1].split('[', 1)
        ck, cv = cond.split('=', 1)
        lst = cur.setdefault(name, [])
        for el in lst:
            if el.get(ck) == cv:
                return el
        lst.append({ck: cv})
        return lst[-1]
    return cur.setdefault(k, {})


class JsonNumber(str):
    """A number to be written into a JSON document with the digits it has: 52500.00 stays 52500.00 (money.py: an amount
    is exact decimal text, never a binary float, which would write 52500.0 and cannot hold every pence value)."""


JSON_INT = re.compile(r'-?(0|[1-9]\d*)')
JSON_DECIMAL = re.compile(r'-?(0|[1-9]\d*)(\.\d+)?')


def json_number(typ, v):
    """HR-010: a decimal or integer field is a JSON number, as a published JSON schema types it (the validator already
    read it that way). The text is written unchanged, digit for digit. Anything that is not a plain JSON number
    (a leading zero, an exponent, a word) stays text, so the validator reports it instead of the runtime hiding it."""
    if (typ == 'integer' and JSON_INT.fullmatch(v)) or (typ == 'decimal' and JSON_DECIMAL.fullmatch(v)):
        return JsonNumber(v)
    return v


def json_dumps(doc, **kw):
    """json.dumps, with every JsonNumber written as its own text. The standard encoder writes numbers only from int
    and float, so each one goes in as a string under a mark no data can hold (random per call) and the quotes and
    the mark come off afterwards."""
    mark = uuid.uuid4().hex

    def swap(o):
        if isinstance(o, JsonNumber):
            return f'{mark}{o}'
        if isinstance(o, dict):
            return {k: swap(x) for k, x in o.items()}
        if isinstance(o, list):
            return [swap(x) for x in o]
        return o
    return re.sub(rf'"{mark}(-?[0-9.]+)"', r'\1', json.dumps(swap(doc), **kw))


def render(spec, mapping, entries, params=None):
    params = params or {}
    fmt = spec['format']
    nl = '\r\n' if fmt.get('line_ending', 'crlf') == 'crlf' else '\n'
    heads, det, tails = layout(spec)
    rows = record_rows(mapping, det['id'])
    t = fmt['type']
    if t in ('csv', 'fixed'):
        agg = aggregates(spec, mapping, entries, params)
        fields = {(rec['id'], f['id']): f for rec in spec['records'] for f in rec['fields']}
        d, q = fmt.get('delimiter', ','), fmt.get('quote', '"')

        def line(rec, e):
            vals = [(r, field_value(r, e, params, agg)) for r in record_rows(mapping, rec['id'])]
            if t == 'csv':
                return d.join(csv_cell(v, d, q) for _, v in vals)
            out = ''
            for r, v in vals:
                f = fields[(rec['id'], r['field_id'])]
                n = f['position']['length']
                out += (v[-n:].rjust(n, '0') if f.get('pad') == 'zero' else v[:n].ljust(n))
            return out
        lines = []
        if t == 'csv' and fmt.get('header_row'):
            lines.append(d.join(csv_cell(r['name'], d, q) for r in rows))
        lines += [line(h, {}) for h in heads]
        lines += [line(det, e) for e in entries]
        lines += [line(tr, {}) for tr in tails]
        return ''.join(l + nl for l in lines)
    if t == 'json':
        res = []
        for e in entries:
            obj = {}
            for r in rows:
                v = field_value(r, e, params)
                if v == '' and r['required'] != 'M':
                    continue
                path = next(f.get('json_path') or f['id'] for f in det['fields'] if f['id'] == r['field_id'])
                cur, keys = obj, json_keys(path)
                for k in keys[:-1]:
                    cur = step(cur, k)
                cur[keys[-1]] = (v.lower() == 'true') if r['type'] == 'boolean' and v.lower() in ('true', 'false') else json_number(r['type'], v)
            res.append(obj)
        return json_dumps({fmt.get('root', 'records'): res}, indent=2) + '\n'
    if t == 'xml':
        return xml_render(spec, mapping, entries, params, nl)
    raise ValueError(f'format {t} not supported by runtime')


def xml_tag(spec, name):
    ns = spec['format'].get('namespace')
    return f'{{{ns}}}{name}' if ns else name


def xml_set(spec, el, path, v):
    """Write v at path under el ('Amt/InstdAmt', or 'Amt/InstdAmt/@Ccy' for an attribute), creating elements in the
    order the spec's fields name them, so a schema's sequence is the spec's field order."""
    keys = path.split('/')
    for k in keys[:-1] if keys[-1].startswith('@') else keys:
        nxt = el.find(xml_tag(spec, k))
        el = nxt if nxt is not None else etree.SubElement(el, xml_tag(spec, k))
    if keys[-1].startswith('@'):
        el.set(keys[-1][1:], v)
    else:
        el.text = v


def xml_render(spec, mapping, entries, params, nl):
    """XML: format.root may be a path (Document/CstmrCdtTrfInitn) in format.namespace. Records that occur once are
    written once with their aggregates (an ISO 20022 group header); a record's xml_parent names the once-record it
    sits inside (the payment information block that holds the credit transfers)."""
    fmt = spec['format']
    heads, det, tails = layout(spec)
    agg = aggregates(spec, mapping, entries, params)
    path = fmt.get('root', 'records').split('/')
    root = cur = etree.Element(xml_tag(spec, path[0]), nsmap={None: fmt['namespace']} if fmt.get('namespace') else None)
    for k in path[1:]:
        cur = etree.SubElement(cur, xml_tag(spec, k))
    placed = {}

    def write(rec, e):
        parent = placed[rec['xml_parent']] if rec.get('xml_parent') else cur
        el = etree.SubElement(parent, xml_tag(spec, rec.get('xml_element') or rec['id']))
        fields = {f['id']: f for f in rec['fields']}
        for r in record_rows(mapping, rec['id']):
            v = field_value(r, e, params, agg)
            if v == '' and r['required'] != 'M':
                continue
            xml_set(spec, el, fields[r['field_id']].get('xml_path') or r['name'], v)
        placed[rec.get('xml_element') or rec['id']] = el
        return el
    for h in heads:
        write(h, {})
    for e in entries:
        write(det, e)
    for tr in tails:
        write(tr, {})
    body = etree.tostring(root, pretty_print=True, xml_declaration=True, encoding=fmt.get('encoding', 'utf-8').upper()).decode(fmt.get('encoding', 'utf-8'))
    return body.replace('\n', nl)
