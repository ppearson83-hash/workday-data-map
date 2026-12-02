"""MAP-029: fail when the Architecture tab (architecture/modules.json) is missing something that is in the repo.

Checks, with the entry to add in each failure:
  1. every top-level folder is under some module's "paths" (or in NOT_MODULES below, with a reason)
  2. every .github/workflows/*.yml is in some module's "workflows"
  3. every model id written in code (Claude or Workers AI) is the "model" of an "ai" entry (or in NOT_USES, with a reason)
  4. every file that calls a model sits under a module that lists an "ai" entry

Standard library only, so it runs in a few seconds:  python3 .github/scripts/check_architecture.py
tests/test_architecture.py runs the same checks; .github/workflows/architecture.yml runs this on every PR.
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Top-level folders that are not a module of their own. Each needs a reason.
NOT_MODULES = {
    '.git': 'git metadata',
    'tests': 'Python tests for every module',
    'e2e': 'browser tests for the explorer pages (run by the e2e workflow)',
    'vendor': 'third-party code: the self-hosted DuckDB-WASM build',
    'node_modules': 'installed npm packages, not committed',
    '.venv': 'local Python environment, not committed',
    'public': 'publish output written by pipeline/publish.mjs, not committed',
    'test-results': 'Playwright output, not committed',
}
# Model ids written in code that are not a model the solution uses. Keyed by file, each needs a reason.
NOT_USES = {
    'evals/lib.mjs': ('claude-sonnet-5-5', 'claude-haiku-5-5', 'claude-fable-5-2'),  # price table for the cost report
}
SKIP_DIRS = {'node_modules', '.git', 'out', '__pycache__', 'vendor', 'public', 'test-results', '.venv'}
# Files that name model ids only to test or describe this page
SKIP_FILES = {'architecture/modules.json', '.github/scripts/check_architecture.py', 'tests/test_architecture.py', 'e2e/architecture.spec.js'}
CODE_EXT = ('.js', '.mjs', '.cjs', '.py', '.sh', '.ts', '.jsonc', '.toml')
MODEL_ID = re.compile(r'''['"](@cf/[A-Za-z0-9._/-]+|claude-(?:opus|sonnet|haiku|fable)-[0-9][a-z0-9.-]*)['"]''')
MODEL_CALL = re.compile(r'api\.anthropic\.com|@anthropic-ai/sdk|^\s*(?:import|from) anthropic\b|\bAI\.run\(|[\'"]@cf/|\bopenai\b|generativeai|mistralai', re.M)


def tracked_top_level(root):
    """Top-level folders, from git when available so untracked local folders don't count."""
    try:
        import subprocess
        out = subprocess.run(['git', '-C', root, 'ls-files'], capture_output=True, text=True, timeout=30, check=True).stdout
        tops = {p.split('/', 1)[0] for p in out.splitlines() if '/' in p}
        if tops:
            return sorted(tops)
    except Exception:
        pass
    return sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))


def code_files(root):
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            if f.endswith(CODE_EXT):
                rel = os.path.relpath(os.path.join(d, f), root).replace(os.sep, '/')
                if rel not in SKIP_FILES and not rel.startswith(('tests/', 'e2e/')):
                    yield rel


def problems(root=ROOT):
    a = json.load(open(os.path.join(root, 'architecture', 'modules.json')))
    mods = a['modules']
    paths = [(m['id'], p.rstrip('/')) for m in mods for p in m.get('paths', [])]
    out = []

    def owners(rel):
        return [mid for mid, p in paths if rel == p or rel.startswith(p + '/')]

    for top in tracked_top_level(root):
        if top in NOT_MODULES:
            continue
        if not [mid for mid, p in paths if p == top or p.startswith(top + '/')]:
            out.append(f'folder {top}/ is in no module: add "{top}" to the "paths" of the module it belongs to in '
                       f'architecture/modules.json, or add a module for it')

    listed = {w for m in mods for w in m.get('workflows', [])}
    wdir = os.path.join(root, '.github', 'workflows')
    for f in sorted(os.listdir(wdir)) if os.path.isdir(wdir) else []:
        if f.endswith(('.yml', '.yaml')) and f.rsplit('.', 1)[0] not in listed:
            out.append(f'workflow .github/workflows/{f} is in no module: add "{f.rsplit(".", 1)[0]}" to the "workflows" '
                       f'of the module it runs for in architecture/modules.json')

    models = {x['model'] for x in a['ai']}
    with_ai = {m['id'] for m in mods if m.get('ai')}
    for rel in code_files(root):
        try:
            text = open(os.path.join(root, rel), encoding='utf-8').read()
        except (UnicodeDecodeError, OSError):
            continue
        for mid in sorted(set(MODEL_ID.findall(text))):
            if mid not in models and mid not in NOT_USES.get(rel, ()):
                out.append(f'model {mid} is named in {rel} but is no "ai" entry: add it to "ai" in architecture/modules.json '
                           f'(model, provider, where, when, evidence) and list it on the module that uses it')
        if MODEL_CALL.search(text) and not set(owners(rel)) & with_ai:
            out.append(f'{rel} calls a model but no module with an "ai" entry owns it: add its folder to that module\'s '
                       f'"paths", or add the AI use to architecture/modules.json')
    return out


if __name__ == '__main__':
    found = problems()
    for p in found:
        print(f'::error::{p}' if os.environ.get('GITHUB_ACTIONS') else p)
    print(f'architecture/modules.json: {len(found)} missing entr{"y" if len(found) == 1 else "ies"}')
    sys.exit(1 if found else 0)
