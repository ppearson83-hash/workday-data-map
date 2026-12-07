"""FIN-022: budget, actuals, commitments and remaining at the moment of approval.

Reuses the FIN-007 fixture (DEMO-US, December 2026 open; acct holds finance_accountant, ctrl finance_controller).
Adds an operating budget for CC100 and CC300 on account 6400, a cost center manager for each (mgr100, mgr300 under
FIN-021) and an outsider with no role. Spend lines carry only a cost center, so each line has one approver. Needs PGHOST.
"""
import json
import uuid

import pytest

from test_ap_first_slice import call, receive, supplier
from test_subledger_posting import CO, PEOPLE, db, pid  # noqa: F401  (db is a fixture)

EXTRA = ('mgr100', 'mgr300', 'outsider')


@pytest.fixture(scope='module')
def ba(db):
    for i, n in enumerate(EXTRA):
        p, uid = str(uuid.uuid4()), str(uuid.uuid4())
        PEOPLE[n] = (p, uid)
        db.run(f"""
          insert into person (id, public_id, preferred_name, legal_name, auth_user_id)
            values ('{p}', 'P-BA-{i}', '{n}', '{{"given":"{n}"}}', '{uid}');
          insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
            values ('{p}', '{p}', 'W-BA-{i}', 'employee', 'active', '2020-01-01');
          insert into position (id, public_id, status) values ('{p}', 'POS-BA-{i}', 'filled');
          with e as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                     values ('worker.hired', 'employment', '{p}', 'seed') returning id)
          insert into assignment (employment_id, position_id, valid_during, event_id)
            select '{p}', '{p}', daterange('2020-01-01', null), id from e;""")
    for n, cc in (('mgr100', 'CC100'), ('mgr300', 'CC300')):
        db.run(f"""insert into role_assignment (position_id, role_code, scope, segment, valid_during)
                   values ('{pid(n)}', 'cost_center_manager', 'segment',
                           jsonb_build_object('dimension_value_id', (select id from dimension_value where code = '{cc}')),
                           daterange('2020-01-01', null))""")
    b = {'company_code': 'DEMO-US', 'name': 'FY2026 operating', 'fiscal_year': 2026, 'kind': 'operating', 'reason': 'Plan 2026',
         'lines': [{'account': '6400', 'period': 12, 'cost_center': 'CC100', 'amount': 10000},
                   {'account': '6400', 'period': 12, 'cost_center': 'CC300', 'amount': 5000}]}
    db.as_person('ctrl', f"select fin_budget_set($j${json.dumps(b)}$j$::jsonb, false)")
    return db


def line(amount, cc, **kw):
    return {'category': 'software', 'description': 'Spend', 'amount': amount, 'dimensions': {'cost_center': cc}, **kw}


def draft(db, doc_type, lines, number=None, **kw):
    return call(db, 'acct', 'fin_spend_draft', {'doc_type': doc_type, 'company_code': 'DEMO-US', 'date': '2026-12-10',
                                                'number': number or doc_type[:3].upper() + '-' + uuid.uuid4().hex[:6],
                                                'lines': lines, **kw})


def check(db, doc, who='ctrl'):
    r = db.as_person(who, f"select coalesce(json_agg(to_json(c)), '[]') from fin_budget_check('{doc}') c")
    return {row['cost_center']: row for row in json.loads(r.stdout)}


def committed(db, cc):
    r = db.as_person('ctrl', f"select coalesce(json_agg(to_json(c)), '[]') from fin_commitments('{CO}', 2026, 12) c")
    return next((float(x['open_commitment']) for x in json.loads(r.stdout) if x['cost_center'] == cc), 0.0)


def tasks(db, doc):
    return json.loads(db.run(f"""select coalesce(json_agg(json_build_object('id', t.id, 'who', t.assignee_person_id,
                                    'summary', t.summary, 'context', t.context)), '[]')
                                  from bp_task t join fin_document_approval b on b.bp_instance_id = t.bp_instance_id
                                 where b.document_id = '{doc}' and t.status = 'open'"""))


def approve(db, doc):
    call(db, 'acct', 'fin_submit_for_approval', f"'{doc}'")
    for t in tasks(db, doc):
        name = next(n for n, v in PEOPLE.items() if v[0] == t['who'])
        db.as_person(name, f"select fin_decide('{t['id']}', 'approved')")
    assert db.run(f"select state from document where id = '{doc}'") == 'approved'


def bva(db, cc):
    r = db.as_person('ctrl', f"select coalesce(json_agg(to_json(x)), '[]') from fin_budget_vs_actual('{CO}', 2026, 12) x")
    return next(x for x in json.loads(r.stdout) if x['cost_center'] == cc)


# ---- acceptance criteria -------------------------------------------------------------------------------------------

def test_the_check_gives_budget_actuals_commitments_and_remaining_after_this_item(ba):
    req = draft(ba, 'requisition', [line(1500, 'CC100')])
    c = check(ba, req)['CC100']
    v = bva(ba, 'CC100')
    assert float(c['budget']) == float(v['budget_amount']) == 10000
    assert float(c['actual']) == float(v['actual_amount'])
    assert float(c['this_item']) == 1500
    assert float(c['remaining']) == float(c['budget']) - float(c['actual']) - float(c['committed']) - float(c['this_item'])
    assert 'within budget' in c['result']


def test_approving_a_requisition_raises_commitments_and_invoicing_its_po_moves_them_to_actuals(ba):
    before_c, before_a = committed(ba, 'CC100'), float(bva(ba, 'CC100')['actual_amount'])
    req = draft(ba, 'requisition', [line(800, 'CC100')])
    approve(ba, req)
    assert committed(ba, 'CC100') == before_c + 800
    # The PO raised from the requisition takes over its commitment: still 800, not 1,600.
    sup = supplier(ba)
    order = call(ba, 'acct', 'fin_ap_create_po', {'company_code': 'DEMO-US', 'supplier': sup, 'number': 'PO-' + uuid.uuid4().hex[:6],
                                                  'date': '2026-12-10',
                                                  'lines': [{**line(None, 'CC100'), 'quantity': 8, 'unit_price': 100}]})
    ba.as_person('acct', f"select fin_po_from_requisition('{order}', 1, '{req}', 1)")
    assert float(check(ba, order)['CC100']['committed']) == before_c   # its own source is not counted against it
    # A second PO cannot take the same requisition line.
    other = call(ba, 'acct', 'fin_ap_create_po', {'company_code': 'DEMO-US', 'supplier': sup, 'number': 'PO-' + uuid.uuid4().hex[:6],
                                                  'date': '2026-12-10', 'lines': [{**line(None, 'CC100'), 'quantity': 1, 'unit_price': 10}]})
    r = ba.as_person('acct', f"select fin_po_from_requisition('{other}', 1, '{req}', 1)", check=False)
    assert r.returncode != 0 and 'already ordered' in r.stderr
    approve(ba, order)
    assert committed(ba, 'CC100') == before_c + 800
    # Invoice and post: commitments fall by what actuals rise.
    receive(ba, order, [8])
    inv = call(ba, 'acct', 'fin_ap_capture_invoice', {'company_code': 'DEMO-US', 'supplier': sup, 'number': 'INV-' + uuid.uuid4().hex[:6],
                                                      'date': '2026-12-12', 'po': order,
                                                      'lines': [{**line(None, 'CC100'), 'quantity': 8, 'unit_price': 100, 'po_line_no': 1}]})
    assert call(ba, 'acct', 'fin_ap_match_invoice', f"'{inv}'")['status'] == 'matched'
    approve(ba, inv)
    ba.run(f"select fin_emit_document_event('{inv}')")
    ba.post()
    assert committed(ba, 'CC100') == before_c
    assert float(bva(ba, 'CC100')['actual_amount']) == before_a + 800


def test_each_spend_task_carries_the_four_figures_and_a_sentence_matching_the_budget_view(ba):
    for doc_type in ('requisition', 'expense_report', 'spend_authorization'):
        doc = draft(ba, doc_type, [line(300, 'CC300')])
        expect = check(ba, doc)['CC300']
        call(ba, 'acct', 'fin_submit_for_approval', f"'{doc}'")
        [t] = tasks(ba, doc)
        assert t['who'] == pid('mgr300')
        ctx = t['context']
        figs = {f['label']: f['value'] for f in ctx['figures']}
        assert set(figs) == {'CC300 budget', 'CC300 actuals', 'CC300 committed', 'CC300 this item',
                             'CC300 remaining after this item'}
        assert figs['CC300 budget'] == '5,000' and figs['CC300 this item'] == '300'
        assert float(figs['CC300 remaining after this item'].replace(',', '')) == float(expect['remaining'])
        assert ctx['result'].startswith('CC300: within budget')
        ba.as_person('mgr300', f"select fin_decide('{t['id']}', 'denied')")


def test_an_over_budget_item_routes_with_the_reason_and_its_approval_is_recorded_and_counted(ba):
    n0 = int(ba.as_person('ctrl', f"select fin_budget_override_count('{CO}', '2026-01-01', '2027-12-31')").stdout)
    sa = draft(ba, 'spend_authorization', [line(9000, 'CC300')])
    remaining = float(check(ba, sa)['CC300']['remaining'])
    assert remaining < 0
    call(ba, 'acct', 'fin_submit_for_approval', f"'{sa}'")
    [t] = tasks(ba, sa)
    assert 'over budget by' in t['summary'] and 'over budget by' in t['context']['result']
    ba.as_person('mgr300', f"select fin_decide('{t['id']}', 'approved')")
    o = json.loads(ba.run(f"select json_agg(o) from fin_budget_override o where document_id = '{sa}'"))
    assert len(o) == 1 and o[0]['approved_by'] == pid('mgr300') and float(o[0]['over_by']) == -remaining
    assert int(ba.as_person('ctrl', f"select fin_budget_override_count('{CO}', '2026-01-01', '2027-12-31')").stdout) == n0 + 1
    # An expense report against the authorization expenses it: the commitment falls by the report.
    c0 = committed(ba, 'CC300')
    er = draft(ba, 'expense_report', [line(1000, 'CC300')], spend_authorization=ba.run(f"select number from document where id = '{sa}'"))
    approve(ba, er)
    assert committed(ba, 'CC300') == c0 - 1000


def test_a_manager_sees_the_check_only_for_cost_centers_where_they_hold_a_role(ba):
    doc = draft(ba, 'requisition', [line(100, 'CC100'), line(200, 'CC300')])
    assert set(check(ba, doc, 'ctrl')) == {'CC100', 'CC300'}
    assert set(check(ba, doc, 'mgr100')) == {'CC100'}
    assert set(check(ba, doc, 'mgr300')) == {'CC300'}
    r = ba.as_person('outsider', f"select * from fin_budget_check('{doc}')", check=False)
    assert r.returncode != 0 and 'no document' in r.stderr
    # Each approver's task carries only their own cost center.
    call(ba, 'acct', 'fin_submit_for_approval', f"'{doc}'")
    by = {t['who']: t for t in tasks(ba, doc)}
    assert [c['cost_center'] for c in by[pid('mgr100')]['context']['checks']] == ['CC100']
    assert [c['cost_center'] for c in by[pid('mgr300')]['context']['checks']] == ['CC300']


def test_commitments_and_overrides_are_append_only_and_internal_functions_are_not_callable(ba):
    for t in ('fin_commitment', 'fin_budget_override'):
        r = ba.run(f"delete from {t}", check=False)
        assert r.returncode != 0 and 'not changed or deleted' in r.stderr
    r = ba.as_person('acct', "select * from fin_budget_check_core(gen_random_uuid(), false)", check=False)
    assert r.returncode != 0 and 'permission denied' in r.stderr
    r = ba.as_person('acct', f"select * from fin_budget_vs_actual_core('{CO}', 2026, 12)", check=False)
    assert r.returncode != 0 and 'permission denied' in r.stderr


def test_an_agent_drafts_and_dry_runs_the_check_but_cannot_submit(ba):
    doc = call(ba, 'acct', 'fin_spend_draft', {'doc_type': 'requisition', 'company_code': 'DEMO-US', 'date': '2026-12-10',
                                               'number': 'REQ-AG', 'lines': [line(50, 'CC100')]}, agent='buyer-agent')
    r = ba.as_person('acct', f"select count(*) from fin_budget_check('{doc}')", agent='buyer-agent')
    assert r.stdout.strip() == '1'
    r = ba.as_person('acct', f"select fin_submit_for_approval('{doc}')", agent='buyer-agent', check=False)
    assert r.returncode != 0 and 'agent' in r.stderr
