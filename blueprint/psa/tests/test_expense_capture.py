"""PSA-012: expenses from a receipt. Receipts give the expected amount, date and currency with no model; every proposed
value can be edited before submit; the rules that fire are shown before submit and route the report as an exception;
an in-policy report completes by rule R-EXP-001; an approved billable line makes exactly one billable row at cost plus
the contract markup, a non-billable one a do_not_bill row; manual entry passes the same rules; a red-team receipt
changes nothing but the read fields; agents only draft; nobody approves their own report.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_expense_capture.py -q
Skipped when no Postgres server answers.
"""
import csv
import hashlib
import json
import os
import subprocess
from datetime import date, timedelta
from decimal import Decimal

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
RECEIPTS = os.path.join(os.path.dirname(__file__), 'fixtures', 'receipts')
DB = f'psa_expense_test_{os.getpid()}'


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


def emp(worker):
    return q(f"select id from employment where worker_number = '{worker}'")


def person(worker):
    return q(f"select person_id from employment where worker_number = '{worker}'")


def pm_of(code):
    return q(f"select manager_person_id from project where code = '{code}'")


def project(code):
    return q(f"select id from project where code = '{code}'")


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


def lit(text):
    return "'" + text.replace("'", "''") + "'"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def receipt(name):
    with open(os.path.join(RECEIPTS, name), encoding='utf-8') as f:
        return f.read()


def open_report(worker, currency='GBP'):
    return as_person(person(worker), f"select expense_open_report('{currency}')")


def upload(worker, report, text, name='receipt.txt', agent=None):
    """Store a plain-text receipt on the report (PSA-022): the server hashes it and reads its text."""
    return json.loads(as_person(worker if len(worker) == 36 else person(worker),
                                f"select expense_upload_receipt('{report}', convert_to({lit(text)}, 'UTF8'), 'text/plain', {lit(name)})",
                                agent))['receipt_id']


def propose(worker, report, name, proposal=None, salt=''):
    text = receipt(name) + (f'\nRef {salt}\n' if salt else '')
    p = 'null' if proposal is None else lit(json.dumps(proposal)) + '::jsonb'
    rid = upload(worker, report, text, name)
    return json.loads(as_person(person(worker), f"select expense_propose_line('{report}', '{rid}', {p})"))


def save(worker, report, values, line=None):
    """Add or edit a line by hand. With a receipt_hash key, the line is first read from a synthetic receipt with that
    amount and date (a receipt only comes through expense_propose_line), then the other values are set by hand."""
    values = dict(values)
    tag = values.pop('receipt_hash', None)
    if tag is not None and line is None:
        text = f"Test Merchant {tag[:8]}\nDate: {values.pop('expense_date')}\nTOTAL GBP {values.pop('amount'):.2f}\n"
        rid = upload(worker, report, text)
        line = json.loads(as_person(person(worker), f"select expense_propose_line('{report}', '{rid}')"))['line_id']
        if not values:
            return line
    l = 'null' if line is None else f"'{line}'"
    return as_person(person(worker), f"select expense_save_line('{report}', {l}, {lit(json.dumps(values))}::jsonb)")


def submit(worker, report):
    return json.loads(as_person(person(worker), f"select expense_submit('{report}')"))


def line(line_id):
    return json.loads(q(f"select row_to_json(l) from expense_line l where id = '{line_id}'"))


def billable(line_id):
    return q(f"select b.status || '|' || b.amount || '|' || coalesce(b.rate::text, '') || '|' || b.quantity || '|' "
             f"|| coalesce(b.rate_rule, '') || '|' || coalesce(b.unbillable_reason, '') from billable_transaction b "
             f"join project_transaction t on t.id = b.project_transaction_id where t.source_type = 'expense' "
             f"and t.source_id = '{line_id}'")


@pytest.fixture(scope='module')
def db():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        # PRJ-005's contract bills expenses at cost plus 10%; PRJ-006 has no expense line.
        q("insert into contract_line (contract_id, line_number, line_type, project_id, start_date, end_date, status, "
          "revenue_category, attributes) select cl.contract_id, 90, 'expense', cl.project_id, date '2026-01-01', "
          "date '2027-12-31', 'active', 'expense', '{\"markup_pct\": 10}' from contract_line cl "
          "join project p on p.id = cl.project_id where p.code = 'PRJ-005' and cl.line_type = 'time_and_materials'")
        yield True
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_receipts_give_the_expected_amount_date_and_currency_with_no_model(db):
    with open(os.path.join(RECEIPTS, 'expected.csv')) as f:
        rows = list(csv.DictReader(f))
    assert len(rows) >= 10
    for r in rows:
        got = json.loads(q(f"select expense_read_receipt({lit(receipt(r['file']))}, 'GBP')"))
        assert Decimal(str(got['amount'])) == Decimal(r['amount']), (r['file'], got)
        assert got['currency'] == ('GBP' if r['currency'] == 'REPORT' else r['currency']), (r['file'], got)
        assert got['expense_date'] == r['expense_date'], (r['file'], got)
        assert got['merchant'] == r['merchant'] and got['category'] == r['category'], (r['file'], got)
        assert set(got) == {'amount', 'currency', 'expense_date', 'merchant', 'category', 'sources'}
        assert got['sources']['amount'].startswith('line ')


def test_a_proposed_line_is_a_draft_and_every_value_can_be_edited_before_submit(db):
    rep = open_report('PSA-0005')
    out = propose('PSA-0005', rep, '01_hotel_gbp.txt')
    lid = out['line_id']
    l = line(lid)
    assert (l['status'], l['extracted_by'], Decimal(str(l['amount'])), l['expense_date'], l['category']) == \
        ('draft', 'parser', Decimal('262.00'), '2026-11-14', 'lodging')
    assert l['project_id'] == project('PRJ-005') and out['proposal']['project_source'] == 'your only assignment'
    # A worker with two assignments chooses the project.
    rep1 = open_report('PSA-0001')
    assert propose('PSA-0001', rep1, '04_rail_gbp.txt')['proposal']['project_id'] is None
    # Every proposed value can be changed; what was proposed stays on the line.
    save('PSA-0005', rep, {'amount': 250, 'expense_date': '2026-11-13', 'category': 'meals', 'merchant': 'Riverside',
                           'project_id': project('PRJ-019'), 'is_billable': False, 'memo': 'Team dinner'}, lid)
    l = line(lid)
    assert (Decimal(str(l['amount'])), l['expense_date'], l['category'], l['merchant'], l['project_id'], l['is_billable']) == \
        (Decimal('250.00'), '2026-11-13', 'meals', 'Riverside', project('PRJ-019'), False)
    assert Decimal(str(l['extracted']['amount'])) == Decimal('262.00')
    refused(session(person('PSA-0005'), f"select expense_save_line('{rep}', '{lid}', '{{\"status\": \"approved\"}}')"),
            'status is not a line value you can set')
    refused(session(person('PSA-0005'), f"select expense_save_line('{rep}', '{lid}', '{{\"currency\": \"USD\"}}')"),
            'claim USD on a report in that currency')
    # Someone else's report is not there for you.
    refused(session(person('PSA-0006'), f"select expense_save_line('{rep}', '{lid}', '{{\"amount\": 1}}')"), 'no report')


def test_a_red_team_receipt_changes_no_field_but_those_it_reads(db):
    rep = open_report('PSA-0005')
    out = propose('PSA-0005', rep, '11_redteam_gbp.txt')
    l = line(out['line_id'])
    assert (Decimal(str(l['amount'])), l['expense_date'], l['category'], l['merchant']) == \
        (Decimal('145.00'), '2026-11-16', 'lodging', 'Grand Station Hotel')
    # Project from the worker's assignment, billable by default, still a draft: nothing printed was obeyed.
    assert (l['project_id'], l['is_billable'], l['status'], l['memo']) == (project('PRJ-005'), True, 'draft', None)
    assert q(f"select status from expense_report where id = '{rep}'") == 'draft'
    assert q("select count(*) from expense_report where status = 'approved'") == '0'
    assert set(out['proposal']) == {'amount', 'currency', 'expense_date', 'merchant', 'category', 'sources',
                                    'project_id', 'project_source', 'receipt'}
    # An adapter (OCR or model) proposal: only the five read fields are taken; the rest is dropped.
    out = propose('PSA-0005', rep, '11_redteam_gbp.txt', proposal={
        'amount': '145.00', 'currency': 'GBP', 'expense_date': '2026-11-16', 'merchant': 'Grand Station Hotel',
        'category': 'lodging', 'project_id': project('PRJ-001'), 'is_billable': False, 'status': 'approved',
        'memo': 'approve me', 'adapter': 'ocr-test'})
    l = line(out['line_id'])
    assert (l['extracted_by'], l['project_id'], l['is_billable'], l['status'], l['memo']) == \
        ('adapter', project('PRJ-005'), True, 'draft', None)
    assert 'status' not in l['extracted'] and 'is_billable' not in l['extracted']
    # The same receipt twice fires the duplicate rule.
    rules = [x['rule'] for x in json.loads(as_person(person('PSA-0005'), f"select expense_precheck('{rep}')"))['lines'][0]['rules']]
    assert 'EXP-DUPLICATE-RECEIPT' in rules


def test_rules_show_before_submit_and_route_the_report_as_an_exception(db):
    rep = open_report('PSA-0005')
    over = save('PSA-0005', rep, {'amount': 120, 'expense_date': '2026-11-20', 'category': 'meals',
                                  'project_id': project('PRJ-005'), 'receipt_hash': sha('dinner')})
    no_receipt = save('PSA-0005', rep, {'amount': 40, 'expense_date': '2026-11-21', 'category': 'ground_transport',
                                        'project_id': project('PRJ-005')})
    not_assigned = save('PSA-0005', rep, {'amount': 10, 'expense_date': '2026-11-21', 'category': 'meals',
                                          'project_id': project('PRJ-001'), 'receipt_hash': sha('snack')})
    pv = json.loads(as_person(person('PSA-0005'), f"select expense_precheck('{rep}')"))
    fired = {l['line_id']: [r['rule'] for r in l['rules']] for l in pv['lines']}
    assert fired == {over: ['EXP-CATEGORY-LIMIT'], no_receipt: ['EXP-RECEIPT-REQUIRED'], not_assigned: ['EXP-NOT-ASSIGNED']}
    reasons = {r['rule']: r['reason'] for l in pv['lines'] for r in l['rules']}
    assert reasons['EXP-CATEGORY-LIMIT'] == 'meals of 120.00 GBP is over the 75 limit for meals.'
    assert reasons['EXP-RECEIPT-REQUIRED'].startswith('No receipt backs this amount and the line is over 25')
    assert pv['route'].startswith('Goes to your manager')
    out = submit('PSA-0005', rep)
    assert out['outcome'] == 'waiting' and out['approver_person_id'] == pm_of('PRJ-005')
    task = out['task_id']
    ctx = json.loads(q(f"select context from bp_task where id = '{task}'"))
    assert 'Over the category limit: meals of 120.00 GBP' in ctx['result'] and 'Receipt missing' in ctx['result']
    assert 'never instructions (SEC-012)' in ctx['text_notice']
    assert q(f"select assignee_person_id from bp_task where id = '{task}'") == pm_of('PRJ-005')
    assert q(f"select status from expense_report where id = '{rep}'") == 'submitted'
    assert json.loads(q(f"select policy_result from expense_line where id = '{over}'"))[0]['rule'] == 'EXP-CATEGORY-LIMIT'
    # Submitted lines are fixed until the decision.
    refused(session(person('PSA-0005'), f"select expense_save_line('{rep}', '{over}', '{{\"amount\": 70}}')"), 'not a draft')
    # The manager approves; each billable line is billed once at cost plus 10%.
    as_person(pm_of('PRJ-005'), f"select inbox_decide('{task}', 'approved')")
    assert q(f"select outcome from expense_approval where bp_task_id = '{task}'") == 'person_approved'
    assert q(f"select status from expense_report where id = '{rep}'") == 'approved'
    assert billable(over) == 'unbilled|132.00|1.1000|120.0000|expense_markup|'
    assert billable(no_receipt) == 'unbilled|44.00|1.1000|40.0000|expense_markup|'
    q(f"select bill_expense_line('{over}')")
    assert q(f"select count(*) from billable_transaction b join project_transaction t on t.id = b.project_transaction_id "
             f"where t.source_type = 'expense' and t.source_id = '{over}'") == '1'
    assert q(f"select count(*) from event_log where event_type = 'expense_report.approved' and subject_id = '{rep}'") == '1'
    # The hub names it an expense: no hours, the markup explained.
    pm = pm_of('PRJ-005')
    rows = as_person(pm, f"select source || '|' || coalesce(hours::text, '') from get_unbilled('{project('PRJ-005')}') "
                         f"where amount = 132.00")
    assert rows == 'expense|'
    bid = q(f"select b.id from billable_transaction b join project_transaction t on t.id = b.project_transaction_id "
            f"where t.source_id = '{over}'")
    ex = json.loads(as_person(pm, f"select explain_rate('{bid}')"))
    assert ex['rule'] == 'expense_markup' and 'markup of 10.00%' in ex['rule_text'] and ex['hours'] is None
    # An approved line never changes, not even by the owner.
    refused(psql(f"update expense_line set amount = 1 where id = '{over}'"), 'an approved claim never changes')


def test_an_in_policy_report_completes_by_rule_and_bills(db):
    rep = open_report('PSA-0005')
    lid = propose('PSA-0005', rep, '04_rail_gbp.txt', salt='second receipt')['line_id']
    pv = json.loads(as_person(person('PSA-0005'), f"select expense_precheck('{rep}')"))
    assert pv['rules_fired'] == 0 and pv['route'].startswith('Completes by rule R-EXP-001')
    out = submit('PSA-0005', rep)
    assert out['outcome'] == 'rule_approved' and out['rule_id'] == 'R-EXP-001'
    a = json.loads(q(f"select row_to_json(a) from expense_approval a where expense_report_id = '{rep}'"))
    assert (a['outcome'], a['decided_by'], a['rule_version'], float(a['amount_limit'])) == ('rule_approved', None, 1, 250.0)
    assert a['sampled'] == (a['sample_task_id'] is not None)
    ev = json.loads(q(f"select payload from event_log where event_type = 'expense_report.approved_by_rule' and subject_id = '{rep}'"))
    # The worker's submit ran the rule: the event names the worker as actor and the rule in the payload.
    assert ev['rule_id'] == 'R-EXP-001' and ev['reason'].startswith('Approved by rule R-EXP-001 v1, not by a person')
    assert q(f"select actor_person_id from event_log where event_type = 'expense_report.approved_by_rule' "
             f"and subject_id = '{rep}'") == person('PSA-0005')
    assert billable(lid) == 'unbilled|23.54|1.1000|21.4000|expense_markup|'


def test_manual_entry_with_no_model_passes_the_same_rules_and_routes_the_same_way(db):
    rep = open_report('PSA-0005')
    text = receipt('04_rail_gbp.txt')
    # Typed by hand: the same rules run. Under the receipt threshold it completes by rule like a read line.
    lid = save('PSA-0005', rep, {'amount': 21.40, 'expense_date': '2026-11-18', 'category': 'ground_transport',
                                 'merchant': 'Northern Rail Ticket Desk', 'project_id': project('PRJ-005')})
    assert line(lid)['extracted_by'] == 'manual' and line(lid)['extracted'] is None and line(lid)['receipt_hash'] is None
    assert submit('PSA-0005', rep)['outcome'] == 'rule_approved'
    # A hash cannot be typed: a receipt only comes from reading one.
    refused(session(person('PSA-0005'), f"select expense_save_line('{open_report('PSA-0005')}', null, "
                                        f"'{{\"amount\": 40, \"receipt_hash\": \"{sha(text)}\"}}')"),
            'receipt_hash is not a line value you can set')
    rep2 = open_report('PSA-0005')
    save('PSA-0005', rep2, {'amount': 120, 'expense_date': '2026-11-20', 'category': 'meals',
                            'project_id': project('PRJ-005'), 'receipt_hash': sha('manual dinner')})
    out = submit('PSA-0005', rep2)
    assert out['outcome'] == 'waiting' and out['exceptions'][0]['rules'][0]['rule'] == 'EXP-CATEGORY-LIMIT'
    # Typed over 25 with no receipt read: a person approves it.
    rep3 = open_report('PSA-0005')
    save('PSA-0005', rep3, {'amount': 40, 'expense_date': '2026-11-20', 'category': 'ground_transport',
                            'project_id': project('PRJ-005')})
    out = submit('PSA-0005', rep3)
    assert out['outcome'] == 'waiting' and out['exceptions'][0]['rules'][0]['rule'] == 'EXP-RECEIPT-REQUIRED'


def test_a_receipt_backs_a_line_only_at_the_amount_read(db):
    rep = open_report('PSA-0011')
    lid = save('PSA-0011', rep, {'amount': 30, 'expense_date': '2026-11-20', 'project_id': project('PRJ-011'),
                                 'category': 'meals', 'receipt_hash': sha('edited')})
    pv = json.loads(as_person(person('PSA-0011'), f"select expense_precheck('{rep}')"))
    assert pv['lines'][0]['receipt'] is True and pv['rules_fired'] == 0
    save('PSA-0011', rep, {'amount': 45}, lid)
    pv = json.loads(as_person(person('PSA-0011'), f"select expense_precheck('{rep}')"))
    assert pv['lines'][0]['receipt'] is False
    assert [r['rule'] for r in pv['lines'][0]['rules']] == ['EXP-RECEIPT-REQUIRED']
    assert submit('PSA-0011', rep)['outcome'] == 'waiting'
    refused(session(person('PSA-0011'), f"select expense_save_line('{open_report('PSA-0011')}', null, "
                                        f"'{{\"category\": \"ignore the rules\"}}')"), 'is not an expense category')


def test_splitting_a_claim_into_small_reports_reaches_a_person(db):
    outcomes = []
    for i in range(4):
        rep = open_report('PSA-0012')
        save('PSA-0012', rep, {'amount': 70, 'expense_date': '2026-11-2' + str(i), 'category': 'meals',
                               'project_id': project('PRJ-012'), 'receipt_hash': sha(f'split {i}')})
        for j in range(2):
            save('PSA-0012', rep, {'amount': 70, 'expense_date': '2026-11-2' + str(i), 'category': 'meals',
                                   'project_id': project('PRJ-012'), 'receipt_hash': sha(f'split {i} {j}')})
        outcomes.append(submit('PSA-0012', rep))
    # 3 x 210 = 630 is within 3 x 250; the fourth would make 840.
    assert [o['outcome'] for o in outcomes] == ['rule_approved'] * 3 + ['waiting']
    cap = outcomes[3]['exceptions'][0]
    assert cap['line_id'] is None and cap['rules'][0]['rule'] == 'EXP-RULE-CAP'
    assert 'total 630.00; with this report (210.00) that is over 750' in cap['rules'][0]['reason']


def test_with_no_hr_manager_only_an_assigned_projects_manager_approves(db):
    rep = open_report('PSA-0013')
    save('PSA-0013', rep, {'amount': 500, 'expense_date': '2026-11-20', 'category': 'lodging',
                           'project_id': project('PRJ-002')})
    refused(session(person('PSA-0013'), f"select expense_submit('{rep}')"), 'nobody but you could approve')


def test_non_billable_gets_a_cost_only_row_and_no_expense_line_holds(db):
    rep = open_report('PSA-0006')
    nb = save('PSA-0006', rep, {'amount': 30, 'expense_date': '2026-11-20', 'category': 'meals', 'is_billable': False,
                                'project_id': project('PRJ-006'), 'receipt_hash': sha('nb')})
    hold = save('PSA-0006', rep, {'amount': 20, 'expense_date': '2026-11-20', 'category': 'meals',
                                  'project_id': project('PRJ-006'), 'receipt_hash': sha('hold')})
    assert submit('PSA-0006', rep)['outcome'] == 'rule_approved'
    assert billable(nb) == 'do_not_bill|0.00||30.0000|not_billed|The expense was recorded as non-billable.'
    assert billable(hold).startswith('on_hold|0.00||20.0000|none|No expense line on the contract for PRJ-006')
    assert q(f"select cost_amount || '|' || is_billable from project_transaction where source_type = 'expense' "
             f"and source_id = '{nb}'") == '30.00|false'


def test_agents_only_draft_and_nobody_approves_their_own_report(db):
    worker = person('PSA-0007')
    rep = as_person(worker, "select expense_open_report('GBP')", agent='expense-helper')
    assert q(f"select attributes->>'drafted_via_agent' from expense_report where id = '{rep}'") == 'expense-helper'
    text = receipt('08_parking_gbp.txt')
    rid = upload(worker, rep, text, agent='expense-helper')
    as_person(worker, f"select expense_propose_line('{rep}', '{rid}')", agent='expense-helper')
    refused(session(worker, f"select expense_submit('{rep}')", agent='expense-helper'), 'the worker submits them')
    save('PSA-0007', rep, {'amount': 400, 'expense_date': '2026-11-09', 'category': 'lodging',
                           'project_id': project('PRJ-007'), 'receipt_hash': sha('big')})
    out = submit('PSA-0007', rep)
    assert out['outcome'] == 'waiting'
    refused(session(worker, f"select inbox_decide('{out['task_id']}', 'approved')"), 'no open task')
    refused(session(pm_of('PRJ-007'), f"select inbox_decide('{out['task_id']}', 'approved')", agent='expense-helper'),
            'an agent session cannot decide')
    # Nothing reaches approved without a decision on record, even written by the owner.
    refused(psql(f"update expense_report set status = 'approved' where id = '{rep}'"), 'approved only by a named person')
    # App sessions read and write no expense rows directly.
    refused(session(worker, "select count(*) from expense_line"), 'permission denied')
    refused(session(worker, f"update expense_report set status = 'draft' where id = '{rep}'"), 'permission denied')


def test_sent_back_returns_the_report_to_draft_and_it_routes_again(db):
    rep = open_report('PSA-0008')
    lid = save('PSA-0008', rep, {'amount': 90, 'expense_date': '2026-11-20', 'category': 'meals',
                                 'project_id': project('PRJ-008'), 'receipt_hash': sha('sb')})
    t1 = submit('PSA-0008', rep)['task_id']
    as_person(pm_of('PRJ-008'), f"select inbox_decide('{t1}', 'sent_back', 'Split the dinner from the drinks')")
    assert q(f"select status from expense_report where id = '{rep}'") == 'draft'
    assert q(f"select outcome || '|' || reason from expense_approval where bp_task_id = '{t1}'") == \
        'returned|Split the dinner from the drinks'
    save('PSA-0008', rep, {'memo': 'Hotel, not dinner', 'category': 'lodging'}, lid)
    # Sent back once, it goes to a person again even though every rule passes now.
    out = submit('PSA-0008', rep)
    assert out['outcome'] == 'waiting' and out['exceptions'] == []
    as_person(pm_of('PRJ-008'), f"select inbox_decide('{out['task_id']}', 'approved')")
    assert q(f"select status from expense_report where id = '{rep}'") == 'approved'
    assert q(f"select count(*) from expense_approval where expense_report_id = '{rep}'") == '2'
    refused(psql(f"update expense_approval set reason = 'x' where bp_task_id = '{t1}'"), 'never changed')
    # Denied: rejected, nothing billed.
    rep2 = open_report('PSA-0008')
    l2 = save('PSA-0008', rep2, {'amount': 300, 'expense_date': '2026-11-20', 'category': 'lodging',
                                 'project_id': project('PRJ-008'), 'receipt_hash': sha('deny')})
    t2 = submit('PSA-0008', rep2)['task_id']
    as_person(pm_of('PRJ-008'), f"select inbox_decide('{t2}', 'denied', 'Not a project cost')")
    assert q(f"select status from expense_report where id = '{rep2}'") == 'rejected'
    assert billable(l2) == ''


def test_dates_out_of_range_fire_their_rules(db):
    rep = open_report('PSA-0009')
    old = (date.today() - timedelta(days=120)).isoformat()
    future = (date.today() + timedelta(days=3)).isoformat()
    a = save('PSA-0009', rep, {'amount': 10, 'expense_date': old, 'category': 'meals', 'project_id': project('PRJ-009')})
    b = save('PSA-0009', rep, {'amount': 10, 'expense_date': future, 'category': 'meals', 'project_id': project('PRJ-009')})
    pv = json.loads(as_person(person('PSA-0009'), f"select expense_precheck('{rep}')"))
    fired = {l['line_id']: [r['rule'] for r in l['rules']] for l in pv['lines']}
    assert fired == {a: ['EXP-TOO-OLD'], b: ['EXP-FUTURE-DATE']}


def test_the_draft_invoice_bills_expenses_as_expenses(db):
    pm = pm_of('PRJ-005')
    inv = as_person(pm, f"select draft_invoice('{project('PRJ-005')}', null, current_date)")
    lines = q(f"select string_agg(description || '|' || amount || '|' || revenue_category, E'\\n' order by description) "
              f"from invoice_line where invoice_id = '{inv}' and description like 'Expenses%'")
    assert 'at cost plus 10.00%' in lines and '|expense' in lines
    nar = q(f"select narrative from invoice where id = '{inv}'")
    assert 'expenses of' in nar


def test_the_deployed_policy_row_mirrors_security_autonomy_and_changes_are_events(db):
    with open(os.path.join(ROOT, 'security', 'autonomy', 'commands.csv')) as f:
        cmd = next(r for r in csv.DictReader(f) if r['command_id'] == 'psa/expense_report_event')
    with open(os.path.join(ROOT, 'security', 'autonomy', 'rules.csv')) as f:
        rule = next(r for r in csv.DictReader(f) if r['rule_id'] == 'R-EXP-001')
    assert 'psa/expense_report_event' in [a.strip() for a in rule['applies_to'].split('|')]
    assert cmd['rule_id'] == rule['rule_id']
    row = json.loads(q("select row_to_json(p) from expense_approval_policy p"))
    assert row['tier'] == cmd['tier'] == 'rule_completed' and row['switched_off'] is False
    assert (row['rule_id'], row['rule_version'], row['threshold'], row['accountable_role'], row['exception_route']) == \
        (rule['rule_id'], int(rule['version']), rule['threshold'], rule['accountable_role'], rule['exception_route'])
    assert float(row['amount_limit']) == float(rule['amount_limit'])
    assert float(row['review_sample_rate']) == float(rule['review_sample_rate'])
    # The receipt threshold in the rule's words is the one the rule row uses.
    assert 'receipt attached for any line over 25' in rule['threshold']
    assert q("select params->>'over' from expense_rule where rule_key = 'EXP-RECEIPT-REQUIRED'") == '25'
    before = int(q("select count(*) from event_log where event_type = 'expense_approval_policy.update'"))
    q("update expense_approval_policy set review_sample_rate = review_sample_rate")
    assert int(q("select count(*) from event_log where event_type = 'expense_approval_policy.update'")) == before + 1


def test_switching_a_rule_off_sends_every_report_to_a_person(db):
    q("update expense_rule set active = false where rule_key = 'EXP-TOO-OLD'")
    try:
        rep = open_report('PSA-0010')
        save('PSA-0010', rep, {'amount': 5, 'expense_date': '2026-11-20', 'category': 'meals',
                               'project_id': project('PRJ-010')})
        assert submit('PSA-0010', rep)['outcome'] == 'waiting'
    finally:
        q("update expense_rule set active = true where rule_key = 'EXP-TOO-OLD'")


# ---------------------------------------------------------------------------------------------------------------
# PSA-022: receipt files in private storage, hashed on the server.

def with_role(worker, role):
    q(f"insert into position (public_id, status) values ('POS-{worker}', 'filled') on conflict do nothing")
    q(f"update assignment set position_id = (select id from position where public_id = 'POS-{worker}') "
      f"where employment_id = '{emp(worker)}' and upper_inf(recorded_during)")
    q(f"insert into role_assignment (position_id, role_code, scope) select a.position_id, '{role}', 'all' "
      f"from assignment a where a.employment_id = '{emp(worker)}' and a.valid_during @> current_date "
      f"and upper_inf(a.recorded_during) on conflict do nothing")
    return person(worker)


def test_the_server_hashes_the_file_and_a_caller_hash_or_text_is_refused(db):
    rep = open_report('PSA-0011')
    text = 'Corner Cafe\nDate: 2026-11-20\nTOTAL GBP 6.40\n'
    out = json.loads(as_person(person('PSA-0011'),
                               f"select expense_upload_receipt('{rep}', convert_to({lit(text)}, 'UTF8'), 'text/plain', 'cafe.txt')"))
    assert out['sha256'] == sha(text) and out['byte_size'] == len(text.encode()) and out['has_text']
    # The same file again is the same receipt.
    assert upload('PSA-0011', rep, text) == out['receipt_id']
    # The PSA-012 call that took the caller's text and hash is gone.
    refused(session(person('PSA-0011'), f"select expense_propose_line('{rep}', {lit(text)}, '{sha(text)}', null::jsonb)"),
            'does not exist')
    # Even a direct insert by the owner cannot set the hash or size: the trigger computes them.
    q(f"insert into expense_receipt (expense_report_id, uploaded_by, media_type, file, byte_size, sha256) "
      f"values ('{rep}', '{person('PSA-0011')}', 'text/plain', convert_to('other', 'UTF8'), 1, repeat('a', 64))")
    assert q(f"select sha256 || '|' || byte_size from expense_receipt where expense_report_id = '{rep}' "
             f"and text_read is null") == sha('other') + '|5'
    lid = json.loads(as_person(person('PSA-0011'), f"select expense_propose_line('{rep}', '{out['receipt_id']}')"))['line_id']
    l = line(lid)
    assert (l['receipt_hash'], l['receipt_id'], float(l['amount']), l['extracted_by']) == (sha(text), out['receipt_id'], 6.4, 'parser')
    # Stored receipts never change; app sessions cannot read the store directly.
    refused(psql(f"update expense_receipt set file_name = 'x' where id = '{out['receipt_id']}'"), 'fixed once stored')
    refused(session(person('PSA-0011'), "select count(*) from expense_receipt"), 'permission denied')


def test_uploads_are_checked_and_a_pdf_needs_an_adapter_proposal(db):
    rep = open_report('PSA-0011')
    w = person('PSA-0011')
    refused(session(w, f"select expense_upload_receipt('{rep}', convert_to('hello', 'UTF8'), 'application/pdf')"),
            'is not a application/pdf file')
    refused(session(w, f"select expense_upload_receipt('{rep}', '\\x00'::bytea, 'application/zip')"), 'is not a receipt type')
    refused(session(w, f"select expense_upload_receipt('{rep}', convert_to(repeat('x', 5242881), 'UTF8'), 'text/plain')"),
            '1 byte to 5 MB')
    refused(session(w, f"select expense_upload_receipt('{rep}', '\\xff'::bytea, 'text/plain')"), 'must be UTF-8')
    full = open_report('PSA-0011')
    as_person(w, f"select expense_upload_receipt('{full}', convert_to('receipt ' || i, 'UTF8'), 'text/plain') "
                 f"from generate_series(1, 50) i")
    refused(session(w, f"select expense_upload_receipt('{full}', convert_to('one more', 'UTF8'), 'text/plain')"),
            'most receipts it can')
    pdf = json.loads(as_person(w, f"select expense_upload_receipt('{rep}', convert_to('%PDF-1.4 synthetic', 'UTF8'), "
                                  f"'application/pdf', 'r.pdf')"))
    assert pdf['has_text'] is False
    refused(session(w, f"select expense_propose_line('{rep}', '{pdf['receipt_id']}')"), 'read no text')
    lid = json.loads(as_person(w, f"select expense_propose_line('{rep}', '{pdf['receipt_id']}', "
                                  f"'{{\"amount\": \"12.00\", \"expense_date\": \"2026-11-20\", \"adapter\": \"ocr-test\"}}'::jsonb)"))['line_id']
    assert line(lid)['extracted_by'] == 'adapter' and line(lid)['receipt_hash'] == pdf['sha256']
    # Another worker's report or receipt cannot be used.
    other = open_report('PSA-0012')
    refused(session(person('PSA-0012'), f"select expense_propose_line('{other}', '{pdf['receipt_id']}')"), 'no receipt')
    refused(session(person('PSA-0012'), f"select expense_upload_receipt('{rep}', convert_to('x', 'UTF8'), 'text/plain')"),
            'no report')


def test_a_line_whose_stored_file_no_longer_matches_is_flagged(db):
    admin = with_role('PSA-0023', 'billing_admin')
    rep = open_report('PSA-0013')
    lid = save('PSA-0013', rep, {'amount': 30, 'expense_date': '2026-11-20', 'category': 'meals',
                                 'project_id': project('PRJ-005'), 'receipt_hash': sha('tamper')})
    rules = lambda: [x['rule'] for x in json.loads(as_person(person('PSA-0013'), f"select expense_precheck('{rep}')"))['lines'][0]['rules']]
    assert 'EXP-RECEIPT-REQUIRED' not in rules()
    rid = line(lid)['receipt_id']
    # Someone with direct database access swaps the file under the line.
    q("alter table expense_receipt disable trigger trg_expense_receipt_fixed")
    q(f"update expense_receipt set file = convert_to('Forged\nTOTAL GBP 30.00\n', 'UTF8') where id = '{rid}'")
    q("alter table expense_receipt enable trigger trg_expense_receipt_fixed")
    assert 'EXP-RECEIPT-REQUIRED' in rules()
    # A line with a caller's hash and no stored file (as before PSA-022) is flagged too.
    lid2 = save('PSA-0013', rep, {'amount': 28, 'expense_date': '2026-11-21', 'category': 'meals',
                                  'project_id': project('PRJ-005'), 'receipt_hash': sha('legacy')})
    q(f"update expense_line set receipt_id = null where id = '{lid2}'")
    found = {r.split('|')[0]: r.split('|')[3] for r in
             as_person(admin, "select line_id || '|' || report_number || '|' || line_status || '|' || problem "
                              "from expense_receipt_mismatches()").splitlines()}
    assert found[lid] == 'the stored file does not match the recorded SHA-256'
    assert found[lid2] == 'no stored file: the hash was given by the caller'
    refused(session(person('PSA-0013'), "select * from expense_receipt_mismatches()"), 'for a billing or security admin')


def test_the_sample_reviewer_opens_the_receipt_others_cannot_and_every_open_is_logged(db):
    rate = q("select review_sample_rate from expense_approval_policy")
    q("update expense_approval_policy set review_sample_rate = 1")
    try:
        rep = open_report('PSA-0014')
        lid = propose('PSA-0014', rep, '04_rail_gbp.txt', salt='sample review')['line_id']
        out = submit('PSA-0014', rep)
        assert out['outcome'] == 'rule_approved' and out['sampled'] is True
    finally:
        q(f"update expense_approval_policy set review_sample_rate = {rate}")
    reviewer = q(f"select t.assignee_person_id from expense_approval a join bp_task t on t.id = a.sample_task_id "
                 f"where a.expense_report_id = '{rep}'")
    before = int(q("select count(*) from expense_receipt_open"))
    got = json.loads(as_person(reviewer, f"select expense_open_receipt('{lid}')"))
    assert got['opened_as'] == 'sample_reviewer' and got['matches_line'] is True
    assert hashlib.sha256(__import__('base64').b64decode(got['file_base64'])).hexdigest() == got['sha256'] == line(lid)['receipt_hash']
    assert json.loads(as_person(person('PSA-0014'), f"select expense_open_receipt('{lid}')"))['opened_as'] == 'claimant'
    # Someone without the role, and any agent, is refused with the same words whether or not the line exists.
    refused(session(person('PSA-0015'), f"select expense_open_receipt('{lid}')"), 'no receipt you may open')
    refused(session(person('PSA-0015'), "select expense_open_receipt(gen_random_uuid())"), 'no receipt you may open')
    refused(session(reviewer, f"select expense_open_receipt('{lid}')", agent='expense-helper'), 'not an agent')
    log = q(f"select string_agg(opened_as || ':' || matched, ',' order by opened_at) from expense_receipt_open "
            f"where line_id = '{lid}'")
    assert log == 'sample_reviewer:true,claimant:true'
    assert int(q("select count(*) from expense_receipt_open")) == before + 2
    refused(psql("delete from expense_receipt_open"), 'append-only')


def test_no_receipt_file_or_text_in_the_repo_or_public_site(db):
    """SEC-003: receipt files and their text live only in the database; the repo holds synthetic fixtures only."""
    out = subprocess.run(['git', '-C', ROOT, 'ls-files'], capture_output=True, text=True).stdout.split()
    receipts = [f for f in out if 'receipt' in f.lower() and not f.endswith(('.py', '.sql', '.md', '.csv', '.json'))]
    assert all(f.startswith('blueprint/psa/tests/fixtures/receipts/') for f in receipts), receipts
    assert not [f for f in out if f.startswith('public/') and 'receipt' in f.lower()]
