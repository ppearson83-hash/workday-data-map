"""Tests for HR-022 (migration 0014): employment status and dates answerable as-of and as-known.

Same setup as test_core.py. Each scenario uses its own seeded employment so the tests do not depend on order.
"""
import hashlib, os, shutil, subprocess, tempfile, uuid
import pytest

from test_core import CORE, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def emp(n):
    return str(uuid.UUID(hashlib.md5(f'employment:{n}'.encode()).hexdigest()))


@pytest.fixture(scope='module')
def db():
    name = f'status_test_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        yield name
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def q(db, script, check=True):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', '-'],
                       input=script, capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f'psql failed:\n{r.stdout}\n{r.stderr}')
    return r


def last(db, script):
    return q(db, script).stdout.strip().splitlines()[-1]


def event(db, n, event_type, effective):
    return last(db, f"insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service) "
                    f"values ('{event_type}', 'employment', '{emp(n)}', '{effective}', 'hr_test') returning id;")


def status_on(db, n, on, known_at='now()'):
    on = on if on == 'current_date' else f"'{on}'"
    return last(db, f"select status || '|' || coalesce(termination_date::text, '-') from worker_as_of({on}, {known_at}) "
                    f"where employment_id = '{emp(n)}';")


def test_corrected_termination_date_is_answerable_as_known_before_and_after(db):
    # Employment 100 (hired 2021-04-15) leaves on 31 March 2026; the date is later corrected to 30 April.
    ev1 = event(db, 100, 'worker.terminated', '2026-03-31')
    q(db, f"select employment_terminate('{emp(100)}', '2026-03-31', {ev1});")
    before_correction = last(db, 'select clock_timestamp();')
    ev2 = event(db, 100, 'worker.termination_corrected', '2026-04-30')
    q(db, f"select employment_correct_termination('{emp(100)}', '2026-04-30', {ev2});")
    # The two expected rows, committed: as believed before the correction, then as known now.
    assert status_on(db, 100, '2026-04-15', f"'{before_correction}'") == 'terminated|2026-03-31'
    assert status_on(db, 100, '2026-04-15') == 'active|-'
    assert status_on(db, 100, '2026-05-01') == 'terminated|2026-04-30'
    # Every version carries the event that caused it.
    assert last(db, f"select count(*) filter (where event_id is null) || '|' || count(distinct event_id) "
                    f"from employment_status where employment_id = '{emp(100)}';") == '0|3'


def test_rescinded_termination_returns_to_active_and_keeps_the_old_version(db):
    rows_before = int(last(db, 'select count(*) from employment_status;'))
    ev1 = event(db, 101, 'worker.terminated', '2026-06-30')
    q(db, f"select employment_terminate('{emp(101)}', '2026-06-30', {ev1});")
    while_terminated = last(db, 'select clock_timestamp();')
    ev2 = event(db, 101, 'worker.termination_rescinded', '2026-06-30')
    q(db, f"select employment_rescind_termination('{emp(101)}', {ev2});")
    assert status_on(db, 101, 'current_date') == 'active|-'
    assert status_on(db, 101, 'current_date', f"'{while_terminated}'") == 'terminated|2026-06-30'
    assert last(db, f"select status from worker_current where id = '{emp(101)}';") == 'active'
    # Nothing was deleted: the table only grows.
    assert int(last(db, 'select count(*) from employment_status;')) > rows_before


def test_history_is_never_changed_or_deleted(db):
    vid = last(db, f"select min(id) from employment_status where employment_id = '{emp(102)}';")
    for stmt in [f"update employment_status set status = 'terminated' where id = {vid}",
                 f"update employment_status set valid_during = daterange('2020-01-01', null) where id = {vid}",
                 f"delete from employment_status where id = {vid}",
                 "truncate employment_status"]:
        r = q(db, stmt, check=False)
        assert r.returncode and 'employment_status' in r.stderr, stmt
    privs = last(db, "select has_table_privilege('core_app', 'employment_status', 'UPDATE') || '|' || "
                     "has_table_privilege('core_app', 'employment_status', 'DELETE') || '|' || "
                     "has_table_privilege('core_app', 'employment_status', 'INSERT');")
    assert privs == 'false|false|false'


def test_two_overlapping_current_versions_are_refused(db):
    r = q(db, f"""insert into employment_status (employment_id, status, valid_during, event_id)
select '{emp(103)}', 'on_leave', daterange('2026-01-01', null), min(id) from event_log;""", check=False)
    assert r.returncode and 'conflicting key value violates exclusion constraint' in r.stderr


def test_on_leave_dates_are_held_on_the_version(db):
    ev = event(db, 104, 'worker.leave_started', '2026-02-02')
    q(db, f"select employment_status_set('{emp(104)}', 'on_leave', '2026-02-02', {ev}, '2026-05-04');")
    out = last(db, f"select status || '|' || leave_start || '|' || leave_return from employment_status_as_of('{emp(104)}', '2026-03-01');")
    assert out == 'on_leave|2026-02-02|2026-05-04'


def test_migration_runs_on_an_existing_seed_and_reruns_as_a_no_op():
    name = f'status_mig_{uuid.uuid4().hex[:10]}'
    tmp = tempfile.mkdtemp()
    try:
        # A copy of the core without 0014 and later, migrated and seeded, then the real migrations on top.
        shutil.copytree(CORE, os.path.join(tmp, 'core'), ignore=shutil.ignore_patterns('__pycache__'))
        for f in os.listdir(os.path.join(tmp, 'core', 'migrations')):
            if f >= '0014':
                os.remove(os.path.join(tmp, 'core', 'migrations', f))
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
        run(os.path.join(tmp, 'core', 'migrate.sh'), '-d', name)
        run(os.path.join(tmp, 'core', 'seed.sh'), '-d', name)
        assert 'applied 0014_employment_status_history' in run(os.path.join(CORE, 'migrate.sh'), '-d', name).stdout
        assert 'core migrations: 0 applied' in run(os.path.join(CORE, 'migrate.sh'), '-d', name).stdout
        out = q(name, "select count(*) || '|' || count(distinct employment_id) || '|' || "
                      "count(*) filter (where status = 'active') from employment_status;").stdout.strip()
        assert out == '209|209|209'
        assert q(name, "select count(*) from worker_as_of() where status = 'active';").stdout.strip() == '209'
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        shutil.rmtree(tmp, ignore_errors=True)
