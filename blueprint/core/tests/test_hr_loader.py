"""HR-028: the least-privilege login for HR loads (migration 0047).

A login granted core_hr_loader has no table rights; it reads and writes the HR tables only through the hr_load_*
functions, inside a load batch it opened, and only rows that carry a Workday id or that its batch inserted. Every row
it writes is stamped or recorded against the batch.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_hr_loader.py -q
"""
import json
import os
import subprocess
import sys
import uuid

import pytest

from test_core import ROOT, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
LOAD = os.path.join(ROOT, 'blueprint', 'hr', 'load')
MIGRATE = os.path.join(ROOT, 'blueprint', 'core', 'migrate.sh')
TABLES = ['person', 'employment', 'company', 'org_unit', 'job_profile', 'position', 'currency', 'pay_grade',
          'assignment', 'org_assignment', 'compensation', 'external_ref', 'employment_status', 'load_batch_row',
          'person_identity', 'person_contact', 'person_special_category']
OPEN = "select core_open_load_batch('leak test', 'synthetic:test') \\gset\n"


PASSWORD = 'hr028-test-only'


def as_login(user):
    # Test logins get a password, so the tests also run where Postgres asks for one over TCP.
    return {**os.environ, 'PGPASSWORD': PASSWORD} if user else None


def psql(db, q, user=None, check=True):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *(['-U', user] if user else []),
                        '-d', db, '-f', '-'], input=q, capture_output=True, text=True, env=as_login(user))
    if check:
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    return r


@pytest.fixture(scope='module')
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('hr028')
    tag = uuid.uuid4().hex[:8]
    src, tgt, loader, app = f'hr028_src_{tag}', f'hr028_tgt_{tag}', f'hr028_load_{tag}', f'hr028_app_{tag}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {src}', '-c', f'create database {tgt}')
    try:
        subprocess.run(['bash', os.path.join(LOAD, 'fixture', 'build.sh'), str(tmp / 'run'), '-d', src],
                       check=True, capture_output=True, cwd=ROOT)
        run(MIGRATE, '-d', tgt)
        psql(tgt, f"""create role {loader} login password '{PASSWORD}'; grant core_loader, core_hr_loader to {loader};
                   create role {app} login password '{PASSWORD}'; grant core_app to {app};""")
        r = subprocess.run([sys.executable, os.path.join(LOAD, 'load.py'), '--run', str(tmp / 'run'), '--out', str(tmp / 'out'),
                            '--apply', '--run-by', 'test', '-U', loader, '-d', tgt], capture_output=True, text=True, cwd=ROOT,
                           env=as_login(loader))
        assert r.returncode == 0, r.stderr
        # A person the application added after the migration: no Workday id, so outside any load's reach.
        app_person = psql(tgt, """insert into person (public_id, preferred_name, legal_name)
          values ('P-APP-1', 'App Person', '{"given": "App", "family": "Person"}') returning id;""")
        app_employment = psql(tgt, f"""insert into employment (person_id, worker_number, worker_type, status, hire_date, is_primary)
          values ('{app_person}', 'W-APP-1', 'employee', 'active', date '2026-01-05', true) returning id;""")
        # And a position it created that carries a role: no load may put a worker into it.
        app_position = psql(tgt, """insert into position (public_id, status) values ('POS-APP-1', 'filled') returning id;""")
        psql(tgt, f"insert into role_assignment (position_id, role_code, scope) values ('{app_position}', 'hr_admin', 'all');")
        yield {'tmp': tmp, 'app_position': app_position, 'src': src, 'tgt': tgt, 'loader': loader, 'app': app, 'summary': json.loads(r.stdout.splitlines()[-1]),
               'app_person': app_person, 'app_employment': app_employment}
    finally:
        for d in (src, tgt):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {d} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {loader}', '-c', f'drop role if exists {app}', check=False)


def test_the_loader_has_no_table_rights_of_its_own(env):
    # Only what core_loader already had (FIN-023): event_log, assignment and org_assignment inside its batch.
    held = psql(env['tgt'], f"""select string_agg(t || ':' || p, ',' order by t, p) from unnest(array{TABLES}) t,
      unnest(array['select', 'insert', 'update', 'delete']) p where has_table_privilege('{env['loader']}', t, p)""")
    assert held == ('assignment:insert,assignment:select,assignment:update,'
                    'org_assignment:insert,org_assignment:select,org_assignment:update'), held
    for t in ('person', 'employment', 'compensation', 'external_ref', 'load_batch_row', 'person_identity'):
        r = psql(env['tgt'], f'select count(*) from {t};', user=env['loader'], check=False)
        assert r.returncode and 'permission denied' in r.stderr, (t, r.stdout)


def test_the_functions_refuse_without_an_open_batch(env):
    for call in ("select count(*) from hr_load_refs();", "select hr_load_codes('currency');",
                 "select count(*) from hr_load_open_versions('assignment');",
                 "select hr_load_put('currency', 'XTS', '{\"name\": \"x\", \"minor_units\": 2}');"):
        r = psql(env['tgt'], call, user=env['loader'], check=False)
        assert r.returncode and 'open a load batch first' in r.stderr, (call, r.stderr)
    # A closed batch is no batch.
    r = psql(env['tgt'], OPEN + "select core_close_load_batch();\nselect count(*) from hr_load_refs();",
             user=env['loader'], check=False)
    assert r.returncode and 'open a load batch first' in r.stderr


def test_only_an_hr_loader_may_call_them(env):
    for call in ("select count(*) from hr_load_refs();", "select hr_load_put('currency', 'XTS', '{}');",
                 "select hr_load_batch();", "select hr_load_columns('person');"):
        r = psql(env['tgt'], call, user=env['app'], check=False)
        assert r.returncode and 'permission denied for function' in r.stderr, (call, r.stderr)
    assert psql(env['tgt'], """select count(*) from pg_proc p where p.proname = any(array['hr_load_batch', 'hr_load_check_refs', 'hr_load_codes', 'hr_load_columns', 'hr_load_in_scope', 'hr_load_object', 'hr_load_open_versions', 'hr_load_put', 'hr_load_ref', 'hr_load_ref_table', 'hr_load_refs', 'hr_load_replace', 'hr_load_taken'])
      and (has_function_privilege('core_app', p.oid, 'execute') or has_function_privilege('core_loader', p.oid, 'execute')
           or has_function_privilege('core_service', p.oid, 'execute'))""") == '0'
    assert psql(env['tgt'], """select count(*) from pg_proc p where p.proname = any(array['hr_load_batch', 'hr_load_check_refs', 'hr_load_codes', 'hr_load_columns', 'hr_load_in_scope', 'hr_load_object', 'hr_load_open_versions', 'hr_load_put', 'hr_load_ref', 'hr_load_ref_table', 'hr_load_refs', 'hr_load_replace', 'hr_load_taken'])
      and not (p.proconfig @> array['search_path=pg_catalog, pg_temp'])""") == '0'


def test_rows_the_application_owns_are_out_of_reach(env):
    me, emp = env['app_person'], env['app_employment']
    calls = {
        f"select hr_load_put('person', '{me}', '{{\"preferred_name\": \"Taken over\"}}');": 'has no Workday id',
        f"select hr_load_ref('person', 'wd-forged', '{me}');": 'was not written by this batch',
        f"""select hr_load_replace('compensation', '{{"employment_id": "{emp}", "component": "base"}}',
              '[{{"employment_id": "{emp}", "component": "base", "amount": 1, "currency": "USD", "frequency": "annual",
                 "valid_during": "[2026-01-01,)"}}]', 1);""": 'has no Workday id',
    }
    for call, why in calls.items():
        r = psql(env['tgt'], OPEN + call, user=env['loader'], check=False)
        assert r.returncode and why in r.stderr, (call, r.stderr)
    # Reading: no application employment's versions come back, and Workday ids only.
    out = psql(env['tgt'], OPEN + f"""select count(*) from hr_load_open_versions('compensation') v
      where v ->> 'employment_id' = '{emp}';
select count(*) from hr_load_refs() r where r.internal_id = '{me}';
select core_close_load_batch();""", user=env['loader']).splitlines()
    assert out[:2] == ['0', '0'], out
    assert psql(env['tgt'], f"select preferred_name <> 'Taken over' from person where id = '{me}'") == 't'


def test_tables_and_columns_outside_the_allowlist_are_refused(env):
    pid = psql(env['tgt'], "select internal_id from external_ref where system = 'workday' and object = 'worker' limit 1")
    calls = {
        f"select hr_load_put('person', '{pid}', '{{\"auth_user_id\": \"{uuid.uuid4()}\"}}');": 'takes no column',
        f"select hr_load_put('person_identity', '{pid}', '{{}}');": 'is not a table a load writes',
        "select hr_load_put('compensation', 'x', '{}');": 'is not a table a load writes',
        "select hr_load_taken('person_identity', array[gen_random_uuid()]);": 'is not an entity table',
        "select hr_load_codes('ref_code');": 'is not a reference table',
        "select count(*) from hr_load_open_versions('employment_status');": 'is not a versioned table',
    }
    for call, why in calls.items():
        r = psql(env['tgt'], OPEN + call, user=env['loader'], check=False)
        assert r.returncode and why in r.stderr, (call, r.stderr)
    # The open versions carry the allowlisted columns only.
    keys = psql(env['tgt'], OPEN + "select string_agg(distinct k, ',' order by k) from hr_load_open_versions('assignment') v, jsonb_object_keys(v) k;\nselect core_close_load_batch();",
                user=env['loader']).splitlines()[0]
    assert set(keys.split(',')) <= {'employment_id', 'position_id', 'job_profile_id', 'supervisory_org_id',
                                    'manager_employment_id', 'time_type', 'fte', 'location_id', 'valid_during'}


def test_versions_go_in_only_through_a_snapshot_of_the_same_batch(env):
    emp = psql(env['tgt'], "select internal_id from external_ref where system = 'workday' and object = 'employment' limit 1")
    other = psql(env['tgt'], "select id from event_log where event_type = 'migration.snapshot' limit 1")
    r = psql(env['tgt'], OPEN + f"""select hr_load_replace('org_assignment', '{{"employment_id": "{emp}", "org_type": "cost_center"}}',
      '[]', {other});""", user=env['loader'], check=False)
    assert r.returncode and "is not this batch's snapshot" in r.stderr, r.stderr


def test_every_row_the_load_wrote_names_its_batch(env):
    tgt, s = env['tgt'], env['summary']
    batch = s['load_batch']
    assert psql(tgt, f"select db_login from load_batch where id = {batch}") == env['loader']
    # Versioned tables and trigger-written rows carry the batch.
    for t in ('assignment', 'org_assignment', 'compensation'):
        assert psql(tgt, f"select count(*) from {t} where load_batch_id = {batch}") == str(s['tables'][t]['inserted'])
    assert psql(tgt, f"""select count(*) from employment_status es join external_ref r on r.internal_id = es.employment_id
      and r.object = 'employment' where es.load_batch_id is distinct from {batch}""") == '0'
    assert psql(tgt, f"""select count(*) from event_log where event_type in ('migration.snapshot', 'person.detail.changed')
      and actor_service = 'load' and load_batch_id is distinct from {batch}
      and subject_id in (select internal_id from external_ref)""") == '0'
    # Every entity row it inserted or changed is in load_batch_row, and every Workday id it added.
    for t in ('company', 'org_unit', 'job_profile', 'position', 'person', 'employment'):
        assert psql(tgt, f"select count(distinct row_key) from load_batch_row where load_batch_id = {batch} and table_name = '{t}' and op = 'insert'") \
            == str(s['tables'][t]['inserted'])
    assert psql(tgt, f"select count(*) from load_batch_row where load_batch_id = {batch} and op = 'ref'") \
        == str(s['tables']['external_ref']['inserted'])
    assert int(psql(tgt, f"select rows_written from load_batch where id = {batch}")) > 0
    # The application's rows were left alone.
    assert psql(tgt, f"select count(*) from load_batch_row where row_key in ('{env['app_person']}', '{env['app_employment']}')") == '0'


def test_a_tenant_run_loads_only_as_the_hr_loader(env, tmp_path):
    import shutil
    real = tmp_path / 'run'
    shutil.copytree(env['tmp'] / 'run', real)
    m = json.loads((real / 'manifest.json').read_text())
    m['schemas']['core']['source'] = 'workday:engine'
    (real / 'manifest.json').write_text(json.dumps(m))
    base = [sys.executable, os.path.join(LOAD, 'load.py'), '--run', str(real), '--out', str(tmp_path / 'o'), '--run-by', 'test']
    owner = subprocess.run([*base, '-d', env['tgt']], capture_output=True, text=True, cwd=ROOT)
    assert owner.returncode and 'core_hr_loader' in owner.stderr
    app = subprocess.run([*base, '-U', env['app'], '-d', env['tgt']], capture_output=True, text=True, cwd=ROOT,
                         env=as_login(env['app']))
    assert app.returncode and 'core_hr_loader' in app.stderr
    loader = subprocess.run([*base, '-U', env['loader'], '-d', env['tgt']], capture_output=True, text=True, cwd=ROOT,
                            env=as_login(env['loader']))
    assert loader.returncode == 0, loader.stderr
    second = json.loads(loader.stdout.splitlines()[-1])
    assert not second['applied'] and all(t['inserted'] == 0 and t['updated'] == 0 for t in second['tables'].values())


def test_a_load_cannot_point_its_rows_at_rows_the_application_owns(env):
    # Security review of #388: the scope covers the rows a load points at, not only the rows it writes. A Workday
    # worker moved into an application position that carries hr_admin would get the role.
    tgt, loader = env['tgt'], env['loader']
    emp = psql(tgt, "select internal_id from external_ref where system = 'workday' and object = 'employment' limit 1")
    org = psql(tgt, "select internal_id from external_ref where system = 'workday' and object = 'organization' limit 1")
    snapshot = (f"insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service, load_batch_id) "
                f"values ('migration.snapshot', 'employment', '{emp}', current_date, '{{}}', 'load', core_current_load_batch()) "
                f"returning id as ev \\gset\n")
    calls = {
        snapshot + f"""select hr_load_replace('assignment', '{{"employment_id": "{emp}"}}',
          '[{{"employment_id": "{emp}", "position_id": "{env['app_position']}", "valid_during": "[2026-01-01,)"}}]', :ev);""":
            'assignment.position_id points at position',
        f"select hr_load_put('employment', '{emp}', '{{\"person_id\": \"{env['app_person']}\"}}');":
            'employment.person_id points at person',
        f"select hr_load_put('org_unit', '{org}', '{{\"manager_position_id\": \"{env['app_position']}\"}}');":
            'org_unit.manager_position_id points at position',
    }
    for call, why in calls.items():
        r = psql(tgt, OPEN + call, user=loader, check=False)
        assert r.returncode and why in r.stderr, (call, r.stderr)
    assert psql(tgt, f"select count(*) from assignment where position_id = '{env['app_position']}'") == '0'
    assert psql(tgt, f"select count(*) from employment where person_id = '{env['app_person']}'") == '1'


def test_a_login_that_is_also_an_application_login_is_not_a_loader(env):
    both = env['loader'] + '_app'
    psql(env['tgt'], f"create role {both} login password '{PASSWORD}'; grant core_loader, core_hr_loader, core_app to {both};")
    try:
        r = psql(env['tgt'], "select count(*) from hr_load_refs();", user=both, check=False)
        assert r.returncode and 'is not an HR loader' in r.stderr, r.stderr
    finally:
        psql(env['tgt'], f"drop role {both};")


def test_an_error_never_shows_a_column_outside_the_allowlist(env):
    # Core review of #388: a definer's constraint error DETAIL lists the whole failing row, auth_user_id too.
    tgt = env['tgt']
    pid = psql(tgt, "select internal_id from external_ref where system = 'workday' and object = 'worker' limit 1")
    secret = str(uuid.uuid4())
    psql(tgt, f"update person set auth_user_id = '{secret}' where id = '{pid}'")
    emp = psql(tgt, f"select id from employment where person_id = '{pid}' limit 1")
    for call in (f"select hr_load_put('person', '{pid}', '{{\"public_id\": null}}');",
                 f"select hr_load_put('employment', '{emp}', '{{\"worker_number\": null}}');",
                 f"select hr_load_put('person', '{uuid.uuid4()}', '{{\"public_id\": null}}');"):
        r = psql(tgt, OPEN + call, user=env['loader'], check=False)
        assert r.returncode and 'ERROR' in r.stderr, r.stderr
        assert secret not in r.stderr and 'Failing row' not in r.stderr and 'DETAIL' not in r.stderr, r.stderr


def test_reference_codes_the_application_created_stay_its_own(env):
    tgt = env['tgt']
    psql(tgt, "insert into currency (code, name, minor_units) values ('XAP', 'App currency', 2) on conflict do nothing")
    r = psql(tgt, OPEN + "select hr_load_put('currency', 'XAP', '{\"name\": \"Renamed\"}');", user=env['loader'], check=False)
    assert r.returncode and 'was not created by a load' in r.stderr, r.stderr
    # A code a load created can be changed by a later load.
    code = psql(tgt, "select row_key from load_batch_row where table_name = 'currency' and op = 'insert' limit 1")
    out = psql(tgt, OPEN + f"select hr_load_put('currency', '{code}', '{{}}');\nselect core_close_load_batch();", user=env['loader'])
    assert out.splitlines()[0] == 'unchanged'


def test_a_load_cannot_undo_a_hire_job_or_pay_event(env):
    # HR-031 (migration 0059): a rescind or correction row a load writes straight into event_log would make HR-004 treat
    # the event as undone without hr_rescind or hr_correct. The loader's own events (pointing at nothing) still go in.
    tgt, loader = env['tgt'], env['loader']
    target = psql(tgt, f"""insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
      values ('worker.hired', 'employment', '{env['app_employment']}', date '2026-01-05', '{{}}', 'seed') returning id;""")
    for col in ('rescinds_event_id', 'corrects_event_id'):
        r = psql(tgt, OPEN + f"""insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service, {col})
          values ('worker.hired.rescinded', 'employment', '{env['app_employment']}', date '2026-01-05', '{{}}', 'load', {target});""",
                 user=loader, check=False)
        assert r.returncode and 'a load cannot rescind or correct' in r.stderr, (col, r.stderr)
    assert psql(tgt, f"select count(*) from event_log where coalesce(rescinds_event_id, corrects_event_id) = {target};") == '0'
    r = psql(tgt, OPEN + f"""insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
      values ('migration.snapshot', 'employment', '{env['app_employment']}', date '2026-01-05', '{{}}', 'load');""", user=loader, check=False)
    assert r.returncode == 0, r.stderr
