"""PSA-011: staff a project by asking. The shortlist leaves out anyone already at capacity or on approved leave for
the window and gives each candidate a skill match, free hours and a reason; the ranking is the same every time and
needs no model; a project manager's soft booking becomes hard only through a resource manager, with assignment.changed
and resource_request.filled events; over-allocating shows in the dry run and commits a capacity.alert; and the
capacity read returns the bookings a time-off request would collide with.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_staffing.py -q
Skipped when no Postgres server answers.
"""
import json
import os
import subprocess
import uuid

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_staffing_test_{os.getpid()}'
FROM, TO = '2027-01-04', '2027-01-29'          # four whole weeks, Monday to Friday
SKILLS = json.dumps([{'skill': 'Data migration', 'min': 3}])


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB,
                           '-c', 'set search_path = psa, public', '-c', sql], capture_output=True, text=True)


def q(sql):
    r = psql(sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def session(person_id, sql, agent=None):
    auth = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{person_id}' "
             f"returning auth_user_id").split('\n')[0]
    claims = {'sub': auth, **({'via_agent': agent} if agent else {})}
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB], capture_output=True, text=True,
                          input=f"""begin; set local role core_app; set local search_path = psa, public;
set local request.jwt.claims = '{json.dumps(claims)}';
set local app.person_id = '{person_id}';
{sql};
commit;""")


def as_person(person_id, sql, agent=None):
    r = session(person_id, sql, agent)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def emp(worker):
    return q(f"select id from employment where worker_number = '{worker}'")


def person(worker):
    return q(f"select person_id from employment where worker_number = '{worker}'")


def shortlist(who, hours=22.5, project=None):
    p = f", '{project}'" if project else ''
    rows = as_person(who, f"select coalesce(json_agg(f), '[]') from find_available_people('{SKILLS}', date '{FROM}', "
                          f"date '{TO}', {hours}{p}) f")
    return json.loads(rows)


def events(kind, subject):
    return int(q(f"select count(*) from event_log where event_type = '{kind}' and subject_id = '{subject}'"))


W = {}


@pytest.fixture(scope='module')
def w():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        W['rm'] = q("select person_id from staffing_role where role = 'resource_manager' limit 1")
        W['pm'] = q("select manager_person_id from project where code = 'PRJ-003'")
        W['prj3'] = q("select id from project where code = 'PRJ-003'")
        W['prj2'] = q("select id from project where code = 'PRJ-002'")
        assert W['rm'] != W['pm']
        # The HR owner approves leave nobody above the worker can (HR-026 fallback): here the resource manager.
        q(f"update approval_setting set value = (select public_id from person where id = '{W['rm']}') "
          f"where key = 'hr_owner_public_id'")
        # PSA-0045 (Data migration 4) takes the whole window off, approved by their approver.
        out = json.loads(as_person(person('PSA-0045'), f"select leave_submit('ANNUAL', date '{FROM}', date '{TO}', null, "
                                                        f"'{uuid.uuid4()}')"))
        approver = q(f"select approver_person_id from leave_request where bp_task_id = '{out['bp_task_id']}'")
        as_person(approver, f"select leave_decide('{out['bp_task_id']}', 'approve', 'ok', '{uuid.uuid4()}')")
        assert q(f"select status from leave_request where bp_task_id = '{out['bp_task_id']}'") == 'approved'
        # PSA-0059 (Data migration 4) takes two days off in the second week: still free enough to be staffed.
        out = json.loads(as_person(person('PSA-0059'), f"select leave_submit('ANNUAL', date '2027-01-12', date '2027-01-13', "
                                                        f"'Private', '{uuid.uuid4()}')"))
        approver = q(f"select approver_person_id from leave_request where bp_task_id = '{out['bp_task_id']}'")
        as_person(approver, f"select leave_decide('{out['bp_task_id']}', 'approve', 'ok', '{uuid.uuid4()}')")
        # PSA-0058 (Data migration 4) is booked full time on another project for the window.
        rid = q(f"insert into resource_request (project_id, status, start_date, end_date, hours_per_week) "
                f"values ('{W['prj2']}', 'open', date '{FROM}', date '{TO}', 37.5) returning id").split('\n')[0]
        as_person(W['rm'], f"select assign_resource('{rid}', '{emp('PSA-0058')}', 'hard', true)")
        W['full_request'] = rid
        yield W
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_the_shortlist_leaves_out_the_fully_booked_and_people_on_leave_and_explains_each_candidate(w):
    rows = shortlist(w['rm'])
    names = {r['employment_id'] for r in rows}
    assert emp('PSA-0045') not in names, 'on approved leave for the window'
    assert emp('PSA-0058') not in names, 'already booked full time'
    for worker in ('PSA-0057', 'PSA-0059', 'PSA-0033', 'PSA-0046', 'PSA-0047'):
        assert emp(worker) in names, worker
    for r in rows:
        assert 0 < float(r['skill_match']) <= 1
        assert float(r['free_hours_per_week']) >= 22.5
    # Somebody else's project, or no staffing role at all: refused.
    refused(session(person('PSA-0001'), f"select count(*) from find_available_people('{SKILLS}', date '{FROM}', date '{TO}', 22.5)"),
            'resource manager')
    # The project's manager may search for their own project.
    assert {r['employment_id'] for r in shortlist(w['pm'], project=w['prj3'])} == names


def test_proposals_rank_by_rules_the_same_every_time_and_write_nothing(w):
    rid = as_person(w['pm'], f"select open_resource_request('{w['prj3']}', null, date '{FROM}', date '{TO}', 22.5, '{SKILLS}', "
                             f"'Data engineering, three days a week')")
    assert q(f"select status || '|' || hours_per_week from resource_request where id = '{rid}'") == 'open|22.50'
    assert events('resource_request.opened', rid) == 1
    before = q("select (select count(*) from event_log) || '|' || (select count(*) from staffing_ranking) || '|' || "
               "(select count(*) from resource_assignment)")
    sql = f"select json_agg(p order by p.rank) from propose_staffing('{rid}', 5) p"
    first = json.loads(as_person(w['pm'], sql))
    assert json.loads(as_person(w['pm'], sql)) == first
    # The resource manager gets the same people in the same order (they may also see leave figures).
    assert [p['employment_id'] for p in json.loads(as_person(w['rm'], sql))] == [p['employment_id'] for p in first]
    assert [p['rank'] for p in first] == [1, 2, 3, 4, 5]
    keys = [(-float(p['skill_match']), -float(p['free_hours_per_week']), p['employment_id']) for p in first]
    assert keys == sorted(keys)
    for p in first:
        assert p['reason'].startswith(p['name']) and 'required skills' in p['reason'] and '22.5 h asked' in p['reason']
        assert p['factors']['ranked_by'] == 'rules_v1'
    assert q("select (select count(*) from event_log) || '|' || (select count(*) from staffing_ranking) || '|' || "
             "(select count(*) from resource_assignment)") == before
    W['request'], W['top'] = rid, first[0]['employment_id']


def test_a_soft_booking_becomes_hard_only_through_a_resource_manager(w):
    rid, who = w['request'], w['top']
    dry = json.loads(as_person(w['pm'], f"select assign_resource('{rid}', '{who}')"))
    assert dry['applied'] is False and dry['booking'] == 'soft' and len(dry['weeks']) == 4
    assert all(float(x['adds']) == 22.5 for x in dry['weeks']) and dry['capacity_alert'] is False
    assert q(f"select count(*) from resource_assignment where resource_request_id = '{rid}'") == '0'
    refused(session(w['pm'], f"select assign_resource('{rid}', '{who}', 'hard', true)"), 'only a resource manager')
    refused(session(w['pm'], f"select assign_resource('{rid}', '{who}', 'soft', true)", agent='psa-agent'), 'a person commits it')
    done = json.loads(as_person(w['pm'], f"select assign_resource('{rid}', '{who}', 'soft', true)"))
    aid = done['resource_assignment_id']
    assert q(f"select booking_type || '|' || booked_by_person_id from resource_assignment where id = '{aid}'") == f"soft|{w['pm']}"
    assert q(f"select status from resource_request where id = '{rid}'") == 'soft_booked'
    assert q(f"select sum(hours) from resource_allocation where resource_assignment_id = '{aid}'") == '90.00'
    assert events('assignment.changed', aid) == 1 and events('resource_request.filled', rid) == 0
    # The project manager cannot make it hard; the resource manager can.
    refused(session(w['pm'], f"select confirm_booking('{aid}')"), 'resource manager')
    as_person(w['rm'], f"select confirm_booking('{aid}')")
    assert q(f"select booking_type || '|' || hard_booked_by_person_id from resource_assignment where id = '{aid}'") == f"hard|{w['rm']}"
    assert q(f"select status from resource_request where id = '{rid}'") == 'filled'
    assert events('assignment.changed', aid) == 2 and events('resource_request.filled', rid) == 1
    refused(session(w['rm'], f"select confirm_booking('{aid}')"), 'no soft booking')
    refused(session(w['pm'], f"select assign_resource('{rid}', '{who}', 'soft', true)"), 'not open')


def test_over_allocation_shows_in_the_dry_run_and_commits_a_capacity_alert(w):
    rid = as_person(w['pm'], f"select open_resource_request('{w['prj3']}', null, date '{FROM}', date '{TO}', 15)")
    who = emp('PSA-0058')       # already booked 37.5 hours a week
    dry = json.loads(as_person(w['pm'], f"select assign_resource('{rid}', '{who}')"))
    assert dry['capacity_alert'] is True and len(dry['over_allocated_weeks']) == 4
    assert all(float(x['pct']) == 140.0 for x in dry['weeks'])
    assert events('capacity.alert', who) == 0
    as_person(w['pm'], f"select assign_resource('{rid}', '{who}', 'soft', true)")
    assert events('capacity.alert', who) == 1
    payload = json.loads(q(f"select payload from event_log where event_type = 'capacity.alert' and subject_id = '{who}'"))
    assert payload['weeks'] == dry['over_allocated_weeks']


def test_the_capacity_read_returns_the_bookings_time_off_would_collide_with(w):
    who = emp('PSA-0058')
    mine = as_person(person('PSA-0058'), f"select json_agg(c) from capacity_for('{who}', date '2027-01-11', date '2027-01-15') c")
    rows = json.loads(mine)
    assert {(r['project_code'], r['booking_type'], float(r['hours'])) for r in rows} == {('PRJ-002', 'hard', 37.5), ('PRJ-003', 'soft', 15.0)}
    assert all(r['week_start'] == '2027-01-11' for r in rows)
    # A resource manager reads it too; a colleague with no line over them does not.
    assert len(json.loads(as_person(w['rm'], f"select json_agg(c) from capacity_for('{who}', date '2027-01-11', date '2027-01-15') c"))) == 2
    refused(session(person('PSA-0001'), f"select count(*) from capacity_for('{who}', date '2027-01-11', date '2027-01-15')"),
            'not your record')


def test_only_a_resource_manager_or_the_workers_own_line_sees_leave_and_it_still_counts(w):
    who = emp('PSA-0059')
    # The project manager here is neither a resource manager nor able to read PSA-0059's employment.
    assert as_person(w['pm'], f"select core_can('{person('PSA-0059')}', 'employment')") == 'f'
    pm_rows = {r['employment_id']: r for r in shortlist(w['pm'], project=w['prj3'])}
    rm_rows = {r['employment_id']: r for r in shortlist(w['rm'])}
    assert rm_rows[who]['leave_days'] == 2
    assert pm_rows[who]['leave_days'] is None
    # Nobody's leave shows to the project manager except their own (they may read their own employment).
    own = q(f"select id from employment where person_id = '{w['pm']}'")
    assert all(r['leave_days'] is None for k, r in pm_rows.items() if k != own)
    # Leave still counts: the worker away for the whole window is left out for both.
    assert emp('PSA-0045') not in pm_rows and emp('PSA-0045') not in rm_rows
    rid = as_person(w['pm'], f"select open_resource_request('{w['prj3']}', null, date '{FROM}', date '{TO}', 22.5, '{SKILLS}')")
    sql = f"select json_agg(p order by p.rank) from propose_staffing('{rid}', 20) p"
    pm_prop = {p['employment_id']: p for p in json.loads(as_person(w['pm'], sql))}
    rm_prop = {p['employment_id']: p for p in json.loads(as_person(w['rm'], sql))}
    assert 'leave' not in pm_prop[who]['reason'] and pm_prop[who]['factors']['leave_days'] is None
    assert '2 days of approved leave' in rm_prop[who]['reason']
    assert [p for p in pm_prop] == [p for p in rm_prop], 'the same order for both'
    # The dry run: the project manager sees one 'unavailable' figure a week; the resource manager sees the leave.
    pm_dry = json.loads(as_person(w['pm'], f"select assign_resource('{rid}', '{who}')"))
    rm_dry = json.loads(as_person(w['rm'], f"select assign_resource('{rid}', '{who}')"))
    assert all('leave' not in x and 'booked' not in x for x in pm_dry['weeks'])
    assert [float(x['unavailable']) for x in pm_dry['weeks']] == [0, 15, 0, 0]
    assert [float(x['leave']) for x in rm_dry['weeks']] == [0, 15, 0, 0]
    assert [x['pct'] for x in pm_dry['weeks']] == [x['pct'] for x in rm_dry['weeks']]
