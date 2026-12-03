"""PSA-006: every project has a budget, actuals and margin page on one actuals ledger. The owner views agree with a
checked-in hand calculation for three seeded projects; the ledger refuses UPDATE, DELETE and TRUNCATE for every role
and a correction is a reversing row; amending a budget adds a version and the old baseline is still reportable as of
its date; a project manager sees standard (role band) cost, never a person's cost rate; every view defines its metrics
in its comment; and get_project_health says how the margin moved, why, and what to do.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_project_financials.py -q
Skipped when no Postgres server answers.
"""
import csv
import json
import os
import subprocess
from decimal import Decimal

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_financials_test_{os.getpid()}'
EXPECTED = os.path.join(os.path.dirname(__file__), 'fixtures', 'project_financials_expected.csv')
AS_OF = '2026-10-25'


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


def pm(code):
    return q(f"select manager_person_id from project where code = '{code}'")


def health(person, code, as_of=AS_OF):
    return json.loads(as_person(person, f"select get_project_health('{project(code)}', date '{as_of}')"))


W = {}


@pytest.fixture(scope='module')
def w():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        W['admin'] = with_role('PSA-0022', 'billing_admin')
        # Someone who bills every project and may see everyone's pay: the only caller who gets actual cost.
        W['finance'] = with_role('PSA-0021', 'billing_admin')
        with_role('PSA-0021', 'hr_admin')
        yield W
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_owner_views_match_the_hand_calculation(w):
    with open(EXPECTED, newline='') as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 3
    for want in rows:
        got = q(f"select row_to_json(f) from v_project_financials f where project_code = '{want['project_code']}'")
        got = json.loads(got)
        for col, value in want.items():
            if col in ('project_code', 'working'):
                continue
            assert Decimal(str(got[col])) == Decimal(value), (want['project_code'], col, got[col], value)
    # Customer and practice roll-ups are the sums of their projects.
    assert q("select sum(revenue) = (select sum(revenue) from v_project_financials) from v_customer_financials") == 't'
    assert q("select sum(margin) = (select sum(margin) from v_project_financials) from v_practice_financials") == 't'
    # The owner reports carry actual cost, so people do not read them.
    refused(session(pm('PRJ-001'), 'select count(*) from v_project_financials'), 'permission denied')


def test_the_ledger_refuses_update_delete_and_truncate_for_every_role(w):
    row = q(f"select id from project_transaction where project_id = '{project('PRJ-004')}' order by txn_date, id limit 1")
    for sql, op in ((f"update project_transaction set quantity = 1 where id = '{row}'", 'UPDATE'),
                    (f"delete from project_transaction where id = '{row}'", 'DELETE'),
                    ('truncate project_transaction cascade', 'TRUNCATE')):
        refused(psql(sql), f'{op} is not allowed for any role')
        refused(session(w['admin'], sql), 'permission denied')
    # A correction is a new row that reverses the old one: a billing admin, as a person, with a reason, once.
    refused(session(pm('PRJ-004'), f"select reverse_project_transaction('{row}', 'Booked to the wrong project')"), 'a billing admin')
    refused(session(w['admin'], f"select reverse_project_transaction('{row}', 'Booked to the wrong project')", agent='psa-agent'),
            'a billing admin')
    refused(session(w['admin'], f"select reverse_project_transaction('{row}', '')"), 'give a reason')
    before = q(f"select hours from v_project_financials where project_code = 'PRJ-004'")
    qty, cost = q(f"select quantity || '|' || cost_amount from project_transaction where id = '{row}'").split('|')
    rid = as_person(w['admin'], f"select reverse_project_transaction('{row}', 'Booked to the wrong project')")
    assert q(f"select quantity = -{qty} and cost_amount = -{cost} and source_type = 'adjustment' and reverses_transaction_id = '{row}' "
             f"from project_transaction where id = '{rid}'") == 't'
    assert Decimal(q("select hours from v_project_financials where project_code = 'PRJ-004'")) == Decimal(before) - Decimal(qty)
    refused(session(w['admin'], f"select reverse_project_transaction('{row}', 'Again')"), 'duplicate key')
    refused(session(w['admin'], f"select reverse_project_transaction('{rid}', 'Undo the undo')"), 'no original ledger row')
    assert q(f"select count(*) from event_log where event_type = 'project_transaction.reversed' and subject_id = '{rid}'") == '1'


def test_amending_a_budget_adds_a_version_and_keeps_the_old_baseline_reportable(w):
    p = project('PRJ-003')
    lines = json.dumps([{'measure': 'hours', 'amount': 2000}, {'measure': 'revenue', 'amount': 240000},
                        {'measure': 'cost', 'amount': 90000}])
    refused(session(pm('PRJ-005'), f"select amend_budget('{p}', '{lines}', 'Change order 2', date '2026-10-20')"), 'manager or a billing admin')
    refused(session(pm('PRJ-003'), f"select amend_budget('{p}', '{lines}', 'Change order 2', date '2026-10-20')", agent='psa-agent'),
            'manager or a billing admin')
    refused(session(pm('PRJ-003'), f"select amend_budget('{p}', '[]', 'Change order 2', current_date)"), '1 to 500 lines')
    # Not on or before the current version's date (that would hide the baseline), and not far back or far ahead.
    refused(session(pm('PRJ-003'), f"select amend_budget('{p}', '{lines}', 'Far ahead', date '2999-01-01')"), 'a year from today')
    refused(session(pm('PRJ-003'), f"select amend_budget('{p}', '{lines}', 'Next quarter', current_date + 30)"), 'in the future')
    refused(session(pm('PRJ-003'), f"select amend_budget('{p}', '{lines}', 'Far back', current_date - 60)"), '31 days ago')
    # Version 1 dates from the project start; move it back in this throwaway database so a dated amendment fits today's window.
    q(f"alter table budget_version disable trigger trg_budget_version_fixed; "
      f"update budget_version set effective_from = current_date - 20 where project_id = '{p}'; "
      f"alter table budget_version enable trigger trg_budget_version_fixed")
    refused(session(pm('PRJ-003'), f"select amend_budget('{p}', '{lines}', 'Same day', current_date - 20)"), 'after the current one')
    as_person(pm('PRJ-003'), f"select amend_budget('{p}', '{lines}', 'Change order 2: extra data migration', current_date - 10)")
    # A billing admin may date one ahead; it is in force only from its date.
    lines4 = json.dumps([{'measure': 'hours', 'amount': 2400}])
    as_person(w['admin'], f"select amend_budget('{p}', '{lines4}', 'Phase 2 from next month', current_date + 30)")
    assert q(f"select count(*) from budget_version where project_id = '{p}'") == '3'
    now = health(pm('PRJ-003'), 'PRJ-003', q('select current_date'))['to_date']
    then = health(pm('PRJ-003'), 'PRJ-003', q('select current_date - 15'))['to_date']
    assert (now['budget_version'], Decimal(str(now['budget_hours']))) == (2, Decimal('2000'))
    assert (then['budget_version'], Decimal(str(then['budget_hours']))) == (1, Decimal('1687.50'))
    # Budget lines and versions never change.
    refused(psql(f"update project_budget_line set amount = 1 where project_id = '{p}'"), 'never change')
    refused(psql(f"delete from budget_version where project_id = '{p}'"), 'never change')
    assert q(f"select count(*) from event_log where event_type = 'project_budget.amended' and subject_id = '{p}'") == '2'
    later = health(pm('PRJ-003'), 'PRJ-003', q('select current_date + 30'))['to_date']
    assert (later['budget_version'], Decimal(str(later['budget_hours']))) == (3, Decimal('2400'))


def test_a_project_manager_sees_standard_cost_not_a_persons_cost_rate(w):
    p = project('PRJ-001')
    # One analyst's hour actually cost 999.99: the owner view shows it, the manager's page does not.
    worker = q(f"select employment_id from project_transaction where project_id = '{p}' and project_role_id = "
               f"(select id from project_role where name = 'Analyst') limit 1")
    q(f"insert into project_transaction (project_id, employment_id, project_role_id, source_type, txn_date, quantity, cost_amount, currency) "
      f"values ('{p}', '{worker}', (select id from project_role where name = 'Analyst'), 'time', date '2026-10-22', 1, 999.99, 'GBP')")
    assert Decimal(q("select cost from v_project_financials where project_code = 'PRJ-001'")) == Decimal('28612.50') + Decimal('999.99')
    mine = health(pm('PRJ-001'), 'PRJ-001')
    assert mine['cost_basis'] == 'standard' and Decimal(str(mine['to_date']['cost'])) == Decimal('28612.50') + Decimal('32')
    assert '999.99' not in json.dumps(mine)
    # A non-time row that names a person (say a contractor's supplier invoice) is left out at standard.
    q(f"insert into project_transaction (project_id, employment_id, source_type, txn_date, quantity, cost_amount, currency) "
      f"values ('{p}', '{worker}', 'supplier_invoice', date '2026-10-22', 1, 555.55, 'GBP')")
    mine = health(pm('PRJ-001'), 'PRJ-001')
    assert Decimal(str(mine['to_date']['cost'])) == Decimal('28612.50') + Decimal('32') and '555.55' not in json.dumps(mine)
    # Someone who may see every member's pay gets actual cost.
    theirs = health(w['finance'], 'PRJ-001')
    assert theirs['cost_basis'] == 'actual' and Decimal(str(theirs['to_date']['cost'])) == Decimal('28612.50') + Decimal('999.99') + Decimal('555.55')
    # People who neither run nor bill the project get nothing.
    refused(session(pm('PRJ-005'), f"select get_project_health('{p}', date '{AS_OF}')"), 'that you run or bill')


def test_each_view_defines_its_metrics_in_its_comment(w):
    full = q("select obj_description('v_project_financials'::regclass)")
    for words in ('utilisation_pct = billable_hours / hours', 'margin = revenue - cost', 'margin_pct', 'EAC inputs',
                  'etc_hours', 'eac_cost', 'eac_revenue'):
        assert words in full, words
    for view in ('v_customer_financials', 'v_practice_financials'):
        text = q(f"select obj_description('{view}'::regclass)")
        assert 'margin_pct = sum(margin) / sum(revenue)' in text and 'utilisation_pct = sum(billable_hours) / sum(hours)' in text
    assert q("select count(*) from pg_attribute a where a.attrelid in ('v_project_financials'::regclass, "
             "'v_customer_financials'::regclass, 'v_practice_financials'::regclass) and a.attnum > 0 "
             "and col_description(a.attrelid, a.attnum) is null") == '0'


def test_the_page_says_why_the_margin_moved_and_what_to_do(w):
    p = project('PRJ-007')
    senior = q("select id from project_role where name = 'Senior consultant'")
    task = q(f"select id from project_task where project_id = '{p}' order by name limit 1")
    who = q(f"select employment_id from project_transaction where project_id = '{p}' and project_role_id = '{senior}' limit 1")
    # In the last four weeks: 60 senior hours not billed (rework on one task) and 30 hours held with no rate.
    for day, hours, status, rule, rate in (('2026-10-20', 60, 'do_not_bill', 'not_billed', None),
                                           ('2026-10-21', 30, 'on_hold', 'none', None)):
        t = q(f"insert into project_transaction (project_id, task_id, employment_id, project_role_id, source_type, txn_date, quantity, "
              f"cost_amount, currency, is_billable) values ('{p}', '{task}', '{who}', '{senior}', 'time', date '{day}', {hours}, "
              f"{hours * 62}, 'GBP', {str(status != 'do_not_bill').lower()}) returning id")
        q(f"insert into billable_transaction (project_transaction_id, project_id, employment_id, txn_date, quantity, rate, amount, "
          f"currency, status, rate_rule) values ('{t}', '{p}', '{who}', date '{day}', {hours}, null, 0, 'GBP', '{status}', '{rule}')")
    h = health(pm('PRJ-007'), 'PRJ-007')
    assert h['margin_change_pts'] < 0
    drivers = [d['driver'] for d in h['drivers']]
    assert drivers[:2] == ['non_billable_share', 'no_rate'] or set(drivers[:3]) >= {'non_billable_share', 'no_rate'}
    impacts = [abs(Decimal(str(d['impact']))) for d in h['drivers']]
    assert impacts == sorted(impacts, reverse=True)
    actions = {a['action']: a['text'] for a in h['actions']}
    assert 'Senior consultant' in actions['add_rate'] and '30' in actions['add_rate']
    assert 'review_non_billable' in actions and '60' in actions['review_non_billable']
    assert 'draft_invoice' in actions
    # The same inputs give the same page.
    assert health(pm('PRJ-007'), 'PRJ-007') == h
