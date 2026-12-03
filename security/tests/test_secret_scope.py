"""SEC-040: no secret reaches code from a branch.

The repository is public and main is unprotected, so any workflow that a push or a pull request starts runs that
branch's own code. A job in such a workflow that names a secret must therefore (1) run only on main, by an `if:` that
names refs/heads/main, and (2) run in a GitHub environment, whose secrets the owner limits to main. Workflows that
only a schedule, a manual run or a workflow_run starts are covered by test_write_workflows.py (SEC-032/034).
This is a tripwire against mistakes, not a control: whoever can push can also edit it.
"""
import re
from pathlib import Path

import pytest

WF = Path(__file__).resolve().parents[2] / '.github' / 'workflows'
# Triggers that run main's copy of the workflow only. Every other trigger (push, pull_request, pull_request_review,
# merge_group, create, workflow_call, ...) can run a branch's code, so it counts as a branch trigger.
MAIN_ONLY_TRIGGERS = {'schedule', 'workflow_dispatch', 'workflow_run'}
# Expressions ignore case, so the pattern does too.
SECRET = re.compile(r'secrets\.(?!GITHUB_TOKEN\b)[A-Za-z_]|secrets\s*\[|secrets\s*:\s*inherit|\(\s*secrets\s*\)', re.I)
MAIN = "github.ref == 'refs/heads/main'"
ENVIRONMENTS = {'automerge', 'cloudflare', 'fabric', 'model-evals', 'tenant-write'}   # each limited to main by the owner


def sections(text, indent):
    """Top-level keys at this indent and the lines under each (no YAML library in CI, so a strict line parser)."""
    out, key = {}, None
    pat = re.compile(rf'^{" " * indent}([A-Za-z0-9_-]+):(.*)$')
    for line in text.split('\n'):
        m = pat.match(line)
        if m:
            key = m.group(1)
            out[key] = [m.group(2)]
        elif key is not None and (line.startswith(' ' * (indent + 1)) or not line.strip()):
            out[key].append(line)
        elif line.strip() and not line.startswith(' ' * (indent + 1)):
            key = None
    return {k: '\n'.join(v) for k, v in out.items()}


def workflow(f):
    text = f.read_text()
    top = sections(text, 0)
    on = top.get('on', '')
    first = on.split('\n')[0]
    trig = set(re.findall(r'^  ([a-z_]+):', on, re.M)) | set(re.findall(r'[a-z_]+', first))
    return text, top, trig


def job_field(body, name):
    """The value of a job-level key (4-space indent), folded scalars joined."""
    m = re.search(rf'^    {name}:(.*)$', body, re.M)
    if not m:
        return ''
    val, lines = m.group(1).strip(), body[m.end():].split('\n')[1:]
    if val in ('>-', '>', '|', '|-'):
        val = ' '.join(l.strip() for l in lines if l.startswith('      ') and l.strip())
        val = val.split('    ')[0]
    return val


def branch_jobs_with_secrets():
    for f in sorted(WF.glob('*.y*ml')):
        text, top, trig = workflow(f)
        if not trig or trig <= MAIN_ONLY_TRIGGERS:
            continue
        assert not SECRET.search(top.get('env', '')), f'{f.name}: workflow-level env names a secret'
        for name, body in sections(top.get('jobs', ''), 2).items():
            if SECRET.search(body):
                yield f.name, name, body


CASES = list(branch_jobs_with_secrets())


@pytest.mark.parametrize('wf,name,body', CASES, ids=[f'{w}:{n}' for w, n, _ in CASES])
def test_a_job_with_a_secret_runs_on_main_in_an_environment(wf, name, body):
    cond = re.sub(r'^\$\{\{\s*|\s*\}\}$', '', job_field(body, 'if')).strip()
    terms = [t.strip() for t in cond.split('&&')]
    assert MAIN in terms and not re.search(r'\|\||!|\bnot\b', cond), \
        f'{wf} job {name} names a secret but can run on a branch: its if: must be {MAIN} && ... ({cond!r})'
    env = job_field(body, 'environment')
    assert env in ENVIRONMENTS, f'{wf} job {name} names a secret outside a known main-only environment ({env!r})'


def test_the_model_key_is_never_given_to_a_pull_request():
    _, top, _ = workflow(WF / 'evals.yml')
    for name, body in sections(top['jobs'], 2).items():
        if 'secrets.ANTHROPIC_API_KEY' in body:
            assert job_field(body, 'environment') == 'model-evals', name
            assert 'pull_request' not in job_field(body, 'if'), name


def test_the_check_sees_the_known_secret_jobs():
    seen = {(w, n) for w, n, _ in CASES}
    assert ('evals.yml', 'live-behaviour-model') in seen and ('evals.yml', 'model-run') in seen
    assert ('deploy-cloudflare.yml', 'deploy') in seen


def test_the_parser_catches_a_secret_job_on_a_branch(tmp_path, monkeypatch):
    bad = tmp_path / 'bad.yml'
    bad.write_text("on:\n  pull_request:\njobs:\n  leak:\n    if: github.event_name == 'pull_request'\n"
                   "    runs-on: x\n    steps:\n      - run: echo\n        env:\n          K: ${{ secrets.K }}\n")
    monkeypatch.setattr(__import__(__name__), 'WF', tmp_path)
    found = list(branch_jobs_with_secrets())
    assert [(w, n) for w, n, _ in found] == [('bad.yml', 'leak')]
    with pytest.raises(AssertionError):
        test_a_job_with_a_secret_runs_on_main_in_an_environment(*found[0])


@pytest.mark.parametrize('cond', ["github.ref != 'refs/heads/main'", "startsWith(github.ref, 'refs/heads/main')",
                                  "!contains('refs/heads/main','x')", "github.ref == 'refs/heads/main' || true",
                                  "!(github.ref == 'refs/heads/main') && true"])
def test_an_if_that_only_mentions_main_is_refused(cond):
    body = f"    if: {cond}\n    environment: model-evals\n    steps:\n      - env:\n          K: ${{{{ secrets.K }}}}\n"
    with pytest.raises(AssertionError):
        test_a_job_with_a_secret_runs_on_main_in_an_environment('x.yml', 'leak', body)


@pytest.mark.parametrize('on', ['on: [pull_request_review]\n', 'on:\n  merge_group:\n', 'on: create\n',
                                'on:\n  workflow_call:\n'])
def test_every_trigger_but_main_only_ones_counts_as_a_branch(tmp_path, monkeypatch, on):
    (tmp_path / 'w.yml').write_text(on + "jobs:\n  j:\n    runs-on: x\n    steps:\n      - run: echo ${{ toJson(SECRETS) }}\n")
    monkeypatch.setattr(__import__(__name__), 'WF', tmp_path)
    assert [n for _, n, _ in branch_jobs_with_secrets()] == ['j']
