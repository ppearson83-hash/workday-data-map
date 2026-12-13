"""HR-018 slice 1 (migration 0071): an employee asks for their pay information and gets a statement, or a person's
answer by a due date.

Seed people as in test_pay_changes.py: person n has id md5('person:'||n); 42-48 sit in team 18 under manager 18;
7 and 8 are HR partners for everyone (compensation and statutory grants). The seed records no legal sex, so the
fixture gives people 1-209 one: odd numbers female, even numbers male. Categories on the seed: PROF and OPER are
large, EXEC has six people.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_pay_information.py -q
"""
import datetime, json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, emp, pid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
AGENT = 'agent:test-helper'


@pytest.fixture(scope='module')
def w():
    name = f'core_hr018_{uuid.uuid4().hex[:10]}'
    login = f'hr018_login_{uuid.uuid4().hex[:8]}'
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
          insert into person_statutory (person_id, legal_sex, source)
          select md5('person:' || n)::uuid, case when n % 2 = 1 then 'female' else 'male' end, 'load'
          from generate_series(1, 209) n on conflict (person_id) do update set legal_sex = excluded.legal_sex;""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def ask(w, n, dry_run=False, person=None):
    p = f"'{person}'" if person else 'null'
    return json.loads(w.ok(n, f"select coalesce(me_pay_information_request({p}, {str(dry_run).lower()})::text, 'null');"))


def members(w, category):
    """Seed person numbers in a category today, lowest first."""
    return [int(x) for x in w.val(f"""select string_agg(n::text, ',' order by n) from generate_series(1, 209) n
      join employment_category_as_of(current_date) c on c.employment_id = md5('employment:' || n)::uuid
      where c.category_code = '{category}'""").split(',')]


def set_sex(w, people, sex):
    w.sql(f"update person_statutory set legal_sex = '{sex}' where person_id in ({', '.join(repr(pid(n)) for n in people)})")


def counts(w):
    return w.val("select (select count(*) from pay_information_request) || '/' || (select count(*) from pay_information_statement) "
                 "|| '/' || (select count(*) from bp_instance) || '/' || (select count(*) from bp_task) || '/' || (select count(*) from event_log)")


def due_date(months=2):
    t = datetime.date.today()
    return w_date(t, months)


def w_date(t, months):
    y, m = divmod(t.month - 1 + months, 12)
    y, m = t.year + y, m + 1
    last = (datetime.date(y + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1)).day
    return datetime.date(y, m, min(t.day, last))


# ---------------------------------------------------------------------------------------------------------------
def test_a_dry_run_says_what_is_asked_and_the_due_date_and_writes_nothing(w):
    before = counts(w)
    p = ask(w, 45, dry_run=True)
    assert counts(w) == before
    assert p['dry_run'] and p['as_of'] == datetime.date.today().isoformat() and p['due_on'] == due_date().isoformat()
    assert 'Base pay only' in p['pay_definition'] and 'pay' not in p and 'averages' not in p
    # The default is a dry run.
    assert json.loads(w.ok(45, "select me_pay_information_request();"))['dry_run'] is True and counts(w) == before
    # The due date is a setting, not code.
    w.sql("update hr_event_setting set value = 3 where key = 'pay_information_due_months'")
    try:
        assert ask(w, 45, dry_run=True)['due_on'] == due_date(3).isoformat()
    finally:
        w.sql("update hr_event_setting set value = 2 where key = 'pay_information_due_months'")


def test_the_statement_shows_own_pay_grade_position_and_the_category_averages_by_sex(w):
    today = datetime.date.today().isoformat()
    s = ask(w, 45)
    assert s['status'] == 'answered' and s['answered_by'] == 'automatic' and not s['repeated'] and s['hr_answer'] is None
    assert s['as_of'] == today and s['due_on'] == due_date().isoformat() and 'Base pay only' in s['pay_definition']
    # 45 has 40,500 GBP a year on grade G2 (36,000 to 54,000): a quarter of the way up the range.
    assert s['pay'] == {'annual_base_pay': 40500.00, 'currency': 'GBP', 'rate': 40500.00, 'frequency': 'annual'}
    assert (s['grade']['code'], s['grade']['min'], s['grade']['max'], s['grade']['position_in_range']) == ('G2', 36000.00, 54000.00, 0.25)
    cat = s['category']['code']
    assert cat and s['category']['name'] and s['averages_note'] is None
    # The averages equal the documented query, run by a reviewer with their own rights (7 reads everyone's pay and
    # legal sex), and an independent sum over the base tables. No head count is on the statement.
    a = s['averages']
    assert a['currency'] == 'GBP' and today in a['source'] and cat in a['source'] and 'rpt_category_pay_by_sex' in a['source']
    reviewer = json.loads(w.ok(7, f"select jsonb_object_agg(legal_sex, average_annual_base_pay) from ({a['source']}) q;"))
    assert reviewer == {'female': a['female'], 'male': a['male']}
    by_hand = json.loads(w.val(f"""select jsonb_object_agg(sex, avg) from (
      select s.legal_sex sex, round(avg(c.amount), 2) avg
      from employment e join compensation c on c.employment_id = e.id and c.component = 'base' and c.valid_during @> current_date
                                           and upper_inf(c.recorded_during) and c.frequency = 'annual' and c.currency = 'GBP'
      join assignment x on x.employment_id = e.id and x.valid_during @> current_date and upper_inf(x.recorded_during)
      join job_profile_category jc on jc.job_profile_id = x.job_profile_id and jc.valid_during @> current_date and jc.category_code = '{cat}'
      join person_statutory s on s.person_id = e.person_id and s.legal_sex in ('female', 'male')
      where e.status in ('active', 'on_leave') group by 1) q"""))
    assert by_hand == reviewer
    assert 'workers' not in json.dumps(s) and '"n"' not in json.dumps(s)
    # On the rails: a completed process, a request row, and two events; the answer names what answered and when.
    r = json.loads(w.val(f"select to_jsonb(r) from pay_information_request r where id = '{s['request_id']}'"))
    assert r['person_id'] == pid(45) and r['employment_id'] == emp(45) and r['answered_by_kind'] == 'automatic' and r['hr_task_id'] is None
    assert w.val(f"select bp_type || ' ' || status || ' ' || initiator_person_id from bp_instance where id = '{r['bp_instance_id']}'") \
        == f"request_pay_information completed {pid(45)}"
    ev = json.loads(w.val(f"select jsonb_agg(jsonb_build_object('t', event_type, 'p', payload, 's', subject_id) order by id) "
                          f"from event_log where bp_instance_id = '{r['bp_instance_id']}'"))
    assert [e['t'] for e in ev] == ['pay_information.requested', 'pay_information.answered']
    assert ev[1]['p']['answered_by_kind'] == 'automatic' and 'me_pay_information_request' in ev[1]['p']['answered_by']
    assert ev[1]['p']['answered_at'] and ev[1]['s'] == pid(45) and r['answer_event_id']
    # No pay figure in the events, the process input or any task.
    rails = json.dumps(ev) + w.val(f"select input::text from bp_instance where id = '{r['bp_instance_id']}'")
    assert '40500' not in rails and str(a['female']) not in rails and str(a['male']) not in rails
    assert w.val(f"select count(*) from bp_task where bp_instance_id = '{r['bp_instance_id']}'") == '0'
    # The person reads it again on their own page.
    mine = json.loads(w.ok(45, "select me_pay_information();"))
    assert len(mine) == 1 and mine[0]['request_id'] == s['request_id'] and mine[0]['averages'] == a and mine[0]['pay'] == s['pay']


def test_asking_for_someone_else_returns_nothing(w):
    ask(w, 46)
    before = counts(w)
    for target in (pid(46), pid(45), str(uuid.uuid4())):
        assert ask(w, 44, person=target) is None and ask(w, 44, dry_run=True, person=target) is None
        assert w.ok(44, f"select me_pay_information('{target}') is null;") == 't'
    # Their manager and an HR partner get nothing either: the statement is the person's own.
    for n in (18, 6, 7):
        assert ask(w, n, person=pid(46)) is None and w.ok(n, f"select me_pay_information('{pid(46)}') is null;") == 't'
    assert counts(w) == before
    # The tables: nobody selects a statement; the request row is seen by its person and by HR, not by a colleague or
    # the line manager.
    for n in (46, 44, 18, 7):
        r = w.as_(n, "select count(*) from pay_information_statement;")
        assert r.returncode and 'permission denied' in r.stderr, (n, r.stdout, r.stderr)
    seen = lambda n: w.ok(n, f"select count(*) from pay_information_request where person_id = '{pid(46)}';")
    assert (seen(46), seen(7), seen(44), seen(18)) == ('1', '1', '0', '0')
    # No signed-in person: refused; and core_app writes neither table.
    assert w.sql("select me_pay_information_request(null, false)", check=False).returncode
    r = w.as_(46, f"update pay_information_request set due_on = due_on + 30 where person_id = '{pid(46)}';")
    assert r.returncode and 'permission denied' in r.stderr
    # Even the owner cannot change or delete a row outside the two functions.
    r = w.sql(f"update pay_information_request set due_on = due_on + 30 where person_id = '{pid(46)}'", check=False)
    assert r.returncode and 'written only by' in r.stderr
    r = w.sql(f"delete from pay_information_statement", check=False)
    assert r.returncode and 'written only by' in r.stderr


def test_a_repeat_returns_the_earlier_statement(w):
    first = ask(w, 44)
    assert first['status'] == 'answered'
    before = counts(w)
    again = ask(w, 44)
    assert again['repeated'] and again['request_id'] == first['request_id'] and again['averages'] == first['averages']
    assert counts(w) == before
    # Outside the window it is a new request.
    w.sql("update hr_event_setting set value = 0 where key = 'pay_information_repeat_days'")
    try:
        new = ask(w, 44)
        assert not new['repeated'] and new['request_id'] != first['request_id']
    finally:
        w.sql("update hr_event_setting set value = 30 where key = 'pay_information_repeat_days'")


def test_a_small_cohort_goes_to_hr_and_the_employee_sees_who_answers_and_by_when(w):
    execs = members(w, 'EXEC')
    assert len(execs) < 10, execs   # at most four of one sex in the fixture: under the minimum of five
    n = next(x for x in execs if x not in (7, 8))
    s = ask(w, n)
    due = due_date().isoformat()
    assert s['status'] == 'with_hr' and s['answered_by'] is None and s['averages'] is None
    assert s['averages_note'] == f'A person in HR will answer this part by {due}.' and s['due_on'] == due
    # Their own figures are still given, and nothing says why the averages are not.
    assert s['pay']['annual_base_pay'] > 0 and s['category']['code'] == 'EXEC'
    text = json.dumps(s).lower()
    assert not any(x in text for x in ('small', 'cohort', 'reason', 'fewer', 'suppress', 'workers')), text
    assert 'routed' not in json.dumps(json.loads(w.ok(n, "select me_pay_information();"))).lower()
    # An HR partner has a to-do due on that date, with no figures in it.
    task = json.loads(w.val(f"""select to_jsonb(t) from bp_task t join pay_information_request r on r.hr_task_id = t.id
                               where r.id = '{s['request_id']}'"""))
    hr = next(k for k in (7, 8) if pid(k) == task['assignee_person_id'])
    other_hr = 15 - hr
    assert task['step_type'] == 'todo' and task['status'] == 'open' and task['due_at'][:10] > due and due in task['summary']
    assert str(int(s['pay']['annual_base_pay'])) not in json.dumps(task) and task['diff'] is None and task['context'] is None
    assert any(t['task_id'] == task['id'] for t in json.loads(w.ok(hr, "select coalesce(jsonb_agg(t), '[]') from inbox_my_tasks() t;")))
    # The open list: by days remaining; seen by HR and by the person, not by a colleague.
    row = json.loads(w.ok(hr, f"select to_jsonb(o) from rpt_pay_information_open o where request_id = '{s['request_id']}';"))
    assert row['days_remaining'] == (datetime.date.fromisoformat(due) - datetime.date.today()).days and row['overdue'] is False
    assert w.ok(44, "select count(*) from rpt_pay_information_open;") == '0'
    assert w.ok(n, "select count(*) from rpt_pay_information_open;") == '1'
    # While it is open, asking again returns the same request.
    again = ask(w, n)
    assert again['repeated'] and again['request_id'] == s['request_id'] and again['status'] == 'with_hr'
    # HR sees why, the category and the query to run; nobody else does.
    info = json.loads(w.ok(hr, f"select hr_pay_information_request('{s['request_id']}');"))
    assert info['not_answered_automatically_because'] == 'small_cohort' and info['category_code'] == 'EXEC' and info['min_cohort'] == 5
    assert w.ok(hr, f"select count(*) > 0 from ({info['query']}) q;") == 't'
    for who in (n, 44, other_hr):
        for q in (f"select hr_pay_information_request('{s['request_id']}');",
                  f"select hr_pay_information_answer('{s['request_id']}', 'An answer that is long enough to pass.', false);"):
            r = w.as_(who, q)
            assert r.returncode and 'no open request' in r.stderr, (who, r.stdout, r.stderr)
    r = w.as_(hr, f"select hr_pay_information_request('{uuid.uuid4()}');")
    assert r.returncode and 'no open request' in r.stderr
    # The to-do cannot be ticked off without an answer; an agent can only preview; a dry run writes nothing.
    r = w.as_(hr, f"select inbox_decide('{task['id']}', 'done', null);")
    assert r.returncode and 'hr_pay_information_answer' in r.stderr
    answer = 'Your category has too few people of one sex to give averages safely. We will go through it with you in person.'
    before = counts(w)
    r = w.session(pid(hr), f"select hr_pay_information_answer('{s['request_id']}', '{answer}', false);", agent=AGENT)
    assert r.returncode and 'agent' in r.stderr
    assert json.loads(w.ok(hr, f"select hr_pay_information_answer('{s['request_id']}', '{answer}');"))['dry_run'] is True
    r = w.as_(hr, f"select hr_pay_information_answer('{s['request_id']}', 'too short', false);")
    assert r.returncode and '20 to 4000' in r.stderr
    assert counts(w) == before
    # Overdue shows as overdue (the clock is the due date on the row).
    w.sql(f"""begin; insert into pay_information_writing values (txid_current());
              update pay_information_request set as_of = as_of - 90, due_on = current_date - 3 where id = '{s['request_id']}';
              delete from pay_information_writing; commit;""")
    row = json.loads(w.ok(hr, f"select to_jsonb(o) from rpt_pay_information_open o where request_id = '{s['request_id']}';"))
    assert row['overdue'] is True and row['days_remaining'] == -3
    assert w.ok(hr, "select request_id from rpt_pay_information_open limit 1;") == s['request_id']   # overdue first
    # The answer: an event naming the person who answered, the request answered, the to-do and the process closed.
    done = json.loads(w.ok(hr, f"select hr_pay_information_answer('{s['request_id']}', '{answer}', false);"))
    assert done['ok'] and done['answered_by'] == pid(hr) and done['late'] is True
    ev = json.loads(w.val(f"select to_jsonb(e) from event_log e where id = {done['event_id']}"))
    assert ev['event_type'] == 'pay_information.answered' and ev['actor_person_id'] == pid(hr) and ev['subject_id'] == pid(n)
    assert ev['payload']['answered_by_kind'] == 'person' and ev['payload']['answered_by_person_id'] == pid(hr)
    assert ev['payload']['answered_by'].startswith('P-') and ev['payload']['answered_at'] and answer not in json.dumps(ev)
    assert w.val(f"""select t.status || ' ' || t.decided_by || ' ' || i.status from bp_task t join bp_instance i on i.id = t.bp_instance_id
                     where t.id = '{task['id']}'""") == f"done {pid(hr)} completed"
    mine = json.loads(w.ok(n, "select me_pay_information();"))[0]
    assert mine['status'] == 'answered' and mine['answered_by'] == 'person' and mine['hr_answer'] == answer
    assert mine['answered_by_name'] and 'see hr_answer' in mine['averages_note'] and mine['averages'] is None
    assert w.ok(hr, f"select count(*) from rpt_pay_information_open where request_id = '{s['request_id']}';") == '0'
    r = w.as_(hr, f"select hr_pay_information_answer('{s['request_id']}', '{answer}', false);")
    assert r.returncode and 'no open request' in r.stderr


def test_the_minimum_is_five_of_each_sex(w):
    oper = [n for n in members(w, 'OPER') if n not in (7, 8)]
    assert len(oper) >= 12, oper
    a, b, c = oper[0], oper[1], oper[2]
    was = w.val(f"select string_agg(person_id || ':' || legal_sex, ',') from person_statutory where person_id in "
                f"({', '.join(repr(pid(n)) for n in oper)})")
    try:
        # Exactly five women (and many men): shown.
        set_sex(w, oper, 'male')
        set_sex(w, oper[:5], 'female')
        s = ask(w, a)
        assert s['status'] == 'answered' and s['averages']['female'] and s['averages']['male']
        # Four women: nothing for either sex, whoever asks (a woman or a man), and to HR.
        set_sex(w, oper[4:5], 'male')
        for n in (b, oper[-1]):
            s = ask(w, n)
            assert s['status'] == 'with_hr' and s['averages'] is None, s
        # A sex recorded as not known or declined counts for neither side: five women, of whom one is now unknown.
        set_sex(w, oper[4:5], 'female')
        set_sex(w, oper[3:4], 'prefer_not_to_say')
        assert ask(w, c)['status'] == 'with_hr'
    finally:
        for pair in was.split(','):
            p, sex = pair.split(':')
            w.sql(f"update person_statutory set legal_sex = '{sex}' where person_id = '{p}'")


def test_an_agent_previews_only_and_missing_data_goes_to_hr(w):
    r = w.session(pid(43), "select me_pay_information_request(null, true);", agent=AGENT)
    assert r.returncode == 0 and json.loads(w.last(r))['dry_run'] is True
    before = counts(w)
    for q in ("select me_pay_information_request(null, false);", "select me_pay_information();"):
        r = w.session(pid(43), q, agent=AGENT)
        assert r.returncode and 'agent session' in r.stderr, r.stdout + r.stderr
    assert counts(w) == before
    # Someone with no base pay on record (the awkward-case people carry none): no figures to give, so to HR, and the
    # person is told the same thing as for a small cohort.
    n = int(w.val("""select min(x) from generate_series(210, 234) x
      where exists (select 1 from employment e where e.person_id = md5('person:' || x)::uuid and e.status = 'active')
        and not exists (select 1 from employment e join compensation c on c.employment_id = e.id
                        where e.person_id = md5('person:' || x)::uuid)"""))
    s = ask(w, n)
    assert s['status'] == 'with_hr' and s['pay'] is None and s['averages'] is None
    assert s['averages_note'] == f'A person in HR will answer this part by {s["due_on"]}.'
    assert w.val(f"select routed_reason from pay_information_statement where request_id = '{s['request_id']}'") == 'no_base_pay'
