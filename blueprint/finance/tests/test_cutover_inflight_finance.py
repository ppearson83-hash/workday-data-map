"""INT-043: finance documents still in approval in Workday at cutover are written as drafts and submitted through the
blueprint's own routing (finance fin_load_inflight), or re-raised with the reason. Synthetic data only.

Needs PGHOST like the other Finance tests.
"""
import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIN = ROOT / 'blueprint' / 'finance'
CO = '5eed0000-0000-4000-8000-000000000001'
NAMES = ('acct', 'm100', 'm200', 'claimant', 'peer')
PEOPLE = {n: (str(uuid.uuid4()), str(uuid.uuid4())) for n in NAMES}   # person id, auth user id
LOGIN, PASSWORD = f'int043_{uuid.uuid4().hex[:8]}', 'int043-only'


def pid(name):
    return PEOPLE[name][0]


def wd(name):
    return f'WD-{name}'


class DB:
    def __init__(self, name):
        self.name = name

    def run(self, q, check=True, user=None):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *(['-U', user] if user else []),
                            '-d', self.name, '-f', '-'], input=q, capture_output=True, text=True,
                           env={**os.environ, 'PGPASSWORD': PASSWORD} if user else None)
        assert r.returncode == 0 or not check, r.stderr
        return r.stdout.strip() if check else r

    def load(self, items, user=None, check=True):
        body = json.dumps({'items': items})
        r = self.run(f"""begin; select core_open_load_batch('test runner', 'cutover:int043') \\gset
                        select fin_load_inflight($p${body}$p$::jsonb);
                        select core_close_load_batch() \\gset
                        commit;""", user=user, check=check)
        if not check:
            return r
        return {x['workday_id']: (x['outcome'], x.get('reason', '')) for x in json.loads(r.splitlines()[-1])['results']}

    def decide(self, who, task):
        claims = json.dumps({'sub': PEOPLE[who][1]})
        return self.run(f"begin; set local role core_app; set local request.jwt.claims = '{claims}'; "
                        f"select fin_decide('{task}', 'approved'); commit;")


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_int043_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(ROOT / 'blueprint' / 'core' / 'migrate.sh'), '-d', name], check=True, capture_output=True)
        for f in (FIN / 'schema.sql', FIN / 'seed' / 'seed.sql'):
            subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(f)], check=True, capture_output=True)
        d = DB(name)
        for i, n in enumerate(NAMES):
            p, uid = PEOPLE[n]
            d.run(f"""
              insert into person (id, public_id, preferred_name, legal_name, auth_user_id)
                values ('{p}', 'P-IF-{i}', '{n}', '{{"given":"{n}"}}', '{uid}');
              insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
                values ('{p}', '{p}', 'W-IF-{i}', 'employee', 'active', '2020-01-01');
              insert into position (id, public_id, status) values ('{p}', 'POS-IF-{i}', 'filled');
              with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                         values ('worker.hired', 'employment', '{p}', 'seed') returning id)
              insert into assignment (employment_id, position_id, valid_during, event_id)
                select '{p}', '{p}', daterange('2020-01-01', null), id from e;
              insert into external_ref (system, object, external_id, internal_id) values ('workday', 'worker', '{wd(n)}', '{p}');""")
        hold = lambda n, cc: (f"insert into role_assignment (position_id, role_code, scope, segment, valid_during) values ('{pid(n)}', "
                              f"'cost_center_manager', 'segment', jsonb_build_object('dimension_value_id', "
                              f"(select id from dimension_value where code = '{cc}')), daterange('2020-01-01', null));")
        d.run(f"""
          insert into role_assignment (position_id, role_code, scope, valid_during) values ('{pid('acct')}', 'finance_accountant', 'all', daterange('2020-01-01', null));
          {hold('m100', 'CC100')} {hold('m200', 'CC200')}
          insert into party (id, party_number, name, roles) values ('{pid('peer')}', 'SUP-1', 'Fictional Supplies', '{{supplier}}');
          insert into party (party_number, name, roles, person_id) values ('W-CLAIM', 'Claimant', '{{worker}}', '{pid('claimant')}');
          insert into external_ref (system, object, external_id, internal_id) values
            ('workday', 'company', 'WD-CO', '{CO}'), ('workday', 'supplier', 'WD-SUP-1', '{pid('peer')}'),
            ('workday', 'ledger_account', 'WD-6100', (select id from ledger_account where is_posting and account_type = 'expense' order by code limit 1));
          create role {LOGIN} login password '{PASSWORD}'; grant core_loader, core_cutover_loader to {LOGIN};
          grant connect on database {name} to {LOGIN};""")
        yield d
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {LOGIN}'])


def item(wid, *, requester='acct', approvers=('m200',), doc_type='supplier_invoice', party='WD-SUP-1', cc='CC200', account='WD-6100'):
    return {'workday_id': wid, 'initiator_workday_id': wd(requester) if requester else None,
            'approver_workday_ids': [wd(a) for a in approvers],
            'document': {'doc_type': doc_type, 'company_workday_id': 'WD-CO', 'party_workday_id': party, 'number': f'N-{wid}',
                         'doc_date': '2026-11-20', 'due_date': None, 'currency': 'USD',
                         'lines': [{'line_no': 1, 'amount': '120.00', 'description': 'Fictional widgets', 'account_code': account,
                                    'dimensions': [{'dimension_type': 'cost_center', 'value_code': cc, 'share': 1}]}]}}


ITEMS = [
    item('INV-OK'),
    item('EXP-OK', doc_type='expense_report', party=wd('claimant')),
    item('INV-OTHER', approvers=('m100',)),                   # Workday waits on someone the blueprint does not route to
    item('INV-NOROLE', requester='peer'),                     # raised by someone with no finance role
    item('INV-NOREQ', requester=None),
    item('INV-NOCC', cc='CC-NOPE'),                           # a cost centre that was not loaded
    item('INV-NOSUP', party='WD-SUP-9'),
    item('INV-NOACC', account='WD-9999'),
]


def by_wid(db, wid):
    return db.run(f"select internal_id from external_ref where system = 'workday' and object = 'document' and external_id = '{wid}'")


def test_only_the_cutover_loader_may_call_it(db):
    r = db.run("select fin_load_inflight('{}');", check=False, user=None)
    assert r.returncode != 0 and 'open a load batch' in r.stderr   # the owner may, with a batch
    assert db.run(f"select has_function_privilege('core_app', 'fin_load_inflight(jsonb)', 'execute')") == 'f'
    assert db.run(f"select has_function_privilege('core_cutover_loader', 'fin_load_inflight(jsonb)', 'execute')") == 't'
    assert db.run(f"select has_function_privilege('core_cutover_loader', 'fin_submit_document(uuid, uuid, text, jsonb)', 'execute')") == 'f'


def test_carried_documents_are_submitted_through_the_blueprints_routing_or_re_raised(db):
    got = db.load(ITEMS, user=LOGIN)
    assert got['INV-OK'] == ('loaded', '') and got['EXP-OK'] == ('loaded', '')
    assert got['INV-OTHER'] == ('re_raise', 'the blueprint routes it to other approvers than Workday')
    assert got['INV-NOROLE'] == ('re_raise', 'whoever raised it holds no finance role that could submit it for this company')
    assert got['INV-NOREQ'] == ('re_raise', 'the extract does not name who raised it')
    assert got['INV-NOCC'] == ('re_raise', 'a dimension value it names was not loaded')
    assert got['INV-NOSUP'] == ('re_raise', 'the supplier was not loaded')
    assert got['INV-NOACC'] == ('re_raise', 'the ledger account it names was not loaded')
    # A re-raised item leaves nothing behind.
    assert db.run("select count(*) from document where external_ids->>'workday' like 'INV-NO%' or external_ids->>'workday' = 'INV-OTHER'") == '0'
    doc = by_wid(db, 'INV-OK')
    row = db.run(f"""select d.state || '|' || d.created_by_type || '|' || (d.created_by = '{pid('acct')}')::text || '|' ||
                            (select string_agg(t.assignee_person_id::text, ',') from bp_task t join fin_document_approval b
                              on b.bp_instance_id = t.bp_instance_id where b.document_id = d.id) || '|' ||
                            (select actor_type || ':' || (actor = '{pid('acct')}')::text from workflow_event w where w.document_id = d.id)
                       from document d where d.id = '{doc}'""")
    assert row == f"submitted|integration|true|{pid('m200')}|system:true"
    assert db.run(f"select detail->>'carried_from' from workflow_event where document_id = '{doc}' and action = 'submit'") == 'INV-OK'
    # The approver decides it in the inbox as any other submission, and it is approved.
    task = db.run(f"select t.id from bp_task t join fin_document_approval b on b.bp_instance_id = t.bp_instance_id where b.document_id = '{doc}'")
    db.decide('m200', task)
    assert db.run(f"select state from document where id = '{doc}'") == 'approved'
    # The expense report is about the claimant, who may not approve it, and its party is theirs.
    exp = by_wid(db, 'EXP-OK')
    assert db.run(f"select (p.person_id = '{pid('claimant')}')::text from document d join party p on p.id = d.party_id where d.id = '{exp}'") == 'true'
    # Every row the load wrote is on its batch, and a rerun loads nothing twice.
    batch = db.run("select max(id) from load_batch where source = 'cutover:int043'")
    assert db.run(f"select string_agg(op || ':' || table_name || ':' || n, ',' order by op, table_name) from "
                  f"(select op, table_name, count(*) n from load_batch_row where load_batch_id = {batch} group by 1, 2) x") == \
        'insert:bp_instance:2,insert:document:2,ref:document:2'
    again = db.load(ITEMS[:2], user=LOGIN)
    assert again == {'INV-OK': ('already_loaded', ''), 'EXP-OK': ('already_loaded', '')}


def test_only_the_carried_document_types_are_accepted(db):
    bad = item('JRN-1', doc_type='budget_amendment')
    r = db.load([bad], check=False)
    assert r.returncode != 0 and 'only requisitions, expense reports and supplier invoices' in r.stderr
