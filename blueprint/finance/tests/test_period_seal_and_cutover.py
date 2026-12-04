"""FIN-016: closed periods are sealed and checked, opening balances keep the Workday id, cutover is reconciled and
signed off, and the auditor reads it all without being able to change anything.

Loads the shared core, blueprint/finance/schema.sql and the Finance seed (DEMO-US, periods 1 to 11 closed, 12 open),
then opens November so the tests can post into it and close it. People act through core_app with token claims; the
loader and the auditor are their own logins. Needs PGHOST like the other Finance tests.
"""
import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIN = ROOT / 'blueprint' / 'finance'
CO = '5eed0000-0000-4000-8000-000000000001'
NAMES = ('acct', 'ctrl', 'ctrl2', 'nobody')
PEOPLE = {n: (str(uuid.uuid4()), str(uuid.uuid4())) for n in NAMES}


def pid(n):
    return PEOPLE[n][0]


class DB:
    def __init__(self, name):
        self.name = name

    def run(self, q, check=True, env=None):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', q],
                           capture_output=True, text=True, env=env)
        assert r.returncode == 0 or not check, r.stderr
        return r.stdout.strip() if check else r

    def as_person(self, who, q, agent=None, check=True):
        claims = {'sub': PEOPLE[who][1], **({'via_agent': agent} if agent else {})}
        r = self.run(f"begin; set local role core_app; set local request.jwt.claims = '{json.dumps(claims)}'; {q}; commit;",
                     check=False)
        assert r.returncode == 0 or not check, r.stderr
        return r

    def period(self, n):
        return self.run(f"select id from fiscal_period where company_id = '{CO}' and year = 2026 and period = {n}")


def journal(day, amounts, source='manual', workday_id=None, key_kind=None):
    sid = str(uuid.uuid4())
    h = {'company_code': 'DEMO-US', 'accounting_date': day, 'journal_source': source,
         'source_document': {'kind': source, 'id': sid, 'number': 'J-' + sid[:6]}, 'memo': 'FIN-016 test'}
    if workday_id:
        h['workday_id'] = workday_id
    return {'idempotency_key': f'{key_kind or source}:{sid}:v1', 'header': h,
            'lines': [{'line_no': i + 1, 'account': str(a), 'debit': dr, 'credit': cr,
                       'dimensions': {'cost_center': 'CC100'} if str(a).startswith('6') else {}}
                      for i, (a, dr, cr) in enumerate(amounts)]}


def post(db, who, doc):
    r = db.as_person(who, f"select fin_post_journal($j${json.dumps(doc)}$j$::jsonb)")
    return json.loads(r.stdout.strip())


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_seal_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(ROOT / 'blueprint' / 'core' / 'migrate.sh'), '-d', name], check=True, capture_output=True)
        for f in (FIN / 'schema.sql', FIN / 'seed' / 'seed.sql'):
            subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(f)], check=True, capture_output=True)
        d = DB(name)
        for i, n in enumerate(NAMES):
            p, uid = PEOPLE[n]
            d.run(f"""
              insert into person (id, public_id, preferred_name, legal_name, auth_user_id)
                values ('{p}', 'P-SEAL-{i}', '{n}', '{{"given":"{n}"}}', '{uid}');
              insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
                values ('{p}', '{p}', 'W-SEAL-{i}', 'employee', 'active', '2020-01-01');
              insert into position (id, public_id, status) values ('{p}', 'POS-SEAL-{i}', 'filled');
              with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                         values ('worker.hired', 'employment', '{p}', 'seed') returning id)
              insert into assignment (employment_id, position_id, valid_during, event_id)
                select '{p}', '{p}', daterange('2020-01-01', null), id from e;""")
        d.run(f"""insert into role_assignment (position_id, role_code, scope) values
                    ('{pid('acct')}', 'finance_accountant', 'all'), ('{pid('ctrl')}', 'finance_controller', 'all'),
                    ('{pid('ctrl2')}', 'finance_controller', 'all');
                  update fiscal_period set status = 'open' where company_id = '{CO}' and year = 2026 and period = 11;""")
        yield d
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


@pytest.fixture(scope='module')
def login(db):
    made = []

    def make(role):
        user, password = f'fin_{role}_{uuid.uuid4().hex[:6]}', uuid.uuid4().hex
        db.run(f"create role {user} login password '{password}'; grant {role} to {user}")
        made.append(user)
        env = {**os.environ, 'PGUSER': user, 'PGPASSWORD': password}
        return lambda q, check=True: db.run(q, check=check, env=env)
    yield make
    for user in made:
        db.run(f"drop owned by {user}; drop role {user}", check=False)


def seal(db, period):
    return db.run(f"""select seq || '|' || hash || '|' || figures::text from fin_tb_seal
                      where fiscal_period_id = '{db.period(period)}' order by seq desc limit 1""").split('|', 2)


def test_closing_a_period_seals_its_trial_balance_and_logs_the_hash(db):
    post(db, 'acct', journal('2026-11-10', ((6400, '250.00', '0.00'), (2000, '0.00', '250.00'))))
    db.as_person('ctrl', f"select fin_close_period('{db.period(11)}')")
    seq, h, figures = seal(db, 11)
    assert seq == '2'   # the seed inserted November closed (seal 1, empty); the test reopened it
    assert {f['account']: (float(f['debit']), float(f['credit'])) for f in json.loads(figures)} == {'2000': (0, 250), '6400': (250, 0)}
    ev = json.loads(db.run(f"""select payload from event_log where event_type = 'fiscal_period.sealed'
                               and subject_id = '{db.period(11)}' order by id desc limit 1"""))
    assert ev['hash'] == h and ev['seq'] == 2 and ev['accounts'] == 2
    # Each seal chains to the company's previous one, and the check finds nothing.
    assert db.run(f"""select count(*) from fin_tb_seal s where company_id = '{CO}' and prev_hash is distinct from
                        (select p.hash from fin_tb_seal p where p.company_id = s.company_id and p.id < s.id order by p.id desc limit 1)""") == '0'
    assert db.run(f"select fin_tb_seal_assert('{CO}')") == db.run(f"select count(*) from fin_tb_seal where company_id = '{CO}'")
    # A controller of the company runs the check for it; someone without a finance role cannot.
    assert db.as_person('ctrl', f"select count(*) from fin_tb_seal_check('{CO}')").stdout.strip() == '0'
    r = db.as_person('nobody', f"select fin_tb_seal_check('{CO}')", check=False)
    assert r.returncode != 0 and 'finance_accountant or finance_controller' in r.stderr
    r = db.as_person('ctrl', "select fin_tb_seal_check(null)", check=False)
    assert r.returncode != 0 and 'name the company' in r.stderr


def test_the_as_of_trial_balance_keeps_the_closed_figures_after_a_later_reversal(db):
    jid = db.run(f"select id from journal where fiscal_period_id = '{db.period(11)}' order by posted_at limit 1")
    db.as_person('acct', f"select fin_reverse_journal('{jid}', 'Posted twice', '2026-12-05')")
    nov = db.as_person('acct', f"select account || ':' || net || ':' || source from fin_trial_balance_as_of('{CO}', 2026, 11)")
    assert nov.stdout.split() == ['2000:-250.0000:seal', '6400:250.0000:seal']
    dec = db.as_person('acct', f"select account || ':' || net || ':' || source from fin_trial_balance_as_of('{CO}', 2026, 12)")
    assert dec.stdout.split() == ['2000:250.0000:journal', '6400:-250.0000:journal']
    r = db.as_person('nobody', f"select * from fin_trial_balance_as_of('{CO}', 2026, 11)", check=False)
    assert r.returncode != 0
    # Reopen, post, close again: a new seal; the old one stays as it was and the check still passes.
    old_seq, old_hash, _ = seal(db, 11)
    db.as_person('ctrl2', f"select fin_reopen_period('{db.period(11)}', 'gl', 'Late supplier invoice')")
    post(db, 'acct', journal('2026-11-20', ((6400, '40.00', '0.00'), (2000, '0.00', '40.00'))))
    live = db.as_person('acct', f"select account || ':' || net || ':' || source from fin_trial_balance_as_of('{CO}', 2026, 11)")
    assert live.stdout.split() == ['2000:-290.0000:journal', '6400:290.0000:journal']
    db.as_person('ctrl', f"select fin_close_period('{db.period(11)}')")
    seq, h, _ = seal(db, 11)
    assert int(seq) == int(old_seq) + 1 and h != old_hash
    assert db.run(f"select count(*) from fin_tb_seal where fiscal_period_id = '{db.period(11)}' and hash = '{old_hash}'") == '1'
    assert db.run(f"select count(*) from fin_tb_seal_check('{CO}')") == '0'


@pytest.mark.parametrize('tamper, problem', [
    ("update journal_line set debit = debit + 1 where id = (select l.id from journal_line l join journal j on j.id = l.journal_id "
     "where j.fiscal_period_id = (select id from fiscal_period where company_id = '{co}' and year = 2026 and period = 11) and l.debit > 0 limit 1)",
     'the journal no longer adds up to the sealed figures'),
    ("update trial_balance set debit = debit + 1 where fiscal_period_id = (select id from fiscal_period where company_id = '{co}' "
     "and year = 2026 and period = 11) and debit > 0",
     'trial_balance differs from the journal'),
    ("update fin_tb_seal set figures = '[]' where id = (select max(id) from fin_tb_seal where company_id = '{co}')",
     "the seal's hash does not match its figures"),
    ("delete from fin_tb_seal where id = (select max(id) from fin_tb_seal where company_id = '{co}')",
     'the event log names a seal that is missing'),
    ("delete from event_log where event_type = 'fiscal_period.sealed' and id = (select max(id) from event_log "
     "where event_type = 'fiscal_period.sealed')",
     "a person's seal has no fiscal_period.sealed event"),
])
def test_the_scheduled_check_fails_loudly_on_tamper(db, tamper, problem):
    # Only a superuser who turns the triggers off can change a posted line or a seal; the check is what finds it.
    r = db.run(f"begin; set local session_replication_role = replica; {tamper.format(co=CO)}; "
               f"set local session_replication_role = origin; select fin_tb_seal_assert(); rollback;", check=False)
    assert r.returncode != 0 and 'closed-period check failed' in r.stderr and problem in r.stderr, r.stderr
    assert db.run(f"select count(*) from fin_tb_seal_check('{CO}')") == '0'   # rolled back: intact again
    # Without turning the triggers off, the seal cannot be changed at all.
    r = db.run(f"update fin_tb_seal set hash = hash where company_id = '{CO}'", check=False)
    assert r.returncode != 0


def test_opening_balances_load_as_journals_that_keep_the_workday_id(db, login):
    loader = login('core_loader')
    doc = journal('2026-12-01', ((1100, '1000.00', '0.00'), (2000, '0.00', '1000.00')), source='opening_balance',
                  workday_id='JOURNAL_ENTRY-6-1001')
    r = loader(f"select core_open_load_batch('finance team', 'Workday opening balances'); "
               f"select fin_post_journal($j${json.dumps(doc)}$j$::jsonb)")
    out = json.loads(r.splitlines()[-1])
    assert out['posted']
    assert db.run("select internal_id from external_ref where system = 'workday' and object = 'journal' "
                  "and external_id = 'JOURNAL_ENTRY-6-1001'") == out['journal_id']
    assert db.run(f"select journal_source || '|' || posted_by_type from journal where id = '{out['journal_id']}'") == 'opening_balance|integration'
    # The same Workday id again, under a new key: refused.
    again = journal('2026-12-01', ((1100, '1000.00', '0.00'), (2000, '0.00', '1000.00')), source='opening_balance',
                    workday_id='JOURNAL_ENTRY-6-1001')
    r = loader(f"select core_open_load_batch('finance team', 'again'); select fin_post_journal($j${json.dumps(again)}$j$::jsonb)", check=False)
    assert r.returncode != 0 and 'JOURNAL_ENTRY-6-1001 is already loaded' in r.stderr
    no_id = journal('2026-12-01', ((1100, '5.00', '0.00'), (2000, '0.00', '5.00')), source='opening_balance')
    r = loader(f"select core_open_load_batch('finance team', 'no id'); select fin_post_journal($j${json.dumps(no_id)}$j$::jsonb)", check=False)
    assert r.returncode != 0 and 'header.workday_id' in r.stderr
    # A person posts general journals, not opening balances.
    r = db.as_person('acct', f"select fin_post_journal($j${json.dumps(again)}$j$::jsonb)", check=False)
    assert r.returncode != 0 and 'cannot post opening_balance journals' in r.stderr
    # Once the loaded journal is reversed, the corrected one loads and the Workday id points at it.
    db.as_person('acct', f"select fin_reverse_journal('{out['journal_id']}', 'Wrong amount in Workday extract', '2026-12-01')")
    fixed = journal('2026-12-01', ((1100, '1200.00', '0.00'), (2000, '0.00', '1200.00')), source='opening_balance',
                    workday_id='JOURNAL_ENTRY-6-1001')
    r = loader(f"select core_open_load_batch('finance team', 'fixed'); select fin_post_journal($j${json.dumps(fixed)}$j$::jsonb)")
    new = json.loads(r.splitlines()[-1])['journal_id']
    assert db.run("select internal_id from external_ref where external_id = 'JOURNAL_ENTRY-6-1001'") == new


def recon_input(db, change=None, open_ap=0, open_ar=0):
    rows = db.run(f"""select a.code || ' ' || sum(l.debit - l.credit) from journal_line l join journal j on j.id = l.journal_id
                       join ledger_account a on a.id = l.ledger_account_id
                      where j.company_id = '{CO}' and j.accounting_date <= '2026-11-30' group by a.code""").splitlines()
    accounts = {r.split()[0]: float(r.split()[1]) for r in rows}
    accounts.update(change or {})
    return {'company_code': 'DEMO-US', 'year': 2026, 'period': 11, 'source': 'Workday Trial Balance, November 2026, run 2026-12-02',
            'accounts': [{'account': a, 'balance': b} for a, b in accounts.items()], 'open_ap': open_ap, 'open_ar': open_ar}


def test_cutover_is_blocked_until_every_difference_and_the_reconciliation_are_signed_off(db):
    gate = f"select fin_cutover_gate('{CO}')"
    r = db.as_person('ctrl', gate, check=False)
    assert r.returncode != 0 and 'no cutover reconciliation yet' in r.stderr
    p = recon_input(db, change={'6400': 300.0})       # Workday shows 300 on 6400; the new ledger 290
    r = db.as_person('acct', f"select fin_cutover_reconcile($j${json.dumps(p)}$j$::jsonb)", check=False)
    assert r.returncode != 0 and 'finance controller' in r.stderr
    r = db.as_person('ctrl', f"select fin_cutover_reconcile($j${json.dumps(p)}$j$::jsonb)", agent='close-agent', check=False)
    assert r.returncode != 0 and 'not an agent' in r.stderr
    bad = dict(p, accounts=p['accounts'] + [{'account': '9999', 'balance': 1}])
    r = db.as_person('ctrl', f"select fin_cutover_reconcile($j${json.dumps(bad)}$j$::jsonb)", check=False)
    assert r.returncode != 0 and '9999 is not a posting account' in r.stderr
    rid = db.as_person('ctrl', f"select fin_cutover_reconcile($j${json.dumps(p)}$j$::jsonb)").stdout.strip()
    # Every posting account is listed, with AP and AR; only 6400 differs.
    assert db.run(f"select count(*) from fin_cutover_recon_line where recon_id = '{rid}' and kind = 'account'") == \
        db.run("select count(*) from ledger_account where is_posting")
    assert db.run(f"select item || ':' || difference from fin_cutover_recon_line where recon_id = '{rid}' and difference <> 0") == '6400:-10.0000'
    r = db.as_person('ctrl', gate, check=False)
    assert r.returncode != 0 and 'account 6400 differs by -10.0000 and is not signed off' in r.stderr
    line = db.run(f"select id from fin_cutover_recon_line where recon_id = '{rid}' and item = '6400'")
    zero = db.run(f"select id from fin_cutover_recon_line where recon_id = '{rid}' and item = '2000'")
    r = db.as_person('ctrl2', f"select fin_cutover_sign_off('{rid}', 'Ready')", check=False)
    assert r.returncode != 0 and '1 difference(s) are not signed off yet' in r.stderr
    r = db.as_person('ctrl', f"select fin_cutover_sign_off_line({zero}, 'x')", check=False)
    assert r.returncode != 0 and 'no difference to sign off' in r.stderr
    r = db.as_person('acct', f"select fin_cutover_sign_off_line({line}, 'Rounding')", check=False)
    assert r.returncode != 0
    db.as_person('ctrl', f"select fin_cutover_sign_off_line({line}, 'Workday accrual reversed after the extract; agreed with the CFO')")
    r = db.as_person('ctrl', f"select fin_cutover_sign_off('{rid}', 'Ready for cutover')", check=False)
    assert r.returncode != 0 and 'another finance controller signs it off' in r.stderr
    db.as_person('ctrl2', f"select fin_cutover_sign_off('{rid}', 'Reviewed every line; ready for cutover')")
    assert db.as_person('ctrl', gate).stdout.strip() == rid
    report = db.as_person('acct', f"select item || '|' || difference || '|' || coalesce(signed_off_by_name, '') "
                                   f"from fin_cutover_report('{rid}') where difference <> 0").stdout.strip()
    assert report == '6400|-10.0000|ctrl'
    assert db.run(f"select count(*) from event_log where subject_id = '{rid}' and event_type like 'finance.cutover_%'") == '3'
    # A new run replaces it, and the gate is shut again until that one is signed off.
    db.as_person('ctrl', f"select fin_cutover_reconcile($j${json.dumps(recon_input(db, open_ap=5))}$j$::jsonb)")
    r = db.as_person('ctrl', gate, check=False)
    assert r.returncode != 0 and 'open_ap AP open at run time differs by -5.0000' in r.stderr
    r = db.as_person('ctrl2', f"select fin_cutover_sign_off_line({line}, 'late')", check=False)
    assert r.returncode != 0 and 'a newer reconciliation replaces this one' in r.stderr


def test_the_auditor_reads_journals_period_history_and_reconciliations_and_cannot_write(db, login):
    auditor = login('core_auditor')
    assert int(auditor("select count(*) from journal_line")) > 0
    assert int(auditor("select count(*) from fiscal_period_status_change")) > 0
    assert int(auditor("select count(*) from v_fiscal_period_status_history")) > 0
    assert int(auditor("select count(*) from fin_tb_seal")) > 0
    assert int(auditor("select count(*) from fin_cutover_recon_line")) > 0
    assert auditor(f"select count(*) from fin_tb_seal_check('{CO}')") == '0'
    # Core 0055: the auditor is its own writer kind, and still checks every company's seal chain at once (SEC-007).
    assert auditor("select count(*) from fin_tb_seal_check()") == '0'
    pack = json.loads(auditor(f"select fin_audit_pack('{CO}', 2026)"))
    assert len(pack['periods']) == 12 and pack['seal_check'] == [] and pack['periods'][10]['seal']['seq'] == 3
    assert [o['workday_id'] for o in pack['opening_balances']] == ['JOURNAL_ENTRY-6-1001']
    assert any(h['to'] == 'open' and h['reason'] == 'Late supplier invoice' for h in pack['period_history'])
    for q in ("insert into journal (company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type) "
              f"values ('{CO}', '{db.period(12)}', 'manual', '2026-12-02', 'human')",
              "update fin_tb_seal set hash = hash", "delete from fin_cutover_signoff",
              f"select fin_close_period('{db.period(12)}')",
              f"select fin_cutover_reconcile('{{}}'::jsonb)",
              f"select fin_post_journal('{{}}'::jsonb)"):
        r = auditor(q, check=False)
        assert r.returncode != 0 and 'permission denied' in r.stderr, q
