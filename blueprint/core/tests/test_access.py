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
CLASSES = {
    'internal': ('person', 'id'),
    'contact': ('person_contact', 'person_id'),
    'employment': ('employment', 'person_id'),
    'gov_id': ('person_identity', 'person_id'),
    'statutory': ('person_statutory', 'person_id'),
    'special_category': ('person_special_category', 'person_id'),
}
# role -> classes it may read. Implicit roles: employee_self (self) and all_staff (everyone, directory).
EXPECTED_GRANTS = {
    'employee_self': {'internal', 'contact', 'employment', 'gov_id', 'statutory', 'special_category'},
    'all_staff': {'internal'},
    'manager': {'internal', 'contact', 'employment'},
    'hr_partner': {'internal', 'contact', 'employment', 'gov_id', 'statutory'},
    'hr_admin': {'internal', 'contact', 'employment', 'gov_id', 'statutory', 'special_category'},
    'payroll_admin': {'employment', 'gov_id', 'statutory'},
    'project_manager': {'internal'},
    'security_admin': set(),
}
AGENT = 'leak-suite-agent'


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

    def visible(self, viewer, target, cls, agent=None):
        table, col = CLASSES[cls]
        r = self.as_person(self.viewers[viewer]['person'], f"select count(*) from {table} where {col} = '{target}';", agent)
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
      values ('{kind}', 'employment', '{subject_employment}', 'leak-suite') returning id""")


@pytest.fixture(scope='module')
def world():
    name = f'core_access_{uuid.uuid4().hex[:10]}'
    login = f'core_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    db = DB(name)
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        db.sql(f"""update person set auth_user_id = gen_random_uuid();
          insert into person_contact (person_id, personal_email) select id, public_id || '@example.test' from person;
          insert into person_identity (person_id, id_type, id_value) select id, 'national_id', 'X' || public_id from person;
          insert into person_statutory (person_id, date_of_birth, legal_sex) select id, date '1990-01-01', 'x' from person;
          insert into person_special_category (person_id, category, value, purpose)
            select id, 'ethnicity', '"x"', 'equality_monitoring' from person;
          create role {login} login; grant core_app to {login};""")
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
        yield w
    finally:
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
                exp = expected(w, viewer, target, cls)
                for agent in (None, AGENT):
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
    # Pay and bank live in HR area tables (HR-002); the class register has no core table for them, so: no grant.
    for field in ('person_identity.id_value', 'person_statutory.date_of_birth', 'person_special_category.value', 'compensation.base_pay', 'bank.account_number'):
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
    ok = w.as_person(me, f"""select core_append_event('note.added', 'employment', '{emp}');
      insert into outbox (topic, subject_id) values ('note.added', '{emp}');""")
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
    r = w.as_person(pay, f"update person_statutory set legal_sex = 'not_known' where person_id = '{w.t_out}' returning 1;")
    assert last(r) == ''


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
      insert into person_special_category (person_id, category, value, purpose, declared_by, declared_at)
        values ('{me}', 'disability', '{{"adjustment": "screen reader"}}', 'reasonable_adjustment', '{w.t_out}', '2000-01-01');
      update person_special_category set value = null, prefer_not_to_say = true where person_id = '{me}' and category = 'disability';
      select (declared_by = '{me}')::text || ' ' || (declared_at > now() - interval '1 minute')::text || ' ' || prefer_not_to_say::text
        from person_special_category where person_id = '{me}' and category = 'disability';
      select string_agg(change || ':' || prefer_not_to_say::text || ':' || (declared_by = '{me}')::text, ',' order by id)
        from person_special_category_history where person_id = '{me}' and category = 'disability';""")
    lines = r.stdout.strip().splitlines()
    assert r.returncode == 0, r.stderr
    assert lines[-2] == 'true true true'                                     # the client's declared_by and date were ignored
    assert lines[-1] == 'insert:false:true,update:true:true'
    # "Prefer not to say" holds no value, and an answer must have one.
    r = w.as_person(me, f"""insert into person_special_category (person_id, category, value, prefer_not_to_say, purpose)
      values ('{me}', 'gender_identity', '"x"', true, 'equality_monitoring');""")
    assert r.returncode != 0 and 'check constraint' in r.stderr


def test_statutory_changes_go_through_hr_and_history_only_grows(world):
    w = world
    me = w.viewers['employee_self']['person']
    hrp = w.viewers['hr_admin']['person']
    # The person reads their own date of birth but cannot change it.
    assert last(w.as_person(me, f"select count(*) from person_statutory where person_id = '{me}';")) == '1'
    assert last(w.as_person(me, f"update person_statutory set date_of_birth = '1980-01-01' where person_id = '{me}' returning 1;")) == ''
    r = w.as_person(hrp, f"""update person_statutory set legal_sex = 'female', source = 'document' where person_id = '{w.t_out}';
      select string_agg(change || ':' || legal_sex || ':' || source || ':' || coalesce((declared_by = '{hrp}')::text, 'none')
                        || ':' || coalesce(declared_via_agent, 'direct'), ',' order by id)
        from person_statutory_history where person_id = '{w.t_out}';""")
    assert last(r) == 'insert:x:load:none:direct,update:female:document:true:direct'   # the fixture load says load
    # Through an agent, the agent is recorded too; a session can't claim to be a load, or move a row to someone else.
    r = w.as_person(hrp, f"""update person_statutory set source = 'hr' where person_id = '{w.t_out}';
      select declared_via_agent from person_statutory where person_id = '{w.t_out}';""", AGENT)
    assert last(r) == AGENT
    r = w.as_person(hrp, f"update person_statutory set date_of_birth = '1990-01-02' where person_id = '{w.t_in}' returning source;")
    assert last(r) == 'hr'                                                   # a loaded row changed by HR now says hr
    r = w.as_person(hrp, f"""update person_statutory set source = 'document' where person_id = '{w.t_out}';
      update person_statutory set source = 'load' where person_id = '{w.t_out}';""")
    assert r.returncode != 0 and 'source load' in r.stderr
    r = w.as_person(hrp, f"update person_special_category set person_id = '{w.t_in}' where person_id = '{w.t_out}';")
    assert r.returncode != 0 and 'cannot move' in r.stderr
    for q in (f"update person_statutory_history set legal_sex = 'male' where person_id = '{w.t_out}'",
              f"delete from person_statutory_history where person_id = '{w.t_out}'",
              'truncate person_special_category_history'):
        r = w.db.sql(q + ';', check=False)                                   # even the owner
        assert r.returncode != 0 and 'append-only' in r.stderr, q
    r = w.as_person(hrp, 'delete from person_special_category;')
    assert r.returncode != 0 and 'permission denied' in r.stderr          # no delete: a withdrawal is an update, kept in history
