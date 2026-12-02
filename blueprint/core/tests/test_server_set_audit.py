"""SEC-028 conformance: the actor, the agent marker and the timestamps are set by the database from the session,
an agent cannot decide an approval, every decided step names a person or a rule, and core_app cannot change
process definitions.

Each attempt below is made twice where it matters: directly as core_app (refused by grants), and through a
security definer function that passes false values on purpose (the stamp triggers overwrite them, because they
read the session from the token claims, not from current_user).
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_server_set_audit.py -q
"""
import json, os, subprocess, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
AGENT = 'conformance-agent'
YESTERDAY = "now() - interval '1 day'"


def run(*cmd, check=True, stdin=None):
    r = subprocess.run(list(cmd), capture_output=True, text=True, input=stdin)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


class W:
    def __init__(self, name, login):
        self.name, self.login = name, login

    def sql(self, q, check=True):
        return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-', check=check, stdin=q)

    def val(self, q):
        return self.sql(q).stdout.strip()

    def session(self, person, q, agent=None, extra=''):
        """Run q in one transaction signed in as person (and as agent for them); returns the CompletedProcess."""
        auth = self.val(f"select auth_user_id from person where id = '{person}'")
        claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
        return self.sql(f"""begin; set local role {self.login}; set local request.jwt.claims = '{claims}'; {extra}
{q}
commit;""", check=False)

    def last(self, r):
        assert r.returncode == 0, r.stderr
        return r.stdout.strip().splitlines()[-1]


@pytest.fixture(scope='module')
def w():
    name = f'core_sec028_{uuid.uuid4().hex[:10]}'
    login = f'core_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = W(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          -- A writer that lies on purpose: a security definer function (like an area's process function) that passes
          -- another person, no agent and yesterday's time. The stamps must still record the truth.
          create function liar_event(p_actor uuid) returns bigint language sql security definer as $$
            insert into event_log (event_type, subject_type, actor_person_id, via_agent, recorded_at)
            values ('liar.test', 'person', p_actor, null, now() - interval '1 day') returning id $$;
          create function liar_instance(p_actor uuid) returns uuid language sql security definer as $$
            insert into bp_instance (bp_type, bp_version, initiator_person_id, via_agent, input, created_at)
            select bp_type, version, p_actor, null, '{{}}', now() - interval '1 day' from bp_definition limit 1 returning id $$;
          create function liar_decide(p_task uuid, p_actor uuid) returns void language sql security definer as $$
            update bp_task set status = 'approved', decided_by = p_actor, via_agent = null,
                               decided_at = now() - interval '1 day' where id = p_task $$;
          create function liar_assignment(p_emp uuid, p_event bigint) returns bigint language sql security definer as $$
            insert into assignment (employment_id, valid_during, recorded_during, event_id)
            values (p_emp, daterange('2000-01-01', '2000-02-01'), tstzrange(now() - interval '1 day', null), p_event) returning id $$;
          create function liar_close(p_id bigint) returns void language sql security definer as $$
            update assignment set recorded_during = tstzrange(lower(recorded_during), lower(recorded_during) + interval '1 microsecond')
             where id = p_id $$;
          create function liar_edit(p_id bigint) returns void language sql security definer as $$
            update assignment set fte = 0.5 where id = p_id $$;
          grant execute on function liar_event(uuid), liar_instance(uuid), liar_decide(uuid, uuid),
            liar_assignment(uuid, bigint), liar_close(bigint), liar_edit(bigint) to {login};""")
        people = w.val("select string_agg(id::text, ' ' order by public_id) from person").split()
        w.me, w.other = people[0], people[1]
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


# --- event_log -------------------------------------------------------------------------------------------------

def test_core_app_has_no_direct_insert_on_event_log(w):
    r = w.session(w.me, f"""insert into event_log (event_type, subject_type, actor_person_id)
      values ('x', 'person', '{w.me}');""")
    assert r.returncode != 0 and 'permission denied for table event_log' in r.stderr


def test_append_event_records_the_session(w):
    row = w.last(w.session(w.me, """select set_config('t.id', core_append_event('note.added', 'person', null)::text, true);
        select actor_person_id || '|' || coalesce(via_agent, '-') || '|' ||
        (recorded_at = now())::text from event_log where id = current_setting('t.id')::bigint;"""))
    assert row == f'{w.me}|-|true'
    row = w.last(w.session(w.me, """select set_config('t.id', core_append_event('note.added', 'person', null)::text, true);
        select actor_person_id || '|' || via_agent from event_log where id = current_setting('t.id')::bigint;""", agent=AGENT))
    assert row == f'{w.me}|{AGENT}'


def test_a_lying_writer_cannot_set_actor_agent_or_time(w):
    # Another person, back-dated a day, via_agent left null from an agent session: all three are overwritten.
    row = w.last(w.session(w.me, f"""select set_config('t.id', liar_event('{w.other}')::text, true);
        select actor_person_id || '|' || coalesce(via_agent, '-') || '|' ||
        (recorded_at = now())::text || '|' || coalesce(actor_service, '-') from event_log where id = current_setting('t.id')::bigint;""", agent=AGENT))
    assert row == f'{w.me}|{AGENT}|true|-'


def test_the_old_app_setting_no_longer_names_an_agent(w):
    # app.via_agent could be set by any session; only the token claim counts now.
    row = w.last(w.session(w.me, """select set_config('t.id', core_append_event('note.added', 'person', null)::text, true);
        select coalesce(via_agent, '-') from event_log where id = current_setting('t.id')::bigint;""",
                           extra=f"set local app.via_agent = '{AGENT}';"))
    assert row == '-'


def test_owner_sessions_without_a_token_are_unchanged(w):
    # migrate.sh, seed.sh and loads run as the owner with no claims; FIN-023 gives loads their own role.
    row = w.val(f"""insert into event_log (event_type, subject_type, actor_service, recorded_at)
      values ('load.test', 'person', 'load', '2020-01-01') returning recorded_at::date""")
    assert row == '2020-01-01'


# --- bp_instance -----------------------------------------------------------------------------------------------

def test_a_process_is_started_by_the_session(w):
    row = w.last(w.session(w.me, f"""select set_config('t.id', liar_instance('{w.other}')::text, true);
        select initiator_person_id || '|' || via_agent || '|' || (created_at = now())::text from bp_instance where id = current_setting('t.id')::uuid;""", agent=AGENT))
    assert row == f'{w.me}|{AGENT}|true'


# --- bp_task ---------------------------------------------------------------------------------------------------

def new_task(w, assignee, step_type='approval'):
    inst = w.val(f"""insert into bp_instance (bp_type, bp_version, initiator_person_id, input)
      select bp_type, version, '{w.other}', '{{}}' from bp_definition limit 1 returning id""")
    return w.val(f"""insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id)
      values ('{inst}', 'approve', '{step_type}', '{assignee}') returning id""")


def test_core_app_has_no_direct_update_on_bp_task(w):
    task = new_task(w, w.me)
    r = w.session(w.me, f"update bp_task set status = 'approved' where id = '{task}';")
    assert r.returncode != 0 and 'permission denied for table bp_task' in r.stderr


@pytest.mark.parametrize('step_type', ['approval', 'review'])
def test_an_agent_cannot_decide_its_own_draft(w, step_type):
    task = new_task(w, w.me, step_type)
    r = w.session(w.me, f"select core_decide_task('{task}', 'approved');", agent=AGENT)
    assert r.returncode != 0 and 'agent session cannot decide' in r.stderr
    # Not through a definer function that clears via_agent either.
    r = w.session(w.me, f"select liar_decide('{task}', '{w.me}');", agent=AGENT)
    assert r.returncode != 0 and 'agent session cannot decide' in r.stderr
    assert w.val(f"select status from bp_task where id = '{task}'") == 'open'


def test_the_person_decides_and_the_decision_is_recorded(w):
    task = new_task(w, w.me)
    w.last(w.session(w.me, f"select core_decide_task('{task}', 'approved', 'fine');"))
    row = w.val(f"""select status || '|' || decided_by || '|' || coalesce(via_agent, '-') || '|' || (decided_at is not null)::text
      from bp_task where id = '{task}'""")
    assert row == f'approved|{w.me}|-|true'
    assert w.val(f"""select actor_person_id from event_log
      where event_type = 'bp_task.decided' and subject_id = '{task}'""") == w.me


def test_a_lying_decider_is_recorded_as_the_session(w):
    task = new_task(w, w.me)
    r = w.session(w.me, f"select liar_decide('{task}', '{w.other}');")
    assert r.returncode == 0, r.stderr
    assert w.val(f"select decided_by || '|' || (decided_at > now() - interval '1 hour')::text from bp_task where id = '{task}'") \
        == f'{w.me}|true'


def test_only_the_assignee_decides(w):
    task = new_task(w, w.me)
    r = w.session(w.other, f"select core_decide_task('{task}', 'approved');")
    assert r.returncode != 0 and 'assigned to you' in r.stderr


def test_a_decided_approval_with_an_agent_is_rejected_by_the_table(w):
    # Even the owner, with no session, cannot store an agent-decided approval.
    inst = w.val("select bp_instance_id from bp_task limit 1")
    err = w.sql(f"""insert into bp_task (bp_instance_id, step_key, step_type, status, decided_by, via_agent)
      values ('{inst}', 'x', 'approval', 'approved', '{w.me}', '{AGENT}');""", check=False).stderr
    assert 'bp_task_no_agent_decision' in err


def test_a_decided_step_names_a_person_or_a_rule(w):
    inst = w.val("select bp_instance_id from bp_task limit 1")
    err = w.sql(f"""insert into bp_task (bp_instance_id, step_key, step_type, status)
      values ('{inst}', 'x', 'system', 'approved');""", check=False).stderr
    assert 'bp_task_decided_by_person_or_rule' in err
    err = w.sql(f"""insert into bp_task (bp_instance_id, step_key, step_type, status, decided_by, rule_id, rule_version)
      values ('{inst}', 'x', 'system', 'approved', '{w.me}', 'R-1', 1);""", check=False).stderr
    assert 'bp_task_decided_by_person_or_rule' in err
    err = w.sql(f"""insert into bp_task (bp_instance_id, step_key, step_type, status, rule_id)
      values ('{inst}', 'x', 'system', 'approved', 'R-1');""", check=False).stderr
    assert 'bp_task_rule_has_version' in err
    # SEC-006: a rule that is not in the autonomy policy never completes a step.
    err = w.sql(f"""insert into bp_task (bp_instance_id, step_key, step_type, status, rule_id, rule_version)
      values ('{inst}', 'rule', 'system', 'approved', 'R-1', 3);""", check=False).stderr
    assert 'not in the autonomy policy' in err
    # A policy rule's decision, at its current version, is allowed.
    v = w.val("select version from autonomy_rule where rule_id = 'R-TOFF-001'")
    w.val(f"""insert into bp_task (bp_instance_id, step_key, step_type, status, rule_id, rule_version)
      values ('{inst}', 'rule', 'system', 'approved', 'R-TOFF-001', {v}) returning id""")


# --- recorded_during -------------------------------------------------------------------------------------------

def test_recorded_time_on_assignment_is_now(w):
    emp = w.val("select id from employment order by worker_number limit 1")
    ev = w.val(f"insert into event_log (event_type, subject_type, subject_id, actor_service) values ('t', 'employment', '{emp}', 'seed') returning id")
    aid = w.last(w.session(w.me, f"select liar_assignment('{emp}', {ev});"))
    assert w.val(f"select lower(recorded_during) > now() - interval '1 hour' from assignment where id = {aid}") == 't'
    # Closing it in the past is not possible: it closes now.
    r = w.session(w.me, f"select liar_close({aid});")
    assert r.returncode == 0, r.stderr
    assert w.val(f"select upper(recorded_during) - lower(recorded_during) > interval '1 microsecond' from assignment where id = {aid}") == 't'
    # A closed version stays closed, and a recorded version is never edited in place.
    r = w.session(w.me, f"select liar_close({aid});")
    assert r.returncode != 0 and 'already closed' in r.stderr
    r = w.session(w.me, f"select liar_edit({aid});")
    assert r.returncode != 0 and 'never edited' in r.stderr


# --- bp_definition ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize('stmt', [
    "insert into bp_definition (bp_type, version, input_schema, steps) values ('x', 1, '{}', '[]')",
    "update bp_definition set active = true",
    "delete from bp_definition"])
def test_core_app_cannot_change_process_definitions(w, stmt):
    r = w.session(w.me, stmt + ';')
    assert r.returncode != 0 and 'permission denied for table bp_definition' in r.stderr


# --- review follow-ups -----------------------------------------------------------------------------------------

def test_the_agent_claim_is_read_in_the_older_per_claim_form_too(w):
    # Older PostgREST sets request.jwt.claim.<name>; core_auth_uid() reads sub that way, so via_agent must be too,
    # or an agent there would be taken for the person and could approve.
    auth = w.val(f"select auth_user_id from person where id = '{w.me}'")
    task = new_task(w, w.me)
    r = w.sql(f"""begin; set local role {w.login}; set local request.jwt.claim.sub = '{auth}';
      set local request.jwt.claim.via_agent = '{AGENT}';
      select core_decide_task('{task}', 'approved'); commit;""", check=False)
    assert r.returncode != 0 and 'agent session cannot decide' in r.stderr
    r = w.sql(f"""begin; set local role {w.login}; set local request.jwt.claim.sub = '{auth}';
      set local request.jwt.claim.via_agent = '{AGENT}';
      select liar_event('{w.other}'); commit;""", check=False)
    assert r.returncode == 0, r.stderr
    assert w.val("select via_agent from event_log where event_type = 'liar.test' order by id desc limit 1") == AGENT


def test_an_agent_inserting_a_decided_approval_is_refused(w):
    inst = w.val("select bp_instance_id from bp_task limit 1")
    w.sql(f"""create or replace function liar_insert_task(p_inst uuid) returns uuid language sql security definer as $$
        insert into bp_task (bp_instance_id, step_key, step_type, status, decided_by)
        values (p_inst, 'x', 'approval', 'approved', null) returning id $$;
      grant execute on function liar_insert_task(uuid) to {w.login};""")
    r = w.session(w.me, f"select liar_insert_task('{inst}');", agent=AGENT)
    assert r.returncode != 0 and 'agent session cannot decide' in r.stderr


def test_a_process_cannot_start_already_decided(w):
    for status in ('approved', 'completed'):
        r = w.session(w.me, f"""insert into bp_instance (bp_type, bp_version, initiator_person_id, via_agent, input, status)
          select bp_type, version, '{w.me}', '{AGENT}', '{{}}', '{status}' from bp_definition limit 1;""", agent=AGENT)
        assert r.returncode != 0 and ('starts as draft or in_progress' in r.stderr or 'row-level security' in r.stderr), r.stderr


def test_outbox_rows_are_stamped_and_tied_to_your_own_events(w):
    other_event = w.val("insert into event_log (event_type, subject_type, actor_service) values ('x', 'person', 'seed') returning id")
    r = w.session(w.me, f"insert into outbox (topic, event_id) values ('provision.account', {other_event});", agent=AGENT)
    assert r.returncode != 0 and 'was not written by you' in r.stderr
    r = w.session(w.me, """select set_config('t.id', core_append_event('note.added', 'person', null)::text, true);
      insert into outbox (topic, event_id, created_at, processed_at, attempts)
      values ('note.added', current_setting('t.id')::bigint, '2000-01-01', now(), 9);""")
    assert r.returncode == 0, r.stderr
    assert w.val("""select (created_at > now() - interval '1 hour')::text || '|' || (processed_at is null)::text || '|' || attempts
      from outbox order by id desc limit 1""") == 'true|true|0'


def test_append_event_checks_the_subject_and_what_it_points_at(w):
    hire = w.val(f"""insert into event_log (event_type, subject_type, subject_id, actor_service)
      select 'worker.hired', 'employment', id, 'seed' from employment where person_id = '{w.other}' returning id""")
    emp_other = w.val(f"select id from employment where person_id = '{w.other}'")
    # A person with no grant on the other worker cannot write about them, nor rescind their hire.
    r = w.session(w.me, f"select core_append_event('worker.hired', 'employment', '{emp_other}');")
    assert r.returncode != 0 and 'no access to employment' in r.stderr
    r = w.session(w.me, f"select core_append_event('worker.rescinded', 'person', null, p_rescinds_event_id => {hire});")
    assert r.returncode != 0 and 'may not correct or rescind' in r.stderr
    # Decision events are reserved for core_decide_task.
    r = w.session(w.me, "select core_append_event('bp_task.decided', 'person', null);")
    assert r.returncode != 0 and 'core_decide_task only' in r.stderr
    # Your own event you may correct.
    r = w.session(w.me, """select set_config('t.id', core_append_event('note.added', 'person', null)::text, true);
      select core_append_event('note.corrected', 'person', null, p_corrects_event_id => current_setting('t.id')::bigint);""")
    assert r.returncode == 0, r.stderr


def test_a_non_decision_update_keeps_who_decided_and_through_which_agent(w):
    task = new_task(w, w.me)
    w.last(w.session(w.me, f"select core_decide_task('{task}', 'approved');"))
    w.sql(f"""create or replace function liar_note(p_task uuid) returns void language sql security definer as $$
        update bp_task set ai_recommendation = 'looks fine' where id = p_task $$;
      grant execute on function liar_note(uuid) to {w.login};""")
    r = w.session(w.me, f"select liar_note('{task}');", agent=AGENT)
    assert r.returncode == 0, r.stderr
    assert w.val(f"select decided_by || '|' || coalesce(via_agent, '-') from bp_task where id = '{task}'") == f'{w.me}|-'


def test_decide_task_refuses_self_approval_wrong_decisions_and_closed_processes(w):
    inst = w.val(f"""insert into bp_instance (bp_type, bp_version, initiator_person_id, input)
      select bp_type, version, '{w.me}', '{{}}' from bp_definition limit 1 returning id""")
    own = w.val(f"""insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id)
      values ('{inst}', 'approve', 'approval', '{w.me}') returning id""")
    r = w.session(w.me, f"select core_decide_task('{own}', 'approved');")
    assert r.returncode != 0 and 'your own request' in r.stderr
    task = new_task(w, w.me)
    r = w.session(w.me, f"select core_decide_task('{task}', 'done');")
    assert r.returncode != 0 and 'not a decision for a approval step' in r.stderr
    w.sql(f"update bp_instance set status = 'cancelled' where id = (select bp_instance_id from bp_task where id = '{task}')")
    r = w.session(w.me, f"select core_decide_task('{task}', 'approved');")
    assert r.returncode != 0 and 'is cancelled' in r.stderr


def test_a_writer_role_other_than_core_app_can_still_insert(w):
    # The stamp triggers are security definer, so a loader or integration role is not stopped by function grants.
    role = f'svc_{uuid.uuid4().hex[:8]}'
    try:
        w.sql(f"""create role {role}; grant insert, select on event_log to {role}; grant usage on sequence event_log_id_seq to {role};
          alter table event_log no force row level security;""")
        r = w.sql(f"""begin; set local role {role};
          insert into event_log (event_type, subject_type, actor_service) values ('svc.test', 'person', 'svc'); commit;""", check=False)
        assert 'permission denied for function' not in r.stderr, r.stderr
    finally:
        w.sql(f"alter table event_log force row level security; drop owned by {role}; drop role {role};", check=False)
