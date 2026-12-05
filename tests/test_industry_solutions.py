"""Industry solutions (IND-003): each solution holds together, names only real Atlas tables, business processes and
domains, loads through Tenant Build's own templates, and scores as its own industry. Run: python -m pytest tests/test_industry_solutions.py"""
import importlib.util, json, os, subprocess, sys

import duckdb
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


solutions = _mod('industry_solutions', os.path.join(ROOT, 'industry', 'solutions.py'))
score = _mod('industry_score_sol', os.path.join(ROOT, 'industry', 'score.py'))
validate = _mod('industry_validate', os.path.join(ROOT, 'industry', 'validate.py'))

IDS = solutions.keys()


def _names(sql):
    return {r[0] for r in duckdb.connect().sql(sql).fetchall()}


TABLES = _names(f"select table_name from '{ROOT}/data/tables.parquet'")
BPS = _names(f"select bp_id from '{ROOT}/data/processes.parquet'")
DOMAINS = _names(f"select distinct domain from '{ROOT}/data/domains.parquet'")
SETUP_TABLES = _names(f"select unnest(tables) from '{ROOT}/data/setup_objects.parquet'")


def test_index_is_fresh():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'industry', 'solutions.py'), '--check'], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr or r.stdout


def test_saas_golden_template_is_there():
    assert 'saas' in IDS


@pytest.mark.parametrize('ind', IDS)
def test_folder_name_matches_industry(ind):
    meta = solutions.load(ind)['meta']
    fw = json.load(open(os.path.join(ROOT, 'industry', 'frameworks.json'), encoding='utf-8'))
    inds = {i['id']: i for i in fw['industries']}
    assert meta['industry'] in inds
    sub = meta.get('sub_sector')
    if sub:
        assert sub in {s['id'] for s in inds[meta['industry']]['sub_sectors']}
    assert ind == (f"{meta['industry']}-{sub}" if sub else meta['industry'])


@pytest.mark.parametrize('ind', IDS)
def test_solution_holds_together(ind):
    assert solutions.problems(solutions.load(ind)) == []


@pytest.mark.parametrize('ind', IDS)
def test_names_only_real_atlas_objects(ind):
    meta = solutions.load(ind)['meta']
    tables = {t for c in meta['components'] for t in c['tables']} | {t for r in meta['recipes'].values() for t in r['tables']}
    bps = {b for c in meta['components'] for b in c['bps']} | {b for r in meta['recipes'].values() for b in r['bps']}
    bps |= {r['Business process'] for r in solutions.as_dicts(*solutions.load(ind)['files']['business_processes.csv'])}
    domains = {d for c in meta['components'] for d in c['domains']}
    domains |= {r['Domain'] for r in solutions.as_dicts(*solutions.load(ind)['files']['domain_policies.csv'])}
    # Tenant Build's own setup tables (bp definitions, steps, condition rules) are in the setup object list, not the catalog.
    assert sorted(tables - TABLES - SETUP_TABLES) == []
    assert sorted(bps - BPS) == []
    assert sorted(domains - DOMAINS - validate.EXTRA_DOMAINS) == []


@pytest.mark.parametrize('ind', IDS)
def test_solution_is_buildable(ind):
    """IND-004: industry/validate.py finds no gap, and it really looked (fields mapped, relationships followed, rows dry-run)."""
    sol = solutions.load(ind)
    assert solutions.problems(sol) == []
    rep = validate.validate(sol, ind, sol['edges'])
    assert rep['gaps'] == []
    n = rep['checked']
    assert n['fields'] >= n['components'] and n['relationships'] > 0 and n['operations'] > 0 and n['dry_run_rows'] > 0, n
    pub = json.load(open(os.path.join(ROOT, 'industry', 'published', f'{ind}.json'), encoding='utf-8'))
    assert pub['validation'] == rep


def _checklist_gaps(mutate):
    sol = solutions.load('saas')
    solutions.problems(sol)
    mutate(sol['meta'])
    return validate.validate(sol, 'saas', sol['edges'])['gaps']


def test_checklist_coverage_is_enforced():
    """IND-005: an uncovered area, an unknown id, a double claim or a malformed entry each fail the check."""
    def drop(m):
        for c in m['components']:
            if 'HR-REG' in c.get('covers', []):
                c['covers'] = [k for k in c['covers'] if k != 'HR-REG'] or ['HR-ORG']
    assert any(g.startswith('HR-REG') and 'not covered' in g for g in _checklist_gaps(drop))

    def unknown(m):
        m['components'][0]['covers'] = ['HR-NOPE']
    assert any('HR-NOPE' in g for g in _checklist_gaps(unknown))

    def double(m):
        m['not_applicable'] = {'HR-JOB': 'claimed and covered'}
    assert any(g.startswith('HR-JOB') and 'also marked not applicable' in g for g in _checklist_gaps(double))

    def empty(m):
        m['components'][0]['covers'] = []
    assert any('non-empty list' in g for g in _checklist_gaps(empty))

    def notdict(m):
        m['not_applicable'] = ['HR-ER']
    assert any('must map a checklist id' in g for g in _checklist_gaps(notdict))


@pytest.mark.parametrize('ind', IDS)
def test_solution_scores_as_its_own_industry(ind):
    meta = solutions.load(ind)['meta']
    res = score.score(solutions.profile(solutions.load(ind)))
    industry, sub = meta['industry'], meta.get('sub_sector')
    by = {r['id']: r for r in res['industries']}
    assert by['generic']['missing'] == [], by['generic']['missing']
    if industry != 'generic':
        assert res['verdict'] == industry
        assert by[industry]['missing'] == [], by[industry]['missing']
    if sub:
        subs = {s['id']: s for s in by[industry]['sub_sectors']}
        assert subs[sub]['missing'] == [], subs[sub]['missing']
        assert max(subs.values(), key=lambda s: s['own_pct'])['id'] == sub


@pytest.mark.parametrize('ind', IDS)
def test_every_framework_recipe_is_built(ind):
    fw = json.load(open(os.path.join(ROOT, 'industry', 'frameworks.json'), encoding='utf-8'))
    meta = solutions.load(ind)['meta']
    ind_fw = next(i for i in fw['industries'] if i['id'] == meta['industry'])
    want = {r['id'] for r in ind_fw['recipes']}
    if meta.get('sub_sector'):
        want |= {r['id'] for s in ind_fw['sub_sectors'] if s['id'] == meta['sub_sector'] for r in s['recipes']}
    assert set(solutions.load(ind)['meta']['recipes']) == want


@pytest.mark.parametrize('ind', IDS)
def test_solutions_hold_no_tenant_names(ind):
    text = open(os.path.join(ROOT, 'industry', 'published', f'{ind}.json'), encoding='utf-8').read().lower()
    for word in ('zjgldxrbhk', 'odpimpl', 'next level enterprises', 'advanced solutions', 'pawsworth', 'nle usa', 'pawsome'):
        assert word not in text


def test_ledger_rows_in_books_are_ledger_types():
    """A books.csv row with Basis "Ledger" (commitment, obligation) scores as a ledger type, not a book code."""
    sol = solutions.load('saas')
    head, rows = sol['files']['books.csv']
    row = dict.fromkeys(head, '')
    row.update({'Book code ID': 'X_LEDGER', 'Name': 'Commitment ledger', 'Basis': 'Ledger'})
    sol['files']['books.csv'] = (head, rows + [[row[h] for h in head]])
    p = solutions.profile(sol)
    assert p['ledger_types'] == ['Actuals', 'Commitment ledger']
    assert 'Commitment ledger' not in p['book_codes']
    assert solutions.profile(solutions.load('saas'))['ledger_types'] == ['Actuals']
