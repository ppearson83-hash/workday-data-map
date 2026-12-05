"""Tests for the shared core schema (HR-001): migrations, seed, constraints and as-of queries.

Needs a Postgres 14+ server with btree_gist and pgcrypto, reached through PGHOST/PGPORT/PGUSER/PGPASSWORD,
and a user that can create databases. Skipped when PGHOST is not set (the pipeline job has no Postgres);
the blueprint-schemas workflow runs them against the same image as blueprint/check.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests -q
"""
import os, subprocess, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def run(*cmd, check=True):
    r = subprocess.run(list(cmd), capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


def seed_base_only(name):
    """Load only the 209 base people of seed.sql into database `name`, for tests that seed a schema older than the
    current one. The HR-023 cases at the end of seed.sql need the status functions of 0014 and the delegation table of
    0020, so seed.sh (which loads everything and checks the counts with the cases in) only works on a fully migrated
    database. The file is cut at the cases marker."""
    base, marker, _ = open(os.path.join(CORE, 'seed', 'seed.sql')).read().partition('-- HR-023 AWKWARD CASES')
    assert marker, 'seed.sql has lost its HR-023 cases marker'
    r = subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', '-'],
                       input=base[:base.rindex('\n')] + '\ncommit;\n', capture_output=True, text=True)
    assert r.returncode == 0, f'base seed failed:\n{r.stdout}\n{r.stderr}'


class DB:
    def __init__(self, name):
        self.name = name
        self.migrate_out = self.seed_out = ''

    def sql(self, q, check=True):
        return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', q, check=check)

    def val(self, q):
        return self.sql(q).stdout.strip()

    def error(self, q):
        r = self.sql(q, check=False)
        assert r.returncode != 0, f'expected an error from: {q}\n{r.stdout}'
        return r.stderr


@pytest.fixture(scope='module')
def db():
    name = f'core_test_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        d = DB(name)
        d.migrate_out = run(os.path.join(CORE, 'migrate.sh'), '-d', name).stdout
        d.seed_out = run(os.path.join(CORE, 'seed.sh'), '-d', name).stdout
        yield d
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def schema_dump(db):
    out = run('pg_dump', '--schema-only', '--no-owner', '--no-privileges', '-d', db.name).stdout
    return '\n'.join(l for l in out.splitlines() if not l.startswith(('\\restrict', '\\unrestrict')))


def test_migrations_apply_once_and_rerun_is_a_no_op(db):
    files = sorted(f for f in os.listdir(os.path.join(CORE, 'migrations')) if f.endswith('.sql'))
    # Under blueprint/core/upgrade_check.sh the released core is applied first, so only the new files apply here.
    base = os.environ.get('CORE_UPGRADE_FROM')
    already = len([f for f in os.listdir(os.path.join(base, 'migrations')) if f.endswith('.sql')]) if base else 0
    assert f'core migrations: {len(files) - already} applied' in db.migrate_out
    before = schema_dump(db)
    second = run(os.path.join(CORE, 'migrate.sh'), '-d', db.name).stdout
    assert f'core migrations: 0 applied, {len(files)} in total' in second
    assert schema_dump(db) == before
    assert db.val('select count(*) from core_schema_migration') == str(len(files))


def test_no_supabase_only_features():
    # auth.*, storage.* and the Supabase roles do not exist on plain Postgres.
    for f in sorted(os.listdir(os.path.join(CORE, 'migrations'))):
        code = '\n'.join(l.split('--')[0] for l in open(os.path.join(CORE, 'migrations', f)))
        for word in ('auth.', 'storage.', 'authenticated', 'service_role', 'anon'):
            assert word not in code, f'{f} uses {word!r}'


def test_seed_counts_match_expected_file(db):
    assert 'seed counts match' in db.seed_out
    assert int(db.val('select count(*) from person')) >= 200
    assert int(db.val("select count(*) from company")) >= 2
    assert int(db.val("select count(*) from org_unit where org_type = 'cost_center'")) >= 2
    # A second run loads nothing and still matches.
    again = run(os.path.join(CORE, 'seed.sh'), '-d', db.name).stdout
    assert 'not loading the seed again' in again and 'seed counts match' in again


def test_supervisory_tree_is_at_least_four_levels(db):
    # Walk manager links from the deepest worker to the top: at least 3 hops means 4 levels.
    hops = db.val("""
      with recursive up(employment_id, hops) as (
        select id, 0 from employment where worker_number = 'W00209'
        union all
        select w.manager_employment_id, up.hops + 1 from up join worker_current w on w.id = up.employment_id
        where w.manager_employment_id is not null)
      select max(hops) from up""")
    assert int(hops) >= 3


def test_org_cycle_is_refused(db):
    root = db.val("select id from org_unit where org_type = 'supervisory' and parent_id is null")
    leaf = db.val("select id from org_unit where code = 'SUP-041'")
    err = db.error(f"update org_unit set parent_id = '{leaf}' where id = '{root}'")
    assert 'own descendants' in err


def test_cycle_made_in_one_statement_is_refused(db):
    # Two orgs pointed at each other in one UPDATE: the row check sees the old closure, the rebuild catches it.
    err = db.error("""update org_unit set parent_id = case code when 'SUP-040' then (select id from org_unit where code = 'SUP-041')
                                            else (select id from org_unit where code = 'SUP-040') end
                      where code in ('SUP-040', 'SUP-041')""")
    assert 'cycle' in err or 'own descendants' in err


def test_temp_table_cannot_stand_in_for_org_unit_in_the_closure_rebuild(db):
    # Row-level security (SEC-027) hides org_unit from core_app, so a policy is added for this test only and rolled back.
    before = db.val('select count(*) from org_closure')
    out = db.val("""begin;
      create policy test_all on org_unit to core_app using (true) with check (true);
      set local role core_app;
      create temp table org_unit (id uuid, parent_id uuid);
      insert into org_unit values (gen_random_uuid(), null);
      update public.org_unit set parent_id = parent_id where code = 'SUP-002';
      reset role;
      select count(*) from org_closure;
      rollback;""")
    assert out.splitlines()[-1] == before


def test_app_role_cannot_delete_assignment_history(db):
    err = db.error('set role core_app; delete from assignment where id = 1')
    assert 'permission denied' in err


def event(db, employment_id, event_type, effective, recorded, extra=''):
    return db.val(f"""insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, actor_service{extra and ', ' + extra.split('=')[0]})
      values ('{event_type}', 'employment', '{employment_id}', '{effective}', '{recorded}', 'seed'{extra and ', ' + extra.split('=')[1]})
      returning id""")


def test_overlapping_current_assignments_are_rejected(db):
    emp = db.val("select id from employment where worker_number = 'W00100'")
    ev = event(db, emp, 'job.changed', '2025-01-01', '2025-01-02')
    err = db.error(f"""insert into assignment (employment_id, valid_during, event_id)
      values ('{emp}', daterange('2025-01-01', null), {ev})""")
    assert 'exclusion constraint' in err
    # A superseded (no longer current) version may overlap: that is how history is kept.
    db.sql(f"""insert into assignment (employment_id, valid_during, recorded_during, event_id)
      values ('{emp}', daterange('2025-01-01', null), tstzrange('2025-01-02', '2025-01-03'), {ev})""")


@pytest.mark.parametrize('stmt', ["update event_log set reason_code = 'x' where id = 1",
                                  'delete from event_log where id = 1',
                                  'truncate event_log cascade'])
def test_event_log_is_append_only_for_the_app_role(db, stmt):
    assert db.val('select count(*) from event_log where id = 1') == '1'
    err = db.error(f'set role core_app; {stmt}')
    assert 'event_log' in err and ('append-only' in err or 'permission denied' in err), err
    # The owner cannot change it either: the trigger, not only the grant, refuses.
    err = db.error(stmt)
    assert 'append-only' in err
    assert db.val('select count(*) from event_log where id = 1') == '1'


def test_app_role_cannot_append_events_directly(db):
    # SEC-027 had no policy, so row-level security refused it; since SEC-028 core_app holds no INSERT at all and
    # appends through core_append_event.
    emp = db.val("select id from employment where worker_number = 'W00101'")
    err = db.error(f"""set role core_app; insert into event_log (event_type, subject_type, subject_id, actor_service)
      values ('note.added', 'employment', '{emp}', 'seed')""")
    assert 'permission denied' in err


def test_as_of_differs_by_business_date_and_by_recorded_time(db):
    emp, hire = db.val("select id || '|' || hire_date from employment where hire_date < '2023-01-01' order by worker_number limit 1").split('|')
    job = {c: db.val(f"select id from job_profile where code = '{c}'") for c in ('ENG', 'CON', 'ANL')}
    db.sql(f"update assignment set job_profile_id = '{job['ENG']}' where employment_id = '{emp}'")
    # Recorded 2024-01-05: a job change to Consultant effective 2024-01-01.
    ev1 = event(db, emp, 'job.changed', '2024-01-01', '2024-01-05')
    db.sql(f"""begin;
      update assignment set recorded_during = tstzrange(lower(recorded_during), '2024-01-05')
        where employment_id = '{emp}' and upper_inf(recorded_during);
      insert into assignment (employment_id, job_profile_id, valid_during, recorded_during, event_id) values
        ('{emp}', '{job['ENG']}', daterange('{hire}', '2024-01-01'), tstzrange('2024-01-05', null), {ev1}),
        ('{emp}', '{job['CON']}', daterange('2024-01-01', null), tstzrange('2024-01-05', null), {ev1});
      commit;""")
    # Recorded 2024-03-01: a correction, the change was to Analyst.
    ev2 = event(db, emp, 'job.changed', '2024-01-01', '2024-03-01', extra=f'corrects_event_id={ev1}')
    db.sql(f"""begin;
      update assignment set recorded_during = tstzrange(lower(recorded_during), '2024-03-01')
        where employment_id = '{emp}' and upper_inf(recorded_during) and lower(valid_during) = '2024-01-01';
      insert into assignment (employment_id, job_profile_id, valid_during, recorded_during, event_id) values
        ('{emp}', '{job['ANL']}', daterange('2024-01-01', null), tstzrange('2024-03-01', null), {ev2});
      commit;""")

    def job_as_of(on, known_at=None):
        known = f", timestamptz '{known_at}'" if known_at else ''
        return db.val(f"""select string_agg(j.code, ',') from assignment_as_of('{emp}', date '{on}'{known}) a
                          join job_profile j on j.id = a.job_profile_id""")

    # Two business dates, as known today.
    assert job_as_of('2023-06-01') == 'ENG'
    assert job_as_of('2024-06-01') == 'ANL'
    # Same business date, two recorded-at moments: before the change was recorded, and before the correction.
    assert job_as_of('2024-06-01', '2023-12-01') == 'ENG'
    assert job_as_of('2024-06-01', '2024-02-01') == 'CON'
    # worker_as_of agrees, and the correction is visible in event_log_status.
    assert db.val(f"""select j.code from worker_as_of(date '2024-06-01', timestamptz '2024-02-01') w
                      join job_profile j on j.id = w.job_profile_id where w.employment_id = '{emp}'""") == 'CON'
    assert db.val(f'select status from event_log_status where id = {ev1}') == 'corrected'


# SEC-027: deny by default until the SEC-005 policies exist.

PERSON_SATELLITES = ('person_contact', 'person_identity', 'person_statutory', 'person_special_category', 'person_relationship')
TABLES_WITHOUT_RLS = """select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where c.relkind in ('r', 'p') and n.nspname = current_schema() and not c.relrowsecurity
    and exists (select 1 from aclexplode(c.relacl) a where a.grantee in ('core_app'::regrole, 0))  -- 0 is PUBLIC
  order by 1"""
VIEWS_WITHOUT_INVOKER = """select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where c.relkind = 'v' and n.nspname = current_schema()
    and not coalesce('security_invoker=true' = any(c.reloptions), false)
    and exists (select 1 from aclexplode(c.relacl) a where a.grantee in ('core_app'::regrole, 0))
  order by 1"""


@pytest.fixture(scope='module')
def signed_in(db):
    """A login role for one seeded person, granted core_app the way design.md says to (Supabase: authenticated)."""
    role = f'core_login_{uuid.uuid4().hex[:8]}'
    # The seed has no satellite rows: give every person contact, government id and special-category data to hide.
    if db.val('select count(*) from person_statutory') == '0':
        db.sql("""insert into person_contact (person_id, personal_email) select id, public_id || '@example.test' from person;
          insert into person_identity (person_id, id_type, id_value) select id, 'national_id', 'X' || public_id from person;
          insert into person_statutory (person_id, date_of_birth, legal_sex) select id, date '1990-01-01', 'x' from person;
          insert into person_special_category (person_id, category, value, purpose)
            select id, 'ethnicity', '"x"', 'equality_monitoring' from person;
          insert into person_relationship (person_id, related_person_id, rel_type)
            select a.id, b.id, 'emergency_contact' from person a join person b on b.public_id = (
              select min(public_id) from person where public_id > a.public_id);""")
    me = db.val('select id from person order by public_id limit 1')
    db.sql(f'create role {role} login; grant core_app to {role}')
    try:
        yield role, me
    finally:
        db.sql(f'drop owned by {role}; drop role {role}', check=False)
        db.sql('delete from person_relationship; delete from person_special_category; delete from person_statutory; delete from person_identity; delete from person_contact', check=False)


def test_rls_test_person_has_rows_to_hide(db, signed_in):
    _, me = signed_in
    assert int(db.val('select count(*) from person')) > 1
    for t in PERSON_SATELLITES:
        assert int(db.val(f'select count(*) from {t}')) > 0, f'seed has no {t} rows, so the next test proves nothing'
    for t in PERSON_SATELLITES:
        assert db.val(f"select count(*) from {t} where person_id = '{me}'") == '1', t


@pytest.mark.parametrize('table', ('person',) + PERSON_SATELLITES + ('employment', 'assignment', 'event_log', 'event_log_status', 'worker_current', 'bp_task', 'bp_instance'))
def test_signed_in_person_reads_no_rows(db, signed_in, table):
    role, me = signed_in
    who = 'id' if table == 'person' else 'person_id'
    col = db.val(f"select count(*) from information_schema.columns where table_name = '{table}' and column_name = '{who}'")
    own = f"select count(*) from {table} where {who} = '{me}'" if col == '1' else 'select 0'
    out = db.val(f"set role {role}; select count(*) from {table}; {own};").splitlines()
    assert out == ['0', '0'], f'{table}: {out}'


def test_signed_in_person_cannot_write_person_data(db, signed_in):
    role, me = signed_in
    # HR-024: personal details change only through the commands, so direct writes are refused outright.
    err = db.error(f"set role {role}; insert into person_statutory (person_id, legal_sex) values (gen_random_uuid(), 'x')")
    assert 'permission denied' in err
    err = db.error(f"""set role {role}; insert into person_special_category (person_id, category, value, purpose)
      values (gen_random_uuid(), 'ethnicity', '"x"', 'equality_monitoring')""")
    assert 'permission denied' in err
    assert 'permission denied' in db.error(f"set role {role}; update person set preferred_name = 'x' returning id")


def test_reference_tables_stay_readable(db, signed_in):
    role, _ = signed_in
    assert int(db.val(f'set role {role}; select count(*) from currency')) > 0
    err = db.error(f"set role {role}; insert into ref_code (domain, code, label) values ('x', 'x', 'x')")
    assert 'permission denied' in err


def test_every_table_granted_to_core_app_has_row_level_security(db):
    assert db.val(TABLES_WITHOUT_RLS) == ''
    # The check catches a new table that ships with a grant and no row-level security.
    out = db.val(f"""begin;
      create table rls_probe (id int); grant select on rls_probe to core_app;
      {TABLES_WITHOUT_RLS};
      rollback;""")
    assert out.splitlines() == ['rls_probe']
    # Views must run as the caller, or they would read past row-level security.
    assert db.val(VIEWS_WITHOUT_INVOKER) == ''
    out = db.val(f"""begin;
      create view rls_probe_v as select 1 as x; grant select on rls_probe_v to core_app;
      {VIEWS_WITHOUT_INVOKER};
      rollback;""")
    assert out.splitlines() == ['rls_probe_v']


def test_person_tables_force_row_level_security(db):
    forced = db.val("""select string_agg(relname, ',' order by relname) from pg_class
      where relname in ('person', 'person_contact', 'person_identity', 'person_statutory', 'person_special_category', 'person_relationship',
                        'employment', 'assignment') and relkind = 'r' and relforcerowsecurity""")
    assert forced.split(',') == sorted(('person',) + PERSON_SATELLITES + ('employment', 'assignment'))
    # Every policy is for core_app (SEC-005 added the rest), except FIN-023's loader policies, which sit only on the
    # tables a load writes, SEC-029's core_service_access, which checks the service account's tables list, and
    # SEC-007's read-only auditor and export policies (select only, checked below and in test_tamper_evident_log.py),
    # and SEC-011's read of the chain salts by the verifier role (select only, test_person_erasure.py).
    # Reference tables stay select-only.
    assert db.val("select string_agg(distinct array_to_string(roles, ','), ' ' order by array_to_string(roles, ',')) from pg_policies where schemaname = current_schema()") \
        == 'core_app core_audit_export,core_auditor core_audit_verifier core_auditor core_loader core_service'
    assert db.val("select string_agg(distinct cmd, ',') from pg_policies where schemaname = current_schema() and 'core_audit_verifier' = any(roles)") == 'SELECT'
    assert db.val("select string_agg(distinct cmd, ',') from pg_policies where schemaname = current_schema() and 'core_auditor' = any(roles)") == 'SELECT'
    assert db.val("""select string_agg(distinct polname, ',') from pg_policy p join pg_roles r on r.oid = any(p.polroles)
      where r.rolname = 'core_service'""") == 'core_service_access'
    assert db.val("""select string_agg(distinct tablename, ',' order by tablename) from pg_policies
      where schemaname = current_schema() and 'core_loader' = any(roles)""") \
        == 'assignment,event_log,load_batch,org_assignment'
    assert db.val("""select string_agg(distinct cmd, ',') from pg_policies
      where schemaname = current_schema() and tablename in ('ref_code', 'currency', 'company')""") == 'SELECT'



def test_core_app_cannot_delete_people(db):
    # SEC-005 gives back delete on person_contact and person_relationship (people move house), policed by class.
    held = db.val("""select string_agg(t, ',') from unnest(array['person', 'person_identity', 'person_statutory', 'person_special_category',
      'person_statutory_history', 'person_special_category_history']) t where has_table_privilege('core_app', t, 'delete')""")
    assert held == ''
