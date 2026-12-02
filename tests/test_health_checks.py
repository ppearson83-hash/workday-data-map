"""data/health_checks.parquet: derived from backlog/health/checks.json with tenant-free fields only (SEC-003)."""
import copy, hashlib, importlib.util, json, os, subprocess, sys
import pyarrow.parquet as pq
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CATALOGUE = os.path.join(ROOT, 'backlog', 'health', 'checks.json')
OUT = os.path.join(ROOT, 'data', 'health_checks.parquet')
SCRIPT = os.path.join(ROOT, 'pipeline', 'health_checks.py')

spec = importlib.util.spec_from_file_location('health_checks', SCRIPT)
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)

DROPPED = {'evidence', 'evidence_package', 'source_checks', 'frequency', 'query', 'threshold'}


@pytest.fixture(scope='module')
def catalogue():
    return json.load(open(CATALOGUE, encoding='utf-8'))


@pytest.fixture(scope='module')
def published():
    return pq.read_table(OUT).to_pylist()


def test_derive_keeps_only_tenant_free_columns(catalogue):
    rows = hc.derive(catalogue)
    assert len(rows) == len(catalogue['checks'])
    for r in rows:
        assert list(r) == hc.COLUMNS
        assert not DROPPED & set(r)
    assert [r['id'] for r in rows] == sorted(c['id'] for c in catalogue['checks'])


def test_derive_of_real_catalogue_is_clean(catalogue):
    assert hc.scrub(hc.derive(catalogue)) == []


def test_capture_clauses_dropped_from_query_source():
    src = ('Workday Accounts (workday_account) joined to security group membership; '
           'tenant capture tenant_domain_permissions.csv and tenant_bp_policies.csv for group rights')
    assert hc.clean_source(src) == 'Workday Accounts (workday_account) joined to security group membership'
    assert hc.clean_source('tenant_bp_policies.csv approve_groups, plus BP definitions (a; b); event_record') == 'BP definitions (a; b); event_record'
    assert hc.clean_source('Trial Balance (filtered; default accounts) plus Journals') == 'Trial Balance (filtered; default accounts) plus Journals'


def test_group_names_are_rewritten():
    assert 'Implementers' not in hc.rewrite('removes Implementers from production')
    assert 'ISSG' not in hc.rewrite('splits ISSGs and its ISSG')
    assert 'ccountant' not in hc.rewrite('General ledger accountant clears it')


@pytest.mark.parametrize('field,value', [
    ('risk', 'Seen in the demo tenant: 14 workers'),
    ('metric', 'count from the capture of 2026-11'),
    ('fix_hint', 'Remove the Implementers group'),
    ('threshold_red', 'any ISSG with Put'),
    ('title', 'Accountant group holds Modify'),
    ('tables', ['worker', 'tenant_domain_permissions.csv']),
])
def test_scrub_rejects_capture_text(catalogue, field, value):
    rows = copy.deepcopy(hc.derive(catalogue))
    rows[0][field] = value
    hits = hc.scrub(rows)
    assert hits and hits[0][0] == rows[0]['id'] and hits[0][1] == field


def test_scrub_rejects_extra_columns(catalogue):
    rows = copy.deepcopy(hc.derive(catalogue))
    rows[0]['evidence'] = 'Workday IDs'
    assert any(h[2] == 'columns' for h in hc.scrub(rows))


def test_build_fails_when_capture_text_slips_through(catalogue, tmp_path):
    bad = copy.deepcopy(catalogue)
    bad['checks'][0]['risk'] += ' The demo tenant has 3 such accounts in the Accountant group.'
    src = tmp_path / 'checks.json'
    src.write_text(json.dumps(bad))
    r = subprocess.run([sys.executable, SCRIPT, str(src), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode != 0
    assert 'demo_tenant' in r.stderr and 'group_accountant' in r.stderr
    assert not (tmp_path / 'health_checks.parquet').exists()


def test_published_file_matches_catalogue(catalogue, published):
    assert published == hc.derive(catalogue), 'data/health_checks.parquet is stale; rerun pipeline/run.sh'
    assert pq.read_schema(OUT).names == hc.COLUMNS


def test_published_file_is_clean(published):
    assert hc.scrub(published) == []
    for r in published:
        assert r['pillar'] in {'data', 'config', 'integration'}
        assert 1 <= r['severity'] <= 5
        assert r['query_type'] and r['query_source'] and r['threshold_red']


def test_manifest_records_catalogue_hash():
    m = json.load(open(os.path.join(ROOT, 'data', 'manifest.json')))
    want = hashlib.sha256(open(CATALOGUE, 'rb').read()).hexdigest()
    assert m['inputs']['backlog/health/checks.json']['sha256'] == want, (
        'backlog/health/checks.json changed since data/ was built; rerun pipeline/run.sh')
    assert 'pipeline/health_checks.py' in m['pipeline']['files']
