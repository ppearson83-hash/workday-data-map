"""Merge the HR / Finance / PSA knowledge bases into unified Parquet files.
Reads the pinned snapshot (kb/snapshot/) through kb.snapshot, never the masters.
Usage: python3 pipeline/processes.py <out data dir>"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from kb import coverage, snapshot, provenance as pv
out = sys.argv[1]
KB_LABEL = {'hr': 'hr-kb', 'finance': 'finance-kb', 'psa': 'psa-kb'}
tables = pd.read_parquet(f'{out}/tables.parquet')
known = set(tables.table_name)
bo2t = {str(b).lower(): t for t, b in zip(tables.table_name, tables.business_object)}
def snake(s): return re.sub(r'[^a-z0-9]+', '_', str(s).lower()).strip('_')
# FIN-024: 'none documented' is a KB literal meaning no group is named, so it is never a group (MAP-023 says not_known).
def split(s, sep=r'\s*[|;]\s*'): return [x.strip() for x in re.split(sep, str(s)) if x and x.strip() and str(s) != 'nan' and x.strip().lower() != 'none documented']
def j(x): return '; '.join(split(x))
def clean(v): return '' if pd.isna(v) else str(v)
# MAP-004: every row says where it came from (source) and how sure we are (confidence); kb/provenance.py has the rule.
def tag(src_text, stated=None, source=None):
    src = source or pv.source_of(src_text)
    return dict(source=src, confidence=pv.confidence_of(src, src_text, stated))
HR_LINK_SRC = {'bp_file': 'workday_docs', 'ws_catalog': 'public_api_directory'}   # same as mcp/build_bundle.py
P, O, A, G, S = [], [], [], [], []

# ---------- HR ----------
h = pd.read_csv(snapshot.path('hr', 'data/business_processes_hr.csv'))
steps = pd.read_csv(snapshot.path('hr', 'data/bp_steps_hr.csv'))
bom = pd.read_csv(snapshot.path('hr', 'data/business_object_map.csv'))
bom_map = {str(b).lower(): t for b, t in zip(bom.business_object, bom.table) if isinstance(t, str)}
bom_conf = {str(b).lower(): c for b, t, c in zip(bom.business_object, bom.table, bom.confidence) if isinstance(t, str)}
for r in h.itertuples():
    bp = r.bp_id   # canonical bp_id (KB contract); bp_name is the display name
    st = steps[steps.bp_id == bp].sort_values('step_order')
    P.append(dict(bp_id=bp, name=r.bp_name, area='HR', subarea=clean(r.hr_area), purpose=clean(r.purpose),
        initiators=j(r.initiating_security_groups), approvers=j(r.approval_security_groups),
        steps=' > '.join(st.step_name.astype(str)) or clean(r.subprocesses), kb='hr', source_note='docs/general knowledge',
        **tag('docs/general knowledge', clean(r.confidence))))
    for o in split(r.objects_touched):
        o2 = re.sub(r'\s*\(.*?\)', '', o).strip().lower()
        # The process names a business object; the table is found by name: catalog business object (medium),
        # the HR KB's curated business_object_map (its own confidence), or the snake_case name (low).
        t, conf = (bo2t[o2], 'medium') if o2 in bo2t else (bom_map[o2], bom_conf.get(o2)) if o2 in bom_map else \
            (snake(o2), 'low') if snake(o2) in known else (None, None)
        if t: O.append(dict(bp_id=bp, table_name=t, access='touches', kb='hr', source='inferred', confidence=pv.norm_confidence(conf) or 'low'))
    for _, s in st.iterrows():
        S.append(dict(bp_id=bp, step_order=str(s.step_order), step_type=clean(s.step_type), step_name=clean(s.step_name), group=clean(s.typical_security_group),
                      kb='hr', **tag('docs/general knowledge', clean(r.confidence))))
links = pd.read_csv(snapshot.path('hr', 'data/bp_op_links.csv'))
for r in links[links.op_id.notna() & links.bp_id.notna() & links.confidence.isin(['high','medium'])].itertuples():
    A.append(dict(bp_id=r.bp_id, op_id=r.op_id, kb='hr', source=HR_LINK_SRC.get(r.link_origin, 'inferred'), confidence=pv.norm_confidence(r.confidence)))
for r in pd.read_csv(snapshot.path('hr', 'data/security_groups_hr.csv')).itertuples():
    G.append(dict(group_name=r.group_name, area='HR', group_type=clean(r.group_type), typical_domains=j(r.typical_domains), typical_processes=j(r.typical_bp_actions),
                  kb='hr', **tag(clean(r.source))))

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
            prov = dict(source='tenant', confidence='high')   # the BP type exists in a real tenant (MAP-004)
        else:
            init = init or j(r.initiators)
            prov = tag(src)
        P.append(dict(bp_id=bp, name=clean(r.bp_name) or bp.replace('_',' ').title(), area=a, subarea=clean(r.subdomain).replace('_',' ').title(), purpose=clean(r.purpose),
            initiators=init, approvers=appr, steps=clean(r.typical_steps), kb=d, source_note=src, **prov))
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
            steps='', kb=d, source_note='Workday-delivered BP type (tenant security groups not published)' if tenant_only else clean(r.source),
            **(dict(source='tenant', confidence='high') if tenant_only else tag(clean(r.source)))))
    for r in pd.read_csv(snapshot.path(d, 'business_processes/bp_object_map.csv')).itertuples():
        if r.table_id in known: O.append(dict(bp_id=canon(r.bp_id), table_name=r.table_id, access=clean(r.access), kb=d, **tag(clean(r.source))))
    ops = pd.read_csv(snapshot.path(d, 'apis/operations.csv'))
    for r in ops.itertuples():
        for b in split(r.related_bp_id): A.append(dict(bp_id=canon(b), op_id=r.op_id, kb=d, **tag(clean(r.source), clean(r.confidence))))
    chain = pd.read_csv(snapshot.path(d, f'{d}_chain.csv'))
    for r in chain[chain.bp_id.notna() & chain.op_id.notna()].itertuples():
        # Same per-hop rule as the MCP bundle's chain rows: a high-confidence link is documented, anything else inferred.
        oc = pv.norm_confidence(r.op_confidence)
        for o in split(r.op_id): A.append(dict(bp_id=canon(r.bp_id), op_id=o, kb=d, source='workday_docs' if oc == 'high' else 'inferred', confidence=oc or 'low'))
        if r.table_id in known: O.append(dict(bp_id=canon(r.bp_id), table_name=r.table_id, access=clean(getattr(r,'bp_access','')) or 'touches', kb=d, source='inferred', confidence='low'))
    for r in pd.read_csv(snapshot.path(d, 'security/security_groups.csv')).itertuples():
        G.append(dict(group_name=r.group_name, area=area, group_type=clean(r.group_type),
            typical_domains=j(getattr(r,'typical_domains','')), typical_processes=j(getattr(r,'typical_bps','') or getattr(r,'typical_responsibilities','')), kb=d, **tag(clean(r.source))))

def strongest_first(df):   # dedupe keeps the best-evidenced row (MAP-004), ties in input order
    return df.assign(_r=[pv.rank(s, c) for s, c in zip(df.source, df.confidence)]).sort_values('_r', kind='stable').drop(columns='_r')
Pdf = pd.DataFrame(P).drop_duplicates('bp_id')
Odf = strongest_first(pd.DataFrame(O)).drop_duplicates(['bp_id','table_name']).sort_index()
Adf = pd.DataFrame(A).dropna(subset=['bp_id', 'op_id'])
Adf['confidence'] = Adf.confidence.fillna('low')
Adf = strongest_first(Adf).drop_duplicates(['bp_id', 'op_id']).sort_index()
Gdf = pd.DataFrame(G).drop_duplicates(['group_name','area'])
Sdf = pd.DataFrame(S)
# MAP-023: a process with no published group says why ("not documented" + reason), never a blank cell.
FACT_STATUS = {kb: coverage.process_status(kb, snapshot.kb_dir(kb)) for kb in KB_LABEL}
def _status(row, col, fact):
    if row[col]:
        return 'known', ''
    st = FACT_STATUS[row['kb']].get(row['bp_id'], {}).get(fact, {})
    return 'not_known', st.get('reason') or 'no_documentation_source'
for col, fact in (('initiators', 'initiate_groups'), ('approvers', 'approve_groups')):
    st = Pdf.apply(lambda r: _status(r, col, fact), axis=1)
    Pdf[f'{col}_status'] = [x[0] for x in st]
    Pdf[f'{col}_reason'] = [x[1] for x in st]
Pdf['n_tables'] = Pdf.bp_id.map(Odf.groupby('bp_id').table_name.nunique()).fillna(0).astype(int)
Pdf['n_apis'] = Pdf.bp_id.map(Adf.groupby('bp_id').op_id.nunique()).fillna(0).astype(int)
# MAP-004: a process is graded like a chain row, from its own source and its best table and operation links.
best_link = lambda df: {b: pv.best(zip(g.source, g.confidence))[0] for b, g in df.groupby('bp_id')}
BT, BA = best_link(Odf), best_link(Adf)
Pdf['evidence_grade'] = [pv.grade(dict(bp=s, table_to_bp=BT.get(b), bp_to_op=BA.get(b))) for b, s in zip(Pdf.bp_id, Pdf.source)]
for n, f in [('processes', Pdf), ('process_tables', Odf), ('process_apis', Adf), ('security_groups', Gdf), ('process_steps', Sdf)]:
    f.to_parquet(f'{out}/{n}.parquet', index=False, compression='zstd')
print(Pdf.groupby('area').size().to_dict(), len(Odf), len(Adf), len(Gdf), len(Sdf))
