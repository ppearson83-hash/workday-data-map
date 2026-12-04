"""Check a produced supplier file against the spec itself (not against our mapping)."""
import copy, csv, io, json, re
from decimal import Decimal, InvalidOperation
from lxml import etree
from . import runtime
from .transforms import date_parts

RX = {'YYYY': r'\d{4}', 'CCYY': r'\d{4}', 'YY': r'\d{2}', 'MM': r'(0[1-9]|1[0-2])', 'DD': r'(0[1-9]|[12]\d|3[01])'}


def date_rx(fmt):
    return re.compile('^' + ''.join(RX.get(p, re.escape(p)) for p in date_parts(fmt)) + '$')


def check_value(f, v):
    errs, t = [], f.get('type', 'string')
    if v == '':
        return ['mandatory field is blank'] if f.get('required') == 'M' else []
    if f.get('_must_blank'):
        return ['optional field sent without a send_reason (INT-016)']
    if f.get('max_length') and len(v) > int(f['max_length']):
        errs.append(f'length {len(v)} > {f["max_length"]}')
    if f.get('allowed') and v not in {str(a['code']) for a in f['allowed']}:
        errs.append(f'value {v!r} not in allowed codes')
    if t in ('date', 'datetime') and f.get('format') and not date_rx(f['format']).match(v):
        errs.append(f'{v!r} does not match {f["format"]}')
    if t == 'decimal' and not re.match(r'^-?\d+(\.\d+)?$', v):
        errs.append(f'{v!r} is not a decimal')
    if t == 'integer' and not re.match(r'^-?\d+$', v):
        errs.append(f'{v!r} is not an integer')
    if t == 'boolean' and v not in ('true', 'false'):
        errs.append(f'{v!r} is not a boolean')
    return errs


def report(fmt, records, issues):
    """One report shape for every format, so the minimisation check (INT-016) and the run record (INT-017) read one thing.
    issues: [{row, field, error}]; row 0 is the file/header level, field '*' is the whole record."""
    return {'format': fmt, 'status': 'fail' if issues else 'pass', 'records': records, 'issues': issues}


def spec_fields(spec):
    """The repeating (detail) record's fields in file order."""
    return sorted(runtime.layout(spec)[1]['fields'], key=lambda f: f.get('seq') or 0)


def validate_csv(spec, text):
    fmt = spec['format']
    heads, det, tails = runtime.layout(spec)
    fields = spec_fields(spec)
    rows = list(csv.reader(io.StringIO(text, newline=''), delimiter=fmt.get('delimiter', ','), quotechar=fmt.get('quote', '"')))
    issues = []
    if fmt.get('header_row'):
        hdr, rows = rows[0], rows[1:]
        if hdr != [f['name'] for f in fields]:
            issues.append({'row': 0, 'field': '*', 'error': 'header row does not match spec field names/order'})
    nh, nt = len(heads), len(tails)
    if len(rows) < nh + nt:
        return report('csv', 0, issues + [{'row': 0, 'field': '*', 'error': f'{len(rows)} lines, spec needs {nh} header and {nt} trailer records'}])
    # each line paired with the record type it must be: headers first, trailers last, details between
    typed = list(zip(heads, rows[:nh])) + [(det, r) for r in rows[nh:len(rows) - nt]] + list(zip(tails, rows[len(rows) - nt:]))
    details = rows[nh:len(rows) - nt]
    for i, (rec, r) in enumerate(typed, 1):
        fs = sorted(rec['fields'], key=lambda f: f.get('seq') or 0)
        if len(r) != len(fs):
            issues.append({'row': i, 'field': '*', 'error': f'{len(r)} columns, record {rec["id"]} has {len(fs)}'})
            continue
        for f, v in zip(fs, r):
            for e in check_value(f, v):
                issues.append({'row': i, 'field': f['name'], 'error': e})
            if f.get('aggregate') and v != '':
                issues += check_aggregate(f, v, fields, details, i)
    return report('csv', len(details), issues)


def check_aggregate(f, v, det_fields, details, row):
    """A header/trailer count or control total must equal what the detail lines in the same file add up to (INT-004)."""
    agg = f['aggregate']
    if agg['fn'] == 'count':
        want = Decimal(len(details))
        what = 'number of detail records'
    else:
        col = next((k for k, df in enumerate(det_fields) if df['id'] == agg['of']), None)
        if col is None:
            return [{'row': row, 'field': f['name'], 'error': f"sums unknown detail field {agg['of']!r}"}]
        want = Decimal(0)
        for d in details:
            try:
                want += Decimal(d[col]) if col < len(d) and d[col] != '' else 0
            except InvalidOperation:
                pass
        what = f"sum of {det_fields[col]['name']} over the detail records"
    try:
        got = Decimal(v)
    except InvalidOperation:
        return [{'row': row, 'field': f['name'], 'error': f'{v!r} is not a number'}]
    return [] if got == want else [{'row': row, 'field': f['name'], 'error': f'{v} does not equal the {what} ({want})'}]


# ---------------------------------------------------------------- fixed width (INT-011)
def fixed_layout(rec):
    """[(field, start index, length)] for one record, in file order. A field's position.start (1-based) must follow on
    from the field before it: a gap or overlap is a spec error the validator reports instead of guessing."""
    out, at, errs = [], 0, []
    for f in sorted(rec['fields'], key=lambda f: f.get('seq') or 0):
        pos = f.get('position') or {}
        n = pos.get('length')
        if not isinstance(n, int) or n <= 0:
            errs.append(f"{f['name']} has no position.length")
            n = 0
        if 'start' in pos and pos['start'] != at + 1:
            errs.append(f"{f['name']} starts at {pos['start']}, the field before it ends at {at}")
        out.append((f, at, n))
        at += n
    return out, at, errs


def read_fixed(f, cell):
    """(value, padding errors). Zero-padded fields are digits right-aligned in zeros (a leading minus allowed);
    others are left-aligned, padded with spaces on the right."""
    if f.get('pad') == 'zero':
        if not re.fullmatch(r'\d+', cell):   # no sign: a negative in a zero-padded field is not a field value
            return cell, [f'{cell!r} is not zero-padded digits']
        return cell, []
    if cell.strip() and cell[0] == ' ':
        return cell.rstrip(' '), [f'{cell!r} is not left-aligned (leading spaces)']
    return cell.rstrip(' '), []


def fixed_values(spec, mapping, entries, params):
    """What the padded file cannot show (INT-011): a value longer than its field is cut (zero-padded fields keep the
    right-hand digits, so a 10-digit account becomes another 8-digit account), and a blank zero-padded field is written
    as zeros. Checked on each field's value before padding; rows are numbered as in the file (headers first)."""
    if spec['format']['type'] != 'fixed':
        return []
    heads, det, tails = runtime.layout(spec)
    agg = runtime.aggregates(spec, mapping, entries, params)
    issues = []

    def check(rec, e, row):
        fs = {f['id']: f for f in rec['fields']}
        for r in runtime.record_rows(mapping, rec['id']):
            f, v = fs[r['field_id']], runtime.field_value(r, e, params, agg)
            n = (f.get('position') or {}).get('length') or 0
            if len(v) > n:
                issues.append({'row': row, 'field': f['name'], 'error': f'value is {len(v)} characters, the field holds {n}: it would be cut'})
            if f.get('pad') == 'zero':
                if v == '' and f.get('required') == 'M':
                    issues.append({'row': row, 'field': f['name'], 'error': 'mandatory field is blank (it would be written as zeros)'})
                elif v != '' and not v.isdigit():
                    issues.append({'row': row, 'field': f['name'], 'error': 'not digits: a zero-padded field takes no sign, point or spaces'})
    for i, h in enumerate(heads, 1):
        check(h, {}, i)
    for i, e in enumerate(entries, len(heads) + 1):
        check(det, e, i)
    for i, t in enumerate(tails, len(heads) + len(entries) + 1):
        check(t, {}, i)
    return issues


def merge(rep, issues):
    """Add issues found outside the file text to a validation report."""
    if not issues:
        return rep
    return {**rep, 'status': 'fail', 'issues': rep['issues'] + issues}


def validate_fixed(spec, text):
    fmt = spec['format']
    nl = '\r\n' if fmt.get('line_ending', 'crlf') == 'crlf' else '\n'
    heads, det, tails = runtime.layout(spec)
    issues = []
    if text and not text.endswith(nl):
        issues.append({'row': 0, 'field': '*', 'error': 'the last record does not end with the line ending'})
    lines = text[:-len(nl)].split(nl) if text.endswith(nl) else (text.split(nl) if text else [])
    if any(('\r' in ln or '\n' in ln) for ln in lines):
        issues.append({'row': 0, 'field': '*', 'error': 'mixed line endings'})
    if fmt.get('encoding', '').lower() in ('ascii', 'us-ascii'):
        issues += [{'row': i, 'field': '*', 'error': 'characters outside ASCII'} for i, ln in enumerate(lines, 1) if not ln.isascii()]
    nh, nt = len(heads), len(tails)
    if len(lines) < nh + nt:
        return report('fixed', 0, issues + [{'row': 0, 'field': '*', 'error': f'{len(lines)} lines, spec needs {nh} header and {nt} trailer records'}])
    typed = list(zip(heads, lines[:nh])) + [(det, ln) for ln in lines[nh:len(lines) - nt]] + list(zip(tails, lines[len(lines) - nt:]))
    layouts = {}
    for rec in spec['records']:
        layouts[rec['id']] = fixed_layout(rec)
        issues += [{'row': 0, 'field': '*', 'error': f"record {rec['id']}: {e}"} for e in layouts[rec['id']][2]]
    det_fields = [f for f, _, _ in layouts[det['id']][0]]
    details, aggs = [], []
    for i, (rec, ln) in enumerate(typed, 1):
        cells, width, _ = layouts[rec['id']]
        if len(ln) != width:
            issues.append({'row': i, 'field': '*', 'error': f'{len(ln)} characters, record {rec["id"]} is {width}'})
            if rec is det:
                details.append([''] * len(cells))
            continue
        vals = []
        for f, at, n in cells:
            v, errs = read_fixed(f, ln[at:at + n])
            vals.append(v)
            for e in errs + check_value(f, v):
                issues.append({'row': i, 'field': f['name'], 'error': e})
            if f.get('aggregate') and v != '':
                aggs.append((f, v, i))
        if rec is det:
            details.append(vals)
    for f, v, i in aggs:   # after every detail line is read, so a trailer can check them all
        issues += check_aggregate(f, v, det_fields, details, i)
    return report('fixed', len(details), issues)


# ---------------------------------------------------------------- JSON
JSON_TYPES = {'string': (str,), 'date': (str,), 'datetime': (str,), 'boolean': (bool,),
              'integer': (int,), 'decimal': (int, float)}


def jtype(v):
    return {bool: 'boolean', int: 'integer', float: 'decimal', str: 'string', list: 'array', dict: 'object'}.get(type(v), type(v).__name__)


def json_get(obj, path):
    """Follow a spec json_path (same grammar the runtime writes) without creating anything. Returns (found, value)."""
    cur = obj
    for k in runtime.json_keys(path):
        if not isinstance(cur, dict):
            return False, None
        if '[' in k:
            name, cond = k[:-1].split('[', 1)
            ck, cv = cond.split('=', 1)
            cur = next((e for e in cur.get(name) or [] if isinstance(e, dict) and e.get(ck) == cv), None)
            if cur is None:
                return False, None
        elif k in cur:
            cur = cur[k]
        else:
            return False, None
    return True, cur


def json_shape(spec):
    """Allowed keys at each level: {key: child shape}; a filtered list 'emails[type=work]' allows key 'emails' whose
    elements may hold 'type' plus the child keys."""
    shape = {}
    for f in spec_fields(spec):
        cur = shape
        for k in runtime.json_keys(f.get('json_path') or f['id']):
            if '[' in k:
                name, cond = k[:-1].split('[', 1)
                cur = cur.setdefault(name, {})
                cur.setdefault(cond.split('=', 1)[0], {})
            else:
                cur = cur.setdefault(k, {})
    return shape


def extra_keys(obj, shape, prefix=''):
    if isinstance(obj, list):
        return [p for e in obj for p in extra_keys(e, shape, prefix)]
    if not isinstance(obj, dict) or not shape:
        return []
    out = []
    for k, v in obj.items():
        p = f'{prefix}.{k}' if prefix else k
        out += [p] if k not in shape else extra_keys(v, shape[k], p)
    return out


def validate_json(spec, text):
    fmt = spec['format']
    try:
        doc = json.loads(text)
    except ValueError as e:
        return report('json', 0, [{'row': 0, 'field': '*', 'error': f'not valid JSON: {e}'}])
    root = fmt.get('root', 'records')
    recs = doc.get(root) if isinstance(doc, dict) else None
    if not isinstance(recs, list):
        return report('json', 0, [{'row': 0, 'field': '*', 'error': f'no {root!r} array at the top level'}])
    fields, shape, issues = spec_fields(spec), json_shape(spec), []
    if isinstance(doc, dict):
        issues += [{'row': 0, 'field': k, 'error': 'top-level key not in spec'} for k in doc if k != root]
    for i, r in enumerate(recs, 1):
        if not isinstance(r, dict):
            issues.append({'row': i, 'field': '*', 'error': f'record is {jtype(r)}, spec expects object'})
            continue
        for f in fields:
            found, v = json_get(r, f.get('json_path') or f['id'])
            t = f.get('type', 'string')
            wrong = not isinstance(v, JSON_TYPES.get(t, (str,))) or (t in ('integer', 'decimal') and isinstance(v, bool))
            if found and v not in (None, '') and wrong:   # '' is reported as blank below, not as a type error
                issues.append({'row': i, 'field': f['name'], 'error': f'type {jtype(v)}, spec says {t}'})
                continue
            sv = '' if not found or v is None else str(v).lower() if isinstance(v, bool) else str(v)
            for e in check_value(f, sv):
                issues.append({'row': i, 'field': f['name'], 'error': e})
        issues += [{'row': i, 'field': p, 'error': 'field not in spec'} for p in extra_keys(r, shape)]
    return report('json', len(recs), issues)


# ---------------------------------------------------------------- XML
def xml_record(spec):
    rec = runtime.layout(spec)[1]
    return rec.get('xml_element') or rec['id']


def validate_xml(spec, text):
    fmt = spec['format']
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        doc = etree.fromstring(text.encode('utf-8') if isinstance(text, str) else text, parser)
    except etree.XMLSyntaxError as e:
        return report('xml', 0, [{'row': 0, 'field': '*', 'error': f'not well-formed XML: {e}'}])
    root, rec_el = fmt.get('root', 'records'), xml_record(spec)
    issues = []
    if etree.QName(doc).localname != root:
        issues.append({'row': 0, 'field': '*', 'error': f'root element {etree.QName(doc).localname!r}, spec says {root!r}'})
    recs = [e for e in doc if isinstance(e.tag, str)]
    fields = spec_fields(spec)
    paths = {f.get('xml_path') or f['name'] for f in fields}
    tops = {p.split('/')[0] for p in paths}
    for i, r in enumerate(recs, 1):
        if etree.QName(r).localname != rec_el:
            issues.append({'row': i, 'field': '*', 'error': f'element {etree.QName(r).localname!r}, spec says {rec_el!r}'})
            continue
        for f in fields:
            hits = r.findall(f.get('xml_path') or f['name'])
            if len(hits) > 1:
                issues.append({'row': i, 'field': f['name'], 'error': f'{len(hits)} elements, spec allows one'})
            el = hits[0] if hits else None
            if el is not None and len(el):
                issues.append({'row': i, 'field': f['name'], 'error': 'has child elements, spec says a value'})
                continue
            for e in check_value(f, '' if el is None else (el.text or '')):
                issues.append({'row': i, 'field': f['name'], 'error': e})
        issues += [{'row': i, 'field': etree.QName(c).localname, 'error': 'field not in spec'}
                   for c in r if isinstance(c.tag, str) and etree.QName(c).localname not in tops]
    return report('xml', len(recs), issues)


VALIDATORS = {'csv': validate_csv, 'fixed': validate_fixed, 'json': validate_json, 'xml': validate_xml}


def validate(spec, text, must_be_blank=()):
    """Validate a produced supplier file against its spec. Same report shape for every format.
    must_be_blank: (record id, field id) pairs that must be empty in every record of that type (INT-016)."""
    t = spec['format']['type']
    if must_be_blank:
        spec = copy.deepcopy(spec)
        for rec in spec['records']:
            for f in rec['fields']:
                if (rec['id'], f['id']) in must_be_blank:
                    f['_must_blank'] = True
    if t not in VALIDATORS:   # every format has one since INT-011; kept for a format added later
        return {**report(t, 0, []), 'status': 'not_checked', 'note': f'no validator for {t} output yet'}
    return VALIDATORS[t](spec, text)
