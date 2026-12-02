"""SEC-030 upgrade: a database that ran the old blueprint/hr/schema.sql already has person_bank_account. Migration 0036
brings it up to the core's shape: overlapping open accounts are ended where the next starts, every old row gets a
load event and a first version, and rows the new rules cannot hold stop the upgrade with a list of them.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_bank_upgrade.py -q
"""
import os, shutil, subprocess, tempfile, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
OLD_TABLE = """create table person_bank_account (id uuid primary key default gen_random_uuid(), person_id uuid references person,
  iban text, sort_code text, account_no text, valid_during daterange not null);"""


def run(*cmd, check=True, stdin=None):
    r = subprocess.run(list(cmd), capture_output=True, text=True, input=stdin)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


def sql(db, q, check=True):
    return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', '-', check=check, stdin=q)


@pytest.fixture
def old_core():
    """A database built by the core without 0036, with the old HR bank table on top."""
    name = f'bank_upgrade_{uuid.uuid4().hex[:10]}'
    tmp = tempfile.mkdtemp(prefix='core_before_0036_')
    old = os.path.join(tmp, 'core')
    shutil.copytree(CORE, old, ignore=shutil.ignore_patterns('tests', '__pycache__'))
    for f in os.listdir(os.path.join(old, 'migrations')):
        if f >= '0036':
            os.remove(os.path.join(old, 'migrations', f))
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(old, 'migrate.sh'), '-d', name)
        run(os.path.join(old, 'seed.sh'), '-d', name)
        sql(name, OLD_TABLE)
        yield name
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        shutil.rmtree(tmp, ignore_errors=True)


def people(db, n):
    return sql(db, f'select id from person order by public_id limit {n}').stdout.split()


def test_old_accounts_are_kept_ended_where_the_next_starts_and_recorded(old_core):
    a, b = people(old_core, 2)
    sql(old_core, f"""insert into person_bank_account (person_id, iban, valid_during) values
      ('{a}', 'GB00OLD1', daterange('2024-01-01', null)),      -- never ended
      ('{a}', 'GB00OLD2', daterange('2025-06-01', null)),      -- the account that replaced it
      ('{b}', 'GB00B', daterange('2025-01-01', null));""")
    run(os.path.join(CORE, 'migrate.sh'), '-d', old_core)
    got = sql(old_core, f"""select string_agg(iban || ' ' || valid_during::text, '; ' order by lower(valid_during))
      from person_bank_account where person_id = '{a}'""").stdout.strip()
    assert got == 'GB00OLD1 [2024-01-01,2025-06-01); GB00OLD2 [2025-06-01,)', got
    assert sql(old_core, """select count(*) from person_bank_account where event_id is null""").stdout.strip() == '0'
    assert sql(old_core, """select count(*) from event_log where payload ->> 'table' = 'person_bank_account'
      and (payload ->> 'backfill')::boolean and actor_service = 'load'""").stdout.strip() == '3'
    assert sql(old_core, """select count(*) from person_bank_account_history h join person_bank_account b on b.id = h.account_id
      and b.event_id = h.event_id and h.valid_during = b.valid_during""").stdout.strip() == '3'
    # The upgraded table follows the new rules.
    r = sql(old_core, f"insert into person_bank_account (person_id, iban, valid_during) values ('{b}', 'X', daterange('2026-01-01', null))",
            check=False)
    assert r.returncode != 0 and 'person_bank_account_one_at_a_time' in r.stderr


def test_rows_the_new_rules_cannot_hold_stop_the_upgrade_with_a_list(old_core):
    a, b, c, d = people(old_core, 4)
    bad = sql(old_core, f"""insert into person_bank_account (person_id, iban, account_no, valid_during) values
      (null, 'GB00NOPERSON', null, daterange('2024-01-01', null)),
      ('{a}', null, null, daterange('2024-01-01', null)),
      ('{b}', 'GB00SAMEDAY1', null, daterange('2024-01-01', null)),     -- two accounts from one day
      ('{b}', 'GB00SAMEDAY2', null, daterange('2024-01-01', null)),
      ('{c}', 'GB00NOSTART', null, daterange(null, '2024-01-01')),
      ('{d}', 'GB00EMPTY', null, 'empty') returning id""").stdout.split()
    r = run(os.path.join(CORE, 'migrate.sh'), '-d', old_core, check=False)
    assert r.returncode != 0
    assert all(i in r.stderr for i in bad) and 'before this migration' in r.stderr, r.stderr
    # Nothing of 0036 was applied: the migration runs in one transaction.
    assert sql(old_core, "select count(*) from core_schema_migration where version like '0036%'").stdout.strip() == '0'
