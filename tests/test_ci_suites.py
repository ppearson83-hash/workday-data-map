"""CI-007: a suite's path filter in .github/ci/suites.json must cover everything its tests can reach.

Narrow filters skip suites on pull requests that cannot affect them; these tests keep a narrowed filter honest.
e2e: every file pipeline/publish.json publishes, and every module the smoke-test server, the map MCP and the Worker
import (relative imports, followed transitively), must match the e2e patterns. A new import outside them fails here,
in the pipeline job, before e2e is skipped on a pull request that changes it.
"""
import glob, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, '.github', 'scripts'))
import ci_plan  # noqa: E402

SUITES = json.load(open(os.path.join(ROOT, '.github', 'ci', 'suites.json'), encoding='utf-8'))['suites']
IMPORT = re.compile(r"""(?:import|export)\b[^'"]*?\bfrom\s*['"](\.{1,2}/[^'"]+)['"]"""
                    r"""|\bimport\s*['"](\.{1,2}/[^'"]+)['"]"""
                    r"""|\bimport\(\s*['"](\.{1,2}/[^'"]+)['"]"""
                    r"""|\brequire\(\s*['"](\.{1,2}/[^'"]+)['"]"""
                    r"""|\bnew URL\(\s*['"](\.{1,2}/[^'"]+)['"]""")


def closure(entries):
    seen, stack = set(), list(entries)
    while stack:
        rel = stack.pop()
        if rel in seen:
            continue
        seen.add(rel)
        path = os.path.join(ROOT, rel)
        if os.path.isdir(path) or not rel.endswith(('.js', '.mjs', '.cjs')):
            continue
        for m in IMPORT.finditer(open(path, encoding='utf-8', errors='replace').read()):
            target = os.path.relpath(os.path.normpath(os.path.join(os.path.dirname(path), next(g for g in m.groups() if g))), ROOT)
            if os.path.exists(os.path.join(ROOT, target)):
                stack.append(target)
    return seen


def uncovered(suite, paths):
    pats = SUITES[suite]
    out = []
    for p in sorted(paths):
        probe = p + '/x' if os.path.isdir(os.path.join(ROOT, p)) else p  # a folder: any file inside it
        if not ci_plan.matches(pats, probe.replace(os.sep, '/')):
            out.append(p)
    return out


def test_e2e_covers_every_published_file():
    pub = json.load(open(os.path.join(ROOT, 'pipeline', 'publish.json'), encoding='utf-8'))
    assert uncovered('e2e', pub['files'] + list(pub['dirs']) + [pub['worker']['main'], 'pipeline/publish.json', 'pipeline/publish.mjs']) == []


def test_e2e_covers_every_module_the_servers_and_specs_import():
    entries = ['e2e/serve.mjs', 'mcp/node.js', 'worker/index.js', 'playwright.config.js']
    entries += [os.path.relpath(f, ROOT) for f in glob.glob(os.path.join(ROOT, 'e2e', '*.js'))]
    reached = closure(entries)
    assert len(reached) > 20, 'the import scan found too little; check the IMPORT pattern'
    assert uncovered('e2e', reached) == []


def test_the_scan_follows_imports():
    # A fixed point the e2e server is known to reach through mcp/node.js.
    assert 'mcp/server.js' in closure(['e2e/serve.mjs'])


def test_no_import_path_is_built_at_run_time():
    # The scan above follows only literal paths. An import whose path is a variable or template could reach a file
    # outside the e2e filter unseen, so it fails here (node: built-ins are fine).
    entries = ['e2e/serve.mjs', 'mcp/node.js', 'worker/index.js', 'playwright.config.js']
    entries += [os.path.relpath(f, ROOT) for f in glob.glob(os.path.join(ROOT, 'e2e', '*.js'))]
    dynamic = re.compile(r"""\bimport\(\s*(?!['"])|\bimport\(\s*['"](?!node:|\.{1,2}/)[^'"]*\$\{""")
    bad = [f for f in sorted(closure(entries)) if f.endswith(('.js', '.mjs', '.cjs'))
           and dynamic.search(open(os.path.join(ROOT, f), encoding='utf-8', errors='replace').read())]
    assert bad == [], f'imports with a computed path: {bad}'
