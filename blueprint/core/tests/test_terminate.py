"""HR-006 (migration 0064): Terminate as an HR event, with onboarding and offboarding checklists that are enforced.

Seed people as in test_pay_changes.py: persons 1-41 manage their own org and below, persons 7 and 8 are HR partners for
everyone, person 9 is made an HR admin here. Team 18 is person 18 (its manager, who reports to person 6) and people
42-48. The HR owner is P-000002.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_terminate.py -q
"""
import datetime, json, os, time, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, emp, pid, uid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TERM = 'termination'
TODAY = datetime.date.today()


def day(n):
    return (TODAY + datetime.timedelta(days=n)).isoformat()


@pytest.fixture(scope='module')
def w():
    name = f'core_term_{uuid.uuid4().hex[:10]}'
    login = f'term_login_{uuid.uuid4().hex[:8]}'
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
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_admin', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(9)}' and upper_inf(a.recorded_during);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          values ('{uid('position', 9001)}', 'POS-HR006', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                  'open', daterange('2020-01-01', null));""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def term(n, last_day, notice=None, reason='resignation'):
    inp = {'employment_id': emp(n), 'last_day': last_day, 'reason_code': reason}
    if notice:
        inp['notice_given_on'] = notice
    return inp


def rules(p):
    return {x['rule_id'] for x in p['warnings']}


def items(w, who, employment):
    return {r['item_key']: r for r in json.loads(w.ok(who, f"select coalesce(jsonb_agg(x), '[]') from checklist_view('{employment}') x;"))}


def confirm(w, who, item, note=None):
    n = 'null' if note is None else f"'{note}'"
    return w.as_(who, f"select checklist_item_confirm('{item}', {n});")


def test_the_dry_run_shows_the_last_day_and_notice_and_changes_nothing(w):
    before = w.counts()
    p = w.event(18, TERM, term(45, day(30), day(0)))
    assert p['dry_run'] and not p['blocked'] and p['last_day'] == day(30) and p['terminated_from'] == day(31)
    assert p['notice_days'] == 30 and 'HR-006-SHORT-NOTICE' not in rules(p)
    assert [(r['step_key'], r['role']) for r in p['route']] == [('hr_review', 'hr_partner')]
    assert p['route'][0]['assignee_person_id'] in (pid(7), pid(8))
    assert [i['item'] for i in p['offboarding']][-1] == 'Close the work account and every sign-in'
    assert p['outbox'] == ['provision.account_close', 'payroll.final_pay']
    assert w.counts() == before
    # Ten days' notice is under the 28-day minimum; a last day in the past is flagged.
    assert 'HR-006-SHORT-NOTICE' in rules(w.event(18, TERM, term(45, day(10), day(0))))
    assert 'HR-006-BACKDATED' in rules(w.event(18, TERM, term(45, day(-3), day(-40))))
    assert 'HR-006-NO-NOTICE-DATE' in rules(w.event(18, TERM, term(45, day(30))))
    # The leaver manages people: their reports are named in the warning.
    assert 'HR-006-MANAGER-LEAVES' in rules(w.event(6, TERM, term(18, day(30), day(0))))
    # Not yourself, not someone outside your org, not an unknown reason.
    assert 'own employment' in w.fail(18, TERM, term(18, day(30)))
    assert 'may not terminate' in w.fail(19, TERM, term(45, day(30)))
    assert 'reason_code is one of' in w.fail(18, TERM, term(45, day(30), reason='bored'))
    # An agent may dry run it, not submit it.
    r = w.session(pid(18), f"select hr_event('{TERM}', '{json.dumps(term(45, day(30), day(0)))}'::jsonb, false, null);",
                  agent='claude-test-agent')
    assert r.returncode and 'not by an agent' in r.stderr


def test_approval_ends_the_job_moves_open_tasks_cancels_own_processes_and_queues_ids_only(w):
    # 7 asks for a pay change for 44: it waits on 44's manager, 18. 18 has asked for a pay change for 45 (waiting on 6).
    pay44 = w.event(7, 'request_compensation_change', {'employment_id': emp(44), 'effective_date': day(40), 'component': 'base',
                                                       'pay': {'amount': 50000, 'currency': 'GBP'}, 'reason_code': 'market_adjustment'},
                    dry_run=False)['bp_instance_id']
    t44 = w.task(pay44, 'manager_approval')
    assert w.val(f"select assignee_person_id from bp_task where id = '{t44}'") == pid(18)
    pay45 = w.event(18, 'request_compensation_change', {'employment_id': emp(45), 'effective_date': day(40), 'component': 'base',
                                                        'pay': {'amount': 41000, 'currency': 'GBP'}, 'reason_code': 'market_adjustment'},
                    dry_run=False)['bp_instance_id']
    # 18 leaves in two days. The dry run names the task and who takes it: the manager above team 18, person 6.
    inp = term(18, day(2), day(-40))
    p = w.event(7, TERM, inp)
    assert [(t['task_id'], t['to_person_id']) for t in p['tasks_to_reassign']] == [(t44, pid(6))]
    assert [x['bp_instance_id'] for x in p['processes_to_cancel']] == [pay45]
    inst = w.event(7, TERM, inp, dry_run=False)['bp_instance_id']
    review = w.task(inst, 'hr_review')
    assert w.val(f"select assignee_person_id from bp_task where id = '{review}'") == pid(8)   # not the requester, 7
    assert w.as_(18, f"select inbox_decide('{review}', 'approved', null);").returncode       # nor the leaver
    w.decide(8, review)
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    ev = w.val(f"select id from event_log where bp_instance_id = '{inst}' and event_type = 'worker.terminated'")
    payload = json.loads(w.val(f"select payload from event_log where id = {ev}"))
    assert payload['reason'] == 'resignation' and payload['last_day'] == day(2)
    # Status, job, orgs and pay end on the last day.
    assert w.val(f"select (employment_status_on('{emp(18)}', '{day(3)}')).status") == 'terminated'
    assert w.val(f"select (employment_status_on('{emp(18)}', '{day(2)}')).status") == 'active'
    for t in ('assignment', 'org_assignment', 'compensation'):
        assert w.val(f"""select count(*) from {t} where employment_id = '{emp(18)}' and upper_inf(recorded_during)
                         and (upper_inf(valid_during) or upper(valid_during) > '{day(3)}')""") == '0', t
        assert int(w.val(f"select count(*) from {t} where employment_id = '{emp(18)}' and upper_inf(recorded_during) and event_id = {ev}")) >= 1, t
    # No open task is left with the leaver, and the move is on record.
    assert w.val(f"select count(*) from bp_task where assignee_person_id = '{pid(18)}' and status = 'open'") == '0'
    assert w.val(f"select assignee_person_id || ' ' || normal_assignee_person_id from bp_task where id = '{t44}'") == f'{pid(6)} {pid(18)}'
    assert w.val(f"select from_person_id || ' ' || to_person_id || ' ' || event_id from task_reassignment where bp_task_id = '{t44}'") \
        == f'{pid(18)} {pid(6)} {ev}'
    assert w.decide(6, t44)['ok']
    assert w.val(f"select status from bp_instance where id = '{pay45}'") == 'cancelled'
    # Two outbox rows carrying ids only.
    rows = json.loads(w.val(f"select json_agg(json_build_object('topic', topic, 'payload', payload) order by topic) from outbox where event_id = {ev}"))
    assert [r['topic'] for r in rows] == ['payroll.final_pay', 'provision.account_close']
    assert set(rows[0]['payload']) == {'employment_id', 'last_day', 'event_id'}
    assert set(rows[1]['payload']) == {'employment_id', 'person_id', 'from', 'event_id'}
    w.leaver_event = ev


def test_the_offboarding_checklist_cannot_close_without_the_account_and_the_leaver_cannot_confirm_it(w):
    it = items(w, 7, emp(18))
    assert list(it) == ['handover', 'final_pay', 'exit_conversation', 'equipment_return', 'account']
    assert it['handover']['due_date'] == day(-3) and it['handover']['overdue'] and it['account']['due_date'] == day(3)
    assert it['handover']['owner_name'] and it['account']['owner_role'] == 'hr_admin'
    # Overdue items are listed for HR.
    od = json.loads(w.ok(7, "select coalesce(jsonb_agg(x), '[]') from checklist_overdue() x;"))
    assert any(x['employment_id'] == emp(18) and x['label'].startswith('Hand over') for x in od)
    # The leaver may not confirm the account item (nor any other here); a manager outside the team may not either.
    r = confirm(w, 18, it['account']['item_id'])
    assert r.returncode and 'never by the worker' in r.stderr
    assert confirm(w, 19, it['handover']['item_id']).returncode
    # Nobody writes the tables directly.
    assert w.as_(6, f"update checklist_item set status = 'done' where id = '{it['handover']['item_id']}';").returncode
    for k in ('handover', 'equipment_return'):
        assert confirm(w, 6, it[k]['item_id'], 'done').returncode == 0
    for k in ('final_pay', 'exit_conversation'):
        assert confirm(w, 7, it[k]['item_id']).returncode == 0
    cl = w.val(f"select id from checklist where employment_id = '{emp(18)}' and kind = 'offboarding'")
    assert w.val(f"select status from checklist where id = '{cl}'") == 'open'
    r = w.sql(f"update checklist set status = 'complete', completed_at = now() where id = '{cl}';", check=False)
    assert r.returncode and 'work account is not confirmed' in r.stderr
    assert confirm(w, 9, it['account']['item_id'], 'Directory account disabled').returncode == 0
    assert w.val(f"select status from checklist where id = '{cl}'") == 'complete'
    after = items(w, 7, emp(18))['account']
    assert after['status'] == 'done' and after['confirmed_by_name'] and after['note'] == 'Directory account disabled'
    assert w.val(f"""select count(*) from event_log where event_type = 'checklist.item_confirmed' and subject_id = '{emp(18)}'""") == '5'
    # A confirmed item stays confirmed.
    assert w.sql(f"update checklist_item set status = 'open', confirmed_by = null, confirmed_at = null, confirm_event_id = null where id = '{after['item_id']}';", check=False).returncode


def test_an_approved_hire_gets_an_onboarding_checklist_the_pre_hire_completes_their_own_items(w):
    inp = {'person': {'given': 'Pre', 'family': 'Hire', 'work_email': 'pre.hire@demo.invalid'},
           'position_id': uid('position', 9001), 'hire_date': day(10), 'worker_type': 'employee',
           'pay': {'amount': 45000, 'currency': 'GBP', 'frequency': 'annual'},
           'company_id': uid('org_company', 2), 'cost_center_id': uid('cost_center', 1), 'reason': 'test hire'}
    inst = w.event(7, 'hire', inp, dry_run=False)['bp_instance_id']
    for step in json.loads(w.val(f"select json_agg(step_key) from bp_task where bp_instance_id = '{inst}' and status = 'open'")):
        w.decide(8 if step != 'manager_approval' else int(w.val(
            f"select p.public_id from bp_task t join person p on p.id = t.assignee_person_id where t.id = '{w.task(inst, step)}'")[2:]),
            w.task(inst, step))
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    e_id = w.val(f"select subject_id from bp_instance where id = '{inst}'")
    me = w.val(f"select person_id from employment where id = '{e_id}'")
    w.sql(f"update person set auth_user_id = gen_random_uuid() where id = '{me}';")
    mine = {r['item_key']: r for r in json.loads(w.last(w.session(me, "select coalesce(jsonb_agg(x), '[]') from checklist_view() x;")))}
    assert list(mine) == ['personal_details', 'emergency_contact', 'bank_details', 'equipment', 'account', 'first_week']
    assert mine['personal_details']['may_confirm'] and not mine['account']['may_confirm'] and not mine['equipment']['may_confirm']
    assert mine['personal_details']['due_date'] == day(3)
    # The pre-hire confirms their own items, one at a time, and nothing else.
    r = w.session(me, f"select checklist_item_confirm('{mine['personal_details']['item_id']}', 'All correct');")
    assert r.returncode == 0, r.stderr
    assert w.session(me, f"select checklist_item_confirm('{mine['account']['item_id']}', null);").returncode
    assert w.session(me, f"select checklist_item_confirm('{mine['equipment']['item_id']}', null);").returncode
    # Nobody else's record: another worker's checklist is empty for them, and the tables show only their own rows.
    assert w.last(w.session(me, f"select count(*) from checklist_view('{emp(18)}');")) == '0'
    assert w.last(w.session(me, "select count(*) from checklist;")) == '1'
    assert w.last(w.session(me, "select count(distinct checklist_id) from checklist_item;")) == '1'
    after = {r['item_key']: r for r in json.loads(w.last(w.session(me, "select coalesce(jsonb_agg(x), '[]') from checklist_view() x;")))}
    assert after['personal_details']['status'] == 'done' and after['emergency_contact']['status'] == 'open'


def test_a_load_cannot_confirm_items_write_reassignments_or_record_terminations(w):
    login = f'term_loader_{uuid.uuid4().hex[:8]}'
    w.sql(f"create role {login} login; grant core_hr_loader to {login}; "
          f"grant insert, update on checklist_item, task_reassignment, event_log to {login};")
    try:
        cl = w.val("select id from checklist limit 1")
        task = w.val("select id from bp_task limit 1")
        # Even given table rights, a load login cannot add a confirmed item, a reassignment record, a termination or a
        # checklist event. (SET SESSION AUTHORIZATION: the login's own session, whatever the server's auth method.)
        for q in (f"insert into checklist_item (checklist_id, item_key, label, owner_role, due_date, status, confirmed_by, confirmed_at, confirm_event_id) "
                  f"values ('{cl}', 'forged', 'Forged', 'hr_admin', current_date, 'done', '{pid(9)}', now(), 1)",
                  f"insert into task_reassignment (bp_task_id, from_person_id, to_person_id, reason, event_id) "
                  f"values ('{task}', '{pid(18)}', '{pid(6)}', 'leaver', 1)",
                  f"insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service) "
                  f"values ('worker.terminated', 'employment', '{emp(43)}', current_date, 'load')",
                  f"insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service) "
                  f"values ('checklist.item_confirmed', 'employment', '{emp(43)}', current_date, 'load')"):
            r = w.sql(f"set session authorization {login}; {q};", check=False)
            assert r.returncode and 'a load cannot' in r.stderr, (q, r.stderr)
    finally:
        w.sql(f"revoke all on checklist_item, task_reassignment, event_log from {login}; drop role {login};", check=False)


def test_a_leaver_decides_nothing_and_their_pending_changes_and_delegations_end(w):
    # 18 leaves in two days (approved above). A raise 7 asks for 43 would wait on 18: it moves to 6 at once, on record.
    pay43 = w.event(7, 'request_compensation_change', {'employment_id': emp(43), 'effective_date': day(40), 'component': 'base',
                                                       'pay': {'amount': 40900, 'currency': 'GBP'}, 'reason_code': 'market_adjustment'},
                    dry_run=False)['bp_instance_id']
    t43 = w.task(pay43, 'manager_approval')
    assert w.val(f"select assignee_person_id || ' ' || normal_assignee_person_id from bp_task where id = '{t43}'") == f'{pid(6)} {pid(18)}'
    assert w.val(f"select to_person_id from task_reassignment where bp_task_id = '{t43}'") == pid(6)
    # 18 may delegate only up to the last day.
    r = w.as_(18, f"select inbox_delegate('{pid(47)}', current_date, current_date + 30, null);")
    assert r.returncode and 'must end by then' in r.stderr, r.stdout + r.stderr
    # 6 hands their approvals to 46; 7 asks for a later raise for 46 (it reaches 6 too).
    r = w.as_(6, f"select inbox_delegate('{pid(46)}', current_date - 1, current_date + 30, null);")
    assert r.returncode == 0, r.stderr
    pay46 = w.event(7, 'request_compensation_change', {'employment_id': emp(46), 'effective_date': day(40), 'component': 'base',
                                                       'pay': {'amount': 43000, 'currency': 'GBP'}, 'reason_code': 'market_adjustment'},
                    dry_run=False)['bp_instance_id']
    t46 = w.task(pay46, 'manager_approval')
    # 46 left yesterday. The dry run lists the raise dated after the last day and the delegation that ends.
    inp = term(46, day(-1), day(-30))
    p = w.event(7, TERM, inp)
    assert [x['bp_instance_id'] for x in p['processes_about_to_cancel']] == [pay46]
    assert p['delegations_to_end'] == 1
    inst = w.event(7, TERM, inp, dry_run=False)['bp_instance_id']
    w.decide(8, w.task(inst, 'hr_review'))
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    # The raise about the leaver is cancelled with its open task, and the delegation is revoked, on record.
    assert w.val(f"select status from bp_instance where id = '{pay46}'") == 'cancelled'
    assert w.val(f"select status from bp_task where id = '{t46}'") == 'cancelled'
    assert w.val(f"select count(*) from task_delegation where delegate_person_id = '{pid(46)}' and revoked_at is null") == '0'
    assert w.val(f"select count(*) from event_log where event_type = 'inbox.delegation_revoked' and bp_instance_id = '{inst}'") == '1'
    # Even with a delegation in force, someone who no longer works here cannot decide.
    w.sql(f"update task_delegation set revoked_at = null where delegate_person_id = '{pid(46)}'")
    try:
        # The token 46 held when they left is no longer a session at all (SEC-016, migration 0075) ...
        r = w.as_(46, f"select inbox_decide('{t43}', 'approved', null);")
        assert r.returncode and 'no signed-in person' in w.as_(46, "select count(*) from inbox_my_tasks();").stderr
        # ... and one signed in afresh after the termination still decides nothing.
        claims = json.dumps({'sub': w.val(f"select auth_user_id from person where id = '{pid(46)}'"), 'iat': int(time.time()) + 5})
        fresh = lambda q: w.sql(f"begin; set local role {w.login}; set local request.jwt.claims = '{claims}';\n{q}\ncommit;", check=False)
        r = fresh(f"select inbox_decide('{t43}', 'approved', null);")
        assert r.returncode, r.stdout
        assert w.last(fresh("select count(*) from inbox_my_tasks();")) == '0'
        assert w.val(f"select (inbox_access('{t43}', '{pid(46)}')).allowed") == 'f'
    finally:
        w.sql(f"update task_delegation set revoked_at = now() where delegate_person_id = '{pid(46)}'")
    assert w.val(f"select status from bp_task where id = '{t43}'") == 'open'
    w.decide(6, t43, 'denied')


def test_a_task_is_reassigned_only_to_someone_the_process_allows(w):
    # 7 asks for a big raise for 47: 18 approves as manager, and the pay review goes to an HR partner.
    pay = w.event(7, 'request_compensation_change', {'employment_id': emp(47), 'effective_date': day(40), 'component': 'base',
                                                     'pay': {'amount': 60000, 'currency': 'GBP'}, 'reason_code': 'market_adjustment',
                                                     'reason': 'test'}, dry_run=False)['bp_instance_id']
    mgr = w.task(pay, 'manager_approval')
    review = w.task(pay, 'pay_review')
    refusal = lambda n: w.val(f"select hr_task_take_refusal('{review}', '{pid(n)}')")
    # The manager step went to 6 (18 is leaving). Holding it, or having decided it, rules 6 out of the pay review.
    assert w.val(f"select assignee_person_id from bp_task where id = '{mgr}'") == pid(6)
    assert refusal(6) == 'holds or decided another step of the process'
    w.decide(6, mgr)
    assert refusal(6) == 'holds or decided another step of the process'
    assert refusal(7) == 'the requester or the person it is about'
    assert refusal(47) == 'the requester or the person it is about'
    assert refusal(46) == 'not working here today'
    assert refusal(9) == ''
    assert w.val(f"select assignee_person_id from bp_task where id = '{review}'") == pid(8)
    w.decide(8, review, 'denied')


def test_checklists_and_reassignments_are_seen_only_by_their_people(w):
    # 18's offboarding checklist and the task moved from 18: an HR partner and 6 (the manager above, who took the task)
    # see them; 19, a manager elsewhere, sees nothing in the tables or through the functions; the signed-in nobody too.
    q = (f"select (select count(*) from checklist where employment_id = '{emp(18)}') || ' ' || "
         f"(select count(*) from checklist_item i join checklist c on c.id = i.checklist_id where c.employment_id = '{emp(18)}') || ' ' || "
         f"(select count(*) from task_reassignment where from_person_id = '{pid(18)}') || ' ' || "
         f"(select count(*) from checklist_view('{emp(18)}'));")
    moved = w.val(f"select count(*) from task_reassignment where from_person_id = '{pid(18)}'")
    assert int(moved) >= 1
    assert w.ok(7, q) == f'1 5 {moved} 5'
    assert w.ok(6, q).startswith(f'1 5 {moved}')
    assert w.ok(19, q) == '0 0 0 0'
    assert w.ok(19, "select count(*) from checklist_overdue();") == '0'
    r = w.sql(f"begin; set local role {w.login}; set local request.jwt.claims = '{{\"sub\": \"{uuid.uuid4()}\"}}'; "
              f"select (select count(*) from checklist) + (select count(*) from checklist_item) + (select count(*) from task_reassignment); rollback;")
    assert r.stdout.strip() == '0'


def test_a_leavers_merit_line_is_dropped_and_the_cycle_goes_on(w):
    # 6 opens a merit cycle over team 18 with a raise for 45; 45 then leaves before the cycle takes effect.
    cycle = w.ok(6, f"select merit_cycle_open('{uid('sup', 18)}', '{day(60)}');")
    assert w.as_(6, f"select merit_line_set('{cycle}', '{emp(45)}', 45000);").returncode == 0
    assert w.as_(6, f"select merit_line_set('{cycle}', '{emp(44)}', 52000);").returncode == 0
    inp = term(45, day(10), day(-20))
    p = w.event(7, TERM, inp)
    assert [x['cycle_id'] for x in p['merit_lines_to_drop']] == [cycle]
    inst = w.event(7, TERM, inp, dry_run=False)['bp_instance_id']
    w.decide(8, w.task(inst, 'hr_review'))
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    assert w.val(f"select coalesce(proposed_amount::text, 'none') from merit_line where cycle_id = '{cycle}' and employment_id = '{emp(45)}'") == 'none'
    assert w.val(f"select proposed_amount from merit_line where cycle_id = '{cycle}' and employment_id = '{emp(44)}'") == '52000.00'
    assert w.val(f"select status from merit_cycle where id = '{cycle}'") == 'open'


def test_a_moved_task_never_gives_one_person_two_steps(w):
    # 20 leaves in 30 days. 2 asks for a big raise for 57: the manager step is routed to 20 and the pay review to an HR
    # partner. The move runs at commit, once both steps exist, so the manager step never goes to whoever holds the pay
    # review, even when that person is the manager above team 20.
    inst = w.event(7, TERM, term(20, day(30), day(-10)), dry_run=False)['bp_instance_id']
    w.decide(8, w.task(inst, 'hr_review'))
    pay = w.event(2, 'request_compensation_change', {'employment_id': emp(57), 'effective_date': day(40), 'component': 'base',
                                                     'pay': {'amount': 95000, 'currency': 'GBP'}, 'reason_code': 'market_adjustment',
                                                     'reason': 'test'}, dry_run=False)['bp_instance_id']
    mgr, review = w.task(pay, 'manager_approval'), w.task(pay, 'pay_review')
    who = lambda t: w.val(f"select coalesce(assignee_person_id::text, '') from bp_task where id = '{t}'")
    assert who(review) == pid(7) and who(mgr) != pid(7)   # 7 is also the manager above team 20
    assert w.val(f"select normal_assignee_person_id from bp_task where id = '{mgr}'") == pid(20)
    # The backstop at decision time: even if both steps reach one person, they approve only one of them.
    w.sql(f"update bp_task set assignee_person_id = '{who(review)}' where id = '{mgr}'")
    holder = [n for n in range(1, 60) if pid(n) == who(review)][0]
    w.decide(holder, mgr)
    r = w.as_(holder, f"select inbox_decide('{review}', 'approved', null);")
    assert r.returncode and 'a second person must decide' in r.stderr, r.stdout + r.stderr
    assert w.val(f"select status from bp_instance where id = '{pay}'") == 'in_progress'
    w.decide(holder, review, 'denied')


def test_a_leavers_own_to_do_stays_with_them_and_a_task_nobody_may_take_is_recorded(w):
    # 19 leaves in three days, then asks for a raise for 51. 19's manager sends it back: the to-do to resubmit is 19's
    # own and stays with 19, not with the manager deciding the request.
    inst = w.event(7, TERM, term(19, day(3), day(-30)), dry_run=False)['bp_instance_id']
    w.decide(8, w.task(inst, 'hr_review'))
    pay = w.event(19, 'request_compensation_change', {'employment_id': emp(51), 'effective_date': day(40), 'component': 'base',
                                                      'pay': {'amount': 41000, 'currency': 'GBP'}, 'reason_code': 'market_adjustment'},
                  dry_run=False)['bp_instance_id']
    mgr = w.task(pay, 'manager_approval')
    decider = w.val(f"select assignee_person_id from bp_task where id = '{mgr}'")
    n = [k for k in range(1, 60) if pid(k) == decider][0]
    back = json.loads(w.ok(n, f"select inbox_decide('{mgr}', 'sent_back', 'fix it');"))
    todo = back['resubmit_task_id']
    assert w.val(f"select assignee_person_id from bp_task where id = '{todo}'") == pid(19)
    assert w.val(f"select count(*) from task_reassignment where bp_task_id = '{todo}'") == '0'
    # A task reaching a leaver that nobody the process allows can take stays with them, and the record says so. Here
    # it is a payroll step (nobody holds the role) and the HR owner is, for the test, the leaver.
    owner = w.val("select value from approval_setting where key = 'hr_owner_public_id'")
    w.sql(f"""update approval_setting set value = (select public_id from person where id = '{pid(19)}') where key = 'hr_owner_public_id';
              insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id, status, summary, owning_role)
              values ('{pay}', 'payroll_check', 'approval', '{pid(19)}', 'open', 'test', 'payroll_admin');
              update approval_setting set value = '{owner}' where key = 'hr_owner_public_id';""")
    t = w.val(f"select id from bp_task where bp_instance_id = '{pay}' and step_key = 'payroll_check'")
    assert w.val(f"select assignee_person_id from bp_task where id = '{t}'") == pid(19)
    assert w.val(f"select reason || ' ' || coalesce(to_person_id::text, 'nobody') from task_reassignment where bp_task_id = '{t}'") \
        == 'leaver_no_owner nobody'
