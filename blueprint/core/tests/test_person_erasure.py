"""SEC-011 (migration 0067): erasure on the append-only, hash-chained log.

* Chain text version 2: new links hash a salted digest of the personal columns; version 1 links from before 0067
  still verify, and no version 1 link can follow a version 2 one.
* core_erase_plan / core_erase: a privacy officer, as a person, never an agent, never their own record, with a reason
  and the dry run's token; holds (a live employment, retention, an open process) refuse it.
* After erasing a leaver past retention and a rejected candidate, a planted value is nowhere in the database or in an
  export of the log, and the chain still verifies in full.
Seed as in test_pay_changes.py; person 5 is made a privacy officer here, 7 and 8 are HR partners, 18 manages team 18.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_person_erasure.py -q
"""
import gzip, json, os, shutil, subprocess, sys, tempfile, uuid
from datetime import date, timedelta
import pytest

from test_server_set_audit import CORE, run
from test_tamper_evident_log import run as run_env
from test_hire_and_change_job import Hr, pid, emp, uid, next_month

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
AUDIT = os.path.join(ROOT, 'security', 'audit')
PRIV, HRP, LEAVER, ACTIVE, RECENT = 5, 7, 46, 45, 47
TOKEN = 'Qzvxerasetoken'          # planted in the leaver's record
CAND = 'Wqxcandidatetoken'        # planted in the rejected candidate's hire
ONEWORD = 'Zqonewordtoken'        # a one-word reason, shaped like a code but free text
REASON = 'subject asked for erasure; retention period has ended'
TAG = uuid.uuid4().hex[:8]
AUD = f'sec011_aud_{TAG}'


@pytest.fixture(scope='module')
def w():
    name = f'core_sec011_{uuid.uuid4().hex[:10]}'
    login = f'sec011_login_{TAG}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        w.sql("update person set auth_user_id = gen_random_uuid()")
        w.sql(f"""
          create role {login} login; grant core_app to {login};
          create role {AUD} nologin; grant core_auditor, core_audit_verifier to {AUD};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, r.role, 'all' from assignment a join employment e on e.id = a.employment_id
          cross join (values ('{pid(7)}'::uuid, 'hr_partner'), ('{pid(8)}'::uuid, 'hr_partner'),
                             ('{pid(PRIV)}'::uuid, 'privacy_officer')) r (person, role)
          where e.person_id = r.person and upper_inf(a.recorded_during);
        """)
        # The leaver books leave and cancels it, with the token in both reasons, through the real commands.
        d = date.today() + timedelta(days=60)
        start = (d + timedelta(days=max(0, 7 - d.weekday()) if d.weekday() >= 5 else 0)).isoformat()   # a weekday
        req = json.loads(w.ok(LEAVER, f"select leave_submit('ANNUAL', '{start}', '{start}', 'hospital appointment {TOKEN}', "
                                      f"'{uuid.uuid4()}');"))['leave_request_id']
        w.ok(LEAVER, f"select leave_cancel('{req}', 'cancel {TOKEN} again', false);")
        # One-word reasons look like codes but are free text: a leave cancel and an HR partner's note about them.
        req = json.loads(w.ok(LEAVER, f"select leave_submit('ANNUAL', '{start}', '{start}', null, '{uuid.uuid4()}');"))['leave_request_id']
        w.ok(LEAVER, f"select leave_cancel('{req}', '{ONEWORD}', false);")
        w.ok(HRP, f"select core_append_event('note.hr', 'person', '{pid(LEAVER)}', current_date, '{{}}', null, '{ONEWORD}-note', null);")
        w.sql(f"""
          -- The leaver left over 7 years ago; another left last year. Both have personal details with the token.
          update employment set hire_date = current_date - interval '12 years', original_hire_date = current_date - interval '12 years'
           where id = '{emp(LEAVER)}';
          update employment set status = 'terminated', termination_date = current_date - interval '7 years 2 months'
           where id = '{emp(LEAVER)}';
          update employment set status = 'terminated', termination_date = current_date - interval '1 year'
           where id = '{emp(RECENT)}';
          update person set preferred_name = '{TOKEN} Leaver', legal_name = '{{"given": "{TOKEN}", "family": "Leaver"}}'
           where id = '{pid(LEAVER)}';
          insert into person_contact (person_id, personal_email, phone)
          values ('{pid(LEAVER)}', '{TOKEN.lower()}@home.example', '+44 7700 900046')
          on conflict (person_id) do update set personal_email = excluded.personal_email;
          -- A merit line from an old cycle (0063), with the token in its note.
          with c as (insert into merit_cycle (org_unit_id, effective_date, currency, opened_by, status)
                     select id, current_date - interval '8 years', 'GBP', '{pid(HRP)}', 'cancelled' from org_unit limit 1
                     returning id)
          insert into merit_line (cycle_id, employment_id, proposed_amount, note)
          select c.id, '{emp(LEAVER)}', 50001, '{TOKEN} merit note' from c;
          -- An offboarding checklist (0064) whose confirmed item carries a note about them.
          with ev as (select max(id) as id from event_log),
               c as (insert into checklist (employment_id, kind, anchor_date, event_id)
                     select '{emp(LEAVER)}', 'offboarding', current_date - interval '7 years 2 months', id from ev returning id)
          insert into checklist_item (checklist_id, item_key, label, owner_role, due_date, status, confirmed_by, confirmed_at,
                                      note, confirm_event_id)
          select c.id, 'equipment', 'Laptop returned', 'manager', current_date, 'done', '{pid(HRP)}', now(),
                 'laptop back, {TOKEN} was unwell', (select id from ev) from c;""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {AUD}', check=False)


def verify(db, *extra):
    """The verifier, signed in as a login holding core_auditor and core_audit_verifier."""
    env = {**os.environ, 'PGOPTIONS': f'-c role={AUD}'}
    args = extra if extra and extra[0] == '--export' else ('--db', db)
    return run_env(sys.executable, os.path.join(AUDIT, 'verify_chain.py'), *args, check=False, env=env)


def found(w, needle):
    """Every row of every table in every schema, as text, searched for a planted value (case-insensitive). Returns the
    tables that hold it, as 'schema.table:count ...', or '' when none does."""
    r = w.sql(f"""do $$ declare t text; n bigint; hits text := ''; begin
      for t in select format('%I.%I', c.relnamespace::regnamespace, c.relname) from pg_class c
                where c.relkind in ('r', 'p') and c.relnamespace not in ('pg_catalog'::regnamespace, 'information_schema'::regnamespace)
                  and c.relnamespace::regnamespace::text not like 'pg_toast%'
                  and c.relname not in ('audit_chain', 'audit_salt')   -- hashes and salts only; random hex can hold digits
               order by 1 loop
        execute format('select count(*) from %s x where x::text ilike %L', t, '%{needle}%') into n;
        if n > 0 then hits := hits || t || ':' || n || ' '; end if;
      end loop;
      raise notice 'HITS[%]', hits;
    end $$;""")
    return r.stderr.split('HITS[')[1].split(']')[0].strip()


def plan(w, n, kind, sid):
    return json.loads(w.ok(n, f"select core_erase_plan('{kind}', '{sid}');"))


def erase(w, n, kind, sid, token, reason=REASON):
    return w.as_(n, f"select core_erase('{kind}', '{sid}', '{reason}', '{token}');")


def test_new_links_are_version_2_with_a_salt_and_the_chain_verifies(w):
    # Events written by migrations before 0067 are version 1; every link from the first version 2 one on is version 2.
    assert w.val("""select count(*) from audit_chain where text_version = 1
                    and seq > (select min(seq) from audit_chain where text_version = 2)""") == '0'
    assert int(w.val("select count(*) from audit_chain where text_version = 2")) > 900
    assert w.val("""select count(*) from audit_chain c where c.text_version = 2 and not exists
                    (select 1 from audit_salt s where s.log = c.log and s.row_id = c.row_id)""") == '0'
    r = verify(w.name)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_salt_is_read_by_the_verifier_role_only(w):
    for role in ('core_app', 'core_service', 'core_auditor', 'core_audit_export'):
        assert w.val(f"select has_table_privilege('{role}', 'audit_salt', 'select')") == 'f', role
    assert w.val("select has_table_privilege('core_audit_verifier', 'audit_salt', 'select')") == 't'
    r = w.sql("delete from audit_salt where row_id = (select min(row_id) from audit_salt)", check=False)
    assert r.returncode and 'only by erasure' in r.stderr
    r = w.sql("insert into audit_chain (seq, log, row_id, text_version, prev_hash, row_hash) values "
              "(999999, 'event_log', -1, 1, decode(repeat('ab', 32), 'hex'), decode(repeat('cd', 32), 'hex'))", check=False)
    assert r.returncode


def test_only_a_privacy_officer_person_with_a_reason_and_the_token(w):
    r = w.as_(HRP, f"select core_erase_plan('person', '{pid(LEAVER)}');")
    assert r.returncode and 'privacy officer' in r.stderr
    r = w.session(pid(PRIV), f"select core_erase_plan('person', '{pid(LEAVER)}');", agent='claude-test-agent')
    assert r.returncode and 'agent' in r.stderr
    r = w.as_(PRIV, f"select core_erase_plan('person', '{pid(PRIV)}');")
    assert r.returncode and 'your own record' in r.stderr
    p = plan(w, PRIV, 'person', pid(LEAVER))
    assert p['erasable'] and p['holds'] == [] and p['counts']['events'] > 0
    r = erase(w, PRIV, 'person', pid(LEAVER), p['token'], reason='because')
    assert r.returncode and '10 to 500' in r.stderr
    r = erase(w, PRIV, 'person', pid(LEAVER), 'f' * 64)
    assert r.returncode and 'plan changed' in r.stderr
    r = w.as_(7, "select count(*) from erasure_register")
    assert w.last(r) == '0'          # nothing ran; an HR partner sees no register rows either


def test_holds_win_over_erasure(w):
    p = plan(w, PRIV, 'person', pid(ACTIVE))
    assert not p['erasable'] and 'live_employment' in {h['hold'] for h in p['holds']}
    p = plan(w, PRIV, 'person', pid(RECENT))
    assert not p['erasable'] and 'retention' in {h['hold'] for h in p['holds']}
    r = erase(w, PRIV, 'person', pid(RECENT), p['token'])
    assert r.returncode and 'held' in r.stderr and 'retention.csv' in r.stderr


def test_a_leaver_past_retention_is_erased_and_the_chain_still_verifies(w):
    assert found(w, TOKEN)                           # planted: person, history, contact
    assert 'event_log' in found(w, ONEWORD)
    assert w.val(f"select count(*) from event_log where reason_code ilike '%{ONEWORD}%'") == '0'   # moved to rationale
    # Another process's tasks: one refers to the leaver by id and names them; one only shares letters with a name.
    other = w.val(f"""insert into bp_instance (bp_type, bp_version, input, status) values ('change_job', 1, '{{}}', 'approved')
                       returning id""")
    w.sql(f"""insert into bp_task (bp_instance_id, step_key, step_type, status, summary, context) values
               ('{other}', 'check', 'todo', 'open', 'Check {TOKEN} pay before the Leaverage review with Leaver-Smith',
                '{{"label": "{TOKEN} Leaver", "figures": [{{"label": "Employment", "value": "{emp(LEAVER)}"}}], "result": "ok"}}'),
               ('{other}', 'note', 'todo', 'open', 'Leavers{TOKEN}x Leaverage review', null)""")
    events_before = int(w.val('select count(*) from event_log'))
    p = plan(w, PRIV, 'person', pid(LEAVER))
    out = json.loads(w.last(erase(w, PRIV, 'person', pid(LEAVER), p['token'])))
    assert out['counts'] == p['counts']
    assert found(w, ONEWORD) == '', found(w, ONEWORD)
    assert w.val(f"select summary || '|' || (context ->> 'label') from bp_task where step_key = 'check' and bp_instance_id = '{other}'") \
        == 'Check Erased person pay before the Leaverage review with Leaver-Smith|Erased person'
    assert w.val(f"select summary from bp_task where step_key = 'note' and bp_instance_id = '{other}'") == f'Leavers{TOKEN}x Leaverage review'
    w.sql(f"delete from bp_task where bp_instance_id = '{other}' and step_key = 'note'")
    assert found(w, TOKEN) == '', found(w, TOKEN)
    assert w.val(f"select preferred_name || '|' || legal_name::text || '|' || coalesce(work_email, '-') from person where id = '{pid(LEAVER)}'") \
        == 'Erased person|{}|-'
    for t in ('person_contact', 'person_contact_history', 'person_history'):
        assert w.val(f"select count(*) from {t} where person_id = '{pid(LEAVER)}'") == '0', t
    assert w.val(f"select count(*) from compensation where employment_id = '{emp(LEAVER)}'") == '0'
    # Job facts stay under an id that now names nobody.
    assert w.val(f"select count(*) from assignment where employment_id = '{emp(LEAVER)}'") != '0'
    erased = w.val(f"""select count(*) from event_log e join audit_erasure t on t.log = 'event_log' and t.row_id = e.id
                       where e.payload = '{{"erased": true}}'::jsonb and e.previous is null and e.rationale is null""")
    assert int(erased) == p['counts']['events']
    assert w.val("select count(*) from audit_salt s join audit_erasure t using (log, row_id)") == '0'
    reg = w.val(f"select kind || '|' || erased_by from erasure_register where subject_id = '{pid(LEAVER)}'")
    assert reg == f'person|{pid(PRIV)}'
    ev = w.val(f"select event_type || '|' || reason_code from event_log where subject_id = '{pid(LEAVER)}' and event_type = 'person.erased'")
    assert ev == 'person.erased|erasure'
    assert int(w.val('select count(*) from event_log')) > events_before   # erasure adds events, never removes them
    r = verify(w.name)
    assert r.returncode == 0, r.stdout + r.stderr
    # Once erased, a second erasure is held.
    assert 'already_erased' in {h['hold'] for h in plan(w, PRIV, 'person', pid(LEAVER))['holds']}


def test_a_rejected_candidate_is_erased_with_nothing_left(w):
    w.sql(f"""insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
              values ('{uid('position', 9011)}', 'POS-SEC011', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                      'open', daterange('2020-01-01', null)) on conflict do nothing""")
    inst = w.event(HRP, 'hire', {'person': {'given': CAND, 'family': 'Applicant', 'work_email': f'{CAND.lower()}@demo.invalid'},
                                 'position_id': uid('position', 9011), 'hire_date': next_month().isoformat(),
                                 'worker_type': 'employee', 'reason': 'test',
                                 'pay': {'amount': 45111, 'currency': 'GBP', 'frequency': 'annual'}}, dry_run=False)['bp_instance_id']
    p = plan(w, PRIV, 'candidate', inst)
    assert not p['erasable'] and {'not_rejected', 'open_process'} <= {h['hold'] for h in p['holds']}
    w.decide(18, w.task(inst, 'manager_approval'), 'denied')
    assert found(w, CAND)
    # A rejected candidate is kept for the scheduled period after the rejection (security/privacy/retention.csv).
    p = plan(w, PRIV, 'candidate', inst)
    assert not p['erasable'] and [h['hold'] for h in p['holds']] == ['retention'], p
    # The log cannot be backdated, so the period is shortened to 0 for the rest of the test (restored below).
    w.sql("create or replace function core_retention_candidate_months() returns int language sql immutable as $$ select 0 $$")
    # The manager who decided the hire cannot erase it, even as a privacy officer.
    w.sql(f"""insert into role_assignment (position_id, role_code, scope)
              select a.position_id, 'privacy_officer', 'all' from assignment a join employment e on e.id = a.employment_id
              where e.person_id = '{pid(18)}' and upper_inf(a.recorded_during)""")
    try:
        r = w.as_(18, f"select core_erase_plan('candidate', '{inst}');")
        assert r.returncode and 'decided or were asked to decide' in r.stderr, r.stderr
    finally:
        w.sql(f"""delete from role_assignment where role_code = 'privacy_officer' and position_id in
                  (select a.position_id from assignment a join employment e on e.id = a.employment_id
                   where e.person_id = '{pid(18)}')""")
    p = plan(w, PRIV, 'candidate', inst)
    assert p['erasable'], p
    # The reason is kept after the erasure, so it must not name the person.
    r = erase(w, PRIV, 'candidate', inst, p['token'], reason=f'asked by {CAND} by email')
    assert r.returncode and 'must not name the person' in r.stderr, r.stderr
    w.last(erase(w, PRIV, 'candidate', inst, p['token']))
    w.sql("create or replace function core_retention_candidate_months() returns int language sql immutable as $$ select 6 $$; "
          "alter function core_retention_candidate_months() set search_path = public, pg_temp")
    assert found(w, CAND) == '', found(w, CAND)
    assert found(w, '45111') == '', found(w, '45111')
    r = verify(w.name)
    assert r.returncode == 0, r.stdout + r.stderr
    # An export of the log carries no erased value, and verifies offline.
    out = tempfile.mkdtemp()
    try:
        run(sys.executable, os.path.join(AUDIT, 'export_log.py'), '--db', w.name, '--out', out, '--full')
        text = ''.join(gzip.open(os.path.join(out, f), 'rt').read() for f in sorted(os.listdir(out)) if f.endswith('.gz'))
        assert CAND not in text and TOKEN not in text
        r = verify(w.name, '--export', out)
        assert r.returncode == 0, r.stdout + r.stderr
    finally:
        shutil.rmtree(out)


def test_a_salt_removed_outside_erasure_breaks_the_chain(w):
    d = w.val("select max(row_id) from audit_salt where log = 'event_log'")
    r = forged(w, f"delete from audit_salt where log = 'event_log' and row_id = {d}")
    assert r.returncode == 1 and 'the salt is missing but the row was not erased' in r.stdout, r.stdout


def test_upgrade_keeps_version_1_links_and_the_boundary_holds():
    """A database built before 0067 keeps its version 1 links; after 0067 new links are version 2, the whole chain
    verifies, and a version 1 link after them is refused."""
    name = f'core_sec011u_{uuid.uuid4().hex[:10]}'
    tmp = tempfile.mkdtemp()
    try:
        old = os.path.join(tmp, 'core')
        shutil.copytree(CORE, old, ignore=shutil.ignore_patterns('tests', '__pycache__'))
        for f in os.listdir(os.path.join(old, 'migrations')):
            if f >= '0067':
                os.remove(os.path.join(old, 'migrations', f))
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
        run(os.path.join(old, 'migrate.sh'), '-d', name)
        run(os.path.join(old, 'seed.sh'), '-d', name)
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        q = lambda s: run('psql', '-X', '-q', '-A', '-t', '-d', name, '-c', s).stdout.strip()
        v1 = int(q('select count(*) from audit_chain where text_version = 1'))
        assert v1 > 0
        run('psql', '-X', '-q', '-d', name, '-c',
            "insert into event_log (event_type, subject_type, actor_service) values ('test.sec011', 'none', 'seed')")
        assert q('select text_version from audit_chain order by seq desc limit 1') == '2'
        assert int(q('select count(*) from audit_chain where text_version = 1')) == v1
        env = {**os.environ, 'PGOPTIONS': f'-c role={AUD}'}
        run('psql', '-X', '-q', '-d', 'postgres', '-c',
            f"do $$ begin if not exists (select 1 from pg_roles where rolname = '{AUD}') then create role {AUD} nologin; end if; end $$; "
            f"grant core_auditor, core_audit_verifier to {AUD}")
        r = run_env(sys.executable, os.path.join(AUDIT, 'verify_chain.py'), '--db', name, check=False, env=env)
        assert r.returncode == 0, r.stdout + r.stderr
        # A person with version 1 links cannot be erased until those links are re-anchored (held, never half-erased).
        holds = q(f"""select string_agg(h ->> 'hold', ',') from jsonb_array_elements((core_erase_scope('person', '{pid(LEAVER)}')).holds) h""")
        assert 'v1_history' in holds, holds
        r = run('psql', '-X', '-q', '-d', name, '-c',
                "insert into audit_chain (seq, log, row_id, text_version, prev_hash, row_hash) select max(seq) + 1, 'event_log', -5, 1, "
                "decode(repeat('ab', 32), 'hex'), decode(repeat('cd', 32), 'hex') from audit_chain", check=False)
        assert r.returncode and 'version 1 link cannot follow' in r.stderr
        # A tombstone on a version 1 link (which has no salted digest to stand in for its values) breaks the chain, so
        # an owner cannot pass off an edited version 1 row as erased.
        run('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-c', """begin; set local session_replication_role = replica;
            insert into audit_erasure select 'event_log', min(row_id), 1 from audit_chain where log = 'event_log' and text_version = 1;
            update event_log set payload = '{"edited": true}' where id = (select min(row_id) from audit_erasure); commit;""")
        r = run_env(sys.executable, os.path.join(AUDIT, 'verify_chain.py'), '--db', name, check=False, env=env)
        assert r.returncode == 1 and 'version 1 row carries a tombstone' in r.stdout, r.stdout + r.stderr
    finally:
        shutil.rmtree(tmp)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def test_a_rehire_is_erased_as_the_person_not_as_a_candidate(w):
    inst = w.event(HRP, 'hire', {'person': {'person_id': pid(RECENT)}, 'position_id': uid('position', 9011),
                                 'hire_date': next_month().isoformat(), 'worker_type': 'employee', 'reason': 'test',
                                 'pay': {'amount': 40000, 'currency': 'GBP', 'frequency': 'annual'}}, dry_run=False)['bp_instance_id']
    w.decide(18, w.task(inst, 'manager_approval'), 'denied')
    r = w.as_(PRIV, f"select core_erase_plan('candidate', '{inst}');")
    assert r.returncode and 'erase the person instead' in r.stderr, r.stderr


def forged(w, sql, triggers_off=True):
    """Runs sql as the owner on a copy of the test database, with triggers off unless asked (a forger with the owner's
    rights), and returns the verifier's result on the copy."""
    name = f'{w.name}_f{uuid.uuid4().hex[:6]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name} template {w.name}')
    try:
        run('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-c',
            f"begin; {'set local session_replication_role = replica;' if triggers_off else ''} {sql}; commit;")
        return verify(name)
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def v2_row(w, person):
    return w.val(f"""select e.id from event_log e join audit_chain c on c.log = 'event_log' and c.row_id = e.id
                     where c.text_version = 2 and e.subject_id = '{pid(person)}'
                       and not exists (select 1 from audit_erasure t where t.log = 'event_log' and t.row_id = e.id)
                     order by e.id limit 1""")


def blank(row):
    return (f"update event_log set payload = '{{\"erased\": true}}', previous = null, rationale = null where id = {row}; "
            f"delete from audit_salt where log = 'event_log' and row_id = {row}")


def test_a_forged_register_row_with_no_erasure_event_breaks_the_chain(w):
    row = v2_row(w, RECENT)
    other = w.val("select min(id) from event_log where event_type not in ('person.erased', 'candidate.erased')")
    r = forged(w, f"""insert into erasure_register (kind, subject_id, erased_by, event_id, counts)
                       values ('person', '{pid(RECENT)}', '{pid(PRIV)}', {other}, '{{}}');
                      insert into audit_erasure select 'event_log', {row}, max(id) from erasure_register; {blank(row)}""")
    assert r.returncode == 1 and 'no chained erasure event' in r.stdout, r.stdout + r.stderr


def test_a_tombstone_naming_another_subjects_erasure_breaks_the_chain(w):
    row = v2_row(w, RECENT)
    reg = w.val(f"select id from erasure_register where subject_id = '{pid(LEAVER)}'")
    r = forged(w, f"insert into audit_erasure values ('event_log', {row}, {reg}); {blank(row)}")
    assert r.returncode == 1 and 'does not list it' in r.stdout, r.stdout + r.stderr
    # A register row moved to another subject than its event's breaks it too.
    r = forged(w, f"update erasure_register set subject_id = '{pid(RECENT)}' where id = {reg}")
    assert r.returncode == 1 and ('another subject' in r.stdout or 'names another person' in r.stdout), r.stdout + r.stderr


def test_an_owner_written_erasure_of_rows_outside_its_scope_breaks_the_chain(w):
    """The owner can open the guards (the marker) and write a chained erasure event, with every trigger on. An event
    for one person that lists another person's row, or one with no officer, does not pass the verifier."""
    row = v2_row(w, ACTIVE)
    def forge(actor, scope=(RECENT,), officer=PRIV):
        return f"""insert into erasure_marker values (pg_current_xact_id());
          with ev as (insert into event_log (event_type, subject_type, subject_id, effective_date, payload, reason_code,
                                             actor_person_id, actor_service)
                      values ('person.erased', 'person', '{pid(RECENT)}', current_date,
                              jsonb_build_object('counts', '{{}}'::jsonb, 'erased', jsonb_build_object(
                                'event_log', jsonb_build_array({row}), 'sod_audit', '[]'::jsonb,
                                'subjects', jsonb_build_array({', '.join(f"'{pid(n)}'" for n in scope)}))),
                              'erasure', {actor}, {'null' if actor != 'null' else "'seed'"}) returning id),
               reg as (insert into erasure_register (kind, subject_id, erased_by, event_id, counts)
                       select 'person', '{pid(RECENT)}', '{pid(officer)}', id, '{{}}' from ev returning id)
          insert into audit_erasure select 'event_log', {row}, id from reg;
          update event_log set payload = '{{"erased": true}}', previous = null, rationale = null where id = {row};
          delete from audit_salt where log = 'event_log' and row_id = {row};
          delete from erasure_marker"""
    r = forged(w, forge(f"'{pid(PRIV)}'"), triggers_off=False)
    assert r.returncode == 1 and "not about anyone in its erasure's scope" in r.stdout, r.stdout + r.stderr
    r = forged(w, forge('null'), triggers_off=False)
    assert r.returncode == 1 and 'core_erase did not write' in r.stdout, r.stdout + r.stderr
    # In the officer's name with the other person in its scope: the live check against the database catches it.
    r = forged(w, forge(f"'{pid(PRIV)}'", scope=(RECENT, ACTIVE)), triggers_off=False)
    assert r.returncode == 1 and 'its scope names another person' in r.stdout, r.stdout + r.stderr
    # In the name of someone who is not a privacy officer.
    r = forged(w, forge(f"'{pid(HRP)}'", scope=(RECENT, ACTIVE), officer=HRP), triggers_off=False)
    assert r.returncode == 1 and 'did not hold privacy_officer' in r.stdout, r.stdout + r.stderr
