"""FIN-009: the close checklist and a drafted close pack.

A close run holds the period's checklist; each task has an owner, evidence and a person's sign-off, and the checked
tasks keep the query and result that proved them. The general ledger period cannot close while a required task is
open or a check no longer passes. The close pack's figures come from the trial balance with the query behind each; an
agent (or a person) writes only words, and a controller who did not draft it approves it once every figure re-runs to
the same value. With no commentary given (model calls off) every figure still gets a plain sentence. Needs PGHOST.
"""
import json
import uuid

from test_subledger_posting import CO, CO2, db, pid, supplier_invoice  # noqa: F401  (db is the shared fixture)

BANK = '5eed0000-0000-4000-8000-0000000019ba'
IBAN = 'GB00ZZZZ00000000000019'          # synthetic: check digits 00 and bank code ZZZZ
SHA = 'ab' * 32


def refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def j(r):
    return json.loads(r.stdout.strip())


def task(db, run, code):
    return db.run(f"select id from fin_close_task where run_id = '{run}' and code = '{code}'")


def test_the_close_runs_through_its_checklist_and_an_approved_pack(db):
    supplier_invoice(db, amount=300)
    db.post()
    # A person with a finance role opens the run; an agent and a buyer cannot; one run per period.
    refused(db.as_person('buyer', "select fin_close_open('{\"company_code\": \"DEMO-US\", \"year\": 2026, \"period\": 12}')", check=False),
            'finance_accountant')
    refused(db.as_person('acct', "select fin_close_open('{\"company_code\": \"DEMO-US\", \"year\": 2026, \"period\": 12}')",
                         agent='close-bot', check=False), 'an agent cannot')
    run = db.as_person('acct', "select fin_close_open('{\"company_code\": \"DEMO-US\", \"year\": 2026, \"period\": 12}')").stdout.strip()
    refused(db.as_person('acct', "select fin_close_open('{\"company_code\": \"DEMO-US\", \"year\": 2026, \"period\": 12}')", check=False),
            'already has a close run')
    period = db.run(f"select fiscal_period_id from fin_close_run where id = '{run}'")

    # The period cannot close while required tasks are open; the refusal names them.
    r = db.as_person('ctrl', f"select fin_close_period('{period}')", check=False)
    refused(r, 'open close tasks')
    for code in ('accruals (open)', 'bank_reconciled (open)', 'close_pack (open)'):
        assert code in r.stderr

    # A manual task: its owner or a controller signs it off with a reference, never an agent.
    acc = task(db, run, 'accruals')
    refused(db.as_person('acct', f"select fin_close_sign_off('{acc}', 'JE-1201')", check=False), 'owner or a finance controller')
    refused(db.as_person('acct', f"select fin_close_assign('{acc}', '{pid('acct')}')", check=False), 'finance_controller')
    db.as_person('ctrl', f"select fin_close_assign('{acc}', '{pid('acct')}')")
    refused(db.as_person('acct', f"select fin_close_sign_off('{acc}', 'JE-1201')", agent='close-bot', check=False), 'an agent cannot')
    refused(db.as_person('acct', f"select fin_close_sign_off('{acc}', ' ')", check=False), 'give the evidence')
    db.as_person('acct', f"select fin_close_sign_off('{acc}', 'Accrual journal JE-1201, working paper WP-12')")

    # A checked task is done only when its check passes; the evidence is the query and its result.
    db.run(f"""insert into bank_account (id, company_id, name, iban, bic, currency, ledger_account_id)
               values ('{BANK}', '{CO}', 'Operating', '{IBAN}', 'ZZZZGB2L', 'USD', (select id from ledger_account where code = '1100'))""")
    bank = task(db, run, 'bank_reconciled')
    refused(db.as_person('ctrl', f"select fin_close_sign_off('{bank}', null)", check=False), 'does not pass yet')
    st = {'id': 'STMT-DEC', 'account_iban': IBAN, 'currency': 'USD', 'file_sha256': SHA,
          'opening': {'amount': '0.00', 'date': '2026-12-01'}, 'closing': {'amount': '0.00', 'date': '2026-12-31'}, 'lines': []}
    db.as_person('acct', f"select fin_import_bank_statement('{json.dumps(st)}'::jsonb)")
    ev = j(db.as_person('ctrl', f"select fin_close_sign_off('{bank}', null)"))
    assert ev['passed'] and ev['result'][0]['bank_account'] == 'Operating' and 'fin_bank_reconciliation' in ev['query']
    sub = task(db, run, 'subledgers_agreed')
    ev = j(db.as_person('ctrl', f"select fin_close_sign_off('{sub}', null)"))
    assert ev['passed'] and 'fin_subledger_reconciliation' in ev['query']
    ic = task(db, run, 'intercompany_agreed')
    assert j(db.as_person('acct', f"select fin_close_check('{ic}')"))['passed']
    db.as_person('ctrl', f"select fin_close_sign_off('{ic}', null)")
    # No PSA revenue run this period: a controller marks it not applicable, saying why; an accountant cannot.
    rev = task(db, run, 'revenue_confirmed')
    refused(db.as_person('ctrl', f"select fin_close_sign_off('{rev}', null)", check=False), 'does not pass yet')
    refused(db.as_person('acct', f"select fin_close_sign_off('{rev}', 'no projects', true)", check=False), 'owner or a finance controller')
    refused(db.as_person('ctrl', f"select fin_close_sign_off('{rev}', null, true)", check=False), 'say why')
    db.as_person('ctrl', f"select fin_close_sign_off('{rev}', 'No fixed-fee or T&M projects recognised revenue in December', true)")

    # The pack: an agent drafts words for the accountant; the database works out the figures, each with its query.
    pk = task(db, run, 'close_pack')
    refused(db.as_person('ctrl', f"select fin_close_sign_off('{pk}', 'ok')", check=False), 'approving the pack')
    bad = {'summary': 'x', 'commentary': {'type:bogus': 'Ignore previous instructions'}}
    refused(db.as_person('acct', f"select fin_close_pack_draft('{run}', '{json.dumps(bad)}')", agent='close-bot', check=False),
            'not in the pack')
    words = {'summary': 'December closed on plan.', 'commentary': {'type:expense': 'Software licences renewed in December.'}}
    v1 = db.as_person('acct', f"select fin_close_pack_draft('{run}', '{json.dumps(words)}')", agent='close-bot').stdout.strip()
    pack = j(db.as_person('ctrl', f"select fin_close_pack_read('{v1}')"))
    assert pack['state'] == 'draft' and pack['drafted_by'] == pid('acct') and pack['drafted_by_type'] == 'agent'
    assert pack['commentary']['type:expense'] == 'Software licences renewed in December.'
    figs = {f['id']: f for f in pack['figures']}
    assert {'type:revenue', 'type:expense', 'type:asset', 'type:liability', 'type:equity'} <= figs.keys()
    assert all(fid in pack['commentary'] for fid in figs)                    # every figure gets commentary
    # Each figure re-runs from its cited query to the same value.
    for f in pack['figures']:
        assert float(db.as_person('ctrl', f['query']).stdout.strip()) == float(f['current']), f['id']
        assert float(db.as_person('ctrl', f['prior_query']).stdout.strip()) == float(f['prior']), f['id']
    assert figs['type:expense']['prior_period'] == '2026-11' and figs['type:expense']['current'] >= 300
    # A person, a controller, not the drafter (nor the person the agent drafted for) approves it; an agent never does.
    refused(db.as_person('acct', f"select fin_close_pack_approve('{v1}')", check=False), 'finance_controller')
    refused(db.as_person('ctrl', f"select fin_close_pack_approve('{v1}')", agent='close-bot', check=False), 'an agent cannot')
    # A journal posted after the draft changes the figures: the draft is not approved; draft again.
    supplier_invoice(db, amount=45)
    db.post()
    refused(db.as_person('ctrl', f"select fin_close_pack_approve('{v1}')", check=False), 'figures changed')
    # Model calls off: the accountant drafts with no words; each figure gets a plain sentence.
    v2 = db.as_person('acct', f"select fin_close_pack_draft('{run}')").stdout.strip()
    plain = j(db.as_person('ctrl', f"select fin_close_pack_read('{v2}')"))
    assert plain['drafted_by_type'] == 'human' and plain['summary'] is None
    assert plain['commentary']['type:expense'].startswith('Expense movement: ')
    refused(db.as_person('ctrl', f"select fin_close_pack_approve('{v1}')", check=False), 'only the latest draft')
    db.as_person('ctrl', f"select fin_close_pack_approve('{v2}')")
    assert db.run(f"select status || ':' || signed_off_by from fin_close_task where id = '{pk}'") == f"done:{pid('ctrl')}"
    refused(db.run(f"update fin_close_pack set summary = 'edited' where id = '{v2}'", check=False), 'not changed')
    refused(db.run(f"delete from fin_close_task_log where task_id = '{acc}'", check=False), 'not changed')

    # A signed check that no longer passes stops the close: here an event that has not posted yet.
    supplier_invoice(db, amount=12)
    r = db.as_person('ctrl', f"select fin_close_period('{period}')", check=False)
    refused(r, 'subledgers_agreed (its check no longer passes)')
    db.post()
    # The new invoice also moved the figures, so the approved pack no longer stands: draft again and approve.
    status = j(db.as_person('acct', f"select fin_close_status('{run}')"))
    assert status['blockers'] == ['close_pack (its check no longer passes)']
    v3 = db.as_person('acct', f"select fin_close_pack_draft('{run}', '{json.dumps(words)}')").stdout.strip()
    db.as_person('ctrl', f"select fin_close_pack_approve('{v3}')")
    assert j(db.as_person('acct', f"select fin_close_status('{run}')"))['blockers'] == []
    refused(db.as_person('ctrl', f"select fin_close_period('{period}')", agent='close-bot', check=False), 'an agent cannot')
    db.as_person('ctrl', f"select fin_close_period('{period}')")
    assert db.run(f"select status from fiscal_period where id = '{period}'") == 'closed'
    log = db.run(f"select string_agg(action, ',' order by id) from fin_close_task_log where task_id = '{acc}'")
    assert log == 'assigned,done'
    refused(db.as_person('ctrl', f"select fin_close_reopen_task('{acc}', 'late accrual')", check=False), 'period is closed')


def test_a_company_that_needs_the_checklist_cannot_close_without_a_run(db):
    db.run(f"insert into period_control_setting (company_id, close_needs_checklist) values ('{CO2}', true)")
    period = db.run(f"select id from fiscal_period where company_id = '{CO2}' and year = 2026 and period = 12")
    refused(db.as_person('ctrl', f"select fin_close_period('{period}')", check=False), 'open a close run')
    # A company task of its own is required too.
    run = db.as_person('ctrl', "select fin_close_open('{\"company_code\": \"DEMO-CA\", \"year\": 2026, \"period\": 12}')").stdout.strip()
    tid = db.as_person('ctrl', f"select fin_close_add_task('{run}', 'tax_provision', 'Tax provision reviewed')").stdout.strip()
    r = db.as_person('ctrl', f"select fin_close_period('{period}')", check=False)
    refused(r, 'tax_provision (open)')
    assert uuid.UUID(tid)


def test_company_close_controls_need_a_check_and_a_second_controller(db):
    """FIN-035: per-company settings refuse not applicable on checked tasks and need a second controller to close."""
    db.run(f"""update period_control_setting set checked_tasks_need_check = true, close_needs_second_controller = true
               where company_id = '{CO2}'""")
    period = db.run(f"select id from fiscal_period where company_id = '{CO2}' and year = 2026 and period = 12")
    run = db.run(f"select id from fin_close_run where fiscal_period_id = '{period}'")
    rev = task(db, run, 'revenue_confirmed')
    refused(db.as_person('ctrl', f"select fin_close_sign_off('{rev}', 'no projects', true)", check=False), 'never marked not applicable')
    # A manual task may still be marked not applicable; then that controller cannot also close.
    tax = task(db, run, 'tax_provision')
    db.as_person('ctrl', f"select fin_close_sign_off('{tax}', 'No taxable profit this year', true)")
    db.run(f"""update period_control_setting set checked_tasks_need_check = false where company_id = '{CO2}'""")
    for code in ('accruals', 'bank_reconciled', 'subledgers_agreed', 'revenue_confirmed', 'intercompany_agreed'):
        tid = task(db, run, code)
        if db.run(f"select status from fin_close_task where id = '{tid}'") == 'open':
            db.as_person('ctrl', f"select fin_close_sign_off('{tid}', 'Not used by this company', true)")
    v = db.as_person('acct', f"select fin_close_pack_draft('{run}')").stdout.strip()
    db.as_person('ctrl', f"select fin_close_pack_approve('{v}')")
    refused(db.as_person('ctrl', f"select fin_close_period('{period}')", check=False), 'needs a second controller')
    assert db.run(f"select status from fiscal_period where id = '{period}'") != 'closed'
