"""FIN-029 cash position per bank account (KG-07) and FIN-031 default approvers (KG-05).

The bank balance tests load the shared core, blueprint/finance/schema.sql and the seed into an empty Postgres (needs
PGHOST like the other Finance tests). The approval default tests need no database.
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
KB = ROOT / 'kb' / 'snapshot' / 'finance'
CO = '5eed0000-0000-4000-8000-000000000001'


def psql(db, q, check=True):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', q],
                          capture_output=True, text=True, check=check)


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_cash_{uuid.uuid4().hex[:10]}'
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


def balance(db, bank, as_of):
    return val(db, f"""select statement_balance::numeric(20,2) || ' ' || book_balance::numeric(20,2) || ' ' || difference::numeric(20,2) || ' ' || unmatched_lines
                       from fin_bank_balance('{as_of}') where bank_account_id = '{bank}'""")


def post(db, day, debit_code, credit_code, amount):
    jid = str(uuid.uuid4())
    psql(db, f"""begin;
      insert into journal (id, company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type)
        select '{jid}', '{CO}', id, 'manual', '{day}', 'human' from fiscal_period where company_id = '{CO}' and '{day}' between starts_on and ends_on;
      insert into journal_line (journal_id, ledger_account_id, debit, credit, currency, base_amount)
        select '{jid}'::uuid, id, {amount}, 0, 'USD', {amount} from ledger_account where code = '{debit_code}'
        union all
        select '{jid}'::uuid, id, 0, {amount}, 'USD', -{amount} from ledger_account where code = '{credit_code}';
      commit;""")


def test_cash_position_reconciles_statement_lines_to_the_cash_account(db):
    month = val(db, f"select min(starts_on) from fiscal_period where company_id = '{CO}' and status in ('open', 'closing')")
    bank = str(uuid.uuid4())
    psql(db, f"""insert into bank_account (id, company_id, name, currency, ledger_account_id)
                 select '{bank}', '{CO}', 'Operating', 'USD', id from ledger_account where code = '1100'""")
    # Opening balance as the first statement line, a receipt, and a payment not yet in the books.
    psql(db, f"""insert into bank_statement_line (bank_account_id, booked_on, amount, reference) values
                 ('{bank}', date '{month}', 1000, 'opening balance'),
                 ('{bank}', date '{month}' + 2, 250, 'customer receipt'),
                 ('{bank}', date '{month}' + 5, -400, 'supplier payment')""")
    post(db, month, '1100', '4000', 1000)
    post(db, month, '1100', '1200', 250)
    # Day 3: both receipts are in the statement and the books; the payment is still to come.
    day = lambda n: val(db, f"select (date '{month}' + {n})::text")
    assert balance(db, bank, day(3)) == '1250.00 1250.00 0.00 2'
    # Day 6: the bank shows the payment, the books don't, so the difference is the payment.
    assert balance(db, bank, day(6)) == '850.00 1250.00 -400.00 3'
    # The view is the same function for today.
    assert val(db, f"select count(*) from v_bank_account_balance where bank_account_id = '{bank}'") == '1'


def test_bank_account_with_no_lines_shows_zero_not_missing(db):
    bank = str(uuid.uuid4())
    psql(db, f"insert into bank_account (id, company_id, name, currency) values ('{bank}', '{CO}', 'Empty', 'USD')")
    assert balance(db, bank, '2026-12-31') == '0.00 0.00 0.00 0'


# ---------------------------------------------------------------- FIN-031 default approvers
def rules():
    with open(FIN / 'approval_defaults.csv', newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def undocumented():
    with open(KB / 'security' / 'bp_security.csv', newline='', encoding='utf-8') as f:
        return [r['bp_id'] for r in csv.DictReader(f)
                if not [g for g in (x.strip() for x in r['approving_groups'].split('|')) if g and g != 'none documented']]


def first(bp):
    return next(r for r in rules() if re.search(r['bp_id_pattern'], bp))


def test_every_undocumented_process_gets_one_default_role_that_exists():
    schema = (FIN / 'schema.sql').read_text(encoding='utf-8') + ''.join(p.read_text(encoding='utf-8') for p in (CORE / 'migrations').glob('*.sql'))
    roles = set(re.findall(r"\('(\w+)',\s*'(?:core|hr|psa|finance)'", schema))
    assert undocumented()
    for bp in undocumented():
        r = first(bp)
        assert r['approving_role'] in roles, (bp, r)
        assert 'not Workday' in r['basis'] or 'Workday documents no approver' in r['basis']


def test_payment_stop_void_goes_to_the_controller():
    assert first('payment_stop_void')['rule_id'] == 'AD-01' and first('payment_stop_void')['approving_role'] == 'finance_controller'


def test_last_rule_catches_everything():
    assert rules()[-1]['bp_id_pattern'] == '.*'
