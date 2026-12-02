"""SEC-032: the Tenant Build run that holds write credentials uses main's code, never a branch's.

A push workflow runs the pushed branch's own copy of the workflow and its code, so a branch could rewrite the write
guard, the write list or demo_tenants and still get the credentials. Stage 1 (tenant-build-request.yml) runs the
branch with no secrets and hands over the request file only; stage 2 (tenant-build.yml) is a workflow_run, which
GitHub runs from main's workflow file, and it checks out main.
"""
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WF = ROOT / '.github' / 'workflows'
WRITE_SECRETS = ('WORKDAY_REFRESH_TOKEN', 'WORKDAY_MIGRATE_CLIENT_SECRET', 'MIGRATE_SETTINGS')


def text(name):
    return (WF / name).read_text()


def test_the_branch_stage_gets_no_secrets_and_hands_over_data_only():
    t = text('tenant-build-request.yml')
    assert 'secrets.' not in t and 'environment:' not in t
    assert re.search(r'^  push:', t, re.M) and 'branches-ignore: [main]' in t
    assert 'cp "$file" handoff/request.json' in t and 'path: handoff/' in t


def test_the_credential_stage_runs_main_code_only():
    t = text('tenant-build.yml')
    on = t.split('\non:', 1)[1].split('\npermissions:', 1)[0]
    assert 'workflow_run:' in on and 'workflows: [tenant-build-request]' in on
    assert not re.search(r'^\s*(push|pull_request|pull_request_target|workflow_dispatch):', on, re.M)
    assert 'ref: main' in t
    assert 'head_sha' not in t and 'head_branch }}' not in t and 'github.event.workflow_run.head' not in t.split('steps:', 1)[1]
    assert 'environment: tenant-write' in t
    assert "workflow_run.conclusion == 'success'" in t and "head_repository.full_name == github.repository" in t
    assert 'tb_request.py handoff' in t


def test_no_other_branch_workflow_runs_tenant_build_with_credentials():
    for f in WF.glob('*.yml'):
        t = f.read_text()
        if 'python3 -m tb ' in t and any(f'secrets.{s}' in t for s in WRITE_SECRETS):
            assert f.name == 'tenant-build.yml', f'{f.name}: Tenant Build with credentials runs only in tenant-build.yml'


def _tb():
    spec = importlib.util.spec_from_file_location('tb_request', ROOT / '.github' / 'scripts' / 'tb_request.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _handoff(tmp_path, req, name='0099-plan-locations.json'):
    (tmp_path / 'tenantbuild' / 'requests').mkdir(parents=True, exist_ok=True)
    h = tmp_path / 'handoff'
    h.mkdir(exist_ok=True)
    (h / 'name.txt').write_text(name + '\n')
    (h / 'request.json').write_text(req if isinstance(req, str) else json.dumps(req))
    return h


def test_the_handed_over_request_is_checked(tmp_path):
    m = _tb()
    good = {'command': 'plan', 'tenant': 'a' * 12, 'package': 'foundation'}
    h = _handoff(tmp_path, good)
    assert m.check(h) == 'tenantbuild/requests/0099-plan-locations.json'
    assert json.loads((tmp_path / 'tenantbuild/requests/0099-plan-locations.json').read_text()) == good
    with pytest.raises(ValueError, match='already on main'):
        m.check(h)
    bad = [({'command': 'rm', 'tenant': 'a' * 12}, '0100-x.json', 'command'),
           ({'command': 'plan'}, '0101-x.json', 'fingerprint'),
           ('[1, 2]', '0102-x.json', 'JSON object'),
           (good, '../../evil.json', 'name'),
           (good, '0103-$(id).json', 'name'),
           ('{"command": "plan", "tenant": "' + 'a' * 12 + '", "pad": "' + 'x' * 70000 + '"}', '0104-x.json', 'too large')]
    for i, (req, name, why) in enumerate(bad):
        d = tmp_path / f'case{i}'
        d.mkdir()
        h = _handoff(d, req, name)
        with pytest.raises(ValueError, match=why):
            m.check(h)
    d = tmp_path / 'extra'
    d.mkdir()
    h = _handoff(d, good)
    (h / 'run.py').write_text('print(1)')
    with pytest.raises(ValueError, match='exactly'):
        m.check(h)
