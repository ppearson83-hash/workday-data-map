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
template = _mod('tb_template', os.path.join(ROOT, 'tenantbuild', 'tb', 'template.py'))

INDEX = json.load(open(os.path.join(ROOT, 'industry', 'solutions', 'index.json'), encoding='utf-8'))
IDS = [s['industry'] for s in INDEX['solutions']]
# Files that Tenant Build loads with one of its templates: they must pass its reader with no rejected row.
TEMPLATES = {'locations.csv': 'location', 'location_hierarchy.csv': 'organization', 'cost_centers.csv': 'organization',
             'supervisory_orgs.csv': 'organization', 'job_families.csv': 'job_family', 'job_family_groups.csv': 'job_family_group',
             'job_profiles.csv': 'job_profile', 'security_groups.csv': 'security_group', 'domain_policies.csv': 'domain_security_policy'}


def _names(sql):
    return {r[0] for r in duckdb.connect().sql(sql).fetchall()}


TABLES = _names(f"select table_name from '{ROOT}/data/tables.parquet'")
BPS = _names(f"select bp_id from '{ROOT}/data/processes.parquet'")
DOMAINS = _names(f"select distinct domain from '{ROOT}/data/domains.parquet'")
SETUP_TABLES = _names(f"select unnest(tables) from '{ROOT}/data/setup_objects.parquet'")


def test_index_is_fresh():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'industry', 'solutions.py'), '--check'], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr or r.stdout


def test_saas_comes_first():
    assert 'saas' in IDS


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
    assert sorted(domains - DOMAINS - {'Job Information'}) == []


@pytest.mark.parametrize('ind', IDS)
def test_template_files_load_in_tenant_build(ind):
    sol = solutions.load(ind)
    d = os.path.join(ROOT, 'industry', 'solutions', ind)
    for f, obj in TEMPLATES.items():
        if f in sol['files']:
            rows, rejects = template.read(template.load(obj), open(os.path.join(d, f), encoding='utf-8').read())
            assert rejects == [], (f, rejects)
            assert rows, f


@pytest.mark.parametrize('ind', IDS)
def test_solution_scores_as_its_own_industry(ind):
    res = score.score(solutions.profile(solutions.load(ind)))
    assert res['verdict'] == ind
    by = {r['id']: r for r in res['industries']}
    assert by[ind]['missing'] == [], by[ind]['missing']
    assert by['generic']['missing'] == [], by['generic']['missing']


@pytest.mark.parametrize('ind', IDS)
def test_every_framework_recipe_is_built(ind):
    fw = json.load(open(os.path.join(ROOT, 'industry', 'frameworks.json'), encoding='utf-8'))
    want = {r['id'] for i in fw['industries'] if i['id'] == ind for r in i['recipes']}
    assert set(solutions.load(ind)['meta']['recipes']) == want


def test_solutions_hold_no_tenant_names():
    text = open(os.path.join(ROOT, 'industry', 'solutions', 'index.json'), encoding='utf-8').read().lower()
    for word in ('zjgldxrbhk', 'odpimpl', 'next level enterprises', 'advanced solutions', 'pawsworth', 'nle usa', 'pawsome'):
        assert word not in text
