"""AI-022: the component register (architecture/components.json, rendered to docs/COMPONENTS.md) covers every
module, route and workflow, and no product code sits under backlog/."""
import importlib.util
import json
import os
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('components', os.path.join(ROOT, 'architecture', 'components.py'))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


def test_register_is_complete_and_page_current():
    assert C.problems() == []
    assert open(os.path.join(ROOT, C.OUT), encoding='utf-8').read() == C.render(), 'run python3 architecture/components.py'


def _copy(tmp):
    for rel in ('architecture/modules.json', 'architecture/components.json', 'wrangler.jsonc', 'worker/index.js'):
        os.makedirs(tmp / os.path.dirname(rel), exist_ok=True)
        shutil.copy(os.path.join(ROOT, rel), tmp / rel)
    shutil.copytree(os.path.join(ROOT, '.github', 'workflows'), tmp / '.github' / 'workflows')
    os.makedirs(tmp / 'backlog' / 'tools')
    (tmp / 'backlog' / 'tools' / 'ok.py').write_text('x = 1\n')
    return tmp


def test_register_catches_gaps(tmp_path):
    root = _copy(tmp_path)
    reg = json.load(open(root / 'architecture' / 'components.json'))
    del reg['components']['usage']
    reg['components']['engine']['tested_by'] = []
    reg['components']['nl2sql']['tested_by'] = ['no-such-flow']
    reg['components']['tenantbuild']['routes'] = []
    reg['components']['connections']['routes'].remove('/t/*')
    json.dump(reg, open(root / 'architecture' / 'components.json', 'w'))
    (root / 'backlog' / 'scorer.py').write_text('x = 1\n')
    found = '\n'.join(C.problems(str(root)))
    assert 'usage: module in architecture/modules.json has no entry' in found
    assert 'engine: names no workflow that tests it' in found
    assert 'tested_by names no-such-flow' in found
    assert 'route /api/tb-ledger (worker/index.js) is not listed' in found
    assert 'route /t/* (wrangler.jsonc run_worker_first) must belong to exactly one component' in found
    assert 'backlog/scorer.py: product code under backlog/' in found
    assert 'backlog/tools/ok.py' not in found
