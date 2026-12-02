"""MAP-022: manager task cards are generated from the task file and the published data, never hand-written."""
import json, os, shutil, subprocess, sys
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DATA = os.path.join(ROOT, 'data')
TASKS = json.load(open(os.path.join(ROOT, 'pipeline', 'manager_tasks.json')))['tasks']
CARDS = json.load(open(os.path.join(DATA, 'task_cards.json')))
REASONS = {'no_documentation_source', 'tenant_only_not_published'}


def documented_or_says_why(v):
    if v.get('groups'):
        return all(g.strip() for g in v['groups']) and v.get('source')
    return v.get('not_documented') in ('approver not documented', 'actor not documented') and v.get('reason') in REASONS and v.get('why')


def test_every_task_bp_id_is_a_published_process():
    bps = set(pd.read_parquet(os.path.join(DATA, 'processes.parquet')).bp_id)
    assert len(TASKS) == 5
    for t in TASKS:
        assert t['bp_ids'] and set(t['bp_ids']) <= bps, t['id']


def test_every_step_has_a_sourced_group_or_says_why_not():
    assert [c['id'] for c in CARDS['cards']] == [t['id'] for t in TASKS]
    for c in CARDS['cards']:
        for p in c['processes']:
            assert p['steps'], (c['id'], p['bp_id'])
            assert [s['n'] for s in p['steps']] == list(range(1, len(p['steps']) + 1))
            for s in p['steps']:
                assert documented_or_says_why(s['actor']), (c['id'], s['n'])
                if s['kind'] in ('approval', 'review'):
                    assert 'approver' in s and documented_or_says_why(s['approver']), (c['id'], s['n'], s.get('approver'))
            assert documented_or_says_why(p['approvers']), (c['id'], p['bp_id'])


def test_inferred_lines_are_marked_and_cards_carry_the_banner_and_version():
    assert CARDS['version'].startswith('sources of ')
    for c in CARDS['cards']:
        assert c['banner'] == "Based on Workday as delivered and on inference, not on your company's configuration."
        for p in c['processes']:
            for s in p['steps']:
                for v in (s['actor'], s.get('approver') or {}):
                    if v.get('groups'):
                        assert v['inferred'] is (v['source'] != 'tenant')
            assert p['not_visible']['inferred'] and p['not_visible']['basis']


def test_rerun_is_byte_identical(tmp_path):
    for f in os.listdir(DATA):
        if f.endswith(('.parquet', '.json')):
            shutil.copy(os.path.join(DATA, f), tmp_path / f)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'pipeline', 'task_cards.py'), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / 'task_cards.json').read_bytes() == open(os.path.join(DATA, 'task_cards.json'), 'rb').read(), \
        'data/task_cards.json is stale: run pipeline/run.sh'


def _run_with(tmp_path, edit):
    for f in os.listdir(DATA):
        if f.endswith(('.parquet', '.json')):
            shutil.copy(os.path.join(DATA, f), tmp_path / f)
    edit(tmp_path)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'pipeline', 'task_cards.py'), str(tmp_path)], capture_output=True, text=True)
    return r


def _blank_requisition_lanes(tmp_path):
    m = json.load(open(tmp_path / 'process_model.json'))
    for s in next(b for b in m['bps'] if b['id'] == 'requisition_event')['steps']:
        if s['kind'] == 'approval':
            s['lane'] = ''
    json.dump(m, open(tmp_path / 'process_model.json', 'w'))


def test_a_blank_approval_lane_falls_back_to_the_documented_approvers(tmp_path):
    r = _run_with(tmp_path, _blank_requisition_lanes)
    assert r.returncode == 0, r.stderr
    cards = json.load(open(tmp_path / 'task_cards.json'))
    step = next(s for c in cards['cards'] for p in c['processes'] if p['bp_id'] == 'requisition_event' for s in p['steps'] if s['kind'] == 'approval')
    P = pd.read_parquet(os.path.join(DATA, 'processes.parquet')).set_index('bp_id')
    assert step['approver']['groups'] == [g.strip() for g in P.loc['requisition_event', 'approvers'].split(';') if g.strip()]


def test_a_finance_step_with_an_empty_approver_cell_fails_the_build(tmp_path):
    def edit(d):
        _blank_requisition_lanes(d)
        P = pd.read_parquet(d / 'processes.parquet')
        P.loc[P.bp_id == 'requisition_event', 'approvers'] = ''
        P.to_parquet(d / 'processes.parquet')
    r = _run_with(tmp_path, edit)
    assert r.returncode != 0 and 'empty approver' in (r.stderr + r.stdout)


def test_a_held_domain_covers_its_sub_domains():
    req = next(p for c in CARDS['cards'] for p in c['processes'] if p['bp_id'] == 'requisition_event')
    assert not any(d.startswith('Process: Requisition - ') for d in req['not_visible']['domains'])

def test_cards_publish_only_map_derived_sources():
    """SEC-003: a card value from a tenant export must fail the build, never publish a real tenant's access map."""
    allowed = {'workday_docs', 'inferred', 'course manual'}
    seen = set()
    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in ('source', 'step_source'):
                    seen.add(x)
                elif k == 'groups_source':
                    seen.update(x)
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(CARDS)
    assert seen and seen <= allowed, seen - allowed
