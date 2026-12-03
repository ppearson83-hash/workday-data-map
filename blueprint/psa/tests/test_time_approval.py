"""PSA-004: approving time by rule. Time rules as data, one approval task per project in the shared inbox, rule
completion only when the autonomy policy allows it (with its evidence), nobody approving their own time, returned
time with the rule in plain words and a corrected draft, resubmission in one call, and BP-04 run on our own events.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_time_approval.py -q
Skipped when no Postgres server answers.
"""
import csv
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_time_test_{os.getpid()}'
WEEK = '2026-11-16'
sys.path.insert(0, os.path.join(ROOT, 'assessment'))


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True)


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB,
                           '-c', 'set search_path = psa, public', '-c', sql], capture_output=True, text=True)


def q(sql):
    r = psql(sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def person(worker_number):
    return q(f"select person_id from employment where worker_number = '{worker_number}'")


def emp(worker_number):
    return q(f"select id from employment where worker_number = '{worker_number}'")


def pm_of(code):
    return q(f"select manager_person_id from project where code = '{code}'")


def session(person_id, sql, agent=None):
    """Run sql as a signed-in person through the app role (core_app with token claims)."""
    auth = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{person_id}' "
             f"returning auth_user_id").split('\n')[0]
    claims = {'sub': auth, **({'via_agent': agent} if agent else {})}
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB], capture_output=True, text=True,
                          input=f"""begin; set local role core_app; set local search_path = psa, public;
set local request.jwt.claims = '{json.dumps(claims)}';
{sql};
commit;""")


def entry(worker, code, day, hours, role=None):
    r = f"(select id from project_role where name = '{role}')" if role else 'null'
    return q(f"insert into time_entry (employment_id, project_id, work_date, hours, status, project_role_id) "
             f"select '{emp(worker)}', p.id, date '{day}', {hours}, 'submitted', {r} from project p where p.code = '{code}' "
             f"returning id").split('\n')[0]


# One entry that passes, and one that trips each rule.
FIXTURES = {
    'clean': ('PSA-0001', 'PRJ-001', '2026-11-16', 7, []),
    'not_assigned': ('PSA-0001', 'PRJ-002', '2026-11-17', 3, ['TIME-NOT-ASSIGNED', 'TIME-NO-RATE']),
    'over_planned_mon': ('PSA-0021', 'PRJ-001', '2026-11-16', 6, []),
    'over_planned': ('PSA-0021', 'PRJ-001', '2026-11-17', 6, ['TIME-OVER-PLANNED']),
    'weekend': ('PSA-0041', 'PRJ-001', '2026-11-21', 4, ['TIME-WEEKEND']),
    'daily_limit': ('PSA-0002', 'PRJ-002', '2026-11-18', 9, ['TIME-DAILY-LIMIT']),
    'closed_period': ('PSA-0022', 'PRJ-002', '2026-11-19', 5, ['TIME-CLOSED-PERIOD']),
    'amount_limit': ('PSA-0042', 'PRJ-002', '2026-11-16', 6, ['TIME-AMOUNT-LIMIT']),     # role Partner: 400 an hour
    'no_rate': ('PSA-0056', 'PRJ-002', '2026-11-16', 6, ['TIME-NO-RATE']),               # role Associate: no rate line
}
ROLES = {'amount_limit': 'Partner', 'no_rate': 'Associate'}


@pytest.fixture(scope='module')
def ids():
    sh('dropdb', '--if-exists', DB)
    sh('createdb', DB)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            sh('bash', os.path.join(ROOT, 'blueprint', script), '-d', DB)
        workers = sorted({f[0] for f in FIXTURES.values()})
        q(f"""delete from resource_allocation al using resource_assignment ra, employment e
              where ra.id = al.resource_assignment_id and e.id = ra.employment_id and al.period_start = date '{WEEK}'
                and e.worker_number in ({', '.join(f"'{w}'" for w in workers)})""")
        q(f"""insert into resource_allocation (resource_assignment_id, period_start, hours)
              select ra.id, date '{WEEK}', 10 from resource_assignment ra join project p on p.id = ra.project_id
              where p.code = 'PRJ-001' and ra.employment_id = '{emp('PSA-0021')}' limit 1""")
        q("insert into time_period (period_start, period_end, status, closed_at) values ('2026-11-19', '2026-11-19', 'closed', now())")
        q("insert into project_role (name) values ('Partner'), ('Associate')")
        q("insert into rate_card_line (rate_card_id, project_role_id, rate) select cl.rate_card_id, r.id, 400 "
          "from contract_line cl join project p on p.id = cl.project_id, project_role r "
          "where p.code = 'PRJ-002' and r.name = 'Partner' group by cl.rate_card_id, r.id")
        # The HR owner catches time nobody above the worker can approve (HR-026 fallback).
        q(f"update approval_setting set value = (select public_id from person where id = '{pm_of('PRJ-001')}') "
          f"where key = 'hr_owner_public_id'")
        out = {k: entry(*v[:4], role=ROLES.get(k)) for k, v in FIXTURES.items()}
        q(f"select count(*) from time_route(date '{WEEK}')")
        yield out
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_the_deployed_policy_row_mirrors_security_autonomy_and_changes_are_events(ids):
    with open(os.path.join(ROOT, 'security', 'autonomy', 'commands.csv')) as f:
        cmd = next(r for r in csv.DictReader(f) if r['command_id'] == 'psa/review_project_time')
    with open(os.path.join(ROOT, 'security', 'autonomy', 'rules.csv')) as f:
        rule = next(r for r in csv.DictReader(f) if r['rule_id'] == 'R-TIME-001')
    assert 'psa/review_project_time' in [a.strip() for a in rule['applies_to'].split('|')]
    row = json.loads(q("select row_to_json(p) from time_approval_policy p"))
    assert row['tier'] == cmd['tier'] == 'draft_only' and row['switched_off'] is False
    assert (row['rule_id'], row['rule_version'], row['threshold'], row['accountable_role'], row['exception_route']) == \
        (rule['rule_id'], int(rule['version']), rule['threshold'], rule['accountable_role'], rule['exception_route'])
    assert float(row['amount_limit']) == float(rule['amount_limit'])
    assert float(row['review_sample_rate']) == float(rule['review_sample_rate'])
    before = q("select count(*) from event_log where event_type = 'time_approval_policy.update'")
    q("update time_approval_policy set review_sample_rate = review_sample_rate")
    assert int(q("select count(*) from event_log where event_type = 'time_approval_policy.update'")) == int(before) + 1


def test_each_rule_has_a_fixture_that_trips_it_and_only_that_rule(ids):
    for k, (_, _, _, _, expected) in FIXTURES.items():
        got = q(f"select coalesce(string_agg(x->>'rule_key', ','), '') from time_approval a "
                f"left join lateral jsonb_array_elements(a.checks) x on true where a.time_entry_id = '{ids[k]}'")
        assert sorted(got.split(',') if got else []) == sorted(expected), (k, got)
    assert q("select count(*) from time_rule where active") == '7'


def test_draft_only_leaves_every_entry_to_a_person(ids):
    assert q(f"select count(*) from time_approval where time_entry_id in ({', '.join(repr(v) for v in ids.values())}) "
             f"and outcome = 'waiting'") == str(len(ids))
    # Nothing reaches approved without a decision on record, not even the owner writing the row directly.
    refused(psql(f"update time_entry set status = 'approved' where id = '{ids['clean']}'"), 'approved only by a named person')
    # Nor can approved time be written directly (only owner-loaded history marked import).
    refused(psql(f"insert into time_entry (employment_id, project_id, work_date, hours, status) select '{emp('PSA-0001')}', "
                 f"p.id, date '2026-11-20', 1, 'approved' from project p where p.code = 'PRJ-001'"), 'new time is draft or submitted')


def test_app_sessions_cannot_create_temp_tables_to_shadow_owner_code(ids):
    r = session(person('PSA-0001'), "create temp table time_route_work (entry_id uuid)")
    refused(r, 'permission denied')
    assert 'pg_temp' not in open(os.path.join(ROOT, 'blueprint', 'psa', 'migrations', '0009_time_approval.sql')).read() \
        .split('-- The routing work set', 1)[1].split('-- The weekly run', 1)[0].replace('pg_temp)', '')


def test_approved_time_cannot_be_edited(ids):
    old = q("select id from time_entry where status = 'approved' and source = 'import' limit 1")
    refused(psql(f"update time_entry set hours = 24 where id = '{old}'"), 'approved time cannot be changed')
    q(f"update time_entry set status = 'billed' where id = '{old}'")   # billing still moves it on
    refused(psql(f"update time_entry set status = 'submitted' where id = '{old}'"), 'approved time cannot go back')
    before = int(q("select count(*) from event_log where subject_type = 'time_rule'"))
    q("begin; insert into time_rule (rule_key, name, reason_template, advice_template) values ('TIME-X', 'x', 'x', 'x'); "
      "delete from time_rule where rule_key = 'TIME-X'; commit")
    assert int(q("select count(*) from event_log where subject_type = 'time_rule'")) == before + 2


def test_one_task_per_project_in_the_shared_inbox_not_one_per_timesheet(ids):
    pm = pm_of('PRJ-001')
    r = session(pm, "select bp_type || '|' || summary from inbox_my_tasks() where bp_type = 'psa_time_approval' "
                    "and summary like '%week of 2026-11-16%'")
    assert r.returncode == 0, r.stderr
    rows = r.stdout.split()
    assert len([x for x in r.stdout.strip().split('\n') if 'PRJ-001' in x]) == 1, r.stdout
    # Seeded week: 270 submitted entries from 54 timesheets became 20 project tasks.
    assert q("select count(distinct t.id) from bp_task t join bp_instance i on i.id = t.bp_instance_id "
             "where i.bp_type = 'psa_time_approval' and i.effective_date = date '2026-10-26'") == '20'
    assert rows


def test_an_agent_session_cannot_approve_time(ids):
    task = q(f"select bp_task_id from time_approval where time_entry_id = '{ids['over_planned_mon']}'")
    refused(session(pm_of('PRJ-001'), f"select approve_time(array['{task}']::uuid[])", agent='time-agent'),
            'not an agent')


def test_the_approver_returns_exceptions_and_the_worker_sees_the_rule_in_plain_words(ids):
    returned = [k for k, f in FIXTURES.items() if f[4]]
    by_task = {}
    for k in returned:
        by_task.setdefault(q(f"select bp_task_id from time_approval where time_entry_id = '{ids[k]}'"), []).append(k)
    for task, keys in by_task.items():
        back = json.dumps([{'time_entry_id': ids[k], 'reason': 'Please correct this.'} for k in keys])
        r = session(q(f"select assignee_person_id from bp_task where id = '{task}'"), f"select approve_time(array['{task}']::uuid[], '{back}')")
        assert r.returncode == 0, (keys, r.stderr)
    for k in returned:
        worker, code, _, _, fired = FIXTURES[k]
        r = session(person(worker), f"select rules::text || '|' || reason || '|' || coalesce(corrected::text, '') || '|' || "
                                    f"coalesce(advice, '') from my_returned_time() where time_entry_id = '{ids[k]}'")
        assert r.returncode == 0, r.stderr
        rules, reason, corrected, advice = r.stdout.strip().split('|')
        name = q(f"select name from time_rule where rule_key = '{fired[0]}'")
        assert name in rules and name in reason and 'Please correct this.' in reason, (k, r.stdout)
        if k == 'over_planned':
            assert json.loads(corrected) == {'project_code': 'PRJ-001', 'work_date': '2026-11-17', 'hours': 4}
        if k == 'weekend':
            assert json.loads(corrected)['work_date'] == '2026-11-20'
        if k == 'daily_limit':
            assert json.loads(corrected)['hours'] == 7.5
        if k == 'closed_period':
            assert json.loads(corrected)['work_date'] == '2026-11-20' and 'closed period' in reason
        if k in ('not_assigned', 'amount_limit', 'no_rate'):
            assert corrected == '' and advice, (k, advice)


def test_a_person_approval_is_evidenced_by_the_person(ids):
    # The clean entry was approved with the rest of its project task when the exceptions went back.
    pm = pm_of('PRJ-001')
    row = q(f"select status, approved_by_kind, decided_by, coalesce(rule_id, '-') from v_time_approval_evidence "
            f"where time_entry_id = '{ids['clean']}'")
    assert row == f"approved|person|{pm}|-"
    assert q(f"select count(*) from event_log where event_type = 'bp_task.decided' and subject_id = "
             f"(select bp_task_id from time_approval where time_entry_id = '{ids['clean']}') and actor_person_id = '{pm}'") == '1'


def test_nobody_approves_their_own_time_even_as_project_manager_or_delegate(ids):
    pm = pm_of('PRJ-003')
    pm_worker = q(f"select worker_number from employment where person_id = '{pm}' order by is_primary desc limit 1")
    own = entry(pm_worker, 'PRJ-003', '2026-11-23', 6)
    other = entry('PSA-0003', 'PRJ-003', '2026-11-23', 6)
    q("select count(*) from time_route(date '2026-11-23')")
    own_task = q(f"select bp_task_id from time_approval where time_entry_id = '{own}'")
    approver = q(f"select assignee_person_id from bp_task where id = '{own_task}'")
    assert approver not in (pm, ''), 'the project manager\'s own time goes to someone else'
    refused(session(pm, f"select approve_time(array['{own_task}']::uuid[])"), 'no open time approval')
    # The project manager delegates to a worker whose own time is waiting on the manager: refused, not approved.
    other_task = q(f"select bp_task_id from time_approval where time_entry_id = '{other}'")
    worker = person('PSA-0003')
    r = session(pm, f"select inbox_delegate('{worker}', current_date, current_date + 5)")
    assert r.returncode == 0, r.stderr
    refused(session(worker, f"select approve_time(array['{other_task}']::uuid[])"), 'nobody approves their own time')
    refused(session(worker, f"select inbox_decide('{other_task}', 'approved')"), 'nobody approves their own time')
    assert q(f"select status from time_entry where id = '{other}'") == 'submitted'


def test_a_returned_entry_is_resubmitted_in_one_call_linked_to_the_original(ids):
    worker = person('PSA-0021')
    r = session(worker, f"select resubmit_time('{ids['over_planned']}')")
    new_task = q(f"select a.bp_task_id from time_approval a join time_entry e on e.id = a.time_entry_id "
                 f"where e.resubmits_time_entry_id = '{ids['over_planned']}'")
    refused(session(pm_of('PRJ-001'), f"select inbox_decide('{new_task}', 'sent_back')"), 'return entries with approve_time')
    assert r.returncode == 0, r.stderr
    new = r.stdout.strip().split('\n')[-1]
    assert q(f"select resubmits_time_entry_id || '|' || hours || '|' || status from time_entry where id = '{new}'") == \
        f"{ids['over_planned']}|4.00|submitted"
    # It goes to a person at once, as an approval task in the inbox.
    assert q(f"select t.step_type || '|' || t.status || '|' || a.outcome from time_approval a join bp_task t on t.id = a.bp_task_id "
             f"where a.time_entry_id = '{new}'") == 'approval|open|waiting'
    assert session(worker, f"select count(*) from my_returned_time() where time_entry_id = '{ids['over_planned']}'").stdout.strip() == '0'
    refused(session(worker, f"select resubmit_time('{ids['over_planned']}')"), 'already resubmitted')
    refused(session(person('PSA-0001'), f"select resubmit_time('{ids['weekend']}')"), 'no returned entry')


def test_rule_completion_records_its_evidence_and_only_when_the_policy_allows_it(ids):
    q("update time_approval_policy set tier = 'rule_completed'")
    try:
        a = entry('PSA-0001', 'PRJ-001', '2026-11-30', 7)
        b = entry('PSA-0021', 'PRJ-001', '2026-11-30', 7)
        bad = entry('PSA-0041', 'PRJ-001', '2026-12-05', 4)            # a Saturday: an exception
        q("select count(*) from time_route(date '2026-11-30')")
        pm = pm_of('PRJ-001')
        rows = q(f"select time_entry_id || '|' || status || '|' || coalesce(approved_by_kind, '-') || '|' || coalesce(rule_id, '-') "
                 f"|| '|' || coalesce(rule_version::text, '-') || '|' || coalesce(amount_limit::text, '-') || '|' || exception_person_id "
                 f"|| '|' || (rule_reason is not null) from v_time_approval_evidence where time_entry_id in ('{a}', '{b}', '{bad}') "
                 f"order by work_date, time_entry_id").split('\n')
        got = {r.split('|')[0]: r.split('|')[1:] for r in rows}
        for e in (a, b):
            assert got[e] == ['approved', 'rule', 'R-TIME-001', '1', '2000.00', pm, 'true'], got[e]
        assert got[bad][:2] == ['submitted', '-']
        # The rule's step names the rule, and the decision event says so.
        step = q(f"select t.step_type || '|' || t.rule_id || '|' || t.rule_version || '|' || (t.decided_by is null) from bp_task t "
                 f"join time_approval x on x.bp_task_id = t.id where x.time_entry_id = '{a}'")
        assert step == 'system|R-TIME-001|1|true'
        assert q(f"select count(*) from event_log where event_type = 'time.approved_by_rule' "
                 f"and bp_instance_id = (select bp_instance_id from time_approval where time_entry_id = '{a}')") == '1'
        # A rule switched off, or a value over the limit, never completes by rule.
        q("update time_rule set active = false where rule_key = 'TIME-AMOUNT-LIMIT'")
        big = entry('PSA-0042', 'PRJ-002', '2026-12-01', 6, role='Partner')
        small = entry('PSA-0002', 'PRJ-002', '2026-12-01', 6)
        q("select count(*) from time_route(date '2026-11-30')")
        assert q(f"select string_agg(outcome, ',' order by outcome) from time_approval where time_entry_id in ('{big}', '{small}')") \
            == 'waiting,waiting'
        q("update time_rule set active = true where rule_key = 'TIME-AMOUNT-LIMIT'")
        assert int(q("select count(*) from event_log where event_type = 'time_rule.update'")) >= 2
        # Switched off, the same kind of entry waits for a person.
        # (AI-033: the one switch is the SEC-006 core switch; the PSA flag can no longer be set.)
        q("insert into autonomy_switch (scope, key, off, reason) values ('rule', 'R-TIME-001', true, 'PSA-004 test')")
        c = entry('PSA-0001', 'PRJ-001', '2026-12-01', 7)
        q("select count(*) from time_route(date '2026-11-30')")
        q("delete from autonomy_switch where scope = 'rule' and key = 'R-TIME-001'")
        assert q(f"select outcome from time_approval where time_entry_id = '{c}'") == 'waiting'
        # And with the policy back at draft_only, a rule decision on record no longer approves anything.
        q("update time_approval_policy set tier = 'draft_only', switched_off = false")
        refused(psql(f"update time_approval set outcome = 'rule_approved', rule_id = 'R-TIME-001', rule_version = 1, "
                     f"rule_reason = 'x', amount_limit = 2000, decided_at = now() where time_entry_id = '{c}'; "
                     f"update time_entry set status = 'approved' where id = '{c}'"), 'approved only by a named person')
    finally:
        q("update time_approval_policy set tier = 'draft_only', switched_off = false")


def test_bp04_reads_rule_completed_time_as_controlled_and_flags_no_rule_no_approver(ids, tmp_path):
    from controls import engine, own_events
    pack = json.load(open(os.path.join(ROOT, 'assessment', 'packs', 'controls.json')))
    own_events.export(str(tmp_path), ['-d', DB])
    res = {x['id']: x for x in engine.run_pack(pack, tmp_path)['results']}['CTL-BP-04d']
    assert res['metric'] == 0 and res['status'] == 'partial', res
    controls = {d['control'] for d in res['detail']}
    assert 'controlled step: completed by rule R-TIME-001 v1' in controls
    assert 'controlled step: approved by a named person' in controls
    # A billable entry approved with no rule and no approver on record is a finding.
    bare = q(f"insert into time_entry (employment_id, project_id, work_date, hours, status, is_billable, source) "
             f"select '{emp('PSA-0001')}', p.id, date '2026-11-02', 2, 'approved', true, 'import' from project p "
             f"where p.code = 'PRJ-001' returning id").split('\n')[0]
    own_events.export(str(tmp_path), ['-d', DB])
    res = {x['id']: x for x in engine.run_pack(pack, tmp_path)['results']}['CTL-BP-04d']
    assert res['metric'] == 1 and res['status'] == 'red' and [e['event_ref'] for e in res['evidence']] == [bare]


def test_the_sec006_kill_switch_switches_psa_rule_completion_off(ids):
    """The one kill switch (core autonomy_switch) counts: rule R-TIME-001 off means the policy in force is off."""
    assert q("select (time_policy_in_force()).switched_off") == 'f'
    try:
        q("insert into autonomy_switch (scope, key, off, reason) values ('rule', 'R-TIME-001', true, 'PSA-004 test')")
        assert q("select (time_policy_in_force()).switched_off") == 't'
    finally:
        q("delete from autonomy_switch where scope = 'rule' and key = 'R-TIME-001'")
    assert q("select (time_policy_in_force()).switched_off") == 'f'


def test_a_decision_hook_must_be_a_one_uuid_void_security_definer_function(ids):
    refused(psql("insert into bp_decision_hook (bp_type, step_key, handler, purpose) "
                 "values ('x', 'y', 'time_sheet_refresh(uuid, uuid)', 'wrong shape')"), 'must take one uuid')
    assert q("select handler::text from bp_decision_hook where bp_type = 'psa_time_approval'").endswith('time_apply_decision(uuid)')
