"""HR-013 slice 2 (migration 0077): a candidate already on file is matched to that person, and a candidate's
application is covered by erasure and retention. A match nobody has read opens a review in the HR inbox and holds
the hire until it is decided.

Seed as in test_hire_and_change_job.py. Person 20 is a recruiter over team 18 with no other role; person 8 is an HR
partner for everyone and a recruiter for everyone; person 7 is an HR partner for everyone; person 5 is a privacy
officer. Person 220 is a former employee in the seed and is given a government id here; person 47 is made one here
(left a year ago) and given a personal email.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_application_match.py -q
"""
import datetime, json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, pid, uid, next_month
from test_person_erasure import found
from test_requisition_application import call, refused, cand

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
REC, BOTH, HRP, PRIV, PLAIN, FORMER_ID, FORMER_MAIL, ON_FILE = 20, 8, 7, 5, 45, 220, 47, 46
MAIL2 = 'second.address@example.test'
START = next_month().isoformat()
NINO = 'QQ654321A'
MAIL = 'former.colleague@example.test'
TOKEN = 'Wqxrejectedtoken'
REASON = 'candidate asked for erasure; retention period has ended'


@pytest.fixture(scope='module')
def w():
    name = f'core_hr013b_{uuid.uuid4().hex[:10]}'
    login = f'hr013b_login_{uuid.uuid4().hex[:8]}'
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
          select a.position_id, r.role, 'all' from assignment a join employment e on e.id = a.employment_id
          cross join (values ('{pid(7)}'::uuid, 'hr_partner'), ('{pid(8)}'::uuid, 'hr_partner'), ('{pid(8)}'::uuid, 'recruiter'),
                             ('{pid(PRIV)}'::uuid, 'privacy_officer')) r (person, role)
          where e.person_id = r.person and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope, org_unit_id)
          select a.position_id, 'recruiter', 'org_subtree', '{uid('sup', 18)}' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(REC)}' and upper_inf(a.recorded_during);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          select md5('position:' || n)::uuid, 'POS-HR013-' || n, '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open',
                 daterange('2020-01-01', null) from generate_series(9021, 9022) n;
          update employment set status = 'terminated', termination_date = current_date - interval '1 year'
           where person_id = '{pid(FORMER_MAIL)}';
          insert into person_identity (person_id, id_type, id_value, country) values ('{pid(FORMER_ID)}', 'NINO', '{NINO}', 'GB');
          insert into person_contact (person_id, personal_email) values ('{pid(FORMER_MAIL)}', '{MAIL}'), ('{pid(ON_FILE)}', '{MAIL2}')
            on conflict (person_id) do update set personal_email = excluded.personal_email;""")
        w.reqs = []
        for n in (9021, 9022):
            rid = call(w, BOTH, f"requisition_open('{uid('position', n)}', 'Engineer {n}')")
            call(w, BOTH, f"requisition_set_pay_range('{rid}', 38000, 60000, 'GBP', 'annual')")
            call(w, BOTH, f"requisition_move('{rid}', 'posted')")
            w.reqs.append(rid)
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def to_ready(w, who, a, amount=44000):
    call(w, who, f"application_set_offer('{a}', {amount}, 'GBP', 'annual', '{START}')")
    call(w, who, f"application_move('{a}', 'offer')")
    call(w, who, f"application_move('{a}', 'offer_accepted')")
    return json.loads(call(w, who, f"application_move('{a}', 'ready_for_hire')"))


def test_a_government_id_of_a_former_employee_prompts_a_match_and_accepting_rehires_the_same_person(w):
    req, former = w.reqs[0], pid(FORMER_ID)
    c = cand(given='Returning', family='Colleague', email='returning.colleague@example.test', id_type='nino', id_value='qq 65 43 21 a')
    people, apps = w.val('select count(*) from person'), w.val('select count(*) from application')
    reads = w.val(f"select count(*) from read_log where subject_person_id = '{former}' and class = 'gov_id'")
    # Someone who may read government ids is prompted, and nothing is written until they answer.
    out = json.loads(call(w, BOTH, f"application_receive('{req}', {c})"))
    assert out['match_required'] and len(out['matches']) == 1, out
    m = out['matches'][0]
    assert m['person_id'] == former and m['matched_on'] == ['government_id'] and m['former_employee'] is True and m['employed_now'] is False
    assert (w.val('select count(*) from person'), w.val('select count(*) from application')) == (people, apps)
    # Showing the match is a read of the government id class, and is logged as one.
    assert int(w.val(f"select count(*) from read_log where subject_person_id = '{former}' and class = 'gov_id'")) > int(reads)
    # Only a person they were shown can be accepted.
    assert 'not a match you were shown' in refused(w, BOTH, f"application_receive('{req}', {c}, {cand(person_id=pid(44))})")
    got = json.loads(call(w, BOTH, f"application_receive('{req}', {c}, {cand(person_id=former)})"))
    assert got['person_id'] == former and not got['new_person']
    assert w.val('select count(*) from person') == people
    # The offer becomes the hire of that same person: the earlier employment is checked and stays in view.
    # (The offer is above the grade, so an HR partner decides last. The approved hire is applied in the last approver's
    # session, and HR-019 refuses a rehire there when that person may not read the earlier employment.)
    plan = to_ready(w, BOTH, got['application_id'], 56000)['hire']
    assert not plan['blocked'] and plan['person']['person_id'] == former, plan
    assert [x['step_key'] for x in plan['route']] == ['manager_approval', 'grade_review']
    rules = [x['rule_id'] for x in plan['warnings'] if x.get('source') == 'HR-019' and x['severity'] == 'warning']
    reason = "'returning colleague, agreed with the hiring manager'" if rules else 'null'
    inst = json.loads(call(w, BOTH, f"application_hire('{got['application_id']}', false, {reason})"))['bp_instance_id']
    while w.val(f"select status from bp_instance where id = '{inst}'") == 'in_progress':
        t = w.val(f"select id from bp_task where bp_instance_id = '{inst}' and status = 'open' order by step_key desc limit 1")
        r = w.session(w.val(f"select assignee_person_id from bp_task where id = '{t}'"), f"select inbox_decide('{t}', 'approved', null);")
        assert r.returncode == 0, r.stderr
    assert w.val(f"select status || ' ' || person_id from application where id = '{got['application_id']}'") == f'hired {former}'
    # One person, two employments: the new one and the earlier one, which an HR partner still reads.
    seen = call(w, HRP, f"string_agg(status, ',' order by hire_date) from employment where person_id = '{former}'")
    assert seen in ('terminated,pre_hire', 'terminated,active'), seen
    assert w.val(f"select count(distinct original_hire_date) from employment where person_id = '{former}'") == '1'
    assert w.val(f"""select e.person_id from application a join employment e on e.id = a.employment_id
                     where a.id = '{got['application_id']}'""") == former


def test_a_match_the_caller_cannot_read_changes_nothing_in_their_answer_and_waits_for_someone_who_can(w):
    req, former = w.reqs[1], pid(FORMER_MAIL)
    # The recruiter reads no contact data and no employment record of the former employee.
    assert call(w, REC, f"count(*) from person_contact where person_id = '{former}'") == '0'
    plain = json.loads(call(w, REC, f"application_receive('{req}', {cand(given='Nobody', family='Onfile', email='nobody.onfile@example.test')})"))
    blind = json.loads(call(w, REC, f"application_receive('{req}', {cand(given='Former', family='Colleague', email=MAIL.upper())})"))
    # Same answer as a candidate with no match: same keys, a new person, an application.
    assert set(blind) == set(plain) and blind['new_person'] and plain['new_person'] and blind['status'] == plain['status'] == 'applied'
    assert 'match_required' not in blind and blind['person_id'] != former
    a = blind['application_id']
    # The match waits where the recruiter cannot read it, and they cannot decide it or tell it from no match.
    assert call(w, REC, 'count(*) from application_match') == '0'
    msg = 'no pending match'
    assert msg in refused(w, REC, f"application_match_decide('{a}', '{former}', true)")
    assert msg in refused(w, REC, f"application_match_decide('{plain['application_id']}', '{former}', true)")
    assert msg in refused(w, PLAIN, f"application_match_decide('{a}', '{former}', true)")
    # An HR partner, who reads contact data, sees it; an agent session for them decides nothing.
    assert call(w, HRP, f"string_agg(basis || ' ' || status, ',') from application_match where application_id = '{a}'") == 'personal_email pending'
    assert 'not by an agent' in refused(w, HRP, f"application_match_decide('{a}', '{former}', true)", agent='test-agent')
    # It is in the HR inbox too; deciding it with application_match_decide closes that review.
    review = w.val(f"select distinct review_instance_id from application_match where application_id = '{a}'")
    assert w.val(f"select status from bp_task where bp_instance_id = '{review}'") == 'open'
    out = json.loads(call(w, HRP, f"application_match_decide('{a}', '{former}', true)"))
    assert out['accepted'] and out['person_id'] == former
    assert w.val(f"select person_id from application where id = '{a}'") == former
    assert w.val(f"select t.status || ' ' || i.status from bp_task t join bp_instance i on i.id = t.bp_instance_id where i.id = '{review}'") \
        == 'cancelled cancelled'
    assert msg in refused(w, HRP, f"application_match_decide('{a}', '{former}', false)")
    # The person row made for the candidate is not directory data.
    assert call(w, PLAIN, f"count(*) from person where id = '{blind['person_id']}'") == '0'
    assert call(w, HRP, f"count(*) from person where id = '{blind['person_id']}'") == '1'
    # A rehire's dates are checked against an employment the recruiter cannot read (HR-019), so their dry run is
    # blocked and says who can; the HR partner runs the same hire from the same offer, nothing typed again.
    plan = to_ready(w, REC, a)['hire']
    assert plan['blocked'] and any('rehire' in x['message'] for x in plan['warnings']), plan
    hr_plan = json.loads(call(w, HRP, f"application_hire('{a}', true)"))
    assert not hr_plan['blocked'] and hr_plan['person']['person_id'] == former and hr_plan['effective_date'] == START
    assert float(hr_plan['pay']['amount']) == 44000
    # An HR partner reaches an application only when it is ready for hire, and only to hire.
    assert 'in your recruiter scope' in refused(w, HRP, f"application_hire('{plain['application_id']}', true)")
    assert call(w, HRP, 'count(*) from application') == '0'


def test_a_work_email_match_is_directory_data_and_says_nothing_about_employment(w):
    req = w.reqs[1]
    mail = w.val(f"select work_email from person where id = '{pid(44)}'")
    c = cand(given='Same', family='Address', email=mail)
    out = json.loads(call(w, REC, f"application_receive('{req}', {c})"))
    assert out['match_required'] and out['matches'][0]['person_id'] == pid(44) and out['matches'][0]['matched_on'] == ['work_email']
    assert out['matches'][0]['former_employee'] is None          # the recruiter does not read employment records
    assert 'match answer' in refused(w, REC, f"application_receive('{req}', {c}, {cand(nobody=True)})")
    got = json.loads(call(w, REC, f"application_receive('{req}', {c}, {cand(none=True)})"))
    assert got['new_person'] and got['person_id'] != pid(44)
    assert w.val(f"select string_agg(basis || ' ' || status, ',') from application_match where application_id = '{got['application_id']}'") \
        == 'work_email dismissed'


def plan_of(w, person):
    return json.loads(w.ok(PRIV, f"select core_erase_plan('person', '{person}');"))


def test_a_rejected_candidate_is_kept_for_the_retention_period_then_erased_with_nothing_left(w):
    req = w.reqs[1]
    got = json.loads(call(w, REC, f"application_receive('{req}', {cand(given=TOKEN, family='Applicant', email=TOKEN.lower() + '@example.test', id_type='NINO', id_value='QQ111111B')})"))
    a, person = got['application_id'], got['person_id']
    call(w, REC, f"application_set_offer('{a}', 41777, 'GBP', 'annual', '{START}')")
    # An open application holds the erasure.
    p = plan_of(w, person)
    assert not p['erasable'] and [h['hold'] for h in p['holds']] == ['open_application'], p
    call(w, REC, f"application_move('{a}', 'rejected', 'not_selected')")
    # Rejected: kept for the candidate retention period (6 months, security/privacy/retention.csv).
    p = plan_of(w, person)
    assert not p['erasable'] and [h['hold'] for h in p['holds']] == ['candidate_retention'], p
    assert '6 months' in p['holds'][0]['why']
    assert w.val('select core_retention_candidate_months()') == '6'
    r = w.as_(PRIV, f"select core_erase('person', '{person}', '{REASON}', '{p['token']}');")
    assert r.returncode and 'held' in r.stderr
    w.sql(f"update application set closed_at = now() - interval '5 months 20 days' where id = '{a}'")
    assert not plan_of(w, person)['erasable']
    w.sql(f"update application set closed_at = now() - interval '6 months 2 days' where id = '{a}'")
    p = plan_of(w, person)
    assert p['erasable'] and p['counts']['applications'] == 1 and p['counts']['person_details'] == 2, p
    assert found(w, TOKEN) and found(w, '41777')
    # Only a privacy officer, never the recruiter, and never through the unwrapped function.
    assert 'only a privacy officer' in w.as_(REC, f"select core_erase_plan('person', '{person}');").stderr
    r = w.as_(PRIV, f"select core_erase_base('person', '{person}', '{REASON}', '{p['token']}');")
    assert r.returncode and 'permission denied' in r.stderr
    out = json.loads(w.ok(PRIV, f"select core_erase('person', '{person}', '{REASON}', '{p['token']}');"))
    assert out['counts']['applications'] == 1
    # Nothing of the candidate is left: no name, email, government id or offer, in any table.
    for needle in (TOKEN, '41777', 'QQ111111B'):
        assert found(w, needle) == '', (needle, found(w, needle))
    assert w.val(f"select count(*) from application where id = '{a}' or person_id = '{person}'") == '0'
    assert w.val(f"select preferred_name from person where id = '{person}'") == 'Erased person'
    assert w.val(f"""select string_agg(distinct payload::text, ',') from event_log
                     where subject_type = 'application' and subject_id = '{a}'""") == '{"erased": true}'
    assert plan_of(w, person)['holds'][0]['hold'] == 'already_erased'
    # The requisition and the other candidates' applications are untouched.
    assert int(w.val(f"select count(*) from application where requisition_id = '{req}'")) >= 2
    assert w.val("select count(*) from core_erasure_problems()") == '0'


def inbox(w, who):
    return json.loads(call(w, who, "coalesce(jsonb_agg(jsonb_build_object('task', t.task_id, 'inst', t.bp_instance_id, 'summary', t.summary)), '[]') "
                                   "from inbox_my_tasks() t where t.bp_type = 'application_match'"))


def test_a_pending_match_goes_to_the_hr_inbox_and_holds_the_hire_until_it_is_decided(w):
    """A match the recruiter cannot read used to wait unseen while the recruiter hired the duplicate person."""
    req, on_file = w.reqs[1], pid(ON_FILE)
    on_file_id, on_file_name = w.val(f"select public_id || '|' || preferred_name from person where id = '{on_file}'").split('|')
    plain = json.loads(call(w, REC, f"application_receive('{req}', {cand(given='Unmatched', family='Newcomer', email='unmatched.newcomer@example.test')})"))
    blind = json.loads(call(w, REC, f"application_receive('{req}', {cand(given='Second', family='Address', email=MAIL2)})"))
    a = blind['application_id']
    assert set(blind) == set(plain) and blind['new_person'] and 'match_required' not in blind
    # Somebody is told: one review, about the person on file, in the HR partners' inbox. It names the person on file
    # by their number and says nothing of the candidate.
    review = w.val(f"select distinct review_instance_id from application_match where application_id = '{a}' and status = 'pending'")
    assert w.val(f"select bp_type || ' ' || subject_type || ' ' || subject_id || ' ' || status || ' ' || (initiator_person_id is null) from bp_instance where id = '{review}'") \
        == f'application_match person {on_file} in_progress true'
    assert w.val(f"select count(*) from application_match where application_id = '{plain['application_id']}'") == '0'
    mine = [t for t in inbox(w, HRP) if t['inst'] == review]
    assert len(mine) == 1 and on_file_id in mine[0]['summary'] and 'Second' not in mine[0]['summary'], mine
    task = mine[0]['task']
    assert [t for t in inbox(w, BOTH) if t['inst'] == review], 'every HR partner who reaches the person on file sees it'
    # The recruiter sees none of it: no process, no task, no match, and nothing in their inbox.
    assert call(w, REC, f"(select count(*) from bp_instance where id = '{review}') + (select count(*) from bp_task where bp_instance_id = '{review}') "
                        f"+ (select count(*) from application_match where application_id = '{a}')") == '0'
    assert inbox(w, REC) == [] and inbox(w, PLAIN) == []
    assert 'no open task' in refused(w, REC, f"inbox_decide('{task}', 'denied', null)")
    # They go to ready for hire exactly as with no match: the dry run is the candidate's, not blocked.
    ready, ready_plain = to_ready(w, REC, a), to_ready(w, REC, plain['application_id'])
    assert set(ready) == set(ready_plain) and set(ready['hire']) == set(ready_plain['hire'])
    assert not ready['hire']['blocked'] and ready['hire']['person']['person_id'] == blind['person_id']
    assert json.loads(call(w, REC, f"application_hire('{a}', true)"))['dry_run']
    call(w, REC, f"application_move('{plain['application_id']}', 'withdrawn', 'candidate_withdrew')")
    # The submit is held, for the recruiter and for an HR partner, by a sentence that names nobody. hr_event refuses
    # the recruiter as ever (they submit with application_hire); the HR partner's direct hr_event is checked below.
    rules = [x['rule_id'] for x in ready['hire']['warnings'] if x.get('source') == 'HR-019' and x['severity'] == 'warning']
    reason = "'agreed with the hiring manager'" if rules else 'null'
    for who in (REC, HRP):
        err = refused(w, who, f"application_hire('{a}', false, {reason})")
        assert 'HR has a check to finish' in err, err
        for secret in (on_file, on_file_id, on_file_name, 'match', MAIL2, 'email'):
            assert secret not in err, (secret, err)
    inp = json.loads(w.val(f"select application_hire_input('{a}')"))
    assert 'submits it with application_hire' in w.fail(REC, 'hire', {**inp, 'reason': 'x'}, dry_run=False, key=str(uuid.uuid4()))
    # An HR partner may start any hire with hr_event. In review one submitted the application's own input there and
    # opened a hire of the record made for the candidate while the match was pending. It is held with the same
    # sentence, for that position or any input naming that person; the dry run is as it was.
    for extra in ({}, {'hire_date': (datetime.date.fromisoformat(START) + datetime.timedelta(days=7)).isoformat()}):
        err = w.fail(HRP, 'hire', {**inp, **extra, 'reason': 'sent directly'}, dry_run=False, key=str(uuid.uuid4()))
        assert 'HR has a check to finish' in err, err
        for secret in (on_file, on_file_id, on_file_name, 'match', MAIL2, 'email'):
            assert secret not in err, (secret, err)
    assert json.loads(call(w, HRP, f"hr_event('hire', '{json.dumps(inp)}'::jsonb, true, null)"))['dry_run']
    assert w.val(f"select (hire_instance_id is null)::text || ' ' || status from application where id = '{a}'") == 'true ready_for_hire'
    assert w.val(f"select count(*) from bp_instance where bp_type = 'hire' and input -> 'request' -> 'person' ->> 'person_id' = '{blind['person_id']}'") == '0'
    # An agent for the HR partner decides nothing; the HR partner says it is someone else, and the hold is gone.
    assert 'agent' in refused(w, HRP, f"inbox_decide('{task}', 'denied', null)", agent='test-agent')
    out = json.loads(call(w, HRP, f"inbox_decide('{task}', 'denied', null)"))
    assert out['process_status'] == 'denied'
    assert w.val(f"select string_agg(status || ' ' || decided_by, ',') from application_match where application_id = '{a}'") == f'dismissed {pid(HRP)}'
    assert w.val(f"""select payload ->> 'accepted' from event_log where event_type = 'application.match_decided' and subject_id = '{a}'""") == 'false'
    assert w.val(f"select person_id from application where id = '{a}'") == blind['person_id']
    sub = json.loads(call(w, REC, f"application_hire('{a}', false, {reason})"))
    assert sub['status'] == 'in_progress' and w.val(f"select hire_instance_id from application where id = '{a}'") == sub['bp_instance_id']

    # Approving the review accepts the match: the application, with its offer, moves to the person on file.
    c2 = cand(given='Third', family='Address', email=MAIL2.upper())
    third = json.loads(call(w, REC, f"application_receive('{req}', {c2})"))
    b = third['application_id']
    call(w, REC, f"application_set_offer('{b}', 43000, 'GBP', 'annual', '{START}')")
    open_reviews = [t for t in inbox(w, HRP) if w.val(f"select input ->> 'application_id' from bp_instance where id = '{t['inst']}'") == b]
    # The earlier candidate's own person row shares the address, so there are two people to compare with.
    assert len(open_reviews) == 2, open_reviews
    task2 = next(t['task'] for t in open_reviews if on_file_id in t['summary'])
    # A match is not accepted while a hire of the record made for the candidate is open, whoever opened it: the
    # application would move to the person on file and leave that hire making a second record of them. Such a hire
    # cannot be opened while the match is pending (above), so one is put there as if it had been opened before the
    # match was found: the match rows are set aside, the HR partner submits the hire, and the rows are put back.
    inp2 = json.loads(w.val(f"select application_hire_input('{b}')"))
    w.sql(f"create table hr013_match_was as select * from application_match where application_id = '{b}'; "
          f"delete from application_match where application_id = '{b}'")
    w.sql(f"""insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
              values ('{uid('position', 9023)}', 'POS-HR013-9023', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open',
                      daterange('2020-01-01', null))""")
    stray = w.event(HRP, 'hire', {**inp2, 'position_id': uid('position', 9023), 'reason': 'opened before the match was found'},
                    dry_run=False, key=str(uuid.uuid4()))
    w.sql("insert into application_match select * from hr013_match_was; drop table hr013_match_was")
    assert stray['status'] == 'in_progress' and w.val(
        f"select input -> 'request' -> 'person' ->> 'person_id' from bp_instance where id = '{stray['bp_instance_id']}'") == third['person_id']
    for q in (f"inbox_decide('{task2}', 'approved', null)", f"application_match_decide('{b}', '{on_file}', true)"):
        assert 'a hire of the record made for this candidate is open' in refused(w, HRP, q), q
    assert w.val(f"select person_id || ' ' || (select count(*) from application_match where application_id = '{b}' and status = 'pending') "
                 f"from application where id = '{b}'") == f"{third['person_id']} 2"
    assert w.val(f"select status from bp_task where id = '{task2}'") == 'open'
    # Once that hire is no longer open the match is accepted as before.
    w.sql(f"update bp_task set status = 'cancelled' where bp_instance_id = '{stray['bp_instance_id']}' and status = 'open'; "
          f"update bp_instance set status = 'cancelled' where id = '{stray['bp_instance_id']}'")
    assert json.loads(call(w, HRP, f"inbox_decide('{task2}', 'approved', null)"))['process_status'] == 'approved'
    assert w.val(f"select person_id from application where id = '{b}'") == on_file
    assert w.val(f"select amount::int || ' ' || person_id from application_offer where application_id = '{b}'") == f'43000 {on_file}'
    assert w.val(f"select string_agg(distinct status, ',' order by status) from application_match where application_id = '{b}'") == 'accepted,dismissed'
    # The other review of that application is settled with it: nothing is left open.
    assert w.val(f"""select count(*) from bp_task t join bp_instance i on i.id = t.bp_instance_id
                     where i.bp_type = 'application_match' and i.input ->> 'application_id' = '{b}' and t.status = 'open'""") == '0'
    assert [t for t in inbox(w, HRP) if w.val(f"select input ->> 'application_id' from bp_instance where id = '{t['inst']}'") == b] == []
    call(w, REC, f"application_move('{b}', 'withdrawn', 'candidate_withdrew')")
