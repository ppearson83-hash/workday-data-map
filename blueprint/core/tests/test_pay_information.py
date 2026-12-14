"""HR-018 slice 1 (migration 0071): an employee asks for their pay information and gets a statement, or a person's
answer by a due date.

Seed people as in test_pay_changes.py: person n has id md5('person:'||n); 42-48 sit in team 18 under manager 18;
7 and 8 are HR partners for everyone (compensation and statutory grants). The seed records no legal sex, so the
fixture gives people 1-209 one: odd numbers female, even numbers male. Categories on the seed: PROF and OPER are
large (over 20 of each sex), EXEC has six people. An automatic average needs 20 people of each sex in the
category (hr_event_setting pay_information_auto_min); figures are rounded to the nearest 1000.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_pay_information.py -q
"""
import datetime, json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, emp, pid
from test_terminate import term, day
from test_person_erasure import found, plan, erase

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


def ref_date():
    """The date the averages describe: the last day of the month before today."""
    return datetime.date.today().replace(day=1) - datetime.timedelta(days=1)


def unpublish(w, category):
    """Forget the figures published for a category, as if nobody in it had asked yet."""
    w.sql(f"delete from pay_information_average where category_code = '{category}'")


def age_published(w, category, days):
    """Move a category's published figures back in time: stands for a later month's request."""
    w.sql(f"update pay_information_average set reference_date = reference_date - {days}, figures_from = figures_from - {days} "
          f"where category_code = '{category}'")


def sexes(w, people):
    return w.val(f"select string_agg(person_id || ':' || legal_sex, ',') from person_statutory where person_id in "
                 f"({', '.join(repr(pid(n)) for n in people)})")


def restore_sexes(w, was):
    for pair in was.split(','):
        p, sex = pair.split(':')
        w.sql(f"update person_statutory set legal_sex = '{sex}' where person_id = '{p}'")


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
    ref = ref_date().isoformat()
    assert a['currency'] == 'GBP' and ref in a['source'] and cat in a['source'] and 'rpt_category_pay_by_sex' in a['source']
    assert (a['as_of'], a['female_as_of'], a['male_as_of'], a['rounded_to']) == (ref, ref, ref, 1000)
    assert a['female'] % 1000 == 0 and a['male'] % 1000 == 0
    # The note says what is true: large groups only, the rounding, the five-person rule, and that comparing
    # statements gives a rough estimate, not that it gives nothing.
    assert 'at least 20 people' in a['note'] and 'nearest 1000' in a['note'] and 'at least 5 people' in a['note']
    assert 'rough' in a['note'] and 'do not make such an estimate impossible' in a['note']
    assert 'no one person' not in a['note'] and 'cannot be worked out' not in a['note']
    reviewer = json.loads(w.ok(7, f"select jsonb_object_agg(legal_sex, average_annual_base_pay) from ({a['source']}) q;"))
    assert reviewer == {'female': a['female'], 'male': a['male']}
    by_hand = json.loads(w.val(f"""select jsonb_object_agg(sex, avg) from (
      select s.legal_sex sex, round(round(avg(c.amount), 2), -3) avg
      from employment e join compensation c on c.employment_id = e.id and c.component = 'base' and c.valid_during @> date '{ref}'
                                           and upper_inf(c.recorded_during) and c.frequency = 'annual' and c.currency = 'GBP'
      join assignment x on x.employment_id = e.id and x.valid_during @> date '{ref}' and upper_inf(x.recorded_during)
      join job_profile_category jc on jc.job_profile_id = x.job_profile_id and jc.valid_during @> date '{ref}' and jc.category_code = '{cat}'
      join person_statutory s on s.person_id = e.person_id and s.legal_sex in ('female', 'male')
      where e.status in ('active', 'on_leave') and e.is_primary and e.hire_date <= date '{ref}' group by 1) q"""))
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
    assert r.returncode and 'kept until the person who asked is erased' in r.stderr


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
    assert len(execs) < 10, execs   # far under the 20 of each sex an automatic average needs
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
    assert info['not_answered_automatically_because'] == 'small_cohort' and info['category_code'] == 'EXEC' and (info['min_cohort'], info['auto_min']) == (5, 20)
    assert w.ok(hr, f"select count(*) > 0 from ({info['query']}) q;") == 't'
    # The published rows for the category: at least one sex is under the minimum and has no figure.
    assert sorted(x['legal_sex'] for x in info['published']) == ['female', 'male']
    assert any(x['average_annual_base_pay'] is None and x['figures_from'] is None for x in info['published'])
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


def test_a_group_of_19_goes_to_hr_and_a_group_of_20_is_answered(w):
    oper = [n for n in members(w, 'OPER') if n not in (7, 8)]
    assert len(oper) >= 41, oper   # 20 women and at least 21 men
    a, b, c, d = oper[0], oper[1], oper[2], oper[5]
    was = sexes(w, oper)
    women = lambda: w.val(f"select workers from rpt_category_pay_by_sex(date '{ref_date().isoformat()}') "
                          "where category_code = 'OPER' and legal_sex = 'female'")
    assert w.val("select value from hr_event_setting where key = 'pay_information_auto_min'") == '20'
    try:
        # Exactly 20 women (and more men): shown. Each step starts with nothing published for the category, since
        # what is published for a month stands for the month (a later test).
        set_sex(w, oper, 'male')
        set_sex(w, oper[:20], 'female')
        unpublish(w, 'OPER')
        assert women() == '20'
        s = ask(w, a)
        assert s['status'] == 'answered' and s['answered_by'] == 'automatic' and s['averages']['female'] and s['averages']['male']
        # 19 women: nothing for either sex, whoever asks (a woman or a man), and to HR.
        set_sex(w, oper[19:20], 'male')
        unpublish(w, 'OPER')
        assert women() == '19'
        for n in (b, oper[-1]):
            s = ask(w, n)
            assert s['status'] == 'with_hr' and s['averages'] is None, s
            assert w.val(f"select routed_reason from pay_information_statement where request_id = '{s['request_id']}'") == 'small_cohort'
        # HR is given the published figures to quote, not a fresh sum: the men's figure every man's colleague would
        # read (rounded, with its month end) and none for the women, who are under 20; and is told what a hand
        # answer for the smaller group may and may not carry.
        hr = next(k for k in (7, 8) if pid(k) == w.val(f"""select t.assignee_person_id from bp_task t
          join pay_information_request r on r.hr_task_id = t.id where r.id = '{s['request_id']}'"""))
        info = json.loads(w.ok(hr, f"select hr_pay_information_request('{s['request_id']}');"))
        ref = ref_date().isoformat()
        men = float(w.val(f"select pay_information_round(average_annual_base_pay) from rpt_category_pay_by_sex(date '{ref}') "
                          f"where category_code = 'OPER' and currency = 'GBP' and legal_sex = 'male'"))
        assert men % 1000 == 0 and info['averages_as_of'] == ref and info['published'] == [
            {'legal_sex': 'female', 'currency': 'GBP', 'average_annual_base_pay': None, 'figures_from': None, 'rounded_to': 1000},
            {'legal_sex': 'male', 'currency': 'GBP', 'average_annual_base_pay': men, 'figures_from': ref, 'rounded_to': 1000}], info
        assert 'quote only a figure listed under published' in info['note'] and 'do not quote its output' in info['note']
        assert 'fewer than 20 people' in info['note'] and 'fewer than 5 people' in info['note'] and 'yours to write' in info['note']
        # A sex recorded as not known or declined counts for neither side: 20 women, of whom one is now unknown.
        set_sex(w, oper[19:20], 'female')
        set_sex(w, oper[3:4], 'prefer_not_to_say')
        unpublish(w, 'OPER')
        assert ask(w, c)['status'] == 'with_hr'
        # The number is a setting that can be raised, not lowered: at 21, 20 women are no longer enough. Under 20
        # the check refuses it (19, and the small-cell minimum of five), since the measured bound on combining
        # published figures is for groups of 20 or more.
        set_sex(w, oper[3:4], 'female')
        unpublish(w, 'OPER')
        assert women() == '20'
        w.sql("update hr_event_setting set value = 21 where key = 'pay_information_auto_min'")
        s = ask(w, d)
        assert s['status'] == 'with_hr' and s['averages'] is None, s
        for low in (19, 5, 4):
            r = w.sql(f"update hr_event_setting set value = {low} where key = 'pay_information_auto_min'", check=False)
            assert r.returncode and 'hr_event_setting_value_check' in r.stderr, low
        assert w.val("select pay_information_auto_min()") == '21'
    finally:
        w.sql("update hr_event_setting set value = 20 where key = 'pay_information_auto_min'")
        restore_sexes(w, was)
        unpublish(w, 'OPER')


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


# ---------------------------------------------------------------------------------------------------------------
# Review findings on 0071.
def test_colleagues_either_side_of_one_joiner_get_identical_averages(w):
    # The blocker: with averages worked out on the day each person asked, 85 x average2 - 84 x average1 was the
    # joiner's pay. Now the figures are published once for the month end before and stand for the month.
    prof = [n for n in members(w, 'PROF') if n not in (7, 8) and not 42 <= n <= 48]
    women = [n for n in prof if n % 2 == 1]
    askers = [n for n in prof if n % 2 == 0][:6]
    movers = women[:5]
    assert len(askers) == 6 and len(women) >= 12, (askers, women)
    a, b, c, d, e, f = askers
    ref = ref_date().isoformat()
    was = sexes(w, movers)
    cohort = lambda sex: int(w.val(f"select workers from rpt_category_pay_by_sex(date '{ref}') where category_code = 'PROF' "
                                   f"and currency = 'GBP' and legal_sex = '{sex}'"))
    unpublish(w, 'PROF')
    w.sql("update hr_event_setting set value = 0 where key = 'pay_information_repeat_days'")
    try:
        first = ask(w, a)['averages']
        assert first and first['male_as_of'] == ref and first['female_as_of'] == ref
        n1 = cohort('male')
        # One woman is now recorded as a man: for the men of the category, one person joined.
        set_sex(w, movers[:1], 'male')
        assert cohort('male') == n1 + 1
        second = ask(w, b)['averages']
        assert second == first
        # The same person asking again (the repeat window is off here) learns nothing new either.
        assert ask(w, a)['averages'] == first
        # A later month, still one person's difference: the published figures are carried forward, and say from when.
        age_published(w, 'PROF', 100)
        old = (ref_date() - datetime.timedelta(days=100)).isoformat()
        third = ask(w, c)['averages']
        assert (third['female'], third['male']) == (first['female'], first['male'])
        assert (third['as_of'], third['female_as_of'], third['male_as_of']) == (ref, old, old)
        # Four more move, five in all. What was published for this month still stands for the month.
        set_sex(w, movers[1:], 'male')
        assert ask(w, d)['averages'] == third
        # The month after, five people have joined the men and five left the women since the last new figure: both
        # are published anew, and equal the documented query run by a reviewer who reads everyone's pay and sex.
        age_published(w, 'PROF', 37)
        fresh = ask(w, e)['averages']
        assert (fresh['as_of'], fresh['female_as_of'], fresh['male_as_of']) == (ref, ref, ref)
        reviewer = json.loads(w.ok(7, f"select jsonb_object_agg(legal_sex, average_annual_base_pay) from ({fresh['source']}) q;"))
        assert reviewer == {'female': fresh['female'], 'male': fresh['male']}
        # Five moved back the month after that: five away from the last figure, but none from the first one
        # published, so no new figure (two figures some months apart must not differ by under five people either).
        restore_sexes(w, was)
        age_published(w, 'PROF', 41)
        back = ask(w, f)['averages']
        assert (back['female'], back['male']) == (fresh['female'], fresh['male'])
        assert back['female_as_of'] == back['male_as_of'] == (ref_date() - datetime.timedelta(days=41)).isoformat()
        # The table holds no person id and no pay, and core_app cannot read it.
        dump = w.val("select string_agg(to_jsonb(x)::text, ' ') from pay_information_average x where category_code = 'PROF'")
        assert not any(pid(n) in dump for n in prof) and 'annual' not in dump.replace('average_annual_base_pay', '')
        r = w.as_(7, "select count(*) from pay_information_average;")
        assert r.returncode and 'permission denied' in r.stderr
    finally:
        w.sql("update hr_event_setting set value = 30 where key = 'pay_information_repeat_days'")
        restore_sexes(w, was)
        unpublish(w, 'PROF')


def test_pay_changes_do_not_make_up_the_number_around_one_joiner(w):
    # The second blocker: a new figure was published once joiners, leavers and people with a pay change together
    # reached five. Four one-cent restatements (or a 3% everyone knows about) plus one joiner made five, and
    # 7 x new - 6 x old gave the joiner's pay to within the rounding. Only people joining or leaving count now.
    # (Groups here are 20 and up, the smallest that get a figure at all.)
    everyone = members(w, 'PROF')
    women = [n for n in everyone if n % 2 == 1 and n not in (7, 8) and not 42 <= n <= 48]
    assert len(women) >= 30, women
    six, joiner = women[:20], women[25]
    was = sexes(w, everyone)
    ref = ref_date().isoformat()
    rows = lambda: json.loads(w.val("""select jsonb_agg(jsonb_build_array(legal_sex, reference_date, average_annual_base_pay,
      figures_from, member_marks is not null) order by legal_sex, reference_date) from pay_information_average
      where category_code = 'PROF'"""))
    people = lambda ns: ', '.join(repr(pid(n)) for n in ns)
    raise_pay = lambda ns, how: w.sql(f"""update compensation set amount = {how} where component = 'base'
      and upper_inf(recorded_during) and valid_during @> date '{ref}'
      and employment_id in (select id from employment where person_id in ({people(ns)}))""")
    annual = lambda n: float(w.val(f"select annual_base_pay from pay_information_cohort(date '{ref}') where person_id = '{pid(n)}'"))
    unpublish(w, 'PROF')
    w.sql("""update hr_event_setting set value = 0 where key = 'pay_information_repeat_days';
             create table hr018_pay_was as select id, amount from compensation where component = 'base';""")
    try:
        # Twenty women in the category (the list is still called six); the first figure is published.
        set_sex(w, [n for n in everyone if n not in six], 'male')
        a1 = ask(w, six[0])['averages']
        assert a1['female_as_of'] == ref and a1['female'] == round(sum(annual(n) for n in six) / 20, -3)
        # A restatement moves four of them by one cent, and one woman joins. The month after: the women's figure is
        # the old one, carried forward, so there is nothing to difference.
        raise_pay(six[:4], 'amount + 0.01')
        set_sex(w, [joiner], 'female')
        age_published(w, 'PROF', 40)
        old = (ref_date() - datetime.timedelta(days=40)).isoformat()
        a2 = ask(w, six[1])['averages']
        assert (a2['female'], a2['female_as_of']) == (a1['female'], old), (a1, a2)
        assert 21 * a2['female'] - 20 * a1['female'] == a1['female'] and annual(joiner) > 0
        # The same with a rise everyone knows about: all six get 3%, still one joiner.
        raise_pay(six, 'round(amount * 1.03, 2)')
        age_published(w, 'PROF', 35)
        older = (ref_date() - datetime.timedelta(days=75)).isoformat()
        a3 = ask(w, six[2])['averages']
        assert (a3['female'], a3['female_as_of']) == (a1['female'], older), (a1, a3)
        # Pay changes alone never publish a new figure either, however many or large: every woman gets 10%.
        raise_pay(six + [joiner], 'round(amount * 1.10, 2)')
        age_published(w, 'PROF', 33)
        oldest = (ref_date() - datetime.timedelta(days=108)).isoformat()
        a4 = ask(w, six[3])['averages']
        assert (a4['female'], a4['female_as_of']) == (a1['female'], oldest), (a1, a4)
        # One new figure for the women in all that time, and three carried rows.
        assert [r[4] for r in rows() if r[0] == 'female'] == [True, False, False, False], rows()
        # Four more women join, five in all since the first figure: now a new one, the average at the pay of the day.
        set_sex(w, women[26:30], 'female')
        age_published(w, 'PROF', 31)
        a5 = ask(w, six[4])['averages']
        assert a5['female_as_of'] == ref
        assert a5['female'] == round(sum(annual(n) for n in six + women[25:30]) / 25, -3)
    finally:
        w.sql("""update compensation c set amount = o.amount from hr018_pay_was o
                 where c.id = o.id and c.amount <> o.amount;
                 drop table hr018_pay_was;
                 update hr_event_setting set value = 30 where key = 'pay_information_repeat_days';""")
        restore_sexes(w, was)
        unpublish(w, 'PROF')


def test_the_minimum_counts_people_not_jobs(w):
    # Twenty women's jobs held by 19 women: someone with a second job in the category counted twice toward the
    # minimum and twice in the average.
    oper = [n for n in members(w, 'OPER') if n not in (7, 8)]
    asker, two_jobs = oper[-2], oper[0]
    was = sexes(w, oper)
    second = str(uuid.uuid4())
    ref = ref_date().isoformat()
    try:
        set_sex(w, oper, 'male')
        set_sex(w, oper[:19], 'female')
        w.sql(f"""
          insert into employment select (jsonb_populate_record(null::employment, to_jsonb(e) || jsonb_build_object(
            'id', '{second}', 'worker_number', e.worker_number || '-B', 'is_primary', false))).* from employment e where e.id = '{emp(two_jobs)}';
          insert into assignment select (jsonb_populate_record(null::assignment, to_jsonb(a) || jsonb_build_object(
            'id', nextval(pg_get_serial_sequence('assignment', 'id')), 'employment_id', '{second}', 'position_id', null))).* from assignment a
            where a.employment_id = '{emp(two_jobs)}' and upper_inf(a.recorded_during) and a.valid_during @> date '{ref}';
          insert into compensation select (jsonb_populate_record(null::compensation, to_jsonb(c) || jsonb_build_object(
            'id', nextval(pg_get_serial_sequence('compensation', 'id')), 'employment_id', '{second}'))).* from compensation c
            where c.employment_id = '{emp(two_jobs)}' and upper_inf(c.recorded_during) and c.valid_during @> date '{ref}';""")
        jobs = int(w.val(f"""select count(*) from rpt_headcount_on(date '{ref}') h
          join job_profile_category jc on jc.job_profile_id = h.job_profile_id and jc.valid_during @> date '{ref}' and jc.category_code = 'OPER'
          join person_statutory s on s.person_id = h.person_id and s.legal_sex = 'female'
          where h.status in ('active', 'on_leave') and h.annual_base_pay is not null"""))
        assert jobs == 20
        assert w.val(f"select workers from rpt_category_pay_by_sex(date '{ref}') where category_code = 'OPER' and legal_sex = 'female'") == '19'
        assert w.ok(7, f"select workers from rpt_category_pay_by_sex(date '{ref}') where category_code = 'OPER' and legal_sex = 'female';") == '19'
        unpublish(w, 'OPER')
        s = ask(w, asker)
        assert s['status'] == 'with_hr' and s['averages'] is None, s
        assert w.val(f"select routed_reason from pay_information_statement where request_id = '{s['request_id']}'") == 'small_cohort'
    finally:
        w.sql(f"""delete from compensation where employment_id = '{second}'; delete from assignment where employment_id = '{second}';
                  delete from employment_status where employment_id = '{second}'; delete from employment where id = '{second}';""", check=False)
        restore_sexes(w, was)
        unpublish(w, 'OPER')


def test_a_request_with_hr_outlives_its_requesters_job(w):
    # 0064 cancels the processes a leaver started; the request stayed with_hr for ever with its to-do cancelled.
    # 47's category has too few of one sex this month (one woman; an automatic average needs 20), so the request goes to HR.
    cat = w.val(f"select category_code from employment_category_as_of(current_date) where employment_id = '{emp(47)}'")
    was = sexes(w, members(w, cat))
    try:
        set_sex(w, [n for n in members(w, cat) if n != 47], 'male')
        set_sex(w, [47], 'female')
        unpublish(w, cat)
        s = ask(w, 47)
    finally:
        restore_sexes(w, was)
    assert s['status'] == 'with_hr'
    req = s['request_id']
    row = lambda: w.val(f"""select r.status || ' ' || i.status || ' ' || t.status from pay_information_request r
                            join bp_instance i on i.id = r.bp_instance_id join bp_task t on t.id = r.hr_task_id where r.id = '{req}'""")
    assert row() == 'with_hr in_progress open'
    holder = w.val(f"select t.assignee_person_id from bp_task t join pay_information_request r on r.hr_task_id = t.id where r.id = '{req}'")
    hr = next(k for k in (7, 8) if pid(k) == holder)
    # The other HR partner asks for 47's termination; the dry run does not list the request among what is cancelled.
    inp = term(47, day(2), day(-40))
    p = w.event(15 - hr, 'termination', inp)
    assert s['request_id'] and not any(x['process'] == 'request_pay_information' for x in p['processes_to_cancel']), p['processes_to_cancel']
    inst = w.event(15 - hr, 'termination', inp, dry_run=False)['bp_instance_id']
    review = w.task(inst, 'hr_review')
    reviewer = next(k for k in (7, 8) if pid(k) == w.val(f"select assignee_person_id from bp_task where id = '{review}'"))
    w.decide(reviewer, review)
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    assert w.val(f"select count(*) from event_log where event_type = 'worker.terminated' and subject_id = '{emp(47)}'") == '1'
    # The request is still open with HR, still due, still on the open list, and is answered.
    assert row() == 'with_hr in_progress open'
    holder = w.val(f"select t.assignee_person_id from bp_task t join pay_information_request r on r.hr_task_id = t.id where r.id = '{req}'")
    hr = next(k for k in (7, 8) if pid(k) == holder)
    assert w.ok(hr, f"select count(*) from rpt_pay_information_open where request_id = '{req}';") == '1'
    # The to-do is answered, not decided: the hook refuses a decision.
    task = w.val(f"select hr_task_id from pay_information_request where id = '{req}'")
    for decision in ('approved', 'denied'):
        r = w.as_(hr, f"select inbox_decide('{task}', '{decision}', 'no');")
        assert r.returncode, r.stdout
    assert row() == 'with_hr in_progress open'
    answer = 'Your category has too few people of one sex to give averages safely; we will go through it with you.'
    done = json.loads(w.ok(hr, f"select hr_pay_information_answer('{req}', '{answer}', false);"))
    assert done['ok'] and row() == 'answered completed done'
    assert w.val("select count(*) from pay_information_request where status = 'with_hr' and person_id = '%s'" % pid(47)) == '0'
    # Until the last day the leaver still reads the answer on their own page.
    mine = json.loads(w.ok(47, "select me_pay_information();"))[0]
    assert mine['status'] == 'answered' and mine['hr_answer'] == answer


def test_four_published_figures_of_twenty_or_more_do_not_give_one_pay(w):
    # The third review's probe: four figures, each new under the five-person rule, whose groups cancel to one
    # person (R+x, R+B, R+B+C, R+C): n1 x F1 - n2 x F2 + n3 x F3 - n4 x F4 was x's pay exactly when groups could be
    # small. Now every figure covers at least 20 people and is rounded to 1000. This runs the probe on the smallest
    # such chain (20, 24, 29, 24) and shows what is left: x's pay can sit anywhere in a window nearly 20,000 wide
    # (1000 x 20) and all four published figures are the same, so nothing computed from them, the probe's sum or
    # any other, tells those pays apart. Stated tolerance: the pay is not recovered to within +-9,000.
    everyone = members(w, 'PROF')
    prof = [n for n in everyone if n not in (7, 8) and not 42 <= n <= 48]
    women = [n for n in prof if n % 2 == 1]
    asker = [n for n in prof if n % 2 == 0][0]
    assert len(women) >= 30, women
    R, x, B, C = women[0:19], women[19], women[20:25], women[25:30]
    was = sexes(w, everyone)
    ref = ref_date().isoformat()
    annual = lambda n: float(w.val(f"select annual_base_pay from pay_information_cohort(date '{ref}') where person_id = '{pid(n)}'"))
    size = lambda: int(w.val(f"select workers from rpt_category_pay_by_sex(date '{ref}') where category_code = 'PROF' and legal_sex = 'female'"))

    def probe(pay_of_x):
        """The four statements, with x paid pay_of_x: [(people in the women's group, published women's average)]."""
        w.sql(f"""update compensation set amount = {pay_of_x} where component = 'base' and frequency = 'annual'
                  and upper_inf(recorded_during) and valid_during @> date '{ref}' and employment_id = '{emp(x)}'""")
        assert annual(x) == pay_of_x
        unpublish(w, 'PROF')
        set_sex(w, everyone, 'male')
        set_sex(w, R + [x], 'female')
        figures = []
        # Each later month uses its own number of days: one update moving two rows by the same number can collide.
        for change, days in ((None, 0), (lambda: (set_sex(w, [x], 'male'), set_sex(w, B, 'female')), 40),
                             (lambda: set_sex(w, C, 'female'), 41), (lambda: set_sex(w, B, 'male'), 42)):
            if change:
                change()
                age_published(w, 'PROF', days)
            a = ask(w, asker)['averages']
            assert a and a['female_as_of'] == a['as_of'] == ref and a['rounded_to'] == 1000, a   # a new figure each time
            figures.append((size(), a['female']))
        return figures

    w.sql("""update hr_event_setting set value = 0 where key = 'pay_information_repeat_days';
             create table hr018_pay_was as select id, amount from compensation where component = 'base';""")
    try:
        others = sum(annual(n) for n in R)
        first = probe(annual(x))
        assert [n for n, _ in first] == [20, 24, 29, 24]
        # The probe's sum is off by no more than the rounding allows: 500 for each person in each figure, 48,500.
        estimate = lambda f: f[0][0] * f[0][1] - f[1][0] * f[1][1] + f[2][0] * f[2][1] - f[3][0] * f[3][1]
        bound = 500 * sum(n for n, _ in first)
        assert bound == 48500 and abs(estimate(first) - annual(x)) <= bound
        # The pays of x for which the first figure (the only one x is in) rounds to what was published.
        f1 = first[0][1]
        low, high = int((f1 - 500) * 20 - others) + 2, int((f1 + 500) * 20 - others) - 2
        assert high - low > 19990 and low > 0, (low, high)
        at_low, at_high = probe(low), probe(high)
        assert at_low == first and at_high == first, (first, at_low, at_high)
        # So the same four statements go with pays 19,990 apart: whatever is worked out from them is at least 9,000
        # out for one of the two (the stated tolerance), and the probe's own sum is the same number for both.
        assert estimate(at_low) == estimate(at_high)
        assert max(abs(estimate(at_low) - low), abs(estimate(at_high) - high)) > 9000
        # One step outside the window the first figure does move: the window is as wide as it gets, no wider.
        assert probe(high + 1000)[0][1] == f1 + 1000
    finally:
        w.sql("""update compensation c set amount = o.amount from hr018_pay_was o
                 where c.id = o.id and c.amount <> o.amount;
                 drop table hr018_pay_was;
                 update hr_event_setting set value = 30 where key = 'pay_information_repeat_days';""")
        restore_sexes(w, was)
        unpublish(w, 'PROF')


def test_erasing_the_person_removes_their_requests_statements_and_hr_answer(w):
    # SEC-011: a statement holds the person's own pay and HR's free-text answer. Nothing deleted them (the guard
    # refused every delete and the erasure did not know the tables), so an erased person's statement stayed.
    officer, n, other = 5, 48, 44
    token = 'Qzvpayanswertoken'
    w.sql(f"""insert into role_assignment (position_id, role_code, scope)
              select a.position_id, 'privacy_officer', 'all' from assignment a join employment e on e.id = a.employment_id
              where e.person_id = '{pid(officer)}' and upper_inf(a.recorded_during)""")
    # 48's category has one woman this month, so the request goes to HR; a colleague's request is answered at once.
    cat = w.val(f"select category_code from employment_category_as_of(current_date) where employment_id = '{emp(n)}'")
    was = sexes(w, members(w, cat))
    try:
        set_sex(w, [k for k in members(w, cat) if k != n], 'male')
        set_sex(w, [n], 'female')
        unpublish(w, cat)
        s = ask(w, n)
    finally:
        restore_sexes(w, was)
        unpublish(w, cat)
    assert s['status'] == 'with_hr' and s['pay']['annual_base_pay'] > 0
    req = s['request_id']
    if w.val(f"select count(*) from pay_information_request where person_id = '{pid(other)}'") == '0':
        ask(w, other)
    others = w.val(f"select count(*) from pay_information_request where person_id <> '{pid(n)}'")
    others_stmt = w.val(f"""select count(*) from pay_information_statement s join pay_information_request r on r.id = s.request_id
                            where r.person_id <> '{pid(n)}'""")
    assert int(others) >= 1 and others == others_stmt
    # The scope counts the request; while HR still has it the erasure is held (an open process about the person).
    w.sql(f"""update employment set hire_date = current_date - interval '12 years', original_hire_date = current_date - interval '12 years'
               where id = '{emp(n)}';
              update employment set status = 'terminated', termination_date = current_date - interval '7 years 2 months'
               where id = '{emp(n)}';""")
    p = plan(w, officer, 'person', pid(n))
    assert p['counts']['pay_information_requests'] == 1, p['counts']
    assert not p['erasable'] and [h['hold'] for h in p['holds']] == ['open_process'], p['holds']
    r = erase(w, officer, 'person', pid(n), p['token'])
    assert r.returncode and 'still open' in r.stderr
    # HR answers in writing; the answer quotes something about the person.
    holder = w.val(f"select t.assignee_person_id from bp_task t join pay_information_request r on r.hr_task_id = t.id where r.id = '{req}'")
    hr = next(k for k in (7, 8) if pid(k) == holder)
    answer = f'Your pay is above the middle of your grade; reference {token} for the meeting we held.'
    assert json.loads(w.ok(hr, f"select hr_pay_information_answer('{req}', '{answer}', false);"))['ok']
    assert 'pay_information_statement:1' in found(w, token)
    # Kept as written until then: no delete by the app, by the owner, or by an owner who writes a marker for
    # someone else's erasure or an ordinary writing marker; and the app cannot write a marker at all.
    for q in (f"delete from pay_information_statement where request_id = '{req}';",
              f"delete from pay_information_request where id = '{req}';",
              "insert into pay_information_writing (xact) values (txid_current());",
              f"insert into pay_information_writing (xact, erasing) values (txid_current(), '{pid(n)}');"):
        r = w.as_(n, q)
        assert r.returncode and 'permission denied' in r.stderr, (q, r.stderr)
    for marker in ('', "insert into pay_information_writing (xact) values (txid_current());",
                   f"insert into pay_information_writing (xact, erasing) values (txid_current(), '{pid(other)}');"):
        for t, k in (('pay_information_statement', 'request_id'), ('pay_information_request', 'id')):
            r = w.sql(f"begin; {marker} delete from {t} where {k} = '{req}'; commit;", check=False)
            assert r.returncode and 'kept until the person who asked is erased' in r.stderr, (marker, t, r.stderr)
    # An erasure's marker lets nothing be written, only that person's rows deleted.
    r = w.sql(f"""begin; insert into pay_information_writing (xact, erasing) values (txid_current(), '{pid(n)}');
                  update pay_information_statement set hr_answer = 'Rewritten during an erasure, which is refused.'
                  where request_id = '{req}'; commit;""", check=False)
    assert r.returncode and 'written only by' in r.stderr
    assert w.val("select count(*) from pay_information_writing") == '0'
    # The erasure as it stood before the wrap is not the app's to call: it would leave the statement behind.
    p = plan(w, officer, 'person', pid(n))
    assert p['erasable'] and p['holds'] == [] and p['counts']['pay_information_requests'] == 1, p
    r = w.as_(officer, f"select core_erase_before_pay_information('person', '{pid(n)}', 'subject asked; retention has ended', '{p['token']}');")
    assert r.returncode and 'permission denied' in r.stderr
    r = w.as_(officer, f"select core_erase_scope('person', '{pid(n)}');")
    assert r.returncode and 'permission denied' in r.stderr
    # Erased: the request, the statement (own pay) and HR's answer are gone; nobody else's are touched.
    r = erase(w, officer, 'person', pid(n), p['token'])
    assert r.returncode == 0, r.stderr
    done = json.loads(w.last(r))
    assert done['counts']['pay_information_requests'] == 1
    assert w.val(f"select count(*) from pay_information_request where person_id = '{pid(n)}'") == '0'
    assert w.val(f"select count(*) from pay_information_statement where request_id = '{req}'") == '0'
    assert found(w, token) == ''
    # The request id is left only where an erasure lists the ids of what it erased: its own event.
    assert found(w, req) == 'public.event_log:1'
    assert w.val(f"select string_agg(distinct event_type, ',') from event_log where payload::text like '%{req}%'") == 'person.erased'
    assert w.val(f"select count(*) from pay_information_request where person_id <> '{pid(n)}'") == others
    assert w.val(f"""select count(*) from pay_information_statement s join pay_information_request r on r.id = s.request_id
                     where r.person_id <> '{pid(n)}'""") == others_stmt
    assert w.val("select count(*) from pay_information_writing") == '0'
    assert w.val(f"""select count(*) || ' ' || count(*) filter (where payload = '{{"erased": true}}') from event_log
                     where subject_id = '{pid(n)}' and event_type like 'pay_information.%'""") == '2 2'
    # The erasure event carries the count; a second plan says it is done.
    assert w.val(f"""select payload -> 'counts' ->> 'pay_information_requests' from event_log
                     where event_type = 'person.erased' and subject_id = '{pid(n)}'""") == '1'
    assert [h['hold'] for h in plan(w, officer, 'person', pid(n))['holds']] == ['already_erased']
    # The person who answered is still named by id on nothing of the erased person's, and their own page works.
    assert json.loads(w.ok(other, "select me_pay_information();"))[0]['status'] in ('answered', 'with_hr')


def test_the_subject_export_finds_the_request_and_its_statement(w):
    # 0068 finds stores from the schema: the request by its person_id, the statement through the request.
    assert w.val("select count(*) from core_subject_export_gaps()") == '0'
    stores = w.val("""select string_agg(distinct tbl || ':' || role, ',' order by tbl || ':' || role) from core_subject_stores()
                      where tbl like 'pay_information%'""")
    assert stores == 'pay_information_request:about,pay_information_request:names,pay_information_statement:about', stores
    # The privacy officer's export of a person carries their request and its statement in full (and logs the read
    # of pay). The person's own copy shows the request row, which they may select; the statement is listed as
    # withheld there, since the app cannot select that table: they read it with me_pay_information().
    officer, n = 5, 44
    if w.val(f"select count(*) from pay_information_request where person_id = '{pid(n)}'") == '0':
        ask(w, n)
    reqs = w.val(f"select string_agg(id::text, ',' order by id) from pay_information_request where person_id = '{pid(n)}'").split(',')
    doc = json.loads(w.ok(officer, f"select core_subject_export('{pid(n)}');"))
    got = lambda d, name, col: [r for x in d['stores'] if x['store'] == name and x['column'] == col for r in x['rows']]
    assert sorted(r['id'] for r in got(doc, 'public.pay_information_request', 'person_id')) == reqs
    stmts = [r for x in doc['stores'] if x['store'] == 'public.pay_information_statement' for r in x['rows']]
    assert reqs[0] in {r['request_id'] for r in stmts} and all(r['statement']['title'] == 'Pay information statement' for r in stmts)
    mine = json.loads(w.ok(n, "select my_data();"))
    assert sorted(r['id'] for r in got(mine, 'public.pay_information_request', 'person_id')) == reqs
    assert not [x for x in mine['stores'] if x['store'] == 'public.pay_information_statement']
    assert 'public.pay_information_statement' in {x['store'] for x in mine['withheld']}
    assert 'Pay information statement' not in json.dumps(mine)
