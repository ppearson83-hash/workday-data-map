"""AI-011 conformance (core 0032): agent run traces, tool calls, model budgets and cost per accepted draft, on a real
Postgres with core_app logins.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_agent_traces.py -q
"""
import json, os, subprocess, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
AGENT = 'trace-agent'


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

    def session(self, person, q, agent=AGENT):
        auth = self.val(f"select auth_user_id from person where id = '{person}'")
        claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
        return self.sql(f"begin; set local role {self.login}; set local request.jwt.claims = '{claims}';\n{q}\ncommit;", check=False)

    def last(self, r):
        assert r.returncode == 0, r.stderr
        return r.stdout.strip().splitlines()[-1]


@pytest.fixture(scope='module')
def w():
    name = f'core_ai011_{uuid.uuid4().hex[:10]}'
    login = f'core_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = W(name, login)
        w.sql(f"update person set auth_user_id = gen_random_uuid(); create role {login} nologin; grant core_app to {login};")
        # The shipped policy allows free models only (0034); these tests cost runs, so they start with no budget.
        w.shipped_budget = w.val("select monthly_limit || ' ' || currency || ' ' || allow_free from model_budget where scope = 'tenant'")
        w.sql("delete from model_budget;")
        people = w.val("select string_agg(id::text, ' ' order by public_id) from person").split()
        w.me, w.other = people[0], people[1]
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def ok(r):
    assert r.returncode == 0, r.stderr


def begin(w, person=None, process='psa/enter_time', case="null"):
    return w.last(w.session(person or w.me, f"select core_begin_agent_run('model-a', 'model-a-1', 'p1', 't1', '{process}', {case});"))


def begin_free(w, person=None):
    return w.last(w.session(person or w.me, "select core_begin_agent_run('free-a', 'free-a-1', 'p1', 't1', 'eval:x', null, 'USD', false);"))


def test_the_shipped_budget_allows_free_models_only(w):
    assert w.shipped_budget == '0.000000 USD true'
    w.sql("insert into model_budget (scope, monthly_limit, note) values ('tenant', 1, 'test');")
    try:
        spent = begin(w)                                       # paid spend this month, before the budget became 0
        ok(w.session(w.me, f"select core_complete_agent_run('{spent}', 10, 10, 0.01, 'answered', 1);"))
        w.sql("update model_budget set monthly_limit = 0 where scope = 'tenant';")
        # Paid runs are refused by the core, whichever way they arrive.
        for q in ("select core_begin_agent_run('m', 'v', 'p', 't', 'x');",
                  "select core_begin_agent_run('m', 'v', 'p', 't', 'x', null, 'USD', true);",
                  "select core_record_agent_run('m', 'p', 't', 1, 1, 0.5);"):
            r = w.session(w.me, q)
            assert r.returncode != 0 and 'no more paid model spend' in r.stderr, q
        # Free runs pass despite the earlier spend, and can never record a cost.
        rid = begin_free(w)
        ok(w.session(w.me, f"select core_add_agent_run_usage('{rid}', 100, 10, 0);"))
        r = w.session(w.me, f"select core_add_agent_run_usage('{rid}', 100, 10, 0.5);")
        assert r.returncode != 0 and 'free model cannot record a cost' in r.stderr
        r = w.session(w.me, f"select core_complete_agent_run('{rid}', 100, 10, 0.5, 'answered', 1);")
        assert r.returncode != 0 and 'free model cannot record a cost' in r.stderr
        ok(w.session(w.me, f"select core_complete_agent_run('{rid}', 100, 10, 0, 'answered', 1);"))
        ok(w.session(w.me, "select core_record_agent_run('free-a', 'p', 't', 1, 1, 0);"))
        # A free run needs no currency match and cannot be turned into a paid one later.
        ok(w.session(w.me, "select core_begin_agent_run('free-a', 'v', 'p', 't', 'x', null, 'EUR', false);"))
        r = w.sql(f"update agent_run set paid = true where id = '{rid}';", check=False)
        assert r.returncode != 0 and 'cannot change' in r.stderr
        assert w.val('select core_model_budget_used()') == '1'
        # allow_free = false stops free runs as well.
        w.sql("update model_budget set allow_free = false where scope = 'tenant';")
        r = w.session(w.me, "select core_begin_agent_run('free-a', 'v', 'p', 't', 'x', null, 'USD', false);")
        assert r.returncode != 0 and 'free models included' in r.stderr
    finally:
        w.sql("delete from model_budget;")


def test_a_run_is_opened_logged_and_closed_once(w):
    rid = begin(w, case="'CASE-1'")
    assert w.last(w.session(w.me, f"select core_record_agent_tool_call('{rid}', 'find_object', 12, 3, true);")) == '1'
    assert w.last(w.session(w.me, f"select core_record_agent_tool_call('{rid}', 'act_submit', 40, 0, false, 'STALE_DIFF');")) == '2'
    ok(w.session(w.me, f"select core_add_agent_run_usage('{rid}', 1000, 100, 0.0045);"))
    ok(w.session(w.me, f"select core_complete_agent_run('{rid}', 1500, 200, 0.0075, 'completed', 900);"))
    row = w.val(f"""select person_id || '|' || agent || '|' || model_version || '|' || process || '|' || case_ref || '|' || outcome
      || '|' || tool_call_count || '|' || cost || '|' || (started_at is not null) || '|' || (completed_at is not null) from agent_run where id = '{rid}'""")
    assert row == f'{w.me}|{AGENT}|model-a-1|psa/enter_time|CASE-1|completed|2|0.007500|true|true'
    r = w.session(w.me, f"select core_complete_agent_run('{rid}', 1, 1, 1, 'completed', 1);")
    assert r.returncode != 0 and 'already closed' in r.stderr
    r = w.session(w.me, f"select core_record_agent_tool_call('{rid}', 'x', 1, 1, true);")
    assert r.returncode != 0 and 'already closed' in r.stderr


def test_only_an_agent_session_opens_a_run_and_only_its_own_run_is_touched(w):
    r = w.session(w.me, "select core_begin_agent_run('m', 'v', 'p', 't', 'x');", agent=None)
    assert r.returncode != 0 and 'only an agent session' in r.stderr
    theirs = begin(w, person=w.other)
    for q in (f"select core_record_agent_tool_call('{theirs}', 'x', 1, 1, true);",
              f"select core_add_agent_run_usage('{theirs}', 1, 1, 0);",
              f"select core_complete_agent_run('{theirs}', 1, 1, 0, 'answered', 1);"):
        r = w.session(w.me, q)
        assert r.returncode != 0 and 'not this session' in r.stderr
    r = w.session(w.other, f"select core_record_agent_tool_call('{theirs}', 'x', 1, 1, true);", agent='another-agent')
    assert r.returncode != 0 and 'not this session' in r.stderr


def test_free_text_never_reaches_the_trace_tables(w):
    r = w.session(w.me, "select core_begin_agent_run('m', 'v', 'p', 't', 'ethnicity: Example group');")
    assert r.returncode != 0 and 'agent_run_identifiers_only' in r.stderr
    rid = begin(w)
    r = w.session(w.me, f"select core_record_agent_tool_call('{rid}', 'find', 1, 1, false, 'Disability: Example');")
    assert r.returncode != 0 and 'agent_tool_call_error_code_check' in r.stderr
    r = w.session(w.me, f"update agent_run set process = 'x' where id = '{rid}';")
    assert r.returncode != 0 and 'permission denied' in r.stderr


def test_usage_totals_only_grow_and_a_run_needs_a_cost(w):
    rid = begin(w)
    ok(w.session(w.me, f"select core_add_agent_run_usage('{rid}', 100, 10, 0.001);"))
    r = w.session(w.me, f"select core_add_agent_run_usage('{rid}', 50, 10, 0.001);")
    assert r.returncode != 0 and 'only grow' in r.stderr
    r = w.session(w.me, f"select core_complete_agent_run('{rid}', 100, 10, null, 'answered', 1);")
    assert r.returncode != 0 and 'needs a cost' in r.stderr


def test_budgets_are_configuration_and_stop_model_calls(w):
    assert w.val('select core_model_budget_used()') == ''
    r = w.session(w.me, "insert into model_budget (scope, monthly_limit) values ('tenant', 0);")
    assert r.returncode != 0 and 'permission denied' in r.stderr
    w.sql("insert into model_budget (scope, person_id, monthly_limit) values ('person', (select id from person order by public_id offset 1 limit 1), 0.000001);")
    other_run = begin(w, person=w.other)
    ok(w.session(w.other, f"select core_complete_agent_run('{other_run}', 1, 1, 0.01, 'answered', 1);"))
    r = w.session(w.other, "select core_model_budget_check();")
    assert r.returncode != 0 and 'MODEL_BUDGET_EXCEEDED' in r.stderr and 'person model budget' in r.stderr
    r = w.session(w.other, "select core_begin_agent_run('m', 'v', 'p', 't', 'x');")
    assert r.returncode != 0 and 'MODEL_BUDGET_EXCEEDED' in r.stderr
    assert w.session(w.me, "select core_model_budget_check();").returncode == 0
    spent = float(w.val("select core_model_spend()"))
    w.sql(f"insert into model_budget (scope, monthly_limit, note) values ('tenant', {spent / 2}, 'test');")
    r = w.session(w.me, "select core_model_budget_check();")
    assert r.returncode != 0 and 'tenant model budget' in r.stderr
    assert float(w.val('select core_model_budget_used()')) > 1
    w.sql("delete from model_budget;")


def test_trace_tables_and_budgets_are_never_given_to_service_accounts(w):
    w.sql("select core_service_sync();")
    for t in ('agent_run', 'agent_tool_call', 'model_budget'):
        assert w.val(f"select core_service_forbidden_table('{t}')") == 't'
        for priv in ('select', 'insert', 'update'):
            assert w.val(f"select has_table_privilege('core_service', '{t}', '{priv}')") == 'f', (t, priv)


def test_the_old_recorder_passes_the_budget_and_records_a_closed_run(w):
    rid = w.last(w.session(w.me, "select core_record_agent_run('m', 'p', 't', 1, 1, 0.001);"))
    assert w.val(f"select outcome || '|' || (completed_at is not null) from agent_run where id = '{rid}'") == 'answered|true'
    r = w.session(w.me, f"select core_record_agent_tool_call('{rid}', 'x', 1, 1, true);")
    assert r.returncode != 0 and 'already closed' in r.stderr
    w.sql("insert into model_budget (scope, monthly_limit) values ('tenant', 0);")
    try:
        r = w.session(w.me, "select core_record_agent_run('m', 'p', 't', 1, 1, 0.001);")      # paid: refused at 0
        assert r.returncode != 0 and 'MODEL_BUDGET_EXCEEDED' in r.stderr
        ok(w.session(w.me, "select core_record_agent_run('m', 'p', 't', 1, 1, 0);"))            # free: allowed
    finally:
        w.sql("delete from model_budget;")


def test_a_run_in_another_currency_cannot_escape_the_budget(w):
    w.sql("insert into model_budget (scope, monthly_limit, currency) values ('tenant', 1000, 'USD');")
    try:
        r = w.session(w.me, "select core_begin_agent_run('m', 'v', 'p', 't', 'x', null, 'EUR');")
        assert r.returncode != 0 and 'budget currency' in r.stderr
        r = w.session(w.me, "select core_record_agent_run('m', 'p', 't', 0, 0, 1, 'EUR');")
        assert r.returncode != 0 and 'budget currency' in r.stderr
    finally:
        w.sql("delete from model_budget;")


def test_nan_or_falling_usage_is_refused(w):
    rid = begin(w)
    for q in (f"select core_add_agent_run_usage('{rid}', 1, 1, 'NaN');",
              f"select core_complete_agent_run('{rid}', 1, 1, 'NaN', 'answered', 1);"):
        r = w.session(w.me, q)
        assert r.returncode != 0, q
    ok(w.session(w.me, f"select core_add_agent_run_usage('{rid}', 100, 10, 0.001);"))
    r = w.session(w.me, f"select core_complete_agent_run('{rid}', 1, 10, 0.001, 'answered', 1);")
    assert r.returncode != 0 and 'cannot go below' in r.stderr
    r = w.session(w.me, f"select core_complete_agent_run('{rid}', null, 10, 0.001, 'answered', 1);")
    assert r.returncode != 0
    assert w.val("select count(*) from agent_run where cost = 'NaN'") == '0'


def test_recording_usage_says_when_the_budget_is_used_up(w):
    rid = begin(w)
    assert w.last(w.session(w.me, f"select core_add_agent_run_usage('{rid}', 10, 10, 0.001);")) == 't'
    spent = float(w.val("select core_model_spend()"))
    w.sql(f"insert into model_budget (scope, monthly_limit) values ('tenant', {spent + 0.5});")
    try:
        assert w.last(w.session(w.me, f"select core_add_agent_run_usage('{rid}', 20, 20, 1);")) == 'f'
        assert w.val(f"select cost from agent_run where id = '{rid}'") == '1.000000'
    finally:
        w.sql("delete from model_budget;")


def test_cost_per_accepted_draft_reads_trace_and_event_log_only(w):
    rid = begin(w, process='demo/draft')
    ok(w.session(w.me, f"select core_complete_agent_run('{rid}', 10, 10, 0.5, 'drafted', 1);"))
    # Command events come from the act engine (the owner connection); a signed-in session may not write one (0036).
    refused = w.session(w.me, f"select core_append_event('demo.drafted', 'person', null, current_date, '{{}}', null, null, null, null, null, null, null, 'ai011-k1', '{rid}');")
    assert refused.returncode != 0 and 'act engine only' in refused.stderr
    w.sql(f"insert into event_log (event_type, subject_type, payload, actor_person_id, via_agent, agent_run_id) values ('demo.drafted', 'person', '{{}}', '{w.me}', '{AGENT}', '{rid}');")
    unused = begin(w, process='demo/draft')
    ok(w.session(w.me, f"select core_complete_agent_run('{unused}', 10, 10, 0.25, 'abandoned', 1);"))
    row = w.val("select runs || '|' || drafts || '|' || accepted || '|' || cost || '|' || coalesce(cost_per_accepted_draft::text, 'none') from core_cost_per_accepted_draft where process = 'demo/draft'")
    assert row == '2|1|0|0.750000|none'
    done = begin(w, process='demo/draft')
    ok(w.session(w.me, f"select core_complete_agent_run('{done}', 10, 10, 0.25, 'completed', 1);"))
    w.sql(f"insert into event_log (event_type, subject_type, payload, actor_person_id, via_agent, agent_run_id) values ('demo.completed', 'person', '{{}}', '{w.me}', '{AGENT}', '{done}');")
    row = w.val("select runs || '|' || drafts || '|' || accepted || '|' || cost || '|' || cost_per_accepted_draft from core_cost_per_accepted_draft where process = 'demo/draft'")
    assert row == '3|2|1|1.000000|1.000000'
