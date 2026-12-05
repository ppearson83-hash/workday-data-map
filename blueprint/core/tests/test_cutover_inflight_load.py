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


# W00002..W00006 are seed workers, keyed below as the migration would key them. W00009 is never keyed.
ITEMS = [
    item('JOB-OK', 'job_change', awaiting='WD-2', requester='WD-5', subject='EMP-3', request={'position': 'WD-POS-12', 'reason': 'promotion'}),
    item('JOB-SELF', 'job_change', awaiting='WD-3', requester='WD-2', subject='EMP-3', request={}),         # approver is the subject
    item('JOB-NOPOS', 'job_change', awaiting='WD-2', requester='WD-5', subject='EMP-4', request={'position': 'WD-POS-999'}),
    item('JOB-NOAPP', 'job_change', awaiting='WD-9', requester='WD-5', subject='EMP-4', request={}),        # approver not loaded
    item('DEL-OK', 'delegation', delegator='WD-5', delegate='WD-6', **{'from': '2026-06-01', 'to': '2026-08-01'}),
    item('DEL-CLASH', 'delegation', delegator='WD-2', delegate='WD-3', **{'from': '2026-06-01', 'to': '2026-08-01'}),  # JOB-OK is about WD-3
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
                    where e.worker_number in ('W00002', 'W00003', 'W00004', 'W00005', 'W00006')
                    union all
                    select 'workday', 'employment', 'EMP-' || ltrim(substr(e.worker_number, 2), '0'), e.id from employment e
                    where e.worker_number in ('W00003', 'W00004')
                    union all
                    select 'workday', 'position', 'WD-POS-12', p.id from position p where p.public_id = 'POS-000012';""")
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
    assert psql(env['db'], "select count(*) from external_ref where object = 'bp_instance'") == '0'
    assert psql(env['db'], "select count(*) from load_batch where source like 'cutover:%'") == '0'


def test_carried_items_load_once_with_every_check(env):
    r = load(env, env['workday'], env['loader'])
    assert r.returncode == 0, r.stderr
    got, rep = outcomes(env['workday'])
    assert rep['balanced'] and rep['carried_items'] == len(ITEMS)
    assert got['JOB-OK'][0] == 'loaded'
    assert got['JOB-SELF'][0] == 're_raise' and 'about or who raised it' in got['JOB-SELF'][1]
    assert got['JOB-NOPOS'] == ('re_raise', 'the position it names was not loaded')
    assert got['JOB-NOAPP'] == ('re_raise', 'the approver was not loaded')
    assert got['DEL-OK'][0] == 'loaded'
    assert got['DEL-CLASH'] == ('re_raise', 'the delegate has a request waiting for the delegator')
    assert got['EXP-1'][0] == 're_raise'
    # What landed: the instance, its open task for the approver, the request with blueprint ids, the dated delegation.
    row = psql(env['db'], """select i.bp_type || '|' || i.status || '|' || t.step_key || '|' || t.status || '|' ||
                                    (t.assignee_person_id = (select internal_id from external_ref where external_id = 'WD-2'))::text || '|' ||
                                    (i.input->>'position_id' = (select id::text from position where public_id = 'POS-000012'))::text || '|' ||
                                    (i.input->>'reason')
                             from bp_instance i join bp_task t on t.bp_instance_id = i.id
                             join external_ref r on r.internal_id = i.id and r.object = 'bp_instance' and r.external_id = 'JOB-OK'""")
    assert row == 'change_job|in_progress|manager_approval|open|true|true|promotion'
    assert psql(env['db'], "select (select d.valid_during::text from task_delegation d join event_log e on e.id = d.event_id where e.payload->>'workday_id' = 'DEL-OK')") == '[2026-07-01,2026-08-02)'   # from cutover day
    batch = psql(env['db'], "select id from load_batch where source like 'cutover:%' and finished_at is not null")
    assert psql(env['db'], f"select op || ':' || table_name || ':' || count(*) from load_batch_row where load_batch_id = {batch} "
                           "group by op, table_name order by 1").splitlines() == \
        ['insert:bp_instance:1', 'insert:bp_task:1', 'insert:task_delegation:1', 'ref:bp_instance:1']
    assert psql(env['db'], f"select count(*) from event_log where load_batch_id = {batch}") == '2'
    # A rerun loads nothing twice.
    r = load(env, env['workday'], env['loader'])
    assert r.returncode == 0, r.stderr
    again, _ = outcomes(env['workday'])
    assert again['JOB-OK'][0] == again['DEL-OK'][0] == 'already_loaded'
    assert psql(env['db'], "select count(*) from event_log where payload->>'workday_id' = 'DEL-OK'") == '1'


def test_only_change_job_goes_through_the_core_function(env):
    r = psql(env['db'], """select core_open_load_batch('t', 's');
      select core_load_inflight('{"instances": [{"id": "00000000-0000-0000-0000-000000000001", "bp_type": "leave_request",
        "bp_version": 1, "workday_id": "X", "task": {}, "request": {}}]}');""", env['loader'], check=False)
    assert r.returncode != 0 and 'only change_job' in r.stderr and 'DETAIL' not in r.stderr
