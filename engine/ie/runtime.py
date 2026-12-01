"""Generic runtime: executes mapping.yaml against a Workday RaaS JSON extract and writes the supplier file.
No per-supplier code: the same function runs every integration (serverless job, iPaaS step, or CLI)."""
import json
from lxml import etree
from . import transforms


def raw(entry, alias):
    v = entry.get(alias, '')
    if isinstance(v, list):
        v = v[0] if v else ''
    if isinstance(v, dict):
        v = v.get('Descriptor', v.get('descriptor', ''))
    return '' if v is None else str(v)


def field_value(row, entry, params):
    s = row['source']
    if s['kind'] == 'workday':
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


def render(spec, mapping, entries, params=None):
    params = params or {}
    fmt = spec['format']
    nl = '\r\n' if fmt.get('line_ending', 'crlf') == 'crlf' else '\n'
    rows = [r for r in mapping['fields'] if r['record'] == spec['records'][0]['id']]
    rows.sort(key=lambda r: (r['seq'] or 0))
    t = fmt['type']
    if t == 'csv':
        d, q = fmt.get('delimiter', ','), fmt.get('quote', '"')
        lines = []
        if fmt.get('header_row'):
            lines.append(d.join(csv_cell(r['name'], d, q) for r in rows))
        for e in entries:
            lines.append(d.join(csv_cell(field_value(r, e, params), d, q) for r in rows))
        return ''.join(l + nl for l in lines)
    if t == 'fixed':
        fields = {f['id']: f for f in spec['records'][0]['fields']}
        out = []
        for e in entries:
            line = ''
            for r in rows:
                f, v = fields[r['field_id']], field_value(r, e, params)
                n = f['position']['length']
                line += (v[-n:].rjust(n, '0') if f.get('pad') == 'zero' else v[:n].ljust(n))
            out.append(line)
        return ''.join(l + nl for l in out)
    if t == 'json':
        res = []
        for e in entries:
            obj = {}
            for r in rows:
                v = field_value(r, e, params)
                if v == '' and r['required'] != 'M':
                    continue
                path = next(f.get('json_path') or f['id'] for f in spec['records'][0]['fields'] if f['id'] == r['field_id'])
                cur, keys = obj, json_keys(path)
                for k in keys[:-1]:
                    cur = step(cur, k)
                cur[keys[-1]] = (v.lower() == 'true') if r['type'] == 'boolean' and v.lower() in ('true', 'false') else v
            res.append(obj)
        return json.dumps({fmt.get('root', 'records'): res}, indent=2) + '\n'
    if t == 'xml':
        fields = {f['id']: f for f in spec['records'][0]['fields']}
        rec_el = spec['records'][0].get('xml_element') or spec['records'][0]['id']
        root = etree.Element(fmt.get('root', 'records'))
        for e in entries:
            rec = etree.SubElement(root, rec_el)
            for r in rows:
                v = field_value(r, e, params)
                if v == '' and r['required'] != 'M':
                    continue
                cur = rec
                for k in (fields[r['field_id']].get('xml_path') or r['name']).split('/'):
                    nxt = cur.find(k)
                    cur = nxt if nxt is not None else etree.SubElement(cur, k)
                cur.text = v
        body = etree.tostring(root, pretty_print=True, xml_declaration=True, encoding=fmt.get('encoding', 'utf-8').upper()).decode(fmt.get('encoding', 'utf-8'))
        return body.replace('\n', nl)
    raise ValueError(f'format {t} not supported by runtime')
