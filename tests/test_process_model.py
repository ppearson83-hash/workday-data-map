"""data/process_model.json (pipeline/process_model.py): shape, L1 to L5 coverage, no tenant-only fields."""
import json, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M = json.load(open(os.path.join(ROOT, 'data', 'process_model.json')))

def test_levels_cover_every_process():
    assert [l['level'] for l in M['standard']['levels']] == ['L1', 'L2', 'L3', 'L4', 'L5']
    l2 = {x['id'] for x in M['l2']}
    assert len(M['l1']) == 7 and all(set(x['l2']) <= l2 for x in M['l1'])
    assert sum(len(x['bps']) for x in M['l2']) == len(M['bps']) >= 200

def test_every_step_has_a_lane_and_task_card():
    for b in M['bps']:
        assert b['steps'], b['id']
        for s in b['steps']:
            assert s['lane'] and s['dept'] and s['l5']['wi'] and s['l5']['control'], (b['id'], s)

def test_insights_say_why():
    for b in M['bps']:
        assert all(i['why'] and i['level'] in ('risk', 'info', 'good', 'caution') for i in b['insights']), b['id']
    assert all(x['insights'] for x in M['l1'])

def test_handoffs_reference_known_processes():
    ids = {b['id'] for b in M['bps']}
    assert all(e['s'] in ids and e['t'] in ids and e['s'] != e['t'] for e in M['edges'])

def test_no_tenant_columns():
    txt = json.dumps(M)
    for bad in ('tenant_initiating_groups', 'tenant_approval_groups', 'tenant_bp_type', 'myworkday.com'):
        assert bad not in txt

def test_handoff_metric_matches_step_flags():
    for b in M['bps']:
        assert b['metrics']['handoffs'] == sum(s['handoff'] for s in b['steps']), b['id']

def test_every_process_lands_in_a_named_group():
    assert all(not x['id'].endswith('.other') for x in M['l2'])
