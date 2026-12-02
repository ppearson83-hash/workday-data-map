"""ASM-004: the read-only tenant connector. The tenant is a recorded payload set made here from made-up rows."""
import copy
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'assessment' / 'connector'))
import connector as cx  # noqa: E402

gate, plan_mod = cx.gatemod, cx.planmod
sys.path.insert(0, str(ROOT / 'security' / 'pull_gate'))
import pull_notice as notice  # noqa: E402
import pull_record as record  # noqa: E402

TODAY = dt.date(2026, 12, 10)
KEY = 'k' * 8 + '3f9a0c1e7b2d4a6f8e1c3b5d7a9f0e2c'
NOW = dt.datetime(2026, 12, 10, 9, 0, tzinfo=dt.timezone.utc)
AS_OF = '2026-12-10T09:00:00Z'
TOKEN = 'mock-wdcli-Tq7wLm2Xk9Pz4Rv8Ns1Bc6Hd'
BASE = json.loads((ROOT / 'security' / 'pull_gate' / 'example' / 'run.json').read_text())
HOST, TENANT = BASE['tenant']['host'], BASE['tenant']['name']
PACKS = ['Org design']


@pytest.fixture(scope='module')
def cfg():
    c = copy.deepcopy(BASE)
    c['packs'] = PACKS
    return notice.issue(c, plan_mod.build_plan(PACKS), '2026-12-01', 'HR Director')


@pytest.fixture(scope='module')
def plan(cfg):
    return plan_mod.build_plan(cfg['packs'])


@pytest.fixture(scope='module')
def reads(cfg, plan):
    """The default read list, filled in the way a customer would: WQL text and report names."""
    r = cx.default_reads(cfg, plan)
    for x in r['reads']:
        if x['source'].startswith('wql:'):
            x['query'], x['fields'] = f"SELECT worker FROM {x['source'][4:]}", ['worker']
        if x['source'].startswith('report:'):
            x['owner'], x['report'] = 'ISU_Assessment_Read', x['source'][7:]
    return r


def granted(plan):
    return copy.deepcopy(plan['domains'])


def cred(token=TOKEN):
    return gate.Credential(HOST, TENANT, access_token=token)


def soap_page(op, page, pages, n=3):
    rows = ''.join(f'<wd:Row><wd:Ref><wd:ID wd:type="WID">{op}-{page}-{i}</wd:ID></wd:Ref><wd:Name>Item {i}</wd:Name></wd:Row>'
                   for i in range(n))
    return (f'<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="urn:com.workday/bsvc"><env:Body>'
            f'<wd:{op}_Response><wd:Response_Results><wd:Total_Results>{pages * n}</wd:Total_Results>'
            f'<wd:Total_Pages>{pages}</wd:Total_Pages><wd:Page>{page}</wd:Page></wd:Response_Results>'
            f'<wd:Response_Data>{rows}</wd:Response_Data></wd:{op}_Response></env:Body></env:Envelope>')


def record_set(folder, reads, pages=2):
    """Write a recorded payload for every page of every op read."""
    folder.mkdir(parents=True, exist_ok=True)
    for r in reads['reads']:
        if r.get('skip'):
            continue
        if r['source'].startswith('wql:'):
            url = cx.wql_url(HOST, TENANT, r['query'], 0)
            rows = [{'worker': {'id': f'w{i}'}} for i in range(6)]
            (folder / (cx.replay_key('GET', url) + '.json')).write_text(json.dumps({'total': 6, 'data': rows}))
            continue
        if r['source'].startswith('report:'):
            url = cx.report_url(HOST, TENANT, r['owner'], r['report'])
            (folder / (cx.replay_key('GET', url) + '.json')).write_text(json.dumps({'Report_Entry': [{'n': i} for i in range(6)]}))
            continue
        for p in range(1, pages + 1):
            url = cx.soap_url(HOST, TENANT, r['service'])
            (folder / (cx.replay_key('POST', url, cx.soap_body(r['operation'], p, as_of=AS_OF)) + '.xml')).write_text(soap_page(r['operation'], p, pages))
    return folder


def run(cfg, reads, transport, work, log, plan):
    return cx.pull(cfg, cred(), granted(plan), reads, transport, work, KEY, log, today=TODAY, now=lambda: NOW)


# 1. Reads only --------------------------------------------------------------------------------------------------

def test_no_write_operation_can_be_called(cfg, plan, tmp_path):
    with pytest.raises(gate.PullRefused):
        cx.HttpTransport()('PUT', f'https://{HOST}/ccx/api/x/v1/{TENANT}/y')
    with pytest.raises(cx.CannotRead):
        cx.soap_name('op:Human_Resources.put_worker')
    with pytest.raises(cx.CannotRead):
        cx.soap_name('op:Agent_System_of_Record.find_asor_agent_definition')
    assert cx.soap_name('op:Human_Resources.get_user-based_security_group_assignments') == \
        ('Human_Resources', 'Get_User-Based_Security_Group_Assignments')
    g = gate.open_pull(cfg, cred(), granted(plan), lambda *a, **k: {}, KEY, scan_paths=[str(tmp_path)], today=TODAY, log=lambda _: None)
    writes = [('POST', cx.soap_url(HOST, TENANT, 'Human_Resources'), cx.soap_body('Put_Worker', 1).replace('Get_', 'Put_')),
              ('PUT', f'https://{HOST}/ccx/api/staffing/v6/{TENANT}/workers/1', None),
              ('PATCH', f'https://{HOST}/ccx/api/staffing/v6/{TENANT}/workers/1', None),
              ('DELETE', f'https://{HOST}/ccx/api/staffing/v6/{TENANT}/workers/1', None),
              ('POST', f'https://{HOST}/ccx/api/staffing/v6/{TENANT}/workers', '{}')]
    for m, u, b in writes:
        with pytest.raises(gate.PullRefused):
            g.read('op:Human_Resources.get_workers', plan['fields'][:1], lambda gg: gg.request(m, u, body=b) or [])
    g.close()
    # the connector builds only GET reads, the token POST and SOAP Get_ bodies
    src = (ROOT / 'assessment' / 'connector' / 'connector.py').read_text()
    assert "gate.request('PUT'" not in src and "'PATCH'" not in src and "'DELETE'" not in src
    assert set(__import__('re').findall(r"gate\.request\('([A-Z]+)'", src)) <= {'GET', 'POST'}


# 2. The fields are the catalogue's data_needed, shown first ------------------------------------------------------

def test_fields_per_read_come_from_data_needed_and_are_previewed(cfg, plan, reads):
    covered = set().union(*[set(r['covers']) for r in reads['reads']])
    assert covered <= set(plan['fields']) | set(plan['tables'])
    # every planned field is either read or listed as having no read source yet
    assert covered | set(cx.unsourced(plan, reads)) == set(plan['fields']) | set(plan['tables'])
    text = cx.preview(cfg, reads)
    for f in set(plan['fields']) | set(plan['tables']):
        assert f in text
    for d in plan['domains']:
        assert d['domain'] in text
    assert 'Get and View' in text


def test_a_read_list_for_another_plan_or_unfinished_is_refused(cfg, plan, reads):
    other = copy.deepcopy(reads)
    other['plan_sha256'] = '0' * 64
    with pytest.raises(gate.PullRefused):
        cx.check_reads(other, plan)
    wql = copy.deepcopy(reads)
    w = next(r for r in wql['reads'] if r['source'].startswith('wql:'))
    w['query'] = None
    with pytest.raises(gate.PullRefused, match='write the WQL query'):
        cx.check_reads(wql, plan)
    w['query'] = f"SELECT worker, legalName, dateOfBirth FROM {w['source'][4:]}"     # selects more than it declares
    with pytest.raises(gate.PullRefused, match='list the WQL fields'):
        cx.check_reads(wql, plan)
    w['query'] = f"SELECT * FROM {w['source'][4:]}"
    with pytest.raises(gate.PullRefused, match='naming each field'):
        cx.check_reads(wql, plan)
    wider = copy.deepcopy(reads)
    r = next(r for r in wider['reads'] if not r.get('skip'))
    r['covers'] = r['covers'][1:]                  # covers edited away from what the preview showed
    with pytest.raises(gate.PullRefused, match='covers must be exactly'):
        cx.check_reads(wider, plan)


# 3. Resumable, with row counts --------------------------------------------------------------------------------

def test_a_pull_from_a_recorded_set_counts_rows_and_signs_a_record(cfg, plan, reads, tmp_path):
    rec = record_set(tmp_path / 'replay', reads)
    t = cx.ReplayTransport(rec)
    signed, prog = run(cfg, reads, t, tmp_path / 'work', tmp_path / 'work.log', plan)
    done = [r for r in reads['reads'] if not r.get('skip')]
    assert signed['status'] == 'complete'
    assert {o['source']: o['rows'] for o in signed['objects']} == {r['source']: 6 for r in done}
    assert all(prog['reads'][r['source']]['rows'] == 6 for r in done)
    assert record.verify(signed, KEY)
    assert (tmp_path / 'work' / 'pull_record.json').exists()


def test_a_stopped_pull_resumes_without_refetching_finished_pages(cfg, plan, reads, tmp_path):
    rec = record_set(tmp_path / 'replay', reads)
    done = [r for r in reads['reads'] if not r.get('skip')]
    assert len(done) >= 2
    calls = {'n': 0}
    ok = cx.ReplayTransport(rec)

    def flaky(method, url, body=None, headers=None):
        calls['n'] += 1
        if calls['n'] == 3:                       # the first read's two pages land, then the token lapses
            raise cx.TokenExpired(cx.ENV_EXPIRED.format(code=401))
        return ok(method, url, body=body, headers=headers)
    with pytest.raises(cx.TokenExpired, match='run the same command again'):
        run(cfg, reads, flaky, tmp_path / 'work', tmp_path / 'work.log', plan)
    failed = list((tmp_path / 'work').glob('pull_record.failed-*.json'))
    assert len(failed) == 1 and json.loads(failed[0].read_text())['status'] == 'failed'
    assert not (tmp_path / 'work' / 'pull_record.json').exists()
    second = cx.ReplayTransport(rec)
    signed, prog = run(cfg, reads, second, tmp_path / 'work', tmp_path / 'work.log', plan)
    assert signed['status'] == 'complete'
    total = sum(2 if r['source'].startswith('op:') else 1 for r in done)
    assert done[0]['source'].startswith('op:')
    assert len(second.requests) == total - 2       # the first read's two pages were not asked for again
    assert all(o['rows'] == 6 for o in signed['objects'])


def test_another_runs_work_folder_is_refused(cfg, plan, reads, tmp_path):
    (tmp_path / 'work').mkdir()
    (tmp_path / 'work' / 'progress.json').write_text(json.dumps({'run_id': 'someone-else', 'reads': {}}))
    with pytest.raises(gate.PullRefused, match='use an empty folder'):
        run(cfg, reads, cx.ReplayTransport(tmp_path), tmp_path / 'work', tmp_path / 'w.log', plan)


def test_the_work_folder_may_not_be_in_the_repository(cfg, plan, reads, tmp_path):
    with pytest.raises(cx.storemod.StoreError):
        run(cfg, reads, cx.ReplayTransport(tmp_path), ROOT / 'tmp-pull', tmp_path / 'w.log', plan)


def test_the_extract_goes_into_the_private_store_frozen(cfg, plan, reads, tmp_path, monkeypatch):
    monkeypatch.setenv('WDMAP_TODAY', TODAY.isoformat())
    rec = record_set(tmp_path / 'replay', reads)
    run(cfg, reads, cx.ReplayTransport(rec), tmp_path / 'work', tmp_path / 'work.log', plan)
    m = cx.put_snapshot(cfg, reads, tmp_path / 'work', tmp_path / 'store')
    assert m['frozen'] and 'pull_record.json' in m['files']
    assert m['expires'] == cfg['store']['delete_by']
    done = [r for r in reads['reads'] if not r.get('skip')]
    assert len([f for f in m['files'] if f.endswith('.jsonl')]) == len(done)
    assert not (tmp_path / 'work').exists()            # the raw pages do not outlive the snapshot


# 4. The token -----------------------------------------------------------------------------------------------------

def test_a_wdcli_token_is_used_and_never_written(cfg, plan, reads, tmp_path):
    fake = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=json.dumps({'access_token': TOKEN}), stderr='')
    tok = cx.wdcli_token(run=fake)
    assert tok == TOKEN
    rec = record_set(tmp_path / 'replay', reads)
    t = cx.ReplayTransport(rec)
    seen = []

    def spy(method, url, body=None, headers=None):
        seen.append((headers or {}).get('Authorization'))
        return t(method, url, body=body, headers=headers)
    signed, _ = cx.pull(cfg, gate.Credential(HOST, TENANT, access_token=tok), granted(plan), reads, spy,
                        tmp_path / 'work', KEY, tmp_path / 'work.log', today=TODAY, now=lambda: NOW)
    assert set(seen) == {f'Bearer {TOKEN}'}
    for p in list((tmp_path / 'work').rglob('*')) + [tmp_path / 'work.log']:
        if p.is_file():
            assert TOKEN not in p.read_text(errors='replace'), p
    assert TOKEN not in json.dumps(signed)
    assert TOKEN not in repr(gate.Credential(HOST, TENANT, access_token=tok))
    tracked = subprocess.run(['git', 'grep', '-l', TOKEN, '--', ':!tests/test_connector.py'], cwd=ROOT, capture_output=True, text=True)
    assert tracked.stdout == ''


def test_wdcli_failures_stop_with_a_clear_message():
    with pytest.raises(gate.PullRefused, match='sign in with wdcli'):
        cx.wdcli_token(run=lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout='', stderr=TOKEN))

    def missing(*a, **k):
        raise FileNotFoundError
    with pytest.raises(gate.PullRefused, match='not installed'):
        cx.wdcli_token(run=missing)
    with pytest.raises(gate.PullRefused, match='did not print a token'):
        cx.wdcli_token(run=lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout='', stderr=''))


def test_an_expired_token_stops_the_run_with_a_clear_message(cfg, plan, reads, tmp_path):
    with pytest.raises(cx.TokenExpired) as e:
        run(cfg, reads, cx.ReplayTransport(tmp_path, expired=True), tmp_path / 'work', tmp_path / 'work.log', plan)
    assert 'expired' in str(e.value) and 'wdcli tenant token' in str(e.value)
    assert [json.loads(p.read_text())['status'] for p in (tmp_path / 'work').glob('pull_record.failed-*.json')] == ['failed']


# 5. Parsing --------------------------------------------------------------------------------------------------------

def test_soap_pages_flatten_and_faults_raise():
    rows, pages = cx.parse_soap(soap_page('Get_Workers', 1, 4, n=2), 'Get_Workers')
    assert pages == 4 and rows == [{'Ref.ID_WID': 'Get_Workers-1-0', 'Name': 'Item 0'}, {'Ref.ID_WID': 'Get_Workers-1-1', 'Name': 'Item 1'}]
    fault = '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><env:Fault><faultstring>Invalid request</faultstring></env:Fault></env:Body></env:Envelope>'
    with pytest.raises(RuntimeError, match='Invalid request'):
        cx.parse_soap(fault, 'Get_Workers')


def test_the_cli_previews_and_writes_the_read_list(cfg, tmp_path):
    p = tmp_path / 'run.json'
    p.write_text(json.dumps(cfg))
    out = subprocess.run([sys.executable, 'assessment/connector/connector.py', 'reads', str(p)], cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0 and json.loads(out.stdout)['reads']
    out = subprocess.run([sys.executable, 'assessment/connector/connector.py', 'preview', str(p)], cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.startswith('# What this pull reads')


# 6. Review fixes: resume safety, the refresh flow, HTTP errors -------------------------------------------------------

def test_an_edited_read_is_fetched_again_and_a_dropped_read_leaves_nothing(cfg, plan, reads, tmp_path, monkeypatch):
    monkeypatch.setenv('WDMAP_TODAY', TODAY.isoformat())
    rec = record_set(tmp_path / 'replay', reads)
    run(cfg, reads, cx.ReplayTransport(rec), tmp_path / 'work', tmp_path / 'work.log', plan)
    edited = copy.deepcopy(reads)
    w = next(r for r in edited['reads'] if r['source'].startswith('wql:'))
    w['query'], w['fields'] = f"SELECT worker, supervisoryOrganization FROM {w['source'][4:]}", ['worker', 'supervisoryOrganization']
    (rec / (cx.replay_key('GET', cx.wql_url(HOST, TENANT, w['query'], 0)) + '.json')).write_text(json.dumps({'total': 2, 'data': [{}, {}]}))
    dropped = next(r for r in edited['reads'] if r['source'].startswith('op:'))
    dropped['skip'] = 'not needed this time'
    t = cx.ReplayTransport(rec)
    signed, prog = run(cfg, edited, t, tmp_path / 'work', tmp_path / 'work.log', plan)
    assert [u for _, u in t.requests] == [cx.wql_url(HOST, TENANT, w['query'], 0)]     # only the edited read went out
    assert prog['reads'][w['source']]['rows'] == 2
    assert not cx._obj_dir(tmp_path / 'work', dropped['source']).exists()
    m = cx.put_snapshot(cfg, edited, tmp_path / 'work', tmp_path / 'store')
    assert not any(cx._obj_dir(tmp_path, dropped['source']).name in f for f in m['files'])


def test_a_leftover_page_is_not_counted(cfg, plan, reads, tmp_path):
    rec = record_set(tmp_path / 'replay', reads)
    run(cfg, reads, cx.ReplayTransport(rec), tmp_path / 'work', tmp_path / 'work.log', plan)
    op = next(r for r in reads['reads'] if r['source'].startswith('op:'))
    (cx._obj_dir(tmp_path / 'work', op['source']) / 'page-00009.json').write_text(json.dumps({'rows': [{}] * 50, 'more': False}))
    signed, prog = run(cfg, reads, cx.ReplayTransport(rec), tmp_path / 'work', tmp_path / 'work.log', plan)
    assert prog['reads'][op['source']]['rows'] == 6
    assert not (cx._obj_dir(tmp_path / 'work', op['source']) / 'page-00009.json').exists()


def test_a_changed_page_count_on_resume_stops_the_read(cfg, plan, reads, tmp_path):
    rec = record_set(tmp_path / 'replay', reads)
    op = next(r for r in reads['reads'] if r['source'].startswith('op:'))
    run(cfg, reads, cx.ReplayTransport(rec), tmp_path / 'work', tmp_path / 'work.log', plan)
    d = cx._obj_dir(tmp_path / 'work', op['source'])
    (d / 'page-00002.json').unlink()
    url = cx.soap_url(HOST, TENANT, op['service'])
    prog = json.loads((tmp_path / 'work' / 'progress.json').read_text())
    (rec / (cx.replay_key('POST', url, cx.soap_body(op['operation'], 2, as_of=prog['as_of'])) + '.xml')).write_text(soap_page(op['operation'], 2, 3))
    with pytest.raises(RuntimeError, match='page count changed'):
        run(cfg, reads, cx.ReplayTransport(rec), tmp_path / 'work', tmp_path / 'work.log', plan)


def test_every_soap_page_carries_the_same_as_of_moment(cfg, plan, reads, tmp_path):
    rec = record_set(tmp_path / 'replay', reads)
    run(cfg, reads, cx.ReplayTransport(rec), tmp_path / 'work', tmp_path / 'work.log', plan)
    as_of = json.loads((tmp_path / 'work' / 'progress.json').read_text())['as_of']
    body = cx.soap_body('Get_Workers', 2, as_of=as_of, response_group={'Include_Personal_Information': False, 'Include_Reference': True})
    assert f'<wd:As_Of_Entry_DateTime>{as_of}</wd:As_Of_Entry_DateTime>' in body
    assert '<wd:Include_Personal_Information>false</wd:Include_Personal_Information>' in body


def test_the_refresh_flow_sends_the_client_credential_and_needs_all_three(cfg, plan, reads, tmp_path):
    import base64
    with pytest.raises(gate.PullRefused, match='WDPULL_CLIENT_ID'):
        cx.Session(gate.Credential(HOST, TENANT, refresh_token='r' * 24), cfg)
    rec = record_set(tmp_path / 'replay', reads)
    t, seen = cx.ReplayTransport(rec), []

    def spy(method, url, body=None, headers=None):
        seen.append((url, (headers or {}).get('Authorization'), body))
        return t(method, url, body=body, headers=headers)
    c = gate.Credential(HOST, TENANT, 'client-1', 'S' * 24, 'R' * 24)
    cx.pull(cfg, c, granted(plan), reads, spy, tmp_path / 'work', KEY, tmp_path / 'work.log', today=TODAY, now=lambda: NOW)
    url, auth, body = seen[0]
    assert url.endswith(f'/ccx/oauth2/{TENANT}/token')
    assert auth == 'Basic ' + base64.b64encode(b'client-1:' + b'S' * 24).decode()
    assert 'refresh_token=' + 'R' * 24 in body
    assert all(a == 'Bearer replay-token' for _, a, _ in seen[1:])


class FakeOpener:
    def __init__(self, code, body=b''):
        self.code, self.body = code, body

    def open(self, req, timeout=None):
        import io
        import urllib.error
        raise urllib.error.HTTPError(req.full_url, self.code, 'x', {}, io.BytesIO(self.body))


def test_http_errors_say_what_happened():
    tok, read = f'https://{HOST}/ccx/oauth2/{TENANT}/token', f'https://{HOST}/ccx/api/wql/v1/{TENANT}/data'
    with pytest.raises(cx.TokenExpired, match='refused the refresh token'):
        cx.HttpTransport(opener=FakeOpener(400))('POST', tok, body='x')
    with pytest.raises(cx.TokenExpired, match='expired'):
        cx.HttpTransport(opener=FakeOpener(401))('GET', read)
    with pytest.raises(gate.PullRefused, match='lacks a permission'):
        cx.HttpTransport(opener=FakeOpener(403))('GET', read)
    fault = b'<e:Envelope xmlns:e="http://schemas.xmlsoap.org/soap/envelope/"><e:Body><e:Fault><faultstring>Validation error: bad page</faultstring></e:Fault></e:Body></e:Envelope>'
    with pytest.raises(RuntimeError, match='Validation error'):
        cx.HttpTransport(opener=FakeOpener(500, fault))('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45.1', body='<x/>')


def test_redirects_are_never_followed(tmp_path):
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header('Location', 'http://127.0.0.1:1/steal')
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    with pytest.raises(RuntimeError, match='redirect'):
        cx.HttpTransport(timeout=5)('GET', f'http://127.0.0.1:{srv.server_port}/x', headers={'Authorization': 'Bearer t'})
    srv.server_close()


def test_the_cli_stops_on_an_expired_token_with_exit_3(cfg, plan, reads, tmp_path, monkeypatch, capsys):
    run_file, granted_csv, reads_file = tmp_path / 'run.json', tmp_path / 'granted.csv', tmp_path / 'reads.json'
    run_file.write_text(json.dumps(cfg))
    reads_file.write_text(json.dumps(reads))
    granted_csv.write_text('domain,permissions\n' + ''.join(f"{d['domain']},Get;View\n" for d in plan['domains']))
    for k, v in {'WDPULL_SERVICES_HOST': HOST, 'WDPULL_TENANT': TENANT, 'WDPULL_ACCESS_TOKEN': TOKEN, 'WDPULL_RECORD_KEY': KEY}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(cx, 'HttpTransport', lambda: cx.ReplayTransport(tmp_path, expired=True))
    code = cx.main(['pull', str(run_file), str(granted_csv), str(reads_file), '--work', str(tmp_path / 'work')])
    err = capsys.readouterr().err
    assert code == 3, err
    assert code == 3 and 'STOPPED' in err and 'wdcli tenant token' in err and TOKEN not in err


def test_the_token_is_redacted_when_logged(cfg, plan, reads, tmp_path):
    lines = []
    g = gate.open_pull(cfg, cred(), granted(plan), lambda *a, **k: {}, KEY, scan_paths=[str(tmp_path)], today=TODAY, log=lines.append)
    g.log(f'Authorization: Bearer {TOKEN}')
    g.close()
    assert TOKEN not in lines[0] and '[redacted]' in lines[0]
