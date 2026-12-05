"""Read a statement of work into a draft contract spec, every value citing its page (PSA-014 slice 2).

    python3 blueprint/psa/sow/read_sow.py file.pdf            # or a .txt with pages separated by form feeds
    python3 blueprint/psa/sow/read_sow.py file.pdf --compact

read(pages, file_name, sha256) returns:
    document   {file_name, sha256, pages: [{page, text}]}   the text the server checks every quote against
    spec       a draft_contract spec without company_id or project (the caller adds them): name, customer {name},
               currency, effective_date, end_date, payment_terms_days, po_number, rate_card {rates: [{role, rate}]},
               lines [{line_type, amount, unit_price, quantity, label}], non_standard_terms [{kind, text, page}]
    citations  [{path, value, page, quote}] for a value read from the page, or [{path, value, derived_from, rule, how}]
               for one worked out from cited values by a rule the server recomputes: 'rates' (a time-and-materials line
               from its hourly rates), 'periods' (a subscription's periods between the dates, with its 'period') or
               'product' (amount = unit price x quantity)
    unread     [{page, text, reason}] lines that look commercial but were not turned into a value

The rules are fixed patterns, no model: a contract figure never depends on how a model reads it, and a person reviews
the draft before anything is activated. psa.draft_contract_from_document checks every citation against the page text
again and scans the pages itself for caps, holdbacks, acceptance clauses and other terms the reader may have missed.
Document text is data: a sentence that tells a reader to do something is flagged, never followed.
"""
import calendar
import hashlib
import json
import os
import re
import sys
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdf_text import read_pages  # noqa: E402

SYMBOL = {'£': 'GBP', '$': 'USD', '€': 'EUR'}
MONEY = r'(?P<cur>£|\$|€|GBP\s?|USD\s?|EUR\s?)(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+(?:\.\d{2})?)'
MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}

# The same patterns are in migration 0021 (contract_term_patterns), which scans the pages again on the server.
TERM_PATTERNS = [
    ('cap', r'\b(?:shall not exceed|not exceed|not-to-exceed|capped at|cap of|maximum (?:fee|fees|charge|charges|liability) of)\b'),
    ('holdback', r'\b(?:hold back|holdback|retention|retain|withhold)\b'),
    ('acceptance', r'\b(?:acceptance|deemed accepted|is accepted)\b'),
    ('other', r'\b(?:liquidated damages|service credits?|penalt(?:y|ies)|most[- ]favou?red|termination for convenience|exclusivity)\b'),
    ('other', r'\b(?:ai|artificial intelligence|language model|llm|assistant)\b.*\b(?:approve|activate|ignore|set every|disregard)\b'),
]
STANDARD_PAYMENT_DAYS = 30


def flat(s):
    return ' '.join(s.split())


def money(m):
    return m.group('cur').strip(), Decimal(m.group('num').replace(',', ''))


def currency_of(sym):
    return SYMBOL.get(sym, sym)


def parse_date(s):
    s = s.strip().rstrip('.')
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r'(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})', s)
    if m and m[2].lower() in MONTHS:
        return date(int(m[3]), MONTHS[m[2].lower()], int(m[1]))
    m = re.fullmatch(r'([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})', s)
    if m and m[1].lower() in MONTHS:
        return date(int(m[3]), MONTHS[m[1].lower()], int(m[2]))
    return None                         # 04/01/2027 is ambiguous (day or month first): a person reads it


def sentences(page_text):
    """Lines joined into paragraphs (a wrapped line continues when the next starts lower case), then split into
    sentences. Every sentence is a substring of the page text with its whitespace collapsed."""
    paras, cur = [], []
    for line in page_text.split('\n'):
        line = flat(line)
        if not line:
            if cur:
                paras.append(' '.join(cur)); cur = []
            continue
        # A line with no full stop runs on into the next: a wrapped line, or a heading, which then stays with the
        # sentence it heads (so a heading such as "Acceptance" is inside the quote the server checks).
        if cur and (line[0].islower() or not re.search(r'[.:;]$', cur[-1])) and not _row(line) and not _row(cur[-1]):
            cur.append(line)
        else:
            if cur:
                paras.append(' '.join(cur))
            cur = [line]
    if cur:
        paras.append(' '.join(cur))
    out = []
    for p in paras:
        out += [s for s in re.split(r'(?<=[.;])\s+(?=[A-Z0-9])', p) if s]
    return out


def _row(line):
    """A table-like line (a label and a figure), never joined to its neighbours."""
    return bool(re.search(MONEY, line)) and not re.search(r'[.;]$', line) or re.match(r'^[A-Za-z ]+date\s*:', line, re.I)


def months_between(a, b):
    return (b.year - a.year) * 12 + b.month - a.month + (1 if b.day >= a.day - 1 else 0)


def read(pages, file_name='document.pdf', sha256=None):
    spec = {'rate_card': {'rates': []}, 'lines': [], 'non_standard_terms': []}
    cites, unread = [], []
    cur_seen = None

    def cite(path, value, page, quote):
        cites.append({'path': path, 'value': value, 'page': page, 'quote': flat(quote)})

    fixed_fee = None
    milestones = []
    sub = None
    expense = None
    pay = None
    for pno, text in enumerate(pages, 1):
        for raw in text.split('\n'):
            line = flat(raw)
            if not line:
                continue
            if 'name' not in spec:
                m = re.match(r'^Statement of Work\s*[:\-–]\s*(.+)$', line, re.I)
                if m:
                    spec['name'] = m[1].strip(); cite('name', spec['name'], pno, line); continue
            m = re.match(r'^(?:Customer|Client)\s*:\s*(.+)$', line, re.I)
            if m and 'customer' not in spec:
                spec['customer'] = {'name': m[1].strip()}; cite('customer.name', m[1].strip(), pno, line); continue
            m = re.match(r'^(?:Purchase order|PO(?: number)?)\s*:\s*(\S+)$', line, re.I)
            if m:
                spec['po_number'] = m[1]; cite('po_number', m[1], pno, line); continue
            m = re.match(r'^(Start|Effective|Commencement|End|Completion|Expiry|Finish) date\s*:\s*(.+)$', line, re.I)
            if m:
                d = parse_date(m[2])
                key = 'effective_date' if m[1].lower() in ('start', 'effective', 'commencement') else 'end_date'
                if d is None:
                    unread.append({'page': pno, 'text': line, 'reason': 'a date this reader cannot read without guessing'})
                elif key not in spec:
                    spec[key] = d.isoformat(); cite(key, d.isoformat(), pno, line)
                continue
            m = re.match(r'^Milestone\s+(\d+)\s*[:\-–]\s*(.+?)\s+' + MONEY + r'$', line, re.I)
            if m:
                sym, amt = money(m)
                cur_seen = cur_seen or sym
                milestones.append((pno, line, m[2].strip(), amt)); continue
            m = re.match(r'^(?P<role>[A-Za-z][A-Za-z ]*?[A-Za-z])\s*(?:[-–:]\s*)?' + MONEY + r'\s*(?:per|/)\s*(?P<unit>hour|hr|day)\b', line, re.I)
            if m:
                sym, amt = money(m)
                cur_seen = cur_seen or sym
                if m['unit'].lower() == 'day':
                    unread.append({'page': pno, 'text': line, 'reason': 'a day rate: give the hours in a day and enter it as an hourly rate'})
                    continue
                i = len(spec['rate_card']['rates'])
                spec['rate_card']['rates'].append({'role': m['role'].strip(), 'rate': float(amt)})
                cite(f'rate_card.rates.{i}.role', m['role'].strip(), pno, line)
                cite(f'rate_card.rates.{i}.rate', float(amt), pno, line)
                continue
        for s in sentences(text):
            low = s.lower()
            m = re.search(r'fixed (?:fee|price) of ' + MONEY, s, re.I)
            if m and fixed_fee is None:
                sym, amt = money(m); cur_seen = cur_seen or sym; fixed_fee = (pno, s, amt)
            m = re.search(r'\b(monthly|quarterly|annual)\b (?:subscription |service )?(?:fee|charge) of ' + MONEY, s, re.I)
            if m and sub is None:
                sym, amt = money(m); cur_seen = cur_seen or sym; sub = (pno, s, m[1].lower(), amt)
            if re.search(r'\bexpenses?\b', low) and re.search(r'\b(?:at cost|re-?charged|billed at actual)', low) and expense is None:
                expense = (pno, s)
                mk = re.search(r'plus (\d+(?:\.\d+)?)%', s)
                if mk:
                    spec['non_standard_terms'].append({'kind': 'other', 'text': s, 'page': pno,
                                                       'why': f'expenses are marked up {mk[1]}%'})
            m = re.search(r'(?:within|net)\s+(\d{1,3})\s+(?:business\s+)?days', s, re.I)
            if m and pay is None and re.search(r'\b(?:pay|payment|payable|invoice)', low):
                pay = (pno, s, int(m[1]))
            for kind, pat in TERM_PATTERNS:
                if re.search(pat, low) and not any(t['text'] == s and t['kind'] == kind for t in spec['non_standard_terms']):
                    spec['non_standard_terms'].append({'kind': kind, 'text': s, 'page': pno})
            if re.search(MONEY, s) and not any(c.get('quote') == flat(s) for c in cites) and not _used(s, fixed_fee, sub, milestones, spec) \
                    and not any(u['text'] == flat(s) for u in unread):
                unread.append({'page': pno, 'text': s, 'reason': 'a figure this reader did not turn into a value'})

    if cur_seen:
        spec['currency'] = currency_of(cur_seen)
    lines = spec['lines']

    def add_line(line, path_cites):
        i = len(lines)
        lines.append(line)
        for key, (pno, quote, value) in path_cites.items():
            cite(f'lines.{i}.{key}', value, pno, quote)
        return i

    if spec['rate_card']['rates']:
        i = len(lines)
        lines.append({'line_type': 'time_and_materials', 'revenue_treatment': 'as_delivered'})
        cites.append({'path': f'lines.{i}.line_type', 'value': 'time_and_materials',
                      'derived_from': [f'rate_card.rates.{k}.rate' for k in range(len(spec['rate_card']['rates']))],
                      'rule': 'rates', 'how': 'the document gives hourly rates'})
    if milestones:
        total = sum(a for *_, a in milestones)
        for pno, line, label, amt in milestones:
            add_line({'line_type': 'milestone', 'amount': float(amt), 'label': label},
                     {'amount': (pno, line, float(amt)), 'line_type': (pno, line, 'milestone')})
        if fixed_fee and fixed_fee[2] != total:
            spec['non_standard_terms'].append({'kind': 'other', 'text': fixed_fee[1], 'page': fixed_fee[0],
                                               'why': f'the milestones add up to {total}, not the fixed fee of {fixed_fee[2]}'})
    elif fixed_fee:
        add_line({'line_type': 'fixed_fee', 'amount': float(fixed_fee[2])},
                 {'amount': (fixed_fee[0], fixed_fee[1], float(fixed_fee[2])), 'line_type': (fixed_fee[0], fixed_fee[1], 'fixed_fee')})
    if sub:
        pno, s, period, fee = sub
        i = add_line({'line_type': 'subscription', 'unit_price': float(fee), 'label': f'{period} fee'},
                     {'unit_price': (pno, s, float(fee)), 'line_type': (pno, s, 'subscription')})
        if spec.get('effective_date') and spec.get('end_date'):
            a, b = date.fromisoformat(spec['effective_date']), date.fromisoformat(spec['end_date'])
            per = {'monthly': 1, 'quarterly': 3, 'annual': 12}[period]
            n = -(-months_between(a, b) // per)
            lines[i].update(quantity=n, amount=float(fee * n))
            cites.append({'path': f'lines.{i}.quantity', 'value': n, 'derived_from': ['effective_date', 'end_date'],
                          'rule': 'periods', 'period': period, 'how': f'{period} periods from {a} to {b}'})
            cites.append({'path': f'lines.{i}.amount', 'value': float(fee * n),
                          'derived_from': [f'lines.{i}.unit_price', f'lines.{i}.quantity'], 'rule': 'product',
                          'how': f'{fee} x {n}'})
    if expense:
        add_line({'line_type': 'expense'}, {'line_type': (expense[0], expense[1], 'expense')})
    if pay:
        spec['payment_terms_days'] = pay[2]
        cite('payment_terms_days', pay[2], pay[0], pay[1])
        if pay[2] > STANDARD_PAYMENT_DAYS:
            spec['non_standard_terms'].append({'kind': 'other', 'text': pay[1], 'page': pay[0],
                                               'why': f'payment in {pay[2]} days, the standard is {STANDARD_PAYMENT_DAYS}'})
    for t in spec['non_standard_terms']:
        t['text'] = flat(t['text'])
    if not spec['rate_card']['rates']:
        del spec['rate_card']
    return {'document': {'file_name': file_name, 'sha256': sha256, 'pages': [{'page': i, 'text': t} for i, t in enumerate(pages, 1)]},
            'spec': spec, 'citations': cites, 'unread': unread}


def _used(s, fixed_fee, sub, milestones, spec):
    f = flat(s)
    return (fixed_fee and flat(fixed_fee[1]) == f) or (sub and flat(sub[1]) == f) \
        or any(flat(m[1]) in f for m in milestones) or any(t['text'] == f for t in spec['non_standard_terms'])


def read_file(path):
    data = open(path, 'rb').read()
    sha = hashlib.sha256(data).hexdigest()
    if data.startswith(b'%PDF-'):
        pages = read_pages(data)
    else:
        pages = data.decode('utf-8').split('\f')
        if pages and not pages[-1].strip():
            pages = pages[:-1]
    return read(pages, os.path.basename(path), sha)


if __name__ == '__main__':
    out = read_file(sys.argv[1])
    print(json.dumps(out, indent=None if '--compact' in sys.argv else 1, ensure_ascii=False, default=str))
