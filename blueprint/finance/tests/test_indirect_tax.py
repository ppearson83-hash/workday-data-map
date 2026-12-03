"""FIN-020: indirect tax (UK VAT first). Tax codes with dated rates, tax lines on supplier and customer invoices posted
to tax control accounts by posting rules, PSA invoices and voids relayed from core.outbox, and a VAT return that ties to
the control accounts and drills to invoice lines. Reuses the FIN-007 and FIN-011 fixtures. Needs PGHOST.
"""
import json
import uuid

import pytest

from test_ap_first_slice import ap, approve, call, supplier  # noqa: F401  (ap is a fixture)
from test_subledger_posting import CO, db, journal_of, lines_of, pid  # noqa: F401

DEC = ('2026-12-01', '2026-12-31')


def psa(db, lines, number=None, day="date '2026-12-10'", inv=None, check=True, **kw):
    inv = inv or str(uuid.uuid4())
    extra = ''.join(f", {k} => {v}" for k, v in kw.items())
    q = f"""select psa_invoice_event('{inv}', '{number or 'INV-' + inv[:6]}', 'DEMO-US', {day}, 'C-0042', '{json.dumps(lines)}'{extra})"""
    return (db.run(q, check=check), inv)


def sales_line(net, code='STD20', rate=20, tax=None):
    return {'amount': net, 'category': 'consulting', 'description': 'Services', 'tax_code': code, 'tax_rate': rate,
            'tax_amount': round(net * rate / 100, 2) if tax is None else tax, 'dimensions': {'project': 'PRJ-001'}}


def purchase(db, net, code, date='2026-12-10'):
    doc = call(db, 'acct', 'fin_ap_capture_invoice', {
        'company_code': 'DEMO-US', 'supplier': supplier(db), 'number': 'T-' + uuid.uuid4().hex[:6], 'date': date,
        'lines': [{'category': 'software', 'amount': net, 'tax_code': code, 'dimensions': {'cost_center': 'CC300'}}]})
    approve(db, doc)
    return db.run(f"select fin_emit_document_event('{doc}')")


def tax_return(db, frm=DEC[0], to=DEC[1]):
    return json.loads(db.as_person('acct', f"select fin_tax_return('{CO}', '{frm}', '{to}')").stdout)


def box_lines(db, box, frm=DEC[0], to=DEC[1]):
    return json.loads(db.as_person('acct', f"""select coalesce(json_agg(r), '[]') from fin_tax_return_lines('{CO}', '{frm}', '{to}', {box}) r""").stdout)


def accounts(db, ev):
    return {(x['account'], float(x['debit']), float(x['credit'])) for x in lines_of(db, journal_of(db, ev))}


# ---- acceptance criteria -------------------------------------------------------------------------------------------

def test_a_rate_change_applies_by_invoice_date_with_no_code_change(ap):
    ap.as_person('ctrl', "select fin_tax_set_rate('RED5', 7.5, '2026-12-15', 'Test: reduced rate rises mid-month')")
    before, after = purchase(ap, 100, 'RED5', '2026-12-14'), purchase(ap, 100, 'RED5', '2026-12-15')
    ap.post()
    assert ('2210', 5.0, 0.0) in accounts(ap, before) and ('2000', 0.0, 105.0) in accounts(ap, before)
    assert ('2210', 7.5, 0.0) in accounts(ap, after) and ('2000', 0.0, 107.5) in accounts(ap, after)
    # A customer invoice dated after the change but taxed at the old rate is held on the exception list, not posted.
    ev, _ = psa(ap, [{**sales_line(100, 'RED5', 5)}], day="date '2026-12-20'")
    out = ap.post()
    assert [e['event_id'] for e in out['exceptions'] if 'event_id' in e] == [ev]
    assert 'is not 7.5% of the net amount' in json.dumps(out['exceptions'])


def test_a_supplier_and_a_customer_invoice_post_a_separate_tax_line_and_non_recoverable_tax_goes_to_cost(ap):
    si = purchase(ap, 200, 'STD20')
    nr = purchase(ap, 50, 'STD20NR')
    ci, _ = psa(ap, [sales_line(1000), sales_line(250)])
    ap.post()
    assert accounts(ap, si) == {('6400', 200.0, 0.0), ('2210', 40.0, 0.0), ('2000', 0.0, 240.0)}
    assert accounts(ap, nr) == {('6400', 60.0, 0.0), ('2000', 0.0, 60.0)}           # 10.00 VAT not reclaimable: cost
    assert accounts(ap, ci) == {('4000', 0.0, 1000.0), ('4000', 0.0, 250.0), ('2200', 0.0, 200.0), ('2200', 0.0, 50.0),
                                ('1200', 1500.0, 0.0)}
    for ev in (si, nr, ci):
        ls = lines_of(ap, journal_of(ap, ev))
        assert sum(float(x['debit']) for x in ls) == sum(float(x['credit']) for x in ls)


def test_the_return_ties_to_the_tax_control_accounts_and_each_box_drills_to_its_lines(ap):
    r = tax_return(ap)
    assert r['ties'] is True
    b = r['boxes']
    assert float(b['1']) == float(r['control']['output_movement']) and float(b['4']) == float(r['control']['input_movement'])
    assert float(b['5']) == float(b['3']) - float(b['4'])
    for box, field in ((1, 'tax'), (4, 'tax'), (6, 'net'), (7, 'net')):
        lines = box_lines(ap, box)
        total = round(sum(float(x[field]) for x in lines), 2)
        assert lines and (total == float(b[str(box)]) if box in (1, 4) else round(total) == float(b[str(box)]))
    assert any(x['tax_code'] == 'STD20' and float(x['tax']) == 200 for x in box_lines(ap, 1))
    # A manual journal straight to the output VAT account breaks the tie, and the return shows it.
    ap.as_person('acct', f"""select fin_post_journal('{json.dumps({
        'idempotency_key': f'manual:{uuid.uuid4()}:v1',
        'header': {'company_code': 'DEMO-US', 'accounting_date': '2026-12-11', 'journal_source': 'manual', 'memo': 'VAT adjustment',
                   'source_document': {'kind': 'manual', 'id': str(uuid.uuid4()), 'number': 'M-VAT'}},
        'lines': [{'account': '4000', 'debit': '3.00'}, {'account': '2200', 'credit': '3.00'}]})}')""")
    r2 = tax_return(ap)
    assert r2['ties'] is False and float(r2['control']['output_movement']) - float(r2['boxes']['1']) == 3


def test_a_psa_void_reverses_the_invoice_tax_and_receivable(ap):
    ev, inv = psa(ap, [sales_line(400)], number='INV-VOID')
    ap.post()
    open_ = lambda: {o['number']: float(o['open_amount']) for o in json.loads(ap.as_person(
        'acct', f"select coalesce(json_agg(o), '[]') from fin_ar_open_items('{CO}', '2026-12-31') o").stdout)}
    assert open_()['INV-VOID'] == 480
    box1 = float(tax_return(ap)['boxes']['1'])
    void, _ = psa(ap, [sales_line(400)], number='CR-VOID', p_type="'customer_invoice.voided'", p_reverses=f"'{inv}'")
    ap.post()
    assert accounts(ap, void) == {('4000', 400.0, 0.0), ('2200', 80.0, 0.0), ('1200', 0.0, 480.0)}
    assert 'INV-VOID' not in open_() or open_()['INV-VOID'] == 0
    r = tax_return(ap)
    assert float(r['boxes']['1']) == box1 - 80
    assert any(float(x['tax']) == -80 for x in box_lines(ap, 1))
    # A second void of the same invoice, or a partial one, is refused and recorded, not retried.
    for lines in ([sales_line(400)], [sales_line(100)]):
        res, _ = psa(ap, lines, p_type="'customer_invoice.voided'", p_reverses=f"'{inv}'", p_raise='false')
        assert res == ''                                                    # nothing accepted
    refusals = json.loads(ap.as_person('acct', "select json_agg(r) from fin_relay_refusals() r").stdout)
    assert len([x for x in refusals if 'void must reverse' in x['error']]) == 2
    assert ap.run("select (fin_relay_psa_invoices() ->> 'accepted')::int") == '0'


# ---- guards --------------------------------------------------------------------------------------------------------

def test_only_a_controller_for_all_companies_sets_a_rate_and_never_under_posted_invoices(ap):
    r = ap.as_person('acct', "select fin_tax_set_rate('ZERO', 1, '2027-01-01', 'x')", check=False)
    assert r.returncode != 0 and 'finance_controller' in r.stderr
    r = ap.as_person('ctrl', "select fin_tax_set_rate('ZERO', 1, '2027-01-01', 'x')", agent='tax-bot', check=False)
    assert r.returncode != 0 and 'finance_controller' in r.stderr
    r = ap.as_person('ctrl', "select fin_tax_set_rate('STD20', 21, '2026-12-01', 'Back-dated')", check=False)
    assert r.returncode != 0 and 'already posted' in r.stderr
    with pytest.raises(AssertionError, match='not changed'):
        ap.run("update fin_tax_rate set rate_pct = 99 where code = 'STD20'")


def test_a_rate_is_a_percentage_from_0_to_100(ap):
    for rate in (-1, 101):
        r = ap.as_person('ctrl', f"select fin_tax_set_rate('ZERO', {rate}, '2027-01-01', 'x')", check=False)
        assert r.returncode != 0 and '0 to 100' in r.stderr


def test_the_relay_refuses_an_invoice_a_service_account_or_a_bare_outbox_row_queued(ap):
    for kw in ({'p_service': "'billing-job'"}, {'p_event': 'false'}):
        r, inv = psa(ap, [sales_line(100)], check=False, p_raise='false', **kw)
        assert r.returncode == 0, r.stderr
        assert ap.run(f"select count(*) from fin_subledger_event where ce_id = '{inv}'") == '0'
        err = ap.run(f"select f.error from fin_relay_refusal f join outbox o on o.id = f.outbox_id where o.subject_id = '{inv}'")
        assert "not from PSA's invoice command" in err
    # The same invoice from PSA's command (an event for a person) is accepted.
    _, inv = psa(ap, [sales_line(100)])
    assert ap.run(f"select count(*) from fin_subledger_event where ce_id = '{inv}'") == '1'


def test_unknown_tax_codes_and_wrong_totals_are_refused_at_the_intake(ap):
    for lines, kw, msg in (([sales_line(10, 'NOPE')], {}, 'known tax_code'),
                           ([{**sales_line(10), 'tax_amount': -1}], {}, 'known tax_code'),
                           ([sales_line(10)], {}, None)):
        res, _ = psa(ap, lines, check=False, **kw)
        assert (res.returncode == 0) if msg is None else (res.returncode != 0 and msg in res.stderr)
    r = call(ap, 'acct', 'fin_ap_capture_invoice', {'company_code': 'DEMO-US', 'supplier': supplier(ap), 'number': 'TX-BAD',
             'lines': [{'category': 'software', 'amount': 5, 'tax_code': 'NOPE'}]}, check=False)
    assert r.returncode != 0 and 'no tax code NOPE' in r.stderr


def test_a_line_with_no_tax_code_posts_no_tax_and_stays_out_of_the_return(ap):
    ap.post()
    before = tax_return(ap)['boxes']
    ev, _ = psa(ap, [{'amount': 70, 'category': 'consulting', 'dimensions': {'project': 'PRJ-001'}}])
    ap.post()
    assert accounts(ap, ev) == {('4000', 0.0, 70.0), ('1200', 70.0, 0.0)}
    assert tax_return(ap)['boxes']['6'] == before['6']


def test_the_return_needs_a_finance_role(ap):
    r = ap.as_person('buyer', f"select fin_tax_return('{CO}', '2026-12-01', '2026-12-31')", check=False)
    assert r.returncode != 0
