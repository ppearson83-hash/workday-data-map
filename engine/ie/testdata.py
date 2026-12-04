"""Synthetic Workday report rows (never tenant data). Values are Workday-shaped (ISO dates, descriptors)
and include the edge cases that break supplier files: apostrophes, commas, quotes, over-long text,
blank optionals, unmapped reference values and a leaver.

Safe ranges (SEC-022, security/pii/README.md): every value is one no real person can hold, or comes from the
fixed vocabulary below, and the output is seeded (seed 7) so CI can rebuild and compare it.
- National Insurance numbers start QQ, a prefix HMRC never issues (QQ 12 34 56 A).
- E-mail addresses are person0, person1, ... on example.com, the RFC 2606 reserved domain.
- Phone numbers are 07700 900xxx (Ofcom's drama range).
- Names come only from FIRST, MIDDLE and LAST, exported as FICTIONAL_NAMES; the PII gate's --fictional check of our own
  files uses that set. Dates of birth have no safe range, so they are only allowed next to these names.
- Tests elsewhere in engine/ that invent people use these names too."""
import hashlib, json, random
from xml.sax.saxutils import escape, quoteattr

FIRST = ["Aisha", "Tom", "Siobhán", "Raj", "Emma", "Kwame", "Zoë", "Liam"]
LAST = ["O'Neill", "Patel", "Smith-Jones", "Nowak", "MacDonald", "Okafor", "Brown", "Ng"]
STREET = ["1 High Street", "Flat 2, 10 Mill Lane", 'The "Old" Rectory', "45 Station Road"]
TOWN = ["Leeds", "Belfast", "Cardiff", "Glasgow", "Bristol"]
MIDDLE = ["Jane"]
FICTIONAL_NAMES = frozenset(FIRST + MIDDLE + LAST)   # SEC-022: the only person names our generated files may hold
SUPPLIER = ["Northwind Office Supplies Ltd", "O'Neill & Sons Haulage", "Café Zoë SARL", "Example Facilities GmbH"]
POST = ["LS1 4AP", "BT1 5GS", "CF10 1EP", "G1 1XQ", "BS1 4DJ"]


def guess(row, i, rnd, f=None):
    c, t = (row.get('concept') or '').lower(), row['type']
    maps = [o for o in row['transform'] if o['op'] == 'map']
    codes = [str(a['code']) for a in (f or {}).get('allowed') or [] if str(a['code'])]
    cond = (f or {}).get('required') == 'C'
    if codes and not maps:
        if cond:  # conditional coded fields only appear on the leaver row
            return codes[0] if i == 2 else ''
        return codes[i % len(codes)] if i != 1 or (f or {}).get('required') == 'M' else ''
    if maps:
        keys = [k for k, v in maps[0]['values'].items() if k != v] or list(maps[0]['values'])
        return 'Not Known Value' if i == 3 else keys[i % len(keys)]   # row 3 tests the map's else branch
    if c == 'worker.workday_id' or row['source'].get('column') == 'workday_id':
        h = hashlib.md5(f'synthetic worker {i}'.encode()).hexdigest()   # written as a dashed uuid, never in a real WID's 32-hex shape
        return f'{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}'
    if 'user_name' in c: return f"person{i}@example.com"
    if 'full_name' in c: return f"{FIRST[i % len(FIRST)]} {LAST[i % len(LAST)]}"
    if 'cost_center' in c: return ['CC100 Finance', 'CC200 People', 'CC300 Delivery'][i % 3]
    if 'department' in c or 'supervisory' in c: return ['Finance', 'People Team', 'Delivery'][i % 3]
    if 'manager' in c: return f"E{10001 + i % 2}"
    if 'job_title' in c or 'business_title' in c: return ['Analyst', 'Payroll Manager', 'Consultant'][i % 3]
    if 'first_name' in c or 'forename' in c: return FIRST[i % len(FIRST)]
    if 'middle' in c: return '' if i % 2 else MIDDLE[0]
    if 'last_name' in c or 'surname' in c: return LAST[i % len(LAST)]
    if 'title' in c and 'job' not in c: return ['Mr', 'Ms', 'Dr', 'Mx'][i % 4]
    # INT-011: plainly synthetic bank details (sort codes 00-99-xx are not issued to any bank; masked in committed output)
    ik = row['alias'].lower() if row['source'].get('kind') == 'input' else ''   # FIN-012: a key of the payment run hand-off
    # FIN-012: IBANs with check digits 00 (never valid: real check digits run 02 to 98) and a ZZZZ bank code; masked
    if 'iban' in c + ik: return f"GB00ZZZZ{99990000 + i * 101:08d}{'' if i % 2 else '00'}"
    if 'bic' in c + ik: return 'ZZZZGB00' if i % 3 else 'ZZZZGB00XXX'
    if 'end_to_end' in ik: return f"PRUN-SYN-{1 + i:04d}"
    if 'currency' in ik: return 'EUR'
    if 'creditor_name' in ik: return SUPPLIER[i % len(SUPPLIER)]
    if 'remittance' in ik: return f"INV-{4100 + i}" + ('; ' + '; '.join(f"INV-{5000 + k}" for k in range(30)) if i == 4 else '')
    if 'sort_code' in c: return f"00-99-{10 + i:02d}"
    if 'account_number' in c: return f"9999{1000 + i:04d}"
    if 'account_name' in c: return f"{FIRST[i % len(FIRST)]} {LAST[i % len(LAST)]}"
    if 'net_pay' in c: return f"{round(rnd.uniform(900, 4200), 2):.2f}" if i != 5 else '1234.5'
    if 'national_insurance' in c or 'nino' in c: return f"QQ {12 + i:02d} 34 56 {'ABCD'[i % 4]}"
    if 'date_of_birth' in c: return f"{1960 + i * 5}-0{1 + i % 9}-1{i % 9}"
    if any(k in c for k in ('termination', 'leav', 'opt_out', 'exit', 'deferral', 'postponement')): return '2026-11-15' if i == 2 else ''
    if 'hire' in c or 'start' in c or 'enrol' in c: return f"20{10 + i}-0{1 + i % 9}-01"
    if 'period_end' in c: return '2026-11-30'
    if 'pay_date' in c: return '2026-11-28'
    if 'address.line1' in c: return STREET[i % len(STREET)]
    if 'address.line2' in c: return '' if i % 2 else 'Northside'
    if 'address.line3' in c or 'city' in c or 'town' in c: return TOWN[i % len(TOWN)]
    if 'address.line4' in c or 'county' in c or 'region' in c: return 'West Yorkshire' if i % 2 == 0 else ''
    if 'postcode' in c or 'postal' in c: return POST[i % len(POST)]
    if 'country' in c: return 'United Kingdom'
    if 'email' in c: return f"person{i}@example.com"
    if 'phone' in c: return f"07700 900{100 + i}"
    if 'employee_id' in c or 'worker_id' in c or c.endswith('.id'): return f"E{10021 + i}"
    if t in ('date', 'datetime'): return f"2026-11-0{1 + i % 9}"
    if 'annual_salary' in c: return f"{round(rnd.uniform(18000, 95000), 2):.2f}"
    if t == 'decimal': return f"{round(rnd.uniform(50, 4000), 2):.2f}"
    if t == 'integer': return str(rnd.randint(1, 40))
    if t == 'boolean': return ['true', 'false'][i % 2]
    v = f"Sample {row['name']} {i}"
    return v + ' with deliberately long padding text to exceed limits' if i == 4 else v


def generate(mapping, n=6, seed=7, spec=None):
    rnd = random.Random(seed)
    fs = {(r['id'], f['id']): f for r in (spec or {}).get('records', []) for f in r['fields']}
    rows = [r for r in mapping['fields'] if r['source']['kind'] in ('workday', 'input')]
    entries = []
    for i in range(n):
        e = {}
        for r in rows:
            f = fs.get((r['record'], r['field_id'])) or {}
            v = guess(r, i, rnd, f)
            if v == '' and r['source'].get('calculated_field') and f.get('required') == 'M':
                v = TOWN[i % len(TOWN)]  # a calculated field with a fallback never returns blank
            e[r['alias']] = v
        entries.append(e)
    return entries, {r['alias']: r['source'].get('reference', False) for r in rows}


def to_json(entries):
    return json.dumps({'Report_Entry': entries}, indent=2, ensure_ascii=False)


def to_xml(entries, refs, report_name):
    L = ['<?xml version="1.0" encoding="UTF-8"?>', f'<wd:Report_Data xmlns:wd="urn:com.workday.report/{report_name}">']
    for e in entries:
        L.append('  <wd:Report_Entry>')
        for k, v in e.items():
            if v == '':
                continue  # RaaS omits empty fields entirely
            if refs.get(k):
                L.append(f'    <wd:{k} wd:Descriptor={quoteattr(v)}><wd:ID wd:type="WID">{hashlib.md5(v.encode()).hexdigest()}</wd:ID></wd:{k}>')
            else:
                L.append(f'    <wd:{k}>{escape(v)}</wd:{k}>')
        L.append('  </wd:Report_Entry>')
    L.append('</wd:Report_Data>')
    return '\n'.join(L) + '\n'
