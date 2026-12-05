"""FIN-005 foundation: fiscal calendar, chart of accounts, dimensions and party in the shared core.

Loads the shared core, blueprint/finance/schema.sql and blueprint/finance/seed/seed.sql into an empty Postgres and checks
the seed and the constraints. Needs PGHOST like test_finance_controls.py; the crosswalk tests need no database.
"""
import csv
import os
import re
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIN = ROOT / 'blueprint' / 'finance'
CORE = ROOT / 'blueprint' / 'core'
FOUNDATION = ['ledger_target_setting', 'fiscal_year', 'fiscal_period', 'currency_rate', 'ledger_account',
              'dimension_type', 'dimension_value', 'dimension_rule', 'party']
CO = '5eed0000-0000-4000-8000-000000000001'
FY = '5eed0000-0000-4000-8000-0000000000f1'


def psql(db, q, check=True):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', q],
                          capture_output=True, text=True, check=check)


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_foundation_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(CORE / 'migrate.sh'), '-d', name], check=True, capture_output=True)
        for f in (FIN / 'schema.sql', FIN / 'seed' / 'seed.sql'):
            subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(f)], check=True, capture_output=True)
        yield name
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def val(db, q):
    return psql(db, q).stdout.strip()


def fails(db, q):
    return psql(db, q, check=False).returncode != 0


def test_seed_has_one_company_a_chart_and_twelve_periods(db):
    assert val(db, "select count(*) from company where code = 'DEMO-US'") == '1'
    assert val(db, f"select count(*) from fiscal_period where company_id = '{CO}'") == '12'
    assert val(db, "select count(*) from ledger_account where is_posting") == '19'   # FIN-020 added VAT output and input; FIN-013 pension payable and three labour cost accounts; PSA-008 contract assets and liabilities
    assert val(db, "select count(*) from ledger_account where account_type is null") == '0'


def test_overlapping_periods_are_refused(db):
    assert fails(db, f"""insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on)
                         values ('{CO}', '{FY}', 2026, 1, '2026-12-15', '2026-12-20')""")


def test_overlapping_years_are_refused(db):
    assert fails(db, f"insert into fiscal_year (company_id, code, starts_on, ends_on) values ('{CO}', 'FY26B', '2026-06-01', '2027-05-31')")


def test_period_outside_its_year_is_refused(db):
    year2 = val(db, f"insert into fiscal_year (company_id, code, starts_on, ends_on) values ('{CO}', 'FY2027', '2027-01-01', '2027-12-31') returning id")
    assert fails(db, f"""insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on)
                         values ('{CO}', '{year2}', 2027, 1, '2026-12-31', '2027-01-30')""")


def test_account_without_a_type_is_refused(db):
    assert fails(db, "insert into ledger_account (code, name, valid_from) values ('9999', 'No type', '2026-01-01')")
    assert fails(db, "insert into ledger_account (code, name, account_type, valid_from) values ('9998', 'Bad type', 'income', '2026-01-01')")


def test_summary_account_cannot_be_posted_to(db):
    acct = lambda code: val(db, f"select id from ledger_account where code = '{code}'")
    period = val(db, f"select id from fiscal_period where company_id = '{CO}' and period = 12")
    assert fails(db, f"""begin;
      insert into journal (id, company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type)
        values ('5eed0000-0000-4000-8000-00000000aa01', '{CO}', '{period}', 'manual', '2026-12-01', 'human');
      insert into journal_line (journal_id, ledger_account_id, debit, credit, currency, base_amount) values
        ('5eed0000-0000-4000-8000-00000000aa01', '{acct('6000S')}', 10, 0, 'USD', 10),
        ('5eed0000-0000-4000-8000-00000000aa01', '{acct('1100')}', 0, 10, 'USD', -10);
      commit;""")


def test_dimension_value_must_point_at_the_core_object_its_type_names(db):
    party = '5eed0000-0000-4000-8000-0000000000e1'
    assert fails(db, "insert into dimension_value (dimension_type, code, name) values ('cost_center', 'CC999', 'No org unit')")
    assert fails(db, f"insert into dimension_value (dimension_type, code, name, party_id) values ('cost_center', 'CC998', 'Wrong object', '{party}')")
    assert val(db, "select count(*) from dimension_value v join org_unit o on o.id = v.org_unit_id where v.dimension_type = 'cost_center'") == '3'


def test_party_is_one_core_table(db):
    assert val(db, "select string_agg(table_schema, ',') from information_schema.tables where table_name = 'party'") == 'public'
    assert fails(db, "insert into party (party_number, name, roles) values ('W-1', 'Worker without a person', '{worker}')")
    assert fails(db, "insert into party (party_number, name, roles) values ('X-1', 'Bad role', '{vendor}')")


def test_foundation_tables_and_columns_have_comments(db):
    names = ','.join(f"'{t}'" for t in FOUNDATION)
    missing = val(db, f"""select string_agg(c.relname || coalesce('.' || a.attname, ''), ', ')
      from pg_class c left join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
                                                and col_description(c.oid, a.attnum) is null
      where c.relkind = 'r' and c.relname in ({names}) and (obj_description(c.oid, 'pg_class') is null or a.attname is not null)""")
    assert missing == ''


def schema_columns():
    """Foundation columns as written in schema.sql and the core party migration (no database needed)."""
    text = (FIN / 'schema.sql').read_text() + (CORE / 'migrations' / '0016_party.sql').read_text()
    return set(re.findall(r"comment on column (\w+)\.(\w+) is", text))


def test_crosswalk_covers_every_foundation_column_and_cites_real_kb_columns():
    rows = list(csv.DictReader(open(FIN / 'crosswalk.csv')))
    have = {(r['table'], r['column']) for r in rows}
    want = {c for c in schema_columns() if c[0] in FOUNDATION}
    assert want - have == set()
    assert {t for t, c in have if c == '*'} == set(FOUNDATION)
    kb = {(r['table_id'], r['column']) for r in csv.DictReader(open(ROOT / 'kb/snapshot/finance/data_model/columns.csv'))}
    kb_tables = {t for t, _ in kb}
    for r in rows:
        if r['workday_kb_table']:
            assert r['workday_kb_table'] in kb_tables, r
        if r['workday_kb_column']:
            assert (r['workday_kb_table'], r['workday_kb_column']) in kb, r
        elif r['column'] != '*':
            assert r['note'], r  # a column with no Workday source says why


def test_core_app_cannot_write_party_created_at(db):
    """created_at is server-set evidence (SEC-028): no insert or update grant on it, and no delete at all."""
    assert val(db, "select has_column_privilege('core_app', 'party', 'created_at', 'INSERT')") == 'f'
    assert val(db, "select has_column_privilege('core_app', 'party', 'created_at', 'UPDATE')") == 'f'
    assert val(db, "select has_column_privilege('core_app', 'party', 'name', 'UPDATE')") == 't'
    assert val(db, "select has_table_privilege('core_app', 'party', 'DELETE')") == 'f'
