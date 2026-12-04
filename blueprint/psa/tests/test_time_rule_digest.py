"""PSA-019 (with AI-033): the weekly digest of time approved by rule. Per rule id the count, hours and amount equal a
hand-written query over the approval events; the three entries nearest each numeric threshold come out the same every
time; the digest opens no task; pulling an entry back opens one inbox task for a named person, records who and why,
leaves the rule's event alone and refuses invoiced time; and the one SEC-006 kill switch stops rule approval and
shows in the digest with its date.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_time_rule_digest.py -q
Skipped when no Postgres server answers.
"""
import json
import os
import subprocess
from decimal import Decimal

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_digest_test_{os.getpid()}'
WEEK = '2026-11-16'
NEXT = '2026-11-23'


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB,
                           '-c', 'set search_path = psa, public', '-c', sql], capture_output=True, text=True)


def q(sql):
    r = psql(sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def emp(worker):
    return q(f"select id from employment where worker_number = '{worker}'")


def person(worker):
    return q(f"select person_id from employment where worker_number = '{worker}'")


def session(person_id, sql, agent=None):
    auth = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{person_id}' "
             f"returning auth_user_id").split('\n')[0]
    claims = {'sub': auth, **({'via_agent': agent} if agent else {})}
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB], capture_output=True, text=True,
                          input=f"""begin; set local role core_app; set local search_path = psa, public;
set local request.jwt.claims = '{json.dumps(claims)}';
{sql};
commit;""")


def as_person(person_id, sql, agent=None):
    r = session(person_id, sql, agent)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def with_role(worker, role):
    q(f"insert into position (public_id, status) values ('POS-{worker}', 'filled') on conflict do nothing")
    q(f"update assignment set position_id = (select id from position where public_id = 'POS-{worker}') "
      f"where employment_id = '{emp(worker)}' and upper_inf(recorded_during)")
    q(f"insert into role_assignment (position_id, role_code, scope) select a.position_id, '{role}', 'all' "
      f"from assignment a where a.employment_id = '{emp(worker)}' and a.valid_during @> current_date "
      f"and upper_inf(a.recorded_during)")
    return person(worker)


def entry(worker, day, hours, code='PRJ-001'):
    return q(f"insert into time_entry (employment_id, project_id, work_date, hours, status) "
             f"select '{emp(worker)}', p.id, date '{day}', {hours}, 'submitted' from project p where p.code = '{code}' "
             f"returning id").split('\n')[0]


def digest(who, week=WEEK):
    return json.loads(as_person(who, f"select time_rule_digest(date '{week}')"))


W = {}


@pytest.fixture(scope='module')
def w():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        q("update time_approval_policy set tier = 'rule_completed'")
        W['pm'] = q("select manager_person_id from project where code = 'PRJ-001'")
        W['sec'] = with_role('PSA-0023', 'security_admin')
        W['other'] = q("select manager_person_id from project where code = 'PRJ-002'")
        # A holder of the project_manager role covering the project: standing to decide a pull-back on it.
        W['boss'] = with_role('PSA-0024', 'project_manager')
        # A week of in-policy time on PRJ-001 from three of its team, all under every threshold.
        W['entries'] = [entry('PSA-0001', '2026-11-16', 7.5), entry('PSA-0001', '2026-11-17', 6),
                        entry('PSA-0021', '2026-11-16', 7), entry('PSA-0021', '2026-11-18', 4),
                        entry('PSA-0041', '2026-11-19', 5), entry('PSA-0041', '2026-11-20', 7.5)]
        q(f"select count(*) from time_route(date '{WEEK}')")
        yield W
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_totals_per_rule_equal_a_query_over_the_approval_events(w):
    ids = "', '".join(w['entries'])
    assert q(f"select count(*) from time_approval where outcome = 'rule_approved' and time_entry_id in ('{ids}')") == '6'
    hand = q(f"""select count(*) || '|' || sum(e.hours) || '|' || sum(a.billable_value)
                 from event_log ev
                 join time_approval a on a.bp_task_id = (ev.payload ->> 'bp_task_id')::uuid
                 join time_entry e on e.id = a.time_entry_id
                 where ev.event_type = 'time.approved_by_rule' and a.exception_person_id = '{w['pm']}'
                   and e.work_date between date '{WEEK}' and date '{WEEK}' + 6""").split('|')
    d = digest(w['pm'])
    assert d['week'] == WEEK and len(d['rules']) == 1
    r = d['rules'][0]
    assert (r['rule_id'], r['rule_version']) == ('R-TIME-001', 1)
    assert (r['entries'], Decimal(str(r['hours'])), Decimal(str(r['amount']))) == (int(hand[0]), Decimal(hand[1]), Decimal(hand[2]))
    # Someone else's digest is not yours to read.
    refused(session(person('PSA-0001'), f"select time_rule_digest(date '{WEEK}', '{w['pm']}')"), 'your own digest only')


def test_the_three_nearest_each_threshold_are_the_same_every_time(w):
    d = digest(w['pm'])
    th = {t['threshold']: t['nearest'] for t in d['rules'][0]['thresholds']}
    assert set(th) >= {'amount_limit', 'daily_hours'}
    for name, rows in th.items():
        assert len(rows) == 3, name
        margins = [Decimal(str(x['margin'])) for x in rows]
        assert margins == sorted(margins), name
    # The 7.5-hour days sit right on the daily limit: margin 0, earliest first.
    assert [x['date'] for x in th['daily_hours'][:2]] == ['2026-11-16', '2026-11-20']
    assert all(Decimal(str(x['margin'])) == 0 for x in th['daily_hours'][:2])
    # Same inputs, same three.
    assert digest(w['pm']) == d


def test_the_digest_opens_no_task(w):
    before = q("select count(*) from bp_task where status = 'open'")
    digest(w['pm'])
    digest(w['pm'], NEXT)
    assert q("select count(*) from bp_task where status = 'open'") == before


def test_pulling_back_opens_one_task_records_who_and_why_and_keeps_the_rule_event(w):
    e = w['entries'][2]
    ev_before = q(f"select string_agg(id || ':' || payload::text, ',' order by id) from event_log where event_type = 'time.approved_by_rule'")
    appr_before = q(f"select row_to_json(a)::text from time_approval a where time_entry_id = '{e}'")
    open_before = int(q(f"select count(*) from bp_task where status = 'open' and assignee_person_id = '{w['boss']}'"))
    worker = person('PSA-0021')
    refused(session(w['pm'], f"select pull_back_time('{e}', 'Looks like a duplicate')", agent='psa-agent'), 'not an agent')
    refused(session(worker, f"select pull_back_time('{e}', 'Mine')"), 'yours to review')
    refused(session(w['pm'], f"select pull_back_time('{e}', 'x')"), 'give a reason')
    refused(session(w['pm'], f"select pull_back_time('{e}', 'Decide it yourself', '{worker}')"), 'not the worker')
    # The manager here is also the worker's line manager, so with nobody else on hand they must name who decides.
    refused(session(w['pm'], f"select pull_back_time('{e}', 'Same hours as the day before: a duplicate?')"), 'name the person')
    # Someone with no standing on this time (another project's manager, outside the worker's chain) is refused.
    refused(session(w['pm'], f"select pull_back_time('{e}', 'Same hours as the day before: a duplicate?', '{w['other']}')"),
            'has no standing on this time')
    # A project_manager role that has ended gives no standing.
    ra = "role_code = 'project_manager' and position_id = (select id from position where public_id = 'POS-PSA-0024')"
    q(f"update role_assignment set valid_during = daterange(current_date - 30, current_date - 1) where {ra}")
    refused(session(w['pm'], f"select pull_back_time('{e}', 'Same hours as the day before: a duplicate?', '{w['boss']}')"),
            'has no standing on this time')
    q(f"update role_assignment set valid_during = daterange(current_date - 30, null) where {ra}")
    # A delegation from the decider to the puller, made before the pull-back, does not let the puller decide it.
    as_person(w['boss'], f"select inbox_delegate('{w['pm']}', current_date, current_date + 7)")
    task = as_person(w['pm'], f"select pull_back_time('{e}', 'Same hours as the day before: a duplicate?', '{w['boss']}')")
    assert q(f"select i.initiator_person_id from bp_task t join bp_instance i on i.id = t.bp_instance_id where t.id = '{task}'") == w['pm']
    assert int(q(f"select count(*) from bp_task where status = 'open' and assignee_person_id = '{w['boss']}'")) == open_before + 1
    assert q(f"select step_type || '|' || status from bp_task where id = '{task}'") == 'approval|open'
    assert q(f"select pulled_by || '|' || reason || '|' || outcome from time_pull_back where time_entry_id = '{e}'") == \
        f"{w['pm']}|Same hours as the day before: a duplicate?|open"
    # The rule's own records are unchanged, and the money waits.
    assert q(f"select string_agg(id || ':' || payload::text, ',' order by id) from event_log where event_type = 'time.approved_by_rule'") == ev_before
    assert q(f"select row_to_json(a)::text from time_approval a where time_entry_id = '{e}'") == appr_before
    b = f"(select b.status from billable_transaction b join project_transaction t on t.id = b.project_transaction_id where t.source_id = '{e}')"
    assert q(f"select {b}") == 'on_hold'
    refused(session(w['pm'], f"select pull_back_time('{e}', 'Again')"), 'already pulled back')
    assert digest(w['pm'])['rules'][0]['pulled_back'] == 1
    # The person confirms it: the hold is released and the pull-back is settled.
    r = session(w['pm'], f"select core_decide_task('{task}', 'approved', 'Fine')")
    assert r.returncode != 0, r.stdout
    assert q(f"select outcome from time_pull_back where time_entry_id = '{e}'") == 'open'
    # Nor can a new delegation hand it to the puller while it waits.
    as_person(w['boss'], "select inbox_revoke_delegation(id) from task_delegation where revoked_at is null")
    refused(session(w['boss'], f"select inbox_delegate('{w['pm']}', current_date, current_date + 7)"), 'request waiting for you')
    # Even if a decision reached the hook as the puller, it is refused.
    refused(psql(f"begin; update bp_task set status = 'approved', decided_by = '{w['pm']}' where id = '{task}'; "
                 f"select time_pull_back_decided('{task}'); rollback"), 'does not decide it')
    as_person(w['boss'], f"select core_decide_task('{task}', 'approved', 'Checked: two separate workshops')")
    assert q(f"select outcome || '|' || decided_by from time_pull_back where time_entry_id = '{e}'") == f"confirmed|{w['boss']}"
    assert q(f"select {b}") == 'unbilled'


def test_invoiced_time_cannot_be_pulled_back(w):
    e = w['entries'][4]
    q(f"update time_entry set status = 'billed' where id = '{e}'")
    refused(session(w['pm'], f"select pull_back_time('{e}', 'Too late?')"), 'already invoiced')
    assert q(f"select count(*) from time_pull_back where time_entry_id = '{e}'") == '0'


def test_one_kill_switch_stops_rule_approval_and_the_digest_says_since_when(w):
    # AI-033: the PSA flag is not a second switch.
    refused(psql("update time_approval_policy set switched_off = true"), 'time_approval_policy_one_switch')
    assert digest(w['pm'])['kill_switch']['on'] is False
    refused(session(w['pm'], "select core_set_autonomy_switch('rule', 'R-TIME-001', true, 'Rule under review')"), 'security_admin')
    as_person(w['sec'], "select core_set_autonomy_switch('rule', 'R-TIME-001', true, 'Rule under review')")
    try:
        late = [entry('PSA-0001', '2026-11-23', 6), entry('PSA-0041', '2026-11-24', 5)]
        q(f"select count(*) from time_route(date '{NEXT}')")
        assert q(f"select string_agg(outcome, ',') from time_approval where time_entry_id in ('{late[0]}', '{late[1]}')") == 'waiting,waiting'
        d = digest(w['pm'], NEXT)
        assert d['entries'] == 0 and d['rules'] == []
        ks = d['kill_switch']
        assert ks['on'] is True and ks['switch'] == 'rule:R-TIME-001' and ks['since'] and 'ON' in ks['text']
    finally:
        as_person(w['sec'], "select core_set_autonomy_switch('rule', 'R-TIME-001', false, 'Review done')")
    ks = digest(w['pm'], NEXT)['kill_switch']
    assert ks['on'] is False and ks['since'] and 'OFF since' in ks['text']
