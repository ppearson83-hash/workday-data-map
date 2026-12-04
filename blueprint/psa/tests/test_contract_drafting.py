"""PSA-014 (first slice): draft contracts and rate cards. draft_contract writes a draft with lines and a rate card and
nothing downstream (no project, no schedules, lines on hold) until a billing admin who did not draft it activates it;
a bill rate under the floor margin is flagged in the dry-run diff with its computed margin; amend_contract shows the
effect on the billing schedule, the revenue schedule, forecast revenue and the budget before anything changes, and
applied it keeps the prior version readable as of its dates.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_contract_drafting.py -q
Skipped when no Postgres server answers.
"""
import json
import os
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_contract_test_{os.getpid()}'


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB,
                           '-c', 'set search_path = psa, public', '-c', sql], capture_output=True, text=True)


def q(sql):
    r = psql(sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def session(person_id, sql, agent=None):
    auth = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{person_id}' "
             f"returning auth_user_id").split('\n')[0]
    claims = {'sub': auth, **({'via_agent': agent} if agent else {})}
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB], capture_output=True, text=True,
                          input=f"""begin; set local role core_app; set local search_path = psa, public;
set local request.jwt.claims = '{json.dumps(claims)}';
set local app.person_id = '{person_id}';
{sql};
commit;""")


def as_person(person_id, sql, agent=None):
    r = session(person_id, sql, agent)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def emp(worker):
    return q(f"select id from employment where worker_number = '{worker}'")


def with_role(worker, role, org=None):
    q(f"insert into position (public_id, status) values ('POS-{worker}', 'filled') on conflict do nothing")
    q(f"update assignment set position_id = (select id from position where public_id = 'POS-{worker}') "
      f"where employment_id = '{emp(worker)}' and upper_inf(recorded_during)")
    scope, unit = ('org', f"'{org}'") if org else ('all', 'null')
    q(f"insert into role_assignment (position_id, role_code, scope, org_unit_id) select a.position_id, '{role}', '{scope}', {unit} "
      f"from assignment a where a.employment_id = '{emp(worker)}' and a.valid_during @> current_date "
      f"and upper_inf(a.recorded_during)")
    return q(f"select person_id from employment where worker_number = '{worker}'")


def counts():
    return q("select (select count(*) from project) || '|' || (select count(*) from schedule) || '|' || "
             "(select count(*) from schedule_installment) || '|' || (select count(*) from billable_transaction) || '|' || "
             "(select count(*) from contract_line where status = 'active') || '|' || (select count(*) from rate_card)")


W = {}


def spec(code, name):
    return {
        'name': name, 'customer_id': W['customer'], 'company_id': W['company'], 'currency': 'GBP',
        'effective_date': W['start'], 'end_date': W['end'], 'payment_terms_days': 30,
        'project': {'new': {'code': code, 'name': name, 'manager_person_id': W['pm'], 'billing_type': 'mixed'}},
        'rate_card': {'name': name + ' rates', 'rates': [{'role': 'Analyst', 'rate': 95}, {'role': 'Consultant', 'rate': 50}]},
        'lines': [{'line_type': 'fixed_fee', 'amount': 120000, 'schedule_template': 'FOUR_QUARTERLY'},
                  {'line_type': 'time_and_materials'}],
        'non_standard_terms': [{'kind': 'cap', 'text': 'Time and materials capped at 40,000 GBP.'},
                               {'kind': 'holdback', 'text': '10% held until acceptance.'}]}


def draft(who, s, apply, agent=None):
    return json.loads(as_person(who, f"select draft_contract('{json.dumps(s)}', {str(apply).lower()})", agent))


@pytest.fixture(scope='module')
def w():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        # A project manager over another org unit than PRJ-001's.
        W['pm'] = with_role('PSA-0024', 'project_manager', q(
            "select id from org_unit where id is distinct from (select org_unit_id from project where code = 'PRJ-001') "
            "order by id limit 1"))
        W['admin'] = with_role('PSA-0022', 'billing_admin')
        W['customer'], W['company'] = q("select customer_id || '|' || company_id from project where code = 'PRJ-001'").split('|')
        W['start'], W['end'], W['today'], W['yesterday'] = q(
            "select (current_date - 10) || '|' || (current_date + 355) || '|' || current_date || '|' || (current_date - 1)").split('|')
        yield W
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_a_draft_has_lines_and_a_rate_card_and_nothing_downstream(w):
    before = counts()
    dry = draft(w['pm'], spec('PRJ-900', 'Platform rebuild'), False, agent='psa-agent')
    assert dry['applied'] is False and dry['contract_id'] is None and counts() == before
    # The rate under the floor is flagged with its margin: Consultant 50 against a 45 cost is 10%, under 30%.
    assert [(f['role'], float(f['margin_pct']), float(f['floor_pct'])) for f in dry['below_floor']] == [('Consultant', 10.0, 30.0)]
    analyst = next(r for r in dry['rates'] if r['role'] == 'Analyst')
    assert float(analyst['margin_pct']) == round(100 * (95 - 32) / 95, 1) and analyst['below_floor'] is False
    assert [t['kind'] for t in dry['non_standard_terms']] == ['cap', 'holdback'] and all(t['flagged'] for t in dry['non_standard_terms'])
    # An agent may write the draft too.
    done = draft(w['pm'], spec('PRJ-900', 'Platform rebuild'), True, agent='psa-agent')
    cid = done['contract_id']
    W['contract'] = cid
    assert q(f"select status || '|' || drafted_by || '|' || drafted_via_agent from customer_contract where id = '{cid}'") == \
        f"draft|{w['pm']}|psa-agent"
    assert q(f"select string_agg(status || ':' || coalesce(project_id::text, '-'), ',' order by line_number) from contract_line "
             f"where contract_id = '{cid}'") == 'on_hold:-,on_hold:-'
    # The draft's own rate card is written at activation, not now.
    assert counts() == before, 'a draft creates nothing downstream, not even its rate card'
    assert q(f"select count(*) from contract_line where contract_id = '{cid}' and rate_card_id is not null") == '0'
    assert q("select count(*) from project where code = 'PRJ-900'") == '0'
    assert int(q(f"select count(*) from event_log where event_type = 'contract.draft_written' and subject_id = '{cid}'")) == 1
    # A project manager drafts only for a project they run, names only themselves to manage a new one, and picks only a
    # rate card used on their own projects: one refusal whether the thing is missing or someone else's.
    other = spec('PRJ-903', 'x')
    other['project'] = {'id': q("select id from project where code = 'PRJ-001'")}
    refused(session(w['pm'], f"select draft_contract('{json.dumps(other)}')"), 'that you run')
    other['project'] = {'id': '00000000-0000-0000-0000-000000000009'}
    refused(session(w['pm'], f"select draft_contract('{json.dumps(other)}')"), 'that you run')
    other = spec('PRJ-903', 'x')
    other['project']['new']['manager_person_id'] = w['admin']
    refused(session(w['pm'], f"select draft_contract('{json.dumps(other)}')"), 'not someone you may name')
    other = spec('PRJ-903', 'x')
    other['rate_card'] = {'id': q("insert into rate_card (name, currency) values ('Another customer''s rates', 'GBP') "
                                  "returning id").split('\n')[0]}
    refused(session(w['pm'], f"select draft_contract('{json.dumps(other)}')"), 'that you may use')
    # Someone with neither role cannot draft.
    refused(session(q("select person_id from employment where worker_number = 'PSA-0001'"),
                    f"select draft_contract('{json.dumps(spec('PRJ-901', 'x'))}')"), 'billing admin or a project manager')


def test_a_billing_admin_who_did_not_draft_it_activates_it(w):
    cid = w['contract']
    refused(session(w['pm'], f"select activate_contract('{cid}')"), 'a billing admin')
    refused(session(w['admin'], f"select activate_contract('{cid}')", agent='psa-agent'), 'not an agent')
    own = draft(w['admin'], spec('PRJ-902', 'Own draft'), True)
    refused(session(w['admin'], f"select activate_contract('{own['contract_id']}')"), 'someone other than the person who drafted it')
    out = json.loads(as_person(w['admin'], f"select activate_contract('{cid}')"))
    pid = q("select id from project where code = 'PRJ-900'")
    assert q(f"select count(*) from rate_card_line rl join contract_line cl on cl.rate_card_id = rl.rate_card_id "
             f"where cl.contract_id = '{cid}'") == '2', 'the draft\'s rate card is written at activation'
    assert out['project_id'] == pid and out['status'] == 'approved'
    assert q(f"select contract_id || '|' || manager_person_id || '|' || billing_type from project where id = '{pid}'") == f"{cid}|{w['pm']}|mixed"
    assert q(f"select string_agg(status || ':' || (project_id = '{pid}'), ',' order by line_number) from contract_line "
             f"where contract_id = '{cid}'") == 'active:true,active:true'
    assert q(f"select count(*) || '|' || sum(i.amount) from schedule s join schedule_installment i on i.schedule_id = s.id "
             f"join contract_line cl on cl.id = s.contract_line_id where cl.contract_id = '{cid}' and s.kind = 'billing'") == '4|120000.00'
    ev = json.loads(q(f"select payload from event_log where event_type = 'contract.activated' and subject_id = '{cid}'"))
    assert ev['created_project'] is True and [b['role'] for b in ev['below_floor']] == ['Consultant']
    assert len(ev['non_standard_terms']) == 2
    refused(session(w['admin'], f"select activate_contract('{cid}')"), 'is not a draft')


def test_an_amendment_shows_its_effect_first_and_keeps_the_prior_version(w):
    cid = w['contract']
    changes = json.dumps({'effective_date': w['today'], 'lines': [{'line_number': 1, 'amount': 150000}],
                          'rates': [{'role': 'Analyst', 'rate': 100}]})
    snap = q("select (select count(*) from contract_line) || '|' || (select count(*) from rate_card) || '|' || "
             "(select sum(amount) from schedule_installment) || '|' || (select count(*) from contract_version)")
    dry = json.loads(as_person(w['pm'], f"select amend_contract('{cid}', '{changes}', 'Scope grows to two more sites')"))
    assert dry['applied'] is False and float(dry['change_amount']) == 30000
    line1 = dry['lines'][0]
    assert float(line1['amount']['before']) == 120000 and float(line1['amount']['after']) == 150000
    billing = next(s for s in line1['schedules'] if s['kind'] == 'billing')
    assert sum(float(i['amount']) for i in billing['before']) == 120000 and sum(float(i['amount']) for i in billing['after']) == 150000
    assert [(r['role'], float(r['before']), float(r['rate'])) for r in dry['rates']] == [('Analyst', 95.0, 100.0)]
    assert 'budget' in dry and float(dry['budget']['contract_change']) == 30000
    assert dry['forecast_revenue']['planned_from'] == w['today']
    assert q("select (select count(*) from contract_line) || '|' || (select count(*) from rate_card) || '|' || "
             "(select sum(amount) from schedule_installment) || '|' || (select count(*) from contract_version)") == snap, \
        'the dry run changes nothing'
    refused(session(w['pm'], f"select amend_contract('{cid}', '{changes}', 'Scope grows', true)"), "manager may preview it")
    refused(session(w['admin'], f"select amend_contract('{cid}', '{changes}', 'Scope grows', true)", agent='psa-agent'), 'not an agent')
    out = json.loads(as_person(w['admin'], f"select amend_contract('{cid}', '{changes}', 'Scope grows to two more sites', true)"))
    assert out['applied'] is True
    before = json.loads(as_person(w['admin'], f"select get_contract('{cid}', date '{w['yesterday']}')"))
    after = json.loads(as_person(w['admin'], f"select get_contract('{cid}', date '{w['today']}')"))
    assert before['version'] == 1 and after['version'] == 2
    assert float(before['lines'][0]['amount']) == 120000 and float(after['lines'][0]['amount']) == 150000

    def tm_rate(c, role):
        tm = [l for l in c['lines'] if l['line_type'] == 'time_and_materials' and l['status'] == 'active'
              and (l['end_date'] is None or l['end_date'] >= c['as_of']) and l['start_date'] <= c['as_of']]
        return {r['role']: float(r['rate']) for r in tm[-1]['rates']}[role]
    assert tm_rate(before, 'Analyst') == 95 and tm_rate(after, 'Analyst') == 100
    assert tm_rate(after, 'Consultant') == 50, 'roles not re-rated keep their rate'
    # The old rate card is untouched; the old time-and-materials line ends the day before.
    assert q(f"select end_date from contract_line where contract_id = '{cid}' and line_number = 2") == w['yesterday']
    assert q(f"select sum(i.amount) from schedule s join schedule_installment i on i.schedule_id = s.id "
             f"join contract_line cl on cl.id = s.contract_line_id where cl.contract_id = '{cid}' and s.kind = 'billing'") == '150000.00'
    assert int(q(f"select count(*) from event_log where event_type = 'contract.amended' and subject_id = '{cid}'")) == 1
    refused(session(w['admin'], f"update contract_version set reason = 'x'"), 'permission denied')
    refused(session(w['admin'], "select count(*) from contract_version"), 'permission denied')
