"""HR-013 (migration 0072): requisitions and applications, and an accepted offer carried into Hire on one person record.
The offered pay is pay data in application_offer and each read of it is logged (SEC-008); nobody can list the
candidates hidden from them; a recruiter submits a hire only through application_hire.

Seed as in test_hire_and_change_job.py: persons 1-41 manage their own org and below, 7 and 8 are HR partners for
everyone. Here person 20 is a recruiter over team 18 (and below), person 21 a recruiter over team 19.
POS-HR013 is an open Engineer position (grade G2, 36,000 to
54,000 GBP a year) in team 18; POS-HR013B is one in team 19.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_requisition_application.py -q
"""
import json, os, re, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, pid, uid, next_month

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
REC, OTHER, HRP, PLAIN, MGR = 20, 21, 7, 45, 18
POS, POS_B = uid('position', 9013), uid('position', 9014)
START = next_month().isoformat()


@pytest.fixture(scope='module')
def w():
    name = f'core_hr013_{uuid.uuid4().hex[:10]}'
    login = f'hr013_login_{uuid.uuid4().hex[:8]}'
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
          insert into role_assignment (position_id, role_code, scope, org_unit_id)
          select a.position_id, 'recruiter', 'org_subtree', r.org from assignment a join employment e on e.id = a.employment_id
          join (values ('{pid(REC)}'::uuid, '{uid('sup', 18)}'::uuid), ('{pid(OTHER)}'::uuid, '{uid('sup', 19)}'::uuid)) r (person, org)
            on r.person = e.person_id
          where upper_inf(a.recorded_during);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          values ('{POS}', 'POS-HR013', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null)),
                 ('{POS_B}', 'POS-HR013B', '{uid('job', 5)}', '{uid('sup', 19)}', '{uid('location', 1)}', 'open', daterange('2020-01-01', null));""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def call(w, who, q, agent=None):
    r = w.session(pid(who), f'select {q};', agent=agent)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''


def refused(w, who, q, agent=None):
    r = w.session(pid(who), f'select {q};', agent=agent)
    assert r.returncode != 0, r.stdout
    return r.stderr


def cand(**kw):
    return "'" + json.dumps(kw) + "'::jsonb"


@pytest.fixture(scope='module')
def req(w):
    """A posted requisition for POS-HR013, opened by the recruiter of team 18."""
    rid = call(w, REC, f"requisition_open('{POS}', 'Engineer, team 18')")
    call(w, REC, f"requisition_set_pay_range('{rid}', 38000, 50000, 'GBP', 'annual')")
    call(w, REC, f"requisition_move('{rid}', 'posted')")
    return rid


@pytest.fixture(scope='module')
def app(w, req):
    """A new candidate's application to it."""
    return json.loads(call(w, REC, f"application_receive('{req}', {cand(given='Zelda', family='Quillfeather', email='zelda.quillfeather@example.test')})"))


def test_a_requisition_without_a_pay_range_cannot_be_posted_and_the_refusal_names_it(w):
    rid = call(w, OTHER, f"requisition_open('{POS_B}', 'Engineer, team 19')")
    err = refused(w, OTHER, f"requisition_move('{rid}', 'posted')")
    assert 'has no pay range' in err
    for part in ('pay_min', 'pay_max', 'pay_currency', 'pay_frequency'):
        assert part in err, err
    assert w.val(f"select status from requisition where id = '{rid}'") == 'draft'
    # The table holds a posted row to it too, whoever writes.
    r = w.sql(f"update requisition set status = 'posted' where id = '{rid}'", check=False)
    assert r.returncode != 0 and 'requisition_posted_has_pay_range' in r.stderr
    # With the range it posts; every signed-in person reads a posted requisition, a draft only its recruiters.
    assert call(w, PLAIN, f"count(*) from requisition where id = '{rid}'") == '0'
    call(w, OTHER, f"requisition_set_pay_range('{rid}', 38000, 50000, 'GBP', 'annual')")
    assert json.loads(call(w, OTHER, f"requisition_move('{rid}', 'posted')"))['status'] == 'posted'
    assert call(w, PLAIN, f"count(*) from requisition where id = '{rid}'") == '1'
    # Only a recruiter whose scope reaches the position opens or changes one; the application role writes neither table.
    assert 'in your recruiter scope' in refused(w, REC, f"requisition_move('{rid}', 'closed')")
    assert 'in your recruiter scope' in refused(w, OTHER, f"requisition_open('{POS}', 'Not mine')")
    assert 'in your recruiter scope' in refused(w, HRP, f"requisition_open('{POS}', 'Not a recruiter')")
    for q in (f"insert into requisition (public_id, position_id, title, created_by) values ('REQ-999999', '{POS}', 'x', '{pid(OTHER)}')",
              f"update requisition set title = 'x' where id = '{rid}'", f"delete from requisition where id = '{rid}'",
              f"update application set status = 'hired'", "delete from application"):
        r = w.session(pid(OTHER), q + ';')
        assert r.returncode != 0 and 'permission denied' in r.stderr, q


PAY_HISTORY = re.compile(r'(salary|wage|earning|remuneration|compensation|(^|_)pay(_|$)).*(history|previous|prior|current|last|former|past|expect)'
                         r'|(history|previous|prior|current|last|former|past|expect).*(salary|wage|earning|remuneration|compensation|(^|_)pay(_|$))'
                         r'|^(salary|wage|wages|earnings|remuneration)$')
CANDIDATE_TABLES = ('application', 'application_offer', 'requisition', 'person', 'person_contact', 'person_identity', 'person_statutory',
                    'person_special_category', 'person_relationship', 'person_pronouns')


def test_candidate_and_application_records_have_no_pay_history_field(w):
    """HR-013: fails when a column that looks like what a candidate earns or earned elsewhere is added."""
    # The pattern catches the usual names, so the check is not vacuous.
    for name in ('current_salary', 'salary_history', 'previous_pay', 'pay_history', 'expected_salary', 'last_wage', 'prior_compensation',
                 'salary'):
        assert PAY_HISTORY.search(name), name
    for name in ('offer_amount', 'amount', 'currency', 'frequency', 'offer_start_date', 'pay_min', 'pay_max', 'pay_currency', 'pay_frequency', 'personal_email', 'applied_at'):
        assert not PAY_HISTORY.search(name), name
    cols = w.val(f"""select string_agg(table_name || '.' || column_name, ' ') from information_schema.columns
                     where table_schema = current_schema() and table_name in {CANDIDATE_TABLES}""").split()
    assert {c.split('.')[0] for c in cols} == set(CANDIDATE_TABLES)
    bad = [c for c in cols if PAY_HISTORY.search(c.split('.')[1])]
    assert bad == [], f'pay history on a candidate or application record: {bad}'
    # The only pay columns of an application are the offer this employer makes, in the table of the compensation class.
    assert sorted(c for c in cols if c.startswith('application') and re.search(r'amount|pay|salary|currency|frequency', c)) \
        == ['application_offer.amount', 'application_offer.currency', 'application_offer.frequency']
    assert w.val("select string_agg(table_name || ' ' || class, ',' order by table_name) from sensitivity_register "
                 "where table_name in ('application', 'application_offer')") == 'application employment,application_offer compensation'
    # And a new column with such a name is caught: the same query on a copy of the table with one added.
    probe = w.val("""begin; alter table application add column current_salary numeric;
                     select string_agg(column_name, ' ') from information_schema.columns where table_name = 'application'; rollback;""").split()
    assert [c for c in probe if PAY_HISTORY.search(c)] == ['current_salary']


def test_the_candidate_is_a_person_from_the_first_application_and_no_pay_history_is_taken(w, req, app):
    assert app['new_person'] and app['status'] == 'applied'
    assert w.val(f"select preferred_name from person where id = '{app['person_id']}'") == 'Zelda Quillfeather'
    assert w.val(f"select personal_email from person_contact where person_id = '{app['person_id']}'") == 'zelda.quillfeather@example.test'
    assert w.val(f"select person_id from application where id = '{app['application_id']}'") == app['person_id']
    # A salary cannot ride in the input.
    err = refused(w, REC, f"application_receive('{req}', {cand(given='Otto', family='Farthingale', email='otto@example.test', current_salary=50000)})")
    assert 'current_salary' in err and 'pay history is never recorded' in err
    assert w.val("select count(*) from person where preferred_name = 'Otto Farthingale'") == '0'
    # Once per person and requisition.
    assert 'no person' in refused(w, REC, f"application_receive('{req}', {cand(person_id=str(uuid.uuid4()))})")
    # An internal applicant is the person they already are.
    internal = json.loads(call(w, REC, f"application_receive('{req}', {cand(person_id=pid(44))})"))
    assert internal['person_id'] == pid(44) and not internal['new_person']
    assert 'already applied' in refused(w, REC, f"application_receive('{req}', {cand(person_id=pid(44))})")
    call(w, REC, f"application_move('{internal['application_id']}', 'rejected', 'not_selected')")
    assert 'needs a reason code' in refused(w, REC, f"application_move('{app['application_id']}', 'rejected')")
    # The events carry ids and statuses, never the name or the email.
    logged = w.val("select string_agg(payload::text, ' ') from event_log where event_type like 'application.%' or event_type like 'requisition.%'")
    assert app['person_id'] in logged and 'Quillfeather' not in logged and 'example.test' not in logged


def test_a_recruiter_reads_applications_only_for_requisitions_in_scope(w, req, app):
    a = app['application_id']
    assert call(w, REC, f"count(*) from application where requisition_id = '{req}'") == '2'
    assert json.loads(call(w, REC, f"coalesce(jsonb_agg(x), '[]') from application_list('{req}') x"))[0]['email'] == 'zelda.quillfeather@example.test'
    # Another recruiter, an HR partner, the hiring manager and a colleague: nothing, by table or by function.
    for who in (OTHER, HRP, MGR, PLAIN):
        assert call(w, who, "count(*) from application") == '0', who
        assert call(w, who, f"count(*) from application_list('{req}')") == '0', who
    for q in (f"application_move('{a}', 'interview')", f"application_set_offer('{a}', 40000, 'GBP', 'annual', '{START}')",
              f"application_hire('{a}', true)", f"application_receive('{req}', {cand(given='Ivo', family='Marchbanks', email='ivo@example.test')})"):
        assert 'in your recruiter scope' in refused(w, OTHER, q), q
    # A missing application answers as one out of scope does.
    assert 'in your recruiter scope' in refused(w, REC, f"application_move('{uuid.uuid4()}', 'interview')")
    # The other recruiter still reads their own requisitions' applications (none yet), so the zero is the scope's.
    assert call(w, OTHER, "count(*) from requisition where status = 'posted'") == '2'
    # A candidate is not directory data: colleagues and the other recruiter do not see the person row; the
    # requisition's recruiter and HR do. An internal applicant stays in the directory.
    who_sees = {who: call(w, who, f"count(*) from person where id = '{app['person_id']}'") for who in (REC, HRP, OTHER, MGR, PLAIN)}
    assert who_sees == {REC: '1', HRP: '1', OTHER: '0', MGR: '0', PLAIN: '0'}
    assert call(w, PLAIN, f"count(*) from person where id = '{pid(44)}'") == '1'
    assert call(w, PLAIN, f"count(*) from person_contact where person_id = '{app['person_id']}'") == '0'
    # An agent for the recruiter reads what they read and changes nothing.
    assert call(w, REC, f"count(*) from application where id = '{a}'", agent='test-agent') == '1'
    assert 'not by an agent' in refused(w, REC, f"application_move('{a}', 'interview')", agent='test-agent')
    assert 'not by an agent' in refused(w, REC, f"application_set_offer('{a}', 40000, 'GBP', 'annual', '{START}')", agent='test-agent')


def pay_reads(w, reader, person, agent=None):
    return int(w.val(f"""select count(*) from read_log where reader_person_id = '{pid(reader)}' and subject_person_id = '{person}'
                         and class = 'compensation' and via_agent is not distinct from {"'" + agent + "'" if agent else 'null'}"""))


def test_the_offered_pay_is_pay_data_and_every_read_of_it_is_logged(w, req):
    """SEC-008: the offer sits in a table of the compensation class; a recruiter's read of it is logged, by the table
    and by the hire dry run, and nobody else reads it."""
    got = json.loads(call(w, REC, f"application_receive('{req}', {cand(given='Hesper', family='Lindqvist', email='hesper.lindqvist@example.test')})"))
    a, person = got['application_id'], got['person_id']
    call(w, REC, f"application_set_offer('{a}', 41250, 'GBP', 'annual', '{START}')")
    assert w.val(f"select amount::int || ' ' || currency || ' ' || frequency || ' ' || person_id from application_offer where application_id = '{a}'") \
        == f'41250 GBP annual {person}'
    # Recording the offer is a write: nothing is logged as read yet.
    assert pay_reads(w, REC, person) == 0
    # The policy has the logged shape (one CASE, the logger once), and the production gate's check of it passes.
    qual = w.val("select qual from pg_policies where policyname = 'application_offer_read'")
    assert qual.count('core_log.core_note_read(person_id,') == 1 and qual.lstrip().startswith('CASE') and qual.count('WHEN') == 1, qual
    assert w.val("select pass::text || ' ' || evidence from core_gate_checks() where check_name = 'read_log'").startswith('true')
    # The recruiter reads the offer from the table: one logged read per statement, with the purpose the token states.
    assert call(w, REC, f"amount::int from application_offer where application_id = '{a}'") == '41250'
    assert pay_reads(w, REC, person) == 1
    assert call(w, REC, f"count(*) from application_offer where application_id = '{a}'") == '1'
    assert pay_reads(w, REC, person) == 2
    # Another recruiter, an HR partner (who reads everyone's pay), the hiring manager and a colleague: no row, no log.
    for who in (OTHER, HRP, MGR, PLAIN):
        assert call(w, who, 'count(*) from application_offer') == '0', who
        assert pay_reads(w, who, person) == 0, who
    # The logger cannot be made to write a false row by someone who may not read the offer.
    for who in (OTHER, PLAIN):
        assert call(w, who, f"core_log.core_note_read('{person}', 'compensation')") == 'f', who
        assert pay_reads(w, who, person) == 0
    # A read-only transaction cannot log, so it shows nothing.
    r = w.sql(f"""begin transaction read only; set local role {w.login};
                  set local request.jwt.claims = '{json.dumps({'sub': w.val(f"select auth_user_id from person where id = '{pid(REC)}'")})}';
                  select amount from application_offer where application_id = '{a}'; commit;""", check=False)
    assert r.returncode != 0 and 'read-only' in r.stderr, r.stderr
    # The hire dry run shows the offered pay, so each one is a logged read too, an agent's under the agent's name.
    call(w, REC, f"application_move('{a}', 'offer')")
    call(w, REC, f"application_move('{a}', 'offer_accepted')")
    n = pay_reads(w, REC, person)
    out = json.loads(call(w, REC, f"application_move('{a}', 'ready_for_hire')"))
    assert float(out['hire']['pay']['amount']) == 41250 and pay_reads(w, REC, person) == n + 1
    assert float(json.loads(call(w, REC, f"application_hire('{a}', true)"))['pay']['amount']) == 41250
    assert pay_reads(w, REC, person) == n + 2
    assert json.loads(call(w, REC, f"application_hire('{a}', true)", agent='test-agent'))['dry_run']
    assert pay_reads(w, REC, person, agent='test-agent') == 1
    # No event names the amount.
    assert '41250' not in w.val(f"select coalesce(string_agg(payload::text, ' '), '') from event_log where subject_id = '{a}'")
    call(w, REC, f"application_move('{a}', 'withdrawn', 'candidate_withdrew')")


def test_nobody_can_list_the_candidates_hidden_from_them(w, req):
    """A candidate is hidden from the directory, and no function open to the application role names who is hidden."""
    got = json.loads(call(w, REC, f"application_receive('{req}', {cand(given='Corwin', family='Ashdown', email='corwin.ashdown@example.test')})"))
    person = got['person_id']
    assert call(w, PLAIN, f"count(*) from person where id = '{person}'") == '0'
    # The set of hidden candidates, and the per-person check of it, are closed to everyone.
    for fn in ('recruit_hidden_candidates()', 'recruit_offer_reader(uuid)', 'recruit_hire_refusal(jsonb, boolean)',
               'hr_event_rules(text, jsonb, boolean, text)'):
        assert w.val(f"select has_function_privilege('core_app', '{fn}', 'execute') or has_function_privilege('public', '{fn}', 'execute')") == 'f', fn
    for who in (PLAIN, MGR, OTHER, HRP, REC):
        r = w.session(pid(who), 'select recruit_hidden_candidates();')
        assert r.returncode != 0 and 'permission denied' in r.stderr, who
    # What the policy asks instead holds only what the caller reads anyway: a plain employee learns nothing from it.
    for who in (PLAIN, MGR, OTHER):
        assert call(w, who, f"count(*) from recruit_visible_people() v where v = '{person}'") == '0', who
        assert call(w, who, "(select count(*) from recruit_visible_people()) = (select count(*) from person) "
                            "and not exists (select 1 from recruit_visible_people() v where v not in (select id from person))") == 't', who
    for who in (REC, HRP):
        assert call(w, who, f"count(*) from recruit_visible_people() v where v = '{person}'") == '1', who
    # No other function a plain employee may call returns the candidate's id, whatever they pass.
    for q in ('recruit_requisitions()', 'recruit_applications()'):
        assert call(w, PLAIN, f"count(*) from {q}") == '0', q
    assert 'in your recruiter scope' in refused(w, PLAIN, f"application_receive('{req}', {cand(person_id=person)})")
    # Without a signed-in person there is nobody to show anything to.
    r = w.sql(f"begin; set local role {w.login}; select count(*) from recruit_visible_people(); commit;")
    assert r.stdout.strip().splitlines()[-1] == '0'
    call(w, REC, f"application_move('{got['application_id']}', 'withdrawn', 'candidate_withdrew')")


def test_ready_for_hire_opens_the_hire_dry_run_from_the_offer_and_the_hire_shares_one_person_id(w, req, app):
    a, person = app['application_id'], app['person_id']
    call(w, REC, f"application_move('{a}', 'interview')")
    # No offer, no later stage; an offer outside the requisition's range is refused.
    assert 'record the offer first' in refused(w, REC, f"application_move('{a}', 'offer')")
    assert 'outside the pay range' in refused(w, REC, f"application_set_offer('{a}', 60000, 'GBP', 'annual', '{START}')")
    call(w, REC, f"application_set_offer('{a}', 44000, 'GBP', 'annual', '{START}')")
    call(w, REC, f"application_move('{a}', 'offer')")
    assert 'cannot become' in refused(w, REC, f"application_move('{a}', 'ready_for_hire')")
    call(w, REC, f"application_move('{a}', 'offer_accepted')")
    assert 'before it is accepted' in refused(w, REC, f"application_set_offer('{a}', 45000, 'GBP', 'annual', '{START}')")

    # Ready for hire returns the hire dry run: position, pay and start date are the offer's, and nothing was typed.
    before = w.counts()
    out = json.loads(call(w, REC, f"application_move('{a}', 'ready_for_hire')"))
    plan = out['hire']
    assert out['status'] == 'ready_for_hire' and plan['dry_run'] and not plan['blocked'], plan
    assert plan['effective_date'] == START
    assert plan['after']['position_id'] == POS
    assert float(plan['pay']['amount']) == 44000 and plan['pay']['currency'] == 'GBP' and plan['pay']['frequency'] == 'annual'
    assert plan['person']['name'] == 'Zelda Quillfeather'
    assert {c['field']: c['to'] for c in plan['changes']}['position'] == 'POS-HR013'
    # The dry run wrote no hire: one event (the status change) and nothing else.
    b, n = before.split('/'), w.counts().split('/')
    assert int(n[0]) == int(b[0]) + 1 and n[1:] == b[1:]
    assert json.loads(call(w, REC, f"application_hire('{a}', true)"))['after'] == plan['after']
    # An agent may run the dry run for the recruiter, and cannot submit.
    assert json.loads(call(w, REC, f"application_hire('{a}', true)", agent='test-agent'))['dry_run']
    assert 'human_only' in refused(w, REC, f"application_hire('{a}', false)", agent='test-agent')

    # The recruiter's right to hire is the application's: other pay, another date, another person or no application
    # at all is refused, dry run included. An HR partner is not held to it.
    inp = json.loads(w.val(f"select application_hire_input('{a}')"))
    assert inp == {'person': {'person_id': person}, 'position_id': POS, 'hire_date': START, 'worker_type': 'employee',
                   'pay': {'amount': 44000.00, 'currency': 'GBP', 'frequency': 'annual'}}
    for change in ({'pay': {**inp['pay'], 'amount': 53000}}, {'hire_date': '2031-01-06'},
                   {'person': {'given': 'Someone', 'family': 'Else'}}, {'person': {'person_id': pid(44)}}):
        assert 'only from an application that is ready for hire' in w.fail(REC, 'hire', {**inp, **change}), change
        assert 'only from an application that is ready for hire' in w.fail(REC, 'hire', {**inp, **change}, dry_run=False, key=str(uuid.uuid4()))
    assert w.event(REC, 'hire', inp)['dry_run']
    # Even with the offer unchanged a recruiter submits through application_hire only: hr_event starts nothing.
    hires = "select count(*) from bp_instance where bp_type = 'hire' and input -> 'request' -> 'person' ->> 'person_id' = '%s'" % person
    assert 'submits it with application_hire' in w.fail(REC, 'hire', inp, dry_run=False, key=str(uuid.uuid4()))
    assert w.val(hires) == '0'
    assert w.event(HRP, 'hire', {**inp, 'pay': {**inp['pay'], 'amount': 45000}})['dry_run']
    # Outside the recruiter's scope the plan's own answer stands.
    assert 'may not hire into position' in w.fail(OTHER, 'hire', inp)

    # Submit, approve: the application, the employment and the person share one person id.
    rules = [x['rule_id'] for x in plan['warnings'] if x.get('source') == 'HR-019' and x['severity'] == 'warning']
    reason = "'agreed with the hiring manager'" if rules else 'null'
    sub = json.loads(call(w, REC, f"application_hire('{a}', false, {reason})"))
    inst = sub['bp_instance_id']
    assert sub['status'] == 'in_progress' and not sub['replayed']
    again = json.loads(call(w, REC, f"application_hire('{a}', false, {reason})"))
    assert again['replayed'] and again['bp_instance_id'] == inst
    # The one open hire cannot be stepped around with the same input and a fresh key.
    assert 'submits it with application_hire' in w.fail(REC, 'hire', {**inp, 'reason': 'again'}, dry_run=False, key=str(uuid.uuid4()))
    assert w.val(hires) == '1'
    assert 'waiting for approval' in refused(w, REC, f"application_move('{a}', 'offer_accepted')")
    assert w.val(f"select status from application where id = '{a}'") == 'ready_for_hire'
    while w.val(f"select status from bp_instance where id = '{inst}'") == 'in_progress':
        t = w.val(f"select id from bp_task where bp_instance_id = '{inst}' and status = 'open' limit 1")
        who = w.val(f"select assignee_person_id from bp_task where id = '{t}'")
        r = w.session(who, f"select inbox_decide('{t}', 'approved', null);")
        assert r.returncode == 0, r.stderr
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    row = w.val(f"""select a.status || ' ' || a.person_id || ' ' || e.person_id || ' ' || p.id || ' ' || e.hire_date || ' ' || q.status
                    from application a join employment e on e.id = a.employment_id join person p on p.id = e.person_id
                    join requisition q on q.id = a.requisition_id where a.id = '{a}'""")
    assert row == f'hired {person} {person} {person} {START} filled'
    assert w.val(f"select count(*) from person where preferred_name = 'Zelda Quillfeather'") == '1'
    assert w.val(f"""select c.amount::int || ' ' || s.position_id from employment e
                     join compensation c on c.employment_id = e.id and c.component = 'base'
                     join assignment s on s.employment_id = e.id where e.person_id = '{person}'""") == f'44000 {POS}'
    # Hired is final, and once employed the person is in the directory like anyone.
    assert 'cannot become' in refused(w, REC, f"application_move('{a}', 'rejected', 'not_selected')")
    assert call(w, PLAIN, f"count(*) from person where id = '{person}'") == '1'


def test_cancelling_a_requisition_rejects_its_open_applications(w):
    rid = w.val("select id from requisition where position_id = '%s' and status = 'posted'" % POS_B)
    a = json.loads(call(w, OTHER, f"application_receive('{rid}', {cand(given='Ivo', family='Marchbanks', email='ivo.marchbanks@example.test', id_type='NINO', id_value='QQ123456C', country='gb')})"))
    assert w.val(f"select id_value || ' ' || country from person_identity where person_id = '{a['person_id']}'") == 'QQ123456C GB'
    out = json.loads(call(w, OTHER, f"requisition_move('{rid}', 'cancelled')"))
    assert out['applications_closed'] == 1
    assert w.val(f"select status || ' ' || closed_reason || ' ' || (closed_at is not null) from application where id = '{a['application_id']}'") \
        == 'rejected requisition_closed true'
    assert 'only a posted requisition' in refused(w, OTHER, f"application_receive('{rid}', {cand(person_id=pid(44))})")
