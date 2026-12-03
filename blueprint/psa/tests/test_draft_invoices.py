"""PSA-005: draft invoices from unbilled work. A draft's lines sum to get_unbilled for the same scope and mark nothing
invoiced; only a human invoice approver who did not draft it and has no time on it approves (never an agent); voiding
keeps the original and links a reversal while the rows return to unbilled; days from work to invoice per project and
customer; and customer_invoice.approved goes out once through the outbox with a payload that a stub external ledger
turns into a balanced journal, with no ledger table in the database.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_draft_invoices.py -q
Skipped when no Postgres server answers.
"""
import json
import os
import subprocess
import time
from decimal import Decimal

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_invoice_test_{os.getpid()}'
THROUGH = '2026-12-31'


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


W = {}


@pytest.fixture(scope='module')
def w():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        W['approver'] = with_role('PSA-0023', 'invoice_approver')
        W['admin'] = with_role('PSA-0022', 'billing_admin')
        # PRJ-002's contract charges standard-rate tax, so the payload carries tax on every line.
        q("update customer_contract set attributes = attributes || '{\"tax_code\": \"STD20\"}' "
          "where id = (select contract_id from project where code = 'PRJ-002')")
        yield W
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_a_draft_sums_to_get_unbilled_and_marks_nothing_invoiced(w):
    p = project('PRJ-002')
    unbilled = as_person(pm('PRJ-002'), f"select coalesce(sum(amount), 0) from get_unbilled('{p}', date '{THROUGH}') "
                                         f"where status = 'unbilled'")
    invoiced_before = q("select count(*) from billable_transaction where status = 'invoiced'")
    inv = as_person(pm('PRJ-002'), f"select draft_invoice('{p}', null, date '{THROUGH}')")
    w['inv'] = inv
    x = json.loads(as_person(pm('PRJ-002'), f"select get_invoice('{inv}')"))
    assert x['status'] == 'draft' and Decimal(str(x['net_amount'])) == Decimal(unbilled)
    assert sum(Decimal(str(l['amount'])) for l in x['lines']) == Decimal(unbilled)
    assert sum(l['rows'] for l in x['lines']) == int(q(f"select count(*) from billable_transaction where project_id = '{p}' "
                                                       f"and status = 'unbilled'"))
    # Tax at 20% per line, and the narrative says what the work was.
    assert all(Decimal(str(l['tax_amount'])) == (Decimal(str(l['amount'])) * Decimal('0.2')).quantize(Decimal('0.01'))
               for l in x['lines'])
    assert x['narrative'].startswith('Work for ') and ' hours by ' in x['narrative']
    # Nothing is invoiced yet and get_unbilled still shows every row; the same rows cannot go on a second draft.
    assert q("select count(*) from billable_transaction where status = 'invoiced'") == invoiced_before
    assert as_person(pm('PRJ-002'), f"select coalesce(sum(amount), 0) from get_unbilled('{p}', date '{THROUGH}') "
                                    f"where status = 'unbilled'") == unbilled
    refused(session(w['admin'], f"select draft_invoice('{p}', null, date '{THROUGH}')"), 'already on a draft')
    # People who do not run the project cannot draft or read it.
    outsider = pm('PRJ-005')
    refused(session(outsider, f"select get_invoice('{inv}')"), 'that you may see')
    refused(session(outsider, f"select draft_invoice('{project('PRJ-004')}', null, date '{THROUGH}')"), 'manager or a billing admin')
    refused(session(w['admin'], 'select count(*) from invoice'), 'permission denied')


def test_only_a_human_approver_who_has_no_time_on_it_approves_and_the_event_goes_out_once(w):
    inv = w['inv']
    refused(session(w['approver'], f"select approve_invoice('{inv}')", agent='psa-agent'), 'not an agent')
    refused(session(pm('PRJ-002'), f"select approve_invoice('{inv}')"), 'only an invoice approver')
    # The approver's own time is on PRJ-003: they cannot approve its invoice.
    own = as_person(w['admin'], f"select draft_invoice('{project('PRJ-003')}', null, date '{THROUGH}')")
    refused(session(w['approver'], f"select approve_invoice('{own}')"), 'your own time')
    as_person(w['admin'], f"select discard_invoice('{own}', 'Approver has time on it; redraft later')")
    # Nor the person who drafted it (the approver managing PRJ-004 for a moment).
    old_pm = pm('PRJ-004')
    q(f"update project set manager_person_id = '{w['approver']}' where code = 'PRJ-004'")
    drafted = as_person(w['approver'], f"select draft_invoice('{project('PRJ-004')}', null, date '{THROUGH}')")
    refused(session(w['approver'], f"select approve_invoice('{drafted}')"), 'they drafted')
    as_person(w['approver'], f"select discard_invoice('{drafted}', 'Drafted by the approver')")
    q(f"update project set manager_person_id = '{old_pm}' where code = 'PRJ-004'")
    assert q(f"select count(*) from invoice_line_source s join invoice_line l on l.id = s.invoice_line_id "
             f"where l.invoice_id = '{drafted}' and s.released_at is null") == '0'

    rows = q(f"select count(*) from invoice_line_source s join invoice_line l on l.id = s.invoice_line_id where l.invoice_id = '{inv}'")
    as_person(w['approver'], f"select approve_invoice('{inv}')")
    assert q(f"select count(*) from billable_transaction b join invoice_line l on l.id = b.invoice_line_id "
             f"where l.invoice_id = '{inv}' and b.status = 'invoiced'") == rows
    assert q(f"select status from invoice where id = '{inv}'") == 'approved'
    refused(session(w['approver'], f"select approve_invoice('{inv}')"), 'not a draft')
    assert q(f"select count(*) from outbox where topic = 'customer_invoice.approved' and subject_id = '{inv}'") == '1'
    assert q(f"select count(*) from event_log where event_type = 'customer_invoice.approved' and subject_id = '{inv}'") == '1'
    # An approved invoice's amounts never change.
    refused(psql(f"update invoice set net_amount = 1 where id = '{inv}'"), 'never change')
    refused(psql(f"update invoice_line set amount = 1 where invoice_id = '{inv}'"), 'never change')


def test_the_outbox_payload_posts_as_a_balanced_journal_in_an_external_ledger(w):
    inv = w['inv']
    # No ledger table exists here: the hand-off works for a customer that keeps its own accounting package.
    assert q("select count(*) from information_schema.tables where table_name ~ '^(journal|fin_|gl_|ledger)'") == '0'
    env = json.loads(q(f"select payload from outbox where topic = 'customer_invoice.approved' and subject_id = '{inv}'"))
    assert env['specversion'] == '1.0' and env['type'] == 'customer_invoice.approved' and env['source'] == '/psa/billing'
    d = env['data']
    assert d['document'] == {'kind': 'customer_invoice', 'id': inv, 'number': d['document']['number']}
    assert d['party']['kind'] == 'customer' and d['party']['code'] and d['currency'] and d['company_code']
    for line in d['lines']:
        assert {'amount', 'tax_code', 'tax_amount', 'dimensions'} <= set(line) and line['dimensions']['project'] == 'PRJ-002'
        assert line['amount'] > 0 and line['tax_code'] == 'STD20'

    def stub_ledger(event):
        """An accounting package's importer: receivable for the gross, revenue per line, tax payable per tax code."""
        data, sign = event['data'], (1 if event['type'] == 'customer_invoice.approved' else -1)
        journal = [('1200 Receivables', sign * Decimal(str(data['gross_total'])), 0)]
        for line in data['lines']:
            journal.append(('4000 Revenue ' + line['dimensions']['project'], 0, sign * Decimal(str(line['amount']))))
            journal.append(('2200 Sales tax ' + line['tax_code'], 0, sign * Decimal(str(line['tax_amount']))))
        return journal

    journal = stub_ledger(env)
    assert sum(dr for _, dr, _ in journal) == sum(cr for _, _, cr in journal) > 0
    assert Decimal(str(d['gross_total'])) == Decimal(str(d['total'])) + Decimal(str(d['tax_total']))
    assert Decimal(str(d['total'])) == sum(Decimal(str(l['amount'])) for l in d['lines'])


def test_voiding_keeps_the_original_links_a_reversal_and_returns_the_rows(w):
    inv = w['inv']
    before = q(f"select to_jsonb(i) - 'status' - 'status_reason' - 'updated_at' from invoice i where id = '{inv}'")
    rows = q(f"select string_agg(b.id::text, ',' order by b.id) from billable_transaction b join invoice_line l "
             f"on l.id = b.invoice_line_id where l.invoice_id = '{inv}'")
    refused(session(w['approver'], f"select void_invoice('{inv}', 'Wrong PO')", agent='psa-agent'), 'not an agent')
    refused(session(w['approver'], f"select void_invoice('{inv}', 'x')"), 'give a reason')
    rev = as_person(w['approver'], f"select void_invoice('{inv}', 'Customer PO number was wrong')")
    assert q(f"select to_jsonb(i) - 'status' - 'status_reason' - 'updated_at' from invoice i where id = '{inv}'") == before
    assert q(f"select status from invoice where id = '{inv}'") == 'credited'
    assert q(f"select reverses_invoice_id || ' ' || status || ' ' || (total_amount = -(select total_amount from invoice "
             f"where id = '{inv}')) from invoice where id = '{rev}'") == f'{inv} approved true'
    ids = rows.split(',')
    assert q(f"select count(*) from billable_transaction where id = any('{{{rows}}}'::uuid[]) and status = 'unbilled' "
             f"and invoice_line_id is null") == str(len(ids))
    assert q(f"select count(*) from outbox where topic = 'customer_invoice.voided' and subject_id = '{rev}'") == '1'
    refused(session(w['approver'], f"select void_invoice('{inv}', 'Again')"), 'cannot be voided')
    refused(session(w['approver'], f"select void_invoice('{rev}', 'Void the reversal')"), 'a reversal')
    # The rows can be drafted and approved again.
    again = as_person(pm('PRJ-002'), f"select draft_invoice('{project('PRJ-002')}', null, date '{THROUGH}')")
    as_person(w['approver'], f"select approve_invoice('{again}')")
    assert q(f"select count(*) from billable_transaction b join invoice_line l on l.id = b.invoice_line_id "
             f"where l.invoice_id = '{again}'") == str(len(ids))
    w['again'] = again


def test_days_from_work_to_invoice_per_project_and_customer(w):
    # Approve PRJ-001 too, so two projects report.
    other = as_person(pm('PRJ-001'), f"select draft_invoice('{project('PRJ-001')}', null, date '{THROUGH}')")
    as_person(w['approver'], f"select approve_invoice('{other}')")
    got = {r.split('|')[0]: r.split('|') for r in q(
        "select project_code, rows, median_days, p90_days from v_work_to_invoice").split('\n')}
    assert set(got) == {'PRJ-001', 'PRJ-002'}  # the voided invoice does not count twice
    for code in ('PRJ-001', 'PRJ-002'):
        hand = q(f"select count(*) || '|' || percentile_cont(0.5) within group (order by current_date - b.txn_date) || '|' || "
                 f"percentile_cont(0.9) within group (order by current_date - b.txn_date) from billable_transaction b "
                 f"join project p on p.id = b.project_id where p.code = '{code}' and b.status = 'invoiced'")
        assert '|'.join(got[code][1:]) == hand, code
    seen = as_person(pm('PRJ-001'), "select project_code from work_to_invoice_days()").split('\n')
    assert seen == ['PRJ-001']


def test_a_due_installment_is_invoiced_like_time(w):
    p = project('PRJ-006')
    q("update project set billing_type = 'mixed' where code = 'PRJ-006'")
    line = q(f"insert into contract_line (contract_id, line_number, line_type, project_id, amount, start_date) "
             f"select contract_id, 95, 'fixed_fee', id, 900, date '2026-01-01' from project where code = 'PRJ-006' returning id").split('\n')[0]
    as_person(w['admin'], f"select generate_schedule('billing', '{line}', 'FOUR_QUARTERLY', date '2026-01-01')")
    as_person(w['admin'], f"select release_due_installments('{p}', date '2026-01-31')")
    inv = as_person(w['admin'], f"select draft_invoice('{p}', null, date '{THROUGH}')")
    x = json.loads(as_person(w['admin'], f"select get_invoice('{inv}')"))
    assert [l['amount'] for l in x['lines'] if l['description'].startswith('Installment')] == [225.0]
    as_person(w['approver'], f"select approve_invoice('{inv}')")
    assert q(f"select b.status from billable_transaction b join schedule_installment i on i.id = b.schedule_installment_id "
             f"join schedule s on s.id = i.schedule_id where s.contract_line_id = '{line}'") == 'invoiced'


def test_a_hold_that_commits_while_approval_runs_is_never_billed(w):
    """Two sessions: the manager holds a row of a draft while the approver approves it. Approval waits for the hold,
    then sees it and refuses; the held row is never invoiced."""
    p = project('PRJ-005')
    inv = as_person(w['admin'], f"select draft_invoice('{p}', null, date '{THROUGH}')")
    row = q(f"select s.billable_transaction_id from invoice_line_source s join invoice_line l on l.id = s.invoice_line_id "
            f"where l.invoice_id = '{inv}' limit 1")
    manager = pm('PRJ-005')
    auth = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{manager}' "
             f"returning auth_user_id").split('\n')[0]
    holder = subprocess.Popen(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    holder.stdin.write(f"""begin; set local role core_app; set local search_path = psa, public;
set local request.jwt.claims = '{json.dumps({'sub': auth})}';
select hold_billable(array['{row}']::uuid[], 'Customer disputes this day');
select pg_sleep(2);
commit;
""")
    holder.stdin.close()
    time.sleep(0.7)
    r = session(w['approver'], f"select approve_invoice('{inv}')")
    out, err = holder.communicate(timeout=30)
    assert holder.returncode == 0, err
    refused(r, 'is now on_hold')
    assert q(f"select status from billable_transaction where id = '{row}'") == 'on_hold'
    assert q(f"select status from invoice where id = '{inv}'") == 'draft'
    assert q(f"select count(*) from outbox where subject_id = '{inv}'") == '0'
