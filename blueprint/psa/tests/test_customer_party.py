"""PSA-020: every PSA customer is one core party, and PSA and Finance join on the party id.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_customer_party.py -q
Skipped when no Postgres server answers.
"""
import os
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_party_test_{os.getpid()}'


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True)


@pytest.fixture(scope='module')
def q():
    sh('dropdb', '--if-exists', DB)
    sh('createdb', DB)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            sh('bash', os.path.join(ROOT, 'blueprint', script), '-d', DB)
        sh('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', os.path.join(ROOT, 'blueprint', 'finance', 'schema.sql'))
        yield lambda sql: sh('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB,
                             '-c', 'set search_path = psa, public', '-c', sql).stdout.strip()
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def test_every_customer_maps_to_exactly_one_customer_party(q):
    assert q("select count(*) from customer where party_id is null") == '0'
    assert q("select count(*) = count(distinct party_id) from customer") == 't'
    assert q("select count(*) from customer c join party p on p.id = c.party_id "
             "where 'customer' = any(p.roles) and p.name = c.name and p.status = c.status") == q("select count(*) from customer")
    assert q("select count(*) from customer") == '6'


def test_a_project_and_a_finance_invoice_join_on_the_party_id(q):
    q("insert into document (doc_type, company_id, party_id, number, doc_date, currency, total, created_by_type) "
      "select 'customer_invoice', p.company_id, c.party_id, 'INV-0001', date '2026-11-30', 'GBP', 1000, 'human' "
      "from project p join customer c on c.id = p.customer_id where p.code = 'PRJ-001'")
    got = q("select p.code || ' ' || d.number from project p join customer c on c.id = p.customer_id "
            "join document d on d.party_id = c.party_id and d.doc_type = 'customer_invoice' order by 1")
    # Northwind's four projects all reach the invoice through the one party, and no other project does.
    assert got.split('\n') == ['PRJ-001 INV-0001', 'PRJ-002 INV-0001', 'PRJ-003 INV-0001', 'PRJ-004 INV-0001']


def test_party_fields_follow_psa_edits_and_a_new_customer_gets_its_party(q):
    q("update customer set name = 'Northwind Retail Group', payment_terms_days = 45 where name = 'Northwind Retail'")
    assert q("select p.name || ' ' || p.payment_terms_days from customer c join party p on p.id = c.party_id "
             "where c.name = 'Northwind Retail Group'") == 'Northwind Retail Group 45'
    q("insert into customer (name, status) values ('Orchid Foods', 'prospect')")
    assert q("select p.roles::text || ' ' || p.status || ' ' || left(p.party_number, 3) from customer c join party p on p.id = c.party_id "
             "where c.name = 'Orchid Foods'") == '{customer} prospect C-P'
    # An existing Finance party (a supplier) can become a PSA customer: it keeps its values and roles and gains
    # customer; the customer takes the party's values, and a blocked party stays blocked.
    pid = q("insert into party (party_number, name, roles, status, tax_id, payment_terms_days) "
            "values ('S-000900', 'Heron Print Ltd', '{supplier}', 'blocked', 'GB123', 60) returning id").split('\n')[0]
    q(f"insert into customer (name, party_id, payment_terms_days) values ('Heron Print', '{pid}', 30)")
    assert q(f"select roles::text || ' ' || status || ' ' || tax_id || ' ' || payment_terms_days || ' ' || name from party where id = '{pid}'") \
        == '{supplier,customer} blocked GB123 60 Heron Print Ltd'
    assert q(f"select name || ' ' || status || ' ' || payment_terms_days from customer where party_id = '{pid}'") == 'Heron Print Ltd inactive 60'
    q(f"update customer set status = 'active', notes = 'x' where party_id = '{pid}'")
    assert q(f"select status from party where id = '{pid}'") == 'blocked'


def test_a_finance_edit_is_not_undone_and_the_party_cannot_be_swapped(q):
    pid = q("select party_id from customer where name = 'Bluefin Insurance'")
    q(f"update party set payment_terms_days = 60 where id = '{pid}'")
    q("update customer set category = 'insurance', name = 'Bluefin Insurance plc' where name = 'Bluefin Insurance'")
    assert q(f"select name || ' ' || payment_terms_days from party where id = '{pid}'") == 'Bluefin Insurance plc 60'
    for new in ('null', "(select id from party where party_number = 'S-000900')"):
        r = subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', 'set search_path = psa, public',
                            '-c', f"update customer set party_id = {new} where party_id = '{pid}'"], capture_output=True, text=True)
        assert r.returncode != 0 and 'cannot change' in r.stderr, r.stderr
    # The writer cannot be pointed at a party its customer does not name.
    r = subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', 'set search_path = psa, public', '-c',
                        "select customer_party_write('update', row(c.id, c.name, c.status, c.category, c.default_currency, c.payment_terms_days, "
                        "c.billing_email, c.billing_address, c.tax_id, c.notes, c.attributes, c.created_at, c.updated_at, "
                        "(select id from party where party_number = 'S-000900'))::customer, '{name}') from customer c limit 1"],
                       capture_output=True, text=True)
    assert r.returncode != 0 and 'does not name party' in r.stderr, r.stderr


def test_seeding_again_adds_no_parties(q):
    before = q("select count(*) from party")
    sh('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', os.path.join(ROOT, 'blueprint', 'psa', 'seed', 'seed.sql'))
    assert q("select count(*) from party") == before
