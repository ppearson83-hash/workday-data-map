"""FIN-021: finance approvals go to the dated holders of roles on the lines' dimension values.

Holders are shared-core role assignments (scope 'segment') on positions; people sit in positions through assignments.
Tasks are posted to the HR-003 inbox and decided with inbox_decide as the signed-in person (core_app with token claims).
Needs PGHOST like the other Finance tests.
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
NAMES = ('sub', 'm100', 'm100b', 'm200', 'mp1', 'mp2', 'ctrl')
PEOPLE = {n: (str(uuid.uuid4()), str(uuid.uuid4())) for n in NAMES}   # person id, auth user id


class DB:
    def __init__(self, name):
        self.name = name

    def run(self, q):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', q],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def as_person(self, who, q, agent=None, check=True):
        claims = {'sub': PEOPLE[who][1], **({'via_agent': agent} if agent else {})}
        script = f"begin; set local role core_app; set local request.jwt.claims = '{json.dumps(claims)}'; {q}; commit;"
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', script],
                           capture_output=True, text=True)
        assert r.returncode == 0 or not check, r.stderr
        return r

    def submit(self, who, doc, check=True):
        r = self.as_person(who, f"select fin_submit_for_approval('{doc}')", check=check)
        return json.loads(r.stdout.strip()) if r.returncode == 0 else r

    def decide(self, who, task, decision='approved'):
        return self.as_person(who, f"select fin_decide('{task}', '{decision}')")


def pid(name):
    return PEOPLE[name][0]


def value(code):
    return f"(select id from dimension_value where code = '{code}')"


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
                         values ('worker.hired', 'employment', '{p}', 'fin_test') returning id)
              insert into assignment (employment_id, position_id, valid_during, event_id)
                select '{p}', '{p}', daterange('2020-01-01', null), id from e;""")
        d.run(f"""
          insert into role_assignment (position_id, role_code, scope, org_unit_id) values
            ('{pid('sub')}', 'finance_accountant', 'all', null), ('{pid('ctrl')}', 'finance_controller', 'all', null);
          insert into dimension_value (dimension_type, code, name, project_id, valid_from) values
            ('project', 'P1', 'Project one', gen_random_uuid(), '2020-01-01'),
            ('project', 'P2', 'Project two', gen_random_uuid(), '2020-01-01');
          insert into role_assignment (position_id, role_code, scope, segment, valid_during) values
            ('{pid('m100')}', 'cost_center_manager', 'segment', jsonb_build_object('dimension_value_id', {value('CC100')}),
             daterange('2020-01-01', '2026-12-15')),
            ('{pid('m100b')}', 'cost_center_manager', 'segment', jsonb_build_object('dimension_value_id', {value('CC100')}),
             daterange('2026-12-15', null)),
            ('{pid('m200')}', 'cost_center_manager', 'segment', jsonb_build_object('dimension_value_id', {value('CC200')}),
             daterange('2020-01-01', null)),
            ('{pid('mp1')}', 'project_manager', 'segment', jsonb_build_object('dimension_value_id', {value('P1')}),
             daterange('2020-01-01', null)),
            ('{pid('mp2')}', 'project_manager', 'segment', jsonb_build_object('dimension_value_id', {value('P2')}),
             daterange('2020-01-01', null));""")
        yield d
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def invoice(db, day, lines, company=CO):
    """lines: [(amount, [(dimension_type, value_code, share), ...]), ...] -> document id"""
    doc = str(uuid.uuid4())
    sql = [f"""insert into document (id, doc_type, company_id, number, doc_date, currency, total, created_by_type)
               values ('{doc}', 'supplier_invoice', '{company}', 'INV-{doc[:6]}', '{day}', 'USD', {sum(a for a, _ in lines)},
                       'human');"""]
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
                      from bp_task t join bp_instance i on i.id = t.bp_instance_id
                     where i.bp_type = 'fin_document_approval' and i.input ->> 'document_id' = '{doc}'""")
    return {next(n for n in NAMES if pid(n) == t['who']): t for t in json.loads(rows)}


def test_the_holder_is_the_one_on_the_date_asked_about(db):
    holder = lambda day: db.run(f"select fin_dimension_role_holder('cost_center_manager', {value('CC100')}, '{day}')")
    assert holder('2026-12-10') == pid('m100')
    assert holder('2026-12-20') == pid('m100b')
    assert holder('2019-06-01') == ''


def test_each_approver_is_asked_only_about_their_own_lines(db):
    doc = invoice(db, '2026-12-10', [(1000, [('cost_center', 'CC100', 1)]),
                                     (500, [('cost_center', 'CC200', 1), ('project', 'P1', 0.6), ('project', 'P2', 0.4)])])
    out = db.submit('sub', doc)
    assert len(out['tasks']) == 4 and out['fallbacks'] == []
    t = tasks(db, doc)
    assert set(t) == {'m100', 'm200', 'mp1', 'mp2'}
    assert [x['field'] for x in t['m100']['diff']] == ['line 1']
    assert [x['field'] for x in t['m200']['diff']] == ['line 2']
    assert t['mp1']['diff'][0]['after'] == 'project P1, 60.00% = 300.0000'
    assert t['mp2']['diff'][0]['after'] == 'project P2, 40.00% = 200.0000'
    mine = db.as_person('mp1', "select json_agg(diff) from inbox_my_tasks()").stdout.strip()
    assert 'line 2' in mine and 'line 1' not in mine
    for who, task in t.items():
        db.decide(who, task['id'])
    assert db.run(f"select state from document where id = '{doc}'") == 'approved'
    assert db.run(f"select string_agg(action, ',' order by id) from workflow_event where document_id = '{doc}'") == 'submit,approve'


def test_a_vacant_value_is_reported_and_goes_to_the_stated_fallback(db):
    vacancies = db.as_person('sub', "select json_agg(v) from fin_approval_vacancies('2026-12-10') v").stdout.strip()
    cc300 = [v for v in json.loads(vacancies) if v['value_code'] == 'CC300']
    assert cc300 == [{'dimension_type': 'cost_center', 'value_code': 'CC300', 'value_name': 'Consulting',
                      'role_code': 'cost_center_manager', 'company_code': 'DEMO-US', 'fallback_person_id': pid('ctrl'),
                      'fallback_reason': 'company finance_controller'}]
    assert 'CC100' not in vacancies
    doc = invoice(db, '2026-12-10', [(70, [('cost_center', 'CC300', 1)])])
    out = db.submit('sub', doc)
    t = tasks(db, doc)
    assert set(t) == {'ctrl'} and t['ctrl']['reason'] == 'vacant'
    detail = json.loads(db.run(f"select detail from workflow_event where document_id = '{doc}' and action = 'submit'"))
    assert detail['fallbacks'][0]['value'] == 'CC300' and detail['fallbacks'][0]['reason'] == 'vacant:company finance_controller'
    assert out['fallbacks'] == detail['fallbacks']


def test_with_no_holder_and_no_fallback_the_submission_is_refused(db):
    other = str(uuid.uuid4())
    db.run(f"""insert into company (id, code, name, base_currency) values ('{other}', 'DEMO-X', 'Demo X', 'USD');
               insert into org_unit (id, org_type, code, name, company_id) values ('{other}', 'cost_center', 'CC900', 'Nobody', '{other}');
               insert into dimension_value (dimension_type, code, name, org_unit_id, company_id, valid_from)
                 values ('cost_center', 'CC900', 'Nobody', '{other}', '{other}', '2020-01-01');
               update role_assignment set valid_during = daterange('2020-01-01', '2026-12-01')
                where position_id = '{pid('ctrl')}' and role_code = 'finance_controller';""")
    try:
        doc = invoice(db, '2026-12-10', [(5, [('cost_center', 'CC900', 1)])], company=other)
        r = db.submit('sub', doc, check=False)
        assert r.returncode != 0 and 'no approver for cost_center CC900' in r.stderr
        assert db.run(f"select state from document where id = '{doc}'") == 'draft'
    finally:
        db.run(f"""update role_assignment set valid_during = daterange('2020-01-01', null)
                    where position_id = '{pid('ctrl')}' and role_code = 'finance_controller'""")


def test_a_new_holder_gets_the_next_approval_and_old_decisions_keep_their_approver(db):
    before = invoice(db, '2026-12-10', [(10, [('cost_center', 'CC100', 1)])])
    db.submit('sub', before)
    t = tasks(db, before)
    db.decide('m100', t['m100']['id'])
    after = invoice(db, '2026-12-20', [(20, [('cost_center', 'CC100', 1)])])
    db.submit('sub', after)
    assert set(tasks(db, after)) == {'m100b'}
    assert tasks(db, before)['m100']['decided_by'] == pid('m100')


def test_the_submitter_never_approves_their_own_lines_and_agents_cannot_submit(db):
    doc = invoice(db, '2026-12-10', [(30, [('cost_center', 'CC200', 1)])])
    r = db.as_person('sub', f"select fin_submit_for_approval('{doc}')", agent='ap-assistant', check=False)
    assert r.returncode != 0 and 'a person submits it' in r.stderr
    r = db.submit('m200', doc, check=False)          # m200 holds CC200 but has no finance role
    assert r.returncode != 0 and 'you need finance_accountant' in r.stderr
    db.run(f"insert into role_assignment (position_id, role_code, scope) values ('{pid('m200')}', 'finance_accountant', 'all')")
    out = db.submit('m200', doc)
    assert [x['approver_person_id'] for x in out['tasks']] == [pid('ctrl')]
    assert out['fallbacks'][0]['reason'] == 'holder_is_submitter:company finance_controller'


def test_roles_come_from_the_shared_core_role_assignment_only():
    schema = (FIN / 'schema.sql').read_text()
    assert 'manager_party_id' not in schema
    tables = re.findall(r'create table (\w+) \((.*?)\);\n', schema, re.S)
    for name, body in tables:
        assert not re.search(r'\b(role_code|holder|approver)\w*\s+(uuid|text)', body) or name == 'fin_approval_route', name
    assert "ra.scope = 'segment'" in schema and 'from role_assignment ra' in schema
