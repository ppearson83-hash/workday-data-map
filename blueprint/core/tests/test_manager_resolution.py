"""Tests for HR-026 (migration 0011): the 'manager' approver resolves to a named person, with a stated fallback.

Same setup as test_core.py. Cases that change the organisation run inside a transaction that is rolled back.
"""
import hashlib, os, subprocess, uuid
import pytest

from test_core import CORE, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def uid(label, n):
    return str(uuid.UUID(hashlib.md5(f'{label}:{n}'.encode()).hexdigest()))


def pid(n):
    return uid('person', n)


def emp(n):
    return uid('employment', n)


@pytest.fixture(scope='module')
def db():
    name = f'mgr_test_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        yield name
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def q(db, script, check=True):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', '-'],
                       input=script, capture_output=True, text=True)
    if check and r.returncode:
        raise AssertionError(f'psql failed:\n{r.stdout}\n{r.stderr}')
    return r


def resolve(db, subject_n, initiator_n=None, setup=''):
    init = f"'{pid(initiator_n)}'" if initiator_n else 'null'
    out = q(db, f"begin;\n{setup}\nselect assignee_person_id, coalesce(normal_assignee_person_id::text, '-'), coalesce(fallback_reason, '-') "
                f"from resolve_approver('manager', '{emp(subject_n)}', {init});\nrollback;").stdout.strip().splitlines()[-1]
    return tuple(out.split('|'))


def test_normal_manager(db):
    # Person 43 sits in team 18, led by person 18.
    assert resolve(db, 43) == (pid(18), '-', '-')
    # A team lead's manager is the head of the parent department, which is the normal case, not a fallback.
    assert resolve(db, 18) == (pid(6), '-', '-')


def test_vacant_manager_seat_goes_up_through_org_closure(db):
    vacate = f"update org_unit set manager_position_id = null where id = '{uid('sup', 18)}';"
    assert resolve(db, 43, setup=vacate) == (pid(6), '-', 'vacant')


def test_manager_is_the_initiator_goes_one_level_up(db):
    assert resolve(db, 43, initiator_n=18) == (pid(6), pid(18), 'manager_is_initiator')


def test_manager_is_the_subject_goes_one_level_up(db):
    # Person 18 also holds a second employment in team 18, so their manager there is themselves.
    setup = f"""
insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
values ('{uid('employment', 9001)}', '{pid(18)}', 'W09001', 'employee', 'active', '2020-01-01', false);
insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service) values ('worker.hired', 'employment', '{uid('employment', 9001)}', '2020-01-01', 'test');
insert into assignment (employment_id, supervisory_org_id, manager_employment_id, valid_during, event_id)
select '{uid('employment', 9001)}', '{uid('sup', 18)}', '{emp(18)}', daterange('2020-01-01', null), max(id) from event_log;"""
    out = q(db, f"begin;\n{setup}\nselect assignee_person_id || '|' || coalesce(normal_assignee_person_id::text, '-') || '|' || fallback_reason "
                f"from resolve_approver('manager', '{uid('employment', 9001)}');\nrollback;").stdout.strip().splitlines()[-1]
    assert out == f"{pid(6)}|{pid(18)}|manager_is_subject"


def test_terminated_manager_goes_one_level_up(db):
    term = f"update employment set status = 'terminated', termination_date = current_date where id = '{emp(18)}';"
    assert resolve(db, 43, setup=term) == (pid(6), pid(18), 'manager_terminated')


def test_top_of_the_tree_goes_to_the_hr_owner_never_to_nobody(db):
    assert resolve(db, 1) == (pid(2), '-', 'top_of_tree')
    # With nobody configured it is an error, not a task for nobody.
    r = q(db, f"begin; delete from approval_setting; select * from resolve_approver('manager', '{emp(1)}'); rollback;", check=False)
    assert r.returncode and 'no active HR owner is configured' in r.stderr


def test_open_approval_task_with_a_role_must_name_its_assignee(db):
    r = q(db, """begin;
insert into bp_instance (bp_type, bp_version, input) values ('hire', 1, '{}');
insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, status)
select id, 'approve', 'approval', 'manager', 'open' from bp_instance limit 1;
rollback;""", check=False)
    assert r.returncode and 'must name its assignee' in r.stderr
    none = q(db, "select count(*) from bp_task where status = 'open' and assignee_role is not null and assignee_person_id is null").stdout.strip()
    assert none == '0'


def test_one_source_of_manager_and_the_projection_agree_on_the_seed(db):
    assert q(db, 'select count(*) from manager_source_disagreement').stdout.strip() == '0'
    move = f"update assignment set manager_employment_id = '{emp(19)}' where employment_id = '{emp(43)}';"
    out = q(db, f"begin; {move} select count(*) from manager_source_disagreement; "
                f"insert into manager_source_exception (employment_id, reason) values ('{emp(43)}', 'test: dotted-line manager'); "
                f"select count(*) from manager_source_disagreement; rollback;").stdout.split()
    assert out == ['1', '0']


def test_the_leave_task_records_the_fallback(db):
    # The CEO asks for leave: the task goes to the HR owner and says why.
    out = q(db, f"""begin; set local role core_app; set local app.person_id = '{pid(1)}';
select leave_submit('ANNUAL', current_date + 30, current_date + 30 + 6, null, 'mgr-test-ceo');
reset role;
select t.assignee_person_id || '|' || t.fallback_reason || '|' || coalesce(t.normal_assignee_person_id::text, '-')
from bp_task t join leave_request r on r.bp_task_id = t.id where r.requester_person_id = '{pid(1)}';
rollback;""").stdout.strip().splitlines()[-1]
    assert out == f"{pid(2)}|top_of_tree|-"


def test_a_temporary_table_cannot_redirect_routing(db):
    # A caller's temp table named like a core table must not stand in for it inside the security definer functions.
    out = q(db, f"""begin; set local role core_app; set local app.person_id = '{pid(1)}';
create temp table approval_setting (key text, value text);
insert into approval_setting values ('hr_owner_public_id', 'P-000150');
create temp table leave_request (id uuid);
select leave_submit('ANNUAL', current_date + 40, current_date + 46, null, 'mgr-test-temp')->>'approver_person_id';
rollback;""").stdout.strip().splitlines()[-1]
    assert out == pid(2)


def test_a_departed_hr_owner_is_not_used(db):
    term = f"update employment set status = 'terminated' where id = '{emp(2)}';"
    r = q(db, f"begin; {term} select * from resolve_approver('manager', '{emp(1)}'); rollback;", check=False)
    assert r.returncode and 'no active HR owner' in r.stderr


def test_a_worker_with_no_assignment_goes_to_the_hr_owner_with_that_reason(db):
    setup = f"""
insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
values ('{uid('employment', 9002)}', '{pid(150)}', 'W09002', 'employee', 'active', '2020-01-01');"""
    out = q(db, f"begin; {setup} select assignee_person_id || '|' || fallback_reason from resolve_approver('manager', '{uid('employment', 9002)}'); rollback;").stdout.strip().splitlines()[-1]
    assert out == f"{pid(2)}|no_assignment"
