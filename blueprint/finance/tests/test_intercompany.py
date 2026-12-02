"""FIN-028 intercompany journals and the eliminated, translated consolidated balance.

Group HOLD (USD) owns DEMO-US (the seed company, USD), DEMO-B (USD) and DEMO-EU (EUR). ann is a finance accountant
everywhere; carl only for DEMO-US, through the company's own org unit. Postings go through the functions as an
application server calls them (core_app with token claims). Needs PGHOST like the other Finance tests.
"""
import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIN = ROOT / 'blueprint' / 'finance'
US = '5eed0000-0000-4000-8000-000000000001'
HOLD, B, EU = (f'5eed0000-0000-4000-8000-00000000{x}' for x in ('0d01', '0b0b', '0e0e'))
USORG = '5eed0000-0000-4000-8000-0000000000d2'
PEOPLE = {name: (str(uuid.uuid4()), str(uuid.uuid4())) for name in ('ann', 'carl')}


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
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', script],
                           capture_output=True, text=True)
        assert r.returncode == 0 or not check, r.stderr
        return json.loads(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().startswith('{') else r

    def call(self, who, fn, doc, dry_run=False, agent=None, check=True):
        return self.as_person(who, f"select {fn}($j${json.dumps(doc)}$j$::jsonb, {str(dry_run).lower()})", agent=agent, check=check)

    def consolidated(self, who='ann', period=12, rate='closing', check=True):
        q = f"""select coalesce(json_object_agg(account_code, json_build_array(net, eliminated_net)), '{{}}')
                from fin_consolidated_balance('HOLD', 2026, {period}, '{rate}')"""
        r = self.as_person(who, q, check=check)
        return r


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_ic_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(ROOT / 'blueprint' / 'core' / 'migrate.sh'), '-d', name], check=True, capture_output=True)
        for f in (FIN / 'schema.sql', FIN / 'seed' / 'seed.sql'):
            subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(f)], check=True, capture_output=True)
        d = DB(name)
        d.run(f"""
          insert into currency (code, name, minor_units) values ('EUR', 'Euro', 2) on conflict do nothing;
          insert into company (id, code, name, base_currency) values ('{HOLD}', 'HOLD', 'Demo Holdings', 'USD'),
            ('{B}', 'DEMO-B', 'Demo B Inc', 'USD');
          update company set parent_id = '{HOLD}' where id in ('{US}', '{B}');
          insert into org_unit (id, org_type, code, name, company_id) values ('{USORG}', 'company', 'DEMO-US', 'Demo Services Inc', '{US}');
          insert into fiscal_year (id, company_id, code, starts_on, ends_on)
            select id, id, 'FY2026', '2026-01-01', '2026-12-31' from company where id in ('{HOLD}', '{B}');
          insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on, status)
            select id, id, 2026, 12, '2026-12-01', '2026-12-31', 'open' from company where id in ('{HOLD}', '{B}');
          insert into ledger_account (code, name, account_type, is_posting, valid_from) values
            ('1500', 'Intercompany receivable', 'asset', true, '2020-01-01'),
            ('2500', 'Intercompany payable', 'liability', true, '2020-01-01');
          insert into intercompany_profile
            select a.id, b.id, (select id from ledger_account where code = '1500'), (select id from ledger_account where code = '2500')
              from company a, company b where a.id in ('{US}', '{B}') and b.id in ('{US}', '{B}') and a.id <> b.id;""")
        for i, (who, (pid, uid)) in enumerate(PEOPLE.items()):
            scope = "'all', null" if who == 'ann' else f"'org', '{USORG}'"
            d.run(f"""
              insert into person (id, public_id, preferred_name, legal_name, auth_user_id)
                values ('{pid}', 'P-IC-{i}', '{who}', '{{"given":"{who}"}}', '{uid}');
              insert into employment (id, person_id, worker_number, worker_type, status) values ('{pid}', '{pid}', 'W-IC-{i}', 'employee', 'active');
              insert into position (id, public_id, status) values ('{pid}', 'POS-IC-{i}', 'filled');
              with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                         values ('worker.hired', 'employment', '{pid}', 'fin_test') returning id)
              insert into assignment (employment_id, position_id, valid_during, event_id)
                select '{pid}', '{pid}', daterange(current_date - 1, null), id from e;
              insert into role_assignment (position_id, role_code, scope, org_unit_id) values ('{pid}', 'finance_accountant', {scope});""")
        yield d
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def header(memo='Recharge of software'):
    sid = str(uuid.uuid4())
    return sid, {'accounting_date': '2026-12-10', 'journal_source': 'manual', 'memo': memo,
                 'source_document': {'kind': 'recharge', 'id': sid, 'number': 'RC-' + sid[:6]}}


def journal(company, lines, memo='Software bought'):
    sid, h = header(memo)
    return {'idempotency_key': f'manual:{sid}:v1', 'header': h | {'company_code': company}, 'lines': lines}


def line(account, debit=0, credit=0):
    return {'account': account, 'debit': str(debit), 'credit': str(credit), 'description': f'{account}', 'dimensions': {}}


def recharge(amount=1000, frm='DEMO-US', to='DEMO-B'):
    sid, h = header()
    return {'idempotency_key': f'recharge:{sid}:v1', 'header': h,
            'companies': [{'company_code': frm, 'lines': [line('6400', credit=amount)]},
                          {'company_code': to, 'lines': [line('6400', debit=amount)]}]}


def test_a_recharge_posts_one_balanced_journal_per_company_with_the_same_group(db):
    db.call('ann', 'fin_post_journal', journal('DEMO-US', [line('6400', debit=1000), line('1100', credit=1000)]))
    out = db.call('ann', 'fin_post_intercompany', recharge())
    grp = out['intercompany_group_id']
    rows = db.val(f"""select string_agg(c.code || ':' || a.code || ':' || l.debit::int || '/' || l.credit::int || ':' || coalesce(p.code, '-'),
                                        ',' order by c.code, a.code)
                      from journal j join journal_line l on l.journal_id = j.id join company c on c.id = j.company_id
                      join ledger_account a on a.id = l.ledger_account_id left join company p on p.id = l.intercompany_company_id
                     where j.intercompany_group_id = '{grp}'""")
    assert rows == 'DEMO-B:2500:0/1000:DEMO-US,DEMO-B:6400:1000/0:-,DEMO-US:1500:1000/0:DEMO-B,DEMO-US:6400:0/1000:-'
    assert db.val(f"select count(distinct company_id) || '|' || count(*) from journal where intercompany_group_id = '{grp}'") == '2|2'


def test_a_retry_posts_nothing_new(db):
    req = recharge(10)
    first = db.call('ann', 'fin_post_intercompany', req)
    second = db.call('ann', 'fin_post_intercompany', req)
    assert all(j['duplicate'] for j in second['journals'])
    assert second['intercompany_group_id'] == first['intercompany_group_id']
    assert [j['journal_id'] for j in second['journals']] == [j['journal_id'] for j in first['journals']]


def test_a_closed_period_in_either_company_writes_nothing(db):
    db.run(f"update fiscal_period set status = 'closed' where company_id = '{B}' and period = 12")
    try:
        req = recharge(5)
        r = db.call('ann', 'fin_post_intercompany', req, check=False)
        assert r.returncode != 0 and 'fiscal period 2026-12 is closed' in r.stderr
        assert db.val(f"select count(*) from journal where idempotency_key = '{req['idempotency_key']}'") == '0'
    finally:
        db.run(f"update fiscal_period set status = 'open' where company_id = '{B}' and period = 12")


def test_consolidation_eliminates_intercompany_and_shows_the_expense_once(db):
    cons = db.consolidated()
    assert cons['1500'] == [0, 1010] and cons['2500'] == [0, -1010]   # 1,000 + the 10 retried once
    assert cons['6400'][0] == 1000                               # bought once by DEMO-US, recharged to DEMO-B
    tb = json.loads(db.val(f"""select json_object_agg(code, n) from (select a.code, sum(t.net) n from v_trial_balance t
                               join ledger_account a on a.id = t.ledger_account_id
                               where t.company_id in ('{US}', '{B}', '{EU}', '{HOLD}')
                                 and t.fiscal_period_id in (select id from fiscal_period where year = 2026 and period = 12)
                               group by a.code) x"""))
    for code, (net, elim) in cons.items():
        assert net == tb[code] - elim, code


def test_a_foreign_subsidiary_needs_a_dated_rate_and_is_translated(db):
    db.run(f"""insert into company (id, code, name, base_currency, parent_id) values ('{EU}', 'DEMO-EU', 'Demo Europe GmbH', 'EUR', '{HOLD}');
              insert into fiscal_year (id, company_id, code, starts_on, ends_on) values ('{EU}', '{EU}', 'FY2026', '2026-01-01', '2026-12-31');
              insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on, status)
                values ('{EU}', '{EU}', 2026, 12, '2026-12-01', '2026-12-31', 'open');""")
    db.call('ann', 'fin_post_journal', journal('DEMO-EU', [line('6400', debit=200), line('1100', credit=200)]))
    r = db.consolidated(check=False)
    assert r.returncode != 0 and 'no closing rate into USD on or before 2026-12-31 for DEMO-EU (EUR)' in r.stderr
    db.run("insert into currency_rate (from_ccy, to_ccy, rate_type, effective_on, rate) values ('EUR', 'USD', 'closing', '2026-12-31', 1.1)")
    cons = db.consolidated()
    assert cons['6400'][0] == 1000 + 220 and cons['1100'][0] == -1000 - 220
    r = db.call('ann', 'fin_post_intercompany', recharge(1, to='DEMO-EU'), check=False)
    assert r.returncode != 0 and 'different currencies' in r.stderr


def test_people_need_the_role_in_both_companies_and_agents_only_dry_run(db):
    r = db.call('carl', 'fin_post_intercompany', recharge(7), check=False)
    assert r.returncode != 0 and 'you need finance_accountant in both companies' in r.stderr
    unknown = recharge(7)
    unknown['companies'][1]['company_code'] = 'NO-SUCH-CO'
    r2 = db.call('carl', 'fin_post_intercompany', unknown, check=False)
    assert r2.returncode != 0 and r2.stderr.splitlines()[0] == r.stderr.splitlines()[0]   # unknown and out of reach look the same
    plan = db.call('ann', 'fin_post_intercompany', recharge(7), dry_run=True, agent='close-assistant')
    assert [j['errors'] for j in plan['journals']] == [[], []] and plan['intercompany_group_id'] is None
    r = db.call('ann', 'fin_post_intercompany', recharge(7), agent='close-assistant', check=False)
    assert r.returncode != 0 and 'a person must post it' in r.stderr
    r = db.consolidated(who='carl', check=False)
    assert r.returncode != 0 and 'you need finance_accountant in the named company and every company under it' in r.stderr
    r2 = db.as_person('carl', "select count(*) from fin_consolidated_balance('NO-SUCH-CO', 2026, 12)", check=False)
    assert r2.returncode != 0 and r2.stderr.splitlines()[0] == r.stderr.splitlines()[0]
    r = db.as_person('ann', "select count(*) from fin_consolidated_balance('HOLD', 2026, 12)", agent='close-assistant', check=False)
    assert r.returncode != 0 and 'agents cannot read the consolidated view' in r.stderr


def test_a_key_already_used_in_one_company_posts_neither_side(db):
    used = journal('DEMO-US', [line('6400', debit=2), line('1100', credit=2)])
    db.call('ann', 'fin_post_journal', used)
    req = recharge(2, frm='DEMO-B', to='DEMO-US') | {'idempotency_key': used['idempotency_key']}
    r = db.call('ann', 'fin_post_intercompany', req, check=False)
    assert r.returncode != 0 and 'already used by another journal' in r.stderr
    assert db.val(f"select count(*) from journal where idempotency_key = '{used['idempotency_key']}'") == '1'


def test_partners_are_named_only_by_the_intercompany_path(db):
    doc = journal('DEMO-US', [line('6400', debit=3) | {'intercompany_company': 'DEMO-B'}, line('1100', credit=3)])
    r = db.call('ann', 'fin_post_journal', doc, check=False)
    assert r.returncode != 0 and 'posted with fin_post_intercompany' in r.stderr
    req = recharge(4)
    req['companies'][0]['lines'][0]['intercompany_company'] = 'HOLD'      # stripped: the profile names the partner
    out = db.call('ann', 'fin_post_intercompany', req)
    assert db.val(f"""select count(*) from journal_line l join journal j on j.id = l.journal_id
                      where j.intercompany_group_id = '{out['intercompany_group_id']}' and l.intercompany_company_id = '{HOLD}'""") == '0'


def test_an_intercompany_group_is_reversed_together(db):
    out = db.call('ann', 'fin_post_intercompany', recharge(50))
    one = out['journals'][0]['journal_id']
    r = db.as_person('ann', f"select fin_reverse_journal('{one}', 'wrong')", check=False)
    assert r.returncode != 0 and 'fin_reverse_intercompany' in r.stderr
    rev = db.as_person('ann', f"select fin_reverse_intercompany('{out['intercompany_group_id']}', 'Recharged twice')")
    assert len(rev['journals']) == 2 and rev['intercompany_group_id']
    again = db.as_person('ann', f"select fin_reverse_intercompany('{out['intercompany_group_id']}', 'Recharged twice')")
    assert again['intercompany_group_id'] == rev['intercompany_group_id'] and all(j['duplicate'] for j in again['journals'])
    assert db.val(f"""select count(*) from journal where intercompany_group_id = '{rev['intercompany_group_id']}'
                      and reverses_journal_id in (select id from journal where intercompany_group_id = '{out['intercompany_group_id']}')""") == '2'
    r = db.as_person('carl', f"select fin_reverse_intercompany('{out['intercompany_group_id']}', 'x')", check=False)
    assert r.returncode != 0 and 'that you can reverse' in r.stderr
