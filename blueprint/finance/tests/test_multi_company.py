"""FIN-015: the multi-company design note's reserved columns exist, its catalog counts are true, and lines carry their company."""
import csv
import os
import re
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIN = ROOT / 'blueprint' / 'finance'
NOTE = (FIN / 'multi_company.md').read_text()
SCHEMA = (FIN / 'schema.sql').read_text()
TABLES = {r['table_id']: r for r in csv.DictReader(open(ROOT / 'kb' / 'snapshot' / 'finance' / 'data_model' / 'tables.csv'))}
CO = '5eed0000-0000-4000-8000-000000000001'


def test_reserved_columns_are_in_the_schema():
    journal = re.search(r'create table journal \((.*?)\);\n', SCHEMA, re.S).group(1)
    line = re.search(r'create table journal_line \((.*?)\);\n', SCHEMA, re.S).group(1)
    assert 'intercompany_group_id uuid' in journal and 'company_id uuid not null references company' in journal
    for col in ('company_id uuid references company', 'intercompany_company_id uuid references company',
                'currency char(3)', 'txn_amount numeric', 'base_amount numeric'):
        assert col in line, col


def test_catalog_counts_in_the_note_match_the_knowledge_base():
    rows = re.findall(r'^\| `([a-z_0-9]+)` \| (\d+) \| (stub|full) \|', NOTE, re.M)
    assert len(rows) >= 9
    for table, count, stub in rows:
        kb = TABLES[table]
        assert int(kb['column_count']) == int(count), table
        assert (kb['is_stub'] == 'True') == (stub == 'stub'), table


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_mc_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(ROOT / 'blueprint' / 'core' / 'migrate.sh'), '-d', name], check=True, capture_output=True)
        for f in (FIN / 'schema.sql', FIN / 'seed' / 'seed.sql'):
            subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(f)], check=True, capture_output=True)
        yield name
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def post(db, line_extra=''):
    jid = str(uuid.uuid4())
    acct = lambda code: f"(select id from ledger_account where code = '{code}')"
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', f"""begin;
      insert into journal (id, company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type)
        values ('{jid}', '{CO}', (select id from fiscal_period where company_id = '{CO}' and period = 12), 'manual', '2026-12-05', 'system');
      insert into journal_line (journal_id, ledger_account_id, debit, credit, currency, base_amount{line_extra and ', ' + line_extra.split('=')[0]})
        values ('{jid}', {acct('6400')}, 5, 0, 'USD', 5{line_extra and ', ' + line_extra.split('=')[1]}),
               ('{jid}', {acct('2000')}, 0, 5, 'USD', -5{line_extra and ', ' + line_extra.split('=')[1]});
      commit; select string_agg(distinct company_id::text, ',') from journal_line where journal_id = '{jid}';"""],
                          capture_output=True, text=True)


def test_every_line_carries_its_journals_company(db):
    r = post(db)
    assert r.returncode == 0 and r.stdout.strip() == CO
    other = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-d', db, '-c',
                            "insert into company (code, name, base_currency) values ('DEMO-OTHER', 'Other', 'USD') returning id"],
                           capture_output=True, text=True).stdout.strip().splitlines()[0]
    assert post(db, f"company_id='{other}'").returncode != 0
    assert post(db, f"intercompany_company_id='{CO}'").returncode != 0
    assert post(db, f"intercompany_company_id='{other}'").returncode == 0
