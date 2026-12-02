"""SEC-042 (L2): the agent ceilings hold under REPEATABLE READ too, not only READ COMMITTED.

Two sessions record a write for the same agent with a ceiling of 1 an hour. The second one took its snapshot before
the first committed; it must not count from that snapshot and slip under the ceiling.
"""
import os
import subprocess
import time

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'autonomy_race_{os.getpid()}'


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', sql], capture_output=True, text=True)


def start(sql):
    return subprocess.Popen(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', sql],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


@pytest.fixture(scope='module')
def db():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True, check=True)
    subprocess.run(['createdb', DB], capture_output=True, check=True)
    try:
        subprocess.run(['bash', os.path.join(ROOT, 'blueprint', 'core', 'migrate.sh'), '-d', DB], capture_output=True, check=True)
        subprocess.run(['bash', os.path.join(ROOT, 'blueprint', 'core', 'seed.sh'), '-d', DB], capture_output=True, check=True)
        yield
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


GATE = "select core_autonomy_gate('hr/request_time_off', 1, 0, '{agent}', md5('person:42')::uuid, true)"


@pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')
@pytest.mark.parametrize('isolation', ['repeatable read', 'serializable', 'read committed'])
def test_a_stale_snapshot_cannot_slip_under_an_agent_ceiling(db, isolation):
    agent = 'race-' + isolation.replace(' ', '-')
    r = psql(f"insert into autonomy_agent_ceiling (agent, max_submits_per_hour, max_amount_per_day) values ('{agent}', 1, 0)")
    assert r.returncode == 0, r.stderr
    late = start(f"begin isolation level {isolation}; select 1; select pg_sleep(1); {GATE.format(agent=agent)}; commit;")
    time.sleep(0.3)  # the late session has its snapshot; the first one now records and holds the lock
    first = start(f"begin; {GATE.format(agent=agent)}; select pg_sleep(2); commit;")
    f_out, f_err = first.communicate(timeout=60)
    l_out, l_err = late.communicate(timeout=60)
    assert first.returncode == 0 and '"ok": true' in f_out, f_err
    # The late session is refused by the ceiling (read committed) or fails to serialize (40001, retried by the engine).
    assert ('AGENT_RATE_LIMIT' in l_out) or ('could not serialize' in l_err), (l_out, l_err)
    assert psql(f"select count(*) from autonomy_agent_usage where agent = '{agent}'").stdout.strip() == '1'
