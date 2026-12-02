"""SEC-032: the Tenant Build run that holds write credentials uses main's code, never a branch's.

A push workflow runs the pushed branch's own copy of the workflow and its code, so a branch could rewrite the write
guard, the write list or demo_tenants and still get the credentials. Stage 1 (tenant-build-request.yml) runs the
branch with no secrets and hands over the request file only; stage 2 (tenant-build.yml) is a workflow_run, which
GitHub runs from main's workflow file, and it checks out main.
This is a tripwire against mistakes: while main is unprotected, whoever can push can also edit this test.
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
    assert len(re.findall(r'^\s+ref: main\b', t, re.M)) == 1 and len(re.findall(r'actions/checkout@', t)) == 1
    steps = t.split('steps:', 1)[1]
    for bad in ('head_sha', 'github.event.workflow_run.head', 'pull_requests[', 'toJSON(github', 'git fetch',
                'git checkout', 'git switch', 'git pull'):
        assert bad not in steps, f'tenant-build.yml steps must not use {bad}: they would reach the branch'
    assert re.search(r'^    environment: tenant-write\s*$', t, re.M)
    cond = t.split('    if: >-', 1)[1].split('    runs-on:', 1)[0]
    for need in ("workflow_run.conclusion == 'success'", "workflow_run.event == 'push'",
                 "workflow_run.head_branch != 'main'", 'head_repository.full_name == github.repository',
                 "workflow_run.path == '.github/workflows/tenant-build-request.yml'"):
        assert need in cond, need
    assert 'handoff.py tenantbuild handoff' in t


# SEC-034: the same two stages for capture and migrate; migrate-sync and tenant-daily take the environment.
CRED_SECRETS = WRITE_SECRETS + ('BC_CLIENT_SECRET',)
PAIRS = [('tenant-build-request.yml', 'tenant-build.yml', 'tenant-build-request', 'tenantbuild'),
         ('capture-request.yml', 'capture.yml', 'capture-request', 'capture'),
         ('migrate.yml', 'migrate-run.yml', 'migrate', 'migrate')]


WORKFLOWS = sorted(list(WF.glob('*.yml')) + list(WF.glob('*.yaml')))


def jobs(t):
    """{job name: job text} for a workflow file."""
    body = t.split('\njobs:\n', 1)[1]
    parts = re.split(r'^  ([A-Za-z0-9_-]+):[ \t]*(?:#.*)?$', body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def triggers(t):
    """The text of the on: block, the short forms (on: push, on: [push]) included."""
    m = re.search(r'^(?:on|"on"|\'on\'):(.*(?:\n(?:#.*|[ \t].*|[ \t]*(?=\n)))*)', t, re.M)
    return m.group(1) if m else ''


def on_branch_code(t):
    return bool(re.search(r'\b(push|pull_request|pull_request_target)\b', triggers(t)))


@pytest.mark.parametrize('stage1,stage2,name,kind', PAIRS)
def test_each_branch_stage_holds_no_secret_and_each_credential_stage_runs_main(stage1, stage2, name, kind):
    t1, t2 = text(stage1), text(stage2)
    assert 'secrets.' not in t1 and 'environment:' not in t1, f'{stage1} runs branch code: no secret, no environment'
    assert re.search(r'^name: ' + re.escape(name) + r'\s*$', t1, re.M)
    assert 'path: handoff/' in t1 and 'cp "$file" handoff/request.json' in t1
    on = triggers(t2)
    assert 'workflow_run:' in on and f'workflows: [{name}]' in on
    assert not re.search(r'\b(push|pull_request|pull_request_target|workflow_dispatch|schedule|workflow_call)\b', on)
    assert len(re.findall(r'^\s+ref: main\b', t2, re.M)) == len(re.findall(r'actions/checkout@', t2)) == 1
    steps = ''.join(jt.split('steps:', 1)[1] for jt in jobs(t2).values())
    for bad in ('head_sha', 'github.event.workflow_run.head', 'pull_requests[', 'toJSON(github', 'git fetch',
                'git checkout', 'git switch', 'git pull'):
        assert bad not in steps, f'{stage2} steps must not use {bad}: they would reach the branch'
    for job, jt in jobs(t2).items():
        if 'secrets.' in jt:
            assert re.search(r'^    environment: tenant-write\s*$', jt, re.M), f'{stage2} {job}: environment tenant-write'
        cond = jt.split('    if: >-', 1)[1].split('    runs-on:', 1)[0]
        for need in ("workflow_run.conclusion == 'success'", "workflow_run.event == 'push'",
                     "workflow_run.head_branch != 'main'", 'head_repository.full_name == github.repository',
                     f"workflow_run.path == '.github/workflows/{stage1}'"):
            assert need in cond, (stage2, need)
    assert f'handoff.py {kind} handoff' in t2


def test_every_job_holding_tenant_credentials_takes_them_from_the_main_limited_environment():
    holders = set()
    for f in WORKFLOWS:
        t = f.read_text()
        assert not re.search(r'secrets\[|tojson\(\s*secrets|secrets:\s*inherit', t, re.I), f'{f.name}: name each secret'
        assert not re.search(r'\$\{\{[^}]*secrets\.', t.split('\njobs:\n', 1)[0]), f'{f.name}: no secret at workflow level'
        for job, jt in jobs(t).items():
            if any(f'secrets.{s}'.lower() in jt.lower() for s in CRED_SECRETS):   # GitHub ignores case here
                holders.add(f.name)
                assert re.search(r'^    environment: tenant-write\s*$', jt, re.M), \
                    f'{f.name} {job} holds tenant credentials outside the tenant-write environment'
                assert not on_branch_code(t), \
                    f'{f.name} holds tenant credentials on a push or pull request (branch code)'
    assert on_branch_code('name: x\non: [push]\njobs:\n') and on_branch_code('on: push\njobs:\n')
    assert on_branch_code('on:\n# a comment\n  push:\njobs:\n')
    assert holders == {'tenant-build.yml', 'capture.yml', 'migrate-run.yml', 'migrate-sync.yml', 'tenant-daily.yml'}


@pytest.mark.parametrize('kind,good,bad', [
    ('capture', {'items': [{'name': 'bp_2021', 'source': 'x', 'fields': '*'}]},
     [({'items': []}, 'list of items'), ({'items': [{'name': '../x'}]}, 'plain name'), ([1], 'JSON object'),
      ({'items': [{'name': 'r', 'report': 'owner/../../x'}]}, 'report'),
      ({'items': [{'name': 'r', 'report': 'owner/a/b'}]}, 'report')]),
    ('migrate', {'command': 'masters', 'args': {'entities': 'vendor', 'apply': True}},
     [({'command': 'rm -rf'}, 'command'), ({'args': {}}, 'command'), ({'command': 'check', 'args': [1]}, 'args')]),
])
def test_capture_and_migrate_handoffs_are_checked(tmp_path, kind, good, bad):
    m = _tb()
    folder = m.KINDS[kind][0]

    def handoff(d, req, name='0099-x.json'):
        h = d / 'handoff'
        h.mkdir(parents=True)
        (h / 'name.txt').write_text(name)
        (h / 'request.json').write_text(json.dumps(req))
        return h
    h = handoff(tmp_path / 'ok', good)
    assert m.check(h, kind) == f'{folder}/0099-x.json'
    with pytest.raises(ValueError, match='already on main'):
        m.check(h, kind)
    for i, (req, why) in enumerate(bad):
        with pytest.raises(ValueError, match=why):
            m.check(handoff(tmp_path / f'b{i}', req), kind)
    with pytest.raises(ValueError, match='name'):
        m.check(handoff(tmp_path / 'n', good, '0100-$(id).json'), kind)


def test_no_other_branch_workflow_runs_tenant_build_with_credentials():
    for f in WF.glob('*.yml'):
        t = f.read_text()
        if re.search(r'python3?\s+-m\s+tb\b', t) and any(f'secrets.{s}' in t for s in WRITE_SECRETS):
            assert f.name == 'tenant-build.yml', f'{f.name}: Tenant Build with credentials runs only in tenant-build.yml'


def _tb():
    spec = importlib.util.spec_from_file_location('handoff', ROOT / '.github' / 'scripts' / 'handoff.py')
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
    d = tmp_path / 'items'
    d.mkdir()
    h = _handoff(d, {'command': 'discover', 'tenant': 'a' * 12, 'items': [{'name': '../../x', 'schema': 'Staffing'}]})
    with pytest.raises(ValueError, match='plain name'):
        m.check(h)


def test_discover_never_writes_outside_its_out_folder(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / 'tenantbuild'))
    try:
        from tb import discover
    finally:
        sys.path.remove(str(ROOT / 'tenantbuild'))

    class Fake:
        calls = []

        def schema(self, *a):
            return b'<x/>'
    out = tmp_path / 'out'
    items = discover.run(Fake(), {'items': [{'name': '../escaped', 'schema': 'Staffing'},
                                            {'name': 'ok', 'schema': 'Staffing'}]}, str(out))
    assert items[0]['status'] == 'error' and 'bad item name' in items[0]['error']
    assert not (tmp_path / 'escaped.xml.gz').exists() and (out / 'ok.xml.gz').exists()
