"""Tests for HR-022 (migration 0014): employment status and dates answerable as-of and as-known.

Same setup as test_core.py. Each scenario uses its own seeded employment so the tests do not depend on order.
"""
import hashlib, os, shutil, subprocess, tempfile, uuid
import pytest

from test_core import CORE, run, seed_base_only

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
    assert status_on(db, 100, '2026-04-15') == 'active|2026-04-30'  # the termination date as known, like before
    assert status_on(db, 100, '2026-05-01') == 'terminated|2026-04-30'
    # The versions the processes wrote carry the events that caused them.
    assert last(db, f"select string_agg(distinct event_id::text, ',' order by event_id::text) from employment_status "
                    f"where employment_id = '{emp(100)}' and event_id is not null;") == ','.join(sorted([ev1, ev2]))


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
                 f"update employment_status set recorded_during = 'empty' where id = {vid}",
                 "truncate employment_status"]:
        r = q(db, stmt, check=False)
        assert r.returncode and 'employment_status' in r.stderr, stmt
    privs = last(db, "select has_table_privilege('core_app', 'employment_status', 'UPDATE') || '|' || "
                     "has_table_privilege('core_app', 'employment_status', 'DELETE') || '|' || "
                     "has_table_privilege('core_app', 'employment_status', 'INSERT');")
    assert privs == 'false|false|false'


def test_two_overlapping_current_versions_are_refused(db):
    r = q(db, f"""insert into employment_status (employment_id, status, valid_during, event_id)
select '{emp(103)}', 'on_leave', daterange('2026-01-01', null), null;""", check=False)
    assert r.returncode and 'conflicting key value violates exclusion constraint' in r.stderr


def test_on_leave_dates_are_held_on_the_version(db):
    ev = event(db, 104, 'worker.leave_started', '2026-02-02')
    q(db, f"select employment_status_set('{emp(104)}', 'on_leave', '2026-02-02', {ev}, '2026-05-04');")
    out = last(db, f"select status || '|' || leave_start || '|' || leave_return from employment_status_as_of('{emp(104)}', '2026-03-01');")
    assert out == 'on_leave|2026-02-02|2026-05-04'


def worker_current(db, n):
    return last(db, f"select status || '|' || coalesce(termination_date::text, '-') from worker_current where id = '{emp(n)}';")


def test_correcting_or_rescinding_a_termination_returns_to_the_status_it_followed(db):
    # On leave from 1 May, terminated 1 June, the date then corrected to 15 June: on leave until then, not active.
    ev = event(db, 105, 'worker.leave_started', '2026-05-01')
    q(db, f"select employment_status_set('{emp(105)}', 'on_leave', '2026-05-01', {ev});")
    ev = event(db, 105, 'worker.terminated', '2026-06-01')
    q(db, f"select employment_terminate('{emp(105)}', '2026-06-01', {ev});")
    ev = event(db, 105, 'worker.termination_corrected', '2026-06-15')
    q(db, f"select employment_correct_termination('{emp(105)}', '2026-06-15', {ev});")
    assert status_on(db, 105, '2026-06-10') == 'on_leave|2026-06-15'
    ev = event(db, 105, 'worker.termination_rescinded', '2026-06-15')
    q(db, f"select employment_rescind_termination('{emp(105)}', {ev});")
    assert status_on(db, 105, '2026-06-20') == 'on_leave|-'
    assert last(db, f"select leave_start from employment_status_as_of('{emp(105)}', '2026-06-20');") == '2026-05-01'


def test_a_status_change_keeps_a_later_planned_termination(db):
    ev = event(db, 106, 'worker.terminated', '2099-06-30')
    q(db, f"select employment_terminate('{emp(106)}', '2099-06-30', {ev});")
    assert worker_current(db, 106) == 'active|2099-06-30'
    ev = event(db, 106, 'worker.leave_started', '2026-05-01')
    q(db, f"select employment_status_set('{emp(106)}', 'on_leave', '2026-05-01', {ev});")
    assert status_on(db, 106, '2099-07-01') == 'terminated|2099-06-30'
    assert status_on(db, 106, '2050-01-01') == 'on_leave|2099-06-30'


def test_plain_writes_to_employment_are_followed_by_history(db):
    before = last(db, 'select clock_timestamp();')
    q(db, f"update employment set status = 'terminated', termination_date = current_date where id = '{emp(107)}';")
    assert worker_current(db, 107) == f"terminated|{last(db, 'select current_date;')}"
    assert status_on(db, 107, 'current_date') == f"terminated|{last(db, 'select current_date;')}"
    assert status_on(db, 107, 'current_date', f"'{before}'") == 'active|-'
    assert last(db, f"select status from worker_as_of(current_date - 1) where employment_id = '{emp(107)}';") == 'active'
    # Taking the termination back out by a plain write returns the employment to active.
    q(db, f"update employment set status = 'active', termination_date = null where id = '{emp(107)}';")
    assert worker_current(db, 107) == 'active|-'
    # A pre-hire employment that the hire process then makes active reads active, from its hire date.
    q(db, f"""insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
select '{emp(9002)}', person_id, 'W09002', 'employee', 'pre_hire', current_date - 3, false from employment where id = '{emp(108)}';""")
    assert worker_current(db, 9002) == 'pre_hire|-'
    q(db, f"update employment set status = 'active' where id = '{emp(9002)}';")
    assert worker_current(db, 9002) == 'active|-'
    assert last(db, f"select status from worker_as_of(current_date - 3) where employment_id = '{emp(9002)}';") == 'active'
    # Moving the hire date moves the start of the history.
    q(db, f"update employment set hire_date = current_date - 10 where id = '{emp(9002)}';")
    assert last(db, f"select status || '|' || (hire_date = current_date - 10) from worker_as_of(current_date - 7) "
                    f"where employment_id = '{emp(9002)}';") == 'active|true'


def test_plain_writes_keep_a_planned_date_and_reach_a_pre_hire(db):
    q(db, f"update employment set status = 'terminated', termination_date = current_date + 30 where id = '{emp(110)}';")
    planned = last(db, 'select current_date + 30;')
    assert worker_current(db, 110) == f'terminated|{planned}'
    assert status_on(db, 110, 'current_date') == f'terminated|{planned}'
    # A hire withdrawn before its start date.
    q(db, f"""insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
select '{emp(9004)}', person_id, 'W09004', 'employee', 'pre_hire', current_date + 30, false from employment where id = '{emp(111)}';
update employment set status = 'terminated' where id = '{emp(9004)}';""")
    assert last(db, f"select status from worker_as_of(current_date + 40) where employment_id = '{emp(9004)}';") == 'terminated'
    # A hire activated ahead of its start date is active from the start date.
    q(db, f"""insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
select '{emp(9005)}', person_id, 'W09005', 'employee', 'pre_hire', current_date + 30, false from employment where id = '{emp(112)}';
update employment set status = 'active' where id = '{emp(9005)}';""")
    assert last(db, f"select status from worker_as_of(current_date + 40) where employment_id = '{emp(9005)}';") == 'active'


def test_versions_are_recorded_and_closed_now_only(db):
    vid = last(db, f"select min(id) from employment_status where employment_id = '{emp(113)}' and upper_inf(recorded_during);")
    for stmt in [f"update employment_status set recorded_during = tstzrange(lower(recorded_during), '2099-01-01') where id = {vid}",
                 f"insert into employment_status (employment_id, status, valid_during, recorded_during) "
                 f"values ('{emp(113)}', 'active', daterange('1990-01-01', '1990-02-01'), tstzrange('2001-01-01', null))"]:
        r = q(db, stmt, check=False)
        assert r.returncode and 'employment_status' in r.stderr, stmt


def test_an_appended_hire_event_cannot_write_history(db):
    # Anyone who may append events could once forge the first version (and its recorded time) this way.
    q(db, f"""insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
select '{emp(9003)}', person_id, 'W09003', 'employee', 'pre_hire', current_date + 30, false from employment where id = '{emp(109)}';""")
    snapshot = "select string_agg(status || valid_during::text || recorded_during::text, ';' order by id) from employment_status " \
               f"where employment_id = '{emp(9003)}';"
    before = last(db, snapshot)
    q(db, f"""insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, actor_service)
values ('worker.hired', 'employment', '{emp(9003)}', '2001-01-01', '2001-01-01', 'attacker');""")
    assert last(db, snapshot) == before
    assert last(db, f"select (min(lower(recorded_during)) > now() - interval '1 hour')::text from employment_status "
                    f"where employment_id = '{emp(9003)}';") == 'true'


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
        # Only the 209 base people: the HR-023 cases need 0014 and 0020, which this schema does not have yet. The 209
        # and 203 asserted below therefore still count the base people alone.
        seed_base_only(name)
        # States the backfill must keep: on leave, terminated with no date, active with a planned termination,
        # terminated with a date.
        q(name, f"""update employment set status = 'on_leave' where id = '{emp(1 + 200)}';
update employment set status = 'terminated' where id = '{emp(202)}';
update employment set termination_date = '2099-06-30' where id = '{emp(203)}';
update employment set status = 'terminated', termination_date = '2026-03-31' where id = '{emp(204)}';
update employment set status = 'on_leave', termination_date = current_date + 60 where id = '{emp(205)}';
update employment set status = 'on_leave', termination_date = '2026-01-31' where id = '{emp(206)}';
update employment set status = 'terminated', termination_date = current_date + 60 where id = '{emp(207)}';
insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, actor_service)
values ('worker.hired', 'employment', '{emp(208)}', '2020-01-01', '2099-01-01', 'attacker');""")
        everyone_else = f"select string_agg(status || '|' || coalesce(termination_date::text, '-'), ',' order by id) " \
                        f"from worker_current where id <> '{emp(206)}';"
        before = q(name, everyone_else).stdout.strip()
        assert 'applied 0014_employment_status_history' in run(os.path.join(CORE, 'migrate.sh'), '-d', name).stdout
        assert 'core migrations: 0 applied' in run(os.path.join(CORE, 'migrate.sh'), '-d', name).stdout
        assert q(name, everyone_else).stdout.strip() == before
        # On leave with a planned termination: on leave until it, then terminated.
        assert status_on(name, 205, 'current_date') == f"on_leave|{last(name, 'select current_date + 60;')}"
        assert last(name, f"select status from worker_as_of(current_date + 61) where employment_id = '{emp(205)}';") == 'terminated'
        # On leave but with a termination date already past: the termination wins from that date.
        assert worker_current(name, 206) == 'terminated|2026-01-31'
        # Terminated ahead of a planned date: terminated now, and the date is kept.
        assert worker_current(name, 207) == f"terminated|{last(name, 'select current_date + 60;')}"
        assert status_on(name, 207, 'current_date') == f"terminated|{last(name, 'select current_date + 60;')}"
        # Event times are not trusted: everything is recorded at migration time.
        assert last(name, "select (max(lower(recorded_during)) < now() + interval '1 day' and "
                          "min(lower(recorded_during)) > now() - interval '1 day')::text from employment_status;") == 'true'
        assert worker_current(name, 201) == 'on_leave|-'
        assert worker_current(name, 202) == 'terminated|-'
        assert worker_current(name, 203) == 'active|2099-06-30'
        assert status_on(name, 203, '2099-07-01') == 'terminated|2099-06-30'
        assert status_on(name, 204, '2026-03-30') == 'active|2026-03-31'
        assert status_on(name, 204, '2026-04-01') == 'terminated|2026-03-31'
        assert q(name, "select count(distinct employment_id) from employment_status;").stdout.strip() == '209'
        assert q(name, "select count(*) from worker_as_of() where status = 'active';").stdout.strip() == '203'
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        shutil.rmtree(tmp, ignore_errors=True)


def test_every_plain_update_between_states_succeeds_and_both_views_agree(db):
    # 4 statuses x 3 hire dates x 4 termination dates = 48 states. Each is inserted, then updated to every state
    # (2,304 updates, each in its own subtransaction). None may fail, and today worker_current and worker_as_of must
    # say the same status and termination date, which must be the row's.
    out = q(db, """
create temp table fuzz_fail (msg text);
do $$
<<fuzz>>
declare a record; b record; n int := 0; pid uuid; id uuid; wc record; wa record; e record; m text;
begin
  select person_id into pid from employment limit 1;
  for a in select s, h, t from unnest(array['pre_hire','active','on_leave','terminated']) s,
             unnest(array[null, current_date - 60, current_date + 60]::date[]) h,
             unnest(array[null, current_date - 30, current_date, current_date + 30]::date[]) t loop
    for b in select s, h, t from unnest(array['pre_hire','active','on_leave','terminated']) s,
               unnest(array[null, current_date - 60, current_date + 60]::date[]) h,
               unnest(array[null, current_date - 30, current_date, current_date + 30]::date[]) t loop
      n := n + 1;
      id := md5('fuzz:' || n)::uuid;
      m := null;
      begin
        insert into employment (id, person_id, worker_number, worker_type, status, hire_date, termination_date, is_primary)
        values (id, pid, 'F' || n, 'employee', a.s, a.h, a.t, false);
        update employment set status = b.s, hire_date = b.h, termination_date = b.t where employment.id = fuzz.id;
        select status, termination_date into wc from worker_current where worker_current.id = fuzz.id;
        select status, termination_date into wa from worker_as_of() w where w.employment_id = fuzz.id;
        select status into e from employment where employment.id = fuzz.id;
        if (wc.status, wc.termination_date) is distinct from (wa.status, wa.termination_date) or wc.termination_date is distinct from b.t
           or wc.status is distinct from e.status then
          m := format('%s -> %s: current %s, as_of %s', a, b, wc, wa);
        end if;
        raise exception 'rollback' using errcode = 'P0001';  -- undo this case; m survives
      exception when sqlstate 'P0001' then
        if m is not null then insert into fuzz_fail values (m); end if;
                when others then
                  -- Refused by design: a status over a termination in effect, or a termination before the hire.
                  if sqlerrm not like '%is terminated from%clear or move termination_date%'
                     and sqlerrm not like '%is before the hire date%' then
                    insert into fuzz_fail values (format('%s -> %s: %s', a, b, sqlerrm));
                  end if;
      end;
    end loop;
  end loop;
end fuzz $$;
select (select count(*) from fuzz_fail) || E'\\n' || coalesce((select string_agg(msg, E'\\n') from (select msg from fuzz_fail limit 10) f), '');
""").stdout.strip()
    assert out.split('\n')[0] in ('', '0'), out


def test_no_show_fixed_term_and_moved_hire_date(db):
    # A no-show (terminated on the hire date) can be rescinded.
    q(db, f"update employment set status = 'terminated', termination_date = hire_date where id = '{emp(114)}';")
    q(db, f"update employment set status = 'active', termination_date = null where id = '{emp(114)}';")
    assert worker_current(db, 114) == 'active|-'
    # A fixed-term pre-hire keeps its end date in history from the start.
    q(db, f"""insert into employment (id, person_id, worker_number, worker_type, status, hire_date, termination_date, is_primary)
select '{emp(9006)}', person_id, 'W09006', 'employee', 'pre_hire', current_date + 30, current_date + 395, false
from employment where id = '{emp(115)}';""")
    assert last(db, f"select status || '|' || (termination_date = current_date + 395) from worker_as_of(current_date + 400) "
                    f"where employment_id = '{emp(9006)}';") == 'terminated|true'
    # After a corrected termination, the hire date can still move past the old termination date.
    q(db, f"update employment set termination_date = current_date + 60 where id = '{emp(9006)}';")
    q(db, f"update employment set termination_date = current_date + 120 where id = '{emp(9006)}';")
    q(db, f"update employment set hire_date = current_date + 90 where id = '{emp(9006)}';")
    assert last(db, f"select status || '|' || (hire_date = current_date + 90) from worker_as_of(current_date + 100) "
                    f"where employment_id = '{emp(9006)}';") == 'pre_hire|true'


def test_column_and_history_stay_together_and_bad_inputs_are_refused(db):
    # Entering a termination after the fact makes the row terminated, so access control (which reads the column) agrees.
    q(db, f"update employment set termination_date = current_date - 1 where id = '{emp(116)}';")
    assert last(db, f"select status from employment where id = '{emp(116)}';") == 'terminated'
    # Setting it active again over that termination is refused; clearing the date is the way back.
    r = q(db, f"update employment set status = 'active' where id = '{emp(116)}';", check=False)
    assert r.returncode and 'clear or move termination_date' in r.stderr
    q(db, f"update employment set status = 'active', termination_date = null where id = '{emp(116)}';")
    assert worker_current(db, 116) == 'active|-'
    # Process changes cannot start before the hire date, and must cite an event about this employment.
    ev = event(db, 117, 'worker.leave_started', '2000-01-01')
    r = q(db, f"select employment_status_set('{emp(117)}', 'on_leave', '2000-01-01', {ev});", check=False)
    assert r.returncode and 'change the hire date instead' in r.stderr
    other = event(db, 118, 'worker.terminated', '2026-06-30')
    r = q(db, f"select employment_terminate('{emp(117)}', '2026-06-30', {other});", check=False)
    assert r.returncode and 'is not about employment' in r.stderr


def test_a_write_from_an_older_transaction_asks_for_a_retry(db):
    import time
    a = subprocess.Popen(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c',
                          f"begin; select pg_sleep(2); update employment set status = 'on_leave' where id = '{emp(119)}'; commit;"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(0.5)
    q(db, f"update employment set termination_date = current_date + 90 where id = '{emp(119)}';")
    _, err = a.communicate(timeout=30)
    # A serialization failure, which retry logic handles, not a data error.
    assert a.returncode and 'changed after this transaction began' in err, err


def test_the_daily_run_moves_the_column_when_a_planned_termination_arrives(db):
    # Planned for tomorrow, then pretend tomorrow has come by back-dating the version within one transaction.
    out = last(db, f"""begin;
update employment set termination_date = current_date + 1 where id = '{emp(120)}';
select employment_status_put('{emp(120)}', 'terminated', current_date, null, null, current_date + 1);
select employment_status_daily();
select status from employment where id = '{emp(120)}';
rollback;""")
    assert out == 'terminated'


def test_unrelated_writes_keep_plans_and_early_terminations_can_be_undone(db):
    # A return from leave planned for today, before the daily run: an unrelated write must not undo it.
    out = last(db, f"""begin;
select employment_status_put('{emp(121)}', 'on_leave', current_date - 10, null, null, null, current_date - 10);
update employment set status = 'on_leave' where id = '{emp(121)}';
select employment_status_put('{emp(121)}', 'active', current_date, null, null);
update employment set termination_date = current_date + 60 where id = '{emp(121)}';
select status from employment_status_as_of('{emp(121)}', current_date);
rollback;""")
    assert out == 'active'
    # Terminated ahead of a planned date, then back to active: active until the planned date.
    q(db, f"update employment set status = 'terminated', termination_date = current_date + 30 where id = '{emp(122)}';")
    q(db, f"update employment set status = 'active' where id = '{emp(122)}';")
    assert worker_current(db, 122) == f"active|{last(db, 'select current_date + 30;')}"
    assert last(db, f"select status from worker_as_of(current_date + 31) where employment_id = '{emp(122)}';") == 'terminated'
    # A termination before the hire date is refused.
    r = q(db, f"update employment set termination_date = hire_date - 200 where id = '{emp(123)}';", check=False)
    assert r.returncode and 'is before the hire date' in r.stderr


def test_process_functions_mixed_with_plain_writes(db):
    plus = lambda n: last(db, f'select current_date + {n};')
    # Terminated now with a later leaving date, then the date corrected by the process: still terminated.
    q(db, f"update employment set status = 'terminated', termination_date = current_date + 30 where id = '{emp(124)}';")
    ev = event(db, 124, 'worker.termination_corrected', plus(45))
    q(db, f"select employment_correct_termination('{emp(124)}', current_date + 45, {ev});")
    assert worker_current(db, 124) == f'terminated|{plus(45)}'
    # The same leaver terminated again by an integration, then rescinded: active, with nothing left behind.
    q(db, f"update employment set status = 'terminated', termination_date = current_date + 30 where id = '{emp(125)}';")
    ev = event(db, 125, 'worker.terminated', plus(30))
    q(db, f"select employment_terminate('{emp(125)}', current_date + 30, {ev});")
    ev = event(db, 125, 'worker.terminated', plus(40))
    q(db, f"select employment_terminate('{emp(125)}', current_date + 40, {ev});")
    assert worker_current(db, 125) == f'terminated|{plus(40)}'
    ev = event(db, 125, 'worker.termination_rescinded', plus(40))
    q(db, f"select employment_rescind_termination('{emp(125)}', {ev});")
    assert worker_current(db, 125) == 'active|-'
    assert last(db, f"select status from worker_as_of(current_date + 60) where employment_id = '{emp(125)}';") == 'active'


def test_random_mixes_of_process_functions_and_plain_writes(db):
    script = open(os.path.join(os.path.dirname(__file__), 'fuzz_employment_status_mixed.sql')).read()
    out = q(db, script).stdout.strip().splitlines()
    assert out[0] == '0', '\n'.join(out)


def test_a_withdrawn_pre_hire_keeps_its_start_and_can_be_restored(db):
    for n, undo in [(9007, "update employment set status = 'pre_hire' where id = '{e}';"),
                    (9008, "select employment_rescind_termination('{e}', null);")]:
        q(db, f"""insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
select '{emp(n)}', person_id, 'W0{n}', 'employee', 'pre_hire', current_date + 33, false from employment where id = '{emp(126)}';
update employment set status = 'terminated' where id = '{emp(n)}';""")
        assert last(db, f"select (hire_date = current_date + 33)::text from worker_as_of() where employment_id = '{emp(n)}';") == 'true'
        q(db, undo.format(e=emp(n)))
        assert worker_current(db, n) == 'pre_hire|-'
        assert last(db, f"select status || '|' || (hire_date = current_date + 33) from worker_as_of(current_date + 40) "
                        f"where employment_id = '{emp(n)}';") == 'pre_hire|true'


def test_the_termination_date_is_the_last_day_employed(db):
    # Workday's meaning (blueprint/hr/business-processes.md): terminated from the day after.
    q(db, f"update employment set termination_date = current_date where id = '{emp(127)}';")
    assert last(db, f"select status from employment where id = '{emp(127)}';") == 'active'
    assert last(db, f"select status from worker_as_of(current_date) where employment_id = '{emp(127)}';") == 'active'
    assert last(db, f"select status from worker_as_of(current_date + 1) where employment_id = '{emp(127)}';") == 'terminated'
    # A past termination entered with the wrong date, moved later by a plain write: employed again until then.
    q(db, f"update employment set termination_date = current_date - 3 where id = '{emp(128)}';")
    assert worker_current(db, 128) == f"terminated|{last(db, 'select current_date - 3;')}"
    q(db, f"update employment set termination_date = current_date + 28 where id = '{emp(128)}';")
    assert worker_current(db, 128) == f"active|{last(db, 'select current_date + 28;')}"
    assert last(db, f"select status from worker_as_of(current_date + 29) where employment_id = '{emp(128)}';") == 'terminated'


def test_a_no_show_reversed_then_hired_stays_active(db):
    q(db, f"""insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
select '{emp(9009)}', person_id, 'W09009', 'employee', 'pre_hire', current_date - 1, false from employment where id = '{emp(129)}';
update employment set status = 'terminated' where id = '{emp(9009)}';
update employment set status = 'pre_hire' where id = '{emp(9009)}';
update employment set status = 'active' where id = '{emp(9009)}';
select employment_status_daily();""")
    assert worker_current(db, 9009) == 'active|-'
    assert last(db, f"select status from employment where id = '{emp(9009)}';") == 'active'
