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
