"""Check a produced supplier file against the spec itself (not against our mapping)."""
import csv, io, re
from .transforms import date_parts

RX = {'YYYY': r'\d{4}', 'CCYY': r'\d{4}', 'YY': r'\d{2}', 'MM': r'(0[1-9]|1[0-2])', 'DD': r'(0[1-9]|[12]\d|3[01])'}


def date_rx(fmt):
    return re.compile('^' + ''.join(RX.get(p, re.escape(p)) for p in date_parts(fmt)) + '$')


def check_value(f, v):
    errs, t = [], f.get('type', 'string')
    if v == '':
        return ['mandatory field is blank'] if f.get('required') == 'M' else []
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
    return errs


def validate_csv(spec, text):
    fmt, rec = spec['format'], spec['records'][0]
    fields = sorted(rec['fields'], key=lambda f: f.get('seq') or 0)
    rows = list(csv.reader(io.StringIO(text, newline=''), delimiter=fmt.get('delimiter', ','), quotechar=fmt.get('quote', '"')))
    issues = []
    if fmt.get('header_row'):
        hdr, rows = rows[0], rows[1:]
        if hdr != [f['name'] for f in fields]:
            issues.append({'row': 0, 'field': '*', 'error': 'header row does not match spec field names/order'})
    for i, r in enumerate(rows, 1):
        if len(r) != len(fields):
            issues.append({'row': i, 'field': '*', 'error': f'{len(r)} columns, spec has {len(fields)}'})
            continue
        for f, v in zip(fields, r):
            for e in check_value(f, v):
                issues.append({'row': i, 'field': f['name'], 'error': e})
    return {'records': len(rows), 'issues': issues}
