"""HR-023: the awkward people and manager cases in the core seed, each with a written expected answer.

seed/cases.json lists every case, the seeded person or org unit that carries it and the expected answer to at least
one question. These tests run each answer against a freshly migrated and seeded database, assert headcount and FTE
on two dates against the hand-computed values in the file, name one test per manager case, and seed a second
database to prove the row counts and the case ids are the same on every run.

Same setup as test_core.py. Nothing here changes the seeded database: the one test that writes rolls back.
"""
import hashlib, json, os, subprocess, uuid
import pytest

from test_core import CORE, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')

DOC = json.load(open(os.path.join(CORE, 'seed', 'cases.json')))
CASES = {c['key']: c for c in DOC['cases']}
# Every case HR-023 names. A case dropped from the file fails here; one dropped from the seed fails below.
REQUIRED = ['leaver', 'rehire', 'two_employments', 'part_time', 'term_time', 'long_leave', 'pre_hire', 'future_transfer',
            'retro_correction', 'vacant_manager_seat', 'manager_of_one', 'project_manager_not_line_manager',
            'manager_on_leave_with_delegation', 'manager_change_mid_month', 'small_team']
CARRIER_SQL = {'person': "select id from person where public_id = '{public_id}'",
               'position': "select id from position where public_id = '{public_id}'",
               'org_unit': "select id from org_unit where code = '{code}'"}
# The tables whose rows the seed writes, for the two-run comparison (expected_counts.csv names most of them).
SEEDED = ['currency', 'ref_code', 'company', 'org_unit', 'org_closure', 'job_profile', 'person', 'position', 'employment',
          'employment_status', 'event_log', 'assignment', 'org_assignment', 'task_delegation', 'bp_definition']


def uid(label, n):
    return str(uuid.UUID(hashlib.md5(f'{label}:{n}'.encode()).hexdigest()))


def pid(n):
    return uid('person', n)


def emp(n):
    return uid('employment', n)


def new_db(prefix):
    name = f'{prefix}_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    run(os.path.join(CORE, 'migrate.sh'), '-d', name)
    run(os.path.join(CORE, 'seed.sh'), '-d', name)
    return name


def drop_db(name):
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


@pytest.fixture(scope='module')
def db():
    name = new_db('cases_test')
    try:
        yield name
    finally:
        drop_db(name)


def q(db, script):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', '-'],
                       input=script, capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f'psql failed:\n{script}\n{r.stdout}\n{r.stderr}')
    return r.stdout.strip()


def last(db, script):
    return q(db, script).splitlines()[-1]


def approver(db, subject_n, on=None):
    """(assignee, normal assignee or '-', fallback reason or '-') as person ids, on a date (default today)."""
    d = f", null, date '{on}'" if on else ''
    return tuple(last(db, f"select assignee_person_id, coalesce(normal_assignee_person_id::text, '-'), "
                          f"coalesce(fallback_reason, '-') from resolve_approver('manager', '{emp(subject_n)}'{d});").split('|'))


# ---------------------------------------------------------------------------------------------------------------
# The cases file against the seeded database.
def test_the_cases_file_lists_every_named_case_with_an_answer():
    assert sorted(CASES) == sorted(REQUIRED)
    for key, c in CASES.items():
        assert c['carrier']['kind'] in ('person', 'org_unit'), key
        assert c['checks'], f'{key} has no expected answer'
        for k in c['checks']:
            assert k['question'] and k['answer'] and k['sql'] and k['expected'] != '', key


@pytest.mark.parametrize('key', REQUIRED)
def test_listed_case_is_in_the_seeded_database(db, key):
    c = CASES[key]
    for carrier in [c['carrier']] + c.get('also', []):
        got = q(db, CARRIER_SQL[carrier['kind']].format(**carrier))
        assert got == carrier['id'], f"{key}: {carrier} is not in the seeded database (found {got or 'nothing'})"


@pytest.mark.parametrize('key,n', [(c['key'], i) for c in DOC['cases'] for i in range(len(c['checks']))])
def test_case_answer(db, key, n):
    k = CASES[key]['checks'][n]
    assert q(db, k['sql']) == k['expected'], f"{key}: {k['question']} (written answer: {k['answer']})"


def test_headcount_and_fte_on_two_dates_match_the_hand_computed_values_and_not_the_row_count(db):
    people, employments = int(q(db, 'select count(*) from person')), int(q(db, 'select count(*) from employment'))
    assert [t['as_of'] for t in DOC['totals']] == ['2026-06-30', '2026-11-30']
    # Written here as well as in the file, so a change to either is a deliberate change to both.
    by_hand = {'2026-06-30': (233, '232.15', 234), '2026-11-30': (232, '231.15', 233)}
    for t in DOC['totals']:
        assert (t['headcount'], t['fte'], t['employments']) == by_hand[t['as_of']]
        assert (t['person_rows'], t['employment_rows']) == (people, employments)
        assert int(q(db, t['sql']['headcount'])) == t['headcount'], t['as_of']
        assert q(db, t['sql']['fte']) == t['fte'], t['as_of']
        assert int(q(db, t['sql']['employments'])) == t['employments'], t['as_of']
        # The awkward cases are what make these differ from counting rows.
        assert t['headcount'] < people and t['employments'] < employments
        assert float(t['fte']) < t['headcount'] < t['employments']
    assert DOC['totals'][0]['headcount'] != DOC['totals'][1]['headcount']


def test_the_seed_leaves_no_manager_projection_disagreeing_with_the_org_manager(db):
    # assignment.manager_employment_id of every case agrees with the manager position (HR-026), vacant seat included.
    assert q(db, 'select count(*) from manager_source_disagreement') == '0'


def test_an_ended_employment_keeps_its_org_memberships_as_they_were_known_before_the_termination_was_entered(db):
    # The leaver (entered 2026-08-03) and the rehire's first job (entered 2022-09-01): company and cost center each
    # have an open-ended version recorded from the hire until that entry, then one ending on the last day under the
    # termination event. A single version recorded from the hire would say the end was known on the first day.
    for n, entered, end in ((220, '2026-08-03', '2026-09-01'), (301, '2022-09-01', '2022-10-01')):
        rows = q(db, f"""select org_type || ' ' || coalesce(upper(valid_during)::text, 'open') || ' ' ||
            coalesce(upper(recorded_during)::date::text, 'current') || ' ' || l.event_type
          from org_assignment m join event_log l on l.id = m.event_id where m.employment_id = '{emp(n)}'
          order by org_type, lower(recorded_during)""").splitlines()
        assert rows == [f'company open {entered} worker.hired', f'company {end} current worker.terminated',
                        f'cost_center open {entered} worker.hired', f'cost_center {end} current worker.terminated'], n
        # As known the day before the entry, the membership had no end; the same holds for the assignment.
        assert q(db, f"""select count(*) from org_assignment where employment_id = '{emp(n)}'
          and recorded_during @> (timestamptz '{entered}' - interval '1 day') and upper_inf(valid_during)""") == '2'
        assert q(db, f"""select upper_inf(valid_during) from assignment_as_of('{emp(n)}', date '{end}',
          timestamptz '{entered}' - interval '1 day')""") == 't'


def test_every_seed_event_is_marked_as_seed_data(db):
    # actor_service 'seed' on every seed event, the delegation event included (it also names the delegator as the actor).
    # Person detail events (HR-024) are written by the detail triggers, not by the seed, so they are not seed events;
    # nor are leave.accrued events (HR-005), written when the seed posts the leave plan lines that are due.
    assert q(db, """select count(*) from event_log where subject_type <> 'person_detail' and event_type <> 'leave.accrued'
      and actor_service is distinct from 'seed'""") == '0'
    assert q(db, f"""select e.actor_person_id || '|' || e.actor_service from task_delegation d
      join event_log e on e.id = d.event_id""") == f"{pid(214)}|seed"


def test_at_most_one_primary_employment_per_person_at_a_time(db):
    # The rehire's first employment is primary in its own period; no two primary employments of a person overlap.
    assert q(db, f"select string_agg(is_primary::text, ',' order by hire_date) from employment where person_id = '{pid(221)}'") == 'true,true'
    assert q(db, """select count(*) from employment a join employment b on b.person_id = a.person_id and b.id > a.id
      where a.is_primary and b.is_primary
        and daterange(a.hire_date, a.termination_date + 1) && daterange(b.hire_date, b.termination_date + 1)""") == '0'


# ---------------------------------------------------------------------------------------------------------------
# One named test per manager case: who is the approver.
def test_vacant_manager_seat_approver_is_the_department_head(db):
    # Team 44's manager position POS-000303 is open and nobody holds it.
    assert q(db, f"select count(*) from approver_holder('{uid('position', 303)}')") == '0'
    for member in (221, 223, 225, 227):
        assert approver(db, member) == (pid(211), '-', 'vacant'), member


def test_manager_of_one_approves_for_their_only_report(db):
    assert q(db, f"select count(*) from worker_current where manager_employment_id = '{emp(212)}'") == '1'
    assert approver(db, 213) == (pid(212), '-', '-')
    # The manager's own request goes to the department head, which is the normal case.
    assert approver(db, 212) == (pid(211), '-', '-')


def test_project_manager_who_is_not_the_line_manager_does_not_approve(db):
    # Person 232 is on Project Aurora (a matrix org managed by person 218) and sits in team 48 (lead: person 230).
    on_project = q(db, f"""select count(*) from org_assignment oa join org_unit o on o.id = oa.org_unit_id
      where oa.employment_id = '{emp(232)}' and o.code = 'PRJ-AURORA' and oa.valid_during @> current_date""")
    assert on_project == '1'
    assert q(db, f"""select h.person_id from org_unit o cross join lateral approver_holder(o.manager_position_id) h
      where o.code = 'PRJ-AURORA'""") == pid(218)
    assignee, normal, reason = approver(db, 232)
    assert (assignee, normal, reason) == (pid(230), '-', '-')
    assert assignee != pid(218)
    # Only the role 'manager' resolves: there is no project role to route to, and asking for one is an error.
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c',
                        f"select * from resolve_approver('project_manager', '{emp(232)}')"], capture_output=True, text=True)
    assert r.returncode and 'no resolution rule for approver role project_manager' in r.stderr


def test_manager_on_leave_delegation_inside_and_outside_its_dates(db):
    # Person 214 leads team 46, is on leave from 2026-10-05 and delegated to person 212 for 2026-10-05..2027-01-29.
    assert q(db, f"select status from worker_current where id = '{emp(214)}'") == 'on_leave'
    # A new request from the team: the seat counts as vacant while its holder is not active, so it goes to the
    # department head and records who it would normally have gone to. The delegate is not the approver of new tasks.
    assert approver(db, 215) == (pid(211), pid(214), 'vacant')
    assert approver(db, 216) == (pid(211), pid(214), 'vacant')
    # A task that was already waiting for 214 when the leave began: who may decide it on a date.
    out = q(db, f"""begin;
insert into bp_instance (id, bp_type, bp_version, subject_type, subject_id, initiator_person_id, input)
values ('{uid('test_instance', 1)}', 'hire', 1, 'employment', '{emp(215)}', '{pid(215)}', '{{}}');
insert into bp_task (id, bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status)
values ('{uid('test_task', 1)}', '{uid('test_instance', 1)}', 'approve', 'approval', 'manager', '{pid(214)}', 'open');
select d || '|' || who || '|' || a.allowed || '|' || coalesce(a.on_behalf_of::text, '-')
from unnest(array[date '2026-10-04', date '2026-10-05', date '2026-12-01', date '2027-01-29', date '2027-01-30']) d,
     (values ('delegate', '{pid(212)}'::uuid), ('manager', '{pid(214)}'), ('head', '{pid(211)}')) p(who, person),
     lateral inbox_access('{uid('test_task', 1)}', p.person, d) a
order by d, who;
rollback;""").splitlines()
    got = {tuple(l.split('|')[:2]): tuple(l.split('|')[2:]) for l in out}
    inside, outside = ('2026-10-05', '2026-12-01', '2027-01-29'), ('2026-10-04', '2027-01-30')
    for d in inside:
        assert got[(d, 'delegate')] == ('true', pid(214)), d       # the delegate decides, on behalf of the manager
    for d in outside:
        assert got[(d, 'delegate')] == ('false', '-'), d           # the day before and the day after: not theirs
    for d in inside + outside:
        assert got[(d, 'manager')] == ('true', '-'), d             # it stays the manager's own task throughout
        assert got[(d, 'head')] == ('false', '-'), d               # and nobody else's
    assert q(db, 'select count(*) from bp_task') == '0'            # rolled back: the seed holds no tasks


def test_mid_month_manager_change_approver_before_and_after_the_change_date(db):
    # Person 217 moves from team 47 (lead 218) to team 48 (lead 230) on 2026-10-15.
    assert approver(db, 217, on='2026-10-01') == (pid(218), '-', '-')
    assert approver(db, 217, on='2026-10-14') == (pid(218), '-', '-')
    assert approver(db, 217, on='2026-10-15') == (pid(230), '-', '-')
    assert approver(db, 217, on='2026-10-31') == (pid(230), '-', '-')
    assert approver(db, 217) == (pid(230), '-', '-')


def test_future_dated_transfer_approver_changes_only_on_the_transfer_date(db):
    # Person 231 moves from team 48 (lead 230) to team 47 (lead 218) on 2099-02-01.
    assert approver(db, 231) == (pid(230), '-', '-')
    assert approver(db, 231, on='2099-01-31') == (pid(230), '-', '-')
    assert approver(db, 231, on='2099-02-01') == (pid(218), '-', '-')


def test_each_of_two_concurrent_employments_has_its_own_approver(db):
    assert approver(db, 222) == (pid(211), '-', 'vacant')          # primary job, team 44 (vacant seat)
    assert approver(db, 302) == (pid(230), '-', '-')               # second job, team 48


# ---------------------------------------------------------------------------------------------------------------
# Deterministic: a second empty database, migrated and seeded the same way, has the same counts and the same ids.
def test_two_seed_runs_give_identical_row_counts_and_case_ids(db):
    counts = ' union all '.join(f"select '{t}=' || count(*) from {t}" for t in SEEDED)
    ids = """select string_agg(id::text, ',' order by id) from (
  select id from person union all select id from employment union all select id from position union all select id from org_unit) x;
select string_agg(id || ':' || event_type || ':' || subject_id || ':' || effective_date || ':' ||
                  case when event_type = 'leave.accrued' then '' else recorded_at::text end, ',' order by id) from event_log
where subject_type <> 'person_detail';
select string_agg(id || ':' || employment_id || ':' || coalesce(position_id::text, '') || ':' || valid_during || ':' || recorded_during
                  || ':' || fte || ':' || event_id, ',' order by id) from assignment;
select string_agg(id || ':' || delegator_person_id || ':' || delegate_person_id || ':' || valid_during || ':' || event_id, ',' order by id)
from task_delegation;
select string_agg(id || ':' || employment_id || ':' || status || ':' || valid_during || ':' || coalesce(event_id::text, ''), ',' order by id)
from employment_status;"""
    other = new_db('cases_twin')
    try:
        assert q(other, counts) == q(db, counts)
        assert q(other, ids) == q(db, ids)
        for c in DOC['cases']:
            for carrier in [c['carrier']] + c.get('also', []):
                sql = CARRIER_SQL[carrier['kind']].format(**carrier)
                assert q(other, sql) == q(db, sql) == carrier['id'], c['key']
    finally:
        drop_db(other)
    # And the ids are the documented md5(label:number), people numbered from 210.
    assert CASES['leaver']['carrier']['id'] == pid(220)
    assert CASES['small_team']['carrier']['id'] == uid('sup', 49)
    assert q(db, "select count(*) from person where public_id > 'P-000209'") == '25'
