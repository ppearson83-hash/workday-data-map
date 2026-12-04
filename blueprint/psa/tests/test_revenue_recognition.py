"""PSA-008: revenue recognised on the schedule engine, with a contract asset and liability roll-forward.

A fixed fee billed up front and recognised straight line shows a contract liability that unwinds to zero by its end
date; time and materials recognised as delivered and billed in arrears shows a contract asset. Opening plus movements
equals closing for every line and month; billing does not move recognised revenue and recognition does not move
billing; a closed period is refused; only a human revenue accountant who drafted none of them approves; approval
sends one revenue.recognized journal through the outbox that balances; percent complete shows its inputs and equals
actual over EAC from the PSA-009 forecast.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_revenue_recognition.py -q
Skipped when no Postgres server answers.
"""
import json
import os
import subprocess
from decimal import Decimal

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_revenue_test_{os.getpid()}'


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB,
                           '-c', 'set search_path = psa, public', '-c', sql], capture_output=True, text=True)


def q(sql):
    r = psql(sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def emp(worker_number):
    return q(f"select id from employment where worker_number = '{worker_number}'")


def session(person_id, sql, agent=None):
    auth = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{person_id}' "
             f"returning auth_user_id").split('\n')[0]
    claims = {'sub': auth, **({'via_agent': agent} if agent else {})}
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB], capture_output=True, text=True,
                          input=f"""begin; set local role core_app; set local search_path = psa, public;
set local request.jwt.claims = '{json.dumps(claims)}';
{sql};
commit;""")


def as_person(person_id, sql, agent=None):
    r = session(person_id, sql, agent)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def with_role(worker, role):
    q(f"insert into position (public_id, status) values ('POS-{worker}', 'filled') on conflict do nothing")
    q(f"update assignment set position_id = (select id from position where public_id = 'POS-{worker}') "
      f"where employment_id = '{emp(worker)}' and upper_inf(recorded_during)")
    q(f"insert into role_assignment (position_id, role_code, scope) select a.position_id, '{role}', 'all' "
      f"from assignment a where a.employment_id = '{emp(worker)}' and a.valid_during @> current_date "
      f"and upper_inf(a.recorded_during)")
    return q(f"select person_id from employment where worker_number = '{worker}'")


def project(code):
    return q(f"select id from project where code = '{code}'")


def line_of(code):
    return q(f"select id from contract_line where project_id = (select id from project where code = '{code}') "
             f"order by line_number limit 1")


def contract_of(code):
    return q(f"select contract_id from project where code = '{code}'")


def invoice(w, code, through, dated):
    """Draft, approve and date an invoice (the seed has no invoice history, so it is dated as if approved then)."""
    inv = as_person(w['admin'], f"select draft_invoice('{project(code)}', null, date '{through}')")
    as_person(w['approver'], f"select approve_invoice('{inv}')")
    q(f"set session_replication_role = replica; update invoice set invoice_date = date '{dated}' where id = '{inv}'")
    return inv


def recognise(w, contract, day, by=None):
    out = json.loads(as_person(by or w['admin'], f"select recognize_revenue('{contract}', date '{day}', true)"))
    return out


def approve(w, contract, day, by=None):
    return json.loads(as_person(by or w['ra'], f"select decide_revenue('{contract}', date '{day}', true)"))


def rollforward(w, contract, frm='2026-08-01', to='2026-11-30'):
    rows = as_person(w['ra'], f"select row_to_json(r) from get_revenue_rollforward('{contract}', date '{frm}', date '{to}') r")
    return [json.loads(x) for x in rows.split('\n') if x]


def money(x):
    return Decimal(str(x))


W = {}


@pytest.fixture(scope='module')
def w():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        W['admin'] = with_role('PSA-0022', 'billing_admin')
        W['approver'] = with_role('PSA-0023', 'invoice_approver')
        W['ra'] = with_role('PSA-0024', 'revenue_accountant')
        W['ra2'] = with_role('PSA-0021', 'revenue_accountant')
        W['contract'] = contract_of('PRJ-002')
        # Time and materials on PRJ-002, recognised as delivered and billed in arrears.
        W['tm'] = line_of('PRJ-002')
        q(f"update contract_line set revenue_treatment = 'as_delivered' where id = '{W['tm']}'")
        # A fixed fee of 9,100 on PRJ-004 (same contract) from 1 September to 30 November (91 days, 100 a day),
        # billed in full up front and recognised straight line.
        q("update project set billing_type = 'mixed' where code = 'PRJ-004'")
        W['ff'] = q(f"insert into contract_line (contract_id, line_number, line_type, project_id, amount, revenue_treatment, "
                    f"start_date, end_date) values ('{W['contract']}', 5, 'fixed_fee', '{project('PRJ-004')}', 9100, "
                    f"'straight_line', date '2026-09-01', date '2026-11-30') returning id").split('\n')[0]
        q("with t as (insert into schedule_template (code, name) values ('UPFRONT', 'All up front') returning id) "
          "insert into schedule_template_line (template_id, seq, share, offset_months) select id, 1, 1, 0 from t")
        as_person(W['admin'], f"select generate_schedule('billing', '{W['ff']}', 'UPFRONT', date '2026-09-01')")
        as_person(W['admin'], f"select release_due_installments('{project('PRJ-004')}', date '2026-09-01')")
        W['ff_invoice'] = invoice(W, 'PRJ-004', '2026-09-01', '2026-09-01')
        W['tm_invoice'] = invoice(W, 'PRJ-002', '2026-09-30', '2026-10-05')
        yield W
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_a_dry_run_writes_nothing_and_an_agent_only_dry_runs(w):
    c = w['contract']
    out = json.loads(as_person(w['admin'], f"select recognize_revenue('{c}', date '2026-09-15')", agent='psa-agent'))
    lines = {l['contract_line_id']: l for l in out['lines']}
    assert out['period_start'] == '2026-09-01' and out['period_end'] == '2026-09-30' and out['applied'] is False
    assert money(lines[w['tm']]['amount']) == Decimal('43200.00') and lines[w['tm']]['method'] == 'as_delivered'
    assert money(lines[w['ff']]['amount']) == Decimal('3000.00') and lines[w['ff']]['inputs']['days_to_period_end'] == 30
    assert 'not recognised here' in lines[line_of('PRJ-001')]['skipped']
    assert q("select count(*) from revenue_recognition") == '0'
    refused(session(w['admin'], f"select recognize_revenue('{c}', date '2026-09-15', true)", agent='psa-agent'), 'a person drafts it')
    # Not a revenue accountant or billing admin: one refusal, also for a contract that does not exist.
    pm = q("select manager_person_id from project where code = 'PRJ-002'")
    refused(session(pm, f"select recognize_revenue('{c}', date '2026-09-15')"), 'whose revenue you may draft')
    refused(session(w['admin'], "select recognize_revenue(gen_random_uuid(), date '2026-09-15')"), 'whose revenue you may draft')
    refused(session(w['admin'], f"select recognize_revenue('{c}', current_date)"), 'has not ended yet')


def test_only_a_human_revenue_accountant_who_drafted_none_approves(w):
    c = w['contract']
    recognise(w, c, '2026-09-30')
    refused(session(w['ra'], f"select decide_revenue('{c}', date '2026-09-30', true)", agent='psa-agent'), 'only a revenue accountant')
    refused(session(w['admin'], f"select decide_revenue('{c}', date '2026-09-30', true)"), 'only a revenue accountant')
    refused(session(w['approver'], f"select decide_revenue('{c}', date '2026-09-30', true)"), 'only a revenue accountant')
    # A revenue accountant who drafted it may not decide it.
    other = contract_of('PRJ-005')
    q(f"update contract_line set revenue_treatment = 'straight_line', amount = 3000, start_date = date '2026-09-01', "
      f"end_date = date '2026-11-29' where id = '{line_of('PRJ-005')}'")
    recognise(w, other, '2026-09-30', by=w['ra'])
    refused(session(w['ra'], f"select decide_revenue('{other}', date '2026-09-30', true)"), 'nobody decides revenue they drafted')
    refused(session(w['ra2'], f"select decide_revenue('{other}', date '2026-09-30', false)"), 'give a reason')
    assert json.loads(as_person(w['ra2'], f"select decide_revenue('{other}', date '2026-09-30', false, 'Wrong dates')"))['rejected'] == 1
    q(f"update contract_line set revenue_treatment = 'as_billed', amount = null where id = '{line_of('PRJ-005')}'")
    # The rows themselves are out of reach of the application role, and drafted figures never change.
    refused(session(w['ra'], "select count(*) from revenue_recognition"), 'permission denied')
    refused(psql("update revenue_recognition set amount = amount + 1 where status = 'draft'"), 'drafted figures never change')
    refused(psql("delete from revenue_recognition"), 'never deleted')


def test_approval_sends_one_balanced_reclassification_through_the_outbox(w):
    c = w['contract']
    out = approve(w, c, '2026-09-30')
    assert out['approved'] == 2 and out['event_id'] is not None
    env = json.loads(q(f"select payload from outbox where topic = 'revenue.recognized' and event_id = {out['event_id']}"))
    assert env['type'] == 'revenue.recognized' and env['source'] == '/psa/revenue' and env['specversion'] == '1.0'
    d = env['data']
    assert d['document']['kind'] == 'revenue' and d['document']['id'] == out['batch_id'] and d['accounting_date'] == '2026-09-30'
    debit = sum(money(l['amount']) for l in d['lines']
                if (l['entry'], l['direction']) in (('contract_asset', 'increase'), ('contract_liability', 'decrease'), ('revenue', 'decrease')))
    credit = sum(money(l['amount']) for l in d['lines']) - debit
    assert debit == credit
    got = {(l['contract_line'], l['entry'], l['direction']): money(l['amount']) for l in d['lines']}
    # T&M: delivered 43,200, nothing billed yet: a contract asset. Fixed fee: billed 9,100 up front (posted to revenue
    # by the invoice), 3,000 earned: 6,100 moves from revenue to the contract liability.
    assert got == {(2, 'contract_asset', 'increase'): Decimal('43200.00'), (2, 'revenue', 'increase'): Decimal('43200.00'),
                   (5, 'contract_liability', 'increase'): Decimal('6100.00'), (5, 'revenue', 'decrease'): Decimal('6100.00')}
    assert all(l['dimensions']['project'] in ('PRJ-002', 'PRJ-004') for l in d['lines'])
    ev = q(f"select event_type || ' ' || subject_type || ' ' || (actor_person_id = '{w['ra']}') from event_log where id = {out['event_id']}")
    assert ev == 'revenue.recognized customer_contract true'
    # Approved revenue moved the fixed fee's September installment out of 'scheduled'; T&M gained a due installment.
    assert q(f"select string_agg(i.amount || ':' || i.status, ' ' order by i.seq) from schedule_installment i join schedule s "
             f"on s.id = i.schedule_id where s.contract_line_id = '{w['ff']}' and s.kind = 'revenue'") == \
        '3000.00:due 3100.00:scheduled 3000.00:scheduled'
    assert q(f"select string_agg(i.amount || ':' || i.status, ' ') from schedule_installment i join schedule s "
             f"on s.id = i.schedule_id where s.contract_line_id = '{w['tm']}' and s.kind = 'revenue'") == '43200.00:due'


def test_fixed_fee_up_front_unwinds_a_liability_and_arrears_billing_builds_an_asset(w):
    c = w['contract']
    recognise(w, c, '2026-10-31')
    approve(w, c, '2026-10-31')
    nov = recognise(w, c, '2026-11-30')
    assert [l.get('skipped') for l in nov['lines'] if l['contract_line_id'] == w['tm']] == ['nothing to recognise']
    approve(w, c, '2026-11-30', by=w['ra2'])
    rf = rollforward(w, c)
    ff = {r['period_end']: r for r in rf if r['contract_line_id'] == w['ff']}
    assert [money(ff[m]['contract_liability']) for m in ('2026-08-31', '2026-09-30', '2026-10-31', '2026-11-30')] == \
        [0, Decimal('6100.00'), Decimal('3000.00'), 0]
    assert [money(ff[m]['recognised']) for m in ('2026-09-30', '2026-10-31', '2026-11-30')] == \
        [Decimal('3000.00'), Decimal('3100.00'), Decimal('3000.00')]
    assert all(money(r['contract_asset']) == 0 for r in ff.values())
    tm = {r['period_end']: r for r in rf if r['contract_line_id'] == w['tm']}
    assert money(tm['2026-09-30']['contract_asset']) == Decimal('43200.00')
    assert money(tm['2026-10-31']['billed']) == Decimal('43200.00') and money(tm['2026-10-31']['contract_asset']) == Decimal('40800.00')
    assert all(money(r['contract_liability']) == 0 for r in tm.values())


def test_opening_plus_movements_equals_closing_everywhere(w):
    rf = rollforward(w, w['contract'], '2026-07-01', '2026-12-31')
    assert len(rf) == 5 * 6
    assert [r for r in rf if money(r['difference']) != 0] == []
    by_line = {}
    for r in rf:
        by_line.setdefault(r['contract_line_id'], []).append(r)
    for rows in by_line.values():
        for a, b in zip(rows, rows[1:]):
            assert money(a['closing']) == money(b['opening'])
        for r in rows:
            assert money(r['closing']) == money(r['contract_asset']) - money(r['contract_liability'])
    # Closing is also what the two books say independently: approved revenue less approved billing, per line.
    for line, rows in by_line.items():
        books = q(f"select (select coalesce(sum(amount), 0) from revenue_recognition where contract_line_id = '{line}' and status = 'approved') "
                  f"- (select coalesce(sum(l.amount), 0) from invoice_line l join invoice i on i.id = l.invoice_id "
                  f"where l.contract_line_id = '{line}' and i.status in ('approved', 'credited'))")
        assert money(rows[-1]['closing']) == Decimal(books)


def test_billing_does_not_move_revenue_and_revenue_does_not_move_billing(w):
    c = w['contract']
    revenue = q("select sum(amount) from revenue_recognition where status = 'approved'")
    before = rollforward(w, c)
    invoice(w, 'PRJ-002', '2026-10-31', '2026-11-10')
    after = rollforward(w, c)
    assert q("select sum(amount) from revenue_recognition where status = 'approved'") == revenue
    assert [r['recognised'] for r in after] == [r['recognised'] for r in before]
    tm_nov = [r for r in after if r['contract_line_id'] == w['tm'] and r['period_end'] == '2026-11-30'][0]
    assert money(tm_nov['billed']) == Decimal('40800.00') and money(tm_nov['contract_asset']) == 0
    # And recognising revenue never touched an invoice or a billable row.
    assert q("select count(*) from invoice where status = 'approved' and reverses_invoice_id is null") == '3'
    assert q(f"select count(*) from billable_transaction where contract_line_id = '{w['ff']}'") == '1'


def test_a_closed_period_is_refused(w):
    c = w['contract']
    # A later period is approved, so September is closed for this contract.
    refused(session(w['admin'], f"select recognize_revenue('{c}', date '2026-09-30')"), 'a later period of this contract')
    refused(session(w['ra'], f"select decide_revenue('{c}', date '2026-10-31', true)"), 'a later period of this contract')
    # When Finance runs beside PSA, its closed period refuses too (a minimal fiscal_period stands in for Finance here).
    other = contract_of('PRJ-009')
    q(f"update contract_line set revenue_treatment = 'as_delivered' where id = '{line_of('PRJ-009')}'")
    q("create table public.fiscal_period (company_id uuid, starts_on date, ends_on date, status text)")
    try:
        q("insert into public.fiscal_period select company_id, date '2026-09-01', date '2026-09-30', 'closed' "
          f"from customer_contract where id = '{other}'")
        refused(session(w['admin'], f"select recognize_revenue('{other}', date '2026-09-30')"), 'closed in Finance')
        assert json.loads(as_person(w['admin'], f"select recognize_revenue('{other}', date '2026-10-31')"))['period_end'] == '2026-10-31'
    finally:
        q("drop table public.fiscal_period")


def test_percent_complete_shows_its_inputs_and_is_actual_over_eac(w):
    other = contract_of('PRJ-013')
    line = line_of('PRJ-013')
    q(f"update contract_line set revenue_treatment = 'percent_complete', amount = 150000, "
      f"attributes = attributes || '{{\"percent_complete_basis\": \"hours\"}}' where id = '{line}'")
    out = json.loads(as_person(w['ra'], f"select recognize_revenue('{other}', date '2026-10-31')"))
    got = [l for l in out['lines'] if l['contract_line_id'] == line][0]
    f = json.loads(q(f"select forecast_figures('{project('PRJ-013')}', date '2026-10-31', 'standard', "
                     f"forecast_plan('{project('PRJ-013')}', date '2026-10-31'))"))
    done, eac = Decimal(str(f['actual']['hours'])), Decimal(str(f['eac']['hours']))
    assert got['method'] == 'percent_complete' and got['inputs']['basis'] == 'hours' and got['inputs']['cost_basis'] == 'standard'
    assert money(got['inputs']['actual_to_date']) == done and money(got['inputs']['eac']) == eac
    assert money(got['amount']) == (Decimal(150000) * done / eac).quantize(Decimal('0.01'))
    assert Decimal(0) < money(got['inputs']['percent_complete']) < Decimal(100)
    # Cost basis is the default, and reads standard cost only.
    q(f"update contract_line set attributes = attributes - 'percent_complete_basis' where id = '{line}'")
    out = json.loads(as_person(w['ra'], f"select recognize_revenue('{other}', date '2026-10-31')"))
    got = [l for l in out['lines'] if l['contract_line_id'] == line][0]
    assert got['inputs']['basis'] == 'cost' and money(got['inputs']['eac']) == Decimal(str(f['eac']['cost']))


def test_readers_see_the_rollforward_and_others_do_not(w):
    c = w['contract']
    assert len(rollforward(w, c)) == 20
    assert as_person(w['approver'], f"select count(*) from get_revenue_rollforward('{c}', date '2026-09-01', date '2026-09-30')") == '5'
    outsider = q("select manager_person_id from project where code = 'PRJ-002'")
    refused(session(outsider, f"select count(*) from get_revenue_rollforward('{c}', date '2026-09-01', date '2026-09-30')"),
            'whose revenue you may see')


def test_a_manager_does_not_approve_revenue_they_steer_and_a_change_order_still_amends_percent_complete(w):
    # A fixed fee of 100,000 recognised by percent complete on PRJ-017, whose manager is (for this test) a revenue accountant.
    pid, other = project('PRJ-017'), contract_of('PRJ-017')
    q(f"update project set billing_type = 'mixed', manager_person_id = '{w['ra2']}' where id = '{pid}'")
    line = q(f"insert into contract_line (contract_id, line_number, line_type, project_id, amount, revenue_treatment, start_date, "
             f"end_date) values ('{other}', 9, 'fixed_fee', '{pid}', 100000, 'percent_complete', date '2026-09-07', "
             f"date '2026-12-18') returning id").split('\n')[0]
    sep = [l for l in recognise(w, other, '2026-09-30')['lines'] if l['contract_line_id'] == line][0]
    refused(session(w['ra2'], f"select decide_revenue('{other}', date '2026-09-30', true)"), 'you run a project')
    approve(w, other, '2026-09-30')
    # A change order raises the amount: the per-period revenue schedule does not block it, and October catches up.
    out = json.loads(as_person(w['admin'], f"select amend_line_amount('{line}', 120000, 'Change order 1', true)"))
    assert out['applied'] is True and out['schedules'] == []
    octo = [l for l in recognise(w, other, '2026-10-31')['lines'] if l['contract_line_id'] == line][0]
    pct = Decimal(str(octo['inputs']['percent_complete'])) / 100
    assert money(octo['inputs']['line_amount']) == Decimal(120000)
    assert money(octo['cumulative']) == (Decimal(120000) * Decimal(str(octo['inputs']['actual_to_date']))
                                         / Decimal(str(octo['inputs']['eac']))).quantize(Decimal('0.01'))
    assert money(octo['amount']) == money(octo['cumulative']) - money(sep['cumulative']) and 0 < pct < 1


def test_setting_rates_and_approving_revenue_is_a_toxic_pair(w):
    assert q("select duty_a || ' ' || duty_b from sod_rule where code = 'rate_card_and_revenue' and active") == \
        'create_rate_card approve_revenue'
    refused(psql(f"insert into role_assignment (position_id, role_code, scope) select position_id, 'revenue_accountant', 'all' "
                 f"from assignment where employment_id = '{emp('PSA-0022')}' and upper_inf(recorded_during)"), 'rate_card_and_revenue')
