"""Summarise the private implementation catalogue for the map's underground (MAP-040).

The catalogue (Implementation Components Detail, read from a demo tenant) stays private: it is
Workday-derived and not cleared for the public repo. This script writes two things from it:

  underground/implementer_summary.json  public, catalogue level only: per implementation web service,
                                        how many components load through it and which map tables they
                                        reach. No component names, ids, dates or suite names.
  <catalog>/underground_detail.json     private, the component list per service, for the local viewer
                                        (npm run local serves it at /private/underground.json).

Run:  python3 underground/implementer.py --catalog /mnt/project-files/implementation-catalog/
Needs components_vs_map.csv in the catalogue folder, and data/tables.parquet.
"""
import argparse, csv, json, os, re
import pyarrow.parquet as pq

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SUMMARY = os.path.join(ROOT, 'underground', 'implementer_summary.json')
NO_SERVICE = 'Not in an implementation suite'


def snake(s):
    return re.sub(r'[^a-z0-9]+', '_', (s or '').lower()).strip('_')


def singular(w):
    if w.endswith('ies'): return w[:-3] + 'y'
    if w.endswith(('sses', 'xes', 'ches', 'shes')): return w[:-2]
    if w.endswith('s') and not w.endswith('ss'): return w[:-1]
    return w


def norm(s):
    return '_'.join(singular(p) for p in snake(s).split('_'))


def table_index():
    t = pq.read_table(os.path.join(ROOT, 'data', 'tables.parquet'), columns=['table_name', 'business_object']).to_pylist()
    idx = {}
    for r in t:
        idx.setdefault(norm(r['table_name']), r['table_name'])
        if r['business_object']: idx.setdefault(norm(r['business_object']), r['table_name'])
    return idx


OP_OBJECT = re.compile(r'^(?:Put|Get|Import|Submit|Create|Update|Set|Maintain|Add|Edit)\s+(.*?)\s*\(Web Service\)\s*$')


def match_table(row, idx):
    """The map table a component loads, by its name or its load or export operation's object. Exact names only."""
    cands = [row['component']]
    for op in (row.get('load_op'), row.get('export_op')):
        m = OP_OBJECT.match(op or '')
        if m: cands.append(m.group(1))
    return next((idx[norm(c)] for c in cands if norm(c) in idx), None)


def service_name(ws):
    """'(Versioned But Not Public) HCM Implementation Service' -> 'HCM Implementation Service'."""
    return re.sub(r'^\([^)]*\)\s*', '', ws or '').strip() or NO_SERVICE


def build(catalog):
    idx = table_index()
    rows = list(csv.DictReader(open(os.path.join(catalog, 'components_vs_map.csv'), newline='', encoding='utf-8')))
    hidden, public, detail = {}, {}, {}
    for r in rows:
        svc, t = service_name(r['web_service']), match_table(r, idx)
        if r['public'] == 'true':
            public[svc] = public.get(svc, 0) + 1
            continue
        s = hidden.setdefault(svc, {'name': svc, 'components': 0, 'tables': set()})
        s['components'] += 1
        if t: s['tables'].add(t)
        detail.setdefault(svc, []).append({'component': r['component'], 'load_op': r['load_op'], 'export_op': r['export_op'], 'table': t})
    summary = {
        '_comment': 'Catalogue-level summary of Workday implementation components (MAP-040), written by underground/implementer.py from the private catalogue. Counts and map table names only: no component names, ids, dates or suite names.',
        'components': len(rows),
        'public_components': sum(public.values()),
        'implementer_only_components': sum(s['components'] for s in hidden.values()),
        'public_services': dict(sorted(public.items())),
        'implementer_services': [{'name': s['name'], 'components': s['components'], 'tables': sorted(s['tables'])}
                                 for s in sorted(hidden.values(), key=lambda s: (-s['components'], s['name']))],
    }
    return summary, {k: sorted(v, key=lambda c: c['component']) for k, v in sorted(detail.items())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--catalog', required=True, help='private implementation catalogue folder')
    a = ap.parse_args()
    summary, detail = build(a.catalog)
    with open(SUMMARY, 'w') as f: json.dump(summary, f, indent=1, sort_keys=False); f.write('\n')
    with open(os.path.join(a.catalog, 'underground_detail.json'), 'w') as f: json.dump(detail, f, indent=1)
    print(f"{summary['components']} components: {summary['public_components']} public, {summary['implementer_only_components']} implementer-only "
          f"in {len(summary['implementer_services'])} services, {sum(len(s['tables']) for s in summary['implementer_services'])} table links")


if __name__ == '__main__':
    main()
