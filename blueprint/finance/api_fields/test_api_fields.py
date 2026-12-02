"""FIN-017: the API field layer covers the essential operations, resolves, carries no values and stays in step."""
import csv
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
KB = ROOT / 'kb/snapshot/finance'
HERE = Path(__file__).parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rows(rel):
    with open(KB / rel, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def test_every_essential_operation_has_fields():
    ex = load('extract')
    ops, _ = ex.essential_ops((ROOT / 'blueprint/finance/apis.md').read_text(encoding='utf-8'), KB / 'apis/operations.csv')
    fields = rows('apis/op_fields.csv')
    have = {r['op_id'] for r in fields}
    assert set(ops) == have and len(ops) >= 117
    for op in ('Financial_Management.Get_Journals', 'Financial_Management.Submit_Accounting_Journal'):
        assert {r['direction'] for r in fields if r['op_id'] == op} == {'request', 'response'}
    known = {r['op_id'] for r in rows('apis/operations.csv')}
    assert have <= known


def test_fields_are_names_and_types_only():
    fields = rows('apis/op_fields.csv')
    assert list(fields[0]) == load('extract').FIELDS
    for r in fields:
        assert r['source'].startswith('public_api_directory (published service schema v4'), r
        assert 'community.workday.com' not in r['source']
        assert r['required'] in ('True', 'False') and r['in_choice'] in ('True', 'False')
        assert r['kind'].split(' ')[0] in ('value', 'reference', 'group', 'attribute')
        assert r['field_path'].startswith('/') and r['min_occurs'].isdigit()


def test_map_and_coverage_are_fresh(tmp_path):
    load('map_fields').main([str(KB / 'apis/op_fields.csv'), str(ROOT / 'blueprint/finance/schema.sql'), str(tmp_path)])
    for f in ('op_field_map.csv', 'op_field_coverage.csv'):
        assert (tmp_path / f).read_bytes() == (KB / 'apis' / f).read_bytes(), f'{f} is stale: rerun map_fields.py'


def test_coverage_names_the_five_target_areas():
    cov = {r['target_table']: r for r in rows('apis/op_field_coverage.csv')}
    for t in ('journal', 'journal_line', 'asset', 'budget', 'document_line'):
        c = cov[t]
        assert int(c['api_sourced']) + int(c['system_generated']) + int(c['no_source']) == int(c['columns'])
        assert int(c['api_sourced']) > 0
    m = {(r['target_table'], r['target_column']): r for r in rows('apis/op_field_map.csv')}
    assert m[('document_line', 'tax_code')]['field_path'].endswith('/Tax_Code_Reference')
    assert m[('journal_line', 'ledger_account_id')]['op_id'] == 'Financial_Management.Get_Journals'


def test_known_gaps_closed_by_fin017():
    gaps = {r['gap_id']: r for r in rows('quality/known_gaps.csv')}
    assert all(gaps[g]['status'] == 'closed (FIN-017)' for g in ('KG-01', 'KG-02', 'KG-04'))
    scores = {r['q_id']: r['result'] for r in rows('quality/finance_question_scores.csv')}
    assert all(scores[q] == 'pass' for q in ('FQ-06', 'FQ-07', 'FQ-31', 'FQ-34', 'FQ-43'))
