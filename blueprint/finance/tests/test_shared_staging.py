"""INT-023: one staged extract of the chart of accounts feeds both loaders, with the same source counts.

A synthetic chart is extracted once (node migrate/cli.mjs's stage step, inline source) into the private staging store
(a temporary WDMAP_SNAPSHOT_DIR), then read by the Business Central setup (dry run against the fake Business Central)
and by the blueprint finance loader (blueprint/finance/load/accounts.py). Both reconciliation reports have the shared
shape and the same source rows and sha256. Needs PGHOST and node; skips without them.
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
sys.path.insert(0, str(ROOT))
from staging import reconciliation  # noqa: E402
from staging.location import LocationError, require_private, require_private_run  # noqa: E402

LOADER = ROOT / 'blueprint' / 'finance' / 'load' / 'accounts.py'
CHART = [
    {'identifier': '1000', 'accountName': 'Cash', 'ledgerAccountType': {'descriptor': 'Asset'}},
    {'identifier': '2000', 'accountName': 'Payables', 'ledgerAccountType': {'descriptor': 'Liability'}},
    {'identifier': '3000', 'accountName': 'Retained earnings', 'ledgerAccountType': {'descriptor': 'Equity'}},
    {'identifier': '4000', 'accountName': 'Sales', 'ledgerAccountType': {'descriptor': 'Income'}},
    {'identifier': '6000', 'accountName': 'Salaries', 'ledgerAccountType': {'descriptor': 'Expense'}},
]
CATEGORIES = {k: {'category': k, 'income_balance': 'x'} for k in ('Asset', 'Liability', 'Equity', 'Income', 'Expense')}

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST') or not shutil.which('node'), reason='needs PGHOST and node')


def node(script, env):
    r = subprocess.run(['node', '--input-type=module', '-e', script], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


@pytest.fixture(scope='module')
def store(tmp_path_factory):
    return tmp_path_factory.mktemp('private') / 'store'


@pytest.fixture(scope='module')
def env(store):
    return {**os.environ, 'WDMAP_SNAPSHOT_DIR': str(store)}


@pytest.fixture(scope='module')
def run_dir(env, store):
    cfg = {'setup': {'accounts': {'source': {'kind': 'inline', 'rows': CHART}}}}
    out = node(f"""
import {{ stageEntity }} from './migrate/src/run.js';
const r = await stageEntity({{ wd: null }}, {json.dumps(cfg)}, {{ entity: 'account', runId: 'int023-demo', source: 'synthetic:blueprint/finance/tests/test_shared_staging.py' }});
console.log(JSON.stringify(r));""", env)
    assert out['status'] == 'ok' and out['source_rows'] == len(CHART)
    d = store / 'staging' / 'int023-demo'
    assert (d / 'manifest.json').exists()
    return d


@pytest.fixture(scope='module')
def db():
    name = f'int023_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(ROOT / 'blueprint/core/migrate.sh'), '-d', name], check=True, capture_output=True)
        subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(ROOT / 'blueprint/finance/schema.sql')], check=True, capture_output=True)
        yield name
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def bc_setup(run_dir, env, existing):
    cfg = {'setup': {'accounts': {'source': {'kind': 'wql', 'query': 'never run'},
                                  'fields': [{'dst': 'number', 'src': 'identifier', 'ops': [['code', 20]]}, {'dst': 'displayName', 'src': 'accountName'},
                                             {'dst': 'type', 'src': 'ledgerAccountType.descriptor'}], 'categories': CATEGORIES}}}
    return node(f"""
import {{ setup }} from './migrate/src/setup.js';
import {{ stagedAccounts }} from './migrate/cli.mjs';
import {{ BcClient }} from './migrate/src/bc.js';
import {{ fakeBc, bcCfg }} from './migrate/test/fake_bc.js';
const fake = fakeBc(); const bc = new BcClient(bcCfg, {{ fetch: fake.fetch, readOnly: true }}); bc.companyId = 'co-1'; bc.useCompany = async () => {{}};
fake.db.accounts = {json.dumps([{'number': n, 'accountType': 'Posting', 'blocked': False, 'directPosting': True} for n in existing])};
fake.db.dimensions = []; fake.db.dimensionValues = []; fake.db.accountingPeriods = [];
const wd = {{ wql: async () => {{ throw new Error('Workday must not be asked'); }} }};
const r = await setup({{ bc, wd }}, {json.dumps(cfg)}, {{ staged: stagedAccounts({json.dumps(str(run_dir))}) }});
console.log(JSON.stringify(r.reconciliation));""", env)


def blueprint_load(run_dir, out, db, apply=False):
    r = subprocess.run([sys.executable, str(LOADER), '--run', str(run_dir), '--out', str(out), *(['--apply', '--run-by', 'test runner'] if apply else []), '-d', db],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads((out / 'reconciliation.json').read_text())


def test_one_staged_extract_feeds_both_loaders_with_the_same_source_counts(run_dir, env, db, tmp_path):
    bc = bc_setup(run_dir, env, existing=['1000'])
    bp = blueprint_load(run_dir, tmp_path / 'dry', db)
    for r in (bc, bp):
        assert reconciliation.problems(r) == [], r
        assert r['balanced'] and r['mode'] == 'dry_run' and r['run_id'] == 'int023-demo'
    same = ('shape', 'entity', 'run_id', 'table', 'source_rows', 'source_sha256')
    assert {k: bc[k] for k in same} == {k: bp[k] for k in same}
    assert bc['source_rows'] == len(CHART)
    assert (bc['to_create'], bc['unchanged']) == (4, 1)          # Business Central already has 1000
    assert (bp['to_create'], bp['unchanged']) == (5, 0)          # the blueprint ledger is empty
    # A blueprint load writes once; a second run of the same staged copy changes nothing.
    assert blueprint_load(run_dir, tmp_path / 'apply', db, apply=True)['to_create'] == 5
    again = blueprint_load(run_dir, tmp_path / 'again', db)
    assert (again['to_create'], again['unchanged'], again['source_rows']) == (0, 5, bc['source_rows'])
    refs = subprocess.run(['psql', '-X', '-A', '-t', '-d', db, '-c', "select count(*) from external_ref where system = 'workday' and object = 'ledger_account'"],
                          capture_output=True, text=True, check=True).stdout.strip()
    assert refs == '5'


def test_an_account_already_in_the_ledger_gets_its_workday_key_and_a_wrong_key_is_rejected(run_dir, db, tmp_path):
    q = lambda sql: subprocess.run(['psql', '-X', '-A', '-t', '-q', '-d', db, '-c', sql], capture_output=True, text=True, check=True).stdout.strip()
    q("delete from external_ref where object = 'ledger_account' and external_id = '1000'")
    r = blueprint_load(run_dir, tmp_path / 'key', db, apply=True)
    assert (r['unchanged'], r['rejected']) == (5, {})
    assert q("select count(*) from external_ref where object = 'ledger_account' and external_id = '1000'") == '1'
    q("update external_ref set internal_id = (select id from ledger_account where code = '2000') where object = 'ledger_account' and external_id = '1000'")
    r = blueprint_load(run_dir, tmp_path / 'wrong', db)
    # 1000's key now names account 2000, so 1000 is refused and 2000, holding a key that is not its own code, is too
    assert r['rejected'] == {'workday_key_points_at_another_account': 1, 'account_has_another_workday_key': 1} and r['balanced']
    q("update external_ref set internal_id = (select id from ledger_account where code = '1000') where object = 'ledger_account' and external_id = '1000'")


def test_a_type_change_is_rejected_not_applied(run_dir, db, tmp_path):
    subprocess.run(['psql', '-X', '-q', '-d', db, '-c', "update ledger_account set account_type = 'asset' where code = '6000'"], check=True)
    r = blueprint_load(run_dir, tmp_path / 'clash', db)
    assert r['rejected'] == {'account_type_differs_from_ledger': 1} and r['balanced']


def test_a_tenant_run_must_live_in_the_private_store(tmp_path):
    inside = ROOT / 'tmp-int023-run'
    with pytest.raises(LocationError, match='private store'):
        require_private(inside, ['workday:account'])
    with pytest.raises(LocationError, match='public'):
        require_private(tmp_path / 'public' / 'run', ['workday:account'])
    require_private(inside, ['synthetic:x'])                     # synthetic data may live anywhere
    with pytest.raises(LocationError):
        require_private(inside, [])                              # a run that does not say it is synthetic is tenant data
    run = tmp_path / 'r'
    run.mkdir()
    (run / 'manifest.json').write_text(json.dumps({'schemas': {'finance': {'source': 'workday:account'}}}))
    assert require_private_run(run)                              # outside the repository and git: allowed
    r = subprocess.run([sys.executable, str(LOADER), '--run', str(run), '--out', str(tmp_path / 'o'), '--apply', '--run-by', 'x'], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode != 0 and 'least-privilege' in r.stderr  # a tenant run is applied only by the finance loader login (FIN-034)


def test_the_writer_and_both_readers_refuse_a_tenant_run_inside_the_repository(tmp_path):
    run = ROOT / 'staging' / 'tmp-int023-guard'
    try:
        run.mkdir()
        (run / 'manifest.json').write_text(json.dumps({'contract_version': 1, 'run_id': 'x', 'schemas': {'finance': {'source': 'workday:account', 'tables': {}}}}))
        for cmd in ([sys.executable, '-m', 'staging.writer', '--schema', 'finance', '--run-id', 'x', '--out', str(run), '--source', 'workday:account'],
                    [sys.executable, 'migrate/stage/export.py', str(run), str(tmp_path / 'o.json'), 'finance.ledger_account'],
                    [sys.executable, str(LOADER), '--run', str(run), '--out', str(tmp_path / 'o')],
                    [sys.executable, 'blueprint/hr/load/load.py', '--run', str(run), '--out', str(tmp_path / 'h'), '--run-by', 'test']):
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            assert r.returncode != 0 and 'private store' in r.stderr, (cmd, r.stderr[-500:])
    finally:
        shutil.rmtree(run, ignore_errors=True)
