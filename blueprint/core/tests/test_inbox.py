"""HR-003 (migration 0020): one approvals inbox over bp_task, with dated delegation.

Seed people: person n has id md5('person:'||n). People 42-48 report to person 18; person 18 reports to person 6.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_inbox.py -q
"""
import hashlib, json, os, uuid
import pytest

from test_server_set_audit import CORE, W, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def pid(n):
    return str(uuid.UUID(hashlib.md5(f'person:{n}'.encode()).hexdigest()))


def emp(n):
    return str(uuid.UUID(hashlib.md5(f'employment:{n}'.encode()).hexdigest()))


class Inbox(W):
    def as_(self, n, q, agent=None):
        return self.session(pid(n), q, agent=agent, extra=f"select set_config('app.person_id', '{pid(n)}', true);")

    def ok(self, n, q, agent=None):
        return self.last(self.as_(n, q, agent))

    def tasks(self, n):
        r = self.as_(n, "select coalesce(jsonb_agg(t), '[]') from inbox_my_tasks() t;")
        return json.loads(self.last(r))

    def leave(self, n, start, end):
        out = self.ok(n, f"select leave_submit('ANNUAL', '{start}', '{end}', null, '{uuid.uuid4()}');")
        return json.loads(out)

    def test_process(self, initiator, subject_emp, assignee, context=None, summary='Change cost centre'):
        """A non-HR process: starts as its initiator; the area's server code (an owner session) posts its task."""
        ctx = f"'{json.dumps(context)}'::jsonb" if context else 'null'
        inst = self.ok(initiator, f"select inbox_start('test_process', 'employment', '{subject_emp}');")
        return self.val(f"""select inbox_post_task('{inst}', 'finance_check', 'approval', '{summary}', '{assignee}',
         'finance_partner', '[{{"field": "cost_centre", "before": "CC-100", "after": "CC-200"}}]'::jsonb, {ctx},
         'finance_partner', 'finance_partner');""")


@pytest.fixture(scope='module')
def w():
    name = f'core_inbox_{uuid.uuid4().hex[:10]}'
    login = f'inbox_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Inbox(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into bp_definition (bp_type, version, active, input_schema, steps)
          values ('test_process', 1, true, '{{}}', '[{{"key": "finance_check", "type": "approval", "role": "finance_partner"}}]');""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def test_hr_and_other_area_tasks_share_one_inbox_with_summary_diff_and_context(w):
    lv = w.leave(42, '2027-03-01', '2027-03-03')
    panel = {'label': 'Budget', 'figures': [{'label': 'Remaining', 'value': '12,400'}], 'result': 'Within budget'}
    task = w.test_process(43, emp(43), pid(18), context=panel)
    mine = {t['task_id']: t for t in w.tasks(18)}
    assert lv['bp_task_id'] in mine and task in mine
    assert '2027-03-01' in mine[lv['bp_task_id']]['summary'] and mine[lv['bp_task_id']]['diff']
    t = mine[task]
    assert t['summary'] == 'Change cost centre' and t['diff'][0]['after'] == 'CC-200'
    assert t['context'] == panel                       # unchanged: the inbox computes none of it
    assert t['decided_so_far'] == [] and t['bp_type'] == 'test_process'
    # Nobody else sees them.
    assert lv['bp_task_id'] not in {x['task_id'] for x in w.tasks(19)}


def test_each_decision_writes_an_event_and_moves_the_process(w):
    for decision, process_after in [('approved', 'approved'), ('denied', 'denied'), ('sent_back', 'in_progress')]:
        task = w.test_process(44, emp(44), pid(18))
        out = json.loads(w.ok(18, f"select inbox_decide('{task}', '{decision}', 'checked');"))
        assert out['process_status'] == process_after
        ev = json.loads(w.val(f"select row_to_json(e) from event_log e where id = {out['event_id']}"))
        assert ev['event_type'] == 'bp_task.decided' and ev['actor_person_id'] == pid(18)
        p = ev['payload']
        assert (p['decision'], p['decided_by'], p['owning_role'], p['waiting_on']) == \
               (decision, pid(18), 'finance_partner', 'finance_partner')
        if decision == 'sent_back':
            back = {t['task_id']: t for t in w.tasks(44)}
            assert out['resubmit_task_id'] in back and back[out['resubmit_task_id']]['waiting_on'] == 'employee'
            inst = w.val(f"select bp_instance_id from bp_task where id = '{task}'")
            waits = w.val(f"select string_agg(waiting_on || ':' || steps, ',' order by waiting_on) from inbox_waiting_time('{inst}')")
            assert waits == 'employee:1,finance_partner:1'


def test_leave_approved_from_the_inbox_updates_the_leave(w):
    lv = w.leave(45, '2027-04-05', '2027-04-06')
    w.ok(18, f"select inbox_decide('{lv['bp_task_id']}', 'approved');")
    assert w.val(f"select status from leave_request where bp_task_id = '{lv['bp_task_id']}'") == 'approved'
    assert w.val(f"select count(*) from leave_ledger where bp_task_id = '{lv['bp_task_id']}'") == '1'
    assert w.val(f"select i.status from bp_instance i join bp_task t on t.bp_instance_id = i.id where t.id = '{lv['bp_task_id']}'") == 'completed'


def test_delegation_only_inside_its_dates_and_recorded_on_behalf(w):
    task = w.test_process(46, emp(46), pid(18))
    # A future delegation: person 19 sees nothing yet.
    w.ok(18, f"select inbox_delegate('{pid(19)}', current_date + 10, current_date + 20);")
    assert task not in {t['task_id'] for t in w.tasks(19)}
    r = w.as_(19, f"select inbox_decide('{task}', 'approved');")
    assert r.returncode and 'no open task' in r.stderr
    # Today's delegation: person 19 sees and decides it, on behalf of 18.
    d = w.ok(18, f"select inbox_delegate('{pid(19)}', current_date, current_date + 3);")
    seen = {t['task_id']: t for t in w.tasks(19)}
    assert task in seen and seen[task]['on_behalf_of'] == pid(18)
    out = json.loads(w.ok(19, f"select inbox_decide('{task}', 'approved');"))
    assert (out['decided_by'], out['on_behalf_of']) == (pid(19), pid(18))
    assert w.val(f"select decided_by || '|' || on_behalf_of_person_id || '|' || delegation_id from bp_task where id = '{task}'") \
        == f'{pid(19)}|{pid(18)}|{d}'
    # Revoked: gone again.
    task2 = w.test_process(47, emp(47), pid(18))
    w.ok(18, f"select inbox_revoke_delegation({d});")
    assert task2 not in {t['task_id'] for t in w.tasks(19)}


def test_nobody_decides_their_own_request(w):
    # Posted to the initiator: goes to the HR-026 fallback (the initiator's manager), never to nobody.
    task = w.val(f"""with i as (insert into bp_instance (bp_type, bp_version, subject_type, subject_id, initiator_person_id, input)
                            values ('test_process', 1, 'employment', '{emp(48)}', '{pid(18)}', '{{}}') returning id)
      select inbox_post_task(i.id, 'check', 'approval', 'By 18', '{pid(18)}') from i""")
    assert w.val(f"select assignee_person_id || '|' || fallback_reason from bp_task where id = '{task}'") \
        == f'{pid(6)}|manager_is_initiator'
    # Posted to the subject (person 6 starts a change about person 18 and addresses it to 18): someone else gets it.
    task = w.val(f"""with i as (insert into bp_instance (bp_type, bp_version, subject_type, subject_id, initiator_person_id, input)
                            values ('test_process', 1, 'employment', '{emp(18)}', '{pid(6)}', '{{}}') returning id)
      select inbox_post_task(i.id, 'check', 'approval', 'About 18', '{pid(18)}') from i""")
    got = w.val(f"select assignee_person_id || '|' || normal_assignee_person_id from bp_task where id = '{task}'").split('|')
    assert got[0] not in (pid(6), pid(18), '') and got[1] == pid(18)
    # A delegation that would hand someone their own waiting request is refused.
    lv = w.leave(48, '2027-05-03', '2027-05-04')
    r = w.as_(18, f"select inbox_delegate('{pid(48)}', current_date, current_date + 2);")
    assert r.returncode and 'cannot be your delegate' in r.stderr
    # A delegate who later files a request still cannot decide it.
    w.ok(18, f"select inbox_delegate('{pid(45)}', current_date, current_date + 2);")
    own = w.leave(45, '2027-06-01', '2027-06-01')
    assert own['bp_task_id'] not in {t['task_id'] for t in w.tasks(45)}
    r = w.as_(45, f"select inbox_decide('{own['bp_task_id']}', 'approved');")
    assert r.returncode and 'no open task' in r.stderr
    assert lv['bp_task_id'] in {t['task_id'] for t in w.tasks(18)}


def test_an_agent_lists_but_never_decides_or_delegates(w):
    task = w.test_process(42, emp(42), pid(18))
    r = w.as_(18, "select count(*) from inbox_my_tasks();", agent='helper')
    assert r.returncode == 0
    r = w.as_(18, f"select inbox_decide('{task}', 'approved');", agent='helper')
    assert r.returncode and 'agent' in r.stderr
    r = w.as_(18, f"select inbox_delegate('{pid(19)}', current_date, current_date + 1);", agent='helper')
    assert r.returncode and 'not an agent' in r.stderr


def test_a_context_panel_must_have_label_figures_and_result(w):
    inst = w.ok(43, f"select inbox_start('test_process', 'employment', '{emp(43)}');")
    r = w.sql(f"""select inbox_post_task('{inst}', 'x', 'approval', 'x', '{pid(18)}', null, null, '{{"label": "only"}}'::jsonb);""", check=False)
    assert r.returncode and 'bp_task_context_check' in r.stderr


def test_a_send_back_comes_back_to_the_approver_and_todos_never_approve(w):
    task = w.test_process(42, emp(42), pid(18))
    out = json.loads(w.ok(18, f"select inbox_decide('{task}', 'sent_back', 'fix the date');"))
    done = json.loads(w.ok(42, f"select inbox_decide('{out['resubmit_task_id']}', 'done');"))
    assert done['process_status'] == 'in_progress'           # not approved by finishing a to-do
    again = [t for t in w.tasks(18) if t['step_key'] == 'finance_check' and t['bp_instance_id'] ==
             w.val(f"select bp_instance_id from bp_task where id = '{task}'")]
    assert len(again) == 1
    assert json.loads(w.ok(18, f"select inbox_decide('{again[0]['task_id']}', 'approved');"))['process_status'] == 'approved'


def test_core_decide_task_keeps_the_same_rules(w):
    # The initiator cannot decide a review of their own process through the older function either.
    task = w.val(f"""with i as (insert into bp_instance (bp_type, bp_version, subject_type, subject_id, initiator_person_id, input)
                            values ('test_process', 1, 'employment', '{emp(43)}', '{pid(18)}', '{{}}') returning id)
      insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id) select id, 'r', 'review', '{pid(18)}' from i
      returning id""")
    r = w.as_(18, f"select core_decide_task('{task}', 'approved');")
    assert r.returncode and 'your own request' in r.stderr


def test_bad_diff_or_figures_entries_are_refused(w):
    for diff, ctx in [("'[null]'", 'null'), ('null', """'{"label": "x", "figures": [null], "result": "y"}'""")]:
        inst = w.ok(43, f"select inbox_start('test_process', 'employment', '{emp(43)}');")
        r = w.sql(f"select inbox_post_task('{inst}', 'x', 'approval', 'x', '{pid(18)}', null, {diff}::jsonb, {ctx}::jsonb);", check=False)
        assert r.returncode and ('bp_task_diff_check' in r.stderr or 'bp_task_context_check' in r.stderr), r.stderr


def test_steps_follow_the_definition_in_turn(w):
    w.sql("""insert into bp_definition (bp_type, version, active, input_schema, steps) values ('two_step', 1, true, '{}',
      '[{"key": "manager", "type": "approval"}, {"key": "finance", "type": "approval"}]')""")
    inst = w.ok(42, f"select inbox_start('two_step', 'employment', '{emp(42)}');")
    t1 = w.ok(42, f"select inbox_post_task('{inst}', 'manager', 'approval', 'First', '{pid(18)}');")
    assert json.loads(w.ok(18, f"select inbox_decide('{t1}', 'approved');"))['process_status'] == 'in_progress'
    t2 = w.val(f"select inbox_post_task('{inst}', 'finance', 'approval', 'Second', '{pid(19)}');")
    assert json.loads(w.ok(19, f"select inbox_decide('{t2}', 'approved');"))['process_status'] == 'approved'


def test_the_older_decide_function_moves_the_process_too(w):
    task = w.test_process(47, emp(47), pid(18))
    w.ok(18, f"select core_decide_task('{task}', 'approved');")
    assert w.val(f"select i.status from bp_instance i join bp_task t on t.bp_instance_id = i.id where t.id = '{task}'") == 'approved'
    assert w.val(f"select payload ->> 'owning_role' from event_log where event_type = 'bp_task.decided' and subject_id = '{task}'") == 'finance_partner'


def test_the_initiator_cannot_choose_who_approves(w):
    # 42 asks for their peer 43; the manager step goes to their manager (18) whatever they pass.
    inst = w.ok(42, f"select inbox_start('two_step', 'employment', '{emp(42)}');")
    t = w.ok(42, f"select inbox_post_task('{inst}', 'manager', 'approval', 'Grade G3 to G7', '{pid(43)}', null, null, null, 'system', 'nobody');")
    row = w.val(f"select assignee_person_id || '|' || owning_role || '|' || waiting_on from bp_task where id = '{t}'")
    assert row == f"{pid(18)}|manager|approver"
    # A role step is the area's to post; a to-do goes to the requester; a step the definition does not list is refused.
    w.sql("""insert into bp_definition (bp_type, version, active, input_schema, steps) values ('role_step', 1, true, '{}',
      '[{"key": "fin", "type": "approval", "role": "finance_partner"}, {"key": "fix", "type": "todo"}]')""")
    inst = w.ok(42, f"select inbox_start('role_step', 'employment', '{emp(42)}');")
    r = w.as_(42, f"select inbox_post_task('{inst}', 'fin', 'approval', 'x', '{pid(43)}');")
    assert r.returncode and 'posted by the area' in r.stderr
    t = w.ok(42, f"select inbox_post_task('{inst}', 'fix', 'todo', 'x', '{pid(43)}');")
    assert w.val(f"select assignee_person_id from bp_task where id = '{t}'") == pid(42)
    for key, typ in [('other', 'approval'), ('fix', 'approval'), ('fin:resubmit', 'todo')]:
        r = w.as_(42, f"select inbox_post_task('{inst}', '{key}', '{typ}', 'x', '{pid(43)}');")
        assert r.returncode and 'is not a' in r.stderr


def test_a_privileged_connection_with_a_token_is_not_the_owner(w):
    inst = w.ok(42, f"select inbox_start('two_step', 'employment', '{emp(42)}');")
    auth = w.val(f"select auth_user_id from person where id = '{pid(50)}'")
    r = w.sql(f"""begin; set local request.jwt.claims = '{{"sub": "{auth}"}}';
      select inbox_post_task('{inst}', 'manager', 'approval', 'x', '{pid(50)}'); commit;""", check=False)
    assert r.returncode and 'only the process' in r.stderr


def test_inbox_start_refuses_untraceable_subjects_and_leave(w):
    for args in [f"'two_step', 'emp', '{emp(42)}'", f"'two_step', 'employment', null", "'leave_request'"]:
        r = w.as_(42, f"select inbox_start({args});")
        assert r.returncode and 'inbox_start' in r.stderr


def test_delegation_is_to_a_current_employee_for_at_most_a_year(w):
    for args in [f"gen_random_uuid(), current_date, current_date + 1", f"'{pid(19)}', current_date, current_date + 400",
                 f"'{pid(19)}', current_date + 800, current_date + 801"]:
        r = w.as_(18, f"select inbox_delegate({args});")
        assert r.returncode and 'inbox_delegate' in r.stderr


def test_requesters_post_only_manager_approvals_and_their_own_todos(w):
    w.sql("""insert into bp_definition (bp_type, version, active, input_schema, steps) values ('sys_step', 1, true, '{}',
      '[{"key": "commit", "type": "system"}, {"key": "hr_fix", "type": "todo", "role": "hr_partner"}]')""")
    inst = w.ok(42, f"select inbox_start('sys_step', 'employment', '{emp(42)}');")
    for key, typ in [('commit', 'system'), ('hr_fix', 'todo')]:
        r = w.as_(42, f"select inbox_post_task('{inst}', '{key}', '{typ}', 'x', '{pid(42)}');")
        assert r.returncode and 'posted by the area' in r.stderr, r.stderr


def test_processes_start_only_through_inbox_start(w):
    r = w.as_(42, f"""insert into bp_instance (bp_type, bp_version, subject_type, subject_id, input)
      values ('two_step', 1, 'banana', '{emp(100)}', '{{}}');""")
    assert r.returncode and 'row-level security' in r.stderr
    # A person subject needs the same access as their employment.
    r = w.as_(42, f"select inbox_start('two_step', 'person', '{pid(100)}');")
    assert r.returncode and 'no access' in r.stderr


def test_the_approver_sees_that_the_requester_wrote_it_and_the_real_input(w):
    inst = w.ok(42, f"""select inbox_start('two_step', 'employment', '{emp(42)}', '{{"salary": 999999}}');""")
    t = w.ok(42, f"select inbox_post_task('{inst}', 'manager', 'approval', 'Update desk number', null);")
    seen = {x['task_id']: x for x in w.tasks(18)}[t]
    assert seen['requester_written'] is True and seen['input'] == {'salary': 999999}
    area = w.test_process(43, emp(43), pid(18))
    seen = {x['task_id']: x for x in w.tasks(18)}[area]
    assert seen['requester_written'] is False and seen['input'] is None


def test_a_resubmitted_task_still_says_the_requester_wrote_it(w):
    inst = w.ok(42, f"""select inbox_start('two_step', 'employment', '{emp(42)}', '{{"salary": 999999}}');""")
    t = w.ok(42, f"select inbox_post_task('{inst}', 'manager', 'approval', 'Update desk number', null);")
    back = json.loads(w.ok(18, f"select inbox_decide('{t}', 'sent_back');"))
    w.ok(42, f"select inbox_decide('{back['resubmit_task_id']}', 'done');")
    again = [x for x in w.tasks(18) if x['bp_instance_id'] == inst]
    assert len(again) == 1 and again[0]['requester_written'] is True and again[0]['input'] == {'salary': 999999}
    # The leave requester cannot add tasks to their own leave process.
    lv = w.leave(47, '2027-05-03', '2027-05-04')
    li = w.val(f"select bp_instance_id from bp_task where id = '{lv['bp_task_id']}'")
    r = w.as_(47, f"select inbox_post_task('{li}', 'manager_approval', 'approval', 'x', null);")
    assert r.returncode and 'leave posts its own task' in r.stderr
