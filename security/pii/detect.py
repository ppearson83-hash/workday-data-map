"""SEC-022: keep real people out of sample files before a model reads them.

A supplier asked for a sample file often sends last month's real file. Run this on any sample before an agent or
model reads it (the integration engine's ingest step, see security/pii/README.md):

    python security/pii/detect.py check  SAMPLE            # exit 1 if it holds real-looking people
    python security/pii/detect.py scrub  SAMPLE --out SAFE  # write a scrubbed copy only when nothing is left; exit 1 otherwise

What counts as real-looking (each rule skips the ranges that cannot belong to a real person, listed in SAFE_RANGES):
- ni_number:     a UK National Insurance number with a prefix HMRC can issue (any case, spaces or dashes)
- iban:          an IBAN whose check digits are valid (mod 97)
- uk_bank:       a sort code with an account number, or any value in a sort code or account number field
- email:         an e-mail address outside the reserved example and test domains
- name_with_dob: a record or line with a date of birth (any common format) for someone 16 to 100: the date and every
                 name-like value in the record are flagged
- name_with_id:  a name in the same record as any of the identifiers above

The check leans to flagging: on a supplier sample a false alarm costs a scrub, a miss puts a person in front of a
model. The --fictional allow list is only for checking our own generator's output, never for supplier samples.

Reports never contain the values found, only the rule, the place and the length, so the report itself is safe to log.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

SAFE_RANGES = {
    'ni_number': 'first letter D, F, I, Q, U or V, second letter D, F, I, O, Q, U or V, or the prefixes BG, GB, KN, NK, NT, TN, ZZ: '
                 'HMRC never issues these (QQ 12 34 56 A is the usual example); also the format placeholder AA999999A',
    'email': 'domains reserved by RFC 2606 and RFC 6761: example.com, example.org, example.net, *.example, *.test, *.invalid, *.localhost',
    'iban': 'IBANs whose check digits fail mod 97, and the published documentation examples in DOC_IBANS',
    'uk_bank': 'sort codes starting 00 and account numbers of all zeros',
    'phone': 'UK drama numbers 07700 900000 to 07700 900999 (Ofcom) - not checked, listed for generators',
    'name_with_dob': 'none: names and dates of birth have no impossible range. Generated files pass only with --fictional, '
                     'the generator\'s declared list of names, which is never used on supplier samples',
}
DOC_IBANS = {'GB82WEST12345698765432', 'GB29NWBK60161331926819', 'DE89370400440532013000'}
DOC_NI = {'AA999999A', 'AA999999'}
SCRUB_NAMES = {'Scrubbed', 'Person'}  # the words scrub_text() puts in place of a name

NI_RE = re.compile(r'(?<![A-Za-z0-9])([A-Za-z]{2})[\s-]?(\d{2})[\s-]?(\d{2})[\s-]?(\d{2})(?:[\s-]?([A-Da-d]))?(?![A-Za-z0-9])')
NI_BAD_FIRST, NI_BAD_SECOND = set('DFIQUV'), set('DFIOQUV')
NI_BAD_PREFIX = {'BG', 'GB', 'KN', 'NK', 'NT', 'TN', 'ZZ'}
IBAN_RE = re.compile(r'(?<![A-Za-z0-9])([A-Za-z]{2}\d{2}(?:\s?[A-Za-z0-9]{4}){2,7}(?:\s?[A-Za-z0-9]{1,3})?)(?![A-Za-z0-9])')
SORT_RE = re.compile(r'(?<![\d-])(\d{2})[-\s]?(\d{2})[-\s]?(\d{2})(?![\d-])')
SORT_DASHED = re.compile(r'(?<![\d-])(\d{2})-(\d{2})-(\d{2})(?![\d-])')
ACCOUNT_RE = re.compile(r'(?<!\d)\d{8}(?!\d)')
EMAIL_RE = re.compile(r"[\w.%+'’!#$&*=?^`{|}~-]+@([\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,})", re.UNICODE)
SAFE_EMAIL = re.compile(r'(?i)^(?:example\.(?:com|org|net)|(?:[a-z0-9-]+\.)*example|(?:[a-z0-9-]+\.)*(?:test|invalid|localhost))$')
# keys that hold a person's name (Workday report fields included); ids, codes and counts are excluded
NAME_KEY = re.compile(r'(?i)(?:^|[_.\s@-])(?:first|last|full|given|family|middle|legal|preferred|fore|sur|known_?as|maiden)[_\s-]?name\d*$'
                      r'|^(?:fore|sur)name\d*$|(?:^|[_.\s@-])name$|^(?:employee|worker|person|payee|member|beneficiary|dependent|contact|manager|candidate|applicant)(?:[_\s-]?(?:name|descriptor))?$'
                      r'|(?:employee|worker|person|payee|member)[_\s-]?name|@descriptor$|^descriptor$|^name\.(?:first|last|given|family|full)$')
NAME_NOT = re.compile(r'(?i)(?:_id|_ids|_code|_number|_no|_count|_type|_status|id)$|^(?:company|cost_center|department|organization|job|position|location|report)')
DOB_KEY = re.compile(r'(?i)birth|(?:^|[_.\s@-])dob$|^dob|d\.o\.b')
SORT_KEY = re.compile(r'(?i)sort[_\s-]?code|^sort$|bank[_\s-]?(?:code|id)$|routing')
ACCOUNT_KEY = re.compile(r'(?i)acc(?:oun)?t[_\s-]?(?:no|num|number)?$|account|acct|iban')
NI_KEY = re.compile(r'(?i)national[_\s-]?(?:insurance|id(?:entifier)?(?:[_\s-]?(?:no|number))?)$|national[_\s-]?insurance|\bnino\b|^ni(?:_|$)|ni[_\s-]?(?:no|number)$|^nat[_\s-]?id')
MONTHS = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}
DATE_PATTERNS = [
    re.compile(r'(?<!\d)(?P<y>(?:19|20)\d{2})[-/.](?P<m>\d{1,2})[-/.](?P<d>\d{1,2})(?!\d)'),
    re.compile(r'(?<!\d)(?P<a>\d{1,2})[-/.](?P<b>\d{1,2})[-/.](?P<y>(?:19|20)\d{2})(?!\d)'),
    re.compile(r'(?i)(?<!\d)(?P<d>\d{1,2})(?:st|nd|rd|th)?[\s-]+(?P<mon>[a-z]{3})[a-z]*\.?[\s,-]+(?P<y>(?:19|20)\d{2})(?!\d)'),
    re.compile(r'(?i)\b(?P<mon>[a-z]{3})[a-z]*\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y>(?:19|20)\d{2})(?!\d)'),
]
COMPACT_DATE = re.compile(r'(?<!\d)(?P<y>(?:19|20)\d{2})(?P<m>\d{2})(?P<d>\d{2})(?!\d)')
SHORT_YEAR = re.compile(r'(?<!\d)(?<!\d[-/.])(?P<a>\d{1,2})[-/.](?P<b>\d{1,2})[-/.](?P<yy>\d{2})(?![-/.:]?\d)')  # 12/04/71, labelled fields only
TEXT_DOB = re.compile(r'(?i)\b(?:dob|d\.o\.b\.?|date of birth|birth ?date|born)\b')
WORD = r"[A-ZÀ-Þ][A-Za-zÀ-ÿ'’-]+"
TEXT_NAME = re.compile(rf"(?<![\w@])({WORD})\s+(?:({WORD})\s+)?({WORD})(?![\w@])")
NOT_NAME_WORDS = {'date', 'of', 'born', 'birth', 'dob', 'sample', 'record', 'employee', 'worker', 'name', 'ni', 'bank', 'the', 'and', 'on', 'is', 'contact', 'nino', 'iban', 'sort', 'code', 'account',
                  'national', 'insurance', 'number', 'email', 'finance', 'payroll', 'manager', 'department', 'team'}


COMMON_KEYS = {'title', 'gender', 'email', 'phone', 'address', 'postcode', 'country', 'city', 'department', 'status', 'type',
               'id', 'code', 'amount', 'currency', 'date', 'salary', 'grade', 'company', 'location', 'notes', 'description'}


@dataclass
class Finding:
    rule: str
    where: str
    hint: str
    value: str = field(repr=False, default='')  # kept in memory for scrubbing; never printed or written

    def public(self) -> dict:
        return {'rule': self.rule, 'where': self.where, 'hint': self.hint}


def mask(v: str) -> str:
    return f'{len(v.strip())} characters'  # no part of the value, so the report can go to a model or a log


def safe_key(k: str) -> str:
    """A key goes in a report only when it looks like a field name; anything else (a value used as a key) is hidden.
    A dotted path is judged part by part."""
    k = str(k)
    if '.' in k:
        return '.'.join(_safe_part(p) for p in k.split('.'))
    return _safe_part(k)


def _safe_part(k: str) -> str:
    if not re.fullmatch(r'[A-Za-z_#@][A-Za-z0-9_.@#:\[\]-]{0,60}', k) or scan_value(k, ''):
        return '<key>'
    if k.startswith(('__', '#', '@')) or any(rx.search(k) for rx in (NAME_KEY, DOB_KEY, NI_KEY, SORT_KEY, ACCOUNT_KEY)):
        return k
    parts = re.split(r'[._@\[\]]+', k)
    # a field name: words joined by underscores or in CamelCase, each a dictionary-like word, no dotted person-like key
    fieldish = ('_' in k or sum(c.isupper() for c in k) >= 2) and '.' not in k and all(len(p) <= 30 for p in parts)
    return k if fieldish and not re.fullmatch(r'[a-z]\w*_[a-z]+', k) or k.lower() in COMMON_KEYS else '<key>'


def ni_real(m: re.Match) -> bool:
    prefix = m.group(1).upper()
    if (prefix + m.group(2) + m.group(3) + m.group(4) + (m.group(5) or '').upper()) in DOC_NI:
        return False
    return not (prefix[0] in NI_BAD_FIRST or prefix[1] in NI_BAD_SECOND or prefix in NI_BAD_PREFIX)


def iban_valid(raw: str) -> bool:
    s = raw.replace(' ', '').upper()
    if not 15 <= len(s) <= 34 or s in DOC_IBANS:
        return False
    n = ''.join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(n) % 97 == 1


def dates_in(text: str, compact: bool = False):
    """Every calendar date in the text, in any common format; day-first and month-first both tried."""
    out = []
    for rx in DATE_PATTERNS + ([COMPACT_DATE, SHORT_YEAR] if compact else []):
        for m in rx.finditer(text or ''):
            g = m.groupdict()
            y = int(g['y']) if g.get('y') else (1900 + int(g['yy']) if int(g['yy']) > today_year() % 100 else 2000 + int(g['yy']))
            if g.get('mon'):
                mo = MONTHS.get(g['mon'][:3].lower())
                cands = [(mo, int(g['d']))] if mo else []
            elif g.get('a'):
                a, b = int(g['a']), int(g['b'])
                cands = [(b, a), (a, b)]
            else:
                cands = [(int(g['m']), int(g['d']))]
            for mo, d in cands:
                try:
                    out.append((m.group(0), dt.date(y, mo, d)))
                    break
                except ValueError:
                    continue
    return out


def today_year() -> int:
    return dt.date.today().year


def adult_dobs(text: str, today: dt.date, compact: bool = False) -> list[str]:
    return [raw for raw, born in dates_in(text, compact) if 16 <= (today - born).days / 365.25 <= 100]


def scan_value(v: str, where: str) -> list[Finding]:
    out = []
    for m in NI_RE.finditer(v):
        if m.group(5) and ni_real(m):  # outside an NI field the suffix letter is required
            out.append(Finding('ni_number', where, mask(m.group(0)), m.group(0)))
    for m in IBAN_RE.finditer(v):
        if iban_valid(m.group(1)):
            out.append(Finding('iban', where, mask(m.group(1)), m.group(1)))
    for m in EMAIL_RE.finditer(v):
        if not SAFE_EMAIL.match(m.group(1)):
            out.append(Finding('email', where, mask(m.group(0)), m.group(0)))
    sorts = [m for m in SORT_RE.finditer(v) if m.group(1) != '00']
    accts = [m for m in ACCOUNT_RE.finditer(v) if m.group(0) != '00000000']
    if sorts and accts:
        for m in sorts + accts:
            out.append(Finding('uk_bank', where, mask(m.group(0)), m.group(0)))
    return out


def looks_like_name(v: str, fictional: set[str]) -> bool:
    words = [w for w in re.split(r'[\s,]+', v.strip()) if w]
    if not words or len(words) > 5 or len(v) > 80 or any(ch.isdigit() for ch in v) or '@' in v:
        return False
    if all(w.strip("'’-") in fictional for w in words):
        return False
    return all(re.fullmatch(r"[^\W\d_][^\W\d_.'’-]*(?:[.'’-][^\W\d_]*)*\.?", w) for w in words)


def scan_record(rec: dict, where: str, fictional: set[str], today: dt.date, strict: bool = True) -> list[Finding]:
    """One record (a CSV row, a JSON object, an XML element) as key -> text."""
    out = []
    for k, v in rec.items():
        v = str(v)
        loc = f'{where} [{safe_key(k)}]'
        out += scan_value(v, loc)
        if NI_KEY.search(str(k)):  # an NI field: a suffix-less number counts too
            out += [Finding('ni_number', loc, mask(m.group(0)), m.group(0)) for m in NI_RE.finditer(v) if ni_real(m) and not m.group(5)]
        if SORT_KEY.search(str(k)) and not ACCOUNT_KEY.search(str(k)):
            out += [Finding('uk_bank', loc, mask(m.group(0)), m.group(0)) for m in SORT_RE.finditer(v) if m.group(1) != '00']
        elif ACCOUNT_KEY.search(str(k)) and not re.search(r'(?i)type|name|currency|code$|status', str(k)):
            out += [Finding('uk_bank', loc, mask(m.group(0)), m.group(0)) for m in re.finditer(r'(?<!\d)\d{6,10}(?!\d)', v) if set(m.group(0)) != {'0'}]
    dobs = []
    for k, v in rec.items():
        if DOB_KEY.search(str(k)):
            dobs += [(k, raw) for raw in adult_dobs(str(v), today, compact=True)]
    # under a name key, on a supplier sample, any value counts (nicknames, quotes, initials); unlabelled values must
    # look like a name
    names = [(k, str(v).strip()) for k, v in rec.items()
             if str(v).strip() and not NAME_NOT.search(str(k)) and (
                 (NAME_KEY.search(str(k)) and (strict and not all(w.strip("'’-") in fictional for w in str(v).split())
                                              or looks_like_name(str(v), fictional)))
                 or (str(k).startswith('__') and looks_like_name(str(v), fictional)))]
    if out and names:  # a name in the same record as a real-looking identifier is a person too
        out += [Finding('name_with_id', f'{where} [{safe_key(k)}]', mask(v), v) for k, v in names]
    if not dobs:
        return out
    if names or strict:  # on a supplier sample a birth date alone is enough
        out += [Finding('name_with_dob', f'{where} [{safe_key(k)}]', mask(v), v) for k, v in names + dobs]
    return out


NAME_RUN = re.compile(r"(?<![\w@.])[^\W\d_]+(?:['’-][^\W\d_]+)*(?:[ \t]+[^\W\d_]+(?:['’-][^\W\d_]+)*){1,3}(?![\w@])")


def text_names(line: str, fictional: set[str], any_case: bool) -> list[str]:
    """Runs of two to four words that could be a name: capitalised (or in capitals), or any case on a line labelled
    as a date of birth. Stop words (labels such as 'date of birth') are dropped from the ends of a run."""
    out = []
    for m in NAME_RUN.finditer(line):
        words = [w for w in m.group(0).split() if w.lower() not in NOT_NAME_WORDS]
        if len(words) < 2 and not (words and any_case and len(m.group(0).split()) >= 2):
            continue
        if not words or all(w.strip("'’-").title() in fictional or w in fictional for w in words):
            continue
        if not any_case and not all(w[0].isupper() for w in words):
            continue
        if NI_RE.fullmatch(' '.join(words)):
            continue
        out.append(' '.join(words) if ' '.join(words) in line else m.group(0))
    return out


def scan_text_line(line: str, where: str, fictional: set[str], today: dt.date, labelled: bool = False) -> list[Finding]:
    out = scan_value(line, where)
    dobs = adult_dobs(line, today, compact=labelled)
    if dobs and (labelled or TEXT_DOB.search(line) or TEXT_NAME.search(line)):
        names = text_names(line, fictional, any_case=bool(TEXT_DOB.search(line)) or labelled)
        if names and (TEXT_DOB.search(line) or labelled or len(names) >= 1):
            out += [Finding('name_with_dob', where, mask(v), v) for v in names + dobs]
    return out


def _flatten(o: dict, prefix: str = '') -> dict:
    flat = {}
    for k, v in o.items():
        key = f'{prefix}{k}'
        if isinstance(v, dict):
            flat.update(_flatten(v, key + '.'))
        elif isinstance(v, list):
            if all(not isinstance(x, (dict, list)) for x in v):
                for i, x in enumerate(v):
                    flat[f'{key}[{i}]'] = '' if x is None else x
        else:
            flat[key] = '' if v is None else v
    return flat


def _records_json(o, path='$'):
    """Each object (nested objects flattened in), each list of plain values, and each array of arrays as a line.
    Keys travel too: a key that is a value (an NI number or a name used as an id) is scanned like one."""
    if isinstance(o, dict):
        flat = _flatten(o)
        if flat:
            yield path, flat, None
        for k, v in o.items():
            yield path, {'__key__': k}, None
            if isinstance(v, dict):
                child = _flatten(v)
                if child:
                    yield f'{path}.{safe_key(k)}', {'__key__': k, **child}, None
            if isinstance(v, (dict, list)):
                yield from _records_json(v, f'{path}.{safe_key(k)}')
    elif isinstance(o, list):
        if o and all(not isinstance(x, (dict, list)) for x in o):
            yield path, None, ', '.join('' if x is None else str(x) for x in o)
            return
        for i, v in enumerate(o):
            yield from _records_json(v, f'{path}[{i}]')


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _records_xml(root):
    for i, el in enumerate(root.iter()):
        rec = {f'@{_local(k)}': v for k, v in el.attrib.items()}
        if (el.text or '').strip():
            rec['#text'] = el.text.strip()
        for c in el:
            t = (c.text or '').strip()
            rec[_local(c.tag)] = t or next((v for k, v in c.attrib.items() if _local(k) == 'Descriptor'), '')
            for k, v in c.attrib.items():
                rec[f'{_local(c.tag)}@{_local(k)}'] = v
            for g in c:  # one level further down: <Name><First>..</First></Name> becomes Name.First
                rec[f'{_local(c.tag)}.{_local(g.tag)}'] = (g.text or '').strip()
            if (c.tail or '').strip():
                rec[f'{_local(c.tag)}#tail'] = c.tail.strip()
        if rec:
            yield f'<{_local(el.tag)}> #{i}', rec


def normalize(text: str) -> str:
    """The text a model would read: no byte-order mark, JSON with its escapes decoded, XML entities decoded."""
    text = text.lstrip('﻿')
    s = text.lstrip()
    if s[:1] in '{[':
        try:
            return json.dumps(json.loads(s), indent=1, ensure_ascii=False) + '\n'
        except ValueError:
            pass
    if s.startswith('<'):
        try:
            ET.fromstring(s)
            return text  # well-formed XML stays as it is (the parser decodes entities for the scan; see variants())
        except ET.ParseError:
            return html.unescape(text)
    return text


def variants(v: str) -> set[str]:
    """The ways a value can be written in the raw text: as is, XML/HTML-escaped, CSV-quoted."""
    out = {v, html.escape(v, quote=False), html.escape(v, quote=True), v.replace('"', '""'), json.dumps(v, ensure_ascii=False)[1:-1]}
    out |= {x.replace('&#x27;', a) for x in list(out) for a in ('&apos;', '&#39;', "'")}
    return {x for x in out if x}


def _table(text: str):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    # skip title lines above the header: start at the first line that shares a delimiter with the line after it
    for i in range(len(lines) - 1):
        if any(lines[i].count(d) and lines[i + 1].count(d) for d in ',;\t|'):
            lines = lines[i:]
            break
    if len(lines) >= 2 and not any(lines[0].count(d) for d in ',;\t|') and any(
            rx.search(lines[0].strip()) for rx in (NAME_KEY, DOB_KEY, NI_KEY, SORT_KEY, ACCOUNT_KEY)):
        return [[ln.strip()] for ln in lines]  # one column under a header we recognise
    if len(lines) == 1:  # one line of values with no header
        d = max([',', ';', '\t', '|'], key=lines[0].count)
        return list(csv.reader(io.StringIO(lines[0]), delimiter=d)) if lines[0].count(d) >= 2 else None
    if len(lines) < 2:
        return None
    first = lines[0]
    delim = max([',', ';', '\t', '|'], key=first.count)
    if first.count(delim) < 1 or sum(ln.count(delim) >= 1 for ln in lines[1:]) < len(lines[1:]) * 0.8:
        return None
    return list(csv.reader(io.StringIO('\n'.join(lines)), delimiter=delim))


def scan_text(text: str, name: str = 'sample', fictional: set[str] | None = None, today: dt.date | None = None) -> list[Finding]:
    strict = not fictional  # a fictional list means we are checking our own generator's output
    fictional = set(fictional or ()) | SCRUB_NAMES
    today = today or dt.date.today()
    text = normalize(text)
    s = text.lstrip()
    found: list[Finding] = []
    parsed = False
    if s[:1] in '{[':
        docs = []
        try:
            docs = [json.loads(s)]
        except ValueError:
            try:
                docs = [json.loads(ln) for ln in s.splitlines() if ln.strip()]  # JSON Lines
            except ValueError:
                docs = []
        for n, doc in enumerate(docs):
            for where, rec, line in _records_json(doc, '$' if len(docs) == 1 else f'line {n + 1} $'):
                if rec is not None:
                    found += scan_record(rec, f'{name} {where}', fictional, today, strict)
                else:
                    found += scan_text_line(line, f'{name} {where}', fictional, today)
        parsed = bool(docs)
    elif s.startswith('<'):
        try:
            for where, rec in _records_xml(ET.fromstring(s)):
                found += scan_record(rec, f'{name} {where}', fictional, today, strict)
            parsed = True
        except ET.ParseError:
            pass
    if not parsed:
        rows = _table(text)
        if rows:
            head = [h.strip() for h in rows[0]]
            labelled = any(NAME_KEY.search(h) or DOB_KEY.search(h) or NI_KEY.search(h) or SORT_KEY.search(h) for h in head)
            if labelled:
                for n, r in enumerate(rows[1:], 2):
                    found += scan_record(dict(zip(head, r)), f'{name} row {n}', fictional, today, strict)
            else:  # no header we recognise: every row, the first included, is a line of values
                for n, r in enumerate(rows, 1):
                    rec = {f'__{i}': v for i, v in enumerate(r)}
                    if adult_dobs(' '.join(r), today):
                        rec['__dob'] = ' '.join(x for x in r if dates_in(x))
                    found += scan_record(rec, f'{name} row {n}', fictional, today, strict)
    # the safety net: every line of the text, whatever its shape, for identifiers and labelled birth dates
    for n, line in enumerate(text.splitlines(), 1):
        found += scan_text_line(line, f'{name} line {n}', fictional, today)
    uniq, seen = [], set()
    for f in found:
        if (f.rule, f.value) not in seen:
            seen.add((f.rule, f.value))
            uniq.append(f)
    return uniq


def scrub_text(text: str, findings: list[Finding]) -> str:
    """Replace every value found with a value from the safe ranges, longest first so parts don't clash."""
    subs = {'ni_number': 'QQ 00 00 00 {c}', 'iban': 'GB00 SCRB 0000 0000 0000 00', 'email': 'scrubbed{n}@example.com',
            'name_with_dob': 'Scrubbed Person', 'name_with_id': 'Scrubbed Person'}
    seen: dict[str, str] = {}
    for i, f in enumerate(sorted(findings, key=lambda f: -len(f.value))):
        if not f.value or f.value in seen:
            continue
        if f.rule == 'uk_bank':
            new = re.sub(r'\d', '0', f.value)
        elif f.rule == 'name_with_dob' and dates_in(f.value, compact=True):
            new = '1900-01-01'
        else:
            new = subs[f.rule].format(n=i, c='ABCD'[i % 4])
        seen[f.value] = new
    for old, new in seen.items():
        for v in sorted(variants(old), key=len, reverse=True):
            text = text.replace(v, html.escape(new) if v != old and '&' in v else new)
    return text


def gate(text: str, name: str = 'sample', fictional: set[str] | None = None) -> tuple[str, dict]:
    """What a model may read: the scrubbed text and a report that names rules and places, never values.
    ok is False when the scrubbed text still holds anything found (by value) or anything a new scan finds."""
    safe = normalize(text)
    found = scan_text(safe, name, fictional)
    if found:
        safe = scrub_text(safe, found)
    left = scan_text(safe, name, fictional)
    leftover = [f for f in found if f.value and any(v in safe for v in variants(f.value))]
    return safe, {'file': name, 'found': [f.public() for f in found], 'scrubbed': bool(found),
                  'ok': not left and not leftover, 'left_after_scrub': [f.public() for f in left + leftover]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('mode', choices=['check', 'scrub'])
    ap.add_argument('files', nargs='+')
    ap.add_argument('--out', help='scrub: output file (one input) or folder')
    ap.add_argument('--fictional', help='our own generator output only: file of declared fictional names, one per line')
    a = ap.parse_args(argv)
    fictional = set(Path(a.fictional).read_text().split()) if a.fictional else set()
    bad = 0
    for f in a.files:
        text = Path(f).read_text(encoding='utf-8-sig', errors='replace')
        if a.mode == 'check':
            found = scan_text(text, f, fictional)
            for x in found:
                print(f'REAL-LOOKING {x.rule:<14} {x.where}  ({x.hint})')
            bad += bool(found)
        else:
            safe, rep = gate(text, f, fictional)
            print(json.dumps(rep, indent=1))
            if not rep['ok']:
                print(f'NOT WRITTEN: {f} still holds real-looking values after scrubbing; do not pass it to a model', file=sys.stderr)
                bad += 1
                continue
            out = Path(a.out) if a.out else Path(f + '.scrubbed')
            if a.out and len(a.files) > 1:
                out.mkdir(parents=True, exist_ok=True)
                out = out / Path(f).name
            out.write_text(safe, encoding='utf-8')
    if a.mode == 'check' and not bad:
        print(f'no real-looking people in {len(a.files)} file(s)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
