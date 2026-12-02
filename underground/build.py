"""Build underground/routes.json: the map's underground (MAP-040).

The street plan draws tables as buildings. Underneath it, the routes that read and write them sit in levels by
how open the access is (underground/levels.json): public REST just below the street, then public SOAP, reports and
delivered connectors, custom builds, and implementer-only services at the bottom. Each station links up to the
tables it reaches.

Inputs, all public: data/apis.parquet and data/op_table_map.parquet (operations and their tables), data/api_fields.parquet (field counts), the knowledge
base snapshots (REST or SOAP per operation), engine/knowledge/patterns.yaml (integration types),
underground/levels.json and underground/implementer_summary.json (catalogue-level counts, see implementer.py).

Run: python3 underground/build.py          (writes routes.json)
     python3 underground/build.py --check  (fails if routes.json is out of date)
"""
import argparse, csv, json, os, re, sys
import pyarrow.parquet as pq

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
P = lambda *a: os.path.join(ROOT, *a)
OUT = P('underground', 'routes.json')
KB_PROTOCOL = [('kb/snapshot/finance/apis/operations.csv', 'protocol'), ('kb/snapshot/psa/apis/operations.csv', 'protocol'),
               ('kb/snapshot/hr/data/web_services_hr.csv', 'api_style')]
WRITE_VERBS = {'put', 'submit', 'import', 'create', 'update', 'delete', 'change', 'add', 'edit', 'assign', 'cancel', 'request',
               'hire', 'terminate', 'move', 'end', 'start', 'set', 'remove', 'approve', 'rescind', 'correct', 'bulk', 'post', 'patch'}


def snake(s):
    return re.sub(r'[^a-z0-9]+', '_', (s or '').lower()).strip('_')


def protocols(names):
    """REST or SOAP per apis.parquet name. SOAP names are '<service>_<operation>'; REST names are the bare operation."""
    out = {}
    for f, col in KB_PROTOCOL:
        for r in csv.DictReader(open(P(f), newline='', encoding='utf-8')):
            svc, _, op = r['op_id'].partition('.')
            for cand in (snake(svc) + '_' + snake(op), op):
                if cand in names and cand not in out: out[cand] = r[col].strip().upper()
    return out


def read_patterns():
    """Pattern ids and build effort from engine/knowledge/patterns.yaml, read line by line (PyYAML is not in the root lock)."""
    out, cur = {}, None
    for line in open(P('engine', 'knowledge', 'patterns.yaml'), encoding='utf-8'):
        m = re.match(r'^  - id:\s*(\w+)', line)
        if m: cur = out.setdefault(m.group(1), {'id': m.group(1)}); continue
        if line.startswith('selection_rules:'): break
        m = re.match(r'^\s+build_effort_days:\s*\{low:\s*([\d.]+),\s*high:\s*([\d.]+)\}', line)
        if m and cur: cur['build_effort_days'] = {'low': float(m.group(1)) if '.' in m.group(1) else int(m.group(1)), 'high': float(m.group(2)) if '.' in m.group(2) else int(m.group(2))}
    return out


def build():
    tables = pq.read_table(P('data', 'tables.parquet'), columns=['table_name', 'area', 'subarea']).to_pylist()
    tnames = sorted(t['table_name'] for t in tables)
    tix = {n: i for i, n in enumerate(tnames)}
    apis = pq.read_table(P('data', 'apis.parquet'), columns=['name', 'segment', 'verb', 'read_only', 'tables']).to_pylist()
    names = {a['name'] for a in apis}
    proto = protocols(names)
    extra = {}
    for r in pq.read_table(P('data', 'op_table_map.parquet'), columns=['name', 'table_name']).to_pylist():
        extra.setdefault(r['name'], set()).add(r['table_name'])
    fields = {}
    for r in pq.read_table(P('data', 'api_fields.parquet'), columns=['api_name']).to_pylist():
        fields[r['api_name']] = fields.get(r['api_name'], 0) + 1
    ops = {}
    for a in sorted(apis, key=lambda a: a['name']):
        p = proto.get(a['name']) or ('SOAP' if a['name'].startswith(snake(a['segment']) + '_') else 'REST')
        ts = sorted({t for t in (a['tables'] or []) if t in tix} | {t for t in extra.get(a['name'], ()) if t in tix})
        ops[a['name']] = {'name': a['name'], 'segment': a['segment'], 'verb': a['verb'] or '', 'write': not a['read_only'], 'p': p, 'tables': ts, 'fields': fields.get(a['name'], 0)}

    cfg = json.load(open(P('underground', 'levels.json')))
    impl = json.load(open(P('underground', 'implementer_summary.json')))
    patterns = read_patterns()
    levels = [{**{k: l[k] for k in ('id', 'name', 'who', 'how')}, 'depth': i + 1, 'stations': []} for i, l in enumerate(cfg['levels'])]
    by_level = {l['id']: l for l in levels}

    # Levels 1 and 2: one station per web service, holding its operations.
    for proto_id, level in (('REST', 'rest'), ('SOAP', 'soap')):
        segs = {}
        for o in ops.values():
            if o['p'] == proto_id: segs.setdefault(o['segment'], []).append(o)
        for seg, os_ in sorted(segs.items()):
            st = {'id': f'{level}:{snake(seg)}', 'name': seg, 'kind': 'service',
                  'ops': [[o['name'], o['verb'], int(o['write']), [tix[t] for t in o['tables']], o['fields']] for o in os_],
                  'tables': sorted({tix[t] for o in os_ for t in o['tables']})}
            if level == 'soap' and impl['public_services'].get(seg): st['impl'] = impl['public_services'][seg]
            by_level[level]['stations'].append(st)

    # Levels 3 and 4: integration types from the engine's patterns.
    by_sub = {}
    for t in tables: by_sub.setdefault(t['subarea'], set()).add(t['table_name'])
    writes = {t for o in ops.values() if o['p'] == 'SOAP' and o['write'] for t in o['tables']}
    for c in cfg['connectors']:
        if c['pattern'] not in patterns: raise SystemExit(f"levels.json: pattern {c['pattern']} is not in engine/knowledge/patterns.yaml")
        r, ts = c.get('reach', {}), set()
        for n in r.get('ops', []):
            if n not in ops: raise SystemExit(f"levels.json: {c['pattern']} names operation {n}, which is not in data/apis.parquet")
            ts |= set(ops[n]['tables'])
        for s in r.get('subareas', []): ts |= by_sub.get(s, set())
        for s in r.get('segments', []): ts |= {t for o in ops.values() if o['segment'] == s for t in o['tables']}
        if r.get('writes'): ts |= writes
        by_level[c['level']]['stations'].append({'id': f"{c['level']}:{c['pattern']}", 'name': c['name'], 'kind': 'connector',
            'pattern': c['pattern'], 'does': c['does'], 'areas': r.get('areas', []), 'tables': sorted(tix[t] for t in ts if t in tix),
            'effort': patterns[c['pattern']].get('build_effort_days')})

    # Level 5: implementer-only services, catalogue level (counts and tables, no component names).
    for s in impl['implementer_services']:
        by_level['implementer']['stations'].append({'id': 'implementer:' + snake(s['name']), 'name': s['name'], 'kind': 'implementer',
            'components': s['components'], 'tables': sorted(tix[t] for t in s['tables'] if t in tix)})

    return {
        '_comment': 'Built by underground/build.py from public map data, underground/levels.json, engine/knowledge/patterns.yaml and the catalogue-level implementer_summary.json. Station tables and op tables are indexes into "tables". Op rows are [name, verb, writes (1/0), tables, request and response fields in data/api_fields.parquet (0 = no field detail yet)].',
        'tables': tnames,
        'implementation': {k: impl[k] for k in ('components', 'public_components', 'implementer_only_components')},
        'levels': levels,
    }


def dump(d):
    return json.dumps(d, separators=(',', ':'), ensure_ascii=False) + '\n'


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--check', action='store_true'); a = ap.parse_args()
    out = dump(build())
    if a.check:
        if not os.path.exists(OUT) or open(OUT, encoding='utf-8').read() != out:
            sys.exit('underground/routes.json is out of date: run python3 underground/build.py')
        print('underground/routes.json is up to date'); return
    open(OUT, 'w', encoding='utf-8').write(out)
    d = json.loads(out)
    for l in d['levels']:
        print(f"B{l['depth']} {l['name']}: {len(l['stations'])} stations, {sum(len(s.get('ops', [])) for s in l['stations'])} operations")
    print(f'{len(out) // 1024} KB')


if __name__ == '__main__':
    main()
