"""MAP-019: the API field layer (data/api_fields.parquet) covers the essential migration operations and resolves."""
import csv
import json
import os

import duckdb
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
F = os.path.join(ROOT, 'data', 'api_fields.parquet')
A = os.path.join(ROOT, 'data', 'apis.parquet')


@pytest.fixture(scope='module')
def con():
    c = duckdb.connect()
    c.execute(f"create view fld as select * from read_parquet('{F}')")
    c.execute(f"create view api as select * from read_parquet('{A}')")
    return c


def test_every_listed_operation_has_response_or_request_fields(con):
    with open(os.path.join(ROOT, 'api_fields', 'ops.csv'), newline='', encoding='utf-8') as f:
        ops = {r['op_id'] for r in csv.DictReader(f)}
    have = {r[0] for r in con.execute("select distinct op_id from fld").fetchall()}
    assert ops == have
    gets = {o for o in ops if '.Get_' in o}
    with_resp = {r[0] for r in con.execute("select distinct op_id from fld where direction = 'response'").fetchall()}
    assert gets <= with_resp
    areas = {r[0] for r in con.execute("select distinct unnest(areas) from fld").fetchall()}
    assert areas == {'finance', 'hr', 'psa'}


def test_every_op_id_resolves_to_apis(con):
    assert con.execute("select count(*) from fld f anti join api a on a.name = f.api_name").fetchone()[0] == 0


def test_get_journals_answers_the_reviewer_query(con):
    names = {r[0] for r in con.execute(
        "select field_name from fld where op_id = 'Financial_Management.Get_Journals' and direction = 'response'").fetchall()}
    assert {'Debit_Amount', 'Credit_Amount', 'Ledger_Debit_Amount', 'Ledger_Credit_Amount', 'Ledger_Account_Reference',
            'Ledger_Period_Reference'} <= names


def test_labels_and_keys(con):
    assert con.execute("select distinct source, confidence from fld").fetchall() == [('public_api_directory', 'high')]
    assert {r[0] for r in con.execute("select distinct version from fld").fetchall()} <= {'v45.2', 'v46.0'}
    assert con.execute("select count(*) - count(distinct (op_id, direction, field_path)) from fld").fetchone()[0] == 0
    assert con.execute("select count(*) from fld where direction not in ('request', 'response')").fetchone()[0] == 0


def test_not_captured_worklist_has_reasons():
    with open(os.path.join(ROOT, 'api_fields', 'not_captured.csv'), newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert rows and all(r['reason'] and r['area'] in ('finance', 'hr', 'psa') for r in rows)


def test_manifest_lists_api_fields():
    m = json.load(open(os.path.join(ROOT, 'data', 'manifest.json')))
    assert m['outputs']['api_fields.parquet']['rows'] > 20000
    assert 'api_fields/' in m['inputs']
