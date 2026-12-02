"""PSA-003: the billable transaction hub. Approved time becomes one cost row and one priced billable row, once; the
rate that priced it is on record (explain_rate); get_unbilled and the WIP ageing view add up; hold, release and
write-off need a reason, write an event and never change the priced amount; time that is not billed still gets a row
with the reason.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_billable_hub.py -q
Skipped when no Postgres server answers.
"""
import json
import os
import subprocess
from decimal import Decimal

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_billing_test_{os.getpid()}'
WEEK = '2026-11-23'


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


def person(worker_number):
    return q(f"select person_id from employment where worker_number = '{worker_number}'")


def pm_of(code):
    return q(f"select manager_person_id from project where code = '{code}'")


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


def as_person(person_id, sql):
    r = session(person_id, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def imported(worker, code, day, hours, role=None, task=None, billable=True):
    """Approved history loaded by the owner (source import): billed on insert."""
    r = f"(select id from project_role where name = '{role}')" if role else 'null'
    t = f"(select id from project_task where name = '{task}')" if task else 'null'
    return q(f"insert into time_entry (employment_id, project_id, work_date, hours, status, source, project_role_id, "
             f"task_id, is_billable) select '{emp(worker)}', p.id, date '{day}', {hours}, 'approved', 'import', {r}, {t}, "
             f"{'true' if billable else 'false'} from project p where p.code = '{code}' returning id").split('\n')[0]


def billable_of(entry):
    return q(f"select b.id from billable_transaction b join project_transaction t on t.id = b.project_transaction_id "
             f"where t.source_type = 'time' and t.source_id = '{entry}'")


def with_position(worker):
    """PSA consultants hold no position in the seed; give one so a role can be assigned to it."""
    q(f"insert into position (public_id, status) values ('POS-{worker}', 'filled')")
    q(f"update assignment set position_id = (select id from position where public_id = 'POS-{worker}') "
      f"where employment_id = '{emp(worker)}' and upper_inf(recorded_during)")
    return worker


def give_role(worker, role):
    q(f"insert into role_assignment (position_id, role_code, scope) select a.position_id, '{role}', 'all' "
      f"from assignment a where a.employment_id = '{emp(worker)}' and a.valid_during @> current_date "
      f"and upper_inf(a.recorded_during)")


BILLING = {}


@pytest.fixture(scope='module')
def ids():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        BILLING['admin'], BILLING['approver'] = with_position('PSA-0022'), with_position('PSA-0023')
        give_role(BILLING['admin'], 'billing_admin')
        give_role(BILLING['approver'], 'invoice_approver')
        q("insert into project_role (name) values ('Associate')")
        q("insert into project_task (project_id, name, is_billable) select id, 'Internal training', false from project where code = 'PRJ-003'")
        q("update project set customer_id = null where code = 'PRJ-021'")
        q("update project set billing_type = 'fixed_fee' where code = 'PRJ-020'")
        out = {
            'non_billable_project': imported('PSA-0001', 'INT-001', WEEK, 3),
            'internal_project': imported('PSA-0001', 'PRJ-021', WEEK, 2),
            'fixed_fee': imported('PSA-0002', 'PRJ-020', WEEK, 4),
            'non_billable_task': imported('PSA-0003', 'PRJ-003', WEEK, 2, task='Internal training'),
            'non_billable_entry': imported('PSA-0003', 'PRJ-003', '2026-11-24', 1, billable=False),
            'no_rate': imported('PSA-0004', 'PRJ-004', WEEK, 5, role='Associate'),
        }
        # A rate for one worker on PRJ-005's contract: it wins over the role's rate.
        q(f"insert into rate_card_line (rate_card_id, employment_id, rate) select cl.rate_card_id, '{emp('PSA-0005')}', 999 "
          f"from contract_line cl join project p on p.id = cl.project_id where p.code = 'PRJ-005' limit 1")
        out['override'] = imported('PSA-0005', 'PRJ-005', WEEK, 2.5)
        out['own_time'] = imported(BILLING['admin'], 'PRJ-006', WEEK, 3)
        out['already_billed'] = q(f"insert into time_entry (employment_id, project_id, work_date, hours, status, source) "
                                  f"select '{emp('PSA-0006')}', id, date '2026-10-05', 4, 'billed', 'import' from project "
                                  f"where code = 'PRJ-006' returning id").split('\n')[0]
        q(f"delete from worker_profile where employment_id = '{emp('PSA-0007')}'")
        out['no_cost'] = imported('PSA-0007', 'PRJ-007', WEEK, 1)
        yield out
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_approving_time_creates_exactly_one_billable_row_and_a_replay_creates_none(ids):
    # The real route: submitted, routed to the project manager, approved by them.
    e = q(f"insert into time_entry (employment_id, project_id, work_date, hours, status) select '{emp('PSA-0001')}', id, "
          f"date '{WEEK}', 6, 'submitted' from project where code = 'PRJ-001' returning id").split('\n')[0]
    assert q(f"select count(*) from project_transaction where source_id = '{e}'") == '0'
    q(f"select count(*) from time_route(date '{WEEK}')")
    task = q(f"select a.bp_task_id from time_approval a where a.time_entry_id = '{e}'")
    approver = q(f"select assignee_person_id from bp_task where id = '{task}'")
    as_person(approver, f"select approve_time(array['{task}']::uuid[])")
    assert q(f"select status from time_entry where id = '{e}'") == 'approved'
    assert q(f"select count(*) from project_transaction where source_type = 'time' and source_id = '{e}'") == '1'
    b = billable_of(e)
    assert q(f"select status || ' ' || amount || ' ' || rate_rule from billable_transaction where id = '{b}'").startswith('unbilled ')
    # Replays: billing it again, or the approval written again, add nothing.
    assert q(f"select bill_time_entry('{e}') is null") == 't'
    q(f"update time_entry set status = 'approved' where id = '{e}'")
    assert q(f"select count(*) from project_transaction where source_id = '{e}'") == '1'
    assert q(f"select count(*) from billable_transaction b join project_transaction t on t.id = b.project_transaction_id "
             f"where t.source_id = '{e}'") == '1'
    # Every approved entry in the seed is billed exactly once.
    assert q("select count(*) from time_entry e where e.status = 'approved' and e.project_id is not null and "
             "(select count(*) from project_transaction t where t.source_type = 'time' and t.source_id = e.id) <> 1") == '0'


def test_explain_rate_names_the_line_card_contract_dates_and_rule_and_the_sum_is_exact(ids):
    b = q("select b.id from billable_transaction b join project p on p.id = b.project_id where p.code = 'PRJ-002' "
          "and b.rate_rule = 'role' order by b.txn_date limit 1")
    pm = pm_of('PRJ-002')
    x = json.loads(as_person(pm, f"select explain_rate('{b}')"))
    assert x['rule'] == 'role' and x['rate_card_line']['id'] and x['rate_card']['id'] and x['contract_line']['contract_number']
    assert x['effective_from'] and x['rate_card_line']['rate'] == x['rate']
    assert Decimal(str(x['amount'])) == (Decimal(str(x['hours'])) * Decimal(str(x['rate']))).quantize(Decimal('0.01'))
    assert x['check']['equals_amount'] is True
    # Every priced row in the database: amount is hours times rate to the cent.
    assert q("select count(*) from billable_transaction where rate is not null and amount <> round(quantity * rate, 2)") == '0'
    # A rate set for the worker wins over the role's.
    o = billable_of(ids['override'])
    x = json.loads(as_person(pm_of('PRJ-005'), f"select explain_rate('{o}')"))
    assert x['rule'] == 'worker_override' and float(x['rate']) == 999 and float(x['amount']) == 2497.5
    assert x['rate_card_line']['for_worker'] is True
    # Someone who is not the project's manager or a billing admin sees nothing.
    refused(session(person('PSA-0030'), f"select explain_rate('{b}')"), 'no billable row')
    assert json.loads(as_person(person(BILLING['admin']), f"select explain_rate('{b}')"))['billable_transaction_id'] == b


def test_get_unbilled_matches_hand_written_sql_and_the_wip_view_ages_it(ids):
    pid = q("select id from project where code = 'PRJ-001'")
    through = '2026-11-30'
    got = as_person(pm_of('PRJ-001'), f"select count(*) || ' ' || sum(amount) from get_unbilled('{pid}', date '{through}')")
    hand = q(f"select count(*) || ' ' || sum(b.amount) from billable_transaction b "
             f"where b.project_id = '{pid}' and b.txn_date <= date '{through}' and b.status in ('unbilled', 'on_hold')")
    assert got == hand and not got.startswith('0 ')
    # Also from the time itself: approved billable hours times the role's rate.
    by_time = q(f"""select sum(round(e.hours * (select max(rl.rate) from contract_line cl join rate_card_line rl
                      on rl.rate_card_id = cl.rate_card_id where cl.project_id = e.project_id and rl.employment_id is null
                      and rl.project_role_id = coalesce(e.project_role_id, (select ra.project_role_id from resource_assignment ra
                      where ra.employment_id = e.employment_id and ra.project_id = e.project_id order by ra.created_at limit 1))), 2))
                    from time_entry e where e.project_id = '{pid}' and e.status = 'approved' and e.work_date <= date '{through}'""")
    assert Decimal(got.split()[1]) == Decimal(by_time)
    refused(session(person('PSA-0030'), f"select * from get_unbilled('{pid}')"), 'only the project')
    # WIP ageing: the view (as of today) and wip_ageing(as_of) agree with the rows, in the three buckets.
    assert q("select string_agg(distinct age_bucket, ',' order by age_bucket) from v_wip_ageing") <= '0-30,31-60,61+'
    assert q("select sum(amount) from v_wip_ageing") == q("select sum(amount) from billable_transaction where status in ('unbilled', 'on_hold')")
    rows = as_person(person(BILLING['admin']), "select age_bucket || '|' || amount from wip_ageing(date '2026-11-30') "
                                          "where project_code = 'PRJ-001' and status = 'unbilled'").split('\n')
    buckets = dict(r.split('|') for r in rows)
    assert set(buckets) <= {'0-30', '31-60', '61+'} and len(buckets) >= 2
    hand = q(f"""select string_agg(b || '|' || a, ',' order by b) from (
                   select case when date '2026-11-30' - txn_date <= 30 then '0-30' when date '2026-11-30' - txn_date <= 60
                          then '31-60' else '61+' end b, sum(amount) a from billable_transaction
                   where project_id = '{pid}' and status = 'unbilled' and txn_date <= date '2026-11-30' group by 1) x""")
    assert ','.join(f'{k}|{v}' for k, v in sorted(buckets.items())) == hand
    # A project manager sees only their own projects in wip_ageing.
    mine = as_person(pm_of('PRJ-001'), "select string_agg(distinct project_code, ',') from wip_ageing(date '2026-11-30')")
    managed = q(f"select string_agg(code, ',' order by code) from project where manager_person_id = '{pm_of('PRJ-001')}' "
                f"and exists (select 1 from billable_transaction b where b.project_id = project.id and b.status in ('unbilled', 'on_hold'))")
    assert sorted(mine.split(',')) == managed.split(',')


def test_hold_release_and_write_off_need_a_reason_write_an_event_and_never_change_the_amount(ids):
    pm = pm_of('PRJ-007')
    rows = q("select string_agg(b.id::text, ',' order by b.txn_date, b.id) from (select b.id, b.txn_date from billable_transaction b "
             "join project p on p.id = b.project_id where p.code = 'PRJ-007' and b.status = 'unbilled' order by b.txn_date, b.id limit 3) b").split(',')
    before = q(f"select string_agg(amount::text, ',' order by id) from billable_transaction where id in ({', '.join(repr(r) for r in rows)})")
    arr = "array[" + ', '.join(f"'{r}'" for r in rows) + "]::uuid[]"
    refused(session(pm, f"select hold_billable({arr}, '')"), 'give a reason')
    refused(session(pm, f"select hold_billable({arr}, 'Customer disputes the hours')", agent='billing-agent'), 'not an agent')
    assert as_person(pm, f"select hold_billable({arr}, 'Customer disputes the hours')") == '3'
    assert q(f"select count(*) from event_log where event_type = 'billable_item.held' and subject_id in ({', '.join(repr(r) for r in rows)})") == '3'
    assert q(f"select count(*) from billable_action where action = 'hold' and reason = 'Customer disputes the hours'") == '3'
    assert as_person(pm, f"select release_billable(array['{rows[0]}']::uuid[], 'Customer agreed')") == '1'
    assert q(f"select status from billable_transaction where id = '{rows[0]}'") == 'unbilled'
    # A project manager does not write off; a billing admin does, with a reason and an event.
    refused(session(pm, f"select write_off_billable(array['{rows[1]}']::uuid[], 'Goodwill')"), 'may not')
    assert as_person(person(BILLING['admin']), f"select write_off_billable(array['{rows[1]}']::uuid[], 'Goodwill after the dispute')") == '1'
    assert q(f"select status from billable_transaction where id = '{rows[1]}'") == 'written_off'
    ev = json.loads(q(f"select json_build_object('rationale', rationale, 'payload', payload, 'actor', actor_person_id) from event_log "
                      f"where event_type = 'billable_item.written_off' and subject_id = '{rows[1]}'"))
    assert ev['rationale'] == 'Goodwill after the dispute' and ev['actor'] == person(BILLING['admin'])
    assert ev['payload']['to_status'] == 'written_off'
    # The priced amounts are unchanged, and nothing but these functions moves a row.
    assert q(f"select string_agg(amount::text, ',' order by id) from billable_transaction where id in ({', '.join(repr(r) for r in rows)})") == before
    refused(psql(f"update billable_transaction set amount = amount + 1 where id = '{rows[2]}'"), 'never changes')
    # The status moves only as the schema owner (inside the functions): a session that can see the rows and sets any
    # setting it likes still cannot move it.
    q("do $$ begin if not exists (select 1 from pg_roles where rolname = 'billing_probe') then "
      "create role billing_probe bypassrls; end if; end $$; grant core_app to billing_probe")
    r = psql(f"begin; set local role billing_probe; set local psa.billable_action = 'on'; "
             f"update billable_transaction set status = 'written_off' where id = '{rows[2]}'; commit;")
    refused(r, 'only through')
    refused(psql(f"delete from billable_transaction where id = '{rows[2]}'"), 'never deleted')
    refused(psql("delete from billable_action"), 'append-only')
    # Nobody writes off their own time; a written-off row cannot be held.
    own = billable_of(ids['own_time'])
    refused(session(person(BILLING['admin']), f"select write_off_billable(array['{own}']::uuid[], 'My own time')"), 'their own time')
    assert as_person(person(BILLING['approver']), f"select write_off_billable(array['{own}']::uuid[], 'Not chargeable')") == '1'
    refused(session(person(BILLING['admin']), f"select hold_billable(array['{rows[1]}']::uuid[], 'Again')"), 'cannot be held')
    # A billing admin who manages the project still needs someone else to write its time off.
    q(f"update project set manager_person_id = '{person(BILLING['admin'])}' where code = 'PRJ-008'")
    r8 = q("select b.id from billable_transaction b join project p on p.id = b.project_id where p.code = 'PRJ-008' "
           "and b.status = 'unbilled' limit 1")
    refused(session(person(BILLING['admin']), f"select write_off_billable(array['{r8}']::uuid[], 'My project')"), 'may not')
    assert as_person(person(BILLING['admin']), f"select hold_billable(array['{r8}']::uuid[], 'Checking with the customer')") == '1'
    # core_app sees no rows directly (row security, no policy): an update finds nothing and changes nothing.
    assert as_person(pm, f"update billable_transaction set status = 'unbilled' where id = '{rows[1]}' returning id") == ''
    assert as_person(pm, "select count(*) from billable_transaction") == '0'
    assert q(f"select status from billable_transaction where id = '{rows[1]}'") == 'written_off'


def test_time_that_is_not_billed_gets_a_cost_only_row_with_its_reason(ids):
    def row(k):
        return q(f"select b.status || '|' || b.amount || '|' || coalesce(b.rate_rule, '') || '|' || coalesce(b.unbillable_reason, '') "
                 f"|| '|' || case when t.is_billable then 't' else 'f' end from billable_transaction b join project_transaction t on t.id = b.project_transaction_id "
                 f"where t.source_id = '{ids[k]}'").split('|')
    expect = {
        'non_billable_project': 'is non-billable', 'internal_project': 'internal (no customer)',
        'fixed_fee': 'fixed fee', 'non_billable_task': 'Task Internal training', 'non_billable_entry': 'recorded as non-billable',
    }
    for k, words in expect.items():
        status, amount, rule, reason, billable = row(k)
        assert (status, amount, rule, billable) == ('do_not_bill', '0.00', 'not_billed', 'f'), (k, status, amount, rule)
        assert words in reason, (k, reason)
    # Billable time with no rate is held with the reason, not priced at 0 and not dropped.
    status, amount, rule, reason, billable = row('no_rate')
    assert (status, amount, rule, billable) == ('on_hold', '0.00', 'none', 't') and 'No bill rate' in reason
    no_rate = billable_of(ids['no_rate'])
    refused(session(person(BILLING['admin']), f"select release_billable(array['{no_rate}']::uuid[], 'Bill it')"), 'needs a rate')
    # Time imported as already billed is recorded as invoiced, not as work in progress.
    status, amount, rule, reason, billable = row('already_billed')
    assert status == 'invoiced' and rule == 'role' and float(amount) > 0
    # A worker with no cost rate is costed at 0 with a note, never silently.
    assert 'no cost rate' in q(f"select memo from project_transaction where source_id = '{ids['no_cost']}'")
    # Every approved entry has its cost row, billable or not.
    assert q("select count(*) from time_entry e where e.status = 'approved' and e.project_id is not null and not exists "
             "(select 1 from project_transaction t where t.source_type = 'time' and t.source_id = e.id)") == '0'
