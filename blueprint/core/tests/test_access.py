"""SEC-005 leak suite: sign in as each core role (and as an agent acting for that person) and check every
sensitivity class against an independent expectation, for an in-scope person, an out-of-scope person and self.

The expectation comes from EXPECTED_GRANTS below, written from hr-kb/docs/security-model.md, not read from the
database, so a policy that drifts from the intended matrix fails here. The report (JSON and Markdown) goes to
$LEAK_REPORT_DIR (CI uploads it as a build artefact) or a temporary folder.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_access.py -q
"""
import json, os, subprocess, tempfile, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')

# class -> (table, person column). One table per class (design 3.2), so the table is the field-class projection.
# compensation is keyed by employment: the suite looks the target's employments up first (as the owner).
CLASSES = {
    'internal': ('person', 'id'),
    'contact': ('person_contact', 'person_id'),
    'employment': ('employment', 'person_id'),
    'gov_id': ('person_identity', 'person_id'),
    'statutory': ('person_statutory', 'person_id'),
    'special_category': ('person_special_category', 'person_id'),
    'compensation': ('compensation', 'employment_id'),
    'bank': ('person_bank_account', 'person_id'),
}
# role -> classes it may read. Implicit roles: employee_self (self) and all_staff (everyone, directory).
# Pay and bank (SEC-030) follow the minimal role set in blueprint/hr/security-model.md section 5: the worker, the
# manager (pay only), the HR partner (pay, never bank), the HR administrator and payroll.
EXPECTED_GRANTS = {
    'employee_self': {'internal', 'contact', 'employment', 'gov_id', 'statutory', 'special_category', 'compensation', 'bank'},
    'all_staff': {'internal'},
    'manager': {'internal', 'contact', 'employment', 'compensation'},
    'hr_partner': {'internal', 'contact', 'employment', 'gov_id', 'statutory', 'compensation'},
    'hr_admin': {'internal', 'contact', 'employment', 'gov_id', 'statutory', 'special_category', 'compensation', 'bank'},
    'payroll_admin': {'employment', 'gov_id', 'statutory', 'compensation', 'bank'},
    'project_manager': {'internal'},
    'security_admin': set(),
}
AGENT = 'leak-suite-agent'
WALLED = ('special_category', 'bank', 'gov_id')     # SEC-010: never read by an agent session


def run(*cmd, check=True, stdin=None):
    r = subprocess.run(list(cmd), capture_output=True, text=True, input=stdin)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


class DB:
    def __init__(self, name):
        self.name = name

    def sql(self, q, check=True):
        return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-', check=check, stdin=q)

    def val(self, q):
        return self.sql(q).stdout.strip()


class World:
    """The seeded organisation plus one viewer per role and three kinds of target."""

    def __init__(self, db, login):
        self.db, self.login = db, login
        self.viewers = {}   # name -> {'person', 'auth', 'roles': [(role, in_scope_fn)]}

    def as_person(self, person, q, agent=None):
        auth = self.db.val(f"select auth_user_id from person where id = '{person}'")
        # SEC-028: the agent marker is a claim in the verified token, like sub.
        claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
        return self.db.sql(f"""begin; set local role {self.login}; set local request.jwt.claims = '{claims}';
{q}
rollback;""", check=False)

    def where(self, cls, target):
        table, col = CLASSES[cls]
        if col == 'employment_id':
            ids = self.db.val(f"select string_agg(quote_literal(id), ',') from employment where person_id = '{target}'")
            return f"{col} in ({ids or 'null'})"
        return f"{col} = '{target}'"

    def visible(self, viewer, target, cls, agent=None):
        r = self.as_person(self.viewers[viewer]['person'], f"select count(*) from {CLASSES[cls][0]} where {self.where(cls, target)};", agent)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip().splitlines()[-1] != '0'


def subtree_people(db, org_code):
    """People whose supervisory org is org_code or below, walking parent_id (not org_closure) as the oracle."""
    return set(db.val(f"""with recursive t(id) as (select id from org_unit where org_type = 'supervisory' and code = '{org_code}'
        union all select o.id from org_unit o join t on o.parent_id = t.id)
      select string_agg(e.person_id::text, ' ') from worker_current w join employment e on e.id = w.id
      where w.supervisory_org_id in (select id from t)""").split())


def position_of(db, person):
    return db.val(f"select w.position_id from worker_current w where w.person_id = '{person}'")


def new_event(db, subject_employment, kind='test.setup'):
    return db.val(f"""insert into event_log (event_type, subject_type, subject_id, actor_service)
      values ('{kind}', 'employment', '{subject_employment}', 'seed') returning id""")


@pytest.fixture(scope='module')
def world():
    # SEC-015: with CORE_LEAK_DB set, the suite runs on that database as it stands (a copy restored from an export,
    # holding the seeded organisation) instead of building its own, and leaves it in place. Nothing else changes.
    given = os.environ.get('CORE_LEAK_DB')
    name = given or f'core_access_{uuid.uuid4().hex[:10]}'
    login = f'core_login_{uuid.uuid4().hex[:8]}'
    if not given:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    db = DB(name)
    try:
        if not given:
            run(os.path.join(CORE, 'migrate.sh'), '-d', name)
            run(os.path.join(CORE, 'seed.sh'), '-d', name)
        db.sql(f"""update person set auth_user_id = gen_random_uuid();
          insert into person_contact (person_id, personal_email) select id, public_id || '@example.test' from person;
          insert into person_identity (person_id, id_type, id_value) select id, 'national_id', 'X' || public_id from person;
          insert into person_statutory (person_id, date_of_birth, legal_sex) select id, date '1990-01-01', 'x' from person;
          insert into person_special_category (person_id, category, value, purpose)
            select id, 'ethnicity', '"x"', 'equality_monitoring' from person;
          insert into person_bank_account (person_id, iban, valid_during)
            select id, 'GB00TEST' || public_id, daterange(current_date - 10, null) from person;
          create role {login} login; grant core_app to {login};""")
        # Every employment gets a pay row of its own (the seed has pay for some), so pay is seen or not per person.
        ev0 = new_event(db, db.val("select id from employment order by worker_number limit 1"))
        db.sql(f"""insert into compensation (employment_id, component, amount, currency, frequency, valid_during, event_id)
          select id, 'leak_suite', 1, 'USD', 'annual', daterange(current_date - 10, null), {ev0} from employment""")
        w = World(db, login)
        # Manager: whoever holds SUP-002's manager position, scope org_subtree on that position's own org.
        mgr_pos = db.val("select manager_position_id from org_unit where org_type = 'supervisory' and code = 'SUP-002'")
        mgr = db.val(f"select person_id from worker_current where position_id = '{mgr_pos}'")
        team = subtree_people(db, 'SUP-002')
        mgr_org = db.val(f"select supervisory_org_id from position where id = '{mgr_pos}'")
        mgr_scope = set(db.val(f"""with recursive t(id) as (select '{mgr_org}'::uuid union all select o.id from org_unit o join t on o.parent_id = t.id)
          select string_agg(e.person_id::text, ' ') from worker_current wc join employment e on e.id = wc.id
          where wc.supervisory_org_id in (select id from t)""").split())
        assert team <= mgr_scope
        everyone = set(db.val('select string_agg(id::text, \' \') from person').split())
        # Role holders and targets are people holding exactly one position today. The HR-023 cases in the seed add
        # people who hold none (a leaver, a pre-hire) or two (concurrent employments), and a role hangs on a position.
        placed = set(db.val('''select string_agg(person_id::text, ' ') from (select person_id from worker_current
          where position_id is not null and status = 'active' group by person_id having count(*) = 1) x''').split())
        outside = sorted((everyone - mgr_scope) & placed)
        t_in = sorted(team - {mgr})[0]
        t_out = outside[0]
        # Other role holders come from outside the manager's subtree, so their scopes are independent of it.
        hrp, hra, pay, pm, sec, plain = outside[1:7]
        expired_holders = outside[7:14]
        sup002 = db.val("select id from org_unit where org_type = 'supervisory' and code = 'SUP-002'")
        # A PSA team with t_in as member: the project manager runs it but is not t_in's line manager.
        team_org = db.val(f"""insert into org_unit (org_type, code, name) values ('team', 'PRJ-LEAK', 'Leak suite project team') returning id""")
        emp_in = db.val(f"select id from employment where person_id = '{t_in}'")
        ev = new_event(db, emp_in)
        db.sql(f"""insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id)
          values ('{emp_in}', '{team_org}', 'team', daterange(current_date - 1, null), {ev})""")
        db.sql(f"""insert into role_assignment (position_id, role_code, scope, org_unit_id) values
          ('{mgr_pos}', 'manager', 'org_subtree', null),
          ('{position_of(db, hrp)}', 'hr_partner', 'org_subtree', '{sup002}'),
          ('{position_of(db, hra)}', 'hr_admin', 'all', null),
          ('{position_of(db, pay)}', 'payroll_admin', 'all', null),
          ('{position_of(db, pm)}', 'project_manager', 'org', '{team_org}'),
          ('{position_of(db, sec)}', 'security_admin', 'all', null)""")
        scope = {'manager': mgr_scope, 'hr_partner': team, 'hr_admin': everyone, 'payroll_admin': everyone,
                 'project_manager': {t_in}, 'security_admin': everyone}
        for role, person in [('employee_self', plain), ('manager', mgr), ('hr_partner', hrp), ('hr_admin', hra),
                             ('payroll_admin', pay), ('project_manager', pm), ('security_admin', sec)]:
            roles = [('employee_self', {person}), ('all_staff', everyone)]
            if role != 'employee_self':
                roles.append((role, scope[role]))
            w.viewers[role] = {'person': person, 'roles': roles, 'role': role}
        # The same roles on other positions, but expired yesterday: their holders keep only the implicit roles.
        for role, person in zip([r for r in EXPECTED_GRANTS if r not in ('employee_self', 'all_staff')], expired_holders):
            db.sql(f"""insert into role_assignment (position_id, role_code, scope, org_unit_id, valid_during)
              values ('{position_of(db, person)}', '{role}', 'all', null, daterange(current_date - 30, current_date))""")
            w.viewers[f'{role}:expired'] = {'person': person, 'role': role,
                                            'roles': [('employee_self', {person}), ('all_staff', everyone)]}
        w.t_in, w.t_out, w.team_org, w.mgr_pos, w.mgr = t_in, t_out, team_org, mgr_pos, mgr
        w.spare = outside[14:]          # people holding no role, for tests that add one
        yield w
    finally:
        if given:
            # The login holds nothing but its membership of core_app, so it can go while the database stays.
            run('psql', '-X', '-q', '-d', name, '-c', f'drop owned by {login}', check=False)
        else:
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def expected(w, viewer, target, cls):
    return any(cls in EXPECTED_GRANTS[r] and target in s for r, s in w.viewers[viewer]['roles'])


def test_leak_suite(world):
    w = world
    cases, wrong = [], []
    for viewer, v in w.viewers.items():
        targets = {'self': v['person'], 'in_scope': w.t_in, 'out_of_scope': w.t_out}
        for cls in CLASSES:
            for kind, target in targets.items():
                for agent in (None, AGENT):
                    # SEC-010 (0048): an agent session never reads a walled class, whatever its person may.
                    exp = expected(w, viewer, target, cls) and not (agent and cls in WALLED)
                    got = w.visible(viewer, target, cls, agent)
                    explain = json.loads(w.as_person(v['person'], f"select explain_access('{target}', '{CLASSES[cls][0]}.x');", agent)
                                         .stdout.strip().splitlines()[-1])
                    case = {'role': viewer, 'class': cls, 'target': kind, 'as': f'agent:{agent}' if agent else 'person',
                            'expected': exp, 'actual': got, 'explain_access': explain['allowed']}
                    cases.append(case)
                    if got != exp or explain['allowed'] != got:
                        wrong.append(case)
    # Coverage: each role has a positive and a negative case for every class it is granted, and a negative
    # case for every class it is not.
    # Signed in as nobody (no token, or a token for no person): the one negative case 'internal' can have,
    # since every signed-in person reads the directory.
    for claims in ('', json.dumps({'sub': str(uuid.uuid4())})):
        for cls, (table, _) in CLASSES.items():
            setc = f"set local request.jwt.claims = '{claims}';" if claims else ''
            n = w.db.sql(f'begin; set local role {w.login}; {setc} select count(*) from {table}; rollback;').stdout.strip()
            case = {'role': 'nobody', 'class': cls, 'target': 'everyone', 'as': 'unknown sub' if claims else 'no token',
                    'expected': False, 'actual': n != '0', 'explain_access': False}
            cases.append(case)
            if n != '0':
                wrong.append(case)
    # Coverage per role and class: positive and negative cases, counting the role's expired holder and nobody.
    coverage = {}
    for role in [r for r in EXPECTED_GRANTS if r != 'all_staff']:
        for cls in CLASSES:
            mine = [c for c in cases if c['role'] in (role, f'{role}:expired', 'nobody') and c['class'] == cls]
            coverage[f'{role}/{cls}'] = {'positive': sum(c['actual'] for c in mine), 'negative': sum(not c['actual'] for c in mine)}
    write_report(cases, wrong, coverage)
    assert not wrong, f'{len(wrong)} of {len(cases)} cases differ from the expected matrix, e.g. {wrong[:3]}'
    for key, cov in coverage.items():
        role, cls = key.split('/')
        assert cov['negative'] > 0, f'{key} has no negative case'
        if cls in EXPECTED_GRANTS[role]:
            assert cov['positive'] > 0, f'{key} has no positive case'


def write_report(cases, wrong, coverage):
    out = os.environ.get('LEAK_REPORT_DIR') or tempfile.mkdtemp(prefix='leak_report_')
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'leak_report.json'), 'w') as f:
        json.dump({'cases': cases, 'failures': wrong, 'coverage': coverage}, f, indent=1)
    lines = ['# Core access leak suite (SEC-005)', '',
             f'{len(cases)} cases, {len(wrong)} failures. Each role signs in as a person and as an agent acting for',
             'that person, and reads each sensitivity class for itself, an in-scope person and an out-of-scope person.', '',
             '| Role / class | Rows seen | Rows denied |', '|---|---|---|']
    lines += [f'| {k} | {v["positive"]} | {v["negative"]} |' for k, v in coverage.items()]
    if wrong:
        lines += ['', '## Failures', ''] + [f'- {c}' for c in wrong]
    with open(os.path.join(out, 'leak_report.md'), 'w') as f:
        f.write('\n'.join(lines) + '\n')


def test_project_manager_who_is_not_line_manager_gets_no_sensitive_class(world):
    w = world
    pm = w.viewers['project_manager']['person']
    assert w.db.val(f"""select count(*) from worker_current wc join employment e on e.id = wc.id
      join worker_current m on m.id = wc.manager_employment_id where e.person_id = '{w.t_in}' and m.person_id = '{pm}'""") == '0'
    assert w.visible('project_manager', w.t_in, 'internal')                # the directory row, yes
    for cls in ('contact', 'employment', 'gov_id', 'statutory', 'special_category'):
        assert not w.visible('project_manager', w.t_in, cls), cls
    # Pay and bank are core tables now (HR-002, SEC-030): the project manager holds no grant on either.
    for cls in ('compensation', 'bank'):
        assert not w.visible('project_manager', w.t_in, cls), cls
    for field in ('person_identity.id_value', 'person_statutory.date_of_birth', 'person_special_category.value',
                  'compensation.amount', 'person_bank_account.iban'):
        r = w.as_person(pm, f"select explain_access('{w.t_in}', '{field}') ->> 'reason';")
        assert r.stdout.strip().splitlines()[-1] == 'no grant', field


def test_explain_access_names_role_scope_and_class(world):
    w = world
    r = w.as_person(w.viewers['manager']['person'], f"select explain_access('{w.t_in}', 'person_contact.phone');")
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got['allowed'] and got['class'] == 'contact'
    assert {'role': 'manager', 'scope': 'org_subtree'}.items() <= got['grants'][0].items()


def test_own_row_through_auth_user_id(world):
    w = world
    me = w.viewers['employee_self']['person']
    assert w.visible('employee_self', me, 'special_category')
    assert not w.visible('employee_self', w.t_in, 'special_category')
    # No claims, or a sub that matches no person: nothing at all.
    r = w.db.sql(f"begin; set local role {w.login}; select count(*) from person; rollback;")
    assert r.stdout.strip() == '0'
    r = w.db.sql(f"""begin; set local role {w.login}; set local request.jwt.claims = '{{"sub":"{uuid.uuid4()}"}}';
      select count(*) from person; rollback;""")
    assert r.stdout.strip() == '0'


def test_moving_out_of_a_position_moves_the_access(world):
    w = world
    before = w.visible('manager', w.t_in, 'contact')
    successor = w.viewers['employee_self']['person']
    assert before and not w.visible('employee_self', w.t_in, 'contact')
    emp_m = w.db.val(f"select id from employment where person_id = '{w.mgr}'")
    emp_s = w.db.val(f"select id from employment where person_id = '{successor}'")
    spare = w.db.val(f"select position_id from worker_current where person_id = '{successor}'")
    ev = new_event(w.db, emp_m, 'job.changed')
    # Swap positions: the old manager takes the successor's position and the successor takes the manager's.
    # No role_assignment row changes.
    roles_before = w.db.val('select count(*), md5(string_agg(id::text, \',\' order by id)) from role_assignment')
    w.db.sql(f"""begin;
      update assignment set recorded_during = tstzrange(lower(recorded_during), now())
        where employment_id in ('{emp_m}', '{emp_s}') and upper_inf(recorded_during);
      insert into assignment (employment_id, position_id, supervisory_org_id, valid_during, event_id)
        select '{emp_m}', id, supervisory_org_id, daterange(current_date - 1, null), {ev} from position where id = '{spare}';
      insert into assignment (employment_id, position_id, supervisory_org_id, valid_during, event_id)
        select '{emp_s}', id, supervisory_org_id, daterange(current_date - 1, null), {ev} from position where id = '{w.mgr_pos}';
      commit;""")
    try:
        assert w.db.val('select count(*), md5(string_agg(id::text, \',\' order by id)) from role_assignment') == roles_before
        assert not w.visible('manager', w.t_in, 'contact'), 'old manager kept access'
        assert w.visible('employee_self', w.t_in, 'contact'), 'successor did not gain access'
    finally:
        w.db.sql(f"""begin;
          delete from assignment where event_id = {ev};
          update assignment set recorded_during = tstzrange(lower(recorded_during), null)
            where employment_id in ('{emp_m}', '{emp_s}') and id = (select max(id) from assignment a2 where a2.employment_id = assignment.employment_id);
          commit;""")
    assert w.visible('manager', w.t_in, 'contact')


def test_core_app_appends_events_as_itself(world):
    w = world
    me = w.viewers['employee_self']['person']
    emp = w.db.val(f"select id from employment where person_id = '{me}'")
    # SEC-028: core_app appends through core_append_event; who, which agent and when come from the token.
    ok = w.as_person(me, f"""select set_config('t.ev', core_append_event('note.added', 'employment', '{emp}')::text, true);
      insert into outbox (topic, event_id, subject_id) values ('note.added', current_setting('t.ev')::bigint, '{emp}');""")
    assert ok.returncode == 0, ok.stderr
    ok = w.as_person(me, f"""select set_config('t.id', core_append_event('note.added', 'employment', '{emp}')::text, true);
      select via_agent, actor_person_id from event_log where id = current_setting('t.id')::bigint;""", agent=AGENT)
    assert ok.returncode == 0 and ok.stdout.strip().splitlines()[-1] == f'{AGENT}|{me}', ok.stdout + ok.stderr
    # A direct insert is refused, whatever it claims.
    for bad in (f"'{w.t_in}', null", f"'{me}', 'someone-else'", f"'{me}', null"):
        r = w.as_person(me, f"""insert into event_log (event_type, subject_type, subject_id, actor_person_id, via_agent)
          values ('note.added', 'employment', '{emp}', {bad});""", agent=AGENT if 'someone' in bad else None)
        assert r.returncode != 0 and 'permission denied' in r.stderr, bad


def test_tasks_are_seen_and_decided_only_by_their_people(world):
    w = world
    me, other = w.viewers['employee_self']['person'], w.viewers['hr_admin']['person']
    inst = w.db.val(f"""insert into bp_instance (bp_type, bp_version, initiator_person_id, input)
      select bp_type, version, '{other}', '{{}}' from bp_definition limit 1 returning id""")
    task = w.db.val(f"""insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id)
      values ('{inst}', 'approve', 'approval', '{me}') returning id""")
    seen = lambda p: w.as_person(p, f"select count(*) from bp_task where id = '{task}';").stdout.strip().splitlines()[-1]
    assert seen(me) == '1' and seen(other) == '1' and seen(w.t_out) == '0'
    # SEC-028: no direct update; the assignee decides through core_decide_task, the other person cannot.
    r = w.as_person(me, f"update bp_task set assignee_person_id = '{w.t_out}' where id = '{task}';")
    assert 'permission denied' in r.stderr
    r = w.as_person(other, f"select core_decide_task('{task}', 'approved');")
    assert r.returncode != 0 and 'assigned to you' in r.stderr
    r = w.as_person(me, f"select core_decide_task('{task}', 'approved');")
    assert r.returncode == 0 and task in r.stdout, r.stderr


def test_security_admin_manages_roles_and_nobody_else(world):
    w = world
    q = "select count(*) from role_assignment;"
    assert w.as_person(w.viewers['security_admin']['person'], q).stdout.strip().splitlines()[-1] != '0'
    assert w.as_person(w.viewers['hr_admin']['person'], q).stdout.strip().splitlines()[-1] == '0'
    r = w.as_person(w.viewers['hr_admin']['person'], f"""insert into role_assignment (position_id, role_code, scope)
      select position_id, 'hr_admin', 'all' from worker_current limit 1;""")
    assert 'row-level security' in r.stderr


def test_supabase_setup_removes_default_grants(world):
    w = world
    db = w.db
    for r in ('anon', 'authenticated'):
        db.sql(f"do $$ begin if not exists (select 1 from pg_roles where rolname = '{r}') then create role {r} nologin; end if; end $$;")
    # What Supabase does to every table in public.
    db.sql("grant all on all tables in schema public to anon, authenticated; grant all on all sequences in schema public to anon, authenticated;")
    run('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db.name, '-f', os.path.join(CORE, 'supabase', 'setup.sql'))
    direct = db.val("""select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace,
        aclexplode(c.relacl) a where n.nspname = current_schema() and a.grantee in ('anon'::regrole, 'authenticated'::regrole)""")
    assert direct == '0'
    truncatable = db.val("""select string_agg(relname, ',') from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname = current_schema() and c.relkind = 'r'
        and (has_table_privilege('authenticated', c.oid, 'TRUNCATE') or has_table_privilege('anon', c.oid, 'SELECT'))""")
    assert truncatable == ''
    assert db.val("select pg_has_role('authenticated', 'core_app', 'member')") == 't'


# SEC-031: date of birth and legal sex (statutory) are split from ethnicity, disability and gender identity
# (special_category), each value says who declared it, and every version is kept.

def last(r):
    assert r.returncode == 0, r.stderr
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''


def test_payroll_reads_date_of_birth_and_legal_sex_but_no_special_category(world):
    w = world
    pay = w.viewers['payroll_admin']['person']
    assert last(w.as_person(pay, f"select date_of_birth || ' ' || legal_sex from person_statutory where person_id = '{w.t_out}';")) \
        == '1990-01-01 x'
    for table in ('person_special_category', 'person_special_category_history'):
        # Their own answers only (employee_self), nobody else's.
        assert last(w.as_person(pay, f"select count(*) from {table} where person_id <> '{pay}';")) == '0', table
    assert last(w.as_person(pay, f"select explain_access('{w.t_out}', 'person_special_category.value') ->> 'reason';")) == 'no grant'
    # Payroll reads but never changes them.
    r = w.as_person(pay, f"select person_set_statutory('{w.t_out}', '1990-01-01', 'not_known');")
    assert r.returncode != 0 and 'no write access' in r.stderr


def test_legal_sex_and_gender_identity_are_separate_fields_in_separate_tables(world):
    cols = lambda t: set(world.db.val(f"select string_agg(column_name, ' ') from information_schema.columns where table_name = '{t}'").split())
    assert 'legal_sex' in cols('person_statutory') and 'gender' not in cols('person_statutory')
    assert world.db.val("select pg_get_constraintdef(oid) from pg_constraint where conname = 'person_special_category_category_check'") \
        .count('gender_identity') == 1
    assert world.db.val("select to_regclass('person_sensitive')") == ''


def test_self_declared_answer_is_stamped_and_kept_in_history(world):
    w = world
    me = w.viewers['employee_self']['person']
    r = w.as_person(me, f"""
      select person_set_special_category('{me}', 'disability', '{{"adjustment": "screen reader"}}', false, 'reasonable_adjustment');
      select person_set_special_category('{me}', 'disability', null, true, 'reasonable_adjustment');
      select (declared_by = '{me}')::text || ' ' || (declared_at > now() - interval '1 minute')::text || ' ' || prefer_not_to_say::text
        from person_special_category where person_id = '{me}' and category = 'disability';
      select string_agg(change || ':' || prefer_not_to_say::text || ':' || (declared_by = '{me}')::text, ',' order by id)
        from person_special_category_history where person_id = '{me}' and category = 'disability';""")
    lines = r.stdout.strip().splitlines()
    assert r.returncode == 0, r.stderr
    assert lines[-2] == 'true true true'                                     # stamped from the session
    assert lines[-1] == 'insert:false:true,update:true:true'
    # "Prefer not to say" holds no value, and an answer must have one.
    r = w.as_person(me, f"""select person_set_special_category('{me}', 'gender_identity', '"x"', true, 'equality_monitoring');""")
    assert r.returncode != 0 and 'check constraint' in r.stderr


def test_statutory_changes_go_through_hr_and_history_only_grows(world):
    w = world
    me = w.viewers['employee_self']['person']
    hrp = w.viewers['hr_admin']['person']
    # The person reads their own date of birth but cannot change it.
    assert last(w.as_person(me, f"select count(*) from person_statutory where person_id = '{me}';")) == '1'
    r = w.as_person(me, f"select person_set_statutory('{me}', '1980-01-01', 'x', 'self');")
    assert r.returncode != 0 and 'no write access' in r.stderr
    r = w.as_person(hrp, f"""select person_set_statutory('{w.t_out}', '1990-01-01', 'female', 'document');
      select string_agg(change || ':' || legal_sex || ':' || source || ':' || coalesce((declared_by = '{hrp}')::text, 'none')
                        || ':' || coalesce(declared_via_agent, 'direct') || ':' || (event_id is not null)::text, ',' order by id)
        from person_statutory_history where person_id = '{w.t_out}';""")
    assert last(r) == 'insert:x:load:none:direct:true,update:female:document:true:direct:true'   # the fixture load says load, with its own event
    # Through an agent, the agent is recorded too; a session can't claim to be a load, or move a row to someone else.
    r = w.as_person(hrp, f"""select person_set_statutory('{w.t_out}', '1990-01-01', 'female', 'hr');
      select declared_via_agent from person_statutory where person_id = '{w.t_out}';""", AGENT)
    assert last(r) == AGENT
    r = w.as_person(hrp, f"""select person_set_statutory('{w.t_out}', '1990-01-01', 'female', 'document');
      select person_set_statutory('{w.t_out}', '1990-01-01', 'female', 'load');""")   # each session rolls back
    assert r.returncode != 0 and 'source load' in r.stderr
    r = w.db.sql(f"update person_special_category set person_id = '{w.t_in}' where person_id = '{w.t_out}';", check=False)
    assert r.returncode != 0 and 'cannot move' in r.stderr                  # even the owner
    for q in (f"update person_statutory_history set legal_sex = 'male' where person_id = '{w.t_out}'",
              f"delete from person_statutory_history where person_id = '{w.t_out}'",
              'truncate person_special_category_history'):
        r = w.db.sql(q + ';', check=False)                                   # even the owner
        assert r.returncode != 0 and 'append-only' in r.stderr, q
    r = w.as_person(hrp, 'delete from person_special_category;')
    assert r.returncode != 0 and 'permission denied' in r.stderr          # no delete: a withdrawal is an update, kept in history


# ---------------------------------------------------------------------------------------------------------------
# SEC-030: the segment scope and explain_access for people the caller cannot see.

def _job_profile(db, person):
    return db.val(f"""select jp.code from worker_current wc join job_profile jp on jp.id = wc.job_profile_id
      where wc.person_id = '{person}' limit 1""")


def test_segment_scope_reaches_only_people_in_the_segment(world):
    w = world
    holder = w.spare[0]
    jp = _job_profile(w.db, w.t_in)
    assert jp, 'the in-scope person needs a job profile'
    other = w.db.val(f"""select wc.person_id from worker_current wc join job_profile jp on jp.id = wc.job_profile_id
      where jp.code <> '{jp}' and wc.status = 'active' and wc.person_id <> '{holder}'
        and wc.person_id not in (select wc2.person_id from worker_current wc2 join job_profile j2 on j2.id = wc2.job_profile_id
                                 where j2.code = '{jp}') limit 1""")
    seg = json.dumps({'job_profile': [jp]})
    w.db.sql(f"""insert into role_assignment (position_id, role_code, scope, segment)
      values ('{position_of(w.db, holder)}', 'payroll_admin', 'segment', '{seg}')""")
    w.viewers['payroll_admin:segment'] = {'person': holder, 'role': 'payroll_admin', 'roles': []}
    try:
        for agent in (None, AGENT):
            for cls in ('compensation', 'bank', 'gov_id', 'employment'):
                # SEC-010: an agent session never reads bank or gov_id, segment roles included.
                assert w.visible('payroll_admin:segment', w.t_in, cls, agent) == (not (agent and cls in WALLED)), (cls, agent)
                assert not w.visible('payroll_admin:segment', other, cls, agent), (cls, agent)  # negative
            # Classes payroll is not granted stay closed inside the segment too.
            for cls in ('contact', 'special_category'):
                assert not w.visible('payroll_admin:segment', w.t_in, cls, agent), (cls, agent)
        got = json.loads(w.as_person(holder, f"select explain_access('{w.t_in}', 'compensation.amount');").stdout.strip().splitlines()[-1])
        assert got['allowed'] and {'role': 'payroll_admin', 'scope': 'segment'}.items() <= got['grants'][0].items()
        # The matcher is not callable by a session: it would tell anyone any worker's grade, job and location.
        for viewer in (holder, w.viewers['employee_self']['person']):
            r = w.as_person(viewer, f"""select core_segment_match('{other}', '{seg}');""")
            assert r.returncode != 0 and 'permission denied' in r.stderr, r.stderr
            r = w.as_person(viewer, "select * from core_my_segment_grants();")
            assert r.returncode != 0 and 'permission denied' in r.stderr, r.stderr
        # A segment role starts and approves no process, and is not the role for core_has_role.
        r = w.as_person(holder, "select core_has_role('payroll_admin');")
        assert r.stdout.strip().splitlines()[-1] == 'f'
    finally:
        w.db.sql(f"delete from role_assignment where scope = 'segment' and position_id = '{position_of(w.db, holder)}'")
        w.viewers.pop('payroll_admin:segment', None)
    # With the role gone, the holder is back to the directory and their own record.
    r = w.as_person(holder, f"select count(*) from compensation where {w.where('compensation', w.t_in)};")
    assert r.stdout.strip().splitlines()[-1] == '0'


def test_segment_matches_every_key_and_fails_closed(world):
    w = world
    holder = w.spare[1]
    jp = _job_profile(w.db, w.t_in)
    pos = position_of(w.db, holder)

    def sees(seg):
        w.db.sql(f"""delete from role_assignment where scope = 'segment' and position_id = '{pos}';
          insert into role_assignment (position_id, role_code, scope, segment) values ('{pos}', 'hr_admin', 'segment', '{json.dumps(seg)}')""")
        r = w.as_person(holder, f"select count(*) from person_bank_account where person_id = '{w.t_in}';")
        return r.stdout.strip().splitlines()[-1] != '0'

    try:
        assert sees({'job_profile': [jp, 'NO-SUCH-PROFILE']})                   # any value of a key
        assert not sees({'job_profile': ['NO-SUCH-PROFILE']})
        assert not sees({'job_profile': [jp], 'worker_type': ['no_such_type']})  # every key must match
        # A segment hr_admin is not an hr_admin for org and position set-up.
        r = w.as_person(holder, "insert into org_unit (org_type, code, name) values ('team', 'SEG-NO', 'x');")
        assert r.returncode != 0 and 'row-level security' in r.stderr
        # Finance's approval routing segment (FIN-021) is accepted and opens no data.
        w.db.sql(f"""delete from role_assignment where scope = 'segment' and position_id = '{pos}';
          insert into role_assignment (position_id, role_code, scope, segment)
          values ('{pos}', 'hr_admin', 'segment', '{json.dumps({'dimension_value_id': str(uuid.uuid4())})}')""")
        r = w.as_person(holder, f"select count(*) from person_bank_account where person_id = '{w.t_in}';")
        assert r.stdout.strip().splitlines()[-1] == '0'
    finally:
        w.db.sql(f"delete from role_assignment where scope = 'segment' and position_id = '{pos}'")
    # Badly shaped segments are refused by the table, and other scopes may not carry one.
    for scope, seg, org in [('segment', None, 'null'), ('segment', {}, 'null'), ('segment', {'salary': ['x']}, 'null'),
                            ('segment', {'job_profile': []}, 'null'), ('segment', {'job_profile': 'X'}, 'null'),
                            ('segment', {'job_profile': [1]}, 'null'), ('all', {'job_profile': [jp]}, 'null'),
                            ('segment', {'dimension_value_id': 'x', 'job_profile': [jp]}, 'null'),
                            ('segment', {'dimension_value_id': ['x']}, 'null'), ('segment', ['job_profile'], 'null'),
                            ('segment', 'x', 'null'), ('segment', {'job_profile': {'a': 1}}, 'null'),
                            ('segment', {'job_profile': [jp]}, f"'{w.team_org}'")]:
        segv = 'null' if seg is None else f"'{json.dumps(seg)}'"
        r = w.db.sql(f"""insert into role_assignment (position_id, role_code, scope, segment, org_unit_id)
          values ('{pos}', 'hr_admin', '{scope}', {segv}, {org})""", check=False)
        assert r.returncode != 0 and 'role_assignment_segment_shape' in r.stderr, (scope, seg, org, r.stderr)


def test_explain_access_refuses_a_person_the_caller_cannot_see(world):
    w = world
    me = w.viewers['manager']['person']
    for target in (str(uuid.uuid4()), w.team_org):   # not a person at all
        r = w.as_person(me, f"select explain_access('{target}', 'compensation.amount') ->> 'reason';")
        assert r.stdout.strip().splitlines()[-1] == 'person not visible', target
    # No person behind the token: refused for a real person too, with the same answer.
    for claims in ('', json.dumps({'sub': str(uuid.uuid4())})):
        setc = f"set local request.jwt.claims = '{claims}';" if claims else ''
        r = w.db.sql(f"""begin; set local role {w.login}; {setc}
          select explain_access('{w.t_in}', 'person_contact.phone') ->> 'reason'; rollback;""")
        assert r.stdout.strip().splitlines()[-1] == 'person not visible'
    # A real person outside the caller's directory (no all_staff grant in this transaction): the same answer.
    auth = w.db.val(f"select auth_user_id from person where id = '{me}'")
    r = w.db.sql(f"""begin; delete from role_class_grant where role_code = 'all_staff';
      set local role {w.login}; set local request.jwt.claims = '{{"sub":"{auth}"}}';
      select explain_access('{w.t_out}', 'person.preferred_name') ->> 'reason'; rollback;""")
    assert r.stdout.strip().splitlines()[-1] == 'person not visible'
    # A visible person still gets the chain.
    r = w.as_person(me, f"select explain_access('{w.t_in}', 'compensation.amount') ->> 'allowed';")
    assert r.stdout.strip().splitlines()[-1] == 'true'


def test_bank_writes_go_through_the_command_with_an_event_and_history(world):
    w = world
    me = w.viewers['employee_self']['person']

    def set_bank(viewer_person, target, iban, days=0, agent=None, account='null'):
        # Committed (as_person rolls back), so the event and history can be checked afterwards.
        auth = w.db.val(f"select auth_user_id from person where id = '{viewer_person}'")
        claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
        # SEC-046: sooner than 5 days needs an urgent reason.
        urgent = ", 'test: correcting a wrong account before pay day'" if days < 5 else ''
        return w.db.sql(f"""begin; set local role {w.login}; set local request.jwt.claims = '{claims}';
          select person_set_bank_account('{target}', {iban}, null, {account}, current_date + {days}{urgent}); commit;""", check=False)

    hra = w.viewers['hr_admin']['person']
    # A person's own account changes only on the self-service page (HR-011, 0042: fresh sign-in and a code).
    r = set_bank(me, me, "'GB00SELF'")
    assert r.returncode != 0 and '/me/bank' in r.stderr
    r = set_bank(hra, me, "'GB00OWN'")
    assert r.returncode == 0, r.stderr                                           # the HR administrator, for them
    ev = r.stdout.strip().splitlines()[-1]
    got = w.db.val(f"""select subject_type || '|' || (payload ->> 'table') || '|' || (payload::text like '%GB00OWN%')
      from event_log where id = {ev}""")
    assert got == 'person_detail|person_bank_account|false', got                 # an event, with no value in it
    assert w.db.val(f"""select string_agg(change || ':' || coalesce(iban, '-'), ',' order by id)
      from person_bank_account_history where person_id = '{me}'""").endswith('update:GB00TEST' + w.db.val(
        f"select public_id from person where id = '{me}'") + ',insert:GB00OWN')
    assert set_bank(w.viewers['hr_admin']['person'], w.t_out, "'GB00HR'", 5).returncode == 0
    # A planned change is not overwritten, and the past is not rewritten.
    r = set_bank(hra, me, "'GB00AGAIN'")
    assert r.returncode != 0 and 'already set' in r.stderr
    r = set_bank(hra, me, "'GB00PAST'", -1)
    assert r.returncode != 0 and 'today or later' in r.stderr
    # An agent never changes bank details, even the person's own (SEC-002).
    r = set_bank(me, me, "'GB00AGENT'", 30, agent=AGENT)
    assert r.returncode != 0 and 'agent session' in r.stderr
    # Payroll reads bank details but may not change them (separation of duties, 0021); others have no grant.
    for viewer in ('payroll_admin', 'manager', 'hr_partner', 'project_manager', 'security_admin', 'employee_self'):
        r = set_bank(w.viewers[viewer]['person'], w.t_in, "'GB00NO'", 40)
        assert r.returncode != 0 and 'no write access' in r.stderr, viewer
    # No direct writes, and an account needs a number.
    for q in (f"insert into person_bank_account (person_id, iban, valid_during) values ('{me}', 'X', daterange(current_date + 50, null));",
              f"update person_bank_account set iban = 'X' where person_id = '{me}';"):
        r = w.as_person(me, q)
        assert r.returncode != 0 and 'permission denied' in r.stderr, q
    r = set_bank(w.viewers['hr_admin']['person'], w.t_in, 'null', 60)
    assert r.returncode != 0 and 'person_bank_account_number' in r.stderr
    # History only grows, for the owner too.
    r = w.db.sql(f"update person_bank_account_history set iban = 'X' where person_id = '{me}'", check=False)
    assert r.returncode != 0 and 'append-only' in r.stderr
    # Two accounts for one day are refused by the table itself.
    r = w.db.sql(f"""insert into person_bank_account (person_id, iban, valid_during)
      values ('{me}', 'GB00TWO', daterange(current_date + 1, current_date + 2))""", check=False)
    assert r.returncode != 0 and 'person_bank_account_one_at_a_time' in r.stderr
    # A planned or same-day account (wrong or fraudulent) is taken back, with an event, and the one before runs on.
    assert set_bank(hra, me, "'GB00LATER'", 20).returncode == 0
    r = w.as_person(me, f"select person_cancel_bank_change('{me}', current_date + 20);", AGENT)
    assert r.returncode != 0 and 'agent session' in r.stderr
    r = w.as_person(w.viewers['payroll_admin']['person'], f"select person_cancel_bank_change('{me}', current_date + 20);")
    assert r.returncode != 0 and 'no write access' in r.stderr
    before = int(w.db.val("select count(*) from event_log where payload ->> 'table' = 'person_bank_account'"))
    r = w.db.sql(f"""begin; set local role {w.login}; set local request.jwt.claims = '{json.dumps({'sub': w.db.val(f"select auth_user_id from person where id = '{hra}'")})}';
      select person_cancel_bank_change('{me}', current_date); commit;""", check=False)
    assert r.returncode == 0, r.stderr
    assert int(w.db.val("select count(*) from event_log where payload ->> 'table' = 'person_bank_account'")) > before
    assert w.db.val(f"""select string_agg(coalesce(iban, '-') || ':' || upper_inf(valid_during), ',' order by lower(valid_during))
      from person_bank_account where person_id = '{me}'""") == 'GB00TEST' + w.db.val(f"select public_id from person where id = '{me}'") + ':true'
    assert w.db.val(f"""select count(*) from person_bank_account_history where person_id = '{me}' and change = 'delete'
      and event_id is not null""") == '2'
    r = w.as_person(hra, f"select person_cancel_bank_change('{me}', current_date - 1);")
    assert r.returncode != 0 and 'today or later' in r.stderr
    # A cancel from a day no account starts on still leaves an account running (the one before the first removed).
    other = w.viewers['manager']['person']
    assert set_bank(hra, other, "'GB00B'", 10).returncode == 0
    assert set_bank(hra, other, "'GB00C'", 20).returncode == 0
    for frm in (15, 0):
        r = w.db.sql(f"""begin; set local role {w.login}; set local request.jwt.claims = '{json.dumps({'sub': w.db.val(f"select auth_user_id from person where id = '{hra}'")})}';
          select person_cancel_bank_change('{other}', current_date + {frm}); commit;""", check=False)
        assert r.returncode == 0, r.stderr
        assert w.db.val(f"select count(*) from person_bank_account where person_id = '{other}' and upper_inf(valid_during)") == '1', frm
    assert w.db.val(f"select iban from person_bank_account where person_id = '{other}' and upper_inf(valid_during)").startswith('GB00TEST')
    # person_detail_restore does not put an old account back, for anyone.
    bank_ev = w.db.val(f"""select max(id) from event_log where payload ->> 'table' = 'person_bank_account'
      and subject_id = '{me}' and payload ->> 'change' = 'update'""")
    for who in (me, hra):
        r = w.as_person(who, f"select person_detail_restore({bank_ev});")
        assert r.returncode != 0 and 'no change' in r.stderr, who


def test_a_segment_role_reads_but_never_writes_or_acts(world):
    w = world
    holder = w.spare[3]
    jp = _job_profile(w.db, w.t_in)
    pos = position_of(w.db, holder)
    w.db.sql(f"""insert into role_assignment (position_id, role_code, scope, segment)
      values ('{pos}', 'hr_admin', 'segment', '{json.dumps({'job_profile': [jp]})}')""")
    try:
        r = w.as_person(holder, f"select count(*) from person_bank_account where person_id = '{w.t_in}';")
        assert r.stdout.strip().splitlines()[-1] != '0'                           # reads
        for q in (f"select core_can('{w.t_in}', 'bank');", f"select core_can('{w.t_in}', 'contact', true);",
                  "select core_has_role('hr_admin');"):
            assert w.as_person(holder, q).stdout.strip().splitlines()[-1] == 'f', q   # the process checks ignore it
        r = w.as_person(holder, f"select person_set_bank_account('{w.t_in}', 'GB00SEG', null, null, current_date + 70);")
        assert r.returncode != 0 and 'no write access' in r.stderr                # never writes
        r = w.as_person(holder, f"select person_set_contact('{w.t_in}', null, 'x@example.test', null);")
        assert r.returncode != 0 and 'no write access' in r.stderr
    finally:
        w.db.sql(f"delete from role_assignment where scope = 'segment' and position_id = '{pos}'")


def test_every_segment_key_has_a_positive_case(world):
    w = world
    holder = w.spare[4]
    pos = position_of(w.db, holder)
    # The seed leaves some job attributes empty: fill every one on the person's current job and location.
    w.db.sql(f"""update job_profile set management_level = coalesce(management_level, 'ML-LEAK'),
        job_level = coalesce(job_level, 'JL-LEAK'), pay_grade = coalesce(pay_grade, (select min(code) from pay_grade))
      where id in (select a.job_profile_id from employment e join assignment a on a.employment_id = e.id
                   where e.person_id = '{w.t_in}' and a.valid_during @> current_date and upper_inf(a.recorded_during))""")
    attrs = json.loads(w.db.val(f"""select json_build_object('worker_type', e.worker_type, 'management_level', jp.management_level,
        'job_level', jp.job_level, 'pay_grade', jp.pay_grade, 'job_profile', jp.code, 'location', loc.code)
      from employment e join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
      left join job_profile jp on jp.id = a.job_profile_id left join org_unit loc on loc.id = a.location_id
      where e.person_id = '{w.t_in}' and e.status = 'active' limit 1"""))
    checked = []
    try:
        for key, value in attrs.items():
            if value is None:
                continue
            for seg, want in (({key: [value]}, True), ({key: ['NO-SUCH-' + key]}, False)):
                w.db.sql(f"""delete from role_assignment where scope = 'segment' and position_id = '{pos}';
                  insert into role_assignment (position_id, role_code, scope, segment) values ('{pos}', 'payroll_admin', 'segment', '{json.dumps(seg)}')""")
                r = w.as_person(holder, f"select count(*) from compensation where {w.where('compensation', w.t_in)};")
                assert (r.stdout.strip().splitlines()[-1] != '0') == want, (seg, want)
            checked.append(key)
    finally:
        w.db.sql(f"delete from role_assignment where scope = 'segment' and position_id = '{pos}'")
    assert set(checked) == {'worker_type', 'management_level', 'job_level', 'pay_grade', 'job_profile', 'location'}, checked


def test_role_assignment_writes_work_without_the_core_on_the_search_path(world):
    """pg_restore runs with an empty search_path: the segment shape check must still find its functions."""
    w = world
    schema = w.db.val("select nspname from pg_namespace n join pg_proc p on p.pronamespace = n.oid where p.proname = 'core_segment_valid'")
    pos = position_of(w.db, w.spare[2])
    r = w.db.sql(f"""begin; set local search_path = '';
      insert into {schema}.role_assignment (position_id, role_code, scope, segment)
        values ('{pos}', 'hr_admin', 'segment', '{{"job_profile": ["X"]}}');
      insert into {schema}.role_assignment (position_id, role_code, scope) values ('{pos}', 'manager', 'org_subtree');
      rollback;""", check=False)
    assert r.returncode == 0, r.stderr


def test_no_read_policy_skips_the_segment_aware_check(world):
    """SEC-030: read policies use core_can_read / core_can_employment_read, so segment roles read everywhere alike."""
    bad = world.db.val("""select string_agg(tablename || '.' || policyname, ', ') from pg_policies
      where cmd = 'SELECT' and qual ~ '(^|[^_a-z])core_can(_employment)?\\('""")
    assert not bad, bad


def test_bank_change_requests_follow_the_bank_grants_and_never_show_the_code_hash(world):
    # HR-011 (0042): a pending self-service bank change holds a new account number, so it reads like bank details.
    w = world
    targets = {'self': None, 'in_scope': w.t_in, 'out_of_scope': w.t_out}
    people = {w.t_in, w.t_out} | {v['person'] for v in w.viewers.values()}
    for p in people:
        ev = w.db.val(f"""insert into event_log (event_type, subject_type, subject_id, actor_service)
          values ('person.bank_change_requested', 'person', '{p}', 'seed') returning id""")
        w.db.sql(f"""insert into bank_change_request (person_id, iban, effective_from, first_pay_period, channel, code_hash,
                                                     expires_at, requested_event_id)
          values ('{p}', 'GB00PENDING', current_date + 5, daterange(date_trunc('month', current_date)::date, null), 'phone',
                  'hash', now() + interval '30 minutes', {ev})""")
    try:
        wrong = []
        for viewer, v in w.viewers.items():
            for kind, target in targets.items():
                target = target or v['person']
                for agent in (None, AGENT):
                    exp = expected(w, viewer, target, 'bank') and not agent      # SEC-010: bank is walled from agents
                    r = w.as_person(v['person'], f"select count(*) from bank_change_request where person_id = '{target}';", agent)
                    assert r.returncode == 0, r.stderr
                    if (r.stdout.strip().splitlines()[-1] != '0') != exp:
                        wrong.append((viewer, kind, agent))
        assert not wrong, wrong
        r = w.as_person(w.viewers['hr_admin']['person'], 'select code_hash from bank_change_request limit 1;')
        assert r.returncode != 0 and 'permission denied' in r.stderr
        for q in ("insert into bank_change_request (person_id) values (gen_random_uuid());",
                  "update bank_change_request set status = 'confirmed';", "delete from bank_change_request;"):
            r = w.as_person(w.viewers['hr_admin']['person'], q)
            assert r.returncode != 0 and 'permission denied' in r.stderr, q
    finally:
        w.db.sql("delete from bank_change_request where iban = 'GB00PENDING'")


# SEC-007: the auditor reads every log, the history of the internal and contact classes, the chain and the as-of
# views; the history of the HR-only classes (bank, gov_id, statutory, special_category: SEC-031) stays closed to it.
# It writes nothing, runs no command, and nobody signed in through core_app or core_service can become it.
AUDITOR_HISTORY = {'person_contact_history', 'person_relationship_history'}
AUDITOR_VIEW_HISTORY = {'person_history'}  # through v_person_history_audit, without auth_user_id
HR_ONLY_HISTORY = {'person_bank_account_history', 'person_identity_history', 'person_statutory_history',
                   'person_special_category_history', 'person_pronouns_history'}


def test_the_auditor_reads_every_log_and_history_writes_nothing_and_cannot_be_gained(world):
    w = world
    db = w.db
    aud = f'core_auditor_login_{uuid.uuid4().hex[:8]}'
    db.sql(f'create role {aud} nologin; grant core_auditor to {aud};')
    as_aud = lambda q: db.sql(f'begin; set local role {aud};\n{q}\nrollback;', check=False)
    try:
        history = set(db.val("""select string_agg(relname, ' ') from pg_class
          where relnamespace = current_schema()::regnamespace and relkind = 'r' and relname like '%\\_history'""").split())
        # Every history table is decided: read by the auditor, or HR-only. A new one must be added to one of the two.
        decided = AUDITOR_HISTORY | AUDITOR_VIEW_HISTORY | HR_ONLY_HISTORY
        assert history == decided, history ^ decided
        for t in sorted(HR_ONLY_HISTORY | AUDITOR_VIEW_HISTORY):
            r = as_aud(f'select count(*) from {t};')
            assert r.returncode != 0 and 'permission denied' in r.stderr, t
            assert db.val(f"select count(*) from pg_policies where tablename = '{t}' and 'core_auditor' = any(roles)") == '0', t
        tables = ['event_log', 'sod_audit', 'audit_chain', 'employment', 'employment_status', 'assignment', *sorted(AUDITOR_HISTORY)]
        for t in tables:                                       # every row, as the owner sees them
            assert last(as_aud(f'select count(*) from {t};')) == db.val(f'select count(*) from {t}'), t
        assert int(db.val('select count(*) from person_history')) > 0
        assert last(as_aud('select count(*) from v_person_history_audit;')) == db.val('select count(*) from person_history')
        assert last(as_aud("select count(*) from v_person_history_audit where data ? 'auth_user_id';")) == '0'
        assert int(db.val("select count(*) from person_history where data ? 'auth_user_id'")) > 0
        assert last(as_aud('select count(*) from v_event_audit;')) == db.val('select count(*) from event_log')
        assert last(as_aud('select count(*) from worker_as_of(current_date, now());')) \
            == db.val('select count(*) from worker_as_of(current_date, now())')
        # Nothing it should not: the current personal and pay tables stay closed.
        for t in ('person_contact', 'person_bank_account', 'compensation', 'role_assignment'):
            r = as_aud(f'select count(*) from {t};')
            assert r.returncode != 0 and 'permission denied' in r.stderr, t
        # No write grant on any table, and every write it tries fails.
        writable = db.val(f"""select string_agg(relname, ',') from pg_class where relnamespace = current_schema()::regnamespace
          and relkind in ('r', 'p', 'v') and has_table_privilege('{aud}', oid, 'INSERT, UPDATE, DELETE, TRUNCATE')""")
        assert writable == '', writable
        emp = db.val('select id from employment limit 1')
        for q in (f"insert into event_log (event_type, subject_type, subject_id, actor_service) values ('x', 'employment', '{emp}', 'seed');",
                  "insert into sod_audit (table_name, op) values ('x', 'INSERT');",
                  "update person_history set recorded_during = recorded_during;", "delete from person_history;",
                  "insert into audit_chain (seq, log, row_id, prev_hash, row_hash) values (1e9, 'event_log', 1, '\\x00', '\\x00');",
                  "select core_audit_export_mark(1, '00', 1, repeat('a', 64));",
                  f"select core_append_event('note.added', 'employment', '{emp}');",
                  f"select person_set_contact('{w.t_in}', null, 'x@example.test', null);"):
            r = as_aud(q)
            assert r.returncode != 0, q
        # It cannot be gained: core_app and core_service are not members, and a signed-in session cannot SET ROLE to it
        # or grant it to itself.
        for r in ('core_app', 'core_service', w.login):
            for target in ('core_auditor', 'core_audit_export'):
                assert db.val(f"select pg_has_role('{r}', '{target}', 'member')") == 'f', (r, target)
        # SET ROLE is checked against the signed-in login (session_user), so sign in as the core_app login itself.
        me = w.viewers['employee_self']['person']
        for q in ('set role core_auditor;', 'set role core_audit_export;', 'grant core_auditor to core_app;',
                  f'grant core_auditor to {w.login};'):
            r = db.sql(f'set session authorization {w.login};\n{q}', check=False)
            assert r.returncode != 0 and 'permission denied' in r.stderr, (q, r.stderr)
        r = w.as_person(me, 'select count(*) from audit_chain;')
        assert r.returncode != 0 and 'permission denied' in r.stderr, r.stderr
    finally:
        db.sql(f'drop role if exists {aud};', check=False)


def test_an_auditor_login_is_never_the_owner(world):
    # Core 0055: core_writer_kind used to end in `else 'owner'`, so an auditor login counted as the owner in every
    # owner check. It is now 'auditor'; a login that is also core_app stays 'app'. The probe signs in as the login
    # itself (core_writer_kind reads session_user) and is granted the internal function for the check only.
    db = world.db
    aud = f'core_auditor_kind_{uuid.uuid4().hex[:8]}'
    db.sql(f'create role {aud} nologin; grant core_auditor to {aud}; grant execute on function core_writer_kind() to {aud};')
    kind = lambda: last(db.sql(f'set session authorization {aud};\nselect core_writer_kind();'))
    try:
        assert kind() == 'auditor'
        db.sql(f'grant core_app to {aud};')
        assert kind() == 'app'
        db.sql(f'revoke core_app from {aud}; grant core_loader to {aud};')
        assert kind() == 'loader'
    finally:
        db.sql(f'revoke execute on function core_writer_kind() from {aud}; drop role if exists {aud};', check=False)
    assert db.val("select has_function_privilege('public', 'core_writer_kind()', 'execute')") == 'f'


def test_rpt_views_follow_the_employment_and_pay_grants(world):
    # HR-007 (0044): the rpt views run as the reader. A row shows exactly where the employment does, and pay only
    # where compensation does; a manager's headcount is their subtree.
    w = world
    people = {w.t_in, w.t_out} | {v['person'] for v in w.viewers.values()}
    ids = ','.join(f"'{p}'" for p in people)
    ev = new_event(w.db, w.db.val(f"select id from employment where person_id = '{w.t_in}' limit 1"))
    w.db.sql(f"""insert into compensation (employment_id, component, amount, currency, frequency, valid_during, event_id)
      select e.id, 'base', 50000, 'USD', 'annual', daterange(current_date - 10, null), {ev} from employment e
      where e.person_id in ({ids}) and not exists (select 1 from compensation c where c.employment_id = e.id and c.component = 'base'
        and upper_inf(c.recorded_during) and c.valid_during && daterange(current_date - 10, null))""")
    wrong = []
    for viewer, v in w.viewers.items():
        for kind, target in {'self': v['person'], 'in_scope': w.t_in, 'out_of_scope': w.t_out}.items():
            for agent in (None, AGENT):
                r = w.as_person(v['person'], f"""select count(*) || '|' || count(annual_base_pay) from rpt_headcount
                                                  where person_id = '{target}';""", agent)
                assert r.returncode == 0, r.stderr
                rows, pay = (int(x) for x in r.stdout.strip().splitlines()[-1].split('|'))
                if (rows > 0) != expected(w, viewer, target, 'employment') or \
                   (pay > 0) != (rows > 0 and expected(w, viewer, target, 'compensation')):
                    wrong.append((viewer, kind, agent, rows, pay))
    assert not wrong, wrong
    # The manager's headcount is the employments they may read and nothing more; a plain employee sees only their own.
    r = w.as_person(w.mgr, """select count(*) filter (where not exists (select 1 from employment e where e.id = h.employment_id))
                              || '|' || count(*) from rpt_headcount h;""")
    outside, total = r.stdout.strip().splitlines()[-1].split('|')
    assert outside == '0' and int(total) > 1
    r = w.as_person(w.viewers['employee_self']['person'], 'select count(distinct person_id) from rpt_headcount;')
    assert r.stdout.strip().splitlines()[-1] == '1'
    r = w.as_person(w.viewers['employee_self']['person'], 'select count(*) from rpt_comp_bands;')
    assert int(r.stdout.strip().splitlines()[-1]) <= 1


def test_rpt_absence_movements_and_task_views_leak_nothing(world):
    # HR-007 (0044): the other rpt views, read as a plain employee, a manager and HR, each plainly and as an agent.
    # Absence and movements show a target's rows exactly where the employment shows; the task views show no task the
    # reader could not read in bp_task. One session per reader keeps this quick (the views read every employment).
    # CTEs, not temp tables: app roles cannot create temporary objects (SEC-049).
    from test_people_analytics import taken_line_sql
    w = world
    targets = (w.t_in, w.t_out)
    for p in targets:
        e = w.db.val(f"select id from employment where person_id = '{p}' order by is_primary desc limit 1")
        w.db.sql(taken_line_sql(e, -1))
    have_moves = {p: w.db.val(f"""select count(*) from rpt_movements_between('1900-01-01', current_date + 400, now())
                                  where person_id = '{p}'""") != '0' for p in targets}
    assert any(have_moves.values())
    cols = ''.join(f""" || '|' || (select count(*) from a join employment e on e.id = a.employment_id where e.person_id = '{t}')
                           || '|' || (select count(*) from m where person_id = '{t}')""" for t in targets)
    wrong = []
    for viewer in ('employee_self', 'manager', 'hr_admin'):
        for agent in (None, AGENT):
            r = w.as_person(w.viewers[viewer]['person'], f"""
              with a as materialized (select * from rpt_absence),
                   m as materialized (select * from rpt_movements_between('1900-01-01', current_date + 400, now()))
              select (select count(*) from a where not exists (select 1 from employment e where e.id = a.employment_id))
                || '|' || (select count(*) from m where not exists (select 1 from employment e where e.id = m.employment_id))
                || '|' || (select count(*) from rpt_movements r where not exists (select 1 from m where m.employment_id = r.employment_id))
                || '|' || (select count(*) from rpt_open_tasks o where not exists (select 1 from bp_task t where t.id = o.bp_task_id))
                || '|' || ((select coalesce(sum(decided_tasks), 0) from rpt_process_cycle_time)
                           - (select count(*) from bp_task where decided_at is not null))
                || '|' || ((select coalesce(sum(open_tasks), 0) from rpt_process_cycle_time)
                           - (select count(*) from bp_task t join bp_instance i on i.id = t.bp_instance_id
                              where t.status = 'open' and exists (select 1 from bp_task d join bp_instance di on di.id = d.bp_instance_id
                                where d.decided_at is not null and di.bp_type = i.bp_type and d.step_key = t.step_key)))
                {cols};""", agent)
            assert r.returncode == 0, (viewer, agent, r.stderr)
            out = [int(x) for x in r.stdout.strip().splitlines()[-1].split('|')]
            if out[:6] != [0] * 6:
                wrong.append((viewer, agent, 'outside', out[:6]))
            for n, t in enumerate(targets):
                see = expected(w, viewer, t, 'employment')
                absence, moves = out[6 + 2 * n], out[7 + 2 * n]
                if (absence > 0) != see:
                    wrong.append((viewer, agent, 'absence', t, absence))
                if have_moves[t] and (moves > 0) != see:
                    wrong.append((viewer, agent, 'movements', t, moves))
    assert not wrong, wrong
    # The ledger itself stays closed.
    r = w.as_person(w.viewers['employee_self']['person'], 'select count(*) from leave_ledger;')
    assert r.returncode and 'permission denied' in r.stderr


def test_the_set_form_reaches_exactly_the_people_the_row_form_does(world):
    """AI-045 (0050): read policies ask core_reads_all / core_readable_people / core_readable_employments once per
    statement. For every viewer, class, and read or write, they answer as core_can_read / core_can_employment_read do
    for every person and employment there is."""
    w = world
    bad = w.db.val("""select string_agg(tablename || '.' || policyname, ', ') from pg_policies
      where cmd = 'SELECT' and qual ~ 'core_can(_employment)?_read\\(\\w+, ''\\w+''::text'""")
    assert not bad, f'read policies that check row by row (use the set form of 0050): {bad}'
    people = w.db.val("select string_agg(quote_literal(id), ',') from person")
    emps = w.db.val("select string_agg(quote_literal(id), ',') from employment")
    classes = w.db.val("select string_agg(quote_literal(code), ',') from sensitivity_class")
    # A segment holder too (the other viewers cover self, org, org_subtree, all and expired roles).
    holder, seg = w.spare[1], json.dumps({'job_profile': [_job_profile(w.db, w.t_in)]})
    w.db.sql(f"""insert into role_assignment (position_id, role_code, scope, segment)
      values ('{position_of(w.db, holder)}', 'payroll_admin', 'segment', '{seg}')""")
    try:
        viewers = [v['person'] for v in w.viewers.values()] + [holder]
        reached = 0
        for person in viewers:
            for agent in (None, AGENT):
                r = w.as_person(person, f"""
                  select coalesce(sum(x.differ), 0) || '|' || coalesce(sum(x.reached), 0)
                  from unnest(array[{classes}]) c, unnest(array[false, true]) wr, lateral (
                    select (select count(*) from unnest(array[{people}]::uuid[]) p
                             where core_can_read(p, c, wr) is distinct from
                                   coalesce(core_reads_all(c, wr) or p in (select core_readable_people(c, wr)), false))
                         + (select count(*) from unnest(array[{emps}]::uuid[]) e
                             where core_can_employment_read(e, c, wr) is distinct from
                                   coalesce(e in (select core_readable_employments(c, wr)), false)) as differ,
                           (select count(*) from core_readable_people(c, wr)) as reached) x;""", agent)
                assert r.returncode == 0, r.stderr
                differ, n = r.stdout.strip().splitlines()[-1].split('|')
                assert differ == '0', (person, agent, differ)
                reached += int(n)
        assert reached > 0
        # The segment holder reaches people through the segment alone, for reading and never for writing.
        r = w.as_person(holder, """select (select count(*) from core_readable_people('bank'))
                                   || '|' || (select count(*) from core_readable_people('bank', true));""")
        seg_read, seg_write = (int(x) for x in r.stdout.strip().splitlines()[-1].split('|'))
        assert seg_read > 1 and seg_write == 1          # writing: their own account (employee_self) and no more
    finally:
        w.db.sql(f"delete from role_assignment where scope = 'segment' and position_id = '{position_of(w.db, holder)}'")
    # Nobody signed in: no set, no scope all.
    r = w.db.sql(f"""begin; set local role {w.login};
      select core_reads_all('internal') || '|' || (select count(*) from core_readable_people('internal'))
             || '|' || (select count(*) from core_readable_employments('employment'));
      rollback;""")
    assert r.stdout.strip().splitlines()[-1] == 'false|0|0'


# AI-045: the time allowed for one read on this suite's organisation (234 people). The targets are for the 500-person
# demo company (headcount under 300 ms, a year of movements under 1 s); the same limits on a smaller company leave
# room for a slow CI runner (about 20 ms and 15 ms measured). Before 0050 these took about 1.5 s and 3.5 s here.
RPT_LIMIT_MS = {'select count(*) from rpt_headcount': 300,
                "select movement, count(*) from rpt_movements_between(date '2026-01-01', date '2026-12-31') group by movement": 1000}


def test_rpt_reads_are_fast_and_work_out_access_once_per_statement(world):
    w = world
    scale = float(os.environ.get('RPT_TIMING_SCALE', '1'))      # a very slow machine can widen the limits
    slow = []
    for viewer in ('hr_admin', 'manager', 'employee_self'):
        for agent in (None, AGENT):
            auth = w.db.val(f"select auth_user_id from person where id = '{w.viewers[viewer]['person']}'")
            claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
            timed = ''.join(f"""select extract(epoch from clock_timestamp()) as t0 \\gset
{q};
select 'ms|' || round((extract(epoch from clock_timestamp()) - :t0) * 1000);
""" for q in RPT_LIMIT_MS for _ in range(3))
            # track_functions is set before the role changes (the owner's setting); the counts are this transaction's.
            r = w.db.sql(f"""begin; set local track_functions = 'all'; set local role {w.login};
set local request.jwt.claims = '{claims}';
{timed}
select 'calls|' || coalesce(sum(calls) filter (where funcname in ('core_can', 'core_can_read', 'core_can_employment_read',
                                                                 'core_access_chain', 'core_person_orgs')), 0)
       || '|' || coalesce(sum(calls) filter (where funcname = 'core_my_grants'), 0) from pg_stat_xact_user_functions;
rollback;""")
            lines = r.stdout.strip().splitlines()
            ms = [int(x.split('|')[1]) for x in lines if x.startswith('ms|')]
            assert len(ms) == 3 * len(RPT_LIMIT_MS), r.stdout
            for n, (q, limit) in enumerate(RPT_LIMIT_MS.items()):
                best = min(ms[3 * n:3 * n + 3])
                if best > limit * scale:
                    slow.append((viewer, agent, q, best, limit))
            # Not one row-by-row check, and the grants read a few times per statement (six statements here), not per row.
            per_row, grants = (int(x) for x in [x for x in lines if x.startswith('calls|')][0].split('|')[1:])
            assert per_row == 0, (viewer, agent, per_row)
            assert 0 < grants < 300, (viewer, agent, grants)
    assert not slow, slow
