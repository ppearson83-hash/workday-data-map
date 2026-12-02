"""Industry models (IND-001, IND-002): frameworks.json is fresh and complete, and the scorer ranks a made-up insurer as
insurance and a plain commercial chart as generic. Run: python -m pytest tests/test_industry.py"""
import json, os, re, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
import importlib.util
_spec = importlib.util.spec_from_file_location('industry_score', os.path.join(ROOT, 'industry', 'score.py'))
score = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(score)

FW = json.load(open(os.path.join(ROOT, 'industry', 'frameworks.json'), encoding='utf-8'))
SAMPLE = json.load(open(os.path.join(ROOT, 'industry', 'sample_profile.json'), encoding='utf-8'))


def test_frameworks_json_is_fresh():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'industry', 'build.py'), '--check'], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr or r.stdout


def test_every_industry_is_complete():
    ids = {d['id'] for d in FW['decisions']}
    assert len(ids) == 8
    inds = {i['id']: i for i in FW['industries']}
    assert 'generic' in inds and len(inds) >= 13
    assert [s['id'] for s in inds['insurance']['sub_sectors']] == ['pc', 'life', 'health', 'broker', 'reinsurer']
    for i in FW['industries']:
        assert set(i['decisions']) == ids, i['id']
        assert [a['kind'] for a in i['accelerators']] == ['build'] * 4 + ['operate'] * 2, i['id']
        assert len(i['accounts']) >= 5 and len(i['worktags']) >= 4 and len(i['recipes']) >= 5, i['id']
        for k in ('accounts', 'worktags', 'books', 'signals'):
            for it in i[k]:
                for p in it.get('match', []):
                    re.compile(p)


def test_sample_insurer_scores_as_pc_insurance():
    res = score.score(SAMPLE, FW)
    assert res['verdict'] == 'insurance'
    ins = next(r for r in res['industries'] if r['id'] == 'insurance')
    assert ins["fit"] >= 60
    subs = {s['id']: s for s in ins['sub_sectors']}
    assert max(subs.values(), key=lambda s: s['own_pct'])['id'] == 'pc'
    assert 'Statutory book' not in ins['missing']
    # an inactive custom worktag never counts, and delivered journal sources are ignored
    assert not any('Old Worktag' in str(x['evidence']) for k in ins['items'] for x in ins['items'][k])
    saas = next(r for r in res['industries'] if r['id'] == 'saas')
    assert saas['fit'] < ins['fit'] - 30


def test_plain_commercial_chart_is_generic():
    prof = {'label': 'plain', 'accounts': [{'name': n} for n in ['Cash', 'Accounts Payable', 'Accounts Receivable', 'Revenue', 'Cost of Sales', 'Retained Earnings']],
            'worktag_values': {'COMPANY': 1, 'COST_CENTER': 5}, 'books': [], 'book_codes': [], 'ledger_types': ['Actuals']}
    res = score.score(prof, FW)
    assert res['verdict'] == 'generic'
    assert res['generic_fit'] > res['ranking'][0]['fit']


def test_markdown_names_every_industry():
    md = score.to_markdown(score.score(SAMPLE, FW), FW)
    for i in FW['industries']:
        assert i['name'] in md


def test_frameworks_hold_no_tenant_names():
    text = json.dumps(FW).lower()
    for word in ('zjgldxrbhk', 'odpimpl', 'next level enterprises', 'advanced solutions', 'pawsworth', 'nle usa'):
        assert word not in text


def test_one_industry_account_does_not_make_a_generic_chart_industrial():
    names = ['Cash', 'Accounts Receivable', 'Accounts Payable', 'Inventory', 'Work in Process', 'Freight', 'Deferred Revenue', 'Revenue', 'Retained Earnings']
    res = score.score({'label': 'x', 'accounts': [{'name': n} for n in names], 'worktag_values': {'COMPANY': 1, 'COST_CENTER': 3}}, FW)
    assert res['verdict'] == 'generic'


def test_patterns_do_not_cross_match():
    prof = {'label': 'x', 'accounts': [{'name': 'Deferred Revenue'}], 'books': ['Tax Book'],
            'custom_worktags': [{'name': 'Annual Statement Line'}], 'custom_organizations': [{'name': 'Business Unit'}],
            'journal_sources': [{'name': 'Parent Company Allocations', 'workday_source': False}], 'spend_categories': None}
    res = {r['id']: r for r in score.score(prof, FW)['industries']}
    gen = {x['name']: x['hit'] for k in res['generic']['items'] for x in res['generic']['items'][k]}
    assert gen['Deferred revenue'] and not gen['Revenue']
    pc = next(s for s in res['insurance']['sub_sectors'] if s['id'] == 'pc')
    assert 'Jurisdiction or state' in pc['missing'] and 'Annual statement line' not in pc['missing']
    assert {'Lease or unit', 'Rent roll source'} <= set(res['real_estate']['missing'])
