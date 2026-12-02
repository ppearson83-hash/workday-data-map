"""HR-005 follow-up (migration 0033): the daily time-off accrual job runs as a registered SEC-029 service account,
behind its command, ceilings and kill switch, and logs every run.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_leave_accrual_job.py -q
"""
import datetime, json, os, uuid
import pytest

from test_service_accounts import CORE, W, run, out

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()
CMD = "array['job/accrue_time_off']"


@pytest.fixture(scope='module')
def w():
    name = f'core_accrue_{uuid.uuid4().hex[:10]}'
    app, job = (f'{p}_{uuid.uuid4().hex[:8]}' for p in ('core_login', 'svc_accrue'))
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = W(name, app, job)
        w.password = uuid.uuid4().hex
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {app} nologin; grant core_app to {app};
          create role {job} login password '{w.password}'; grant core_service to {job};""")
        people = w.val("select string_agg(id::text, ' ' order by public_id) from person").split()
        w.admin, w.owner = people[0], people[1]
        pos = w.val(f"select position_id from worker_current where person_id = '{w.admin}'")
        w.sql(f"""insert into role_assignment (position_id, role_code, scope, org_unit_id) values ('{pos}', 'security_admin', 'all', null);
          insert into leave_plan (code, name, opening_balance, entitlement_days, accrual, starts_on)
          values ('TOIL', 'Time off in lieu', 0, 12, 'monthly', date '{TODAY.year}-01-01');""")
        w.staff = int(w.val("select count(*) from employment where status in ('active', 'on_leave')"))
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        for r in (app, job):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


def register(w, commands=CMD, rows=100000):
    out(w.person(w.admin, f"""select core_register_service_account('leave-accrue', 'Daily time-off plan lines', '{w.owner}',
      '{w.job}', {commands}, array[]::text[], {rows}, 0, current_date + 365, current_date + 90);"""))


def job(w, q):
    r = w.as_job(q)
    return r, (json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else None)


def toil_lines(w):
    return int(w.val("select count(*) from leave_ledger where plan_code = 'TOIL'"))


def runs(w):
    return int(w.val("select count(*) from event_log where event_type = 'svc.leave-accrue.accrual_run'"))


def test_only_the_registered_account_may_run_it(w):
    r = w.sql('select leave_accrue_job();', check=False)                     # the owner
    assert r.returncode and 'not a service session' in r.stderr
    r = w.person(w.owner, 'select leave_accrue_job();')                       # a signed-in person
    assert r.returncode and 'permission denied' in r.stderr
    r = w.as_job('select leave_accrue_job();')                                # a core_service login with no account
    assert r.returncode and 'not a service session' in r.stderr
    assert toil_lines(w) == 0


def test_the_gate_refuses_an_account_without_the_command_or_over_its_ceiling(w):
    register(w, commands="array['psa/enter_time']")
    r, _ = job(w, 'select leave_accrue_job();')
    assert r.returncode and 'may not run job/accrue_time_off' in r.stderr
    register(w, rows=1)
    r, _ = job(w, 'select leave_accrue_job();')
    assert r.returncode and 'CEILING_EXCEEDED' in r.stderr
    assert toil_lines(w) == 0 and runs(w) == 0                                # a refusal posts and logs nothing


def test_a_dry_run_counts_and_a_run_posts_each_due_line_once_as_the_account(w):
    register(w)
    # One TOIL line a month to date for each active employment (fewer for someone who started this year).
    due = int(w.val("""select count(*) from employment e, leave_schedule(e.id, 'TOIL', current_date) s
                      where e.status in ('active', 'on_leave') and s.status = 'due'"""))
    assert w.staff * (TODAY.month - 1) < due <= w.staff * TODAY.month
    r, d = job(w, 'select leave_accrue_job(current_date, true);')
    assert r.returncode == 0, r.stderr
    assert d['ok'] and d['dry_run'] and d['due'] == due and d['posted'] == 0 and d['account'] == 'leave-accrue'
    assert toil_lines(w) == 0 and runs(w) == 1
    r, d = job(w, 'select leave_accrue_job();')
    assert r.returncode == 0, r.stderr
    assert d['posted'] == due and toil_lines(w) == due
    assert d['expires_on'] == str(TODAY + datetime.timedelta(days=365))
    # The events name the account, never a person, an agent or the built-in loader.
    assert w.val("""select string_agg(distinct coalesce(e.actor_service, '-') || '/' || coalesce(e.actor_person_id::text, '-')
                                      || '/' || coalesce(e.via_agent, '-'), ',')
                    from leave_ledger l join event_log e on e.id = l.event_id where l.plan_code = 'TOIL'""") == 'leave-accrue/-/-'
    assert w.val("select count(*) from leave_balance_check()") == '0'
    r, d = job(w, 'select leave_accrue_job();')                               # safe to run again
    assert d['posted'] == 0 and d['due'] == 0 and toil_lines(w) == due
    assert runs(w) == 3
    assert w.val("select last_used_at is not null from service_account where name = 'leave-accrue'") == 't'


def test_it_runs_only_while_the_policy_makes_it_a_rule_completion(w):
    w.sql("update autonomy_command set tier = 'draft_only' where command_id = 'job/accrue_time_off'")
    try:
        r, _ = job(w, 'select leave_accrue_job();')
        assert r.returncode and 'not a rule completion' in r.stderr
    finally:
        w.sql("update autonomy_command set tier = 'rule_completed' where command_id = 'job/accrue_time_off'")


def test_a_future_date_is_refused(w):
    r, _ = job(w, 'select leave_accrue_job(current_date + 1);')
    assert r.returncode and 'after today' in r.stderr


def test_the_kill_switch_stops_it_and_the_stop_is_logged(w):
    before = runs(w)
    out(w.person(w.admin, "select core_set_autonomy_switch('rule', 'R-ACCRUE-001', true, 'test: stop accruals');"))
    try:
        r, d = job(w, 'select leave_accrue_job();')
        assert r.returncode == 0, r.stderr
        assert not d['ok'] and d['code'] == 'SWITCHED_OFF' and d['switch'] == 'rule:R-ACCRUE-001'
        assert runs(w) == before + 1
        assert json.loads(w.val(f"select payload from event_log where id = {d['event_id']}"))['stopped_by'] == 'rule:R-ACCRUE-001'
    finally:
        out(w.person(w.admin, "select core_set_autonomy_switch('rule', 'R-ACCRUE-001', false, 'test: resume');"))


def test_the_scheduler_script_prints_counts_only(w):
    env = {**os.environ, 'PGUSER': w.job, 'PGPASSWORD': w.password, 'PGDATABASE': w.name}
    env.pop('CORE_JOB_DATABASE_URL', None)
    import subprocess
    r = subprocess.run([os.path.join(CORE, 'jobs', 'leave_accrue.sh'), '--dry-run'], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert 'leave-accrue: 0 plan lines due on' in r.stdout and '(dry run)' in r.stdout
    # No person or employment id: only the account, counts, dates and the run's event id.
    import re
    assert not re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-', r.stdout) and 'owner' not in r.stdout


def test_a_refused_run_prints_only_the_jobs_own_reason(w):
    import subprocess
    env = {**os.environ, 'PGUSER': w.job, 'PGPASSWORD': w.password, 'PGDATABASE': w.name}
    w.sql("update autonomy_command set tier = 'draft_only' where command_id = 'job/accrue_time_off'")
    try:
        r = subprocess.run([os.path.join(CORE, 'jobs', 'leave_accrue.sh')], capture_output=True, text=True, env=env)
    finally:
        w.sql("update autonomy_command set tier = 'rule_completed' where command_id = 'job/accrue_time_off'")
    assert r.returncode == 1 and 'leave_accrue_job: job/accrue_time_off is not a rule completion' in r.stdout
    r = subprocess.run([os.path.join(CORE, 'jobs', 'leave_accrue.sh')], capture_output=True, text=True,
                       env={**env, 'PGDATABASE': 'no_such_core_db'})
    assert r.returncode == 1 and 'could not connect' in r.stdout
    assert w.job not in r.stdout + r.stderr and os.environ['PGHOST'] not in r.stdout + r.stderr
