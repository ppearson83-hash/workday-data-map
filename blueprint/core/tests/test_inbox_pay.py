"""HR-033 (migration 0066): pay in an inbox task shows only to a reader of that pay, and the read is logged.

Seed and roles as in test_pay_changes.py: 18 manages team 18 (people 42-48) and reports to 6; 7 and 8 are HR partners
for everyone; 48 holds no role, so no compensation grant over anyone else.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_inbox_pay.py -q
"""
import json, os
import pytest

from test_hire_and_change_job import emp, pid, uid, next_month
from test_pay_changes import w, raise_to, PAY  # noqa: F401  (the module fixture)

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def inbox(w, n, inst):
    rows = json.loads(w.ok(n, "select coalesce(jsonb_agg(t), '[]') from inbox_my_tasks() t;"))
    return next(r for r in rows if r['bp_instance_id'] == inst)


def logged(w, reader, subject):
    return int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(reader)}' "
                     f"and subject_person_id = '{pid(subject)}' and class = 'compensation'"))


def delegate(w, by, to, types):
    r = w.as_(by, f"select inbox_delegate('{pid(to)}', current_date, current_date + 2, array{types}::text[]);")
    assert r.returncode == 0, r.stderr


def revoke(w, by):
    r = w.as_(by, f"select inbox_revoke_delegation(id) from task_delegation where delegator_person_id = '{pid(by)}' and revoked_at is null;")
    assert r.returncode == 0, r.stderr


def figures(task):
    return json.dumps([task['summary'], task['diff'], task['context'], task['input']])


def test_a_delegate_without_the_grant_sees_no_pay_and_the_approver_reads_it_logged(w):
    # 18 asks for 45's raise (40,500 to 41,500); 6 approves and delegates to 48, who may not read 45's pay.
    r = w.event(18, PAY, raise_to(45, 41500, '2031-02-01'), dry_run=False)
    inst = r['bp_instance_id']
    before6 = logged(w, 6, 45)
    mine = inbox(w, 6, inst)
    assert '41,500' in figures(mine) or '41500' in figures(mine)
    assert logged(w, 6, 45) == before6 + 1
    delegate(w, 6, 48, "['request_compensation_change']")
    try:
        t = inbox(w, 48, inst)
        text = figures(t)
        assert not any(x in text for x in ('41,500', '41500', '40,500', '40500', '%', 'G2')), text
        assert 'hidden' in t['summary'] and t['context'] is None and t['input'] is None
        assert all(x.get('hidden') for x in t['diff'] if x['field'] == 'pay'), t['diff']
        assert logged(w, 48, 45) == 0
        # No number from the request appears anywhere in the row, and the tables give the delegate nothing directly.
        row = json.dumps(t)
        assert not any(v in row for v in ('41500', '41,500', '40500', '40,500', '41500.00')), row
        assert w.ok(48, f"select (select count(*) from bp_task where bp_instance_id = '{inst}') + "
                        f"(select count(*) from bp_instance where id = '{inst}');") == '0'
        # Hidden pay does not stop the decision (or a send back): the delegate decides on the record they may see.
        assert t['on_behalf_of'] == pid(6)
    finally:
        revoke(w, 6)
    w.decide(6, w.task(inst, 'manager_approval'), 'denied')


def test_a_job_change_with_pay_and_a_hire_with_pay_are_hidden_too_and_one_without_pay_is_not(w):
    d = next_month().isoformat()
    job = w.val(f"select job_profile_id from assignment where employment_id = '{emp(46)}' and upper_inf(recorded_during) "
                f"order by lower(valid_during) desc limit 1")
    with_pay = w.event(18, 'change_job', {'employment_id': emp(46), 'effective_date': d, 'job_profile_id': job,
                                          'pay': {'amount': 43500}, 'reason': 'test'}, dry_run=False)['bp_instance_id']
    without = w.event(18, 'change_job', {'employment_id': emp(47), 'effective_date': d, 'fte': 0.8, 'reason': 'test'},
                      dry_run=False)['bp_instance_id']
    w.sql(f"""insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
              values ('{uid('position', 9033)}', 'POS-HR033', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                      'open', daterange('2020-01-01', null)) on conflict do nothing""")
    hire = w.event(7, 'hire', {'person': {'given': 'Pay', 'family': 'Hidden'}, 'position_id': uid('position', 9033),
                               'hire_date': d, 'worker_type': 'employee', 'reason': 'test',
                               'pay': {'amount': 45123, 'currency': 'GBP', 'frequency': 'annual'}}, dry_run=False)['bp_instance_id']
    assert '45,123' in figures(inbox(w, 18, hire)) or '45123' in figures(inbox(w, 18, hire))
    delegate(w, 6, 48, "['change_job']")
    delegate(w, 18, 48, "['hire']")
    try:
        assert 'hidden' in inbox(w, 48, with_pay)['summary']
        assert not any(x in figures(inbox(w, 48, with_pay)) for x in ('43,500', '43500', '42,800', '42800'))
        assert 'hidden' not in inbox(w, 48, without)['summary']
        h = inbox(w, 48, hire)
        assert 'hidden' in h['summary'] and '45,123' not in figures(h) and '45123' not in figures(h)
    finally:
        revoke(w, 6)
        revoke(w, 18)
    for inst in (with_pay, without):
        for step in w.val(f"select string_agg(step_key, ',') from bp_task where bp_instance_id = '{inst}' and status = 'open'").split(','):
            if step:
                who = w.val(f"select assignee_person_id from bp_task where bp_instance_id = '{inst}' and step_key = '{step}' and status = 'open'")
                w.decide(next(k for k in range(1, 100) if pid(k) == who), w.task(inst, step), 'denied')
    w.decide(18, w.task(hire, 'manager_approval'), 'denied')


def test_the_pay_review_is_decided_only_by_a_reader_of_the_pay(w):
    # 45 to 50,000 is above the 10% limit: the manager, then an HR partner's pay review.
    r = w.event(18, PAY, raise_to(45, 50000, '2031-03-01', reason='test'), dry_run=False)
    inst = r['bp_instance_id']
    w.decide(6, w.task(inst, 'manager_approval'))
    who = w.val(f"select assignee_person_id from bp_task where bp_instance_id = '{inst}' and step_key = 'pay_review' and status = 'open'")
    n = next(k for k in (7, 8) if pid(k) == who)
    delegate(w, n, 48, "['request_compensation_change']")
    try:
        assert 'hidden' in inbox(w, 48, inst)['summary']
        for decision in ('approved', 'denied'):
            r = w.as_(48, f"select inbox_decide('{w.task(inst, 'pay_review')}', '{decision}', null);")
            assert r.returncode and 'pay review' in r.stderr, r.stdout + r.stderr
    finally:
        revoke(w, n)
    w.decide(n, w.task(inst, 'pay_review'), 'denied')


def test_a_job_changes_grade_review_is_decided_only_by_a_reader_of_the_pay(w):
    # 18 sets 47's pay far out of grade: the manager approves, and the HR partner's grade review follows.
    d = next_month().isoformat()
    job = w.val(f"select job_profile_id from assignment where employment_id = '{emp(47)}' and upper_inf(recorded_during) "
                f"order by lower(valid_during) desc limit 1")
    inst = w.event(18, 'change_job', {'employment_id': emp(47), 'effective_date': d, 'job_profile_id': job,
                                      'pay': {'amount': 99000}, 'reason': 'test'}, dry_run=False)['bp_instance_id']
    w.decide(6, w.task(inst, 'manager_approval'))
    review = w.task(inst, 'grade_review')
    assert review, w.val(f"select string_agg(step_key || ':' || status, ',') from bp_task where bp_instance_id = '{inst}'")
    who = w.val(f"select assignee_person_id from bp_task where id = '{review}'")
    n = next(k for k in (7, 8) if pid(k) == who)
    delegate(w, n, 48, "['change_job']")
    try:
        for decision in ('approved', 'denied', 'sent_back'):
            r = w.as_(48, f"select inbox_decide('{review}', '{decision}', 'no');")
            assert r.returncode and 'pay review' in r.stderr, (decision, r.stdout + r.stderr)
        # A reassignment would not hand it to 48 either.
        assert w.val(f"select hr_task_take_refusal('{review}', '{pid(48)}')") == "may not read this worker's pay"
    finally:
        revoke(w, n)
    assert w.val(f"select amount from compensation where employment_id = '{emp(47)}' and component = 'base' "
                 f"and upper_inf(recorded_during) and valid_during @> date '{d}'") != '99000.00'
    w.decide(n, review, 'denied')


def test_a_pay_step_nobody_may_decide_is_refused_at_submit(w):
    # With no HR partner over 47, the grade review of a job change with pay outside the grade would fall to the HR
    # owner. Here the HR owner is 50, who holds no role: the dry run says nobody could decide it and the submit is blocked.
    d = next_month().isoformat()
    job = w.val(f"select job_profile_id from assignment where employment_id = '{emp(47)}' and upper_inf(recorded_during) "
                f"order by lower(valid_during) desc limit 1")
    inp = {'employment_id': emp(47), 'effective_date': d, 'job_profile_id': job, 'pay': {'amount': 99000}, 'reason': 'test'}
    hr = "role_code in ('hr_partner', 'hr_admin') and scope = 'all'"
    owner = w.val("select value from approval_setting where key = 'hr_owner_public_id'")
    w.sql(f"""update role_assignment set valid_during = daterange(lower(valid_during), current_date) where {hr};
              update approval_setting set value = (select public_id from person where id = '{pid(50)}') where key = 'hr_owner_public_id'""")
    try:
        p = w.event(18, 'change_job', inp)
        assert p['blocked'] and 'HR-033-NO-PAY-REVIEWER' in {x['rule_id'] for x in p['warnings']}, p['warnings']
        r = w.fail(18, 'change_job', inp, dry_run=False)
        assert 'compensation grant' in r, r
    finally:
        w.sql(f"""update role_assignment set valid_during = daterange(lower(valid_during), null) where {hr};
                  update approval_setting set value = '{owner}' where key = 'hr_owner_public_id'""")
    assert 'HR-033-NO-PAY-REVIEWER' not in {x['rule_id'] for x in w.event(18, 'change_job', inp)['warnings']}


# ---------------------------------------------------------------------------------------------------------------
# HR-034 (migration 0069): the rows of a pay-carrying process are read directly only by its initiator; everyone else
# goes through inbox_my_tasks() or inbox_process_tasks(), which check the compensation grant and log the read.
def process(w, n, inst):
    return json.loads(w.ok(n, f"select coalesce(jsonb_agg(t), '[]') from inbox_process_tasks('{inst}') t;"))


def direct(w, n, inst):
    """What the person can select straight from the two tables, as one string, and the row count."""
    return w.ok(n, f"""select (select count(*) from bp_task where bp_instance_id = '{inst}')
                            + (select count(*) from bp_instance where id = '{inst}')
                         || '|' || coalesce((select string_agg(concat_ws(' ', summary, diff, context, comment), ' ')
                                             from bp_task where bp_instance_id = '{inst}'), '')
                         || '|' || coalesce((select input::text from bp_instance where id = '{inst}'), '');""")


def test_a_fallback_assignee_without_the_grant_reads_no_pay_from_the_tables(w):
    # 1 is the top of the tree and asks for a raise for one of their own reports: the manager step has nobody above
    # to go to, so it falls to the HR owner. Here the HR owner is 50, who holds no role and so no compensation grant.
    sub = int(w.val(f"""select n from generate_series(2, 41) n join worker_current c on c.person_id = md5('person:' || n)::uuid
                        where c.manager_employment_id = '{emp(1)}' and n not in (7, 8) order by n limit 1"""))
    now = float(w.val(f"select amount from compensation where employment_id = '{emp(sub)}' and component = 'base' "
                      f"and upper_inf(recorded_during) and valid_during @> current_date"))
    new = int(now) + 1234
    owner = w.val("select value from approval_setting where key = 'hr_owner_public_id'")
    w.sql(f"update approval_setting set value = (select public_id from person where id = '{pid(50)}') where key = 'hr_owner_public_id'")
    try:
        r = w.event(1, PAY, raise_to(sub, new, '2031-04-01'), dry_run=False)
        inst = r['bp_instance_id']
        task = w.task(inst, 'manager_approval')
        assert w.val(f"select assignee_person_id || ' ' || fallback_reason from bp_task where id = '{task}'").startswith(pid(50)), \
            w.val(f"select assignee_person_id || ' ' || coalesce(fallback_reason, '') from bp_task where id = '{task}'")
        figures_ = (str(new), f'{new:,}', str(int(now)), f'{int(now):,}')
        # The tables give the fallback assignee nothing: no row, so no summary, change list, context or request.
        assert direct(w, 50, inst) == '0||'
        assert w.ok(50, f"select count(*) from rpt_open_tasks where bp_task_id = '{task}';") == '0'
        # The inbox still shows the task, pay hidden, and the process read gives the steps without the figures.
        t = inbox(w, 50, inst)
        assert 'hidden' in t['summary'] and t['context'] is None and t['input'] is None
        rows = process(w, 50, inst)
        assert [(x['step_key'], x['status'], x['carries_pay'], x['pay_shown']) for x in rows] == [('manager_approval', 'open', True, False)]
        assert all(x[c] is None for x in rows for c in ('summary', 'diff', 'context', 'comment', 'input'))
        assert not any(f in json.dumps(rows) + json.dumps(t) for f in figures_)
        assert logged(w, 50, sub) == 0
        # The initiator wrote the request and still reads the rows.
        mine = direct(w, 1, inst)
        assert mine.startswith('2|') and any(f in mine for f in figures_), mine
        # Hidden pay does not stop the manager step.
        w.decide(50, task, 'denied')
        assert direct(w, 50, inst) == '0||'
    finally:
        w.sql(f"update approval_setting set value = '{owner}' where key = 'hr_owner_public_id'")


def test_a_reader_with_the_grant_gets_the_pay_through_a_logged_function_only(w):
    r = w.event(18, PAY, raise_to(46, 43900, '2031-05-01'), dry_run=False)
    inst = r['bp_instance_id']
    # 6 is the assignee and may read 46's pay, but not from the tables.
    assert direct(w, 6, inst) == '0||'
    before = logged(w, 6, 46)
    rows = process(w, 6, inst)
    assert len(rows) == 1 and rows[0]['pay_shown'] and rows[0]['carries_pay']
    assert '43,900' in json.dumps(rows) or '43900' in json.dumps(rows)
    assert rows[0]['input']['request']['pay']['amount'] == 43900
    assert logged(w, 6, 46) == before + 1
    # Someone with no part in the process gets no rows and nothing is logged; an unknown id reads the same.
    assert process(w, 48, inst) == [] and logged(w, 48, 46) == 0
    assert process(w, 48, '00000000-0000-4000-8000-000000000000') == []
    # A delegate of the assignee is involved while the task is open, and sees the steps without the pay.
    delegate(w, 6, 48, "['request_compensation_change']")
    try:
        rows = process(w, 48, inst)
        assert len(rows) == 1 and not rows[0]['pay_shown'] and rows[0]['summary'] is None and rows[0]['input'] is None
        assert '43900' not in json.dumps(rows) and '43,900' not in json.dumps(rows) and logged(w, 48, 46) == 0
    finally:
        revoke(w, 6)
    w.decide(6, w.task(inst, 'manager_approval'), 'denied')
    # Decided: the assignee still has no row, and the logged read still answers.
    assert direct(w, 6, inst) == '0||'
    assert process(w, 6, inst)[0]['status'] == 'denied'


def test_a_past_assignee_and_a_delegate_who_decided_still_read_the_process(w):
    # Review nit on 0069: "an assignee past or present" matched only the current assignee.
    r = w.event(18, PAY, raise_to(46, 43700, '2031-06-01'), dry_run=False)
    inst = r['bp_instance_id']
    task = w.task(inst, 'manager_approval')
    assert w.val(f"select assignee_person_id from bp_task where id = '{task}'") == pid(6)
    # The task moves from 6 to 7 the way 0064 moves a leaver's task: the new owner, and who it came from.
    w.sql(f"update bp_task set assignee_person_id = '{pid(7)}', normal_assignee_person_id = '{pid(6)}' where id = '{task}'")
    try:
        assert w.val(f"select count(*) from inbox_access('{task}', '{pid(6)}') a where a.allowed") == '0'
        before = logged(w, 6, 46)
        rows = process(w, 6, inst)
        assert len(rows) == 1 and rows[0]['assignee_person_id'] == pid(7) and rows[0]['pay_shown']
        assert logged(w, 6, 46) == before + 1 and direct(w, 6, inst) == '0||'
    finally:
        w.sql(f"update bp_task set assignee_person_id = '{pid(6)}', normal_assignee_person_id = null where id = '{task}'")
    # 48 decides for 6 as a delegate; once the delegation is revoked 48 is neither assignee nor able to decide
    # anything open, but decided the step, so still reads the steps: without the pay, and nothing logged.
    delegate(w, 6, 48, "['request_compensation_change']")
    try:
        w.decide(48, task, 'denied')
    finally:
        revoke(w, 6)
    assert w.val(f"select decided_by from bp_task where id = '{task}'") == pid(48)
    rows = process(w, 48, inst)
    assert [(x['step_key'], x['status'], x['pay_shown']) for x in rows] == [('manager_approval', 'denied', False)]
    assert all(x[c] is None for x in rows for c in ('summary', 'diff', 'context', 'comment', 'input'))
    assert not any(f in json.dumps(rows) for f in ('43700', '43,700')) and logged(w, 48, 46) == 0
    assert direct(w, 48, inst) == '0||'
    # Someone the task never named still gets nothing.
    assert process(w, 47, inst) == []


def test_a_process_without_pay_is_read_as_before(w):
    d = next_month().isoformat()
    inst = w.event(18, 'change_job', {'employment_id': emp(47), 'effective_date': d, 'fte': 0.6, 'reason': 'test'},
                   dry_run=False)['bp_instance_id']
    as_owner = w.val(f"""select '2|' || (select string_agg(concat_ws(' ', summary, diff, context, comment), ' ') from bp_task where bp_instance_id = '{inst}')
                         || '|' || (select input::text from bp_instance where id = '{inst}')""")
    # The assignee (6) and the initiator (18) read the rows whole, as under 0009; someone else reads nothing.
    assert direct(w, 6, inst) == as_owner and direct(w, 18, inst) == as_owner
    assert direct(w, 48, inst) == '0||'
    before = w.val("select count(*) from read_log")
    rows = process(w, 6, inst)
    assert len(rows) == 1 and rows[0]['pay_shown'] and not rows[0]['carries_pay'] and rows[0]['summary'] and rows[0]['input']
    assert w.val("select count(*) from read_log") == before
    w.decide(6, w.task(inst, 'manager_approval'), 'denied')
