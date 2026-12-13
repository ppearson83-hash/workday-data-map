"""Build mcp/data/map.json.gz: the read-only bundle the MCP server answers from.

Inputs: data/*.parquet (the map) and the HR, PSA and Finance knowledge bases from the
pinned snapshot (kb/snapshot/, read through kb.snapshot and checked against each kb_manifest.json).
Needs: pip install duckdb pandas

Ids follow kb/kb-contract.md: bp_id (snake_case), op_id (Service.Operation), table_id (catalog name).
Finance rows also carry fact_origin (catalog, workday_docs, public_api_directory, inferred) and
in_workday_docs: false when the Finance KB knows the BP type only from a tenant read. No tenant values
(groups, counts, names) are carried; kb.refresh strips them from the snapshot (SEC-003).

Every row in the bundle carries `source`, one of:
  catalog              Workday Data Cloud catalog export (tables, columns, FKs, domains)
  public_api_directory Workday web service operation catalogue (via the Workday MCP tool list)
  workday_docs         stated in Workday documentation (as recorded by the KB authors)
  inferred             derived by name matching, heuristics or general knowledge
A chain row keeps one source per hop in `hops` (table, table_to_bp, bp, bp_to_op, op, domains), an
`evidence_grade` (A-D) computed from them and a `confidence` for its process-to-operation link, by the rule in
kb/kb-contract.md section 5 (kb/provenance.py). Its `source` is the weakest hop, kept for clients that read only
`source`; rank and filter chain rows by evidence_grade (MAP-004).
"""
import duckdb, pandas as pd, json, gzip, hashlib, re, sys, os, datetime, base64

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, 'data')
sys.path.insert(0, ROOT)
from kb import coverage, snapshot, keys, provenance  # noqa: E402  snapshot: the one module that knows where the knowledge bases live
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
# ---------- knowledge bases, read through their kb_manifest.json --------------
KB_FILES = {  # what the bundle reads from each snapshot (every file must be listed in that KB's manifest)
    'hr': ['data/business_processes_hr.json', 'data/bp_op_links.csv', 'data/kb_graph_edges.csv',
           'data/security_domains_hr.csv', 'data/security_groups_hr.csv', 'data/target_schema_mapping.csv',
           'data/web_services_hr.csv'],
    'psa': ['business_processes/business_processes.csv', 'security/bp_security.csv', 'psa_chain.csv',
            'security/domains.csv', 'security/security_groups.csv', 'data_model/postgres_schema.sql',
            'apis/operations.csv', 'bp_aliases.csv', 'business_processes/bp_object_map.csv'],
    'finance': ['business_processes/business_processes.csv', 'security/bp_security.csv', 'finance_chain.csv',
                'security/security_groups.csv', 'data_model/postgres_schema.sql', 'apis/operations.csv',
                'business_processes/bp_object_map.csv'],
}
CHAIN_FILE = {'hr': 'data/bp_op_links.csv', 'psa': 'psa_chain.csv', 'finance': 'finance_chain.csv'}
MANIFEST = {kb: {f['path']: f for f in snapshot.manifest(kb)['files']} for kb in KB_FILES}
for kb, files in KB_FILES.items():
    for rel in files:
        assert rel in MANIFEST[kb], f'{kb}/{rel} is not listed in kb/snapshot/{kb}/kb_manifest.json'


def kb_csv(kb, rel):
    """A KB CSV, read through kb.snapshot (hash-checked) and checked against the manifest's row count."""
    assert rel in KB_FILES[kb], f'{kb}/{rel}: add it to KB_FILES'
    df = pd.read_csv(snapshot.path(kb, rel), dtype=str, keep_default_na=False)
    want = MANIFEST[kb][rel]['rows']
    assert len(df) == want, f'{kb}/{rel}: {len(df)} rows read, manifest says {want}'
    return df


def kb_text(kb, rel):
    assert rel in KB_FILES[kb], f'{kb}/{rel}: add it to KB_FILES'
    return open(snapshot.path(kb, rel), encoding='utf-8').read()


def blank(v):
    return None if v is None or v == '' else v


# Validator result per KB (kb/reports/<kb>.json, regenerated by CI). Rows from a KB with errors say so
# (kb_conformant: false); since MAP-017 HR, PSA and Finance all have none.
KB_ERRORS = {kb: json.load(open(os.path.join(ROOT, 'kb', 'reports', f'{kb}.json')))['summary']['errors'] for kb in KB_FILES}
KB_OK = {kb: n == 0 for kb, n in KB_ERRORS.items()}

# ---------- contract ids (kb/kb-contract.md) -----------------------------------
REGISTRY = set(pd.read_csv(os.path.join(ROOT, 'kb', 'bp_registry.csv'), dtype=str).bp_id)
_al = pd.read_csv(os.path.join(ROOT, 'kb', 'bp_aliases.csv'), dtype=str, keep_default_na=False)
BP_ALIAS = {(r.source_kb, r.alias): r.canonical_bp_id for r in _al.itertuples()}


def canon_bp(kb, v):
    """The contract bp_id for a value a KB used (name or id)."""
    if not v:
        return None
    if v in REGISTRY:
        return v
    if (kb, v) in BP_ALIAS:
        return BP_ALIAS[(kb, v)]
    return keys.bp_id_from_name(v)


def service(segment):
    """Contract Service part: catalog segment, runs of spaces/punctuation -> '_', capitalisation kept."""
    return re.sub(r'[^A-Za-z0-9]+', '_', segment).strip('_')


# catalog operation name <-> contract op_id. Key: lower(slug(Service)) + '.' + lower(Operation), as kb.keys.Resolver,
# with runs of characters an op_id cannot hold folded to '_' (a few catalog names hold spaces: 'create_Prism Analytics_buckets').
def opnorm(op):
    return re.sub(r'[^a-z0-9-]+', '_', op.lower()).strip('_')


OPKEY = {}      # key -> catalog name
CAT_SEG = {}    # catalog name -> (segment, operation part)
for r in apis.itertuples():
    seg = keys.slug(r.segment)
    op = r.name[len(seg) + 1:] if r.name.startswith(seg + '_') else r.name
    OPKEY[f'{seg}.{opnorm(op)}'] = r.name
    CAT_SEG[r.name] = (r.segment, op)


def op_key(op_id):
    s, o = op_id.split('.', 1)
    return f'{keys.slug(s)}.{opnorm(o)}'


def catalog_op(op_id):
    """Catalog tool name (apis.name) a contract op_id resolves to, or None."""
    return OPKEY.get(op_key(op_id)) if op_id and '.' in op_id else None


# Workday spelling of each operation, taken from the KBs (Finance first: it conforms), else derived.
SPELL = {}
for kb in ('finance', 'psa'):
    for v in kb_csv(kb, 'apis/operations.csv').op_id:
        if v and catalog_op(v) and keys.check_format('op_id', v) is None:
            SPELL.setdefault(op_key(v), v)
for kb, col in (('finance', 'op_id'), ('psa', 'op_id')):
    for v in kb_csv(kb, CHAIN_FILE[kb])[col]:
        if v and catalog_op(v) and keys.check_format('op_id', v) is None:
            SPELL.setdefault(op_key(v), v)
for r in kb_csv('hr', 'data/web_services_hr.csv').itertuples():
    if r.tool_name in CAT_SEG:
        seg, op = CAT_SEG[r.tool_name]
        cand = f"{service(seg)}.{re.sub(r'[^A-Za-z0-9-]+', '_', r.title).strip('_')}"
        if op_key(cand) == f'{keys.slug(seg)}.{opnorm(op)}' and keys.check_format('op_id', cand) is None:
            SPELL.setdefault(op_key(cand), cand)


def contract_op(name):
    """(contract op_id, spelling) for a catalog tool name. spelling: 'kb' if a KB spells it, else 'derived'."""
    seg, op = CAT_SEG[name]
    k = f'{keys.slug(seg)}.{opnorm(op)}'
    if k in SPELL:
        return SPELL[k], 'kb'
    return f"{service(seg)}.{'_'.join(w[:1].upper() + w[1:] for w in re.split(r'[^A-Za-z0-9-]+', op) if w)}", 'derived'


B['operations'] = []
for r in apis.itertuples():
    oid, spelling = contract_op(r.name)
    B['operations'].append(dict(id=oid, op_id=oid, catalog_name=r.name, op_id_spelling=spelling, segment=r.segment,
                                read_only=bool(r.read_only), verb=r.verb, object=r.object, area=r.area,
                                tables=list(r.tables), source='public_api_directory', table_match=r.table_match,
                                table_match_source=r.source, table_match_confidence=r.confidence))
assert len({o['id'] for o in B['operations']}) == len(B['operations']), 'contract op ids collide'
assert all(keys.check_format('op_id', o['id']) is None for o in B['operations']), 'op id not in contract format'


def origins(v):
    """Where a Finance KB fact came from, from its source text. Only the published origins are named; a fact
    the KB read from a tenant shows as in_workday_docs: false on its row (the tenant word is not carried, SEC-003)."""
    s = str(v or '').lower()
    out = [o for o in ('catalog', 'workday_docs', 'public_api_directory', 'inferred') if o in s]
    return out or ['inferred']


def in_docs(v):
    return 'workday_docs' in str(v or '').lower()


# ---------- business processes ---------------------------------------------
# Row id is '<kb>/<bp_id>': the same contract bp_id can appear in several KBs (e.g. assign_roles).
bps = []
for b in json.load(open(snapshot.path('hr', 'data/business_processes_hr.json'))):
    sec = b.get('security') or {}
    bid = canon_bp('hr', b['bp_id'] or b['bp_name'])
    bps.append(dict(kb='hr', bp_id=bid, name=b['bp_name'], area=b.get('hr_area'), purpose=b.get('purpose'),
                    initiators=sec.get('initiate', []), approvers=sec.get('approve', []), viewers=sec.get('view', []),
                    policy_domain=None, source='workday_docs', groups_source='inferred', confidence=b.get('confidence')))
pbp = kb_csv('psa', 'business_processes/business_processes.csv')
psec = kb_csv('psa', 'security/bp_security.csv').set_index('bp_id')
for r in pbp.itertuples():
    s = psec.loc[r.bp_id] if r.bp_id in psec.index else None
    bps.append(dict(kb='psa', bp_id=canon_bp('psa', r.bp_id), name=r.bp_name, area=r.subdomain, purpose=blank(r.purpose),
                    initiators=split(s.initiating_groups, '|') if s is not None else split(r.initiators, '|'),
                    approvers=split(s.approving_groups, '|') if s is not None else [],
                    viewers=split(s.view_groups, '|') if s is not None else [], policy_domain=None,
                    source='workday_docs' if 'workday_docs' in str(r.source) or 'workday_docs' in str(
                        getattr(s, 'source', '')) else 'inferred',
                    groups_source='inferred', confidence=None))
fbp = kb_csv('finance', 'business_processes/business_processes.csv')
fsec = kb_csv('finance', 'security/bp_security.csv').set_index('bp_id')
# BP types the Finance KB knows only from a tenant read are left out of the bundle (no SEC-003 clearance
# covers mcp/data/map.json.gz for them). None of them is in finance_chain.csv.
F_TENANT_ONLY = {r.bp_id for r in fbp.itertuples()
                 if not in_docs(r.source) and fsec.loc[r.bp_id].in_docs != 'True'}
for r in fbp.itertuples():
    if r.bp_id in F_TENANT_ONLY:
        continue
    s = fsec.loc[r.bp_id]
    bp_from = origins(r.source)
    grp_from = origins(s.source)
    # Group columns hold only what Workday docs state: kb.refresh drops the tenant's groups (SEC-003).
    # Approve and view groups come from FIN-024 (docs, mostly group descriptions; see approving_basis /
    # view_basis); the literal 'none documented' means the docs name no group.
    fgroups = lambda v: [g for g in split(v, ' | ') if g != 'none documented']
    bps.append(dict(kb='finance', bp_id=r.bp_id, name=r.bp_name, area=r.subdomain, purpose=blank(r.purpose),
                    initiators=split(s.initiating_groups, ' | '),
                    approvers=fgroups(getattr(s, 'approving_groups', None)),
                    viewers=fgroups(getattr(s, 'view_groups', None)),
                    approve_basis=blank(getattr(s, 'approving_basis', None)), view_basis=blank(getattr(s, 'view_basis', None)),
                    # MAP-024: the Workday documentation page each group list was read from (public docs).
                    approve_citation=split(getattr(s, 'approving_source_url', None), ' | '),
                    view_citation=split(getattr(s, 'view_source_url', None), ' | '),
                    policy_domain=blank(s.bp_policy_domain),
                    source='workday_docs' if 'workday_docs' in bp_from else 'inferred',
                    groups_source='workday_docs' if split(s.initiating_groups, ' | ') and 'workday_docs' in grp_from else 'inferred',
                    fact_origin=sorted(set(bp_from) | set(grp_from)), in_workday_docs=in_docs(r.source) or s.in_docs == 'True',
                    confidence=None))
# MAP-023: every role says known or not_known with a reason, so an empty list never reads as "nobody".
FACT_STATUS = {kb: coverage.process_status(kb, snapshot.kb_dir(kb)) for kb in KB_FILES}
_raw_ids = {('hr', canon_bp('hr', b['bp_id'] or b['bp_name'])): b['bp_id'] for b in json.load(open(snapshot.path('hr', 'data/business_processes_hr.json')))}
_raw_ids.update({('psa', canon_bp('psa', r.bp_id)): r.bp_id for r in pbp.itertuples()})
for b in bps:
    st = FACT_STATUS[b['kb']].get(_raw_ids.get((b['kb'], b['bp_id']), b['bp_id']), {})
    gs = {}
    for role, key in (('initiate', 'initiators'), ('approve', 'approvers'), ('view', 'viewers')):
        if b[key]:
            gs[role] = dict(status='known', source=b['groups_source'] or 'inferred')
        else:
            reason = st.get(coverage.ROLE_FACT[role], {}).get('reason') or 'no_documentation_source'
            gs[role] = dict(status='not_known', reason=reason)
    b['group_status'] = gs
for b in bps:
    b['id'] = f"{b['kb']}/{b['bp_id']}"
    b['kb_conformant'] = KB_OK[b['kb']]
    b['bp_id_in_registry'] = b['bp_id'] in REGISTRY
assert len({b['id'] for b in bps}) == len(bps), 'duplicate business process rows'
B['business_processes'] = bps
# Iteration 1 ids (accepted as input for one version, answered with the contract id to use instead):
# HR ids were snake_case of the display name, PSA ids its own aliases (kb/bp_aliases.csv, alias_kind=id).
LEGACY_BP = {snake(b['name']): b['bp_id'] for b in bps if b['kb'] == 'hr' and snake(b['name']) != b['bp_id']}
LEGACY_BP.update({r.alias: r.canonical_bp_id for r in _al.itertuples() if r.alias_kind == 'id' and r.alias != r.canonical_bp_id})
# Iteration 1 PSA ids came from psa/bp_aliases.csv, scoped to PSA ('psa:assign_roles' meant edit_project).
LEGACY_BP_KB = {'psa': {r.alias_bp_id: canon_bp('psa', r.canonical_bp_id) for r in kb_csv('psa', 'bp_aliases.csv').itertuples()
                        if r.canonical_bp_id and r.alias_bp_id != canon_bp('psa', r.canonical_bp_id)}}
bp_name = {(b['kb'], b['bp_id']): b['name'] for b in bps}
assert not F_TENANT_ONLY & set(kb_csv('finance', 'finance_chain.csv').bp_id), 'a tenant-only Finance BP is in the chain'
bp_src = {(b['kb'], b['bp_id']): b['source'] for b in bps}

# ---------- chains: table -> business process -> operation -> security domain ----
# One bundle row per row of each KB's chain file (hr bp_op_links.csv, psa_chain.csv, finance_chain.csv).
tdom = {t['id']: t['domains'] for t in B['tables']}
chain = []
# MAP-004: a table -> process hop is as good as the KB's bp_object_map row for that pair (same rule as
# data/process_tables.parquet); a pair the map does not list stays inferred.
T2BP = {}
for _kb in ('psa', 'finance'):
    for r in kb_csv(_kb, 'business_processes/bp_object_map.csv').itertuples():
        k = (_kb, canon_bp(_kb, blank(r.bp_id)), blank(r.table_id))
        T2BP[k] = provenance.best([(T2BP.get(k), None), (provenance.source_of(r.source), None)])[0]

# HR: bp -> op from bp_op_links.csv; bp -> tables from the KB graph ('touches', inferred via business object)
edges = pd.read_csv(snapshot.path('hr', 'data/kb_graph_edges.csv'), dtype=str, keep_default_na=False)
touches = edges[edges.rel == 'touches']
LINK_SRC = {'bp_file': 'workday_docs', 'ws_catalog': 'public_api_directory'}
for r in kb_csv('hr', 'data/bp_op_links.csv').itertuples():
    bid = canon_bp('hr', r.bp_id or r.bp_name)
    tabs = sorted(touches[touches.src == f'bp:{bid}'].dst.str[6:].unique())
    op = r.op_id or None   # contract op_id since MAP-017 (kb.conform)
    if r.matched_tool_name in CAT_SEG:   # the KB matched a catalog tool: use that tool's contract op_id
        op = contract_op(r.matched_tool_name)[0]
    cat = catalog_op(op)
    has_op = r.status not in ('no_op_named', 'not_found') and op
    hops = dict(table='catalog' if tabs and all(t in table_ids for t in tabs) else 'inferred', table_to_bp='inferred',
                bp='workday_docs',
                bp_to_op=(LINK_SRC.get(r.link_origin, 'inferred') if r.confidence != 'low' else 'inferred') if has_op else None,
                op=('public_api_directory' if cat else 'inferred') if has_op else None, domains='catalog')
    hops = {k: v for k, v in hops.items() if v}
    chain.append(dict(kb='hr', table_id=None, table_ids=tabs, object_id=None, bp_id=bid, bp_name=r.bp_name, access=None,
                      op_id=op if has_op else None, catalog_op=cat if has_op else None, op_confidence=blank(r.confidence),
                      link_status=r.status, domains=sorted({d for t in tabs for d in tdom.get(t, [])}), hops=hops,
                      source=weakest(*hops.values())))

# PSA: psa_chain.csv as-is (one row per table x bp x op)
for r in kb_csv('psa', 'psa_chain.csv').itertuples():
    bid = canon_bp('psa', blank(r.bp_id))
    op = blank(r.op_id)
    cat = catalog_op(op)
    hops = dict(table='catalog' if r.table_id in table_ids else 'inferred', table_to_bp=T2BP.get(('psa', bid, r.table_id), 'inferred') if bid else None,
                bp=bp_src.get(('psa', bid), 'inferred') if bid else None,
                bp_to_op=('workday_docs' if r.op_confidence == 'high' else 'inferred') if op else None,
                op=('public_api_directory' if cat else 'inferred') if op else None, domains='catalog')
    hops = {k: v for k, v in hops.items() if v}
    chain.append(dict(kb='psa', table_id=r.table_id, table_ids=[r.table_id], object_id=None, bp_id=bid,
                      bp_name=bp_name.get(('psa', bid), bid), access=blank(r.bp_access), op_id=op, catalog_op=cat,
                      op_confidence=blank(r.op_confidence), link_status=None, domains=split(r.table_domains, '|'),
                      hops=hops, source=weakest(*hops.values())))

# Finance: finance_chain.csv as-is. Ids are already contract ids (validator: 0 errors), copied verbatim.
fbp_from = {r.bp_id: origins(r.source) for r in fbp.itertuples()}
fbp_docs = {b['bp_id']: b['in_workday_docs'] for b in bps if b['kb'] == 'finance'}
for r in kb_csv('finance', 'finance_chain.csv').itertuples():
    bid, op, tab = blank(r.bp_id), blank(r.op_id), blank(r.table_id)
    cat = catalog_op(op)
    hops = dict(table='catalog' if r.table_in_catalog == 'True' else 'inferred',
                table_to_bp=T2BP.get(('finance', bid, tab), 'inferred') if bid else None,
                bp=bp_src.get(('finance', bid), 'inferred') if bid else None,
                bp_to_op=('workday_docs' if r.op_confidence == 'high' else 'inferred') if op else None,
                op=('public_api_directory' if cat else 'inferred') if op else None,
                domains='catalog' if r.table_domains else None)
    hops = {k: v for k, v in hops.items() if v}
    origin = set(hops.values()) | set(fbp_from.get(bid, []))
    chain.append(dict(kb='finance', table_id=tab, table_ids=[tab] if tab else [], object_id=blank(r.object_id), bp_id=bid,
                      bp_name=bp_name.get(('finance', bid)) if bid else None, access=blank(r.bp_access), op_id=op,
                      catalog_op=cat, op_confidence=blank(r.op_confidence), link_status=None,
                      domains=split(r.table_domains, '|'), hops=hops, source=weakest(*hops.values()),
                      fact_origin=sorted(origin), in_workday_docs=fbp_docs.get(bid, True) if bid else True))
seen = {}
for c in chain:
    c['evidence_grade'] = provenance.grade(c['hops'])
    c['confidence'] = provenance.norm_confidence(c['op_confidence']) or 'low' if c['op_id'] else 'low'
    base = f"{c['kb']}/{c['table_id'] or c['object_id'] or '-'}>{c['bp_id'] or '-'}>{c['op_id'] or '-'}" + (f">{c['access']}" if c['access'] else '')
    seen[base] = seen.get(base, 0) + 1
    c['id'] = base if seen[base] == 1 else f'{base}#{seen[base]}'
    c['kb_conformant'] = KB_OK[c['kb']]
B['chain'] = chain
CHAIN_COUNTS = {kb: dict(file=CHAIN_FILE[kb], manifest_rows=MANIFEST[kb][CHAIN_FILE[kb]]['rows'],
                         bundle_rows=sum(1 for c in chain if c['kb'] == kb)) for kb in KB_FILES}
for kb, v in CHAIN_COUNTS.items():
    assert v['manifest_rows'] == v['bundle_rows'], (kb, v)

# ---------- security groups ------------------------------------------------
dg = []
for r in kb_csv('hr', 'data/security_domains_hr.csv').itertuples():
    for acc, col in (('view', r.typical_groups_view), ('modify', r.typical_groups_modify)):
        for g in split(col, '|'):
            dg.append(dict(domain=r.domain, group=g, access=acc, kb='hr'))
for r in kb_csv('psa', 'security/domains.csv').itertuples():
    for g in split(r.typical_security_groups, '|'):
        dg.append(dict(domain=r.domain_id, group=g, access=snake(r.access_type_typical or 'view')[:40], kb='psa'))
for r in kb_csv('finance', 'security/security_groups.csv').itertuples():
    for d in split(r.typical_domains, ' | '):
        dg.append(dict(domain=d, group=r.group_name, access='typical', kb='finance'))
for d in dg:
    d['id'] = f"{d['kb']}:{d['domain']}|{d['group']}|{d['access']}"
    d['source'] = 'inferred'
B['domain_groups'] = sorted({d['id']: d for d in dg}.values(), key=lambda d: d['id'])
groups = []
for r in kb_csv('hr', 'data/security_groups_hr.csv').itertuples():
    groups.append(dict(id='hr:' + r.group_name, name=r.group_name, kb='hr', group_type=r.group_type,
                       source='workday_docs' if 'doc.workday.com' in str(r.source) else 'inferred'))
for r in kb_csv('psa', 'security/security_groups.csv').itertuples():
    groups.append(dict(id='psa:' + r.group_name, name=r.group_name, kb='psa', group_type=r.group_type,
                       source='workday_docs' if 'workday_docs' in str(r.source) else 'inferred'))
for r in kb_csv('finance', 'security/security_groups.csv').itertuples():
    groups.append(dict(id='finance:' + r.group_name, name=r.group_name, kb='finance', group_type=r.group_type,
                       source='workday_docs' if 'workday_docs' in str(r.source) else 'inferred',
                       fact_origin=origins(r.source)))
B['security_groups'] = groups

# ---------- target schema --------------------------------------------------
tg = []
for r in kb_csv('hr', 'data/target_schema_mapping.csv').itertuples():
    for wt in split(r.workday_table_or_object, '+'):
        wt = snake(wt.split('(')[0])
        tg.append(dict(kb='hr', workday_table=wt, target_table=r.target_table, notes=blank(r.target_columns_notes),
                       transform=blank(r.transform_rule), phase=blank(r.phase)))
sql = kb_text('psa', 'data_model/postgres_schema.sql')
for m in re.finditer(r"COMMENT ON TABLE (\w+) IS '((?:[^']|'')*)'", sql):
    tgt, txt = m.group(1), m.group(2).replace("''", "'")
    w = re.search(r'Workday:\s*([^.]*)', txt)
    names = re.findall(r'\b([a-z][a-z0-9_]+)\b', w.group(1)) if w else []
    hits = [n for n in names if n in table_ids]
    for wt in hits or [None]:
        tg.append(dict(kb='psa', workday_table=wt, target_table=tgt, notes=txt, transform=None, phase=None))
# Finance: the KB's Postgres blueprint names no Workday table per target table, so rows list the
# target tables (with the schema's own comment) and leave workday_table empty.
fsql = kb_text('finance', 'data_model/postgres_schema.sql')
for m in re.finditer(r'(?im)^create table (\w+)\s*\((.*)$', fsql):
    note = m.group(2).split('--', 1)[1].strip() if '--' in m.group(2) else None
    tg.append(dict(kb='finance', workday_table=None, target_table=m.group(1), notes=note, transform=None, phase=None))
for t in tg:
    t['id'] = f"{t['kb']}:{t['workday_table'] or '-'}=>{t['target_table']}"
    t['source'] = 'inferred'
    t['workday_table_in_catalog'] = t['workday_table'] in table_ids
B['target_schema'] = tg

# ---------- assessment checks (AI-020) -------------------------------------
# The keyed check catalogue (kb/library/assessment/checks.csv, MAP-018), with map_support computed as pipeline/checks.py
# does, and each threshold's basis type and benchmark library entry (ASM-007). Check designs only, no tenant values.
import csv as _csv  # noqa: E402
from kb import libraries  # noqa: E402
from kb.keys import Resolver  # noqa: E402
_lib = os.path.join(ROOT, 'kb', 'library', 'assessment')
with open(os.path.join(_lib, 'checks.csv'), newline='', encoding='utf-8') as f:
    _rows = list(_csv.DictReader(f))
with open(os.path.join(_lib, 'setup_objects.csv'), newline='', encoding='utf-8') as f:
    _setup_rows = list(_csv.DictReader(f))
_v = libraries._vals
_res, _ncols = Resolver(D), libraries._n_columns(D)
_support = {c['check_id']: c for c in libraries.check_support(_rows, _res, _ncols)}
libraries.with_setup(list(_support.values()), {r['check_id']: _v(r['setup_needed']) for r in _rows},
                     libraries.setup_objects(_setup_rows, _res, _ncols))
with open(os.path.join(ROOT, 'assessment', 'benchmarks', 'catalogue_basis.csv'), newline='', encoding='utf-8') as f:
    _basis = {r['check_id']: r['basis_type'] for r in _csv.DictReader(f)}
_bm = json.load(open(os.path.join(ROOT, 'assessment', 'benchmarks', 'library.json')))
_by_id = {e['id']: e for e in _bm['entries']}
# A built check (assessment/packs/*.json) points at its catalogue check with catalogue_ref and at its library entry with
# basis_ref; one catalogue check can have several built checks, so several entries.
_entries = {}
for _f in sorted(os.listdir(os.path.join(ROOT, 'assessment', 'packs'))):
    if _f.endswith('.json'):
        for _c in json.load(open(os.path.join(ROOT, 'assessment', 'packs', _f))).get('checks', []):
            _e = _by_id.get(_c.get('basis_ref'))
            if _c.get('catalogue_ref') and _e:
                _entries.setdefault(_c['catalogue_ref'], []).append(dict(ref=_e['id'], built_check=_c['id'], type=_e['type'], citation=_e['citation']))
B['checks'] = [dict(
    id=r['check_id'], check_id=r['check_id'], pack=r['pack'], name=r['check'], insight=r['insight'],
    threshold=r['threshold'], threshold_basis=r['threshold_basis'], threshold_basis_type=_basis.get(r['check_id']),
    benchmarks=sorted(_entries.get(r['check_id'], []), key=lambda e: e['built_check']),
    benchmark_library_version=_bm['version'] if r['check_id'] in _entries else None,
    tables=_v(r['tables']), column_refs=_v(r['column_refs']), op_ids=_v(r['op_ids']), data_sources=_v(r['data_sources']),
    candidate_ops=_v(r['candidate_ops']), derived_from=_v(r['derived_from']), not_in_catalog=r['not_in_catalog'] or None,
    map_support=_support[r['check_id']]['computed'], map_support_with_setup=_support[r['check_id']]['with_setup'],
    setup_needed=_v(r['setup_needed']), source='inferred') for r in _rows]

# ---------- semantic search (AI-007) ---------------------------------------
# Word vectors built by hand with mcp/search/build_vectors.py (general-English vectors, CC0, reduced to the map's own
# words) and the project's everyday-word glossary. Copied as they are, so the bundle stays byte-identical on rebuild.
_vec = json.load(open(os.path.join(ROOT, 'mcp', 'search', 'vectors.json')))
_gl = json.load(open(os.path.join(ROOT, 'mcp', 'search', 'glossary.json')))
# Each object's name words as ids into search.words, so the server builds its index without parsing text (Worker CPU).
# The word rule matches mcp/server.js words(): runs of a-z, lower case, 2 letters or more, not a stop word.
SEARCH_STOP = set('a an the of on in for to and or is are be by with as at from this that it its which who what where when how do does did i we you my our your their there here held keep kept store stored find show get list all any some'.split())


def _words(s):
    return [w for w in re.findall(r'[a-z]+', str(s or '').lower()) if len(w) > 1 and w not in SEARCH_STOP]


_docs = ([_words(t['id']) + _words(t['business_object']) for t in B['tables']]
         + [_words(b['name']) for b in B['business_processes']]
         + [_words(o['id'][o['id'].index('.') + 1:]) + _words(o['object']) for o in B['operations']]
         + [_words(c['column']) + _words(c['field']) for c in B['columns']])
_wl = sorted({w for d in _docs for w in d})
_wi = {w: i for i, w in enumerate(_wl)}
import struct  # noqa: E402
_ids = [_wi[w] for d in _docs for w in d]
_off, _n = [], 0
for d in _docs:
    _off.append(_n)
    _n += len(d)
_off.append(_n)
B['search'] = dict(models=_vec['models'], glossary=sorted([k, v] for k, v in _gl['terms'].items()), glossary_version=_gl['version'], stop=sorted(SEARCH_STOP), words=_wl,
                   doc_order=['tables', 'business_processes', 'operations', 'columns'],
                   doc_words=base64.b64encode(struct.pack(f'<{len(_ids)}H', *_ids)).decode(),
                   doc_offsets=base64.b64encode(struct.pack(f'<{len(_off)}I', *_off)).decode())

# ---------- version + write ------------------------------------------------
body = json.dumps(B, sort_keys=True, separators=(',', ':'), default=str)
digest = hashlib.sha256(body.encode()).hexdigest()[:10]
B['meta'] = dict(map_version=f'map-{digest}', # Source export date, not today's date, so rebuilds are byte-identical (CI drift check).
                 built_at=max(v['export_date'] for v in json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'pipeline', 'source', 'SOURCES.json'))).values()),
                 counts={k: len(v) for k, v in B.items() if isinstance(v, list)},
                 search_models=[dict(model_id=x['model_id'], dim=x['dim'], build_date=x['build_date']) for x in B['search']['models']],
                 kb_snapshots=snapshot.hashes(),
                 contract_version=keys.CONTRACT_VERSION,  # ids follow kb/kb-contract.md
                 kb_chain_rows=CHAIN_COUNTS,               # bundle chain rows per KB == rows of its chain file (manifest)
                 kb_validator_errors=KB_ERRORS,
                 legacy_bp_ids=dict(sorted(LEGACY_BP.items())),
                 legacy_bp_ids_by_kb={k: dict(sorted(v.items())) for k, v in LEGACY_BP_KB.items()},
                 finance_bps_not_in_docs_left_out=len(F_TENANT_ONLY),
                 not_known_reasons=[dict(reason=k, text=v) for k, v in coverage.REASONS.items()],  # MAP-023: reasons a business process role says not_known
                 coverage={kb: {e['fact_type']: dict(with_value=e['rows'], out_of=e['of'], status=e['status'], **({'reason': e['reason']} if e['status'] == 'gap' else {}))
                                for e in json.load(open(os.path.join(ROOT, 'kb', 'reports', f'{kb}.json'))).get('coverage', [])} for kb in KB_FILES},            # from kb/reports/<kb>.json; rows say kb_conformant  # same values as data/manifest.json knowledge_bases.*.sha256
                 sources=dict(catalog='Workday Data Cloud Core Workday Catalog export (data/*.parquet)',
                              public_api_directory='Workday web service operation catalogue (data/apis.parquet)',
                              workday_docs='Stated in Workday documentation per the HR, PSA and Finance knowledge bases',
                              inferred='Derived by name matching, heuristics or general knowledge; verify before relying on it'))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with gzip.GzipFile(OUT, 'wb', mtime=0) as f:
    f.write(json.dumps(B, separators=(',', ':'), default=str).encode())
print(OUT, os.path.getsize(OUT), B['meta']['map_version'], B['meta']['counts'])
