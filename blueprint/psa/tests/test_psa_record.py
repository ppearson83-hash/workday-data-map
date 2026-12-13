"""PSA-025: the recorder turns recorded live reads in the private store into the payloads extract.py reads, and a
replay with no network gives the same staging run as the payloads the recordings came from.

    python -m pytest blueprint/psa/tests/test_psa_record.py -q
No database or network needed: the recorded reads are made from the synthetic PSA load fixture.
"""
import base64
import gzip
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LOAD = ROOT / 'blueprint' / 'psa' / 'load'
PAYLOADS = LOAD / 'fixture' / 'payloads'
AS_OF = '2026-11-30'
WID = re.compile(r'[0-9a-f]{32}')


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rec = _module(LOAD / 'record.py', 'psa_record_under_test')
capture = _module(ROOT / 'health' / 'capture.py', 'psa_record_capture')


# --- recorded shapes made from the fixture, as the live tools and the capture job give them

def as_live_soap(v):
    """Payload shape -> mcp/live.js xmlToJson shape: {"type", "value"} IDs become {type: value}, a list of one is a
    single element, and references carry a descriptor attribute."""
    if isinstance(v, list):
        out = [as_live_soap(x) for x in v]
        return out[0] if len(out) == 1 else out
    if not isinstance(v, dict):
        return v
    out = {}
    for k, x in v.items():
        if k == 'ID':
            ids = [{i['type']: i['value']} for i in x]
            out = {'@Descriptor': 'made up', **out, 'ID': ids[0] if len(ids) == 1 else ids}
        else:
            out[k] = as_live_soap(x)
    return out


def as_raas(v):
    """Payload shape -> RaaS JSON: a WID-only reference is {"id", "descriptor"}."""
    if isinstance(v, dict):
        ids = v.get('ID')
        if isinstance(ids, list) and len(ids) == 1 and ids[0].get('type') == 'WID':
            return {'id': ids[0]['value'], 'descriptor': 'made up'}
        return {k: as_raas(x) for k, x in v.items()}
    if isinstance(v, list):
        return [as_raas(x) for x in v]
    return v


def live_cursor(tool, args, page):
    """The cursor mcp/live.js hands out: base64url JSON {h: hash of the call without cursor/limit, o: page}."""
    rest = {k: v for k, v in args.items() if k not in ('cursor', 'limit')}
    h = hashlib.sha256((tool + json.dumps([[k, rest[k]] for k in sorted(rest)], separators=(',', ':'))).encode()).hexdigest()[:12]
    return base64.urlsafe_b64encode(json.dumps({'h': h, 'o': page}, separators=(',', ':')).encode()).decode().rstrip('=')


def record_store(store: Path, per_page=1, raas_route='bulk', captured_at='2026-11-30T06:00:00Z'):
    for s in rec.SOAP:
        doc = json.loads((PAYLOADS / s['file']).read_text())
        rows = [r for p in doc['pages'] for r in (p['Response_Data'][s['element']]
                if isinstance(p['Response_Data'][s['element']], list) else [p['Response_Data'][s['element']]])]
        rows = list(reversed(rows))  # Workday's order is not the fixture's: the recorder must not care
        pages = [rows[i:i + per_page] for i in range(0, len(rows), per_page)] or [[]]
        base = rec.soap_args(s)
        for n, page in enumerate(pages):
            args = rec.soap_args(s, cursor=live_cursor('tenant_soap_get', base, n) if n else None)
            env = {'rows': [{'id': str(i), 'untrusted_record': as_live_soap(r)} for i, r in enumerate(page)],
                   'returned': len(page), 'total': len(rows),
                   'next_cursor': live_cursor('tenant_soap_get', base, n + 1) if n + 1 < len(pages) else None}
            capture.put(str(store), 'tenant_soap_get', args, env, purpose='psa-025', captured_at=captured_at)
    if raas_route == 'bulk':
        run = store / 'bulk' / '900000001'
        run.mkdir(parents=True)
        items = []
        for r in rec.RAAS:
            doc = json.loads((PAYLOADS / r['file']).read_text())
            rows = [as_raas(x) for x in doc['Report_Entry']]
            blob = ''.join(json.dumps(x, sort_keys=True) + '\n' for x in rows).encode()
            fn = f"{r['report']}.0.jsonl.gz"
            with open(run / fn, 'wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0) as f:
                f.write(blob)
            items.append({'name': r['report'], 'kind': 'raas', 'report': f"{rec.OWNER}/{r['report']}", 'status': 'ok',
                          'params': doc['prompts'], 'captured_at': '2026-11-30T06:00:00Z',
                          'parts': [{'file': fn, 'total': len(rows), 'row_count': len(rows),
                                     'sha256': hashlib.sha256(blob).hexdigest()}]})
        (run / 'manifest.json').write_text(json.dumps({'calls': 3, 'items': items}))
    else:
        for r in rec.RAAS:
            doc = json.loads((PAYLOADS / r['file']).read_text())
            rows = [as_raas(x) for x in doc['Report_Entry']]
            env = {'rows': [{'id': str(i), 'untrusted_record': x} for i, x in enumerate(rows)], 'returned': len(rows),
                   'total': len(rows), 'next_cursor': None}
            capture.put(str(store), 'tenant_run_report', {'owner': 'made-up-owner', 'report': r['report'],
                                                           'params': doc['prompts']}, env, purpose='psa-025',
                        captured_at=captured_at)


def extract(payloads, out, synthetic=True):
    cmd = [sys.executable, str(LOAD / 'extract.py'), '--payloads', str(payloads), '--out', str(out),
           '--run-id', 'psa-record-test', '--as-of', AS_OF] + (['--synthetic'] if synthetic else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    m = json.loads((out / 'manifest.json').read_text())
    return {f'{a}.{t}': (e['rows'], e['sha256']) for a, s in m['schemas'].items() for t, e in s['tables'].items()}


def assemble(store, out, run_by='psa lead', root=None, **kw):
    env = {**os.environ, 'PSA_RECORD_ROOT': str(root or Path(store).parent)}
    r = subprocess.run([sys.executable, str(LOAD / 'record.py'), 'assemble', str(store), '--out', str(out),
                        '--run-by', run_by, *sum((['--' + k.replace('_', '-'), v] for k, v in kw.items()), [])],
                       capture_output=True, text=True, env=env)
    return r


def log_of(store):
    return [json.loads(x) for x in (store / 'psa_recordings.jsonl').read_text().splitlines()]


@pytest.mark.parametrize('route', ['bulk', 'person'])
def test_replay_gives_the_fixture_load(tmp_path, route):
    store = tmp_path / 'store'
    record_store(store, per_page=1, raas_route=route)
    r = assemble(store, store / 'psa_payloads' / 'one')
    assert r.returncode == 0, r.stderr
    want = extract(PAYLOADS, tmp_path / 'want')
    got = extract(store / 'psa_payloads' / 'one', tmp_path / 'got')
    assert got == want and sum(n for n, _ in got.values()) > 20
    # assembled again from the same store: byte for byte the same payloads and the same run
    r2 = assemble(store, store / 'psa_payloads' / 'two')
    assert r2.returncode == 0, r2.stderr
    for f in [s['file'] for s in rec.SOAP + rec.RAAS]:
        assert (store / 'psa_payloads' / 'one' / f).read_bytes() == (store / 'psa_payloads' / 'two' / f).read_bytes()
    assert extract(store / 'psa_payloads' / 'two', tmp_path / 'again') == want


def test_page_size_does_not_change_the_payloads(tmp_path):
    a, b = tmp_path / 'a', tmp_path / 'b'
    record_store(a, per_page=1)
    record_store(b, per_page=5)
    assert assemble(a, a / 'out').returncode == 0 and assemble(b, b / 'out').returncode == 0
    for s in rec.SOAP:
        assert (a / 'out' / s['file']).read_bytes() == (b / 'out' / s['file']).read_bytes()


def test_each_run_is_logged_with_counts_and_hashes_only(tmp_path):
    store = tmp_path / 'store'
    record_store(store)
    r = assemble(store, store / 'out')
    assert r.returncode == 0, r.stderr
    assert 'Harbourline' not in r.stdout          # no row values on the console
    assemble(store, store / 'out2')
    log = log_of(store)
    assert len(log) == 2 and all(e['run_by'] == 'psa lead' and e['status'] == 'ok' for e in log)
    assert log[0]['captured_window'][0] <= log[0]['captured_window'][1]
    files = log[0]['files']
    assert set(files) == {s['file'] for s in rec.SOAP + rec.RAAS}
    assert files['Get_Customers.json']['tool'] == 'tenant_soap_get' and files['Get_Customers.json']['calls']
    assert files['PSA_Project_Time.json']['bulk_run'] == '900000001'
    assert 'Harbourline' not in (store / 'psa_recordings.jsonl').read_text()


def test_a_refused_run_is_logged_and_run_by_must_be_a_role(tmp_path):
    store = tmp_path / 'store'
    record_store(store)
    r = assemble(store, store / 'out', run_by='Jane Smith')
    assert r.returncode == 2 and 'role' in r.stderr and not (store / 'out').exists()
    e = log_of(store)[-1]
    assert e['status'] == 'refused' and e['run_by'] is None and 'Jane' not in json.dumps(e)
    # a refusal from the store is logged with the role and the reason
    for c in capture.records(str(store)):
        if c['args'].get('operation') == 'Get_Customers' and c['args'].get('cursor'):
            (store / 'calls' / f"{c['key']}.json").unlink()
            break
    r = assemble(store, store / 'out')
    assert r.returncode == 2
    e = log_of(store)[-1]
    assert e['status'] == 'refused' and e['run_by'] == 'psa lead' and 'Get_Customers' in e['reason']


def test_a_missing_or_cut_page_writes_nothing(tmp_path):
    store = tmp_path / 'store'
    record_store(store, per_page=1)
    # drop the last page of the customers
    last = [c for c in capture.records(str(store)) if c['args']['operation'] == 'Get_Customers' and not c['next_cursor']]
    (store / 'calls' / f"{last[0]['key']}.json").unlink()
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'Get_Customers' in r.stderr and not (store / 'out').exists()

    store2 = tmp_path / 'store2'
    record_store(store2, per_page=1)
    c = next(c for c in capture.records(str(store2)) if c['args']['operation'] == 'Get_Projects')
    c['rows'][0] = {}                              # a row the live page cut to fit
    (store2 / 'calls' / f"{c['key']}.json").write_text(json.dumps(c))
    r = assemble(store2, store2 / 'out')
    assert r.returncode == 2 and 'cut' in r.stderr


def test_a_bulk_part_that_differs_from_its_manifest_is_refused(tmp_path):
    store = tmp_path / 'store'
    record_store(store)
    part = store / 'bulk' / '900000001' / 'PSA_Project_Time.0.jsonl.gz'
    with gzip.open(part, 'wb') as f:
        f.write(b'{}\n')
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'differs from its manifest' in r.stderr


def test_payloads_never_go_into_a_repository(tmp_path):
    store = tmp_path / 'store'
    record_store(store)
    r = assemble(store, ROOT / 'blueprint' / 'psa' / 'load' / 'recorded_here')
    assert r.returncode == 2 and 'private store' in r.stderr
    assert not (ROOT / 'blueprint' / 'psa' / 'load' / 'recorded_here').exists()


def test_the_recorder_only_reads(tmp_path):
    """Read only by construction: the plan holds only Get_ SOAP reads and RaaS report items, every one passes the
    capture store's read check, and assemble runs with the network switched off."""
    p = rec.plan('DEMO-UK', '2026-11-01', '2026-11-30')
    for c in p['signed_in_person']['calls']:
        capture.check_read(c['tool'], c['args'])
        assert c['args']['operation'].startswith('Get_')
    for it in p['capture_request']['items']:
        assert set(it) == {'name', 'report', 'params'} and it['report'].startswith(rec.OWNER + '/')
    src = (LOAD / 'record.py').read_text()
    assert not re.search(r'^\s*(import|from)\s+(urllib|http|requests|ssl)\b', src, re.M)
    # assemble switches the network off for its whole run (in a child process, not to disturb other tests)
    code = (f"import importlib.util, socket; spec = importlib.util.spec_from_file_location('r', {str(LOAD / 'record.py')!r}); "
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "with m.no_network():\n    try:\n        socket.create_connection(('example.com', 443))\n    except OSError as e:\n        print('refused', e)")
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
    assert r.stdout.startswith('refused network disabled'), r.stderr


def test_request_and_request_xml_ask_the_same():
    for s in rec.SOAP:
        for k, v in s['request'].items():
            assert f'<wd:{k}>' in s['request_xml'] and f'>{v}</wd:ID>' in s['request_xml']
        if not s['request']:
            assert s['request_xml'] == ''
    # extract.py loads contracts as approved only from this request
    assert next(s for s in rec.SOAP if s['operation'] == 'Get_Customer_Contracts')['request'] == \
        json.loads((PAYLOADS / 'Get_Customer_Contracts.json').read_text())['request']


def test_pages_from_two_recordings_are_refused(tmp_path):
    """A page saved again with other rows (put marks it recaptured_differs) or a page off the cursor chain."""
    store = tmp_path / 'store'
    record_store(store, per_page=1)
    pages = [c for c in capture.records(str(store)) if c['args']['operation'] == 'Get_Projects']
    first, second = next(c for c in pages if not c['args'].get('cursor')), next(c for c in pages if c['args'].get('cursor'))
    env = {'rows': [{'id': '0', 'untrusted_record': second['rows'][0]}], 'returned': 1, 'total': first['total'],
           'next_cursor': first['next_cursor']}
    capture.put(str(store), 'tenant_soap_get', first['args'], env, purpose='psa-025')   # re-saved with another row
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'recaptured_differs' in r.stderr and not (store / 'out').exists()

    store2 = tmp_path / 'store2'
    record_store(store2, per_page=1)
    base = rec.soap_args(next(s for s in rec.SOAP if s['operation'] == 'Get_Projects'))
    orphan = dict(base, cursor=live_cursor('tenant_soap_get', base, 40))     # a page no next_cursor leads to
    capture.put(str(store2), 'tenant_soap_get', orphan, {'rows': [], 'returned': 0, 'total': 1, 'next_cursor': None})
    r = assemble(store2, store2 / 'out')
    assert r.returncode == 2 and 'Get_Projects' in r.stderr and not (store2 / 'out').exists()


def test_a_broken_chain_is_refused_even_when_counts_add_up(tmp_path):
    """The first page points to a page that was never saved, and a page from elsewhere fills the gap in the counts."""
    store = tmp_path / 'store'
    record_store(store, per_page=1)
    pages = [c for c in capture.records(str(store)) if c['args']['operation'] == 'Get_Customers']
    assert len(pages) == 2
    first = next(c for c in pages if not c['args'].get('cursor'))
    first['next_cursor'] = live_cursor('tenant_soap_get', rec.soap_args(rec.SOAP[0]), 7)
    (store / 'calls' / f"{first['key']}.json").write_text(json.dumps(first))
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'Get_Customers' in r.stderr and 'missing' in r.stderr


def test_pages_captured_too_far_apart_are_refused(tmp_path):
    store = tmp_path / 'store'
    record_store(store, per_page=1, captured_at='2026-11-30T06:00:00Z')
    c = next(c for c in capture.records(str(store)) if c['args']['operation'] == 'Get_Customers' and c['args'].get('cursor'))
    c['captured_at'] = '2026-12-02T06:00:00Z'
    (store / 'calls' / f"{c['key']}.json").write_text(json.dumps(c))
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'hours apart' in r.stderr
    assert assemble(store, store / 'out', window_hours='72').returncode == 0


def test_totals_that_do_not_match_are_refused(tmp_path):
    store = tmp_path / 'store'
    record_store(store, per_page=50)
    c = next(c for c in capture.records(str(store)) if c['args']['operation'] == 'Get_Customers')
    c['total'] = c['total'] + 1
    (store / 'calls' / f"{c['key']}.json").write_text(json.dumps(c))
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'different total' in r.stderr


def test_person_route_report_with_a_missing_page_is_refused(tmp_path):
    store = tmp_path / 'store'
    record_store(store, raas_route='person')
    c = next(c for c in capture.records(str(store)) if c['tool'] == 'tenant_run_report')
    c['next_cursor'] = live_cursor('tenant_run_report', c['args'], 1)      # says there is a page 2 that was never saved
    (store / 'calls' / f"{c['key']}.json").write_text(json.dumps(c))
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and c['args']['report'] in r.stderr


def _bulk_run(store, run, status=None, company=None, only=None):
    """Copy run 900000001 as another run, optionally with one report not ok or another company."""
    src = store / 'bulk' / '900000001'
    dst = store / 'bulk' / run
    dst.mkdir()
    m = json.loads((src / 'manifest.json').read_text())
    for it in m['items']:
        for part in it['parts']:
            (dst / part['file']).write_bytes((src / part['file']).read_bytes())
    if only:
        m['items'] = [it for it in m['items'] if it['name'] in only]
    if status:
        m['items'][0]['status'] = status
    if company:
        m['items'][0]['params'] = dict(m['items'][0]['params'], Company=company)
    for it in m['items']:
        it['captured_at'] = '2026-12-01T06:00:00Z'
    (dst / 'manifest.json').write_text(json.dumps(m))


def test_reports_come_from_one_run_and_a_newer_partial_run_is_not_skipped(tmp_path):
    store = tmp_path / 'store'
    record_store(store)
    _bulk_run(store, '900000002', status='partial')
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and '900000002' in r.stderr and '--bulk-run' in r.stderr
    ok = assemble(store, store / 'out', bulk_run='900000001')
    assert ok.returncode == 0, ok.stderr
    assert {v['bulk_run'] for k, v in log_of(store)[-1]['files'].items() if k.startswith('PSA_')} == {'900000001'}

    store2 = tmp_path / 'store2'
    record_store(store2)
    _bulk_run(store2, '900000002', only=['PSA_Project_Time'])            # a newer run with one report only
    r = assemble(store2, store2 / 'out')
    assert r.returncode == 2 and '900000002' in r.stderr


def test_reports_asked_for_different_companies_are_refused(tmp_path):
    store = tmp_path / 'store'
    record_store(store)
    m = json.loads((store / 'bulk' / '900000001' / 'manifest.json').read_text())
    m['items'][1]['params'] = dict(m['items'][1]['params'], Company='DEMO-US')
    (store / 'bulk' / '900000001' / 'manifest.json').write_text(json.dumps(m))
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'different companies' in r.stderr


def test_out_must_be_in_the_private_store_and_links_are_not_followed(tmp_path):
    store = tmp_path / 'priv' / 'store'
    store.parent.mkdir()
    record_store(store)
    elsewhere = tmp_path / 'elsewhere'
    r = assemble(store, elsewhere / 'out', root=tmp_path / 'priv')
    assert r.returncode == 2 and 'private store' in r.stderr and not elsewhere.exists()
    # --out a link that leads out of the private store
    elsewhere.mkdir()
    (tmp_path / 'priv' / 'link').symlink_to(elsewhere, target_is_directory=True)
    r = assemble(store, tmp_path / 'priv' / 'link', root=tmp_path / 'priv')
    assert r.returncode == 2 and not any(elsewhere.iterdir())
    # a payload file that is a link left in --out is not written through
    out = tmp_path / 'priv' / 'out'
    out.mkdir()
    victim = elsewhere / 'victim.json'
    victim.write_text('keep')
    (out / 'Get_Customers.json').symlink_to(victim)
    r = assemble(store, out, root=tmp_path / 'priv')
    assert r.returncode == 2 and victim.read_text() == 'keep'


def test_identical_rows_are_kept():
    rows = [{'a': 1}, {'a': 1}, {'b': 2}]
    assert rec.canon(rows) == [{'a': 1}, {'a': 1}, {'b': 2}]


def test_assemble_switches_the_network_off_when_imported(tmp_path):
    """Code that imports assemble() gets the network switched off while it runs, and back on after."""
    store = tmp_path / 'store'
    record_store(store)
    seen = {}
    real = rec._assemble

    def probe(*a, **k):
        try:
            import socket
            socket.create_connection(('example.com', 443))
        except OSError as e:
            seen['err'] = str(e)
        return real(*a, **k)
    old_roots = os.environ.get('PSA_RECORD_ROOT')
    os.environ['PSA_RECORD_ROOT'] = str(tmp_path)
    try:
        rec._assemble = probe
        rec.assemble(store, store / 'out', 'psa lead')
    finally:
        rec._assemble = real
        if old_roots is None:
            os.environ.pop('PSA_RECORD_ROOT')
        else:
            os.environ['PSA_RECORD_ROOT'] = old_roots
    assert seen['err'].startswith('network disabled')
    import socket
    assert socket.create_connection is not None and 'refuse' not in socket.create_connection.__name__


def test_recaptured_differs_is_sticky_and_the_latest_save_counts_for_the_window(tmp_path):
    """Re-saving a page with other rows and then with the original rows again must not clear the flag, and the
    window is judged on the latest save, not the first one put keeps."""
    store = tmp_path / 'store'
    record_store(store, per_page=1)
    first = next(c for c in capture.records(str(store))
                 if c['args']['operation'] == 'Get_Projects' and not c['args'].get('cursor'))
    orig = {'rows': [{'id': str(i), 'untrusted_record': r} for i, r in enumerate(first['rows'])],
            'returned': first['returned'], 'total': first['total'], 'next_cursor': first['next_cursor']}
    other = dict(orig, rows=[{'id': '0', 'untrusted_record': {'Project_Data': {'Project_ID': 'made-up'}}}])
    capture.put(str(store), 'tenant_soap_get', first['args'], other, captured_at='2026-11-30T07:00:00Z')
    again = capture.put(str(store), 'tenant_soap_get', first['args'], orig, captured_at='2026-12-03T07:00:00Z')
    assert again['recaptured_differs'] is True
    assert again['captured_at'] == '2026-11-30T06:00:00Z' and again['last_captured_at'] == '2026-12-03T07:00:00Z'
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'recaptured_differs' in r.stderr

    # same rows saved again days later: not a difference, but the window sees the late save
    store2 = tmp_path / 'store2'
    record_store(store2, per_page=1)
    c = next(c for c in capture.records(str(store2))
             if c['args']['operation'] == 'Get_Projects' and not c['args'].get('cursor'))
    env = {'rows': [{'id': str(i), 'untrusted_record': r} for i, r in enumerate(c['rows'])],
           'returned': c['returned'], 'total': c['total'], 'next_cursor': c['next_cursor']}
    capture.put(str(store2), 'tenant_soap_get', c['args'], env, captured_at='2026-12-03T07:00:00Z')
    r = assemble(store2, store2 / 'out')
    assert r.returncode == 2 and 'hours apart' in r.stderr


def test_a_malformed_store_is_a_logged_refusal_not_a_traceback(tmp_path):
    store = tmp_path / 'store'
    record_store(store)
    part = next((store / 'bulk' / '900000001').glob('*.jsonl.gz'))
    part.unlink()                                           # a bulk part file gone
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'Traceback' not in r.stderr and 'malformed' in r.stderr
    e = log_of(store)[-1]
    assert e['status'] == 'refused' and 'malformed' in e['reason']
    store2 = tmp_path / 'store2'
    record_store(store2)
    c = next(capture.records(str(store2)))
    del c['args']                                           # a call record missing its args
    (store2 / 'calls' / f"{c['key']}.json").write_text(json.dumps(c))
    r = assemble(store2, store2 / 'out')
    assert r.returncode == 2 and 'Traceback' not in r.stderr and log_of(store2)[-1]['status'] == 'refused'


def test_reports_must_be_captured_in_the_same_sitting_as_the_soap_pages(tmp_path):
    store = tmp_path / 'store'
    record_store(store, captured_at='2026-12-05T06:00:00Z')  # SOAP pages five days after the bulk reports
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'SOAP pages and the reports' in r.stderr
    assert assemble(store, store / 'out', window_hours='200').returncode == 0


def test_person_route_pages_must_share_one_page_size(tmp_path):
    store = tmp_path / 'store'
    record_store(store, raas_route='person')
    r0 = rec.RAAS[0]
    c = next(c for c in capture.records(str(store))
             if c['tool'] == 'tenant_run_report' and c['args']['report'] == r0['report'])
    # the same report split in two pages that were asked with different limits
    rows = c['rows']
    half = max(1, len(rows) // 2)
    (store / 'calls' / f"{c['key']}.json").unlink()
    a1 = dict(c['args'], limit=half)
    a2 = dict(c['args'], limit=half + 1, cursor='made-up-cursor')
    capture.put(str(store), 'tenant_run_report', a1,
                {'rows': [{'id': '0', 'untrusted_record': x} for x in rows[:half]], 'returned': half,
                 'total': len(rows), 'next_cursor': 'made-up-cursor'}, captured_at='2026-11-30T06:00:00Z')
    capture.put(str(store), 'tenant_run_report', a2,
                {'rows': [{'id': '0', 'untrusted_record': x} for x in rows[half:]], 'returned': len(rows) - half,
                 'total': len(rows), 'next_cursor': None}, captured_at='2026-11-30T06:00:00Z')
    r = assemble(store, store / 'out')
    assert r.returncode == 2 and 'page sizes' in r.stderr


def test_run_by_is_one_of_the_roles_and_the_root_override_cannot_be_wide(tmp_path):
    store = tmp_path / 'store'
    record_store(store)
    r = assemble(store, store / 'out', run_by='jane doe')   # lower-case words, but not a role
    assert r.returncode == 2 and 'roles' in r.stderr and 'jane' not in json.dumps(log_of(store)[-1])
    for wide in ('/', str(Path.home())):
        r = assemble(store, store / 'out', root=wide)
        assert r.returncode == 2 and 'too wide' in r.stderr and not (store / 'out').exists()
