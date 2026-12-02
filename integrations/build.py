"""INT-036: the tenant's integrations by type, and what each one maps to. Private output only (SEC-003).

  python3 integrations/build.py <store> [--bulk <run id>] [--schemas <dir>]

Reads the bulk capture in <store>/bulk/<run>/ (all_integration_systems_audited, and int036_* when that capture has
run), classifies every integration system with integrations/families.json, follows its web service operations to
the data map (data/op_table_map.parquet, data/process_apis.parquet) and writes:

  <store>/integrations/inventory.json   one row per integration
  <store>/integrations/inventory.html   the same, grouped by type, for a person to read
  <store>/integrations/overlay.json     the shape the map's underground reads in the local viewer (INTEGRATION_INVENTORY)

With --schemas (Workday's published <Service>.xsd/.wsdl, kept in a private folder, never committed), every web
service operation an integration calls is also read for its request and response fields, written to
<store>/integrations/fields.csv. Operations already in data/api_fields.parquet are read from there first.

Nothing here is committed or published: names, accounts and report names are the customer's configuration.
The public part is the type catalogue (integrations/families.json, explorer #integrations).
"""
import argparse, collections, glob, gzip, html, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAMILIES = os.path.join(ROOT, 'integrations', 'families.json')
# Oldest web service version still treated as current. Workday supports a version for a limited time after newer ones
# ship; anything older is flagged for review, not called unsupported (the exact cut-off is per Workday's notice).
OLDEST_CURRENT = 40.0


def rows(path):
    b = open(path, 'rb').read()
    if b[:2] == b'\x1f\x8b':
        b = gzip.decompress(b)
    t = b.decode('utf-8')
    try:
        d = json.loads(t)
        return d if isinstance(d, list) else d.get('data', [d])
    except json.JSONDecodeError:
        return [json.loads(x) for x in t.splitlines() if x.strip()]


def read(run_dir, name):
    """All parts of one capture item. An all-fields read is split into parts by field group: rows that share a
    workdayID are one record, so parts are joined on it."""
    out, by_id = [], {}
    for f in sorted(glob.glob(os.path.join(run_dir, f'{name}.*.jsonl.gz'))):
        for r in rows(f):
            k = r.get('workdayID') if isinstance(r, dict) else None
            if k is None:
                out.append(r)
            elif k in by_id:
                by_id[k].update(r)
            else:
                by_id[k] = dict(r)
                out.append(by_id[k])
    return out


def desc(v):
    if isinstance(v, dict):
        return v.get('descriptor')
    if isinstance(v, list):
        return [x.get('descriptor') for x in v if isinstance(x, dict)]
    return v


def descs(v):
    """A reference field as a list of descriptors, whether it came back as one reference, a list or a string."""
    d = desc(v)
    return [x for x in (d if isinstance(d, list) else [d]) if x]


def families():
    return json.load(open(FAMILIES))['families']


def classify(sys_row, fams):
    """First family whose rules all match. Rules: template / category regex, direction, has_operations."""
    template = desc(sys_row.get('integrationTemplate')) or ''
    cats = descs(sys_row.get('integrationTemplateCategory'))
    inbound, outbound = bool(sys_row.get('inbound')), bool(sys_row.get('outbound'))
    direction = 'inbound' if inbound and not outbound else 'outbound' if outbound and not inbound else 'both' if inbound else 'unknown'
    transformation = ' '.join(descs(sys_row.get('transformationType')))
    for f in fams:
        r = f['recognise']
        if 'template' in r and not re.search(r['template'], template):
            continue
        if 'category' in r and not any(re.search(r['category'], c or '') for c in cats):
            continue
        if 'direction' in r and r['direction'] != direction:
            continue
        if r.get('has_operations') and not sys_row.get('webServiceOperations'):
            continue
        if 'transformation' in r and not re.search(r['transformation'], transformation):
            continue
        return f['id'], direction
    return 'other_delivered', direction


def op_name(d):
    """'Get Payments (Web Service)' -> 'Get_Payments'."""
    return re.sub(r'\s*\(.*\)\s*$', '', d or '').strip().replace(' ', '_').replace('/', '_')


def map_index():
    """op name -> services, tables it reads or writes, business processes it starts, tables those processes touch."""
    import duckdb
    con = duckdb.connect()
    q = lambda sql: con.execute(sql.replace('@', ROOT + '/data/')).fetchall()
    tables, services, bps, via = (collections.defaultdict(set) for _ in range(4))
    for kb_op, table in q("select kb_op_id, table_name from read_parquet('@op_table_map.parquet')"):
        if kb_op:
            n = kb_op.split('.', 1)[-1]
            services[n].add(kb_op)
            if table:
                tables[n].add(table)
    for seg, name, tbls in q("select segment, name, tables from read_parquet('@apis.parquet')"):
        svc = (seg or '').replace(' ', '_')
        pre = svc.lower() + '_'
        if name and name.startswith(pre):
            n = '_'.join(w.capitalize() if w.islower() else w for w in name[len(pre):].split('_'))
            services[n.lower()].add(f'{svc}.{n}')
            tables[n.lower()].update(tbls or [])
    for bp, op in q("select bp_id, op_id from read_parquet('@process_apis.parquet') union select bp_id, op_id from read_parquet('@chain.parquet') where op_id is not null and bp_id is not null"):
        if op:
            bps[op.split('.', 1)[-1].lower()].add(bp)
    names = dict(q("select distinct bp_id, bp_name from read_parquet('@chain.parquet') where bp_id is not null"))
    bp_tables = collections.defaultdict(set)
    for bp, t in q("select bp_id, table_name from read_parquet('@process_tables.parquet')"):
        bp_tables[bp].add(t)
    for op, b in bps.items():
        for x in b:
            via[op] |= bp_tables.get(x, set())
    return tables, services, {k: sorted((names.get(b) or b) for b in v) for k, v in bps.items()}, via


VERSION = re.compile(r'^v?(\d{2})\.(\d)$')
RELEASE = re.compile(r'^20\d{2}\.\d{1,2}$')
VERSION_KEYS = {'currentOMSVersion', 'webServiceVersion', 'version', 'webServiceAPIVersion', 'integrationVersion'}


def versions(sys_row, events):
    """(web service versions, tenant releases) Workday gives for this integration, newest first.
    A vNN.N value is a web service API version. currentOMSVersion is the tenant's release (e.g. 2026.48), the same for
    every object, so it is reported as the release, not as the integration's API version."""
    api, rel = set(), set()
    vals = [(k, x) for r in [sys_row] + list(events) for k, x in r.items() if k in VERSION_KEYS]
    for k, v in vals:
        for s in (v if isinstance(v, list) else [v]):
            s = desc(s)
            if not s:
                continue
            if VERSION.match(str(s)):
                api.add(str(s))
            elif RELEASE.match(str(s)):
                rel.add(str(s))
    return sorted(api, reverse=True), sorted(rel, reverse=True)


def field_counts(ops_by_service, schema_dir, out_csv):
    """Request and response fields for each (service, operation), from data/api_fields.parquet or the schemas in
    schema_dir. Writes every field to out_csv; returns {operation lower: {request, required, response, source}}."""
    import csv, importlib.util, duckdb
    from pathlib import Path
    sp = importlib.util.spec_from_file_location('fin_extract', os.path.join(ROOT, 'blueprint/finance/api_fields/extract.py'))
    ex = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(ex)
    pub = collections.defaultdict(list)
    for r in duckdb.connect().execute(f"select {', '.join(ex.FIELDS[:10])} from read_parquet('{ROOT}/data/api_fields.parquet')").fetchall():
        pub[r[0].split('.', 1)[-1].lower()].append(dict(zip(ex.FIELDS[:10], r)))
    schemas, rows, out = {}, [], {}
    for op, svcs in sorted(ops_by_service.items()):
        k = op.lower()
        fs, src = pub.get(k), 'data/api_fields.parquet'
        if not fs:
            fs, src = [], None
            for svc in svcs:
                if svc not in schemas:
                    x, w = Path(schema_dir, f'{svc}.xsd'), Path(schema_dir, f'{svc}.wsdl')
                    schemas[svc] = ex.Schema(x, w) if x.exists() and w.exists() else None
                sch = schemas[svc]
                name = next((o for o in (sch.ops if sch else {}) if o.lower() == k or o.lower().replace('/', '_') == k.replace('/', '_')), None)
                if name:
                    for direction, el in zip(('request', 'response'), sch.ops[name]):
                        if el:
                            fs += ex.flatten(sch, f'{svc}.{name}', direction, sch.elements[el], ex.VERSION)
                    src = f'{svc} {ex.VERSION} schema'
                    break
        rows += fs
        out[k] = {'request': sum(1 for f in fs if f['direction'] == 'request' and f['kind'] == 'value'),
                  'required': sum(1 for f in fs if f['direction'] == 'request' and f['kind'] == 'value' and str(f['required']).lower() in ('true', '1')),
                  'response': sum(1 for f in fs if f['direction'] == 'response' and f['kind'] == 'value'), 'source': src}
    with open(out_csv, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=ex.FIELDS[:10], extrasaction='ignore', lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    return out


def custom_reports(store, names):
    """Definition of each named custom report from the all_custom_reports capture (allCustomReports, all fields):
    data source, fields shown and referenced, prompts and filters. Field names only, never report output."""
    if not names:
        return {}
    found = {}
    for d in sorted({os.path.dirname(f) for f in glob.glob(os.path.join(store, 'bulk', '*', 'all_custom_reports.*.jsonl.gz'))}):
        for r in read(d, 'all_custom_reports'):
            n = desc(r.get('reportName')) or r.get('reportName') or desc(r.get('customReport'))
            if n not in names:
                continue
            lst = lambda k: [x for x in (desc(r.get(k)) or []) if x] if isinstance(r.get(k), list) else ([desc(r.get(k))] if r.get(k) else [])
            shown = lst('fieldsDisplayedOnReport')
            found[n] = {'report': n, 'found': True, 'data_source': (lst('dataSource') or [None])[0],
                        'displayed': shown, 'fields': sorted(set(shown) | set(lst('fieldsReferencedInReport'))),
                        'calculated': lst('calculatedFieldsForReport'), 'prompts': lst('prompts1'),
                        'filter': (lst('dataSourceFilter1') or [None])[0], 'output': (lst('outputType1') or [None])[0]}
    return found


def overlay_row(r, fam):
    """One integration in the shape the map's underground reads locally (INTEGRATION_INVENTORY, never served publicly)."""
    ops = []
    for o in r['operations']:
        svc = next((x.split('.')[0] for x in o['services'] if '.' in x), None)
        ops.append(f"{svc}.{o['operation']}" if svc else o['operation'])
    f = [o.get('fields') or {} for o in r['operations']]
    return {'id': re.sub(r'[^a-z0-9]+', '_', (r['name'] or '').lower()).strip('_'), 'name': r['name'], 'family': r['family'],
            'pattern': fam[r['family']].get('pattern'), 'direction': r['direction'], 'operations': ops, 'tables': r['tables'],
            'fields': sum((x.get('request') or 0) + (x.get('response') or 0) for x in f),
            'last_run': (r.get('last_event_status') or '').lower() or None}


def build(store, bulk=None, schema_dir=None):
    bulk_dir = os.path.join(store, 'bulk')
    runs = [bulk] if bulk else sorted(os.listdir(bulk_dir)) if os.path.isdir(bulk_dir) else []
    run_dir = next((os.path.join(store, 'bulk', r) for r in reversed(runs)
                   if glob.glob(os.path.join(store, 'bulk', r, 'all_integration_systems_audited.*'))), None)
    if run_dir is None:
        sys.exit(f'no all_integration_systems_audited capture in {bulk_dir}' + (f' run {bulk}' if bulk else ''))
    systems = [r for r in read(run_dir, 'all_integration_systems_audited') if r.get('systemName') or r.get('integrationSystem')]
    ev_by_system = collections.defaultdict(list)
    seen = set()
    for d in sorted({os.path.dirname(f) for f in glob.glob(os.path.join(store, 'bulk', '*', 'int036_eib_events.*.jsonl.gz'))}, reverse=True):
        for e in read(d, 'int036_eib_events'):   # newest run first; an event captured twice counts once
            if e.get('workdayID') in seen:
                continue
            seen.add(e.get('workdayID'))
            s = desc(e.get('integrationSystem'))
            if s:
                ev_by_system[s].append(e)
    fams = families()
    fam = {f['id']: f for f in fams}
    run_dir_ops = next((os.path.dirname(f) for f in sorted(glob.glob(os.path.join(store, 'bulk', '*', 'int036_inbound_eib_operations.0.jsonl.gz')), reverse=True)), None)
    tables, services, bps, via = map_index()
    out = []
    for s in systems:
        fid, direction = classify(s, fams)
        name = s.get('systemName') or desc(s.get('integrationSystem'))
        ops = []
        for d in desc(s.get('webServiceOperations')) or []:
            n = op_name(d)
            k = n.lower()
            t = set(tables.get(n, set())) | set(tables.get(k, set()))
            v = sorted(via.get(k, set()) - t)
            ops.append({'operation': n, 'services': sorted(services.get(n, set()) | services.get(k, set())), 'tables': sorted(t),
                        'tables_via_process': v, 'processes': bps.get(k, []), 'mapped': bool(t or v)})
        evs = sorted(ev_by_system.get(name, []), key=lambda e: e.get('createdMoment') or e.get('sentOn') or '')
        vs, rel = versions(s, evs)
        nums = [float(f'{m.group(1)}.{m.group(2)}') for v in vs for m in [VERSION.match(v)] if m]
        last = evs[-1] if evs else {}
        out.append({
            'name': name, 'family': fid, 'family_name': fam[fid]['name'], 'group': fam[fid]['group'], 'direction': direction,
            'template': desc(s.get('integrationTemplate')), 'category': desc(s.get('integrationTemplateCategory')) or [],
            'operations': ops, 'custom_reports': descs(s.get('customReports')),
            'tables': sorted({t for o in ops for t in o['tables'] + o['tables_via_process']}), 'processes': sorted({p for o in ops for p in o['processes']}),
            'runs_as': desc(s.get('workdayAccount')), 'scheduled': len(s.get('scheduledFutureProcess') or []),
            'maps': len(s.get('maps') or []), 'delivery': descs(s.get('integrationDeliverySetting')),
            'last_completed': s.get('asOfEntryDateTimeOfLastCompletedIntegrationEvent'),
            'created': s.get('createdMoment'), 'versions': vs, 'release': rel,
            'version_flag': (f'older than v{OLDEST_CURRENT:.1f}: check it is still supported' if nums and max(nums) < OLDEST_CURRENT else
                             None if nums else 'web service version not readable through WQL'),
            'events': len(evs), 'last_event_status': desc(last.get('integrationEventStatus')),
            'last_event_mode': desc(last.get('EIBInboundMode')), 'last_event_ran_as': desc(last.get('ranAsSystemUser')),
        })
    os.makedirs(os.path.join(store, 'integrations'), exist_ok=True)
    if schema_dir:
        want = collections.defaultdict(set)
        for r in out:
            for o in r['operations']:
                want[o['operation']].update(x.split('.')[0] for x in o['services'])
        for r in read(run_dir_ops, 'int036_inbound_eib_operations') if run_dir_ops else []:
            n = op_name(r.get('webServiceOperationName') or '')
            if n in want:
                want[n].update((desc(p) or '').replace(' (Public)', '').replace(' ', '_') for p in r.get('publicWebService') or [])
        fc = field_counts(want, schema_dir, os.path.join(store, 'integrations', 'fields.csv'))
        for r in out:
            for o in r['operations']:
                o['fields'] = fc.get(o['operation'].lower())
    reports = custom_reports(store, {x for r in out for x in r['custom_reports']})
    for r in out:
        r['report_detail'] = [reports.get(x) or {'report': x, 'found': False} for x in r['custom_reports']]
    if reports:
        import csv
        with open(os.path.join(store, 'integrations', 'report_fields.csv'), 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(['report', 'data_source', 'field', 'displayed'])
            for rep in sorted(reports.values(), key=lambda x: x['report']):
                for fld in rep['fields']:
                    w.writerow([rep['report'], rep['data_source'], fld, fld in rep['displayed']])
    out.sort(key=lambda r: ([f['id'] for f in fams].index(r['family']), (r['name'] or '').lower()))
    os.makedirs(os.path.join(store, 'integrations'), exist_ok=True)
    summary = {'run': os.path.basename(run_dir), 'integrations': len(out),
               'by_type': dict(collections.Counter(r['family_name'] for r in out).most_common()),
               'with_operations': sum(1 for r in out if r['operations']),
               'operations_mapped_to_tables': sum(1 for r in out for o in r['operations'] if o['mapped']),
               'operations': sum(len(r['operations']) for r in out),
               'version_captured': sum(1 for r in out if r['versions']),
               'release': sorted({x for r in out for x in r['release']}, reverse=True),
               'with_events': sum(1 for r in out if r['events']),
               'operations_with_fields': len({o['operation'] for r in out for o in r['operations'] if (o.get('fields') or {}).get('source')}),
               'distinct_operations': len({o['operation'] for r in out for o in r['operations']})}
    rows, ids = [overlay_row(r, fam) for r in out], collections.Counter()
    for x in rows:   # ids are unique: a repeated or empty slug gets a number
        base = x['id'] or 'integration'
        ids[base] += 1
        x['id'] = base if ids[base] == 1 else f'{base}_{ids[base]}'
    json.dump({'integrations': rows}, open(os.path.join(store, 'integrations', 'overlay.json'), 'w'), indent=1)
    json.dump({'summary': summary, 'integrations': out}, open(os.path.join(store, 'integrations', 'inventory.json'), 'w'), indent=1)
    open(os.path.join(store, 'integrations', 'inventory.html'), 'w').write(page(summary, out, fams))
    return summary


def page(summary, out, fams):
    e = html.escape
    rep = lambda x: (f"Report {e(x['report'])} <small>→ data source {e(x['data_source'] or '?')}; {len(x['displayed'])} fields shown, "
                     f"{len(x['fields'])} used{'; prompts: ' + e(', '.join(x['prompts'])) if x['prompts'] else ''}</small>"
                     if x.get('found') else f"Report {e(x['report'])} <small class=n>(definition not captured)</small>")
    fl = lambda o: (f" <small>[{o['fields']['request']} request fields, {o['fields']['required']} required]</small>"
                    if (o.get('fields') or {}).get('source') else ' <small class=n>[no schema]</small>' if 'fields' in o else '')
    groups = collections.OrderedDict((f['id'], []) for f in fams)
    for r in out:
        groups[r['family']].append(r)
    parts = []
    for f in fams:
        rs = groups[f['id']]
        if not rs:
            continue
        trs = []
        for r in rs:
            ops = '<br>'.join(f"{e(o['operation'])}" + fl(o) + (f" <small>→ {e(', '.join(o['tables'][:6]))}</small>" if o['tables'] else f" <small>→ via process: {e(', '.join(o['tables_via_process'][:6]))}</small>" if o['tables_via_process'] else ' <small class=n>(no table link)</small>') for o in r['operations'][:8])
            more = f"<br><small>+{len(r['operations']) - 8} more</small>" if len(r['operations']) > 8 else ''
            trs.append(f"<tr><td>{e(r['name'] or '')}<br><small>{e(r['template'] or '')}</small></td><td>{e(r['direction'])}</td>"
                       f"<td>{ops}{more}{'<br>'.join(rep(x) for x in r['report_detail'])}</td>"
                       f"<td>{e(', '.join(r['processes'][:4]))}</td><td>{e(r['runs_as'] or '')}</td>"
                       f"<td>{'yes' if r['scheduled'] else ''}</td><td>{e(', '.join(r['versions']))}{(' <span class=n>' + e(r['version_flag']) + '</span>') if r['version_flag'] else ''}"
                       f"{'<br><small>release ' + e(', '.join(r['release'])) + '</small>' if r['release'] else ''}</td>"
                       f"<td>{e(r['last_event_status'] or '')}{'<br><small>' + e(r['last_event_mode']) + '</small>' if r['last_event_mode'] else ''}</td></tr>")
        parts.append(f"<h2>{e(f['name'])} <small>({len(rs)})</small></h2><p>{e(f['maps_to'])}</p>"
                     f"<table><tr><th>Integration</th><th>Direction</th><th>Operations → tables / reports</th><th>Processes</th>"
                     f"<th>Runs as</th><th>Scheduled</th><th>Version</th><th>Last run</th></tr>{''.join(trs)}</table>")
    by = ''.join(f"<li>{e(k)}: {v}</li>" for k, v in summary['by_type'].items())
    return f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Integration inventory</title><style>body{{font:14px/1.45 system-ui,sans-serif;margin:16px;color:#1d2433}}
table{{border-collapse:collapse;width:100%;margin:8px 0 24px}}td,th{{border-top:1px solid #d9dee8;padding:6px;vertical-align:top;text-align:left}}
small{{color:#5b6475}}.n{{color:#9a5b00}}h2{{margin-top:28px}}</style>
<h1>Integration inventory (private)</h1><p>Tenant configuration from capture run {e(summary['run'])}. Private: do not publish.
{summary['integrations']} integrations; {summary['operations_mapped_to_tables']} of {summary['operations']} web service operations link to data map tables;
web service versions captured for {summary['version_captured']}; tenant release {e(', '.join(summary['release']) or 'not captured')};
{summary['with_events']} have run events. Field schemas for {summary['operations_with_fields']} of {summary['distinct_operations']} distinct operations
(every field in fields.csv next to this page). Workday's WQL sources give the tenant release, not the web service version an EIB was built
on; that is on the EIB definition and needs a read of the integration system itself.</p><ul>{by}</ul>{''.join(parts)}"""


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('store')
    ap.add_argument('--bulk')
    ap.add_argument('--schemas', help="private folder of Workday's published <Service>.xsd/.wsdl")
    a = ap.parse_args()
    print(json.dumps(build(a.store, a.bulk, a.schemas), indent=1))
