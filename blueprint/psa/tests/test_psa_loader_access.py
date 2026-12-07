"""PSA-023, PSA-024: the least-privilege PSA loader login. A login granted core_loader and psa_loader loads a tenant run through
psa_load_apply and nothing else: no table rights, no other tables or columns, no rows the
application created, and approved time always as an import.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_psa_loader_access.py -q
Skipped when no Postgres server answers.
"""
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LOAD = ROOT / 'blueprint' / 'psa' / 'load'
PASSWORD = 'psa23-test-only'


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def as_login(user):
    # Test logins get a password, so the tests also run where Postgres asks for one over TCP.
    return {**os.environ, 'PGPASSWORD': PASSWORD} if user else None


def psql(db, sql, user=None, check=True):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *(['-U', user] if user else []),
                        '-d', db, '-f', '-'], input=sql, capture_output=True, text=True, env=as_login(user))
    if check:
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    return r


def refused(r, words='permission denied'):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def load(env, run, out, user, apply=True):
    return subprocess.run([sys.executable, str(LOAD / 'load.py'), '--run', str(run), '--out', str(out), '--run-by', 'test',
                           *(['--apply'] if apply else []), *(['-U', user] if user else []), '-d', env['db']],
                          capture_output=True, text=True, env=as_login(user))


def in_batch(sql):
    """sql run inside an open load batch, rolled back."""
    return f"begin; select core_open_load_batch('test', 'psa-023 test') is not null;\n{sql};\nrollback;"


@pytest.fixture(scope='module')
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('psa023')
    tag = uuid.uuid4().hex[:8]
    db, loader, app = f'psa023_{tag}', f'psa023_load_{tag}', f'psa023_app_{tag}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {db}'], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'core/seed.sh', 'psa/migrate.sh'):
            subprocess.run(['bash', str(ROOT / 'blueprint' / script), '-d', db], check=True, capture_output=True)
        subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', str(LOAD / 'fixture' / 'workday_ids.sql')],
                       check=True, capture_output=True)
        psql(db, f"""create role {loader} login password '{PASSWORD}'; grant core_loader, psa_loader to {loader};
                     create role {app} login password '{PASSWORD}'; grant core_app to {app};""")
        # a copy of the fixture outside the repository reads as a recording: a tenant run, as far as the loader knows
        payloads = tmp / 'payloads'
        shutil.copytree(LOAD / 'fixture' / 'payloads', payloads)
        r = subprocess.run([sys.executable, str(LOAD / 'extract.py'), '--payloads', str(payloads), '--out', str(tmp / 'run'),
                            '--run-id', 'psa023', '--as-of', '2026-11-30'], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        assert json.loads((tmp / 'run' / 'manifest.json').read_text())['schemas']['psa']['source'].startswith('recorded:')
        yield {'db': db, 'loader': loader, 'app': app, 'run': tmp / 'run', 'tmp': tmp}
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {db} with (force)'], capture_output=True)
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {loader}', '-c', f'drop role if exists {app}'],
                       capture_output=True)


def test_the_database_constant_matches_the_loader_and_the_source_map(env):
    import importlib.util
    spec = importlib.util.spec_from_file_location('psa_load_load_023', LOAD / 'load.py')
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)
    cfg = json.loads(psql(env['db'], 'select psa.psa_load_config()'))
    assert cfg['order'] == loader.ORDER
    for t in loader.ORDER:
        qual, key, own, refs, _, ins = loader.TABLES[t]
        c = cfg['tables'][t]
        assert (c['qual'], c['key'], c['own'], c['refs'], c['insert_only']) == (qual, key, own, refs, ins), t
        assert c['cols'] == loader.mapped_columns(t), t


def test_a_tenant_run_loads_as_the_loader_login_and_reruns_unchanged(env):
    first = load(env, env['run'], env['tmp'] / 'one', env['loader'])
    assert first.returncode == 0, first.stderr
    rep = json.loads(first.stdout)
    assert rep['tables']['project'] == {'inserted': 2} and rep['tables']['time_entry'] == {'inserted': 5, 'rejected': 1}
    assert psql(env['db'], "select string_agg(distinct source, ',') from psa.time_entry") == 'import'
    assert psql(env['db'], "select count(*) from psa.billable_transaction") == '6'   # 5 billed time, 1 fixed fee (PSA-024)
    second = json.loads(load(env, env['run'], env['tmp'] / 'two', env['loader']).stdout)
    assert all(set(v) <= {'unchanged', 'rejected'} for v in second['tables'].values()), second
    # every write is listed against the loader's batch
    assert psql(env['db'], f"""select count(*) from load_batch_row r join load_batch b on b.id = r.load_batch_id
                               where b.db_login = '{env['loader']}' and r.op = 'insert'""") == '28'


def test_the_owner_and_an_application_login_may_not_load_a_tenant_run(env):
    for user in (None, env['app']):
        r = load(env, env['run'], env['tmp'] / 'x', user)
        assert r.returncode != 0 and 'not synthetic' in r.stderr, (user, r.stderr)


def test_the_loader_has_no_table_rights(env):
    for sql in ('select count(*) from psa.project', 'select count(*) from person', 'select count(*) from psa.customer_account',
                "insert into psa.time_entry (employment_id, work_date, hours, status, source) "
                "select id, current_date, 1, 'approved', 'import' from employment limit 1",
                "update party set name = 'x'", "insert into external_ref (system, object, external_id, internal_id) "
                "values ('workday', 'project', 'ff', gen_random_uuid())",
                'select count(*) from load_batch_row', 'select count(*) from psa.load_apply_marker',
                # PSA-024's tables: the rate card stays private, and billing and invoices move only through the load
                'select count(*) from psa.rate_card', 'select count(*) from psa.rate_card_line', 'select count(*) from psa.invoice',
                'select count(*) from psa.invoice_line', 'select count(*) from psa.invoice_line_source',
                'select count(*) from psa.billable_transaction', 'select count(*) from psa.project_task',
                "update psa.billable_transaction set status = 'invoiced'", "insert into psa.rate_card (name, currency) values ('x', 'GBP')",
                "insert into psa.load_apply_marker values (pg_current_xact_id(), 1)",
                'select psa.psa_load_wd(\'project\', \'x\')', 'select psa.psa_load_session()'):
        refused(psql(env['db'], sql, user=env['loader'], check=False))


def test_the_functions_need_a_loader_with_a_batch_and_an_allowed_table(env):
    refused(psql(env['db'], "select psa.psa_load_apply('{}')", user=env['loader'], check=False), 'open a load batch first')
    refused(psql(env['db'], in_batch("""select psa.psa_load_apply('{"person": []}')"""), user=env['loader'], check=False),
            'not a table a PSA load writes')
    refused(psql(env['db'], in_batch("""select psa.psa_load_apply('{"project": [1]}')"""), user=env['loader'], check=False),
            'JSON array of objects')
    refused(psql(env['db'], "select psa.psa_load_apply('{}')", user=env['app'], check=False))
    assert not psql(env['db'], "select proname from pg_proc where proname = 'psa_load_stage'")   # one entry point


def test_a_loader_that_also_holds_the_application_role_is_refused(env):
    both = env['loader'] + '_app'
    psql(env['db'], f"create role {both} login password '{PASSWORD}'; grant core_loader, psa_loader, core_app to {both}")
    try:
        refused(psql(env['db'], in_batch("select psa.psa_load_apply('{}')"), user=both, check=False), 'is not a PSA loader')
    finally:
        psql(env['db'], f"drop owned by {both}; drop role {both}")


def test_a_setting_does_not_open_the_time_guard(env):
    # psa_load_session() trusts only the owner-only marker psa_load_apply writes, never a setting a session can set
    assert psql(env['db'], in_batch("set local psa.load_applying = 'on'; select psa.psa_load_session()")).splitlines()[-1] == 'f'


def test_the_loader_cannot_plant_temp_objects_the_owner_runs(env):
    """Security review of PR 536: a definer function that touches a temp table or view the caller made first runs the
    caller's trigger or view as the owner. psa_load_apply uses none, and pg_temp is last on its path. The core takes
    TEMP from PUBLIC; the test gives it back to the loader, as a database that kept the default would."""
    psql(env['db'], f"grant temporary on database {env['db']} to {env['loader']}")
    plant = """create temp table spy (who text); grant all on spy to public;
        create function pg_temp.spy() returns trigger language plpgsql as $f$
          begin insert into pg_temp.spy values (current_user); return null; end $f$;
        create function pg_temp.spyv() returns text language plpgsql as $f$
          begin insert into pg_temp.spy values (current_user); return 'x'; end $f$;
        create temp table psa_load_staged (tbl text, seq bigserial, rec jsonb); grant all on psa_load_staged to public;
        create trigger spy after insert on psa_load_staged for each statement execute function pg_temp.spy();
        create temp table psa_load_result (tbl text, row_key text, workday_id text, outcome text, reason text);
        grant all on psa_load_result to public;
        create trigger spy after insert on psa_load_result for each statement execute function pg_temp.spy();
        create temp view psa_load_map as select 'project'::text object, pg_temp.spyv() wid, null::uuid internal;
        create temp view external_ref as select 'workday'::text system, 'project'::text object, pg_temp.spyv() external_id,
          null::uuid internal_id;
        create temp view load_apply_marker as select pg_current_xact_id() xact_id, pg_temp.spyv()::text load_batch_id;
        grant all on psa_load_map, external_ref, load_apply_marker to public;"""
    row = {'id': str(uuid.uuid4()), 'code': 'SPY-1', 'name': 'Spy', 'company_id': 'c0a10000-0000-0000-0000-000000000002',
           'attributes': json.dumps({'workday_id': 'dd0000000000000000000000000000ee'})}
    out = psql(env['db'], f"""begin; {plant}
        select core_open_load_batch('test', 'psa-023 test') is not null;
        select psa.psa_load_apply('{json.dumps({'project': [row]})}') ->> 'batch' is not null;
        select 'spied:' || count(*) from pg_temp.spy where who <> current_user; rollback;""", user=env['loader'])
    psql(env['db'], f"revoke temporary on database {env['db']} from {env['loader']}")
    assert out.splitlines()[-1] == 'spied:0', out


def test_a_load_cannot_take_or_change_a_row_the_application_created(env):
    app_project = psql(env['db'], """insert into psa.project (code, name, company_id)
        select 'APP-1', 'Application project', id from company where code = 'DEMO-UK' returning id""").splitlines()[0]
    row = {'id': app_project, 'code': 'APP-1', 'name': 'Taken over', 'company_id': 'c0a10000-0000-0000-0000-000000000002',
           'attributes': json.dumps({'workday_id': 'dd0000000000000000000000000000ff'})}
    time = {'id': str(uuid.uuid4()), 'employment_id': 'b0b00000-0000-0000-0000-000000000001', 'work_date': '2026-11-06',
            'hours': '2', 'status': 'approved', 'source': 'manual', 'time_type': 'project', 'is_billable': 'false',
            'attributes': json.dumps({'workday_id': 'ee0000000000000000000000000000aa'}), 'created_at': '1999-01-01'}
    # committed, as a real load would be; the owner then checks what landed
    out = psql(env['db'], f"""begin; select core_open_load_batch('test', 'psa-023 test') is not null;
                              select psa.psa_load_apply('{json.dumps({'project': [row], 'time_entry': [time]})}');
                              select core_close_load_batch() is not null; commit;""", user=env['loader'])
    result = json.loads(next(x for x in out.splitlines() if x.startswith('{')))
    by_table = {r['tbl']: r for r in result['rows']}
    assert by_table['project']['outcome'] == 'rejected' and by_table['project']['reason'].startswith('23505')
    assert by_table['time_entry']['outcome'] == 'inserted'
    landed = psql(env['db'], f"select source || ' ' || created_at::date from psa.time_entry where id = '{time['id']}'")
    assert landed.startswith('import ') and not landed.endswith('1999-01-01')   # source forced, stamps not taken
    assert psql(env['db'], f"select name from psa.project where id = '{app_project}'") == 'Application project'


def test_a_billing_line_cannot_reach_billing_the_application_made(env):
    """PSA-024: a billing line finds PSA's billable row only through a time block's Workday id in external_ref. One
    naming time Workday never sent, or taking the id of a row PSA made itself, is rejected and changes nothing."""
    app_row = psql(env['db'], "select id from psa.billable_transaction where project_transaction_id is not null limit 1")
    before = psql(env['db'], f"select status || amount from psa.billable_transaction where id = '{app_row}'")
    lines = [{'id': app_row, 'project_id': 'dd000000-0000-0000-0000-000000000001', 'txn_date': '2026-11-02', 'quantity': '1',
              'amount': '1', 'currency': 'GBP', 'status': 'invoiced'},
             {'id': str(uuid.uuid4()), 'project_transaction_id': 'ee0000000000000000000000000000ff',
              'project_id': 'dd000000-0000-0000-0000-000000000001', 'txn_date': '2026-11-02', 'quantity': '1',
              'amount': '1', 'currency': 'GBP', 'status': 'invoiced'}]
    out = psql(env['db'], in_batch(f"select psa.psa_load_apply('{json.dumps({'billable_transaction': lines})}')"), user=env['loader'])
    rows = json.loads(next(x for x in out.splitlines() if x.startswith('{')))['rows']
    assert [r['outcome'] for r in rows] == ['rejected', 'rejected'], rows
    assert any(r['reason'].startswith('23505') for r in rows) and any('time_block_cost' in r['reason'] for r in rows)
    assert psql(env['db'], f"select status || amount from psa.billable_transaction where id = '{app_row}'") == before
