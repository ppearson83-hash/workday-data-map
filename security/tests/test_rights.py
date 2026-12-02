"""SEC-019: every published file and every source has a rights row (run by pytest in CI)."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('check_rights', ROOT / 'security' / 'rights' / 'check_rights.py')
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)


@pytest.fixture(scope='module')
def base():
    return {'rows': cr.load(), 'files': cr.tracked(), 'kb': cr.kb_sources()}


def run(base, **kw):
    args = {k: copy.deepcopy(v) for k, v in base.items()}
    args.update(kw)
    return cr.check(**args)


def test_the_register_covers_the_repository(base):
    assert run(base) == []


def test_a_file_with_no_row_fails(base):
    rows = [r for r in base['rows'] if r['id'] != 'F-OURS']
    assert any('newdir/thing.txt: no register row' in b for b in run(base, rows=rows, files=base['files'] + ['newdir/thing.txt']))


def test_the_licence_is_apache_and_the_notice_keeps_the_caveat():
    assert 'Version 2.0, January 2004' in (ROOT / 'LICENSE').read_text()
    assert 'not cleared for commercial use' in (ROOT / 'NOTICE').read_text().lower()


def test_a_new_source_export_needs_its_own_row(base):
    path = 'pipeline/source/another_export.csv'
    bad = run(base, files=base['files'] + [path])
    assert any(path in b and 'its own' in b for b in bad), bad


def test_a_new_data_product_on_the_site_needs_its_own_row(tmp_path):
    root = tmp_path
    (root / 'pipeline' / 'source').mkdir(parents=True)
    (root / 'pipeline' / 'source' / 'SOURCES.json').write_text('{}')
    (root / 'pipeline' / 'publish.json').write_text(json.dumps({'files': [], 'dirs': {'data': ['*.parquet']}}))
    (root / 'data').mkdir()
    (root / 'data' / 'new_product.parquet').write_text('x')
    (root / 'mcp' / 'data').mkdir(parents=True)
    rows = [r for r in cr.load() if r['id'] in ('F-OURS', 'S-OURS')]
    rows[0] = dict(rows[0], patterns=rows[0]['patterns'] + ';data/**')   # only the catch-all covers it
    bad = cr.check(root=root, rows=rows, files=['data/new_product.parquet'], kb={},
                   signoff={'name': 'x', 'date': '2026-12-02'})
    assert any('data/new_product.parquet' in b and 'its own' in b for b in bad), bad


def test_a_withdrawn_file_in_the_repository_fails(base):
    for p in ('kb/snapshot/finance/tenant/tenant_domain_permissions.csv',
              'kb/snapshot/finance/security/tenant/x.csv',            # deeper than one folder
              'finance-kb/exports/tenant_new_export.csv'):           # a new tenant_ export anywhere
        bad = run(base, files=base['files'] + [p])
        assert any(p in b and 'withdrawn' in b for b in bad), p


def test_a_new_kb_source_or_link_host_needs_a_source_row(base):
    kb = dict(base['kb'], **{'wikipedia': 'kb/snapshot/hr/x.csv', 'example.org': 'kb/snapshot/hr/y.csv'})
    bad = run(base, kb=kb)
    assert any("'wikipedia'" in b for b in bad) and any("'example.org'" in b for b in bad)


def test_every_kb_source_today_maps_to_a_row(base):
    for t in ('catalog', 'public_api_directory', 'workday_docs', 'tenant', 'inferred', 'course manual', 'api_list',
              'general-knowledge', 'public citation', 'doc.workday.com', 'community.workday.com/sites/default/files'):
        assert t in base['kb'], t
    srows = [r for r in base['rows'] if r['kind'] == 'source']
    import re
    for t in base['kb']:
        assert any(re.search(r['patterns'], t) for r in srows), t


def test_an_open_row_needs_an_owner_and_a_date(base):
    rows = [dict(r, owner='') if r['id'] == 'S-CATALOG' else r for r in base['rows']]
    assert any('S-CATALOG' in b and 'owner' in b for b in run(base, rows=rows))


def test_nothing_is_cleared_for_commercial_use_before_the_sign_off(base):
    rows = [dict(r, commercial_use='cleared') if r['id'] == 'S-CATALOG' else r for r in base['rows']]
    assert any('S-CATALOG' in b and 'before the legal sign-off' in b for b in run(base, rows=rows))
    assert not any('before the legal sign-off' in b
                   for b in run(base, rows=rows, signoff={'name': 'Counsel', 'date': '2027-01-10'}))
    # our own Apache work and MIT open source may be cleared before the sign-off; a note saying 'open source' is not enough
    assert not any('before the legal sign-off' in b for b in run(base))
    rows = [dict(r, terms='see S-TENANT', notes='open source') if r['id'] == 'F-VENDOR' else r for r in base['rows']]
    assert any('F-VENDOR' in b and 'before the legal sign-off' in b for b in run(base, rows=rows))


def test_the_source_tokens_split_like_the_kb_writes_them():
    assert list(cr.source_tokens('catalog(domain,tables); inferred(functional_area,groups)')) == ['catalog', 'inferred']
    assert list(cr.source_tokens('catalog+workday_docs+public_api_directory+tenant')) == [
        'catalog', 'workday_docs', 'public_api_directory', 'tenant']
    assert list(cr.source_tokens('inferred:security_domains_hr.typical_groups')) == ['inferred']
    assert cr._host_key('raw.githubusercontent.com/a/b/master/x.wsdl') == 'github.com/a/b'
    assert cr._host_key('community.workday.com/sites/default/files/file-hosting/productionapi/x') == \
        'community.workday.com/sites/default/files'
    assert cr._host_key('doc.workday.com/workday-education/en-us/course') == 'doc.workday.com/workday-education'
    assert list(cr.source_tokens('docs.example.com')) == ['docs.example.com']   # a dot no longer splits a name


def test_workday_schema_files_are_not_our_apache_work(base):
    for p in ('tenantbuild/schemas/Human_Resources.Put_Location.xsd',
              'engine/knowledge/wsdl/Absence_Management_v45.0_Enter_Time_Off.xsd'):
        assert [r['id'] for r in cr.rows_for(p, [r for r in base['rows'] if r['kind'] == 'files'])] == \
            ['F-WORKDAY-SCHEMAS'], p
    assert {r['id']: r for r in base['rows']}['F-WORKDAY-SCHEMAS']['publish_decision'] == 'private'
    # Our own invented supplier schema in the engine's fixtures is not Workday's.
    assert [r['id'] for r in cr.rows_for('engine/ingest/fixtures/group_life.xsd',
                                         [r for r in base['rows'] if r['kind'] == 'files'])] == ['F-OURS']


def test_tenant_derived_files_are_not_our_apache_work(base):
    frows = [r for r in base['rows'] if r['kind'] == 'files']
    for p in ('capture/store/tenant_settings.json', 'kb/samples/hr/x.csv'):
        ids = [r['id'] for r in cr.rows_for(p, frows)]
        assert ids and 'F-OURS' not in ids, (p, ids)


def test_the_glob_matcher_needs_no_new_python():
    assert cr.matches('a/b/c.csv', '**/c.csv') and cr.matches('c.csv', '**/c.csv')
    assert cr.matches('kb/snapshot/x/y/tenant/z.csv', 'kb/snapshot/**/tenant/**')
    assert not cr.matches('data/x/y.parquet', 'data/*.parquet') and cr.matches('data/y.parquet', 'data/*.parquet')
    assert cr.matches('data/process_steps.arrow', 'data/process_*.*')


def test_json_sources_and_md_link_hosts_are_scanned(tmp_path):
    (tmp_path / 'kb' / 'snapshot' / 'hr').mkdir(parents=True)
    (tmp_path / 'kb' / 'snapshot' / 'hr' / 'x.json').write_text(json.dumps({'a': [{'sources': ['wikipedia (x)']}]}))
    (tmp_path / 'kb' / 'snapshot' / 'hr' / 'y.md').write_text('see https://example.org/page')
    (tmp_path / 'kb' / 'snapshot' / 'hr' / 'z.csv').write_text('id,answer_source\n1,blogs\n')
    found = cr.kb_sources(tmp_path)
    assert {'wikipedia', 'example.org', 'blogs'} <= set(found), found


def test_a_sources_json_entry_without_a_row_fails(tmp_path):
    root = tmp_path
    (root / 'pipeline' / 'source').mkdir(parents=True)
    (root / 'pipeline' / 'source' / 'SOURCES.json').write_text(json.dumps({'mystery.csv': {}}))
    (root / 'pipeline' / 'publish.json').write_text(json.dumps({'files': []}))
    rows = [r for r in cr.load() if r['id'] in ('F-OURS', 'S-OURS')]
    bad = cr.check(root=root, rows=rows, files=[], kb={}, signoff={'name': 'x', 'date': '2026-12-02'})
    assert any('mystery.csv' in b and 'SOURCES.json' in b for b in bad), bad


def test_the_caveat_and_the_licence_are_enforced(tmp_path):
    root = tmp_path
    (root / 'pipeline' / 'source').mkdir(parents=True)
    (root / 'pipeline' / 'source' / 'SOURCES.json').write_text('{}')
    (root / 'pipeline' / 'publish.json').write_text(json.dumps({'files': []}))
    (root / 'README.md').write_text('hello')
    (root / 'NOTICE').write_text('Not cleared for commercial use.')
    (root / 'LICENSE').write_text('MIT License')
    rows = [r for r in cr.load() if r['id'] in ('F-OURS', 'S-OURS')]
    bad = cr.check(root=root, rows=rows, files=[], kb={}, signoff={})
    assert any(b.startswith('README.md') for b in bad) and not any(b.startswith('NOTICE') for b in bad)
    assert any(b.startswith('LICENSE') for b in bad)


def test_a_bad_pattern_is_reported_not_raised(base):
    rows = [dict(r, patterns='^(broken') if r['id'] == 'S-COMMUNITY' else r for r in base['rows']]
    assert any('S-COMMUNITY' in b and 'patterns do not load' in b for b in run(base, rows=rows))


def test_a_stale_review_date_warns_but_does_not_fail(base):
    warnings = []
    assert run(base, today='2030-01-01', warnings=warnings) == []
    assert any('S-CATALOG' in w and 'has passed' in w for w in warnings)


def test_a_withdrawn_export_name_inside_the_map_fails(tmp_path):
    import gzip
    root = tmp_path
    (root / 'pipeline' / 'source').mkdir(parents=True)
    (root / 'pipeline' / 'source' / 'SOURCES.json').write_text('{}')
    (root / 'pipeline' / 'publish.json').write_text(json.dumps({'files': []}))
    (root / 'mcp' / 'data').mkdir(parents=True)
    (root / 'mcp' / 'data' / 'map.json.gz').write_bytes(gzip.compress(b'{"f": "tenant/tenant_domain_permissions.csv"}'))
    rows = [r for r in cr.load() if r['id'] in ('F-OURS', 'S-OURS', 'F-MAP', 'F-TENANT-RAW')]
    bad = cr.check(root=root, rows=rows, files=[], kb={}, signoff={'name': 'x', 'date': '2026-12-02'})
    assert any('map.json.gz' in b and 'tenant_domain_permissions' in b for b in bad), bad


def test_a_workday_derived_file_only_the_catch_all_covers_fails(base, tmp_path):
    root = tmp_path
    (root / 'pipeline' / 'source').mkdir(parents=True)
    (root / 'pipeline' / 'source' / 'SOURCES.json').write_text('{}')
    (root / 'pipeline' / 'publish.json').write_text(json.dumps({'files': []}))
    (root / 'newmod').mkdir()
    (root / 'newmod' / 'fields.csv').write_text('field,source\nx,public_api_directory\n')
    (root / 'newmod' / 'notes.csv').write_text('field,source\nx,inferred\n')
    rows = [r for r in cr.load() if r['kind'] == 'source' or r['id'] == 'F-OURS']
    bad = cr.check(root=root, rows=rows, files=['newmod/fields.csv', 'newmod/notes.csv'], kb={},
                   signoff={'name': 'x', 'date': '2026-12-02'})
    assert any('newmod/fields.csv' in b and 'Workday sources' in b for b in bad), bad
    assert not any('newmod/notes.csv' in b for b in bad), bad


def test_the_open_licence_exemption_needs_the_whole_terms_field(base):
    rows = [dict(r, terms='not an Apache License 2.0 grant') if r['id'] == 'F-SITE' else r for r in base['rows']]
    assert any('F-SITE' in b and 'before the legal sign-off' in b for b in run(base, rows=rows))


def test_a_comment_after_a_glob_is_ignored(tmp_path):
    (tmp_path / 'security' / 'rights').mkdir(parents=True)
    (tmp_path / 'security' / 'rights' / 'list.txt').write_text('# header\ndata/a.*   # the a product\n')
    assert cr.patterns({'patterns': '@list.txt'}, tmp_path) == ['data/a.*']


def test_a_missing_duckdb_is_reported(monkeypatch, tmp_path):
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, '__import__',
                        lambda n, *a, **k: (_ for _ in ()).throw(ImportError(n)) if n == 'duckdb' else real(n, *a, **k))
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'x.parquet').write_text('x')
    with pytest.raises(RuntimeError, match='duckdb is needed'):
        cr.kb_sources(tmp_path)


def test_a_private_export_must_not_be_in_the_repository_but_may_be_named():
    """SEC-039: the raw source exports are `private`. The file itself fails; its name in SOURCES.json does not."""
    rows = cr.load(cr.ROOT / 'security' / 'rights' / 'register.csv')
    assert {r['id']: r['publish_decision'] for r in rows}['F-SOURCE-CATALOG'] == 'private'
    assert {r['id']: r['publish_decision'] for r in rows}['F-SOURCE-OPS'] == 'private'
    files = cr.tracked(cr.ROOT)
    bad = cr.check(files=files + ['pipeline/source/workday_core_catalog.xlsx'])
    assert any('workday_core_catalog.xlsx' in b and 'private store' in b for b in bad), bad
    assert not [b for b in cr.check(files=files) if 'private' in b]


def test_a_moved_or_recased_copy_of_a_private_export_fails():
    """SEC-039: a private export is caught by its file name in any folder and in any case."""
    files = cr.tracked(cr.ROOT)
    copies = ['data/workday_api_operations.csv', 'Pipeline/Source/WORKDAY_CORE_CATALOG.XLSX', 'kb/raw/workday_api_operations.csv']
    bad = cr.check(files=files + copies, kb={})
    for f in copies:
        assert any(b.startswith(f + ':') and 'name of a private export' in b for b in bad), (f, bad)
    assert not [b for b in cr.check(files=files, kb={}) if 'private export' in b]


def test_a_renamed_copy_of_a_raw_export_is_caught_by_its_bytes(tmp_path):
    """SEC-039: SOURCES.json records each raw export's size and sha256, so a renamed copy is still found."""
    import hashlib
    blob = b'raw export bytes'
    (tmp_path / 'pipeline' / 'source').mkdir(parents=True)
    (tmp_path / 'pipeline' / 'source' / 'SOURCES.json').write_text(json.dumps({
        'workday_api_operations.csv': {'sha256': hashlib.sha256(blob).hexdigest(), 'bytes': len(blob)}}))
    (tmp_path / 'renamed.bin').write_bytes(blob)
    (tmp_path / 'other.bin').write_bytes(b'x' * len(blob))
    _, hashes = cr._private_marks([], tmp_path)
    assert cr._same_bytes(tmp_path / 'renamed.bin', hashes)
    assert not cr._same_bytes(tmp_path / 'other.bin', hashes)
    _, real = cr._private_marks([], cr.ROOT)
    assert len(real) == 2   # both raw exports in the repository's SOURCES.json carry a size and hash


def test_a_sources_json_export_needs_a_private_row():
    rows = [dict(r, publish_decision='pending') if r['id'] == 'F-SOURCE-OPS' else r for r in cr.load()]
    bad = cr.check(rows=rows, files=cr.tracked(cr.ROOT), kb={})
    assert any('workday_api_operations.csv' in b and 'must be private' in b for b in bad), bad


def test_the_advice_for_a_new_raw_export_says_private():
    assert 'private' in cr.suggest('pipeline/source/new_export.csv')


def test_a_pending_row_fails():
    """SEC-044: the owner decided every row on 2026-12-02, so a pending row coming back fails the check."""
    rows = cr.load()
    assert not [r['id'] for r in rows if r['publish_decision'] == 'pending']
    rows = [dict(r, publish_decision='pending') if r['id'] == 'S-DOCS' else r for r in rows]
    assert any(b.startswith('S-DOCS: pending') for b in cr.check(rows=rows, files=cr.tracked(cr.ROOT), kb={}))


def test_the_owner_decisions_are_recorded():
    by = {r['id']: r for r in cr.load()}
    assert by['S-CATALOG']['publish_decision'] == 'rewrite' and by['S-TENANT']['publish_decision'] == 'private'
    assert by['F-WORKDAY-SCHEMAS']['publish_decision'] == 'private' and by['F-API-FIELDS']['publish_decision'] == 'publish'
    assert by['F-TENANT-SAMPLES']['publish_decision'] == 'private'
    assert 'rofidganteng' not in by['S-GH-3P']['patterns'] and 'MIT' in by['S-GH-3P']['terms']
    for i in ('S-CATALOG', 'S-MCP-TOOLS', 'S-TENANT', 'S-GH-3P', 'F-WORKDAY-SCHEMAS', 'F-TENANT-SAMPLES'):
        assert '2026-12-02' in by[i]['notes'], i


def test_run_requests_hold_no_tenant_values():
    """SEC-044: request files are our own instructions; tenant ids (32-hex WIDs) and account names stay in the
    private settings and appear only as {{tenant:<key>}} placeholders."""
    import re
    wid = re.compile(r'(?<![0-9A-Fa-f])[0-9A-Fa-f]{32}(?![0-9A-Fa-f])')
    account = re.compile(r'\bwd-[A-Za-z0-9]+\b')
    # A custom report is named by a private setting: the whole report path is one placeholder.
    report = re.compile(r'"report"\s*:\s*"(?!\{\{tenant:[a-z0-9_.]+\}\}")')
    bad = []
    for p in cr.tracked(cr.ROOT):
        if p.startswith(('capture/requests/', 'migrate/requests/', 'tenantbuild/requests/')):
            text = (cr.ROOT / p).read_text(encoding='utf-8', errors='ignore')
            if wid.search(text) or account.search(text) or report.search(text):
                bad.append(p)
    assert not bad, bad
