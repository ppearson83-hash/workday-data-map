"""HR-012 slice 1 (migration 0058): off-cycle pay changes and one-time payments on the HR-002 event rails.

Seed people as in test_hire_and_change_job.py: people 42-48 sit in team 18, managed by person 18, who reports to person
6; persons 1-41 are managers over their own org and below; persons 7 and 8 are HR partners for everyone. Grade G2 is
36,000 to 54,000 GBP a year. Base pay: 44 has 49,500 (Engineer, G2), 45 has 40,500, 46 has 42,800, 48 has 47,300.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_pay_changes.py -q
"""
import json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, emp, pid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
PAY, ONE_OFF = 'request_compensation_change', 'request_one_time_payment'


@pytest.fixture(scope='module')
def w():
    name = f'core_hr012_{uuid.uuid4().hex[:10]}'
    login = f'hr012_login_{uuid.uuid4().hex[:8]}'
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
          where e.person_id in ('{pid(7)}', '{pid(8)}') and upper_inf(a.recorded_during);""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def raise_to(n, amount, date='2031-01-01', **kw):
    return {'employment_id': emp(n), 'effective_date': date, 'pay': {'amount': amount}, 'reason_code': 'merit', **kw}


def steps(plan):
    return [r['step_key'] for r in plan['route']]


def rules(plan):
    return {x['rule_id'] for x in plan['warnings']}


def base_pay(w, n):
    return w.val(f"""select string_agg(amount || ' ' || valid_during, ', ' order by valid_during) from compensation
                     where employment_id = '{emp(n)}' and component = 'base' and upper_inf(recorded_during)""")


def outside_manager(w):
    # A manager whose org is not above team 18.
    return int(w.val(f"""select n from generate_series(1, 41) n
      join worker_current c on c.person_id = md5('person:' || n)::uuid
      where not exists (select 1 from org_closure x where x.ancestor_id = c.supervisory_org_id
                        and x.descendant_id = (select supervisory_org_id from worker_current where person_id = '{pid(44)}'))
      order by n limit 1"""))


# ---------------------------------------------------------------------------------------------------------------
def test_a_rise_within_the_limits_goes_to_the_manager_only_and_writes_nothing(w):
    before = w.counts()
    p = w.event(18, PAY, raise_to(44, 52000))
    assert w.counts() == before
    assert p['dry_run'] and not p['blocked'] and p['requires_approval']
    assert p['pay']['change_pct'] == 5.1 and p['pay']['grade'] == 'G2' and not p['pay']['outside_grade']
    assert p['pay']['review_reasons'] == [] and p['reason_code'] == 'merit'
    # Person 18 asks, so the manager step goes one level up, to person 6; no HR partner step.
    assert [(r['step_key'], r['assignee_person_id']) for r in p['route']] == [('manager_approval', pid(6))]
    assert p['changes'] == [{'field': 'pay', 'label': 'Base pay', 'from': '49,500.00 GBP annual', 'to': '52,000.00 GBP annual (+5.1%)'}]
    assert 'Change pay for Demo Person 44 (P-000044, W00044, Team 18)' in p['summary'] and 'Reason: Merit increase' in p['summary']


def test_above_the_grade_or_the_limit_adds_an_hr_partner_shown_in_the_dry_run(w):
    # Above the grade maximum (54,000) and more than 10%.
    p = w.event(18, PAY, raise_to(44, 55000))
    assert steps(p) == ['manager_approval', 'pay_review']
    assert p['pay']['review_reasons'] == ['outside_grade', 'increase_over_limit']
    assert {'HR-012-PAY-OUTSIDE-GRADE', 'HR-012-INCREASE-OVER-LIMIT'} <= rules(p)
    review = p['route'][1]
    assert review['role'] == 'hr_partner' and review['assignee_person_id'] in (pid(7), pid(8))
    assert review['because'] == ['outside_grade', 'increase_over_limit']
    # Inside the grade but over a lower configured limit: the limit is a setting, not code.
    w.sql("update hr_event_setting set value = 3 where key = 'pay_change_review_pct';")
    try:
        p = w.event(18, PAY, raise_to(44, 52000))
        assert steps(p) == ['manager_approval', 'pay_review'] and p['pay']['review_reasons'] == ['increase_over_limit']
    finally:
        w.sql("update hr_event_setting set value = 10 where key = 'pay_change_review_pct';")
    # A cut always goes to an HR partner; pay in another currency cannot be compared, so it does too.
    assert w.event(18, PAY, raise_to(44, 45000))['pay']['review_reasons'] == ['decrease']
    p = w.event(18, PAY, raise_to(44, 52000, pay={'amount': 52000, 'currency': 'EUR'}))
    assert set(p['pay']['review_reasons']) == {'grade_not_comparable', 'not_comparable'}
    # The same amount is no change.
    p = w.event(18, PAY, raise_to(44, 49500))
    assert p['blocked'] and 'HR-012-NO-CHANGE' in rules(p)


def test_an_approved_change_is_one_event_with_a_reason_and_no_amount(w):
    d = '2031-02-01'
    r = w.event(18, PAY, raise_to(48, 49000, d, reason='Annual review moved forward'), dry_run=False, key='pay-48')
    inst = r['bp_instance_id']
    assert r['status'] == 'in_progress' and w.val(f"select subject_id from bp_instance where id = '{inst}'") == emp(48)
    assert base_pay(w, 48).startswith('47300.00 ')                     # nothing changes before approval
    # The same key returns the first submission.
    assert w.event(18, PAY, raise_to(48, 49000, d, reason='Annual review moved forward'), dry_run=False, key='pay-48')['replayed']
    assert w.decide(6, w.task(inst, 'manager_approval'))['ok']
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    assert base_pay(w, 48).endswith(f",{d}), 49000.00 [{d},)"), base_pay(w, 48)
    ev = json.loads(w.val(f"""select row_to_json(e) from event_log e where bp_instance_id = '{inst}' and event_type like 'pay.%'"""))
    assert ev['event_type'] == 'pay.changed' and ev['reason_code'] == 'merit' and ev['rationale'] == 'Annual review moved forward'
    assert ev['payload']['component'] == 'base' and '49000' not in json.dumps(ev['payload'])
    # The amount is event detail under the compensation class, and the worker can still be rebuilt from events.
    assert w.val(f"select data ->> 'amount' from event_detail where event_id = {ev['id']} and table_name = 'compensation'") == '49000.00'
    assert w.val(f"select hr_rebuildable('{emp(48)}')") == 't'
    assert w.val(f"select hr_rebuild('{emp(48)}')") == '0'


def test_an_approved_change_that_now_needs_review_is_not_applied(w):
    r = w.event(18, PAY, raise_to(46, 45000, '2031-03-01'), dry_run=False)
    assert r['route'][0]['step_key'] == 'manager_approval' and len(r['route']) == 1
    w.sql("update hr_event_setting set value = 3 where key = 'pay_change_review_pct';")
    try:
        t = w.task(r['bp_instance_id'], 'manager_approval')
        out = w.as_(6, f"select inbox_decide('{t}', 'approved', null);")
        assert out.returncode and 'approval route' in out.stderr, out.stdout
    finally:
        w.sql("update hr_event_setting set value = 10 where key = 'pay_change_review_pct';")
    assert base_pay(w, 46).startswith('42800.00 ') and '45000' not in base_pay(w, 46)


def test_who_may_ask(w):
    # Not yourself, not a colleague, not a manager outside the team; an HR partner may.
    for n, e in ((44, 44), (43, 42), (outside_manager(w), 44)):
        assert 'whose pay you may change' in w.fail(n, PAY, raise_to(e, 50000))
    assert not w.event(7, PAY, raise_to(44, 50000))['blocked']
    # A reason from the list is required.
    for bad in ({}, {'reason_code': 'because'}, {'reason_code': 'spot_award'}):
        inp = {k: v for k, v in raise_to(44, 50000).items() if k != 'reason_code'} | bad
        assert 'reason_code must be one of' in w.fail(18, PAY, inp)


def test_an_agent_may_dry_run_but_the_person_submits(w):
    q = lambda dry: f"select hr_event('{PAY}', '{json.dumps(raise_to(45, 42000))}'::jsonb, {dry}, null);"
    r = w.session(pid(18), q('true'), agent='claude-test-agent')
    assert r.returncode == 0 and json.loads(w.last(r))['dry_run']
    r = w.session(pid(18), q('false'), agent='claude-test-agent')
    assert r.returncode and 'not by an agent' in r.stderr


def test_the_only_write_path_is_hr_event(w):
    for q in (f"select inbox_start('{PAY}', 'employment', '{emp(45)}', '{{\"request\": {{}}, \"route\": []}}');",
              f"select inbox_start('{ONE_OFF}', 'employment', '{emp(45)}', '{{}}');"):
        r = w.as_(7, q)
        assert r.returncode and 'started with hr_event' in r.stderr, r.stderr
    for t in ('pay.changed', 'pay.one_time_payment'):
        r = w.as_(7, f"select core_append_event('{t}', 'employment', '{emp(45)}', '2031-01-01', '{{}}');")
        assert r.returncode and 'recorded by hr_event' in r.stderr, r.stderr
    ev = w.val(f"select id from event_log where subject_id = '{emp(45)}' limit 1")
    r = w.as_(7, f"""insert into one_time_payment (employment_id, amount, currency, pay_date, reason_code, event_id)
                     values ('{emp(45)}', 1, 'GBP', '2031-01-01', 'spot_award', {ev});""")
    assert r.returncode and 'permission denied' in r.stderr
    for q in ("select hr_pay_apply(i) from bp_instance i limit 1;", f"select hr_pay_plan('{PAY}', '{{}}', '{pid(7)}', false);"):
        r = w.as_(7, q)
        assert r.returncode and 'permission denied' in r.stderr, (q, r.stderr)


def test_a_one_time_payment_is_checked_against_annual_base_pay(w):
    pay = lambda amount, **kw: {'employment_id': emp(45), 'payment_date': '2031-04-15', 'amount': amount,
                                'reason_code': 'spot_award', **kw}
    p = w.event(18, ONE_OFF, pay(2000))                 # 4.9% of 40,500
    assert steps(p) == ['manager_approval'] and p['pay']['change_pct'] == 4.9
    assert p['changes'][0]['label'] == 'One-time payment (Spot award)' and p['changes'][0]['to'] == '2,000.00 GBP (4.9% of annual base pay)'
    p = w.event(18, ONE_OFF, pay(5000))                 # 12.3%
    assert steps(p) == ['manager_approval', 'pay_review'] and p['pay']['review_reasons'] == ['payment_over_limit']
    assert 'reason_code must be one of' in w.fail(18, ONE_OFF, pay(2000, reason_code='merit'))
    # Approved: one event and one row, read by those with the compensation grant only.
    r = w.event(18, ONE_OFF, pay(2000), dry_run=False)
    assert w.decide(6, w.task(r['bp_instance_id'], 'manager_approval'))['ok']
    row = w.val(f"select amount || ' ' || currency || ' ' || pay_date || ' ' || reason_code from one_time_payment where employment_id = '{emp(45)}'")
    assert row == '2000.00 GBP 2031-04-15 spot_award'
    assert w.val(f"select event_type from event_log e join one_time_payment o on o.event_id = e.id where o.employment_id = '{emp(45)}'") == 'pay.one_time_payment'
    q = f"select count(*) from one_time_payment where employment_id = '{emp(45)}';"
    assert w.ok(45, q) == '1' and w.ok(18, q) == '1' and w.ok(7, q) == '1'
    assert w.ok(43, q) == '0' and w.ok(outside_manager(w), q) == '0'
    # The same payment again is flagged.
    assert 'HR-012-POSSIBLE-DUPLICATE' in rules(w.event(18, ONE_OFF, pay(2000)))


def test_reason_codes_are_readable_by_anyone_signed_in(w):
    assert int(w.ok(43, "select count(*) from pay_change_reason;")) >= 10


def test_a_dry_run_reads_pay_and_is_logged(w):
    count = lambda: int(w.val(f"""select count(*) from read_log where reader_person_id = '{pid(7)}'
                                  and subject_person_id = '{pid(47)}' and class = 'compensation'"""))
    before = count()
    w.event(7, PAY, raise_to(47, 35000))
    assert count() == before + 1


def test_amounts_and_currencies_are_checked_before_submit(w):
    for amount in ('NaN', 0.001, 0, -5, 1e12, 'abc'):
        assert 'must be a number above zero' in w.fail(18, PAY, raise_to(45, amount)), amount
        inp = {'employment_id': emp(45), 'payment_date': '2031-05-01', 'amount': amount, 'reason_code': 'spot_award'}
        assert 'must be a number above zero' in w.fail(18, ONE_OFF, inp), amount
    assert 'not a known ISO 4217 code' in w.fail(18, PAY, raise_to(45, 42000, pay={'amount': 42000, 'currency': 'zzz'}))
    assert w.event(18, PAY, raise_to(45, 42000, pay={'amount': 42000, 'currency': 'gbp'}))['pay']['currency'] == 'GBP'
    # An hourly rate defaults to an hourly frequency, not annual.
    assert w.event(18, PAY, raise_to(45, 25, component='hourly'))['pay']['frequency'] == 'hourly'
    # The table refuses NaN and unknown currencies whatever writes it.
    ev = w.val(f"select id from event_log where subject_id = '{emp(45)}' limit 1")
    for amount, ccy in (("'NaN'", 'GBP'), ('1', 'ZZZ')):
        r = w.sql(f"""insert into compensation (employment_id, component, amount, currency, frequency, valid_during, event_id)
                      values ('{emp(45)}', 'allowance', {amount}, '{ccy}', 'annual', daterange('2040-01-01', null), {ev});""", check=False)
        assert r.returncode, (amount, ccy)


def test_the_review_is_never_the_manager_who_approves_first(w):
    # Person 8 asks for a rise for person 7, the other HR partner: no HR partner is left, so the review falls back
    # to the HR owner, who must not be the manager approving the first step.
    p = w.event(8, PAY, raise_to(7, 999999))
    if steps(p) == ['manager_approval', 'pay_review']:
        people = [x['assignee_person_id'] for x in p['route']]
        assert len(set(people)) == 2 and p['route'][1]['fallback_reason'] == 'no_role_holder'
        s = w.event(8, PAY, raise_to(7, 999999), dry_run=False)          # the fallback reason is accepted
        assert s['status'] == 'in_progress'
    else:
        # The HR owner is the manager approving first, so nobody is left to review: blocked, with the reason (0063).
        assert p['blocked'] and 'HR-012-NO-REVIEWER' in rules(p)
        assert 'cannot submit' in w.fail(8, PAY, raise_to(7, 999999), dry_run=False)


def approve_fix(w, out):
    who = out['route'][0]['assignee_person_id']
    n = next(k for k in range(1, 100) if pid(k) == who)
    assert w.decide(n, w.task(out['bp_instance_id'], 'pay_review'))['ok']


def test_a_pay_change_is_rescinded_and_a_payment_withdrawn(w):
    d = '2031-07-01'
    r = w.event(18, PAY, raise_to(42, 47000, d), dry_run=False)
    assert w.decide(6, w.task(r['bp_instance_id'], 'manager_approval'))['ok']
    ev = w.val(f"select id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'pay.changed'")
    assert base_pay(w, 42).endswith(f"47000.00 [{d},)")
    assert 'not corrected in place' in w.as_(7, f"select hr_correct({ev}, '{{}}', true);").stderr
    assert 'that you may rescind' in w.as_(18, f"select hr_rescind({ev}, 'entered in error', false);").stderr   # a manager may not
    # Undoing pay goes through an HR partner's approval (HR-032): nothing changes until then.
    out = json.loads(w.ok(7, f"select hr_rescind({ev}, 'entered in error', false);"))
    assert out['needs_approval'] and base_pay(w, 42).endswith(f"47000.00 [{d},)")
    approve_fix(w, out)
    assert w.val(f"select count(*) from event_log where rescinds_event_id = {ev}") == '1'
    assert base_pay(w, 42).startswith('45000.00 ') and '47000' not in base_pay(w, 42)
    assert w.val(f"select event_type from event_log where rescinds_event_id = {ev}") == 'pay.changed.rescinded'
    # A one-time payment is withdrawn: its row is closed, the history kept.
    r = w.event(18, ONE_OFF, {'employment_id': emp(42), 'payment_date': '2031-07-15', 'amount': 500, 'reason_code': 'referral'}, dry_run=False)
    assert w.decide(6, w.task(r['bp_instance_id'], 'manager_approval'))['ok']
    ev = w.val(f"select id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'pay.one_time_payment'")
    open_rows = lambda: w.val(f"select count(*) from one_time_payment where employment_id = '{emp(42)}' and upper_inf(recorded_during)")
    assert open_rows() == '1'
    out = json.loads(w.ok(7, f"select hr_rescind({ev}, 'paid twice', false);"))
    assert open_rows() == '1'
    approve_fix(w, out)
    assert open_rows() == '0' and w.val(f"select count(*) from one_time_payment where employment_id = '{emp(42)}'") == '1'


def test_only_hr_rescind_withdraws_a_payment_and_not_by_who_decided_it(w):
    r = w.event(7, ONE_OFF, {'employment_id': emp(46), 'payment_date': '2031-08-01', 'amount': 700, 'reason_code': 'spot_award'}, dry_run=False)
    approver = r['route'][0]['assignee_person_id']
    n = next(k for k in range(1, 100) if pid(k) == approver)
    assert w.decide(n, w.task(r['bp_instance_id'], 'manager_approval'))['ok']
    ev = w.val(f"select id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'pay.one_time_payment'")
    is_open = lambda: w.val(f"select count(*) from one_time_payment where event_id = {ev} and upper_inf(recorded_during)") == '1'
    # The HR partner who asked for it may not undo it.
    out = w.as_(7, f"select hr_rescind({ev}, 'mistake', false);")
    assert out.returncode and 'someone else must rescind' in out.stderr, out.stderr
    # A rescind event written outside hr_rescind (a load writes event_log with no session) closes nothing.
    w.sql(f"""insert into event_log (event_type, subject_type, subject_id, effective_date, payload, rescinds_event_id, actor_service)
              values ('pay.one_time_payment.rescinded', 'employment', '{emp(46)}', '2031-08-01', '{{}}', {ev}, 'load');""")
    assert is_open()
