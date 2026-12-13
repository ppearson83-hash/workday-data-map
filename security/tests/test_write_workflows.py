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
    for need in ("workflow_run.conclusion == 'success'", "(github.event.workflow_run.event == 'push' || github.event.workflow_run.event == 'workflow_dispatch')",
                 "workflow_run.head_branch != 'main'", 'head_repository.full_name == github.repository',
                 "workflow_run.path == '.github/workflows/tenant-build-request.yml'"):
        assert need in cond, need
    assert 'handoff.py tenantbuild handoff' in t


# SEC-034: the same two stages for capture and migrate; migrate-sync and tenant-daily take the environment.
CRED_SECRETS = WRITE_SECRETS + ('BC_CLIENT_SECRET',)
PAIRS = [('tenant-build-request.yml', 'tenant-build.yml', 'tenant-build-request', 'tenantbuild'),
         ('capture-request.yml', 'capture.yml', 'capture-request', 'capture'),
         ('migrate.yml', 'migrate-run.yml', 'migrate', 'migrate'),
         ('assessment-pull-request.yml', 'assessment-pull.yml', 'assessment-pull-request', 'assessment-pull')]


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


# Stage 2 accepts a push, and for the pairs that may be dispatched (DISPATCHED below) a workflow_dispatch, nothing else.
_BOTH = "(github.event.workflow_run.event == 'push' || github.event.workflow_run.event == 'workflow_dispatch')"
EVENT_COND = {'tenant-build-request.yml': _BOTH, 'capture-request.yml': _BOTH, 'assessment-pull-request.yml': _BOTH,
              'migrate.yml': "github.event.workflow_run.event == 'push'"}


@pytest.mark.parametrize('stage1,stage2,name,kind', PAIRS)
def test_each_branch_stage_holds_no_secret_and_each_credential_stage_runs_main(stage1, stage2, name, kind):
    t1, t2 = text(stage1), text(stage2)
    assert 'secrets.' not in t1 and 'environment:' not in t1, f'{stage1} runs branch code: no secret, no environment'
    assert re.search(r'^name: ' + re.escape(name) + r'\s*$', t1, re.M)
    assert 'path: handoff/' in t1 and 'cp "$file" handoff/request.json' in t1
    on = triggers(t2)
    assert 'workflow_run:' in on and f'workflows: [{name}]' in on
    assert not re.search(r'\b(push|pull_request|pull_request_target|workflow_dispatch|schedule|workflow_call)\b', on)
    # At most one checkout per job, and every one is main's (capture.yml has a route job and a broker job, CONN-002).
    for job, jt in jobs(t2).items():
        assert len(re.findall(r'^\s+ref: main\b', jt, re.M)) == len(re.findall(r'actions/checkout@', jt)) <= 1, (stage2, job)
    assert len(re.findall(r'^\s+ref: main\b', t2, re.M)) == len(re.findall(r'actions/checkout@', t2)) >= 1
    steps = ''.join(jt.split('steps:', 1)[1] for jt in jobs(t2).values())
    for bad in ('head_sha', 'github.event.workflow_run.head', 'pull_requests[', 'toJSON(github', 'git fetch',
                'git checkout', 'git switch', 'git pull'):
        assert bad not in steps, f'{stage2} steps must not use {bad}: they would reach the branch'
    for job, jt in jobs(t2).items():
        if 'secrets.' in jt:
            assert re.search(r'^    environment: tenant-write\s*$', jt, re.M), f'{stage2} {job}: environment tenant-write'
        cond = jt.split('    if: >-', 1)[1].split('    runs-on:', 1)[0]
        for need in ("workflow_run.conclusion == 'success'", EVENT_COND[stage1],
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
    assert holders == {'tenant-build.yml', 'capture.yml', 'migrate-run.yml', 'migrate-sync.yml', 'tenant-daily.yml',
                       'assessment-pull.yml'}


@pytest.mark.parametrize('kind,good,bad', [
    ('capture', {'items': [{'name': 'bp_2021', 'source': 'x', 'fields': '*'},
                           {'name': 'tb_report_x', 'report': '{{tenant:report_owner}}/TB_Foundation_Locations'}]},
     [({'items': []}, 'list of items'), ({'items': [{'name': '../x'}]}, 'plain name'), ([1], 'JSON object'),
      ({'items': [{'name': 'r', 'report': 'owner/../../x'}]}, 'report'),
      ({'items': [{'name': 'r', 'report': 'owner/a/b'}]}, 'report'),
      ({'items': [{'name': 'r', 'report': '{{tenant:other}}/TB_X'}]}, 'report')]),
    ('migrate', {'command': 'masters', 'args': {'entities': 'vendor', 'apply': True}},
     [({'command': 'rm -rf'}, 'command'), ({'args': {}}, 'command'), ({'command': 'check', 'args': [1]}, 'args')]),
    # ASM-023: the request picks a template main holds and nothing else; packs, tenant and reads cannot ride in on it.
    ('assessment-pull', {'template': 'demo-people', 'reason': 'first gated pull'},
     [({}, 'template'), ({'template': '../x'}, 'template'), ({'template': 'Demo People'}, 'template'),
      ({'template': 'demo-people', 'packs': ['Finance']}, 'only template, reason'),
      ({'template': 'demo-people', 'tenant': {'host': 'x'}}, 'only template, reason'),
      # CONN-004: a broker request names both a connection and its tenant pin, never one alone or a tenant
      ({'template': 'demo-people', 'connection': 'c_0123456789ab'}, 'both connection'),
      ({'template': 'demo-people', 'pin': 'tp_' + 'A' * 22}, 'both connection'),
      ({'template': 'demo-people', 'connection': 'c_0123456789ab', 'pin': 'demo_t1'}, 'both connection'),
      ({'template': 'demo-people', 'reason': 'x' * 301}, 'reason'), ({'template': 'demo-people', 'reason': 1}, 'reason'),
      ({'template': 'demo-people', 'pad': 'x' * 5000}, 'too large')]),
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


def _check_assessment_pull_pair(t1, t2, capture1):
    """ASM-023: the new pair holds what the capture pair holds and nothing looser. Stage 1 differs from
    capture-request.yml only in its name and request folder; stage 2 gives the credentials to one step, which runs
    main's gated driver into a folder outside the checkout, and uploads only the sealed file for 7 days.
    CONN-004: stage 2 has three jobs, like capture.yml: route (reads the request, no secret, no environment), pull
    (a legacy request: the tenant-write secrets in one step) and pull-broker (a request naming a connection:
    tenant-read, id-token: write and contents: read only, no secret)."""
    swap = lambda t: re.sub(r'(?m)^#.*\n', '', t)
    t1 = swap(t1)
    assert t1 == swap(capture1).replace('capture/requests/', 'assessment/pull_requests/') \
        .replace('capture-request', 'assessment-pull-request')
    nc = re.sub(r'(?m)#.*$', '', t2)
    assert "group: assessment-pull-${{ github.event.workflow_run.head_branch }}\n" in t2 and 'cancel-in-progress: false\n' in t2
    assert re.findall(r'^permissions:\n((?:  .*\n)+)', t2, re.M) == ['  contents: read\n  actions: read      # to download the request handed over by stage 1\n']
    assert list(jobs(t2)) == ['route', 'pull', 'pull-broker']
    route, pull, brk = (jobs(t2)[k] for k in ('route', 'pull', 'pull-broker'))
    # the only write permission in the file is the broker job's id-token; the credential job has no permissions block
    assert re.findall(r':\s*write\b', nc) == [': write'] and 'id-token: write' in re.sub(r'(?m)#.*$', '', brk)
    assert not re.search(r'^    permissions:', pull, re.M)
    assert re.findall(r'^    permissions:\n((?:      .*\n)+)', route, re.M) == ['      contents: read\n      actions: read    # to download the request handed over by stage 1\n']
    assert re.findall(r'^    permissions:\n((?:      .*\n)+)', brk, re.M) == ['      id-token: write\n      contents: read\n']
    # no secret, env or environment variable at job level: a job-level env would reach every step, the pip install included
    for jt in (route, pull, brk):
        header = jt.split('    steps:\n', 1)[0]
        assert 'secrets.' not in header and not re.search(r'^    env:', header, re.M)
    assert 'secrets.' not in t2.split('\njobs:\n', 1)[0] and not re.search(r'^env:', t2, re.M)
    assert not re.search(r'\bsecrets\b', re.sub(r'(?m)(^|\s)#.*$', '', route)) and 'environment:' not in route and 'id-token' not in route
    assert "needs.route.outputs.mode == 'legacy'" in pull and re.search(r'^    environment: tenant-write\s*$', pull, re.M)
    assert "needs.route.outputs.mode == 'broker'" in brk and re.search(r'^    environment: tenant-read(\s|$)', brk, re.M)
    assert not re.search(r'\bsecrets\b', re.sub(r'(?m)(^|\s)#.*$', '', brk)) and 'WORKDAY_' not in brk and 'MIGRATE_SETTINGS' not in brk
    steps = re.split(r'^      - ', pull.split('    steps:\n', 1)[1], flags=re.M)[1:]
    holding = [s for s in steps if 'secrets.' in s]
    assert len(holding) == 2 and 'mask_settings.py' in holding[0]
    pulled = holding[1]
    assert re.findall(r'secrets\.([A-Z_]+)', pulled) == ['MIGRATE_SETTINGS', 'WORKDAY_MIGRATE_CLIENT_SECRET', 'WORKDAY_REFRESH_TOKEN']
    assert 'run: python3 assessment/connector/demo_pull.py "$REQ" "$RUNNER_TEMP/assessment-pull"\n' in pulled
    assert "if: steps.req.outputs.file != '' && steps.req.outputs.mode == 'legacy'" in pulled and 'always()' not in pulled
    # nothing else runs tenant code or carries a credential forward, and nothing but the sealed file is uploaded
    runs = lambda jt: re.findall(r'^\s+run: (.*)$', jt, re.M)
    assert runs(route) == ['python3 .github/scripts/handoff.py assessment-pull handoff >> "$GITHUB_OUTPUT"',
                           'echo "request=$(base64 -w0 handoff/request.json)" >> "$GITHUB_OUTPUT"']
    assert runs(pull) == ['python3 .github/scripts/mask_settings.py',
                          'python3 .github/scripts/handoff.py assessment-pull handoff >> "$GITHUB_OUTPUT"',
                          'pip install --require-hashes -r requirements.lock',
                          'python3 assessment/connector/demo_pull.py "$REQ" "$RUNNER_TEMP/assessment-pull"',
                          'mkdir -p sealed && test -d "$RUNNER_TEMP/assessment-pull" && timeline/seal.sh "$RUNNER_TEMP/assessment-pull" sealed/assessment-pull.cms']
    assert runs(brk) == ['|', 'pip install --require-hashes -r requirements.lock',
                         'python3 assessment/connector/demo_pull.py "$REQ" "$RUNNER_TEMP/assessment-pull"',
                         'mkdir -p sealed && test -d "$RUNNER_TEMP/assessment-pull" && timeline/seal.sh "$RUNNER_TEMP/assessment-pull" sealed/assessment-pull.cms']
    assert ("          mkdir -p handoff && printf '%s' \"$NAME\" > handoff/name.txt && printf '%s' \"$REQUEST\" | base64 -d > handoff/request.json\n"
            '          python3 .github/scripts/handoff.py assessment-pull handoff >> "$GITHUB_OUTPUT"\n') in brk
    for st in re.split(r'^      - ', brk.split('    steps:\n', 1)[1], flags=re.M)[1:]:
        body = st.split('run:', 1)[1] if 'run:' in st else ''
        assert '${{' not in body, st   # values reach the broker job's scripts as env only
    assert not re.search(r'GITHUB_ENV|GITHUB_PATH|WDPULL_|connector\.py', re.sub(r'(?m)^\s*#.*\n', '', t2))
    assert len(re.findall(r'run: \|', t2)) == 1
    for jt, n in ((route, 0), (pull, 1), (brk, 1)):
        upload = [s for s in re.split(r'^      - ', jt.split('    steps:\n', 1)[1], flags=re.M)[1:] if 'upload-artifact@' in s]
        assert len(upload) == n and all('path: sealed/assessment-pull.cms\n' in u and 'retention-days: 7\n' in u for u in upload)
    for u in re.findall(r'uses: (\S+)', t1 + t2):
        assert re.fullmatch(r'actions/[a-z-]+@[0-9a-f]{40}', u), u


def test_the_assessment_pull_pair_is_exactly_the_reviewed_shape():
    _check_assessment_pull_pair(text('assessment-pull-request.yml'), text('assessment-pull.yml'), text('capture-request.yml'))


@pytest.mark.parametrize('why,stage,old,new', [
    ('job-level env holding a secret', 2, "    environment: tenant-write\n",
     "    environment: tenant-write\n    env:\n      WORKDAY_REFRESH_TOKEN: ${{ secrets.WORKDAY_REFRESH_TOKEN }}\n"),
    ('job-level env without a secret', 2, "    environment: tenant-write\n", "    environment: tenant-write\n    env:\n      X: y\n"),
    ('workflow-level env', 2, "\nconcurrency:\n", "\nenv:\n  X: y\nconcurrency:\n"),
    ('job-level permissions', 2, "    environment: tenant-write\n", "    environment: tenant-write\n    permissions:\n      contents: write\n"),
    ('job-level read permissions', 2, "    environment: tenant-write\n", "    environment: tenant-write\n    permissions:\n      contents: read\n"),
    ('wider top-level permissions', 2, "permissions:\n  contents: read\n", "permissions:\n  contents: write\n"),
    ('a shared concurrency group', 2, "group: assessment-pull-${{ github.event.workflow_run.head_branch }}", "group: assessment-pull"),
    ('cancelling a running pull', 2, "cancel-in-progress: false", "cancel-in-progress: true"),
    ('a second step holding a secret', 2, "        if: steps.req.outputs.file != ''\n        run: pip install --require-hashes -r requirements.lock\n",
     "        if: steps.req.outputs.file != ''\n        env:\n          T: ${{ secrets.WORKDAY_REFRESH_TOKEN }}\n        run: pip install --require-hashes -r requirements.lock\n"),
    ('an unsealed upload', 2, "if: always() && steps.req.outputs.file != ''\n        with:\n          name: assessment-pull-${{ github.run_id }}\n          path: sealed/assessment-pull.cms",
     "if: always() && steps.req.outputs.file != ''\n        with:\n          name: assessment-pull-${{ github.run_id }}\n          path: ${{ runner.temp }}/assessment-pull"),
    ('an unsealed broker upload', 2, "if: always() && steps.req.outputs.mode == 'broker'\n        with:\n          name: assessment-pull-${{ github.run_id }}\n          path: sealed/assessment-pull.cms",
     "if: always() && steps.req.outputs.mode == 'broker'\n        with:\n          name: assessment-pull-${{ github.run_id }}\n          path: ${{ runner.temp }}/assessment-pull"),
    ('a secret in the broker job', 2, "        env:\n          REQ: ${{ steps.req.outputs.file }}\n        run: python3 assessment/connector/demo_pull.py \"$REQ\" \"$RUNNER_TEMP/assessment-pull\"\n      - name: Seal\n        if: always() && steps.req.outputs.mode == 'broker'",
     "        env:\n          REQ: ${{ steps.req.outputs.file }}\n          WORKDAY_REFRESH_TOKEN: ${{ secrets.WORKDAY_REFRESH_TOKEN }}\n        run: python3 assessment/connector/demo_pull.py \"$REQ\" \"$RUNNER_TEMP/assessment-pull\"\n      - name: Seal\n        if: always() && steps.req.outputs.mode == 'broker'"),
    ('the broker job in tenant-write', 2, "    environment: tenant-read", "    environment: tenant-write"),
    ('the broker job with more permissions', 2, "      id-token: write\n      contents: read\n", "      id-token: write\n      contents: read\n      actions: read\n"),
    ('the legacy job running a broker request', 2, "      needs.route.outputs.mode == 'legacy'", "      needs.route.outputs.mode != ''"),
    ('the route job with an environment', 2, "    timeout-minutes: 10\n", "    timeout-minutes: 10\n    environment: tenant-write\n"),
    ('a secret in stage 1', 1, "          BRANCH: ${{ github.ref_name }}\n",
     "          BRANCH: ${{ github.ref_name }}\n          T: ${{ secrets.WORKDAY_REFRESH_TOKEN }}\n"),
])
def test_a_looser_assessment_pull_pair_fails_the_lint(why, stage, old, new):
    """Mutated copies of the two workflows: each loosening must fail the pair check."""
    t1, t2, cap = text('assessment-pull-request.yml'), text('assessment-pull.yml'), text('capture-request.yml')
    assert (t2 if stage == 2 else t1).count(old) == 1, why
    if stage == 2:
        t2 = t2.replace(old, new)
    else:
        t1 = t1.replace(old, new)
    with pytest.raises(AssertionError):
        _check_assessment_pull_pair(t1, t2, cap)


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


# SEC-032/SEC-034 dispatch (2026-12-02): pushes from cloud sessions sometimes start no workflow, so stage 1 of the
# tenant-build and capture pairs may also be dispatched by hand, naming a request the branch adds.
DISPATCHED = [('tenant-build-request.yml', 'tenant-build.yml', 'tenantbuild/requests'), ('capture-request.yml', 'capture.yml', 'capture/requests'),
              ('assessment-pull-request.yml', 'assessment-pull.yml', 'assessment/pull_requests')]


@pytest.mark.parametrize('stage1,stage2,kind', DISPATCHED)
def test_a_dispatched_stage_one_stays_secret_free_and_never_interpolates_the_input(stage1, stage2, kind):
    t1, t2 = text(stage1), text(stage2)
    assert 'workflow_dispatch:' in triggers(t1) and re.search(r'^permissions:\n  contents: read\s*$', t1, re.M)
    assert 'secrets.' not in t1 and 'environment:' not in t1
    for line in t1.splitlines():   # the input reaches the script only as an env var
        if 'inputs' in line and '${{' in line:
            assert re.fullmatch(r'\s+REQUEST: \$\{\{ inputs\.request \}\}', line), line
    for block in run_blocks(t1):   # no expression at all inside a run: block (github.event.inputs[...], toJSON(...))
        assert '${{' not in block, block
    assert f'pick_request.py {kind}' in t1
    assert '-${{ github.run_attempt }}' in t1 and '-${{ github.event.workflow_run.run_attempt }}' in t2
    cond = t2.split('    if: >-', 1)[1].split('    runs-on:', 1)[0]
    assert re.findall(r"workflow_run\.event == '([a-z_]+)'", cond) == ['push', 'workflow_dispatch']


def run_blocks(t):
    """The text of every run: step (one line or a | block) in a workflow."""
    out, lines = [], t.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r'^(\s*)(?:- )?run:\s*(.*)$', line)
        if not m:
            continue
        if m.group(2).strip() not in ('|', '>', '|-', '>-'):
            out.append(m.group(2)); continue
        ind, body = len(m.group(1)), []
        for nxt in lines[i + 1:]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= ind:
                break
            body.append(nxt)
        out.append('\n'.join(body))
    return out


def test_run_blocks_finds_expressions_in_one_line_and_block_runs():
    t = "steps:\n  - run: echo ${{ github.event.inputs['request'] }}\n  - run: |\n      a\n      echo ${{ toJSON(github.event) }}\n  - name: x\n"
    assert sum('${{' in b for b in run_blocks(t)) == 2


def _pick():
    spec = importlib.util.spec_from_file_location('pick_request', ROOT / '.github' / 'scripts' / 'pick_request.py')
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


@pytest.fixture
def branch_repo(tmp_path):
    import subprocess
    g = lambda *a, cwd: subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@x', *a], cwd=cwd, check=True,
                                       capture_output=True)
    origin = tmp_path / 'origin'; origin.mkdir()
    g('init', '-q', '-b', 'main', cwd=origin)
    (origin / 'tenantbuild' / 'requests').mkdir(parents=True)
    (origin / 'tenantbuild' / 'requests' / '0001-old.json').write_text('{}')
    g('add', '-A', cwd=origin); g('commit', '-qm', 'main', cwd=origin)
    work = tmp_path / 'work'
    g('clone', '-q', str(origin), str(work), cwd=tmp_path)
    g('checkout', '-qb', 'feature', cwd=work)
    (work / 'tenantbuild' / 'requests' / '0002-new.json').write_text('{}')
    (work / 'tenantbuild' / 'requests' / '0001-old.json').write_text('{"changed": 1}')
    (origin / 'tenantbuild' / 'requests' / '0003-big.json').write_text('{"a": "' + 'x' * 400 + '"}')
    g('add', '-A', cwd=origin); g('commit', '-qm', 'main 2', cwd=origin)
    g('fetch', '-q', cwd=work)
    g('merge', '-q', '--no-edit', 'origin/main', cwd=work)
    g('mv', 'tenantbuild/requests/0003-big.json', 'tenantbuild/requests/0009-renamed.json', cwd=work)   # a rename of main's request
    g('add', '-A', cwd=work); g('commit', '-qm', 'branch', cwd=work)
    (origin / 'tenantbuild' / 'requests' / '0002-new.json').write_text('{}')   # the branch's request lands on main (squash merge)
    g('add', '-A', cwd=origin); g('commit', '-qm', 'squash', cwd=origin)
    return work


def test_dispatch_picks_only_a_request_the_branch_adds(branch_repo):
    m = _pick()
    with pytest.raises(m.Refused, match='renamed'):
        m.pick('tenantbuild/requests', 'feature', 'tenantbuild/requests/0009-renamed.json', cwd=branch_repo)
    with pytest.raises(m.Refused, match='already on main'):   # after the squash merge lands on main
        import subprocess; subprocess.run(['git', 'fetch', '-q'], cwd=branch_repo, check=True)
        m.pick('tenantbuild/requests', 'feature', 'tenantbuild/requests/0002-new.json', cwd=branch_repo)
    subprocess.run(['git', 'update-ref', 'refs/remotes/origin/main', 'origin/main~1'], cwd=branch_repo, check=True)
    assert m.pick('tenantbuild/requests', 'feature', 'tenantbuild/requests/0002-new.json', cwd=branch_repo) == 'tenantbuild/requests/0002-new.json'
    refused = ['tenantbuild/requests/0001-old.json',                                   # modified, not added
               'tenantbuild/requests/0009-missing.json',                               # not on the branch
               'tenantbuild/requests/../requests/0002-new.json', '/tenantbuild/requests/0002-new.json',
               'capture/requests/0002-new.json', 'tenantbuild/requests/0002-new.json\n',
               'tenantbuild/requests/0002-new.json tenantbuild/requests/0001-old.json',   # two files
               '$(id).json', '']
    for r in refused:
        with pytest.raises(m.Refused):
            m.pick('tenantbuild/requests', 'feature', r, cwd=branch_repo)
    with pytest.raises(m.Refused):
        m.pick('migrate/requests', 'feature', 'migrate/requests/0002-new.json', cwd=branch_repo)


def test_a_dispatch_on_main_finds_nothing(branch_repo):
    assert _pick().pick('tenantbuild/requests', 'main', 'tenantbuild/requests/0002-new.json', cwd=branch_repo) == ''


def test_tenant_build_ledger_post_is_main_only_and_reads_its_own_run():
    """TB-014: the credential job may mint an OIDC token (id-token: write) for the write ledger, and nothing wider.
    The post reads the ledger this job's Run step wrote (../out), never the handoff: stage 1 runs a branch's code, so a
    file it hands over could be a forged ledger. A fork's workflow_run never reaches the job (head_repository guard)."""
    t = text('tenant-build.yml')
    code = re.sub(r'(?m)^\s*#.*\n', '', t)
    perms = re.findall(r'^    permissions:\n((?:      .*\n)+)', t, re.M)
    assert len(perms) == 1
    granted = {m.group(1): m.group(2) for m in re.finditer(r'^      ([a-z-]+): (\w+)', perms[0], re.M)}
    assert granted == {'contents': 'read', 'actions': 'read', 'id-token': 'write'}
    assert re.findall(r':\s*write\b', re.sub(r'(?m)#.*$', '', t)) == [': write']
    steps = re.split(r'^      - ', code.split('    steps:\n', 1)[1], flags=re.M)[1:]
    post = [s for s in steps if 'tb.ledger_post' in s]
    assert len(post) == 1
    p = post[0]
    assert 'run: python3 -m tb.ledger_post "../$REQ" ../out\n' in p and 'continue-on-error: true' in p
    assert 'secrets.' not in p and 'handoff' not in p.replace('steps.req.outputs.file', '')
    names = [re.match(r'name: (.*)', s).group(1) if s.startswith('name:') else s.split('\n', 1)[0] for s in steps]
    run_at = next(i for i, s in enumerate(steps) if 'python3 -m tb "../$REQ" ../out' in s)
    assert steps.index(p) > run_at and steps[-1] is p, names   # after the apply, and after the sealed upload
    assert 'head_repository.full_name == github.repository' in t.split('    if: >-', 1)[1].split('    runs-on:', 1)[0]
    # the poster prints status and counts only, and never takes a ledger from anywhere but the out dir it is given
    src = (ROOT / 'tenantbuild' / 'tb' / 'ledger_post.py').read_text()
    assert 'handoff' not in src.split('"""', 2)[2] and 'ledger.jsonl' in src
