"""HR-005 follow-up (migration 0033): the daily time-off accrual job runs as a registered SEC-029 service account,
behind its command, ceilings and kill switch, posts in batches with locks only where lines are due, and logs every
call. Each test starts from a registered, live account with every switch on, and posts to a monthly plan of its own.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_leave_accrual_job.py -q
"""
import datetime, json, os, re, subprocess, uuid
import pytest

from test_service_accounts import CORE, W, run, out

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()
CMD = "array['job/accrue_time_off']"
SCRIPT = os.path.join(CORE, 'jobs', 'leave_accrue.sh')


@pytest.fixture(scope='module')
def w():
    name = f'core_accrue_{uuid.uuid4().hex[:10]}'
    app, job, stray = (f'{p}_{uuid.uuid4().hex[:8]}' for p in ('core_login', 'svc_accrue', 'svc_stray'))
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = W(name, app, job)
        w.password, w.stray = uuid.uuid4().hex, stray
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {app} nologin; grant core_app to {app};
          create role {job} login password '{w.password}'; grant core_service to {job};
          create role {stray} login; grant core_service to {stray};""")
        people = w.val("select string_agg(id::text, ' ' order by public_id) from person").split()
        w.admin, w.owner = people[0], people[1]
        pos = w.val(f"select position_id from worker_current where person_id = '{w.admin}'")
        w.sql(f"insert into role_assignment (position_id, role_code, scope, org_unit_id) values ('{pos}', 'security_admin', 'all', null)")
        w.staff = int(w.val("select count(*) from employment where status in ('active', 'on_leave')"))
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        for r in (app, job, stray):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


def register(w, commands=CMD, rows=100000):
    out(w.person(w.admin, f"""select core_register_service_account('leave-accrue', 'Daily time-off plan lines', '{w.owner}',
      '{w.job}', {commands}, array[]::text[], {rows}, 0, current_date + 365, current_date + 90);"""))


def switch(w, scope, key, off):
    out(w.person(w.admin, f"select core_set_autonomy_switch('{scope}', '{key}', {str(off).lower()}, 'test: accrual switch');"))


@pytest.fixture(autouse=True)
def fresh(w):
    register(w)
    for scope, key in (('all', '*'), ('rule', 'R-ACCRUE-001'), ('command', 'job/accrue_time_off')):
        if w.val(f"select count(*) from autonomy_switch where scope = '{scope}' and key = '{key}' and off") != '0':
            switch(w, scope, key, False)
    w.sql("update autonomy_command set tier = 'rule_completed' where command_id = 'job/accrue_time_off'")


def plan(w):
    """A new monthly plan (12 days, from 1 January), the only test plan active; returns its code and lines due."""
    code = 'T' + uuid.uuid4().hex[:6].upper()
    w.sql(f"""update leave_plan set active = false where code <> 'ANNUAL';
              insert into leave_plan (code, name, opening_balance, entitlement_days, accrual, starts_on)
              values ('{code}', 'Test plan', 0, 12, 'monthly', date '{TODAY.year}-01-01');""")
    due = int(w.val(f"""select count(*) from employment e, leave_schedule(e.id, '{code}', current_date) s
                        where e.status in ('active', 'on_leave') and s.status = 'due'"""))
    # One line a month to date for each active employment (fewer for someone who started this year).
    assert w.staff * (TODAY.month - 1) < due <= w.staff * TODAY.month
    return code, due


def job(w, q, login=None):
    r = w.as_job(q, login)
    return r, (json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else None)


def lines(w, code):
    return int(w.val(f"select count(*) from leave_ledger where plan_code = '{code}'"))


def runs(w):
    return int(w.val("select count(*) from event_log where event_type = 'svc.leave-accrue.accrual_run'"))


def script(w, *args, **env):
    e = {**os.environ, 'PGUSER': w.job, 'PGPASSWORD': w.password, 'PGDATABASE': w.name, **env}
    e.pop('CORE_JOB_DATABASE_URL', None)
    return subprocess.run([SCRIPT, *args], capture_output=True, text=True, env=e)


def test_only_the_registered_account_may_run_it(w):
    code, _ = plan(w)
    r = w.sql('select leave_accrue_job();', check=False)                      # the owner
    assert r.returncode and 'not a service session' in r.stderr
    r = w.person(w.owner, 'select leave_accrue_job();')                        # a signed-in person
    assert r.returncode and 'permission denied' in r.stderr
    r = w.person(w.owner, 'select leave_accrue_job();', agent='claude-test-agent')   # an agent on their behalf
    assert r.returncode and 'permission denied' in r.stderr
    r, _ = job(w, 'select leave_accrue_job();', login=w.stray)                 # a core_service login with no account
    assert r.returncode and 'not a service session' in r.stderr
    assert lines(w, code) == 0


def test_an_account_without_the_command_is_refused_before_anything_is_written(w):
    code, _ = plan(w)
    before = runs(w)
    register(w, commands="array['psa/enter_time']")
    switch(w, 'all', '*', True)                       # even a switched-off call writes nothing for an ungranted account
    r, _ = job(w, 'select leave_accrue_job();')
    assert r.returncode and 'may not run job/accrue_time_off' in r.stderr
    assert lines(w, code) == 0 and runs(w) == before


def test_an_expired_account_is_refused(w):
    code, _ = plan(w)
    w.sql("update service_account set expires_on = current_date - 1 where name = 'leave-accrue'")
    r, _ = job(w, 'select leave_accrue_job();')
    assert r.returncode and 'SERVICE_EXPIRED' in r.stderr
    assert lines(w, code) == 0


def test_a_call_over_the_ceiling_posts_nothing(w):
    code, _ = plan(w)
    before = runs(w)
    register(w, rows=1)
    r, _ = job(w, 'select leave_accrue_job();')
    assert r.returncode and 'CEILING_EXCEEDED' in r.stderr
    assert lines(w, code) == 0 and runs(w) == before                          # a refusal posts and logs nothing


def test_a_dry_run_counts_and_a_run_posts_each_due_line_once_as_the_account(w):
    code, due = plan(w)
    before = runs(w)
    r, d = job(w, 'select leave_accrue_job(current_date, true);')
    assert r.returncode == 0, r.stderr
    assert d['ok'] and d['dry_run'] and d['due'] == due and d['posted'] == 0 and d['account'] == 'leave-accrue'
    assert lines(w, code) == 0 and runs(w) == before + 1
    r, d = job(w, 'select leave_accrue_job(current_date, false, 1000);')
    assert r.returncode == 0, r.stderr
    assert d['posted'] == due == d['due'] and lines(w, code) == due and d['pairs'] == w.staff and not d['more']
    assert d['expires_on'] == str(TODAY + datetime.timedelta(days=365))
    # The events name the account, never a person, an agent or the built-in loader.
    assert w.val(f"""select string_agg(distinct coalesce(e.actor_service, '-') || '/' || coalesce(e.actor_person_id::text, '-')
                                       || '/' || coalesce(e.via_agent, '-'), ',')
                     from leave_ledger l join event_log e on e.id = l.event_id where l.plan_code = '{code}'""") == 'leave-accrue/-/-'
    assert w.val("select count(*) from leave_balance_check()") == '0'
    r, d = job(w, 'select leave_accrue_job();')                                # safe to run again
    assert d['posted'] == 0 and d['due'] == 0 and lines(w, code) == due
    assert runs(w) == before + 3
    assert w.val("select last_used_at is not null from service_account where name = 'leave-accrue'") == 't'


def test_a_call_posts_at_most_one_batch_and_says_when_more_are_due(w):
    code, due = plan(w)
    total, calls = 0, 0
    while True:
        r, d = job(w, 'select leave_accrue_job(current_date, false, 7);')
        assert r.returncode == 0, r.stderr
        calls += 1
        assert d['pairs'] <= 7 and d['posted'] == d['due']
        total += d['posted']
        if not d['more']:
            break
    assert total == due == lines(w, code) and calls == -(-w.staff // 7)
    for bad in (0, 1001):
        r, _ = job(w, f'select leave_accrue_job(current_date, false, {bad});')
        assert r.returncode and 'batch must be' in r.stderr


def test_it_runs_only_while_the_policy_makes_it_a_rule_completion(w):
    code, _ = plan(w)
    w.sql("update autonomy_command set tier = 'draft_only' where command_id = 'job/accrue_time_off'")
    r, _ = job(w, 'select leave_accrue_job();')
    assert r.returncode and 'not a rule completion' in r.stderr
    assert lines(w, code) == 0


def test_a_future_date_is_refused(w):
    r, _ = job(w, 'select leave_accrue_job(current_date + 1);')
    assert r.returncode and 'after today' in r.stderr


@pytest.mark.parametrize('scope,key', [('all', '*'), ('rule', 'R-ACCRUE-001'), ('command', 'job/accrue_time_off')])
def test_each_kill_switch_stops_it_and_the_stop_is_logged(w, scope, key):
    code, _ = plan(w)
    before = runs(w)
    switch(w, scope, key, True)
    r, d = job(w, 'select leave_accrue_job();')
    assert r.returncode == 0, r.stderr
    assert not d['ok'] and d['code'] == 'SWITCHED_OFF' and d['switch'] == f'{scope}:{key}'
    assert lines(w, code) == 0 and runs(w) == before + 1
    assert json.loads(w.val(f"select payload from event_log where id = {d['event_id']}"))['stopped_by'] == f'{scope}:{key}'


def test_leave_submit_still_posts_its_own_due_lines(w):
    # leave_accrue (used by leave_submit for one employment) now locks only where lines are due.
    code, _ = plan(w)
    emp = w.val("select id from employment where status = 'active' order by id limit 1")
    n = int(w.val(f"select leave_accrue(current_date, '{emp}')"))
    assert n == lines(w, code) and 0 < n <= TODAY.month
    assert w.val(f"select leave_accrue(current_date, '{emp}')") == '0'


def test_the_scheduler_script_loops_over_batches_and_prints_counts_only(w):
    code, due = plan(w)
    r = script(w, '--dry-run')
    assert r.returncode == 0, r.stderr
    assert f'leave-accrue: {due} plan lines due on {TODAY}, 0 posted (dry run)' in r.stdout
    r = script(w, LEAVE_ACCRUE_BATCH='50')
    assert r.returncode == 0, r.stderr
    assert f'leave-accrue: {due} plan lines due on {TODAY}, {due} posted' in r.stdout and lines(w, code) == due
    assert r.stdout.count('"more": true') == -(-w.staff // 50) - 1
    # No person or employment id: only the account, counts, dates and the run's event id.
    assert not re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-', r.stdout) and 'owner' not in r.stdout


def test_a_refused_run_prints_only_the_jobs_own_reason(w):
    plan(w)
    w.sql("update autonomy_command set tier = 'draft_only' where command_id = 'job/accrue_time_off'")
    r = script(w)
    assert r.returncode == 1 and 'leave_accrue_job: job/accrue_time_off is not a rule completion' in r.stdout
    r = script(w, PGDATABASE='no_such_core_db')
    assert r.returncode == 1 and 'could not connect' in r.stdout
    assert w.job not in r.stdout + r.stderr and os.environ['PGHOST'] not in r.stdout + r.stderr
