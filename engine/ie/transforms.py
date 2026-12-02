"""The transform vocabulary. Deliberately small: every op has an exact Python twin (runtime.py) and
XSLT 1.0 twin (xslt.py), and tests prove both produce byte-identical files. Anything richer belongs in a
Workday calculated field, where the tenant owns the logic."""
import math, re

OPS = {
    'trim': 'collapse whitespace and strip (XSLT normalize-space)',
    'upper': 'upper-case A-Z', 'lower': 'lower-case A-Z',
    'remove_chars': 'delete every character listed in `chars`',
    'truncate': 'keep the first `len` characters',
    'map': 'look the value up in `values`; if missing use `else` (omit `else` to pass the value through)',
    'date': 'ISO date (first 10 chars) -> `to` pattern using YYYY/CCYY, YY, MM, DD',
    'number': 'format a number with `decimals` places, rounding half up (see ROUNDING); blank or not a number gives blank',
    'default': 'use `value` when the result is blank',
}
UP, LO = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'
TOK = re.compile(r'YYYY|CCYY|YY|MM|DD')
# XPath 1.0 Number: what XSLT's number() accepts after one leading '+' is removed. Anything else ('1e3', '1,000',
# 'NaN', 'inf') is not a number in either target and gives blank.
NUM = re.compile(r'^-?(\d+(\.\d*)?|\.\d+)$')
ROUNDING = ("Numbers round half up (towards +infinity) on the IEEE double value: floor(x * 10^d + 0.5) / 10^d. "
            "0.015 -> 0.02, -0.015 -> -0.01. A leading '+' and surrounding spaces are ignored. Both targets do exactly "
            "this arithmetic in doubles (XSLT floor(), Python math.floor), so their files stay byte-identical.")


def number(v, decimals):
    """The number op, shared rule for runtime and XSLT (INT-027). Returns '' for blank or not-a-number."""
    s = ' '.join(str(v).split())
    if s.startswith('+-'):
        return ''
    if s.startswith('+'):
        s = s[1:]
    if not NUM.match(s):
        return ''
    d = int(decimals)
    r = math.floor(float(s) * 10 ** d + 0.5)
    return f"{r / 10 ** d:.{d}f}"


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
            v = number(v, o['decimals'])
        elif op == 'default':
            v = v or str(o['value'])
        else:
            raise ValueError(f'unknown transform op {op}')
    return v
