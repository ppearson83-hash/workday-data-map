"""SEC-020: every tenant pull is gated (run by pytest in CI). The tenant is a mock: it records every request."""
import copy
import datetime as dt
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / 'security' / 'pull_gate'
sys.path.insert(0, str(GATE))
import pull_gate as gate  # noqa: E402
import pull_notice as notice  # noqa: E402
import pull_plan as plan  # noqa: E402
import pull_record as record  # noqa: E402
import pull_scan as scan  # noqa: E402

TODAY = dt.date(2026, 12, 10)
KEY = 'k' * 8 + '3f9a0c1e7b2d4a6f8e1c3b5d7a9f0e2c'
SECRET = 'Zq81kP0mLx3vB7rT2yWn5sD9'
REFRESH = 'Rt4kW9pQ2zX7mN1vB8cL3hJ6'
BASE = json.loads((GATE / 'example' / 'run.json').read_text())
HOST, TENANT = BASE['tenant']['host'], BASE['tenant']['name']


@pytest.fixture(scope='module')
def cat():
    return plan.default_catalog()


def issued(cfg=None, on='2026-12-03'):
    cfg = copy.deepcopy(cfg or BASE)
    return notice.issue(cfg, plan.build_plan(cfg['packs']), on, 'HR Director')


def cred(host=HOST, tenant=TENANT):
    return gate.Credential(host, tenant, 'client-1', SECRET, REFRESH)


def granted_for(cfg):
    return copy.deepcopy(plan.build_plan(cfg['packs'])['domains'])


class MockTenant:
    def __init__(self):
        self.requests = []

    def __call__(self, method, url, body=None, headers=None):
        self.requests.append((method, url))
        if '/token' in url:
            return {'access_token': 'at-' + SECRET[::-1], 'expires_in': 3600}
        return {'data': [{'worker': f'w{i}', 'gender': 'F' if i % 2 else 'M'} for i in range(7)], 'total': 7}


def pull(cfg, mock=None, granted=None, credential=None, key=KEY, logs=None, scan_paths=None):
    mock = mock if mock is not None else MockTenant()
    g = gate.open_pull(cfg, credential or cred(), granted if granted is not None else granted_for(cfg), mock, key,
                       scan_paths=scan_paths if scan_paths is not None else [str(GATE / 'example')],
                       today=TODAY, now=lambda: dt.datetime(2026, 12, 10, 9, 0, tzinfo=dt.timezone.utc),
                       log=(logs.append if logs is not None else lambda _: None))
    return g, mock


def read_workers(g):
    def fetch(gg):
        gg.request('POST', f'https://{HOST}/ccx/oauth2/{TENANT}/token')
        return gg.request('GET', f'https://{HOST}/ccx/api/wql/v1/{TENANT}/data?query=SELECT+worker,gender+FROM+allWorkers')['data']
    return g.read('wql:allWorkers', ['worker.gender'], fetch)


def in_read(g, fn, source='wql:allWorkers'):
    return g.read(source, ['worker.gender'], lambda gg: fn(gg) or [])


# 1. The domain list ---------------------------------------------------------------------------------------------

def test_a_pack_gives_a_get_and_view_only_domain_list_from_data_needed():
    p = plan.build_plan(['Pay equity'])
    names = [d['domain'] for d in p['domains']]
    assert 'Person Data: Gender' in names and 'Worker Data: Compensation by Organization' in names
    assert all(d['permissions'] == ['Get', 'View'] for d in p['domains'])
    assert 'worker.gender' in p['fields'] and 'position.total_base_pay_annualized_amount' in p['fields']


def test_changing_the_pack_changes_the_list_and_no_modify_permission_ever_appears():
    lists = {}
    for name in plan.packs():
        p = plan.build_plan([name])
        lists[name] = tuple(d['domain'] for d in p['domains'])
        for d in p['domains']:
            assert not set(d['permissions']) & {'Put', 'Modify'}, (name, d)
            assert p['fallback'] or not plan.NOT_FOR_INTEGRATION.match(d['domain']), (name, d)
    assert lists['Org design'] != lists['Pay equity'] != lists['Security & SoD']
    assert 'Person Data: Gender' not in lists['Org design']
    with pytest.raises(ValueError):
        plan.assert_read_only({'domains': [{'domain': 'Worker Data: Compensation', 'permissions': ['Get', 'Put']}]})


def test_the_list_comes_from_the_data_needed_text(cat):
    f, t, u = plan.parse_data_needed('worker.gender, reporting_gender; position.compensation_range_minimum/maximum; job_requisition', cat)
    assert {('worker', 'gender'), ('worker', 'reporting_gender'), ('position', 'compensation_range_minimum'),
            ('position', 'compensation_range_maximum')} <= f
    assert t == {'job_requisition'} and u == []
    # Every keyed column_ref in the catalogue is read the same way from data_needed or added from the keys.
    for c in plan.load_checks():
        p = plan.build_plan([c['check_id']])
        for ref in plan._refs(c['column_refs']):
            assert ref in p['fields'], (c['check_id'], ref)


def test_the_script_prints_the_list():
    out = subprocess.run([sys.executable, str(GATE / 'pull_plan.py'), 'Org design'], capture_output=True, text=True, check=True).stdout
    assert out.strip() and all(line.endswith('Get + View') for line in out.strip().splitlines())


def test_each_domain_is_the_smallest_cover():
    p = plan.build_plan(['Reward'])
    cat = plan.default_catalog()
    needs = {f: set(cat.domains(*f.split('.', 1))) for f in p['fields']}
    chosen = {d['domain'] for d in p['domains']}
    assert all(opts & chosen for opts in needs.values() if opts)
    for d in chosen:     # dropping any one leaves a field unreadable
        assert any(opts and not (opts & (chosen - {d})) for opts in needs.values()), d


# 2. Stops before the first read -----------------------------------------------------------------------------

def refused(cfg, **kw):
    mock = MockTenant()
    with pytest.raises(gate.PullRefused) as e:
        pull(cfg, mock=mock, **kw)
    assert mock.requests == [], 'a request left before the refusal'
    return ' | '.join(e.value.reasons)


def test_a_domain_outside_the_list_stops_the_run_before_any_read():
    cfg = issued()
    extra = granted_for(cfg) + [{'domain': 'Worker Data: Payroll Results', 'permissions': ['Get', 'View']}]
    assert 'Worker Data: Payroll Results' in refused(cfg, granted=extra)


def test_a_put_or_modify_permission_stops_the_run():
    cfg = issued()
    g = granted_for(cfg)
    g[0]['permissions'] = ['Get', 'Put']
    assert 'more than Get and View' in refused(cfg, granted=g)


def test_another_tenant_host_or_name_stops_the_run():
    cfg = issued()
    assert 'not the configured tenant host' in refused(cfg, credential=cred(host='wd5-services1.other.invalid'))
    assert "not 'example_preview'" in refused(cfg, credential=cred(tenant='example_prod'))


BAD_REQUESTS = [
    ('GET', f'https://evil.invalid/ccx/api/wql/v1/{TENANT}/data', None),
    ('GET', f'https://evil.invalid\\@{HOST}/ccx/api/wql/v1/{TENANT}/data', None),
    ('GET', f'https://user@{HOST}/ccx/api/wql/v1/{TENANT}/data', None),
    ('GET', f'https://{HOST}:8443/ccx/api/wql/v1/{TENANT}/data', None),
    ('GET', f'https://{HOST}.evil.invalid/ccx/api/wql/v1/{TENANT}/data', None),
    ('GET', f'http://{HOST}/ccx/api/wql/v1/{TENANT}/data', None),
    ('GET', f'https://{HOST}/ccx/api/wql/v1/example_prod/data', None),
    ('GET', f'https://{HOST}/ccx/api/wql/v1/{TENANT}/../../staffing/v6/other/workers', None),
    ('GET', f'https://{HOST}/ccx/api/wql/v1/{TENANT}/%2e%2e/x', None),
    ('GET', f'https://{HOST}/ccx/api/wql/v1/{TENANT}/data?query=SELECT+x+FROM+payrollResults', None),
    ('POST', f'https://{HOST}/ccx/api/absenceManagement/v1/{TENANT}/workers/x', None),
    ('PUT', f'https://{HOST}/ccx/api/staffing/v6/{TENANT}/workers/x', None),
    ('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45', '<wd:Put_Location_Request xmlns:wd="urn:com.workday/bsvc"/>'),
    ('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45',
     '<x xmlns:wd="urn:w"><!-- <wd:Get_Workers_Request/> --><wd:Put_Location_Request/></x>'),
    ('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45',
     '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="urn:w"><env:Header><wd:Get_Workers_Request/></env:Header>'
     '<env:Body><wd:Hire_Employee_Request/></env:Body></env:Envelope>'),
    ('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45',
     '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="urn:w"><env:Body><wd:Get_Workers_Request/>'
     '<wd:Put_Location_Request/></env:Body></env:Envelope>'),
    ('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45', '<!DOCTYPE x [<!ENTITY e "y">]><wd:Get_Workers_Request xmlns:wd="urn:w"/>'),    ('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45',
     '<wd:Put_User-Based_Security_Group_Assignments_Request xmlns:wd="urn:com.workday/bsvc"/>'),
    ('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45', '<wd:Get_-_Request xmlns:wd="urn:w"/>'),
]


def test_requests_are_pinned_to_the_tenant_and_to_reads():
    g, mock = pull(issued())
    for method, url, body in BAD_REQUESTS:
        with pytest.raises(gate.PullRefused):
            in_read(g, lambda gg: gg.request(method, url, body))
    assert mock.requests == []
    with pytest.raises(gate.PullRefused):          # outside a read nothing is sent, so nothing goes uncounted
        g.request('GET', f'https://{HOST}/ccx/service/customreport2/{TENANT}/owner/Report?format=json')
    soap = ('<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="urn:com.workday/bsvc">'
            '<env:Body><wd:Get_Workers_Request/></env:Body></env:Envelope>')
    g.read('op:Human_Resources.get_workers', ['worker.number_of_direct_reports'],
           lambda gg: [gg.request('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45', soap)])
    in_read(g, lambda gg: gg.request('GET', f'https://{HOST}/ccx/api/wql/v1/{TENANT}/data?query=SELECT+gender+FROM+allWorkers'))
    hyphen = ('<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="urn:com.workday/bsvc">'
              '<env:Body><wd:Get_User-Based_Security_Group_Assignments_Request/></env:Body></env:Envelope>')
    g._reading = {'source': 'op:Human_Resources.get_user-based_security_group_assignments'}   # a hyphenated Get_ name
    g.check_request('POST', f'https://{HOST}/ccx/service/{TENANT}/Human_Resources/v45', hyphen)
    g._reading = None
    assert len(mock.requests) == 2


def test_a_read_outside_the_plan_is_refused():
    g, mock = pull(issued())
    for source, covers in [('wql:allWorkers', ['payroll_result.gross_amount']), ('wql:allWorkers', []),
                           ('report:compensation_review_results', ['worker.gender']),
                           ('op:Payroll.get_payroll_results', ['worker.gender'])]:
        with pytest.raises(gate.PullRefused):
            g.read(source, covers, lambda gg: [])
    assert g.read('op:Human_Resources.get_organizations', ['supervisory_organization.supervisory_manager'], lambda gg: [{}]) == [{}]


# 3. The signed pull record ----------------------------------------------------------------------------------

def test_every_run_writes_a_signed_record_and_one_changed_count_breaks_it():
    g, mock = pull(issued())
    with g:
        rows = read_workers(g)
    rec = g.record
    assert rec['status'] == 'complete'
    assert rec['objects'] == [{'object': 'allWorkers', 'source': 'wql:allWorkers', 'fields': ['worker.gender'], 'rows': 7}]
    assert rec['tenant'] == {'host': HOST, 'name': TENANT} and rec['who']['integration_user'] == 'ISU_Assessment_Read'
    assert rec['started'] == '2026-12-10T09:00:00Z' and rec['finished']
    assert record.verify(rec, KEY)
    altered = copy.deepcopy(rec)
    altered['objects'][0]['rows'] = 8
    assert not record.verify(altered, KEY)
    assert not record.verify(rec, 'z' * 40), 'another key does not verify'
    text = json.dumps(rec)
    for r in rows:   # no worker data: no id, no value read
        assert f'"{r["worker"]}"' not in text
    assert '"F"' not in text and SECRET not in text and REFRESH not in text


@pytest.mark.parametrize('obj', [
    {'object': 'allWorkers', 'source': 'wql:allWorkers', 'fields': ['Jane Smith'], 'rows': 1},
    {'object': 'allWorkers', 'source': 'wql:allWorkers', 'fields': ['worker:W000123'], 'rows': 1},
    {'object': 'allWorkers', 'source': 'wql:allWorkers', 'fields': ['jane.smith'], 'rows': 1},
    {'object': 'allWorkers', 'source': 'wql:allWorkers', 'fields': ['worker.gender'], 'rows': 1, 'sample': ['w1']},
    {'object': 'allWorkers', 'source': 'wql:allWorkers', 'fields': ['worker.gender'], 'rows': '7'},
])
def test_the_record_refuses_worker_data(obj):
    g, _ = pull(issued())
    g.objects.append(obj)
    with pytest.raises(ValueError):
        g.close()


def test_a_failed_run_still_leaves_a_signed_record():
    g, _ = pull(issued())
    with pytest.raises(RuntimeError):
        with g:
            read_workers(g)
            g.read('wql:allWorkers', ['worker.gender'], lambda gg: (_ for _ in ()).throw(RuntimeError('tenant down')))
    assert g.record['status'] == 'failed' and g.record['objects'][0]['rows'] == 7 and record.verify(g.record, KEY)


def test_a_runner_label_the_record_cannot_hold_is_refused_before_the_pull():
    cfg = issued()
    cfg['runner']['role'] = "People's analyst"
    assert 'runner.role' in refused(cfg)


def test_the_customer_verifies_with_the_command(tmp_path):
    g, _ = pull(issued())
    with g:
        read_workers(g)
    p = tmp_path / 'pull_record.json'
    p.write_text(json.dumps(g.record))
    env = {'WDPULL_RECORD_KEY': KEY, 'PATH': '/usr/bin:/bin'}
    ok = subprocess.run([sys.executable, str(GATE / 'pull_record.py'), 'verify', str(p)], env=env, capture_output=True, text=True)
    assert ok.returncode == 0 and 'verified' in ok.stdout
    p.write_text(p.read_text().replace('"rows":7', '"rows":70').replace('"rows": 7', '"rows": 70'))
    bad = subprocess.run([sys.executable, str(GATE / 'pull_record.py'), 'verify', str(p)], env=env, capture_output=True, text=True)
    assert bad.returncode == 1 and 'NOT VERIFIED' in bad.stdout
    good = json.loads(p.read_text().replace('"rows": 70', '"rows": 7').replace('"rows":70', '"rows":7'))
    dup = json.dumps(good).replace('"rows": 7', '"rows": 70, "rows": 7')    # a parser-differential copy
    p.write_text(dup)
    bad = subprocess.run([sys.executable, str(GATE / 'pull_record.py'), 'verify', str(p)], env=env, capture_output=True, text=True)
    assert bad.returncode == 1 and 'Traceback' not in bad.stderr


# 4. The staff notice ----------------------------------------------------------------------------------------

def test_the_notice_names_packs_fields_runner_store_and_deletion_date():
    p = plan.build_plan(BASE['packs'])
    text = notice.render(BASE, p)
    for s in ['org design', 'pay equity', '`worker.gender`', 'Reward consultant', 'Example Ltd People Analytics',
              'ISU_Assessment_Read', BASE['store']['held_at'], '2027-03-31', TENANT, HOST, BASE['run_id'], 'Person Data: Gender']:
        assert s in text, s
    person = text.split('## What is read about each person')[1].split('##')[0]
    assert '`worker.gender`' in person and '`position.total_base_pay_annualized_amount`' in person
    assert 'bonus' in person, 'items the catalog cannot place are still named'


def test_whole_person_tables_and_check_ids_are_named_in_the_notice():
    cfg = copy.deepcopy(BASE)
    psa = notice.render(cfg, plan.build_plan(['PSA']))
    person = psa.split('## What is read about each person')[1].split('## What is read about the organisation')[0]
    assert '`worker`' in person and '`time_block`' in person
    one = notice.render(cfg, plan.build_plan(['PE-02']))
    assert 'assessment of pay equity' in one


def test_no_extract_until_the_notice_issue_date_and_issuer_are_recorded():
    assert 'not recorded as issued' in refused(copy.deepcopy(BASE))
    assert 'after today' in refused(issued(on='2026-12-11'))
    later = issued()
    later['store']['delete_by'] = '2027-06-30'       # the notice issued no longer describes this run
    assert 'issue it again' in refused(later)
    more = issued()
    more['packs'] = more['packs'] + ['Reward']
    assert 'issue it again' in refused(more)
    other = issued()
    other['run_id'] = '2027-01-example-people'                  # one notice, one run
    assert 'issue it again' in refused(other)
    g, mock = pull(issued())
    assert mock.requests == [] and g.plan['packs'] == ['Org design', 'Pay equity']


def test_the_notice_command_records_the_issue(tmp_path):
    p = tmp_path / 'run.json'
    p.write_text(json.dumps(BASE))
    subprocess.run([sys.executable, str(GATE / 'pull_notice.py'), 'issue', str(p), '--issued-on', '2026-12-03', '--issuer', 'HR Director'],
                   check=True, capture_output=True, text=True)
    cfg = json.loads(p.read_text())
    assert cfg['notice']['issuer'] == 'HR Director' and len(cfg['notice']['notice_sha256']) == 64
    pull(cfg)


def test_a_bad_group_export_stops_the_run(tmp_path):
    cfg = issued()
    assert 'missing or empty' in refused(cfg, granted=[])
    short = granted_for(cfg)[1:]
    assert 'lacks 1 domain' in refused(cfg, granted=short)
    noperm = granted_for(cfg)
    noperm[0]['permissions'] = []
    assert 'needs a domain and its permissions' in refused(cfg, granted=noperm)
    p = tmp_path / 'granted.csv'
    p.write_text('Domain,Permissions\nPerson Data: Gender,Get;View\n')
    with pytest.raises(gate.PullRefused):
        gate.read_granted(p)
    p.write_text('domain,permissions\n' + ''.join(f"{d['domain']},Get;View\n" for d in granted_for(cfg)))
    pull(cfg, granted=gate.read_granted(p))


def test_a_data_source_domain_is_allowed_only_when_the_run_file_names_it():
    cfg = copy.deepcopy(BASE)
    extra = granted_for(cfg) + [{'domain': 'Worker Data: Active and Terminated Workers', 'permissions': ['Get', 'View']}]
    assert 'outside the plan' in refused(issued(cfg), granted=extra)
    cfg['data_source_domains'] = [{'domain': 'Worker Data: Active and Terminated Workers', 'source': 'wql:allWorkers'}]
    cfg = issued(cfg)
    assert 'Worker Data: Active and Terminated Workers' in notice.render(cfg, plan.build_plan(cfg['packs']))
    pull(cfg, granted=extra)


def test_a_host_that_is_not_workday_is_refused():
    cfg = issued()
    cfg['tenant']['host'] = 'attacker.invalid'
    assert 'Workday services host' in refused(cfg, credential=cred(host='attacker.invalid'))


def test_a_past_deletion_date_or_missing_record_key_stops_the_run():
    cfg = issued()
    cfg['store']['delete_by'] = '2026-12-01'
    cfg = notice.issue(cfg, plan.build_plan(cfg['packs']), '2026-12-03', 'HR Director')
    assert 'deletion date has passed' in refused(cfg)
    assert 'record key' in refused(issued(), key='short')


# 5. No standing credential ----------------------------------------------------------------------------------

def test_a_secret_in_the_run_file_is_refused():
    for k, v in [('client_secret', 'x'), ('refresh_token', 'y')]:
        cfg = issued()
        cfg['tenant'][k] = v
        assert 'looks like a secret' in refused(cfg)
    cfg = issued()
    cfg['contact'] = 'Authorization: Bearer abcDEF1234567890ghijKLMN'
    assert 'shaped like a credential' in refused(cfg)
    assert 'no credential' in refused(issued(), credential=gate.Credential(HOST, TENANT))


def test_the_credential_is_read_per_run_from_the_environment_and_never_printed():
    env = {'WDPULL_SERVICES_HOST': HOST, 'WDPULL_TENANT': TENANT, 'WDPULL_CLIENT_ID': 'c', 'WDPULL_CLIENT_SECRET': SECRET,
           'WDPULL_REFRESH_TOKEN': REFRESH}
    c = gate.Credential.from_env(env)
    assert c.source == 'env' and SECRET not in repr(c) and REFRESH not in str(c)


def test_after_a_run_no_secret_is_in_the_store_or_the_logs(tmp_path):
    logs = []
    store, logfile = tmp_path / 'store', tmp_path / 'run.log'
    store.mkdir()
    g, mock = pull(issued(), logs=logs, scan_paths=[store, logfile])
    with g:
        rows = read_workers(g)
        access = 'at-' + SECRET[::-1]
        g.log(f'token refreshed with {REFRESH}, now using {access}')    # a careless log line is redacted
        (store / 'allWorkers.json').write_text(json.dumps(rows))
        logfile.write_text('\n'.join(logs))
    (store / 'pull_record.json').write_text(json.dumps(g.record))
    assert scan.scan([store, logfile], known=[SECRET, REFRESH, access]) == []
    assert logfile.read_text().count('[redacted]') == 2


def test_the_scan_finds_a_planted_secret_and_close_refuses(tmp_path):
    (tmp_path / 'leak.log').write_text(f'debug: client_secret={SECRET}\n')
    (tmp_path / 'other.txt').write_text(f'cached {REFRESH}\n')
    hits = scan.scan([tmp_path], known=[REFRESH])
    assert {k for _, _, k in hits} == {'secret assignment', 'a secret supplied for this run'}
    g, _ = pull(issued(), scan_paths=[tmp_path])
    with pytest.raises(gate.PullRefused):
        g.close()


@pytest.mark.parametrize('line', [
    'clientSecret: "Zq81kP0mLx3vB7rT2yWn"', 'x-api-key: Zq81kP0mLx3vB7rT2yWn5s', 'test_client_secret=Zq81kP0mLx3vB7rT2yWn',
    '{"refresh_token": "Rt4kW9pQ2zX7mN1vB8cL3hJ6"}', 'Authorization: Bearer Zq81kP0mLx3vB7rT2yWn5sD9'])
def test_the_scan_catches_common_shapes(tmp_path, line):
    (tmp_path / 'f.log').write_text(line + '\n')
    assert scan.scan([tmp_path]), line


def test_the_scan_catches_a_known_secret_escaped_encoded_or_gzipped(tmp_path):
    import gzip
    from urllib.parse import quote
    sec = 'Ab1/xY2+zQ9=kLm8nP0'
    (tmp_path / 'a.json').write_text(json.dumps({'note': sec}))
    (tmp_path / 'b.log').write_text('url ' + quote(sec, safe=''))
    (tmp_path / 'c.gz').write_bytes(gzip.compress(f'cached {sec}'.encode()))
    assert len(scan.scan([tmp_path], known=[sec])) == 3


def test_the_repository_holds_no_tenant_credential():
    files = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    # This file plants credential-shaped values on purpose, to prove the scan finds them; nothing else may hold one.
    files = [ROOT / f for f in files if not f.endswith(('.parquet', '.arrow', '.gz', '.png', '.xlsx', '.pdf'))
             and f != 'security/tests/test_pull_gate.py']
    assert scan.scan([f for f in files if f.exists()]) == []


def test_the_runbook_rules_out_the_general_connector():
    text = (GATE / 'RUNBOOK.md').read_text()
    assert 'never used for an assessment pull' in text
    assert 'supplied for one run' in text


# SEC-037: "fake" means a marker prefix, never a marker word somewhere in the value. The values are built from the
# plants .gitleaks.toml already allows, so no new secret-shaped literal enters the repository.
_A, _R = 'Zq81kP0mLx3vB7rT2yWn', 'Rt4kW9pQ2zX7mN1vB8cL3hJ6'


@pytest.mark.parametrize('line', [
    'client_secret=' + _A[:7] + 'test' + _A[7:], 'refresh_token: "' + _R[:10] + 'SAMPLE' + _R[10:] + '"',
    'Authorization: Bearer ' + _A[:12] + 'example' + _A[12:] + '5sD9', 'api_key=' + _A + '-test',
    # test, sample and example are not markers, even at the start: people choose passwords like these.
    'password=Test-' + _A, 'client_secret=test_' + _A, 'refresh_token=sample-' + _R, 'api_key=example_' + _A])
def test_a_marker_word_inside_a_value_does_not_make_it_fake(tmp_path, line):
    (tmp_path / 'f.log').write_text(line + '\n')
    assert scan.scan([tmp_path]), line


@pytest.mark.parametrize('line', [
    'client_secret=fake_' + _A, 'refresh_token: "placeholder-' + _R + '"',
    'Authorization: Bearer DUMMY_' + _A + '5sD9', "api_key = 'notreal_" + _A + "'"])
def test_a_value_that_starts_with_a_marker_prefix_is_a_fixture(tmp_path, line):
    (tmp_path / 'f.log').write_text(line + '\n')
    assert scan.scan([tmp_path]) == [], line
