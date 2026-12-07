"""HR-011 (migration 0042): the employee's own page, self-service contact and name changes, and the guarded bank change
(fresh sign-in, a code on a second channel, notices to recent contacts, the first pay period stated).
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_self_service.py -q
"""
import datetime, json, os, time, uuid
import pytest

from test_server_set_audit import CORE, W, run
from test_hire_and_change_job import pid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()
ME, OTHER, HRA = 42, 43, 2
AGENT = 'claude-test-agent'
IBAN = 'GB33BUKB20201555555555'


class T(W):
    def as_(self, n, q, agent=None, auth_age=None):
        """Run q as person n; auth_age (seconds) puts a sign-in that long ago in the token."""
        auth = self.val(f"select auth_user_id from person where id = '{pid(n)}'")
        claims = {'sub': auth, **({'via_agent': agent} if agent else {}),
                  **({'auth_time': int(time.time()) - auth_age} if auth_age is not None else {})}
        return self.sql(f"""begin; set local role {self.login}; set local request.jwt.claims = '{json.dumps(claims)}';
{q}
commit;""", check=False)

    def js(self, n, q, **kw):
        r = self.as_(n, q, **kw)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout.strip().splitlines()[-1])

    def request(self, n, frm=7, iban=IBAN, **kw):
        return self.as_(n, f"select me_bank_change('{iban}', null, null, current_date + {frm}, false);", **kw)


@pytest.fixture(scope='module')
def t():
    name = f'core_hr011_{uuid.uuid4().hex[:10]}'
    login = f'hr011_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        t = T(name, login)
        # Contact details as a load brings them (no person behind the events), so both channels count as unchanged.
        t.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into person_contact (person_id, personal_email, phone)
          select id, 'p' || right(public_id, 3) || '@home.example', '+44 7700 900' || right(public_id, 3) from person
          on conflict (person_id) do update set personal_email = excluded.personal_email, phone = excluded.phone;
          insert into person_bank_account (person_id, iban, valid_during)
          select id, 'GB00OLD' || right(public_id, 4), daterange(date '2020-01-01', null) from person
          where id in ('{pid(ME)}', '{pid(OTHER)}');
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_admin', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(HRA)}' and upper_inf(a.recorded_during);""")
        yield t
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def test_the_page_shows_my_own_record_and_another_id_returns_nothing(t):
    o = t.js(ME, 'select me_overview();')
    assert o['person_id'] == pid(ME) and o['jobs'] and o['jobs'][0]['job_title']
    assert o['contact']['personal_email'] == 'p042@home.example'
    assert o['pay_account']['account'].endswith(o['pay_account']['account'][-4:]) and 'GB00' not in o['pay_account']['account']
    assert {b['plan'] for b in o['time_off']} >= {'ANNUAL'}
    r = t.as_(ME, f"select me_overview('{pid(OTHER)}') is null;")
    assert r.stdout.strip().splitlines()[-1] == 't'
    r = t.as_(ME, f"select me_overview('{pid(ME)}') ->> 'person_id';")
    assert r.stdout.strip().splitlines()[-1] == pid(ME)
    # Nobody signed in: nothing.
    r = t.sql(f"begin; set local role {t.login}; select me_overview() is null; commit;")
    assert r.stdout.split() == ['t']


def test_open_requests_name_who_each_is_waiting_on(t):
    # A leave request: it waits on the requester's manager, by name. Monday and Tuesday on or after day 40,
    # so the dates always cover working days whatever today is.
    d = "(current_date + 40 + (8 - extract(isodow from current_date + 40)::int) % 7)"
    r = t.as_(ME, f"select leave_submit('ANNUAL', {d}, {d} + 1, 'trip', 'hr011-open-request');")
    assert r.returncode == 0, r.stderr
    o = t.js(ME, 'select me_overview();')
    req = [x for x in o['open_requests'] if 'leave' in x['process']]
    assert req and req[0]['waiting_on'] == o['jobs'][0]['manager'] and req[0]['waiting_on']


def test_a_contact_change_previews_a_diff_and_writes_one_event_as_me(t):
    p = t.js(ME, "select me_change_contact(null, null, '+44 7700 111222');")
    assert p['dry_run'] and p['changes'] == [{'field': 'phone', 'before': '+44 7700 900042', 'after': '+44 7700 111222'}]
    assert t.val(f"select phone from person_contact where person_id = '{pid(ME)}'") == '+44 7700 900042'
    # Saving needs a fresh sign-in: the phone and email receive bank codes.
    r = t.as_(ME, "select me_change_contact(null, null, '+44 7700 111222', false);")
    assert r.returncode and 'sign in again' in r.stderr
    before = int(t.val("select count(*) from event_log"))
    out = t.js(ME, "select me_change_contact(null, null, '+44 7700 111222', false);", auth_age=30)
    assert int(t.val("select count(*) from event_log")) == before + 1
    # The old phone is told (a swap made with someone else's session reaches the real person); the new one is not.
    assert t.val(f"""select string_agg(payload ->> 'to', ',') from outbox where topic = 'notify.contact_change.notice'
                     and payload ->> 'event_id' = '{out['event_id']}'""") == '+44 7700 900042'
    assert t.val(f"select subject_type || '|' || actor_person_id || '|' || coalesce(via_agent, '-') from event_log where id = {out['event_id']}") \
        == f'person_detail|{pid(ME)}|-'
    assert t.val(f"select count(*) from person_contact_history where person_id = '{pid(ME)}'") != '0'
    # An agent previews only; bad values are refused before anything is written.
    assert t.js(ME, "select me_change_contact(null, 'new@home.example');", agent=AGENT)['dry_run']
    r = t.as_(ME, "select me_change_contact(null, 'new@home.example', null, false);", agent=AGENT, auth_age=5)
    assert r.returncode and 'draft_only' in r.stderr
    r = t.as_(ME, "select me_change_contact(null, 'not-an-email');")
    assert r.returncode and 'not an email address' in r.stderr
    # The preferred name: human only.
    assert t.js(ME, "select me_change_preferred_name('Dee', false);")['changes'][0]['after'] == 'Dee'
    r = t.as_(ME, "select me_change_preferred_name('Agent name', false);", agent=AGENT)
    assert r.returncode and 'human_only' in r.stderr


def test_a_bank_change_without_a_fresh_sign_in_is_refused(t):
    for age in (None, 3600):
        r = t.request(OTHER, auth_age=age)
        assert r.returncode and 'sign in again' in r.stderr, age
    assert t.val(f"select count(*) from bank_change_request where person_id = '{pid(OTHER)}'") == '0'
    # The direct command no longer takes my own account, fresh or not.
    r = t.as_(OTHER, f"select person_set_bank_account('{pid(OTHER)}', '{IBAN}', null, null, current_date + 7);", auth_age=5)
    assert r.returncode and '/me/bank' in r.stderr


def test_the_preview_states_the_date_and_first_pay_period(t):
    p = t.js(OTHER, f"select me_bank_change('{IBAN}', null, null, current_date + 7);")
    eff = TODAY + datetime.timedelta(days=7)
    start = eff.replace(day=1)
    assert p['dry_run'] and p['effective_from'] == str(eff) and p['first_pay_period_start'] == str(start)
    assert p['new_account'] == '•••• 5555' and p['current_account'].startswith('••••') and p['code_channel'] == 'phone'
    assert p['earliest_from'] == str(TODAY + datetime.timedelta(days=5))
    # A change the person makes starts 5 days out at the earliest, so HR and the person can act on the notices first.
    for d in (0, 4):
        r = t.as_(OTHER, f"select me_bank_change('{IBAN}', null, null, current_date + {d});")
        assert r.returncode and '5 days from today at the earliest' in r.stderr, d
    assert t.js(OTHER, f"select me_bank_change('{IBAN}', null, null, null);")['effective_from'] == str(TODAY + datetime.timedelta(days=5))
    # The hold counts in UTC days, whatever the session's time zone (12 hours behind, today could be yesterday).
    r = t.as_(OTHER, f"set local timezone = 'Etc/GMT+12'; select me_bank_change('{IBAN}', null, null, (now() at time zone 'UTC')::date + 4);")
    assert r.returncode and '5 days from today at the earliest' in r.stderr
    # The date in the preview and the notices is ISO whatever the session's DateStyle.
    p = t.js(OTHER, f"set local datestyle = 'SQL, DMY'; select me_bank_change('{IBAN}', null, null, current_date + 7);")
    assert p['first_pay_period'].startswith(f'[{start}')
    # A later period already sent to payroll refuses an earlier start too: pay from it would reach that period.
    later = (TODAY.replace(day=1) + datetime.timedelta(days=95)).replace(day=1)
    t.sql(f"insert into payroll_export (period, reference) values (daterange('{later}', ('{later}'::date + interval '1 month')::date), 'test-later')")
    try:
        r = t.as_(OTHER, f"select me_bank_change('{IBAN}', null, null, current_date + 7);")
        assert r.returncode and 'already sent to payroll' in r.stderr
    finally:
        t.sql("delete from payroll_export where reference = 'test-later'")
    # Never inside a pay period already sent to payroll; a date in the next period is fine.
    t.sql(f"insert into payroll_export (period, reference) values (daterange('{start}', ('{start}'::date + interval '1 month')::date), 'test')")
    try:
        r = t.as_(OTHER, f"select me_bank_change('{IBAN}', null, null, current_date + 7);")
        assert r.returncode and 'already sent to payroll' in r.stderr
        nxt = (start + datetime.timedelta(days=32)).replace(day=1)
        assert t.js(OTHER, f"select me_bank_change('{IBAN}', null, null, '{nxt}');")['first_pay_period_start'] == str(nxt)
    finally:
        t.sql("delete from payroll_export where reference = 'test'")


def test_a_fresh_request_waits_for_the_code_and_tells_the_old_contacts(t):
    before = t.val(f"select string_agg(iban || ':' || valid_during, ',') from person_bank_account where person_id = '{pid(OTHER)}'")
    r = t.request(OTHER, auth_age=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out['status'] == 'awaiting_code' and out['code_channel'] == 'phone'
    # Nothing changed yet.
    assert t.val(f"select string_agg(iban || ':' || valid_during, ',') from person_bank_account where person_id = '{pid(OTHER)}'") == before
    # The code went to the phone, and only its hash is stored; the session cannot read the outbox or the hash.
    code = t.val(f"select payload ->> 'code' from outbox where topic = 'notify.bank_change.code' and event_id = {out['event_id']}")
    assert len(code) == 6 and t.val(f"select count(*) from bank_change_request where code_hash like '%{code}%' or iban = '{code}'") == '0'
    for q in ('select count(*) from outbox;', f"select code_hash from bank_change_request where id = '{out['request_id']}';"):
        rr = t.as_(OTHER, q)
        assert (rr.returncode and 'permission denied' in rr.stderr) or rr.stdout.strip().splitlines()[-1] == '0', q
    notices = t.val(f"""select string_agg(payload ->> 'to', ',' order by payload ->> 'to') from outbox
                        where topic = 'notify.bank_change.notice' and payload ->> 'request_id' = '{out['request_id']}'""")
    work = t.val(f"select work_email from person where id = '{pid(OTHER)}'")
    assert sorted(notices.split(',')) == sorted(['+44 7700 900043', 'p043@home.example', work, pid(OTHER)])
    # The work email and the in-app message always get it: the person cannot change those themselves.
    assert t.val(f"""select string_agg(payload ->> 'channel', ',' order by payload ->> 'channel') from outbox
                     where topic = 'notify.bank_change.notice' and payload ->> 'request_id' = '{out['request_id']}'""") \
        == 'app,personal_email,phone,work_email'
    # Wrong codes are counted (and kept, though the call does not raise); the right one applies the change.
    bad = t.js(OTHER, f"select me_bank_change_confirm('{out['request_id']}', '{(int(code) + 1) % 1000000:06d}');")
    assert not bad['ok'] and bad['tries_left'] == 4
    assert t.val(f"select attempts from bank_change_request where id = '{out['request_id']}'") == '1'
    ok = t.js(OTHER, f"select me_bank_change_confirm('{out['request_id']}', '{code}');")
    assert ok['ok'] and ok['status'] == 'confirmed'
    eff = TODAY + datetime.timedelta(days=7)
    # The old account's range is closed the day before; it is not overwritten.
    assert t.val(f"""select string_agg(iban || ':' || valid_during, ',' order by lower(valid_during)) from person_bank_account
                     where person_id = '{pid(OTHER)}'""") == f'GB00OLD0043:[2020-01-01,{eff}),{IBAN}:[{eff},)'
    assert t.val(f"select actor_person_id || '|' || subject_type from event_log where id = {ok['event_id']}") == f'{pid(OTHER)}|person_detail'
    assert t.val(f"select count(*) from outbox where topic = 'notify.bank_change.notice' and payload ->> 'event_id' = '{ok['event_id']}'") == '4'
    # A used request cannot be confirmed again.
    again = t.js(OTHER, f"select me_bank_change_confirm('{out['request_id']}', '{code}');")
    assert not again['ok'] and again['status'] == 'confirmed'


def test_a_phone_or_email_changed_in_the_last_30_days_sends_the_person_to_hr(t):
    # A phone set by the person (as someone with their session would) would receive the code and the notices: the
    # preview says to ask HR, and the request is refused.
    n = 51
    out = json.loads(t.request(n, auth_age=5).stdout.strip().splitlines()[-1])     # asked for before the swap
    assert t.as_(n, "select me_change_contact(null, null, '+44 7700 555555', false);", auth_age=5).returncode == 0
    p = t.js(n, f"select me_bank_change('{IBAN}', null, null, current_date + 7);")
    assert p['code_channel'] is None and p['contact_recently_changed'] and 'HR' in p['needs'][0]
    r = t.request(n, auth_age=5)
    assert r.returncode and 'changed in the last 30 days' in r.stderr
    # A request made before the swap cannot be confirmed after it, even with the right code.
    code = t.val(f"select payload ->> 'code' from outbox where topic = 'notify.bank_change.code' and event_id = {out['event_id']}")
    res = t.js(n, f"select me_bank_change_confirm('{out['request_id']}', '{code}');")
    assert not res['ok'] and res['status'] == 'expired' and 'ask HR' in res['reason']
    # The same rule holds when the change was made 29 days ago (a history row backdated as a test).
    m = 52
    assert t.as_(m, "select me_change_contact(null, 'swap@home.example', null, false);", auth_age=5).returncode == 0
    t.sql(f"""alter table person_contact_history disable trigger user;
             update person_contact_history set recorded_during = tstzrange(lower(recorded_during) - interval '29 days', upper(recorded_during))
             where person_id = '{pid(m)}';
             alter table person_contact_history enable trigger user;""")
    r = t.request(m, auth_age=5)
    assert r.returncode and 'changed in the last 30 days' in r.stderr


def test_five_wrong_codes_a_day_lock_the_person_out_however_many_requests(t):
    ME = 50                                       # the page's own person changed their phone above
    out = json.loads(t.request(ME, frm=10, auth_age=5).stdout.strip().splitlines()[-1])
    code = t.val(f"select payload ->> 'code' from outbox where topic = 'notify.bank_change.code' and event_id = {out['event_id']}")
    wrong = f'{(int(code) + 7) % 1000000:06d}'
    for _ in range(3):
        assert t.js(ME, f"select me_bank_change_confirm('{out['request_id']}', '{wrong}');")['status'] == 'awaiting_code'
    # A new request does not buy new guesses: the count is per person.
    out = json.loads(t.request(ME, frm=10, auth_age=5).stdout.strip().splitlines()[-1])
    code = t.val(f"select payload ->> 'code' from outbox where topic = 'notify.bank_change.code' and event_id = {out['event_id']}")
    wrong = f'{(int(code) + 7) % 1000000:06d}'
    assert t.js(ME, f"select me_bank_change_confirm('{out['request_id']}', '{wrong}');")['tries_left'] == 1
    res = t.js(ME, f"select me_bank_change_confirm('{out['request_id']}', '{wrong}');")
    assert res['status'] == 'locked' and res['tries_left'] == 0
    # The right code no longer works, the lock is kept (returned, not raised), and no new request today.
    res = t.js(ME, f"select me_bank_change_confirm('{out['request_id']}', '{code}');")
    assert not res['ok'] and res['status'] == 'locked'
    assert t.val(f"select status from bank_change_request where id = '{out['request_id']}'") == 'locked'
    r = t.request(ME, frm=10, auth_age=5)
    assert r.returncode and 'too many wrong codes' in r.stderr


def test_three_requests_a_day_at_most_and_a_cancel_withdraws_one(t):
    n = 44
    out = json.loads(t.request(n, frm=10, auth_age=5).stdout.strip().splitlines()[-1])
    assert t.js(n, f"select me_bank_change_cancel('{out['request_id']}');")['status'] == 'cancelled'
    assert t.val(f"select count(*) from bank_change_request where person_id = '{pid(n)}' and status = 'awaiting_code'") == '0'
    for _ in range(2):
        out = json.loads(t.request(n, frm=10, auth_age=5).stdout.strip().splitlines()[-1])
    r = t.request(n, frm=10, auth_age=5)
    assert r.returncode and 'three changes' in r.stderr
    # Another person's request is not theirs to confirm or cancel.
    assert t.js(OTHER, f"select me_bank_change_confirm('{out['request_id']}', '000000');")['status'] == 'not_found'
    r = t.as_(OTHER, f"select me_bank_change_cancel('{out['request_id']}');")
    assert r.returncode and 'no request' in r.stderr
    assert t.val(f"select status from bank_change_request where id = '{out['request_id']}'") == 'awaiting_code'


def test_a_session_cannot_queue_messages_to_people(t):
    for topic, why in (('notify.bank_change.code', 'message to a person'), ('notify.sms', 'message to a person'),
                       ('notify', 'message to a person'),     # bare notify: the act engine queues it as the owner
                       ('NOTIFY.x', 'not in the form'), (' notify.x', 'not in the form')):
        r = t.as_(ME, f"insert into outbox (topic, subject_id, payload) values ('{topic}', '{pid(ME)}', "
                      f"'{{\"to\": \"x@evil.example\", \"to_person_id\": \"{pid(OTHER)}\"}}');")
        assert r.returncode and why in r.stderr, topic
    # An ordinary topic still goes in, tied to an event the person wrote (SEC-047).
    r = t.as_(ME, f"""select set_config('t.ev', core_append_event('note.added', 'person', '{pid(ME)}')::text, true);
          insert into outbox (topic, event_id, subject_id) values ('note.added', current_setting('t.ev')::bigint, '{pid(ME)}');""")
    assert r.returncode == 0, r.stderr
    # A temporary pg_class that names the session's role as the outbox owner does not fool the guard.
    me_role = t.val(f"select oid from pg_roles where rolname = '{t.login}'")
    r = t.as_(ME, f"""create temp table pg_class (oid oid, relowner oid);
        insert into pg_temp.pg_class values ('outbox'::regclass, {me_role});
        set local search_path = pg_temp, public, pg_catalog;
        insert into public.outbox (topic, subject_id, payload) values ('notify.bank_change.code', '{pid(ME)}', '{{"code": "123456"}}');""")
    assert r.returncode and 'message to a person' in r.stderr, r.stderr
    assert t.val("select count(*) from outbox where payload ->> 'code' = '123456'") == '0'


def test_my_own_contact_details_change_only_freshly_signed_in_by_me_three_times_a_day(t):
    n = 47
    call = f"select person_set_contact('{pid(n)}', null, 'p047@home.example', '+44 7700 2000%s');"
    r = t.as_(n, call % '01')
    assert r.returncode and 'sign in again' in r.stderr                        # the direct command, no fresh sign-in
    r = t.as_(n, call % '01', agent=AGENT, auth_age=5)
    assert r.returncode and 'draft_only' in r.stderr
    for i in range(3):
        assert t.as_(n, call % f'1{i}', auth_age=5).returncode == 0
    r = t.as_(n, call % '99', auth_age=5)
    assert r.returncode and 'three times in the last day' in r.stderr
    # An HR administrator is not capped by the person's own changes.
    assert t.as_(HRA, call % '50').returncode == 0


def test_open_requests_show_only_processes_i_am_part_of(t):
    # A process about my employment that someone else started and I take no step in (an HR partner's job change)
    # is not on my page.
    emp = t.val(f"select id from employment where person_id = '{pid(ME)}' order by is_primary desc limit 1")
    bp = t.val("select bp_type || ':' || version from bp_definition order by bp_type limit 1").split(':')
    inst = t.val(f"""insert into bp_instance (bp_type, bp_version, subject_type, subject_id, initiator_person_id, input)
                     values ('{bp[0]}', {bp[1]}, 'employment', '{emp}', '{pid(HRA)}', '{{}}') returning id""")
    t.sql(f"insert into bp_task (bp_instance_id, step_key, step_type, assignee_person_id) values ('{inst}', 'approve', 'approval', '{pid(HRA)}')")
    assert inst not in json.dumps(t.js(ME, 'select me_overview();')['open_requests'])
    # The initiator sees it.
    assert inst in json.dumps(t.js(HRA, 'select me_overview();')['open_requests'])


def test_an_agent_cannot_change_bank_details_and_is_sent_to_the_page(t):
    for q in (f"select me_bank_change('{IBAN}', null, null, current_date + 7, false);",
              f"select me_bank_change('{IBAN}', null, null, current_date + 7);",
              "select me_bank_change_confirm(gen_random_uuid(), '123456');",
              f"select person_set_bank_account('{pid(OTHER)}', '{IBAN}', null, null, current_date + 70);"):
        r = t.as_(ME if 'person_set' not in q else HRA, q, agent=AGENT, auth_age=5)
        assert r.returncode and '/me/bank' in r.stderr, q


def test_an_hr_admin_change_for_someone_else_still_works_and_notifies_them(t):
    # HR cancels a person's own planned change; the person cannot, and is told who does.
    r = t.as_(OTHER, f"select person_cancel_bank_change('{pid(OTHER)}', current_date + 7);")
    assert r.returncode and 'cancelled by HR' in r.stderr
    r = t.as_(HRA, f"select person_set_bank_account('{pid(ME)}', 'GB00HRSET', null, null, current_date + 60);")
    assert r.returncode == 0, r.stderr
    ev = r.stdout.strip().splitlines()[-1]
    # Every contact from the last 30 days: the phone this person replaced earlier in this module too.
    assert sorted(t.val(f"""select string_agg(payload ->> 'to', ',') from outbox
                     where topic = 'notify.bank_change.notice' and payload ->> 'event_id' = '{ev}'""").split(',')) \
        == sorted((['+44 7700 111222', '+44 7700 900042', 'p042@home.example', pid(ME),
                            t.val(f"select work_email from person where id = '{pid(ME)}'")]))
    o = t.js(ME, 'select me_overview();')
    assert o['pay_account_changes'][-1]['from'] == str(TODAY + datetime.timedelta(days=60))


def test_restoring_my_own_contact_details_follows_the_same_rules_and_notices(t):
    n = 48
    ev = int(t.as_(n, f"select person_set_contact('{pid(n)}', null, 'p048@home.example', '+44 7700 300048');",
                   auth_age=5).stdout.strip().splitlines()[-1])
    restore = f"select person_detail_restore({ev});"
    r = t.as_(n, restore)
    assert r.returncode and 'sign in again' in r.stderr
    r = t.as_(n, restore, agent=AGENT, auth_age=5)
    assert r.returncode and 'draft_only' in r.stderr
    notices = f"select count(*) from outbox where topic = 'notify.contact_change.notice' and subject_id = '{pid(n)}'"
    before = int(t.val(notices))
    back = t.as_(n, restore, auth_age=5)
    assert back.returncode == 0, back.stderr
    assert t.val(f"select phone from person_contact where person_id = '{pid(n)}'") == '+44 7700 900048'
    assert int(t.val(notices)) == before + 1                                    # to the phone the restore replaced
    # The restore counted toward the cap: two changes, and the third is the last.
    assert t.as_(n, f"select person_set_contact('{pid(n)}', null, 'p048@home.example', '+44 7700 400048');", auth_age=5).returncode == 0
    r = t.as_(n, f"select person_set_contact('{pid(n)}', null, 'p048@home.example', '+44 7700 500048');", auth_age=5)
    assert r.returncode and 'three times in the last day' in r.stderr


def test_two_sessions_at_once_cannot_pass_the_daily_cap_together(t):
    import subprocess, threading
    n = 49
    for i in range(2):
        assert t.as_(n, f"select person_set_contact('{pid(n)}', null, null, '+44 7700 60004{i}');", auth_age=5).returncode == 0
    auth = t.val(f"select auth_user_id from person where id = '{pid(n)}'")
    claims = json.dumps({'sub': auth, 'auth_time': int(time.time()) - 5})
    def one(i):
        # Each holds its transaction open for a moment after the change, so both would count 2 without the lock.
        return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-d', t.name, '-v', 'ON_ERROR_STOP=1', '-c',
                               f"begin; set local role {t.login}; set local request.jwt.claims = '{claims}'; "
                               f"select person_set_contact('{pid(n)}', null, null, '+44 7700 70004{i}'); select pg_sleep(1); commit;"],
                              capture_output=True, text=True)
    out = [None, None]
    th = [threading.Thread(target=lambda i=i: out.__setitem__(i, one(i))) for i in range(2)]
    for x in th: x.start()
    for x in th: x.join()
    assert sorted(o.returncode == 0 for o in out) == [False, True], [o.stderr for o in out]
    assert any('three times in the last day' in o.stderr for o in out)
