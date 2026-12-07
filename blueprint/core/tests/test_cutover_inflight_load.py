"""INT-026 slice 2: carried cutover items load into the approvals inbox through a least-privilege login (core 0062).

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_cutover_inflight_load.py -q
"""
import json
import os
import subprocess
import sys
import uuid

import pytest

from test_core import ROOT, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
MIGRATE = os.path.join(ROOT, 'blueprint', 'core', 'migrate.sh')
SEED = os.path.join(ROOT, 'blueprint', 'core', 'seed.sh')
PASSWORD = 'int026-only'
CUTOVER = '2026-07-01'


def as_login(user):
    return {**os.environ, 'PGPASSWORD': PASSWORD} if user else None


def psql(db, q, user=None, check=True):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *(['-U', user] if user else []),
                        '-d', db, '-f', '-'], input=q, capture_output=True, text=True, env=as_login(user))
    if check:
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    return r


def item(wid, kind, **kw):
    return {'workday_id': wid, 'kind': kind, 'status': 'in_progress', **kw}


# W00001..W00006 are seed workers, keyed below as the migration would key them. W00009 is never keyed. Person 1 is the
# manager the blueprint routes a change for W00003 or W00004 to; person 5 holds a manager role over everyone (so may raise
# a change for them); person 6 holds no role.
ITEMS = [
    item('JOB-OK', 'job_change', awaiting='WD-1', requester='WD-5', subject='EMP-3', request={'pay': {'amount': 100000}, 'reason': 'review'}),  # inside grade G4
    item('JOB-PAYOUT', 'job_change', awaiting='WD-1', requester='WD-5', subject='EMP-4', request={'pay': {'amount': 990000}}),  # outside its grade
    item('JOB-FILLED', 'job_change', awaiting='WD-1', requester='WD-5', subject='EMP-4', request={'position': 'WD-POS-12'}),   # a filled position
    item('JOB-NOREQ', 'job_change', awaiting='WD-1', subject='EMP-4', request={}),                         # nobody named as requester
    item('JOB-SELF', 'job_change', awaiting='WD-3', requester='WD-2', subject='EMP-3', request={}),         # approver is the subject
    item('JOB-NOPOS', 'job_change', awaiting='WD-1', requester='WD-5', subject='EMP-4', request={'position': 'WD-POS-999'}),
    item('JOB-NOAPP', 'job_change', awaiting='WD-9', requester='WD-5', subject='EMP-4', request={}),        # approver not loaded
    item('JOB-RAISEDSELF', 'job_change', awaiting='WD-1', requester='WD-3', subject='EMP-3', request={'pay': {'amount': 100000}}),  # own raise
    item('JOB-PEER', 'job_change', awaiting='WD-1', requester='WD-6', subject='EMP-4', request={'pay': {'amount': 100000}}),  # no role
    item('JOB-PEERAPP', 'job_change', awaiting='WD-6', requester='WD-5', subject='EMP-4', request={'pay': {'amount': 100000}}),  # not routed
    item('JOB-WDDELEGATE', 'job_change', awaiting='WD-2', requester='WD-5', subject='EMP-4', request={'pay': {'amount': 100000}}),  # 1 delegated to 2 in Workday
    item('DEL-OK', 'delegation', delegator='WD-5', delegate='WD-6', **{'from': '2026-06-01', 'to': '2026-08-01'}),
    item('DEL-MGR', 'delegation', delegator='WD-1', delegate='WD-2', **{'from': '2026-06-01', 'to': '2026-08-01'}),
    item('DEL-LONG', 'delegation', delegator='WD-4', delegate='WD-6', **{'from': '2026-06-01', 'to': '2028-08-01'}),
    item('DEL-SCOPED', 'delegation', delegator='WD-4', delegate='WD-6', scope='Expense Report', **{'from': '2026-06-01', 'to': '2026-08-01'}),
    item('EXP-1', 'expense_report', awaiting='WD-2', requester='WD-4', subject='DOC-1'),
]


@pytest.fixture(scope='module')
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('int026')
    tag = uuid.uuid4().hex[:8]
    db, loader, app, both = f'int026_{tag}', f'int026_load_{tag}', f'int026_app_{tag}', f'int026_both_{tag}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {db}')
    try:
        run(MIGRATE, '-d', db)
        run('bash', SEED, '-d', db)
        psql(db, f"""create role {loader} login password '{PASSWORD}'; grant core_loader, core_cutover_loader to {loader};
                  create role {app} login password '{PASSWORD}'; grant core_app to {app};
                  create role {both} login password '{PASSWORD}'; grant core_loader, core_cutover_loader, core_app to {both};
                  grant connect on database {db} to {loader}, {app}, {both};
                  insert into external_ref (system, object, external_id, internal_id)
                    select 'workday', 'worker', 'WD-' || ltrim(substr(e.worker_number, 2), '0'), e.person_id from employment e
                    where e.worker_number in ('W00001', 'W00002', 'W00003', 'W00004', 'W00005', 'W00006')
                    union all
                    select 'workday', 'employment', 'EMP-' || ltrim(substr(e.worker_number, 2), '0'), e.id from employment e
                    where e.worker_number in ('W00003', 'W00004')
                    union all
                    select 'workday', 'position', 'WD-POS-12', p.id from position p where p.public_id = 'POS-000012';
                  insert into role_assignment (position_id, role_code, scope)
                    select a.position_id, 'manager', 'all' from assignment a join employment e on e.id = a.employment_id
                    where e.worker_number = 'W00005' and upper_inf(a.recorded_during);
                  -- No HR partner is seeded, so an HR step falls to the HR owner: give them an HR partner role, with its
                  -- compensation grant, or a pay step outside the grade could not be decided (HR-033) and is re-raised.
                  insert into role_assignment (position_id, role_code, scope)
                    select a.position_id, 'hr_partner', 'all' from assignment a join employment e on e.id = a.employment_id
                    join person p on p.id = e.person_id
                    join approval_setting s on s.key = 'hr_owner_public_id' and s.value = p.public_id
                    where upper_inf(a.recorded_during);""")
        out = {}
        for source in ('synthetic:int026', 'workday:open_items'):
            d = tmp / source.split(':')[0]
            (tmp / 'x.json').write_text(json.dumps({'source': source, 'items': ITEMS}))
            r = subprocess.run([sys.executable, '-m', 'cutover.inflight', str(tmp / 'x.json'), '--cutover', CUTOVER,
                                '--target', 'blueprint', '--out', str(d)], cwd=ROOT, capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
            out[source.split(':')[0]] = d
        yield {'db': db, 'loader': loader, 'app': app, 'both': both, **out}
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {db} with (force)')
        for role in (loader, app, both):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {role}', check=False)


def load(env, run_dir, user=None, apply=True):
    return subprocess.run([sys.executable, '-m', 'cutover.load', '--run', str(run_dir), '--run-by', 'test runner',
                           *(['--apply'] if apply else []), *(['-U', user] if user else []), '-d', env['db']],
                          cwd=ROOT, capture_output=True, text=True, env=as_login(user) or os.environ)


def outcomes(run_dir):
    rep = json.loads((run_dir / 'load_report.json').read_text())
    return {x['workday_id']: (x['outcome'], x.get('reason', '')) for x in rep['results']}, rep


def test_the_loader_login_has_no_table_rights_and_needs_a_batch(env):
    for q in ('select count(*) from bp_instance;', 'select count(*) from task_delegation;'):
        r = psql(env['db'], q, env['loader'], check=False)
        assert r.returncode != 0 and 'permission denied' in r.stderr
    r = psql(env['db'], "select core_load_inflight('{}');", env['loader'], check=False)
    assert r.returncode != 0 and 'open a load batch' in r.stderr
    for who in (env['app'], env['both']):
        r = psql(env['db'], "select core_open_load_batch('t', 's'); select core_load_inflight('{}');", who, check=False)
        assert r.returncode != 0 and ('permission denied' in r.stderr or 'not a cutover loader' in r.stderr), who


def test_a_tenant_run_is_loaded_only_by_the_cutover_loader(env):
    for user in (None, env['app'], env['both']):
        r = load(env, env['workday'], user)
        assert r.returncode != 0 and 'least-privilege' in r.stderr, user


def test_the_dry_run_writes_nothing_and_says_what_would_load(env):
    r = load(env, env['workday'], env['loader'], apply=False)
    assert r.returncode == 0, r.stderr
    got, rep = outcomes(env['workday'])
    assert rep['mode'] == 'dry_run' and got['JOB-OK'][0] == 'loaded' and rep['balanced']
    assert got['JOB-PAYOUT'][0] == 'loaded'
    # Without anyone who may read the pay over the worker, the change with pay outside the grade would wait forever on
    # its grade review: it is re-raised instead (HR-033).
    hr = "role_code = 'hr_partner' and scope = 'all'"
    psql(env['db'], f"update role_assignment set valid_during = daterange(lower(valid_during), current_date) where {hr}")
    try:
        r = load(env, env['workday'], env['loader'], apply=False)
        assert r.returncode == 0, r.stderr
        got, _ = outcomes(env['workday'])
        assert got['JOB-PAYOUT'] == ('re_raise', "the blueprint's checks refuse the change as it stands")
        assert got['JOB-OK'][0] == 'loaded'
    finally:
        psql(env['db'], f"update role_assignment set valid_during = daterange(lower(valid_during), null) where {hr}")
    assert psql(env['db'], "select count(*) from external_ref where object = 'bp_instance'") == '0'
    assert psql(env['db'], "select count(*) from load_batch where source like 'cutover:%'") == '0'


def test_carried_items_load_once_with_every_check(env):
    r = load(env, env['workday'], env['loader'])
    assert r.returncode == 0, r.stderr
    got, rep = outcomes(env['workday'])
    # cutover/inflight.py re-raises every delegation: only the delegator may re-create one, in the inbox (R3-2).
    assert rep['balanced'] and rep['carried_items'] == len([i for i in ITEMS if i['kind'] != 'delegation'])
    assert got['JOB-OK'][0] == 'loaded'
    assert got['JOB-SELF'][0] == 're_raise' and 'about or who raised it' in got['JOB-SELF'][1]
    assert got['JOB-NOPOS'] == ('re_raise', 'the position it names was not loaded')
    assert got['JOB-NOAPP'] == ('re_raise', 'the approver was not loaded')
    assert got['JOB-PAYOUT'][0] == 'loaded'
    assert got['JOB-NOREQ'][0] == 're_raise'
    assert got['JOB-FILLED'] == ('re_raise', "the blueprint's checks refuse the change as it stands")
    # The loader never chooses who raised or who approves a change (Platform review R2-1).
    assert got['JOB-RAISEDSELF'] == ('re_raise', 'the change was raised by the person it is about')
    assert got['JOB-PEER'] == ('re_raise', 'whoever raised it holds no role that could start this change')
    assert got['JOB-PEERAPP'] == ('re_raise', 'the Workday approver is not who the blueprint routes the change to')
    # A Workday delegate is not the routed approver, and the delegation is not carried, so the change is re-raised.
    assert got['JOB-WDDELEGATE'] == ('re_raise', 'the Workday approver is not who the blueprint routes the change to')
    assert not any(k.startswith('DEL-') for k in got)
    assert got['EXP-1'][0] == 're_raise'
    # What landed: the instance, its open task for the approver, the request with blueprint ids, the dated delegation.
    row = psql(env['db'], """select i.bp_type || '|' || i.status || '|' || t.step_key || '|' || t.status || '|' ||
                                    (t.assignee_person_id = (select internal_id from external_ref where external_id = 'WD-1'))::text || '|' ||
                                    (i.input->'request'->'pay'->>'amount') || '|' || (i.input->'request'->>'reason') || '|' ||
                                    (i.input->>'route')
                             from bp_instance i join bp_task t on t.bp_instance_id = i.id
                             join external_ref r on r.internal_id = i.id and r.object = 'bp_instance' and r.external_id = 'JOB-OK'""")
    assert row == 'change_job|in_progress|manager_approval|open|true|100000|review|["manager_approval"]'
    assert psql(env['db'], "select count(*) from task_delegation d join event_log e on e.id = d.event_id "
                           "where e.load_batch_id is not null") == '0'     # the seed's own delegation is not a load's
    batch = psql(env['db'], "select id from load_batch where source like 'cutover:%' and finished_at is not null")
    assert psql(env['db'], f"select op || ':' || table_name || ':' || count(*) from load_batch_row where load_batch_id = {batch} "
                           "group by op, table_name order by 1").splitlines() == \
        ['insert:bp_instance:2', 'insert:bp_task:3', 'ref:bp_instance:2']
    assert psql(env['db'], f"select count(*) from event_log where load_batch_id = {batch}") == '2'
    # A rerun loads nothing twice.
    r = load(env, env['workday'], env['loader'])
    assert r.returncode == 0, r.stderr
    again, _ = outcomes(env['workday'])
    assert again['JOB-OK'][0] == 'already_loaded'


def test_only_change_job_goes_through_the_core_function(env):
    r = psql(env['db'], """select core_open_load_batch('t', 's');
      select core_load_inflight('{"instances": [{"id": "00000000-0000-0000-0000-000000000001", "bp_type": "leave_request",
        "bp_version": 1, "workday_id": "X", "task": {}, "request": {}}]}');""", env['loader'], check=False)
    assert r.returncode != 0 and 'only change_job' in r.stderr and 'DETAIL' not in r.stderr


def decide(db, app, task, person_id):
    auth = psql(db, f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{person_id}' "
                    "returning auth_user_id")
    claims = json.dumps({'sub': auth})
    return psql(db, f"""begin; set local role {app}; set local request.jwt.claims = '{claims}';
                       select inbox_decide('{task}', 'approved', null); commit;""", check=False)


def carried(db, wid):
    inst = psql(db, f"select internal_id from external_ref where object = 'bp_instance' and external_id = '{wid}'")
    rows = psql(db, f"select step_key || '|' || id || '|' || assignee_person_id from bp_task where bp_instance_id = '{inst}' order by step_key")
    return inst, {r.split('|')[0]: r.split('|')[1:] for r in rows.splitlines()}


def test_carried_changes_are_approved_end_to_end_inside_and_outside_the_grade(env):
    db, app = env['db'], env['app']
    inst, tasks = carried(db, 'JOB-OK')
    assert list(tasks) == ['manager_approval']
    assert psql(db, f"select (diff is not null and context is not null and requester_written)::text from bp_task "
                    f"where id = '{tasks['manager_approval'][0]}'") == 'true'
    r = decide(db, app, *tasks['manager_approval'])
    assert r.returncode == 0, r.stderr
    assert psql(db, f"select status from bp_instance where id = '{inst}'") == 'completed'
    # Pay outside the grade: the HR partner's grade review is posted too, and the change applies only after both.
    inst, tasks = carried(db, 'JOB-PAYOUT')
    assert list(tasks) == ['grade_review', 'manager_approval']
    r = decide(db, app, *tasks['manager_approval'])
    assert r.returncode == 0, r.stderr
    assert psql(db, f"select status from bp_instance where id = '{inst}'") == 'in_progress'
    r = decide(db, app, *tasks['grade_review'])
    assert r.returncode == 0, r.stderr
    assert psql(db, f"select status from bp_instance where id = '{inst}'") == 'completed'


def test_a_scoped_or_unbounded_delegation_is_refused_by_the_core_function(env):
    r = psql(env['db'], """select core_open_load_batch('t', 's');
      select core_load_inflight('{"delegations": [{"id_key": "X", "delegator_workday_id": "WD-5", "delegate_workday_id": "WD-6",
        "valid_during": "[2026-07-01,2026-08-01)", "bp_types": "change_job"}]}');""", env['loader'], check=False)
    assert r.returncode != 0 and 'list of known process types' in r.stderr


def test_a_delegation_sent_to_the_core_function_is_never_loaded(env):
    # Even a well-formed delegation is re-raised: the loader cannot hand anyone a manager's approvals (R3-2).
    out = psql(env['db'], """select core_open_load_batch('t', 's');
      select core_load_inflight('{"delegations": [{"id_key": "DX", "delegator_workday_id": "WD-1", "delegate_workday_id": "WD-6",
        "valid_during": "[2026-07-01,2026-08-01)", "bp_types": null}]}');""", env['loader'])
    res = json.loads(out.splitlines()[-1])['results']
    assert res == [{'workday_id': 'DX', 'outcome': 're_raise', 'reason': 'the delegator re-creates the delegation in the new system'}]
    assert psql(env['db'], "select count(*) from task_delegation d join event_log e on e.id = d.event_id "
                           "where e.load_batch_id is not null") == '0'     # the seed's own delegation is not a load's
