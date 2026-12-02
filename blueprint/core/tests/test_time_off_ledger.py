"""HR-005 (migration 0030): time off on a ledger. Balance = sum of ledger lines, plan rules (grant, monthly accrual,
carry-over cap and expiry) projected line by line, the approver's team overlap, and cancelling with a reversing line.

Seed: people 42-209 sit seven to a team; team t (18..41) is led by person t. Persons 1-41 get manager roles over
their org and below, as in test_hire_and_change_job.py.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_time_off_ledger.py -q
"""
import datetime, json, os, uuid
import pytest

from test_server_set_audit import CORE, W, run
from test_hire_and_change_job import pid, emp

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()


def monday(weeks_ahead):
    return TODAY + datetime.timedelta(days=(7 - TODAY.weekday()) % 7 or 7) + datetime.timedelta(weeks=weeks_ahead)


class T(W):
    def as_(self, n, q, agent=None):
        return self.session(pid(n), q, agent=agent, extra=f"set local app.person_id = '{pid(n)}';")

    def ok(self, n, q, agent=None):
        r = self.as_(n, q, agent)
        assert r.returncode == 0, r.stderr
        return self.last(r)

    def js(self, n, q, agent=None):
        return json.loads(self.ok(n, q, agent))

    def submit(self, n, start, end, dry_run=False):
        return self.js(n, f"select leave_submit('ANNUAL', '{start}', '{end}', null, '{uuid.uuid4().hex}', {str(dry_run).lower()});")

    def approve(self, r):
        """Approve as the request's approver."""
        x = self.session(r['approver_person_id'], f"select inbox_decide('{r['bp_task_id']}', 'approved', null);")
        return json.loads(self.last(x))

    def lines(self, n, on, plan='ANNUAL', who=None):
        w = f"'{who}'" if who else 'null'
        return json.loads(self.ok(n, f"select coalesce(jsonb_agg(l), '[]') from leave_lines('{on}', '{plan}', {w}) l;"))


@pytest.fixture(scope='module')
def t():
    name = f'core_hr005_{uuid.uuid4().hex[:10]}'
    login = f'hr005_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        t = T(name, login)
        t.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);""")
        yield t
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def test_every_balance_is_the_sum_of_its_ledger_lines(t):
    assert t.val('select count(*) from leave_balance_check()') == '0'
    assert int(t.val("select count(*) from leave_ledger where entry_type = 'grant'")) > 100
    # Every plan line links the leave.accrued event that posted it.
    assert t.val("select count(*) from leave_ledger l left join event_log e on e.id = l.event_id where l.entry_type = 'grant' and e.event_type is distinct from 'leave.accrued'") == '0'
    me = t.js(43, 'select leave_me();')
    assert float(me['balance']['balance']) == 25 and float(me['balance']['available']) == 25
    assert sum(float(x['days']) for x in t.lines(43, TODAY) if x['status'] == 'posted') == 25
    # Nobody reads or writes the ledger directly.
    r = t.as_(43, 'select count(*) from leave_ledger;')
    assert r.returncode and 'permission denied' in r.stderr


def test_a_dry_run_shows_the_balance_after_and_the_approver_and_approval_writes_one_linked_line(t):
    start = monday(3)
    p = t.submit(44, start, start + datetime.timedelta(days=2), dry_run=True)
    free = 25 if start.year == TODAY.year else 30        # next year: the new grant plus up to 5 carried over
    assert p['dry_run'] and p['days'] == 3 and float(p['available_after']) == free - 3
    assert p['approver_person_id'] == pid(18) and p['approver_name']
    r = t.submit(44, start, start + datetime.timedelta(days=2))
    t.approve(r)
    line = t.val(f"""select l.days || ' ' || l.effective_date || ' ' || (l.submit_event_id = {r['event_id']}) || ' ' || e.event_type
                     from leave_ledger l join event_log e on e.id = l.decision_event_id
                     where l.leave_request_id = '{r['leave_request_id']}'""")
    assert line == f'-3.00 {start} true leave.approved'
    assert t.val('select count(*) from leave_balance_check()') == '0'
    assert float(t.js(44, 'select leave_me();')['balance']['balance']) == 22


def test_the_projection_shows_year_end_carry_over_the_new_grant_and_expiry_line_by_line(t):
    y = TODAY.year + 1
    proj = t.js(45, f"select leave_projection('{y}-05-01');")
    future = [(x['effective_date'], x['entry_type'], float(x['days'])) for x in proj['lines'] if x['status'] == 'projected']
    assert future == [(f'{y}-01-01', 'expiry', -20.0), (f'{y}-01-01', 'grant', 25.0), (f'{y}-04-01', 'expiry', -5.0)]
    assert float(proj['balance']) == 25
    # Leave taken in the window uses up carried days first, so less expires.
    start = datetime.date(y, 2, 2)
    while start.weekday():
        start += datetime.timedelta(days=1)
    t.approve(t.submit(45, start, start + datetime.timedelta(days=1)))
    proj = t.js(45, f"select leave_projection('{y}-05-01');")
    assert [float(x['days']) for x in proj['lines'] if x['effective_date'] == f'{y}-04-01'] == [-3.0]
    assert float(proj['balance']) == 5 - 2 - 3 + 25      # 5 carried: 2 taken, 3 expire; then 25 granted


def test_a_monthly_plan_accrues_each_month_and_posts_what_is_due(t):
    t.sql(f"""insert into leave_plan (code, name, opening_balance, entitlement_days, accrual, starts_on)
              values ('TOIL', 'Time off in lieu', 0, 12, 'monthly', date '{TODAY.year}-01-01')""")
    lines = t.lines(46, datetime.date(TODAY.year, 12, 31), 'TOIL')
    assert [x['entry_type'] for x in lines] == ['accrual'] * 12 and {float(x['days']) for x in lines} == {1.0}
    due = sum(1 for x in lines if x['status'] == 'due')
    assert due == TODAY.month and lines[-1]['balance'] == 12
    assert float(t.js(46, "select leave_projection(current_date, 'TOIL');")['available']) == due
    assert t.val(f"select leave_accrue(current_date, '{emp(46)}')") == str(due)
    assert t.val(f"select leave_accrue(current_date, '{emp(46)}')") == '0'          # safe to run again
    assert {x['status'] for x in t.lines(46, TODAY, 'TOIL')} == {'posted'}
    t.sql("update leave_plan set active = false where code = 'TOIL'")


def test_the_approver_sees_overlapping_absences_in_the_team(t):
    start = monday(5)
    a = t.submit(47, start, start + datetime.timedelta(days=4))
    b = t.submit(48, start + datetime.timedelta(days=2), start + datetime.timedelta(days=3))
    t.approve(b)
    c = t.submit(56, start, start + datetime.timedelta(days=4))             # another team (manager 19)
    rows = t.ok(18, f"select string_agg(leave_request_id || ' ' || status, ',') from leave_team_overlap('{a['leave_request_id']}');")
    assert rows == f"{b['leave_request_id']} approved"
    assert c['leave_request_id'] not in rows
    for n in (49, 47):        # someone in another team; the requester (it would show them their teammates' absences)
        r = t.as_(n, f"select * from leave_team_overlap('{a['leave_request_id']}');")
        assert r.returncode and 'no request' in r.stderr, (n, r.stderr)


def test_cancelling_reverses_with_a_new_line_and_never_edits_the_original(t):
    start = monday(7)
    pending = t.submit(50, start, start)
    p = t.js(50, f"select leave_cancel('{pending['leave_request_id']}', 'plans changed', true);")
    assert p['dry_run'] and p['days_back'] == 0
    t.js(50, f"select leave_cancel('{pending['leave_request_id']}', 'plans changed', false);")
    assert t.val(f"select status from bp_task where id = '{pending['bp_task_id']}'") == 'cancelled'
    assert t.val(f"select status from leave_request where id = '{pending['leave_request_id']}'") == 'cancelled'

    r = t.submit(51, start, start + datetime.timedelta(days=4))
    t.approve(r)
    taken = t.val(f"select row_to_json(l)::text from leave_ledger l where leave_request_id = '{r['leave_request_id']}'")
    assert t.as_(52, f"select leave_cancel('{r['leave_request_id']}', null, true);").returncode    # a colleague may not
    a = t.as_(51, f"select leave_cancel('{r['leave_request_id']}', null, false);", agent='claude-test-agent')
    assert a.returncode and 'not by an agent' in a.stderr
    out = t.js(51, f"select leave_cancel('{r['leave_request_id']}', 'not going', false);")
    assert float(out['balance']['balance']) == 25
    assert t.val(f"select string_agg(entry_type || ' ' || days, ',' order by id) from leave_ledger where leave_request_id = '{r['leave_request_id']}'") \
        == 'taken -5.00,cancelled 5.00'
    assert t.val(f"select row_to_json(l)::text from leave_ledger l where leave_request_id = '{r['leave_request_id']}' and entry_type = 'taken'") == taken
    assert t.val(f"select e.event_type from leave_ledger l join event_log e on e.id = l.decision_event_id where l.entry_type = 'cancelled' and l.leave_request_id = '{r['leave_request_id']}'") == 'leave.cancelled'
    # Leave that has started is HR's to cancel, not the requester's.
    s2 = t.submit(53, start, start)
    t.approve(s2)
    t.sql(f"update leave_request set start_date = current_date - 3, end_date = current_date - 3 where id = '{s2['leave_request_id']}'")
    r2 = t.as_(53, f"select leave_cancel('{s2['leave_request_id']}', null, false);")
    assert r2.returncode and 'cancelled by HR' in r2.stderr
    # Cancelled dates can be requested again.
    assert t.submit(51, start, start)['ok']
    assert t.val('select count(*) from leave_balance_check()') == '0'


def test_a_late_line_never_reaches_behind_posted_plan_lines(t):
    # Posted grant and expiry figures are the record: a line dated before them (approved late, cancelled after the
    # year closed) lands today, so carry-over is not worked out twice.
    t.sql(f"""insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note)
              values ('{emp(54)}', 'ANNUAL', 'adjustment', 2, date '{TODAY.year - 1}-12-15', 'test')""")
    assert t.val(f"select effective_date from leave_ledger where employment_id = '{emp(54)}' and entry_type = 'adjustment'") == str(TODAY)
    r = t.sql("update leave_plan set carryover_expiry_months = 12 where code = 'ANNUAL'", check=False)
    assert r.returncode and 'check' in r.stderr                  # carried days expire within the year


def test_next_years_leave_counts_next_years_grant(t):
    y = TODAY.year + 1
    start = datetime.date(y, 1, 11)
    while start.weekday():
        start += datetime.timedelta(days=1)
    p = t.submit(55, start, start + datetime.timedelta(days=11), dry_run=True)       # 10 working days
    assert p['ok'] and float(p['available_from_start_date']) >= 25


def test_only_the_person_or_their_managers_see_the_lines(t):
    assert t.lines(18, TODAY, who=emp(43))                     # the manager
    r = t.as_(44, f"select * from leave_lines(current_date, 'ANNUAL', '{emp(43)}');")
    assert r.returncode and 'you may see' in r.stderr
