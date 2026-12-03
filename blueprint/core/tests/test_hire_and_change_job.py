"""HR-002 (migration 0026): Hire and Change Job as events, with a dry run.

Seed people: person n has id md5('person:'||n). People 42-48 sit in team 18 (44 and 48 are Engineers), managed by person 18, who reports to
person 6. Here persons 1-41 hold the manager role over their own org and below, person 7 and person 8 are HR partners
for everyone. Pay grade G2 (36,000 to 54,000 GBP a year) is on Engineer and Analyst.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_hire_and_change_job.py -q
"""
import datetime, hashlib, json, os, uuid
import pytest

from test_server_set_audit import CORE, W, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def pid(n):
    return str(uuid.UUID(hashlib.md5(f'person:{n}'.encode()).hexdigest()))


def emp(n):
    return str(uuid.UUID(hashlib.md5(f'employment:{n}'.encode()).hexdigest()))


def uid(label, n):
    return str(uuid.UUID(hashlib.md5(f'{label}:{n}'.encode()).hexdigest()))


def next_month():
    t = datetime.date.today()
    return (t.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)


class Hr(W):
    def as_(self, n, q):
        return self.session(pid(n), q)

    def ok(self, n, q):
        r = self.as_(n, q)
        assert r.returncode == 0, r.stderr
        return self.last(r)

    def event(self, n, typ, inp, dry_run=True, key=None):
        k = f"'{key}'" if key else 'null'
        return json.loads(self.ok(n, f"select hr_event('{typ}', '{json.dumps(inp)}'::jsonb, {str(dry_run).lower()}, {k});"))

    def fail(self, n, typ, inp, dry_run=True, key=None):
        k = f"'{key}'" if key else 'null'
        r = self.as_(n, f"select hr_event('{typ}', '{json.dumps(inp)}'::jsonb, {str(dry_run).lower()}, {k});")
        assert r.returncode, r.stdout
        return r.stderr

    def task(self, inst, step):
        return self.val(f"select id from bp_task where bp_instance_id = '{inst}' and step_key = '{step}' and status = 'open'")

    def decide(self, n, task, decision='approved'):
        return json.loads(self.ok(n, f"select inbox_decide('{task}', '{decision}', null);"))

    def counts(self):
        return self.val("select (select count(*) from event_log) || '/' || (select count(*) from assignment) || '/' || "
                        "(select count(*) from compensation) || '/' || (select count(*) from org_assignment) || '/' || "
                        "(select count(*) from bp_instance) || '/' || (select count(*) from bp_task) || '/' || "
                        "(select count(*) from employment) || '/' || (select count(*) from person)")


@pytest.fixture(scope='module')
def w():
    name = f'core_hr002_{uuid.uuid4().hex[:10]}'
    login = f'hr002_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_partner', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in ('{pid(7)}', '{pid(8)}') and upper_inf(a.recorded_during);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          values ('{uid('position', 9001)}', 'POS-HR002', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                  'open', daterange('2020-01-01', null));""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def test_a_dry_run_shows_the_change_and_writes_nothing(w):
    before = w.counts()
    d = next_month().isoformat()
    p = w.event(18, 'change_job', {'employment_id': emp(44), 'effective_date': d, 'job_profile_id': uid('job', 6),
                                   'pay': {'amount': 50000}})
    assert w.counts() == before
    assert p['dry_run'] is True and p['requires_approval'] is True and p['blocked'] is False
    assert p['effective_date'] == d
    assert p['person']['public_id'] == 'P-000044' and p['person']['worker_number'] == 'W00044'
    assert p['person']['name'] == 'Demo Person 44' and p['person']['team'] == 'Team 18'
    assert {c['field']: (c['from'], c['to']) for c in p['changes']}['job_profile'] == ('Engineer', 'Analyst')
    assert 'pay' in {c['field'] for c in p['changes']}
    assert p['pay']['grade'] == 'G2' and p['pay']['min'] == 36000 and p['pay']['max'] == 54000 and not p['pay']['outside_grade']
    # Person 18 is the line manager and the requester, so the approval goes one level up, to person 6.
    assert [(r['step_key'], r['assignee_person_id'], r['fallback_reason']) for r in p['route']] == \
           [('manager_approval', pid(6), 'manager_is_initiator')]
    assert 'Demo Person 44 (P-000044, W00044, Team 18)' in p['summary'] and 'Job Engineer -> Analyst' in p['summary']


def test_a_future_change_applies_on_its_date(w):
    d = next_month()
    before_events = int(w.val('select count(*) from event_log'))
    r = w.event(18, 'change_job', {'employment_id': emp(48), 'effective_date': d.isoformat(), 'job_profile_id': uid('job', 6),
                                   'pay': {'amount': 51000}, 'reason': 'promotion'}, dry_run=False, key='k-48')
    assert r['dry_run'] is False and r['status'] == 'in_progress'
    inst = r['bp_instance_id']
    out = w.decide(6, w.task(inst, 'manager_approval'))
    assert out['ok']
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    ev = w.val(f"select id from event_log where bp_instance_id = '{inst}' and event_type = 'job.changed'")
    assert int(w.val(f"select count(*) from event_log where bp_instance_id = '{inst}' and event_type = 'job.changed'")) == 1
    e = json.loads(w.val(f"select row_to_json(e) from event_log e where id = {ev}"))
    assert e['effective_date'] == d.isoformat() and e['subject_id'] == emp(48) and e['reason_code'] == 'promotion'
    assert e['actor_person_id'] == pid(6) and 'amount' not in json.dumps(e['payload'])     # no pay in the general log
    assert e['previous']['job_profile_id'] == uid('job', 5)
    # Today: unchanged. Next month: the new job and pay.
    assert w.val(f"select job_profile_id from worker_current where id = '{emp(48)}'") == uid('job', 5)
    assert w.val(f"select job_profile_id from worker_as_of('{d}') where employment_id = '{emp(48)}'") == uid('job', 6)
    assert w.val(f"""select amount from compensation where employment_id = '{emp(48)}' and upper_inf(recorded_during)
                     and valid_during @> date '{d}'""") == '51000.00'
    assert w.val(f"""select count(*) from assignment where employment_id = '{emp(48)}' and upper_inf(recorded_during)
                     and event_id = {ev}""") == '1'
    assert w.val(f"""select count(*) from compensation where employment_id = '{emp(48)}' and upper_inf(recorded_during)
                     and event_id = {ev}""") == '1'
    # Replaying the key gives the same process and writes nothing.
    n = w.counts()
    again = w.event(18, 'change_job', {'employment_id': emp(48), 'effective_date': d.isoformat(), 'job_profile_id': uid('job', 6),
                                       'pay': {'amount': 51000}, 'reason': 'promotion'}, dry_run=False, key='k-48')
    assert again['replayed'] and again['bp_instance_id'] == inst and w.counts() == n
    assert 'different request' in w.fail(18, 'change_job', {'employment_id': emp(48), 'effective_date': d.isoformat(),
                                                            'pay': {'amount': 52000}}, dry_run=False, key='k-48')
    # A further change before the planned one is refused until it is dealt with.
    p = w.event(18, 'change_job', {'employment_id': emp(48), 'effective_date': datetime.date.today().isoformat(), 'fte': 0.8})
    assert p['blocked'] and 'HR-002-PLANNED-CHANGE' in {x['rule_id'] for x in p['warnings']}
    assert int(w.val('select count(*) from event_log')) > before_events


def test_a_hire_above_the_grade_needs_an_hr_partner_and_is_one_event(w):
    today = datetime.date.today().isoformat()
    inp = {'person': {'given': 'Ada', 'family': 'Example', 'work_email': 'ada.example@demo.invalid'},
           'position_id': uid('position', 9001), 'hire_date': today, 'worker_type': 'employee',
           'pay': {'amount': 60000, 'currency': 'GBP', 'frequency': 'annual'},
           'company_id': uid('org_company', 2), 'cost_center_id': uid('cost_center', 1),
           'reason': 'scarce skills: offer agreed above range'}    # HR-019: a submit past a people-rule warning gives a reason
    p = w.event(7, 'hire', inp)
    grade = [x for x in p['warnings'] if x['rule_id'] == 'HR-002-PAY-OUTSIDE-GRADE']
    assert grade and grade[0]['check_ref'] == 'RW-03' and grade[0]['severity'] == 'warning'
    assert grade[0]['threshold']['max'] == 54000 and grade[0]['threshold']['grade'] == 'G2'
    assert [r['step_key'] for r in p['route']] == ['manager_approval', 'grade_review']
    assert p['route'][0]['assignee_person_id'] == pid(18)           # the hiring team's manager
    r = w.event(7, 'hire', inp, dry_run=False, key='hire-ada')
    inst = r['bp_instance_id']
    again = w.event(7, 'hire', inp, dry_run=False, key='hire-ada')
    assert again['replayed'] and again['bp_instance_id'] == inst
    assert int(w.val(f"select count(*) from bp_instance where bp_type = 'hire'")) == 1
    w.decide(18, w.task(inst, 'manager_approval'))
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'in_progress'   # HR still to approve
    # The requester cannot approve the grade review, even holding the role.
    gr = w.task(inst, 'grade_review')
    assert w.as_(7, f"select inbox_decide('{gr}', 'approved', null);").returncode
    w.decide(8, gr)
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    assert w.val(f"select count(*) from event_log where bp_instance_id = '{inst}' and event_type = 'worker.hired'") == '1'
    ev, e_id = w.val(f"select id || ',' || subject_id from event_log where bp_instance_id = '{inst}' and event_type = 'worker.hired'").split(',')
    assert w.val(f"select subject_id from bp_instance where id = '{inst}'") == e_id
    assert w.val(f"select count(*) from assignment where employment_id = '{e_id}' and event_id = {ev}") == '1'
    assert w.val(f"select count(*) from org_assignment where employment_id = '{e_id}' and event_id = {ev}") == '2'
    assert w.val(f"select count(*) from compensation where employment_id = '{e_id}' and event_id = {ev} and amount = 60000") == '1'
    assert w.val(f"select p.public_id || ' ' || e.status from employment e join person p on p.id = e.person_id where e.id = '{e_id}'") == 'P-000235 active'  # the core seed holds P-000001..P-000234 (209 plus the HR-023 cases)
    assert w.val(f"select manager_employment_id from assignment where employment_id = '{e_id}'") == emp(18)
    assert w.val(f"select status from position where id = '{uid('position', 9001)}'") == 'filled'
    # The position is now filled: another hire into it is blocked.
    p2 = w.event(7, 'hire', {**inp, 'person': {'given': 'Bo', 'family': 'Example'}})
    assert p2['blocked'] and {'HR-002-POSITION-NOT-OPEN', 'HR-002-POSITION-FILLED'} <= {x['rule_id'] for x in p2['warnings']}


def test_a_back_dated_change_is_flagged(w):
    d = (datetime.date.today() - datetime.timedelta(days=40)).isoformat()
    p = w.event(18, 'change_job', {'employment_id': emp(45), 'effective_date': d, 'fte': 0.8})
    b = [x for x in p['warnings'] if x['rule_id'] == 'HR-002-BACKDATED'][0]
    assert b['severity'] == 'warning' and b['threshold'] == {'today': datetime.date.today().isoformat()} and b['message']
    assert all({'rule_id', 'check_ref', 'severity', 'threshold', 'message'} <= set(x) for x in p['warnings'])
    assert not p['blocked']


def test_who_may_start_them(w):
    # An employee cannot change a colleague's job, a manager cannot change their own or someone outside their
    # team, and a manager cannot hire.
    for n, e in ((43, emp(42)), (18, emp(18)), (18, emp(49))):
        assert 'that you may change' in w.fail(n, 'change_job', {'employment_id': e, 'effective_date': '2030-01-01', 'fte': 0.5})
    assert 'may not hire' in w.fail(18, 'hire', {'person': {'given': 'A', 'family': 'B'}, 'position_id': uid('position', 9001),
                                                 'hire_date': '2030-01-01', 'worker_type': 'employee'})
    # An HR partner may change anyone's job.
    assert not w.event(7, 'change_job', {'employment_id': emp(100), 'effective_date': '2030-01-01', 'fte': 0.5})['blocked']


def test_the_only_write_path_is_the_event_command(w):
    ev = w.val(f"select id from event_log where subject_id = '{emp(42)}' limit 1")
    for q in (f"insert into assignment (employment_id, valid_during, event_id) values ('{emp(42)}', daterange('2031-01-01', null), {ev});",
              f"update assignment set fte = 0.5 where employment_id = '{emp(42)}';",
              f"insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id) values ('{emp(42)}', '{uid('cost_center', 1)}', 'cost_center', daterange('2031-01-01', null), {ev});",
              f"insert into compensation (employment_id, component, amount, currency, frequency, valid_during, event_id) values ('{emp(42)}', 'base', 1, 'GBP', 'annual', daterange('2031-01-01', null), {ev});",
              f"update compensation set amount = 1;"):
        r = w.as_(6, q)
        assert r.returncode and 'permission denied' in r.stderr, (q, r.stderr)
    for q in ("select hr_event_apply(i) from bp_instance i limit 1;",
              f"select hr_event_plan('change_job', '{{}}', '{pid(6)}', false);"):
        r = w.as_(6, q)
        assert r.returncode and 'permission denied' in r.stderr, (q, r.stderr)


def test_pay_is_read_only_by_those_with_the_compensation_grant(w):
    assert w.ok(42, f"select count(*) from compensation where employment_id = '{emp(42)}';") == '1'      # their own
    assert w.ok(43, f"select count(*) from compensation where employment_id = '{emp(42)}';") == '0'      # a colleague
    assert int(w.ok(18, f"select count(*) from compensation where employment_id = '{emp(42)}';")) >= 1   # their manager


def test_nobody_starts_them_around_hr_event(w):
    # Starting a job change or hire through the inbox directly would skip the initiate check and let the requester
    # write what the approver sees.
    for n, q in ((43, f"select inbox_start('change_job', 'employment', '{emp(43)}', '{{\"request\": {{}}, \"route\": [\"manager_approval\"]}}');"),
                 (43, "select inbox_start('hire', null, null, '{\"request\": {}, \"route\": []}');"),
                 (7, "select inbox_start('hire', null, null, '{}');")):
        r = w.as_(n, q)
        assert r.returncode and 'started with hr_event' in r.stderr, r.stderr
    # Nor can the requester post an extra task into one hr_event started.
    inst = w.event(18, 'change_job', {'employment_id': emp(46), 'effective_date': '2031-01-01', 'fte': 0.6}, dry_run=False)['bp_instance_id']
    r = w.as_(18, f"select inbox_post_task('{inst}', 'manager_approval', 'approval', 'Update team photo');")
    assert r.returncode and 'started with hr_event' in r.stderr, r.stderr


def test_an_agent_may_dry_run_but_not_submit(w):
    inp = {'employment_id': emp(45), 'effective_date': '2031-03-01', 'pay': {'amount': 53000}}
    r = w.session(pid(18), f"select hr_event('change_job', '{json.dumps(inp)}'::jsonb, true, null);", agent='claude-test-agent')
    assert r.returncode == 0 and json.loads(w.last(r))['dry_run']
    r = w.session(pid(18), f"select hr_event('change_job', '{json.dumps(inp)}'::jsonb, false, null);", agent='claude-test-agent')
    assert r.returncode and 'not by an agent' in r.stderr


def test_a_move_needs_an_open_position_within_reach(w):
    mgr_pos = w.val(f"select position_id from worker_current where person_id = '{pid(6)}'")
    p = w.event(7, 'change_job', {'employment_id': emp(47), 'effective_date': '2031-02-01', 'position_id': mgr_pos})
    assert p['blocked'] and {'HR-002-POSITION-NOT-OPEN', 'HR-002-POSITION-FILLED'} <= {x['rule_id'] for x in p['warnings']}
    # A manager cannot move a report into a team outside their own.
    assert 'that you may change' in w.fail(18, 'change_job', {'employment_id': emp(47), 'effective_date': '2031-02-01',
                                                              'supervisory_org_id': uid('sup', 30)})
    # Moving into an open position reopens the old one.
    w.sql(f"""insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
              values ('{uid('position', 9002)}', 'POS-HR002B', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                      'open', daterange('2020-01-01', null));""")
    old = w.val(f"select position_id from worker_current where id = '{emp(47)}'")
    inst = w.event(18, 'change_job', {'employment_id': emp(47), 'effective_date': datetime.date.today().isoformat(),
                                      'position_id': uid('position', 9002), 'reason': 'move to engineering'},
                   dry_run=False)['bp_instance_id']
    w.decide(6, w.task(inst, 'manager_approval'))
    # A Specialist (grade G1) moving to an Engineer post (G2) on unchanged pay is below the new grade: HR approves too.
    w.decide(7, w.task(inst, 'grade_review'))
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    assert w.val(f"select position_id from worker_current where id = '{emp(47)}'") == uid('position', 9002)
    assert w.val(f"select status from position where id = '{old}'") == 'open'
