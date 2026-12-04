"""FIN-034: the least-privilege login for chart-of-accounts loads (blueprint/finance/schema.sql, modelled on HR-028).

A login granted core_loader and fin_ledger_loader has no table rights. It reads the chart through
fin_load_accounts_chart() and writes it only through fin_load_accounts(), inside a load batch it opened. A run from
tenant data is applied only by such a login. Accounts the application created stay its own. Needs PGHOST and node.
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
LOADER = ROOT / 'blueprint' / 'finance' / 'load' / 'accounts.py'
PASSWORD = 'fake-fin034-login'
CHART = [
    {'identifier': '1000', 'accountName': 'Cash', 'ledgerAccountType': {'descriptor': 'Asset'}},
    {'identifier': '2000', 'accountName': 'Payables', 'ledgerAccountType': {'descriptor': 'Liability'}},
    {'identifier': '4000', 'accountName': 'Sales', 'ledgerAccountType': {'descriptor': 'Income'}},
    {'identifier': '7000', 'accountName': 'Travel (Workday)', 'ledgerAccountType': {'descriptor': 'Expense'}},
    {'identifier': '7100', 'accountName': 'Meals', 'ledgerAccountType': {'descriptor': 'Expense'}},
]

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST') or not shutil.which('node'), reason='needs PGHOST and node')


def as_login(user):
    return {**os.environ, 'PGPASSWORD': PASSWORD} if user else None


def psql(db, q, user=None, check=True):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *(['-U', user] if user else []), '-d', db, '-f', '-'],
                       input=q, capture_output=True, text=True, env=as_login(user))
    if check:
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    return r


def load(env, user=None, apply=True, run=None):
    r = subprocess.run([sys.executable, str(LOADER), '--run', str(run or env['run']), '--out', str(env['tmp'] / uuid.uuid4().hex),
                        *(['--apply', '--run-by', 'test runner'] if apply else []), *(['-U', user] if user else []), '-d', env['db']],
                       capture_output=True, text=True, cwd=ROOT, env=as_login(user) or os.environ)
    return r


@pytest.fixture(scope='module')
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('fin034')
    tag = uuid.uuid4().hex[:8]
    db, loader, app, both = f'fin034_{tag}', f'fin034_load_{tag}', f'fin034_app_{tag}', f'fin034_both_{tag}'
    store = tmp / 'store'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {db}'], check=True)
    try:
        subprocess.run([str(ROOT / 'blueprint/core/migrate.sh'), '-d', db], check=True, capture_output=True)
        subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', str(ROOT / 'blueprint/finance/schema.sql')], check=True, capture_output=True)
        psql(db, f"""create role {loader} login password '{PASSWORD}'; grant core_loader, fin_ledger_loader to {loader};
                  create role {app} login password '{PASSWORD}'; grant core_app to {app};
                  create role {both} login password '{PASSWORD}'; grant core_loader, fin_ledger_loader, core_app to {both};
                  grant connect on database {db} to {loader}, {app}, {both};""")
        # Accounts the application created: 7000 under another name, 7100 matching the Workday chart exactly.
        psql(db, """insert into ledger_account (code, name, account_type, valid_from) values
                    ('7000', 'Travel', 'expense', date '2020-01-01'), ('7100', 'Meals', 'expense', date '2020-01-01');""")
        # A tenant-labelled run (workday:account), extracted once into the private store.
        cfg = {'setup': {'accounts': {'source': {'kind': 'inline', 'rows': CHART}}}}
        out = subprocess.run(['node', '--input-type=module', '-e', f"""
import {{ stageEntity }} from './migrate/src/run.js';
console.log(JSON.stringify(await stageEntity({{ wd: null }}, {json.dumps(cfg)}, {{ entity: 'account', runId: 'fin034' }})));"""],
                             cwd=ROOT, env={**os.environ, 'WDMAP_SNAPSHOT_DIR': str(store)}, capture_output=True, text=True)
        assert out.returncode == 0, out.stderr[-2000:]
        yield {'db': db, 'loader': loader, 'app': app, 'both': both, 'tmp': tmp, 'run': store / 'staging' / 'fin034'}
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {db} with (force)'])
        for role in (loader, app, both):
            subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {role}'])


def test_the_loader_has_no_table_rights_of_its_own(env):
    for q in ('select count(*) from ledger_account;', "insert into ledger_account (code, name, account_type, valid_from) values ('9', 'x', 'asset', current_date);",
              "insert into external_ref values ('workday', 'ledger_account', '9', gen_random_uuid());"):
        r = psql(env['db'], q, env['loader'], check=False)
        assert r.returncode != 0 and 'permission denied' in r.stderr, q


def test_the_write_function_refuses_without_an_open_batch(env):
    r = psql(env['db'], """select fin_load_accounts('{"creates": [{"code": "9", "name": "x", "account_type": "asset"}]}');""", env['loader'], check=False)
    assert r.returncode != 0 and 'open a load batch' in r.stderr


def test_only_the_finance_loader_may_call_the_functions(env):
    for q in ('select count(*) from fin_load_accounts_chart();', "select fin_load_accounts('{}');"):
        r = psql(env['db'], q, env['app'], check=False)
        assert r.returncode != 0 and 'permission denied' in r.stderr, q


def test_a_tenant_run_is_applied_only_by_the_finance_loader(env):
    for user in (None, env['app'], env['both']):             # the owner, an application login, a login that is both
        r = load(env, user)
        assert r.returncode != 0 and 'least-privilege' in r.stderr, user
    assert psql(env['db'], "select count(*) from ledger_account where code in ('1000', '2000', '4000')") == '0'
    r = load(env, env['loader'])
    assert r.returncode == 0, r.stderr
    rep = json.loads(r.stdout.splitlines()[-1])
    # 7000 is the application's own account under another name; 7100 matches and gets its Workday key.
    assert (rep['to_create'], rep['unchanged'], rep['rejected'], rep['balanced']) == (3, 1, {'account_not_from_workday_name_differs': 1}, True)
    batch = psql(env['db'], f"select id from load_batch where db_login = '{env['loader']}' and finished_at is not null")
    assert batch and '\n' not in batch
    rows = psql(env['db'], f"select op, count(*) from load_batch_row where load_batch_id = {batch} group by op order by op")
    assert rows.splitlines() == ['insert|3', 'ref|4']
    assert psql(env['db'], "select name from ledger_account where code = '7000'") == 'Travel'
    again = json.loads(load(env, env['loader']).stdout.splitlines()[-1])
    assert (again['to_create'], again['unchanged']) == (0, 4)


def test_accounts_the_application_owns_are_out_of_reach(env):
    calls = ["""{"updates": [{"code": "7000", "name": "Renamed"}]}""",                                  # no Workday key: not the load's to rename
             """{"keep": [{"code": "7000", "name": "Travel (Workday)", "account_type": "expense"}]}""",   # a key only where name and type match
             """{"creates": [{"code": "1000", "name": "Cash again", "account_type": "asset"}]}""",       # never a second account for a code
             """{"keep": [{"code": "7100", "name": "Meals", "account_type": "expense"}]}""",            # already keyed: never a second key
             """{"updates": [{"code": "7100", "name": "Hijacked"}]}"""]                              # keyed by a load, still the app's
    for p in calls:
        r = psql(env['db'], f"select core_open_load_batch('t', 's'); select fin_load_accounts('{p}');", env['loader'], check=False)
        assert r.returncode != 0 and 'fin_load_accounts:' in r.stderr, p
    assert psql(env['db'], "select name from ledger_account where code in ('7000', '7100') order by code") == 'Travel\nMeals'


def test_the_database_checks_the_login_and_the_plan(env):
    # A login that is also core_app passes core_open_load_batch, but the write function refuses it on its own.
    r = psql(env['db'], """select core_open_load_batch('t', 's');
                           select fin_load_accounts('{"creates": [{"code": "B1", "name": "x", "account_type": "asset"}]}');""", env['both'], check=False)
    assert r.returncode != 0 and 'not a finance ledger loader' in r.stderr
    bad = ['{"creates": [{"code": "", "name": "x", "account_type": "asset"}]}',
           '{"creates": [{"code": {"a": 1}, "name": "x", "account_type": "asset"}]}',
           '{"creates": [{"code": "B2", "name": "x", "account_type": "asset", "valid_from": "infinity"}]}',
           '{"creates": [{"code": "B3", "name": "x"}]}',
           '{"creates": [{"code": "B4", "name": "x", "account_type": null}]}']
    for p in bad:
        r = psql(env['db'], f"select core_open_load_batch('t', 's'); select fin_load_accounts('{p}');", env['loader'], check=False)
        assert r.returncode != 0 and 'fin_load_accounts:' in r.stderr and 'Failing row' not in r.stderr, p
    # A rename to the same name writes and records nothing.
    out = psql(env['db'], """select core_open_load_batch('t', 's');
                             select fin_load_accounts('{"updates": [{"code": "1000", "name": "Cash"}]}');""", env['loader'])
    assert '"updated": 0' in out


def test_a_renamed_account_never_takes_a_second_workday_key(env):
    # The ledger renamed account 1000's code to 1001; its Workday key 1000 still points at it.
    psql(env['db'], "update ledger_account set code = '1001' where code = '1000'")
    try:
        r = load(env, env['loader'], apply=False)
        rep = json.loads(r.stdout.splitlines()[-1])
        assert rep['rejected'].get('workday_key_points_at_another_account') == 1
        chart = json.loads(psql(env['db'], "select json_agg(json_build_array(code, workday_key)) from fin_load_accounts_chart()"))
        assert ['1001', '1000'] in chart
    finally:
        psql(env['db'], "update ledger_account set code = '1000' where code = '1001'")


def test_a_large_chart_goes_on_stdin_not_in_one_argument(env):
    # Linux caps one argument at 128 KiB; a chart of a few thousand accounts is past that. The plan goes on stdin.
    sys.path.insert(0, str(LOADER.parent))
    import accounts
    creates = [{'code': f'B{i:05d}', 'name': f'Bulk account {i} ' + 'x' * 40, 'account_type': 'expense', 'valid_from': '2024-01-01'}
               for i in range(3000)]
    sql, variables = accounts.apply_sql(creates, [], [], 'test runner', 'staging:bulk')
    assert len(sql) > 200_000 and all(len(v) < 100 for v in variables.values())
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *[x for k, v in variables.items() for x in ('-v', f'{k}={v}')],
                        '-U', env['loader'], '-d', env['db']], input=sql, capture_output=True, text=True, env=as_login(env['loader']))
    assert r.returncode == 0, r.stderr[-2000:]
    assert psql(env['db'], "select count(*) from ledger_account where code like 'B%'") == '3000'


def test_the_planner_rejects_what_the_function_would_refuse():
    sys.path.insert(0, str(LOADER.parent))
    import accounts
    rows = [{'code': 'L1', 'name': 'fine', 'account_type': 'asset'}, {'code': 'L2', 'name': 'n' * 301, 'account_type': 'asset'},
            {'code': 'L' * 65, 'name': 'x', 'account_type': 'asset'}]
    creates, _, _, _, rejected = accounts.plan(rows, [])
    assert [c['code'] for c in creates] == ['L1'] and rejected == {'code_or_name_too_long': 2}
