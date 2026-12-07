"""FIN-021: finance approvals go to the dated holders of roles on the lines' dimension values.

Holders are shared-core role assignments (scope 'segment') on positions; people sit in positions through assignments.
Tasks are posted to the HR-003 inbox and decided as the signed-in person (core_app with token claims). Routing uses
the holders on the day of submission. Needs PGHOST like the other Finance tests.
"""
import json
import os
import re
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIN = ROOT / 'blueprint' / 'finance'
CO = '5eed0000-0000-4000-8000-000000000001'
NAMES = ('sub', 'm100', 'm100b', 'm200', 'm200b', 'mp1', 'mp2', 'ctrl', 'sec', 'claimant')
PEOPLE = {n: (str(uuid.uuid4()), str(uuid.uuid4())) for n in NAMES}   # person id, auth user id


class DB:
    def __init__(self, name):
        self.name = name

    def run(self, q, check=True):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', q],
                           capture_output=True, text=True)
        assert r.returncode == 0 or not check, r.stderr
        return r.stdout.strip() if check else r

    def as_person(self, who, q, agent=None, check=True):
        claims = {'sub': PEOPLE[who][1], **({'via_agent': agent} if agent else {})}
        script = (f"begin; set local statement_timeout = '20s'; set local role core_app; "
                  f"set local request.jwt.claims = '{json.dumps(claims)}'; {q}; commit;")
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', script],
                           capture_output=True, text=True)
        assert r.returncode == 0 or not check, r.stderr
        return r

    def submit(self, who, doc, check=True):
        r = self.as_person(who, f"select fin_submit_for_approval('{doc}')", check=check)
        return json.loads(r.stdout.strip()) if r.returncode == 0 else r

    def decide(self, who, task, decision='approved', check=True, agent=None):
        return self.as_person(who, f"select fin_decide('{task}', '{decision}')", check=check, agent=agent)

    def state(self, doc):
        return self.run(f"select state from document where id = '{doc}'")


def pid(name):
    return PEOPLE[name][0]


def value(code):
    return f"(select id from dimension_value where code = '{code}')"


def holds(name, role, code, during="daterange('2020-01-01', null)"):
    return (f"insert into role_assignment (position_id, role_code, scope, segment, valid_during) values "
            f"('{pid(name)}', '{role}', 'segment', jsonb_build_object('dimension_value_id', {value(code)}), {during});")


def cost_center(code, company=CO, parent=None):
    org = str(uuid.uuid4())
    return (f"insert into org_unit (id, org_type, code, name, company_id) values ('{org}', 'cost_center', '{code}', '{code}', '{company}');"
            f"insert into dimension_value (dimension_type, code, name, org_unit_id, company_id, parent_id, valid_from) values "
            f"('cost_center', '{code}', '{code}', '{org}', '{company}', {value(parent) if parent else 'null'}, '2020-01-01');")


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_ar_{uuid.uuid4().hex[:10]}'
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
                values ('{p}', 'P-AR-{i}', '{n}', '{{"given":"{n}"}}', '{uid}');
              insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
                values ('{p}', '{p}', 'W-AR-{i}', 'employee', 'active', '2020-01-01');
              insert into position (id, public_id, status) values ('{p}', 'POS-AR-{i}', 'filled');
              with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                         values ('worker.hired', 'employment', '{p}', 'seed') returning id)
              insert into assignment (employment_id, position_id, valid_during, event_id)
                select '{p}', '{p}', daterange('2020-01-01', null), id from e;""")
        d.run(f"""
          insert into role_assignment (position_id, role_code, scope, org_unit_id) values
            ('{pid('sub')}', 'finance_accountant', 'all', null), ('{pid('ctrl')}', 'finance_controller', 'all', null);
          insert into dimension_value (dimension_type, code, name, project_id, valid_from) values
            ('project', 'P1', 'Project one', gen_random_uuid(), '2020-01-01'),
            ('project', 'P2', 'Project two', gen_random_uuid(), '2020-01-01');
          insert into party (id, party_number, name, roles, person_id)
            values ('{pid('claimant')}', 'W-CLAIM', 'Claimant', '{{worker}}', '{pid('claimant')}');
          {holds('m100', 'cost_center_manager', 'CC100', "daterange('2020-01-01', current_date - 10)")}
          {holds('m100b', 'cost_center_manager', 'CC100', "daterange(current_date - 10, null)")}
          {holds('m200', 'cost_center_manager', 'CC200')}
          {holds('mp1', 'project_manager', 'P1')}
          {holds('mp2', 'project_manager', 'P2')}""")
        yield d
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def document(db, lines, company=CO, day='current_date', doc_type='supplier_invoice', created_by=None, party=None):
    """lines: [(amount, [(dimension_type, value_code, share), ...]), ...] -> document id"""
    doc = str(uuid.uuid4())
    sql = [f"""insert into document (id, doc_type, company_id, number, doc_date, currency, total, created_by, created_by_type, party_id)
               values ('{doc}', '{doc_type}', '{company}', 'D-{doc[:6]}', {day}, 'USD', {sum(a for a, _ in lines)},
                       {f"'{created_by}'" if created_by else 'null'}, 'human', {f"'{party}'" if party else 'null'});"""]
    for n, (amount, dims) in enumerate(lines, 1):
        line = str(uuid.uuid4())
        sql.append(f"insert into document_line (id, document_id, line_no, amount) values ('{line}', '{doc}', {n}, {amount});")
        sql += [f"insert into line_dimension values ('{line}', '{t}', {value(c)}, {s});" for t, c, s in dims]
    db.run('\n'.join(sql))
    return doc


def tasks(db, doc):
    rows = db.run(f"""select coalesce(json_agg(json_build_object('id', t.id, 'who', t.assignee_person_id, 'diff', t.diff,
                                                               'status', t.status, 'decided_by', t.decided_by,
                                                               'reason', t.fallback_reason) order by t.created_at), '[]')
                      from bp_task t join fin_document_approval b on b.bp_instance_id = t.bp_instance_id
                     where b.document_id = '{doc}' and t.step_type = 'approval'""")
    return {next(n for n in NAMES if pid(n) == t['who']): t for t in json.loads(rows)}


def approve_all(db, doc):
    for who, task in tasks(db, doc).items():
        db.decide(who, task['id'])


# ---- acceptance criteria -------------------------------------------------------------------------------------------

def test_the_holder_is_the_one_on_the_date_asked_about(db):
    holder = lambda day: db.run(f"select fin_dimension_role_holder('cost_center_manager', {value('CC100')}, {day})")
    assert holder("'2021-01-01'") == pid('m100')
    assert holder('current_date') == pid('m100b')
    assert holder("'2019-06-01'") == ''


def test_each_approver_is_asked_only_about_their_own_lines(db):
    doc = document(db, [(1000, [('cost_center', 'CC100', 1)]),
                        (500, [('cost_center', 'CC200', 1), ('project', 'P1', 0.6), ('project', 'P2', 0.4)])])
    out = db.submit('sub', doc)
    assert len(out['tasks']) == 4 and out['fallbacks'] == []
    t = tasks(db, doc)
    assert set(t) == {'m100b', 'm200', 'mp1', 'mp2'}
    assert [x['field'] for x in t['m100b']['diff']] == ['line 1']
    assert [x['field'] for x in t['m200']['diff']] == ['line 2']
    assert t['mp1']['diff'][0]['after'] == 'project P1, 60.00% = 300.0000'
    assert t['mp2']['diff'][0]['after'] == 'project P2, 40.00% = 200.0000'
    mine = db.as_person('mp1', "select json_agg(diff) from inbox_my_tasks()").stdout.strip()
    assert 'line 2' in mine and 'line 1' not in mine
    approve_all(db, doc)
    assert db.state(doc) == 'approved'
    assert db.run(f"select string_agg(action, ',' order by id) from workflow_event where document_id = '{doc}'") == 'submit,approve'


def test_a_vacant_value_is_reported_and_goes_to_the_stated_fallback(db):
    vacancies = db.as_person('sub', "select json_agg(v) from fin_approval_vacancies() v").stdout.strip()
    cc300 = [v for v in json.loads(vacancies) if v['value_code'] == 'CC300']
    assert cc300 == [{'dimension_type': 'cost_center', 'value_code': 'CC300', 'value_name': 'Consulting',
                      'role_code': 'cost_center_manager', 'company_code': 'DEMO-US', 'holder_state': 'vacant',
                      'fallback_person_id': pid('ctrl'), 'fallback_reason': 'company finance_controller'}]
    assert 'CC100' not in vacancies
    doc = document(db, [(70, [('cost_center', 'CC300', 1)])])
    out = db.submit('sub', doc)
    t = tasks(db, doc)
    assert set(t) == {'ctrl'} and t['ctrl']['reason'] == 'vacant'
    detail = json.loads(db.run(f"select detail from workflow_event where document_id = '{doc}' and action = 'submit'"))
    assert detail['fallbacks'][0]['value'] == 'CC300' and detail['fallbacks'][0]['reason'] == 'vacant:company finance_controller'
    assert out['fallbacks'] == detail['fallbacks']


def test_with_no_holder_and_no_fallback_the_submission_is_refused(db):
    other = str(uuid.uuid4())
    db.run(f"""insert into company (id, code, name, base_currency) values ('{other}', 'DEMO-X', 'Demo X', 'USD');
               {cost_center('CC900', other)}
               update role_assignment set valid_during = daterange('2020-01-01', current_date - 1)
                where position_id = '{pid('ctrl')}' and role_code = 'finance_controller';""")
    try:
        doc = document(db, [(5, [('cost_center', 'CC900', 1)])], company=other)
        r = db.submit('sub', doc, check=False)
        assert r.returncode != 0 and 'no approver for cost_center CC900 (vacant)' in r.stderr
        assert db.state(doc) == 'draft'
    finally:
        db.run(f"""update role_assignment set valid_during = daterange('2020-01-01', null)
                    where position_id = '{pid('ctrl')}' and role_code = 'finance_controller'""")


def test_a_new_holder_gets_the_next_approval_and_old_decisions_keep_their_approver(db):
    before = document(db, [(10, [('cost_center', 'CC200', 1)])])
    db.submit('sub', before)
    db.decide('m200', tasks(db, before)['m200']['id'])
    db.run(f"""update role_assignment set valid_during = daterange('2020-01-01', current_date)
                where position_id = '{pid('m200')}' and role_code = 'cost_center_manager';
               {holds('m200b', 'cost_center_manager', 'CC200', 'daterange(current_date, null)')}""")
    after = document(db, [(20, [('cost_center', 'CC200', 1)])])
    db.submit('sub', after)
    assert set(tasks(db, after)) == {'m200b'}
    assert tasks(db, before)['m200']['decided_by'] == pid('m200')


def test_roles_come_from_the_shared_core_role_assignment_only():
    schema = (FIN / 'schema.sql').read_text()
    assert 'manager_party_id' not in schema
    for name, body in re.findall(r'create table (\w+) \((.*?)\);\n', schema, re.S):
        assert not re.search(r'\b(role_code|holder|approver)\w*\s+(uuid|text)', body) or name == 'fin_approval_route', name
    assert "ra.scope = 'segment'" in schema and 'from role_assignment ra' in schema


# ---- who may approve -----------------------------------------------------------------------------------------------

def test_the_submitter_never_approves_their_own_lines_and_agents_cannot_submit(db):
    doc = document(db, [(30, [('cost_center', 'CC100', 1)])])
    r = db.as_person('sub', f"select fin_submit_for_approval('{doc}')", agent='ap-assistant', check=False)
    assert r.returncode != 0 and 'a person submits it' in r.stderr
    r = db.submit('m100b', doc, check=False)          # holds CC100 but has no finance role
    assert r.returncode != 0 and 'you need finance_accountant' in r.stderr
    db.run(f"insert into role_assignment (position_id, role_code, scope) values ('{pid('m100b')}', 'finance_accountant', 'all')")
    try:
        out = db.submit('m100b', doc)
        assert [x['approver_person_id'] for x in out['tasks']] == [pid('ctrl')]
        assert out['fallbacks'][0]['reason'] == 'holder_excluded:company finance_controller'
    finally:
        db.run(f"delete from role_assignment where position_id = '{pid('m100b')}' and role_code = 'finance_accountant'")


@pytest.mark.parametrize('doc_type', ['supplier_invoice', 'expense_report', 'requisition', 'purchase_order'])
def test_the_person_a_document_is_for_never_approves_it(db, doc_type):
    created = document(db, [(40, [('cost_center', 'CC100', 1)])], doc_type=doc_type, created_by=pid('m100b'))
    db.submit('sub', created)
    t = tasks(db, created)
    assert set(t) == {'ctrl'} and t['ctrl']['reason'] == 'manager_is_initiator'
    if doc_type == 'expense_report':
        db.run(f"{holds('claimant', 'cost_center_manager', 'CC300')}")
        try:
            claim3 = document(db, [(42, [('cost_center', 'CC300', 1)])], doc_type=doc_type, party=pid('claimant'))
            db.submit('sub', claim3)
            assert set(tasks(db, claim3)) == {'ctrl'}
            # The claimant is the process's subject: even as ctrl's delegate they cannot decide it.
            db.run(f"""with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                                  values ('task.delegated', 'person', '{pid('ctrl')}', 'seed') returning id)
                       insert into task_delegation (delegator_person_id, delegate_person_id, valid_during, event_id)
                       select '{pid('ctrl')}', '{pid('claimant')}', daterange(current_date, current_date + 5), id from e""")
            r = db.decide('claimant', tasks(db, claim3)['ctrl']['id'], check=False)
            assert r.returncode != 0 and 'no open task' in r.stderr
        finally:
            db.run(f"delete from task_delegation where delegate_person_id = '{pid('claimant')}'")


def test_back_dating_the_document_does_not_pick_a_former_holder(db):
    doc = document(db, [(50, [('cost_center', 'CC100', 1)])], day="'2021-01-01'")
    db.submit('sub', doc)
    assert set(tasks(db, doc)) == {'m100b'}
    detail = json.loads(db.run(f"select detail from workflow_event where document_id = '{doc}' and action = 'submit'"))
    assert detail['doc_date'] == '2021-01-01' and detail['routed_on'] == db.run('select current_date')


def test_a_security_admin_cannot_make_themselves_an_approver(db):
    db.run(f"insert into role_assignment (position_id, role_code, scope) values ('{pid('sec')}', 'security_admin', 'all')")
    r = db.run(holds('sec', 'cost_center_manager', 'CC300'), check=False)
    assert r.returncode != 0 and 'segregation of duties' in r.stderr


def test_values_from_another_company_never_route_across(db):
    other = str(uuid.uuid4())
    db.run(f"""insert into company (id, code, name, base_currency) values ('{other}', 'DEMO-Y', 'Demo Y', 'USD');
               {cost_center('CCB-ONLY', other)} {cost_center('CCB-PARENT', other)}
               {cost_center('CCA-CHILD', CO, 'CCB-PARENT')}
               {holds('mp1', 'cost_center_manager', 'CCB-ONLY')} {holds('mp2', 'cost_center_manager', 'CCB-PARENT')}""")
    r = db.run(f"""insert into document (id, doc_type, company_id, doc_date, currency, total, created_by_type)
                   values ('{other}', 'supplier_invoice', '{CO}', current_date, 'USD', 46, 'human');
                   insert into document_line (id, document_id, line_no, amount) values ('{other}', '{other}', 1, 46);
                   insert into line_dimension values ('{other}', 'cost_center', {value('CCB-ONLY')}, 1);""", check=False)
    assert r.returncode != 0 and 'belongs to another company' in r.stderr
    doc = document(db, [(47, [('cost_center', 'CCA-CHILD', 1)])])
    db.submit('sub', doc)
    t = tasks(db, doc)
    assert set(t) == {'ctrl'}          # the parent's holder in DEMO-Y is not asked
    vacancies = json.loads(db.as_person('sub', "select json_agg(v) from fin_approval_vacancies() v").stdout.strip())
    child = next(v for v in vacancies if v['value_code'] == 'CCA-CHILD')
    assert child['fallback_person_id'] == pid('ctrl')


def test_a_parent_loop_is_an_error_not_a_hang(db):
    db.run(f"""{cost_center('LOOP1')} {cost_center('LOOP2', CO, 'LOOP1')}
               update dimension_value set parent_id = {value('LOOP2')} where code = 'LOOP1';""")
    doc = document(db, [(5, [('cost_center', 'LOOP1', 1)])])
    r = db.submit('sub', doc, check=False)
    assert r.returncode != 0 and 'parent chain that loops' in r.stderr
    db.run("update dimension_value set parent_id = null where code = 'LOOP1'")


def test_two_holders_are_refused_and_an_inactive_holder_is_vacant(db):
    db.run(f"{cost_center('CC-TWO')} {holds('mp1', 'cost_center_manager', 'CC-TWO')} {holds('mp2', 'cost_center_manager', 'CC-TWO')}")
    r = db.submit('sub', document(db, [(6, [('cost_center', 'CC-TWO', 1)])]), check=False)
    assert r.returncode != 0 and 'cost_center CC-TWO (ambiguous)' in r.stderr
    db.run(f"{cost_center('CC-GONE')} {holds('m100', 'cost_center_manager', 'CC-GONE')}")
    db.run(f"update employment set status = 'terminated' where id = '{pid('m100')}'")
    try:
        doc = document(db, [(7, [('cost_center', 'CC-GONE', 1)])])
        out = db.submit('sub', doc)
        assert out['fallbacks'][0]['reason'] == 'holder_inactive:company finance_controller'
        assert tasks(db, doc)['ctrl']['reason'] == 'manager_terminated'
    finally:
        db.run(f"update employment set status = 'active' where id = '{pid('m100')}'")


# ---- the document follows its own approval -------------------------------------------------------------------------

def test_a_decoy_process_cannot_hold_up_the_document(db):
    doc = document(db, [(8, [('cost_center', 'CC200', 1)])])
    db.submit('sub', doc)
    db.as_person('m100', f"""select inbox_start('fin_document_approval', null, null, '{{"document_id": "{doc}"}}')""")
    approve_all(db, doc)
    assert db.state(doc) == 'approved'


def test_a_decision_in_the_plain_inbox_still_moves_the_document(db):
    doc = document(db, [(9, [('cost_center', 'CC200', 1)])])
    db.submit('sub', doc)
    who, task = next(iter(tasks(db, doc).items()))
    db.as_person(who, f"select inbox_decide('{task['id']}', 'approved')")
    assert db.state(doc) == 'submitted'
    assert db.as_person(who, f"select fin_sync_document_approval('{doc}')").stdout.strip() == 'approved'
    r = db.as_person('mp1', f"select fin_sync_document_approval('{doc}')", check=False)
    assert r.returncode != 0 and 'no submitted document' in r.stderr


def test_a_send_back_returns_the_document_to_draft_for_a_fresh_routing(db):
    doc = document(db, [(11, [('cost_center', 'CC200', 1)])])
    db.submit('sub', doc)
    first = tasks(db, doc)
    db.decide(next(iter(first)), next(iter(first.values()))['id'], 'sent_back')
    assert db.state(doc) == 'draft'
    db.run(f"update document_line set amount = 12 where document_id = '{doc}'")     # a draft may change
    db.run(f"update document set total = 12 where id = '{doc}'")
    db.submit('sub', doc)
    again = tasks(db, doc)
    assert all(t['status'] == 'open' for t in again.values()) and again != first


def test_a_submitted_document_is_frozen(db):
    doc = document(db, [(45, [('cost_center', 'CC200', 1)])])
    db.submit('sub', doc)
    for q in (f"update document_line set amount = 45000 where document_id = '{doc}'",
              f"insert into document_line (document_id, line_no, amount) values ('{doc}', 2, 99999)",
              f"update document set doc_date = '2021-01-01' where id = '{doc}'",
              f"delete from line_dimension where line_id in (select id from document_line where document_id = '{doc}')"):
        r = db.run(q, check=False)
        assert r.returncode != 0 and ('only as a draft' in r.stderr or 'only while it is a draft' in r.stderr), q
    approve_all(db, doc)
    assert db.state(doc) == 'approved'


def test_an_agent_learns_nothing_from_fin_decide(db):
    doc = document(db, [(13, [('cost_center', 'CC200', 1)])])
    db.submit('sub', doc)
    real = next(iter(tasks(db, doc).values()))['id']
    a = db.decide('m200b', real, agent='helper', check=False)
    b = db.decide('m200b', str(uuid.uuid4()), agent='helper', check=False)
    assert a.returncode != 0 and b.returncode != 0
    assert a.stderr.splitlines()[0] == b.stderr.splitlines()[0]


# ---- security review round 2 ---------------------------------------------------------------------------------------

def delegate(db, delegator, to):
    db.run(f"""with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                          values ('task.delegated', 'person', '{pid(delegator)}', 'seed') returning id)
               insert into task_delegation (delegator_person_id, delegate_person_id, valid_during, event_id)
               select '{pid(delegator)}', '{pid(to)}', daterange(current_date, current_date + 5), id from e""")


def test_the_creator_cannot_approve_as_a_delegate_when_someone_else_is_the_subject(db):
    # The claimant is the subject; m200 created the claim. m100b (CC100's holder) delegates to m200.
    doc = document(db, [(13, [('cost_center', 'CC100', 1)])], doc_type='expense_report',
                   created_by=pid('m200'), party=pid('claimant'))
    db.submit('sub', doc)
    task = tasks(db, doc)['m100b']['id']
    delegate(db, 'm100b', 'm200')
    try:
        r = db.decide('m200', task, check=False)
        assert r.returncode != 0 and 'no open task' in r.stderr
        # Deciding in the plain inbox does not get round it: the approval does not count, and rather than leave the
        # document stuck, the process is cancelled and the document goes back to draft (FIN-032).
        db.as_person('m200', f"select inbox_decide('{task}', 'approved')")
        assert db.as_person('m200', f"select fin_sync_document_approval('{doc}')").stdout.strip() == 'draft'
        detail = json.loads(db.run(f"select detail from workflow_event where document_id = '{doc}' and action = 'void_approval'"))
        assert detail['void'][0]['why'] == 'decided by or for a person it is for'
        assert db.run(f"select i.status from bp_instance i join fin_document_approval b on b.bp_instance_id = i.id "
                      f"where b.document_id = '{doc}'") == 'cancelled'
    finally:
        db.run(f"update task_delegation set revoked_at = now() where delegate_person_id = '{pid('m200')}'")


def test_the_controller_fallback_carries_the_approve_duty(db):
    assert db.run("select count(*) from sod_role_duty where role_code = 'finance_controller' "
                  "and duty_code = 'approve_finance_document'") == '1'
    db.run(f"""insert into role_assignment (position_id, role_code, scope)
               select '{pid('sec')}', 'security_admin', 'all' where not exists (
                 select 1 from role_assignment where position_id = '{pid('sec')}' and role_code = 'security_admin')""")
    r = db.run(f"insert into role_assignment (position_id, role_code, scope) values ('{pid('sec')}', 'finance_controller', 'all')",
               check=False)
    assert r.returncode != 0 and 'segregation of duties' in r.stderr


def test_two_finance_controllers_are_refused_not_picked(db):
    db.run(f"{cost_center('CC-NOBODY')} insert into role_assignment (position_id, role_code, scope) "
           f"values ('{pid('m200b')}', 'finance_controller', 'all')")
    try:
        assert db.run(f"select fin_company_controller('{CO}', current_date)") == ''
        vacancies = json.loads(db.as_person('sub', "select json_agg(v) from fin_approval_vacancies() v").stdout.strip())
        empty = next(v for v in vacancies if v['value_code'] == 'CC-NOBODY')
        assert empty['fallback_person_id'] is None and 'two finance_controllers' in empty['fallback_reason']
        doc = document(db, [(14, [('cost_center', 'CC-NOBODY', 1)])])
        r = db.submit('sub', doc, check=False)
        assert r.returncode != 0 and 'two finance_controllers' in r.stderr
        assert db.state(doc) == 'draft'
    finally:
        db.run(f"delete from role_assignment where position_id = '{pid('m200b')}' and role_code = 'finance_controller'")


def test_an_agent_session_cannot_sync_a_document(db):
    doc = document(db, [(15, [('cost_center', 'CC200', 1)])])
    db.submit('sub', doc)
    r = db.as_person('m200', f"select fin_sync_document_approval('{doc}')", agent='ap-assistant', check=False)
    assert r.returncode != 0 and 'agent session' in r.stderr


def test_state_moves_only_along_the_lifecycle_even_for_the_owner(db):
    draft = document(db, [(16, [('cost_center', 'CC200', 1)])])
    for to in ('posted', 'approved', 'paid'):
        r = db.run(f"update document set state = '{to}' where id = '{draft}'", check=False)
        assert r.returncode != 0 and 'cannot move' in r.stderr
    r = db.run(f"update document set state = 'submitted' where id = '{draft}'", check=False)
    assert r.returncode != 0 and 'only through its approval process' in r.stderr
    db.submit('sub', draft)
    r = db.run(f"update document set state = 'approved' where id = '{draft}'", check=False)
    assert r.returncode != 0 and 'only through its approval process' in r.stderr
    r = db.run(f"update document set state = 'draft' where id = '{draft}'", check=False)
    assert r.returncode != 0 and 'only through its approval process' in r.stderr
    approve_all(db, draft)
    assert db.state(draft) == 'approved'
    db.run(f"update document set state = 'posted' where id = '{draft}'")


# ---- FIN-032: security review round 3 -------------------------------------------------------------------------------

def end_role(db, name, code):
    db.run(f"""update role_assignment set valid_during = daterange(lower(valid_during), current_date)
                where position_id = '{pid(name)}' and segment->>'dimension_value_id' = (select id::text from dimension_value where code = '{code}')""")


def test_an_approver_who_lost_the_role_mid_flight_reroutes_instead_of_deciding(db):
    db.run(f"{cost_center('CC-MOVE')} {holds('m200b', 'cost_center_manager', 'CC-MOVE')}")
    doc = document(db, [(17, [('cost_center', 'CC-MOVE', 1)])])
    db.submit('sub', doc)
    task = tasks(db, doc)['m200b']['id']
    end_role(db, 'm200b', 'CC-MOVE')
    db.run(holds('m100', 'cost_center_manager', 'CC-MOVE', "daterange(current_date, null)"))
    # Any decision, a send-back included, reroutes: no decision is taken and the document goes back to draft.
    out = json.loads(db.decide('m200b', task, 'sent_back').stdout.strip())
    assert out['decided'] is False and out['document_state'] == 'draft' and out['process_status'] == 'cancelled'
    assert db.run(f"select action from workflow_event where document_id = '{doc}' order by id desc limit 1") == 'reroute'
    db.submit('sub', doc)
    assert {k for k, v in tasks(db, doc).items() if v['status'] == 'open'} == {'m100'}


def test_a_plain_inbox_approval_after_losing_the_role_is_voided(db):
    db.run(f"{cost_center('CC-MOVE2')} {holds('m200b', 'cost_center_manager', 'CC-MOVE2')}")
    doc = document(db, [(18, [('cost_center', 'CC-MOVE2', 1)])])
    db.submit('sub', doc)
    task = tasks(db, doc)['m200b']['id']
    end_role(db, 'm200b', 'CC-MOVE2')
    db.as_person('m200b', f"select inbox_decide('{task}', 'approved')")
    assert db.as_person('m200b', f"select fin_sync_document_approval('{doc}')").stdout.strip() == 'draft'
    assert tasks(db, doc)['m200b']['status'] == 'cancelled'   # a voided approval is not left marked approved


def test_keeping_one_of_two_values_does_not_cover_the_one_that_moved(db):
    db.run(f"{cost_center('CC-KEEP')} {cost_center('CC-LOSE')} "
           f"{holds('m200b', 'cost_center_manager', 'CC-KEEP')} {holds('m200b', 'cost_center_manager', 'CC-LOSE')}")
    doc = document(db, [(19, [('cost_center', 'CC-KEEP', 1)]), (20, [('cost_center', 'CC-LOSE', 1)])])
    db.submit('sub', doc)
    task = tasks(db, doc)['m200b']['id']
    end_role(db, 'm200b', 'CC-LOSE')
    db.run(holds('mp2', 'cost_center_manager', 'CC-LOSE', "daterange(current_date, null)"))
    out = json.loads(db.decide('m200b', task).stdout.strip())
    assert out['decided'] is False and out['document_state'] == 'draft'
    db.submit('sub', doc)
    assert {k for k, v in tasks(db, doc).items() if v['status'] == 'open'} == {'m200b', 'mp2'}


def test_a_stranger_learns_nothing_about_a_task(db):
    doc = document(db, [(21, [('cost_center', 'CC200', 1)])])
    db.submit('sub', doc)
    who, task = next(iter(tasks(db, doc).items()))
    r = db.decide('mp1' if who != 'mp1' else 'mp2', task['id'], check=False)
    assert r.returncode != 0 and 'no open task' in r.stderr


def test_a_new_document_starts_as_a_draft(db):
    for state in ('approved', 'posted', 'submitted'):
        r = db.run(f"""insert into document (doc_type, company_id, doc_date, currency, total, created_by_type, state)
                       values ('supplier_invoice', '{CO}', current_date, 'USD', 1, 'human', '{state}')""", check=False)
        assert r.returncode != 0 and 'starts as draft' in r.stderr


def test_approval_dates_are_utc_days_whatever_the_caller_time_zone(db):
    unpinned = db.run("""select string_agg(p.proname, ',') from pg_proc p
                          where p.proname in ('fin_submit_for_approval', 'fin_decide', 'fin_sync_document_approval_core',
                                              'fin_task_still_routed', 'fin_void_approvals')
                            and not ('TimeZone=UTC' = any (coalesce(p.proconfig, '{}')))""")
    assert unpinned == ''


# ---- FIN-033 ---------------------------------------------------------------------------------------------------------

def test_a_task_with_no_routed_rows_fails_closed(db):
    doc = document(db, [(22, [('cost_center', 'CC200', 1)])])
    db.submit('sub', doc)
    who, task = next(iter(tasks(db, doc).items()))
    covered = db.run(f"select jsonb_array_length(routed) from fin_document_approval where document_id = '{doc}'")
    assert covered == '1'
    db.run(f"update fin_document_approval set routed = '[]' where document_id = '{doc}'")
    out = json.loads(db.decide(who, task['id']).stdout.strip())
    assert out['decided'] is False and out['document_state'] == 'draft'


def test_submission_resolves_approvers_once(db):
    body = db.run("select prosrc from pg_proc where proname = 'fin_submit_document'")
    assert body.count('fin_resolve_approvers(') == 1
    wrapper = db.run("select prosrc from pg_proc where proname = 'fin_submit_for_approval'")
    assert 'fin_resolve_approvers(' not in wrapper and 'fin_submit_document(' in wrapper
