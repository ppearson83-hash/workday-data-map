"""INT-014: who receives which personal fields, for HR and for staff.

From the same resolved mapping as the FDD, each build writes beside FDD.md:
  out/DISCLOSURE.md     disclosure record: recipient, purpose, frequency, each personal field with its sensitivity
                        class and special-category flag, the fields left blank, retention at the recipient
  out/STAFF_SHEET.md    one page in plain language for employees: no system object names or field codes
  out/disclosure.json   the same record, machine-readable; the register is built from these
and refreshes REGISTER.md and register.csv in the folder above (supplier by field, across every built integration).

A "personal field" is a field whose value comes from the worker's record in Workday (source kind workday). Its class
is the one the security design gave it (SEC-023, from security/sensitivity/domain_classes.csv, the source shared with
the security area). A field with no class is shown as unclassified, never left out.
Plain wording comes from decisions.yaml:
  disclosure:
    purpose_plain: "Your pension provider needs ... to ..."     (falls back to the spec's business_purpose)
    retention: "Kept by the provider for ... after you leave"   (shown as not recorded until agreed)
"""
import csv, glob, io, json, os, re
import yaml

CLASS_PLAIN = {
    'public': 'Name and basic details', 'internal': 'Work admin details', 'employment': 'Job and employment details',
    'contact': 'Contact details', 'compensation': 'Pay and pension details', 'bank': 'Bank details',
    'gov_id': 'Government ID numbers', 'statutory': 'Legal and statutory details',
    'special_category': 'Sensitive personal details', None: 'Unclassified',
}
SPECIAL = {'special_category'}
def esc(v):
    """A value inside a markdown table cell."""
    return str(v if v is not None else '').replace('|', '/').replace('\n', ' ')


NOT_RECORDED = 'Not recorded yet: agree it in the data processing terms with the recipient'


def plain_label(row, concepts):
    lab = (concepts.get(row.get('concept')) or {}).get('label') if row.get('concept') else None
    if not lab:
        base = re.sub(r'^.*[:.]', '', row['name']).replace('_', ' ')
        words = re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', base).split()
        words = [w if w.isupper() and len(w) > 1 else w.lower() for w in words]
        lab = ' '.join(words)
        lab = lab[:1].upper() + lab[1:]
    return lab.replace(' / ', ' or ').strip()


def record(spec, mapping, decisions, concepts):
    d = (decisions or {}).get('disclosure') or {}
    personal, blank = [], []
    for r in mapping['fields']:
        kind = r['source'].get('kind')
        if kind in ('workday', 'input'):
            personal.append({'record': r['record'], 'field_id': r['field_id'], 'name': r['name'], 'label': plain_label(r, concepts),
                             'class': r.get('class'), 'special_category': r.get('class') in SPECIAL,
                             'required': r['required'], 'send_reason': r.get('send_reason')})
        elif kind in ('blank', 'unmapped'):
            blank.append({'record': r['record'], 'field_id': r['field_id'], 'name': r['name'], 'label': plain_label(r, concepts),
                          'required': r['required'], 'why': 'optional, no reason to send' if r['source'].get('minimised') else
                          'agreed blank' if kind == 'blank' else 'no source yet'})
    t = spec.get('transport') or {}
    return {'spec_id': spec['spec_id'], 'recipient': spec['supplier']['name'], 'purpose': (spec.get('business_purpose') or '').strip(),
            'purpose_plain': (d.get('purpose_plain') or spec.get('business_purpose') or '').strip(),
            'frequency': t.get('frequency'), 'delivery': t.get('method'),
            'retention': (d.get('retention') or '').strip() or None, 'personal_fields': personal, 'blank_fields': blank,
            'map_version': mapping['map']['map_version']}


def disclosure_md(rec):
    out = [f"# Disclosure record: {rec['recipient']}", '',
           '| | |', '|---|---|',
           f"| Recipient | {esc(rec['recipient'])} |",
           f"| Purpose | {esc(rec['purpose'])} |",
           f"| Frequency | {esc(rec['frequency'] or 'not stated')} |",
           f"| Delivery | {esc(rec['delivery'] or 'not stated')} |",
           f"| Retention at the recipient | {esc(rec['retention'] or '⚠ ' + NOT_RECORDED)} |",
           f"| Map version | `{rec['map_version']}` |", '',
           f"## Personal fields sent ({len(rec['personal_fields'])})", '',
           '| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |',
           '|---|---|---|---|---|---|']
    for f in rec['personal_fields']:
        out.append(f"| {esc(f['name'])} | {esc(f['label'])} | {f['class'] or 'unclassified'} | {'yes' if f['special_category'] else 'no'} | "
                   f"{f['required']} | {esc(f['send_reason'])} |")
    out += ['', f"## Fields left blank ({len(rec['blank_fields'])})", '']
    out += [f"- {f['name']} ({f['label']}): {f['why']}" for f in rec['blank_fields']] or ['- None']
    out += ['', 'Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.', '']
    return '\n'.join(out)


def staff_md(rec):
    groups = {}
    for f in rec['personal_fields']:
        groups.setdefault(f['class'], []).append(f['label'])
    order = [c for c in CLASS_PLAIN if c in groups] + [c for c in groups if c not in CLASS_PLAIN]
    out = [f"# What we share with {rec['recipient']}", '',
           f"**Why:** {rec['purpose_plain']}", '',
           f"**How often:** {rec['frequency'] or 'not stated'}.", '',
           f"**How long they keep it:** {rec['retention'] or 'still being agreed with them; ask HR'}.", '',
           '## What we send about you', '']
    for c in order:
        flag = ' (sensitive: handled with extra care)' if c in SPECIAL else ''
        out.append(f"- **{CLASS_PLAIN.get(c, str(c))}{flag}:** {', '.join(dict.fromkeys(groups[c]))}")
    out += ['', '## What we do not send', '',
            'They have a place for these, but we leave them empty:', '']
    sent = {f['label'] for f in rec['personal_fields']}      # a detail sent in one field is not "not sent" because a second slot is empty
    not_sent = list(dict.fromkeys(f['label'] for f in rec['blank_fields'] if f['label'] not in sent))
    out += [f"- {lab}" for lab in not_sent] or ['- Nothing: every field they accept is needed.']
    out += ['', '## If something is wrong', '',
            'The details come from your HR record. Check and correct them in the HR self-service app under your '
            'personal information. If you cannot change something yourself, ask HR; the next file sends the corrected value.', '']
    return '\n'.join(out)


def write(out_dir, rec):
    open(os.path.join(out_dir, 'disclosure.json'), 'w').write(json.dumps(rec, indent=2, ensure_ascii=False) + '\n')
    open(os.path.join(out_dir, 'DISCLOSURE.md'), 'w').write(disclosure_md(rec))
    open(os.path.join(out_dir, 'STAFF_SHEET.md'), 'w').write(staff_md(rec))


def write_register(root):
    """REGISTER.md and register.csv in `root`: every built integration under it, supplier by field."""
    recs = []
    for p in sorted(glob.glob(os.path.join(root, '*', 'out', 'disclosure.json'))):
        recs.append((os.path.basename(os.path.dirname(os.path.dirname(p))), json.load(open(p))))
    if not recs:
        return
    rows = [(folder, r['recipient'], f['label'], f['name'], f['class'] or 'unclassified', 'yes' if f['special_category'] else 'no')
            for folder, r in recs for f in r['personal_fields']]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator='\n')
    w.writerow(['integration', 'recipient', 'what_it_is', 'supplier_field', 'class', 'special_category'])
    w.writerows(rows)
    open(os.path.join(root, 'register.csv'), 'w').write(buf.getvalue())
    labels = sorted({x[2] for x in rows})
    names = [f for f, _ in recs]
    md = ['# Disclosure register', '', 'Which recipient receives which personal field, across every integration built here (INT-014). '
          'Rebuilt by `python -m ie build`; the detail is in each `out/DISCLOSURE.md`.', '',
          '| What it is | ' + ' | '.join(f"{esc(n)} ({esc(r['recipient'])})" for n, r in recs) + ' |',
          '|---|' + '---|' * len(recs)]
    sent = {}
    for x in rows:
        sent.setdefault((x[0], x[2]), []).append(f'{x[3]} ({x[4]})')
    for lab in labels:
        md.append(f'| {esc(lab)} | ' + ' | '.join(esc(', '.join(sent.get((n, lab), []))) for n in names) + ' |')
    md += ['', 'Each cell names the supplier field and its sensitivity class; empty means not sent.', '']
    open(os.path.join(root, 'REGISTER.md'), 'w').write('\n'.join(md))
