"""IND-004: buildability check for an industry solution. Every component must be something a person can actually build in
Workday, in the order the solution lists, through a real load route.

For each component it checks:
  tables      every table is a real Atlas catalog table (or a Tenant Build setup table)
  fields      every column of every file the component loads maps to a real catalog field ("table.column"), or is
              marked null (a guidance column a person reads, not a field that is loaded)
  relations   every mapped field that points at another object (its ref_tables in data/columns.parquet) is satisfied:
              the object is built by this or an earlier component, or is a prerequisite (the solution's `prerequisites`:
              what Workday delivers or the tenant must create first, each with a sentence saying which).
              Every cross-file reference the solution checker follows must also point backwards in the build order.
  route       api and eib components name a write `operation` that exists in data/apis.parquet and is not read-only;
              guided components say there is no web service, and are flagged when one exists; a Tenant Build step
              (`tb`) must exist in tenantbuild/packages/catalogue.json
  security    every domain a component names exists and is granted to a group in domain_policies.csv; every business
              process a proof component runs is configured in business_processes.csv, and security and business
              processes come before any proof data
  dry run     files that Tenant Build loads with one of its templates go through its own reader, row by row

A gap fails the build (industry/solutions.py raises); a note is shown on the page but does not fail it.
Needs duckdb (in requirements.lock) and the Atlas data in data/.
"""
import os, re

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, 'data')

# Files that Tenant Build loads with one of its own templates (tenantbuild/templates/<object>.json).
TEMPLATES = {'locations.csv': 'location', 'location_hierarchy.csv': 'organization', 'cost_centers.csv': 'organization',
             'supervisory_orgs.csv': 'organization', 'job_families.csv': 'job_family', 'job_family_groups.csv': 'job_family_group',
             'job_profiles.csv': 'job_profile', 'security_groups.csv': 'security_group', 'domain_policies.csv': 'domain_security_policy',
             'workers.csv': 'worker'}
# Real domains the Atlas domain list does not hold: the one Tenant Build's job templates use, and three System domains a
# person needs for calculated fields, custom reports and integrations. Keep this list short; prefer the catalog.
EXTRA_DOMAINS = {'Job Information', 'Custom Field Management', 'Custom Report Creation', 'Integration Configuration'}

_atlas = None


def atlas():
    """The Atlas data the checks need, read once."""
    global _atlas
    if _atlas is None:
        c = duckdb.connect()
        q = lambda sql: c.sql(sql.replace('@', DATA + '/')).fetchall()
        cols = {}
        for t, col, refs in q("select table_name, column_name, ref_tables from '@columns.parquet'"):
            cols.setdefault(t, {})[col] = list(refs or [])
        _atlas = {
            'tables': {r[0] for r in q("select table_name from '@tables.parquet'")},
            'setup': {r[0] for r in q("select unnest(tables) from '@setup_objects.parquet'")},
            'columns': cols,
            'ops': {r[0]: (r[1], list(r[2] or [])) for r in q("select name, read_only, tables from '@apis.parquet'")},
            'bps': {r[0] for r in q("select bp_id from '@processes.parquet'")},
            'domains': {r[0] for r in q("select distinct domain from '@domains.parquet'")} | EXTRA_DOMAINS,
        }
    return _atlas


def op_name(op):
    """Financial_Management.Put_Ledger_Account_Summary -> financial_management_put_ledger_account_summary (apis.parquet)."""
    return op.replace('.', '_').lower()


def tb_steps():
    import json
    with open(os.path.join(ROOT, 'tenantbuild', 'packages', 'catalogue.json'), encoding='utf-8') as f:
        cat = json.load(f)
    return {f"{p['id']}.{s['id']}": s for p in cat['packages'] for s in p.get('steps', [])}


def tb_template():
    import importlib.util
    spec = importlib.util.spec_from_file_location('tb_template_v', os.path.join(ROOT, 'tenantbuild', 'tb', 'template.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def validate(sol, key, edges=()):
    """The buildability report for one solution: {'checked': {...counts}, 'gaps': [...], 'notes': [...]}.

    `edges` are the cross-file references the solution checker followed, as (file, column, referenced file)."""
    A = atlas()
    meta, files = sol['meta'], sol['files']
    comps = meta['components']
    gaps, notes = [], []
    n = {'components': len(comps), 'tables': 0, 'fields': 0, 'relationships': 0, 'operations': 0,
         'domains': 0, 'business_processes': 0, 'dry_run_rows': 0}
    prereq = meta.get('prerequisites', {})
    for t, why in prereq.items():
        if t not in A['tables'] and t not in A['setup']:
            gaps.append(f'prerequisites: {t} is not a catalog table')
        if not str(why).strip():
            gaps.append(f'prerequisites: {t} needs a sentence on who provides it (Workday delivers it, or the tenant creates it first)')

    # Where each table and file is first built.
    built_at, file_at = {}, {}
    for i, c in enumerate(comps):
        for t in c.get('tables', []):
            built_at.setdefault(t, i)
        for f in [c.get('file')] + c.get('also', []):
            if f:
                file_at[f] = i

    def where(i):
        return f"{comps[i]['id']} (step {i + 1})"

    steps = tb_steps()
    dom_granted = set()
    if 'domain_policies.csv' in files:
        head, rows = files['domain_policies.csv']
        dom_granted = {dict(zip(head, r)).get('Domain') for r in rows}
    bp_configured, bp_at = set(), None
    if 'business_processes.csv' in files:
        head, rows = files['business_processes.csv']
        bp_configured = {dict(zip(head, r)).get('Business process') for r in rows}
    sec_at = max([i for i, c in enumerate(comps) if c.get('file') in ('security_groups.csv', 'domain_policies.csv')], default=None)
    bp_at = next((i for i, c in enumerate(comps) if c.get('file') == 'business_processes.csv'), None)

    for i, c in enumerate(comps):
        cid = c['id']
        # tables
        for t in c.get('tables', []):
            n['tables'] += 1
            if t not in A['tables'] and t not in A['setup']:
                gaps.append(f'{cid}: table {t} is not in the Atlas catalog')
        # fields and the relationships they carry
        fmap = c.get('fields', {})
        for f in [c.get('file')] + c.get('also', []):
            if not f or f not in files:
                continue
            head = files[f][0]
            m = fmap.get(f)
            if m is None:
                gaps.append(f'{cid}: {f} has no field map (map each column to "table.column", or null for a guidance column)')
                continue
            for col in head:
                if col not in m:
                    gaps.append(f'{cid}: {f} column "{col}" is not in the field map')
            for col, target in m.items():
                if col not in head:
                    gaps.append(f'{cid}: field map names column "{col}", which {f} does not have')
                if target is None:
                    continue
                n['fields'] += 1
                t, _, fld = target.partition('.')
                if t not in c.get('tables', []):
                    gaps.append(f'{cid}: {f} "{col}" maps to {target}, but {t} is not one of the component\'s tables')
                tcols = A['columns'].get(t)
                if tcols is None:
                    continue
                if fld not in tcols:
                    gaps.append(f'{cid}: {f} "{col}" maps to {target}, which is not a field of {t}')
                    continue
                refs = tcols[fld]
                if not refs:
                    continue
                # Only a column that holds values needs its target to exist.
                ci = head.index(col) if col in head else None
                if ci is None or not any(r[ci].strip() for r in files[f][1] if ci < len(r)):
                    continue
                n['relationships'] += 1
                earlier = [r for r in refs if r in built_at and built_at[r] <= i]
                later = [r for r in refs if r in built_at and built_at[r] > i]
                if earlier or any(r in prereq for r in refs):
                    continue
                if later:
                    gaps.append(f'{cid}: {f} "{col}" needs {later[0]}, which is only built later at {where(built_at[later[0]])}')
                else:
                    gaps.append(f'{cid}: {f} "{col}" needs {" or ".join(refs[:3])}, which no component builds and the solution does not list under prerequisites')
        # load route
        method = c.get('method')
        ops = c.get('operation') or []
        ops = [ops] if isinstance(ops, str) else ops
        op = ops[0] if ops else None
        for o_ in ops:
            n['operations'] += 1
            o = A['ops'].get(op_name(o_))
            if o is None:
                gaps.append(f'{cid}: operation {o_} is not in the Atlas API list')
            elif o[0]:
                gaps.append(f'{cid}: operation {o_} is read-only, so it cannot load anything')
            elif o[1] and not set(o[1]) & set(c.get('tables', [])):
                notes.append(f'{cid}: operation {o_} is mapped to {", ".join(o[1][:3])} in Atlas, none of the component tables')
        if method in ('api', 'eib') and not op:
            gaps.append(f'{cid}: method {method} needs a write operation (the web service the load goes through)')
        if method == 'guided' and not op:
            writers = sorted(k for k, (ro, ts) in A['ops'].items() if not ro and ts and set(ts) & set(c.get('tables', []))
                             and re.search(r'(^|_)(put|submit|add_update|import)_', k))
            if writers:
                notes.append(f'{cid}: guided, though {writers[0]} also writes {", ".join(sorted(set(A["ops"][writers[0]][1]) & set(c["tables"])))}')
        if method == 'guided' and not c.get('domains'):
            gaps.append(f'{cid}: a guided step needs the security domain a person must hold to do it')
        tb = c.get('tb')
        if tb:
            if tb not in steps:
                gaps.append(f'{cid}: Tenant Build step {tb} does not exist')
            elif steps[tb].get('operation') and ops and op_name(steps[tb]['operation']) not in {op_name(o_) for o_ in ops}:
                gaps.append(f"{cid}: operation {', '.join(ops)} differs from Tenant Build step {tb} ({steps[tb]['operation']})")
        # security and business processes
        for d in c.get('domains', []):
            n['domains'] += 1
            if d not in A['domains']:
                gaps.append(f'{cid}: domain {d} is not in the Atlas domain list')
            elif dom_granted and d not in dom_granted:
                gaps.append(f'{cid}: domain {d} is not granted to any group in domain_policies.csv')
        for b in c.get('bps', []):
            n['business_processes'] += 1
            if b not in A['bps']:
                gaps.append(f'{cid}: business process {b} is not in the Atlas process list')
            elif c.get('kind') == 'proof' and b not in bp_configured:
                gaps.append(f'{cid}: proof data runs {b}, which business_processes.csv does not configure')
        if c.get('kind') == 'proof':
            if sec_at is not None and sec_at > i:
                gaps.append(f'{cid}: proof data comes before security is set up at {where(sec_at)}')
            if bp_at is not None and bp_at > i:
                gaps.append(f'{cid}: proof data comes before business processes are set up at {where(bp_at)}')

    # cross-file references must point backwards in the build order
    for f, col, ref in edges:
        if f in file_at and ref in file_at:
            n['relationships'] += 1
            if file_at[ref] > file_at[f]:
                gaps.append(f'{comps[file_at[f]]["id"]}: {f} "{col}" refers to {ref}, built later at {where(file_at[ref])}')

    # Tenant Build dry run through its own template reader
    tpl = tb_template()
    for f, obj in TEMPLATES.items():
        if f in files:
            head, rows = files[f]
            import csv, io
            buf = io.StringIO()
            csv.writer(buf, lineterminator='\n').writerows([head] + rows)
            ok, rejects = tpl.read(tpl.load(obj), buf.getvalue())
            n['dry_run_rows'] += len(ok)
            for r in rejects[:5]:
                gaps.append(f'{f}: Tenant Build template {obj} rejects a row: {r}')
    return {'checked': n, 'gaps': gaps, 'notes': notes, 'buildable': not gaps}
