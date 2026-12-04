"""FIN-014: versioned budgets, the position budget and budget against actual.

Reuses the FIN-007 fixture (DEMO-US, December 2026 open; acct holds finance_accountant, ctrl finance_controller).
Adds eight workers in DEMO-US: six in CC300 and two in CC100, each in a position, a hire in CC300 that starts on
15 December, a December payroll through the FIN-013 import, and position and operating budgets. Needs PGHOST.
"""
import hashlib
import json
import uuid

import pytest

from test_subledger_posting import CO, db, pid  # noqa: F401  (db is a fixture)

COMPANY_ORG = '5eed0000-0000-4000-8000-0000000000b1'
ORG = {'CC100': '5eed0000-0000-4000-8000-0000000000c0', 'CC300': '5eed0000-0000-4000-8000-0000000000c2'}
WORKERS = [('W-BV-%d' % i, 'CC300' if i < 6 else 'CC100', '2024-01-01') for i in range(8)] + [('W-BV-8', 'CC300', '2026-12-15')]


@pytest.fixture(scope='module')
def bv(db):
    for i, (w, cc, hired) in enumerate(WORKERS):
        e = str(uuid.uuid4())
        db.run(f"""
          insert into person (id, public_id, preferred_name, legal_name) values ('{e}', 'P-BV-{i}', '{w}', '{{"given":"{w}"}}');
          insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
            values ('{e}', '{e}', '{w}', 'employee', 'active', '{hired}');
          insert into position (id, public_id, status) values ('{e}', 'POS-BV-{i}', 'filled');
          with ev as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                      values ('worker.hired', 'employment', '{e}', 'seed') returning id)
          , a as (insert into assignment (employment_id, position_id, valid_during, event_id)
                  select '{e}', '{e}', daterange('{hired}', null), ev.id from ev)
          insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id)
            select '{e}', u, t, daterange('{hired}', null), ev.id from ev,
                   (values ('{COMPANY_ORG}'::uuid, 'company'), ('{ORG[cc]}'::uuid, 'cost_center')) v(u, t);""")
    db.run("""insert into position (public_id, status) values ('POS-BV-OPEN1', 'open'), ('POS-BV-OPEN2', 'open'),
                                                              ('POS-BV-FROZEN', 'frozen')""")
    # December payroll: 1000 gross, 100 employer tax, 50 pension each for the eight paid workers (not the 15 December hire).
    lines = [{'worker_number': w, 'gross': 1000.0, 'net': 750.0, 'employer_tax': 100.0, 'employer_pension': 50.0}
             for w, _, hired in WORKERS if hired < '2026-12-01']
    p = {'company_code': 'DEMO-US', 'period_start': '2026-12-01', 'period_end': '2026-12-31', 'pay_date': '2026-12-31',
         'provider': 'Demo payroll', 'file_name': 'dec.csv', 'file_sha256': hashlib.sha256(b'fin014').hexdigest(),
         'trailer': {'records': len(lines), 'headcount': len(lines), 'gross': 1000.0 * len(lines), 'net': 750.0 * len(lines),
                     'employer_cost': 150.0 * len(lines)}, 'lines': lines}
    imp = json.loads(db.as_person('acct', f"select fin_payroll_import($j${json.dumps(p)}$j$::jsonb)").stdout)
    db.bv_before_payroll = db.run("select now()")
    db.as_person('acct', f"select fin_payroll_post('{imp['import_id']}', false)")
    db.run(f"insert into role_assignment (position_id, role_code, scope) values ('{pid('ctrl')}', 'payroll_admin', 'all')")
    return db


def budget(kind, lines, reason='Plan 2026', name=None):
    return {'company_code': 'DEMO-US', 'name': name or f'FY2026 {kind}', 'fiscal_year': 2026, 'kind': kind,
            'reason': reason, 'lines': lines}


def positions(amount):
    rows = [{'position': f'POS-BV-{i}', 'period': 12, 'cost_center': cc, 'fte': 1, 'amount': amount}
            for i, (_, cc, _) in enumerate(WORKERS)]
    return rows + [{'position': 'POS-BV-OPEN1', 'period': 12, 'cost_center': 'CC300', 'fte': 1, 'amount': amount},
                   {'position': 'POS-BV-OPEN2', 'period': 12, 'cost_center': 'CC100', 'fte': 0.5, 'amount': amount / 2},
                   {'position': 'POS-BV-FROZEN', 'period': 12, 'cost_center': 'CC300', 'fte': 1, 'amount': amount}]


def set_budget(db, who, p, dry=False, check=True, agent=None):
    r = db.as_person(who, f"select fin_budget_set($j${json.dumps(p)}$j$::jsonb, {str(dry).lower()})", check=check, agent=agent)
    return json.loads(r.stdout) if r.returncode == 0 else r


def bva(db, who='ctrl', known_at='now()', on='null'):
    r = db.as_person(who, f"""select coalesce(json_agg(to_json(x)), '[]') from fin_budget_vs_actual('{CO}', 2026, 12, {known_at}, {on}) x""")
    return {row['cost_center']: row for row in json.loads(r.stdout)}


def test_only_a_finance_controller_records_a_budget_and_an_agent_only_dry_runs(bv):
    p = budget('position', positions(1200))
    r = set_budget(bv, 'acct', p, check=False)
    assert r.returncode != 0 and 'finance controller' in r.stderr
    r = set_budget(bv, 'ctrl', p, agent='planning-agent', check=False)
    assert r.returncode != 0 and 'agent can dry-run' in r.stderr
    dry = set_budget(bv, 'ctrl', p, dry=True, agent='planning-agent')
    assert dry['errors'] == [] and dry['version'] == 1 and dry['lines'] == 12
    bad = budget('position', positions(1200) + [{'position': 'POS-NONE', 'period': 12, 'cost_center': 'CC999', 'fte': 1, 'amount': -1},
                                                 {'position': 'POS-BV-0', 'period': 12, 'cost_center': 'CC300', 'fte': 1, 'amount': 1}])
    errs = set_budget(bv, 'ctrl', bad, dry=True)['errors']
    assert any('no position POS-NONE' in e for e in errs) and any('CC999 is not a cost center' in e for e in errs)
    assert any('listed twice' in e for e in errs) and any('amount 0 or more' in e for e in errs)
    assert bv.run("select count(*) from budget") == '0'


def test_a_budget_change_is_a_new_version_and_the_earlier_one_still_reports(bv):
    v1 = set_budget(bv, 'ctrl', budget('position', positions(1200)))
    bv.bv_v1_at = bv.run("select clock_timestamp()")
    set_budget(bv, 'ctrl', budget('operating', [{'account': '6400', 'period': 12, 'cost_center': 'CC100', 'amount': 500}]))
    v2 = set_budget(bv, 'ctrl', budget('position', positions(1300), reason='Pay rise from December'))
    assert (v1['version'], v2['version']) == (1, 2) and v1['budget_id'] == v2['budget_id']
    old = bv.as_person('ctrl', f"select sum(amount) from fin_budget_lines('{v1['budget_id']}', 1)").stdout.strip()
    new = bv.as_person('ctrl', f"select sum(amount) from fin_budget_lines('{v1['budget_id']}')").stdout.strip()
    assert float(old) == 1200 * 11 + 600 and float(new) == 1300 * 11 + 650
    r = bv.run(f"update fin_position_budget set amount = 0 where budget_id = '{v1['budget_id']}'", check=False)
    assert r.returncode != 0 and 'new version' in r.stderr
    assert bv.run("select count(*) from event_log where event_type = 'finance.budget_versioned'") == '3'
    # As known before the change, the report shows version 1.
    then = bva(bv, known_at=f"'{bv.bv_v1_at}'")
    assert then['CC300']['position_version'] == 1 and float(then['CC300']['budget_people_cost']) == 1200 * 9
    now = bva(bv)
    assert now['CC300']['position_version'] == 2 and float(now['CC300']['budget_people_cost']) == 1300 * 9


def test_positions_and_headcount_match_hr(bv):
    rows = bva(bv)
    cc300, cc100 = rows['CC300'], rows['CC100']
    # CC300: seven workers' positions filled (one hired 15 December), one open, one frozen. CC100: two filled, one open.
    assert (cc300['budget_positions'], cc300['filled'], cc300['open'], cc300['frozen']) == (9, 7, 1, 1)
    assert (cc100['budget_positions'], cc100['filled'], cc100['open'], cc100['frozen']) == (3, 2, 1, 0)
    assert float(cc100['budget_fte']) == 2.5
    hr = dict(r.split('|') for r in bv.run(f"""
        select dv.code || '|' || count(*) from rpt_headcount_on('2026-12-31', now()) h
          join org_unit cu on cu.id = h.company_id and cu.company_id = '{CO}'
          join dimension_value dv on dv.dimension_type = 'cost_center' and dv.org_unit_id = h.cost_center_id
         group by dv.code""").splitlines())
    assert {k: str(v['headcount']) for k, v in rows.items() if k in hr} == hr == {'CC300': '7', 'CC100': '2'}
    # On 10 December the 15 December hire is not yet counted, and that position is open.
    early = bva(bv, on="'2026-12-10'")
    assert early['CC300']['headcount'] == 6 and (early['CC300']['filled'], early['CC300']['open']) == (6, 2)


def test_actual_people_cost_is_the_payroll_journals_and_as_of_returns_what_was_known(bv):
    rows = bva(bv)
    journals = dict(r.split('|') for r in bv.run(f"""
        select l.dimensions ->> 'cost_center' || '|' || sum(l.debit - l.credit) from journal j join journal_line l on l.journal_id = j.id
          join ledger_account a on a.id = l.ledger_account_id
         where j.company_id = '{CO}' and j.journal_source = 'payroll' and a.account_type = 'expense' group by l.dimensions ->> 'cost_center'""").splitlines())
    assert {k: float(v) for k, v in journals.items()} == {'CC300': 6 * 1150.0, 'CC100': 2 * 1150.0}
    assert {k: float(rows[k]['actual_people_cost']) for k in journals} == {k: float(v) for k, v in journals.items()}
    # Before the payroll was posted it was not known.
    before = bva(bv, known_at=f"'{bv.bv_before_payroll}'")
    assert float(before['CC300']['actual_people_cost']) == 0


def test_a_cost_center_under_five_people_hides_pay_from_a_reader_without_the_compensation_grant(bv):
    acct = bva(bv, who='acct')
    assert acct['CC100']['cost_suppressed'] and acct['CC100']['actual_people_cost'] is None
    assert acct['CC100']['budget_people_cost'] is None and acct['CC100']['actual_amount'] is None
    assert acct['CC100']['headcount'] == 2
    # Complementary: with CC100 hidden, CC300 would give it away against the company's payroll total, so it hides too.
    assert acct['CC300']['cost_suppressed'] and acct['CC300']['actual_people_cost'] is None and acct['CC300']['headcount'] == 7
    ctrl = bva(bv, who='ctrl')      # ctrl holds payroll_admin, the compensation grant
    assert not ctrl['CC100']['cost_suppressed'] and float(ctrl['CC100']['actual_people_cost']) == 2 * 1150.0
    r = bv.as_person('buyer', f"select * from fin_budget_vs_actual('{CO}', 2026, 12)", check=False)
    assert r.returncode != 0 and 'finance_accountant or finance_controller' in r.stderr


def test_a_filled_positions_budgeted_cost_shows_only_with_the_incumbents_pay_grant_and_the_read_is_logged(bv):
    b = bv.run("select id from budget where kind = 'position'")
    q = f"select position_public_id || '|' || coalesce(amount::text, 'hidden') from fin_budget_lines('{b}') order by 1"
    acct = dict(r.split('|') for r in bv.as_person('acct', q).stdout.split())
    assert acct['POS-BV-0'] == 'hidden' and acct['POS-BV-8'] == 'hidden'
    assert float(acct['POS-BV-OPEN1']) == 1300 and float(acct['POS-BV-FROZEN']) == 1300
    before = int(bv.run("select count(*) from read_log where class = 'compensation'"))
    ctrl = dict(r.split('|') for r in bv.as_person('ctrl', q).stdout.split())
    assert float(ctrl['POS-BV-0']) == 1300
    assert int(bv.run("select count(*) from read_log where class = 'compensation'")) >= before + 9


def test_a_reader_who_may_read_every_other_cost_center_still_gets_a_complement_hidden(bv):
    # acct_us may read the pay of CC300's people (payroll_admin on its org unit) but not CC100's.
    bv.run(f"""insert into role_assignment (position_id, role_code, scope, org_unit_id)
                 values ('{pid('acct_us')}', 'payroll_admin', 'org', '{ORG['CC300']}')""")
    ids = [bv.run(f"select id from employment where worker_number = '{w}'") for w in ('W-BV-0', 'W-BV-7')]
    can = bv.as_person('acct_us', f"select core_can_employment_read('{ids[0]}', 'compensation') || ',' || "
                                  f"core_can_employment_read('{ids[1]}', 'compensation')").stdout.strip()
    assert can == 'true,false'
    rows = bva(bv, who='acct_us')
    assert rows['CC100']['cost_suppressed'] and rows['CC300']['cost_suppressed']
    assert rows['CC300']['actual_people_cost'] is None
