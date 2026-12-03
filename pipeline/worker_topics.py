"""MAP-021: data/worker_topics.json, the 'Data about you' pages, generated from the published map.

Input: the committed topic file pipeline/worker_topics.json (topic -> catalog tables and column name patterns) and
data/ (tables, columns, domains via tables.domains and columns.column_domains, security_groups, security_crosswalk).

Per topic:
  where it is kept    the catalog tables (business objects) and the number of matching fields on other tables
  locks on it         the security domains that guard those tables and fields, with their sensitivity class
  who holds the keys  the security groups that, as Workday delivers them, typically hold one of those domains (or a
                      parent domain, from the topic file); every line says it is inferred or from Workday's
                      documentation, never read from a tenant (SEC-003). Example groups are left out.
  who should see it   per lock, who may view and who may change it, from the security crosswalk's recommended policy
                      (sensitivity class -> roles), so every page answers the question even where no delivered group
                      is documented
  sent to suppliers   'no integrations published yet' until an engine mapping is published; never a person's data

The three catalog domains every signed-in person can read (Public Reporting Items and two others) are left out of the
locks and counted instead, because they guard only harmless fields such as names of types.

Deterministic (sorted keys, no timestamps).  Usage: python3 pipeline/worker_topics.py data
"""
import json, os, re, sys
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = sys.argv[1] if len(sys.argv) > 1 else 'data'
TOPICS = os.path.join(ROOT, 'pipeline', 'worker_topics.json')
OPEN_DOMAINS = {'Audits: Workday Support', 'Internal Requests (public)', 'Public Reporting Items'}
SOURCE_SAYS = {'workday_docs': "from Workday's documentation, not read from your company's setup",
               'catalog': "from Workday's data catalog, not read from your company's setup",
               'inferred': "inferred, not read from your company's setup",
               'course manual': "from Workday training material, not read from your company's setup"}
ALLOWED_SOURCES = set(SOURCE_SAYS)
NOT_SENT = 'No integrations published yet. When an integration mapping is published, this lists which ones send this data out.'
ROLE = {'employee_self': 'You, on your own record', 'manager': 'Your manager', 'hr_partner': 'HR partners',
        'hr_admin': 'HR administrators', 'payroll_admin': 'Payroll administrators', 'all_staff': 'Everyone at the company',
        'project_manager': 'Project managers', 'finance_admin': 'Finance administrators', 'it_admin': 'IT administrators'}
ROLE_ORDER = list(ROLE)


def clean(v):
    return '' if v is None or (isinstance(v, float) and v != v) else str(v).strip()


def split(s):
    return [x.strip() for x in clean(s).split(';') if x.strip()]


def covers(held, domain, parents=None):
    """A group's domain covers its sub-domains ('Process: Requisition' covers 'Process: Requisition - View') and, from the
    topic file, the domains it is the parent of ('Person Data: Home Contact Information' holds 'Person Data: Home Address')."""
    return domain == held or domain.startswith(held + ' - ') or (parents or {}).get(domain) == held


def role(r):
    """'hr_admin (as assigned)' -> ('hr_admin', 'HR administrators (as assigned)')."""
    rid, _, note = clean(r).partition(' ')
    return rid, ROLE.get(rid, rid.replace('_', ' ').capitalize()) + (f' {note}' if note and rid not in ('employee_self', 'all_staff') else '')


def build():
    rd = lambda n: pd.read_parquet(os.path.join(out, n))
    TB, CO, SG, CW = rd('tables.parquet'), rd('columns.parquet'), rd('security_groups.parquet'), rd('security_crosswalk.parquet')
    tables = TB.set_index('table_name')
    # One sensitivity class per domain: the HR knowledge base's, else the first other one (sorted, so stable).
    cw = CW.sort_values(['domain', 'kb']).copy()
    cw['rank'] = (cw.kb != 'hr').astype(int)
    sens = cw.sort_values(['domain', 'rank', 'kb']).drop_duplicates('domain').set_index('domain').sensitivity_class.to_dict()
    spec = json.load(open(TOPICS))
    parents = spec.get('domain_parents', {})
    # Example groups ('Job-based example: VP and above') illustrate a pattern; they are not delivered groups.
    groups = [(clean(g.area), clean(g.group_name), clean(g.group_type), clean(g.source), split(g.typical_domains))
              for g in SG.sort_values(['area', 'group_name']).itertuples()
              if 'example' not in clean(g.group_name).lower() and 'example' not in clean(g.group_type).lower()]
    xw = {r.domain: r for r in cw.sort_values(['domain', 'rank', 'kb']).drop_duplicates('domain').itertuples()}
    canon = {}   # one spelling per group name, whichever area lists it first (HR 'Employee As Self', PSA 'Employee as Self')
    for _, n, *_ in groups:
        canon.setdefault(n.lower(), n)
    topics = []
    for t in spec['topics']:
        drop = re.compile('|'.join(x for x in (spec.get('exclude_all'), t.get('exclude')) if x) or r'(?!)')
        objs, doms = [], {}
        for tb in t['tables']:
            if tb not in tables.index:
                raise SystemExit(f"worker_topics: {t['id']}: table {tb} is not in tables.parquet")
            r = tables.loc[tb]
            objs.append({'table': tb, 'name': clean(r.business_object) or tb, 'source': 'catalog'})
            for d in (list(r.domains) if r.domains is not None else []):
                doms.setdefault(d, set()).add(clean(r.business_object) or tb)
        n_fields = 0
        field_tables = set()
        for col in t['columns']:
            rx = re.compile(col['pattern'])
            hit = CO[(CO.table_name == col['table']) & CO.column_name.map(lambda c: bool(rx.search(c)))]
            if hit.empty:
                raise SystemExit(f"worker_topics: {t['id']}: no column of {col['table']} matches {col['pattern']!r}")
            n_fields += len(hit)
            bo = clean(tables.loc[col['table']].business_object) if col['table'] in tables.index else col['table']
            field_tables.add(bo)
            for v in hit.column_domains:
                for d in (list(v) if v is not None else []):
                    doms.setdefault(d, set()).add(f'fields on {bo}')
        dropped = sorted(d for d in doms if d not in OPEN_DOMAINS and drop.search(d))
        for d in dropped:
            del doms[d]
        open_n = len([d for d in doms if d in OPEN_DOMAINS])
        locks = []
        for d in sorted(x for x in doms if x not in OPEN_DOMAINS):
            holders = sorted({canon[n.lower()] for a, n, _, _, held in groups if any(covers(h, d, parents) for h in held)}, key=str.lower)
            x = xw.get(d)
            view = sorted({role(r) for r in (list(x.target_readers) if x is not None else [])}, key=lambda r: (ROLE_ORDER.index(r[0]) if r[0] in ROLE_ORDER else 99, r[1]))
            change = sorted({role(r) for r in (list(x.target_writers) if x is not None else [])}, key=lambda r: (ROLE_ORDER.index(r[0]) if r[0] in ROLE_ORDER else 99, r[1]))
            locks.append({'domain': d, 'kind': d.split(':', 1)[0] if ':' in d else '', 'self_service': d.startswith('Self-Service'), 'sensitivity': clean(sens.get(d)) or 'not classified',
                          'guards': sorted(doms[d]), 'groups': holders, 'source': 'catalog',
                          'says': SOURCE_SAYS['catalog'],
                          'should': ({'view': [r[1] for r in view], 'change': [r[1] for r in change],
                                      'source': clean(x.source) or 'inferred', 'says': SOURCE_SAYS.get(clean(x.source) or 'inferred'),
                                      'basis': clean(x.basis)} if x is not None else None)})
        # One line per group name: HR and PSA both list 'Manager' and 'Employee As Self'.
        byname = {}
        for a, n, typ, src, held in groups:
            via = {d for d in doms if d not in OPEN_DOMAINS and any(covers(h, d, parents) for h in held)}
            if via:
                g = byname.setdefault(n.lower(), {'group': canon[n.lower()], 'areas': set(), 'types': set(), 'via': set(), 'sources': set()})
                g['areas'].add(a); g['types'].add(typ); g['via'] |= via; g['sources'].add(src or 'inferred')
        keyholders = []
        for g in sorted(byname.values(), key=lambda g: g['group'].lower()):
            src = 'inferred' if 'inferred' in g['sources'] else sorted(g['sources'])[0]
            keyholders.append({'group': g['group'], 'areas': sorted(g['areas']), 'type': '; '.join(sorted(g['types'])),
                               'via': sorted(g['via']), 'self_only': 'as self' in g['group'].lower(),
                               'source': src, 'inferred': True, 'says': SOURCE_SAYS[src]})
        unheld = [l['domain'] for l in locks if not l['groups']]
        others = [k for k in keyholders if not k['self_only']]
        # The whole topic's recommended readers and writers: anyone a lock lets view or change, in role order.
        # Topic summary: 'all' = roles every lock's rule allows (the strictest answer for the whole topic), 'some' = roles
        # only some locks allow. Each lock row also carries its own rule, so nothing is shown more permissive than it is.
        order = lambda xs: sorted(set(xs), key=lambda v: (next((i for i, k in enumerate(ROLE_ORDER) if v.startswith(ROLE[k])), 99), v))
        ruled = [l['should'] for l in locks if l['should']]
        should = {}
        for k in ('view', 'change'):
            every = set.intersection(*(set(r[k]) for r in ruled)) if ruled else set()
            should[k] = order(every)
            should[k + '_some'] = order({v for r in ruled for v in r[k]} - every)
        should['sources'] = sorted({r['source'] for r in ruled})
        should['says'] = '; '.join(SOURCE_SAYS[x] for x in should['sources'])
        should['unruled'] = [l['domain'] for l in locks if not l['should']]
        self_service = any(l['self_service'] for l in locks)
        pl = lambda n, one, many: f'{n} {one if n == 1 else many}'
        where = pl(len(objs), 'kind of record', 'kinds of record') + (
            f" and {pl(n_fields, 'field', 'fields')} on the {' and '.join(sorted(field_tables))} record" if n_fields else '')
        who = (f"{pl(len(others), 'delivered group', 'delivered groups')} besides you typically "
               f"{'holds' if len(others) == 1 else 'hold'} at least one of them" if others
               else "this map knows no delivered group, other than you, that typically holds one of them")
        insight = {
            'found': f"{where} hold this. {pl(len(locks), 'security domain guards', 'security domains guard')} it, and {who}.",
            'why': 'A security group can see this data only if it holds one of these domains. Who is in each group is '
                   "your company's choice, so the people who can see it depend on your company's setup.",
            'todo': 'To find out exactly who can see it at your company, ask your HR or Workday security team who is in '
                    'the groups listed here.' + (f" {pl(len(unheld), 'of the domains has', 'of the domains have')} no group in "
                                                 "this map's list of delivered groups; your company may have its own." if unheld else ''),
        }
        topics.append({'id': t['id'], 'title': t['title'], 'question': t['question'], 'what': t['what'],
                       'kept_in': objs, 'fields': n_fields, 'fields_on': sorted(field_tables),
                       'locks': locks, 'open_domains': open_n, 'left_out': dropped, 'groups': keyholders,
                       'should': should, 'self_service': self_service,
                       'sent_out': {'published': False, 'text': NOT_SENT}, 'insight': insight})
    return {'topics': topics,
            'basis': "Workday as delivered: the data catalog and Workday's documentation. Nothing here is read from "
                     "any company's Workday, and no person's data is shown."}


def check_sources(v, path='topics'):
    """SEC-003: these pages are public, so a value read from a tenant fails the build instead of publishing it."""
    if isinstance(v, dict):
        for k, x in v.items():
            if k == 'source' and x not in ALLOWED_SOURCES:
                raise SystemExit(f'worker_topics: {path}.source is {x!r}; only catalog, documentation or inferred sources may be published')
            check_sources(x, f'{path}.{k}')
    elif isinstance(v, list):
        for i, x in enumerate(v):
            check_sources(x, f'{path}[{i}]')


if __name__ == '__main__':
    res = build()
    check_sources(res)
    with open(os.path.join(out, 'worker_topics.json'), 'w') as f:
        json.dump(res, f, indent=1, sort_keys=True, ensure_ascii=False)
        f.write('\n')
    print(f"worker_topics: {len(res['topics'])} topics -> {out}/worker_topics.json")
