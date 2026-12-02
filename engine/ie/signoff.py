"""INT-015: no live run without a named owner sign-off on the mapping as it stands.

The sign-off sits beside the spec as signoff.yaml:

    mapping_sha256: <hash of out/mapping.yaml's fields, from `python -m ie signoff <folder>`>
    signed:
      - {role: hr_owner, name: "...", at: "2026-12-02"}
      - {role: finance_owner, name: "...", at: "2026-12-02"}   # needed when the file carries amounts or bank details
    agreed_blanks: [field ids sent blank]                       # written by `python -m ie signoff`
    decisions_accepted: [DEC-001, ...]                          # decision register entries this mapping relies on
    sensitive_optional: [{field: ...}]                          # INT-016: sensitive optional fields agreed to send

The hash covers what decides the file's content: each field's source, transform, send reason and decision. A field
added, removed or re-sourced changes it, and the next run is refused until someone signs again. Catalog details that
do not change what is sent (domain names, confidence) are left out, so a map refresh alone does not void a sign-off.
Synthetic test runs (the build's test stage, `run_integration --synthetic`) are exempt and are marked as such.
The engine cannot stop anyone deploying the Workday-side build (report, EIB, XSLT) inside the tenant; the TDD's
deployment checklist says not to before sign-off.
"""
import hashlib, json, os
import yaml

SOURCE_KEYS = ('kind', 'table', 'column', 'calculated_field', 'value', 'name', 'fn', 'of', 'raas_field')
FINANCE_CLASSES = {'bank', 'compensation'}


def mapping_sha256(mapping):
    rows = [{'record': r['record'], 'field_id': r['field_id'], 'required': r['required'],
             'source': {k: r['source'][k] for k in SOURCE_KEYS if r['source'].get(k) is not None},
             'transform': r.get('transform') or [], 'send_reason': r.get('send_reason'), 'decision': r.get('decision')}
            for r in mapping['fields']]
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def needs_finance(mapping):
    """Fields that make a finance owner's sign-off necessary: amounts or bank details actually sent."""
    return [r['name'] for r in mapping['fields'] if r['source'].get('kind') not in ('blank', 'unmapped', None)
            and (r.get('class') in FINANCE_CLASSES or r.get('type') == 'decimal' or r['source'].get('kind') == 'aggregate')]


def required_roles(mapping):
    return ['hr_owner'] + (['finance_owner'] if needs_finance(mapping) else [])


def agreed_blanks(mapping):
    return [r['field_id'] for r in mapping['fields'] if r['source'].get('kind') in ('blank', 'unmapped')]


def decisions(mapping):
    return sorted({r['decision'] for r in mapping['fields'] if r.get('decision')})


def load(folder):
    p = os.path.join(folder, 'signoff.yaml')
    if not os.path.exists(p):
        return None
    doc = yaml.safe_load(open(p))
    return doc if isinstance(doc, dict) else {}


def check(mapping, signoff):
    """Problems that stop a live run; [] means signed for this exact mapping."""
    if signoff is None:
        return ['no sign-off: signoff.yaml is missing. Run `python -m ie signoff <folder>` and have the owners sign it']
    probs, now = [], mapping_sha256(mapping)
    if signoff.get('mapping_sha256') != now:
        probs.append(f"the mapping changed since sign-off (signed {str(signoff.get('mapping_sha256'))[:12]}, now {now[:12]}): sign again")
    signed = [s for s in signoff.get('signed') or [] if isinstance(s, dict)]
    by_role = {}
    for s in signed:
        if not str(s.get('name') or '').strip() or not str(s.get('at') or '').strip():
            probs.append(f"sign-off for {s.get('role')} has no name or date")
            continue
        by_role.setdefault(s.get('role'), []).append(str(s['name']).strip().lower())
    for role in required_roles(mapping):
        if role not in by_role:
            why = ' (the file carries pay, pension or bank details: ' + ', '.join(needs_finance(mapping)[:4]) + ')' if role == 'finance_owner' else ''
            probs.append(f'missing sign-off: {role}{why}')
    if 'finance_owner' in required_roles(mapping) and set(by_role.get('hr_owner', [])) & set(by_role.get('finance_owner', [])):
        probs.append('the same person signed as hr_owner and finance_owner: one person cannot be the only sign-off for both')
    for key, want in (('agreed_blanks', agreed_blanks(mapping)), ('decisions_accepted', decisions(mapping))):
        if sorted(signoff.get(key) or []) != sorted(want):
            probs.append(f'{key} in the sign-off does not match the mapping')
    return probs


def status(mapping, signoff):
    probs = check(mapping, signoff)
    return {'status': 'signed' if not probs else 'unsigned' if signoff is None else 'not valid',
            'mapping_sha256': mapping_sha256(mapping), 'required_roles': required_roles(mapping),
            'signed': [] if signoff is None else [{'role': s.get('role'), 'at': s.get('at')} for s in signoff.get('signed') or [] if isinstance(s, dict)],
            'problems': probs, 'test_run': 'synthetic data: exempt from sign-off'}


def request(folder):
    """Write signoff.yaml for the folder's current out/mapping.yaml, keeping names already given only if the hash holds."""
    mapping = yaml.safe_load(open(os.path.join(folder, 'out', 'mapping.yaml')))
    old = load(folder) or {}
    h = mapping_sha256(mapping)
    keep = {x.get('role'): x for x in old.get('signed') or [] if isinstance(x, dict)} if old.get('mapping_sha256') == h else {}
    doc = {'mapping_sha256': h,
           'signed': [keep.get(r) or {'role': r, 'name': '', 'at': ''} for r in required_roles(mapping)],
           'agreed_blanks': agreed_blanks(mapping), 'decisions_accepted': decisions(mapping)}
    if old.get('sensitive_optional'):
        doc['sensitive_optional'] = old['sensitive_optional']
    open(os.path.join(folder, 'signoff.yaml'), 'w').write(
        '# INT-015: fill in name and date for each role, then commit. Any change to the mapping voids this.\n'
        + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    return doc
