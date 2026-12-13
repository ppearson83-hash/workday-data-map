"""CONN-002 step 2: jobs that read the tenant through the read broker (connections/broker.mjs) hold no Workday secret.

Security thread notes on step 2 (2026-12-05), each held here:
1. The client never prints rows, arguments or Workday error text: status codes and fixed codes only.
2. The OIDC token is requested per call or reused for under 5 minutes, in memory only (never disk or GITHUB_ENV).
3. A tenant-read job has id-token: write and contents: read only, and no secret.
4. Capture output stays sealed; broker replies are never uploaded plainly (tests/test_timeline.py checks the uploads).
5. 401/403 stops the job without a retry; only 502/503 are retried, with backoff and a cap.
Rollout: a request that names a connection never runs the tenant-write job or the legacy secrets client, and a
refused broker call fails the job closed.
"""
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WF = ROOT / '.github' / 'workflows'
sys.path.insert(0, str(ROOT))
from tenant_access import broker as B  # noqa: E402

spec = importlib.util.spec_from_file_location('bulk', ROOT / 'capture' / 'bulk.py')
bulk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bulk)

CONN, PIN = 'c_0123456789ab', 'tp_' + 'A' * 22
LEGACY_ENV = {'MIGRATE_SETTINGS': json.dumps({'WORKDAY_TENANT_URL': 'https://h.example/t1', 'WORKDAY_SERVICES_HOST': 'h.example',
                                              'WORKDAY_CLIENT_ID': 'fake-id'}),
              'WORKDAY_MIGRATE_CLIENT_SECRET': 'fake-secret', 'WORKDAY_REFRESH_TOKEN': 'fake-refresh'}


# Any reference to the secrets context: secrets.X, secrets['X'] and toJSON(secrets) alike. Comments are dropped first.
_SECRETS = re.compile(r'\bsecrets\b')


def has_secret(text):
    return bool(_SECRETS.search(re.sub(r'(?m)(^|\s)#.*$', '', text)))


def wf(name):
    return yaml.safe_load((WF / name).read_text())


# ---- the workflows ----

def test_the_capture_broker_job_holds_no_secret_and_only_an_oidc_token():
    text = (WF / 'capture.yml').read_text()
    jobs = wf('capture.yml')['jobs']
    j = jobs['capture-broker']
    assert j['environment'] == 'tenant-read'
    assert j['permissions'] == {'id-token': 'write', 'contents': 'read'}
    body = text.split('\n  capture-broker:\n', 1)[1]
    assert not has_secret(body) and 'WORKDAY_' not in body and 'MIGRATE_SETTINGS' not in body
    assert "needs.route.outputs.mode == 'broker'" in j['if']
    # The tenant-write job runs only a legacy request; the route job holds nothing.
    assert "needs.route.outputs.mode == 'legacy'" in jobs['capture']['if'] and jobs['capture']['environment'] == 'tenant-write'
    route = text.split('\n  route:\n', 1)[1].split('\n  capture:\n', 1)[0]
    assert not has_secret(route) and 'environment:' not in route and 'id-token' not in route
    # No expression inside a run: block of the broker job (the request arrives as env only).
    for step in j['steps']:
        assert '${{' not in step.get('run', ''), step


def test_every_tenant_read_job_anywhere_has_no_secret_and_only_id_token_and_contents():
    allowed = re.findall(r"'([a-z0-9-]+\.yml)'", re.search(r'BROKER_WORKFLOWS = [^;]+;', (ROOT / 'connections' / 'eligibility.mjs').read_text()).group(0))
    assert 'capture.yml' in allowed
    seen = set()
    for f in sorted(WF.glob('*.yml')):
        for name, j in (yaml.safe_load(f.read_text()).get('jobs') or {}).items():
            env = j.get('environment')
            env = env.get('name') if isinstance(env, dict) else env
            if env != 'tenant-read':
                continue
            seen.add(f.name)
            assert j.get('permissions') == {'id-token': 'write', 'contents': 'read'}, (f.name, name)
            assert not has_secret(json.dumps(j)), (f.name, name)
            assert f.name in allowed, f'{f.name} is not on the broker allow-list'
    # every workflow that runs a tenant-read job today: dropping one's environment is caught here too
    assert {'capture.yml', 'tenant-daily.yml', 'assessment-pull.yml'} <= seen, seen


# ---- the request handoff ----

def handoff(tmp_path, req, name='0099-broker.json'):
    d = tmp_path / 'handoff'
    d.mkdir()
    (d / 'name.txt').write_text(name)
    (d / 'request.json').write_text(json.dumps(req))
    return subprocess.run([sys.executable, str(ROOT / '.github' / 'scripts' / 'handoff.py'), 'capture', str(d)], capture_output=True, text=True)


def test_the_handoff_names_the_job_and_a_broker_request_needs_connection_and_pin(tmp_path):
    items = [{'name': 'w', 'query': 'SELECT workdayID FROM allWorkers'}]
    r = handoff(tmp_path, {'connection': CONN, 'pin': PIN, 'items': items})
    assert r.returncode == 0 and 'mode=broker' in r.stdout and r.stdout.splitlines()[-1] == 'name=0099-broker.json'
    assert 'cat handoff/name.txt' not in (WF / 'capture.yml').read_text(), 'the route job outputs the checked name, never the raw file'
    for bad in ({'connection': CONN, 'items': items}, {'pin': PIN, 'items': items}, {'connection': 'c_x', 'pin': PIN, 'items': items},
                {'connection': CONN, 'pin': 'demo_t1', 'items': items}):
        sub = tmp_path / str(abs(hash(json.dumps(bad))))
        sub.mkdir()
        assert handoff(sub, bad).returncode == 1, bad
    sub = tmp_path / 'legacy'
    sub.mkdir()
    assert 'mode=legacy' in handoff(sub, {'items': items}).stdout


# ---- capture/bulk.py ----

class FakeBroker:
    def __init__(self, replies=None, stop=False):
        self.sent, self.replies, self.stop, self.bytes = [], replies or {}, stop, 0

    def read_json(self, tool, args):
        self.sent.append((tool, args))
        if self.stop:
            raise B.BrokerStop('broker refused: HTTP 403 not_eligible')
        if tool == 'wql_data':
            return {'total': 3, 'data': [{'workdayID': f'p{i}'} for i in range(args['offset'], min(3, args['offset'] + args['limit']))]}
        if tool == 'report_data':
            return {'Report_Entry': [{'a': 1}]}
        return {'data': []}


def test_a_request_naming_a_connection_never_runs_the_tenant_write_path(tmp_path, monkeypatch, capsys):
    for k, v in LEGACY_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(bulk, 'settings', lambda: pytest.fail('the legacy settings were read'))
    monkeypatch.setattr(bulk.Client, 'auth', lambda self: pytest.fail('the legacy client signed in'))
    monkeypatch.setattr(bulk.urllib.request, 'urlopen', lambda *a, **k: pytest.fail('a direct Workday call'))
    fake = FakeBroker()
    monkeypatch.setattr(bulk, 'Broker', lambda base, conn, pin, env=None: fake)
    req = {'connection': CONN, 'pin': PIN, 'items': [{'name': 'w', 'query': 'SELECT workdayID FROM allWorkers'},
                                                     {'name': 'r', 'report': '{{tenant:report_owner}}/TB_Org'}]}
    bulk.run(req, str(tmp_path / 'out'))
    m = json.loads((tmp_path / 'out' / 'manifest.json').read_text())
    assert [i['status'] for i in m['items']] == ['ok', 'ok'] and m['read_only'].startswith('broker')
    assert fake.sent[0] == ('wql_data', {'query': 'SELECT workdayID FROM allWorkers', 'limit': 2000, 'offset': 0})
    assert fake.sent[-1] == ('report_data', {'owner': '{{tenant:report_owner}}', 'report': 'TB_Org'})
    out = capsys.readouterr().out
    assert 'p0' not in out and 'SELECT' not in out and 'TB_Org' not in out  # names and statuses only
    # A broker request with a literal owner is refused before it is sent.
    with pytest.raises(RuntimeError):
        bulk.BrokerClient(fake).report('someone/TB_Org', {})


def test_a_refused_broker_stops_the_job_and_never_falls_back(tmp_path, monkeypatch):
    for k, v in LEGACY_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(bulk, 'settings', lambda: pytest.fail('fell back to the legacy settings'))
    fake = FakeBroker(stop=True)
    monkeypatch.setattr(bulk, 'Broker', lambda base, conn, pin, env=None: fake)
    with pytest.raises(B.BrokerStop):
        bulk.run({'connection': CONN, 'pin': PIN, 'items': [{'name': 'a', 'query': 'SELECT x FROM y'}, {'name': 'b', 'query': 'SELECT x FROM y'}]},
                 str(tmp_path / 'out'))
    assert len(fake.sent) == 1, 'no further item after the refusal'
    with pytest.raises(SystemExit):
        bulk.client_for({'connection': CONN, 'items': []})  # a connection without its pin


def test_the_legacy_path_never_uses_the_broker(monkeypatch):
    for k, v in LEGACY_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(bulk, 'Broker', lambda *a, **k: pytest.fail('a legacy request used the broker'))
    assert type(bulk.client_for({'items': []})) is bulk.Client


# ---- tenant_access/broker.py ----

class Opener:
    """Answers the OIDC request and then broker calls from a list of (status, body)."""

    def __init__(self, answers):
        self.answers, self.oidc, self.calls = list(answers), 0, 0

    def __call__(self, req, timeout=None):
        if 'audience=' in req.full_url:
            self.oidc += 1
            assert req.full_url.endswith('audience=workday-data-map-broker')
            return io.BytesIO(json.dumps({'value': f'oidc-{self.oidc}'}).encode())
        self.calls += 1
        assert req.get_method() == 'POST' and req.full_url == 'https://broker.test/broker/v1/read'
        status, body = self.answers.pop(0)
        if status == 200:
            return io.BytesIO(body.encode())
        raise urllib.error.HTTPError(req.full_url, status, 'x', {}, io.BytesIO(body.encode()))


def client(answers, clock=None):
    env = {'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://gh.test/token?x=1', 'ACTIONS_ID_TOKEN_REQUEST_TOKEN': 'fake-req'}
    sleeps = []
    op = Opener(answers)
    t = {'now': 0.0}
    b = B.Broker('https://broker.test', CONN, PIN, env=env, opener=op, sleep=sleeps.append, clock=clock or (lambda: t['now']))
    return b, op, sleeps, env, t


def test_401_and_403_stop_at_once_without_a_retry():
    for status in (401, 403):
        b, op, sleeps, _, _ = client([(status, '{"error":"not_eligible"}')] * 3)
        with pytest.raises(B.BrokerStop) as e:
            b.read('wql_data', {'query': 'SELECT a FROM b', 'limit': 1})
        assert op.calls == 1 and sleeps == [] and str(e.value) == f'broker refused: HTTP {status} not_eligible'


def test_only_502_and_503_retry_with_capped_backoff():
    b, op, sleeps, _, _ = client([(503, '{"error":"not_configured"}'), (502, '{"error":"workday_unreachable"}'), (200, '{"data":[]}')])
    assert b.read('wql_data', {}) == '{"data":[]}' and op.calls == 3 and sleeps == [2, 4]
    b, op, sleeps, _, _ = client([(502, '{"error":"workday_unreachable"}')] * B.TRIES)
    with pytest.raises(B.BrokerError):
        b.read('wql_data', {})
    assert op.calls == B.TRIES and all(s <= B.BACKOFF_MAX_S for s in sleeps)
    for status, body in ((502, '{"error":"workday_error","workday_status":400}'), (502, '{"error":"too_large"}'), (400, '{"error":"rule"}'),
                         (429, '{"error":"rate_limited"}'), (500, 'oops')):
        b, op, sleeps, _, _ = client([(status, body)] * 3)
        with pytest.raises(B.BrokerError):
            b.read('wql_data', {})
        assert op.calls == 1, (status, body)


def test_errors_carry_codes_only_never_workday_or_row_text(capsys):
    b, _, _, _, _ = client([(400, json.dumps({'error': 'Invalid tenant demo_t1: row p1', 'detail': 'secret'}))])
    with pytest.raises(B.BrokerError) as e:
        b.read('wql_data', {'query': 'SELECT secretField FROM x'})
    assert str(e.value) == 'broker HTTP 400 unknown'
    b, _, _, _, _ = client([(200, '{"data":[{"workdayID":"p1"}]}')])
    b.read('wql_data', {'query': 'SELECT secretField FROM x'})
    out = capsys.readouterr()
    assert out.out == '' and out.err == ''


def test_the_oidc_token_is_reused_under_five_minutes_and_kept_in_memory_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    b, op, _, env, t = client([(200, '{}')] * 4)
    before = dict(env)
    b.read('wql_meta', {})
    t['now'] = B.OIDC_REUSE_S - 1
    b.read('wql_meta', {})
    assert op.oidc == 1
    t['now'] = B.OIDC_REUSE_S + 1
    b.read('wql_meta', {})
    assert op.oidc == 2 and B.OIDC_REUSE_S < 300
    assert env == before and list(tmp_path.iterdir()) == []
    src = (ROOT / 'tenant_access' / 'broker.py').read_text()
    assert 'GITHUB_ENV' not in src.replace('GITHUB_ENV or GITHUB_OUTPUT', '') and 'open(' not in src.replace('self.open(', '').replace('opener', '')
    assert not re.search(r'\bprint\(', src)


def test_without_an_oidc_token_the_job_stops():
    b = B.Broker('https://broker.test', CONN, PIN, env={})
    with pytest.raises(B.BrokerStop):
        b.read('wql_data', {})


# ---- CONN-002 step 3: tenant-daily ----

spec_tl = importlib.util.spec_from_file_location('tl', ROOT / 'timeline' / 'tl.py')
tl = importlib.util.module_from_spec(spec_tl)
spec_tl.loader.exec_module(tl)


def test_tenant_daily_runs_exactly_one_job_and_the_broker_one_holds_no_secret():
    text = (WF / 'tenant-daily.yml').read_text()
    jobs = wf('tenant-daily.yml')['jobs']
    legacy, brk = jobs['snapshot'], jobs['snapshot-broker']
    # whole conditions, not substrings: an added `|| ...` could let both jobs run
    main = "github.repository == 'ppearson83-hash/workday-data-map' && github.ref == 'refs/heads/main'"
    assert legacy['if'] == main + " && vars.BROKER_READ_CONNECTION == ''" and legacy['environment'] == 'tenant-write'
    assert brk['if'] == main + " && vars.BROKER_READ_CONNECTION != ''"
    assert brk['environment'] == 'tenant-read' and brk['permissions'] == {'id-token': 'write', 'contents': 'read'}
    body = text.split('\n  snapshot-broker:\n', 1)[1]
    assert not has_secret(body) and 'WORKDAY_' not in body and 'MIGRATE_SETTINGS' not in body
    for step in brk['steps']:
        assert '${{' not in step.get('run', ''), step   # values arrive as env only
    runs = '\n'.join(s.get('run', '') for s in brk['steps'])
    assert '--connection "$CONNECTION" --pin "$PIN"' in runs and '--oidc' in runs
    # TH-031: the broker job reads the same window as the legacy job, hourly or daily, and pushes history daily only
    assert '--frequency "$FREQUENCY"' in runs
    for job in (legacy, brk):
        atlas = [st for st in job['steps'] if st.get('name') == 'Tenant Atlas history']
        assert len(atlas) == 1 and "env.FREQUENCY == 'daily'" in atlas[0]['if'], job
    assert runs.count('capture/bulk.py') == 2 and runs.count('> /dev/null') == 2   # rows never reach the public log


def test_the_daily_request_carries_the_connection_and_pin_into_both_passes(tmp_path):
    import datetime as dt
    tmpl = {'window_hours': 26, 'items': [{'name': 'a', 'query': 'SELECT x FROM y'},
                                         {'name': 'acc', 'per_account': True, 'query': 'SELECT x FROM z WHERE a = {account_id}'}]}
    req = tl.prepare(tmpl, dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc), broker=tl.broker_fields(CONN, PIN))
    assert req['connection'] == CONN and req['pin'] == PIN
    assert type(bulk.client_for(req, env={})) is bulk.BrokerClient
    assert 'connection' not in tl.prepare(tmpl, dt.datetime(2026, 12, 13, tzinfo=dt.timezone.utc), broker=tl.broker_fields(None, None))
    for bad in ((CONN, None), (None, PIN), ('c_x', PIN), (CONN, 'demo_t1')):
        with pytest.raises(SystemExit):
            tl.broker_fields(*bad)
    # The per-account pass keeps the same route: a broker first pass never becomes a legacy second pass.
    import gzip
    raw = tmp_path / 'raw'
    raw.mkdir()
    with gzip.open(raw / 'sign_ons.jsonl.gz', 'wt') as f:
        f.write(json.dumps({'systemAccount1': {'id': 'a' * 32}}) + '\n')
    (raw / 'manifest.json').write_text(json.dumps({'items': [{'name': 'sign_ons', 'status': 'ok', 'parts': [{'file': 'sign_ons.jsonl.gz'}]}]}))
    second = tl.expand(req, raw)
    assert second['connection'] == CONN and second['pin'] == PIN and second['items']
    assert 'connection' not in tl.expand({k: v for k, v in req.items() if k not in ('connection', 'pin')}, raw)


def test_the_atlas_push_from_the_broker_job_uses_an_oidc_token_not_a_key(monkeypatch):
    sent = []

    class R:
        def read(self):
            return b'{"stored": 1}'

    def opener(rq, timeout=None):
        sent.append(rq)
        return R()
    out = tl.atlas_push({'points': []}, 'https://map.test/atlas/ingest', oidc='fake-oidc', opener=opener)
    assert out == {'stored': 1}
    h = dict(sent[0].header_items())
    assert h['Authorization'] == 'Bearer fake-oidc' and 'X-atlas-signature' not in h
    env = {'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://gh.test/t?x=1', 'ACTIONS_ID_TOKEN_REQUEST_TOKEN': 'fake-req'}
    asked = []

    def oidc_opener(rq, timeout=None):
        asked.append(rq.full_url)
        return io.BytesIO(b'{"value": "fake-oidc"}')
    assert tl.oidc_token(tl.ATLAS_AUDIENCE, env=env, opener=oidc_opener) == 'fake-oidc'
    assert asked == ['https://gh.test/t?x=1&audience=workday-data-map-atlas']
    with pytest.raises(SystemExit):
        tl.oidc_token(tl.ATLAS_AUDIENCE, env={})


def test_the_broker_jobs_read_no_tenant_name_source():
    # demo_pull and tl.py turn off log masking in broker mode because the job holds no host or tenant name. Keep it
    # that way: no secret, no repository variable other than the connection and pin, no settings file.
    for wfname, job in (('tenant-daily.yml', 'snapshot-broker'), ('assessment-pull.yml', 'pull-broker'), ('capture.yml', 'capture-broker')):
        j = json.dumps(wf(wfname)['jobs'][job])
        assert not has_secret(j), (wfname, job)
        assert set(re.findall(r'\bvars\.([A-Za-z0-9_]+)', j)) <= {'BROKER_READ_CONNECTION', 'BROKER_READ_PIN'}, (wfname, job)
        for name in ('MIGRATE_SETTINGS', 'WORKDAY_', 'TENANT_NAME', 'HEALTH_TENANT', 'mask_settings'):
            assert name not in j, (wfname, job, name)


def test_has_secret_catches_every_spelling():
    for t in ("x: ${{ secrets.A }}", "x: ${{ secrets['A'] }}", "x: ${{ toJSON(secrets) }}"):
        assert has_secret(t)
    assert not has_secret("x: 1  # no secrets here")
