"""Build mcp/data/map.json.gz: the read-only bundle the MCP server answers from.

Inputs: data/*.parquet (the map) and the HR and PSA knowledge bases from the
pinned snapshot (kb/snapshot/, read through kb.snapshot). Needs: pip install duckdb pandas

Every row in the bundle carries `source`, one of:
  catalog              Workday Data Cloud catalog export (tables, columns, FKs, domains)
  public_api_directory Workday web service operation catalogue (via the Workday MCP tool list)
  workday_docs         stated in Workday documentation (as recorded by the KB authors)
  inferred             derived by name matching, heuristics or general knowledge
A chain row takes the weakest source of its hops; `hops` keeps the per-hop source.
"""
import duckdb, pandas as pd, json, gzip, hashlib, re, sys, os, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, 'data')
sys.path.insert(0, ROOT)
from kb import snapshot  # noqa: E402  the one module that knows where the knowledge bases live
OUT = os.path.join(ROOT, 'mcp', 'data', 'map.json.gz')
RANK = {'catalog': 0, 'public_api_directory': 1, 'workday_docs': 2, 'inferred': 3}


def weakest(*s):
    s = [x for x in s if x]
    return max(s, key=lambda x: RANK[x]) if s else 'inferred'


def split(v, sep):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return []
    return [x.strip() for x in str(v).split(sep) if x.strip()]


def nn(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if hasattr(v, 'item'):
        v = v.item()
    return v


def q(sql):
    return duckdb.sql(sql.replace('$D', D)).df()


def snake(s):
    return re.sub(r'[^a-z0-9]+', '_', str(s).lower()).strip('_')


# ---------- catalog layer -------------------------------------------------
tables = q("select * from '$D/tables.parquet' order by table_name")
columns = q("select * from '$D/columns.parquet' order by table_name, ordinal")
rels = q("select * from '$D/relationships.parquet' order by from_table, from_column, to_table")
doms = q("select * from '$D/domains.parquet' order by domain, table_name, column_name")
apis = q("select * from '$D/apis.parquet' order by name")
table_ids = set(tables.table_name)
op_ids = set(apis.name)
op_by_key = {}
for _n, _seg in zip(apis.name, apis.segment):
    _s = snake(_seg)
    op_by_key[f"{_s}.{(_n[len(_s) + 1:] if _n.startswith(_s + '_') else _n).lower()}"] = _n

B = {}
B['tables'] = [dict(id=r.table_name, business_object=r.business_object, area=r.area, subarea=r.subarea,
                    n_columns=int(r.n_columns), n_fk=int(r.n_fk), pk=r.pk, domains=list(r.domains),
                    inbound=int(r.inbound), outbound=int(r.outbound), source='catalog')
               for r in tables.itertuples()]
B['columns'] = [dict(id=f'{r.table_name}.{r.column_name}', table=r.table_name, column=r.column_name, field=r.field,
                     data_type=r.data_type, key=nn(r.key), description=nn(r.description),
                     domains=list(r.column_domains), ref_tables=list(r.ref_tables), source='catalog')
                for r in columns.itertuples()]
B['relationships'] = [dict(id=f'{r.from_table}.{r.from_column}->{r.to_table}', from_table=r.from_table,
                           from_column=r.from_column, to_table=r.to_table, many=bool(r.many),
                           polymorphic=bool(r.polymorphic), source='catalog')
                      for r in rels.itertuples()]
B['domains'] = [dict(id=f'{r.domain}|{r.table_name}|{nn(r.column_name) or ""}', domain=r.domain, kind=r.kind,
                     level=r.level, table=r.table_name, column=nn(r.column_name), source='catalog')
                for r in doms.itertuples()]
B['operations'] = [dict(id=r.name, segment=r.segment, read_only=bool(r.read_only), verb=r.verb, object=r.object,
                        area=r.area, tables=list(r.tables), source='public_api_directory',
                        table_match_source='inferred')
                   for r in apis.itertuples()]


def resolve_op(service_dot_op):
    """'Resource_Management.Submit_Project' -> 'resource_management_submit_project' if it exists."""
    if not service_dot_op:
        return None
    # KB contract op_id: <Service>.<Operation>, the Operation being the tool name without
    # the segment prefix (REST tools like Projects.create_projects_plan_phases keep theirs).
    service, _, op = service_dot_op.partition('.')
    return op_by_key.get(f"{snake(service)}.{op.lower()}")


# ---------- business processes ---------------------------------------------
bps = []
hr = json.load(open(snapshot.path('hr', 'data/business_processes_hr.json')))
for b in hr:
    sec = b.get('security') or {}
    bps.append(dict(id='hr:' + b['bp_id'], name=b['bp_name'], kb='hr', area=b.get('hr_area'),
                    purpose=b.get('purpose'), initiators=sec.get('initiate', []), approvers=sec.get('approve', []),
                    viewers=sec.get('view', []), aliases=[], source='workday_docs', groups_source='inferred',
                    confidence=b.get('confidence')))
pbp = pd.read_csv(snapshot.path('psa', 'business_processes/business_processes.csv'))
psec = pd.read_csv(snapshot.path('psa', 'security/bp_security.csv')).set_index('bp_id')
alias = pd.read_csv(snapshot.path('psa', 'bp_aliases.csv'))
for r in pbp.itertuples():
    s = psec.loc[r.bp_id] if r.bp_id in psec.index else None
    bps.append(dict(id='psa:' + r.bp_id, name=r.bp_name, kb='psa', area=r.subdomain, purpose=nn(r.purpose),
                    initiators=split(s.initiating_groups, '|') if s is not None else split(r.initiators, '|'),
                    approvers=split(s.approving_groups, '|') if s is not None else [],
                    viewers=split(s.view_groups, '|') if s is not None else [],
                    aliases=sorted(alias[alias.canonical_bp_id == r.bp_id].alias_bp_id.tolist()),
                    source='workday_docs' if 'workday_docs' in str(r.source) or 'workday_docs' in str(
                        getattr(s, 'source', '')) else 'inferred',
                    groups_source='inferred', confidence=None))
B['business_processes'] = bps
bp_by_psa = {b['id'][4:]: b for b in bps if b['kb'] == 'psa'}
alias_map = dict(zip(alias.alias_bp_id, alias.canonical_bp_id))

# ---------- chains: table -> business process -> operation -> security domain ----
tdom = {t['id']: t['domains'] for t in B['tables']}
chain = []

# HR: bp->table from KB graph ('touches', inferred via business object), bp->op from bp_op_links.csv
edges = pd.read_csv(snapshot.path('hr', 'data/kb_graph_edges.csv'))
touches = edges[edges.rel == 'touches']
links = pd.read_csv(snapshot.path('hr', 'data/bp_op_links.csv'))
links = links[links.op_id.notna() & links.bp_id.notna() & ~links.status.isin(['no_op_named', 'not_found'])]
LINK_SRC = {'bp_file': 'workday_docs', 'ws_catalog': 'public_api_directory'}
for (bp_id, bp_name), g in links.groupby(['bp_id', 'bp_name'], sort=True):
    tabs = sorted(touches[touches.src == f'bp:{bp_id}'].dst.str[6:].unique())
    for t in tabs or [None]:
        for r in g.itertuples():
            op_wws = r.op_id   # canonical <Service>.<Operation>
            op_link_src = LINK_SRC.get(r.link_origin, 'inferred') if r.confidence != 'low' else 'inferred'
            hops = dict(table='catalog' if t in table_ids else 'inferred',
                        table_to_bp='inferred', bp='workday_docs',
                        bp_to_op=op_link_src,
                        op='public_api_directory' if r.matched_tool_name in op_ids else 'inferred',
                        domains='catalog')
            chain.append(dict(kb='hr', table=t, bp_id='hr:' + bp_id, bp_name=bp_name, access=None,
                              op_id=nn(r.matched_tool_name), op_wws=op_wws, op_confidence=r.confidence,
                              link_status=r.status, domains=tdom.get(t, []), hops=hops,
                              source=weakest(*hops.values())))

# PSA: psa_chain.csv as-is (one row per table x bp x op)
pc = pd.read_csv(snapshot.path('psa', 'psa_chain.csv'))
for r in pc.itertuples():
    bpid = alias_map.get(nn(r.bp_id), nn(r.bp_id))
    op = nn(r.op_id)
    opn = resolve_op(op)
    hops = dict(table='catalog' if r.table_id in table_ids else 'inferred', table_to_bp='inferred',
                bp=(bp_by_psa[bpid]['source'] if bpid in bp_by_psa else 'inferred') if bpid else None,
                bp_to_op=('workday_docs' if r.op_confidence == 'high' else 'inferred') if op else None,
                op=('public_api_directory' if opn else 'inferred') if op else None,
                domains='catalog')
    hops = {k: v for k, v in hops.items() if v}
    chain.append(dict(kb='psa', table=r.table_id, bp_id=('psa:' + bpid) if bpid else None,
                      bp_name=bp_by_psa[bpid]['name'] if bpid in bp_by_psa else bpid, access=nn(r.bp_access),
                      op_id=opn, op_wws=op, op_confidence=nn(r.op_confidence), link_status=None,
                      domains=split(r.table_domains, '|'), hops=hops, source=weakest(*hops.values())))
for i, c in enumerate(chain):
    c['id'] = f"{c['kb']}:{c['table'] or '-'}>{c['bp_id'] or '-'}>{c['op_wws'] or '-'}"
B['chain'] = chain

# ---------- security groups ------------------------------------------------
dg = []
for r in pd.read_csv(snapshot.path('hr', 'data/security_domains_hr.csv')).itertuples():
    for acc, col in (('view', r.typical_groups_view), ('modify', r.typical_groups_modify)):
        for g in split(col, '|'):
            dg.append(dict(domain=r.domain, group=g, access=acc, kb='hr'))
for r in pd.read_csv(snapshot.path('psa', 'security/domains.csv')).itertuples():
    for g in split(r.typical_security_groups, '|'):
        dg.append(dict(domain=r.domain_id, group=g, access=snake(r.access_type_typical or 'view')[:40], kb='psa'))
for d in dg:
    d['id'] = f"{d['kb']}:{d['domain']}|{d['group']}|{d['access']}"
    d['source'] = 'inferred'
B['domain_groups'] = sorted({d['id']: d for d in dg}.values(), key=lambda d: d['id'])
groups = []
for r in pd.read_csv(snapshot.path('hr', 'data/security_groups_hr.csv')).itertuples():
    groups.append(dict(id='hr:' + r.group_name, name=r.group_name, kb='hr', group_type=r.group_type,
                       source='workday_docs' if 'doc.workday.com' in str(r.source) else 'inferred'))
for r in pd.read_csv(snapshot.path('psa', 'security/security_groups.csv')).itertuples():
    groups.append(dict(id='psa:' + r.group_name, name=r.group_name, kb='psa', group_type=r.group_type,
                       source='workday_docs' if 'workday_docs' in str(r.source) else 'inferred'))
B['security_groups'] = groups

# ---------- target schema --------------------------------------------------
tg = []
for r in pd.read_csv(snapshot.path('hr', 'data/target_schema_mapping.csv')).itertuples():
    for wt in split(r.workday_table_or_object, '+'):
        wt = snake(wt.split('(')[0])
        tg.append(dict(kb='hr', workday_table=wt, target_table=r.target_table, notes=nn(r.target_columns_notes),
                       transform=nn(r.transform_rule), phase=nn(r.phase)))
sql = open(snapshot.path('psa', 'data_model/postgres_schema.sql')).read()
for m in re.finditer(r"COMMENT ON TABLE (\w+) IS '((?:[^']|'')*)'", sql):
    tgt, txt = m.group(1), m.group(2).replace("''", "'")
    w = re.search(r'Workday:\s*([^.]*)', txt)
    names = re.findall(r'\b([a-z][a-z0-9_]+)\b', w.group(1)) if w else []
    hits = [n for n in names if n in table_ids]
    for wt in hits or [None]:
        tg.append(dict(kb='psa', workday_table=wt, target_table=tgt, notes=txt, transform=None, phase=None))
for t in tg:
    t['id'] = f"{t['kb']}:{t['workday_table'] or '-'}=>{t['target_table']}"
    t['source'] = 'inferred'
    t['workday_table_in_catalog'] = t['workday_table'] in table_ids
B['target_schema'] = tg

# ---------- version + write ------------------------------------------------
body = json.dumps(B, sort_keys=True, separators=(',', ':'), default=str)
digest = hashlib.sha256(body.encode()).hexdigest()[:10]
B['meta'] = dict(map_version=f'map-{digest}', # Source export date, not today's date, so rebuilds are byte-identical (CI drift check).
                 built_at=max(v['export_date'] for v in json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'pipeline', 'source', 'SOURCES.json'))).values()),
                 counts={k: len(v) for k, v in B.items() if isinstance(v, list)},
                 kb_snapshots=snapshot.hashes(),  # same values as data/manifest.json knowledge_bases.*.sha256
                 sources=dict(catalog='Workday Data Cloud Core Workday Catalog export (data/*.parquet)',
                              public_api_directory='Workday web service operation catalogue (data/apis.parquet)',
                              workday_docs='Stated in Workday documentation per the HR/PSA knowledge bases',
                              inferred='Derived by name matching, heuristics or general knowledge; verify before relying on it'))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with gzip.GzipFile(OUT, 'wb', mtime=0) as f:
    f.write(json.dumps(B, separators=(',', ':'), default=str).encode())
print(OUT, os.path.getsize(OUT), B['meta']['map_version'], B['meta']['counts'])
