"""One chain dataset: table -> business process -> operation -> security domain (MAP-007).

Usage: python3 pipeline/chain.py data   (after mcp/build_bundle.py; see pipeline/run.sh)

data/chain.parquet holds:
  origin = kb_chain       one row per row of each KB's chain file (hr data/bp_op_links.csv, psa psa_chain.csv,
                          finance finance_chain.csv), exactly the rows mcp/build_bundle.py puts in the MCP bundle and
                          trace_chain answers from, with contract ids (bp_id, op_id, table_id, domain_ids);
  origin = process_link   a process-to-table or process-to-operation link the KBs give outside their chain file
                          (bp_object_map.csv, operations.csv related_bp_id, HR objects_touched), one row each.
Every row has kb, the per-hop sources (src_table ... src_domains), confidence and evidence_grade (MAP-004,
kb/provenance.py).

process_tables.parquet and process_apis.parquet are then rewritten as views of chain.parquet (distinct
process-table and process-operation pairs), and processes.parquet's n_tables, n_apis and evidence_grade are
recomputed from them, so all four agree by construction (kb/tests/test_chain.py).
"""
import gzip
import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from kb import keys, provenance as pv  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data')
B = json.load(gzip.open(os.path.join(ROOT, 'mcp', 'data', 'map.json.gz')))
tables = pd.read_parquet(f'{out}/tables.parquet')
known = set(tables.table_name)
tdom = {r.table_name: sorted(r.domains) for r in tables.itertuples()}
P = pd.read_parquet(f'{out}/processes.parquet')
PT = pd.read_parquet(f'{out}/process_tables.parquet')
PA = pd.read_parquet(f'{out}/process_apis.parquet')

# Contract spelling of every operation (as in the bundle), keyed case- and punctuation-insensitively.
def opk(op):
    return keys.slug(op.split('.', 1)[0]) + '.' + keys.slug(op.split('.', 1)[1]) if op and '.' in op else op
OPS = {opk(o['op_id']): o for o in B['operations']}
def canon_op(op):
    o = OPS.get(opk(op))
    return o['op_id'] if o else op

bps = {(b['kb'], b['bp_id']): b for b in B['business_processes']}
psrc = dict(zip(P.bp_id, P.source))
pkb = dict(zip(P.bp_id, P.kb))

rows = []
for c in B['chain']:
    b = bps.get((c['kb'], c['bp_id'])) or {}
    rows.append(dict(id=c['id'], kb=c['kb'], origin='kb_chain', table_id=c['table_id'], table_ids=c['table_ids'],
                     object_id=c['object_id'], bp_id=c['bp_id'], bp_name=c['bp_name'], bp_access=c['access'],
                     op_id=c['op_id'], catalog_op=c['catalog_op'], op_confidence=c['op_confidence'],
                     link_status=c['link_status'], domain_ids=c['domains'],
                     initiators=b.get('initiators') or [], approvers=b.get('approvers') or [],
                     hops=c['hops'], confidence=c['confidence']))
have_t = {(r['bp_id'], t) for r in rows if r['bp_id'] for t in r['table_ids'] if t}
have_o = {(r['bp_id'], r['op_id']) for r in rows if r['bp_id'] and r['op_id']}

# Links the process files have that no chain file row carries.
pname = dict(zip(P.bp_id, P.name))
def bp_src(kb, bp):
    """Source of the process hop as the link's own KB knows it: its processes row, else its bundle row, else inferred
    (a PSA link to a BP only the Finance tenant read knows must not carry Finance's 'tenant' tag)."""
    if pkb.get(bp) == kb:
        return psrc[bp]
    return (bps.get((kb, bp)) or {}).get('source') or 'inferred'
def bp_fields(kb, bp):
    b = bps.get((kb, bp)) or {}
    return dict(bp_name=b.get('name') or pname.get(bp), initiators=b.get('initiators') or [], approvers=b.get('approvers') or [])
for r in PT.itertuples():
    if (r.bp_id, r.table_name) in have_t:
        continue
    hops = dict(table='catalog', table_to_bp=r.source, bp=bp_src(r.kb, r.bp_id), domains='catalog' if tdom.get(r.table_name) else None)
    rows.append(dict(id=f'{r.kb}/{r.table_name}>{r.bp_id}>-#link', kb=r.kb, origin='process_link', table_id=r.table_name,
                     table_ids=[r.table_name], object_id=None, bp_id=r.bp_id, bp_access=r.access or None, op_id=None,
                     catalog_op=None, op_confidence=None, link_status=None, domain_ids=tdom.get(r.table_name, []),
                     hops={k: v for k, v in hops.items() if v}, confidence=r.confidence, **bp_fields(r.kb, r.bp_id)))
    have_t.add((r.bp_id, r.table_name))
for r in PA.itertuples():
    op = canon_op(r.op_id)
    if (r.bp_id, op) in have_o:
        continue
    o = OPS.get(opk(op))
    hops = dict(bp=bp_src(r.kb, r.bp_id), bp_to_op=r.source, op='public_api_directory' if o else 'inferred')
    rows.append(dict(id=f'{r.kb}/->{r.bp_id}>{op}#link', kb=r.kb, origin='process_link', table_id=None, table_ids=[],
                     object_id=None, bp_id=r.bp_id, bp_access=None, op_id=op, catalog_op=o['catalog_name'] if o else None,
                     op_confidence=r.confidence, link_status=None, domain_ids=[], hops=hops, confidence=r.confidence,
                     **bp_fields(r.kb, r.bp_id)))
    have_o.add((r.bp_id, op))

for r in rows:
    h = r.pop('hops')
    for k in pv.HOPS:
        r[f'src_{k}'] = h.get(k)
    r['evidence_grade'] = pv.grade(h)
    r['source'] = max((v for v in h.values() if v), key=pv.SOURCES.index, default='inferred')   # weakest hop
    r['confidence'] = r['confidence'] or 'low'
    r['bp_name'] = r.get('bp_name') or None
C = pd.DataFrame(rows)
assert C.id.is_unique, 'chain row ids collide'
cols = ['id', 'kb', 'origin', 'table_id', 'table_ids', 'object_id', 'bp_id', 'bp_name', 'bp_access', 'op_id', 'catalog_op',
        'op_confidence', 'link_status', 'domain_ids', 'initiators', 'approvers'] + [f'src_{k}' for k in pv.HOPS] + \
       ['source', 'confidence', 'evidence_grade']
C = C[cols]
C.to_parquet(f'{out}/chain.parquet', index=False, compression='zstd')

# ---------- process_tables / process_apis as views of the chain ----------
old_t = {(r.bp_id, r.table_name): r for r in PT.itertuples()}
old_o = {(r.bp_id, canon_op(r.op_id)): r for r in PA.itertuples()}
T, O = {}, {}
ok = lambda v: isinstance(v, str) and v != ''
for r in C.itertuples():
    if not ok(r.bp_id):
        continue
    for t in r.table_ids:
        if ok(t) and t in known:
            o = old_t.get((r.bp_id, t))
            cand = dict(bp_id=r.bp_id, table_name=t, access=o.access if o is not None else (r.bp_access if ok(r.bp_access) else 'touches'),
                        kb=o.kb if o is not None else r.kb,
                        source=o.source if o is not None else (r.src_table_to_bp if ok(r.src_table_to_bp) else 'inferred'),
                        confidence=o.confidence if o is not None else pv.confidence_of(r.src_table_to_bp if ok(r.src_table_to_bp) else 'inferred'))
            k = (r.bp_id, t)
            if k not in T or pv.rank(cand['source'], cand['confidence']) < pv.rank(T[k]['source'], T[k]['confidence']):
                T[k] = cand
    if ok(r.op_id):
        o = old_o.get((r.bp_id, r.op_id))
        cand = dict(bp_id=r.bp_id, op_id=r.op_id, kb=o.kb if o is not None else r.kb,
                    source=o.source if o is not None else (r.src_bp_to_op if ok(r.src_bp_to_op) else 'inferred'),
                    confidence=o.confidence if o is not None else r.confidence)
        k = (r.bp_id, r.op_id)
        if k not in O or pv.rank(cand['source'], cand['confidence']) < pv.rank(O[k]['source'], O[k]['confidence']):
            O[k] = cand
Odf = pd.DataFrame(sorted(T.values(), key=lambda d: (d['bp_id'], d['table_name'])))[PT.columns]
Adf = pd.DataFrame(sorted(O.values(), key=lambda d: (d['bp_id'], d['op_id'])))[PA.columns]
Odf.to_parquet(f'{out}/process_tables.parquet', index=False, compression='zstd')
Adf.to_parquet(f'{out}/process_apis.parquet', index=False, compression='zstd')

# processes: counts and grade from the final links (same rule as pipeline/processes.py)
P['n_tables'] = P.bp_id.map(Odf.groupby('bp_id').table_name.nunique()).fillna(0).astype(int)
P['n_apis'] = P.bp_id.map(Adf.groupby('bp_id').op_id.nunique()).fillna(0).astype(int)
best_link = lambda df: {b: pv.best(zip(g.source, g.confidence))[0] for b, g in df.groupby('bp_id')}
BT, BA = best_link(Odf), best_link(Adf)
P['evidence_grade'] = [pv.grade(dict(bp=s, table_to_bp=BT.get(b), bp_to_op=BA.get(b))) for b, s in zip(P.bp_id, P.source)]
P.to_parquet(f'{out}/processes.parquet', index=False, compression='zstd')
print('chain', len(C), C.groupby(['kb', 'origin']).size().to_dict(), 'process_tables', len(Odf), 'process_apis', len(Adf))
