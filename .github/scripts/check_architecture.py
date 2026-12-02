"""MAP-029: fail when the Architecture tab (architecture/modules.json) is missing something that is in the repo.

Checks, with the entry to add in each failure:
  1. every tracked file inside a folder is under some module's "paths" (or under NOT_MODULES below, with a reason),
     so a new folder, or a new subfolder of a folder a module only partly owns, is caught
  2. every .github/workflows/*.yml is in some module's "workflows"
  3. every model id written in code or workflows is the "model" of an "ai" entry that the owning module lists
     (or an exempt line in NOT_USES, with a reason)
  4. every file that calls a model sits under a module that lists an "ai" entry

Standard library only, so it runs in a second:  python3 .github/scripts/check_architecture.py
tests/test_architecture.py runs the same checks; .github/workflows/architecture.yml runs this on every PR.
"""
import json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Paths that are not part of any one module. Each needs a reason.
NOT_MODULES = {
    'tests': 'Python tests for every module',
    'e2e': 'browser tests for the explorer pages (run by the e2e workflow)',
    'vendor': 'third-party code: the self-hosted DuckDB-WASM build',
}
# Lines that name a model id without using it: (file, text the line contains) -> reason.
NOT_USES = {
    ('evals/lib.mjs', 'PRICES'): 'price table for the cost report; the model the evals run is the evals-claude entry',
}
SKIP_DIRS = {'node_modules', '.git', 'out', '__pycache__', 'vendor', 'public', 'test-results', '.venv'}
# Files that name model ids only to test or describe this page
SKIP_FILES = {'architecture/modules.json', '.github/scripts/check_architecture.py', 'tests/test_architecture.py',
              'e2e/architecture.spec.js'}
CODE_EXT = ('.js', '.mjs', '.cjs', '.py', '.sh', '.ts', '.jsonc', '.toml', '.yml', '.yaml')
_FAMILY = r'(?:opus|sonnet|haiku|fable)'
MODEL_ID = re.compile(
    r'(?<![\w/.@-])(?:(?:us\.|eu\.)?anthropic\.)?('
    r'claude-[a-z0-9][a-z0-9.\-]*' r'|@cf/[A-Za-z0-9._/-]+|@hf/[A-Za-z0-9._/-]+'
    r'|gpt-[0-9o][a-z0-9.\-]*|gemini-[0-9][a-z0-9.\-]*|mistral-[a-z]+-[a-z0-9.\-]+'
    r')(?:\[1m\]|-v\d+:\d+)?(?![\w.-])')
MODEL_CALL = re.compile(r'api\.anthropic\.com|@anthropic-ai/sdk|^\s*(?:import|from) anthropic\b|\bAI\.run\(|[\'"]@cf/|\bopenai\b|generativeai|mistralai', re.M)


def is_model(mid):
    if mid.startswith('claude-'):
        return re.search(_FAMILY, mid) is not None and not mid.startswith(('claude-code', 'claude-in-'))
    return True


def tracked_files(root):
    """Tracked files from git (so local, ignored folders don't count); the working tree when git is missing."""
    try:
        out = subprocess.run(['git', '-C', root, 'ls-files', '-z'], capture_output=True, text=True, timeout=30, check=True).stdout
        files = [p for p in out.split('\0') if p]
        if files:
            return files
    except Exception:
        pass
    files = []
    for d, dirs, fs in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        files += [os.path.relpath(os.path.join(d, f), root).replace(os.sep, '/') for f in fs]
    return sorted(files)


def under(rel, p):
    return rel == p or rel.startswith(p + '/')


def problems(root=ROOT):
    a = json.load(open(os.path.join(root, 'architecture', 'modules.json')))
    mods = a['modules']
    paths = [(m['id'], p.rstrip('/')) for m in mods for p in m.get('paths', [])]
    ai_model = {x['id']: x['model'] for x in a['ai']}
    models = set(ai_model.values())
    mod_models = {m['id']: {ai_model.get(r) for r in m.get('ai', [])} for m in mods}
    out = []

    def owners(rel):
        return [mid for mid, p in paths if under(rel, p)]

    files = tracked_files(root)
    gaps = {}
    for rel in files:
        if '/' not in rel or any(under(rel, p) for p in NOT_MODULES) or owners(rel):
            continue
        parts = rel.split('/')
        gaps.setdefault('/'.join(parts[:2]) if len(parts) > 2 else rel, 0)
    for g in sorted(gaps):
        out.append(f'{g} is in no module: add "{g}" (or its folder) to the "paths" of the module it belongs to in '
                   f'architecture/modules.json, or add a module for it')

    listed = {w for m in mods for w in m.get('workflows', [])}
    for rel in files:
        if rel.startswith('.github/workflows/') and rel.endswith(('.yml', '.yaml')):
            name = rel.rsplit('/', 1)[1].rsplit('.', 1)[0]
            if name not in listed:
                out.append(f'workflow {rel} is in no module: add "{name}" to the "workflows" of the module it runs for '
                           f'in architecture/modules.json')

    with_ai = {m['id'] for m in mods if m.get('ai')}
    for rel in files:
        if not rel.endswith(CODE_EXT) or rel in SKIP_FILES or rel.split('/', 1)[0] in SKIP_DIRS or rel.startswith(('tests/', 'e2e/')):
            continue
        try:
            text = open(os.path.join(root, rel), encoding='utf-8').read()
        except (UnicodeDecodeError, OSError):
            continue
        own = owners(rel)
        if rel.startswith('.github/workflows/'):  # a workflow belongs to the modules that list it
            name = rel.rsplit('/', 1)[1].rsplit('.', 1)[0]
            own = [m['id'] for m in mods if name in m.get('workflows', [])] or own
        for line in text.splitlines():
            if any(f == rel and mark in line for f, mark in NOT_USES):
                continue
            for mid in MODEL_ID.findall(line):
                if not is_model(mid):
                    continue
                if mid not in models:
                    out.append(f'model {mid} is named in {rel} but is no "ai" entry: add it to "ai" in architecture/modules.json '
                               f'(model, provider, where, when, evidence) and list it on the module that uses it')
                elif own and not any(mid in mod_models[o] for o in own):
                    ids = sorted(k for k, v in ai_model.items() if v == mid)
                    out.append(f'model {mid} is used in {rel}, but its module ({", ".join(sorted(set(own)))}) does not list it: '
                               f'add {" or ".join(ids)} to that module\'s "ai" in architecture/modules.json')
        if MODEL_CALL.search(text) and not set(own) & with_ai:
            out.append(f'{rel} calls a model but no module with an "ai" entry owns it: add its folder to that module\'s '
                       f'"paths", or add the AI use to architecture/modules.json')
    return sorted(set(out), key=out.index)


if __name__ == '__main__':
    found = problems()
    for p in found:
        print(f'::error::{p}' if os.environ.get('GITHUB_ACTIONS') else p)
    print(f'architecture/modules.json: {len(found)} missing entr{"y" if len(found) == 1 else "ies"}')
    sys.exit(1 if found else 0)
