"""SEC-011 slice 3 (migration 0070): the retention job runs as the registered SEC-029 service account
privacy-retention. It proposes the people and rejected candidates past their period as one inbox task per batch for a
privacy officer and never erases; on approval core_erase runs as that officer; every run is logged; a ceiling per run
and the kill switches stop it. A seeded leaver past the period is shredded after approval and the chain still verifies.
Seed as in test_person_erasure.py: person 5 is a privacy officer, 6 another, 7 an HR partner, 18 manages team 18.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_retention_job.py -q
"""
import json, os, re, subprocess, sys, uuid
import pytest

from test_server_set_audit import CORE, run
from test_tamper_evident_log import run as run_env
from test_hire_and_change_job import Hr, pid, emp, uid, next_month

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
AUDIT = os.path.join(ROOT, 'security', 'audit')
SCRIPT = os.path.join(CORE, 'jobs', 'retention_propose.sh')
ADMIN, OWNER, PRIV, PRIV2, HRP = 1, 2, 5, 6, 7
OLD = [46, 47, 48, 49]            # leavers past the period
RECENT, ACTIVE = 50, 45           # a leaver inside the period, and someone still employed
TOKEN = 'Qzvxretaintoken'
TAG = uuid.uuid4().hex[:8]
AUD = f'sec011r_aud_{TAG}'
CMD = "array['job/propose_retention']"


@pytest.fixture(scope='module')
def w():
    name = f'core_sec011r_{uuid.uuid4().hex[:10]}'
    login, job, stray = f'sec011r_login_{TAG}', f'svc_retention_{TAG}', f'svc_stray_{TAG}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        w.job, w.stray, w.password = job, stray, uuid.uuid4().hex
        w.sql("update person set auth_user_id = gen_random_uuid()")
        w.sql(f"""
          create role {login} login; grant core_app to {login};
          create role {AUD} nologin; grant core_auditor, core_audit_verifier to {AUD};
          create role {job} login password '{w.password}'; grant core_service to {job};
          create role {stray} login; grant core_service to {stray};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, r.role, 'all' from assignment a join employment e on e.id = a.employment_id
          cross join (values ('{pid(ADMIN)}'::uuid, 'security_admin'), ('{pid(HRP)}'::uuid, 'hr_partner'),
                             ('{pid(PRIV)}'::uuid, 'privacy_officer'), ('{pid(PRIV2)}'::uuid, 'privacy_officer')) r (person, role)
          where e.person_id = r.person and upper_inf(a.recorded_during);
        """)
        for n in OLD:
            w.sql(f"""update employment set hire_date = current_date - interval '12 years', original_hire_date = current_date - interval '12 years'
                       where id = '{emp(n)}';
                      update employment set status = 'terminated', termination_date = current_date - interval '6 years' - interval '{n} days'
                       where id = '{emp(n)}';""")
        w.sql(f"""update employment set hire_date = current_date - interval '12 years', original_hire_date = current_date - interval '12 years'
                   where id = '{emp(RECENT)}';
                  update employment set status = 'terminated', termination_date = current_date - interval '5 years 11 months'
                   where id = '{emp(RECENT)}';
                  update person set preferred_name = '{TOKEN} Leaver', legal_name = '{{"given": "{TOKEN}", "family": "Leaver"}}'
                   where id = '{pid(OLD[0])}';
                  insert into person_contact (person_id, personal_email, phone)
                  values ('{pid(OLD[0])}', '{TOKEN.lower()}@home.example', '+44 7700 900046')
                  on conflict (person_id) do update set personal_email = excluded.personal_email;""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        for r in (login, AUD, job, stray):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


def do(w, n, q):
    r = w.as_(n, q)
    assert r.returncode == 0, r.stderr


def register(w, commands=CMD, rows=100):
    do(w, ADMIN, f"""select core_register_service_account('privacy-retention', 'Weekly retention proposals', '{pid(OWNER)}',
      '{w.job}', {commands}, array[]::text[], {rows}, 0, current_date + 365, current_date + 90);""")


def switch(w, scope, key, off):
    do(w, ADMIN, f"select core_set_autonomy_switch('{scope}', '{key}', {str(off).lower()}, 'test: retention switch');")


@pytest.fixture(autouse=True)
def fresh(w):
    register(w)
    for scope, key in (('all', '*'), ('rule', 'R-RETAIN-001'), ('command', 'job/propose_retention')):
        if w.val(f"select count(*) from autonomy_switch where scope = '{scope}' and key = '{key}' and off") != '0':
            switch(w, scope, key, False)
    w.sql("update autonomy_command set tier = 'rule_completed' where command_id = 'job/propose_retention'")


def job(w, q, login=None):
    r = w.sql(f"set session authorization {login or w.job};\n{q}", check=False)
    return r, (json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else None)


def runs(w):
    return int(w.val("select count(*) from event_log where event_type = 'svc.privacy-retention.retention_run'"))


def batches(w):
    return int(w.val("select count(*) from bp_instance where bp_type = 'retention_batch'"))


def found(w, needle):
    r = w.sql(f"""do $$ declare t text; n bigint; hits text := ''; begin
      for t in select format('%I.%I', c.relnamespace::regnamespace, c.relname) from pg_class c
                where c.relkind in ('r', 'p') and c.relnamespace not in ('pg_catalog'::regnamespace, 'information_schema'::regnamespace)
                  and c.relnamespace::regnamespace::text not like 'pg_toast%'
                  and c.relname not in ('audit_chain', 'audit_salt') order by 1 loop
        execute format('select count(*) from %s x where x::text ilike %L', t, '%{needle}%') into n;
        if n > 0 then hits := hits || t || ':' || n || ' '; end if;
      end loop;
      raise notice 'HITS[%]', hits;
    end $$;""")
    return r.stderr.split('HITS[')[1].split(']')[0].strip()


def verify(db):
    env = {**os.environ, 'PGOPTIONS': f'-c role={AUD}'}
    return run_env(sys.executable, os.path.join(AUDIT, 'verify_chain.py'), '--db', db, check=False, env=env)


def script(w, *args, **env):
    e = {**os.environ, 'PGUSER': w.job, 'PGPASSWORD': w.password, 'PGDATABASE': w.name, **env}
    e.pop('CORE_JOB_DATABASE_URL', None)
    return subprocess.run([SCRIPT, *args], capture_output=True, text=True, env=e)


def test_only_the_registered_account_may_run_it(w):
    r = w.sql('select retention_propose_job();', check=False)                                  # the owner
    assert r.returncode and 'not a service session' in r.stderr
    for n, agent in ((PRIV, None), (PRIV, 'privacy-helper')):                                    # a person, an agent
        r = w.session(pid(n), 'select retention_propose_job();', agent=agent)
        assert r.returncode and 'permission denied' in r.stderr
    r, _ = job(w, 'select retention_propose_job();', login=w.stray)                             # no account
    assert r.returncode and 'not a service session' in r.stderr
    r = w.as_(PRIV, 'select * from retention_due();')                                            # the list is not for the app
    assert r.returncode and 'permission denied' in r.stderr
    assert batches(w) == 0 and runs(w) == 0


def test_an_account_without_the_command_an_expired_one_and_a_draft_tier_are_refused(w):
    register(w, commands="array['job/accrue_time_off']")
    r, _ = job(w, 'select retention_propose_job();')
    assert r.returncode and 'may not run job/propose_retention' in r.stderr
    register(w)
    w.sql("update service_account set expires_on = current_date - 1 where name = 'privacy-retention'")
    r, _ = job(w, 'select retention_propose_job();')
    assert r.returncode and 'SERVICE_EXPIRED' in r.stderr
    register(w)
    w.sql("update autonomy_command set tier = 'draft_only' where command_id = 'job/propose_retention'")
    r, _ = job(w, 'select retention_propose_job();')
    assert r.returncode and 'not a rule completion' in r.stderr
    for bad in (0, 201):
        r, _ = job(w, f'select retention_propose_job(false, {bad});')
        assert r.returncode and 'batch must be' in r.stderr
    assert batches(w) == 0 and runs(w) == 0


@pytest.mark.parametrize('scope,key', [('all', '*'), ('rule', 'R-RETAIN-001'), ('command', 'job/propose_retention')])
def test_each_kill_switch_stops_it_and_the_stop_is_logged(w, scope, key):
    before = runs(w)
    switch(w, scope, key, True)
    r, d = job(w, 'select retention_propose_job();')
    assert r.returncode == 0, r.stderr
    assert not d['ok'] and d['code'] == 'SWITCHED_OFF' and d['switch'] == f'{scope}:{key}'
    assert batches(w) == 0 and runs(w) == before + 1
    assert json.loads(w.val(f"select payload from event_log where id = {d['event_id']}"))['stopped_by'] == f'{scope}:{key}'


def test_a_run_over_the_ceiling_proposes_nothing(w):
    before = runs(w)
    register(w, rows=2)
    r, _ = job(w, 'select retention_propose_job();')
    assert r.returncode and 'CEILING_EXCEEDED' in r.stderr
    assert batches(w) == 0 and runs(w) == before


def test_a_dry_run_counts_and_writes_no_batch(w):
    before = runs(w)
    r, d = job(w, 'select retention_propose_job(true);')
    assert r.returncode == 0, r.stderr
    assert d['ok'] and d['dry_run'] and d['due'] == len(OLD) == d['people'] and d['candidates'] == 0 and d['proposed'] == 0
    assert d['bp_instance_id'] is None and batches(w) == 0 and runs(w) == before + 1


def test_held_subjects_do_not_starve_newer_ones_and_are_counted(w):
    """One run checks a bounded number of subjects, oldest first. A subject held for good (history from before chain
    text version 2) is left out before that bound, so it cannot keep newer subjects from being reached; any other
    held subject is counted, and the run's result and event say how many were checked and how many were held."""
    oldest, second = sorted(OLD, reverse=True)[:2]
    due = lambda limit, scan: json.loads(w.val(f"select coalesce(jsonb_agg(to_jsonb(d)), '[]') from retention_due({limit}, {scan}) d"))
    rows = due(50, 1000)
    assert [x['subject_id'] for x in rows[:-1]] == [pid(n) for n in sorted(OLD, reverse=True)]
    assert rows[-1] == {'kind': None, 'subject_id': None, 'public_id': None, 'period_ended': None, 'more': False, 'scanned': 4, 'held': 0}
    # The lasting hold: an event about the oldest leaver was linked into the chain as text version 1.
    ev = json.loads(w.ok(HRP, f"select core_append_event('note.hr', 'person', '{pid(oldest)}', current_date, '{{}}', null, null, 'a note');"))
    assert w.val(f"select text_version from audit_chain where log = 'event_log' and row_id = {ev}") == '2'
    digest = w.val(f"select encode(personal_digest, 'hex') from audit_chain where log = 'event_log' and row_id = {ev}")
    w.sql(f"""set session_replication_role = replica;
              update audit_chain set text_version = 1, personal_digest = null where log = 'event_log' and row_id = {ev}""")
    try:
        assert 'v1_history' in w.val(f"select (core_erase_scope('person', '{pid(oldest)}')).holds::text")
        # With room to check one subject only, the next oldest is still reached: the held one used none of it.
        rows = due(50, 1)
        assert [x['subject_id'] for x in rows[:-1]] == [pid(second)]
        assert rows[-1]['more'] and rows[-1]['scanned'] == 1 and rows[-1]['held'] == 0
        r, d = job(w, 'select retention_propose_job(true);')
        assert d['due'] == len(OLD) - 1 and d['scanned'] == len(OLD) - 1 and d['held'] == 0 and not d['more']
    finally:
        w.sql(f"""set session_replication_role = replica;
                  update audit_chain set text_version = 2, personal_digest = decode('{digest}', 'hex')
                   where log = 'event_log' and row_id = {ev}""")
    assert verify(w.name).returncode == 0
    # A hold that will lift (an open process about the oldest leaver): they are checked, held, counted and not proposed.
    w.sql(f"""insert into bp_instance (bp_type, bp_version, subject_type, subject_id, input, status, effective_date)
              values ('retention_batch', 1, 'person', '{pid(oldest)}', '{{"items": []}}', 'in_progress', current_date)""")
    try:
        assert 'open_process' in w.val(f"select (core_erase_scope('person', '{pid(oldest)}')).holds::text")
        rows = due(50, 1)                                    # the one check went on the held subject: cut, and said so
        assert rows == [{'kind': None, 'subject_id': None, 'public_id': None, 'period_ended': None, 'more': True, 'scanned': 1, 'held': 1}]
        r, d = job(w, 'select retention_propose_job(true);')
        assert r.returncode == 0, r.stderr
        assert d['due'] == len(OLD) - 1 and d['scanned'] == len(OLD) and d['held'] == 1 and not d['more']
        payload = json.loads(w.val(f"select payload from event_log where id = {d['event_id']}"))
        assert payload['scanned'] == len(OLD) and payload['held'] == 1 and payload['due'] == len(OLD) - 1
    finally:
        w.sql(f"""set session_replication_role = replica;
                  delete from bp_instance where bp_type = 'retention_batch' and subject_id = '{pid(oldest)}'""")
    assert batches(w) == 0 and due(50, 1000)[-1] == {'kind': None, 'subject_id': None, 'public_id': None, 'period_ended': None,
                                                      'more': False, 'scanned': 4, 'held': 0}


def test_a_run_proposes_one_task_per_batch_and_erases_nothing(w):
    r, d = job(w, 'select retention_propose_job(false, 3);')
    assert r.returncode == 0, r.stderr
    assert d['ok'] and d['proposed'] == 3 and d['more'] and d['account'] == 'privacy-retention'
    inst = d['bp_instance_id']
    # One process, one open review task for the role, ids and dates only: oldest first, no name anywhere in it.
    items = json.loads(w.val(f"select input -> 'items' from bp_instance where id = '{inst}'"))
    assert [i['id'] for i in items] == [pid(n) for n in sorted(OLD, reverse=True)[:3]]
    assert all(set(i) == {'kind', 'id', 'public_id', 'period_ended'} and i['kind'] == 'person' for i in items)
    t = json.loads(w.val(f"select to_jsonb(t) from bp_task t where bp_instance_id = '{inst}'"))
    assert t['status'] == 'open' and t['step_type'] == 'review' and t['assignee_role'] == 'privacy_officer' and t['assignee_person_id'] is None
    assert '3 records are past the retention period (3 leavers, 0 rejected candidates)' in t['summary']
    assert TOKEN not in json.dumps(t) and 'Demo Person' not in json.dumps(t)
    assert t['diff'] == items and [f['value'] for f in t['context']['figures']] == [3, 0]
    # The run's event names the account, never a person.
    ev = json.loads(w.val(f"select to_jsonb(e) from event_log e where id = {d['event_id']}"))
    assert ev['actor_service'] == 'privacy-retention' and ev['actor_person_id'] is None
    assert ev['payload']['proposed'] == 3 and ev['payload']['bp_instance_id'] == inst
    # Nothing is erased by the job.
    assert w.val("select count(*) from erasure_register") == '0' and found(w, TOKEN)
    # Both privacy officers see the task in their inbox; an HR partner does not.
    for n, see in ((PRIV, '1'), (PRIV2, '1'), (HRP, '0')):
        assert w.ok(n, f"select count(*) from inbox_my_tasks() where bp_instance_id = '{inst}';") == see, n
    # The next run proposes only who is not already waiting; then nothing is left.
    r, d2 = job(w, 'select retention_propose_job();')
    assert d2['proposed'] == 1 and not d2['more'] and d2['bp_instance_id'] != inst
    assert json.loads(w.val(f"select input -> 'items' from bp_instance where id = '{d2['bp_instance_id']}'"))[0]['id'] == pid(OLD[0])
    r, d3 = job(w, 'select retention_propose_job();')
    assert d3['proposed'] == 0 and d3['due'] == 0 and d3['bp_instance_id'] is None and batches(w) == 2
    # Never the recent leaver, the person still employed, or someone who never had an employment.
    listed = w.val("select string_agg(it ->> 'id', ',') from bp_instance b, jsonb_array_elements(b.input -> 'items') it where b.bp_type = 'retention_batch'")
    assert pid(RECENT) not in listed and pid(ACTIVE) not in listed


def test_nobody_but_a_privacy_officer_as_a_person_decides_a_batch(w):
    task = w.val("""select t.id from bp_task t join bp_instance b on b.id = t.bp_instance_id
                    where b.bp_type = 'retention_batch' and t.status = 'open' and jsonb_array_length(b.input -> 'items') = 1""")
    for n in (HRP, ADMIN):
        r = w.as_(n, f"select inbox_decide('{task}', 'approved', null);")
        assert r.returncode and 'no open task' in r.stderr
    r = w.session(pid(PRIV), f"select inbox_decide('{task}', 'approved', null);", agent='privacy-helper')
    assert r.returncode and 'agent session cannot decide' in r.stderr
    r, _ = job(w, f"update bp_task set status = 'approved', decision = 'approved' where id = '{task}';")
    assert r.returncode
    r = w.as_(PRIV, f"select inbox_decide('{task}', 'sent_back', null);")
    assert r.returncode
    assert w.val("select count(*) from erasure_register") == '0'


def test_an_approved_batch_shreds_the_seeded_leaver_and_logs_what_it_did(w):
    task = w.val("""select t.id from bp_task t join bp_instance b on b.id = t.bp_instance_id
                    where b.bp_type = 'retention_batch' and t.status = 'open' and jsonb_array_length(b.input -> 'items') = 1""")
    assert found(w, TOKEN)
    d = w.decide(PRIV, task)
    assert d['process_status'] == 'approved'
    # The planted value is nowhere in the database, and the chain verifies in full.
    assert found(w, TOKEN) == ''
    assert w.val(f"select preferred_name from person where id = '{pid(OLD[0])}'") == 'Erased person'
    r = verify(w.name)
    assert r.returncode == 0, r.stdout + r.stderr
    # The register names the officer who approved, and the batch's event says what went.
    assert w.val(f"select erased_by from erasure_register where kind = 'person' and subject_id = '{pid(OLD[0])}'") == pid(PRIV)
    ev = json.loads(w.val("""select to_jsonb(e) from event_log e where event_type = 'retention.batch_decided' order by id desc limit 1"""))
    assert ev['actor_person_id'] == pid(PRIV) and ev['reason_code'] == 'retention'
    assert ev['payload']['decision'] == 'approved' and ev['payload']['proposed'] == 1 and ev['payload']['skipped'] == []
    assert [x['id'] for x in ev['payload']['erased']] == [pid(OLD[0])]
    assert json.loads(w.val(f"""select payload from event_log where event_type = 'person.erased' and subject_id = '{pid(OLD[0])}'"""))['counts']['person'] == 1
    # Erased once: a later run does not propose them again.
    r, d = job(w, 'select retention_propose_job(true);')
    assert d['due'] == 0


def test_a_hold_that_appeared_since_the_proposal_is_skipped_and_the_rest_go(w):
    inst = w.val("select id from bp_instance where bp_type = 'retention_batch' and status = 'in_progress'")
    task = w.val(f"select id from bp_task where bp_instance_id = '{inst}' and status = 'open'")
    held, acted = OLD[1], OLD[2]
    # One leaver is rehired after the proposal (a live employment); the officer wrote a note about another.
    w.sql(f"update employment set status = 'active', termination_date = null where id = '{emp(held)}'")
    w.ok(PRIV, f"select core_append_event('note.hr', 'person', '{pid(acted)}', current_date, '{{}}', null, null, 'a note');")
    d = w.decide(PRIV, task)
    assert d['process_status'] == 'approved'
    ev = json.loads(w.val("select payload from event_log where event_type = 'retention.batch_decided' order by id desc limit 1"))
    assert [x['id'] for x in ev['erased']] == [pid(OLD[3])]
    skipped = {x['id']: x['why'] for x in ev['skipped']}
    assert 'live_employment' in skipped[pid(held)] and 'you acted in records about this person' in skipped[pid(acted)]
    assert w.val("select count(*) from erasure_register") == '2'
    assert verify(w.name).returncode == 0
    # The skipped leaver the officer acted on is proposed again, and another officer can approve it.
    r, d = job(w, 'select retention_propose_job();')
    assert d['proposed'] == 1
    assert w.decide(PRIV2, d['task_id'])['process_status'] == 'approved'
    assert w.val(f"select erased_by from erasure_register where subject_id = '{pid(acted)}'") == pid(PRIV2)


def test_a_denied_batch_erases_nothing_and_is_not_proposed_again_for_30_days(w):
    w.sql(f"update employment set status = 'terminated', termination_date = current_date - interval '6 years 1 month' where id = '{emp(OLD[1])}'")
    r, d = job(w, 'select retention_propose_job();')
    assert d['proposed'] == 1, d
    n = w.val("select count(*) from erasure_register")
    assert w.decide(PRIV2, d['task_id'], 'denied')['process_status'] == 'denied'
    assert w.val("select count(*) from erasure_register") == n
    ev = json.loads(w.val("select payload from event_log where event_type = 'retention.batch_decided' order by id desc limit 1"))
    assert ev['decision'] == 'denied' and ev['erased'] == [] and ev['skipped'] == []
    r, d = job(w, 'select retention_propose_job(true);')
    assert d['due'] == 0
    # After 30 days it comes back.
    w.sql("alter table bp_task disable trigger user; update bp_task set decided_at = now() - interval '31 days' "
          "where decision = 'denied' and step_key = 'privacy_review'; alter table bp_task enable trigger user;")
    r, d = job(w, 'select retention_propose_job(true);')
    assert d['due'] == 1


def test_a_rejected_candidate_past_the_period_is_proposed_and_erased(w):
    cand = 'Wqxretaincand'
    w.sql(f"""insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
              values ('{uid('position', 9013)}', 'POS-SEC011R', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                      'open', daterange('2020-01-01', null)) on conflict do nothing""")
    inst = w.event(HRP, 'hire', {'person': {'given': cand, 'family': 'Applicant', 'work_email': f'{cand.lower()}@demo.invalid'},
                                 'position_id': uid('position', 9013), 'hire_date': next_month().isoformat(),
                                 'worker_type': 'employee', 'reason': 'test',
                                 'pay': {'amount': 45111, 'currency': 'GBP', 'frequency': 'annual'}}, dry_run=False)['bp_instance_id']
    w.decide(18, w.task(inst, 'manager_approval'), 'denied')
    r, d = job(w, 'select retention_propose_job(true);')
    assert d['candidates'] == 0                       # inside the 6 months
    # The log cannot be backdated, so the period is shortened to 0 for the rest of the test (restored below).
    w.sql("create or replace function core_retention_candidate_months() returns int language sql immutable as $$ select 0 $$")
    try:
        r, d = job(w, 'select retention_propose_job();')
        assert d['candidates'] == 1 and d['proposed'] >= 1, d
        assert found(w, cand)
        w.decide(PRIV, d['task_id'])
        assert found(w, cand) == ''
        assert w.val(f"select kind from erasure_register where subject_id = '{inst}'") == 'candidate'
        assert verify(w.name).returncode == 0
    finally:
        w.sql("create or replace function core_retention_candidate_months() returns int language sql immutable as $$ select 6 $$")


def test_the_scheduler_script_prints_counts_only(w):
    r = script(w, '--dry-run')
    assert r.returncode == 0, r.stdout + r.stderr
    assert re.search(r'privacy-retention: \d+ past the retention period \(\d+ leavers, \d+ rejected candidates\), 0 proposed to a privacy officer \(dry run\)', r.stdout)
    assert not re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-', r.stdout) and 'P-000' not in r.stdout
    w.sql("update autonomy_command set tier = 'draft_only' where command_id = 'job/propose_retention'")
    r = script(w)
    assert r.returncode == 1 and 'retention_propose_job: job/propose_retention is not a rule completion' in r.stdout
    r = script(w, PGDATABASE='no_such_core_db')
    assert r.returncode == 1 and 'could not connect' in r.stdout
    assert w.job not in r.stdout + r.stderr and os.environ['PGHOST'] not in r.stdout + r.stderr
