"""HR-007 (migration 0044): governed people analytics views. Every rpt view column has a comment, headcount answers
as of any date and as known at any moment (the expected figures below are worked out by hand from the fixture), and
movements, absence, pay bands, span of control and cycle time come out of the views.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_people_analytics.py -q
"""
import datetime, os, subprocess, uuid
import pytest

from test_core import CORE, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()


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
        return self.sql(q).stdout.strip().splitlines()[-1]


# The fixture: four people in one test company, RPT-TEST.
#   E1 hired 2025-01-01, FTE 1, still employed.
#   E2 hired 2025-03-01, FTE 0.5. Terminated with a last day of 2025-09-30 (known at K1), then corrected to 2025-06-30.
#   E3 a pending hire starting today + 30, FTE 1.
#   E4 hired 2024-06-01, FTE 1, left on 2025-01-15.
D1, D2 = '2025-01-10', '2025-08-01'
D3 = str(TODAY + datetime.timedelta(days=45))


@pytest.fixture(scope='module')
def db():
    name = f'core_hr007_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        d = DB(name)
        d.co = d.val("insert into org_unit (org_type, code, name) values ('company', 'RPT-TEST', 'HR-007 test company') returning id;")
        d.emp = {}
        for n, (hire, status, fte) in {1: ('2025-01-01', 'active', 1), 2: ('2025-03-01', 'active', 0.5),
                                        3: (str(TODAY + datetime.timedelta(days=30)), 'pre_hire', 1),
                                        4: ('2024-06-01', 'active', 1)}.items():
            p = d.val(f"""insert into person (public_id, preferred_name, legal_name) values ('P-RPT0{n}', 'Rpt {n}',
                          '{{"given": "Rpt", "family": "{n}"}}') returning id;""")
            e = d.val(f"""insert into employment (person_id, worker_number, worker_type, status, hire_date, is_primary)
                          values ('{p}', 'W-RPT0{n}', 'employee', '{status}', '{hire}', true) returning id;""")
            ev = d.val(f"""insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service)
                           values ('worker.hired', 'employment', '{e}', '{hire}', 'seed') returning id;""")
            d.sql(f"""insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id)
                      values ('{e}', '{d.co}', 'company', daterange('{hire}', null), {ev});
                      insert into assignment (employment_id, fte, valid_during, event_id)
                      values ('{e}', {fte}, daterange('{hire}', null), {ev});""")
            d.emp[n] = e
        d.sql(f"update employment set status = 'terminated', termination_date = '2025-01-15' where id = '{d.emp[4]}';")
        ev = d.val(f"""insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service)
                       values ('worker.terminated', 'employment', '{d.emp[2]}', '2025-09-30', 'seed') returning id;""")
        d.sql(f"select employment_terminate('{d.emp[2]}', '2025-09-30', {ev});")
        d.k1 = d.val('select clock_timestamp();')
        ev = d.val(f"""insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service)
                       values ('worker.termination_corrected', 'employment', '{d.emp[2]}', '2025-06-30', 'seed') returning id;""")
        d.sql(f"select employment_correct_termination('{d.emp[2]}', '2025-06-30', {ev});")
        yield d
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def taken_line_sql(employment, days, cancelled=0):
    """SQL (run as the owner) for an approved time-off request with its taken line, and a cancelled line if asked,
    with the request, task and events the ledger's check needs."""
    cancel = (f"""insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, leave_request_id,
                    bp_task_id, submit_event_id, decision_event_id, note)
                  select employment_id, 'ANNUAL', 'cancelled', {cancelled}, current_date, id, bp_task_id, submit_event_id,
                         decision_event_id, 'rpt' from r;""" if cancelled else '')
    return f"""
      with p as (select person_id from employment where id = '{employment}'),
      i as (insert into bp_instance (bp_type, bp_version, input, status)
            select bp_type, version, '{{}}', 'completed' from bp_definition order by bp_type limit 1 returning id),
      t as (insert into bp_task (bp_instance_id, step_key, step_type, status, created_at, decided_at, decided_by)
            select i.id, 'rpt_leave', 'approval', 'approved', now(), now(), p.person_id from i, p returning id),
      ev as (insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service)
             values ('leave.submitted', 'employment', '{employment}', current_date, 'seed'),
                    ('leave.approved', 'employment', '{employment}', current_date, 'seed') returning id),
      r0 as (insert into leave_request (plan_code, employment_id, requester_person_id, approver_person_id, start_date,
               end_date, days, status, bp_instance_id, bp_task_id, submit_event_id, decision_event_id)
             select 'ANNUAL', '{employment}', p.person_id,
                    (select id from person where id <> p.person_id order by public_id limit 1), current_date, current_date, {-days}, 'approved',
                    i.id, t.id, (select min(id) from ev), (select max(id) from ev) from p, i, t
             returning id, employment_id, bp_task_id, submit_event_id, decision_event_id)
      insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, leave_request_id, bp_task_id,
                                submit_event_id, decision_event_id, note)
      select employment_id, 'ANNUAL', 'taken', {days}, current_date, id, bp_task_id, submit_event_id, decision_event_id, 'rpt'
      from r0 returning leave_request_id;""" + (f"""
      with r as (select * from leave_request where employment_id = '{employment}' order by created_at desc limit 1)
      {cancel}""" if cancelled else '')


def headcount(d, on, known_at='now()'):
    return d.val(f"""select count(*) || '|' || coalesce(sum(fte), 0)::float8 || '|' ||
                     coalesce(string_agg(worker_number, ',' order by worker_number), '-')
                     from rpt_headcount_on('{on}', {known_at}) where worker_number like 'W-RPT%';""")


def test_every_rpt_view_and_column_has_a_comment(db):
    missing = db.sql("""select c.relname || coalesce('.' || a.attname, '') from pg_class c
        left join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
        where c.relnamespace = current_schema()::regnamespace and c.relname like 'rpt\\_%' and c.relkind in ('v', 'r')
          and ((a.attname is null and obj_description(c.oid, 'pg_class') is null)
               or (a.attname is not null and col_description(c.oid, a.attnum) is null))
        order by 1;""").stdout.split()
    assert missing == []
    views = set(db.sql("select relname from pg_class where relname like 'rpt\\_%' and relkind = 'v';").stdout.split())
    assert views >= {'rpt_headcount', 'rpt_movements', 'rpt_absence', 'rpt_comp_bands', 'rpt_span_of_control',
                     'rpt_process_cycle_time', 'rpt_open_tasks', 'rpt_open_positions'}
    # Every view runs as the reader.
    assert db.val("""select count(*) from pg_class where relname like 'rpt\\_%' and relkind = 'v'
                     and not coalesce('security_invoker=true' = any(reloptions), false);""") == '0'
    # Every measure is written down, and names a source that exists.
    for code, source in [r.split('|') for r in db.sql('select code, source from rpt_metric order by code;').stdout.split('\n') if r]:
        assert source.split('(')[0].split(' ')[0] in views | {'rpt_headcount_on', 'rpt_movements_between'}, code
    assert {'headcount', 'fte', 'turnover', 'absence_rate', 'span_of_control'} <= set(
        db.sql('select code from rpt_metric;').stdout.split())


def test_headcount_as_of_three_dates_matches_the_hand_count(db):
    # 2025-01-10: E1 (hired 1 Jan) and E4 (leaves 15 Jan). E2 starts in March.
    assert headcount(db, D1) == '2|2|W-RPT01,W-RPT04'
    # 2025-08-01, as known now: E2's corrected last day was 30 June, so only E1.
    assert headcount(db, D2) == '1|1|W-RPT01'
    # The same date as it was known before the correction (last day 30 September): E1 and E2 at half time.
    assert headcount(db, D2, f"'{db.k1}'") == '2|1.5|W-RPT01,W-RPT02'
    # A future date past the pending hire's start: E1 and E3.
    assert headcount(db, D3) == '2|2|W-RPT01,W-RPT03'
    # Today: E3 has not started yet.
    assert headcount(db, str(TODAY)) == '1|1|W-RPT01'
    # Known before any of it was written: an employment with status history counts only from what was recorded,
    # so nobody with history shows as known in 1990 (the column fallback is only for employments with none).
    assert headcount(db, str(TODAY), "'1990-01-01'") == '0|0|-'
    assert db.val('''select count(*) from rpt_headcount_on(current_date, '1990-01-01') h
                     where exists (select 1 from employment_status s where s.employment_id = h.employment_id);''') == '0'


def test_before_the_0014_backfill_an_upgraded_employment_is_read_from_its_columns(db):
    # On an upgraded database 0014 recorded every employment's first version at the moment it ran, so nothing is
    # recorded before then. Make E1's first version stand for that backfill (as if 0014 ran when it was written):
    # just before it, E1 is counted from its columns; E4, whose history started at another moment, is not.
    first = db.val(f"select min(lower(recorded_during)) from employment_status where employment_id = '{db.emp[1]}';")
    was = db.val("select applied_at from core_schema_migration where version = '0014_employment_status_history';")
    db.sql(f"update core_schema_migration set applied_at = '{first}' where version = '0014_employment_status_history';")
    try:
        before = f"'{first}'::timestamptz - interval '1 millisecond'"
        assert headcount(db, D1, before) == '1|1|W-RPT01'
    finally:
        db.sql(f"update core_schema_migration set applied_at = '{was}' where version = '0014_employment_status_history';")
    assert headcount(db, D1, f"'{first}'::timestamptz - interval '1 millisecond'") == '0|0|-'
    assert db.val(f"select count(*) from rpt_headcount where company_id = '{db.co}';") == '1'


def test_movements_count_joiners_and_leavers_as_known(db):
    q = """select string_agg(movement || ':' || worker_number || ':' || effective_date, ',' order by effective_date, movement)
           from rpt_movements_between('2025-01-01', '2025-12-31', {k}) m join employment e on e.id = m.employment_id
           where e.worker_number like 'W-RPT%';"""
    assert db.val(q.format(k='now()')) == ('hire:W-RPT01:2025-01-01,termination:W-RPT04:2025-01-15,'
                                          'hire:W-RPT02:2025-03-01,termination:W-RPT02:2025-06-30')
    assert db.val(q.format(k=f"'{db.k1}'")).endswith('termination:W-RPT02:2025-09-30')
    # Turnover for 2025 by the written formula: 2 leavers / average of headcount on 1 Jan (E1, E4) and 31 Dec (E1).
    assert db.val(f"""select round(2 / ((({headcount(db, '2025-01-01').split('|')[0]}) + ({headcount(db, '2025-12-31').split('|')[0]})) / 2.0), 3);""") == '1.333'


def test_pay_bands_absence_span_and_cycle_time_come_out_of_the_views(db):
    # The seed's base pay rows with a grade: compa-ratio is pay over band mid.
    r = db.val("""select count(*) || '|' || bool_and(compa_ratio = round(annual_base_pay / band_mid, 3)) from rpt_comp_bands
                  where pay_currency = grade_currency;""")
    n, ok = r.split('|')
    assert int(n) > 0 and ok == 'true'
    assert db.val("select rpt_annualise(1000, 'monthly') || '|' || rpt_annualise(20, 'hourly', 0.5);") == '12000.00|20800.00'
    # Span of control adds up to the people in headcount with a manager.
    assert db.val("""select (select sum(direct_reports) from rpt_span_of_control)
                          = (select count(*) from rpt_headcount where manager_employment_id is not null);""") == 't'
    # Absence: a taken line and its cancellation net out in the month; no plan code is carried.
    e1 = db.emp[1]
    db.sql(taken_line_sql(e1, -3, cancelled=1))
    # Read as E1 through the app role: the ledger is closed to core_app, and the view still answers for their own row.
    auth = db.val(f"update person set auth_user_id = gen_random_uuid() where id = (select person_id from employment where id = '{e1}') returning auth_user_id;")
    assert db.val(f"""begin; set local role core_app; set local request.jwt.claims = '{{"sub": "{auth}"}}';
                      select days_taken || '|' || (absence_rate = round(days_taken / working_days, 4)) || '|' ||
                             (select count(distinct employment_id) from rpt_absence)
                      from rpt_absence where employment_id = '{e1}' and month = date_trunc('month', current_date)::date;
                      rollback;""") == '2.00|true|1'
    assert db.val("select count(*) from information_schema.columns where table_name = 'rpt_absence' and column_name like '%plan%';") == '0'
    # Cycle time: a decided task two hours after it opened gives a median of 2 hours for its step.
    inst = db.val("""insert into bp_instance (bp_type, bp_version, input, status)
                     select bp_type, version, '{}', 'completed' from bp_definition order by bp_type limit 1 returning id;""")
    bp_type = db.val(f"select bp_type from bp_instance where id = '{inst}';")
    who = db.val("select id from person order by public_id limit 1;")
    db.sql(f"""insert into bp_task (bp_instance_id, step_key, step_type, status, created_at, decided_at, decided_by)
               values ('{inst}', 'rpt_test_step', 'approval', 'approved', now() - interval '2 hours', now(), '{who}');
               insert into bp_task (bp_instance_id, step_key, step_type, status, created_at)
               values ('{inst}', 'rpt_test_step', 'approval', 'open', now() - interval '30 hours');""")
    assert db.val(f"""select decided_tasks || '|' || median_hours || '|' || open_tasks from rpt_process_cycle_time
                      where bp_type = '{bp_type}' and step_key = 'rpt_test_step';""") == '1|2.00|1'
    assert db.val("select step_key from rpt_open_tasks order by open_hours desc limit 1;") == 'rpt_test_step'
