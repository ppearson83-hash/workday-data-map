"""SEC-003: the public site serves only the allow-listed output folder, and nothing in it is tenant data.
Needs node (pipeline/publish.mjs) and pyarrow (pipeline/scan_public.py). Run: python -m pytest tests/test_publish.py
"""
import json, os, shutil, subprocess, sys
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
FIXTURES = os.path.join(ROOT, 'tests', 'fixtures', 'tenant_leak')
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='node is needed to run pipeline/publish.mjs')


def publish(root):
    return subprocess.run([NODE, os.path.join(root, 'pipeline', 'publish.mjs'), '--root', root],
                          capture_output=True, text=True)


def scan(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, 'pipeline', 'scan_public.py'), *args],
                          capture_output=True, text=True, cwd=ROOT)


@pytest.fixture
def repo_copy(tmp_path):
    """The files the publish step reads, copied so tests can plant strays without touching the repo."""
    for rel in ('index.html', 'app.js', 'map.js', 'procmap.js', 'nl2sql/guard.mjs', 'architecture/arch.js', 'architecture/modules.json', 'architecture/process-workshops.json', 'migrate/connectors.json', 'opmodel/operating_model.json', 'industry/frameworks.json', 'industry/published/saas.json', 'integrations/families.json', 'appmap/sample_apps.json', 'underground/routes.json', 'pipeline/publish.mjs', 'pipeline/publish.json'):
        os.makedirs(tmp_path / os.path.dirname(rel), exist_ok=True)
        shutil.copy(os.path.join(ROOT, rel), tmp_path / rel)
    for d in ('data', 'design/dist', 'vendor/duckdb', 'vendor/fonts', 'explorer'):
        shutil.copytree(os.path.join(ROOT, d), tmp_path / d)
    return tmp_path


def served(out):
    return sorted(l.strip().lstrip('/') for l in out.splitlines() if l.startswith('  /'))


def test_publish_serves_only_the_allow_list(repo_copy):
    r = publish(str(repo_copy))
    assert r.returncode == 0, r.stderr
    files = served(r.stdout)
    assert 'index.html' in files and 'app.js' in files and 'map.js' in files and 'data/tables.parquet' in files
    on_disk = sorted(os.path.relpath(os.path.join(d, f), repo_copy / 'public')
                     for d, _, fs in os.walk(repo_copy / 'public') for f in fs)
    assert on_disk == files
    for f in files:
        assert not f.startswith(('backlog/', 'pipeline/', 'kb/', 'tests/', 'blueprint/', 'mcp/')), f


def test_vercel_is_retired():
    cfg = json.load(open(os.path.join(ROOT, 'pipeline', 'publish.json')))
    assert cfg['output'] == 'public' and 'functions' not in cfg
    for f in ('vercel.json', '.vercelignore', 'api'):
        assert not os.path.exists(os.path.join(ROOT, f)), f


def test_stray_root_file_is_not_published(repo_copy):
    (repo_copy / 'stray_tenant_export.csv').write_text('worker_name\nJane Fakeworker\n')
    r = publish(str(repo_copy))
    assert r.returncode == 0, r.stderr
    assert 'stray_tenant_export.csv' not in served(r.stdout)
    assert not (repo_copy / 'public' / 'stray_tenant_export.csv').exists()


@pytest.mark.parametrize('rel', ['data/tenant_snapshot.json', 'data/notes.csv', 'explorer/debug.js'])
def test_unlisted_file_in_a_published_folder_fails(repo_copy, rel):
    (repo_copy / rel).write_text('{}')
    r = publish(str(repo_copy))
    assert r.returncode == 1
    assert rel in r.stderr


def test_published_files_hold_no_tenant_data():
    r = publish(ROOT)
    assert r.returncode == 0, r.stderr
    s = scan('--kb', os.path.join(ROOT, 'kb', 'snapshot'))
    assert s.returncode == 0, s.stdout + s.stderr
    assert 'No uncleared hits' in s.stdout
    # tenant_* columns are stripped from the snapshot by kb.refresh; source=tenant rows are still listed
    assert 'tenant columns tenant_' not in s.stdout
    assert 'finance/security/bp_security.csv: ' in s.stdout


@pytest.mark.parametrize('fixture,rules', [
    ('worker.csv', ['person_field', 'email']),
    ('host.json', ['tenant_host', 'tenant_name']),
    ('row_counts.csv', ['row_count']),
    ('membership.csv', ['membership']),
])
def test_planted_tenant_data_fails_the_scan(tmp_path, fixture, rules):
    assert publish(ROOT).returncode == 0
    out = tmp_path / 'public'
    shutil.copytree(os.path.join(ROOT, 'public'), out)
    shutil.copy(os.path.join(FIXTURES, fixture), out / 'data' / fixture)
    s = scan(str(out))
    assert s.returncode == 1, s.stdout
    for rule in rules:
        assert f'  {rule}' in s.stderr, (rule, s.stderr)


def test_tenant_file_name_fails_the_scan(tmp_path):
    assert publish(ROOT).returncode == 0
    out = tmp_path / 'public'
    shutil.copytree(os.path.join(ROOT, 'public'), out)
    (out / 'data' / 'security_tenant_snapshot.json').write_text('{}')
    s = scan(str(out))
    assert s.returncode == 1 and 'tenant_file' in s.stderr


def test_planted_tenant_data_inside_parquet_fails_the_scan(tmp_path):
    """The served format: dictionary-encoded, struct and schema-metadata values are scanned too."""
    import pyarrow as pa, pyarrow.parquet as pq
    assert publish(ROOT).returncode == 0
    out = tmp_path / 'public'
    shutil.copytree(os.path.join(ROOT, 'public'), out)
    t = pa.table({
        'table_name': pa.array(['worker', 'worker']).dictionary_encode(),
        'note': pa.array(['ok', 'contact jane.fakeworker@example.com']).dictionary_encode(),
        'extra': pa.array([{'k': 'x'}, {'k': 'https://acme.wd5.myworkday.com/acme_impl/d/home.htmld'}]),
    }).replace_schema_metadata({'origin': 'acme.myworkday.com'})
    pq.write_table(t, out / 'data' / 'tables.parquet')
    s = scan(str(out))
    assert s.returncode == 1, s.stdout
    for rule in ('email', 'tenant_host', 'tenant_name'):
        assert f'  {rule}' in s.stderr, (rule, s.stderr)
    assert "[origin]" in s.stderr  # schema metadata hit


def test_documentation_urls_are_not_tenant_hosts(tmp_path):
    out = tmp_path / 'public'
    out.mkdir()
    (out / 'doc.json').write_text('{"url": "https://doc.workday.com/en-us/reader/abc"}')
    s = scan(str(out))
    assert s.returncode == 0, s.stderr


def test_vercel_config_coming_back_fails(repo_copy):
    (repo_copy / 'vercel.json').write_text('{}')
    os.makedirs(repo_copy / 'api')
    (repo_copy / 'api' / 'x.js').write_text('export default () => {}')
    r = publish(str(repo_copy))
    assert r.returncode == 1 and 'vercel.json exists' in r.stderr and 'api exists' in r.stderr

