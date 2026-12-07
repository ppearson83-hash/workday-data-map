"""INT-026: every open Workday item at cutover lands on exactly one manager's list, with one outcome (cutover/inflight.py)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cutover import inflight  # noqa: E402

import datetime as dt  # noqa: E402

CUTOVER = dt.date(2026, 7, 1)
ITEMS = [
    # open approvals of each kind, awaiting M1 or M2
    {'workday_id': 'REQ-1', 'requester': 'E1', 'kind': 'requisition', 'status': 'in_progress', 'awaiting': 'M1', 'subject': 'DOC-1', 'initiated_on': '2026-06-20'},
    {'workday_id': 'EXP-1', 'kind': 'expense_report', 'status': 'in_progress', 'awaiting': 'M1', 'subject': 'DOC-2', 'requester': 'E7', 'initiated_on': '2026-06-25'},
    {'workday_id': 'INV-1', 'requester': 'E1', 'kind': 'supplier_invoice', 'status': 'in_progress', 'awaiting': 'M2', 'subject': 'DOC-3', 'initiated_on': '2026-06-28'},
    {'workday_id': 'JOB-1', 'kind': 'job_change', 'status': 'in_progress', 'awaiting': 'M2', 'subject': 'W-9', 'requester': 'M2',
     'request': {'job_profile': 'JP-2'}, 'initiated_on': '2026-06-29'},
    # already approved in Workday before cutover: closed, never re-raised
    {'workday_id': 'REQ-2', 'kind': 'requisition', 'status': 'approved', 'decided_on': '2026-06-30', 'awaiting': 'M1', 'subject': 'DOC-4'},
    {'workday_id': 'JOB-2', 'kind': 'job_change', 'status': 'in_progress', 'decided_on': '2026-06-15', 'awaiting': 'M2', 'subject': 'W-8'},
    # delegations: M3 to M1 still in force, M2 to M3 ended before cutover
    {'workday_id': 'DEL-1', 'kind': 'delegation', 'status': 'in_progress', 'delegator': 'M3', 'delegate': 'M1', 'from': '2026-06-01', 'to': '2026-08-01'},
    {'workday_id': 'DEL-2', 'kind': 'delegation', 'status': 'in_progress', 'delegator': 'M2', 'delegate': 'M3', 'from': '2026-05-01', 'to': '2026-06-01'},
    # an open approval for M3, covered by DEL-1; and one naming no manager
    {'workday_id': 'EXP-2', 'requester': 'E1', 'kind': 'expense_report', 'status': 'in_progress', 'awaiting': 'M3', 'subject': 'DOC-5'},
    {'workday_id': 'EXP-3', 'requester': 'E1', 'kind': 'expense_report', 'status': 'in_progress', 'awaiting': None, 'subject': 'DOC-6'},
]
DOC = {'source': 'synthetic:int026', 'items': ITEMS}


def run(target):
    return inflight.plan(DOC, CUTOVER, target)


def placed(lists):
    return [x['workday_id'] for items in lists.values() for x in items]


@pytest.mark.parametrize('target', inflight.TARGETS)
def test_every_open_item_is_on_exactly_one_list_and_the_counts_balance(target):
    report, lists, _ = run(target)
    ids = placed(lists)
    assert sorted(ids) == sorted(i['workday_id'] for i in ITEMS) and len(ids) == len(set(ids))
    assert report['extracted'] == report['listed'] == len(ITEMS) and report['balanced']
    assert sum(report['by_outcome'].values()) == len(ITEMS)
    assert {x['outcome'] for items in lists.values() for x in items} <= {'carried', 're_raise', 'closed'}
    assert set(report['by_kind']) == inflight.KINDS
    assert report['unassigned'] == 1 and [x['workday_id'] for x in lists[inflight.UNASSIGNED]] == ['EXP-3']


@pytest.mark.parametrize('target', inflight.TARGETS)
def test_an_item_approved_before_cutover_is_never_re_raised(target):
    _, lists, landing = run(target)
    by_id = {x['workday_id']: x for items in lists.values() for x in items}
    for wid in ('REQ-2', 'JOB-2'):
        assert by_id[wid]['outcome'] == 'closed'
    assert by_id['DEL-2']['outcome'] == 'closed'
    assert not {r['workday_id'] for r in landing['bp_instance']} & {'REQ-2', 'JOB-2'}


def test_a_manager_sees_only_their_own_items_and_what_was_delegated_to_them():
    _, lists, _ = run('blueprint')
    see = {m: {x['workday_id'] for x in inflight.manager_list(lists, m)} for m in ('M1', 'M2', 'M3')}
    assert see['M1'] == {'REQ-1', 'EXP-1', 'REQ-2', 'DEL-1', 'EXP-2'}   # EXP-2 awaits M3, who delegated to M1
    assert see['M2'] == {'INV-1', 'JOB-1', 'JOB-2', 'DEL-2'}
    assert see['M3'] == {'DEL-1', 'EXP-2', 'DEL-2'}                   # DEL-2 ended: M2's items stay with M2
    assert not see['M1'] & see['M2'] and not see['M2'] & {'REQ-1', 'EXP-1'}
    assert inflight.manager_list(lists, 'M9') == []


def test_blueprint_target_lands_carried_items_as_bp_instance_and_bp_task_rows():
    report, lists, landing = run('blueprint')
    carried = {x['workday_id'] for items in lists.values() for x in items if x['outcome'] == 'carried'}
    assert carried == {'REQ-1', 'EXP-1', 'INV-1', 'JOB-1', 'EXP-2', 'EXP-3'}
    inst = {r['workday_id']: r for r in landing['bp_instance']}
    assert set(inst) == carried
    assert inst['JOB-1']['bp_type'] == 'change_job' and inst['REQ-1']['bp_type'] == 'fin_document_approval'
    tasks = {t['bp_instance_id']: t for t in landing['bp_task']}
    assert set(tasks) == {r['id'] for r in inst.values()}
    assert tasks[inst['JOB-1']['id']]['step_key'] == 'manager_approval' and tasks[inst['JOB-1']['id']]['assignee_workday_id'] == 'M2'
    assert tasks[inst['INV-1']['id']]['step_key'] == 'line_approval' and all(t['status'] == 'open' for t in tasks.values())
    assert tasks[inst['EXP-3']['id']]['assignee_workday_id'] is None
    assert landing['task_delegation'] == []      # delegations are re-created by their delegators, never carried
    assert tasks[inst['REQ-1']['id']]['assignee_role'] == 'dimension_holder' and tasks[inst['JOB-1']['id']]['assignee_role'] == 'manager'
    assert inst['JOB-1']['subject_type'] == 'employment' and inst['JOB-1']['input'] == {'request': {'job_profile': 'JP-2'}}
    assert (inst['EXP-1']['subject_type'], inst['EXP-1']['subject_workday_id'], inst['EXP-1']['initiator_workday_id']) == ('person', 'E7', 'E7')
    assert inst['INV-1']['input'] == {'document_workday_id': 'DOC-3'}
    assert one({'kind': 'expense_report', 'status': 'in_progress', 'awaiting': 'M'})[0]['outcome'] == 're_raise'   # no requester
    assert {f['bp_instance_id'] for f in landing['fin_document_approval']} == {inst[w]['id'] for w in ('REQ-1', 'EXP-1', 'INV-1', 'EXP-2', 'EXP-3')}
    assert run('blueprint')[2] == landing        # ids are stable across reruns


def test_business_central_target_is_a_re_raise_list():
    report, lists, landing = run('business_central')
    outcomes = {x['workday_id']: x['outcome'] for items in lists.values() for x in items}
    assert {k for k, v in outcomes.items() if v == 're_raise'} == {'REQ-1', 'EXP-1', 'INV-1', 'JOB-1', 'DEL-1', 'EXP-2', 'EXP-3'}
    assert report['by_outcome']['carried'] == 0 and not any(landing.values())


def one(item, target='blueprint'):
    _, lists, landing = inflight.plan({'items': [{'workday_id': 'X', **item}]}, CUTOVER, target)
    return [x for v in lists.values() for x in v][0], landing


def test_delegations_the_inbox_cannot_hold_are_re_raised_or_closed():
    base = {'kind': 'delegation', 'status': 'in_progress', 'delegator': 'M1', 'delegate': 'M2', 'from': '2026-06-01'}
    assert one({**base})[0]['outcome'] == 're_raise'                                   # no end date
    assert one({**base, 'delegator': None, 'to': '2026-08-01'})[0]['outcome'] == 're_raise'
    assert one({**base, 'delegate': 'M1', 'to': '2026-08-01'})[0]['outcome'] == 're_raise'
    line, landing = one({**base, 'to': '2026-07-01'})                                   # in force: still not carried
    assert line['outcome'] == 're_raise' and 're-creates' in line['reason'] and landing['task_delegation'] == []
    assert one({**base, 'to': '2026-06-30'})[0]['outcome'] == 'closed'
    assert one({**base, 'from': '2026-09-01', 'to': '2026-07-15'})[0]['outcome'] == 're_raise'      # starts after it ends
    assert one({**base, 'to': '2026-08-01', 'scope': 'Expense Report'})[0]['outcome'] == 're_raise'  # never widened to all
    assert one({**base, 'to': '2027-07-02'})[0]['outcome'] == 're_raise'                # longer than the inbox allows



def test_ids_are_trimmed_so_the_manager_sees_what_is_filed_under_them():
    _, lists, _ = inflight.plan({'items': [{'workday_id': 'X', 'kind': 'requisition', 'status': 'in_progress', 'awaiting': ' A ', 'requester': 'B'}]}, CUTOVER, 'blueprint')
    assert [x['workday_id'] for x in inflight.manager_list(lists, 'A')] == ['X']


def test_a_delegate_sees_approvals_only_under_a_delegation_in_force_at_cutover():
    items = [{'workday_id': 'D', 'kind': 'delegation', 'status': 'in_progress', 'delegator': 'M', 'delegate': 'E', 'from': '2026-12-01', 'to': '2026-12-31'},
             {'workday_id': 'R', 'kind': 'expense_report', 'status': 'in_progress', 'awaiting': 'M', 'requester': 'X'}]
    _, lists, _ = inflight.plan({'items': items}, CUTOVER, 'blueprint')
    assert [x['workday_id'] for x in inflight.manager_list(lists, 'E')] == ['D']


def test_a_job_change_without_its_proposed_change_is_re_raised():
    assert one({'kind': 'job_change', 'status': 'in_progress', 'awaiting': 'M', 'subject': 'W'})[0]['outcome'] == 're_raise'


def test_hr_operations_read_the_unassigned_list():
    _, lists, _ = run('blueprint')
    assert [x['workday_id'] for x in inflight.manager_list(lists, inflight.UNASSIGNED)] == ['EXP-3']


def test_bad_extracts_are_refused():
    for item in ({'kind': 'requisition', 'status': 'Approved'}, {'kind': 'requisition'},
                 {'kind': 'requisition', 'status': 'in_progress', 'awaiting': 12345}):
        with pytest.raises(inflight.Refused):
            one(item)
    for doc in ({}, {'items': [{'workday_id': 'X', 'kind': 'timesheet'}]},
                {'items': [{'workday_id': 'X', 'kind': 'requisition', 'status': 'in_progress'}, {'workday_id': 'X', 'kind': 'requisition', 'status': 'in_progress'}]},
                {'items': [{'workday_id': 'X', 'kind': 'requisition', 'status': 'in_progress', 'decided_on': 'yesterday'}]}):
        with pytest.raises(inflight.Refused):
            inflight.plan(doc, CUTOVER, 'blueprint')


def cli(tmp_path, source, *where, env=None):
    extract = tmp_path / 'open_items.json'
    extract.write_text(json.dumps({**DOC, 'source': source}))
    return subprocess.run([sys.executable, '-m', 'cutover.inflight', str(extract), '--cutover', '2026-07-01', '--target', 'blueprint', *where],
                          cwd=ROOT, capture_output=True, text=True, env={**os.environ, **(env or {})})


def test_lists_from_tenant_data_stay_in_the_private_store(tmp_path):
    # Inside the repository: refused for a tenant extract, before anything is written.
    inside = ROOT / 'cutover' / 'out-should-not-exist'
    r = cli(tmp_path, 'workday:open_items', '--out', str(inside))
    assert r.returncode == 2 and 'private store' in r.stderr and not inside.exists()
    # The default: <WDMAP_SNAPSHOT_DIR>/cutover/<run id>, private to its owner.
    store = tmp_path / 'store'
    store.mkdir()
    r = cli(tmp_path, 'workday:open_items', '--run-id', 'go-live', env={'WDMAP_SNAPSHOT_DIR': str(store)})
    assert r.returncode == 0, r.stderr
    out = store / 'cutover' / 'go-live'
    report = json.loads((out / 'report.json').read_text())
    assert report['balanced'] and report['extracted'] == len(ITEMS)
    assert (out.stat().st_mode & 0o077) == 0 and (out.parent.stat().st_mode & 0o077) == 0
    r = cli(tmp_path, 'workday:open_items', '--run-id', 'go-live', env={'WDMAP_SNAPSHOT_DIR': str(store)})   # a rerun replaces
    assert r.returncode == 0 and json.loads((out / 'report.json').read_text())['listed'] == len(ITEMS)
    files = sorted(p.name for p in (out / 'lists').iterdir())
    assert len(files) == 4 and 'unassigned.json' in files and not any(m in f for f in files for m in ('M1', 'M2', 'M3'))
    assert json.loads((out / 'landing.json').read_text())['bp_instance']


def test_nothing_from_a_list_is_committed():
    ignored = subprocess.run(['git', 'ls-files', 'cutover'], cwd=ROOT, capture_output=True, text=True).stdout.split()
    assert all(f.endswith('.py') or f.endswith('.md') for f in ignored)


def test_finance_items_take_their_staged_draft_and_the_workday_people_or_are_re_raised():
    from cutover.load import finance_plan
    landing = {'bp_instance': [{'id': 'i1', 'workday_id': 'EXP-1', 'bp_type': 'fin_document_approval', 'initiator_workday_id': 'E7',
                                'input': {'document_workday_id': 'DOC-1'}},
                               {'id': 'i2', 'workday_id': 'INV-1', 'bp_type': 'fin_document_approval', 'initiator_workday_id': 'E8',
                                'input': {'document_workday_id': 'DOC-2'}}],
               'bp_task': [{'bp_instance_id': 'i1', 'assignee_workday_id': 'M3'}, {'bp_instance_id': 'i2', 'assignee_workday_id': 'M1'}]}
    items, left = finance_plan(landing, {'EXP-1', 'INV-1'}, {'DOC-1': {'doc_type': 'expense_report'}})
    assert items == [{'workday_id': 'EXP-1', 'initiator_workday_id': 'E7', 'approver_workday_ids': ['M3'], 'document': {'doc_type': 'expense_report'}}]
    assert left == [{'workday_id': 'INV-1', 'outcome': 're_raise', 'reason': 'no draft of the document was staged (stage --entity draft_document)'}]
