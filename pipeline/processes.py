"""Merge the HR / Finance / PSA knowledge bases into unified Parquet files.
Reads the pinned snapshot (kb/snapshot/) through kb.snapshot, never the masters.
Usage: python3 pipeline/processes.py <out data dir>"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from kb import coverage, snapshot
out = sys.argv[1]
KB_LABEL = {'hr': 'hr-kb', 'finance': 'finance-kb', 'psa': 'psa-kb'}   # value of the source column
tables = pd.read_parquet(f'{out}/tables.parquet')
known = set(tables.table_name)
bo2t = {str(b).lower(): t for t, b in zip(tables.table_name, tables.business_object)}
def snake(s): return re.sub(r'[^a-z0-9]+', '_', str(s).lower()).strip('_')
def split(s, sep=r'\s*[|;]\s*'): return [x.strip() for x in re.split(sep, str(s)) if x and x.strip() and str(s) != 'nan']
def j(x): return '; '.join(split(x))
def clean(v): return '' if pd.isna(v) else str(v)
P, O, A, G, S = [], [], [], [], []

# ---------- HR ----------
h = pd.read_csv(snapshot.path('hr', 'data/business_processes_hr.csv'))
steps = pd.read_csv(snapshot.path('hr', 'data/bp_steps_hr.csv'))
bom = pd.read_csv(snapshot.path('hr', 'data/business_object_map.csv'))
bom_map = {str(b).lower(): t for b, t in zip(bom.business_object, bom.table) if isinstance(t, str)}
for r in h.itertuples():
    bp = r.bp_id   # canonical bp_id (KB contract); bp_name is the display name
    st = steps[steps.bp_id == bp].sort_values('step_order')
    P.append(dict(bp_id=bp, name=r.bp_name, area='HR', subarea=clean(r.hr_area), purpose=clean(r.purpose),
        initiators=j(r.initiating_security_groups), approvers=j(r.approval_security_groups),
        steps=' > '.join(st.step_name.astype(str)) or clean(r.subprocesses), source='hr-kb: docs/general knowledge', confidence=clean(r.confidence)))
    for o in split(r.objects_touched):
        o2 = re.sub(r'\s*\(.*?\)', '', o).strip().lower()
        t = bo2t.get(o2) or bom_map.get(o2) or (snake(o2) if snake(o2) in known else None)
        if t: O.append(dict(bp_id=bp, table_name=t, access='touches'))
    for _, s in st.iterrows():
        S.append(dict(bp_id=bp, step_order=str(s.step_order), step_type=clean(s.step_type), step_name=clean(s.step_name), group=clean(s.typical_security_group)))
links = pd.read_csv(snapshot.path('hr', 'data/bp_op_links.csv'))
for r in links[links.op_id.notna() & links.bp_id.notna() & links.confidence.isin(['high','medium'])].itertuples():
    A.append(dict(bp_id=r.bp_id, op_id=r.op_id))
for r in pd.read_csv(snapshot.path('hr', 'data/security_groups_hr.csv')).itertuples():
    G.append(dict(group_name=r.group_name, area='HR', group_type=clean(r.group_type), typical_domains=j(r.typical_domains), typical_processes=j(r.typical_bp_actions), source='hr-kb'))

# ---------- Finance & PSA (shared layout) ----------
for area, d in (('Finance', 'finance'), ('PSA', 'psa')):
    bps = pd.read_csv(snapshot.path(d, 'business_processes/business_processes.csv'))
    sec = pd.read_csv(snapshot.path(d, 'security/bp_security.csv'))
    alias = pd.read_csv(snapshot.path(d, 'bp_aliases.csv')) if snapshot.has(d, 'bp_aliases.csv') else pd.DataFrame(columns=['alias_bp_id','canonical_bp_id'])
    amap = {a: c for a, c in zip(alias.alias_bp_id, alias.canonical_bp_id) if isinstance(c, str) and c}
    canon = lambda b: amap.get(b, b)
    secd = {canon(r.bp_id): r for r in sec.itertuples()}
    seen = set()
    for r in bps.itertuples():
        bp = canon(r.bp_id); seen.add(bp)
        s = secd.get(bp)
        a = area
        if area == 'Finance' and getattr(r, 'scope', '') == 'psa_owned': a = 'PSA'
        # tenant_* columns hold security config read from the demo tenant: never published (SEC-003).
        init = j(getattr(s, 'initiating_groups', '') if s is not None else r.initiators)
        appr = j(getattr(s, 'approving_groups', '') if s is not None else '')
        src = clean(r.source)
        if src.startswith('tenant'):
            # Row exists only because the demo tenant has a BP security policy for it: keep the Workday-delivered
            # BP type name, drop the tenant's group assignments (SEC-003, cleared with its reason in pipeline/publish_clearances.json).
            init, appr, src = '', '', 'Workday-delivered BP type (tenant security groups not published)'
        else:
            init = init or j(r.initiators)
        P.append(dict(bp_id=bp, name=clean(r.bp_name) or bp.replace('_',' ').title(), area=a, subarea=clean(r.subdomain).replace('_',' ').title(), purpose=clean(r.purpose),
            initiators=init, approvers=appr, steps=clean(r.typical_steps), source=f'{KB_LABEL[d]}: {src}', confidence=''))
    # BPs known only from the demo tenant's BP security policies (finance). Only the Workday-delivered
    # BP type name and functional area are kept (identical in every tenant); the tenant's group
    # assignments are dropped (SEC-003, cleared in pipeline/publish_clearances.json).
    for r in sec.itertuples():
        bp = canon(r.bp_id)
        if bp in seen: continue
        seen.add(bp)
        tenant_only = 'tenant' in clean(r.source) and 'docs' not in clean(r.source)
        P.append(dict(bp_id=bp, name=clean(getattr(r,'tenant_bp_type','')) or clean(r.bp_name) or bp.replace('_',' ').title(), area=area,
            subarea=clean(getattr(r,'tenant_functional_area','')) or clean(r.subdomain).replace('_',' ').title(), purpose='',
            initiators=j(getattr(r,'initiating_groups','') or getattr(r,'initiators','')), approvers=j(getattr(r,'approving_groups','')),
            steps='', source=f'{KB_LABEL[d]}: ' + ('Workday-delivered BP type (tenant security groups not published)' if tenant_only else clean(r.source)), confidence=''))
    for r in pd.read_csv(snapshot.path(d, 'business_processes/bp_object_map.csv')).itertuples():
        if r.table_id in known: O.append(dict(bp_id=canon(r.bp_id), table_name=r.table_id, access=clean(r.access)))
    ops = pd.read_csv(snapshot.path(d, 'apis/operations.csv'))
    for r in ops.itertuples():
        for b in split(r.related_bp_id): A.append(dict(bp_id=canon(b), op_id=r.op_id))
    chain = pd.read_csv(snapshot.path(d, f'{d}_chain.csv'))
    for r in chain[chain.bp_id.notna() & chain.op_id.notna()].itertuples():
        for o in split(r.op_id): A.append(dict(bp_id=canon(r.bp_id), op_id=o))
        if r.table_id in known: O.append(dict(bp_id=canon(r.bp_id), table_name=r.table_id, access=clean(getattr(r,'bp_access','')) or 'touches'))
    for r in pd.read_csv(snapshot.path(d, 'security/security_groups.csv')).itertuples():
        G.append(dict(group_name=r.group_name, area=area, group_type=clean(r.group_type),
            typical_domains=j(getattr(r,'typical_domains','')), typical_processes=j(getattr(r,'typical_bps','') or getattr(r,'typical_responsibilities','')), source=KB_LABEL[d]))

Pdf = pd.DataFrame(P).drop_duplicates('bp_id')
Odf = pd.DataFrame(O).drop_duplicates(['bp_id','table_name'])
Adf = pd.DataFrame(A).dropna().drop_duplicates()
Gdf = pd.DataFrame(G).drop_duplicates(['group_name','area'])
Sdf = pd.DataFrame(S)
# MAP-023: a process with no published group says why ("not documented" + reason), never a blank cell.
FACT_STATUS = {kb: coverage.process_status(kb, snapshot.kb_dir(kb)) for kb in KB_LABEL}
LABEL_KB = {v: k for k, v in KB_LABEL.items()}
def _status(row, col, fact):
    if row[col]:
        return 'known', ''
    st = FACT_STATUS[LABEL_KB[row['source'].split(':', 1)[0]]].get(row['bp_id'], {}).get(fact, {})
    return 'not_known', st.get('reason') or 'no_documentation_source'
for col, fact in (('initiators', 'initiate_groups'), ('approvers', 'approve_groups')):
    st = Pdf.apply(lambda r: _status(r, col, fact), axis=1)
    Pdf[f'{col}_status'] = [x[0] for x in st]
    Pdf[f'{col}_reason'] = [x[1] for x in st]
Pdf['n_tables'] = Pdf.bp_id.map(Odf.groupby('bp_id').table_name.nunique()).fillna(0).astype(int)
Pdf['n_apis'] = Pdf.bp_id.map(Adf.groupby('bp_id').op_id.nunique()).fillna(0).astype(int)
for n, f in [('processes', Pdf), ('process_tables', Odf), ('process_apis', Adf), ('security_groups', Gdf), ('process_steps', Sdf)]:
    f.to_parquet(f'{out}/{n}.parquet', index=False, compression='zstd')
print(Pdf.groupby('area').size().to_dict(), len(Odf), len(Adf), len(Gdf), len(Sdf))
