"""INT-016: send no more than the supplier requires.

A field the supplier spec marks optional (required: O) is sent blank unless decisions.yaml gives a named reason:

    fields:
      email_address: {send_reason: "Provider emails members their annual statement"}

The reason can sit beside a decided source, or alone, in which case the resolved source is kept. Without it:
  - a source the resolver found by itself (concept hint, synonym, catalog search) is dropped and the field is sent
    blank; the build reports which fields changed (mapping 'minimised', test_report 'minimisation');
  - a source the analyst chose in decisions.yaml stops the build, naming the field, because someone chose to send it
    and the reason was not written down.
A field of a special-category, bank or government id class that the spec makes optional stops the build even with a
reason, unless the integration's sign-off (signoff.yaml, key sensitive_optional; INT-015) lists it.
Conditional (C) and mandatory (M) fields, spec constants, aggregates and run parameters are not personal values and
are left alone. The check is repeated on the produced file (CSV, JSON or XML) through the INT-003 validation report.
"""
SENSITIVE = {'special_category', 'bank', 'gov_id'}
SENT_ERROR = 'optional field sent without a send_reason (INT-016)'   # written by validate.check_value


def _reason(d):
    r = (d or {}).get('send_reason')
    return r.strip() if isinstance(r, str) and r.strip() else None


def apply(mapping, decisions):
    """Blank optional Workday fields that have no send_reason. Returns (changed, problems); mutates mapping."""
    dec = (decisions or {}).get('fields') or {}
    changed, problems = [], []
    # A detail field a header or trailer total sums is needed for that total, so the supplier requires it (INT-004).
    summed = {r['source'].get('of') for r in mapping['fields'] if r['source'].get('kind') == 'aggregate'}
    for r in mapping['fields']:
        d = dec.get(r['field_id']) or {}
        if 'send_reason' in d and not _reason(d):
            problems.append(f"{r['name']} ({r['field_id']}): send_reason is empty; name the reason or remove it")
            continue
        if r['required'] != 'O' or r['source'].get('kind') not in ('workday', 'input') or r['field_id'] in summed:
            continue
        reason = _reason(d)
        if reason:
            r['send_reason'] = reason
        elif r['match'] == 'decision':
            problems.append(f"{r['name']} ({r['field_id']}): optional for the supplier, and decisions.yaml sources it "
                            "without a send_reason. Add the reason or send it blank")
        else:
            s = r['source']
            was = f"{s['table']}.{s['column']}" if s.get('table') else s.get('raas_field') or s.get('key') or s['kind']
            changed.append({'record': r['record'], 'field_id': r['field_id'], 'name': r['name'], 'was': was})
            r['source'] = {'kind': 'blank', 'minimised': True, 'was': was, 'confidence': 'high'}
            r['transform'], r['match'] = [], 'minimised'
            r['review'] = []
    mapping['minimised'] = changed
    return changed, problems


def sensitive(mapping, signoff=None):
    """Problems for optional fields of a sensitive class that are still sent (run after the security design)."""
    listed = set()
    for x in (signoff or {}).get('sensitive_optional') or []:
        x = x if isinstance(x, dict) else {'field': x}
        listed.add((x.get('record'), str(x.get('field'))))      # record is optional; give it when ids repeat across records
    return [f"{r['name']} ({r['field_id']}): {r['class']} data the supplier marks optional; it is sent only when the "
            "integration sign-off lists it (signoff.yaml sensitive_optional)"
            for r in mapping['fields']
            if r['required'] == 'O' and r['source'].get('kind') in ('workday', 'input') and r.get('class') in SENSITIVE
            and (r['record'], r['field_id']) not in listed and (None, r['field_id']) not in listed]


def must_be_blank(mapping):
    """(record, field id) of the optional fields the file must leave empty: minimised ones and ones with no source."""
    return {(r['record'], r['field_id']) for r in mapping['fields']
            if r['required'] == 'O' and r['source'].get('kind') in ('blank', 'unmapped')}


def report(changed, validation):
    """The minimisation section of test_report.json, read from the INT-003 validation report."""
    sent = [i for i in validation.get('issues', []) if i.get('error') == SENT_ERROR]
    return {'status': 'fail' if sent else 'pass', 'blanked_by_default': changed, 'sent_without_reason': sent}
