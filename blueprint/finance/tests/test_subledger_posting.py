"""FIN-007: sub-ledger events post to the ledger through posting rules held as data.

Customer invoices arrive the way PSA-005 sends them: a CloudEvents envelope in core.outbox, which the poster's relay
(fin_relay_psa_invoices, FIN-020) hands to Finance's one intake. PSA_SEND below writes such an outbox row in a test.
Supplier invoices are Finance's own: approved through FIN-021, then fin_emit_document_event. Needs PGHOST.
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
CO2 = '5eed0000-0000-4000-8000-000000000002'
NAMES = ('acct', 'ctrl', 'buyer', 'acct_us')
PEOPLE = {n: (str(uuid.uuid4()), str(uuid.uuid4())) for n in NAMES}


def pid(n):
    return PEOPLE[n][0]


class DB:
    def __init__(self, name):
        self.name = name

    def run(self, q, check=True):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', q],
                           capture_output=True, text=True)
        assert r.returncode == 0 or not check, r.stderr
        return r.stdout.strip() if check else r

    def as_person(self, who, q, agent=None, check=True):
        claims = {'sub': PEOPLE[who][1], **({'via_agent': agent} if agent else {})}
        script = (f"begin; set local role core_app; set local request.jwt.claims = '{json.dumps(claims)}'; {q}; commit;")
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-c', script],
                           capture_output=True, text=True)
        assert r.returncode == 0 or not check, r.stderr
        return r

    def post(self, who='acct', dry=False, agent=None, check=True):
        r = self.as_person(who, f"select fin_post_subledger_events({str(dry).lower()})", agent=agent, check=check)
        return json.loads(r.stdout.strip()) if r.returncode == 0 else r


# Test-only stand-in for PSA's billing service: writes the PSA-005 envelope (invoice_event_envelope) to core.outbox, runs
# Finance's relay, and returns the event Finance accepted, or raises the refusal Finance recorded.
PSA_SEND = """
create function psa_invoice_event(p_invoice uuid, p_number text, p_company_code text, p_date date, p_customer_code text,
                                  p_lines jsonb, p_type text default 'customer_invoice.approved', p_reverses uuid default null,
                                  p_raise boolean default true, p_service text default null, p_event boolean default true)
returns uuid language plpgsql as $$
declare ob bigint; ev uuid; err text; env jsonb; le bigint;
begin
  env := jsonb_build_object(
    'specversion', '1.0', 'id', p_invoice::text, 'source', '/psa/billing', 'type', p_type, 'subject', 'invoice/' || p_invoice,
    'time', now(), 'datacontenttype', 'application/json',
    'data', jsonb_build_object('company_code', p_company_code, 'accounting_date', p_date,
                               'currency', (select base_currency from company where code = p_company_code),
                               'memo', 'Customer invoice ' || p_number,
                               'document', jsonb_strip_nulls(jsonb_build_object('kind', 'customer_invoice', 'id', p_invoice,
                                                                                'number', p_number, 'reverses', p_reverses)),
                               'party', jsonb_build_object('kind', 'customer', 'code', p_customer_code, 'name', 'Customer'),
                               'lines', p_lines));
  -- As PSA's invoice command does: the event (for a person, or for p_service to forge one) and its outbox row.
  if p_service is not null then
    insert into service_account (name, purpose, tables, expires_on, owner_person_id) values (p_service, 'Test job that can queue outbox rows', '{outbox}', current_date + 30, (select id from person order by id limit 1))
    on conflict do nothing;
  end if;
  if p_event then
    insert into event_log (event_type, subject_type, subject_id, payload, actor_person_id, actor_service)
    values (p_type, 'invoice', p_invoice, env, case when p_service is null then (select id from person order by id limit 1) end, p_service)
    returning id into le;
  end if;
  insert into outbox (topic, event_id, subject_id, payload) values (p_type, le, p_invoice, env) returning id into ob;
  perform fin_relay_psa_invoices();
  select id into ev from fin_subledger_event where source = '/psa/billing' and ce_id = p_invoice::text;
  if ev is null and p_raise then
    select error into err from fin_relay_refusal where outbox_id = ob;
    raise exception '%', coalesce(err, 'not relayed');
  end if;
  return ev;
end $$;
"""


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('PGHOST not set')
    name = f'fin_sl_{uuid.uuid4().hex[:10]}'
    subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}'], check=True)
    try:
        subprocess.run([str(ROOT / 'blueprint' / 'core' / 'migrate.sh'), '-d', name], check=True, capture_output=True)
        for f in (FIN / 'schema.sql', FIN / 'seed' / 'seed.sql'):
            subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', str(f)], check=True, capture_output=True)
        d = DB(name)
        d.run(PSA_SEND)
        for i, n in enumerate(NAMES):
            p, uid = PEOPLE[n]
            d.run(f"""
              insert into person (id, public_id, preferred_name, legal_name, auth_user_id)
                values ('{p}', 'P-SL-{i}', '{n}', '{{"given":"{n}"}}', '{uid}');
              insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
                values ('{p}', '{p}', 'W-SL-{i}', 'employee', 'active', '2020-01-01');
              insert into position (id, public_id, status) values ('{p}', 'POS-SL-{i}', 'filled');
              with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                         values ('worker.hired', 'employment', '{p}', 'seed') returning id)
              insert into assignment (employment_id, position_id, valid_during, event_id)
                select '{p}', '{p}', daterange('2020-01-01', null), id from e;""")
        d.run(f"""insert into role_assignment (position_id, role_code, scope) values
                    ('{pid('acct')}', 'finance_accountant', 'all'), ('{pid('ctrl')}', 'finance_controller', 'all')""")
        # acct_us holds finance_accountant for DEMO-US only; DEMO-CA is a second company it cannot see.
        d.run(f"""insert into org_unit (id, org_type, code, name, company_id)
                      values ('5eed0000-0000-4000-8000-0000000000b1', 'company', 'DEMO-US-ORG', 'Demo US', '{CO}');
                    insert into role_assignment (position_id, role_code, scope, org_unit_id)
                      values ('{pid('acct_us')}', 'finance_accountant', 'org', '5eed0000-0000-4000-8000-0000000000b1');
                    insert into company (id, code, name, base_currency, country)
                      values ('{CO2}', 'DEMO-CA', 'Demo Canada', 'USD', 'CA');
                    insert into fiscal_year (id, company_id, code, starts_on, ends_on)
                      values ('5eed0000-0000-4000-8000-0000000000f2', '{CO2}', 'FY2026', '2026-01-01', '2026-12-31');
                    insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on, status)
                      select '{CO2}', '5eed0000-0000-4000-8000-0000000000f2', 2026, m, make_date(2026, m, 1),
                             (make_date(2026, m, 1) + interval '1 month - 1 day')::date, case when m < 12 then 'closed' else 'open' end
                        from generate_series(1, 12) m;""")
        yield d
    finally:
        subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)'])


def customer_invoice(db, lines=None, number=None, company='DEMO-US', day='current_date', inv=None):
    inv = inv or str(uuid.uuid4())
    lines = lines or [{'amount': 1200, 'category': 'consulting', 'description': 'Implementation',
                       'dimensions': {'project': 'PRJ-001', 'cost_center': 'CC100'}},
                      {'amount': 300.5, 'category': 'consulting', 'description': 'Training',
                       'dimensions': {'project': 'PRJ-001', 'cost_center': 'CC300'}}]
    return db.run(f"""select psa_invoice_event('{inv}', '{number or 'INV-' + inv[:6]}', '{company}', {day},
                                                         'C-0042', '{json.dumps(lines)}')""")


def supplier_invoice(db, category='software', amount=480):
    """An approved supplier invoice through FIN-021 (CC300 has no holder, so the controller approves), then its event."""
    doc = str(uuid.uuid4())
    db.run(f"""insert into document (id, doc_type, company_id, party_id, number, doc_date, currency, total, created_by, created_by_type)
               values ('{doc}', 'supplier_invoice', '{CO}', '5eed0000-0000-4000-8000-0000000000e2', 'SI-{doc[:6]}', current_date,
                       'USD', {amount}, '{pid('buyer')}', 'human');
               insert into document_line (id, document_id, line_no, category_id, description, amount)
                 values ('{doc}', '{doc}', 1, (select id from category where code = '{category}'), 'Licences', {amount});
               insert into line_dimension values
                 ('{doc}', 'cost_center', (select id from dimension_value where code = 'CC300'), 1),
                 ('{doc}', 'project', (select id from dimension_value where code = 'PRJ-001'), 1);""")
    db.as_person('acct', f"select fin_submit_for_approval('{doc}')")
    task = db.run(f"""select t.id from bp_task t join fin_document_approval b on b.bp_instance_id = t.bp_instance_id
                      where b.document_id = '{doc}' and t.status = 'open'""")
    db.as_person('ctrl', f"select fin_decide('{task}', 'approved')")
    assert db.run(f"select state from document where id = '{doc}'") == 'approved'
    return db.run(f"select fin_emit_document_event('{doc}')")


def journal_of(db, event):
    return db.run(f"select journal_id from fin_subledger_event where id = '{event}'")


def lines_of(db, journal):
    return json.loads(db.run(f"""select json_agg(json_build_object('account', la.code, 'debit', jl.debit, 'credit', jl.credit,
                                                                  'dimensions', jl.dimensions) order by la.code, jl.debit, jl.credit)
                                  from journal_line jl join ledger_account la on la.id = jl.ledger_account_id
                                 where jl.journal_id = '{journal}'"""))


# ---- acceptance criteria -------------------------------------------------------------------------------------------

def test_a_customer_and_a_supplier_invoice_each_post_one_balanced_journal_with_dimensions(db):
    ci, si = customer_invoice(db), supplier_invoice(db)
    out = db.post()
    assert out['posted'] == 2 and out['exceptions'] == []
    for ev in (ci, si):
        j = journal_of(db, ev)
        assert j and db.run(f"select count(*) from journal where id = '{j}'") == '1'
        lines = lines_of(db, j)
        assert sum(float(x['debit']) for x in lines) == sum(float(x['credit']) for x in lines)
        cost = [x for x in lines if x['account'] in ('4000', '6400')]
        assert cost and all(x['dimensions'].keys() == {'project', 'cost_center'} for x in cost)
    assert lines_of(db, journal_of(db, ci))[0] == {'account': '1200', 'debit': 1500.5, 'credit': 0, 'dimensions': {}}
    si_lines = lines_of(db, journal_of(db, si))
    assert si_lines[0]['account'] == '2000' and float(si_lines[0]['credit']) == 480
    assert si_lines[1]['dimensions'] == {'project': 'PRJ-001', 'cost_center': 'CC300'}
    assert db.run(f"select journal_source from journal where id = '{journal_of(db, si)}'") == 'supplier_invoice'
    # Posting again posts nothing new.
    assert db.post()['posted'] == 0


def test_the_reconciliation_is_zero_on_seed_data_and_shows_a_deliberate_mismatch(db):
    rec = lambda: {r['account_code']: r for r in json.loads(db.as_person(
        'acct', f"select json_agg(r) from fin_subledger_reconciliation('{CO}') r").stdout.strip())}
    before = rec()
    assert set(before) == {'1200', '2000'}
    assert all(float(r['difference']) == 0 and r['unposted_events'] == 0 for r in before.values())
    assert float(before['1200']['subledger_total']) == 1500.5 and float(before['2000']['subledger_total']) == -480
    # A reviewer posts a manual journal straight to the receivables control account.
    key = f"manual:{uuid.uuid4()}:v1"
    db.as_person('acct', f"""select fin_post_journal('{json.dumps({
        'idempotency_key': key,
        'header': {'company_code': 'DEMO-US', 'accounting_date': str(db.run('select current_date')), 'journal_source': 'manual',
                   'memo': 'Deliberate mismatch', 'source_document': {'kind': 'manual', 'id': str(uuid.uuid4()), 'number': 'M-1'}},
        'lines': [{'account': '1200', 'debit': '25.00'}, {'account': '4000', 'credit': '25.00'}]})}')""")
    after = rec()
    assert float(after['1200']['difference']) == -25 and float(after['2000']['difference']) == 0


def test_changing_a_rule_row_changes_the_next_posting_and_the_version_is_kept(db):
    db.run("insert into ledger_account (code, name, account_type, valid_from) values ('4100', 'Training revenue', 'revenue', '2020-01-01')")
    out = json.loads(db.as_person('ctrl', """select fin_set_posting_rule('{"rule_code": "ar_training", "event_type": "customer_invoice.approved",
        "basis": "line", "condition": {"category": "training"}, "side": "credit", "account_code": "4100",
        "dimensions": ["project"], "priority": 10, "reason": "Training to its own account"}')""").stdout.strip())
    assert out == {'changed': True, 'rule_code': 'ar_training', 'version': 1}
    ev = customer_invoice(db, [{'amount': 90, 'category': 'training', 'dimensions': {'project': 'PRJ-001', 'cost_center': 'CC100'}}])
    db.post()
    lines = lines_of(db, journal_of(db, ev))
    assert [x['account'] for x in lines] == ['1200', '4100'] and lines[1]['dimensions'] == {'project': 'PRJ-001'}
    used = db.as_person('acct', f"select json_agg(r order by r.rule_code) from fin_journal_posting_rules('{journal_of(db, ev)}') r").stdout
    assert json.loads(used) == [{'rule_code': 'ar_control', 'version': 1}, {'rule_code': 'ar_training', 'version': 1}]
    # Version 2 moves training to the main revenue account; the next event follows it with no code change.
    db.as_person('ctrl', """select fin_set_posting_rule('{"rule_code": "ar_training", "account_code": "4000", "reason": "Merge revenue"}')""")
    ev2 = customer_invoice(db, [{'amount': 10, 'category': 'training', 'dimensions': {'project': 'PRJ-001'}}])
    db.post()
    assert [x['account'] for x in lines_of(db, journal_of(db, ev2))] == ['1200', '4000']
    assert db.run(f"select rules_used from fin_subledger_event where id = '{ev2}'").count('"version": 2') == 1
    assert [x['account'] for x in lines_of(db, journal_of(db, ev))] == ['1200', '4100']   # the earlier journal stands


def test_an_event_no_rule_covers_lands_on_the_exception_list_and_posts_nothing(db):
    db.run("insert into category (kind, code, name) values ('spend', 'travel', 'Travel')")
    ev = supplier_invoice(db, category='travel', amount=75)
    journals = db.run('select count(*) from journal')
    out = db.post()
    assert out['posted'] == 0 and [e['event_id'] for e in out['exceptions']] == [ev]
    assert db.run('select count(*) from journal') == journals
    exc = json.loads(db.as_person('acct', "select json_agg(e) from fin_posting_exceptions() e").stdout.strip())
    assert exc[0]['event_id'] == ev and 'no posting rule for supplier_invoice.approved with category travel' in exc[0]['reason']
    rec = {r['account_code']: r for r in json.loads(db.as_person(
        'acct', f"select json_agg(r) from fin_subledger_reconciliation('{CO}') r").stdout.strip())}
    assert rec['2000']['unposted_events'] == 1 and float(rec['2000']['difference']) == -75
    # A rule for travel clears it on the next run.
    db.as_person('ctrl', """select fin_set_posting_rule('{"rule_code": "ap_travel", "event_type": "supplier_invoice.approved",
        "basis": "line", "condition": {"category": "travel"}, "side": "debit", "account_code": "6400", "dimensions": ["cost_center"]}')""")
    assert db.post()['posted'] == 1
    assert db.as_person('acct', "select count(*) from fin_posting_exceptions()").stdout.strip() == '0'


def test_an_agent_cannot_change_a_posting_rule_and_the_attempt_is_logged(db):
    r = db.as_person('ctrl', """select fin_set_posting_rule('{"rule_code": "ar_control", "account_code": "1100"}')""", agent='close-bot')
    assert json.loads(r.stdout.strip())['changed'] is False
    assert db.run("select max(version) from fin_posting_rule where rule_code = 'ar_control'") == '1'
    assert db.run(f"select via_agent || ' ' || (person_id = '{pid('ctrl')}') from fin_posting_rule_refusal") == 'close-bot true'
    # Not even the table owner can write a rule from an agent session or rewrite a version.
    r = db.run("""begin; set local request.jwt.claims = '{"via_agent": "x"}';
                  insert into fin_posting_rule (rule_code, version, event_type, basis, side, account_code)
                  values ('ar_control', 2, 'customer_invoice.approved', 'total', 'debit', '1100'); commit;""", check=False)
    assert r.returncode != 0 and 'agent cannot change' in r.stderr
    r = db.run("update fin_posting_rule set account_code = '1100' where rule_code = 'ar_control'", check=False)
    assert r.returncode != 0 and 'append-only' in r.stderr


def test_agents_dry_run_only_and_people_need_a_finance_role(db):
    ev = customer_invoice(db, [{'amount': 5, 'category': 'consulting', 'dimensions': {'cost_center': 'CC100'}}])
    r = db.post(agent='ap-bot', check=False)
    assert r.returncode != 0 and 'agent can dry-run' in r.stderr
    plan = db.post(dry=True, agent='ap-bot')
    assert plan['posted'] == 0 and [p['event_id'] for p in plan['plans']] == [ev]
    assert db.run(f"select status from fin_subledger_event where id = '{ev}'") == 'pending'
    assert db.post(who='buyer')['posted'] == 0           # no finance role: sees no events
    r = db.as_person('acct', f"""select fin_set_posting_rule('{{"rule_code": "x", "event_type": "a.b", "basis": "line",
                                  "side": "debit", "account_code": "6400"}}')""", check=False)
    assert r.returncode != 0 and 'finance_controller' in r.stderr
    assert db.post()['posted'] == 1


def test_people_cannot_inject_events_or_post_invoices_around_the_rules(db):
    r = db.as_person('acct', """select fin_accept_subledger_event('{"specversion": "1.0"}')""", check=False)
    assert r.returncode != 0 and 'permission denied' in r.stderr
    key = f"customer_invoice:{uuid.uuid4()}:v1"
    r = db.as_person('acct', f"""select fin_post_journal('{json.dumps({
        'idempotency_key': key,
        'header': {'company_code': 'DEMO-US', 'accounting_date': str(db.run('select current_date')),
                   'journal_source': 'customer_invoice', 'memo': 'x',
                   'source_document': {'kind': 'customer_invoice', 'id': str(uuid.uuid4()), 'number': 'X'}},
        'lines': [{'account': '1200', 'debit': '1.00'}, {'account': '4000', 'credit': '1.00'}]})}')""", check=False)
    assert r.returncode != 0 and 'cannot post customer_invoice' in r.stderr


def test_the_intake_checks_the_event_and_accepts_it_once(db):
    inv = str(uuid.uuid4())
    args = lambda lines: f"'{inv}', 'INV-DUP', 'DEMO-US', current_date, 'C-0042', '{json.dumps(lines)}'"
    first = db.run(f"select psa_invoice_event({args([{'amount': 7, 'category': 'consulting'}])})")
    assert db.run(f"select psa_invoice_event({args([{'amount': 7, 'category': 'consulting'}])})") == first
    for bad, msg in (([{'amount': -1}], 'amount must be positive'), ([{'amount': 1.234}], 'at most 2 decimals'),
                     ([{'amount': 1, 'dimensions': {'project': 'NOPE'}}], 'no project value NOPE')):
        r = db.run(f"select psa_invoice_event('{uuid.uuid4()}', 'B', 'DEMO-US', current_date, 'C-0042', '{json.dumps(bad)}')",
                   check=False)
        assert r.returncode != 0 and msg in r.stderr


def test_the_psa_stub_is_gone_and_the_relay_reads_the_outbox():
    assert not (FIN / 'stubs' / 'psa_invoice_events.sql').exists()
    assert 'fin_stub_psa_invoice_event' not in (FIN / 'schema.sql').read_text()


# ---- security review round 1 -----------------------------------------------------------------------------------------

def test_one_bad_event_never_stops_the_run_and_rules_name_only_invoice_events(db):
    r = db.as_person('ctrl', """select fin_set_posting_rule('{"rule_code": "bad", "event_type": "manual.entry", "basis": "line",
        "side": "debit", "account_code": "6400"}')""", check=False)
    assert r.returncode != 0 and 'fin_posting_rule_event_type_check' in r.stderr
    r = db.run("""select fin_accept_subledger_event('{"specversion": "1.0", "id": "x1", "source": "/x", "type": "manual.entry",
                  "data": {}}')""", check=False)
    assert r.returncode != 0 and 'not manual.entry' in r.stderr
    closed = customer_invoice(db, [{'amount': 3, 'category': 'consulting'}], day="'2026-03-15'")   # March is closed
    good = customer_invoice(db, [{'amount': 4, 'category': 'consulting'}])
    out = db.post()
    assert out['posted'] >= 1 and [e['event_id'] for e in out['exceptions']] == [closed]
    assert db.run(f"select status from fin_subledger_event where id = '{good}'") == 'posted'
    assert 'closed' in db.run(f"select status_reason from fin_subledger_event where id = '{closed}'")


def test_the_same_document_is_accepted_once_whatever_the_id_or_source(db):
    inv = str(uuid.uuid4())
    customer_invoice(db, [{'amount': 8, 'category': 'consulting'}], inv=inv, number='INV-ONCE')
    other_id = {'specversion': '1.0', 'id': 'another-id', 'source': '/psa/billing-v2', 'type': 'customer_invoice.approved',
                'data': {'company_code': 'DEMO-US', 'accounting_date': str(db.run('select current_date')), 'currency': 'USD',
                         'document': {'kind': 'customer_invoice', 'id': inv, 'number': 'INV-ONCE'},
                         'lines': [{'amount': 8, 'category': 'consulting'}]}}
    r = db.run(f"select fin_accept_subledger_event('{json.dumps(other_id)}')", check=False)
    assert r.returncode != 0 and 'already accepted under another event' in r.stderr
    assert db.run(f"select count(*) from fin_subledger_event where data -> 'document' ->> 'id' = '{inv}'") == '1'


def test_reconciliation_follows_the_rule_version_each_event_posted_with(db):
    db.post()
    rec = lambda: {r['account_code']: r for r in json.loads(db.as_person(
        'acct', f"select json_agg(r) from fin_subledger_reconciliation('{CO}') r").stdout.strip())}
    before = rec()
    db.as_person('ctrl', """select fin_set_posting_rule('{"rule_code": "ar_control", "account_code": "1100", "reason": "test"}')""")
    try:
        after = rec()
        # Posted invoices stay on 1200, the account their rule version used; only the unposted (closed-period) event
        # moves to where today's rules would post it.
        assert after['1200']['ledger_balance'] == before['1200']['ledger_balance'] and after['1200']['unposted_events'] == 0
        assert float(after['1200']['difference']) == -25          # only the deliberate manual journal
        assert float(after['1100']['subledger_total']) == 3 and after['1100']['unposted_events'] == 1
    finally:
        db.as_person('ctrl', """select fin_set_posting_rule('{"rule_code": "ar_control", "account_code": "1200", "reason": "back"}')""")


def test_a_role_scoped_to_one_company_sees_and_posts_only_that_company(db):
    ev = customer_invoice(db, [{'amount': 6, 'category': 'consulting'}], company='DEMO-CA')
    assert db.post(who='acct_us')['posted'] == 0
    assert db.run(f"select status from fin_subledger_event where id = '{ev}'") == 'pending'
    r = db.as_person('acct_us', f"select * from fin_subledger_reconciliation('{CO2}')", check=False)
    assert r.returncode != 0 and 'needs a finance role' in r.stderr
    assert db.as_person('acct_us', "select count(*) from fin_posting_exceptions() where company_code = 'DEMO-CA'").stdout.strip() == '0'
    assert db.post()['posted'] >= 1


def test_the_subledger_path_and_intake_core_are_not_reachable_by_the_app(db):
    for f in ('fin_post_journal_core(jsonb, boolean, uuid, uuid, boolean)', 'fin_accept_subledger_event_core(jsonb)',
              'fin_accept_subledger_event(jsonb)', 'fin_emit_document_event(uuid)', 'fin_subledger_plan(fin_subledger_event, jsonb)',
              'fin_payroll_journal(fin_payroll_import, int, text, text, jsonb, text, boolean, uuid)'):
        assert db.run(f"select has_function_privilege('core_app', '{f}', 'execute')") == 'f', f
    callers = db.run("""select string_agg(p.proname, ',' order by p.proname) from pg_proc p
                         where p.prosrc ~ 'fin_post_journal_core\\([^;]*, *true\\)'""")
    assert callers == 'fin_payroll_journal,fin_post_subledger_events'   # FIN-013: payroll imports post their own journals


def test_a_subledger_journal_is_not_reversed_around_its_event(db):
    j = db.run("select journal_id from fin_subledger_event where status = 'posted' limit 1")
    r = db.as_person('acct', f"select fin_reverse_journal('{j}', 'try')", check=False)
    assert r.returncode != 0 and 'sub-ledger corrects it' in r.stderr


def test_an_expired_dimension_value_is_refused(db):
    db.run("""insert into dimension_value (dimension_type, code, name, project_id, valid_from, valid_to)
              values ('project', 'PRJ-OLD', 'Old project', gen_random_uuid(), '2020-01-01', '2021-01-01')""")
    r = db.run(f"""select psa_invoice_event('{uuid.uuid4()}', 'OLD', 'DEMO-US', current_date, 'C-0042',
                   '[{{"amount": 1, "dimensions": {{"project": "PRJ-OLD"}}}}]')""", check=False)
    assert r.returncode != 0 and 'no project value PRJ-OLD' in r.stderr


def test_an_approved_supplier_invoice_becomes_an_event_when_the_poster_runs(db):
    doc = str(uuid.uuid4())
    db.run(f"""insert into document (id, doc_type, company_id, party_id, number, doc_date, currency, total, created_by, created_by_type)
               values ('{doc}', 'supplier_invoice', '{CO}', '5eed0000-0000-4000-8000-0000000000e2', 'SI-AUTO', current_date,
                       'USD', 12, '{pid('buyer')}', 'human');
               insert into document_line (id, document_id, line_no, category_id, amount)
                 values ('{doc}', '{doc}', 1, (select id from category where code = 'software'), 12);
               insert into line_dimension values ('{doc}', 'cost_center', (select id from dimension_value where code = 'CC300'), 1);""")
    db.as_person('acct', f"select fin_submit_for_approval('{doc}')")
    task = db.run(f"""select t.id from bp_task t join fin_document_approval b on b.bp_instance_id = t.bp_instance_id
                      where b.document_id = '{doc}' and t.status = 'open'""")
    db.as_person('ctrl', f"select fin_decide('{task}', 'approved')")
    db.post()
    assert db.run(f"""select status from fin_subledger_event where data -> 'document' ->> 'id' = '{doc}'""") == 'posted'


# ---- security review round 2 -----------------------------------------------------------------------------------------

def test_nobody_can_pre_post_a_journal_under_an_events_key(db):
    ev = customer_invoice(db, [{'amount': 777, 'category': 'nothing-matches'}])
    key = f"subledger:{ev}:v1"
    r = db.as_person('acct', f"""select fin_post_journal('{json.dumps({
        'idempotency_key': key,
        'header': {'company_code': 'DEMO-US', 'accounting_date': str(db.run('select current_date')), 'journal_source': 'manual',
                   'memo': 'squat', 'source_document': {'kind': 'manual', 'id': str(uuid.uuid4()), 'number': 'M'}},
        'lines': [{'account': '1200', 'debit': '1.00'}, {'account': '4000', 'credit': '1.00'}]})}')""", check=False)
    assert r.returncode != 0 and 'subledger: keys are used by sub-ledger postings only' in r.stderr


def test_variant_spellings_of_a_document_are_refused(db):
    inv = str(uuid.uuid4())
    customer_invoice(db, [{'amount': 9, 'category': 'consulting'}], inv=inv, number='INV-VAR')
    base = {'specversion': '1.0', 'source': '/psa/other', 'type': 'customer_invoice.approved',
            'data': {'company_code': 'DEMO-US', 'accounting_date': str(db.run('select current_date')), 'currency': 'USD',
                     'lines': [{'amount': 9, 'category': 'consulting'}]}}
    for n, doc in enumerate(({'kind': 'Customer_Invoice', 'id': inv}, {'kind': 'customer_invoice ', 'id': inv},
                             {'kind': 'supplier_invoice', 'id': inv})):
        r = db.run(f"select fin_accept_subledger_event('{json.dumps({**base, 'id': f'v{n}', 'data': {**base['data'], 'document': {**doc, 'number': 'X'}}})}')",
                   check=False)
        assert r.returncode != 0 and 'document.kind must be customer_invoice' in r.stderr
    upper = {**base, 'id': 'v-upper', 'data': {**base['data'], 'document': {'kind': 'customer_invoice', 'id': inv.upper(), 'number': 'X'}}}
    r = db.run(f"select fin_accept_subledger_event('{json.dumps(upper)}')", check=False)
    assert r.returncode != 0 and 'already accepted under another event' in r.stderr


def test_old_exceptions_never_starve_new_events(db):
    for _ in range(2):
        customer_invoice(db, [{'amount': 2, 'category': 'consulting'}], day="'2026-02-10'")   # closed period
    db.post()
    fresh = customer_invoice(db, [{'amount': 2, 'category': 'consulting'}])
    db.as_person('acct', 'select fin_post_subledger_events(false, 1)')
    assert db.run(f"select status from fin_subledger_event where id = '{fresh}'") == 'posted'


def test_exceptions_retry_least_recently_tried_first(db):
    stuck = [customer_invoice(db, [{'amount': 2, 'category': 'consulting'}], day="'2026-02-10'")   # closed period
             for _ in range(3)]
    db.post()
    tried = set()
    for _ in range(3):
        db.as_person('acct', 'select fin_post_subledger_events(false, 1)')
        tried.add(db.run("select id::text from fin_subledger_event where status = 'exception' order by last_attempt_at desc nulls last limit 1"))
    assert tried == set(map(str, stuck))


# ---- PSA-008: revenue.recognized from PSA's revenue recognition ---------------------------------------------------
def psa_revenue_event(db, lines, day='current_date', event=True):
    """As PSA's decide_revenue does: a revenue.recognized event for a person and its outbox row, then the relay."""
    batch, contract = str(uuid.uuid4()), str(uuid.uuid4())
    env = {'specversion': '1.0', 'id': batch, 'source': '/psa/revenue', 'type': 'revenue.recognized', 'subject': f'contract/{contract}',
           'datacontenttype': 'application/json',
           'data': {'company_code': 'DEMO-US', 'accounting_date': None, 'currency': 'USD', 'memo': 'Revenue recognition CC-0001',
                    'document': {'kind': 'revenue', 'id': batch, 'number': 'CC-0001-' + batch[:6]},
                    'party': {'kind': 'customer', 'code': 'C-0042', 'name': 'Customer'}, 'lines': lines}}
    payload = f"jsonb_set('{json.dumps(env)}'::jsonb, '{{data,accounting_date}}', to_jsonb({day}::date))"
    le = 'null'
    if event:
        le = db.run(f"""insert into event_log (event_type, subject_type, subject_id, payload, actor_person_id)
                        values ('revenue.recognized', 'customer_contract', '{contract}', {payload}, '{pid('acct')}') returning id""")
    db.run(f"""insert into outbox (topic, event_id, subject_id, payload)
               select 'revenue.recognized', {le}, '{contract}', coalesce((select payload from event_log where id = {le}), {payload});
               select fin_relay_psa_invoices();""")
    return db.run(f"select id from fin_subledger_event where source = '/psa/revenue' and ce_id = '{batch}'")


def test_a_revenue_reclassification_posts_to_the_contract_asset_and_liability_without_a_control_line(db):
    entry = lambda amount, kind, direction: {'amount': amount, 'entry': kind, 'direction': direction,
                                             'description': kind, 'dimensions': {'project': 'PRJ-001'}}
    ev = psa_revenue_event(db, [entry(43200, 'contract_asset', 'increase'), entry(43200, 'revenue', 'increase'),
                                entry(6100, 'contract_liability', 'increase'), entry(6100, 'revenue', 'decrease')])
    assert ev
    db.post()
    assert db.run(f"select status from fin_subledger_event where id = '{ev}'") == 'posted'
    j = journal_of(db, ev)
    assert db.run(f"select journal_source from journal where id = '{j}'") == 'revenue_recognition'
    got = [(l['account'], l['debit'], l['credit']) for l in lines_of(db, j)]
    assert got == [('1250', 43200, 0), ('2350', 0, 6100), ('4000', 0, 43200), ('4000', 6100, 0)]
    assert all(l['dimensions'] == {'project': 'PRJ-001'} for l in lines_of(db, j))
    # An entry no rule covers lands on the exception list; an outbox row with no event from PSA's command is refused.
    odd = psa_revenue_event(db, [entry(5, 'revenue', 'sideways'), entry(5, 'revenue', 'increase')])
    db.post()
    assert 'no posting rule' in db.run(f"select status_reason from fin_subledger_event where id = '{odd}'")
    assert psa_revenue_event(db, [entry(1, 'revenue', 'increase')], event=False) == ''
    assert 'not from PSA' in db.run("select error from fin_relay_refusal order by outbox_id desc limit 1")
