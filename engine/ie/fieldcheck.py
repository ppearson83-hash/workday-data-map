"""INT-035: check a web service request against our own field list (data/api_fields.parquet), not a copied schema.

The owner decided (2026-12-02) that copied Workday schema slices stay private, so the repo holds no XSD. What the
public field list records per element (path, kind, type, min and max occurs, required) is enough to catch what
the engine can get wrong when it builds a request:

  - an element the operation does not have (a misspelt or misplaced path)
  - a required element missing under a parent that is present (choice members are not counted as required)
  - an element repeated where the operation allows one
  - a value that is not its type: date, time, dateTime, boolean, decimal(p,s) digits and scale, string(n) length
  - a reference whose children are not ID elements carrying a wd:type
  - entry elements out of the order the operation config gives (knowledge/inbound_operations.yaml entry_order)
  - a reference ID whose wd:type is not the id_type the operation config gives for that slot

Element order outside the entry and the reference ID enumerations are not in the field list. Workday validates
both again when the request is submitted (preview first), and a schema fetched at run time can be checked too:
`schema_errors()` uses it when the file named by the operation's `xsd:` exists locally (it is gitignored).
"""
import functools, os, re
from lxml import etree

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
ROOT = os.path.dirname(ENGINE)
FIELDS = os.path.join(ROOT, 'data', 'api_fields.parquet')
WD = 'urn:com.workday/bsvc'
SOURCE = 'data/api_fields.parquet'


@functools.lru_cache(maxsize=None)
def fields(op_id):
    """{path: row} for the request side of one operation, from the public field list."""
    import duckdb
    con = duckdb.connect()
    rows = con.execute(f"select field_path, kind, xsd_type, min_occurs, max_occurs, required, in_choice "
                       f"from read_parquet(?) where op_id = ? and direction = 'request'", [FIELDS, op_id]).fetchall()
    con.close()
    if not rows:
        raise ValueError(f'{op_id} has no request fields in {SOURCE}')
    return {r[0]: {'kind': r[1], 'type': r[2] or '', 'min': r[3], 'max': r[4], 'required': r[5], 'choice': r[6]}
            for r in rows}


def _local(tag):
    return etree.QName(tag).localname


DATE = re.compile(r'^\d{4}-\d{2}-\d{2}(Z|[+-]\d{2}:\d{2})?$')
TIME = re.compile(r'^\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?$')
DATETIME = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?$')
NUMBER = re.compile(r'^[+-]?(\d+)(?:\.(\d+))?$')


def value_error(typ, v):
    """Why v is not a valid value of the field list's type, or None."""
    v = (v or '').strip()
    if typ == 'date':
        return None if DATE.match(v) else f'{v!r} is not a date (YYYY-MM-DD)'
    if typ == 'time':
        return None if TIME.match(v) else f'{v!r} is not a time (hh:mm:ss)'
    if typ == 'dateTime':
        return None if DATETIME.match(v) else f'{v!r} is not a dateTime'
    if typ == 'boolean':
        return None if v in ('true', 'false', '1', '0') else f'{v!r} is not a boolean'
    m = re.fullmatch(r'decimal\((\d+),(\d+)\)', typ)
    if m:
        n = NUMBER.match(v)
        if not n:
            return f'{v!r} is not a decimal'
        total, scale = int(m.group(1)), int(m.group(2))
        whole, frac = n.group(1).lstrip('0'), (n.group(2) or '').rstrip('0')
        if len(frac) > scale:
            return f'{v!r} has more than {scale} decimal places ({typ})'
        if len(whole) > total - scale:
            return f'{v!r} has more than {total - scale} digits before the point ({typ})'
        return None
    m = re.fullmatch(r'string\((\d+)\)', typ)
    if m and len(v) > int(m.group(1)):
        return f'{len(v)} characters, longer than {typ}'
    return None


def check(op_id, req, op=None):
    """Problems in one request element (the operation's *_Request), as messages with the element path."""
    fl = fields(op_id)
    out = []

    def walk(el, path):
        kids = [k for k in el if isinstance(k.tag, str)]
        counts = {}
        for k in kids:
            counts[_local(k.tag)] = counts.get(_local(k.tag), 0) + 1
        for name, n in counts.items():
            p = f'{path}/{name}'
            f = fl.get(p)
            if f and f['max'] == '1' and n > 1:
                out.append(f'{p}: {n} elements where the operation allows one')
        prefix = path + '/'
        for p, f in fl.items():
            if p.startswith(prefix) and '/' not in p[len(prefix):] and not p[len(prefix):].startswith('@') \
                    and f['required'] and not f['choice'] and p[len(prefix):] not in counts:
                out.append(f'{p}: required element missing')
        for k in kids:
            p = f'{path}/{_local(k.tag)}'
            f = fl.get(p)
            if f is None:
                out.append(f'{p}: not an element of {op_id} in {SOURCE}')
                continue
            if f['kind'] == 'reference':
                ids = [x for x in k if isinstance(x.tag, str)]
                if not ids:
                    out.append(f'{p}: reference with no ID')
                for x in ids:
                    if _local(x.tag) != 'ID' or not x.get(f'{{{WD}}}type') or not (x.text or '').strip():
                        out.append(f'{p}: a reference holds only ID elements with a wd:type and a value')
            elif f['kind'] == 'value':
                err = value_error(f['type'], k.text)
                if err:
                    out.append(f'{p}: {err}')
            else:
                walk(k, p)

    walk(req, '')
    for slot, s in ((op or {}).get('slots') or {}).items():   # reference ID types: the operation config names each one
        if not s.get('id_type'):
            continue
        parts = s['path'].split('/')
        if s.get('per') == 'entry':   # entry paths start at the entry element, inside the request's *_Data
            parts = [_local(req.tag).replace('_Request', '_Data')] + parts
        xp = './' + '/'.join(f'wd:{x}' for x in parts)
        for x in req.xpath(xp, namespaces={'wd': WD}):
            if x.get(f'{{{WD}}}type') != s['id_type']:
                out.append(f"/{'/'.join(parts)}: ID type {x.get(f'{{{WD}}}type')!r}, expected {s['id_type']} ({slot})")
    if op and op.get('entry_order'):
        order = {t: i for i, t in enumerate(op['entry_order'])}
        entry_tag = next((s['path'].split('/')[0] for s in (op.get('slots') or {}).values() if s.get('per') == 'entry'), None)
        for ent in req.iter(f'{{{WD}}}*'):
            if _local(ent.tag) != entry_tag:
                continue
            seen = [order[_local(k.tag)] for k in ent if isinstance(k.tag, str) and _local(k.tag) in order]
            if seen != sorted(seen):
                out.append(f'{entry_tag}: elements out of order (expected {", ".join(op["entry_order"])})')
    return out


def schema_errors(op, req):
    """Extra check against a schema fetched at run time, when one is present locally. None when there is none."""
    path = os.path.join(ENGINE, op['xsd']) if op.get('xsd') else None
    if not path or not os.path.exists(path):
        return None
    schema = _schema(path)
    return [] if schema.validate(req) else [e.message for e in schema.error_log]


@functools.lru_cache(maxsize=None)
def _schema(path):
    return etree.XMLSchema(etree.parse(path, etree.XMLParser(resolve_entities=False, no_network=True)))
