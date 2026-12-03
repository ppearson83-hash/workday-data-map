"""AI-005: the event feed never skips an event that commits late with a lower id (core 0036, mcp/act/events.mjs).

event_log ids come from a sequence. A slow transaction takes an id, then a fast one takes a higher id and commits
first. A cursor on the id alone would move past the slow event and never return it. The feed reads only rows of
finished transactions, ordered by (txid, id), so the slow event is delivered after the cursor once it commits.
"""
import os
import subprocess
import time

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'event_feed_{os.getpid()}'

# The query mcp/act/events.mjs runs, with the cursor split into txid and id.
FEED = """select id || ':' || event_type || ':' || txid || '-' || id from event_log
 where (txid, id) > ('{x}'::xid8, {i}::bigint) and txid < pg_snapshot_xmin(pg_current_snapshot())
   and event_type like 'feed_test.%' order by txid, id"""


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', sql], capture_output=True, text=True)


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


def read(x, i):
    r = psql(FEED.format(x=x, i=i))
    assert r.returncode == 0, r.stderr
    return [l.split(':') for l in r.stdout.split()]


INSERT = ("insert into event_log (event_type, subject_type, payload, actor_person_id) "
          "select 'feed_test.{t}', 'test', '{{}}', id from person order by id limit 1 returning id")


@pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')
def test_a_late_commit_with_a_lower_id_is_not_skipped(db):
    slow = subprocess.Popen(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c',
                             f"begin; {INSERT.format(t='slow')}; select pg_sleep(3); commit;"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(1)  # the slow transaction holds its id
    r = psql(INSERT.format(t='fast'))
    assert r.returncode == 0, r.stderr
    first = read(0, 0)
    # The fast event committed with a higher id, but the slow one is still running: neither is returned yet.
    assert first == [], first
    out, err = slow.communicate(timeout=60)
    assert slow.returncode == 0, err
    later = read(0, 0)
    assert [e[1] for e in later] == ['feed_test.slow', 'feed_test.fast'], later
    assert int(later[0][0]) < int(later[1][0]), 'the slow event has the lower id'
    # From the cursor after the first event, the second follows: pages join up.
    x, i = later[0][2].split('-')
    assert [e[1] for e in read(x, i)] == ['feed_test.fast']


@pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')
def test_txid_is_server_set(db):
    r = psql("insert into event_log (event_type, subject_type, payload, actor_person_id, txid) "
             "select 'feed_test.forged', 'test', '{}', id, '1'::xid8 from person order by id limit 1 returning txid::text <> '1'")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == 't'
