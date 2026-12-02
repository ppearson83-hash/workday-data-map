"""MAP-022: manager task cards are generated from the task file and the published data, never hand-written."""
import json, os, shutil, subprocess, sys
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DATA = os.path.join(ROOT, 'data')
TASKS = json.load(open(os.path.join(ROOT, 'pipeline', 'source', 'task_cards.json')))['tasks']
CARDS = json.load(open(os.path.join(DATA, 'task_cards.json')))
REASONS = {'no_documentation_source', 'tenant_only_not_published'}


def documented_or_says_why(v):
    if v.get('groups'):
        return all(g.strip() for g in v['groups']) and v.get('source')
    return v.get('not_documented') == 'approver not documented' and v.get('reason') in REASONS and v.get('why')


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
            assert p['not_visible']['inferred'] and p['not_visible']['source']


def test_rerun_is_byte_identical(tmp_path):
    for f in os.listdir(DATA):
        if f.endswith(('.parquet', '.json')):
            shutil.copy(os.path.join(DATA, f), tmp_path / f)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'pipeline', 'task_cards.py'), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / 'task_cards.json').read_bytes() == open(os.path.join(DATA, 'task_cards.json'), 'rb').read(), \
        'data/task_cards.json is stale: run pipeline/run.sh'


def test_a_finance_approval_step_with_no_group_prints_the_reason_not_a_blank(tmp_path):
    for f in os.listdir(DATA):
        if f.endswith(('.parquet', '.json')):
            shutil.copy(os.path.join(DATA, f), tmp_path / f)
    m = json.load(open(tmp_path / 'process_model.json'))
    bp = next(b for b in m['bps'] if b['id'] == 'requisition_event')
    for s in bp['steps']:
        if s['kind'] == 'approval':
            s['lane'] = ''
    json.dump(m, open(tmp_path / 'process_model.json', 'w'))
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'pipeline', 'task_cards.py'), str(tmp_path)], capture_output=True, text=True)
    cards = json.load(open(tmp_path / 'task_cards.json'))
    step = next(s for c in cards['cards'] for p in c['processes'] if p['bp_id'] == 'requisition_event' for s in p['steps'] if s['kind'] == 'approval')
    assert r.returncode == 0 and step['approver']['not_documented'] == 'approver not documented', 'a blank lane must print the reason, never an empty cell'
