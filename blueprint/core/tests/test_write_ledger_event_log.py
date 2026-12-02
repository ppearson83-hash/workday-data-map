"""AI-025: live write records load into the core event_log as they are, with no mapping step.

Runs the three-write scenario (mcp/test/ledger_scenario.mjs: one accepted, one rejected by Workday, one refused by
the server), takes the rows in event_log shape that the receipt tool returns, and inserts them into a database built
from blueprint/core/migrations with one INSERT ... SELECT from json_populate_recordset(null::event_log, ...).
Needs Postgres (PGHOST) like the other core tests, and node.
"""
import json, os, shutil, subprocess, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = [pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)'),
              pytest.mark.skipif(shutil.which('node') is None, reason='needs node for the scenario')]


def run(*cmd, check=True, stdin=None):
    r = subprocess.run(list(cmd), capture_output=True, text=True, input=stdin, cwd=ROOT)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd[:3])} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


@pytest.fixture(scope='module')
def db():
    name = f'ledger_test_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        yield name
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def sql(db, q, stdin=None):
    return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', q, stdin=stdin).stdout.strip()


@pytest.fixture(scope='module')
def scenario():
    return json.loads(run('node', 'mcp/test/ledger_scenario.mjs').stdout)


def test_columns_are_event_log_columns(db, scenario):
    cols = sql(db, "select string_agg(column_name, ',' order by ordinal_position) from information_schema.columns "
                   "where table_name = 'event_log' and column_name not in ('id', 'txid')").split(',')
    assert scenario['columns'] == cols
    for row in scenario['rows']:
        assert list(row) == cols


def test_records_load_without_mapping(db, scenario):
    rows = scenario['rows']
    people = sorted({r['actor_person_id'] for r in rows if r['actor_person_id']})
    assert people, 'the scenario signs in one person'
    # One pseudonymous person row per account uuid: the loader's only job besides the INSERT.
    for i, pid in enumerate(people):
        sql(db, f"insert into person (id, public_id, preferred_name, legal_name) values ('{pid}', 'PSEUDO-{i:04d}', "
                f"'Pseudonymous Workday account', '{{}}') on conflict do nothing")
    cols = ', '.join(scenario['columns'])
    payload = json.dumps(rows).replace("'", "''")
    sql(db, f"insert into event_log ({cols}) select {cols} from json_populate_recordset(null::event_log, '{payload}'::json)")
    got = sql(db, "select event_type || '|' || reason_code || '|' || coalesce(payload->>'workday_event_ref', '') || '|' || "
                  "coalesce(rationale, '') || '|' || coalesce(via_agent, '') from event_log where subject_type = 'tenant_write' order by id")
    lines = got.splitlines()
    assert len(lines) == len(rows) == 7
    sent = [l for l in lines if l.startswith('tenant_write.sent|')]
    assert sent == ['tenant_write.sent|ok|evt0001scenario|book Christmas Eve off|Claude (client scenarioclient01)']
    assert any(l.startswith('tenant_write.failed|failed|') for l in lines)
    assert any(l.startswith('tenant_write.refused|refused|') for l in lines)
    # Reconcile by Workday event reference, the documented query in mcp/LIVE.md.
    assert sql(db, "select count(*) from event_log where payload->>'workday_event_ref' = 'evt0001scenario'") == '1'
    # event_log stays append-only for these rows too.
    r = run('psql', '-X', '-q', '-d', db, '-c', "update event_log set rationale = 'x' where subject_type = 'tenant_write'", check=False)
    assert r.returncode != 0 and 'append-only' in r.stderr
