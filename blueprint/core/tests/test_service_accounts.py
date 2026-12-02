"""SEC-029 conformance: unattended jobs run as registered service accounts with one owner, a narrow grant, ceilings
and an expiry, and never decide anything.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_service_accounts.py -q
"""
import csv, json, os, subprocess, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def run(*cmd, check=True, stdin=None):
    r = subprocess.run(list(cmd), capture_output=True, text=True, input=stdin)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


class W:
    def __init__(self, name, app, job):
        self.name, self.app, self.job = name, app, job

    def sql(self, q, check=True):
        return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-', check=check, stdin=q)

    def val(self, q):
        return self.sql(q).stdout.strip()

    def person(self, person, q, agent=None):
        auth = self.val(f"select auth_user_id from person where id = '{person}'")
        claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
        return self.sql(f"begin; set local role {self.app}; set local request.jwt.claims = '{claims}';\n{q}\ncommit;", check=False)

    def as_job(self, q, login=None):
        # The job's own login (session_user), as a scheduler connects.
        return self.sql(f"set session authorization {login or self.job};\n{q}", check=False)


def out(r):
    assert r.returncode == 0, r.stderr
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''


@pytest.fixture(scope='module')
def w():
    name = f'core_sec029_{uuid.uuid4().hex[:10]}'
    app, job, stray = (f'{p}_{uuid.uuid4().hex[:8]}' for p in ('core_login', 'svc_job', 'svc_stray'))
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = W(name, app, job)
        w.stray = stray
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {app} nologin; grant core_app to {app};
          create role {job} login; grant core_service to {job};
          create role {stray} login; grant core_service to {stray};""")
        people = w.val("select string_agg(id::text, ' ' order by public_id) from person").split()
        w.admin, w.owner, w.other = people[0], people[1], people[2]
        pos = w.val(f"select position_id from worker_current where person_id = '{w.admin}'")
        w.sql(f"insert into role_assignment (position_id, role_code, scope, org_unit_id) values ('{pos}', 'security_admin', 'all', null)")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        for r in (app, job, stray):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


def register(w, name, login, commands="array['psa/enter_time']", tables="array['person_contact']", rows=10, amount=500,
             expires="current_date + 90", who=None, agent=None):
    return w.person(who or w.admin, f"""select core_register_service_account('{name}', 'Nightly contact refresh', '{w.owner}',
      {f"'{login}'" if login else 'null'}, {commands}, {tables}, {rows}, {amount}, {expires}, current_date + 60);""", agent=agent)


@pytest.fixture(scope='module')
def job(w):
    out(register(w, 'contact-refresh', w.job))
    return 'contact-refresh'


# --- the register ---------------------------------------------------------------------------------------------

def test_an_event_from_an_unregistered_or_expired_account_is_refused(w):
    r = w.sql("insert into event_log (event_type, subject_type, actor_service) values ('x', 'person', 'nobody')", check=False)
    assert r.returncode and 'not a registered service account' in r.stderr
    w.sql(f"""insert into service_account (name, purpose, owner_person_id, expires_on)
      values ('old-job', 'Expired yesterday', '{w.owner}', current_date - 1)""")
    r = w.sql("insert into event_log (event_type, subject_type, actor_service) values ('x', 'person', 'old-job')", check=False)
    assert r.returncode and 'has expired' in r.stderr
    # actor_service references the register.
    assert w.val("""select confrelid::regclass::text from pg_constraint where conname = 'event_log_actor_service_registered'""") \
        == 'service_account'
    w.sql("insert into event_log (event_type, subject_type, actor_service) values ('x', 'person', 'seed')")


def test_registering_needs_a_security_admin_person_never_an_agent(w):
    r = register(w, 'by-owner', None, who=w.owner)
    assert r.returncode and 'security_admin' in r.stderr
    r = register(w, 'by-agent', None, agent='helper')
    assert r.returncode and 'agent session' in r.stderr
    r = register(w, 'too-long', None, expires='current_date + 400')
    assert r.returncode and 'within the next year' in r.stderr


def test_no_special_category_security_or_human_only_grant(w):
    for t in ('person_special_category', 'leave_request', 'role_assignment', 'sod_rule', 'autonomy_switch', 'service_account',
              'event_log', 'assignment'):
        r = register(w, 'greedy', None, tables=f"array['{t}']")
        assert r.returncode and 'cannot be given' in r.stderr, t
    r = register(w, 'greedy', None, commands="array['hr/offer']")
    assert r.returncode and 'human_only' in r.stderr
    # Every table the sensitivity register classes as special category is out of reach of core_service.
    with open(os.path.join(ROOT, 'security', 'sensitivity', 'register.csv')) as f:
        special = sorted({r['table'] for r in csv.DictReader(f) if r['area'] == 'core' and r['sensitivity_class'] == 'special_category'})
    assert special
    for t in special:
        if w.val(f"select to_regclass('{t}') is not null") == 't':
            assert w.val(f"select core_service_forbidden_table('{t}')") == 't', t
            assert w.val(f"select has_table_privilege('core_service', '{t}', 'select')") == 'f', t


def test_core_service_has_no_login(w):
    assert w.val("select rolcanlogin from pg_roles where rolname = 'core_service'") == 'f'


def test_registration_is_an_event(w, job):
    assert w.val("select count(*) from event_log where event_type = 'service_account.registered' "
                 f"and payload ->> 'name' = '{job}' and actor_person_id = '{w.admin}'") == '1'


# --- a job's session --------------------------------------------------------------------------------------------

def test_a_job_reads_only_its_tables(w, job):
    w.sql(f"""insert into person_contact (person_id, personal_email) select id, 'p' || public_id || '@demo.invalid'
      from person where id in ('{w.owner}', '{w.other}')""")
    assert out(w.as_job("select core_service_account();")) == job
    assert out(w.as_job("select count(*) from person_contact;")) == '2'
    assert out(w.as_job("select count(*) from employment;")) == '0'           # granted to core_service, not listed
    r = w.as_job("select count(*) from person_special_category;")
    assert r.returncode and 'permission denied' in r.stderr
    r = w.as_job("delete from person_contact;")
    assert r.returncode and 'permission denied' in r.stderr


def test_a_login_registered_for_no_account_sees_nothing(w, job):
    assert out(w.as_job("select coalesce(core_service_account(), '-');", login=w.stray)) == '-'
    assert out(w.as_job("select count(*) from person_contact;", login=w.stray)) == '0'


def test_a_job_event_names_its_account_and_owner(w, job):
    ev = out(w.as_job(f"select core_service_append_event('contact.refreshed', 'person', '{w.other}', null, '{{}}');"))
    # Writing event_log directly is not in any grant.
    r = w.as_job("insert into event_log (event_type, subject_type, actor_service) values ('x', 'person', 'seed');")
    assert r.returncode and 'permission denied' in r.stderr
    row = w.val(f"""select e.actor_service || '|' || coalesce(e.actor_person_id::text, '-') || '|' || (e.recorded_at > now() - interval '1 hour')
                    || '|' || a.owner_person_id from event_log e join service_account a on a.name = e.actor_service where e.id = {ev}""")
    assert row == f'{job}|-|true|{w.owner}'
    assert w.val(f"select last_used_at is not null from service_account where name = '{job}'") == 't'


def test_the_gate_refuses_human_only_ungranted_and_over_ceiling(w, job):
    assert json.loads(out(w.as_job("select core_service_gate('hr/offer', 1, 0);")))['code'] == 'HUMAN_ONLY'
    assert json.loads(out(w.as_job("select core_service_gate('hr/request_time_off', 1, 0);")))['code'] == 'NOT_GRANTED'
    assert json.loads(out(w.as_job("select core_service_gate('no/such', 1, 0);")))['code'] == 'UNKNOWN_COMMAND'
    assert json.loads(out(w.as_job("select core_service_gate('psa/enter_time', 11, 0);")))['code'] == 'CEILING_EXCEEDED'
    assert json.loads(out(w.as_job("select core_service_gate('psa/enter_time', 1, 501);")))['code'] == 'CEILING_EXCEEDED'
    ok = json.loads(out(w.as_job("select core_service_gate('psa/enter_time', 10, 500);")))
    assert ok['ok'] and ok['account'] == job and ok['owner_person_id'] == w.owner
    r = w.person(w.owner, "select core_service_gate('psa/enter_time', 1, 0);")
    assert r.returncode and 'permission denied' in r.stderr


def test_an_expired_account_stops_at_once(w):
    login = f'svc_exp_{uuid.uuid4().hex[:8]}'
    w.sql(f"create role {login} login; grant core_service to {login};")
    try:
        out(register(w, 'short-job', login))
        w.sql("update service_account set expires_on = current_date - 1 where name = 'short-job'")
        assert out(w.as_job("select count(*) from person_contact;", login=login)) == '0'
        assert json.loads(out(w.as_job("select core_service_gate('psa/enter_time', 1, 0);", login=login)))['code'] == 'SERVICE_EXPIRED'
    finally:
        w.sql(f"drop owned by {login}; drop role {login};", check=False)


def test_a_job_never_decides_a_step(w, job):
    task = w.val("select id from bp_task limit 1") or None
    if task is None:
        inst = w.val(f"""insert into bp_instance (bp_type, bp_version, initiator_person_id, input)
          select bp_type, version, '{w.owner}', '{{}}' from bp_definition limit 1 returning id""")
        task = w.val(f"""insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id, status)
          values ('{inst}', 'approve', 'approval', '{w.admin}', 'open') returning id""")
    w.sql(f"grant select, update on bp_task to {w.job}; create policy sec029_probe on bp_task to {w.job} using (true) with check (true);")
    try:
        r = w.as_job(f"update bp_task set decision = 'approve', decided_at = now() where id = '{task}';")
        assert r.returncode and 'cannot decide a step' in r.stderr
    finally:
        w.sql(f"drop policy sec029_probe on bp_task; revoke select, update on bp_task from {w.job};")


def test_signed_in_requests_are_people_not_services(w, job):
    # Token claims win: a person's request through any login is never a service session.
    assert out(w.person(w.owner, "select coalesce(core_service_account(), '-');")) == '-'


# --- the review ---------------------------------------------------------------------------------------------------

def test_the_review_flags_no_owner_expired_and_unused(w, job):
    w.sql("""insert into service_account (name, purpose, expires_on) values ('orphan', 'Imported without an owner', current_date + 10)""")
    rows = dict(r.split('|', 1) for r in w.val("""select name || '|' || array_to_string(flags, ',') from core_service_account_review
      where name in ('orphan', 'old-job', 'contact-refresh')""").splitlines())
    assert set(rows['orphan'].split(',')) == {'no_owner', 'expires_soon', 'never_used'}
    assert 'expired' in rows['old-job'].split(',')
    assert rows['contact-refresh'] == ''
    # A security admin reads the review; the owner reads their own accounts; anyone else reads none.
    assert int(out(w.person(w.admin, "select count(*) from core_service_account_review;"))) >= 4
    mine = out(w.person(w.owner, "select string_agg(name, ',' order by name) from core_service_account_review;")).split(',')
    assert {'contact-refresh', 'old-job'} <= set(mine) and 'orphan' not in mine
    assert out(w.person(w.other, "select count(*) from core_service_account_review;")) == '0'
    assert w.val("select days_to_expiry from core_service_account_review where name = 'contact-refresh'") == '90'
