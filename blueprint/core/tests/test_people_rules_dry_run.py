"""HR-019 (migration 0045): the people-side check rules as live warnings in the Hire and Change Job dry run.

Seed people as in test_hire_and_change_job.py: people 42-48 sit in team 18 under person 18, who reports to person 6;
persons 1-41 hold the manager role over their own org and below; persons 7 and 8 are HR partners for everyone. The
HR-023 cases add a manager of one (P-000212, team 45), a vacant manager seat (team 44), a team of a lead and two
(P-000214, team 46) and a leaver (P-000220, last day 2026-08-31).
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_people_rules_dry_run.py -q
"""
import datetime, json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, emp, next_month, pid, uid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()


def by_public(w, public_id):
    return w.val(f"select id from person where public_id = '{public_id}'")


def emp_of(w, worker_number):
    return w.val(f"select id from employment where worker_number = '{worker_number}'")


def hits(plan, rule=None):
    return [x for x in plan['warnings'] if x.get('source') == 'HR-019' and (rule is None or x['rule_id'] == rule)]


@pytest.fixture(scope='module')
def w():
    name = f'core_hr019_{uuid.uuid4().hex[:10]}'
    login = f'hr019_login_{uuid.uuid4().hex[:8]}'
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
          -- An open Engineer post in team 18, one in team 44 (no manager in its seat) and a job with no grade.
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during) values
            ('{uid('position', 9101)}', 'POS-HR019A', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
             'open', daterange('2020-01-01', null)),
            ('{uid('position', 9102)}', 'POS-HR019B', '{uid('job', 5)}', (select id from org_unit where code = 'SUP-044'),
             '{uid('location', 1)}', 'open', daterange('2020-01-01', null));
          insert into job_profile (id, code, title, job_family, management_level, active)
          values ('{uid('job', 901)}', 'TMP', 'Temporary role', null, 'individual_contributor', true);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          values ('{uid('position', 9103)}', 'POS-HR019C', '{uid('job', 901)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                  'open', daterange('2020-01-01', null));""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def hire(pos=9101, amount=40000, **extra):
    inp = {'person': {'given': 'Grace', 'family': 'Sample', 'work_email': f'g{uuid.uuid4().hex[:6]}@demo.invalid'},
           'position_id': uid('position', pos), 'hire_date': next_month().isoformat(), 'worker_type': 'employee',
           'pay': {'amount': amount, 'currency': 'GBP', 'frequency': 'annual'}}
    inp.update(extra)
    return inp


def test_the_rules_are_loaded_from_the_policy_file_with_the_assessment_thresholds(w):
    rows = {r['rule_id']: r for r in json.loads(w.val("select json_agg(r) from hr_people_rule r"))}
    assert rows['HR019-ORG01-WIDE-SPAN']['params'] == {'max_span': 15}
    assert rows['HR019-RW03-COMPA-RATIO']['params'] == {'min_compa': 0.8, 'max_compa': 1.2}
    assert rows['HR019-RW04-ABOVE-INCUMBENTS']['params'] == {'recent_years': 2}
    assert rows['HR019-DQ01-OVERLAPS-EARLIER-EMPLOYMENT']['severity'] == 'error'
    # The application role reads the rules (a signed-in person) and cannot change them.
    assert w.ok(7, "select count(*) from hr_people_rule;") == str(len(rows))
    assert w.as_(7, "update hr_people_rule set enabled = false;").returncode
    assert w.as_(7, "select hr_load_people_rules('[]');").returncode


def test_a_job_change_that_leaves_a_manager_of_one_warns_and_writes_nothing(w):
    before = w.counts()
    # Team 46 is its lead P-000214 and two reports; moving one of them to team 18 leaves the lead with one.
    p = w.event(7, 'change_job', {'employment_id': emp_of(w, 'W00215'), 'effective_date': next_month().isoformat(),
                                  'position_id': uid('position', 9101)})
    assert w.counts() == before
    h = hits(p, 'HR019-ORG01-MANAGER-OF-ONE')
    assert h and h[0]['check_ref'] == 'ORG-01' and h[0]['severity'] == 'warning' and h[0]['threshold'] == {'span': 1}
    assert 'Team 46' in h[0]['message'] and 'one direct report' in h[0]['message']
    assert h[0]['why_it_matters'] and h[0]['next_step'] and h[0]['assessment_check'] == 'ASM-ORG-02'
    # A warning on its own does not block, and the summary names it.
    assert p['blocked'] is False and 'HR019-ORG01-MANAGER-OF-ONE' in p['summary']
    # The person holds no manager seat, so team 46 keeps its manager.
    assert not hits(p, 'HR019-ORG05-MANAGER-SEAT-VACATED')


def test_a_hire_into_a_team_with_an_empty_manager_seat_warns(w):
    p = w.event(7, 'hire', hire(pos=9102))
    h = hits(p, 'HR019-ORG03-NO-MANAGER')
    assert h and 'Team 44' in h[0]['message'] and h[0]['check_ref'] == 'ORG-03'


def test_moving_the_team_lead_out_vacates_the_seat_and_the_vacancy_load(w):
    # P-000212 holds team 45's manager seat.
    p = w.event(7, 'change_job', {'employment_id': emp_of(w, 'W00212'), 'effective_date': next_month().isoformat(),
                                  'position_id': uid('position', 9101)})
    seat = hits(p, 'HR019-ORG05-MANAGER-SEAT-VACATED')
    assert seat and 'Team 45' in seat[0]['message']
    # Team 45 has two posts; the lead's would be empty: 1 of 2 vacant, above 15%.
    load = hits(p, 'HR019-ORG05-VACANCY-LOAD')
    assert load and load[0]['threshold'] == {'max_vacancy_share': 0.15} and '1 of 2 positions' in load[0]['message']


def test_a_move_inside_one_team_does_not_add_to_its_vacancy_load(w):
    # Person 44 moves to another open Engineer post in their own team 18: one post filled, one emptied.
    w.sql(f"""insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
              values ('{uid('position', 9104)}', 'POS-HR019D', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                      'open', daterange('2020-01-01', null));""")
    w.sql("update hr_people_rule set params = '{\"max_vacancy_share\": 0.01}' where rule_id = 'HR019-ORG05-VACANCY-LOAD';")
    try:
        p = w.event(18, 'change_job', {'employment_id': emp(44), 'effective_date': next_month().isoformat(),
                                       'position_id': uid('position', 9104)})
        assert not hits(p, 'HR019-ORG05-VACANCY-LOAD')
    finally:
        run(os.path.join(CORE, 'migrate.sh'), '-d', w.name)


def test_a_move_that_empties_the_old_team_warns(w):
    d = next_month() + datetime.timedelta(days=40)
    # First P-000213 leaves team 45 (approved), then a dry run moves its lead out on a later date: nobody is left.
    r = w.event(7, 'change_job', {'employment_id': emp_of(w, 'W00213'), 'effective_date': d.isoformat(),
                                  'supervisory_org_id': uid('sup', 18), 'reason': 'team merge'}, dry_run=False)
    for t in json.loads(w.val(f"select json_agg(step_key) from bp_task where bp_instance_id = '{r['bp_instance_id']}' and status = 'open'")):
        task = w.task(r['bp_instance_id'], t)
        approver = w.val(f"select p.public_id from bp_task t join person p on p.id = t.assignee_person_id where t.id = '{task}'")
        w.decide(int(approver[2:]), task)
    assert w.val(f"select status from bp_instance where id = '{r['bp_instance_id']}'") == 'completed'
    p = w.event(7, 'change_job', {'employment_id': emp_of(w, 'W00212'), 'effective_date': (d + datetime.timedelta(days=1)).isoformat(),
                                  'supervisory_org_id': uid('sup', 18)})
    assert hits(p, 'HR019-ORG03-TEAM-LEFT-EMPTY')


def test_a_job_with_an_incomplete_profile_warns(w):
    p = w.event(7, 'hire', hire(pos=9103))
    h = hits(p, 'HR019-JA01-PROFILE-INCOMPLETE')
    assert h and 'job family' in h[0]['message'] and 'pay grade' in h[0]['message'] and h[0]['check_ref'] == 'JA-01'


def test_pay_far_from_the_midpoint_warns(w):
    ok = w.event(7, 'hire', hire(amount=44000))
    assert not hits(ok, 'HR019-RW03-COMPA-RATIO')
    low = w.event(7, 'hire', hire(amount=35000))      # below G2's minimum 36,000: compa-ratio 0.778 against 45,000
    h = hits(low, 'HR019-RW03-COMPA-RATIO')
    assert h and h[0]['threshold'] == {'min_compa': 0.8, 'max_compa': 1.2} and 'below 0.8' in h[0]['message']


def test_a_hire_above_the_incumbent_median_warns_with_figures_for_hr(w):
    p = w.event(7, 'hire', hire(amount=54000))
    h = hits(p, 'HR019-RW04-ABOVE-INCUMBENTS')
    assert h and h[0]['check_ref'] == 'RW-04' and h[0]['threshold'] == {'recent_years': 2}
    assert h[0]['figures']['incumbents'] >= 2 and h[0]['figures']['median_fte_pay'] < 54000
    # The message itself never carries another person's pay (it is copied to the approver's task).
    assert '54,000' not in h[0]['message'] and str(int(h[0]['figures']['median_fte_pay'])) not in h[0]['message']
    assert not hits(w.event(7, 'hire', hire(amount=42000)), 'HR019-RW04-ABOVE-INCUMBENTS')


def test_an_hr_partner_who_cannot_see_the_incumbents_pay_gets_the_same_note_whatever_the_offer(w):
    # Person 43 becomes an HR partner for team 18 only: the incumbent Engineers elsewhere are out of reach. The rule
    # is not evaluated for them, so changing the offer changes nothing they see (no way to search for the median).
    w.sql(f"""insert into role_assignment (position_id, role_code, scope)
              select a.position_id, 'hr_partner', 'org' from assignment a where a.employment_id = '{emp(43)}'
              and upper_inf(a.recorded_during) limit 1;""")
    seen = [hits(w.event(43, 'hire', hire(amount=a)), 'HR019-RW04-ABOVE-INCUMBENTS') for a in (54000, 42000, 36000)]
    assert seen[0] == seen[1] == seen[2] and len(seen[0]) == 1
    h = seen[0][0]
    assert h['withheld'] and h['severity'] == 'info' and 'figures' not in h
    assert 'cannot see' in h['message'] and 'HR can see it' in h['message']
    # Nobody is named: who holds which access is itself restricted.
    assert 'Demo Person' not in h['message'] and 'P-0000' not in h['message']
    # Nor do the hire date or the currency: incumbents' hire dates and pay currency stay hidden.
    later = (next_month() + datetime.timedelta(days=3650)).isoformat()
    for inp in (hire(hire_date=later), dict(hire(), pay={'amount': 54000, 'currency': 'EUR', 'frequency': 'annual'})):
        assert hits(w.event(43, 'hire', inp), 'HR019-RW04-ABOVE-INCUMBENTS') == seen[0]


def test_a_manager_without_the_pay_grant_is_told_who_checks_pay_and_nothing_else(w):
    # Person 6 manages person 18's team from above. A raise for P-000044 to 66,000 puts them above their manager
    # (person 18, 65,100).
    inp = {'employment_id': emp(44), 'effective_date': next_month().isoformat(), 'pay': {'amount': 66000}}
    with_grant = hits(w.event(6, 'change_job', inp), 'HR019-RW04-PAY-INVERSION')
    assert with_grant and with_grant[0]['figures']['manager_fte_pay'] == 65100
    assert '65,100' not in with_grant[0]['message'] and '65100' not in with_grant[0]['message']
    assert not hits(w.event(6, 'change_job', dict(inp, pay={'amount': 50000})), 'HR019-RW04-PAY-INVERSION')
    w.sql("delete from role_class_grant where role_code = 'manager' and class = 'compensation';")
    try:
        high = hits(w.event(6, 'change_job', inp), 'HR019-RW04-PAY-INVERSION')
        low = hits(w.event(6, 'change_job', dict(inp, pay={'amount': 50000})), 'HR019-RW04-PAY-INVERSION')
        assert high == low and len(high) == 1 and high[0]['withheld'] and 'figures' not in high[0]
        assert high[0]['severity'] == 'info' and 'can see it' in high[0]['message'] and '65' not in high[0]['message']
    finally:
        w.sql("insert into role_class_grant values ('manager', 'compensation', 'read') on conflict do nothing;")


def test_a_rehire_that_overlaps_the_earlier_employment_is_a_blocking_dq01_error(w):
    leaver = by_public(w, 'P-000220')       # last day 2026-08-31
    p = w.event(7, 'hire', dict(hire(), person={'person_id': leaver}, hire_date='2026-08-15'))
    h = hits(p, 'HR019-DQ01-OVERLAPS-EARLIER-EMPLOYMENT')
    assert h and h[0]['severity'] == 'error' and h[0]['check_ref'] == 'DQ-01' and p['blocked'] is True
    assert 'cannot submit' in w.fail(7, 'hire', dict(hire(), person={'person_id': leaver}, hire_date='2026-08-15',
                                                     reason='rehire'), dry_run=False)
    # HR-002's own DQ-01 error stays: a job change dated before the hire date blocks.
    q = w.event(18, 'change_job', {'employment_id': emp(44), 'effective_date': '2000-01-01', 'fte': 0.8})
    assert any(x['check_ref'] == 'DQ-01' and x['severity'] == 'error' for x in q['warnings']) and q['blocked']


def test_an_age_below_the_minimum_at_hire_warns(w):
    leaver = by_public(w, 'P-000220')
    w.sql(f"insert into person_statutory (person_id, date_of_birth) values ('{leaver}', date '{TODAY.year - 12}-01-01') "
          "on conflict (person_id) do update set date_of_birth = excluded.date_of_birth;")
    p = w.event(7, 'hire', dict(hire(), person={'person_id': leaver}))
    h = hits(p, 'HR019-DQ01-AGE-AT-HIRE')
    assert h and h[0]['threshold'] == {'min_age_at_hire': 16} and 'needs checking' in h[0]['message']
    assert '16' not in h[0]['message']           # copied to the approver's task: no age in words
    # An HR partner for team 18 only may not read this person's date of birth: the same note either way.
    w.sql(f"""insert into role_assignment (position_id, role_code, scope)
              select a.position_id, 'hr_partner', 'org' from assignment a where a.employment_id = '{emp(43)}'
              and upper_inf(a.recorded_during) and not exists (select 1 from role_assignment r
                where r.position_id = a.position_id and r.role_code = 'hr_partner') limit 1;""")
    young = hits(w.event(43, 'hire', dict(hire(), person={'person_id': leaver})), 'HR019-DQ01-AGE-AT-HIRE')
    w.sql(f"update person_statutory set date_of_birth = date '1990-01-01' where person_id = '{leaver}';")
    adult = hits(w.event(43, 'hire', dict(hire(), person={'person_id': leaver})), 'HR019-DQ01-AGE-AT-HIRE')
    assert young == adult and len(young) == 1 and young[0]['withheld']
    assert not hits(w.event(7, 'hire', dict(hire(), person={'person_id': leaver})), 'HR019-DQ01-AGE-AT-HIRE')


def test_a_new_person_with_the_name_of_someone_on_file_warns(w):
    p = w.event(7, 'hire', dict(hire(), person={'given': 'demo', 'family': 'Person 44'}))
    h = hits(p, 'HR019-DQ01-POSSIBLE-DUPLICATE')
    assert h and 'P-000044' in h[0]['message']
    # Someone who may not read that person learns nothing about whether the name exists.
    w.sql(f"""insert into role_assignment (position_id, role_code, scope)
              select a.position_id, 'hr_partner', 'org' from assignment a where a.employment_id = '{emp(43)}'
              and upper_inf(a.recorded_during) and not exists (select 1 from role_assignment r
                where r.position_id = a.position_id and r.role_code = 'hr_partner') limit 1;""")
    assert not hits(w.event(43, 'hire', dict(hire(), person={'given': 'demo', 'family': 'Person 3'})), 'HR019-DQ01-POSSIBLE-DUPLICATE')
    assert hits(w.event(7, 'hire', dict(hire(), person={'given': 'demo', 'family': 'Person 3'})), 'HR019-DQ01-POSSIBLE-DUPLICATE')


def test_changing_a_threshold_changes_the_dry_run_with_no_code_change(w):
    inp = {'employment_id': emp_of(w, 'W00215'), 'effective_date': next_month().isoformat(), 'position_id': uid('position', 9101)}
    assert not hits(w.event(7, 'change_job', inp), 'HR019-ORG01-WIDE-SPAN')      # team 18: 7 reports plus this one
    w.sql("update hr_people_rule set params = '{\"max_span\": 5}' where rule_id = 'HR019-ORG01-WIDE-SPAN';")
    h = hits(w.event(7, 'change_job', inp), 'HR019-ORG01-WIDE-SPAN')
    assert h and h[0]['threshold'] == {'max_span': 5} and '8 direct reports' in h[0]['message']
    # A rule switched off stays off when migrate.sh reloads the file; the file's threshold comes back.
    w.sql("update hr_people_rule set enabled = false where rule_id = 'HR019-ORG01-MANAGER-OF-ONE';")
    run(os.path.join(CORE, 'migrate.sh'), '-d', w.name)
    assert w.val("select params ->> 'max_span' from hr_people_rule where rule_id = 'HR019-ORG01-WIDE-SPAN'") == '15'
    assert not hits(w.event(7, 'change_job', inp), 'HR019-ORG01-MANAGER-OF-ONE')
    w.sql("update hr_people_rule set enabled = true where rule_id = 'HR019-ORG01-MANAGER-OF-ONE';")
    assert hits(w.event(7, 'change_job', inp), 'HR019-ORG01-MANAGER-OF-ONE')


def test_submitting_past_a_warning_needs_a_reason_and_the_event_records_both(w):
    d = (next_month() + datetime.timedelta(days=70)).isoformat()
    inp = {'employment_id': emp_of(w, 'W00216'), 'effective_date': d, 'position_id': uid('position', 9101)}
    plan = w.event(7, 'change_job', inp)
    ids = sorted(x['rule_id'] for x in hits(plan) if x['severity'] == 'warning')
    assert ids
    err = w.fail(7, 'change_job', inp, dry_run=False)
    assert 'give a reason' in err and ids[0] in err
    r = w.event(7, 'change_job', dict(inp, reason='team merge agreed with the director'), dry_run=False)
    inst = r['bp_instance_id']
    # The approver's task shows the warnings with why they matter.
    ctx = json.loads(w.val(f"select context from bp_task where bp_instance_id = '{inst}' and step_key = 'manager_approval'"))
    assert {f['label'] for f in ctx['figures']} >= set(ids)
    for t in json.loads(w.val(f"select json_agg(step_key) from bp_task where bp_instance_id = '{inst}' and status = 'open'")):
        task = w.task(inst, t)
        approver = w.val(f"select p.public_id from bp_task t join person p on p.id = t.assignee_person_id where t.id = '{task}'")
        w.decide(int(approver[2:]), task)
    e = json.loads(w.val(f"select row_to_json(e) from event_log e where bp_instance_id = '{inst}' and event_type = 'job.changed'"))
    # The reason is the submitter's free text: it is kept in rationale, which erasure can empty (SEC-011, core 0067).
    assert e['reason_code'] == 'free_text' and e['rationale'] == 'team merge agreed with the director'
    assert set(ids) <= set(e['payload']['warnings'])


def test_the_hook_functions_are_not_callable_by_the_application(w):
    for f in ("hr_people_warnings('hire', '{}', null, '{}')", "hr_event_plan_base('hire', '{}', null, false)",
              "hr_event_submit('hire', '{}', true, null)", "hr_people_span(null, current_date, null)",
              "hr_people_on(current_date, null, null)"):
        assert w.as_(7, f"select {f};").returncode, f
    # Every new definer function pins its search path, with pg_temp last.
    bad = w.val("""select string_agg(p.proname, ', ') from pg_proc p
                   where p.proname in ('hr_load_people_rules', 'hr_people_rule_on', 'hr_people_hit', 'hr_people_span',
                                       'hr_people_who_can_see', 'hr_people_withheld', 'hr_people_on',
                                       'hr_people_warnings', 'hr_event_plan', 'hr_event')
                     and not exists (select 1 from unnest(p.proconfig) c where c like 'search_path=%pg_temp')""")
    assert bad in ('', None)


def test_info_only_rule_notes_keep_the_plan_summary(w):
    w.sql("update hr_people_rule set severity = 'info';")
    try:
        p = w.event(7, 'change_job', {'employment_id': emp_of(w, 'W00215'), 'effective_date': next_month().isoformat(),
                                      'position_id': uid('position', 9101)})
        assert hits(p) and p['summary'] and 'HR019-' not in p['summary']
    finally:
        run(os.path.join(CORE, 'migrate.sh'), '-d', w.name)


def test_a_replayed_key_returns_the_first_submission_even_if_the_rules_now_warn(w):
    d = (next_month() + datetime.timedelta(days=90)).isoformat()
    inp = {'employment_id': emp(42), 'effective_date': d, 'pay': {'amount': 46000}}
    w.sql("update hr_people_rule set enabled = false;")
    try:
        first = w.event(18, 'change_job', inp, dry_run=False, key='k-hr019-replay')
    finally:
        w.sql("update hr_people_rule set enabled = true;")
    w.sql("update hr_people_rule set params = '{\"min_compa\": 5, \"max_compa\": 6}' where rule_id = 'HR019-RW03-COMPA-RATIO';")
    w.sql("update hr_people_rule set applies_to = '{hire,change_job}', params = '{\"max_span\": 1}' where rule_id = 'HR019-ORG01-WIDE-SPAN';")
    try:
        assert 'give a reason' in w.fail(18, 'change_job', dict(inp, pay={'amount': 46500}), dry_run=False)
        again = w.event(18, 'change_job', inp, dry_run=False, key='k-hr019-replay')
        assert again['bp_instance_id'] == first['bp_instance_id']
    finally:
        run(os.path.join(CORE, 'migrate.sh'), '-d', w.name)


def test_a_rehire_by_someone_who_cannot_see_the_earlier_employment_is_blocked_whatever_the_date(w):
    leaver = by_public(w, 'P-000220')       # last day 2026-08-31
    w.sql(f"""insert into role_assignment (position_id, role_code, scope)
              select a.position_id, 'hr_partner', 'org' from assignment a where a.employment_id = '{emp(43)}'
              and upper_inf(a.recorded_during) and not exists (select 1 from role_assignment r
                where r.position_id = a.position_id and r.role_code = 'hr_partner') limit 1;""")
    seen = [hits(w.event(43, 'hire', dict(hire(), person={'person_id': leaver}, hire_date=d)),
                 'HR019-DQ01-OVERLAPS-EARLIER-EMPLOYMENT') for d in ('2026-08-15', next_month().isoformat())]
    assert seen[0] == seen[1] and seen[0][0]['severity'] == 'error' and '2026' not in seen[0][0]['message']
    assert 'HR can see it' in seen[0][0]['message'] and 'Demo Person' not in seen[0][0]['message']
    # Someone who can see it is blocked only when the dates overlap.
    assert not hits(w.event(7, 'hire', dict(hire(), person={'person_id': leaver})), 'HR019-DQ01-OVERLAPS-EARLIER-EMPLOYMENT')


def test_team_counts_fall_back_to_today_when_the_caller_cannot_read_everyone_counted(w):
    far = '2031-01-01'
    # No session person: nobody is readable, so a manager with reports is counted on today.
    assert w.val(f"select hr_people_on(date '{far}', array['{emp(18)}'::uuid], null)") == TODAY.isoformat()
    assert w.val(f"select hr_people_on(date '{far}', '{{}}', '{{}}')") == far
