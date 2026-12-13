"""PSA-025: the recorder turns recorded live reads in the private store into the payloads extract.py reads, and a
replay with no network gives the same staging run as the payloads the recordings came from.

    python -m pytest blueprint/psa/tests/test_psa_record.py -q
No database or network needed: the recorded reads are made from the synthetic PSA load fixture.
"""
import gzip
import hashlib
import importlib.util
import json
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


def record_store(store: Path, per_page=1, raas_route='bulk'):
    for s in rec.SOAP:
        doc = json.loads((PAYLOADS / s['file']).read_text())
        rows = [r for p in doc['pages'] for r in (p['Response_Data'][s['element']]
                if isinstance(p['Response_Data'][s['element']], list) else [p['Response_Data'][s['element']]])]
        rows = list(reversed(rows))  # Workday's order is not the fixture's: the recorder must not care
        pages = [rows[i:i + per_page] for i in range(0, len(rows), per_page)] or [[]]
        for n, page in enumerate(pages):
            args = rec.soap_args(s, cursor=f'c{n}' if n else None)
            env = {'rows': [{'id': str(i), 'untrusted_record': as_live_soap(r)} for i, r in enumerate(page)],
                   'returned': len(page), 'total': len(rows), 'next_cursor': f'c{n + 1}' if n + 1 < len(pages) else None}
            capture.put(str(store), 'tenant_soap_get', args, env, purpose='psa-025')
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
                                                           'params': doc['prompts']}, env, purpose='psa-025')


def extract(payloads, out, synthetic=True):
    cmd = [sys.executable, str(LOAD / 'extract.py'), '--payloads', str(payloads), '--out', str(out),
           '--run-id', 'psa-record-test', '--as-of', AS_OF] + (['--synthetic'] if synthetic else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    m = json.loads((out / 'manifest.json').read_text())
    return {f'{a}.{t}': (e['rows'], e['sha256']) for a, s in m['schemas'].items() for t, e in s['tables'].items()}


def assemble(store, out, **kw):
    r = subprocess.run([sys.executable, str(LOAD / 'record.py'), 'assemble', str(store), '--out', str(out),
                        '--run-by', 'PSA lead (test)', *sum((['--' + k.replace('_', '-'), v] for k, v in kw.items()), [])],
                       capture_output=True, text=True)
    return r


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
    log = [json.loads(x) for x in (store / 'psa_recordings.jsonl').read_text().splitlines()]
    assert len(log) == 2 and all(e['run_by'] == 'PSA lead (test)' for e in log)
    files = log[0]['files']
    assert set(files) == {s['file'] for s in rec.SOAP + rec.RAAS}
    assert files['Get_Customers.json']['tool'] == 'tenant_soap_get' and files['Get_Customers.json']['calls']
    assert files['PSA_Project_Time.json']['bulk_run'] == '900000001'
    assert 'Harbourline' not in (store / 'psa_recordings.jsonl').read_text()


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
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); m.no_network()\n"
            "try:\n    socket.create_connection(('example.com', 443))\nexcept OSError as e:\n    print('refused', e)")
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
