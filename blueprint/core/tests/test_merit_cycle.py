"""HR-012 slice 2 (migration 0063): the merit cycle, a worksheet per org that becomes bulk draft pay changes.

Seed people as in test_pay_changes.py: persons 1-41 manage their own org and below, persons 7 and 8 are HR partners for
everyone. Department 6 (person 6, who reports to person 2) holds 17 people, all paid in GBP, including team 18 (person 18
and people 42-48). Grade G2 is 36,000 to 54,000 GBP a year; 44 has 49,500 (G2), 45 has 40,500, 47 has 34,000 (G1).
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_merit_cycle.py -q
"""
import json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, emp, pid, uid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
REVIEW = 'compensation_review'
DATE = '2031-04-01'


@pytest.fixture(scope='module')
def w():
    name = f'core_merit_{uuid.uuid4().hex[:10]}'
    login = f'merit_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_partner', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in ('{pid(7)}', '{pid(8)}') and upper_inf(a.recorded_during);
          -- Finance's hook, as a test stand-in: a fixed budget per org, held in a table the test changes.
          create table test_merit_budget_amount (org uuid primary key, amount numeric);
          create function test_merit_budget(p_org uuid, p_date date, p_currency text) returns numeric
            language sql stable security definer as $$ select amount from test_merit_budget_amount where org = p_org $$;
          insert into merit_budget_hook (handler, purpose) values ('test_merit_budget(uuid, date, text)', 'test budget');""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def sup(n):
    return uid('sup', n)


def open_cycle(w, n, org, date=DATE):
    return w.ok(n, f"select merit_cycle_open('{org}', '{date}');")


def set_line(w, n, cycle, person, amount, note=None):
    a = 'null' if amount is None else amount
    t = 'null' if note is None else f"'{note}'"
    return json.loads(w.ok(n, f"select merit_line_set('{cycle}', '{emp(person)}', {a}, {t});"))


def sheet(w, n, cycle):
    out = w.ok(n, f"select coalesce(jsonb_agg(to_jsonb(x) order by x.public_id), '[]') from merit_worksheet('{cycle}') x;")
    return {r['public_id']: r for r in json.loads(out)}


def one(w, n, q):
    r = w.as_(n, q)
    assert r.returncode == 0, r.stderr
    out = r.stdout.strip()
    return json.loads(out) if out else None


def budget(w, n, cycle):
    return one(w, n, f"select merit_cycle_budget('{cycle}');")


def summary(w, n, cycle):
    return one(w, n, f"select merit_cycle_summary('{cycle}');")


def set_budget(w, org, amount):
    a = 'null' if amount is None else amount
    w.sql(f"insert into test_merit_budget_amount values ('{org}', {a}) on conflict (org) do update set amount = excluded.amount;")


def base_pay(w, n):
    return w.val(f"""select string_agg(amount || ' ' || valid_during, ', ' order by valid_during) from compensation
                     where employment_id = '{emp(n)}' and component = 'base' and upper_inf(recorded_during)""")


def cancel(w, n, cycle):
    r = w.as_(n, f"select merit_cycle_cancel('{cycle}');")
    assert r.returncode == 0, r.stderr


# ---------------------------------------------------------------------------------------------------------------
def test_a_cycle_has_one_line_per_person_in_the_org_never_the_opener(w):
    c = open_cycle(w, 18, sup(18))
    try:
        s = sheet(w, 18, c)
        assert sorted(s) == [f'P-0000{n}' for n in range(42, 49)]            # team 18, not person 18
        r = s['P-000044']
        assert (r['current_amount'], r['grade'], r['grade_min'], r['grade_max']) == (49500, 'G2', 36000, 54000)
        assert r['proposed_amount'] is None and r['warnings'] == [] and not r['blocked'] and r['worker_category'] == 'PROF'
        # A second live cycle for the same org and date is refused; another manager cannot open one for team 18.
        assert 'already a merit cycle' in w.as_(6, f"select merit_cycle_open('{sup(18)}', '{DATE}');").stderr
        assert 'no org' in w.as_(19, f"select merit_cycle_open('{sup(18)}', '{DATE}');").stderr
    finally:
        cancel(w, 18, c)


def test_the_worksheet_shows_each_proposal_as_a_pay_change_and_writes_no_pay(w):
    c = open_cycle(w, 18, sup(18))
    try:
        before = w.counts()
        r = set_line(w, 18, c, 44, 52000, 'Strong year')
        assert (r['change_pct'], r['outside_grade'], r['review_reasons'], r['note']) == (5.1, False, [], 'Strong year')
        r = set_line(w, 18, c, 47, 41000)                                    # G1 tops out at 40,000, and +20.6%
        assert r['outside_grade'] and r['review_reasons'] == ['outside_grade', 'increase_over_limit']
        assert {'HR-012-PAY-OUTSIDE-GRADE', 'HR-012-INCREASE-OVER-LIMIT'} <= {x['rule_id'] for x in r['warnings']}
        assert w.counts() == before                                          # proposals are not pay
        assert base_pay(w, 44).startswith('49500.00 ')
        # Clearing a line takes it out again.
        assert set_line(w, 18, c, 47, None)['proposed_amount'] is None
        # Only the opener edits, and not through an agent.
        assert 'no merit cycle' in w.as_(6, f"select merit_line_set('{c}', '{emp(44)}', 53000, null);").stderr
        r = w.session(pid(18), f"select merit_line_set('{c}', '{emp(44)}', 53000, null);", agent='claude-test-agent')
        assert r.returncode and 'not by an agent' in r.stderr
        assert 'not in this cycle' in w.as_(18, f"select merit_line_set('{c}', '{emp(18)}', 70000, null);").stderr
    finally:
        cancel(w, 18, c)


def test_a_manager_sees_pay_only_for_their_own_subtree(w):
    c = open_cycle(w, 18, sup(18))
    try:
        set_line(w, 18, c, 45, 42000)
        other = 19                                                           # a manager whose org is not above team 18
        assert w.val(f"select count(*) from org_closure where ancestor_id = '{sup(other)}' and descendant_id = '{sup(18)}'") == '0'
        assert sheet(w, other, c) == {}
        assert budget(w, other, c) is None and summary(w, other, c) is None
        assert w.ok(other, f"select count(*) from merit_line where cycle_id = '{c}';") == '0'
        assert w.ok(other, f"select count(*) from merit_cycle where id = '{c}';") == '0'
        # The manager above (person 6) and an HR partner see it.
        assert len(sheet(w, 6, c)) == 7 and len(sheet(w, 7, c)) == 7
        # An employee in the team does not see their own draft line (nor its note) until it is applied, nor a worksheet.
        assert w.ok(45, f"select count(*) from merit_line where cycle_id = '{c}';") == '0'
        assert sheet(w, 45, c) == {}
    finally:
        cancel(w, 18, c)


def test_every_worksheet_read_of_pay_is_logged(w):
    c = open_cycle(w, 18, sup(18))
    try:
        count = lambda: int(w.val(f"""select count(*) from read_log where reader_person_id = '{pid(6)}'
                                      and subject_person_id = '{pid(46)}' and class = 'compensation'"""))
        before = count()
        sheet(w, 6, c)
        assert count() == before + 1
    finally:
        cancel(w, 18, c)


def test_budget_spend_and_remaining_and_no_submit_over_budget_without_an_override(w):
    set_budget(w, sup(18), 3000)
    c = open_cycle(w, 18, sup(18))
    try:
        set_line(w, 18, c, 44, 51000)                                        # +1,500
        set_line(w, 18, c, 45, 41700)                                        # +1,200
        b = budget(w, 18, c)
        assert (b['budget'], b['spend'], b['remaining'], b['over_budget'], b['lines_changed']) == (3000, 2700, 300, False, 2)
        set_line(w, 18, c, 46, 43400)                                        # +600: now 3,300
        b = budget(w, 18, c)
        assert (b['spend'], b['remaining'], b['over_budget']) == (3300, -300, True)
        p = w.event(18, REVIEW, {'cycle_id': c})
        assert p['blocked'] and 'HR-012-OVER-BUDGET' in {x['rule_id'] for x in p['warnings'] if x['severity'] == 'error'}
        assert 'give override_reason' in w.fail(18, REVIEW, {'cycle_id': c}, dry_run=False)
        # With a recorded override it may go, and an HR partner also approves.
        p = w.event(18, REVIEW, {'cycle_id': c, 'override_reason': 'Retention risk in the team'})
        assert not p['blocked'] and [r['step_key'] for r in p['route']] == ['manager_approval', 'pay_review']
        assert p['pay']['review_reasons'] == ['over_budget'] and p['route'][1]['because'] == ['over_budget']
        # No budget at all is the same as over budget.
        set_budget(w, sup(18), None)
        p = w.event(18, REVIEW, {'cycle_id': c})
        assert p['blocked'] and 'no merit budget' in json.dumps(p['warnings']).lower()
    finally:
        cancel(w, 18, c)


def test_an_approved_cycle_becomes_one_pay_change_event_per_changed_line(w):
    set_budget(w, sup(18), 5000)
    c = open_cycle(w, 18, sup(18))
    set_line(w, 18, c, 44, 51000, 'Strong year')
    set_line(w, 18, c, 48, 48500)
    set_line(w, 18, c, 45, 40500)                                            # the same amount: not a change
    p = w.event(18, REVIEW, {'cycle_id': c})
    assert not p['blocked'] and p['dry_run'] and p['pay']['lines_changed'] == 2 and p['pay']['spend'] == 2700
    assert [(r['step_key'], r['assignee_person_id']) for r in p['route']] == [('manager_approval', pid(6))]
    assert 'Merit cycle for Team 18 from 1 Apr 2031: 2 pay changes' in p['summary']
    # An agent may dry run it for the person, not submit it.
    r = w.session(pid(18), f"select hr_event('{REVIEW}', '{json.dumps({'cycle_id': c})}'::jsonb, false, null);", agent='claude-test-agent')
    assert r.returncode and 'not by an agent' in r.stderr
    r = w.event(18, REVIEW, {'cycle_id': c}, dry_run=False, key='merit-18')
    inst = r['bp_instance_id']
    assert w.event(18, REVIEW, {'cycle_id': c}, dry_run=False, key='merit-18')['replayed']
    assert w.val(f"select status || ' ' || budget || ' ' || spend from merit_cycle where id = '{c}'") == 'submitted 5000.00 2700.00'
    # Submitted: no more edits, and still no pay changed.
    assert 'can no longer be changed' in w.as_(18, f"select merit_line_set('{c}', '{emp(44)}', 52000, null);").stderr
    assert base_pay(w, 44).startswith('49500.00 ')
    # Only hr_event starts the process.
    assert 'is started with hr_event()' in w.as_(18, f"select inbox_start('{REVIEW}');").stderr
    assert w.decide(6, w.task(inst, 'manager_approval'))['ok']
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    assert w.val(f"select status from merit_cycle where id = '{c}'") == 'approved'
    assert base_pay(w, 44).endswith(f",{DATE}), 51000.00 [{DATE},)"), base_pay(w, 44)
    assert base_pay(w, 45).startswith('40500.00 ') and ', ' not in base_pay(w, 45)
    evs = json.loads(w.val(f"""select json_agg(e order by e.subject_id) from event_log e
                               where bp_instance_id = '{inst}' and event_type like 'pay.%'"""))
    assert sorted(e['subject_id'] for e in evs) == sorted([emp(44), emp(48)])
    for e in evs:
        assert e['event_type'] == 'pay.changed' and e['reason_code'] == 'merit' and e['payload']['merit_cycle_id'] == c
        assert '51000' not in json.dumps(e['payload']) and '48500' not in json.dumps(e['payload'])
    assert {e['rationale'] for e in evs} == {'Strong year', None}
    # Each event's approver is on record through its process.
    assert w.val(f"select decided_by from bp_task where bp_instance_id = '{inst}' and step_key = 'manager_approval'") == pid(6)
    assert w.val(f"select count(*) from merit_line where cycle_id = '{c}' and event_id is not null") == '2'
    # The worker can still be rebuilt from events, and the merit change can be rescinded like any pay change: by an HR
    # partner, not by the manager who approved it.
    assert w.val(f"select hr_rebuildable('{emp(44)}')") == 't'
    ev44 = next(e['id'] for e in evs if e['subject_id'] == emp(44))
    assert 'that you may rescind' in w.as_(6, f"select hr_rescind({ev44}, 'test');").stderr
    out = json.loads(w.ok(7, f"select hr_rescind({ev44}, 'Entered against the wrong person', false);"))
    # HR-032: an HR partner other than the requester approves undoing pay.
    who = out['route'][0]['assignee_person_id']
    assert out['needs_approval'] and who != pid(7)
    w.decide(next(k for k in range(1, 100) if pid(k) == who), w.task(out['bp_instance_id'], 'pay_review'))
    assert base_pay(w, 44).startswith('49500.00 ') and ', ' not in base_pay(w, 44)


def test_a_denied_cycle_changes_nothing_and_the_org_can_start_again(w):
    set_budget(w, sup(18), 5000)
    c = open_cycle(w, 18, sup(18), '2031-05-01')
    set_line(w, 18, c, 46, 43500)
    inst = w.event(18, REVIEW, {'cycle_id': c}, dry_run=False)['bp_instance_id']
    w.decide(6, w.task(inst, 'manager_approval'), 'denied')
    assert w.val(f"select status from merit_cycle where id = '{c}'") == 'denied'
    assert base_pay(w, 46).startswith('42800.00 ')
    c2 = open_cycle(w, 18, sup(18), '2031-05-01')
    cancel(w, 18, c2)


def test_no_one_raises_their_own_pay_or_a_peers_in_a_reciprocal_pair(w):
    # HR partners 7 and 8 both run Division 2 (person 2's org, which holds them both). 8's cycle has a line for 7, so
    # 7's cycle leaves 8 out; neither appears in their own cycle.
    c8 = open_cycle(w, 8, sup(2), '2031-06-01')
    try:
        s8 = sheet(w, 8, c8)
        assert 'P-000007' in s8 and 'P-000008' not in s8
        c7 = open_cycle(w, 7, sup(2), '2031-07-01')
        try:
            s7 = sheet(w, 7, c7)
            assert 'P-000008' not in s7 and 'P-000007' not in s7 and 'P-000006' in s7
            # A line that becomes reciprocal after it was opened is refused at submit.
            w.sql(f"insert into merit_line (cycle_id, employment_id, proposed_amount) values ('{c7}', '{emp(8)}', 99999);")
            assert 'raise each other' in json.dumps(w.event(7, REVIEW, {'cycle_id': c7})['warnings'])
        finally:
            cancel(w, 7, c7)
    finally:
        cancel(w, 8, c8)



def test_a_raise_approved_earlier_still_counts_as_reciprocal(w):
    # 8's cycle raised 7 and was approved this year (recorded directly here): 7's next cycle still leaves 8 out.
    old = w.val(f"""insert into merit_cycle (org_unit_id, effective_date, currency, opened_by, status)
                    values ('{sup(2)}', '2031-01-01', 'GBP', '{pid(8)}', 'approved') returning id""")
    w.sql(f"""insert into merit_line (cycle_id, employment_id, proposed_amount, event_id)
              values ('{old}', '{emp(7)}', 1, (select max(id) from event_log));""")
    try:
        c7 = open_cycle(w, 7, sup(2), '2031-09-01')
        try:
            assert 'P-000008' not in sheet(w, 7, c7)
        finally:
            cancel(w, 7, c7)
    finally:
        w.sql(f"delete from merit_line where cycle_id = '{old}'; delete from merit_cycle where id = '{old}';")


def test_a_person_in_the_cycle_cannot_decide_it_as_a_delegate_and_the_task_shows_no_amounts(w):
    set_budget(w, sup(18), 50000)
    c = open_cycle(w, 18, sup(18), '2031-10-01')
    set_line(w, 18, c, 44, 53000)
    inst = w.event(18, REVIEW, {'cycle_id': c}, dry_run=False)['bp_instance_id']
    task = w.task(inst, 'manager_approval')
    # The task carries names, never an amount or a percentage.
    diff = w.val(f"select diff::text || summary || context::text from bp_task where id = '{task}'")
    assert '53' not in diff.replace('2031', '') and '49' not in diff and '%' not in diff, diff
    # 6 delegates to 44, whose raise it is: 44 cannot decide it on 6's behalf.
    w.ok(6, f"select inbox_delegate('{pid(44)}', current_date, current_date + 2, array['{REVIEW}']);")
    r = w.as_(44, f"select inbox_decide('{task}', 'approved', null);")
    assert r.returncode and 'changes your own pay' in r.stderr, r.stdout + r.stderr
    assert base_pay(w, 44).startswith('49500.00 ')
    # A delegate who may not read every line sees no budget or spend.
    assert w.as_(44, f"select budget from merit_cycle where id = '{c}';").returncode
    assert w.as_(6, f"select inbox_revoke_delegation(id) from task_delegation where delegator_person_id = '{pid(6)}' and revoked_at is null;").returncode == 0
    w.decide(6, task, 'denied')


def test_a_single_pay_change_cannot_return_a_raise(w):
    # 8's open cycle proposes a raise for 7: 7 may not propose a raise for 8 by a single pay change.
    c8 = open_cycle(w, 8, sup(2), '2031-11-01')
    try:
        set_line(w, 8, c8, 7, 999999)
        p = w.event(7, 'request_compensation_change', {'employment_id': emp(8), 'effective_date': '2031-11-01', 'component': 'base',
                                                        'pay': {'amount': 120000, 'currency': 'GBP'}, 'reason_code': 'market_adjustment'})
        assert p['blocked'] and 'HR-012-RECIPROCAL' in json.dumps(p['warnings'])
        # Nor by a one-time payment, nor by a job change that sets pay; a job change without pay is not a pay change.
        p = w.event(7, 'request_one_time_payment', {'employment_id': emp(8), 'payment_date': '2031-11-01', 'amount': 500,
                                                     'reason_code': 'spot_award'})
        assert p['blocked'] and 'HR-012-RECIPROCAL' in json.dumps(p['warnings'])
        job = w.val(f"select job_profile_id from assignment where employment_id = '{emp(8)}' "
                    f"and upper_inf(recorded_during) order by lower(valid_during) desc limit 1")
        move = {'employment_id': emp(8), 'effective_date': '2031-11-01', 'job_profile_id': job}
        p = w.event(7, 'change_job', {**move, 'pay': {'amount': 120000}})
        assert p['blocked'] and 'HR-012-RECIPROCAL' in json.dumps(p['warnings']), p
        assert 'HR-012-RECIPROCAL' not in json.dumps(w.event(7, 'change_job', move))
        assert 'raise each other' in w.fail(7, 'change_job', {**move, 'pay': {'amount': 120000}}, dry_run=False)
    finally:
        cancel(w, 8, c8)

def test_nobody_in_the_cycle_approves_it(w):
    # HR partner 7 opens a cycle for Division 2: person 2, 7's manager, who would approve it, has a line in it.
    set_budget(w, sup(2), 1000000)
    c = open_cycle(w, 7, sup(2), '2031-08-01')
    try:
        assert 'P-000002' in sheet(w, 7, c)
        set_line(w, 7, c, 2, 120000)
        p = w.event(7, REVIEW, {'cycle_id': c})
        assert p['route'][0]['assignee_person_id'] == pid(2)
        assert p['blocked'] and 'approves this cycle and has a line in it' in json.dumps(p['warnings'])
        set_line(w, 7, c, 2, None)
        set_line(w, 7, c, 18, 66000)
        p = w.event(7, REVIEW, {'cycle_id': c})
        assert not p['blocked'] and [r['step_key'] for r in p['route']] == ['manager_approval']
        # The HR partner review never lands on the opener, the approver or anyone whose pay the cycle changes.
        set_line(w, 7, c, 47, 45000)
        p = w.event(7, REVIEW, {'cycle_id': c})
        assert p['route'][1]['step_key'] == 'pay_review' and p['route'][1]['assignee_person_id'] == pid(8)
        set_line(w, 7, c, 8, 80000)
        p = w.event(7, REVIEW, {'cycle_id': c})
        assert p['blocked'] and 'HR-012-NO-REVIEWER' in {x['rule_id'] for x in p['warnings']}
    finally:
        cancel(w, 7, c)


def test_the_pay_gap_summary_is_by_worker_category_with_small_cohorts_suppressed(w):
    c = open_cycle(w, 6, sup(6))
    try:
        for n in range(42, 49):
            set_line(w, 6, c, n, None)
        set_line(w, 6, c, 44, 52000)
        s = summary(w, 6, c)
        assert s['lines'] == 16 and s['lines_counted'] == 16 and s['min_cohort'] == 5
        cats = {x['category']: x for x in s['categories']}
        assert set(cats) == set(json.loads(w.val(f"""
          select json_agg(distinct coalesce(jc.category_code, '(none)')) from merit_line l
          join worker_current wc on wc.id = l.employment_id
          left join job_profile_category jc on jc.job_profile_id = wc.job_profile_id and jc.valid_during @> date '{DATE}'
          where l.cycle_id = '{c}'""")))
        for x in cats.values():
            assert x['suppressed'] or x['n'] >= 5
            if x['suppressed']:
                assert x['n'] is None and x['average_current'] is None and x['average_proposed'] is None
        assert sum(1 for x in cats.values() if x['suppressed']) != 1         # one hidden cell would follow from the total
        # A manager has no statutory grant, so no split by sex; an HR partner gets it once legal sex is known.
        assert not s['by_sex_shown'] and 'statutory' in s['by_sex_note']
        w.sql(f"""insert into person_statutory (person_id, legal_sex, source)
                  select e.person_id, case when (row_number() over (order by e.person_id)) % 2 = 0 then 'female' else 'male' end, 'hr'
                  from merit_line l join employment e on e.id = l.employment_id where l.cycle_id = '{c}'
                  on conflict (person_id) do update set legal_sex = excluded.legal_sex;""")
        s = summary(w, 7, c)
        assert s['by_sex_shown']
        for x in s['categories']:
            if x['suppressed']:
                assert 'by_sex' not in x
                continue
            for y in x['by_sex']:
                assert y['suppressed'] or y['n'] >= 5
            shown = {y['sex'] for y in x['by_sex'] if not y['suppressed']}
            assert (x['gap_current_pct'] is not None) == ({'female', 'male'} <= shown)
        assert summary(w, 6, c)['by_sex_shown'] is False
    finally:
        cancel(w, 6, c)


def test_the_budget_hook_must_have_the_right_shape(w):
    r = w.sql("update merit_budget_hook set handler = 'merit_annual_factor(text)';", check=False)
    assert r.returncode and 'must take (uuid, date, text)' in r.stderr
    # Not readable or writable by the app.
    assert w.as_(7, "select count(*) from merit_budget_hook;").returncode


def test_the_cycles_pay_review_is_decided_only_by_a_reader_of_everyones_pay(w):
    # HR-033: 44 to 60,000 needs an HR partner's pay review; that partner's delegate 49 (team 19, no compensation
    # grant over team 18) can neither approve nor deny it, and a reassignment would not hand it to them either.
    set_budget(w, sup(18), 20000)
    c = open_cycle(w, 18, sup(18), '2031-05-01')
    set_line(w, 18, c, 44, 60000)
    inst = w.event(18, REVIEW, {'cycle_id': c, 'reason': 'test'}, dry_run=False)['bp_instance_id']
    w.decide(6, w.task(inst, 'manager_approval'))
    review = w.task(inst, 'pay_review')
    who = w.val(f"select assignee_person_id from bp_task where id = '{review}'")
    n = next(k for k in range(1, 100) if pid(k) == who)
    assert w.as_(n, f"select inbox_delegate('{pid(49)}', current_date, current_date + 2, array['{REVIEW}']);").returncode == 0
    try:
        for decision in ('approved', 'denied'):
            r = w.as_(49, f"select inbox_decide('{review}', '{decision}', 'no');")
            assert r.returncode and 'pay review' in r.stderr, (decision, r.stdout + r.stderr)
        assert w.val(f"select hr_task_take_refusal('{review}', '{pid(49)}')") == 'may not read the pay of everyone in the cycle'
    finally:
        w.as_(n, f"select inbox_revoke_delegation(id) from task_delegation where delegator_person_id = '{pid(n)}' and revoked_at is null;")
    assert base_pay(w, 44).startswith('49500.00 ') or '60000' not in base_pay(w, 44)
    w.decide(n, review, 'denied')
