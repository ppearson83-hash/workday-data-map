"""SEC-010 (core 0048): special-category, bank and ID data are walled off from agent sessions, the leave reason is
withheld from agents, and reports suppress small cells.

Same setup as test_core.py: a Postgres reached through PGHOST and friends, skipped when PGHOST is not set.
"""
import hashlib
import itertools
import json
import os
import random
import re
import subprocess
import uuid
from datetime import date, timedelta

import pytest

from test_core import CORE, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TAG = uuid.uuid4().hex[:8]
APP, AGENT, AGENT_NI = f'sec010_app_{TAG}', f'sec010_agent_{TAG}', f'sec010_agentni_{TAG}'
OWNERISH, BYPASS, ADMINONLY = f'sec010_owner_{TAG}', f'sec010_bypass_{TAG}', f'sec010_adminonly_{TAG}'
CANARY = {'special_category': 'SEC010-CANARY-ETHNICITY', 'gov_id': 'QQ010010C', 'bank': 'GB82WEST12345698765432'}
WALLED = {'special_category': ['person_special_category', 'person_special_category_history'],
          'gov_id': ['person_identity', 'person_identity_history'],
          'bank': ['person_bank_account', 'person_bank_account_history']}


def pid(n):
    return str(uuid.UUID(hashlib.md5(f'person:{n}'.encode()).hexdigest()))


def monday(weeks_ahead):
    d = date.today()
    return d + timedelta(days=(7 - d.weekday()) % 7 or 7) + timedelta(weeks=weeks_ahead)


class DB:
    def __init__(self, name):
        self.name = name

    def sql(self, q, check=True):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-'],
                           input=q, capture_output=True, text=True)
        if check and r.returncode:
            raise AssertionError(f'psql failed:\n{r.stdout}\n{r.stderr}')
        return r

    def val(self, q):
        return self.sql(q).stdout.strip()

    def session(self, n, q, agent=None, login=APP, claims_agent=None):
        """Run q signed in as seeded person n through login (APP: a core_app login; AGENT: a core_agent login).
        agent puts via_agent in the token; claims are set the way PostgREST does, plus app.person_id for leave."""
        auth = self.val(f"select auth_user_id from person where id = '{pid(n)}'")
        claims = {'sub': auth, **({'via_agent': agent} if agent else {})}
        return self.sql(f"""begin; set local session authorization {login}; set local role core_app;
          set local request.jwt.claims = '{json.dumps(claims)}'; set local app.person_id = '{pid(n)}';
          {q}
          commit;""", check=False)

    def ok(self, n, q, **kw):
        r = self.session(n, q, **kw)
        assert r.returncode == 0, r.stderr
        lines = r.stdout.strip().splitlines()
        return lines[-1] if lines else ''


@pytest.fixture(scope='module')
def db():
    d = DB(f'core_sec010_{TAG}')
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {d.name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', d.name)
        run(os.path.join(CORE, 'seed.sh'), '-d', d.name)
        d.sql(f"""update person set auth_user_id = gen_random_uuid() where auth_user_id is null;
          create role {APP} login; grant core_app to {APP};
          create role {AGENT} login; grant core_agent to {AGENT};
          create role {AGENT_NI} login noinherit; grant core_agent to {AGENT_NI};
          create role {OWNERISH} login; grant core_agent to {OWNERISH};
          do $g$ begin execute format('grant %I to {OWNERISH}', (select pg_get_userbyid(relowner) from pg_class
                                                             where oid = 'event_log'::regclass)); end $g$;
          create role {BYPASS} login bypassrls; grant core_agent to {BYPASS};
          create role {ADMINONLY} login; grant core_app to {ADMINONLY};""")
        if int(d.val('show server_version_num')) >= 160000:      # membership options exist from PostgreSQL 16
            d.sql(f'grant core_agent to {ADMINONLY} with admin option, inherit false, set false;')
        # Person 42 declares their own special category and ID, and HR sets a bank account for them, each through the
        # command a person uses, as the person (no agent).
        me = 42
        assert d.session(me, f"select person_set_special_category('{pid(me)}', 'ethnicity', to_jsonb('{CANARY['special_category']}'::text), false, 'equality_monitoring');").returncode == 0
        yield d
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {d.name} with (force)', check=False)
        for r in (APP, AGENT, AGENT_NI, OWNERISH, BYPASS, ADMINONLY):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


def own_rows(db, n, table, **kw):
    return db.ok(n, f"select count(*) from {table} where person_id = '{pid(n)}';", **kw)


# ---------------------------------------------------------------------------------------------------------------
def test_an_agent_session_reads_no_walled_class_its_person_can(db):
    me = 42
    assert int(own_rows(db, me, 'person_special_category')) == 1           # the person reads their own
    for how in ({'agent': 'sec010-agent'}, {'login': AGENT}, {'login': AGENT_NI}, {'login': AGENT, 'agent': 'sec010-agent'}):
        for cls, tables in WALLED.items():
            for t in tables:
                assert own_rows(db, me, t, **how) == '0', (how, t)
        for cls in WALLED:
            assert db.ok(me, f"select core_can_read('{pid(me)}', '{cls}');", **how) == 'f', (how, cls)
    # Classes outside the wall are unchanged for the agent.
    assert db.ok(me, f"select core_can_read('{pid(me)}', 'contact');", agent='sec010-agent') == 't'
    assert db.ok(me, f"select count(*) from person_contact where person_id = '{pid(me)}';", agent='sec010-agent') \
        == db.ok(me, f"select count(*) from person_contact where person_id = '{pid(me)}';")


def test_an_agent_session_writes_no_walled_class(db):
    me = 42
    r = db.session(me, f"select person_set_special_category('{pid(me)}', 'ethnicity', to_jsonb('x'::text), false, 'equality_monitoring');",
                   agent='sec010-agent')
    assert r.returncode != 0, r.stdout
    assert db.ok(me, f"select value #>> '{{}}' from person_special_category where person_id = '{pid(me)}' and category = 'ethnicity';") \
        == CANARY['special_category']


def test_a_core_agent_login_stays_walled_whatever_its_claims_say(db):
    me = 42
    # No via_agent in the token, and the session clears the claim itself: still walled, because the login is an agent's.
    r = db.session(me, f"""set local request.jwt.claims = '{{"sub": "{db.val(f"select auth_user_id from person where id = '{pid(me)}'")}"}}';
      select core_agent_session(), (select count(*) from person_special_category where person_id = '{pid(me)}');""", login=AGENT)
    assert r.returncode == 0 and r.stdout.strip().splitlines()[-1] == 't|0', r
    # A NOINHERIT login granted core_agent (the Supabase authenticator pattern) is walled the same way.
    r = db.session(me, f"select core_agent_session(), (select count(*) from person_identity where person_id = '{pid(me)}');", login=AGENT_NI)
    assert r.returncode == 0 and r.stdout.strip().splitlines()[-1] == 't|0', r
    # The login is the agent for every refusal written against core_via_agent(), not only for the wall.
    for login in (AGENT, AGENT_NI):
        assert db.ok(me, 'select core_via_agent();', login=login) == f'core_agent:{login}'
        r = db.session(me, f"select me_bank_change('GB82WEST12345698765432', null, null, current_date + 7);", login=login)
        assert r.returncode != 0 and 'agent' in r.stderr, (login, r.stderr)
    # A token's own via_agent is kept as the agent's name.
    assert db.ok(me, 'select core_via_agent();', login=AGENT, agent='named-agent') == 'named-agent'
    # The masked account shows no digits to an agent.
    assert db.ok(me, "select core_mask_account('GB82WEST12345698765432', null);", login=AGENT) == '••••'
    assert db.ok(me, "select core_mask_account('GB82WEST12345698765432', null);") == '•••• 5432'
    # A core_app login with no via_agent is a person, not an agent.
    assert db.ok(me, 'select core_agent_session();') == 'f'
    # The owner (a superuser here) is never walled by membership.
    assert db.val('select core_agent_session();') == 'f'
    # Nor is a login that holds the role owning the core, or (PostgreSQL 16) one that is only an admin-option member
    # of core_agent, as a CREATEROLE owner is of every role it creates (0052). A BYPASSRLS agent login stays an agent:
    # after SET ROLE core_app row security runs as core_app, so its BYPASSRLS would only open the wall.
    def is_agent(login):
        r = db.sql(f"begin; set local session authorization {login}; select core_via_agent() is not null; commit;", check=False)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip().splitlines()[-1].strip() == 't'
    assert not is_agent(OWNERISH) and not is_agent(ADMINONLY)
    assert is_agent(BYPASS)
    r = db.session(me, f"select core_agent_session(), (select count(*) from person_special_category where person_id = '{pid(me)}');", login=BYPASS)
    assert r.returncode == 0 and r.stdout.strip().splitlines()[-1] == 't|0', r
    r = db.session(me, f"select person_set_special_category('{pid(me)}', 'ethnicity', to_jsonb('x'::text), false, 'equality_monitoring');", login=BYPASS)
    assert r.returncode != 0, r.stdout
    # The person's own page leaves the bank keys out for an agent, and keeps them for the person (0052).
    q = "select (me_overview() ? 'pay_account')::text || '|' || coalesce(me_overview() ->> 'bank', '-');"
    assert db.ok(me, q, login=AGENT) == 'false|walled from agent sessions (SEC-010)'
    assert db.ok(me, q, agent='sec010-agent') == 'false|walled from agent sessions (SEC-010)'
    assert db.ok(me, q) == 'true|-'


def test_the_wall_reaches_the_definer_functions_and_history(db):
    me = 42
    hist = db.ok(me, f"select count(*) from person_detail_history('{pid(me)}') h where h.table_name in ('person_identity', 'person_special_category');")
    agent_hist = db.ok(me, f"select count(*) from person_detail_history('{pid(me)}') h where h.table_name in ('person_identity', 'person_special_category');",
                       agent='sec010-agent')
    assert agent_hist == '0', (hist, agent_hist)


# ---------------------------------------------------------------------------------------------------------------
def test_a_managers_agent_gets_no_leave_reason(db):
    requester, manager = 42, 18
    start = monday(30)
    out = json.loads(db.ok(requester, f"select leave_submit('ANNUAL', '{start}', '{start}', 'hospital appointment {TAG}', '{uuid.uuid4()}');"))
    req, inst, ev = out['leave_request_id'], out['bp_instance_id'], out['event_id']
    # The reason is on the request only: not in the process input everyone involved reads, nor in the event.
    assert db.val(f"select input ? 'reason' from bp_instance where id = '{inst}'") == 'f'
    assert db.val(f"select payload ? 'reason' from event_log where id = {ev}") == 'f'
    assert db.val(f"select reason from leave_request where id = '{req}'") == f'hospital appointment {TAG}'
    # The manager reads it; the manager's agent does not, and asking for it is refused.
    mine = lambda **kw: db.ok(manager, f"select coalesce(reason, '<null>') from leave_my_approvals() where leave_request_id = '{req}';", **kw)
    assert mine() == f'hospital appointment {TAG}'
    for how in ({'agent': 'sec010-agent'}, {'login': AGENT}):
        assert mine(**how) == '<null>', how
        r = db.session(manager, f"select leave_reason('{req}');", **how)
        assert r.returncode != 0 and 'walled' in r.stderr, (how, r.stderr)
        assert f'hospital appointment {TAG}' not in r.stdout + r.stderr
    assert db.ok(manager, f"select leave_reason('{req}');") == f'hospital appointment {TAG}'
    # The requester's own agent does not get it back either.
    assert db.ok(requester, f"select coalesce(reason, '<null>') from leave_my_requests() where leave_request_id = '{req}';",
                 agent='sec010-agent') == '<null>'
    # Nothing the agent can read anywhere holds the reason.
    leaked = db.ok(manager, f"""select (select count(*) from event_log e where e.payload::text like '%hospital appointment {TAG}%')
                                     + (select count(*) from bp_instance i where i.input::text like '%hospital appointment {TAG}%');""",
                   agent='sec010-agent')
    assert leaked == '0'


def test_old_leave_events_with_a_reason_are_closed_to_agents(db):
    requester = 42
    # An event written before 0048 (the trigger off, as it was then) still holds a reason.
    ev = db.val(f"""alter table event_log disable trigger event_log_aa_leave_reason_out;
      insert into event_log (event_type, subject_type, subject_id, payload, actor_person_id)
        values ('leave.requested', 'leave_request', gen_random_uuid(), '{{"reason": "old reason {TAG}"}}', '{pid(requester)}') returning id;
      alter table event_log enable trigger event_log_aa_leave_reason_out;""").splitlines()[0]
    assert db.ok(requester, f'select count(*) from event_log where id = {ev};') == '1'
    assert db.ok(requester, f'select count(*) from event_log where id = {ev};', agent='sec010-agent') == '0'


# ---------------------------------------------------------------------------------------------------------------
def suppress(db, ns, minimum=None):
    cells = json.dumps([{'cell': f'c{i}', 'n': n, 'avg_pay': 1000 + i} for i, n in enumerate(ns)])
    arg = f", {minimum}" if minimum else ''
    return json.loads(db.val(f"select rpt_suppress('{cells}'::jsonb{arg});"))


def safe(cells, total, minimum=5):
    hidden = [c for c in cells if c['suppressed']]
    shown = [c for c in cells if not c['suppressed']]
    assert all(c['n'] == 0 or c['n'] >= minimum for c in shown), cells
    assert all(c['n'] is None and c['avg_pay'] is None for c in hidden), cells
    gap = total - sum(c['n'] for c in shown)
    # What the total and the shown cells leave over is never one cell's count, and never a small number.
    # When every non-empty cell is hidden, what is left over is the total itself, which a report hides when small
    # (rpt_headcount_by's (total) row).
    every_nonempty_hidden = all(c['suppressed'] or c['n'] == 0 for c in cells)
    assert gap == 0 or (len(hidden) >= 2 and gap >= minimum) or (every_nonempty_hidden and (gap >= minimum or total < minimum)), cells
    return hidden


@pytest.mark.parametrize('ns, hidden', [
    ([3, 10, 12], ['c0', 'c1']),            # total minus the shown cells would give the 3: the next smallest goes too
    ([3, 4, 20], ['c0', 'c1']),             # two small cells hold 7 together: enough
    ([1, 1, 30], ['c0', 'c1', 'c2']),       # two small cells hold 2: not enough, so the last one goes as well
    ([0, 3, 9, 40], ['c1', 'c2']),          # an empty cell is shown and never used to cover another
    ([5, 6, 7], []),
    ([2], ['c0']),
])
def test_small_cells_and_their_cover_are_suppressed(db, ns, hidden):
    cells = suppress(db, ns)
    assert [c['cell'] for c in cells if c['suppressed']] == hidden
    assert [c['cell'] for c in cells] == [f'c{i}' for i in range(len(ns))]   # labels stay, in order
    safe([{**c, 'n': c['n']} for c in cells], sum(ns))


def test_no_table_of_cells_can_be_differenced_back(db):
    rnd = random.Random(10)
    for _ in range(60):
        ns = [rnd.choice([0, 1, 2, 3, 4, 5, 6, 9, 15, 40]) for _ in range(rnd.randint(1, 7))]
        safe(suppress(db, ns), sum(ns))


def test_a_report_by_a_special_category_suppresses_and_cannot_be_differenced(db):
    people = [r.split('|') for r in db.val("""select person_id, row_number() over (order by person_id)
        from rpt_headcount where is_primary and person_id <> 'f0000000-0000-0000-0000-000000000000'""").splitlines()]
    plan = {'A': 3, 'B': 30, 'C': 12}
    it = iter(p for p, _ in people)
    rows = []
    for value, k in plan.items():
        for _ in range(k):
            rows.append(f"('{next(it)}', 'disability', to_jsonb('{value}'::text), false, 'equality_monitoring')")
    db.sql(f"""insert into person_special_category (person_id, category, value, prefer_not_to_say, purpose)
      values {', '.join(rows)};""")
    report = lambda dim: [dict(zip(('cell', 'n', 'suppressed'), (r.split('|')[1], None if r.split('|')[2] == '' else int(r.split('|')[2]), r.split('|')[3] == 't')))
                          for r in db.val(f"select * from rpt_headcount_by('{dim}');").splitlines()]
    eth = report(f'category:disability')
    by_cell = {c['cell']: c for c in eth}
    assert by_cell['A']['suppressed'] and by_cell['A']['n'] is None
    assert by_cell['C']['suppressed'] and not by_cell['B']['suppressed'] and by_cell['B']['n'] == 30
    total = by_cell['(total)']['n']
    cells = [{**c, 'avg_pay': None if c['suppressed'] else 0} for c in eth if c['cell'] != '(total)']
    safe(cells, total)
    # Two reports over the same people: their totals agree, and neither leaves one cell to be worked out.
    loc = report('location')
    assert {c['cell']: c for c in loc}['(total)']['n'] == total
    safe([{**c, 'avg_pay': None if c['suppressed'] else 0} for c in loc if c['cell'] != '(total)'], total)
    # An agent sees no special-category value, so every person falls in (none).
    agent = db.ok(18, f"select string_agg(cell || '=' || coalesce(people::text, '-'), ',' order by cell) from rpt_headcount_by('category:disability');",
                  agent='sec010-agent')
    assert 'A=' not in agent and 'B=' not in agent and 'C=' not in agent, agent


def test_the_set_form_keeps_the_wall_for_every_kind_of_agent_session(db):
    """AI-045 (0050) reads through core_reads_all / core_readable_people / core_readable_employments. They carry the
    wall of 0048: for an agent session they answer as core_can_read does, nobody for a walled class, the same people
    for any other, whether the agent is named in the token or is the login (with or without inherit)."""
    people = db.val("select string_agg(quote_literal(id), ',') from person")
    emps = db.val("select string_agg(quote_literal(id), ',') from employment")
    q = f"""select coalesce(sum(x.differ), 0) || '|' || coalesce(sum(x.walled), 0) || '|' || coalesce(sum(x.open), 0)
      from unnest(array['special_category', 'bank', 'gov_id', 'contact', 'employment']) c, unnest(array[false, true]) wr,
      lateral (
        select (select count(*) from unnest(array[{people}]::uuid[]) p
                 where core_can_read(p, c, wr) is distinct from
                       coalesce(core_reads_all(c, wr) or p in (select core_readable_people(c, wr)), false))
             + (select count(*) from unnest(array[{emps}]::uuid[]) e
                 where core_can_employment_read(e, c, wr) is distinct from
                       coalesce(e in (select core_readable_employments(c, wr)), false)) as differ,
               case when core_walled_class(c) then (core_reads_all(c, wr))::int
                    + (select count(*) from core_readable_people(c, wr))
                    + (select count(*) from core_readable_employments(c, wr)) else 0 end as walled,
               case when not core_walled_class(c) then (select count(*) from core_readable_people(c, wr)) else 0 end as open) x;"""
    for n in (42, 18, 7):                               # an employee, a manager, HR
        person = db.ok(n, q).split('|')
        assert person[0] == '0', (n, person)
        for how in ({'agent': 'sec010-agent'}, {'login': AGENT}, {'login': AGENT_NI}):
            differ, walled, open_ = db.ok(n, q, **how).split('|')
            assert differ == '0', (n, how, differ)
            assert walled == '0', (n, how, walled)      # nobody, and never scope all, for a walled class
            assert open_ == person[2], (n, how)         # outside the wall the agent reaches what its person does


def test_a_report_dimension_must_be_one_of_the_list(db):
    r = db.sql("select * from rpt_headcount_by('person_id');", check=False)
    assert r.returncode != 0 and 'is not a reporting dimension' in r.stderr


# ---------------------------------------------------------------------------------------------------------------
# Every function core_app can call that runs with the owner's rights and touches a walled table must go through
# the wall (core_can, core_can_read, core_agent_session, or a command that checks write access through them), or be
# listed here with the reason it gives an agent nothing it should not have.
REVIEWED = {
    'person_detail_history': 'returns core_person_detail_history_unlogged (not granted), which checks core_can for each table, and logs ID and pronoun reads (SEC-008, 0053)',
    'me_overview': 'leaves the pay account, its changes and a waiting bank change out for an agent session (0052), and holds no special-category or ID value',
    'me_bank_change': 'refuses agent sessions (SEC-002, HR-011) before anything else',
    'me_bank_change_confirm': 'refuses agent sessions (SEC-002, HR-011) before anything else',
    'me_bank_change_cancel': 'refuses agent sessions (SEC-002, HR-011) before anything else',
    'person_cancel_bank_change': 'returns ids and a status only, never an account',
    'core_erase': 'SEC-011: privacy_officer only, refuses an agent through core_via_agent() (core_erase_gate); empties values and returns counts',
    'core_bank_erase': 'privacy_officer only, refuses an agent through core_via_agent() (a core_agent login included, 0048); clears values and returns counts',
    'application_receive': "HR-013: refuses an agent session first (recruit_gate, through core_via_agent()); writes a new candidate's ID number; a government id match is shown only through core_can_read(person, 'gov_id') (recruit_match_readable)",
}
# The wall: a class check named with a walled class (core_can, core_can_read, core_can_employment_read,
# core_detail_writer), or a refusal of agent sessions, or a bank command that makes one.
WALL_CALLS = re.compile(r"\bcore_(can|can_read|can_employment_read|detail_writer)\s*\([^;]*?'(special_category|bank|gov_id)'"
                        r'|\b(core_agent_session|core_via_agent|core_bank_writer|person_set_bank_account)\s*\(')
WALLED_TABLES = re.compile(r'\b(person_special_category|person_identity|person_bank_account|bank_change_request)'
                           r'(_history)?\b')


def test_no_open_definer_function_reads_a_walled_table_around_the_wall(db):
    rows = db.val("""select p.proname || E'\\x1f' || p.prosrc || E'\\x1e' from pg_proc p
      where p.pronamespace = current_schema()::regnamespace and p.prosecdef
        and (has_function_privilege('core_app', p.oid, 'execute') or has_function_privilege('core_agent', p.oid, 'execute')
             or has_function_privilege('core_service', p.oid, 'execute'))""")
    open_bypass = []
    for chunk in rows.split('\x1e'):
        if '\x1f' not in chunk:
            continue
        name, src = chunk.strip('\n').split('\x1f', 1)
        if WALLED_TABLES.search(src) and not WALL_CALLS.search(src) and name not in REVIEWED:
            open_bypass.append(name)
    assert open_bypass == [], f'security definer functions open to the app that read walled tables without the wall: {open_bypass}'
