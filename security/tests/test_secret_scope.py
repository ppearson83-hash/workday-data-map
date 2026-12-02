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
import yaml

WF = Path(__file__).resolve().parents[2] / '.github' / 'workflows'
BRANCH_TRIGGERS = {'push', 'pull_request', 'pull_request_target'}
SECRET = re.compile(r'secrets\.(?!GITHUB_TOKEN\b)[A-Za-z_]|secrets\[|secrets:\s*inherit|toJSON\(secrets')


def triggers(doc):
    on = doc.get('on', doc.get(True))      # PyYAML reads a bare `on:` key as True
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    return set(on or {})


def branch_jobs_with_secrets():
    for f in sorted(WF.glob('*.y*ml')):
        doc = yaml.safe_load(f.read_text())
        if not BRANCH_TRIGGERS & triggers(doc):
            continue
        assert not SECRET.search(yaml.safe_dump(doc.get('env') or {})), f'{f.name}: workflow-level env names a secret'
        for name, job in (doc.get('jobs') or {}).items():
            if SECRET.search(yaml.safe_dump(job)):
                yield f.name, name, job


CASES = list(branch_jobs_with_secrets())


@pytest.mark.parametrize('wf,name,job', CASES, ids=[f'{w}:{n}' for w, n, _ in CASES])
def test_a_job_with_a_secret_runs_on_main_in_an_environment(wf, name, job):
    cond = str(job.get('if', ''))
    assert 'refs/heads/main' in cond and '||' not in cond, \
        f'{wf} job {name} names a secret but can run on a branch: its if: must require refs/heads/main ({cond!r})'
    env = job.get('environment')
    assert env, f'{wf} job {name} names a secret outside a GitHub environment (limit the environment to main)'


def test_the_model_key_is_never_given_to_a_pull_request():
    doc = yaml.safe_load((WF / 'evals.yml').read_text())
    for name, job in doc['jobs'].items():
        if 'ANTHROPIC_API_KEY: ${{ secrets' in yaml.safe_dump(job, width=1000) or 'secrets.ANTHROPIC_API_KEY' in yaml.safe_dump(job, width=1000):
            assert job.get('environment') == 'model-evals', name
            assert 'pull_request' not in str(job.get('if', '')), name


def test_the_check_sees_the_known_secret_jobs():
    seen = {(w, n) for w, n, _ in CASES}
    assert ('evals.yml', 'live-behaviour-model') in seen and ('evals.yml', 'model-run') in seen
    assert ('deploy-cloudflare.yml', 'deploy') in seen
