"""HR-004 (migration 0027): correct and rescind in one step, with an as-known timeline, and replay from events.

Same seed and roles as test_hire_and_change_job.py: persons 1-41 are managers over their org and below, persons 7
and 8 are HR partners for everyone, people 42-48 sit in team 18 under person 18.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_correct_and_rescind.py -q
"""
import datetime, json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, pid, emp, uid, next_month

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()


class Fix(Hr):
    def correct(self, n, ev, changes, dry_run=True):
        return json.loads(self.ok(n, f"select hr_correct({ev}, '{json.dumps(changes)}'::jsonb, {str(dry_run).lower()});"))

    def rescind(self, n, ev, dry_run=True):
        return json.loads(self.ok(n, f"select hr_rescind({ev}, 'test', {str(dry_run).lower()});"))

    def change(self, e, d, inp, approver=6):
        r = self.event(18, 'change_job', {'employment_id': e, 'effective_date': d, **inp}, dry_run=False)
        self.decide(approver, self.task(r['bp_instance_id'], 'manager_approval'))
        return int(self.val(f"select id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'job.changed'"))

    def position(self, n, org=18):
        self.sql(f"""insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          values ('{uid('position', n)}', 'POS-HR004-{n}', '{uid('job', 5)}', '{uid('sup', org)}', '{uid('location', 1)}',
                  'open', daterange('2020-01-01', null)) on conflict do nothing""")
        return uid('position', n)

    def hire(self, given, position, on=None):
        inp = {'person': {'given': given, 'family': 'Example'}, 'position_id': position, 'hire_date': (on or TODAY).isoformat(),
               'worker_type': 'employee', 'pay': {'amount': 45000, 'currency': 'GBP', 'frequency': 'annual'}}
        r = self.event(7, 'hire', inp, dry_run=False)
        self.decide(18, self.task(r['bp_instance_id'], 'manager_approval'))
        ev, e_id = self.val(f"select id || ',' || subject_id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'worker.hired'").split(',')
        return int(ev), e_id

    def held(self, e, on, col='position_id'):
        return self.val(f"select {col} from assignment where employment_id = '{e}' and upper_inf(recorded_during) and valid_during @> date '{on}'")

    def checksum(self):
        return self.val("""select md5(string_agg(x, '|' order by x)) from (
          select format('a %s %s %s %s %s %s %s %s %s %s', employment_id, position_id, job_profile_id, supervisory_org_id,
                        manager_employment_id, time_type, fte, location_id, valid_during, event_id) x
            from assignment where upper_inf(recorded_during)
          union all select format('o %s %s %s %s %s', employment_id, org_unit_id, org_type, valid_during, event_id)
            from org_assignment where upper_inf(recorded_during)
          union all select format('c %s %s %s %s %s %s %s %s', employment_id, component, amount, currency, frequency, pay_grade,
                                  valid_during, event_id) from compensation where upper_inf(recorded_during)) s""")


@pytest.fixture(scope='module')
def w():
    name = f'core_hr004_{uuid.uuid4().hex[:10]}'
    login = f'hr004_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Fix(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_partner', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in ('{pid(7)}', '{pid(8)}', '{pid(9)}') and upper_inf(a.recorded_during);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          values ('{uid('position', 9001)}', 'POS-HR004', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                  'open', daterange('2020-01-01', null));""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def test_rebuilding_untouched_data_changes_nothing(w):
    before = w.checksum()
    assert w.val("select sum(hr_rebuild(id)) from employment where hr_rebuildable(id)") == '0'
    assert w.checksum() == before


def test_correcting_a_date_keeps_the_original_and_the_old_answer(w):
    d = next_month()
    ev = w.change(emp(44), d.isoformat(), {'job_profile_id': uid('job', 6)})
    original = w.val(f"select row_to_json(e)::text from event_log e where id = {ev}")
    known_before = w.val("select now()")
    new_d = d + datetime.timedelta(days=14)
    p = w.correct(7, ev, {'effective_date': new_d.isoformat()})
    assert p['dry_run'] and not p['blocked'] and p['changes'][0]['field'] == 'effective_date'
    r = w.correct(7, ev, {'effective_date': new_d.isoformat()}, dry_run=False)
    assert r['corrects_event_id'] == ev
    assert w.val(f"select row_to_json(e)::text from event_log e where id = {ev}") == original          # unchanged
    assert w.val(f"select corrects_event_id from event_log where id = {r['event_id']}") == str(ev)
    assert w.val(f"select status from event_log_status where id = {ev}") == 'corrected'
    probe = (d + datetime.timedelta(days=3)).isoformat()
    # Now: on d + 3 the old job still holds. As known before the correction: the new job held from d.
    assert w.val(f"select job_profile_id from assignment_as_of('{emp(44)}', '{probe}')") == uid('job', 5)
    assert w.val(f"select job_profile_id from assignment_as_of('{emp(44)}', '{probe}', '{known_before}')") == uid('job', 6)
    assert w.val(f"select job_profile_id from assignment_as_of('{emp(44)}', '{new_d}')") == uid('job', 6)
    # The timeline as known then and now.
    then = json.loads(w.ok(7, f"select jsonb_agg(t) from hr_timeline('{emp(44)}', '{known_before}') t;"))
    now = json.loads(w.ok(7, f"select jsonb_agg(t) from hr_timeline('{emp(44)}') t;"))
    assert {t['status'] for t in then if t['kind'] == 'event' and t['event_id'] == ev} == {'in_effect'}
    assert {t['status'] for t in now if t['kind'] == 'event' and t['event_id'] == ev} == {'corrected'}
    # Correcting the original again is refused: correct the latest.
    assert 'latest correction' in w.as_(7, f"select hr_correct({ev}, '{{\"fte\": 0.5}}', false);").stderr


def test_correcting_pay_and_the_preview(w):
    d = next_month()
    ev = w.change(emp(48), d.isoformat(), {'pay': {'amount': 47000}})
    w.sql(f"insert into payroll_export (period, reference) values (daterange('{d}', '{d + datetime.timedelta(days=30)}'), 'PAY-TEST')")
    later = w.change(emp(48), (d + datetime.timedelta(days=60)).isoformat(), {'fte': 0.8})
    p = w.correct(7, ev, {'pay': {'amount': 48000}})
    assert [x['event_id'] for x in p['later_events']] == [later]
    assert p['exported_payroll_periods'][0]['reference'] == 'PAY-TEST'
    assert 'HR-004-PAYROLL-EXPORTED' in {x['rule_id'] for x in p['warnings']}
    # Exported periods are for those who may correct, not every colleague.
    assert w.ok(7, 'select count(*) from payroll_export;') == '1'
    assert w.ok(43, 'select count(*) from payroll_export;') == '0'
    assert p['needs_approval'] is True
    # A correction of pay is not applied when asked for (HR-032): an HR partner other than the requester approves it.
    r = w.correct(7, ev, {'pay': {'amount': 48000}}, dry_run=False)
    pay = f"select amount from compensation where employment_id = '{emp(48)}' and upper_inf(recorded_during) and valid_during @> date '{d}'"
    assert r['needs_approval'] and r['bp_instance_id'] and w.val(pay) == '47000.00'
    w.decide(8, w.task(r['bp_instance_id'], 'pay_review'))
    assert w.val(pay) == '48000.00'
    # Pay never goes into the general log.
    assert '48000' not in w.val(f"select string_agg(payload::text || coalesce(previous::text, ''), '') from event_log where subject_id = '{emp(48)}'")
    w.sql('delete from payroll_export')


def test_rescinding_a_hire_reverses_it_and_deletes_nothing(w):
    inp = {'person': {'given': 'Rae', 'family': 'Example'}, 'position_id': uid('position', 9001), 'hire_date': TODAY.isoformat(),
           'worker_type': 'employee', 'pay': {'amount': 45000, 'currency': 'GBP', 'frequency': 'annual'}}
    r = w.event(7, 'hire', inp, dry_run=False)
    w.decide(18, w.task(r['bp_instance_id'], 'manager_approval'))
    ev, e_id = w.val(f"select id || ',' || subject_id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'worker.hired'").split(',')
    n_events = int(w.val('select count(*) from event_log'))
    p = w.rescind(8, ev)
    assert p['dry_run'] and not p['blocked']
    # A hire with pay that has started is pay already due: rescinding it waits for a second HR partner (HR-032).
    out = w.rescind(8, ev, dry_run=False)
    assert out['needs_approval'] and int(w.val('select count(*) from event_log')) == n_events
    assert w.decide(9, w.task(out['bp_instance_id'], 'pay_review'))['ok']
    # One rescind event for the worker (the review's decision is the other new event).
    assert w.val(f"select count(*) from event_log where rescinds_event_id = {ev}") == '1'
    assert int(w.val('select count(*) from event_log')) == n_events + 2
    assert w.val(f"select status from event_log_status where id = {ev}") == 'rescinded'
    assert w.val(f"select count(*) from assignment where employment_id = '{e_id}' and upper_inf(recorded_during)") == '0'
    assert w.val(f"select count(*) from compensation where employment_id = '{e_id}' and upper_inf(recorded_during)") == '0'
    assert w.val(f"select count(*) from assignment where employment_id = '{e_id}'") == '1'                # kept, closed
    assert w.val(f"select position_id from worker_current where id = '{e_id}'") is None or \
           w.val(f"select position_id from worker_current where id = '{e_id}'") == ''
    assert w.val(f"select status from employment where id = '{e_id}'") == 'terminated'
    assert w.val(f"select status from position where id = '{uid('position', 9001)}'") == 'open'


def test_who_may_correct_and_rescind(w):
    ev = w.val(f"select id from event_log where subject_id = '{emp(45)}' and event_type = 'worker.hired'")
    for n in (18, 45, 43):                     # a manager, the worker, a colleague
        r = w.as_(n, f"select hr_correct({ev}, '{{\"fte\": 0.5}}', true);")
        assert r.returncode and 'that you may correct' in r.stderr, (n, r.stderr)
    r = w.session(pid(7), f"select hr_correct({ev}, '{{\"fte\": 0.5}}', false);", agent='claude-test-agent')
    assert r.returncode and 'not by an agent' in r.stderr
    r = w.session(pid(7), f"select hr_correct({ev}, '{{\"fte\": 0.5}}', true);", agent='claude-test-agent')
    assert r.returncode == 0
    for q in ("select hr_rebuild(id) from employment limit 1;", "insert into event_detail (event_id, employment_id, table_name, class, data) values (1, null, 'assignment', 'employment', '{}');"):
        r = w.as_(7, q)
        assert r.returncode and 'permission denied' in r.stderr, r.stderr


def test_staffing_events_are_written_only_by_the_hr_functions(w):
    d = next_month()
    ev = w.change(emp(42), d.isoformat(), {'fte': 0.9})
    # The approver (person 6) may append events about the worker, but not rescind or correct their job change.
    for q in (f"select core_append_event('note', 'employment', '{emp(42)}', p_rescinds_event_id => {ev});",
              f"select core_append_event('job.changed', 'employment', '{emp(42)}', p_corrects_event_id => {ev});",
              f"select core_append_event('job.changed', 'employment', '{emp(42)}', date '{d + datetime.timedelta(days=5)}');"):
        r = w.as_(6, q)
        assert r.returncode and 'hr_correct and hr_rescind only' in r.stderr, r.stderr
    # Nor may the worker append a job change about themselves.
    r = w.as_(42, f"select core_append_event('job.changed', 'employment', '{emp(42)}');")
    assert r.returncode and ('hr_correct and hr_rescind only' in r.stderr or 'no access' in r.stderr), r.stderr
    assert w.val(f"select status from event_log_status where id = {ev}") == 'in_effect'


def test_a_corrected_hire_carries_through_later_changes(w):
    p1, p2 = w.position(9002), w.position(9003)
    hired, e = w.hire('Kit', p1)
    later = next_month()
    w.change(e, later.isoformat(), {'fte': 0.6})
    # A caller's own temp table named like an internal one changes nothing (definer functions use none).
    r = w.as_(7, f"""create temp table hr_fold (table_name text, row_key text, valid_during daterange, event_id bigint, data jsonb);
      create function pg_temp.evil() returns trigger language plpgsql as $$ begin raise exception 'EVIL'; end $$;
      create trigger evil before insert or delete on pg_temp.hr_fold for each row execute function pg_temp.evil();
      select hr_correct({hired}, '{{"position_id": "{p2}"}}', false);""")
    assert r.returncode == 0 and 'EVIL' not in r.stderr, r.stderr
    assert w.held(e, TODAY) == p2
    assert w.held(e, later) == p2                                   # not undone by the later change
    assert float(w.held(e, later, 'fte')) == 0.6
    assert w.val(f"select status from position where id = '{p1}'") == 'open'
    assert w.val(f"select status from position where id = '{p2}'") == 'filled'


def test_rescinding_a_change_keeps_later_changes_on_top(w):
    d = next_month()
    was = w.held(emp(43), d - datetime.timedelta(days=1), 'location_id')
    loc = w.val(f"select location_id from position where location_id <> '{was}' order by location_id limit 1")
    c1 = w.change(emp(43), d.isoformat(), {'location_id': loc})
    w.change(emp(43), (d + datetime.timedelta(days=30)).isoformat(), {'fte': 0.5})
    p = w.rescind(7, c1)
    assert not p['blocked'] and 'HR-004-LATER-EVENTS' in {x['rule_id'] for x in p['warnings']}
    w.rescind(7, c1, dry_run=False)
    probe = d + datetime.timedelta(days=40)
    assert w.held(emp(43), probe, 'location_id') == was
    assert float(w.held(emp(43), probe, 'fte')) == 0.5


def test_a_correction_of_a_correction_keeps_its_place(w):
    d = next_month()
    c1 = w.change(emp(47), d.isoformat(), {'fte': 0.9})
    w.change(emp(47), (d + datetime.timedelta(days=30)).isoformat(), {'fte': 0.7})
    c1b = w.correct(7, c1, {'fte': 0.8}, dry_run=False)['event_id']
    p = w.correct(7, c1b, {'effective_date': (d + datetime.timedelta(days=60)).isoformat()})
    assert p['blocked'] and 'HR-004-ORDER' in {x['rule_id'] for x in p['warnings']}
    assert float(w.held(emp(47), d + datetime.timedelta(days=5), 'fte')) == 0.8
    assert float(w.held(emp(47), d + datetime.timedelta(days=40), 'fte')) == 0.7
    # One fix per worker per transaction: correcting the fresh correction at once is refused cleanly.
    r = w.as_(7, f"select hr_correct((hr_correct({c1b}, '{{\"fte\": 0.75}}', false) ->> 'event_id')::bigint, '{{\"fte\": 0.7}}', false);")
    assert r.returncode and 'in a new one' in r.stderr, r.stderr


def test_a_correction_stays_within_reach_and_the_manager_follows_the_org(w):
    d = next_month()
    ev = w.change(emp(46), d.isoformat(), {'fte': 0.6})
    w.sql(f"""insert into role_assignment (position_id, role_code, scope)
      select position_id, 'hr_partner', 'org_subtree' from worker_current where person_id = '{pid(42)}'""")
    try:
        r = w.as_(42, f"""select hr_correct({ev}, '{{"supervisory_org_id": "{uid('sup', 30)}"}}', true);""")
        assert r.returncode and 'that you may correct' in r.stderr, r.stderr
        r = w.as_(7, f"""select hr_correct({ev}, '{{"manager_employment_id": "{emp(7)}"}}', true);""")
        assert r.returncode and 'manager follows' in r.stderr, r.stderr
        w.correct(7, ev, {'supervisory_org_id': uid('sup', 30)}, dry_run=False)
        assert w.held(emp(46), d, 'supervisory_org_id') == uid('sup', 30)
        assert w.held(emp(46), d, 'manager_employment_id') == (w.val(
            f"select employment_id from hr_org_manager('{uid('sup', 30)}', '{d}', '{emp(46)}')") or '')
    finally:
        w.sql(f"""delete from role_assignment where role_code = 'hr_partner' and scope = 'org_subtree'
          and position_id = (select position_id from worker_current where person_id = '{pid(42)}')""")


def test_correcting_a_hire_date_moves_the_status(w):
    hired, e = w.hire('Lou', w.position(9004))
    assert w.val(f"select status from employment where id = '{e}'") == 'active'
    out = w.correct(7, hired, {'effective_date': (TODAY + datetime.timedelta(days=40)).isoformat()}, dry_run=False)
    # Moving a hire with pay moves when pay starts: an HR partner other than the requester approves it (HR-032).
    assert out['needs_approval']
    w.decide(next(k for k in (8, 9) if pid(k) == out['route'][0]['assignee_person_id']), w.task(out['bp_instance_id'], 'pay_review'))
    assert w.val(f"select status || ' ' || hire_date from employment where id = '{e}'") == f"pre_hire {TODAY + datetime.timedelta(days=40)}"
    assert w.held(e, TODAY) in (None, '')


def test_history_from_other_processes_is_not_rebuilt(w):
    # The seed loads transfers as their own event type: those workers are refused, not silently rewritten.
    ev = w.val("""select e.id from event_log e join employment m on m.id = e.subject_id
      where e.event_type = 'worker.hired' and not hr_rebuildable(m.id) and m.person_id not in (select md5('person:' || n)::uuid from generate_series(7, 8) n)
      order by e.id limit 1""")
    if not ev:
        pytest.skip('no worker with history from other processes in the seed')
    r = w.as_(7, f"select hr_correct({ev}, '{{\"fte\": 0.5}}', true);")
    assert r.returncode and 'other processes' in r.stderr, r.stderr


def test_replaying_the_events_reproduces_the_projections(w):
    # After hires, changes, corrections and rescinds above: drop the projections and replay every employment.
    before = w.checksum()
    w.sql("""begin;
      create temp table keep on commit drop as select id from employment where not hr_rebuildable(id);
      delete from assignment where employment_id not in (select id from keep);
      delete from org_assignment where employment_id not in (select id from keep);
      delete from compensation where employment_id not in (select id from keep);
      select hr_rebuild(id) from employment where id not in (select id from keep);
      commit;""")
    assert w.checksum() == before
