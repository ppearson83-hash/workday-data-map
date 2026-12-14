"""Interface Spec Model checks (schemas/interface_spec.md). validate(spec) returns a list of problems; an empty list
means the spec is valid. Every ingest route (adapters, the PDF skill, a hand-written spec) must pass it."""
import re

TOP = {'spec_id', 'supplier', 'direction', 'business_purpose', 'domain', 'format', 'transport', 'mode', 'population',
       'records', 'context', 'control', 'delta', 'money'}
FORMATS = {'csv', 'fixed', 'json', 'xml'}
TYPES = {'string', 'integer', 'decimal', 'date', 'datetime', 'boolean', 'enum'}
REQUIRED = {'M', 'C', 'O'}
OCCURS = {'once', 'per_worker', 'per_worker_per_period'}
FIELD_KEYS = {'id', 'name', 'seq', 'position', 'json_path', 'xml_path', 'type', 'max_length', 'format', 'required',
              'condition', 'allowed', 'default', 'description', 'concept', 'value', 'aggregate', 'pad', 'unsure'}


def validate(spec):
    p = []
    if not isinstance(spec, dict):
        return ['spec is not a mapping']
    for k in ('spec_id', 'supplier', 'direction', 'format', 'records'):
        if k not in spec:
            p.append(f'missing {k}')
    p += [f'unknown top-level key {k}' for k in spec if k not in TOP]
    if spec.get('spec_id') and not re.fullmatch(r'[a-z0-9]+(?:[-.][a-z0-9]+)*', str(spec['spec_id'])):
        p.append('spec_id must be kebab-case')
    if spec.get('direction') not in (None, 'outbound', 'inbound'):
        p.append('direction must be outbound or inbound')
    if spec.get('direction') == 'inbound':
        # INT-009: an inbound load is checked against the supplier's own record count and control total.
        c = spec.get('control')
        detail = [f.get('id') for r in (spec.get('records') or []) if r.get('occurs', 'per_worker') != 'once' for f in r.get('fields') or []]
        if not isinstance(c, dict) or not all(c.get(k) for k in ('sidecar', 'count_key', 'total_key', 'total_of')):
            p.append('inbound spec needs control: {sidecar, count_key, total_key, total_of}')
        elif c['total_of'] not in detail:
            p.append(f"control.total_of {c['total_of']} is not a detail field")
    elif 'control' in spec:
        p.append('control applies to inbound specs only')
    if 'delta' in spec:
        # INT-005: the key that names one record across runs, and the record sent for one that has gone
        d = spec['delta']
        detail = {f.get('id') for r in (spec.get('records') or []) if r.get('occurs', 'per_worker') != 'once' for f in r.get('fields') or []}
        lv = (d or {}).get('leaver') if isinstance(d, dict) else None
        if spec.get('direction') == 'inbound':
            p.append('delta applies to outbound specs only')
        elif not isinstance(d, dict) or not d.get('key') or not isinstance(lv, dict):
            p.append('delta needs key and leaver: {keep: [...], set: {...}}')
        else:
            named = [d['key'], *(lv.get('keep') or []), *(lv.get('set') or {})]
            p += [f'delta names {f}, which is not a detail field' for f in named if f not in detail]
            if set(d) - {'key', 'leaver'} or set(lv) - {'keep', 'set'}:
                p.append('delta takes key and leaver (keep, set) only')
    from . import money   # INT-017: money files tie to a source total and a period is produced once
    p += money.validate_spec(spec)
    if not (spec.get('supplier') or {}).get('name'):
        p.append('supplier.name is required')
    fmt = (spec.get('format') or {}).get('type')
    if fmt not in FORMATS:
        p.append(f'format.type must be one of {sorted(FORMATS)}')
    js = (spec.get('format') or {}).get('json_schema')
    if js is not None:   # HR-010: a supplier's published JSON schema, committed under engine/schemas/
        if fmt != 'json':
            p.append('format.json_schema applies to json files only')
        if not isinstance(js, dict) or set(js) - {'file', 'sha256', 'parts', 'not_held'} or not js.get('file') \
           or not re.fullmatch(r'[0-9a-f]{64}', str(js.get('sha256') or '')) \
           or not isinstance(js.get('parts'), dict) or not js['parts'] \
           or not isinstance(js.get('not_held') or [], list):
            p.append('format.json_schema needs file, sha256 and parts: {record key: schema component}; not_held is a list of property paths')
    recs = spec.get('records') or []
    if not recs:
        p.append('records is empty')
    if sum(1 for r in recs if r.get('occurs', 'per_worker') != 'once') != 1 and recs:
        p.append('exactly one record must repeat (occurs per_worker or per_worker_per_period)')
    rec_ids, once_els = set(), set()
    for r in recs:
        if fmt == 'xml' and r.get('xml_parent') and r['xml_parent'] not in once_els:
            p.append(f"{r.get('id')}: xml_parent {r['xml_parent']} must be the element of a record that occurs once, earlier in the spec")
        if r.get('occurs', 'per_worker') == 'once':
            once_els.add(r.get('xml_element') or r.get('id'))
        rid = r.get('id')
        if not rid or rid in rec_ids:
            p.append(f'record id {rid!r} missing or repeated')
        rec_ids.add(rid)
        if r.get('occurs', 'per_worker') not in OCCURS:
            p.append(f'{rid}: occurs must be one of {sorted(OCCURS)}')
        if not r.get('fields'):
            p.append(f'{rid}: record has no fields')
        ids, seqs = set(), []
        for f in r.get('fields') or []:
            where = f"{rid}.{f.get('id')}"
            for k in ('id', 'name', 'seq', 'type', 'required'):
                if k not in f:
                    p.append(f'{where}: missing {k}')
            p += [f'{where}: unknown key {k}' for k in f if k not in FIELD_KEYS]
            if f.get('id') in ids:
                p.append(f'{where}: id repeated')
            ids.add(f.get('id'))
            if f.get('id') and not re.fullmatch(r'[a-z][a-z0-9_]*', str(f['id'])):
                p.append(f'{where}: id must be snake_case')
            if f.get('type') not in TYPES:
                p.append(f'{where}: type must be one of {sorted(TYPES)}')
            if f.get('required') not in REQUIRED:
                p.append(f'{where}: required must be M, C or O')
            if f.get('required') == 'C' and not f.get('condition') and not f.get('unsure'):
                p.append(f'{where}: conditional field needs a condition')
            if f.get('type') == 'enum' and not f.get('allowed'):
                p.append(f'{where}: enum needs allowed codes')
            for a in f.get('allowed') or []:
                if not isinstance(a, dict) or 'code' not in a:
                    p.append(f'{where}: allowed entries need a code')
            if 'max_length' in f and not (isinstance(f['max_length'], int) and f['max_length'] > 0):
                p.append(f'{where}: max_length must be a positive integer')
            if fmt == 'fixed' and not (f.get('position') or {}).get('length') and not f.get('unsure'):
                p.append(f'{where}: fixed-width field needs position.length')
            if 'unsure' in f and not (isinstance(f['unsure'], str) and f['unsure'].strip()):
                p.append(f'{where}: unsure must say what is unsure')
            seqs.append(f.get('seq'))
        if len(set(seqs)) != len(seqs):
            p.append(f'{rid}: seq values repeat')
    return p


def unsure(spec):
    """Fields a drafting route marked for human review: [(record, field, reason)]."""
    return [(r['id'], f['id'], f['unsure']) for r in spec.get('records') or [] for f in r.get('fields') or [] if f.get('unsure')]
