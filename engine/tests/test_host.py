"""INT-020: the scheduled host runs a built integration, delivers only a valid file, reads credentials from the
environment (the scheduler's secret store) and writes a run log with counts and hashes, never a value."""
import json, os, shutil, subprocess, sys
import pytest
import yaml

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ie import host, money   # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(HERE, 'examples')
STUB = os.path.join(HERE, 'host', 'sftp_stub.sh')


def sample(name):
    return os.path.join(EX, name, 'out', 'test', 'raas_sample.json')


def params(tmp_path, name):
    p = tmp_path / 'params.yaml'
    p.write_text(yaml.safe_dump(yaml.safe_load(open(os.path.join(EX, name, 'decisions.yaml'))).get('test_parameters') or {}))
    return str(p)


def money_kw(tmp_path, name='papdis', drop=True, runs='runs'):
    """INT-017: a control file with the source figures for exactly the entries the host will send, and a runs folder."""
    spec, mapping, _ = host.load(os.path.join(EX, name))
    prm = yaml.safe_load(open(params(tmp_path, name)))
    entries = json.load(open(sample(name)))['Report_Entry']
    sent = host.render_checked(spec, mapping, entries, prm, drop)[3]
    fig, _ = money.file_figures(spec, mapping, sent, prm)
    c = tmp_path / 'control.json'
    c.write_text(json.dumps({'source': 'pay_results', 'ref': 'synthetic pay run', 'lines': fig['lines'], 'totals': fig['totals']}))
    return {'control': str(c), 'runs': str(tmp_path / runs)}


def values(name):
    """Every value in the synthetic extract, to prove none reaches the log."""
    out = set()

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif v not in (None, '') and len(str(v)) > 3:
            out.add(str(v))
    walk(json.load(open(sample(name))))
    return out


def test_a_clean_synthetic_run_delivers_the_file_and_logs_counts_and_hashes_only(tmp_path):
    log = tmp_path / 'run.jsonl'
    code, e = host.run(os.path.join(EX, 'papdis'), sample('papdis'), f'dir:{tmp_path / "drop"}', str(log),
                       params(tmp_path, 'papdis'), synthetic=True, drop_invalid=True, **money_kw(tmp_path))
    assert code == 0 and e['status'] == 'ok' and e['validation'] == 'pass' and e['dropped_synthetic_entries'] == 1
    assert e['money'] == {'run_id': 'papdis-1.1-00001', 'status': 'released', 'reissue': False}
    files = os.listdir(tmp_path / 'drop')
    assert files == [e['file_name']] and files[0].startswith('PAPDIS_EMP0001234_')
    body = (tmp_path / 'drop' / files[0]).read_bytes()
    assert e['bytes'] == len(body) and e['output_sha256'] == host.sha256(body) and e['map_version'].startswith('map-')
    text = log.read_text()
    assert json.loads(text) == e
    leaked = [v for v in values('papdis') if v in text]
    assert not leaked, leaked


def test_a_file_that_fails_the_spec_is_never_delivered_and_exits_for_the_alert(tmp_path):
    code, e = host.run(os.path.join(EX, 'papdis'), sample('papdis'), f'dir:{tmp_path / "drop"}', str(tmp_path / 'log'),
                       params(tmp_path, 'papdis'), synthetic=True)
    assert code == host.EXIT_INVALID and e['status'] == 'invalid' and e['issue_fields'] == ['Gender']
    assert not (tmp_path / 'drop').exists()


def test_dropping_rows_is_only_for_synthetic_runs_and_a_real_run_needs_its_sign_off(tmp_path):
    code, e = host.run(os.path.join(EX, 'papdis'), sample('papdis'), f'dir:{tmp_path}', str(tmp_path / 'log'),
                       drop_invalid=True)
    assert code == host.EXIT_REFUSED and 'only for synthetic' in e['error']
    d = tmp_path / 'papdis'
    shutil.copytree(os.path.join(EX, 'papdis'), d)
    if (d / 'signoff.yaml').exists():
        (d / 'signoff.yaml').unlink()
    code, e = host.run(str(d), sample('papdis'), f'dir:{tmp_path / "drop"}', str(tmp_path / 'log'))
    assert code == host.EXIT_REFUSED and e['status'] == 'refused' and not (tmp_path / 'drop').exists()


def test_targets_need_their_credential_from_the_environment_and_errors_never_echo_it(tmp_path, monkeypatch):
    class Refuse:
        def open(self, req, timeout=None):   # no network in tests: the server is unreachable
            raise OSError(f'cannot reach {req.full_url} with {req.headers}')
    monkeypatch.setattr(host.urllib.request, 'build_opener', lambda *a: Refuse())
    at = '@'   # kept apart so the published-file scan does not read the targets as e-mail addresses
    for target, env, why in ((f'sftp://u{at}example.invalid/in', {}, 'INT_SFTP_KEY is not set'),
                             (f'sftp://u{at}example.invalid/in', {'INT_SFTP_KEY': 'k'}, 'INT_SFTP_KNOWN_HOSTS is not set'),
                             (f'sftp://u{at}host;rm/in', {}, 'must be sftp://'),
                             ('https://example.invalid/in', {}, 'INT_HTTPS_TOKEN is not set'),
                             ('https://example.invalid/in', {'INT_HTTPS_TOKEN': 'tok-secret-123'}, 'https delivery failed'),
                             ('ftp://example.invalid/in', {}, 'unknown delivery target')):
        code, e = host.run(os.path.join(EX, 'scim'), sample('scim'), target, str(tmp_path / 'log'),
                           synthetic=True, drop_invalid=True, env=env)
        assert code != 0 and why in e['error'], (target, e)
    log = (tmp_path / 'log').read_text()
    assert 'tok-secret-123' not in log and 'example.invalid' not in log


def test_the_file_name_follows_the_build_pattern_and_stays_a_plain_name():
    import datetime
    now = datetime.datetime(2026, 12, 3, tzinfo=datetime.timezone.utc)
    integ = {'output': {'file_name_pattern': 'X_{employer_id}_{date:YYYYMMDD}_{seq}.csv'}}
    assert host.file_name(integ, {}, {'employer_id': 'E1'}, now) == 'X_E1_20261203_1.csv'
    assert host.file_name(integ, {}, {'employer_id': '../../etc'}, now) == 'X_.._.._etc_20261203_1.csv'.replace('/', '_')
    assert '/' not in host.file_name(integ, {}, {'employer_id': '../../etc'}, now)


@pytest.mark.skipif(not (shutil.which('sshd') or os.path.exists('/usr/sbin/sshd')) or not shutil.which('sftp'),
                    reason='needs openssh-server and sftp')
def test_sftp_delivery_end_to_end_with_the_key_in_memory(tmp_path):
    subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(tmp_path / 'client')], check=True)
    port = str(20000 + os.getpid() % 20000)
    known = subprocess.run([STUB, str(tmp_path / 'srv'), str(tmp_path / 'client.pub'), port], check=True,
                           capture_output=True, text=True).stdout.strip()
    try:
        user = subprocess.run(['id', '-un'], capture_output=True, text=True).stdout.strip()
        env = {'INT_SFTP_KEY': (tmp_path / 'client').read_text(), 'INT_SFTP_KNOWN_HOSTS': known}
        (tmp_path / 'client').unlink()   # the run must work from the variable alone
        code, e = host.run(os.path.join(EX, 'papdis'), sample('papdis'), f'sftp://{user}@127.0.0.1:{port}{tmp_path}/srv/drop',
                           str(tmp_path / 'log'), params(tmp_path, 'papdis'), synthetic=True, drop_invalid=True, env=env,
                           **money_kw(tmp_path))
        assert code == 0 and e['delivered_by'] == 'sftp', e
        assert os.listdir(tmp_path / 'srv' / 'drop') == [e['file_name']]
        # a different host key is refused, never trusted on first use
        other = known.rsplit(' ', 1)[0] + ' AAAAC3NzaC1lZDI1NTE5AAAAIFakeFakeFakeFakeFakeFakeFakeFakeFakeFakeFake'
        code, e = host.run(os.path.join(EX, 'papdis'), sample('papdis'), f'sftp://{user}@127.0.0.1:{port}{tmp_path}/srv/drop2',
                           str(tmp_path / 'log'), params(tmp_path, 'papdis'), synthetic=True, drop_invalid=True,
                           env={**env, 'INT_SFTP_KNOWN_HOSTS': other}, **money_kw(tmp_path, runs='r2'))
        assert code == host.EXIT_DELIVERY and e['status'] == 'delivery_failed'
    finally:
        subprocess.run(['kill', (tmp_path / 'srv' / 'sshd.pid').read_text().strip()])


def test_a_format_without_a_validator_is_not_delivered(tmp_path, monkeypatch):
    # e.g. fixed-width files today: validate() answers not_checked, and the host must refuse, not deliver
    monkeypatch.setattr(host.validate, 'validate', lambda spec, text: {'format': 'fixed', 'status': 'not_checked',
                                                                      'records': 0, 'issues': []})
    code, e = host.run(os.path.join(EX, 'papdis'), sample('papdis'), f'dir:{tmp_path / "drop"}',
                       str(tmp_path / 'log'), params(tmp_path, 'papdis'), synthetic=True)
    assert code == host.EXIT_INVALID and 'not_checked' in e['error'] and not (tmp_path / 'drop').exists()


def test_synthetic_is_only_the_engines_own_sample_and_a_delivered_file_is_never_replaced(tmp_path):
    other = tmp_path / 'extract.json'
    shutil.copy(sample('papdis'), other)
    code, e = host.run(os.path.join(EX, 'papdis'), str(other), f'dir:{tmp_path / "drop"}', str(tmp_path / 'log'),
                       params(tmp_path, 'papdis'), synthetic=True, drop_invalid=True)
    assert code == host.EXIT_REFUSED and 'raas_sample.json' in e['error']
    args = (os.path.join(EX, 'papdis'), sample('papdis'), f'dir:{tmp_path / "drop"}', str(tmp_path / 'log'), params(tmp_path, 'papdis'))
    assert host.run(*args, synthetic=True, drop_invalid=True, **money_kw(tmp_path, runs='r1'))[0] == 0
    code, e = host.run(*args, synthetic=True, drop_invalid=True, **money_kw(tmp_path, runs='r2'))   # a fresh run ledger
    assert code == host.EXIT_DELIVERY and '--seq' in e['error']
    assert host.run(*args, synthetic=True, drop_invalid=True, seq=2, **money_kw(tmp_path, runs='r3'))[0] == 0
    assert len(os.listdir(tmp_path / 'drop')) == 2


def test_a_money_file_that_does_not_tie_or_repeats_a_period_is_never_delivered(tmp_path):
    """INT-017: count and totals tie to the source to the penny; one released file per period unless re-issued by name."""
    args = (os.path.join(EX, 'papdis'), sample('papdis'), f'dir:{tmp_path / "drop"}', str(tmp_path / 'log'), params(tmp_path, 'papdis'))
    kw = money_kw(tmp_path)
    c = json.loads(open(kw['control']).read())
    off = dict(c, totals=dict(c['totals'], employee_contributions_amount=str(money.Decimal(c['totals']['employee_contributions_amount']) + money.Decimal('0.01'))))
    (tmp_path / 'off.json').write_text(json.dumps(off))
    code, e = host.run(*args, synthetic=True, drop_invalid=True, control=str(tmp_path / 'off.json'), runs=kw['runs'])
    assert code == host.EXIT_INVALID and e['money']['status'] == 'refused' and not (tmp_path / 'drop').exists()
    rec = json.load(open(os.path.join(kw['runs'], 'papdis-1.1', 'papdis-1.1-00001.json')))
    assert rec['difference']['totals']['employee_contributions_amount'] == '-0.01' and 'does not tie' in rec['reasons'][0]
    assert '0.01' not in (tmp_path / 'log').read_text()            # amounts stay in the run record, out of the log
    assert host.run(*args, synthetic=True, drop_invalid=True, **kw)[0] == 0
    code, e = host.run(*args, synthetic=True, drop_invalid=True, seq=2, **kw)
    assert code == host.EXIT_INVALID and e['money'] == {'run_id': 'papdis-1.1-00003', 'status': 'refused', 'reissue': False}
    rec = json.load(open(os.path.join(kw['runs'], 'papdis-1.1', 'papdis-1.1-00003.json')))
    assert rec['reasons'] == ['period already produced by run papdis-1.1-00002; a re-issue needs a named person and a reason']
    code, e = host.run(*args, synthetic=True, drop_invalid=True, seq=2, reissue={'by': 'Example Payroll Manager', 'reason': 'provider lost file'}, **kw)
    assert code == 0 and e['money']['reissue'] is True
    rec = json.load(open(os.path.join(kw['runs'], 'papdis-1.1', e['money']['run_id'] + '.json')))
    assert rec['reissue'] == {'by': 'Example Payroll Manager', 'reason': 'provider lost file', 'replaces': 'papdis-1.1-00002'}
    code, e = host.run(*args, synthetic=True, drop_invalid=True, seq=3)
    assert code == host.EXIT_REFUSED and '--control' in e['error']


def test_a_file_name_part_without_its_parameter_is_refused():
    import datetime
    integ = {'output': {'file_name_pattern': 'C_{employer_id}_{file_date}.csv'}}
    with pytest.raises(host.RunError, match='file_date'):
        host.file_name(integ, {}, {'employer_id': 'E1'}, datetime.datetime(2026, 12, 3))


def test_https_refuses_a_redirect_and_never_follows_it_with_the_token():
    import http.server, threading
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(('POST', self.path, self.headers.get('Authorization')))
            self.send_response(302); self.send_header('Location', '/elsewhere'); self.end_headers()

        def do_GET(self):
            hits.append(('GET', self.path, self.headers.get('Authorization')))
            self.send_response(200); self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        old = {k: os.environ.pop(k, None) for k in ('HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy')}
        try:
            with pytest.raises(host.RunError, match='https delivery'):
                host._https(f'http://127.0.0.1:{srv.server_port}/in', 'f.csv', b'x', {'INT_HTTPS_TOKEN': 't'})
        finally:
            os.environ.update({k: v for k, v in old.items() if v is not None})
    finally:
        srv.shutdown()
    assert [h[0] for h in hits] == ['POST']
