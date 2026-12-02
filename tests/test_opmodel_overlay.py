"""Private tenant overlay (OPM-002): compares documented teams with routed step history. Synthetic rows only."""
import json
import os

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location('opmodel_overlay', os.path.join(ROOT, 'opmodel', 'overlay.py'))
overlay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(overlay)

TEAMS = json.load(open(os.path.join(ROOT, 'opmodel/teams.json')))
MODEL = {
    'teams': [{'id': t['id'], 'name': t['id']} for t in TEAMS['teams']],
    'processes': [{'bp_id': 'supplier_invoice_event', 'name': 'Supplier Invoice Event', 'area': 'Suppliers and payables'},
                  {'bp_id': 'hire', 'name': 'Hire', 'area': 'Staffing and job changes'},
                  {'bp_id': 'benefit_change', 'name': 'Benefit Change (Benefit Event)', 'area': 'Benefits'}],
    'links': [{'bp_id': 'supplier_invoice_event', 'team': 'ap', 'role': 'initiates', 'source': 'docs'},
              {'bp_id': 'supplier_invoice_event', 'team': 'ap', 'role': 'approves', 'source': 'docs'},
              {'bp_id': 'hire', 'team': 'hrbp', 'role': 'approves', 'source': 'docs'}],
    'raci': [],
}


def row(defn, st, group=None):
    r = {'businessProcessDefinition': {'descriptor': defn}, 'stepType': {'descriptor': st}}
    if group is not None:
        r['workflowStepSecurityGroup'] = [{'descriptor': g} for g in group]
    return r


def test_compare_confirms_contradicts_and_aliases():
    rows = [row('Supplier Invoice Event (Default Definition)', 'Initiation', ['Accounts Payable Specialist']),
            row('Supplier Invoice Event (Default Definition)', 'Approval', ['Cost Center Manager']),
            row('Supplier Invoice Event (Default Definition)', 'Approval', ['Made Up Group']),
            row('Hire for Some Org', 'Initiation', [])]
    o = overlay.build(rows, MODEL, TEAMS, {'Made Up Group': 'controllership'})
    p = {x['process']: x for x in o['process_rows']}
    si = p['Supplier Invoice Event']
    assert si['bp_id'] == 'supplier_invoice_event'
    assert si['compare']['initiates']['confirmed'] == ['ap']
    assert si['compare']['approves'] == {'confirmed': [], 'documented_only': ['ap'], 'tenant_only': ['controllership', 'people_managers']}
    hire = p['Hire for Some Org']
    assert hire['bp_id'] == 'hire' and hire['documented_approval_never_ran']
    assert hire['compare']['approves'] == {'not_recorded': ['hrbp']}
    assert o['unmapped_groups'] == {}


def test_unmapped_groups_are_listed_and_same_group_flagged():
    rows = [row('Supplier Invoice Event', 'Initiation', ['Odd Group']), row('Supplier Invoice Event', 'Approval', ['Odd Group'])]
    o = overlay.build(rows, MODEL, TEAMS, {})
    assert o['unmapped_groups'] == {'Odd Group': 2}
    assert o['process_rows'][0]['same_group_start_and_approve'] == ['Odd Group']


def test_extract_without_groups_reports_step_types_only():
    o = overlay.build([row('Supplier Invoice Event', 'Approval')], MODEL, TEAMS, {})
    assert o['group_read'] is False and 'summary' not in o
    assert o['process_rows'][0]['steps'] == {'approval': 1}
    assert 'no routed security group' in overlay.report(o, MODEL)


def test_refuses_to_write_inside_the_repository(tmp_path):
    with pytest.raises(overlay.storemod.StoreError):
        overlay.storemod.root(os.path.join(ROOT, 'opmodel', 'private'))


def test_published_model_carries_no_links():
    """The link list is built only on request for the overlay; the published file stays aggregates."""
    m = json.load(open(os.path.join(ROOT, 'opmodel/operating_model.json')))
    assert 'links' not in m and 'processes' not in m


def test_names_with_notes_and_initiator_only_steps():
    rows = [row('Benefit Change (Default Definition)', 'Initiation', ['Initiator']),
            row('Hire (Default Definition) for Some Org', 'Approval', ['HR Partner'])]
    o = overlay.build(rows, MODEL, TEAMS, {})
    p = {x['process']: x for x in o['process_rows']}
    assert p['Benefit Change']['bp_id'] == 'benefit_change'
    assert p['Hire for Some Org']['bp_id'] == 'hire'
    assert p['Hire for Some Org']['compare']['approves']['confirmed'] == ['hrbp']
    si = overlay.build([row('Supplier Invoice Event', 'Initiation', ['Initiator'])], MODEL, TEAMS, {})
    assert si['process_rows'][0]['compare']['initiates'] == {'not_recorded': ['ap']}
