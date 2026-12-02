"""FIN-006 journal and posting engine, first slice: manual journals to trial balance.

Loads the shared core, blueprint/finance/schema.sql and the Finance seed, adds a finance accountant, an agent session
and a second company whose ledger target is Business Central, then posts through fin_post_journal as an application
server would (core_app with token claims). Needs PGHOST like the other Finance tests.
"""
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIN = ROOT / 'blueprint' / 'finance'
CORE = ROOT / 'blueprint' / 'core'
sys.path.insert(0, str(FIN / 'ledger_target'))
import ledger_target  # noqa: E402

CO = '5eed0000-0000-4000-8000-000000000001'
BCCO = '5eed0000-0000-4000-8000-0000000000b2'
PEOPLE = {name: (str(uuid.uuid4()), str(uuid.uuid4())) for name in ('ann', 'carl')}   # ann: finance_accountant; carl: no role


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

    def post(self, doc, who='ann', dry_run=False, agent=None, check=True):
        q = f"select fin_post_journal($j${json.dumps(doc)}$j$::jsonb, {str(dry_run).lower()})"
        r = self.as_person(who, q, agent=agent, check=check)
        return json.loads(r.stdout.strip()) if r.returncode == 0 else r

    def counts(self):
        return self.val("""select (select count(*) from journal) || '|' || (select count(*) from journal_line) || '|' ||
                                  (select count(*) from journal_export_outbox) || '|' || (select count(*) from event_log) || '|' ||
                                  (select count(*) from trial_balance)""")


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_post_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(CORE / 'migrate.sh'), '-d', name], check=True, capture_output=True)
        for f in (FIN / 'schema.sql', FIN / 'seed' / 'seed.sql'):
            subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(f)], check=True, capture_output=True)
        d = DB(name)
        for i, (who, (pid, uid)) in enumerate(PEOPLE.items()):
            role = '' if who == 'carl' else f"""
              insert into role_assignment (position_id, role_code, scope) values ('{pid}', 'finance_accountant', 'all');"""
            d.run(f"""
              insert into person (id, public_id, preferred_name, legal_name, auth_user_id)
                values ('{pid}', 'P-POST-{i}', '{who}', '{{"given":"{who}"}}', '{uid}');
              insert into employment (id, person_id, worker_number, worker_type, status) values ('{pid}', '{pid}', 'W-POST-{i}', 'employee', 'active');
              insert into position (id, public_id, status) values ('{pid}', 'POS-POST-{i}', 'filled');
              with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                         values ('worker.hired', 'employment', '{pid}', 'fin_test') returning id)
              insert into assignment (employment_id, position_id, valid_during, event_id)
                select '{pid}', '{pid}', daterange(current_date - 1, null), id from e;
              {role}""")
        d.run(f"""
          insert into company (id, code, name, base_currency, country) values ('{BCCO}', 'DEMO-BC', 'Demo BC Inc', 'USD', 'US');
          insert into fiscal_year (id, company_id, code, starts_on, ends_on) values ('{BCCO}', '{BCCO}', 'FY2026', '2026-01-01', '2026-12-31');
          insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on, status)
            values ('{BCCO}', '{BCCO}', 2026, 12, '2026-12-01', '2026-12-31', 'open');
          insert into ledger_target_setting (company_id, target, effective_from, changed_by)
            values ('{BCCO}', 'business_central', '2026-01-01', '{PEOPLE['ann'][0]}');
          insert into posting_rule (doc_type, match, debit_account_id, credit_account_id, valid_from)
            values ('manual', '{{"category": "software"}}', (select id from ledger_account where code = '6400'),
                    (select id from ledger_account where code = '2000'), '2020-01-01');""")
        yield d
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def journal(company='DEMO-US', day='2026-12-10', amounts=((6400, '250.00', '0.00'), (2000, '0.00', '250.00')), memo='Accrued software'):
    sid = str(uuid.uuid4())
    return {
        'contract_version': '1.0', 'idempotency_key': f'manual:{sid}:v1', 'supersedes': None,
        'header': {'company_code': company, 'accounting_date': day, 'journal_source': 'manual',
                   'source_document': {'kind': 'manual', 'id': sid, 'number': 'MJ-' + sid[:6]}, 'memo': memo,
                   'reverses_export_id': None},
        'lines': [{'line_no': i + 1, 'account': str(a), 'debit': dr, 'credit': cr, 'description': f'line {i + 1}',
                   'dimensions': {'cost_center': 'CC100'} if i == 0 else {}} for i, (a, dr, cr) in enumerate(amounts)]}


def tb(db):
    return db.val("""select coalesce(string_agg(a.code || ':' || t.debit || '/' || t.credit, ',' order by a.code), '')
                     from trial_balance t join ledger_account a on a.id = t.ledger_account_id""")


def test_unbalanced_is_rejected_and_balanced_posts_with_debits_equal_credits(db):
    r = db.post(journal(amounts=((6400, '250.00', '0.00'), (2000, '0.00', '200.00'))), check=False)
    assert r.returncode != 0 and 'does not balance: debits 250.00, credits 200.00' in r.stderr
    out = db.post(journal())
    assert out['posted'] and out['target'] == 'builtin' and out['period'] == '2026-12'
    assert db.val(f"select posted_by_type || '|' || posted_by from journal where id = '{out['journal_id']}'") == f"human|{PEOPLE['ann'][0]}"
    assert db.val("select sum(debit) = sum(credit) and sum(debit) > 0 from trial_balance") == 't'
    assert db.val(f"select event_type from event_log where id = {out['event_id']}") == 'journal.posted'


def test_posted_rows_cannot_change_and_a_reversal_is_a_linked_opposite_entry(db):
    out = db.post(journal(amounts=((6400, '80.00', '0.00'), (2000, '0.00', '80.00'))))
    jid = out['journal_id']
    for q in (f"update journal set memo = 'x' where id = '{jid}'", f"delete from journal_line where journal_id = '{jid}'"):
        assert db.run(q, check=False).returncode != 0                      # the owner: FIN-018 triggers
        assert db.as_person('ann', q, check=False).returncode != 0        # the application role: no rights at all
    assert db.as_person('ann', f"select fin_reverse_journal('{jid}', '')", check=False).returncode != 0   # needs a reason
    rev = json.loads(db.as_person('ann', f"select fin_reverse_journal('{jid}', 'Booked to the wrong month')").stdout)
    assert db.val(f"select reverses_journal_id from journal where id = '{rev['journal_id']}'") == jid
    assert db.val(f"""select string_agg(a.code || ':' || l.debit || '/' || l.credit, ',' order by a.code) from journal_line l
                      join ledger_account a on a.id = l.ledger_account_id where l.journal_id = '{rev['journal_id']}'""") \
        == '2000:80.0000/0.0000,6400:0.0000/80.0000'
    again = db.as_person('ann', f"select fin_reverse_journal('{jid}', 'twice')", check=False)
    assert json.loads(again.stdout)['duplicate']                         # same reversal key: nothing new
    r = db.post(journal() | {'header': journal()['header'] | {'reverses_export_id': out['export_id']}}, check=False)
    assert r.returncode != 0 and 'reverse a journal with fin_reverse_journal' in r.stderr


def test_dry_run_returns_the_plan_and_writes_nothing(db):
    before = db.counts()
    doc = journal(memo='')
    doc['lines'][0] = {'line_no': 1, 'category': 'software', 'debit': '99.00', 'credit': '0', 'description': 'Seats', 'dimensions': {}}
    doc['lines'][1]['debit'], doc['lines'][1]['credit'], doc['lines'][1]['account'] = '0', '99.00', '2000'
    plan = db.post(doc, dry_run=True)
    assert db.counts() == before
    assert plan['dry_run'] and not plan['posted'] and plan['errors'] == []
    assert plan['period'] == '2026-12' and 'the journal has no memo' in plan['warnings']
    assert [(l['account'], float(l['debit']), float(l['credit'])) for l in plan['lines']] == [('6400', 99, 0), ('2000', 0, 99)]
    bad = db.post(journal(day='2026-11-10', amounts=((1000, '5.00', '0.00'), (2000, '0.00', '5.00'))), dry_run=True)
    assert 'fiscal period 2026-11 is closed: post to an open period' in bad['errors']
    assert 'line 1: ledger account 1000 is a summary account' in bad['errors']
    assert db.counts() == before


def test_post_plan_is_a_pure_function(db):
    assert db.val("select provolatile from pg_proc where proname = 'fin_post_plan'") == 'i'
    doc = json.dumps(journal(amounts=((6400, '10.00', '0.00'), (2000, '0.00', '10.00'))))
    ps = json.dumps({'period': '2026-12', 'gl': 'open', 'ledger': 'gl', 'ledger_status': 'open'})
    q = f"select fin_post_plan($j${doc}$j$::jsonb, '[]'::jsonb, $p${ps}$p$::jsonb)"
    a, b = db.val(q), db.val(q)
    assert a == b and json.loads(a)['errors'] == []
    closed = json.loads(db.val(q.replace('"open", "ledger"', '"closed", "ledger"')))
    assert closed['errors'] == ['fiscal period 2026-12 is closed: post to an open period']


def test_rebuilt_trial_balance_matches_and_a_retry_posts_once(db):
    doc = journal(amounts=((6400, '40.00', '0.00'), (2000, '0.00', '40.00')))
    first, second = db.post(doc), db.post(doc)
    assert second['duplicate'] and second['journal_id'] == first['journal_id']
    assert db.val(f"select count(*) from journal where idempotency_key = '{doc['idempotency_key']}'") == '1'
    before = tb(db)
    assert before == db.val("""select string_agg(a.code || ':' || t.debit || '/' || t.credit, ',' order by a.code)
                               from (select ledger_account_id, sum(debit) debit, sum(credit) credit from v_trial_balance group by 1) t
                               join ledger_account a on a.id = t.ledger_account_id""")
    db.run('select fin_rebuild_trial_balance()')
    assert tb(db) == before


def test_the_same_record_goes_to_either_ledger_target(db):
    doc = journal()
    out = db.post(doc)
    assert out['target'] == 'builtin' and out['export_id'] == ledger_target.export_id(doc['idempotency_key'])
    assert db.val(f"select export_id from journal where id = '{out['journal_id']}'") == out['export_id']
    doc = journal(company='DEMO-BC')
    ext = db.post(doc)
    assert ext['target'] == 'business_central' and ext['journal_id'] is None and ext['outbox_id']
    rec = json.loads(db.val(f"select record from journal_export_outbox where id = '{ext['outbox_id']}'"))
    assert rec['export_id'] == ledger_target.export_id(doc['idempotency_key'])
    assert ledger_target.check(rec) == []                              # the FIN-019 contract, unchanged
    assert db.val(f"select count(*) from journal where company_id = '{BCCO}'") == '0'


def test_agents_dry_run_only_and_people_need_the_role(db):
    before = db.counts()
    assert db.post(journal(), dry_run=True, agent='close-assistant')['errors'] == []
    r = db.post(journal(), agent='close-assistant', check=False)
    assert r.returncode != 0 and 'a person must post it' in r.stderr
    r = db.post(journal(), who='carl', check=False)
    assert r.returncode != 0 and 'finance_accountant role for company DEMO-US' in r.stderr
    assert db.counts() == before


# ---- security review of PR #155 ----

def test_callers_cannot_set_a_reversal_or_squat_a_reversal_key(db):
    target = db.post(journal(amounts=((6400, '12.00', '0.00'), (2000, '0.00', '12.00'))))
    doc = journal(company='DEMO-BC')
    doc['header']['reverses_export_id'] = target['export_id']
    r = db.post(doc, check=False)
    assert r.returncode != 0 and 'fin_reverse_journal' in r.stderr
    squat = journal(company='DEMO-BC')
    squat['idempotency_key'] = f"reversal:{target['journal_id']}:v1"
    r = db.post(squat, check=False)
    assert r.returncode != 0 and 'fin_reverse_journal' in r.stderr
    rev = json.loads(db.as_person('ann', f"select fin_reverse_journal('{target['journal_id']}', 'Real reversal')").stdout)
    assert rev['posted'] and rev['journal_id']


def test_idempotency_keys_are_per_company(db):
    us = journal()
    bc = journal(company='DEMO-BC')
    bc['idempotency_key'] = us['idempotency_key']
    first = db.post(us)
    other = db.post(bc)
    assert other['posted'] and not other.get('duplicate') and other['journal_id'] is None   # no leak of the US journal id
    assert db.post(us)['journal_id'] == first['journal_id']


def test_amounts_must_be_finite(db):
    before = db.counts()
    for bad in ('NaN', 'Infinity'):
        r = db.post(journal(amounts=((6400, bad, '0'), (2000, '0', bad))), check=False)
        assert r.returncode != 0 and 'amounts must be finite numbers' in r.stderr
    assert db.counts() == before
    jid = str(uuid.uuid4())
    r = db.run(f"""begin;
      insert into journal (id, company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type)
        values ('{jid}', '{CO}', (select id from fiscal_period where company_id = '{CO}' and period = 12), 'manual', '2026-12-05', 'system');
      insert into journal_line (journal_id, ledger_account_id, debit, credit, currency, base_amount) values
        ('{jid}', (select id from ledger_account where code = '6400'), 'NaN', 'NaN', 'USD', 0),
        ('{jid}', (select id from ledger_account where code = '2000'), 1, 0, 'USD', 0); commit;""", check=False)
    assert r.returncode != 0 and 'journal_line_check' in r.stderr


def test_the_outbox_record_is_rebuilt_not_copied(db):
    doc = journal(company='DEMO-BC')
    doc['header']['injected'] = 'x' * 50
    doc['supersedes'] = 'manual:' + str(uuid.uuid4()) + ':v1'
    r = db.post(doc, check=False)
    assert r.returncode != 0 and 'supersedes must name an earlier' in r.stderr
    doc['supersedes'] = None
    out = db.post(doc)
    rec = json.loads(db.val(f"select record from journal_export_outbox where id = '{out['outbox_id']}'"))
    assert 'injected' not in rec['header'] and ledger_target.check(rec) == []
    v2 = copy_with_version(doc, 2)
    assert db.post(v2)['posted']
    r = db.post(journal(memo='m' * 501), check=False)
    assert r.returncode != 0 and 'longer than 500 characters' in r.stderr
    bad_source = journal()
    bad_source['header']['journal_source'] = 'x' * 50
    r = db.post(bad_source, check=False)
    assert r.returncode != 0 and 'cannot post xxxx' in r.stderr          # refused before the plan's allow-list


def copy_with_version(doc, n):
    v = json.loads(json.dumps(doc))
    v['supersedes'] = doc['idempotency_key']
    v['idempotency_key'] = doc['idempotency_key'].rsplit(':v', 1)[0] + f':v{n}'
    return v


def test_reverse_hides_journals_from_people_without_the_role(db):
    out = db.post(journal(amounts=((6400, '3.00', '0.00'), (2000, '0.00', '3.00'))))
    for jid in (out['journal_id'], str(uuid.uuid4())):
        r = db.as_person('carl', f"select fin_reverse_journal('{jid}', 'x')", check=False)
        assert r.returncode != 0 and 'that you can reverse' in r.stderr


def test_a_load_needs_a_batch_and_leaves_an_event(db):
    login = f'fin_loader_{uuid.uuid4().hex[:6]}'
    password = uuid.uuid4().hex
    db.run(f"create role {login} login password '{password}'; grant core_loader to {login}")
    try:
        def as_loader(q):
            return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db.name, '-c', q],
                                  capture_output=True, text=True, env={**os.environ, 'PGUSER': login, 'PGPASSWORD': password})
        doc = json.dumps(journal(amounts=((6400, '7.00', '0.00'), (2000, '0.00', '7.00'))))
        r = as_loader(f"select fin_post_journal($j${doc}$j$::jsonb)")
        assert r.returncode != 0 and 'open load batch' in r.stderr
        r = as_loader(f"select core_open_load_batch('finance team', 'test import'); select fin_post_journal($j${doc}$j$::jsonb)")
        assert r.returncode == 0, r.stderr
        out = json.loads(r.stdout.strip().splitlines()[-1])
        assert db.val(f"select posted_by_type || '|' || (load_batch_id is not null) from journal where id = '{out['journal_id']}'") == 'integration|true'
        assert db.val(f"select actor_service || '|' || (load_batch_id is not null) from event_log where id = {out['event_id']}") \
            == 'finance_journal_load|true'
        r = as_loader(f"select fin_reverse_journal('{out['journal_id']}', 'x')")
        assert r.returncode != 0
    finally:
        db.run(f"drop owned by {login}; drop role {login}", check=False)


def test_review_two_lows(db):
    r = db.post(journal(amounts=((6400, '2000000000000.00', '0'), (2000, '0', '2000000000000.00'))), check=False)
    assert r.returncode != 0 and 'amount too large' in r.stderr
    doc = journal()
    doc['lines'][0]['txn_amount'] = 'NaN'
    r = db.post(doc, check=False)
    assert r.returncode != 0 and 'txn_amount must be a finite number' in r.stderr
    v1 = journal(company='DEMO-BC')
    db.post(v1)
    v3 = copy_with_version(v1, 3)
    assert db.post(v3)['posted']
    v2 = copy_with_version(v1, 2)                      # v1 is already superseded by v3
    r = db.post(v2, check=False)
    assert r.returncode != 0 and 'not yet superseded' in r.stderr
    back = copy_with_version(v3, 2)                    # v2 cannot supersede v3
    r = db.post(back, check=False)
    assert r.returncode != 0 and 'supersedes must name an earlier' in r.stderr
    sub = journal()
    sub['header']['journal_source'] = 'supplier_invoice'
    r = db.post(sub, check=False)
    assert r.returncode != 0 and 'cannot post supplier_invoice journals' in r.stderr


def test_the_plan_refuses_unknown_sources(db):
    doc = journal()
    doc['header']['journal_source'] = 'x' * 50
    plan = json.loads(db.val(f"select fin_post_plan($j${json.dumps(doc)}$j$::jsonb, '[]', '{{\"period\": \"2026-12\", \"gl\": \"open\"}}')"))
    assert any('is not a known source' in e for e in plan['errors'])
