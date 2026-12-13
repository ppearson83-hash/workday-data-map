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
            ('{uid('position', 9004)}', 'POS-HR009D', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null));""")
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
    assert counts['failed'] == 0 and counts['workers'] == counts.get('created') >= 234, (counts, w.log[-5:])
    r = ds.reconcile(w.db, w.scim, out=w.log.append)
    assert r['accounts'] == counts['workers'] and r['account_without_employment'] == 0 and r['employment_without_account'] == 0
    assert w.ok(10, 'select count(*) from core_directory_reconciliation();') == '0'
    live = int(w.val("select count(distinct person_id) from worker_current where status in ('active', 'on_leave')"))
    assert len([u for u in w.directory.users.values() if u['active']]) == live
    # Seed an orphan account, and take one worker's account away.
    w.directory.add(userName='old.contractor@demo.invalid', externalId='X-ORPHAN-1', displayName='Old Contractor (invented)')
    gone = w.directory.by_external_id('W00044')
    del w.directory.users[gone['id']]
    r = ds.reconcile(w.db, w.scim, out=w.log.append)
    assert (r['account_without_employment'], r['employment_without_account']) == (1, 1)
    for who in (9, 10):
        rows = json.loads(w.ok(who, "select jsonb_agg(c) from core_directory_reconciliation() c;"))
        assert [(x['kind'], x['external_id'], x['user_name'], x['worker_number'], x['detail']) for x in rows] == [
            ('account_without_employment', 'X-ORPHAN-1', 'old.contractor@demo.invalid', None, 'no worker has this number or sign-in name'),
            ('employment_without_account', None, None, 'W00044', 'no account')]
        assert rows[1]['person_id'] == pid(44) and rows[0]['listed_at']
    # A leaver whose account is still active is an orphan too; a disabled account is not an account.
    leaver = w.directory.by_external_id('W00220')
    assert leaver['active'] is False
    leaver['active'] = True
    w.directory.by_external_id('W00046')['active'] = False
    ds.reconcile(w.db, w.scim, out=w.log.append)
    rows = json.loads(w.ok(10, "select jsonb_agg(c) from core_directory_reconciliation() c;"))
    assert ('account_without_employment', 'W00220', 'the worker with this number is not employed today') in [(x['kind'], x['external_id'], x['detail']) for x in rows]
    assert ('employment_without_account', 'W00046', 'the account is disabled') in [(x['kind'], x['worker_number'], x['detail']) for x in rows]
    # Not for everyone, and the job's run is on record with counts only.
    assert 'security admins and HR admins' in w.as_(44, 'select * from core_directory_reconciliation();').stderr
    assert w.as_(44, 'select count(*) from directory_account;').stdout.strip().splitlines()[-1] == '0'
    e = json.loads(w.val("select row_to_json(e) from event_log e where event_type = 'svc.directory-sync.directory_listing' order by id desc limit 1"))
    assert e['actor_service'] == 'directory-sync' and set(e['payload']) == {'accounts', 'account_without_employment', 'employment_without_account'}
    assert not any('@' in l for l in w.log)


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
