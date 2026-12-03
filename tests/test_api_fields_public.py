"""MAP-034: our own field lists for the public load and export operations (api_fields/capture.py --public)."""
import csv
import os
import re
import sys

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
A = os.path.join(ROOT, 'api_fields')
COLUMNS = ['op_id', 'area', 'direction', 'field_path', 'field_name', 'depth', 'kind', 'xsd_type', 'min_occurs', 'max_occurs',
           'required', 'in_choice', 'version', 'source', 'confidence']


def read(name):
    with open(os.path.join(A, name), newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def test_names_types_and_cardinality_only():
    df = pd.read_parquet(os.path.join(A, 'fields_public.parquet'))
    assert list(df.columns) == COLUMNS
    assert not df.duplicated(['op_id', 'direction', 'field_path']).any()
    # names, never text: every path segment and type is an identifier, every cardinality a number or 'unbounded'
    assert df.field_path.str.fullmatch(r'(/@?[A-Za-z_][\w.-]*)+').all()
    assert df.xsd_type.fillna('').str.fullmatch(r'[\w:(),. -]{0,100}').all()
    assert df.max_occurs.str.fullmatch(r'\d+|unbounded|n').all()  # one published schema writes maxOccurs="n"
    assert set(df.direction) == {'request', 'response'} and set(df.source) == {'public_api_directory'}


def test_every_listed_operation_is_captured_or_explained():
    listed = {r['op_id'] for r in read('ops_public.csv')}
    have = set(pd.read_parquet(os.path.join(A, 'fields_public.parquet'), columns=['op_id']).op_id)
    missing = {r['op_id'] for r in read('not_captured_public.csv')}
    assert have <= listed and not have & missing and listed == have | missing


def test_coverage_is_reported_per_area_hr_and_finance_first():
    cov = read('coverage_public.csv')
    assert [r['area'] for r in cov][:2] == ['hr', 'finance']
    by = {r['area']: r for r in cov}
    for a in ('hr', 'finance'):
        assert int(by[a]['pct_captured']) >= 95
    ops = read('ops_public.csv')
    for r in cov:
        assert int(r['operations_listed']) == len({o['op_id'] for o in ops if o['area'] == r['area']})


def test_only_published_schemas_read_and_none_committed():
    src = open(os.path.join(A, 'capture.py'), encoding='utf-8').read()
    assert 'community.workday.com/sites/default/files/file-hosting/productionapi' in src
    assert 'project-files' not in src and 'myworkday' not in src
    committed = [f for f in os.listdir(A) if f.endswith(('.xsd', '.wsdl'))]
    assert committed == []


def test_engine_and_tenant_build_validate_against_the_lists():
    sys.path.insert(0, os.path.join(ROOT, 'engine'))
    from ie import fieldcheck
    import json
    for op in json.load(open(os.path.join(ROOT, 'tenantbuild', 'schemas.json')))['operations']:
        assert fieldcheck.fields(op), op
    assert fieldcheck.fields('Absence_Management.Put_Carryover_Override')
