"""INT-009: the inbound direction, supplier -> Workday.

An inbound spec (direction: inbound) names its target operation in context.target_operation, which must be one of
knowledge/inbound_operations.yaml. The build turns a supplier file into web service requests and stops there:

  1. check the supplier file against the spec (the same validator the outbound tests use)
  2. map each row to the operation's slots (by concept, or `target:` in decisions.yaml), applying transforms;
     a row that can't be mapped (unknown code, bad date, non-positive quantity) is rejected and listed, never guessed
  3. group rows into requests (one per group_by value) and validate every request against the published schema
  4. reconcile: supplier control file (record count, control total) = rows in = rows loaded + rows rejected, and
     the total of the loaded rows = the total in the built requests
  5. write out/load/ (requests, control.json) and LOAD.md, with submitted: false

Nothing here talks to a tenant. Submitting is a separate, human step (see LOAD.md): a person reviews control.json and
the rejects, then loads the requests through an EIB or the live MCP's preview-then-submit, which runs Workday's own
validation first.
"""
import csv, io, json, os, random
from decimal import Decimal, InvalidOperation
import datetime as dt
import yaml
from lxml import etree
from . import fieldcheck, mapver, pattern, specmodel, transforms, validate

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
WD = 'urn:com.workday/bsvc'
Q = lambda tag: f'{{{WD}}}{tag}'


class LoadRefused(ValueError):
    """The spec or decisions can't produce a load (unknown operation, a slot nobody fills)."""


def operations():
    return yaml.safe_load(open(os.path.join(ENGINE, 'knowledge', 'inbound_operations.yaml'), encoding='utf-8'))


def operation(spec):
    name = (spec.get('context') or {}).get('target_operation')
    ops = operations()
    if name not in ops:
        raise LoadRefused(f"context.target_operation must be one of {sorted(ops)}, not {name!r}")
    return name, ops[name]


def detail_record(spec):
    return next(r for r in spec['records'] if r.get('occurs', 'per_worker') != 'once')


def bind(spec, op, decisions):
    """slot -> (field id, transform ops). Every required slot must be filled exactly once."""
    dfields = (decisions or {}).get('fields') or {}
    by_concept = {s.get('concept'): name for name, s in op['slots'].items() if s.get('concept')}
    binding, problems = {}, []
    for f in detail_record(spec)['fields']:
        d = dfields.get(f['id']) or {}
        slot = d.get('target') or by_concept.get(f.get('concept'))
        if slot is None:
            problems.append(f"field {f['id']} has no slot in {op['operation']} (give it a concept the operation uses, or target: in decisions.yaml)")
            continue
        if slot not in op['slots']:
            problems.append(f"field {f['id']}: unknown slot {slot}")
            continue
        if slot in binding:
            problems.append(f"slot {slot} is filled by both {binding[slot][0]} and {f['id']}")
            continue
        ops = list(d.get('transform') or [])
        if op['slots'][slot].get('id_type') and slot != op['group_by']:
            maps = [o for o in ops if o['op'] == 'map']
            if not maps:
                problems.append(f"field {f['id']} sends supplier codes to {slot}: decisions.yaml needs a value map")
            elif any('else' in o for o in maps):
                problems.append(f"field {f['id']}: the value map for {slot} must not have `else`; an unmapped code rejects its row")
        binding[slot] = (f['id'], ops)
    for name, s in op['slots'].items():
        if s.get('required') and name not in binding:
            problems.append(f"required slot {name} ({s['path']}) is not filled by any field")
    if problems:
        raise LoadRefused('load stopped, mapping incomplete:\n- ' + '\n- '.join(problems))
    return binding


def map_row(row, binding, op, spec_fields):
    """One supplier row -> {slot: value}, or raise ValueError with the reason the row is rejected."""
    out = {}
    for slot, (fid, ops) in binding.items():
        s = op['slots'][slot]
        raw = row.get(fid, '')
        maps = [k for k, o in enumerate(ops) if o['op'] == 'map']
        if s.get('id_type') and maps:
            # A reference ID must come from the value map: a code the map doesn't hold rejects the row.
            key = transforms.apply(ops[:maps[0]], raw)
            if key not in ops[maps[0]]['values']:
                raise ValueError(f"{fid}: code {raw.strip()!r} has no Workday {s['id_type']} in the value map")
        v = transforms.apply(ops, raw) if ops else raw.strip()
        if not v:
            if s.get('required'):
                raise ValueError(f'{fid}: blank')
            continue
        if s['value'] == 'date':
            try:
                dt.date.fromisoformat(v)
            except ValueError:
                raise ValueError(f'{fid}: {v!r} is not a YYYY-MM-DD date')
        elif s['value'] == 'decimal':
            try:
                d = Decimal(v)
            except InvalidOperation:
                raise ValueError(f'{fid}: {v!r} is not a number')
            if not d.is_finite() or d <= 0:
                raise ValueError(f'{fid}: {v} must be more than zero')
            v = format(d.normalize(), 'f')
        out[slot] = v
    return out


def _set(parent, path, value, id_type=None):
    node = parent
    parts = path.split('/')
    for i, tag in enumerate(parts):
        last = i == len(parts) - 1
        child = None if last else node.find(Q(tag))
        if child is None:
            child = etree.SubElement(node, Q(tag))
        node = child
    node.text = value
    if id_type:
        node.set(Q('type'), id_type)


def build_requests(op, groups, bp):
    """groups: [(request values, [entry values])] -> list of request elements, in the schema's element order."""
    reqs = []
    order = {t: i for i, t in enumerate(op['entry_order'])}
    for head, entries in groups:
        req = etree.Element(Q(op['request']), nsmap={'wd': WD})
        req.set(Q('version'), op['version'])
        p = etree.SubElement(req, Q('Business_Process_Parameters'))
        etree.SubElement(p, Q('Auto_Complete')).text = 'true' if bp.get('auto_complete') else 'false'
        etree.SubElement(p, Q('Run_Now')).text = 'true' if bp.get('run_now', True) else 'false'
        data = etree.SubElement(req, Q(op['request'].replace('_Request', '_Data')))
        for slot, v in head.items():
            s = op['slots'][slot]
            _set(req, s['path'], v, s.get('id_type'))
        for e in entries:
            entry_tag = None
            vals = []
            for slot, v in e.items():
                s = op['slots'][slot]
                parts = s['path'].split('/')
                entry_tag = parts[0]
                vals.append((order[parts[1]], '/'.join(parts[1:]), v, s.get('id_type')))
            ent = etree.SubElement(data, Q(entry_tag))
            for _, rel, v, idt in sorted(vals):
                _set(ent, rel, v, idt)
        reqs.append(req)
    return reqs


def synthetic_supplier_file(spec, decisions, n_workers=5, seed=11):
    """A supplier file plus its control file, synthetic only: employee IDs 21001.., no names, notes are fixed text.
    Edge cases: a code with no Workday Time Off Type (rejected), a half day, and a worker with several days."""
    rnd = random.Random(seed)
    rec = detail_record(spec)
    codes = [a['code'] for f in rec['fields'] if f['id'] == 'absence_code' for a in f['allowed']]
    rows = []
    day = dt.date(2026, 11, 2)
    for w in range(n_workers):
        for k in range(1 + w % 3):
            d = day + dt.timedelta(days=w + k)
            rows.append({'employee_id': str(21001 + w), 'absence_date': d.isoformat(),
                         'hours': rnd.choice(['7.5', '3.75', '7.5', '8']), 'absence_code': codes[(w + k) % len(codes)],
                         'note': rnd.choice(['', 'Booked in tracker', 'Half day agreed'])})
    rows[1]['hours'] = '3.75'
    fields = rec['fields']
    fmt = spec['format']
    buf = io.StringIO(newline='')
    wr = csv.writer(buf, delimiter=fmt.get('delimiter', ','), quotechar=fmt.get('quote', '"'),
                    lineterminator='\r\n' if fmt.get('line_ending') == 'crlf' else '\n')
    if fmt.get('header_row'):
        wr.writerow([f['name'] for f in fields])
    for r in rows:
        wr.writerow([r[f['id']] for f in fields])
    c = spec['control']
    total = sum(Decimal(r[c['total_of']]) for r in rows)
    ctl = {c['count_key']: len(rows), c['total_key']: format(total.normalize(), 'f')}
    return buf.getvalue(), ctl


def read_rows(spec, text):
    rec = detail_record(spec)
    fmt = spec['format']
    rows = list(csv.reader(io.StringIO(text, newline=''), delimiter=fmt.get('delimiter', ','), quotechar=fmt.get('quote', '"')))
    if fmt.get('header_row'):
        rows = rows[1:]
    ids = [f['id'] for f in sorted(rec['fields'], key=lambda f: f['seq'])]
    return [dict(zip(ids, r)) for r in rows]


def load(spec, decisions, text, ctl):
    """Supplier file text + its control values -> (request elements, control report). Pure: no files, no network."""
    name, op = operation(spec)
    binding = bind(spec, op, decisions)
    file_check = validate.validate(spec, text)
    rows = read_rows(spec, text)
    rec = detail_record(spec)
    spec_fields = {f['id']: f for f in rec['fields']}
    c = spec['control']
    loaded, rejected, seen = [], [], {}
    bad_rows = {i['row'] for i in file_check['issues'] if isinstance(i.get('row'), int) and i['row'] > 0}
    for i, row in enumerate(rows, start=1):
        if i in bad_rows:
            rejected.append({'row': i, 'reason': '; '.join(f"{x['field']}: {x['error']}" for x in file_check['issues'] if x['row'] == i)})
            continue
        try:
            m = map_row(row, binding, op, spec_fields)
            key = (m.get(op['group_by']),) + tuple(m.get(k) for k in op.get('unique_per_group', []))
            if key in seen:
                raise ValueError(f"duplicate of row {seen[key]}: same {op['group_by']} and {', '.join(op.get('unique_per_group', []))}")
            seen[key] = i
            loaded.append((i, row, m))
        except ValueError as e:
            rejected.append({'row': i, 'reason': str(e)})
    group_slot, total_slot = op['group_by'], op['control_total']
    groups = {}
    for _, _, m in loaded:
        head = {k: v for k, v in m.items() if op['slots'][k]['per'] == 'request'}
        entry = {k: v for k, v in m.items() if op['slots'][k]['per'] == 'entry'}
        groups.setdefault(m[group_slot], (head, []))[1].append(entry)
    reqs = build_requests(op, list(groups.values()), (decisions or {}).get('business_process') or {})
    schema_errors, fetched, have_xsd = [], [], False
    for n, r in enumerate(reqs, start=1):   # INT-035: our own field list; the copied XSD is no longer in the repo
        schema_errors += [f'request {n}: {e}' for e in fieldcheck.check(name, r, op)]
        x = fieldcheck.schema_errors(op, r)   # a schema fetched at run time, when present (never committed)
        if x is not None:
            have_xsd = True
            fetched += [f'request {n}: {e}' for e in x]
    total_path = op['slots'][total_slot]['path'].split('/')[-1]
    amount = lambda r: r.get(c['total_of'], '')
    not_numbers = [i for i, r in enumerate(rows, start=1) if not _num(amount(r))]
    total_rows = sum((Decimal(amount(r).strip()) for r in rows if _num(amount(r))), Decimal(0))
    total_loaded = sum((Decimal(amount(row)) for _, row, _ in loaded), Decimal(0))
    total_rejected = sum((Decimal(amount(rows[x['row'] - 1]).strip()) for x in rejected if _num(amount(rows[x['row'] - 1]))), Decimal(0))
    total_requests = sum((Decimal(e.text) for r in reqs for e in r.iter(Q(total_path))), Decimal(0))
    entries = sum(1 for r in reqs for e in r.iter(Q(total_path)))
    want_count, want_total = ctl.get(c['count_key']), ctl.get(c['total_key'])
    fmt_d = lambda d: format(Decimal(d).normalize(), 'f')
    file_level = [f"{x['field']}: {x['error']}" for x in file_check['issues'] if not (isinstance(x.get('row'), int) and x['row'] > 0)]
    checks = [
        {'check': 'supplier file header and layout match the spec', 'expected': 0, 'actual': len(file_level), 'ok': not file_level,
         **({'issues': file_level} if file_level else {})},
        {'check': 'supplier record count = rows in the file', 'expected': want_count, 'actual': len(rows),
         'ok': _count(want_count) == len(rows)},
        {'check': f"supplier control total = total {c['total_of']} in the file", 'expected': want_total, 'actual': fmt_d(total_rows),
         'ok': want_total is not None and _num(str(want_total)) and Decimal(str(want_total)) == total_rows},
        {'check': f"every {c['total_of']} value is a number, so the totals cover every row", 'expected': [], 'actual': not_numbers,
         'ok': not not_numbers},
        {'check': 'at least one request to load', 'expected': '> 0', 'actual': len(reqs), 'ok': len(reqs) > 0},
        {'check': 'rows in = rows loaded + rows rejected', 'expected': len(rows), 'actual': len(loaded) + len(rejected),
         'ok': len(rows) == len(loaded) + len(rejected)},
        {'check': 'rows loaded = entries in the requests', 'expected': len(loaded), 'actual': entries, 'ok': len(loaded) == entries},
        {'check': f"total of loaded rows = total {total_path} in the requests", 'expected': fmt_d(total_loaded),
         'actual': fmt_d(total_requests), 'ok': total_loaded == total_requests},
        {'check': 'loaded total + rejected total = file total', 'expected': fmt_d(total_rows),
         'actual': fmt_d(total_loaded + total_rejected), 'ok': total_loaded + total_rejected == total_rows},
        {'check': f"every request matches the operation's fields in {fieldcheck.SOURCE}", 'expected': 0, 'actual': len(schema_errors),
         'ok': not schema_errors},
    ]
    if have_xsd:
        checks.append({'check': f"every request validates against the fetched {os.path.basename(op['xsd'])}", 'expected': 0,
                       'actual': len(fetched), 'ok': not fetched, **({'issues': fetched} if fetched else {})})
    report = {
        'operation': name, 'version': op['version'], 'map_version': mapver.pin()['map_version'],
        'rows_in': len(rows), 'rows_loaded': len(loaded), 'rows_rejected': len(rejected), 'requests': len(reqs),
        'entries': entries, 'control_total': {'field': c['total_of'], 'file': fmt_d(total_rows), 'loaded': fmt_d(total_loaded),
                                              'rejected': fmt_d(total_rejected), 'requests': fmt_d(total_requests)},
        'checks': checks, 'rejected': rejected, 'schema_errors': schema_errors,
        'ready_for_human_step': all(x['ok'] for x in checks),
        'submitted': False,
    }
    return reqs, report


def _count(v):
    """A record count from the control file: a whole number or a string of digits, nothing else."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.strip().isdigit() and v.strip().isascii():
        return int(v.strip())
    return None


def _num(v):
    try:
        return Decimal(str(v).strip()).is_finite()
    except InvalidOperation:
        return False


def run(folder, spec):
    """Inbound build for one integration folder. Writes out/load/, out/test/ and LOAD.md; submits nothing."""
    from jinja2 import Environment, FileSystemLoader
    decisions = yaml.safe_load(open(os.path.join(folder, 'decisions.yaml'))) if os.path.exists(os.path.join(folder, 'decisions.yaml')) else {}
    name, op = operation(spec)
    bind(spec, op, decisions)
    out = os.path.join(folder, 'out')
    for d in ('load', 'test'):
        os.makedirs(os.path.join(out, d), exist_ok=True)
    w = lambda rel, txt: open(os.path.join(out, rel), 'w', newline='', encoding='utf-8').write(txt)
    text, ctl = synthetic_supplier_file(spec, decisions)
    w('test/supplier_sample.csv', text)
    w('test/supplier_sample.csv.ctl', json.dumps(ctl, indent=2) + '\n')
    reqs, report = load(spec, decisions, text, ctl)
    for old in os.listdir(os.path.join(out, 'load')):
        if old.startswith('request_'):
            os.remove(os.path.join(out, 'load', old))
    for n, r in enumerate(reqs, start=1):
        w(f'load/request_{n:03d}.xml', etree.tostring(r, pretty_print=True, xml_declaration=True, encoding='UTF-8').decode('utf-8'))
    w('load/control.json', json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    kb = yaml.safe_load(open(os.path.join(ENGINE, 'knowledge', 'patterns.yaml')))
    pat = pattern.choose(spec, kb)
    w('load/integration.yaml', yaml.safe_dump({
        'integration': spec['spec_id'], 'direction': 'inbound', 'pattern': pat['primary'], 'operation': name,
        'version': op['version'], 'business_process': op['business_process'],
        'auto_complete': bool(((decisions or {}).get('business_process') or {}).get('auto_complete')),
        'transport': spec.get('transport'), 'control': spec['control'],
        'submit': 'human step only: see LOAD.md',
    }, sort_keys=False, allow_unicode=True, width=140))
    env = Environment(loader=FileSystemLoader(os.path.join(ENGINE, 'templates')), trim_blocks=True, lstrip_blocks=True)
    binding = bind(spec, op, decisions)
    fields = {f['id']: f for f in detail_record(spec)['fields']}
    w('LOAD.md', env.get_template('load.md.j2').render(spec=spec, op=op, name=name, report=report, pat=pat,
                                                       binding=binding, fields=fields, decisions=decisions or {}))
    return {'direction': 'inbound', 'pattern': pat['primary'], 'operation': name, 'map_version': report['map_version'],
            'rows_in': report['rows_in'], 'rows_loaded': report['rows_loaded'], 'rows_rejected': report['rows_rejected'],
            'requests': report['requests'], 'ready_for_human_step': report['ready_for_human_step'], 'submitted': False,
            'catalog_check': [], 'out': out}
