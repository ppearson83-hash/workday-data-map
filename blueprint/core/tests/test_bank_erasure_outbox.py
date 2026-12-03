"""SEC-046 and SEC-047 (migration 0043): the HR bank path's hold, the payroll notice, events for expired and locked
requests, bank history erasure, the decision hook dispatcher's call-time check and session outbox rows tied to events.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_bank_erasure_outbox.py -q
"""
import json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import pid
from test_self_service import T, IBAN

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
ME, OTHER, ERASED, HRA, PRIV = 42, 43, 44, 2, 5
AGENT = 'claude-test-agent'
URGENT = 'payroll error: the person was paid into a closed account'


@pytest.fixture(scope='module')
def t():
    name = f'core_sec046_{uuid.uuid4().hex[:10]}'
    login = f'sec046_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        t = T(name, login)
        t.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into person_contact (person_id, personal_email, phone)
          select id, 'p' || right(public_id, 3) || '@home.example', '+44 7700 900' || right(public_id, 3) from person
          on conflict (person_id) do update set personal_email = excluded.personal_email, phone = excluded.phone;
          insert into person_bank_account (person_id, iban, valid_during)
          select id, 'GB00OLD' || right(public_id, 4), daterange(date '2020-01-01', null) from person
          where id in ('{pid(ME)}', '{pid(OTHER)}');
          -- A person with an account that ended in the past and a current one.
          insert into person_bank_account (person_id, iban, sort_code, valid_during)
          values ('{pid(ERASED)}', 'GB00ERASEME0001', '20-00-00', daterange(date '2020-01-01', date '2024-01-01')),
                 ('{pid(ERASED)}', 'GB00KEEPME00001', '20-00-01', daterange(date '2024-01-01', null));
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, r.role, 'all' from assignment a join employment e on e.id = a.employment_id
          cross join (values ('{pid(HRA)}'::uuid, 'hr_admin'), ('{pid(PRIV)}'::uuid, 'privacy_officer')) r (person, role)
          where e.person_id = r.person and upper_inf(a.recorded_during);""")
        yield t
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def last(r):
    assert r.returncode == 0, r.stderr
    return r.stdout.strip().splitlines()[-1]


def test_the_hr_path_holds_5_days_unless_urgent_and_never_into_an_exported_period(t):
    r = t.as_(HRA, f"select person_set_bank_account('{pid(OTHER)}', '{IBAN}', null, null, current_date + 2);")
    assert r.returncode and '5 days from today' in r.stderr and 'urgent reason' in r.stderr
    r = t.as_(HRA, f"select person_set_bank_account('{pid(OTHER)}', '{IBAN}', null, null, current_date + 2, 'too short');")
    assert r.returncode and '10 to 500' in r.stderr
    # An exported period is never reached, urgent or not (rolled back: payroll_export only grows).
    auth = t.val(f"select auth_user_id from person where id = '{pid(HRA)}'")
    r = t.sql(f"""begin; insert into payroll_export (period) values (daterange(date_trunc('month', current_date + 400)::date,
                    (date_trunc('month', current_date + 400) + interval '1 month')::date));
          set local role {t.login}; set local request.jwt.claims = '{json.dumps({'sub': auth})}';
          select person_set_bank_account('{pid(OTHER)}', '{IBAN}', null, null, current_date + 60, '{URGENT}'); rollback;""", check=False)
    assert r.returncode and 'already sent to payroll' in r.stderr
    ev = last(t.as_(HRA, f"select person_set_bank_account('{pid(OTHER)}', '{IBAN}', null, null, current_date + 2, '{URGENT}');"))
    got = t.val(f"""select reason_code || '|' || rationale || '|' || (payload ->> 'detail_event_id') || '|' || actor_person_id
                    from event_log where event_type = 'person.bank_change_urgent' and subject_id = '{pid(OTHER)}'""")
    assert got == f'urgent|{URGENT}|{ev}|{pid(HRA)}'
    # Five days or more needs no reason.
    assert t.as_(HRA, f"select person_set_bank_account('{pid(45)}', 'GB00HRLATER', null, null, current_date + 90);").returncode == 0


def test_payroll_is_told_with_masked_accounts_only(t):
    rows = json.loads(t.val(f"""select json_agg(payload order by id) from outbox
                                where topic = 'payroll.bank_change' and subject_id = '{pid(OTHER)}'"""))
    assert len(rows) == 1
    p = rows[0]
    assert set(p) >= {'person_id', 'effective_from', 'first_pay_period', 'old_account', 'new_account', 'event_id', 'lands_in_open_period'}
    assert p['lands_in_open_period'] is True and p['person_id'] == pid(OTHER)
    text = json.dumps(p)
    assert IBAN not in text and 'GB00OLD0043' not in text and IBAN[-4:] in p['new_account']
    # The row belongs to the applied change's event.
    assert t.val(f"select event_type from event_log where id = {p['event_id']}") == 'person.detail.changed'


def test_expired_and_locked_requests_write_events(t):
    req = json.loads(last(t.request(ME, frm=40, auth_age=5)))['request_id']
    t.sql(f"update bank_change_request set expires_at = now() - interval '1 minute' where id = '{req}'")
    out = t.js(ME, f"select me_bank_change_confirm('{req}', '000000');")
    assert out['status'] == 'expired'
    assert t.val(f"""select payload ->> 'why' from event_log where event_type = 'person.bank_change_expired'
                     and payload ->> 'request_id' = '{req}' and actor_person_id = '{pid(ME)}'""") == 'the code ran out'
    req = json.loads(last(t.request(ME, frm=41, auth_age=5)))['request_id']
    for _ in range(5):
        out = t.js(ME, f"select me_bank_change_confirm('{req}', 'wrong!');")
    assert out['status'] == 'locked'
    assert t.val(f"""select payload ->> 'wrong_codes' from event_log where event_type = 'person.bank_change_locked'
                     and payload ->> 'request_id' = '{req}'""") == '5'


def test_erasure_is_for_a_privacy_officer_person_with_a_reason(t):
    ok = f"select core_bank_erase('{pid(ERASED)}', current_date, 'retention period ended for this record');"
    r = t.as_(HRA, ok)
    assert r.returncode and 'privacy officer' in r.stderr
    r = t.as_(PRIV, ok, agent=AGENT)
    assert r.returncode and 'agent' in r.stderr
    r = t.as_(PRIV, f"select core_bank_erase('{pid(PRIV)}', current_date, 'retention period ended for this record');")
    assert r.returncode and 'your own record' in r.stderr
    r = t.as_(PRIV, f"select core_bank_erase('{pid(ERASED)}', current_date, 'because');")
    assert r.returncode and 'reason' in r.stderr
    r = t.as_(PRIV, f"select core_bank_erase('{pid(ERASED)}', current_date + 1, 'retention period ended for this record');")
    assert r.returncode and 'up to today' in r.stderr
    assert t.val(f"select count(*) from person_bank_account_history where iban = 'GB00ERASEME0001'") != '0'


def test_erasure_removes_numbers_of_ended_accounts_and_keeps_who_and_when(t):
    hist_before = t.val(f"select count(*) from person_bank_account_history where person_id = '{pid(ERASED)}'")
    out = t.js(PRIV, f"select core_bank_erase('{pid(ERASED)}', current_date, 'retention period ended for this record');")
    assert out['accounts_removed'] == 1 and out['history_versions'] >= 1
    # The ended account is gone from the live table and from every history version; the current one is untouched.
    assert t.val(f"select string_agg(iban, ',') from person_bank_account where person_id = '{pid(ERASED)}'") == 'GB00KEEPME00001'
    assert t.val("select count(*) from person_bank_account_history where iban like 'GB00ERASEME%' or sort_code = '20-00-00'") == '0'
    assert t.val(f"""select count(*) from person_bank_account_history where person_id = '{pid(ERASED)}'
                     and iban = 'GB00KEEPME00001'""") != '0'
    # Who and when stay: every version still has its event and time; the removal is an event of its own.
    assert int(t.val(f"select count(*) from person_bank_account_history where person_id = '{pid(ERASED)}'")) == int(hist_before) + 1
    assert t.val(f"""select count(*) from person_bank_account_history where person_id = '{pid(ERASED)}'
                     and (event_id is null or recorded_at is null)""") == '0'
    e = json.loads(t.val(f"""select row_to_json(x) from (select actor_person_id, reason_code, rationale, payload from event_log
                             where id = {out['event_id']}) x"""))
    assert e['actor_person_id'] == pid(PRIV) and e['reason_code'] == 'erasure' and e['payload']['accounts_removed'] == 1
    assert 'GB00' not in json.dumps(e)


def test_erasure_clears_closed_requests_and_sent_codes(t):
    t.sql(f"""update bank_change_request set created_at = created_at - interval '10 days' where person_id = '{pid(ME)}';
              update outbox set processed_at = now(), created_at = created_at - interval '10 days'
              where topic = 'notify.bank_change.code' and subject_id = '{pid(ME)}';""")
    out = t.js(PRIV, f"select core_bank_erase('{pid(ME)}', current_date, 'retention period ended for this record');")
    assert out['change_requests'] >= 2 and out['sent_codes'] >= 2
    assert t.val(f"""select count(*) from bank_change_request where person_id = '{pid(ME)}'
                     and (iban is not null or account_no is not null)""") == '0'
    assert t.val(f"""select count(*) from bank_change_request where person_id = '{pid(ME)}'
                     and (requested_event_id is null or created_at is null)""") == '0'
    assert t.val(f"""select count(*) from outbox where topic = 'notify.bank_change.code' and subject_id = '{pid(ME)}'
                     and (payload ? 'code' or payload ? 'text')""") == '0'
    # ME's current account keeps its number.
    assert t.val(f"select string_agg(iban, ',') from person_bank_account where person_id = '{pid(ME)}'") == 'GB00OLD0042'


def test_history_stays_append_only_for_everyone_else(t):
    # core_app cannot update history, even with the erasure flag set for its own transaction.
    r = t.as_(PRIV, """select set_config('core.bank_erasing', txid_current()::text, true);
                       update person_bank_account_history set iban = null;""")
    assert r.returncode and ('permission denied' in r.stderr or 'append-only' in r.stderr)
    # A role granted UPDATE that is not the owner meets the trigger, flag or not; deletes are refused for all.
    role = f'sec046_hist_{uuid.uuid4().hex[:6]}'
    r = t.sql(f"""begin; create role {role}; grant usage on schema {t.val('select current_schema()')} to {role};
          grant select, update, delete on person_bank_account_history to {role};
          create policy sec046_probe on person_bank_account_history to {role} using (true);
          set local role {role}; select set_config('core.bank_erasing', txid_current()::text, true);
          update person_bank_account_history set iban = null, sort_code = null, account_no = null; rollback;""", check=False)
    assert r.returncode and 'append-only' in r.stderr
    r = t.sql(f"begin; delete from person_bank_account_history; rollback;", check=False)
    assert r.returncode and 'append-only' in r.stderr


def test_the_dispatcher_refuses_a_handler_changed_since_registration(t):
    role = f'sec047_other_{uuid.uuid4().hex[:6]}'
    t.sql(f"""create table sec047_calls (task uuid);
      create function sec047_hook(p uuid) returns void language sql security definer as 'insert into sec047_calls values (p)';
      create role {role};
      insert into bp_decision_hook (bp_type, step_key, handler, purpose)
      values ('leave_request', 'sec047_step', 'sec047_hook(uuid)', 'SEC-047 test hook');""")

    def decide():
        task = t.val("""with i as (insert into bp_instance (bp_type, bp_version, input) values ('leave_request', 1, '{}') returning id)
          insert into bp_task (bp_instance_id, step_key, step_type) select id, 'sec047_step', 'approval' from i returning id""")
        return t.sql(f"update bp_task set status = 'approved', decided_by = '{pid(HRA)}', decided_at = now() where id = '{task}';", check=False)

    assert decide().returncode == 0 and t.val('select count(*) from sec047_calls') == '1'
    t.sql(f'alter function sec047_hook(uuid) owner to {role}')
    r = decide()
    assert r.returncode and 'no longer' in r.stderr and t.val('select count(*) from sec047_calls') == '1'
    t.sql('alter function sec047_hook(uuid) owner to current_user; alter function sec047_hook(uuid) security invoker')
    r = decide()
    assert r.returncode and 'no longer' in r.stderr
    # Registering a handler another role owns is refused up front.
    t.sql(f"""alter function sec047_hook(uuid) security definer;
      create function sec047_hook2(p uuid) returns void language sql security definer as 'select null::uuid = p';
      alter function sec047_hook2(uuid) owner to {role};""")
    r = t.sql("""insert into bp_decision_hook (bp_type, step_key, handler, purpose)
                 values ('leave_request', 'sec047_step2', 'sec047_hook2(uuid)', 'SEC-047 test hook');""", check=False)
    assert r.returncode and "hook table's owner" in r.stderr
    t.sql(f"""delete from bp_decision_hook where step_key = 'sec047_step'; drop function sec047_hook(uuid);
      drop function sec047_hook2(uuid); drop table sec047_calls; drop role {role};""")


def test_a_session_cannot_forge_outbox_rows(t):
    r = t.as_(ME, f"insert into outbox (topic, subject_id, payload) values ('customer_invoice.approved', '{pid(ME)}', '{{\"total\": 999999}}');")
    assert r.returncode and 'event_id is missing' in r.stderr
    mine = f"select set_config('t.ev', core_append_event('note.added', 'person', '{pid(ME)}', current_date, '{{\"n\": 1}}')::text, true);"
    for topic, subject, payload in (('customer_invoice.approved', pid(ME), '{}'),            # another type
                                    ('note.added', pid(OTHER), '{}'),                         # another subject
                                    ('note.added', pid(ME), '{"n": 2}')):                     # a payload the event did not say
        r = t.as_(ME, mine + f"""insert into outbox (topic, event_id, subject_id, payload)
                                 values ('{topic}', current_setting('t.ev')::bigint, '{subject}', '{payload}');""")
        assert r.returncode and ('must match event' in r.stderr or 'not by a session' in r.stderr), (topic, subject, payload)
    # Someone else's event is refused (0012's stamp).
    other = last(t.as_(OTHER, f"select core_append_event('note.added', 'person', '{pid(OTHER)}');"))
    r = t.as_(ME, f"insert into outbox (topic, event_id) values ('note.added', {other});")
    assert r.returncode and 'not written by you' in r.stderr
    # The matching row goes in, as does one with the event's own payload, and the owner's functions still queue theirs.
    r = t.as_(ME, mine + f"""insert into outbox (topic, event_id, subject_id, payload)
                             values ('note.added', current_setting('t.ev')::bigint, '{pid(ME)}', '{{"n": 1}}');""")
    assert r.returncode == 0, r.stderr
    assert t.val(f"select count(*) from outbox where topic like 'notify.bank_change.%' and subject_id = '{pid(ME)}'") != '0'


def test_a_session_writes_only_note_events_itself(t):
    # Platform's probe: employee 42 wrote a payroll.bank_change event about 43 and queued it. Refused at the event.
    for typ in ('payroll.bank_change', 'customer_invoice.approved', 'person.bank_change_urgent', 'fin.journal.posted'):
        r = t.as_(ME, f"""select core_append_event('{typ}', 'person', '{pid(OTHER)}', current_date, '{{"new_account": "GB** ATTACKER"}}');""")
        assert r.returncode and 'not by a session' in r.stderr, (typ, r.stderr)
    # A DO block is the session too.
    r = t.as_(ME, f"""do $$ begin perform core_append_event('payroll.bank_change', 'person', '{pid(OTHER)}'); end $$;""")
    assert r.returncode and 'not by a session' in r.stderr
    assert t.val("select count(*) from event_log where event_type in ('payroll.bank_change', 'customer_invoice.approved')") == '0'
    # Notes still go in, and the core's own functions still write their types in a session (see the tests above).
    assert t.as_(ME, f"select core_append_event('note.added', 'person', '{pid(ME)}');").returncode == 0
    # An owned topic is refused at the outbox too, whatever event it names.
    r = t.as_(ME, f"""select set_config('t.ev', core_append_event('note.added', 'person', '{pid(ME)}')::text, true);
          insert into outbox (topic, event_id, subject_id) values ('payroll.bank_change', current_setting('t.ev')::bigint, '{pid(ME)}');""")
    assert r.returncode and 'not by a session' in r.stderr


def test_one_session_row_per_event_with_the_event_subject(t):
    mine = f"select set_config('t.ev', core_append_event('note.added', 'person', '{pid(ME)}')::text, true);"
    r = t.as_(ME, mine + "insert into outbox (topic, event_id) values ('note.added', current_setting('t.ev')::bigint);")
    assert r.returncode and 'must match event' in r.stderr                  # the event has a subject: the row names it
    r = t.as_(ME, mine + f"""insert into outbox (topic, event_id, subject_id) values ('note.added', current_setting('t.ev')::bigint, '{pid(ME)}');
          insert into outbox (topic, event_id, subject_id) values ('note.added', current_setting('t.ev')::bigint, '{pid(ME)}');""")
    assert r.returncode and 'already has its note.added message' in r.stderr
    ev = last(t.as_(ME, mine + f"""insert into outbox (topic, event_id, subject_id) values ('note.added', current_setting('t.ev')::bigint, '{pid(ME)}');
          select current_setting('t.ev');"""))
    r = t.as_(ME, f"insert into outbox (topic, event_id, subject_id) values ('note.added', {ev}, '{pid(ME)}');")
    assert r.returncode and 'already has its' in r.stderr                   # later, in another transaction, too
    assert t.val(f"select count(*) from outbox where event_id = {ev}") == '1'


def test_erasure_keeps_the_request_behind_a_live_account(t):
    n = 46
    t.sql(f"""insert into person_bank_account (person_id, iban, valid_during)
              values ('{pid(n)}', 'GB00OLD0046', daterange(date '2020-01-01', null));""")
    req = json.loads(last(t.request(n, frm=30, auth_age=5)))['request_id']
    code = t.val(f"select payload ->> 'code' from outbox where topic = 'notify.bank_change.code' and subject_id = '{pid(n)}' order by id desc limit 1")
    assert t.js(n, f"select me_bank_change_confirm('{req}', '{code}');")['status'] == 'confirmed'
    t.sql(f"update bank_change_request set created_at = created_at - interval '10 days' where person_id = '{pid(n)}'")
    out = t.js(PRIV, f"select core_bank_erase('{pid(n)}', current_date, 'retention period ended for this record');")
    assert out['change_requests'] == 0
    assert t.val(f"select iban from bank_change_request where id = '{req}'") == IBAN


def test_the_caller_cannot_be_forged(t):
    """SEC-047 re-review: who calls is the role the call runs as, never text the session controls."""
    probes = (
        # A newline in a string literal (or a comment) once forged a caller line in the call stack.
        """do $$ begin perform core_append_event('payroll.bank_change', 'person', core_person_id(), current_date, '{}', null, null,
             E'\\nPL/pgSQL function core_bank_apply(uuid,text,text,text,date,text) line 1 at x'); end $$;""",
        """do $$ begin execute 'select core_append_event(''payroll.bank_change'', ''person'', core_person_id()) /*
PL/pgSQL function core_bank_apply(uuid,text,text,text,date,text) line 1 at x */'; end $$;""",
        # A function the session makes, in pg_temp, in SQL or PL/pgSQL, even SECURITY DEFINER: it runs as the session.
        """create function pg_temp.approver_holder() returns bigint language sql as
             $f$ select core_append_event('payroll.bank_change', 'person', core_person_id()) $f$;
           select pg_temp.approver_holder();""",
        """create function pg_temp.approver_holder2() returns bigint language plpgsql security definer as
             $f$ begin return core_append_event('customer_invoice.approved', 'person', core_person_id()); end $f$;
           select pg_temp.approver_holder2();""",
    )
    for q in probes:
        r = t.as_(ME, q)
        assert r.returncode and 'not by a session' in r.stderr, (q, r.stderr)
    # The owner variant is not the session's to call.
    r = t.as_(ME, "select core_append_event_owner('payroll.bank_change', 'person', core_person_id());")
    assert r.returncode and 'permission denied' in r.stderr
    assert t.val("select count(*) from event_log where event_type in ('payroll.bank_change', 'customer_invoice.approved')") == '0'
    # The claim table: no reading, and no claim on someone else's event.
    other = last(t.as_(OTHER, f"select core_append_event('note.added', 'person', '{pid(OTHER)}');"))
    r = t.as_(ME, f"insert into outbox_session_claim (event_id, topic) values ({other}, 'note.added');")
    assert r.returncode and 'row-level security' in r.stderr
    r = t.as_(ME, "select count(*) from outbox_session_claim;")
    assert r.returncode and 'permission denied' in r.stderr
    # The core's own functions still write their types in a session (person.bank_change_* above), and so does the
    # owner's connection.
    assert t.val("select has_function_privilege('core_app', 'core_append_event_owner(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid)', 'execute')") == 'f'
