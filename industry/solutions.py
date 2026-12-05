"""IND-003: industry solutions. A complete Workday build for one invented company per industry, kept as load files.

Each industry/solutions/<industry>/ folder holds solution.json (the components in build order, with the Workday tables,
business processes and security domains each one touches, and how it goes in) and one CSV per component. This script
checks every file and every cross-reference inside a solution, then writes industry/solutions/index.json, which the
Build page (#industry/<industry>/solution) reads.

Run: python3 industry/solutions.py           (writes industry/solutions/index.json)
     python3 industry/solutions.py --check   (fails if a solution is broken or index.json is stale; used by tests)

Tests (tests/test_industry_solutions.py) also check every table, business process and domain against the Atlas
data in data/, load the template-backed files through Tenant Build's own template reader, and score each solution
with industry/score.py: a solution must score as its own industry.
Stdlib only. Our own words; every company, person, address and ID in a solution is invented.
"""
import csv, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOL = os.path.join(HERE, 'solutions')
OUT = os.path.join(SOL, 'index.json')
METHODS = {
    'api': 'Loaded by Tenant Build through the API, previewed first and read back after every write',
    'eib': 'A load file a person loads in Workday (Tenant Build writes the file and reads the result back)',
    'guided': 'A checklist a person follows in Workday, because there is no web service for it',
    'delivered': 'Workday ships it; check it exists and add what is listed',
    'integration': 'Created by an integration once the solution is live',
}
KINDS = ('setup', 'proof')
ACCOUNT_TYPES = {'Asset', 'Liability', 'Equity', 'Revenue', 'Expense', 'Statistical'}


def read_csv(path):
    with open(path, newline='', encoding='utf-8') as f:
        rows = list(csv.reader(f))
    return rows[0], [r for r in rows[1:] if any(c.strip() for c in r)]


def as_dicts(head, rows):
    return [dict(zip(head, r)) for r in rows]


def split(v):
    return [x.strip() for x in (v or '').split(';') if x.strip()]


def load(industry):
    """The solution with every file read: {'meta': solution.json, 'files': {name: (head, rows)}}."""
    d = os.path.join(SOL, industry)
    with open(os.path.join(d, 'solution.json'), encoding='utf-8') as f:
        meta = json.load(f)
    files = {f: read_csv(os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith('.csv')}
    return {'meta': meta, 'files': files}


def decision_ids():
    with open(os.path.join(HERE, 'frameworks.json'), encoding='utf-8') as f:
        return {d['id'] for d in json.load(f)['decisions']}


def problems(sol):
    """Everything wrong inside one solution, as readable strings. Empty means it holds together."""
    try:
        return _problems(sol)
    except KeyError as e:
        return [f'missing field or column {e}']


def _problems(sol):
    meta, files, out = sol['meta'], sol['files'], []
    decisions = decision_ids()
    D = {f: as_dicts(*files[f]) for f in files}
    named = []
    for c in meta['components']:
        for k in ('id', 'title', 'what', 'method', 'kind', 'tables', 'bps', 'domains', 'decisions'):
            if k not in c:
                out.append(f"component {c.get('id')}: no {k}")
        if c.get('method') not in METHODS:
            out.append(f"component {c['id']}: method {c.get('method')} is not one of {sorted(METHODS)}")
        for d in c.get('decisions', []):
            if d not in decisions:
                out.append(f"component {c['id']}: decision {d} is not one of the eight")
        if c.get('kind') not in KINDS:
            out.append(f"component {c['id']}: kind {c.get('kind')} is not setup or proof")
        for f in [c.get('file')] + c.get('also', []):
            if f:
                named.append(f)
                if f not in files:
                    out.append(f"component {c['id']}: file {f} is missing")
                elif not files[f][1]:
                    out.append(f"component {c['id']}: file {f} has no rows")
    for rid, r in meta.get('recipes', {}).items():
        for k in ('how', 'bps', 'tables'):
            if k not in r:
                out.append(f'recipe {rid}: no {k}')
    for f in files:
        if f not in named:
            out.append(f'{f} is not named by any component')
        head, rows = files[f]
        for i, r in enumerate(rows, 2):
            if len(r) != len(head):
                out.append(f'{f} line {i}: {len(r)} values for {len(head)} columns')
    if out:
        return out

    def ids(f, col):
        return {r[col] for r in D.get(f, [])}

    def need(f, col, allowed, what, many=False):
        for r in D.get(f, []):
            for v in (split(r[col]) if many else [r[col]]):
                if v and v not in allowed:
                    out.append(f'{f}: {col} {v} is not a known {what}')

    def unique(f, col):
        seen = set()
        for r in D.get(f, []):
            if r[col] in seen:
                out.append(f'{f}: {col} {r[col]} appears twice')
            seen.add(r[col])

    companies = ids('companies.csv', 'Company ID')
    accounts = ids('ledger_accounts.csv', 'Account number')
    summaries = ids('account_summaries.csv', 'Summary ID')
    groups = ids('security_groups.csv', 'Group name')
    worktags = ids('worktag_types.csv', 'Worktag')
    for f, col in [('companies.csv', 'Company ID'), ('ledger_accounts.csv', 'Account number'), ('account_summaries.csv', 'Summary ID'),
                   ('security_groups.csv', 'Group name'), ('sales_items.csv', 'Sales item ID'), ('spend_categories.csv', 'Spend category ID'),
                   ('revenue_categories.csv', 'Revenue category ID'), ('job_profiles.csv', 'Job profile ID'), ('locations.csv', 'Location ID'),
                   ('cost_centers.csv', 'Organisation ID'), ('supervisory_orgs.csv', 'Organisation ID'), ('regions.csv', 'Region ID'),
                   ('customers.csv', 'Customer ID'), ('divisions.csv', 'Organization ID'), ('integrations.csv', 'Integration ID'),
                   ('plan_tiers.csv', 'Worktag value ID'), ('job_families.csv', 'Job family ID'), ('journal_sources.csv', 'Journal source ID')]:
        unique(f, col)
    need('companies.csv', 'Fiscal schedule', ids('fiscal_schedule.csv', 'Fiscal schedule ID'), 'fiscal schedule')
    need('companies.csv', 'Company hierarchy', ids('company_hierarchy.csv', 'Hierarchy ID'), 'company hierarchy')
    need('company_hierarchy.csv', 'Companies', companies, 'company', many=True)
    need('account_summaries.csv', 'Parent', summaries, 'summary')
    need('ledger_accounts.csv', 'Summary', summaries, 'summary')
    need('ledger_accounts.csv', 'Required worktags', worktags, 'worktag', many=True)
    for r in D.get('ledger_accounts.csv', []):
        if r['Account type'] not in ACCOUNT_TYPES:
            out.append(f"ledger_accounts.csv: account {r['Account number']} has type {r['Account type']}")
        if r['Decision'] not in decisions:
            out.append(f"ledger_accounts.csv: account {r['Account number']} has decision {r['Decision']}")
    # free-text account columns: every four-digit number in them must be an account in the chart
    for f, col in [('posting_rules.csv', 'Ledger account'), ('projects.csv', 'Capitalise to')]:
        for r in D.get(f, []):
            for n in re.findall(r'\b\d{4}\b', r[col]):
                if n not in accounts:
                    out.append(f'{f}: {col} names account {n}, which is not in the chart')
    need('account_sets.csv', 'Used by', companies, 'company', many=True)
    need('books.csv', 'Companies', companies, 'company', many=True)
    need('regions.csv', 'Parent', ids('regions.csv', 'Region ID'), 'region')
    need('divisions.csv', 'Superior', ids('divisions.csv', 'Organization ID'), 'division')
    need('revenue_categories.csv', 'Revenue account', accounts, 'account')
    need('revenue_categories.csv', 'Deferred revenue account', accounts, 'account')
    need('spend_categories.csv', 'Ledger account', accounts, 'account')
    need('sales_items.csv', 'Revenue category', ids('revenue_categories.csv', 'Revenue category ID'), 'revenue category')
    need('sales_items.csv', 'Plan tier', ids('plan_tiers.csv', 'Worktag value ID'), 'plan tier')
    need('sales_items.csv', 'Division', ids('divisions.csv', 'Organization ID'), 'division')
    need('cost_center_hierarchy.csv', 'Superior', ids('cost_center_hierarchy.csv', 'Hierarchy ID'), 'cost center hierarchy')
    need('cost_center_hierarchy.csv', 'Cost centers', ids('cost_centers.csv', 'Organisation ID'), 'cost center', many=True)
    placed = {c for r in D.get('cost_center_hierarchy.csv', []) for c in split(r['Cost centers'])}
    for cc in ids('cost_centers.csv', 'Organisation ID') - placed:
        out.append(f'cost_center_hierarchy.csv: cost center {cc} sits in no branch')
    need('supervisory_orgs.csv', 'Superior', ids('supervisory_orgs.csv', 'Organisation ID'), 'supervisory organisation')
    need('supervisory_orgs.csv', 'Primary location', ids('locations.csv', 'Location ID'), 'location')
    need('location_hierarchy.csv', 'Superior', ids('location_hierarchy.csv', 'Organisation ID'), 'location hierarchy')
    need('job_family_groups.csv', 'Job families', ids('job_families.csv', 'Job family ID'), 'job family', many=True)
    need('job_profiles.csv', 'Job family', ids('job_families.csv', 'Job family ID'), 'job family')
    need('domain_policies.csv', 'Group name', groups, 'security group')
    need('business_processes.csv', 'Who', groups, 'security group')
    need('reports.csv', 'Who runs it', groups, 'security group')
    need('customers.csv', 'Company', companies, 'company')
    need('customers.csv', 'Region', ids('regions.csv', 'Region ID'), 'region')
    need('customer_contracts.csv', 'Customer', ids('customers.csv', 'Customer ID') | companies, 'customer')
    need('customer_contracts.csv', 'Company', companies, 'company')
    need('customer_contracts.csv', 'Sales item', ids('sales_items.csv', 'Sales item ID'), 'sales item')
    need('projects.csv', 'Company', companies, 'company')
    need('projects.csv', 'Cost center', ids('cost_centers.csv', 'Organisation ID'), 'cost center')
    need('projects.csv', 'Sales item', ids('sales_items.csv', 'Sales item ID'), 'sales item')
    need('journal_sources.csv', 'Integration', ids('integrations.csv', 'Integration ID'), 'integration')
    # every security group is used, and every finance job a process step needs has a profile
    used = {r['Group name'] for r in D.get('domain_policies.csv', [])} | {r['Who'] for r in D.get('business_processes.csv', [])}
    for g in groups - used:
        out.append(f'security_groups.csv: {g} has no domain policy and no process step')
    return out


def profile(sol):
    """The solution summarised the way industry/score.py reads a tenant's FDM, so it can be scored like a tenant."""
    D = {f: as_dicts(*sol['files'][f]) for f in sol['files']}
    count = lambda f: len(D.get(f, []))
    wv = {'COMPANY': count('companies.csv'), 'COST_CENTER': count('cost_centers.csv'), 'REGION': count('regions.csv'),
          'LOCATION': count('locations.csv'), 'LEDGER_ACCOUNT_SUMMARY': count('account_summaries.csv'),
          'INTERCOMPANY_AFFILIATE': count('companies.csv'), 'SPEND_CATEGORY': count('spend_categories.csv'),
          'REVENUE_CATEGORY': count('revenue_categories.csv'), 'SALES_ITEM': count('sales_items.csv'),
          'CUSTOMER': count('customers.csv'), 'CUSTOMER_CONTRACT': len({r['Contract ID'] for r in D.get('customer_contracts.csv', [])}),
          'PROJECT': count('projects.csv')}
    customs = {r['Custom worktag'] for r in D.get('plan_tiers.csv', [])}
    orgs = {r['Custom organization type'] for r in D.get('divisions.csv', [])}
    books = D.get('books.csv', [])
    return {
        'label': sol['meta']['name'],
        'accounts': [{'code': r['Account number'], 'name': r['Name'], 'type': r['Account type']} for r in D.get('ledger_accounts.csv', [])],
        'worktag_values': {k: v for k, v in wv.items() if v},
        'custom_worktags': [{'type': f'CUSTOM_WORKTAG_{i}', 'name': n, 'active': True} for i, n in enumerate(sorted(customs), 1)],
        'custom_organizations': [{'name': n, 'active': True} for n in sorted(orgs)],
        'books': [b['Name'] for b in books if b['Basis'] == 'Primary'],
        'book_codes': [b['Name'] for b in books if b['Basis'] != 'Primary'],
        'ledger_types': ['Actuals'],
        'journal_sources': [{'name': r['Name'], 'workday_source': False} for r in D.get('journal_sources.csv', [])],
        'posting_rules': sorted({r['Posting rule type'] for r in D.get('posting_rules.csv', [])}),
        'spend_categories': [r['Name'] for r in D.get('spend_categories.csv', [])],
        'revenue_categories': [r['Name'] for r in D.get('revenue_categories.csv', [])],
        'sales_items': [r['Name'] for r in D.get('sales_items.csv', [])],
    }


def build():
    sols = []
    for ind in sorted(os.listdir(SOL)):
        if not os.path.isfile(os.path.join(SOL, ind, 'solution.json')):
            continue
        sol = load(ind)
        bad = problems(sol)
        if bad:
            raise SystemExit(f'industry solution {ind} is broken:\n  ' + '\n  '.join(bad))
        meta = sol['meta']
        comps = []
        for n, c in enumerate(meta['components'], 1):
            files = [f for f in [c.get('file')] + c.get('also', []) if f]
            comps.append({**c, 'n': n, 'files': [{'name': f, 'columns': sol['files'][f][0], 'lines': sol['files'][f][1]} for f in files]})
        sols.append({'industry': meta['industry'], 'name': meta['name'], 'summary': meta['summary'], 'scenario': meta['scenario'],
                     'components': comps, 'recipes': meta['recipes'],
                     'counts': {'components': len(comps), 'files': len(sol['files']), 'lines': sum(len(r) for _, r in sol['files'].values())}})
    return {'_comment': 'IND-003. Built by industry/solutions.py from industry/solutions/<industry>/; do not edit by hand. Invented companies and IDs; our own words.',
            'version': 1, 'methods': METHODS, 'solutions': sols}


def main(argv):
    text = json.dumps(build(), indent=1, ensure_ascii=False) + '\n'
    if '--check' in argv:
        if not os.path.exists(OUT) or open(OUT, encoding='utf-8').read() != text:
            sys.exit('industry/solutions/index.json is stale: run python3 industry/solutions.py')
        return
    open(OUT, 'w', encoding='utf-8').write(text)
    print(f'wrote {os.path.relpath(OUT)}')


if __name__ == '__main__':
    main(sys.argv[1:])
