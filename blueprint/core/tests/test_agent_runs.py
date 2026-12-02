"""AI-028 conformance: agent runs, idempotent events, rule completions that name the rule, and recommendations
whose outcome the person records.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_agent_runs.py -q
"""
import json, os, subprocess, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
AGENT = 'drafting-agent'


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

    def session(self, person, q, agent=None):
        auth = self.val(f"select auth_user_id from person where id = '{person}'")
        claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
        return self.sql(f"begin; set local role {self.login}; set local request.jwt.claims = '{claims}';\n{q}\ncommit;", check=False)

    def last(self, r):
        assert r.returncode == 0, r.stderr
        return r.stdout.strip().splitlines()[-1]


@pytest.fixture(scope='module')
def w():
    name = f'core_ai028_{uuid.uuid4().hex[:10]}'
    login = f'core_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = W(name, login)
        w.sql(f"update person set auth_user_id = gen_random_uuid(); create role {login} nologin; grant core_app to {login};")
        w.sql("delete from model_budget;")   # the shipped free-models-only budget (0034); these runs cost money
        people = w.val('select string_agg(id::text, \' \' order by public_id) from person').split()
        w.me, w.other = people[0], people[1]
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def new_task(w, assignee, initiator=None):
    inst = w.val(f"""insert into bp_instance (bp_type, bp_version, initiator_person_id, input)
      select bp_type, version, '{initiator or w.other}', '{{}}' from bp_definition limit 1 returning id""")
    return w.val(f"""insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id)
      values ('{inst}', 'approve', 'approval', '{assignee}') returning id""")


def agent_run(w, cost='0.02', model='model-a', prompt='p1'):
    return w.last(w.session(w.me, f"select core_record_agent_run('{model}', '{prompt}', 'tools-3', 1200, 300, {cost});", agent=AGENT))


# --- agent_run -------------------------------------------------------------------------------------------------

def test_an_agent_run_records_the_session(w):
    rid = agent_run(w)
    row = w.val(f"select person_id || '|' || agent || '|' || model || '|' || input_tokens || '|' || cost from agent_run where id = '{rid}'")
    assert row == f'{w.me}|{AGENT}|model-a|1200|0.020000'


def test_only_an_agent_session_records_a_run(w):
    r = w.session(w.me, "select core_record_agent_run('m', 'p', 't');")
    assert r.returncode != 0 and 'only an agent session' in r.stderr


def test_core_app_cannot_write_agent_run_directly(w):
    r = w.session(w.me, f"insert into agent_run (person_id, agent, model, prompt_version, tool_schema_version) values ('{w.me}', 'x', 'm', 'p', 't');", agent=AGENT)
    assert r.returncode != 0 and 'permission denied' in r.stderr


def test_a_person_sees_only_their_own_runs(w):
    agent_run(w)
    assert w.last(w.session(w.other, 'select count(*) from agent_run;')) == '0'


# --- event_log -------------------------------------------------------------------------------------------------

def test_the_same_idempotency_key_gives_one_event(w):
    q = "select core_append_event('note.added', 'person', null, p_payload => '{\"n\": 1}', p_idempotency_key => 'k-1');"
    first = w.last(w.session(w.me, q))
    again = w.last(w.session(w.me, q))
    assert first == again
    assert w.val(f"select count(*) from event_log where idempotency_key = 'k-1' and actor_person_id = '{w.me}'") == '1'


def test_a_reused_key_for_a_different_event_is_refused(w):
    w.last(w.session(w.me, "select core_append_event('note.added', 'person', null, p_idempotency_key => 'k-2');"))
    r = w.session(w.me, "select core_append_event('note.changed', 'person', null, p_idempotency_key => 'k-2');")
    assert r.returncode != 0 and 'already used for a different event' in r.stderr


def test_keys_are_per_actor(w):
    a = w.last(w.session(w.me, "select core_append_event('note.added', 'person', null, p_idempotency_key => 'k-3');"))
    b = w.last(w.session(w.other, "select core_append_event('note.added', 'person', null, p_idempotency_key => 'k-3');"))
    assert a != b


def test_the_table_itself_keeps_one_row_per_key(w):
    # Even the owner, writing directly, cannot store a second event with the same key and actor.
    w.sql(f"insert into event_log (event_type, subject_type, actor_person_id, idempotency_key) values ('x', 'person', '{w.me}', 'k-4')")
    r = w.sql(f"insert into event_log (event_type, subject_type, actor_person_id, idempotency_key) values ('x', 'person', '{w.me}', 'k-4')", check=False)
    assert r.returncode != 0 and 'event_log_idempotency' in r.stderr


def test_a_rule_completion_must_name_the_rule_and_version(w):
    payload = '{"completed_by": {"kind": "rule", "rule_id": "R1", "rule_version": 2}}'
    r = w.sql(f"insert into event_log (event_type, subject_type, actor_service, payload) values ('x.completed', 'person', 'seed', '{payload}')", check=False)
    assert r.returncode != 0 and 'event_log_rule_completed_names_rule' in r.stderr
    r = w.sql(f"insert into event_log (event_type, subject_type, actor_service, payload, rule_id) values ('x.completed', 'person', 'seed', '{payload}', 'R1')", check=False)
    assert r.returncode != 0 and 'event_log_rule_has_version' in r.stderr
    w.sql(f"insert into event_log (event_type, subject_type, actor_service, payload, rule_id, rule_version) values ('x.completed', 'person', 'seed', '{payload}', 'R1', 2)")


def test_an_event_points_only_at_its_own_agent_run(w):
    rid = agent_run(w)
    eid = w.last(w.session(w.me, f"select core_append_event('note.added', 'person', null, p_agent_run_id => '{rid}');", agent=AGENT))
    assert w.val(f'select agent_run_id from event_log where id = {eid}') == rid
    r = w.session(w.other, f"select core_append_event('note.added', 'person', null, p_agent_run_id => '{rid}');", agent=AGENT)
    assert r.returncode != 0 and "is not this session's" in r.stderr


def test_event_log_is_still_append_only_for_every_role(w):
    grants = w.val("""select coalesce(string_agg(distinct grantee || ':' || privilege_type, ','), '') from information_schema.role_table_grants
      where table_name = 'event_log' and privilege_type in ('UPDATE', 'DELETE', 'TRUNCATE')
        and grantee not in (select rolname from pg_roles where rolsuper)
        and grantee <> (select pg_get_userbyid(relowner) from pg_class where oid = 'event_log'::regclass)""")
    assert grants == ''


# --- bp_task recommendation and outcome ------------------------------------------------------------------------

REC = '{"summary": "Approve: within policy", "evidence": [{"source": "leave_balance", "ref": "2026", "note": "12 days left"}]}'


def recommend(w, task, rid):
    return w.session(w.me, f"select core_recommend('{task}', '{REC}', array['within_balance'], array['notice_period'], '{rid}');", agent=AGENT)


def test_an_agent_recommends_and_the_person_records_the_outcome(w):
    task, rid = new_task(w, w.me), agent_run(w)
    w.last(recommend(w, task, rid))
    w.last(w.session(w.me, f"select core_decide_recommended('{task}', 'approved', 'accepted');"))
    row = w.val(f"""select recommendation ->> 'summary' || '|' || array_to_string(checks_passed, ',') || '|' ||
      array_to_string(checks_failed, ',') || '|' || agent_run_id || '|' || human_outcome from bp_task where id = '{task}'""")
    assert row == f'Approve: within policy|within_balance|notice_period|{rid}|accepted'
    assert w.val(f"""select count(*) from event_log where event_type = 'bp_task.decided' and subject_id = '{task}'""") == '1'


def test_a_recommended_step_needs_an_outcome_and_a_plain_step_takes_none(w):
    task, rid = new_task(w, w.me), agent_run(w)
    w.last(recommend(w, task, rid))
    r = w.session(w.me, f"select core_decide_task('{task}', 'approved');")
    assert r.returncode != 0 and 'decide it with core_decide_recommended' in r.stderr
    plain = new_task(w, w.me)
    r = w.session(w.me, f"select core_decide_recommended('{plain}', 'approved', 'accepted');")
    assert r.returncode != 0 and 'has no recommendation' in r.stderr


def test_only_an_agent_recommends_and_only_on_an_open_step_it_can_see(w):
    task, rid = new_task(w, w.me), agent_run(w)
    r = w.session(w.me, f"select core_recommend('{task}', '{REC}');")
    assert r.returncode != 0 and 'only an agent session' in r.stderr
    # Not on a step someone else decides, even in a process this person started (the requester's own agent).
    theirs = new_task(w, w.other, initiator=w.me)
    r = w.session(w.me, f"select core_recommend('{theirs}', '{REC}');", agent=AGENT)
    assert r.returncode != 0 and 'no step' in r.stderr and 'for you to decide' in r.stderr


def test_the_outcome_cannot_be_set_without_deciding(w):
    # core_app has no update on bp_task, and a definer function that writes the outcome directly is ignored.
    task, rid = new_task(w, w.me), agent_run(w)
    w.last(recommend(w, task, rid))
    w.sql(f"""create or replace function liar_outcome(p uuid) returns void language sql security definer as $$
      update bp_task set human_outcome = 'accepted', recommendation = '{{}}' where id = p $$;
      grant execute on function liar_outcome(uuid) to {w.login};""")
    r = w.session(w.me, f"select liar_outcome('{task}');")
    assert r.returncode == 0, r.stderr
    assert w.val(f"select coalesce(human_outcome, '-') || '|' || (recommendation ->> 'summary') from bp_task where id = '{task}'") \
        == '-|Approve: within policy'


def test_every_decide_path_needs_the_outcome(w):
    # A definer function that decides the step itself (as an area's own decide function might) is refused too.
    task, rid = new_task(w, w.me), agent_run(w)
    w.last(recommend(w, task, rid))
    w.sql(f"""create or replace function other_decide(p uuid) returns void language sql security definer as $$
      update bp_task set status = 'approved', decision = 'approved' where id = p $$;
      grant execute on function other_decide(uuid) to {w.login};""")
    r = w.session(w.me, f"select other_decide('{task}');")
    assert r.returncode != 0 and 'decide it with core_decide_recommended' in r.stderr


def test_history_without_rule_columns_survives_the_constraint(w):
    # The rule constraint is NOT VALID: old rows are kept, new ones must comply.
    assert w.val("""select convalidated from pg_constraint where conname = 'event_log_rule_completed_names_rule'""") == 'f'


def test_draft_outcomes_and_cost_per_accepted(w):
    # Three recommendations from one model and prompt: accepted, edited, rejected. Each run cost 0.30.
    for outcome in ('accepted', 'edited', 'rejected'):
        task, rid = new_task(w, w.me), agent_run(w, cost='0.30', model='model-b', prompt='p9')
        w.last(recommend(w, task, rid))
        w.last(w.session(w.me, f"select core_decide_recommended('{task}', 'approved', '{outcome}');"))
    row = w.val("""select decided || '|' || share_accepted || '|' || share_edited || '|' || share_rejected || '|' ||
      cost_per_accepted from core_agent_draft_outcomes where model = 'model-b' and prompt_version = 'p9'""")
    assert row == '3|0.3333|0.3333|0.3333|0.900000'


def test_the_outcomes_view_is_not_open_to_the_application(w):
    r = w.session(w.me, 'select count(*) from core_agent_draft_outcomes;')
    assert r.returncode != 0 and 'permission denied' in r.stderr
