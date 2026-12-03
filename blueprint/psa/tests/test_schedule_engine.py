"""PSA-007: the schedule engine, first slice. A fixed-fee contract line gets a billing schedule from a template whose
installments sum exactly to the line amount; completing a milestone makes its installment due and visible in
get_unbilled, once; amending the line amount re-projects only the installments still scheduled, with a dry-run diff;
and the same code path generates a revenue schedule, because the engine tables carry a kind and nothing
billing-specific.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_schedule_engine.py -q
Skipped when no Postgres server answers.
"""
import json
import os
import subprocess
from decimal import Decimal

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_schedule_test_{os.getpid()}'
START = '2026-01-01'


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
    """Run sql as a signed-in person through the app role (core_app with token claims)."""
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
    q(f"insert into position (public_id, status) values ('POS-{worker}', 'filled')")
    q(f"update assignment set position_id = (select id from position where public_id = 'POS-{worker}') "
      f"where employment_id = '{emp(worker)}' and upper_inf(recorded_during)")
    q(f"insert into role_assignment (position_id, role_code, scope) select a.position_id, '{role}', 'all' "
      f"from assignment a where a.employment_id = '{emp(worker)}' and a.valid_during @> current_date "
      f"and upper_inf(a.recorded_during)")
    return q(f"select person_id from employment where worker_number = '{worker}'")


def fixed_line(code, number, amount):
    return q(f"insert into contract_line (contract_id, line_number, line_type, project_id, amount, start_date) "
             f"select cl.contract_id, {number}, 'fixed_fee', p.id, {amount}, date '{START}' from project p "
             f"join contract_line cl on cl.project_id = p.id where p.code = '{code}' limit 1 returning id").split('\n')[0]


def milestone(code, name, end):
    return q(f"insert into project_task (project_id, name, is_milestone, end_date) select id, '{name}', true, date '{end}' "
             f"from project where code = '{code}' returning id").split('\n')[0]


def installments(line, kind='billing'):
    return q(f"select string_agg(i.amount::text || ':' || i.status, ' ' order by i.seq) from schedule_installment i "
             f"join schedule s on s.id = i.schedule_id where s.contract_line_id = '{line}' and s.kind = '{kind}'").split(' ')


W = {}


@pytest.fixture(scope='module')
def w():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        W['admin'] = with_role('PSA-0022', 'billing_admin')
        W['pm'] = q("select manager_person_id from project where code = 'PRJ-020'")
        W['outsider'] = q("select person_id from employment where worker_number = 'PSA-0030'")
        W['project'] = q("select id from project where code = 'PRJ-020'")
        # Mixed: PRJ-020 bills its hours by time and these fixed lines by schedule.
        q("update project set billing_type = 'mixed' where code = 'PRJ-020'")
        W['quarterly'] = fixed_line('PRJ-020', 91, '1000.01')
        W['m'] = [milestone('PRJ-020', f'Milestone {k}', f'2026-0{k + 2}-28') for k in (1, 2, 3)]
        W['by_milestone'] = fixed_line('PRJ-020', 92, '5000.00')
        yield W
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_four_installments_sum_exactly_to_the_line_amount_with_rounding(w):
    # 1000.01 in four quarters: three of 250.00 and the last takes the cent.
    as_person(w['admin'], f"select generate_schedule('billing', '{w['quarterly']}', 'FOUR_QUARTERLY', date '{START}')")
    assert installments(w['quarterly']) == ['250.00:scheduled', '250.00:scheduled', '250.00:scheduled', '250.01:scheduled']
    assert q(f"select sum(i.amount) = cl.amount from schedule_installment i join schedule s on s.id = i.schedule_id "
             f"join contract_line cl on cl.id = s.contract_line_id where cl.id = '{w['quarterly']}' group by cl.amount") == 't'
    assert q(f"select string_agg(i.planned_date::text, ' ' order by i.seq) from schedule_installment i join schedule s "
             f"on s.id = i.schedule_id where s.contract_line_id = '{w['quarterly']}'") == \
        '2026-01-01 2026-04-01 2026-07-01 2026-10-01'
    # A third split: 100.00 by 1/1/1 is 33.33, 33.33, 33.34.
    assert q("select schedule_split(100.00, array[1, 1, 1])") == '{33.33,33.33,33.34}'
    # One active billing schedule per line; agents and outsiders cannot generate.
    refused(session(w['admin'], f"select generate_schedule('billing', '{w['quarterly']}', 'FOUR_QUARTERLY', date '{START}')"),
            'ux_schedule_line_kind')
    refused(session(w['admin'], f"select generate_schedule('billing', '{w['by_milestone']}', 'FOUR_QUARTERLY', date '{START}')",
                    agent='psa-agent'), 'not an agent')
    refused(session(w['outsider'], f"select generate_schedule('billing', '{w['by_milestone']}', 'FOUR_QUARTERLY', date '{START}')"),
            'only the project')
    # Nobody selects the engine tables directly.
    refused(session(w['admin'], 'select count(*) from schedule_installment'), 'permission denied')
    # Not on a time-and-materials project, a cancelled line or for a time-and-materials line.
    tm = fixed_line('PRJ-019', 93, '800.00')
    refused(session(w['admin'], f"select generate_schedule('billing', '{tm}', 'FOUR_QUARTERLY', date '{START}')"), 'bills by time')
    cancelled = fixed_line('PRJ-020', 94, '700.00')
    q(f"update contract_line set status = 'cancelled' where id = '{cancelled}'")
    refused(session(w['admin'], f"select generate_schedule('billing', '{cancelled}', 'FOUR_QUARTERLY', date '{START}')"), 'only live lines')
    tml = q(f"select cl.id from contract_line cl join project p on p.id = cl.project_id where p.code = 'PRJ-020' "
            f"and cl.line_type = 'time_and_materials' limit 1")
    refused(session(w['admin'], f"select amend_line_amount('{tml}', 123456, 'Raise the cap')"), 'only fixed-fee')
    # Nothing falls due after today.
    refused(session(w['pm'], f"select release_due_installments('{w['project']}', current_date + 1)"), 'through today')
    # Date-based installments fall due through a date and land in the billable hub.
    assert as_person(w['pm'], f"select release_due_installments('{w['project']}', date '2026-04-15')") == '2'
    assert installments(w['quarterly'])[:3] == ['250.00:due', '250.00:due', '250.00:scheduled']
    assert as_person(w['pm'], f"select release_due_installments('{w['project']}', date '2026-04-15')") == '0'
    # A line put on hold (or cancelled) stops falling due; live again, it catches up.
    q(f"update contract_line set status = 'on_hold' where id = '{w['quarterly']}'")
    assert as_person(w['pm'], f"select release_due_installments('{w['project']}')") == '0'
    q(f"update contract_line set status = 'active' where id = '{w['quarterly']}'")
    assert as_person(w['pm'], f"select release_due_installments('{w['project']}')") == '2'


def test_completing_a_milestone_makes_its_installment_due_in_get_unbilled_once(w):
    m = w['m']
    as_person(w['pm'], f"select generate_schedule('billing', '{w['by_milestone']}', 'MILESTONE_30_40_30', date '{START}', "
                       f"array['{m[0]}', '{m[1]}', '{m[2]}']::uuid[])")
    assert installments(w['by_milestone']) == ['1500.00:scheduled', '2000.00:scheduled', '1500.00:scheduled']
    unbilled = lambda: [r for r in as_person(w['pm'], f"select amount, source, reason from get_unbilled('{w['project']}', "
                                                      f"date '2026-12-31')").split('\n') if r.endswith('Milestone 1') or '|installment|' in r]
    assert not [r for r in unbilled() if '1500.00' in r]
    refused(session(w['pm'], f"select complete_milestone('{m[0]}')", agent='psa-agent'), 'not an agent')
    refused(session(w['outsider'], f"select complete_milestone('{m[0]}')"), 'only the project')
    refused(session(w['pm'], f"select complete_milestone('{m[0]}', current_date + 1)"), 'today or earlier')
    refused(session(w['pm'], f"select complete_milestone('{m[0]}', date '2026-03-20')"), 'for a billing admin')
    assert as_person(w['admin'], f"select complete_milestone('{m[0]}', date '2026-03-20', 'Design signed off')") == '1'
    assert installments(w['by_milestone'])[0] == '1500.00:due'
    rows = [r for r in as_person(w['pm'], f"select amount, source, reason from get_unbilled('{w['project']}', date '2026-12-31')").split('\n')
            if '|installment|' in r]
    assert '1500.00|installment|Installment 1: Milestone 1' in rows
    inst = q(f"select i.id from schedule_installment i join schedule s on s.id = i.schedule_id "
             f"where s.contract_line_id = '{w['by_milestone']}' and i.seq = 1")
    # Never billed twice: completing again is refused, handing it on again adds nothing, a second row cannot exist.
    refused(session(w['pm'], f"select complete_milestone('{m[0]}')"), 'was completed on')
    assert q(f"select schedule_make_due('{inst}', current_date)") == 'f'
    assert q(f"select schedule_installment_hand_on('{inst}') is null") == 't'
    refused(psql(f"insert into billable_transaction (project_id, txn_date, amount, currency, rate_rule, schedule_installment_id) "
                 f"values ('{w['project']}', current_date, 1500, 'USD', 'schedule', '{inst}')"), 'ux_btxn_installment')
    assert q(f"select count(*) from billable_transaction where schedule_installment_id = '{inst}'") == '1'
    b = q(f"select id from billable_transaction where schedule_installment_id = '{inst}'")
    x = json.loads(as_person(w['pm'], f"select explain_rate('{b}')"))
    assert x['rule'] == 'schedule' and x['installment']['milestone'] == 'Milestone 1' and x['installment']['template'] == 'MILESTONE_30_40_30'
    # A due installment's amount is fixed.
    refused(psql(f"update schedule_installment set amount = 1 where id = '{inst}'"), 'no longer changes')
    assert q(f"select count(*) from event_log where event_type = 'project_milestone.marked_complete' and subject_id = '{m[0]}'") == '1'


def test_amending_the_line_re_projects_only_unbilled_installments_with_a_dry_run_diff(w):
    line = w['by_milestone']
    before = installments(line)
    assert before == ['1500.00:due', '2000.00:scheduled', '1500.00:scheduled']
    diff = json.loads(as_person(w['admin'], f"select amend_line_amount('{line}', 6000.01, 'Change order 2: extra module')"))
    sched = diff['schedules'][0]
    assert diff['applied'] is False and sched['already_due'] == 1500.0
    assert [i['amount'] for i in sched['before']] == [1500.0, 2000.0, 1500.0]
    # 4500.01 left, 40:30 -> 2571.43 and 1928.58.
    assert [i['amount'] for i in sched['after']] == [1500.0, 2571.43, 1928.58]
    assert installments(line) == before and q(f"select amount from contract_line where id = '{line}'") == '5000.00'
    refused(session(w['admin'], f"select amend_line_amount('{line}', 6000.01, 'x')"), 'give a reason')
    refused(session(w['admin'], f"select amend_line_amount('{line}', 1000, 'Cut below what is due')"), 'already due')
    refused(session(w['admin'], f"select amend_line_amount('{line}', 6000.01, 'Change order 2', true)", agent='psa-agent'), 'not an agent')
    # The manager previews; only a billing admin who is not the manager applies.
    assert json.loads(as_person(w['pm'], f"select amend_line_amount('{line}', 6000.01, 'Change order 2')"))['applied'] is False
    refused(session(w['pm'], f"select amend_line_amount('{line}', 6000.01, 'Change order 2', true)"), 'not the project')
    as_person(w['admin'], f"select amend_line_amount('{line}', 6000.01, 'Change order 2: extra module', true)")
    assert installments(line) == ['1500.00:due', '2571.43:scheduled', '1928.58:scheduled']
    assert q(f"select amount from contract_line where id = '{line}'") == '6000.01'
    assert q(f"select sum(i.amount) from schedule_installment i join schedule s on s.id = i.schedule_id "
             f"where s.contract_line_id = '{line}'") == '6000.01'
    assert q(f"select count(*) from contract_amendment a join contract_line cl on cl.contract_id = a.contract_id "
             f"where cl.id = '{line}' and a.amendment_type = 'line_amount' and a.change_amount = 1000.01") == '1'
    assert q(f"select count(*) from event_log where event_type = 'schedule.amended' and subject_id = '{line}'") == '1'
    # The billed installment's billable row is untouched.
    assert q(f"select b.amount from billable_transaction b join schedule_installment i on i.id = b.schedule_installment_id "
             f"join schedule s on s.id = i.schedule_id where s.contract_line_id = '{line}'") == '1500.00'


def test_a_revenue_schedule_comes_from_the_same_code_path_and_the_tables_hold_nothing_billing_specific(w):
    line = w['by_milestone']
    m = w['m']
    as_person(w['admin'], f"select generate_schedule('revenue', '{line}', 'MILESTONE_30_40_30', date '{START}', "
                          f"array['{m[0]}', '{m[1]}', '{m[2]}']::uuid[])")
    # Milestone 1 was already complete, so its revenue installment is due at once; the rest wait.
    assert installments(line, 'revenue') == ['1800.00:due', '2400.00:scheduled', '1800.01:scheduled']
    billed = q("select count(*) from billable_transaction where schedule_installment_id is not null")
    assert as_person(w['admin'], f"select complete_milestone('{m[1]}', date '2026-04-30')") == '2'
    assert installments(line, 'revenue')[1] == '2400.00:due' and installments(line)[1] == '2571.43:due'
    # Only the billing installment became a billable row.
    assert int(q("select count(*) from billable_transaction where schedule_installment_id is not null")) == int(billed) + 1
    cols = q("select string_agg(table_name || '.' || column_name, ' ') from information_schema.columns "
             "where table_schema = 'psa' and table_name in ('schedule_template', 'schedule_template_line', 'schedule', "
             "'schedule_installment')").split()
    assert 'schedule.kind' in cols
    assert not [c for c in cols if any(word in c for word in ('bill', 'invoice', 'revenue', 'recogni'))], cols
