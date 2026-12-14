"""HR-009 / SEC-016 (migration 0076): hire, job change and termination drive the directory account through SCIM, a
failed call never touches the HR event, and a report compares the directory with HR.

The directory is a test double in this process (scim_mock.py); no identity provider is reached. The handler is
blueprint/core/jobs/directory_sync.py, run as a registered service account, with the integration engine's SCIM
example (a copy, signed off for the test) supplying the mapping.

Seed people as in test_terminate.py: persons 1-41 manage their own org and below, 7 and 8 are HR partners for
everyone, 9 is an HR admin, 10 is a security admin. Team 18 is person 18 and people 42-48.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_directory_sync.py -q
"""
import datetime, json, os, shutil, sys, time, uuid
import pytest
import yaml

from test_server_set_audit import CORE, ROOT, run
from test_hire_and_change_job import Hr, emp, pid, uid
import scim_mock

sys.path.insert(0, os.path.join(CORE, 'jobs'))
import directory_sync as ds  # noqa: E402

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()
ENTERPRISE = 'urn:ietf:params:scim:schemas:extension:enterprise:2.0:User'
TOPICS = "('provision.account', 'provision.account_update', 'provision.account_close')"


def day(n):
    return (TODAY + datetime.timedelta(days=n)).isoformat()


@pytest.fixture(scope='module')
def w(tmp_path_factory):
    name = f'core_hr009_{uuid.uuid4().hex[:10]}'
    login, job, stray = (f'{p}_{uuid.uuid4().hex[:8]}' for p in ('hr009_login', 'svc_directory', 'svc_stray'))
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    directory = scim_mock.Directory()
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          create role {job} login; grant core_service to {job};
          create role {stray} login; grant core_service to {stray};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, x.role, 'all' from assignment a join employment e on e.id = a.employment_id
          join (values ('{pid(7)}'::uuid, 'hr_partner'), ('{pid(8)}', 'hr_partner'), ('{pid(9)}', 'hr_admin'),
                       ('{pid(10)}', 'security_admin')) x(person, role) on x.person = e.person_id
          where upper_inf(a.recorded_during);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during) values
            ('{uid('position', 9001)}', 'POS-HR009A', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null)),
            ('{uid('position', 9002)}', 'POS-HR009B', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null)),
            ('{uid('position', 9003)}', 'POS-HR009C', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null)),
            ('{uid('position', 9004)}', 'POS-HR009D', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null)),
            ('{uid('position', 9005)}', 'POS-HR009E', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null)),
            ('{uid('position', 9006)}', 'POS-HR009F', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null));
          -- Person 11 is an HR admin for their own part of the organisation only; person 5 is the privacy officer;
          -- person 12 is a third HR partner (a rescinded hire with pay needs one who had no part in it, HR-032).
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, x.role, x.scope from assignment a join employment e on e.id = a.employment_id
          join (values ('{pid(11)}'::uuid, 'hr_admin', 'org_subtree'), ('{pid(5)}', 'privacy_officer', 'all'),
                       ('{pid(12)}', 'hr_partner', 'all')) x(person, role, scope)
            on x.person = e.person_id
          where upper_inf(a.recorded_during);""")
        assert w.val(f"select count(*) from outbox where topic in {TOPICS}") == '0'      # the seed queued nothing
        r = w.session(pid(10), f"""select core_register_service_account('directory-sync', 'Directory accounts from HR events (HR-009)',
          '{pid(9)}', '{job}', array['job/sync_directory'], array[]::text[], 1000, 0, current_date + 90, current_date + 60);""")
        assert r.returncode == 0, r.stderr
        # The engine's SCIM example, copied and signed off for this test (INT-015): the committed example is unsigned.
        folder = str(tmp_path_factory.mktemp('integration') / 'scim')
        shutil.copytree(os.path.join(ROOT, 'engine', 'examples', 'scim'), folder)
        doc = ds.signoff.request(folder)
        doc['signed'] = [{'role': s['role'], 'name': 'Test Owner (invented)', 'at': '2026-12-01'} for s in doc['signed']]
        open(os.path.join(folder, 'signoff.yaml'), 'w').write(yaml.safe_dump(doc, sort_keys=False))
        w.directory, w.job, w.stray, w.folder = directory, job, stray, folder
        w.db = ds.Db(['-d', name], prelude=f'set session authorization {job};')
        w.scim = ds.Scim(directory.url, scim_mock.TOKEN, tries=3, backoff=0.01)
        w.engine = ds.Engine(folder)
        w.log = []
        yield w
    finally:
        directory.close()
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        for r in (login, job, stray):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


def deliver(w):
    return ds.deliver(w.db, w.scim, w.engine, out=w.log.append)


def approve(w, inst):
    for _ in range(6):
        if w.val(f"select status from bp_instance where id = '{inst}'") != 'in_progress':
            break
        task, who = w.val(f"select id || ' ' || assignee_person_id from bp_task where bp_instance_id = '{inst}' and status = 'open' limit 1").split()
        r = w.session(who, f"select inbox_decide('{task}', 'approved', null);")
        assert r.returncode == 0, r.stderr
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'


def outbox(w, event):
    return json.loads(w.val(f"""select coalesce(json_agg(json_build_object('id', id, 'topic', topic, 'payload', payload, 'attempts', attempts,
      'processed', processed_at is not null, 'last_error', last_error, 'result', result) order by id), '[]')
      from outbox where event_id = {event} and topic in {TOPICS}"""))


def hire(w, given, position, email, hire_date=None):
    inp = {'person': {'given': given, 'family': 'Invented', 'work_email': email}, 'position_id': uid('position', position),
           'hire_date': hire_date or day(0), 'worker_type': 'employee', 'pay': {'amount': 40000, 'currency': 'GBP', 'frequency': 'annual'},
           'company_id': uid('org_company', 2), 'cost_center_id': uid('cost_center', 1)}
    inst = w.event(7, 'hire', inp, dry_run=False)['bp_instance_id']
    approve(w, inst)
    ev, e_id = w.val(f"select id || ' ' || subject_id from event_log where bp_instance_id = '{inst}' and event_type = 'worker.hired'").split()
    return ev, e_id, w.val(f"select worker_number from employment where id = '{e_id}'")


def test_the_handler_is_built_from_the_engines_scim_mapping_with_every_field_resolved(w):
    fields = w.engine.mapping['fields']
    assert len([f for f in fields if f['record'] == 'user']) == 12
    assert not [f['name'] for f in fields if f['source'].get('kind') in (None, 'unmapped')]      # 12 of 12 resolved
    assert sorted(f['name'] for f in fields if f['source'].get('kind') == 'blank') == ['enterprise:costCenter', 'enterprise:employeeNumber']
    # The extract the core runs is the engine's own, word for word.
    engine_sql = open(os.path.join(ROOT, 'engine', 'examples', 'scim', 'out', 'blueprint', 'extract.sql')).read()
    body = w.val("select prosrc from pg_proc where proname = 'core_directory_extract'")
    pinned = body.split('-- engine extract begin\n')[1].split('    -- engine extract end')[0]
    norm = lambda s: [l.strip() for l in s.strip().rstrip(';').splitlines() if l.strip() and not l.startswith('--')]
    assert norm(pinned) == norm(engine_sql)
    # An unsigned mapping sends nothing (INT-015); the committed example carries no sign-off.
    with pytest.raises(ds.Refused, match='sign-off not valid'):
        ds.Engine(os.path.join(ROOT, 'engine', 'examples', 'scim'))


def test_a_completed_hire_creates_the_account_and_the_call_is_in_the_outbox_with_its_result(w):
    ev, e_id, number = hire(w, 'Mira', 9001, 'mira.invented@demo.invalid')
    rows = outbox(w, ev)
    assert [(r['topic'], r['processed']) for r in rows] == [('provision.account', False)]
    assert set(rows[0]['payload']) == {'employment_id', 'person_id', 'from', 'event_id'} and rows[0]['payload']['from'] == day(0)
    assert w.directory.by_external_id(number) is None
    counts = deliver(w)
    assert counts['due'] == counts['sent'] == 1 and counts['created'] == 1 and counts['failed'] == 0
    u = w.directory.by_external_id(number)
    assert u['userName'] == 'mira.invented@demo.invalid' and u['active'] is True
    assert u['name'] == {'givenName': 'Mira', 'familyName': 'Invented'} and u['displayName'] == 'Mira Invented'
    assert u['emails'] == [{'type': 'work', 'value': 'mira.invented@demo.invalid'}] and u['title']
    assert u[ENTERPRISE] == {'department': 'Team 18', 'manager': {'value': 'W00018'}}
    assert 'urn:ietf:params:scim:schemas:core:2.0:User' in u['schemas'] and ENTERPRISE in u['schemas']
    done = outbox(w, ev)[0]
    assert done['processed'] and done['attempts'] == 1 and done['last_error'] is None
    assert done['result'] == {'action': 'created', 'status': 201, 'directory_id': u['id'], 'tries': 2}
    assert 'mira' not in json.dumps(done['result']).lower() and not any('mira' in l.lower() for l in w.log)
    # Delivered once: a second run finds nothing due.
    assert deliver(w)['due'] == 0
    w.mira = (e_id, number)


def test_a_job_change_updates_the_account_on_its_effective_date(w):
    e_id, number = w.mira
    before = w.directory.by_external_id(number)['title']
    analyst = w.val(f"select title from job_profile where id = '{uid('job', 6)}'")
    assert before != analyst
    inst = w.event(7, 'change_job', {'employment_id': e_id, 'effective_date': day(0), 'job_profile_id': uid('job', 6),
                                     'reason': 'moved to analysis'}, dry_run=False)['bp_instance_id']
    approve(w, inst)
    ev = w.val(f"select id from event_log where bp_instance_id = '{inst}' and event_type = 'job.changed'")
    assert [(r['topic'], r['processed']) for r in outbox(w, ev)] == [('provision.account_update', False)]
    counts = deliver(w)
    assert counts['sent'] == 1 and counts['updated'] == 1
    assert w.directory.by_external_id(number)['title'] == analyst and len(w.directory.users) == 1
    assert outbox(w, ev)[0]['result']['action'] == 'updated'
    w.mira_change = (ev, before)
    # A change dated in the future waits for its date.
    later = w.event(18, 'change_job', {'employment_id': emp(44), 'effective_date': day(45), 'fte': 0.8, 'reason': 'by agreement'},
                    dry_run=False)['bp_instance_id']
    approve(w, later)
    ev2 = w.val(f"select id from event_log where bp_instance_id = '{later}' and event_type = 'job.changed'")
    assert deliver(w)['due'] == 0 and not outbox(w, ev2)[0]['processed']


def test_a_termination_disables_the_account_and_ends_the_sessions_the_same_day(w):
    # Person 45 has worked here for years and has an account (made here straight from the engine's extract).
    e_id, number, leaver = emp(45), 'W00045', pid(45)
    assert w.scim.upsert(w.engine.user(w.db.extract({number})[0]))['action'] == 'created'
    token = json.dumps({'sub': w.val(f"select auth_user_id from person where id = '{leaver}'"), 'iat': int(time.time()) - 600})
    assert w.val(f"select core_sign_in_refusal('{leaver}', '{token}'::jsonb) is null") == 't'
    inst = w.event(7, 'termination', {'employment_id': e_id, 'last_day': day(-1), 'reason_code': 'resignation',
                                      'notice_given_on': day(-40)}, dry_run=False)['bp_instance_id']
    assert w.directory.by_external_id(number)['active'] is True
    t0 = time.time()
    approve(w, inst)
    ev = w.val(f"select id from event_log where bp_instance_id = '{inst}' and event_type = 'worker.terminated'")
    assert [(r['topic'], r['payload']['from']) for r in outbox(w, ev)] == [('provision.account_close', day(0))]
    counts = deliver(w)
    elapsed = time.time() - t0
    assert counts['sent'] == 1 and counts['disabled'] == 1
    assert w.directory.by_external_id(number)['active'] is False
    assert elapsed < 60, f'the account was still active {elapsed:.0f}s after the termination'
    done = outbox(w, ev)[0]
    assert done['processed'] and done['result']['action'] == 'disabled' and done['result']['status'] == 200
    # Sessions and agent tokens went with the same event (0075).
    assert w.val(f"select count(*) from session_revocation where event_id = {ev} and revoked_at::date = current_date") == '1'
    assert w.val(f"select core_sign_in_refusal('{leaver}', '{token}'::jsonb)") == 'revoked'
    # A last day in the future: the message waits for the day after it, and the account stays active until then.
    ev2, e2, n2 = hire(w, 'Noor', 9002, 'noor.invented@demo.invalid')
    deliver(w)
    inst2 = w.event(7, 'termination', {'employment_id': e2, 'last_day': day(20), 'reason_code': 'resignation',
                                       'notice_given_on': day(0)}, dry_run=False)['bp_instance_id']
    approve(w, inst2)
    ev3 = w.val(f"select id from event_log where bp_instance_id = '{inst2}' and event_type = 'worker.terminated'")
    assert outbox(w, ev3)[0]['payload']['from'] == day(21)
    assert deliver(w)['due'] == 0 and w.directory.by_external_id(n2)['active'] is True


def test_a_failed_call_is_retried_then_listed_and_never_touches_the_hr_event(w):
    ev, e_id, number = hire(w, 'Oleg', 9003, 'oleg.invented@demo.invalid')
    # The HR event is complete before the handler runs at all.
    hr = w.val(f"select (select status from employment where id = '{e_id}') || ' ' || (select count(*) from assignment where employment_id = '{e_id}')")
    assert hr == 'active 1'
    w.directory.fail_next, w.directory.calls = 99, []
    counts = deliver(w)
    assert counts == {'due': 1, 'sent': 0, 'failed': 1}
    assert [c[2] for c in w.directory.calls] == [503, 503, 503]              # tried three times in the run
    row = outbox(w, ev)[0]
    assert not row['processed'] and row['attempts'] == 1 and row['last_error'] == 'GET /Users answered 503 after 3 tries'
    assert row['result'] == {'action': 'failed', 'status': 503, 'tries': 3}
    assert w.directory.by_external_id(number) is None
    assert w.val(f"select (select status from employment where id = '{e_id}') || ' ' || (select count(*) from assignment where employment_id = '{e_id}')") == hr
    assert w.val(f"select count(*) from event_log where id = {ev}") == '1'
    # The failed-integrations list: HR admins and security admins see it with the error; nobody else, and no agent retries.
    for who in (9, 10):
        failed = json.loads(w.ok(who, "select coalesce(jsonb_agg(f), '[]') from core_integration_failures() f;"))
        assert [(f['outbox_id'], f['topic'], f['attempts'], f['last_error'], f['gave_up']) for f in failed] == \
               [(row['id'], 'provision.account', 1, 'GET /Users answered 503 after 3 tries', False)]
    assert 'security admins and HR admins' in w.as_(44, 'select * from core_integration_failures();').stderr
    assert w.as_(44, 'select count(*) from outbox;').stdout.strip().splitlines()[-1] == '0'
    # It is tried again on each run; after five failed runs the handler stops and the list says so.
    for n in range(2, 6):
        assert deliver(w)['failed'] == 1 and outbox(w, ev)[0]['attempts'] == n
    assert deliver(w)['due'] == 0
    assert json.loads(w.ok(9, "select jsonb_agg(f) from core_integration_failures() f;"))[0]['gave_up'] is True
    # Someone fixes the directory and asks for another go.
    w.directory.fail_next = 0
    assert w.session(pid(9), f"select core_integration_retry({row['id']});", agent='helper').returncode
    assert w.as_(44, f"select core_integration_retry({row['id']});").returncode
    assert w.as_(9, f"select core_integration_retry({row['id']});").returncode == 0
    assert deliver(w)['created'] == 1 and w.directory.by_external_id(number)['active'] is True
    assert outbox(w, ev)[0]['processed'] and outbox(w, ev)[0]['last_error'] is None
    assert w.ok(9, "select count(*) from core_integration_failures();") == '0'
    # A refusal by the directory (a 4xx) is not retried within the run, and is listed the same way.
    w.directory.add(userName='pat.invented@demo.invalid', externalId='SOMEONE-ELSE')
    ev2, e2, n2 = hire(w, 'Pat', 9004, 'pat.invented@demo.invalid')
    w.directory.calls = []
    assert deliver(w)['failed'] == 1
    assert [c[2] for c in w.directory.calls] == [200, 409]
    assert outbox(w, ev2)[0]['last_error'] == 'POST /Users answered 409 (uniqueness)'


def test_only_the_registered_job_reaches_the_directory_functions_and_a_kill_switch_stops_it(w):
    for q in ('select core_directory_due();', 'select core_directory_extract(null);', "select core_directory_listing('[]');",
              "select core_directory_result(1, true, '{}');"):
        r = w.as_(10, q)
        assert r.returncode and ('permission denied' in r.stderr or 'not a service session' in r.stderr), q
        r = w.sql(f'set session authorization {w.stray}; {q}', check=False)
        assert r.returncode and 'not a service session' in r.stderr, q
        r = w.sql(q, check=False)                                           # the owner's own session is not the job
        assert r.returncode and 'not a service session' in r.stderr, q
    # The job holds no table grant: it reads people only through the extract.
    r = w.sql(f'set session authorization {w.job}; select count(*) from person;', check=False)
    assert r.returncode or r.stdout.strip() == '0'
    r = w.sql(f'set session authorization {w.job}; select count(*) from outbox;', check=False)
    assert r.returncode or r.stdout.strip() == '0'
    assert w.as_(10, "select core_set_autonomy_switch('rule', 'R-DIRECTORY-001', true, 'test: stop the directory job');").returncode == 0
    try:
        w.directory.calls = []
        assert deliver(w) == {'stopped': True} and w.directory.calls == []
        assert w.db.extract(None) == []
    finally:
        assert w.as_(10, "select core_set_autonomy_switch('rule', 'R-DIRECTORY-001', false, 'test over');").returncode == 0


def test_the_reconciliation_is_empty_on_the_demo_run_and_lists_a_seeded_orphan_and_a_worker_with_no_account(w):
    # The demo run: every worker in the seed gets an account, then the directory is listed and compared.
    w.sql(f"update outbox set processed_at = now() where processed_at is null and topic in {TOPICS};")     # leftovers of other tests
    w.directory.users.clear()
    counts = ds.full_sync(w.db, w.scim, w.engine, out=w.log.append)
    live = int(w.val("select count(distinct person_id) from worker_current where status in ('active', 'on_leave')"))
    # Everyone employed gets an account; someone who has left and has none is not given a disabled one.
    assert counts['failed'] == 0 and counts['workers'] >= 234 and counts.get('created') == live, (counts, w.log[-5:])
    assert counts.get('none') == counts['workers'] - live > 0
    r = ds.reconcile(w.db, w.scim, out=w.log.append)
    assert r['accounts'] == live and r['skipped'] == 0 and r['account_without_employment'] == 0 and r['employment_without_account'] == 0
    assert w.ok(10, 'select count(*) from core_directory_reconciliation();') == '0'
    assert len(w.directory.users) == live and all(u['active'] for u in w.directory.users.values())
    assert w.directory.by_external_id('W00220') is None
    # Seed an orphan account, and take one worker's account away.
    w.directory.add(userName='old.contractor@demo.invalid', externalId='X-ORPHAN-1', displayName='Old Contractor (invented)')
    gone = w.directory.by_external_id('W00044')
    del w.directory.users[gone['id']]
    r = ds.reconcile(w.db, w.scim, out=w.log.append)
    assert (r['account_without_employment'], r['employment_without_account']) == (1, 1)
    # The HR admin (for everyone) is told why; the security admin is told what the directory holds, not HR's reason.
    for who, why in ((9, 'no worker has this number or sign-in name'), (10, 'no active worker matches this account')):
        rows = json.loads(w.ok(who, "select jsonb_agg(c) from core_directory_reconciliation() c;"))
        assert [(x['kind'], x['external_id'], x['user_name'], x['worker_number'], x['detail']) for x in rows] == [
            ('account_without_employment', 'X-ORPHAN-1', 'old.contractor@demo.invalid', None, why),
            ('employment_without_account', None, None, 'W00044', 'no account')]
        assert rows[1]['person_id'] == pid(44) and rows[0]['listed_at']
    # A leaver whose account is still active is an orphan too; a disabled account is not an account.
    assert w.val("select status from employment where worker_number = 'W00220'") == 'terminated'
    w.directory.add(userName='leaver220.invented@demo.invalid', externalId='W00220')
    w.directory.by_external_id('W00046')['active'] = False
    ds.reconcile(w.db, w.scim, out=w.log.append)
    rows = json.loads(w.ok(9, "select jsonb_agg(c) from core_directory_reconciliation() c;"))
    assert ('account_without_employment', 'W00220', 'the worker with this number is not employed today') in [(x['kind'], x['external_id'], x['detail']) for x in rows]
    assert ('employment_without_account', 'W00046', 'the account is disabled') in [(x['kind'], x['worker_number'], x['detail']) for x in rows]
    # The security admin sees the same rows, without the employment fact.
    sec = json.loads(w.ok(10, "select jsonb_agg(c) from core_directory_reconciliation() c;"))
    assert [(x['kind'], x['external_id'], x['worker_number']) for x in sec] == [(x['kind'], x['external_id'], x['worker_number']) for x in rows]
    assert ('account_without_employment', 'W00220', 'no active worker matches this account') in [(x['kind'], x['external_id'], x['detail']) for x in sec]
    assert not any('employed' in x['detail'] for x in sec)
    # Not for everyone, and the job's run is on record with counts only.
    assert 'security admins and HR admins' in w.as_(44, 'select * from core_directory_reconciliation();').stderr
    assert w.as_(44, 'select count(*) from directory_account;').stdout.strip().splitlines()[-1] == '0'
    e = json.loads(w.val("select row_to_json(e) from event_log e where event_type = 'svc.directory-sync.directory_listing' order by id desc limit 1"))
    assert e['actor_service'] == 'directory-sync' and set(e['payload']) == {'accounts', 'skipped', 'account_without_employment', 'employment_without_account'}
    assert not any('@' in l for l in w.log)


def rescind(w, n, ev, approver=None):
    out = json.loads(w.ok(n, f"select hr_rescind({ev}, 'entered in error', false);"))
    if out.get('needs_approval'):                      # a hire with pay: a second person approves (HR-032)
        assert w.decide(approver, w.task(out['bp_instance_id'], 'pay_review'))['ok']
    return w.val(f"select id from event_log where rescinds_event_id = {ev}")


def test_a_rescinded_hire_or_job_change_is_sent_to_the_directory_at_once(w):
    # A job change taken back: the account goes back to what HR now says, the same day.
    e_id, number = w.mira
    change, title_before = w.mira_change
    assert w.directory.by_external_id(number)['title'] != title_before
    back = rescind(w, 7, change)
    assert w.val(f"select event_type from event_log where id = {back}") == 'job.changed.rescinded'
    rows = outbox(w, back)
    assert [(r['topic'], r['payload']['from'], r['processed']) for r in rows] == [('provision.account_update', day(0), False)]
    counts = deliver(w)
    assert counts['sent'] == 1 and counts['updated'] == 1
    assert w.directory.by_external_id(number)['title'] == title_before
    # A hire taken back after the account was made: the account is disabled, the same day.
    ev, e2, n2 = hire(w, 'Quin', 9005, 'quin.invented@demo.invalid')
    assert deliver(w)['created'] == 1 and w.directory.by_external_id(n2)['active'] is True
    back = rescind(w, 8, ev, approver=12)
    assert w.val(f"select event_type from event_log where id = {back}") == 'worker.hired.rescinded'
    assert [(r['topic'], r['payload']['from']) for r in outbox(w, back)] == [('provision.account_update', day(0))]
    counts = deliver(w)
    assert counts['sent'] == 1 and counts['disabled'] == 1
    assert w.directory.by_external_id(n2)['active'] is False
    assert outbox(w, back)[0]['result']['action'] == 'disabled'
    # A hire for next month taken back before it starts: nobody is created, enabled or disabled. The rescind's message
    # is due today, not on the hire date, and the hire's own message finds nobody to make an account for.
    ev, e3, n3 = hire(w, 'Rudi', 9006, 'rudi.invented@demo.invalid', hire_date=day(30))
    assert deliver(w)['due'] == 0 and w.directory.by_external_id(n3) is None
    back = rescind(w, 8, ev, approver=12)
    assert [(r['topic'], r['payload']['from']) for r in outbox(w, back)] == [('provision.account_update', day(0))]
    w.directory.calls = []
    counts = deliver(w)
    assert counts['sent'] == 1 and counts['none'] == 1 and w.directory.by_external_id(n3) is None
    assert [c[0] for c in w.directory.calls] == ['GET']
    assert outbox(w, back)[0]['result']['action'] == 'none'
    # An event a seed or a load writes (no rescinded event behind it) queues nothing.
    before = w.val(f"select count(*) from outbox where topic in {TOPICS}")
    w.sql(f"""insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
      values ('job.changed.rescinded', 'employment', '{emp(60)}', current_date, '{{}}', 'seed');""")
    assert w.val(f"select count(*) from outbox where topic in {TOPICS}") == before


def test_one_run_at_a_time(w):
    hold = w.db.lock()
    assert hold is not None
    try:
        assert w.db.lock() is None                     # a second instance is told the lock is taken
        w.directory.calls = []
        with pytest.raises(ds.Refused, match='another directory-sync run holds the lock'):
            with ds.locked(w.db):
                deliver(w)
        assert w.directory.calls == []                 # and sends nothing
    finally:
        hold.release()
    with ds.locked(w.db):                              # the lock went with the connection
        assert deliver(w)['due'] == 0
    second = w.db.lock()
    assert second is not None
    second.release()
    # Only the registered job takes it.
    with pytest.raises(ds.Refused, match='not a service session'):
        ds.Db(['-d', w.name]).lock()
    with pytest.raises(ds.Refused, match='not a service session'):
        ds.Db(['-d', w.name], prelude=f'set session authorization {w.stray};').lock()
    assert w.as_(10, 'select core_directory_lock();').returncode


def test_an_hr_admin_for_one_org_reads_none_of_it_and_only_directory_failures_are_listed(w):
    # Person 11 holds hr_admin for their own org and below, not for everyone.
    assert w.ok(11, "select string_agg(distinct scope, ',') from core_my_roles() where role_code = 'hr_admin';") == 'org_subtree'
    assert w.ok(11, "select core_has_role('hr_admin');") == 't'
    assert int(w.val('select count(*) from directory_account')) > 200
    for q, why in (('select * from core_directory_reconciliation();', 'scope all'), ('select * from core_integration_failures();', 'scope all'),
                   ('select core_integration_retry(1);', 'for everyone')):
        r = w.as_(11, q)
        assert r.returncode and why in r.stderr, q
    assert w.ok(11, 'select count(*) from directory_account;') == '0'
    assert w.ok(11, 'select core_directory_reader();') == 'f'
    for who in (9, 10):
        assert w.ok(who, 'select core_directory_reader();') == 't'
        assert int(w.ok(who, 'select count(*) from directory_account;')) > 200
    # An agent acting for a reader reads; it never retries (checked above).
    # Another handler's failed message is not on this list: only directory topics are.
    ev = w.val("select max(id) from event_log")
    other = w.val(f"""insert into outbox (topic, event_id, payload, attempts, last_error)
      values ('payroll.export', {ev}, '{{"pay_run": "invented"}}', 3, 'bank file refused: account 12345678') returning id""")
    mine = w.val(f"""insert into outbox (topic, event_id, subject_id, payload, attempts, last_error)
      values ('provision.account_update', {ev}, '{emp(60)}', '{{"from": "{day(400)}"}}', 2, 'PUT /Users answered 500 after 3 tries') returning id""")
    try:
        for who in (9, 10):
            failed = json.loads(w.ok(who, "select coalesce(jsonb_agg(f), '[]') from core_integration_failures() f;"))
            assert {f['topic'] for f in failed} <= {'provision.account', 'provision.account_update', 'provision.account_close'}
            assert int(mine) in [f['outbox_id'] for f in failed] and int(other) not in [f['outbox_id'] for f in failed]
            assert 'bank file' not in json.dumps(failed)
        assert w.as_(9, f'select core_integration_retry({other});').returncode      # not a directory message
    finally:
        w.sql(f'delete from outbox where id in ({other}, {mine});')


def test_a_directory_larger_than_the_row_ceiling_is_listed_and_entries_with_no_id_are_skipped(w):
    assert w.val("select max_rows from service_account where name = 'directory-sync'") == '1000'
    big = [{'id': f'acct-{i}', 'externalId': f'X-{i}', 'userName': f'user{i}@demo.invalid', 'active': i % 2 == 0} for i in range(1500)]
    r = w.db.listing(big)
    assert r['ok'] and r['accounts'] == 1500 and r['skipped'] == 0
    assert w.val('select count(*) from directory_account') == '1500'
    # No id, the id a careless client prints for none, an empty id, a repeat, and something that is not an account.
    odd = [{'id': None, 'userName': 'a@demo.invalid'}, {'id': 'None', 'userName': 'b@demo.invalid'}, {'id': '', 'userName': 'c@demo.invalid'},
           {'userName': 'd@demo.invalid'}, 'not an account', {'id': 'real-1', 'externalId': 'X-REAL', 'userName': 'real@demo.invalid', 'active': 'yes'},
           {'id': 'real-1', 'externalId': 'X-REAL', 'userName': 'again@demo.invalid'}, {'id': 77, 'active': False}]
    r = w.db.listing(odd)
    assert r['ok'] and r['accounts'] == 2 and r['skipped'] == 6
    assert w.val("select string_agg(directory_id || ':' || coalesce(user_name, '-') || ':' || active, ',' order by directory_id) from directory_account") \
        == '77:-:false,real-1:real@demo.invalid:true'
    # The same through the handler: the directory answers with an entry that has no id.
    w.directory.users['broken'] = {'schemas': ['urn:ietf:params:scim:schemas:core:2.0:User'], 'userName': 'noid.invented@demo.invalid', 'active': True}
    try:
        listed = w.scim.list_all()
        assert [a for a in listed if a['id'] is None] and not [a for a in listed if a['id'] == 'None']
        w.log.clear()
        r = ds.reconcile(w.db, w.scim, out=w.log.append)
        assert r['skipped'] == 1 and r['accounts'] == len(w.directory.users) - 1
        assert any('1 listed entries had no usable id' in l for l in w.log)
        assert w.val("select count(*) from directory_account where directory_id in ('None', 'null') or user_name like 'noid.%'") == '0'
    finally:
        del w.directory.users['broken']


def test_an_erasure_clears_the_sign_in_name_and_a_later_listing_does_not_bring_it_back(w):
    from test_person_erasure import plan, erase
    # Person 60 left over seven years ago; the directory still holds a disabled account for them, and a second one
    # that carries their address but no worker number.
    w.sql(f"""begin; set local session_replication_role = replica;
      update employment set status = 'terminated', hire_date = current_date - interval '12 years',
             original_hire_date = current_date - interval '12 years', termination_date = current_date - interval '7 years 2 months'
       where id = '{emp(60)}';
      delete from employment_status where employment_id = '{emp(60)}'; commit;""")
    email = w.val(f"select work_email from person where id = '{pid(60)}'")
    gone = w.directory.by_external_id('W00060')
    assert email and gone and gone['userName'] == email
    gone['active'] = False
    w.directory.add(userName='P60.Alias@demo.invalid', active=False)
    w.sql(f"update person set work_email = 'p60.alias@demo.invalid' where id = '{pid(60)}';")
    w.directory.by_external_id('W00060')['userName'] = email           # the directory was never told of the alias
    ds.reconcile(w.db, w.scim, out=w.log.append)
    q = f"select count(*) from directory_account where user_name in ('{email}', 'P60.Alias@demo.invalid')"
    assert w.val(q) == '2'
    others = w.val("select count(*) from directory_account where user_name is not null")
    p = plan(w, 5, 'person', pid(60))
    assert p['erasable'], p['holds']
    r = erase(w, 5, 'person', pid(60), p['token'])
    assert r.returncode == 0, r.stderr
    assert w.val(q) == '0'
    assert w.val("select count(*) from directory_account where external_id = 'W00060' and user_name is null and not active") == '1'
    assert w.val("select count(*) from directory_account where user_name is not null") == str(int(others) - 2)
    # An ordinary change of name by someone else clears nothing (the trigger acts only inside an erasure).
    w.sql(f"""update person set legal_name = legal_name || '{{"middle": "Invented"}}' where id = '{pid(61)}';""")
    assert w.val("select count(*) from directory_account where user_name is not null") == str(int(others) - 2)
    # The directory still holds the account (deleting it is the directory's job): a new listing and an answered call
    # record the account, without the name.
    ds.reconcile(w.db, w.scim, out=w.log.append)
    assert w.val("select count(*) from directory_account where external_id = 'W00060'") == '1'
    assert w.val(f"select count(*) from directory_account where user_name = '{email}'") == '0'
    ev = w.val("select max(id) from event_log")
    row = w.val(f"""insert into outbox (topic, event_id, subject_id, payload)
      values ('provision.account_close', {ev}, '{emp(60)}', '{{"from": "{day(0)}"}}') returning id""")
    w.db.result(int(row), True, {'action': 'disabled', 'status': 200, 'directory_id': gone['id'], 'external_id': 'W00060',
                                 'user_name': email, 'active': False})
    assert w.val(f"select coalesce(user_name, '-') || ' ' || source from directory_account where directory_id = '{gone['id']}'") == '- call'


def test_the_handler_refuses_a_plain_http_directory_a_missing_token_and_an_unsigned_mapping():
    for base, token, why in (('http://directory.invalid/scim/v2', 't', 'must be https'), ('', 't', 'not set to an https address'),
                             ('ftp://directory.invalid', 't', 'not set to an https address'), ('https://directory.invalid/scim/v2', ' ', 'SCIM_TOKEN is not set')):
        with pytest.raises(ds.Refused, match=why):
            ds.Scim(base, token)
    assert ds.Scim('https://directory.invalid/scim/v2', 't').loopback is False
    # From the command line: nothing runs without the settings, and the unsigned switch is for a loopback double only.
    assert ds.main(['run'], env={}) == 1
    assert ds.main(['run', '--unsigned-test-double'], env={'SCIM_BASE_URL': 'https://directory.invalid/scim/v2', 'SCIM_TOKEN': 't'}) == 1
    assert ds.main(['run'], env={'SCIM_BASE_URL': 'http://127.0.0.1:9/scim/v2', 'SCIM_TOKEN': 't'}) == 1      # the committed example is unsigned
    assert ds.main(['everything'], env={}) == 2
