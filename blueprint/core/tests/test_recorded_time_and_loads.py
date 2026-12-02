"""FIN-023 conformance: the application cannot choose recorded time, and a load that supplies recorded time runs
in its own role inside a logged batch.

The back-dating tests run twice: against the core as it is, and against the core without 0013 (migrations up to
0012 copied to a temp folder), where the same attempt must succeed. That proves the tests can fail.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_recorded_time_and_loads.py -q
"""
import glob, os, shutil, subprocess, tempfile, uuid
import pytest

from test_core import seed_base_only

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
BEFORE_FIN023 = '0012'


PASSWORD = 'fin023-test'


def run(*cmd, check=True, stdin=None, env=None):
    r = subprocess.run(list(cmd), capture_output=True, text=True, input=stdin, env=env)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


class Db:
    def __init__(self, name, suffix):
        self.name = name
        self.app, self.loader, self.loader2 = (f'{r}_{suffix}' for r in ('fin023_app', 'fin023_loader', 'fin023_loader2'))

    def sql(self, q, check=True, login=None):
        env = {**os.environ, 'PGUSER': login, 'PGPASSWORD': PASSWORD} if login else None
        return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-', check=check, stdin=q, env=env)

    def val(self, q):
        return self.sql(q).stdout.strip()

    def as_login(self, login, q, check=False, commit=False):
        """Connect as login (so it is the session user, as a real connection would be) with no token claims, and run
        q in one transaction, rolled back unless commit; returns the CompletedProcess."""
        return self.sql(f"begin;\n{q}\n{'commit' if commit else 'rollback'};", check=check, login=login)

    def last(self, r):
        assert r.returncode == 0, r.stderr
        return r.stdout.strip().splitlines()[-1]


def make_db(upto=None):
    suffix = uuid.uuid4().hex[:8]
    name = f'core_fin023_{suffix}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    core = CORE
    tmp = None
    if upto:
        # migrate.sh reads the migrations next to itself, so copy it with the files up to `upto`.
        tmp = tempfile.mkdtemp()
        os.mkdir(os.path.join(tmp, 'migrations'))
        shutil.copy(os.path.join(CORE, 'migrate.sh'), tmp)
        for f in sorted(glob.glob(os.path.join(CORE, 'migrations', '[0-9]*.sql'))):
            if os.path.basename(f)[:4] <= upto:
                shutil.copy(f, os.path.join(tmp, 'migrations'))
        core = tmp
    run(os.path.join(core, 'migrate.sh'), '-d', name)
    if upto:
        # An older schema gets the 209 base people only: the HR-023 cases in the seed need migrations 0014 and 0020.
        seed_base_only(name)
    else:
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
    if tmp:
        shutil.rmtree(tmp)
    db = Db(name, suffix)
    has_loader = db.val("select count(*) from pg_roles where rolname = 'core_loader'") == '1'
    db.sql(f"""
      create role {db.app} login password '{PASSWORD}'; grant core_app to {db.app};
      create role {db.loader} login password '{PASSWORD}'; create role {db.loader2} login password '{PASSWORD}';
      {f'grant core_loader to {db.loader}, {db.loader2};' if has_loader else ''}
      -- Writers that lie on purpose, the way a security definer process function could: yesterday's recorded time,
      -- another person as the actor, and a version closed a day in the past.
      create function liar_event(p_actor uuid) returns bigint language sql security definer as $$
        insert into event_log (event_type, subject_type, actor_person_id, recorded_at)
        values ('liar.test', 'person', p_actor, now() - interval '1 day') returning id $$;
      create function liar_assignment(p_emp uuid, p_event bigint) returns bigint language sql security definer as $$
        insert into assignment (employment_id, valid_during, recorded_during, event_id)
        values (p_emp, daterange('1990-01-01', '1990-02-01'), tstzrange(now() - interval '1 day', null), p_event) returning id $$;
      create function liar_close(p_id bigint) returns void language sql security definer as $$
        update assignment set recorded_during = tstzrange(lower(recorded_during), now() - interval '1 day')
         where id = p_id $$;
      -- The app login cannot read rows it wrote without a person, so the tests read them back through these.
      create function peek_event(p_id bigint) returns timestamptz language sql security definer as $$
        select recorded_at from event_log where id = p_id $$;
      create function peek_assignment(p_id bigint) returns tstzrange language sql security definer as $$
        select recorded_during from assignment where id = p_id $$;
      grant execute on function liar_event(uuid), liar_assignment(uuid, bigint), liar_close(bigint),
        peek_event(bigint), peek_assignment(bigint) to {db.app};""")
    db.person = db.val('select id from person order by public_id limit 1')
    db.emp = db.val('select id from employment order by worker_number limit 1')
    db.event = db.val('select id from event_log order by id limit 1')
    # A current version recorded before this test ran, so it can be closed.
    db.open_version = db.val("""select id from assignment where upper_inf(recorded_during)
      and lower(recorded_during) < now() order by id limit 1""")
    return db


def drop_db(db):
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {db.name} with (force)', check=False)
    for r in (db.app, db.loader, db.loader2):
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


@pytest.fixture(scope='module')
def db():
    d = make_db()
    try:
        yield d
    finally:
        drop_db(d)


@pytest.fixture(scope='module')
def old():
    d = make_db(BEFORE_FIN023)
    try:
        yield d
    finally:
        drop_db(d)


# --- The application cannot choose recorded time --------------------------------------------------------------

BACKDATED_ASSIGNMENT = """select set_config('t.id', liar_assignment('{emp}', {event})::text, true);
select (lower(peek_assignment(current_setting('t.id')::bigint)) < now() - interval '1 hour')::text;"""


def test_before_fin023_a_core_app_login_without_claims_could_back_date(old):
    # The hole 0013 closes: with no token claims, 0012 treated the session as the owner and kept the caller's time.
    assert old.last(old.as_login(old.app, BACKDATED_ASSIGNMENT.format(emp=old.emp, event=old.event))) == 'true'
    r = old.as_login(old.app, f"""select set_config('t.id', liar_event('{old.person}')::text, true);
      select (peek_event(current_setting('t.id')::bigint) < now() - interval '1 hour')::text;""")
    assert old.last(r) == 'true'


def test_a_core_app_login_without_claims_gets_now_as_recorded_time(db):
    assert db.last(db.as_login(db.app, BACKDATED_ASSIGNMENT.format(emp=db.emp, event=db.event))) == 'false'


def test_a_core_app_login_without_claims_cannot_write_an_event(db):
    # No claims means no person to record, so the event is refused rather than written with a supplied actor.
    r = db.as_login(db.app, f"select liar_event('{db.person}');")
    assert r.returncode != 0 and 'must be signed in as a person' in r.stderr


def test_before_fin023_a_version_could_be_closed_in_the_past(old):
    r = old.as_login(old.app, f"""select liar_close({old.open_version});
      select (upper(peek_assignment({old.open_version})) < now() - interval '1 hour')::text;""")
    assert old.last(r) == 'true'


def test_the_application_can_only_close_a_version_at_now(db):
    r = db.as_login(db.app, f"""select liar_close({db.open_version});
      select (upper(peek_assignment({db.open_version})) = now())::text;""")
    assert db.last(r) == 'true'


# --- Loads -----------------------------------------------------------------------------------------------------

def test_core_loader_is_not_granted_to_the_application(db):
    # Roles are cluster-wide, so other test databases' loaders may be members too; none of them is an app role.
    granted = set(db.val("""select string_agg(m.rolname, ' ') from pg_auth_members a
      join pg_roles r on r.oid = a.roleid join pg_roles m on m.oid = a.member where r.rolname = 'core_loader'""").split())
    assert {db.loader, db.loader2} <= granted and db.app not in granted
    for role in ('core_app', 'authenticated', 'anon', db.app):
        assert db.val(f"""select count(*) from pg_roles where rolname = '{role}'
          and pg_has_role(rolname, 'core_loader', 'member')""") == '0'


def test_only_a_loader_can_open_a_batch(db):
    r = db.as_login(db.app, "select core_open_load_batch('Data migration lead', 'legacy_hr.csv');")
    assert r.returncode != 0 and 'permission denied for function core_open_load_batch' in r.stderr


def test_a_loader_without_an_open_batch_writes_nothing(db):
    r = db.as_login(db.loader, """insert into event_log (event_type, subject_type, actor_service, recorded_at)
      values ('hire.loaded', 'person', 'migration', '2019-03-01');""")
    assert r.returncode != 0 and 'needs an open load batch' in r.stderr


LOAD = """select set_config('t.batch', core_open_load_batch('Data migration lead', 'legacy_hr.csv')::text, false);
with e as (insert into event_log (event_type, subject_type, actor_service, recorded_at)
  values ('hire.loaded', 'person', 'migration', '2019-03-01') returning id) select set_config('t.ev', id::text, false) from e;
insert into assignment (employment_id, valid_during, recorded_during, event_id)
  values ('{emp}', daterange('1990-01-01', '1990-02-01'), tstzrange('2019-03-01', null), current_setting('t.ev')::bigint);
"""


def test_a_load_keeps_its_recorded_time_and_names_its_batch(db):
    r = db.as_login(db.loader, LOAD.format(emp=db.emp) + """
      select string_agg(table_name || ':' || recorded_from::date || ':' || (load_batch_id = current_setting('t.batch')::bigint),
                        ',' order by table_name) from core_loaded_rows;""")
    assert db.last(r) == 'assignment:2019-03-01:true,event_log:2019-03-01:true'


def test_a_batch_records_who_ran_it_the_source_and_when(db):
    r = db.as_login(db.loader, LOAD.format(emp=db.emp) + f"""
      select set_config('t.closed', core_close_load_batch()::text, false);
      select run_by || '|' || source || '|' || db_login || '|' || (started_at = now())::text || '|' ||
             (finished_at is not null)::text || '|' || rows_written from load_batch where id = current_setting('t.batch')::bigint;""")
    assert db.last(r) == f'Data migration lead|legacy_hr.csv|{db.loader}|true|true|2'


def test_a_loader_sees_only_its_open_batch(db):
    # Seeded rows are not the loader's, and another login's batch id cannot be borrowed.
    r = db.as_login(db.loader, "select count(*) from event_log; select count(*) from assignment;")
    assert r.returncode == 0 and r.stdout.split() == ['0', '0']
    batch = db.last(db.as_login(db.loader, "select core_open_load_batch('Lead', 'a.csv');", commit=True))
    try:
        r = db.as_login(db.loader2, f"""select set_config('core.load_batch', '{batch}', false);
          select coalesce(core_current_load_batch()::text, 'none');""")
        assert db.last(r) == 'none'
        r = db.as_login(db.loader2, f"""select set_config('core.load_batch', '{batch}', false);
          insert into event_log (event_type, subject_type, actor_service, recorded_at)
          values ('hire.loaded', 'person', 'migration', '2019-03-01');""")
        assert r.returncode != 0 and 'needs an open load batch' in r.stderr
    finally:
        db.sql(f'delete from load_batch where id = {batch}')


def test_core_loaded_rows_is_empty_on_a_seeded_database(db):
    # seed.sh is demo data loaded by the owner, not a load, so nothing is listed.
    assert db.val('select count(*) from core_loaded_rows') == '0'
    assert db.val('select count(*) from load_batch') == '0'


def test_core_loaded_rows_is_not_readable_by_the_application(db):
    r = db.as_login(db.app, 'select count(*) from core_loaded_rows;')
    assert r.returncode != 0 and 'permission denied' in r.stderr


def test_a_login_that_is_both_app_and_loader_counts_as_the_app(db):
    both = f'{db.app}_both'
    db.sql(f"create role {both} login password '{PASSWORD}'; grant core_app, core_loader to {both};")
    try:
        r = db.as_login(both, LOAD.format(emp=db.emp))
        assert r.returncode != 0 and 'must be signed in as a person' in r.stderr
    finally:
        db.sql(f'drop role {both}')


def test_a_loader_cannot_change_rows_outside_its_batch(db):
    r = db.as_login(db.loader, f"""select core_open_load_batch('Lead', 'a.csv');
      with u as (update assignment set fte = 0.1 where id = {db.open_version} returning 1) select count(*) from u;""")
    assert db.last(r) == '0'


def test_a_non_superuser_owner_can_still_migrate_and_seed():
    # Supabase: the owner is not a superuser; it has CREATEROLE and BYPASSRLS, and on Postgres 16+ becomes a member
    # of core_app by creating it. It must still be treated as the owner, so seed.sh keeps its recorded times.
    suffix = uuid.uuid4().hex[:8]
    name, owner = f'core_fin023_owner_{suffix}', f'fin023_owner_{suffix}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f"create role {owner} login createrole bypassrls password '{PASSWORD}'")
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name} owner {owner}')
    try:
        run('psql', '-X', '-q', '-d', name, '-c', 'create extension btree_gist; create extension pgcrypto')
        # Roles are cluster-wide, so core_app may already exist; give the owner the grant Postgres 16 gives a role's
        # creator, so the test does not depend on which database created it first.
        run('psql', '-X', '-q', '-d', name, '-c', f"""do $$ begin
          if not exists (select 1 from pg_roles where rolname = 'core_app') then create role core_app nologin; end if; end $$;
          grant core_app to {owner} with admin true, inherit false, set false""")
        env = {**os.environ, 'PGUSER': owner, 'PGPASSWORD': PASSWORD}
        run(os.path.join(CORE, 'migrate.sh'), '-d', name, env=env)
        run(os.path.join(CORE, 'seed.sh'), '-d', name, env=env)
        out = run('psql', '-X', '-A', '-t', '-d', name, '-c',
                  "select pg_has_role(session_user, 'core_app', 'member')::text || '|' || core_writer_kind()", env=env).stdout.strip()
        assert out == 'true|owner'  # a member of core_app, and still the owner
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {owner}', check=False)


# --- Hygiene ---------------------------------------------------------------------------------------------------

def test_every_security_definer_function_pins_search_path_with_temp_last(db):
    loose = db.val("""select coalesce(string_agg(p.proname, ',' order by p.proname), '') from pg_proc p
      join pg_namespace n on n.oid = p.pronamespace
      where n.nspname = current_schema() and p.prosecdef and p.proname !~ '^(liar|peek)_'
        and not exists (select 1 from unnest(p.proconfig) c where c like 'search_path=%' and c like '%pg\\_temp')""")
    assert loose == ''


def test_migrate_is_idempotent(db):
    out = run(os.path.join(CORE, 'migrate.sh'), '-d', db.name).stdout
    assert 'core migrations: 0 applied' in out
