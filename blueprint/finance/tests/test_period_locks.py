"""FIN-008 period status and hard period locks.

Loads the shared core, blueprint/finance/schema.sql and the Finance seed, adds two finance controllers and one person
without the role, then closes and reopens periods through fin_close_period / fin_reopen_period as those people
(core_app with token claims, as an application server calls it). Needs PGHOST like the other Finance tests.
"""
import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIN = ROOT / 'blueprint' / 'finance'
CORE = ROOT / 'blueprint' / 'core'
CO = '5eed0000-0000-4000-8000-000000000001'
UK = '5eed0000-0000-4000-8000-0000000000a2'
CC100 = '5eed0000-0000-4000-8000-0000000000c0'   # a DEMO-US cost center
USORG = '5eed0000-0000-4000-8000-0000000000b1'   # DEMO-US's own org unit
PEOPLE = {name: (str(uuid.uuid4()), str(uuid.uuid4())) for name in ('alice', 'bob', 'carol', 'dave', 'erin')}  # person id, auth uid


class DB:
    def __init__(self, name):
        self.name = name

    def run(self, q, check=True):
        return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', q],
                              capture_output=True, text=True, check=check)

    def val(self, q):
        return self.run(q).stdout.strip()

    def as_person(self, who, q, agent=None, check=True):
        claims = {'sub': PEOPLE[who][1], **({'via_agent': agent} if agent else {})}
        script = f"begin; set local role core_app; set local request.jwt.claims = '{json.dumps(claims)}'; {q}; commit;"
        return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', script],
                              capture_output=True, text=True, check=check)

    def period(self, n):
        return self.val(f"select id from fiscal_period where company_id = '{CO}' and year = 2026 and period = {n}")


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_periods_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(CORE / 'migrate.sh'), '-d', name], check=True, capture_output=True)
        for f in (FIN / 'schema.sql', FIN / 'seed' / 'seed.sql'):
            subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(f)], check=True, capture_output=True)
        d = DB(name)
        d.run(f"insert into org_unit (id, org_type, code, name, company_id) values ('{USORG}', 'company', 'DEMO-US', 'Demo Services Inc', '{CO}')")
        for i, (who, (pid, uid)) in enumerate(PEOPLE.items()):
            scope = {'carol': None, 'dave': f"'org', '{USORG}'", 'erin': f"'org_subtree', '{CC100}'"}.get(who, "'all', null")
            role = '' if scope is None else f"""
              insert into role_assignment (position_id, role_code, scope, org_unit_id) values ('{pid}', 'finance_controller', {scope});"""
            d.run(f"""
              insert into person (id, public_id, preferred_name, legal_name, auth_user_id)
                values ('{pid}', 'P-FIN-{i}', '{who}', '{{"given":"{who}"}}', '{uid}');
              insert into employment (id, person_id, worker_number, worker_type, status) values ('{pid}', '{pid}', 'W-FIN-{i}', 'employee', 'active');
              insert into position (id, public_id, status) values ('{pid}', 'POS-FIN-{i}', 'filled');
              with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                         values ('worker.hired', 'employment', '{pid}', 'fin_test') returning id)
              insert into assignment (employment_id, position_id, valid_during, event_id)
                select '{pid}', '{pid}', daterange(current_date - 1, null), id from e;
              {role}""")
        d.run(f"""
          insert into company (id, code, name, base_currency, country) values ('{UK}', 'DEMO-UK', 'Demo Services Ltd', 'USD', 'GB');
          insert into fiscal_year (id, company_id, code, starts_on, ends_on) values ('{UK}', '{UK}', 'FY2026', '2026-01-01', '2026-12-31');
          insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on, status)
            values ('{UK}', '{UK}', 2026, 12, '2026-12-01', '2026-12-31', 'open');""")
        yield d
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def post(db, period, source, day='2026-12-05'):
    """A balanced two-line journal posted by the owner (the posting engine), returning the psql result."""
    jid = str(uuid.uuid4())
    acct = lambda code: f"(select id from ledger_account where code = '{code}')"
    return db.run(f"""begin;
      insert into journal (id, company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type)
        values ('{jid}', '{CO}', '{period}', '{source}', '{day}', 'system');
      insert into journal_line (journal_id, ledger_account_id, debit, credit, currency, base_amount) values
        ('{jid}', {acct('6400')}, 10, 0, 'USD', 10), ('{jid}', {acct('2000')}, 0, 10, 'USD', -10);
      commit;""", check=False)


def test_posting_to_a_closed_period_names_the_period_and_company(db):
    r = post(db, db.period(11), 'manual', day='2026-11-05')   # the seed closed January to November
    assert r.returncode != 0
    assert 'fiscal period 2026-11 of company DEMO-US is closed' in r.stderr


def test_closing_ap_blocks_supplier_invoices_but_not_general_journals(db):
    dec = db.period(12)
    db.as_person('alice', f"select fin_close_period('{dec}', 'ap')")
    r = post(db, dec, 'supplier_invoice')
    assert r.returncode != 0 and 'fiscal period 2026-12 of company DEMO-US is closed for AP' in r.stderr
    assert post(db, dec, 'manual').returncode == 0
    db.as_person('alice', f"select fin_reopen_period('{dec}', 'ap', 'Late supplier invoice for December')")
    assert post(db, dec, 'supplier_invoice').returncode == 0


def test_reopen_needs_a_reason_and_a_second_person_when_configured(db):
    nov = db.period(11)
    db.run(f"insert into period_control_setting (company_id, reopen_needs_second_person) values ('{CO}', true)")
    try:
        db.as_person('alice', f"select fin_reopen_period('{nov}', 'gl', 'Audit adjustment')")   # seed closed it as the owner
        db.as_person('alice', f"select fin_close_period('{nov}')")
        r = db.as_person('bob', f"select fin_reopen_period('{nov}')", check=False)
        assert r.returncode != 0 and 'needs a reason' in r.stderr
        r = db.as_person('alice', f"select fin_reopen_period('{nov}', 'gl', 'Audit adjustment')", check=False)
        assert r.returncode != 0 and 'a second person must reopen it' in r.stderr
        ev = db.as_person('bob', f"select fin_reopen_period('{nov}', 'gl', 'Audit adjustment, approved by the CFO')").stdout.strip()
        row = db.val(f"select actor_person_id || '|' || event_type || '|' || rationale from event_log where id = {ev}")
        assert row == f"{PEOPLE['bob'][0]}|fiscal_period.reopened|Audit adjustment, approved by the CFO"
    finally:
        db.run(f"delete from period_control_setting where company_id = '{CO}'")


def test_agents_people_without_the_role_and_direct_writes_are_refused(db):
    dec = db.period(12)
    r = db.as_person('alice', f"select fin_close_period('{dec}')", agent='close-assistant', check=False)
    assert r.returncode != 0 and 'an agent cannot' in r.stderr
    r = db.as_person('carol', f"select fin_close_period('{dec}')", check=False)
    assert r.returncode != 0 and 'finance_controller' in r.stderr
    r = db.as_person('alice', f"update fiscal_period set status = 'closed' where id = '{dec}'", check=False)
    assert r.returncode != 0
    assert db.val(f"select status from fiscal_period where id = '{dec}'") == 'open'


def test_a_controller_scoped_to_one_company_cannot_touch_another(db):
    us = db.period(12)
    uk = db.val(f"select id from fiscal_period where company_id = '{UK}' and period = 12")
    r = db.as_person('dave', f"select fin_close_period('{uk}', 'ar')", check=False)
    assert r.returncode != 0 and 'finance_controller role for company DEMO-UK' in r.stderr
    r = db.as_person('erin', f"select fin_close_period('{us}', 'ar')", check=False)   # one cost center is not the company
    assert r.returncode != 0 and 'finance_controller role for company DEMO-US' in r.stderr
    db.as_person('dave', f"select fin_close_period('{us}', 'ar')")
    db.as_person('alice', f"select fin_close_period('{uk}', 'ar')")              # scope all reaches both
    r = db.as_person('dave', f"select fin_reopen_period('{us}', 'ar', '{'x' * 501}')", check=False)
    assert r.returncode != 0 and 'keep it to 500' in r.stderr
    db.as_person('dave', f"select fin_reopen_period('{us}', 'ar', '  Customer credit note was late  ')")
    assert db.val(f"select reason from fiscal_period_status_change where fiscal_period_id = '{us}' and ledger = 'ar' order by id desc limit 1") \
        == 'Customer credit note was late'


def test_status_history_shows_every_change_with_actor_and_time(db):
    hist = db.val("""select count(*) || '|' || count(*) filter (where recorded_at is null)
                     from v_fiscal_period_status_history where company = 'DEMO-US'""")
    total, untimed = map(int, hist.split('|'))
    assert total >= 12 + 4 and untimed == 0              # 12 created by the seed, then the changes above
    rows = db.val(f"""select string_agg(ledger || ':' || coalesce(from_status, '-') || '>' || to_status, ',' order by id)
                      from v_fiscal_period_status_history where changed_by = '{PEOPLE['alice'][0]}'""")
    assert rows.startswith('ap:->closed,ap:closed>open')
    assert db.val("select count(*) from v_fiscal_period_status_history where changed_by is not null and event_id is null") == '0'
    assert db.run("delete from fiscal_period_status_change", check=False).returncode != 0
