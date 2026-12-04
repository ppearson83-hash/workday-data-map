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
    'number': 'format a number with `decimals` places, rounding half away from zero on the decimal text (see ROUNDING); blank or not a number gives blank',
    'default': 'use `value` when the result is blank',
    'unaccent': 'accented Latin letters to their plain letter (é -> e, Ø -> O); anything else is left for the validator',
}
UP, LO = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'
# INT-011: one character for one character, so XSLT translate() is the exact twin (bank files are ASCII)
ACCENTED = 'ÀÁÂÃÄÅàáâãäåÇçÈÉÊËèéêëÌÍÎÏìíîïÑñÒÓÔÕÖØòóôõöøÙÚÛÜùúûüÝýÿŁłŚśŹźŻżĆćŃńĘęĄąŠšŽžČčŘřĎďŤťŇňŮůĞğİıŞş'
PLAIN = 'AAAAAAaaaaaaCcEEEEeeeeIIIIiiiiNnOOOOOOooooooUUUUuuuuYyyLlSsZzZzCcNnEeAaSsZzCcRrDdTtNnUuGgIiSs'
assert len(ACCENTED) == len(PLAIN)
TOK = re.compile(r'YYYY|CCYY|YY|MM|DD')
# XPath 1.0 Number: what XSLT's number() accepts after one leading '+' is removed. Anything else ('1e3', '1,000',
# 'NaN', 'inf') is not a number in either target and gives blank.
NUM = re.compile(r'^-?([0-9]+(\.[0-9]*)?|\.[0-9]+)$')
MAX_DIGITS = 15   # integer digits plus decimals; beyond this a double (XSLT's only number type) is not exact
ROUNDING = ("Numbers round half away from zero on their decimal text: look at the first dropped digit, and if it is 5 "
            "or more add one to the last kept digit (0.015 -> 0.02, -0.015 -> -0.02, 1.235 -> 1.24). No binary "
            "floating point is involved, so both targets agree on every input. A leading '+' and surrounding spaces "
            "are ignored. A value with more than 15 digits before the point plus decimals gives blank, as does "
            "anything that is not a plain decimal.")


def number(v, decimals):
    """The number op, shared rule for runtime and XSLT (INT-027). Returns '' for blank or not-a-number.
    Decimal text arithmetic, not doubles: XSLT processors parse decimal strings into doubles differently."""
    s = str(v).strip(' \t\r\n')   # XSLT normalize-space strips only these, and only ASCII digits count
    if s.startswith('+-'):
        return ''
    if s.startswith('+'):
        s = s[1:]
    if not NUM.match(s):
        return ''
    d = int(decimals)
    neg = s.startswith('-')
    whole, _, frac = s.lstrip('-').partition('.')
    if len(whole.lstrip('0')) + d > MAX_DIGITS:   # leading zeros do not count
        return ''
    n = int('0' + whole + (frac + '0' * d)[:d]) + (1 if (frac + '0' * (d + 1))[d] >= '5' else 0)
    digits = str(n).rjust(d + 1, '0')
    out = digits[:len(digits) - d] + ('.' + digits[len(digits) - d:] if d else '')
    return ('-' if neg and n else '') + out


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
        elif op == 'unaccent':
            v = v.translate(str.maketrans(ACCENTED, PLAIN))
        else:
            raise ValueError(f'unknown transform op {op}')
    return v
