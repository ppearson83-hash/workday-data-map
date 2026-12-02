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
    bad = run(base, files=base['files'] + ['kb/snapshot/finance/tenant/tenant_domain_permissions.csv'])
    assert any('withdrawn' in b for b in bad)


def test_a_new_kb_source_or_link_host_needs_a_source_row(base):
    kb = dict(base['kb'], **{'wikipedia': 'kb/snapshot/hr/x.csv', 'example.org': 'kb/snapshot/hr/y.csv'})
    bad = run(base, kb=kb)
    assert any("'wikipedia'" in b for b in bad) and any("'example.org'" in b for b in bad)


def test_every_kb_source_today_maps_to_a_row(base):
    for t in ('catalog', 'public_api_directory', 'workday_docs', 'tenant', 'inferred', 'course manual',
              'doc.workday.com', 'community.workday.com'):
        assert t in base['kb'], t


def test_an_open_row_needs_an_owner_and_a_date(base):
    rows = [dict(r, owner='') if r['id'] == 'S-CATALOG' else r for r in base['rows']]
    assert any('S-CATALOG' in b and 'owner' in b for b in run(base, rows=rows))


def test_nothing_is_cleared_for_commercial_use_before_the_sign_off(base):
    rows = [dict(r, commercial_use='cleared') if r['id'] == 'S-OURS' else r for r in base['rows']]
    assert any('before the legal sign-off' in b for b in run(base, rows=rows))
    assert not any('before the legal sign-off' in b
                   for b in run(base, rows=rows, signoff={'name': 'Counsel', 'date': '2027-01-10'}))


def test_the_source_tokens_split_like_the_kb_writes_them():
    assert list(cr.source_tokens('catalog(domain,tables); inferred(functional_area,groups)')) == ['catalog', 'inferred']
    assert list(cr.source_tokens('catalog+workday_docs+public_api_directory+tenant')) == [
        'catalog', 'workday_docs', 'public_api_directory', 'tenant']
    assert list(cr.source_tokens('inferred:security_domains_hr.typical_groups')) == ['inferred']
    assert cr._host_key('raw.githubusercontent.com/a/b/master/x.wsdl') == 'github.com/a/b'
