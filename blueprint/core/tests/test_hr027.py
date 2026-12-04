"""HR-027 (migration 0015 and blueprint/hr/schema.sql): preferred given and family names with a legal-name fallback,
fixed home_address keys, and fixed pay frequency codes. Needs Postgres (PGHOST); skipped otherwise."""
import json, os, re, uuid
import pytest
from test_core import DB, CORE, ROOT, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
P = "00000000-0000-0000-0027-000000000001"


@pytest.fixture(scope='module')
def db():
    name = f'core_hr027_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        d = DB(name)
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        d.sql(f"insert into person (id, public_id, preferred_name, legal_name) values "
              f"('{P}', 'P-HR027', 'Liam Brown', '{{\"given\": \"William\", \"family\": \"Brown\"}}')")
        yield d
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def test_preferred_names_fall_back_to_legal_names(db):
    names = lambda: db.val(f"select person_given_name(p) || '|' || person_family_name(p) from person p where id = '{P}'")
    assert names() == 'William|Brown'
    db.sql(f"update person set preferred_given_name = 'Liam' where id = '{P}'")
    assert names() == 'Liam|Brown'
    db.sql(f"update person set preferred_given_name = '  ' where id = '{P}'")   # blank counts as not set
    assert names() == 'William|Brown'


def test_home_address_takes_only_the_fixed_keys(db):
    ok = {'line1': '1 Example Street', 'line2': 'Flat 2', 'city': 'Exampleton', 'region': 'Exampleshire',
          'postcode': 'ZZ1 1ZZ', 'country': 'GB'}
    db.sql(f"insert into person_contact (person_id, home_address) values ('{P}', '{json.dumps(ok)}')")
    assert db.val(f"select home_address->>'postcode' from person_contact where person_id = '{P}'") == 'ZZ1 1ZZ'
    for bad in ({**ok, 'zip': '12345'}, {**ok, 'country': 'GBR'}, {**ok, 'country': 'gb'}, {**ok, 'line1': ['a']}, ['line1']):
        err = db.error(f"update person_contact set home_address = '{json.dumps(bad)}' where person_id = '{P}'")
        assert 'home_address_fixed_keys' in err
    db.sql(f"update person_contact set home_address = null where person_id = '{P}'")       # unknown address is allowed
    assert db.val('select array_to_string(home_address_keys(), \',\')') == 'line1,line2,line3,line4,city,region,postcode,country'



def test_home_address_check_works_with_an_empty_search_path(db):
    """pg_dump restores with search_path = ''. The check must not depend on it, or a restore drops every row."""
    s = db.val('select current_schema()')
    db.sql(f"begin; set local search_path = ''; "
           f"update \"{s}\".person_contact set home_address = '{{\"line1\": \"1 Example Street\", \"country\": \"GB\"}}' "
           f"where person_id = '{P}'; commit;")
    assert db.val(f"select home_address->>'country' from person_contact where person_id = '{P}'") == 'GB'
    # the inline list in home_address_ok must match home_address_keys()
    full = {k: 'x' for k in db.val("select array_to_string(home_address_keys(), ',')").split(',')}
    full['country'] = 'GB'
    db.sql(f"update person_contact set home_address = '{json.dumps(full)}' where person_id = '{P}'")

def test_pay_frequency_is_a_fixed_code_list(db):
    # compensation is a core table since HR-002 (migration 0026); blueprint/hr/schema.sql no longer defines it.
    assert 'create table compensation' not in open(os.path.join(ROOT, 'blueprint', 'hr', 'schema.sql')).read()
    db.sql("insert into event_log (id, event_type, subject_type, actor_service) overriding system value "
           "values (27, 'test', 'employment', 'seed')")
    # compensation.currency must be a known currency since HR-012 (migration 0058).
    db.sql("insert into currency (code, name, minor_units) values ('GBP', 'Pound sterling', 2) on conflict do nothing")
    db.sql(f"insert into employment (id, person_id, worker_number, worker_type, status, hire_date) values "
           f"('00000000-0000-0000-0027-000000000002', '{P}', 'E27001', 'employee', 'active', date '2026-01-01')")
    # One version per month, since two current base pay versions of one employment may not overlap (HR-002).
    ins = lambda f, m: (f"insert into compensation (employment_id, component, amount, currency, frequency, valid_during, event_id) "
                        f"values ('00000000-0000-0000-0027-000000000002', 'base', 1000, 'GBP', '{f}', "
                        f"daterange((date '2026-01-01' + interval '{m} month')::date, (date '2026-01-01' + interval '{m + 1} month')::date), 27)")
    for m, f in enumerate(('annual', 'semiannual', 'quarterly', 'monthly', 'semimonthly', 'biweekly', 'weekly', 'daily', 'hourly')):
        db.sql(ins(f, m))
    for f in ('Monthly', 'fortnightly', '4-weekly', ''):
        assert 'check' in db.error(ins(f, 20)).lower()
