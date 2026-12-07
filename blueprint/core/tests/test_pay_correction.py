"""HR-032 (migration 0065): a correction or rescind that changes pay goes through approval and the pay guards.

Same seed and roles as test_correct_and_rescind.py: persons 7 and 8 are HR partners for everyone, 18 manages team 18
(people 42-48).
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_pay_correction.py -q
"""
import datetime, json, os
import pytest

from test_hire_and_change_job import pid, emp, next_month
from test_correct_and_rescind import w  # noqa: F401  (the module fixture)

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


@pytest.fixture(scope='module', autouse=True)
def more_hr_partners(w):
    # 9 and 10 are HR partners too, so a reviewer remains after the exclusions.
    w.sql(f"""insert into role_assignment (position_id, role_code, scope)
      select a.position_id, 'hr_partner', 'all' from assignment a join employment e on e.id = a.employment_id
      where e.person_id in ('{pid(10)}') and upper_inf(a.recorded_during)
        and not exists (select 1 from role_assignment r where r.position_id = a.position_id and r.role_code = 'hr_partner');""")


def pay_on(w, e, d):
    return w.val(f"select amount from compensation where employment_id = '{e}' and component = 'base' "
                 f"and upper_inf(recorded_during) and valid_during @> date '{d}'")


def hired(w, n):
    return int(w.val(f"select max(id) from event_log where event_type = 'worker.hired' and subject_id = '{emp(n)}'"))


def reviewer(w, out):
    who = out['route'][0]['assignee_person_id']
    return next(k for k in range(1, 100) if pid(k) == who)


def test_a_change_without_pay_applies_at_once_and_one_with_pay_waits_for_a_second_person(w):
    d = next_month() + datetime.timedelta(days=90)
    base = float(w.val(f"select amount from compensation where employment_id = '{emp(47)}' and component = 'base' "
                       f"and upper_inf(recorded_during) and upper_inf(valid_during)"))
    raised = f'{round(base * 1.03):.2f}'
    ev = w.change(emp(47), d.isoformat(), {'pay': {'amount': float(raised)}, 'reason': 'test'})
    other = w.change(emp(46), d.isoformat(), {'fte': 0.8})
    # No pay: one step, as before.
    p = w.correct(7, other, {'fte': 0.9})
    assert p['needs_approval'] is False
    out = w.correct(7, other, {'fte': 0.9}, dry_run=False)
    assert 'bp_instance_id' not in out and w.held(emp(46), d, 'fte') == '0.90'
    # Pay: submitted, not applied; the task names fields, never an amount.
    out = w.correct(7, ev, {'pay': {'amount': 61000}}, dry_run=False)
    assert out['needs_approval'] and pay_on(w, emp(47), d) == raised
    n = reviewer(w, out)
    assert n not in (7, 47)
    text = w.val(f"select summary || diff::text || coalesce(context::text, '') from bp_task where bp_instance_id = '{out['bp_instance_id']}'")
    assert not any(x in text for x in ('61000', '61,000', raised, f'{float(raised):,.2f}', f'{base:,.2f}', f'{base:.2f}')), text
    # Denied: nothing changes.
    w.decide(n, w.task(out['bp_instance_id'], 'pay_review'), 'denied')
    assert pay_on(w, emp(47), d) == raised
    # Moving the date of a job change that changed pay changes pay too; moving one that did not, does not.
    moved = (d + datetime.timedelta(days=3)).isoformat()
    assert w.correct(7, ev, {'effective_date': moved})['needs_approval'] is True
    out = w.correct(7, ev, {'effective_date': moved}, dry_run=False)
    assert out['needs_approval'] and pay_on(w, emp(47), d) == raised
    w.decide(reviewer(w, out), w.task(out['bp_instance_id'], 'pay_review'))
    assert pay_on(w, emp(47), d) != raised and pay_on(w, emp(47), moved) == raised


def test_two_people_cannot_change_each_others_pay_by_correction(w):
    # 8 asks to correct 7's pay: pending, it already counts.
    before = int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(8)}' and subject_person_id = '{pid(7)}' and class = 'compensation'"))
    out = w.correct(8, hired(w, 7), {'pay': {'amount': 99000}}, dry_run=False)
    assert out['needs_approval'] and out['bp_instance_id']
    # The requester's preview of pay is a logged read.
    assert int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(8)}' and subject_person_id = '{pid(7)}' and class = 'compensation'")) > before
    # 7 may not now change 8's pay, by correction or by a pay change.
    r = w.as_(7, f"select hr_correct({hired(w, 8)}, '{json.dumps({'pay': {'amount': 120000}})}'::jsonb, false);")
    assert r.returncode and 'each other' in r.stderr, r.stdout + r.stderr
    p = w.event(7, 'request_compensation_change', {'employment_id': emp(8), 'effective_date': '2031-11-01', 'component': 'base',
                                                    'pay': {'amount': 120000, 'currency': 'GBP'}, 'reason_code': 'market_adjustment'})
    assert p['blocked'] and 'HR-012-RECIPROCAL' in json.dumps(p['warnings'])
    w.decide(reviewer(w, out), w.task(out['bp_instance_id'], 'pay_review'), 'denied')


def test_no_one_corrects_their_own_pay_and_a_session_without_a_person_cannot_submit(w):
    r = w.as_(7, f"select hr_correct({hired(w, 7)}, '{json.dumps({'pay': {'amount': 150000}})}'::jsonb, false);")
    assert r.returncode and 'that you may correct' in r.stderr, r.stderr
    r = w.sql(f"begin; set local role {w.login}; "
              f"select hr_correct({hired(w, 44)}, '{json.dumps({'pay': {'amount': 150000}})}'::jsonb, false); rollback;", check=False)
    assert r.returncode, r.stdout


def test_the_process_is_not_a_way_around_hr_correct(w):
    # Not for a change that does not touch pay, nor for someone else's employment than the event's, nor started directly
    # into the inbox.
    ev = w.change(emp(45), (next_month() + datetime.timedelta(days=120)).isoformat(), {'fte': 0.6})
    p = w.event(7, 'pay_correction', {'employment_id': emp(45), 'action': 'correct', 'event_id': ev, 'changes': {'fte': 0.7}})
    assert p['blocked'] and 'HR-032-NOT-PAY' in json.dumps(p['warnings'])
    assert 'no event' in w.fail(7, 'pay_correction', {'employment_id': emp(44), 'action': 'correct', 'event_id': ev,
                                                      'changes': {'pay': {'amount': 1}}})
    r = w.as_(7, f"insert into bp_instance (bp_type, bp_version, status, initiator_person_id, input) "
                 f"values ('pay_correction', 1, 'in_progress', '{pid(7)}', '{{}}');")
    assert r.returncode
    assert 'hr_pay_fix_approved' not in w.ok(7, "select string_agg(table_name, ',') from information_schema.table_privileges where grantee = 'core_app';")


def raised_change(w, n, by=18, days=150):
    d = next_month() + datetime.timedelta(days=days)
    base = float(w.val(f"select amount from compensation where employment_id = '{emp(n)}' and component = 'base' "
                       f"and upper_inf(recorded_during) and valid_during @> date '{d}'"))
    r = w.event(by, 'change_job', {'employment_id': emp(n), 'effective_date': d.isoformat(), 'reason': 'test',
                                   'pay': {'amount': round(base * 1.02, 2)}}, dry_run=False)
    for t in w.val(f"select string_agg(step_key, ',') from bp_task where bp_instance_id = '{r['bp_instance_id']}' and status = 'open'").split(','):
        who = w.val(f"select assignee_person_id from bp_task where bp_instance_id = '{r['bp_instance_id']}' and step_key = '{t}' and status = 'open'")
        w.decide(next(k for k in range(1, 100) if pid(k) == who), w.task(r['bp_instance_id'], t))
    return int(w.val(f"select id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'job.changed'")), d, r['bp_instance_id']


def test_an_agent_may_preview_a_pay_correction_but_the_person_submits(w):
    ev, d, _ = raised_change(w, 43)
    q = lambda run: f"select hr_correct({ev}, '{json.dumps({'pay': {'amount': 70000}})}'::jsonb, {run});"
    r = w.session(pid(7), q('true'), agent='claude-test-agent')
    assert r.returncode == 0 and json.loads(w.last(r))['needs_approval'] is True, r.stderr
    r = w.session(pid(7), q('false'), agent='claude-test-agent')
    assert r.returncode and 'not by an agent' in r.stderr, r.stdout + r.stderr


def test_the_fix_is_applied_as_the_requester_and_carries_its_process(w):
    ev, d, inst = raised_change(w, 42, by=8)
    out = w.correct(7, ev, {'pay': {'amount': 66000}}, dry_run=False)
    n = reviewer(w, out)
    # Not the HR partner who asked for the change being fixed.
    assert n not in (7, 8, 42), n
    # A requester who has lost the right to correct by the time of approval is refused then.
    pos = w.val(f"select position_id from assignment where employment_id = '{emp(7)}' and upper_inf(recorded_during) and upper_inf(valid_during)")
    w.sql(f"update role_assignment set role_code = 'manager' where position_id = '{pos}' and role_code = 'hr_partner'")
    try:
        r = w.as_(n, f"select inbox_decide('{w.task(out['bp_instance_id'], 'pay_review')}', 'approved', null);")
        assert r.returncode and 'that you may correct' in r.stderr, r.stdout + r.stderr
    finally:
        w.sql(f"update role_assignment set role_code = 'hr_partner' where position_id = '{pos}' and role_code = 'manager'")
    w.decide(n, w.task(out['bp_instance_id'], 'pay_review'))
    assert pay_on(w, emp(42), d) == '66000.00'
    row = w.val(f"select actor_person_id || '|' || bp_instance_id from event_log where corrects_event_id = {ev}")
    assert row == f"{pid(7)}|{out['bp_instance_id']}", row
    # The next fix of the same pay, in a new transaction, needs approval again.
    latest = int(w.val(f"select id from event_log where corrects_event_id = {ev}"))
    again = w.correct(7, latest, {'pay': {'amount': 67000}}, dry_run=False)
    assert again['needs_approval'] and pay_on(w, emp(42), d) == '66000.00'
    w.decide(reviewer(w, again), w.task(again['bp_instance_id'], 'pay_review'), 'denied')


def test_neither_the_worker_nor_the_requester_decides_it_on_the_reviewers_behalf(w):
    ev, d, _ = raised_change(w, 44, days=160)
    out = w.correct(7, ev, {'pay': {'amount': 71000}}, dry_run=False)
    n = reviewer(w, out)
    task = w.task(out['bp_instance_id'], 'pay_review')
    # Neither the requester nor the worker can be made the reviewer's delegate while the request waits (0020).
    for who in (7, 44):
        r = w.as_(n, f"select inbox_delegate('{pid(who)}', current_date, current_date + 2, array['pay_correction']);")
        assert r.returncode and 'cannot be your delegate' in r.stderr, (who, r.stdout)
        assert w.as_(who, f"select inbox_decide('{task}', 'approved', null);").returncode
    assert pay_on(w, emp(44), d) != '71000.00'
    w.decide(n, task, 'denied')


def test_only_an_hr_partner_outside_the_pair_decides_it_and_an_agent_cannot(w):
    ev, d, _ = raised_change(w, 45, days=170)
    out = w.correct(7, ev, {'pay': {'amount': 72000}}, dry_run=False)
    n = reviewer(w, out)
    task = w.task(out['bp_instance_id'], 'pay_review')
    claims = lambda r: r.stdout
    r = w.session(pid(n), f"select inbox_decide('{task}', 'approved', null);", agent='claude-test-agent')
    assert r.returncode and pay_on(w, emp(45), d) != '72000.00', r.stdout
    # A delegate with no HR role, and the person who asked for the change being fixed (18), cannot approve it.
    for who in (30, 18):
        r = w.as_(n, f"select inbox_delegate('{pid(who)}', current_date, current_date + 2, array['pay_correction']);")
        assert r.returncode == 0, r.stderr
        r = w.as_(who, f"select inbox_decide('{task}', 'approved', null);")
        assert r.returncode and 'pay_correction:' in r.stderr, (who, r.stdout + r.stderr)
        assert w.as_(n, f"select inbox_revoke_delegation(id) from task_delegation where delegator_person_id = '{pid(n)}' and revoked_at is null;").returncode == 0
    # The reviewer who loses the HR role after the task reached them cannot approve it either.
    pos = w.val(f"select position_id from assignment where employment_id = '{emp(n)}' and upper_inf(recorded_during) and upper_inf(valid_during)")
    w.sql(f"create table ra_saved as select * from role_assignment where position_id = '{pos}'; delete from role_assignment where position_id = '{pos}';")
    try:
        r = w.as_(n, f"select inbox_decide('{task}', 'approved', null);")
        assert r.returncode and 'only an HR partner' in r.stderr, r.stdout
    finally:
        w.sql("insert into role_assignment select * from ra_saved; drop table ra_saved;")
    # The claims are the reviewer's own before and after the apply (a failed apply rolls back with its transaction).
    q = (f"select current_setting('request.jwt.claims', true) as c \\gset\n"
         f"select inbox_decide('{task}', 'approved', null);\n"
         f"select current_setting('request.jwt.claims', true) = :'c';")
    r = w.as_(n, q)
    assert r.returncode == 0 and r.stdout.strip().splitlines()[-1] == 't', r.stdout + r.stderr
    assert pay_on(w, emp(45), d) == '72000.00'


def test_the_reviewer_reads_what_they_approve_through_a_logged_preview(w):
    ev, d, _ = raised_change(w, 46, days=175)
    out = w.correct(7, ev, {'pay': {'amount': 73000}}, dry_run=False)
    n = reviewer(w, out)
    before = int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(n)}' and subject_person_id = '{pid(46)}' and class = 'compensation'"))
    p = json.loads(w.ok(n, f"select pay_correction_preview('{out['bp_instance_id']}');"))
    assert p['asked']['pay']['amount'] == 73000 and p['pay_on_event']['amount'] is not None
    # Its effect as HR-004's dry run shows it: effective pay before and after, with currency and frequency.
    eff = next(x for x in p['effect'] if x['field'] == 'pay')
    assert float(eff['after']['amount']) == 73000 and eff['after']['currency'] and eff['after']['frequency']
    assert eff['before']['currency'] and eff['before']['frequency']
    assert int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(n)}' and subject_person_id = '{pid(46)}' and class = 'compensation'")) == before + 1
    # Nobody else: a colleague with no part in it.
    assert w.as_(30, f"select pay_correction_preview('{out['bp_instance_id']}');").returncode
    # The approval reads nothing in the requester's name.
    r7 = w.val(f"select count(*) from read_log where reader_person_id = '{pid(7)}' and subject_person_id = '{pid(46)}'")
    w.decide(n, w.task(out['bp_instance_id'], 'pay_review'))
    assert w.val(f"select count(*) from read_log where reader_person_id = '{pid(7)}' and subject_person_id = '{pid(46)}'") == r7
    assert pay_on(w, emp(46), d) == '73000.00'


def test_hours_are_pay_for_someone_paid_by_the_hour_and_a_reviewer_in_a_pay_pair_is_skipped(w):
    d = next_month() + datetime.timedelta(days=180)
    hourly = w.change(emp(43), d.isoformat(), {'pay': {'amount': 20, 'currency': 'GBP', 'frequency': 'hourly'}, 'fte': 0.5, 'reason': 'test'})
    assert w.correct(7, hourly, {'fte': 1.0})['needs_approval'] is True
    later = w.change(emp(43), (d + datetime.timedelta(days=10)).isoformat(), {'fte': 0.6, 'reason': 'test'})
    assert w.rescind(7, later)['needs_approval'] is True
    # 9 has a pending raise for 43 by correction... no: 43 asks nothing. Make 9 and 47 a pair: 9 asks to correct 47's pay.
    ev47, d47, _ = raised_change(w, 47, days=185)
    pending = w.correct(9, ev47, {'pay': {'amount': 74000}}, dry_run=False)
    assert pending['needs_approval']
    # Now 7 asks to correct 47's pay: 9 is in a pay pair with 47, so the route skips 9 (and 7 is the requester).
    p = w.correct(7, ev47, {'pay': {'amount': 75000}})
    assert p['needs_approval'] and p['route'] and p['route'][0]['assignee_person_id'] not in (pid(9), pid(7))
    # 9 on leave is still in the pair: on leave, 9 may decide pay corrections, so the pair rule must still hold.
    w.sql(f"update employment set status = 'on_leave' where id = '{emp(9)}'")
    try:
        excl = w.val(f"select array_to_string(hr_pay_fix_excluded({ev47}, '{pid(7)}', '{pid(47)}'), ',')").split(',')
        assert pid(9) in excl, excl
        p = w.correct(7, ev47, {'pay': {'amount': 75000}})
        assert p['route'][0]['assignee_person_id'] not in (pid(9), pid(7))
    finally:
        w.sql(f"update employment set status = 'active' where id = '{emp(9)}'")
    w.decide(reviewer(w, pending), w.task(pending['bp_instance_id'], 'pay_review'), 'denied')


def test_an_excluded_person_cannot_deny_or_send_it_back_either(w):
    ev, d, _ = raised_change(w, 48, days=190, by=18)
    out = w.correct(7, ev, {'pay': {'amount': 76000}}, dry_run=False)
    n = reviewer(w, out)
    task = w.task(out['bp_instance_id'], 'pay_review')
    assert w.as_(n, f"select inbox_delegate('{pid(30)}', current_date, current_date + 2, array['pay_correction']);").returncode == 0
    try:
        for decision in ('denied', 'sent_back'):
            r = w.as_(30, f"select inbox_decide('{task}', '{decision}', 'no');")
            assert r.returncode and 'pay_correction:' in r.stderr, (decision, r.stdout + r.stderr)
    finally:
        assert w.as_(n, f"select inbox_revoke_delegation(id) from task_delegation where delegator_person_id = '{pid(n)}' and revoked_at is null;").returncode == 0
    w.decide(n, task, 'denied')


def test_a_second_fix_excludes_the_people_of_the_first_and_of_the_original_and_a_leavers_task_goes_only_to_an_allowed_reviewer(w):
    # 9 (an HR partner) asks for 44's raise; 7 then corrects it, and an HR partner approves the correction.
    ev, d, _ = raised_change(w, 44, by=9, days=195)
    f1 = w.correct(7, ev, {'pay': {'amount': 77000}}, dry_run=False)
    r1 = reviewer(w, f1)
    assert r1 not in (7, 9, 44)
    w.decide(r1, w.task(f1['bp_instance_id'], 'pay_review'))
    fixed = int(w.val(f"select id from event_log where corrects_event_id = {ev} and bp_instance_id = '{f1['bp_instance_id']}'"))
    # A second fix of the corrected event excludes the original's requester (9) as well as the first fix's people.
    excl = w.val(f"select array_to_string(hr_pay_fix_excluded({fixed}, '{pid(10)}', '{pid(44)}'), ',')").split(',')
    assert {pid(9), pid(7), pid(r1), pid(10), pid(44)} <= set(excl), excl
    # A leaver's pay correction task goes only to someone who may decide it: never the requester or someone the rule
    # refuses (the HR owner holds no HR role here).
    ev2, d2, _ = raised_change(w, 42, days=200)
    out = w.correct(7, ev2, {'pay': {'amount': 79000}}, dry_run=False)
    task = w.task(out['bp_instance_id'], 'pay_review')
    refuse = lambda n: w.val(f"select hr_task_take_refusal('{task}', '{pid(n)}')")
    assert refuse(7) == 'the requester or the person it is about'
    assert refuse(2).startswith('only an HR partner'), refuse(2)
    assert refuse(reviewer(w, out)) == ''
    w.decide(reviewer(w, out), task, 'denied')


def test_whoever_made_a_version_by_a_one_step_correction_is_excluded_too(w):
    d = next_month() + datetime.timedelta(days=210)
    r = w.event(18, 'change_job', {'employment_id': emp(45), 'effective_date': d.isoformat(), 'fte': 0.8, 'reason': 'test'},
                dry_run=False)
    for t in w.val(f"select string_agg(step_key, ',') from bp_task where bp_instance_id = '{r['bp_instance_id']}' and status = 'open'").split(','):
        who = w.val(f"select assignee_person_id from bp_task where bp_instance_id = '{r['bp_instance_id']}' and step_key = '{t}' and status = 'open'")
        w.decide(next(k for k in range(1, 100) if pid(k) == who), w.task(r['bp_instance_id'], t))
    ev = int(w.val(f"select id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'job.changed'"))
    out = w.correct(9, ev, {'fte': 0.9}, dry_run=False)
    assert 'bp_instance_id' not in out, out
    assert w.held(emp(45), d, 'fte') == '0.90', out
    fixed = int(w.val(f"select id from event_log where corrects_event_id = {ev} order by id desc limit 1"))
    assert w.val(f"select actor_person_id from event_log where id = {fixed}") == pid(9)
    excl = w.val(f"select array_to_string(hr_pay_fix_excluded({fixed}, '{pid(7)}', '{pid(45)}'), ',')").split(',')
    assert pid(9) in excl, excl
