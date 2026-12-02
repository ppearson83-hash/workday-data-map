"""Tests for the first leave slice (HR-021, migration 0010): request, approve, deny, who can see and decide what.

Same setup as test_core.py: a Postgres reached through PGHOST and friends, skipped when PGHOST is not set.
Every call runs as core_app with app.person_id set, which is how apps/leave/server.mjs calls the database.
"""
import json, os, subprocess, uuid
from datetime import date, timedelta
import pytest

from test_core import CORE, ROOT, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def pid(n):
    """Seeded person n's id (seed.sql: md5('person:' || n)::uuid)."""
    import hashlib
    return str(uuid.UUID(hashlib.md5(f'person:{n}'.encode()).hexdigest()))


def manager_of(n):
    """People 42..209 sit seven to a team; team t (18..41) is led by person t."""
    return 18 + (n - 42) // 7


def monday(weeks_ahead):
    d = date.today()
    return d + timedelta(days=(7 - d.weekday()) % 7 or 7) + timedelta(weeks=weeks_ahead)


class LeaveDB:
    def __init__(self, name):
        self.name = name

    def psql(self, script, check=True):
        return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-'],
                              input=script, capture_output=True, text=True, check=False) if not check else \
            self._ok(subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-'],
                                    input=script, capture_output=True, text=True))

    @staticmethod
    def _ok(r):
        if r.returncode:
            raise AssertionError(f'psql failed:\n{r.stdout}\n{r.stderr}')
        return r

    def val(self, q):
        return self.psql(q).stdout.strip()

    def as_person(self, n, q):
        """Run q as core_app signed in as seeded person n; return the last output line parsed as JSON when it is."""
        out = self.psql(f"begin; set local role core_app; set local app.person_id = '{pid(n)}';\n{q};\ncommit;").stdout.strip()
        last = out.splitlines()[-1] if out else ''
        try:
            return json.loads(last)
        except ValueError:
            return last

    def as_person_error(self, n, q):
        r = self.psql(f"begin; set local role core_app; set local app.person_id = '{pid(n)}';\n{q};\ncommit;", check=False)
        assert r.returncode != 0, f'expected an error from person {n}: {q}\n{r.stdout}'
        return r.stderr

    def submit(self, n, start, end, key=None, dry_run=False):
        key = key or uuid.uuid4().hex
        return self.as_person(n, f"select leave_submit('ANNUAL', '{start}', '{end}', 'test', '{key}', {str(dry_run).lower()})")

    def decide(self, n, task, decision, key=None):
        key = key or uuid.uuid4().hex
        return self.as_person(n, f"select leave_decide('{task}', '{decision}', 'ok', '{key}')")

    def counts(self):
        return self.val("select (select count(*) from event_log) || ',' || (select count(*) from bp_task) || ',' || "
                        "(select count(*) from leave_request) || ',' || (select count(*) from leave_ledger)")


@pytest.fixture(scope='module')
def db():
    name = f'leave_test_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        yield LeaveDB(name)
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def test_submit_writes_one_event_and_one_open_task_for_the_manager(db):
    before = db.val('select count(*) from event_log')
    r = db.submit(43, monday(2), monday(2) + timedelta(days=4))
    assert r['ok'] and r['days'] == 5 and r['status'] == 'submitted'
    assert int(db.val('select count(*) from event_log')) == int(before) + 1
    rid = r['leave_request_id']
    assert db.val(f"select count(*) || ' ' || min(event_type) from event_log where subject_id = '{rid}'") == '1 leave.requested'
    # The assignee is the requester's manager as recorded in assignment, not a guess from the seed's numbering.
    want = db.val(f"""select m.person_id from assignment a join employment m on m.id = a.manager_employment_id
                      join employment e on e.id = a.employment_id
                      where e.person_id = '{pid(43)}' and upper_inf(a.recorded_during) and a.valid_during @> current_date""")
    assert want == pid(manager_of(43))
    assert db.val(f"select count(*) || ' ' || min(status) || ' ' || min(assignee_person_id::text) from bp_task "
                  f"where bp_instance_id = '{r['bp_instance_id']}'") == f'1 open {want}'


def test_approve_writes_a_second_event_with_decided_by_and_one_taken_line_linked_to_both(db):
    r = db.submit(44, monday(3), monday(3) + timedelta(days=1))
    mgr = manager_of(44)
    d = db.decide(mgr, r['bp_task_id'], 'approve')
    assert d['status'] == 'approved' and d['decided_by'] == pid(mgr)
    rid = r['leave_request_id']
    events = db.val(f"select string_agg(event_type || ':' || coalesce(payload->>'decided_by', '-') || ':' || actor_person_id, ' ' order by id) "
                    f"from event_log where subject_id = '{rid}'")
    assert events == f'leave.requested:-:{pid(44)} leave.approved:{pid(mgr)}:{pid(mgr)}'
    assert db.val(f"select decided_by || ' ' || status from bp_task where id = '{r['bp_task_id']}'") == f'{pid(mgr)} approved'
    ledger = db.val(f"""select count(*) || ' ' || min(l.entry_type) || ' ' || min(l.days) || ' ' ||
                           bool_and(l.submit_event_id = {r['event_id']} and l.decision_event_id = {d['event_id']})
                        from leave_ledger l where l.leave_request_id = '{rid}'""")
    assert ledger == '1 taken -2.00 true'
    assert db.as_person(44, 'select leave_me()')['balance']['available'] == 23


def test_committed_query_prints_the_two_events(db):
    r = db.submit(45, monday(4), monday(4))
    db.decide(manager_of(45), r['bp_task_id'], 'approve')
    out = run('psql', '-X', '-q', '-A', '-t', '-d', db.name, '-v', f"request_id={r['leave_request_id']}",
              '-f', os.path.join(ROOT, 'apps', 'leave', 'queries', 'request_events.sql')).stdout.strip().splitlines()
    assert [l.split('|')[1] for l in out] == ['leave.requested', 'leave.approved']


def test_requester_cannot_approve_their_own_request(db):
    r = db.submit(46, monday(5), monday(5))
    err = db.as_person_error(46, f"select leave_decide('{r['bp_task_id']}', 'approve', null, '{uuid.uuid4().hex}')")
    assert f"no leave task {r['bp_task_id']} for you" in err
    # Even a manager on their own request: the task goes to their manager, never to themselves.
    r2 = db.submit(18, monday(5), monday(5))
    assert r2['approver_person_id'] == pid(6) != pid(18)
    assert 'no leave task' in db.as_person_error(18, f"select leave_decide('{r2['bp_task_id']}', 'approve', null, '{uuid.uuid4().hex}')")
    assert db.val(f"select status from leave_request where id = '{r['leave_request_id']}'") == 'submitted'


def test_a_person_who_is_not_the_approver_cannot_see_or_decide_the_task(db):
    r = db.submit(47, monday(6), monday(6))
    other = 19  # leads a different team
    assert manager_of(47) != other
    seen = db.as_person(other, f"select count(*) from leave_my_approvals() where bp_task_id = '{r['bp_task_id']}'")
    assert seen == 0
    assert 'no leave task' in db.as_person_error(other, f"select leave_decide('{r['bp_task_id']}', 'approve', null, '{uuid.uuid4().hex}')")
    # A colleague in the same team sees nothing either, and neither sees the request in their own list.
    assert db.as_person(48, f"select count(*) from leave_my_requests() where leave_request_id = '{r['leave_request_id']}'") == 0
    assert db.as_person(manager_of(47), f"select count(*) from leave_my_approvals() where bp_task_id = '{r['bp_task_id']}'") == 1


def test_reassigning_the_task_row_does_not_let_someone_else_decide(db):
    # Under 0007 core_app may update bp_task; under SEC-027's row-level security the update finds no row. Either way the
    # function checks the approver recorded in leave_request, which core_app cannot write.
    r = db.submit(60, monday(11), monday(11))
    other = 19
    assert manager_of(60) != other
    db.psql(f"begin; set local role core_app; set local app.person_id = '{pid(other)}'; "
            f"update bp_task set assignee_person_id = '{pid(other)}' where id = '{r['bp_task_id']}'; commit;", check=False)
    assert 'no leave task' in db.as_person_error(other, f"select leave_decide('{r['bp_task_id']}', 'approve', null, '{uuid.uuid4().hex}')")
    assert db.val(f"select status from leave_request where id = '{r['leave_request_id']}'") == 'submitted'


@pytest.mark.parametrize('stmt', [
    "insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, leave_request_id, bp_task_id, submit_event_id, decision_event_id) "
    "select employment_id, plan_code, 'taken', -1, start_date, id, bp_task_id, submit_event_id, submit_event_id from leave_request limit 1",
    "select * from leave_ledger",
    "update leave_request set status = 'approved'",
    "insert into leave_request (plan_code) values ('ANNUAL')",
    "select * from leave_idempotency",
])
def test_core_app_cannot_touch_the_leave_tables_directly(db, stmt):
    assert 'permission denied' in db.as_person_error(42, stmt)


def test_nobody_signed_in_is_refused(db):
    r = db.psql("begin; set local role core_app; select leave_me(); commit;", check=False)
    assert r.returncode and 'not signed in' in r.stderr


def test_idempotency_key_replays_and_dry_run_writes_nothing(db):
    s, e = monday(7), monday(7) + timedelta(days=2)
    before = db.counts()
    dry = db.submit(49, s, e, dry_run=True)
    # HR-005: what is free is the projected balance from the start date on (seven weeks out can be next year,
    # with its new grant and up to 5 days carried over).
    free = 25 if s.year == date.today().year else 30
    assert dry['dry_run'] and dry['days'] == 3 and dry['available_after'] == free - 3
    assert db.counts() == before
    key = uuid.uuid4().hex
    first = db.submit(49, s, e, key=key)
    again = db.submit(49, s, e, key=key)
    assert again['replayed'] and again['leave_request_id'] == first['leave_request_id']
    assert db.val(f"select count(*) from leave_request where requester_person_id = '{pid(49)}'") == '1'
    assert 'different arguments' in db.as_person_error(49, f"select leave_submit('ANNUAL', '{s}', '{s}', 'test', '{key}')")
    mgr = manager_of(49)
    dry_d = db.as_person(mgr, f"select leave_decide('{first['bp_task_id']}', 'approve', null, null, true)")
    assert dry_d['dry_run'] and db.val(f"select status from leave_request where id = '{first['leave_request_id']}'") == 'submitted'
    dkey = uuid.uuid4().hex
    d1 = db.decide(mgr, first['bp_task_id'], 'approve', key=dkey)
    d2 = db.decide(mgr, first['bp_task_id'], 'approve', key=dkey)
    assert d2['replayed'] and d2['event_id'] == d1['event_id']
    assert db.val(f"select count(*) from leave_ledger where leave_request_id = '{first['leave_request_id']}'") == '1'
    assert 'already approved' in db.as_person_error(mgr, f"select leave_decide('{first['bp_task_id']}', 'deny', null, '{uuid.uuid4().hex}')")
    assert 'idempotency key is required' in db.as_person_error(49, f"select leave_submit('ANNUAL', '{monday(30)}', '{monday(30)}')")


def test_deny_writes_an_event_and_no_ledger_line(db):
    r = db.submit(50, monday(8), monday(8))
    d = db.decide(manager_of(50), r['bp_task_id'], 'deny')
    assert d['status'] == 'denied' and d['ledger_id'] is None
    assert db.val(f"select string_agg(event_type, ' ' order by id) from event_log where subject_id = '{r['leave_request_id']}'") == 'leave.requested leave.denied'
    assert db.val(f"select count(*) from leave_ledger where leave_request_id = '{r['leave_request_id']}'") == '0'
    assert db.as_person(50, 'select leave_me()')['balance']['available'] == 25
    # The same dates can be asked for again after a denial.
    assert db.submit(50, monday(8), monday(8))['ok']


def test_overlaps_past_dates_and_overdrawing_are_refused(db):
    db.submit(51, monday(9), monday(9) + timedelta(days=4))
    assert 'overlap' in db.as_person_error(51, f"select leave_submit('ANNUAL', '{monday(9) + timedelta(days=2)}', '{monday(9) + timedelta(days=9)}', null, '{uuid.uuid4().hex}')")
    assert 'in the past' in db.as_person_error(51, f"select leave_submit('ANNUAL', '{date.today() - timedelta(days=1)}', '{date.today()}', null, '{uuid.uuid4().hex}')")
    assert 'not enough leave' in db.as_person_error(51, f"select leave_submit('ANNUAL', '{monday(20)}', '{monday(20) + timedelta(weeks=5)}', null, '{uuid.uuid4().hex}')")
    sat = monday(10) - timedelta(days=2)
    assert 'no working days' in db.as_person_error(51, f"select leave_submit('ANNUAL', '{sat}', '{sat + timedelta(days=1)}', null, '{uuid.uuid4().hex}')")
    # The top of the tree has no manager: since HR-026 the request goes to the configured HR owner, never to nobody.
    top = db.submit(1, monday(10), monday(10))
    assert top['approver_person_id'] == pid(2) and top['fallback_reason'] == 'top_of_tree'
