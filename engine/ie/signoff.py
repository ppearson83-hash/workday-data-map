"""INT-015: no live run without a named owner sign-off on the mapping as it stands.

The sign-off sits beside the spec as signoff.yaml:

    mapping_sha256: <hash of out/mapping.yaml's fields, from `python -m ie signoff <folder>`>
    signed:
      - {role: hr_owner, name: "...", at: "2026-12-02"}
      - {role: finance_owner, name: "...", at: "2026-12-02"}   # needed when the file carries amounts or bank details
    agreed_blanks: [field ids sent blank]                       # written by `python -m ie signoff`
    decisions_accepted: [DEC-001, ...]                          # decision register entries this mapping relies on
    sensitive_optional: [{field: ...}]                          # INT-016: sensitive optional fields agreed to send
    evidence: {run_record_sha256: ...}                          # INT-017: money files only, the test run record signed

The hash covers everything the runtime reads to produce the file: every mapping row (order, alias, type, name, source,
transform, send reason, decision) and the spec's layout and format. A field added, removed, reordered or re-sourced, or
a spec edit such as a new delimiter, changes it, and the next run is refused until someone signs again. Prose and
catalog details that do not change the file (descriptions, domain names, confidence) are left out.
Synthetic test runs (the build's test stage, `run_integration --synthetic`) are exempt and are marked as such.
The engine cannot stop anyone deploying the Workday-side build (report, EIB, XSLT) inside the tenant; the TDD's
deployment checklist says not to before sign-off.
"""
import hashlib, json, os
import yaml

# Left out of the hash: notes for reviewers and catalog facts that do not change what the file contains.
ROW_SKIP = {'review', 'note', 'match', 'class', 'security_domain', 'concept'}
SOURCE_SKIP = {'domain', 'confidence', 'path', 'data_type', 'ws_path', 'ref_tables'}
SPEC_SKIP = {'description', 'source_notes', 'source_url', 'unsure'}
FINANCE_CLASSES = {'bank', 'compensation'}


def _strip(v, skip):
    if isinstance(v, dict):
        return {k: _strip(x, skip) for k, x in v.items() if k not in skip}
    if isinstance(v, list):
        return [_strip(x, skip) for x in v]
    return v


def mapping_sha256(mapping, spec=None):
    """Hash of everything the runtime reads to produce the file: every mapping row (order, alias, type, header name,
    source, transform, send reason, decision) and, when given, the spec's layout and format (delimiter, positions,
    paths, codes). Prose (descriptions, notes) and catalog facts that change nothing in the file are left out."""
    rows = [{**{k: v for k, v in r.items() if k not in ROW_SKIP and k != 'source'},
             'source': {k: v for k, v in r['source'].items() if k not in SOURCE_SKIP}} for r in mapping['fields']]
    doc = {'fields': rows, 'spec': _strip(spec, SPEC_SKIP) if spec is not None else None}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')).hexdigest()


def _person(name):
    return ' '.join(str(name).split()).casefold()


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


def run_record(folder):
    """INT-017: (sha256, record) of the build's synthetic run record for a money file, or (None, None)."""
    p = os.path.join(folder, 'out', 'test', 'run_record.json')
    if not os.path.exists(p):
        return None, None
    b = open(p, 'rb').read()
    return hashlib.sha256(b).hexdigest(), json.loads(b)


def check(mapping, signoff, spec=None, folder=None):
    """Problems that stop a live run; [] means signed for this exact mapping. For a money file (INT-017) the owners
    also sign the build's run record, which shows the file tying to its source: pass the integration folder."""
    if signoff is None:
        return ['no sign-off: signoff.yaml is missing. Run `python -m ie signoff <folder>` and have the owners sign it']
    probs, now = [], mapping_sha256(mapping, spec)
    if spec is not None and spec.get('money'):
        h, rec = run_record(folder) if folder else (None, None)
        if h is None:
            probs.append('money file: no out/test/run_record.json to sign (rebuild), or the integration folder was not given')
        elif rec.get('mapping_sha256') != now:
            probs.append('money file: the test run record is from another mapping: rebuild, then sign again')
        elif rec.get('status') != 'released':
            probs.append('money file: the test run record does not tie to its source: ' + '; '.join(rec.get('reasons') or []))
        elif (signoff.get('evidence') or {}).get('run_record_sha256') != h:
            probs.append('money file: the sign-off does not name the current test run record (run python -m ie signoff and sign again)')
    if signoff.get('mapping_sha256') != now:
        probs.append(f"the mapping changed since sign-off (signed {str(signoff.get('mapping_sha256'))[:12]}, now {now[:12]}): sign again")
    signed = [s for s in signoff.get('signed') or [] if isinstance(s, dict)]
    by_role = {}
    for s in signed:
        if not str(s.get('name') or '').strip() or not str(s.get('at') or '').strip():
            probs.append(f"sign-off for {s.get('role')} has no name or date")
            continue
        by_role.setdefault(s.get('role'), []).append(_person(s['name']))
    for role in required_roles(mapping):
        if role not in by_role:
            why = ' (the file carries pay, pension or bank details: ' + ', '.join(needs_finance(mapping)[:4]) + ')' if role == 'finance_owner' else ''
            probs.append(f'missing sign-off: {role}{why}')
    hr, fin = set(by_role.get('hr_owner', [])), set(by_role.get('finance_owner', []))
    if 'finance_owner' in required_roles(mapping) and hr and fin and not any(h != f for h in hr for f in fin):
        probs.append('the same person signed as hr_owner and finance_owner: one person cannot be the only sign-off for both')
    for key, want in (('agreed_blanks', agreed_blanks(mapping)), ('decisions_accepted', decisions(mapping))):
        got = signoff.get(key) or []
        if not isinstance(got, list) or sorted(map(str, got)) != sorted(map(str, want)):
            probs.append(f'{key} in the sign-off does not match the mapping')
    return probs


def status(mapping, signoff, spec=None, folder=None):
    probs = check(mapping, signoff, spec, folder)
    return {'status': 'signed' if not probs else 'unsigned' if signoff is None else 'not valid',
            'mapping_sha256': mapping_sha256(mapping, spec), 'required_roles': required_roles(mapping),
            'signed': [] if signoff is None else [{'role': s.get('role'), 'at': s.get('at')} for s in signoff.get('signed') or [] if isinstance(s, dict)],
            'problems': probs, 'test_run': 'synthetic data: exempt from sign-off'}


def request(folder):
    """Write signoff.yaml for the folder's current out/mapping.yaml, keeping names already given only if the hash holds."""
    mapping = yaml.safe_load(open(os.path.join(folder, 'out', 'mapping.yaml')))
    spec = yaml.safe_load(open(os.path.join(folder, 'spec.yaml')))
    old = load(folder) or {}
    h = mapping_sha256(mapping, spec)
    keep = {x.get('role'): x for x in old.get('signed') or [] if isinstance(x, dict)} if old.get('mapping_sha256') == h else {}
    doc = {'mapping_sha256': h,
           'signed': [keep.get(r) or {'role': r, 'name': '', 'at': ''} for r in required_roles(mapping)],
           'agreed_blanks': agreed_blanks(mapping), 'decisions_accepted': decisions(mapping)}
    if old.get('sensitive_optional'):
        doc['sensitive_optional'] = old['sensitive_optional']
    if spec.get('money'):
        h, _ = run_record(folder)
        doc['evidence'] = {'run_record': 'out/test/run_record.json', 'run_record_sha256': h}
        if old.get('evidence', {}).get('run_record_sha256') != h:
            doc['signed'] = [{'role': r, 'name': '', 'at': ''} for r in required_roles(mapping)]   # new evidence: sign again
    open(os.path.join(folder, 'signoff.yaml'), 'w').write(
        '# INT-015: fill in name and date for each role, then commit. Any change to the mapping voids this.\n'
        + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True))
    return doc
