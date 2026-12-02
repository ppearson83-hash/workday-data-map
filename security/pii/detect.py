"""SEC-022: keep real people out of sample files before a model reads them.

A supplier asked for a sample file often sends last month's real file. Run this on any sample before an agent or
model reads it (the integration engine's ingest step, see security/pii/README.md):

    python security/pii/detect.py check  SAMPLE            # exit 1 if it holds real-looking people
    python security/pii/detect.py scrub  SAMPLE --out SAFE  # write a scrubbed copy and print the report

What counts as real-looking (each rule skips the ranges that cannot belong to a real person, listed in SAFE_RANGES):
- ni_number:     a UK National Insurance number with a prefix HMRC can issue
- iban:          an IBAN whose check digits are valid (mod 97)
- uk_bank:       a sort code next to an 8-digit account number
- email:         an e-mail address outside the reserved example and test domains
- name_with_dob: a record that has both a person's name and a date of birth 16 to 100 years ago, unless the name
                 comes from the generator's declared list of fictional names

Reports never contain the values found, only the rule, where, and a masked hint, so the report itself is safe to log.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

SAFE_RANGES = {
    'ni_number': 'first letter D, F, I, Q, U or V, second letter D, F, I, O, Q, U or V, or the prefixes BG, GB, KN, NK, NT, TN, ZZ: '
                 'HMRC never issues these (QQ 12 34 56 A is the usual example)',
    'email': 'domains reserved by RFC 2606 and RFC 6761: example.com, example.org, example.net, *.example, *.test, *.invalid, *.localhost',
    'iban': 'IBANs whose check digits fail mod 97, and the published documentation examples in DOC_IBANS',
    'uk_bank': 'sort codes 00-00-00 to 00-99-99 (not issued to any bank)',
    'phone': 'UK drama numbers 07700 900000 to 07700 900999 (Ofcom) - not checked, listed for generators',
    'name_with_dob': 'names from the generator\'s declared fictional list (engine/ie/testdata.py FIRST and LAST)',
}
SCRUB_NAMES = {'Scrubbed', 'Person'}  # the words scrub_text() puts in place of a name
DOC_IBANS = {'GB82WEST12345698765432', 'GB29NWBK60161331926819', 'DE89370400440532013000'}

NI_RE = re.compile(r'\b([A-Z]{2})\s?(\d{2})\s?(\d{2})\s?(\d{2})\s?([A-D])\b')
NI_BAD_FIRST, NI_BAD_SECOND = set('DFIQUV'), set('DFIOQUV')
NI_BAD_PREFIX = {'BG', 'GB', 'KN', 'NK', 'NT', 'TN', 'ZZ'}
IBAN_RE = re.compile(r'\b([A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,3})?)\b')
SORT_RE = re.compile(r'(?<![\d-])(\d{2})-(\d{2})-(\d{2})(?![\d-])')
ACCOUNT_RE = re.compile(r'(?<!\d)\d{8}(?!\d)')
EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})')
SAFE_EMAIL = re.compile(r'(?i)^(?:example\.(?:com|org|net)|(?:[a-z0-9-]+\.)*example|(?:[a-z0-9-]+\.)*(?:test|invalid|localhost))$')
NAME_KEY = re.compile(r'(?i)(?:^|[_.\s-])(?:first|last|full|given|family|middle|legal|preferred|fore|sur)_?name\d*$|^(?:forename|surname)\d*$|^name$')
DOB_KEY = re.compile(r'(?i)birth|(?:^|[_.\s-])dob$')
DATE_RE = re.compile(r'\b(\d{4})-(\d{2})-(\d{2})\b|\b(\d{2})[/.](\d{2})[/.](\d{4})\b')
TEXT_DOB = re.compile(r'(?i)\b(?:dob|d\.o\.b\.?|date of birth|born)\b')
TEXT_NAME = re.compile(r"\b([A-Z][a-z]+(?:['-][A-Z]?[a-z]+)?)\s+([A-Z][a-z]+(?:['-][A-Z]?[a-z]+)?)\b")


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


def ni_real(prefix: str) -> bool:
    return not (prefix[0] in NI_BAD_FIRST or prefix[1] in NI_BAD_SECOND or prefix in NI_BAD_PREFIX)


def iban_valid(raw: str) -> bool:
    s = raw.replace(' ', '')
    if not 15 <= len(s) <= 34 or s in DOC_IBANS:
        return False
    n = ''.join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(n) % 97 == 1


def plausible_dob(text: str, today: dt.date) -> bool:
    for m in DATE_RE.finditer(text or ''):
        y, mo, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(6), m.group(5), m.group(4))
        try:
            born = dt.date(int(y), int(mo), int(d))
        except ValueError:
            continue
        if 16 <= (today - born).days / 365.25 <= 100:
            return True
    return False


def scan_value(v: str, where: str) -> list[Finding]:
    out = []
    for m in NI_RE.finditer(v):
        if ni_real(m.group(1)):
            out.append(Finding('ni_number', where, mask(m.group(0)), m.group(0)))
    for m in IBAN_RE.finditer(v):
        if iban_valid(m.group(1)):
            out.append(Finding('iban', where, mask(m.group(1)), m.group(1)))
    for m in EMAIL_RE.finditer(v):
        if not SAFE_EMAIL.match(m.group(1)):
            out.append(Finding('email', where, mask(m.group(0)), m.group(0)))
    sorts = [m for m in SORT_RE.finditer(v) if m.group(1) != '00']
    if sorts and ACCOUNT_RE.search(v):
        for m in sorts:
            out.append(Finding('uk_bank', where, mask(m.group(0)), m.group(0)))
        for m in ACCOUNT_RE.finditer(v):
            out.append(Finding('uk_bank', where, mask(m.group(0)), m.group(0)))
    return out


def scan_record(rec: dict, where: str, fictional: set[str], today: dt.date) -> list[Finding]:
    """One record (a CSV row, a JSON object, an XML element with children) as key -> text."""
    out = []
    for k, v in rec.items():
        out += scan_value(str(v), f'{where} [{k}]')
    # sort code and account number in separate fields of the same record
    sort_f = [(k, str(v)) for k, v in rec.items() if re.search(r'(?i)sort', k) and SORT_RE.fullmatch(str(v).strip() or '-') and not str(v).startswith('00')]
    acct_f = [(k, str(v)) for k, v in rec.items() if re.search(r'(?i)account', k) and ACCOUNT_RE.fullmatch(str(v).strip() or 'x')]
    if sort_f and acct_f:
        out += [Finding('uk_bank', f'{where} [{k}]', mask(v), v.strip()) for k, v in sort_f + acct_f]
    names = [(k, str(v).strip()) for k, v in rec.items() if NAME_KEY.search(k) and str(v).strip()]
    dobs = [(k, str(v).strip()) for k, v in rec.items() if DOB_KEY.search(k) and plausible_dob(str(v), today)]
    real = [(k, v) for k, v in names if not all(w in fictional for w in re.split(r'[\s]+', v))]
    if real and dobs:
        out += [Finding('name_with_dob', f'{where} [{k}]', mask(v), v) for k, v in real + dobs]
    return out


def scan_text_line(line: str, where: str, fictional: set[str], today: dt.date) -> list[Finding]:
    out = scan_value(line, where)
    if TEXT_DOB.search(line) and plausible_dob(line, today):
        names = [m.group(0) for m in TEXT_NAME.finditer(line)
                 if not {m.group(1), m.group(2)} <= fictional and m.group(1).lower() not in {'date', 'born'}]
        if names:
            dates = [m.group(0) for m in DATE_RE.finditer(line) if plausible_dob(m.group(0), today)]
            out += [Finding('name_with_dob', where, mask(v), v) for v in names + dates]
    return out


def _records_json(o, path='$'):
    if isinstance(o, dict):
        flat = {k: v for k, v in o.items() if not isinstance(v, (dict, list))}
        if flat:
            yield path, flat
        for k, v in o.items():
            if isinstance(v, (dict, list)):
                yield from _records_json(v, f'{path}.{k}')
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _records_json(v, f'{path}[{i}]')


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _records_xml(root):
    for i, el in enumerate(root.iter()):
        kids = list(el)
        if kids:
            rec = {}
            for c in kids:
                rec[_local(c.tag)] = (c.text or '').strip() or c.attrib.get('{urn:com.workday/bsvc}Descriptor', '') or \
                    next((v for k, v in c.attrib.items() if _local(k) == 'Descriptor'), '')
                for k, v in c.attrib.items():
                    rec[f'{_local(c.tag)}@{_local(k)}'] = v
            yield f'<{_local(el.tag)}> #{i}', rec


def scan_text(text: str, name: str = 'sample', fictional: set[str] | None = None, today: dt.date | None = None) -> list[Finding]:
    fictional = set(fictional or ()) | SCRUB_NAMES
    today = today or dt.date.today()
    s = text.lstrip()
    found: list[Finding] = []
    if s.startswith('{') or s.startswith('['):
        try:
            for where, rec in _records_json(json.loads(text)):
                found += scan_record(rec, f'{name} {where}', fictional, today)
            return found
        except ValueError:
            pass
    if s.startswith('<'):
        try:
            for where, rec in _records_xml(ET.fromstring(text)):
                found += scan_record(rec, f'{name} {where}', fictional, today)
            return found
        except ET.ParseError:
            pass
    first = s.split('\n', 1)[0]
    if first.count(',') >= 2 or first.count('\t') >= 2 or first.count('|') >= 2:
        delim = max([',', '\t', '|'], key=first.count)
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        if len(rows) > 1 and any(NAME_KEY.search(h.strip()) or DOB_KEY.search(h.strip()) for h in rows[0]):
            head = rows[0]
            for n, r in enumerate(rows[1:], 2):
                found += scan_record(dict(zip(head, r)), f'{name} line {n}', fictional, today)
            return found
    for n, line in enumerate(text.splitlines(), 1):
        found += scan_text_line(line, f'{name} line {n}', fictional, today)
    return found


def scrub_text(text: str, findings: list[Finding]) -> str:
    """Replace every value found with a value from the safe ranges. Longest values first so parts don't clash."""
    subs = {'ni_number': 'QQ 00 00 00 {c}', 'iban': 'GB00 SCRB 0000 0000 0000 00', 'uk_bank': '00-00-00',
            'email': 'scrubbed{n}@example.com', 'name_with_dob': 'Scrubbed Person {n}'}
    seen: dict[str, str] = {}
    for i, f in enumerate(sorted(findings, key=lambda f: -len(f.value))):
        if not f.value or f.value in seen:
            continue
        new = subs[f.rule].format(n=i, c='ABCD'[i % 4])
        if f.rule == 'uk_bank' and ACCOUNT_RE.fullmatch(f.value):
            new = '00000000'
        if f.rule == 'name_with_dob' and DATE_RE.fullmatch(f.value):
            new = '1900-01-01'
        seen[f.value] = new
    for old, new in seen.items():
        text = text.replace(old, new)
    return text


def gate(text: str, name: str = 'sample', fictional: set[str] | None = None) -> tuple[str, dict]:
    """What a model may read: the scrubbed text and a report that names rules and places, never values.
    A scrubbed text is scanned again; anything left (a value split across lines, say) makes ok False."""
    found = scan_text(text, name, fictional)
    safe = scrub_text(text, found) if found else text
    left = scan_text(safe, name, fictional)
    return safe, {'file': name, 'found': [f.public() for f in found], 'scrubbed': bool(found),
                  'ok': not left, 'left_after_scrub': [f.public() for f in left]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('mode', choices=['check', 'scrub'])
    ap.add_argument('files', nargs='+')
    ap.add_argument('--out', help='scrub: output file (one input) or folder')
    ap.add_argument('--fictional', help='file of declared fictional names, one per line')
    a = ap.parse_args(argv)
    fictional = set(Path(a.fictional).read_text().split()) if a.fictional else set()
    bad = 0
    for f in a.files:
        text = Path(f).read_text(encoding='utf-8', errors='replace')
        if a.mode == 'check':
            found = scan_text(text, f, fictional)
            for x in found:
                print(f'REAL-LOOKING {x.rule:<14} {x.where}  ({x.hint})')
            bad += bool(found)
        else:
            safe, rep = gate(text, f, fictional)
            out = Path(a.out) if a.out else Path(f + '.scrubbed')
            if a.out and len(a.files) > 1:
                out.mkdir(parents=True, exist_ok=True)
                out = out / Path(f).name
            out.write_text(safe, encoding='utf-8')
            print(json.dumps(rep, indent=1))
            bad += not rep['ok']
    if a.mode == 'check' and not bad:
        print(f'no real-looking people in {len(a.files)} file(s)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
