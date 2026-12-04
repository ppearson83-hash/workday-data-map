"""MAP-016: a dependency-ordered extraction plan, data/extraction_plan.parquet.

    python3 pipeline/extraction_plan.py data

Which read-only Workday operation to call for each Workday table a migration needs, in an order where every table is
extracted after the tables it references. Derived from the public map only (no tenant data, SEC-003):

  tables       every Workday table the HR, PSA and Finance crosswalks map to a blueprint table (data/target_map.parquet)
  operation    a read-only operation (data/apis.parquet read_only, not loader-only) linked to the table in
               data/op_table_map.parquet; pipeline/extraction_prefer.json names the operation where a knowledge base
               says which one (HR KB ai-native-design.md section 8: Get_Workers, Get_Organizations, Get_Positions,
               Get_Job_Profiles; PSA KB apis.md "How a migration or sync tool should pull PSA data"). Otherwise the
               best-matching link: the operation's object names the table, then confidence, then get over find/list,
               then the fewest other tables
  order        data/relationships.parquet foreign keys between plan tables (non-polymorphic, one table to another): the
               operation that returns the referenced table is called first. One call returns every table its operation
               lands, so the order is per operation; a table with no operation is ordered on its own. Tables that reference each other in a cycle cannot all come first; each
               foreign key that points forward is listed in `exceptions` with the reason (load keys, then set the
               reference in a second pass). A table that references itself is listed the same way.

One row per table, in step order. `first_call` marks the first row that names its operation (one call returns every
table it lands; later rows reuse that response). A table with no read-only operation keeps its place in the order and
says so in `gap` (the PSA KB's RaaS and Data Lake routes apply there). This item ships no code that calls a tenant.
"""
import json
import os
import re
import sys
from collections import defaultdict

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
PREFER = os.path.join(ROOT, 'pipeline', 'extraction_prefer.json')

# Readable stages for the order within one dependency level (the backlog's outline: reference data, organisations,
# job profiles, positions, workers, then PSA contracts, projects, time). Order always follows the foreign keys first.
STAGES = [
    ('reference data', r'currency|country|language|unit_of_measure|calendar|period|fiscal|_type$|_category$|_code$|tax'),
    ('organisations', r'company|organization|cost_center|region|location|business_unit|fund|grant|program'),
    ('job profiles', r'^job_|job_profile|job_family|job_level|management_level|pay_group|compensation_grade'),
    ('positions', r'position|headcount'),
    ('workers', r'worker|employee|person|contingent|pre_hire|employment'),
    ('customers and contracts', r'customer|contract|sales_item|price'),
    ('projects', r'project|resource|staffing|assignment|role'),
    ('time', r'time|absence|leave|schedule'),
]
STAGE_RANK = {name: i for i, (name, _) in enumerate(STAGES)}
VERB_RANK = {'get': 0, 'find': 1, 'list': 2}
CONF_RANK = {'high': 0, 'medium': 1, 'low': 2}


def stage(table):
    for name, rx in STAGES:
        if re.search(rx, table):
            return name
    return 'other'


def _singular(w):
    return w[:-3] + 'y' if w.endswith('ies') else w[:-1] if w.endswith('s') and not w.endswith('ss') else w


def names_table(obj, table):
    """2 when the operation's object is the table (plural or not), 1 when it contains the table's words, else 0."""
    words = [_singular(w) for w in re.findall(r'[a-z0-9]+', (obj or '').lower())]
    t = table.split('_')
    if words == t:
        return 2
    return 1 if all(w in words for w in t) else 0


def load(data):
    rd = lambda n: pd.read_parquet(os.path.join(data, f'{n}.parquet'))
    return rd('target_map'), rd('apis'), rd('op_table_map'), rd('relationships'), set(rd('tables')['table_name'])


def choose(tables, apis, links, prefer):
    """table -> (operation, how it was chosen) or (None, gap reason)."""
    ok = apis[apis['read_only'] & ~apis['loader_only'].fillna(False) & ~apis['name'].str.contains('do_not_use')].set_index('name')
    out = {}
    for t in tables:
        p = prefer.get(t)
        if p:
            if p['operation'] not in ok.index:
                raise SystemExit(f"extraction_prefer.json: {t} -> {p['operation']} is not a read-only operation in apis.parquet")
            out[t] = (p['operation'], f"knowledge base: {p['source']}")
            continue
        cand = links[(links['table_name'] == t) & (links['access'] == 'read') & links['name'].isin(ok.index)]
        if cand.empty:
            out[t] = (None, 'no read-only operation lands it in the map: read it with a custom report (RaaS) or the Data Lake')
            continue
        def key(r):
            a = ok.loc[r['name']]
            return (-names_table(a['object'], t), CONF_RANK.get(r['confidence'], 3), VERB_RANK.get(a['verb'], 3),
                    -float(r['score'] or 0), len(a['tables'] if a['tables'] is not None else []), r['name'])
        best = min((r for _, r in cand.iterrows()), key=key)
        how = 'map: the operation is named for the table' if names_table(ok.loc[best['name']]['object'], t) else \
              'map: the operation returns the table (no operation is named for it)'
        out[t] = (best['name'], how)
    return out


def edges(tables, rel):
    r = rel[~rel['polymorphic'].fillna(False) & rel['from_table'].isin(tables) & rel['to_table'].isin(tables)]
    return sorted({(a, c, b) for a, c, b in zip(r['from_table'], r['from_column'], r['to_table'])})


def sccs(nodes, deps):
    """Tarjan's strongly connected components; deps[n] = tables n references."""
    index, low, stack, on, out, i = {}, {}, [], set(), [], [0]
    def visit(v):
        work = [(v, iter(sorted(deps[v])))]
        index[v] = low[v] = i[0]; i[0] += 1; stack.append(v); on.add(v)
        while work:
            n, it = work[-1]
            for w in it:
                if w not in index:
                    index[w] = low[w] = i[0]; i[0] += 1; stack.append(w); on.add(w)
                    work.append((w, iter(sorted(deps[w]))))
                    break
                if w in on:
                    low[n] = min(low[n], index[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[n])
                if low[n] == index[n]:
                    comp = []
                    while True:
                        w = stack.pop(); on.discard(w); comp.append(w)
                        if w == n:
                            break
                    out.append(comp)
    for v in sorted(nodes):
        if v not in index:
            visit(v)
    return out


def order(tables, fks, rank=None):
    """Nodes in an order where referenced nodes come first; within a cycle, by stage then name."""
    deps = defaultdict(set)
    for a, _, b in fks:
        if a != b:
            deps[a].add(b)
    comps = sccs(tables, deps)
    comp_of = {t: k for k, c in enumerate(comps) for t in c}
    cdeps = {k: {comp_of[d] for t in c for d in deps[t]} - {k} for k, c in enumerate(comps)}
    level = {}
    def lev(k):
        if k not in level:
            level[k] = 0   # Tarjan's components are a DAG, so this terminates
            level[k] = 1 + max((lev(d) for d in cdeps[k]), default=-1)
        return level[k]
    rank = rank or (lambda t: (STAGE_RANK.get(stage(t), len(STAGES)), t))
    ordered = sorted(range(len(comps)), key=lambda k: (lev(k), min(rank(t) for t in comps[k])))
    return [t for k in ordered for t in sorted(comps[k], key=rank)], {t: lev(comp_of[t]) for t in tables}


def build(target, apis, links, rel, catalog, prefer):
    tables = sorted(set(target['table_name']) & catalog)   # crosswalk notes such as 'union / collective_agreement' are not tables
    area = target.groupby('table_name')['area'].apply(lambda s: ', '.join(sorted(set(s)))).to_dict()
    fks = edges(tables, rel)
    ops = choose(tables, apis, links, prefer)
    # One call returns every table its operation lands, so the order is worked out per call: the tables one operation
    # lands are one node, a table with no operation is a node of its own. Inside a cycle a node goes by its latest-stage
    # named table ('other' only counts when nothing else does) (Get_Workers also returns worker_type, but it is a workers call); within a node, by stage then name.
    node = {t: ops[t][0] or f'table:{t}' for t in tables}
    members = defaultdict(list)
    for t in tables:
        members[node[t]].append(t)
    nfks = [(node[a], c, node[b]) for a, c, b in fks]
    rank = lambda t: (STAGE_RANK.get(stage(t), len(STAGES)), t)
    nseq, nlevel = order(sorted(members), nfks, lambda n: max(rank(t) for t in members[n] if stage(t) != 'other' or all(stage(m) == 'other' for m in members[n])))
    seq = [t for n in nseq for t in sorted(members[n], key=rank)]
    npos = {n: i for i, n in enumerate(nseq)}
    seg = apis.set_index('name')['segment'].to_dict()
    landed = links[links['access'] == 'read'].groupby('name')['table_name'].apply(set).to_dict()
    by_from = defaultdict(list)
    for a, c, b in fks:
        by_from[a].append((c, b))
    rows, called = [], set()
    for i, t in enumerate(seq, 1):
        op, how = ops[t]
        if op and how.startswith('knowledge') and t not in landed.get(op, set()):
            how += ' (the operation-to-table map has no link for this table yet)'
        refs = sorted(by_from[t], key=lambda x: (x[1], x[0]))
        def late(b):
            if b == t:
                return 'references its own table'
            if node[b] != node[t] and npos[node[b]] > npos[node[t]]:
                return 'cycle: ' + (f'{ops[b][0]} (for {b})' if ops[b][0] else b) + ' is called later'
            return None
        exc = [f"{t}.{c} -> {b}: {late(b)}; load the keys first and set this reference in a second pass"
               for c, b in refs if late(b)]
        rows.append({
            'step': i, 'table_name': t, 'area': area[t], 'stage': stage(t), 'level': nlevel[node[t]],
            'operation': op, 'segment': seg.get(op) if op else None, 'read_only': True if op else None,
            'first_call': bool(op) and op not in called, 'chosen_by': how if op else None,
            'depends_on': sorted({b for _, b in refs if b != t}),
            'fk_reasons': [f'{t}.{c} -> {b}' for c, b in refs], 'exceptions': exc,
            'gap': None if op else how, 'source': 'inferred', 'confidence': 'medium' if how.startswith('knowledge') else 'low',
        })
        if op:
            called.add(op)
    return pd.DataFrame(rows)


def main(argv):
    data = argv[0] if argv else 'data'
    prefer = json.load(open(PREFER))['tables']
    df = build(*load(data), prefer)
    df.to_parquet(os.path.join(data, 'extraction_plan.parquet'), index=False)
    print(f"extraction_plan: {len(df)} tables, {df['operation'].nunique()} operations, "
          f"{int(df['gap'].notna().sum())} gaps, {int(df['exceptions'].map(len).gt(0).sum())} tables with second-pass references")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
