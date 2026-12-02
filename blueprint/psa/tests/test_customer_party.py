"""PSA-020 and PSA-021: every PSA customer is one core party. PSA keys point at core party, psa.customer is gone,
the PSA-only account fields are in customer_account, and PSA and Finance join on the party id.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_customer_party.py -q
Skipped when no Postgres server answers.
"""
import os
import shutil
import subprocess
import tempfile

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
PSA = os.path.join(ROOT, 'blueprint', 'psa')
DB = f'psa_party_test_{os.getpid()}'
KEYS = [('customer_contract', 'customer_id'), ('customer_contract', 'bill_to_customer_id'), ('opportunity', 'customer_id'),
        ('project', 'customer_id'), ('invoice', 'customer_id')]


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True)


def query(db):
    return lambda sql: sh('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db,
                          '-c', 'set search_path = psa, public', '-c', sql).stdout.strip()


@pytest.fixture(scope='module')
def q():
    sh('dropdb', '--if-exists', DB)
    sh('createdb', DB)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            sh('bash', os.path.join(ROOT, 'blueprint', script), '-d', DB)
        sh('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', os.path.join(ROOT, 'blueprint', 'finance', 'schema.sql'))
        yield query(DB)
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def test_no_psa_key_points_at_psa_customer_and_the_table_is_gone(q):
    assert q("select to_regclass('psa.customer') is null") == 't'
    assert q("select count(*) from pg_constraint k join pg_class c on c.oid = k.confrelid "
             "where k.contype = 'f' and c.relname = 'customer'") == '0'
    for t, c in KEYS:
        assert q(f"select k.confrelid::regclass::text from pg_constraint k join pg_attribute a "
                 f"on a.attrelid = k.conrelid and a.attnum = k.conkey[1] "
                 f"where k.conrelid = 'psa.{t}'::regclass and k.contype = 'f' and a.attname = '{c}'") == 'party', (t, c)


def test_every_seeded_customer_is_a_customer_party_with_an_account(q):
    assert q("select count(*) from v_customer") == '6'
    assert q("select count(*) from v_customer where category is null or billing_email is null") == '0'
    assert q("select count(*) from customer_account a join party p on p.id = a.party_id where 'customer' = any(p.roles)") == '6'
    for t, c in KEYS:
        assert q(f"select count(*) from {t} x left join party p on p.id = x.{c} where x.{c} is not null "
                 f"and (p.id is null or not 'customer' = any(p.roles))") == '0', (t, c)


def test_a_project_and_a_finance_invoice_join_on_the_party_id(q):
    q("insert into document (doc_type, company_id, party_id, number, doc_date, currency, total, created_by_type) "
      "select 'customer_invoice', p.company_id, p.customer_id, 'INV-0001', date '2026-11-30', 'GBP', 1000, 'human' "
      "from project p where p.code = 'PRJ-001'")
    got = q("select p.code || ' ' || d.number from project p "
            "join document d on d.party_id = p.customer_id and d.doc_type = 'customer_invoice' order by 1")
    # Northwind's four projects all reach the invoice through the one party, and no other project does.
    assert got.split('\n') == ['PRJ-001 INV-0001', 'PRJ-002 INV-0001', 'PRJ-003 INV-0001', 'PRJ-004 INV-0001']


def test_seeding_again_adds_no_parties_or_accounts(q):
    before = q("select (select count(*) from party) || ' ' || (select count(*) from customer_account)")
    sh('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', os.path.join(PSA, 'seed', 'seed.sql'))
    assert q("select (select count(*) from party) || ' ' || (select count(*) from customer_account)") == before


def test_migration_0008_carries_a_database_seeded_before_it_with_no_orphans():
    """Migrate to 0007, load the seed as it was then (customers in psa.customer), then apply 0008."""
    db = DB + '_upgrade'
    sh('dropdb', '--if-exists', db)
    sh('createdb', db)
    tmp = tempfile.mkdtemp()
    try:
        q = query(db)
        sh('bash', os.path.join(ROOT, 'blueprint', 'core', 'migrate.sh'), '-d', db)
        os.mkdir(os.path.join(tmp, 'migrations'))
        shutil.copy(os.path.join(PSA, 'migrate.sh'), tmp)
        for f in sorted(os.listdir(os.path.join(PSA, 'migrations'))):
            if f[:4].isdigit() and f[:4] < '0008':
                shutil.copy(os.path.join(PSA, 'migrations', f), os.path.join(tmp, 'migrations'))
        sh('bash', os.path.join(tmp, 'migrate.sh'), '-d', db)
        sh('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', os.path.join(PSA, 'tests', 'fixtures', 'seed_before_0008.sql'))
        # A contract billed to another customer and an opportunity, so every re-pointed key holds a value.
        q("update customer_contract set bill_to_customer_id = (select id from customer where name = 'Kestrel Energy') "
          "where contract_number = (select min(contract_number) from customer_contract)")
        # A note and an embedding on a customer name it by (entity_type, entity_id).
        q("insert into note (entity_type, entity_id, body) select 'customer', id, 'Prefers fixed-fee' from customer where name = 'Atlas Logistics'")
        q("insert into ai_embedding (entity_type, entity_id, field, chunk_no, model, content, embedding) "
          "select 'customer', id, 'notes', 0, 'test', 'Prefers fixed-fee', '{0.1}' from customer where name = 'Atlas Logistics'")
        atlas = q("select party_id from customer where name = 'Atlas Logistics'")
        before = q("select c.party_id || ' ' || c.category || ' ' || c.billing_email from customer c order by 1")
        projects = q("select p.code || ' ' || c.party_id from project p join customer c on c.id = p.customer_id order by 1")
        billed = q("select x.contract_number || ' ' || c.party_id from customer_contract x join customer c on c.id = x.bill_to_customer_id")
        n = {t: q(f"select count(*) from {t}") for t in ('project', 'customer_contract', 'party')}
        sh('bash', os.path.join(PSA, 'migrate.sh'), '-d', db)
        assert q("select to_regclass('psa.customer') is null") == 't'
        assert q("select a.party_id || ' ' || a.category || ' ' || a.billing_email from customer_account a order by 1") == before
        assert q("select p.code || ' ' || p.customer_id from project p where p.customer_id is not null order by 1") == projects
        assert q("select contract_number || ' ' || bill_to_customer_id from customer_contract where bill_to_customer_id is not null") == billed
        assert {t: q(f"select count(*) from {t}") for t in n} == n
        for t, c in KEYS:
            assert q(f"select count(*) from {t} x where x.{c} is not null and not exists (select 1 from party p where p.id = x.{c})") == '0'
        assert q("select string_agg(entity_id::text, ' ') from (select entity_id from note where entity_type = 'customer' "
                 "union all select entity_id from ai_embedding where entity_type = 'customer') x") == f'{atlas} {atlas}'
        # The current seed reruns on the upgraded database and adds no customers.
        out = sh('bash', os.path.join(PSA, 'seed.sh'), '-d', db).stdout
        assert 'customer 6\n' in out and 'customer_account 6\n' in out, out
        assert q("select count(*) from party where 'customer' = any(roles)") == '6'
    finally:
        subprocess.run(['dropdb', '--if-exists', db], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)


def test_customer_accounts_are_deny_by_default_like_party(q):
    # Row-level security is on and forced with no policy (SEC-005 adds them), so the application role reads nothing.
    assert q("select relrowsecurity and relforcerowsecurity from pg_class where oid = 'psa.customer_account'::regclass") == 't'
    assert q("set role core_app; select count(*) from psa.customer_account") == '0'
    assert q("set role core_app; select count(*) from psa.v_customer") == '0'


def test_a_customer_stays_listed_when_finance_takes_the_role_off(q):
    q("update party set roles = '{supplier}' where name = 'Kestrel Energy'")
    try:
        assert q("select has_customer_role::text || ' ' || category from v_customer where name = 'Kestrel Energy'") == 'false energy'
    finally:
        q("update party set roles = '{customer}' where name = 'Kestrel Energy'")
