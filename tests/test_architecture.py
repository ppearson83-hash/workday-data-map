"""Architecture tab (architecture/modules.json, shown by architecture/arch.js): keep the page true to the repo.

Fails when a module points at a path or workflow that is gone, when an AI model id on the page no longer appears in
the code it cites, or when a module the page calls model-free starts calling a model. Fix modules.json in the same PR.
"""
import json
import os
import re
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
A = json.load(open(os.path.join(ROOT, 'architecture/modules.json')))
MODS = {m['id']: m for m in A['modules']}
AI = {a['id']: a for a in A['ai']}
LAYERS = {l['id'] for l in A['layers']} | {'crosscutting'}
# A direct model call: the Anthropic SDK or API, a Workers AI run or model id, or another provider's SDK.
MODEL_CALL = re.compile(r'api\.anthropic\.com|@anthropic-ai/sdk|^\s*(?:import|from) anthropic\b|\bAI\.run\(|[\'"]@cf/|\bopenai\b|generativeai|mistralai', re.M)
CODE_EXT = ('.js', '.mjs', '.cjs', '.py', '.sh', '.ts')


def test_shape():
    assert len(MODS) == len(A['modules']), 'duplicate module ids'
    for m in A['modules']:
        assert m['layer'] in LAYERS, m['id']
        assert m.get('summary'), m['id']
        for ref in m.get('ai', []):
            assert ref in AI, f"{m['id']} names unknown AI use {ref}"
        if m.get('status') == 'in_review':
            assert isinstance(m.get('pr'), int), f"{m['id']} is in review but names no pull request"
    for c in A['crosscutting']:
        assert MODS.get(c['id'], {}).get('layer') == 'crosscutting', c['id']
    for e in A['edges']:
        assert e['from'] in MODS and e['to'] in MODS and e.get('label'), e
    used = {r for m in A['modules'] for r in m.get('ai', [])}
    assert set(AI) <= used, f'AI uses no module points at: {set(AI) - used}'


@pytest.mark.parametrize('mid', [m['id'] for m in A['modules'] if m.get('status') != 'in_review'])
def test_paths_and_workflows_exist(mid):
    m = MODS[mid]
    for p in m.get('paths', []) + ([m['docs']] if m.get('docs') else []):
        assert os.path.exists(os.path.join(ROOT, p)), f'{mid}: {p} does not exist; update architecture/modules.json'
    for w in m.get('workflows', []):
        assert os.path.exists(os.path.join(ROOT, '.github/workflows', w + '.yml')), f'{mid}: workflow {w}.yml does not exist'


@pytest.mark.parametrize('aid', list(AI))
def test_ai_evidence_is_in_the_code(aid):
    for ev in AI[aid]['evidence']:
        if 'file' in ev:
            text = open(os.path.join(ROOT, ev['file']), encoding='utf-8').read()
            assert ev['match'] in text, f"{aid}: {ev['file']} no longer contains {ev['match']!r}; update architecture/modules.json"
        else:  # build agents: commit trailers. Skipped in shallow clones (CI checks out one commit).
            try:
                log = subprocess.run(['git', '-C', ROOT, 'log', '--format=%(trailers:key=Co-Authored-By,valueonly)'],
                                     capture_output=True, text=True, timeout=30).stdout
            except Exception:
                log = ''
            if log.count('\n') < 50:
                pytest.skip('no git history to check commit trailers against')
            assert ev['git_trailer'].split(': ', 1)[1] in log, f"{aid}: no commit carries {ev['git_trailer']!r}"


def test_model_ids_on_page_match_nl2sql_constants():
    src = open(os.path.join(ROOT, 'nl2sql/server.mjs'), encoding='utf-8').read()
    consts = dict(re.findall(r"export const (\w+_MODEL) = '([^']+)'", src))
    assert AI['nl2sql-claude']['model'] == consts['CLAUDE_MODEL']
    # AI-013: the Workers AI model is the text_to_sql class's tier in ai/routing.json, not a constant in server.mjs
    routing = json.load(open(os.path.join(ROOT, 'ai/routing.json'), encoding='utf-8'))
    assert AI['nl2sql-workers-ai']['model'] == routing['tiers'][routing['classes']['text_to_sql']['tier']]['model']


def _code_files(path):
    full = os.path.join(ROOT, path)
    if os.path.isfile(full):
        yield full
        return
    for d, dirs, files in os.walk(full):
        dirs[:] = [x for x in dirs if x not in ('node_modules', '.git', 'out', '__pycache__')]
        for f in files:
            if f.endswith(CODE_EXT):
                yield os.path.join(d, f)


@pytest.mark.parametrize('mid', [m['id'] for m in A['modules'] if m.get('ai', []) == [] and not m.get('kind') and m.get('status') != 'in_review'])
def test_model_free_modules_call_no_model(mid):
    hits = []
    for p in MODS[mid].get('paths', []):
        for f in _code_files(p):
            try:
                text = open(f, encoding='utf-8').read()
            except UnicodeDecodeError:
                continue
            if MODEL_CALL.search(text):
                hits.append(os.path.relpath(f, ROOT))
    assert not hits, f'{mid} is shown as using no AI model but these files call one: {hits}. Add the use to architecture/modules.json "ai".'


def test_published():
    pub = json.load(open(os.path.join(ROOT, 'pipeline/publish.json')))
    for f in ('architecture/arch.js', 'architecture/modules.json'):
        assert f in pub['files'], f'{f} must be in the publish allow-list'
    assert 'architecture/arch.js' in open(os.path.join(ROOT, 'index.html'), encoding='utf-8').read()


def test_page_names_every_folder_workflow_and_model():
    """MAP-029: a new top-level folder, workflow or AI model must be added to architecture/modules.json in the same PR."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('check_coverage', os.path.join(ROOT, '.github', 'scripts', 'check_architecture.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    found = mod.problems()
    assert not found, 'architecture/modules.json is missing:\n' + '\n'.join(found)


def test_coverage_check_names_the_entry_to_add(tmp_path):
    import importlib.util, shutil
    spec = importlib.util.spec_from_file_location('check_coverage', os.path.join(ROOT, '.github', 'scripts', 'check_architecture.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    os.makedirs(tmp_path / 'architecture'); os.makedirs(tmp_path / '.github' / 'workflows')
    shutil.copy(os.path.join(ROOT, 'architecture', 'modules.json'), tmp_path / 'architecture' / 'modules.json')
    files = {
        'newmod/x.py': "MODEL = 'claude-opus-9-9'\n",                           # new folder, unknown model
        'mcp/newthing/y.py': "x = 1\n",                                       # new subfolder of a partly owned folder
        'usage/call.py': "import anthropic\n",                                # model call in a module with no AI
        'migrate/m.py': "MODEL = 'claude-opus-5-5'\n",                       # known model, module does not list it
        'tests/fixture_model.py': "MODEL = 'claude-opus-9-9'\n",             # allow-listed folder: ignored
        '.github/workflows/newflow.yml': "run: x --model claude-opus-9-8\n",  # unlisted workflow, unquoted id
        'evals/lib.mjs': "export const PRICES = { 'claude-haiku-5-5': [1, 2] };\n",  # exempt line
    }
    for rel, text in files.items():
        os.makedirs(tmp_path / os.path.dirname(rel), exist_ok=True)
        (tmp_path / rel).write_text(text)
    found = '\n'.join(mod.problems(str(tmp_path)))
    assert 'add "newmod/x.py" (or its folder)' in found
    assert 'add "mcp/newthing" (or its folder)' in found
    assert 'add "newflow" to the "workflows"' in found
    assert 'model claude-opus-9-9 is named in newmod/x.py' in found
    assert 'model claude-opus-9-8 is named in .github/workflows/newflow.yml' in found
    assert 'usage/call.py calls a model but no module with an "ai" entry owns it' in found
    assert 'model claude-opus-5-5 is used in migrate/m.py, but its module (migrate) does not list it' in found
    assert 'tests/' not in found and 'claude-haiku-5-5' not in found


def _sections():
    """The section ids from design/src/charts.mjs SECTIONS (BRAND-001), the one list every page's nav uses."""
    src = open(os.path.join(ROOT, 'design/src/charts.mjs'), encoding='utf-8').read()
    block = src[src.index('export const SECTIONS'):src.index('];', src.index('export const SECTIONS'))]
    return re.findall(r"\{ id: '([a-z]+)'", block)


def test_every_module_sits_in_a_section():
    """BRAND-001: every module shows on one section's Overview page, and its links stay inside this site."""
    secs = set(_sections())
    assert secs == {'map', 'check', 'build', 'move', 'platform'}, secs
    for m in A['modules']:
        if m.get('kind') in ('actor', 'external') or m['layer'] == 'external':
            assert 'section' not in m, m['id']
            continue
        assert m.get('section') in secs, f"{m['id']} needs \"section\": one of {sorted(secs)} (docs/BRAND.md)"
        for o in m.get('open', []):
            assert o.get('label') and re.match(r'^(#|/(?!/))', o.get('href', '')), f"{m['id']}: open links must be #view or /path on this site: {o}"
