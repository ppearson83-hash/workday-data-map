"""The transform vocabulary. Deliberately small: every op has an exact Python twin (runtime.py) and
XSLT 1.0 twin (xslt.py), and tests prove both produce byte-identical files. Anything richer belongs in a
Workday calculated field, where the tenant owns the logic."""
import re

OPS = {
    'trim': 'collapse whitespace and strip (XSLT normalize-space)',
    'upper': 'upper-case A-Z', 'lower': 'lower-case A-Z',
    'remove_chars': 'delete every character listed in `chars`',
    'truncate': 'keep the first `len` characters',
    'map': 'look the value up in `values`; if missing use `else` (omit `else` to pass the value through)',
    'date': 'ISO date (first 10 chars) -> `to` pattern using YYYY/CCYY, YY, MM, DD',
    'number': 'format a number with `decimals` places; blank stays blank',
    'default': 'use `value` when the result is blank',
}
UP, LO = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'
TOK = re.compile(r'YYYY|CCYY|YY|MM|DD')


def date_parts(fmt):
    """Split a date pattern into tokens and literals: 'DD/MM/YYYY' -> ['DD','/','MM','/','YYYY']."""
    parts, i = [], 0
    for m in TOK.finditer(fmt):
        if m.start() > i:
            parts.append(fmt[i:m.start()])
        parts.append(m.group())
        i = m.end()
    if i < len(fmt):
        parts.append(fmt[i:])
    return parts


def apply(ops, v):
    v = '' if v is None else str(v)
    for o in ops:
        op = o['op']
        if op == 'trim':
            v = ' '.join(v.split())
        elif op == 'upper':
            v = v.translate(str.maketrans(LO, UP))
        elif op == 'lower':
            v = v.translate(str.maketrans(UP, LO))
        elif op == 'remove_chars':
            v = ''.join(ch for ch in v if ch not in o['chars'])
        elif op == 'truncate':
            v = v[:int(o['len'])]
        elif op == 'map':
            v = o['values'].get(v, o['else'] if 'else' in o else v)
        elif op == 'date':
            if v:
                d = {'YYYY': v[0:4], 'CCYY': v[0:4], 'YY': v[2:4], 'MM': v[5:7], 'DD': v[8:10]}
                v = ''.join(d.get(p, p) for p in date_parts(o['to']))
        elif op == 'number':
            try:
                v = f"{float(v):.{int(o['decimals'])}f}" if v != '' else ''
            except ValueError:
                v = ''
        elif op == 'default':
            v = v or str(o['value'])
        else:
            raise ValueError(f'unknown transform op {op}')
    return v
