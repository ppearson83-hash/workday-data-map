"""SEC-016 / HR-009 (migration 0075): the sign-in policy in the database, session revocation, and access that moves
with the position.

A token here is the claims an API layer has already verified (request.jwt.claims). The tests sign in with claims of
every shape and check two things each time, leak-suite style: who core_person_id() says is asking, and how many rows
of every sensitivity class that session can read.

Seed people as in test_terminate.py: persons 1-41 manage their own org and below, 7 and 8 are HR partners for
everyone, 9 is an HR admin, 10 is made a security admin here. Team 18 is person 18 and people 42-48.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_sign_in_policy.py -q
"""
import datetime, json, os, time, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, emp, pid, uid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
ISS = 'https://login.directory.invalid/tenant-0000/v2.0'
AUD = 'api://hr-core.invalid'
# One table per sensitivity class a person can read about themselves (test_access.py's CLASSES).
TABLES = ('person', 'person_contact', 'employment', 'person_identity', 'person_statutory', 'person_special_category',
          'compensation', 'person_bank_account', 'bp_task', 'event_log')
TODAY = datetime.date.today()


def day(n):
    return (TODAY + datetime.timedelta(days=n)).isoformat()


class Idp(Hr):
    def claims(self, n, **kw):
        """The verified claims of a token for seed person n, signed in `at` (epoch seconds; default: now)."""
        return self.claims_for(pid(n), **kw)

    def claims_for(self, person, amr=('pwd', 'mfa'), iss=ISS, at=None, **more):
        c = {'sub': self.val(f"select auth_user_id from person where id = '{person}'"), 'iss': iss, 'aud': AUD,
             'iat': int(at if at is not None else time.time()), **more}
        if amr is not None:
            c['amr'] = list(amr)
        return {k: v for k, v in c.items() if v is not None}

    def token(self, claims, q, setting='request.jwt.claims'):
        value = json.dumps(claims) if isinstance(claims, dict) else claims
        return self.sql(f"begin; set local role {self.login}; set local {setting} = '{value}';\n{q}\ncommit;", check=False)

    def session_claims(self, person, q):
        return self.token(self.claims_for(person), q)

    def who(self, claims, **kw):
        r = self.token(claims, "select coalesce(core_person_id()::text, 'nobody');", **kw)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def rows(self, claims, **kw):
        """Rows of each table the session can read: all zero for a session that is nobody."""
        q = ' union all '.join(f"select '{t}', count(*) from {t}" for t in TABLES)
        r = self.token(claims, q + ';', **kw)
        assert r.returncode == 0, r.stderr
        return {line.split('|')[0]: int(line.split('|')[1]) for line in r.stdout.strip().splitlines()}

    def refused(self, claims, **kw):
        r = self.token(claims, "select core_sign_in_status() ->> 'refused';", **kw)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def nobody(self, claims, why, **kw):
        assert self.who(claims, **kw) == 'nobody', claims
        assert not any(self.rows(claims, **kw).values()), claims
        assert self.refused(claims, **kw) == why


def provider(w, **cols):
    c = {'name': 'entra_id', 'issuer': ISS, 'audience': AUD, **cols}
    names = ', '.join(c)
    values = ', '.join('null' if v is None else v if str(v).startswith('array[') else f"'{v}'" for v in c.values())
    return w.sql(f"delete from identity_provider; insert into identity_provider ({names}) values ({values});", check=False)


@pytest.fixture(scope='module')
def w():
    name = f'core_sec016_{uuid.uuid4().hex[:10]}'
    login = f'sec016_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Idp(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into person_contact (person_id, personal_email) select id, public_id || '@example.test' from person;
          insert into person_identity (person_id, id_type, id_value) select id, 'national_id', 'X' || public_id from person;
          insert into person_statutory (person_id, date_of_birth, legal_sex) select id, date '1990-01-01', 'x' from person;
          insert into person_special_category (person_id, category, value, purpose)
            select id, 'ethnicity', '"x"', 'equality_monitoring' from person;
          insert into person_bank_account (person_id, iban, valid_during)
            select id, 'GB00TEST' || public_id, daterange(current_date - 10, null) from person;
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, x.role, 'all' from assignment a join employment e on e.id = a.employment_id
          join (values ('{pid(7)}'::uuid, 'hr_partner'), ('{pid(8)}', 'hr_partner'), ('{pid(9)}', 'hr_admin'),
                       ('{pid(10)}', 'security_admin')) x(person, role) on x.person = e.person_id
          where upper_inf(a.recorded_during);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          values ('{uid('position', 9003)}', 'POS-SEC016', '{uid('job', 5)}', '{uid('sup', 30)}', '{uid('location', 1)}',
                  'open', daterange('2020-01-01', null));""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


@pytest.fixture
def policy(w):
    assert provider(w).returncode == 0
    yield
    w.sql('delete from identity_provider;')


def approve(w, inst):
    """Decide every step of a process as whoever it is assigned to (never the requester)."""
    for _ in range(6):
        if w.val(f"select status from bp_instance where id = '{inst}'") != 'in_progress':
            break
        task, who = w.val(f"select id || ' ' || assignee_person_id from bp_task where bp_instance_id = '{inst}' and status = 'open' limit 1").split()
        r = w.session_claims(who, f"select inbox_decide('{task}', 'approved', null);")
        assert r.returncode == 0, r.stderr
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'


# ---------------------------------------------------------------------------------------------------------------
# The sign-in policy.

def test_without_a_provider_row_a_token_is_accepted_as_before_except_in_production(w):
    legacy = {'sub': w.val(f"select auth_user_id from person where id = '{pid(44)}'")}
    assert w.who(legacy) == pid(44) and w.rows(legacy)['person_bank_account'] == 1
    assert w.who(legacy['sub'], setting='request.jwt.claim.sub') == pid(44)
    # A production database with no sign-in policy gives nobody a person (the gate's own checks are SEC-014's; here
    # the tier is set with triggers off, in a transaction that is rolled back).
    r = w.sql(f"""begin; set local session_replication_role = replica; update environment_gate set tier = 'production';
      set local session_replication_role = origin; set local role {w.login};
      set local request.jwt.claims = '{json.dumps(legacy)}';
      select coalesce(core_person_id()::text, 'nobody') || ' ' || (core_sign_in_status() ->> 'refused') || ' ' || (select count(*) from person);
      rollback;""")
    assert r.stdout.strip() == 'nobody no_provider 0'


def test_only_the_configured_provider_with_a_second_factor_is_a_session(w, policy):
    good = w.claims(44)
    assert w.who(good) == pid(44)
    mine = w.rows(good)
    assert mine['person_bank_account'] == 1 and mine['person_special_category'] == 1 and mine['person'] > 200
    assert w.refused(good) == ''
    # Password sign-in is off: a token whose only method is a password is nobody, and reads nothing.
    w.nobody(w.claims(44, amr=('pwd',)), 'mfa')
    w.nobody(w.claims(44, amr=None), 'mfa')
    w.nobody(w.claims(44, amr=()), 'mfa')
    w.nobody({**w.claims(44), 'amr': 'mfa'}, 'mfa')                     # not a list: not evidence
    w.nobody({**w.claims(44), 'amr': [{'method': 'password', 'timestamp': 1}]}, 'mfa')
    # Another issuer, even with a second factor; a missing issuer; the old per-claim setting, which carries neither.
    w.nobody(w.claims(44, iss='https://login.elsewhere.invalid/v2.0'), 'issuer')
    w.nobody(w.claims(44, iss=ISS + '/'), 'issuer')
    w.nobody(w.claims(44, iss=None), 'issuer')
    w.nobody({'sub': good['sub']}, 'issuer')
    assert w.who(good['sub'], setting='request.jwt.claim.sub') == 'nobody'
    assert not any(w.rows(good['sub'], setting='request.jwt.claim.sub').values())
    # A token for another application of the same provider.
    w.nobody({**good, 'aud': 'api://something-else.invalid'}, 'audience')
    w.nobody({k: v for k, v in good.items() if k != 'aud'}, 'audience')
    assert w.who({**good, 'aud': ['api://other.invalid', AUD]}) == pid(44)
    # An agent's token is the person's token with a marker: it needs the same evidence.
    assert w.who({**good, 'via_agent': 'helper'}) == pid(44)
    w.nobody({**w.claims(44, amr=('pwd',)), 'via_agent': 'helper'}, 'mfa')
    # A refused session is still an application session, never the owner: it cannot write an event as anyone.
    r = w.token(w.claims(44, amr=('pwd',)), "select core_append_event('note.test', 'person', null, current_date, '{}', null, null, null, null, null, null, null, null, null);")
    assert r.returncode and 'core_append_event' in r.stderr
    r = w.token(w.claims(44, amr=('pwd',)), "select core_in_session();")
    assert r.stdout.strip() == 't'


def test_an_unknown_directory_user_gets_no_person_record_and_no_data(w, policy):
    before = w.val('select count(*) from person')
    stranger = {**w.claims(44), 'sub': str(uuid.uuid4())}
    w.nobody(stranger, 'unknown_user')
    r = w.token(stranger, "insert into person (public_id, preferred_name, legal_name) values ('P-999999', 'Stranger', '{}');")
    assert r.returncode
    assert w.val('select count(*) from person') == before


def test_a_broker_names_the_directory_and_the_methods_are_configurable(w):
    # Tokens issued by a broker (Supabase Auth): amr is a list of objects, and app_metadata.provider names the directory.
    assert provider(w, issuer='https://project.auth.invalid/auth/v1', audience='authenticated', broker_provider='azure',
                    mfa_methods="array['totp', 'mfa']").returncode == 0
    try:
        t = {'sub': w.val(f"select auth_user_id from person where id = '{pid(44)}'"), 'iss': 'https://project.auth.invalid/auth/v1',
             'aud': 'authenticated', 'iat': int(time.time()), 'app_metadata': {'provider': 'azure'},
             'amr': [{'method': 'oauth', 'timestamp': int(time.time())}, {'method': 'totp', 'timestamp': int(time.time())}]}
        assert w.who(t) == pid(44)
        w.nobody({**t, 'amr': t['amr'][:1]}, 'mfa')
        w.nobody({**t, 'amr': [{'method': 'password', 'timestamp': int(time.time())}]}, 'mfa')
        w.nobody({**t, 'app_metadata': {'provider': 'email'}}, 'provider')
        w.nobody({k: v for k, v in t.items() if k != 'app_metadata'}, 'provider')
        w.nobody({**t, 'user_metadata': {'provider': 'azure'}, 'app_metadata': {}}, 'provider')   # the user's own metadata is not proof
    finally:
        w.sql('delete from identity_provider;')
    # A password, or anything else one person knows, can never be listed as a second factor.
    for bad in ("array['pwd']", "array['mfa', 'password']", "array['pin']", "array['kba', 'otp']", "array[]::text[]",
                "array['MFA']", "array['mfa', null]", "array['totp', 'anonymous']"):
        r = provider(w, mfa_methods=bad)
        assert r.returncode and 'check' in r.stderr, bad
    assert provider(w, issuer='http://plain.invalid').returncode
    assert w.val('select count(*) from identity_provider') == '0'


def test_one_provider_written_by_the_owner_only_and_every_change_is_an_event(w, policy):
    assert w.sql(f"insert into identity_provider (id, name, issuer) values (false, 'second', '{ISS}');", check=False).returncode
    assert w.sql(f"insert into identity_provider (name, issuer) values ('second', '{ISS}');", check=False).returncode
    assert w.sql('truncate identity_provider;', check=False).returncode
    sec, hr = w.claims(10), w.claims(9)
    for q in ("update identity_provider set issuer = 'https://evil.invalid';", 'delete from identity_provider;',
              "update identity_provider set mfa_methods = array['oauth'];"):
        assert w.token(sec, q).returncode, q
    assert w.token(sec, 'select name from identity_provider;').stdout.strip() == 'entra_id'
    assert w.token(hr, 'select count(*) from identity_provider;').stdout.strip() == '0'
    n = int(w.val("select count(*) from event_log where event_type = 'sign_in.policy_changed'"))
    w.sql("update identity_provider set mfa_methods = array['mfa', 'hwk'];")
    e = json.loads(w.val("select row_to_json(e) from event_log e where event_type = 'sign_in.policy_changed' order by id desc limit 1"))
    assert int(w.val("select count(*) from event_log where event_type = 'sign_in.policy_changed'")) == n + 1
    assert e['actor_service'] == 'owner' and e['previous']['mfa_methods'] == ['mfa'] and e['payload']['mfa_methods'] == ['mfa', 'hwk']
    w.nobody(w.claims(44, amr=('otp',)), 'mfa')


def test_a_one_time_code_or_a_key_alone_is_one_factor_however_it_is_listed(w, policy):
    # The default is mfa alone: the issuer's own statement that more than one factor was used.
    assert w.val('select mfa_methods from identity_provider') == '{mfa}'
    assert w.who(w.claims(44, amr=('mfa',))) == pid(44)
    for amr in (('otp',), ('hwk',), ('pwd', 'otp'), ('pwd', 'hwk')):
        w.nobody(w.claims(44, amr=amr), 'mfa')
    # Listed, a one-time code or a hardware key still counts only beside a different kind of factor.
    assert provider(w, mfa_methods="array['mfa', 'otp', 'hwk']").returncode == 0
    now = int(time.time())
    for amr in (('otp',), ('hwk',), ('otp', 'hwk'), ('otp', 'otp'), ('sms', 'otp'), ('otp', 'token_refresh'), ('otp', 'magiclink')):
        w.nobody(w.claims(44, amr=amr), 'mfa')
    # Supabase's email or phone code sign-in: one otp entry, and a refresh adds bookkeeping, not a factor.
    w.nobody({**w.claims(44), 'amr': [{'method': 'otp', 'timestamp': now}]}, 'mfa')
    w.nobody({**w.claims(44), 'amr': [{'method': 'otp', 'timestamp': now}, {'method': 'token_refresh', 'timestamp': now}]}, 'mfa')
    for amr in (('pwd', 'otp'), ('pwd', 'hwk'), ('fpt', 'hwk'), ('otp', 'mfa')):
        assert w.who(w.claims(44, amr=amr)) == pid(44), amr
    assert w.who({**w.claims(44), 'amr': [{'method': 'password', 'timestamp': now}, {'method': 'otp', 'timestamp': now}]}) == pid(44)


def test_a_token_needs_a_sign_in_time_under_a_policy_and_an_absurd_one_is_none(w, policy):
    good = w.claims(44)
    timeless = {k: v for k, v in good.items() if k != 'iat'}
    w.nobody(timeless, 'sign_in_time')
    assert w.who({**timeless, 'auth_time': int(time.time())}) == pid(44)
    # A number that is no date is no sign-in time: refused, and never an error inside a row policy.
    for absurd in (1e300, 99999999999999999999, 253402300800, -1, -1e30):
        w.nobody({**timeless, 'auth_time': absurd}, 'sign_in_time')
        w.nobody({**timeless, 'iat': absurd}, 'sign_in_time')
        w.nobody({**timeless, 'amr': [{'method': 'mfa', 'timestamp': absurd}]}, 'sign_in_time')
    # A time that has not come yet is no sign-in time either: it would sit after every revocation still to be written.
    # Five minutes of clock difference between the provider and the database are allowed, and no more.
    soon, later, far = int(time.time()) + 240, int(time.time()) + 360, 4102444800
    assert w.who({**timeless, 'auth_time': soon}) == pid(44) and w.who({**timeless, 'iat': soon}) == pid(44)
    for ahead in (later, far):
        w.nobody({**timeless, 'auth_time': ahead}, 'sign_in_time')
        w.nobody({**timeless, 'iat': ahead}, 'sign_in_time')
        w.nobody({**timeless, 'amr': [{'method': 'mfa', 'timestamp': ahead}]}, 'sign_in_time')
        w.nobody({**good, 'auth_time': ahead}, 'sign_in_time')          # auth_time is read first, whatever iat says
    for odd in ('"yesterday"', 'null', '[1]', '{"a": 1}', 'true'):
        assert w.val(f"""select coalesce(core_token_signed_in_at('{{"auth_time": {odd}}}')::text, 'none')""") == 'none'
    assert w.val("""select core_token_signed_in_at('{"iat": 0}') = 'epoch'""") == 't'


def test_service_accounts_and_owner_sessions_are_untouched(w, policy):
    job = f'svc_sec016_{uuid.uuid4().hex[:8]}'
    w.sql(f"create role {job} login; grant core_service to {job};")
    try:
        r = w.token(w.claims(10), f"""select core_register_service_account('sign-in-probe', 'Reads work emails for a test', '{pid(9)}',
          '{job}', array[]::text[], array['person'], 10, 0, current_date + 30, current_date + 20);""")
        assert r.returncode == 0, r.stderr
        r = w.sql(f"set session authorization {job}; select (select count(*) > 200 from person);")
        assert r.stdout.strip() == 't'
    finally:
        w.sql(f"delete from service_account where name = 'sign-in-probe'; drop owned by {job}; drop role {job};", check=False)
    assert w.val("select core_writer_kind() || ' ' || coalesce(core_person_id()::text, 'nobody')") == 'owner nobody'


# ---------------------------------------------------------------------------------------------------------------
# Revocation.

def test_a_termination_ends_the_leavers_sessions_and_agent_tokens_the_same_day(w, policy):
    signed_in = time.time() - 3600                      # the leaver signed in an hour ago and still holds the token
    token = w.claims(45, at=signed_in)
    agent = {**token, 'via_agent': 'helper'}
    assert w.who(token) == pid(45) and w.who(agent) == pid(45)
    # Their last day was yesterday: the termination is approved today.
    inst = json.loads(w.last(w.token(w.claims(7), f"""select hr_event('termination',
      '{json.dumps({'employment_id': emp(45), 'last_day': day(-1), 'reason_code': 'resignation', 'notice_given_on': day(-40)})}'::jsonb, false, null);""")))['bp_instance_id']
    task = w.task(inst, 'hr_review')
    assert w.who(token) == pid(45)                      # not before it is approved
    t0 = time.time()
    r = w.token(w.claims(8), f"select inbox_decide('{task}', 'approved', null);")
    assert r.returncode == 0, r.stderr
    w.nobody(token, 'revoked')
    w.nobody(agent, 'revoked')
    elapsed = time.time() - t0
    assert elapsed < 60, f'sessions were still live {elapsed:.0f}s after the termination'
    ev = w.val(f"select id from event_log where bp_instance_id = '{inst}' and event_type = 'worker.terminated'")
    row = json.loads(w.val(f"select row_to_json(r) from session_revocation r where person_id = '{pid(45)}'"))
    assert row['reason'] == 'termination' and str(row['event_id']) == ev
    assert w.val(f"select (revoked_at::date = current_date) from session_revocation where person_id = '{pid(45)}'") == 't'
    # A refreshed token keeps its sign-in time (auth_time), so a new iat does not bring the session back; a token
    # that says no time at all is refused too.
    w.nobody({**token, 'iat': int(time.time()) + 5, 'auth_time': int(signed_in)}, 'revoked')
    w.nobody({k: v for k, v in token.items() if k != 'iat'}, 'sign_in_time')
    # Nobody else is touched.
    assert w.who(w.claims(44, at=signed_in)) == pid(44)
    # The record cannot be edited away.
    assert w.sql(f"delete from session_revocation where person_id = '{pid(45)}';", check=False).returncode
    assert w.sql("update session_revocation set revoked_at = now() + interval '1 year';", check=False).returncode
    assert w.token(w.claims(7), 'select count(*) from session_revocation;').stdout.strip() == '0'
    assert w.token(w.claims(10), 'select count(*) from session_revocation;').stdout.strip() == '1'


def test_a_future_last_day_revokes_on_the_day_after_it_and_a_second_job_keeps_the_sign_in(w, policy):
    token = w.claims(46, at=time.time() - 60)
    inst = json.loads(w.last(w.token(w.claims(7), f"""select hr_event('termination',
      '{json.dumps({'employment_id': emp(46), 'last_day': day(30), 'reason_code': 'resignation', 'notice_given_on': day(0)})}'::jsonb, false, null);""")))['bp_instance_id']
    approve(w, inst)
    assert w.val(f"select (revoked_at = date '{day(31)}')::text from session_revocation where person_id = '{pid(46)}'") == 'true'
    assert w.who(token) == pid(46)                      # still at work until the last day
    # A token cannot get past the coming revocation by stating a sign-in time after it: a time that has not come is
    # refused today. On the day, the token held now is the one signed in before the revocation (the count below).
    w.nobody({**token, 'iat': int(time.time()) + 32 * 86400}, 'sign_in_time')
    w.nobody({**token, 'auth_time': int(time.time()) + 32 * 86400}, 'sign_in_time')
    assert w.val(f"""select count(*) from session_revocation r where r.person_id = '{pid(46)}'
                     and core_token_signed_in_at('{json.dumps(token)}'::jsonb) < r.revoked_at""") == '1'
    # P-000222 holds two jobs (HR-023): ending one leaves the person signed in.
    two = w.val("select id from person where public_id = 'P-000222'")
    job = w.val("select id from employment where worker_number = 'W00302'")
    ev = w.val(f"""insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
      values ('worker.terminated', 'employment', '{job}', current_date - 1, '{{"last_day": "{day(-1)}", "reason": "end_of_contract"}}', 'seed') returning id""")
    assert ev and w.val(f"select count(*) from session_revocation where person_id = '{two}'") == '0'
    # The other one ending as well (the first now shows as terminated) does revoke.
    other = w.val("select id from employment where worker_number = 'W00222'")
    w.sql(f"""begin; set local session_replication_role = replica;
      update employment_status set status = 'terminated' where employment_id = '{job}' and upper_inf(recorded_during) and upper_inf(valid_during);
      update employment set status = 'terminated' where id = '{job}'; commit;""")
    w.sql(f"""insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
      values ('worker.terminated', 'employment', '{other}', current_date - 1, '{{"last_day": "{day(-1)}", "reason": "end_of_contract"}}', 'seed')""")
    assert w.val(f"select count(*) from session_revocation where person_id = '{two}'") == '1'


def test_a_security_admin_ends_sessions_in_person_and_a_new_sign_in_works(w, policy):
    old = w.claims(43, at=time.time() - 600)
    assert w.who(old) == pid(43)
    for claims, why in ((w.claims(9), 'security admin'), ({**w.claims(10), 'via_agent': 'helper'}, 'security admin'),
                        (w.claims(10, amr=('pwd',)), 'security admin')):
        r = w.token(claims, f"select core_revoke_sessions('{pid(43)}', 'laptop reported stolen');")
        assert r.returncode and why in r.stderr
    assert w.token(w.claims(10), f"select core_revoke_sessions('{pid(43)}', 'x');").returncode
    assert w.token(w.claims(10), f"select core_revoke_sessions('{uuid.uuid4()}', 'laptop reported stolen');").returncode
    assert w.who(old) == pid(43)
    r = w.token(w.claims(10), f"select core_revoke_sessions('{pid(43)}', 'laptop reported stolen');")
    assert r.returncode == 0, r.stderr
    w.nobody(old, 'revoked')
    w.nobody({**old, 'via_agent': 'helper'}, 'revoked')
    e = json.loads(w.val("select row_to_json(e) from event_log e where event_type = 'session.revoked' order by id desc limit 1"))
    assert e['actor_person_id'] == pid(10) and e['subject_id'] == pid(43) and e['rationale'] == 'laptop reported stolen'
    # Signing in again, with the second factor, after the revocation is a new session.
    assert w.who(w.claims(43, at=time.time() + 2)) == pid(43)
    # A token stating a sign-in time that has not come does not get past the revocation, now or later.
    for ahead in (int(time.time()) + 360, 4102444800):
        w.nobody({**old, 'auth_time': ahead}, 'sign_in_time')
        w.nobody({**old, 'iat': ahead}, 'sign_in_time')


# ---------------------------------------------------------------------------------------------------------------
# Roles hang on the position: a Change Job moves them.

def test_a_change_job_moves_the_role_with_the_position_and_old_scope_access_is_gone(w, policy):
    mover, report = w.claims(18), pid(44)
    q = (f"select (select count(*) from person_contact where person_id = '{report}') || ' ' || "
         f"(select count(*) from compensation c join employment e on e.id = c.employment_id where e.person_id = '{report}') || ' ' || "
         f"(select count(*) from core_my_roles() where role_code = 'manager');")
    before = w.token(mover, q).stdout.strip().split()
    assert before[0] == '1' and int(before[1]) >= 1 and before[2] == '1'
    old_pos = w.val(f"select position_id from worker_current where id = '{emp(18)}'")
    roles = w.val("select count(*) || ' ' || md5(string_agg(id::text, ',' order by id)) from role_assignment")
    # HR moves person 18 out of the manager's seat of team 18 into an ordinary position in another team, from today.
    inst = json.loads(w.last(w.token(w.claims(7), f"""select hr_event('change_job',
      '{json.dumps({'employment_id': emp(18), 'effective_date': day(0), 'position_id': uid('position', 9003), 'reason': 'move to another team'})}'::jsonb, false, null);""")))['bp_instance_id']
    assert w.token(mover, q).stdout.strip().split() == before           # nothing moves until it is approved
    approve(w, inst)
    assert w.val(f"select position_id from worker_current where id = '{emp(18)}'") == uid('position', 9003)
    # No role_assignment row changed: the manager role stayed on the seat, and the seat is empty.
    assert w.val("select count(*) || ' ' || md5(string_agg(id::text, ',' order by id)) from role_assignment") == roles
    assert w.val(f"select count(*) from role_assignment where position_id = '{old_pos}' and role_code = 'manager'") == '1'
    assert w.token(mover, q).stdout.strip().split() == ['0', '0', '0'], 'the old manager kept access to the old team'
    # Every sensitive class about the old report is gone; the mover's own record is not.
    for t, col in (('person_contact', 'person_id'), ('person_identity', 'person_id'), ('person_statutory', 'person_id'),
                   ('person_bank_account', 'person_id'), ('person_special_category', 'person_id')):
        assert w.token(mover, f"select count(*) from {t} where {col} = '{report}';").stdout.strip() == '0', t
        assert int(w.token(mover, f"select count(*) from {t} where {col} = '{pid(18)}';").stdout.strip()) >= 1, t
    # The same through an agent acting for them.
    assert w.token({**mover, 'via_agent': 'helper'}, q).stdout.strip().split() == ['0', '0', '0']


# ---------------------------------------------------------------------------------------------------------------
# Delegation (HR-003, migration 0020) under the sign-in policy: time-boxed, recorded on the decision, inside SoD.

def test_a_delegated_approval_is_time_boxed_recorded_and_inside_segregation_of_duties(w, policy):
    # HR partner 8 asks for a job change for person 47; it waits for whoever manages 47's team today.
    inst = json.loads(w.last(w.token(w.claims(8), f"""select hr_event('change_job',
      '{json.dumps({'employment_id': emp(47), 'effective_date': day(40), 'fte': 0.8, 'reason': 'part time by agreement'})}'::jsonb, false, null);""")))['bp_instance_id']
    task, owner = w.val(f"select id || ' ' || assignee_person_id from bp_task where bp_instance_id = '{inst}' and status = 'open'").split()
    assert owner != pid(8)
    delegate, outsider = pid(19), pid(20)
    # More than a year is refused; a dated delegation is an event.
    assert w.session_claims(owner, f"select inbox_delegate('{delegate}', current_date, current_date + 400);").returncode
    r = w.session_claims(owner, f"select inbox_delegate('{delegate}', current_date, current_date + 3);")
    assert r.returncode == 0, r.stderr
    d = r.stdout.strip()
    assert w.val(f"select (valid_during = daterange(current_date, current_date + 3, '[]'))::text from task_delegation where id = {d}") == 'true'
    # Outside the dates the delegate decides nothing (the same check, asked for the day after the range).
    assert w.val(f"select (inbox_access('{task}', '{delegate}', current_date + 4)).allowed::text") == 'false'
    assert w.session_claims(outsider, f"select inbox_decide('{task}', 'approved', null);").returncode
    # The requester cannot become the approver by being made the delegate (SEC-009).
    r = w.session_claims(owner, f"select inbox_delegate('{pid(8)}', current_date, current_date + 3);")
    assert r.returncode and 'cannot be your delegate' in r.stderr
    # The delegate needs their own second factor, like anyone.
    assert w.token(w.claims_for(delegate, amr=('pwd',)), f"select inbox_decide('{task}', 'approved', null);").returncode
    r = w.session_claims(delegate, f"select inbox_decide('{task}', 'approved', null);")
    assert r.returncode == 0, r.stderr
    assert w.val(f"select decided_by || ' ' || on_behalf_of_person_id || ' ' || delegation_id from bp_task where id = '{task}'") == f'{delegate} {owner} {d}'
    e = json.loads(w.val(f"select payload from event_log where event_type = 'bp_task.decided' and bp_instance_id = '{inst}' order by id desc limit 1"))
    assert e['decided_by'] == delegate and e['on_behalf_of'] == owner and str(e['delegation_id']) == d


# ---------------------------------------------------------------------------------------------------------------
# Revocation is never for ever: a rehire lifts a termination's, and a token that says no sign-in time (no provider
# row: the repository's own servers and demo apps before they forward one) is not locked out for good.

def terminate(w, n, last_day):
    inst = json.loads(w.last(w.token(w.claims(7), f"""select hr_event('termination',
      '{json.dumps({'employment_id': emp(n), 'last_day': last_day, 'reason_code': 'resignation', 'notice_given_on': day(-40)})}'::jsonb, false, null);""")))['bp_instance_id']
    approve(w, inst)


def test_a_rehire_lifts_a_terminations_revocation_and_a_pending_rehire_does_not_stop_it(w):
    sub = w.val(f"select auth_user_id from person where id = '{pid(48)}'")
    bare = {'sub': sub}                                  # what mcp/act, ask and the demo apps sent before SEC-016
    old = {'sub': sub, 'iat': int(time.time()) - 3600}
    assert w.who(bare) == pid(48) and w.who(old) == pid(48)
    # A rehire is already agreed for next month (pre_hire). It is not a running job: the sessions still end.
    w.sql(f"""insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
      values ('{uid('employment', 9048)}', '{pid(48)}', 'W09048', 'employee', 'pre_hire', current_date + 30, false);""")
    terminate(w, 48, day(-1))
    assert w.val(f"select count(*) from session_revocation where person_id = '{pid(48)}' and reason = 'termination'") == '1'
    w.nobody(bare, 'revoked')
    w.nobody(old, 'revoked')
    w.nobody({**bare, 'via_agent': 'helper'}, 'revoked')
    assert w.who(sub, setting='request.jwt.claim.sub') == 'nobody'
    assert w.who({'sub': sub, 'iat': int(time.time()) + 2}) == pid(48)       # a fresh sign-in, as before
    # The rehire starts: the person is a worker again, and the old revocation refuses nothing, with or without a time.
    w.sql(f"""begin; set local session_replication_role = replica;
      update employment set status = 'active', hire_date = current_date where id = '{uid('employment', 9048)}';
      delete from employment_status where employment_id = '{uid('employment', 9048)}';
      insert into employment_status (employment_id, status, valid_during)
      values ('{uid('employment', 9048)}', 'active', daterange(current_date, null)); commit;""")
    assert w.who(bare) == pid(48) and w.who(old) == pid(48)
    assert w.who(sub, setting='request.jwt.claim.sub') == pid(48)
    assert provider(w).returncode == 0
    try:
        assert w.who(w.claims(48, at=time.time() - 3600)) == pid(48)
        assert w.who(w.claims(48)) == pid(48)
    finally:
        w.sql('delete from identity_provider;')
    # The record of the termination's revocation is still there.
    assert w.val(f"select count(*) from session_revocation where person_id = '{pid(48)}'") == '1'


def test_without_a_provider_a_token_with_no_sign_in_time_is_not_revoked_for_ever(w):
    sub = w.val(f"select auth_user_id from person where id = '{pid(42)}'")
    bare = {'sub': sub}
    ev = w.val("select max(id) from event_log where event_type = 'session.revoked'")
    # A security revocation two days old: a token signed in before it is refused; one that says no time is not.
    w.sql(f"""insert into session_revocation (person_id, revoked_at, reason, event_id)
      values ('{pid(42)}', now() - interval '2 days', 'security', {ev});""")
    w.nobody({'sub': sub, 'iat': int(time.time()) - 3 * 86400}, 'revoked')
    assert w.who(bare) == pid(42)
    assert w.who({'sub': sub, 'iat': int(time.time()) - 3600}) == pid(42)
    # Revoked just now: the token with no time is refused too (for a day), and a fresh sign-in works.
    r = w.token(w.claims(10), f"select core_revoke_sessions('{pid(42)}', 'phone lost on a train');")
    assert r.returncode == 0, r.stderr
    w.nobody(bare, 'revoked')
    w.nobody({'sub': sub, 'iat': int(time.time()) - 3600}, 'revoked')
    assert w.who({'sub': sub, 'iat': int(time.time()) + 2}) == pid(42)
    # A job does not lift a security revocation (42 is at work throughout).
    assert w.val(f"select status from employment where id = '{emp(42)}'") == 'active'
    # An absurd time is no time, and never an error.
    w.nobody({'sub': sub, 'iat': 1e300}, 'revoked')
    # A time that has not come yet (beyond five minutes) is no time either: it cannot place the token after the
    # revocation, so the session stays refused like one that says nothing.
    for ahead in (int(time.time()) + 360, 4102444800):
        w.nobody({'sub': sub, 'iat': ahead}, 'revoked')
        w.nobody({'sub': sub, 'auth_time': ahead}, 'revoked')
        w.nobody({'sub': sub, 'iat': int(time.time()) - 3600, 'auth_time': ahead}, 'revoked')
    # With no revocation in the way and no policy, a future time refuses nothing (it is simply not a time).
    other = w.val(f"select auth_user_id from person where id = '{pid(41)}'")
    assert w.val(f"select count(*) from session_revocation where person_id = '{pid(41)}'") == '0'
    assert w.who({'sub': other, 'auth_time': 4102444800}) == pid(41)


def test_the_day_after_the_last_day_is_utc_whatever_the_session_says(w):
    for tz in ('Pacific/Kiritimati', 'Pacific/Niue'):
        n = {'Pacific/Kiritimati': 49, 'Pacific/Niue': 50}[tz]
        w.sql(f"""set timezone = '{tz}';
          insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
          values ('worker.terminated', 'employment', '{emp(n)}', current_date, '{{"last_day": "{day(30)}", "reason": "end_of_contract"}}', 'seed');""")
        assert w.val(f"""select (revoked_at = timestamp '{day(31)} 00:00' at time zone 'UTC')::text
                         from session_revocation where person_id = '{pid(n)}'""") == 'true', tz
