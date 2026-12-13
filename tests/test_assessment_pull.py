"""ASM-023: the gated demo pull, the shaper and the local runner. The tenant here is the synthetic one
(assessment/synthetic.py), dressed the way WQL returns rows and replayed through the connector and security's gate."""
import copy
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'assessment'))
sys.path.insert(0, str(ROOT / 'assessment' / 'connector'))
import connector as cx  # noqa: E402
import demo_pull as dp  # noqa: E402
import run_local  # noqa: E402
import shape  # noqa: E402
import synthetic  # noqa: E402

sys.path.insert(0, str(ROOT / 'security' / 'pull_gate'))
import pull_record as record  # noqa: E402

HOST, TENANT, CLIENT = 'acme-services1.myworkday.com', 'acme_demo7', 'TestClientIdNotReal01'
ENV = {'MIGRATE_SETTINGS': json.dumps({'WORKDAY_SERVICES_HOST': HOST, 'WORKDAY_TENANT_URL': f'https://impl.myworkday.com/{TENANT}',
                                       'WORKDAY_CLIENT_ID': CLIENT}),
       'WORKDAY_MIGRATE_CLIENT_SECRET': 'notreal-test-client-secret-0001', 'WORKDAY_REFRESH_TOKEN': 'notreal-test-refresh-token-0001',
       # the context demo_pull.py insists on (stage 2 of the pull workflow); the tests supply it, there is no switch
       'GITHUB_ACTIONS': 'true', 'GITHUB_WORKFLOW': 'assessment-pull', 'GITHUB_EVENT_NAME': 'workflow_run'}
SECRETS = [v for k, v in ENV.items() if not k.startswith('GITHUB_')]
TODAY = dt.date(2026, 12, 10)
NOW = dt.datetime(2026, 12, 10, 9, 0, tzinfo=dt.timezone.utc)
MAPPING = shape.load_mapping()
TEMPLATE = json.loads((dp.TEMPLATES / 'demo-people.json').read_text())
LABELS = {'F': 'Female', 'M': 'Male'}


def inst(v):
    return {'descriptor': str(v), 'id': f'{abs(hash(str(v))) % 10 ** 8:08x}'}


def wql_row(r):
    """One synthetic worker as the WQL data endpoint returns it: instances, lists, numbers as text, blanks left out."""
    o = {'workdayID': r['id'], 'workersManager': [{'descriptor': 'Synthetic Manager', 'id': r['manager']}] if r['manager'] else [],
         'costCenter': inst(r['org']), 'managementLevel': inst(f"{r['mlevel']} Synthetic level"), 'jobProfile': inst(r['profile']),
         'jobFamily': [inst(r['family'])], 'compensationGrade': inst(r['grade']), 'compensationGradeProfile': inst(r['grade_profile']),
         'compa_Ratio': str(r['compa_ratio']), 'payRangePenetration': str(r['penetration']),
         'totalBasePayAnnualizedInReportingCurrency_Amount': {'currency': 'USD', 'value': str(r['base_pay'])},
         'FTE': str(r['fte']), 'hireDate': r['hire_date'], 'location': inst(r['location'])}
    if r['gender']:
        o['gender'] = inst(LABELS[r['gender']])
    if r['rating'] is not None:
        o['rating_MostRecent'] = inst(f"{r['rating']} - Synthetic rating")
    return o


@pytest.fixture(scope='module')
def raw():
    return [wql_row(r) for r in synthetic.build()[0]]


# ---------------------------------------------------------------- the shaper -------------------------------------

def test_the_mapping_reads_only_named_fields_that_the_plan_and_notice_list(tmp_path):
    plan = cx.planmod.build_plan(TEMPLATE['run']['packs'])
    assert dp.outside_plan(MAPPING, plan) == []
    q = shape.query(MAPPING)
    assert '*' not in q and cx.wql_fields(q) == shape.fields(MAPPING) and q.endswith(' FROM allActiveEmployees')
    assert 'worker' not in shape.fields(MAPPING), 'the worker instance carries the name: the row key is workdayID'
    covers = cx.source_covers(plan)
    assert MAPPING['read_source'] in covers
    for breakit in (lambda m: m['columns'].pop('rating'), lambda m: m['columns']['org'].update(field='a b'),
                    lambda m: m['columns']['org'].update(take='eval'), lambda m: m.update(data_source='x; y')):
        bad = copy.deepcopy(MAPPING)
        breakit(bad)
        f = tmp_path / 'm.json'
        f.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            shape.load_mapping(f)


def test_values_are_taken_by_shape_and_anything_else_is_unknown():
    levels = {'Senior Leader': 2}
    assert shape._leading({'descriptor': '5 Manager', 'id': 'x'}) == 5.0
    assert shape._leading({'descriptor': 'Senior Leader', 'id': 'x'}) is None
    assert shape._leading({'descriptor': 'Senior Leader', 'id': 'x'}, levels) == 2.0
    assert shape._leading('3') == 3.0 and shape._leading(4) == 4.0 and shape._leading(None) is None
    assert shape._fraction('1') == 1.0 and shape._fraction('100') == 1.0 and shape._fraction('50') == 0.5 and shape._fraction('0.6') == 0.6
    assert shape._amount({'currency': 'USD', 'value': '1234.5'}) == 1234.5 and shape._amount('x') is None
    assert shape._instance([{'descriptor': 'A', 'id': 'i1'}, {'descriptor': 'B', 'id': 'i2'}], 'id') == 'i1'
    assert shape._instance([], 'id') is None and shape._instance('text', 'descriptor') is None
    assert shape._date('2019-01-01T00:00:00Z') == '2019-01-01' and shape._date('soon') is None
    assert shape._flag(True) == 1.0 and shape._flag('0') == 0.0 and shape._flag('maybe') is None
    assert shape.source_type('12.5') == 'number held as text' and shape.source_type([{'id': 'x', 'descriptor': 'y'}]) == 'list of instances'
    assert shape.source_type('') is None and shape.source_type([]) is None and shape.source_type({'currency': 'USD', 'value': '1'}) == 'currency amount'


def test_a_synthetic_extract_shapes_into_engine_rows_and_finds_what_was_planted(raw, tmp_path):
    rows, observed = shape.shape(raw, MAPPING)
    want, expected = synthetic.build()
    assert [r['id'] for r in rows] == [w['id'] for w in want]
    for r, w in zip(rows, want):
        for c in shape.COLUMNS:
            if MAPPING['columns'][c]['field'] is None:
                assert r[c] is None, c                    # not read: None, never a guess
            elif c == 'gender':
                assert r[c] == (LABELS[w[c]] if w[c] else None)
            else:
                assert r[c] == w[c], (c, r['id'])
    tsv = tmp_path / 'people.tsv'
    shape.write_tsv(rows, tsv)
    assert tsv.read_text().split('\n')[0].split('\t') == shape.COLUMNS
    res = shape.engine.run_pack(json.loads((ROOT / 'assessment/packs/people.json').read_text()), shape.engine.read_tsv(tsv), '2026-12-01')
    got = {r['id']: r['status'] for r in res['results']}
    differ = {k for k, v in expected.items() if got[k] != v}
    assert differ == {'ASM-JA-03'}, 'only the manager-flag check loses its input (is_manager is not read)'
    assert got['ASM-JA-03'] == 'not_assessable'


def test_missing_fields_become_none_and_every_one_is_in_the_diff_report(raw):
    cut = [{k: v for k, v in r.items() if k not in ('compa_Ratio', 'location')} for r in raw]
    for r in cut[:5]:
        r['managementLevel'] = inst('Unnumbered level')
    cut += [{'costCenter': inst('no id')}, dict(cut[0])]          # a row with no id, and a repeat
    rows, observed = shape.shape(cut, MAPPING)
    assert len(rows) == len(raw) and observed['dropped'] == {'no_id': 1, 'repeated_id': 1}
    assert all(r['compa_ratio'] is None and r['location'] is None for r in rows) and rows[0]['mlevel'] is None
    by = {e['column']: e for e in shape.diff(observed, MAPPING)}
    assert by['compa_ratio']['state'] == by['location']['state'] == by['is_manager']['state'] == 'empty'
    assert 'the tenant returned nothing for this field' in by['compa_ratio']['differs'] and by['is_manager']['differs'] == ['not read']
    assert by['mlevel']['state'] == 'partial' and 'some values could not be converted' in by['mlevel']['differs']
    assert by['base_pay']['source_types'] == ['currency amount'] and by['base_pay']['expected_type'] == 'number'
    assert any('arrives as instance' in d for d in by['grade']['differs'])
    assert by['id']['differs'] == [] and by['hire_date']['differs'] == [] and by['hire_date']['state'] == 'full'
    assert by['gender']['state'] == 'partial' and by['project_span']['optional'] and by['project_span']['state'] == 'empty'
    md = shape.diff_markdown(shape.diff(observed, MAPPING), MAPPING)
    listed = set(re.findall(r'^\| `([a-z_]+)`', md, re.M))
    assert listed == {c for c, e in by.items() if e['differs'] or e['state'] != 'full'} and {'compa_ratio', 'location', 'is_manager'} <= listed
    assert shape.unmapped_labels(cut, MAPPING) == {'mlevel': ['Unnumbered level']}
    rows2, _ = shape.shape(cut, MAPPING, {'mlevel': {'Unnumbered level': 6}})
    assert rows2[0]['mlevel'] == 6.0


def test_the_diff_report_holds_names_and_types_only(raw):
    _, observed = shape.shape(raw, MAPPING)
    entries = shape.diff(observed, MAPPING)
    text = shape.diff_markdown(entries, MAPPING) + json.dumps(entries)
    values = set()
    for r in raw:
        for v in r.values():
            for x in (v if isinstance(v, list) else [v]):
                values |= {str(y) for y in (x.values() if isinstance(x, dict) else [x])}
    values -= {'USD'}
    _, nothing = shape.shape([], MAPPING)
    fixed = shape.diff_markdown(shape.diff(nothing, MAPPING), MAPPING)       # the report's own words, from no rows at all
    leaked = sorted(v for v in values if len(v) > 3 and v in text and v.lower() not in fixed.lower())
    assert not leaked, leaked
    assert not re.search(r'\d{2,}', re.sub(r'ASM-\d+|PSA-\d+|JA-\d+', '', text)), 'no count, pay or date in the report'


# ---------------------------------------------------------------- the local runner -------------------------------

def _store(tmp_path, raw):
    s = tmp_path / 'pulls' / '123'
    (s / 'extract').mkdir(parents=True)
    with open(s / 'extract' / cx.extract_name(MAPPING['read_source']), 'w') as f:
        f.writelines(json.dumps(r) + '\n' for r in raw)
    return s


def test_the_local_runner_refuses_any_path_git_tracks(tmp_path, raw, capsys):
    for inside in (ROOT / 'assessment', ROOT, ROOT / 'tests' / 'fixtures'):
        with pytest.raises(run_local.Refused, match='overlaps the repository'):
            run_local.run(inside)
    other = tmp_path / 'elsewhere'
    other.mkdir()
    subprocess.run(['git', 'init', '-q', str(other)], check=True)
    s = _store(other, raw)
    with pytest.raises(run_local.Refused, match='inside a git work tree'):
        run_local.run(s)
    assert not (s / 'shaped').exists() and not (s / 'results').exists(), 'refused before anything is written'
    pub = tmp_path / 'public' / 'x'
    pub.mkdir(parents=True)
    with pytest.raises(run_local.Refused, match='public'):
        run_local.run(pub)
    with pytest.raises(run_local.Refused, match='does not exist'):
        run_local.run(tmp_path / 'nowhere')
    assert run_local.main([str(ROOT / 'assessment' / 'connector')]) == 1
    assert 'REFUSED' in capsys.readouterr().err
    assert subprocess.run(['git', '-C', str(ROOT), 'status', '--porcelain', '--', 'assessment/shaped', 'assessment/results'],
                          capture_output=True, text=True).stdout == ''


def test_the_local_runner_writes_only_under_the_store_and_prints_names_not_numbers(tmp_path, raw, capsys):
    s = _store(tmp_path, raw)
    before = {p for p in tmp_path.rglob('*')}
    assert run_local.main([str(s)]) == 0
    out = capsys.readouterr().out
    lines = out.strip().split('\n')
    assert all(re.fullmatch(r'wrote [A-Za-z0-9_./-]+|people pack: ok|controls pack: not run: [a-z ,;]+', line) for line in lines), lines
    assert str(len(raw)) not in re.sub(r'snapshot/\S+', '', out)
    new = {p for p in tmp_path.rglob('*')} - before
    assert new and all(s in p.parents for p in new)
    for f in ('shaped/people.tsv', 'results/people.json', 'results/people_report.md', 'diff_report.md', 'diff_report.json',
              'diff_detail.json', 'run_summary.json'):
        assert (s / f).is_file(), f
    snaps = list((s / 'snapshot').iterdir())
    assert len(snaps) == 1 and json.loads((snaps[0] / 'snapshot.json').read_text())['frozen']
    assert run_local.storemod.verify(s / 'snapshot', snaps[0].name) == []
    assert json.loads((s / 'results' / 'people.json').read_text())['population'] == len(raw)
    (s / 'extract' / cx.extract_name(MAPPING['read_source'])).unlink()
    with pytest.raises(run_local.Refused, match='missing'):
        run_local.run(s)


# ---------------------------------------------------------------- the gated run (stage 2) ------------------------

def replay(tmp_path, raw, host=HOST, tenant=TENANT):
    d = tmp_path / 'replay'
    d.mkdir()
    url = cx.wql_url(host.lower(), tenant, shape.query(MAPPING), 0)
    (d / (cx.replay_key('GET', url) + '.json')).write_text(json.dumps({'total': len(raw), 'data': raw}))
    return cx.ReplayTransport(d)


def test_the_committed_template_names_no_tenant_and_no_secret():
    run = TEMPLATE['run']
    assert run['tenant'] == {'host': None, 'name': None} and run['store']['delete_by'] is None and run['run_id'] is None
    assert run['notice'] == {'issued_on': None, 'issuer': None, 'notice_sha256': None}
    for f in sorted(dp.TEMPLATES.glob('*.json')) + [ROOT / '.github/workflows/assessment-pull.yml']:
        t = f.read_text()
        assert not re.search(r'[a-z0-9-]+\.(myworkday|workday)\.com', t), f'{f.name} names a tenant host'
    assert sorted(TEMPLATE['run']['packs']) == sorted(['Org design', 'Job architecture', 'Reward', 'Pay equity', 'Data quality'])


def test_a_request_runs_end_to_end_through_the_gate_with_reads_only(tmp_path, raw):
    t = replay(tmp_path, raw)
    out = tmp_path / 'out'
    code, said = dp.run({'template': 'demo-people', 'reason': 'test'}, '0001-demo-people.json', out, env=ENV, transport=t,
                        today=TODAY, now=lambda: NOW)
    assert code == 0, said
    # reads only: the token call and one GET on the WQL data endpoint of the pinned tenant
    assert [(m, u.split('?')[0]) for m, u in t.requests] == [
        ('POST', f'https://{HOST}/ccx/oauth2/{TENANT}/token'), ('GET', f'https://{HOST}/ccx/api/wql/v1/{TENANT}/data')]
    # the public log: masks first, then names; no host, tenant, client id or row count
    n_masks = sum(line.startswith('::add-mask::') for line in said)
    assert n_masks >= 3 and all(line.startswith('::add-mask::') for line in said[:n_masks])
    assert {f'::add-mask::{HOST}', f'::add-mask::{TENANT}', f'::add-mask::{CLIENT}'} <= set(said)
    rest = '\n'.join(said[n_masks:])
    for secret in (HOST, TENANT, CLIENT, 'acme', str(len(raw)), *SECRETS):
        assert secret not in rest, secret
    assert 'pull complete: wql:any complete' in rest and 'people pack: ok' in rest
    # the gate's inputs, as the runbook lists them, and the signed record under the per-run key
    cfg = json.loads((out / 'run.json').read_text())
    assert cfg['tenant'] == {'host': HOST, 'name': TENANT} and cfg['run_id'] == 'pull-0001-demo-people'
    assert cfg['notice']['issuer'] == 'Project owner (demo tenant)' and cfg['notice']['issued_on'] == TODAY.isoformat()
    assert cfg['store']['delete_by'] == '2027-01-09'
    plan = cx.planmod.build_plan(cfg['packs'])
    granted = cx.gatemod.read_granted(out / 'granted.csv')
    assert {g['domain'] for g in granted} == {d['domain'] for d in plan['domains']} and all(g['permissions'] == ['Get', 'View'] for g in granted)
    assert 'asserted, not exported' in (out / 'granted.README.txt').read_text()
    assert cx.gatemod.preconditions(cfg, cx.gatemod.Credential.from_env(dp.settings(ENV)), granted, TODAY,
                                    (out / 'record_key.txt').read_text().strip(), plan) == []
    rec = json.loads((out / 'pull_record.json').read_text())
    assert record.verify(rec, (out / 'record_key.txt').read_text().strip()) and rec['status'] == 'complete'
    assert [(o['source'], o['rows']) for o in rec['objects']] == [('wql:any', len(raw))]
    assert 'customer makes and keeps their own key' in (out / 'record_key.README.txt').read_text()
    reads = json.loads((out / 'reads.json').read_text())
    assert [r['source'] for r in reads['reads'] if not r.get('skip')] == ['wql:any']
    for f in ('extract/' + cx.extract_name('wql:any'), 'shaped/people.tsv', 'results/people.json', 'diff_report.md', 'notice.md',
              'what-we-read.md', 'pull.log', 'progress.json'):
        assert (out / f).is_file(), f
    assert not (tmp_path / 'out-work').exists() and not (tmp_path / 'out-pull.log').exists()
    for s in SECRETS:
        for f in out.rglob('*'):
            assert f.is_dir() or s not in f.read_text(errors='replace'), f'{f.name} holds a credential'
    # a second, different key each run
    out2 = tmp_path / 'out2'
    dp.run({'template': 'demo-people'}, '0002-demo-people.json', out2, env=ENV, transport=t, today=TODAY, now=lambda: NOW)
    assert (out2 / 'record_key.txt').read_text() != (out / 'record_key.txt').read_text()


def test_the_gate_still_refuses_and_the_log_names_no_tenant(tmp_path, raw):
    # a host that is not a Workday services host: the gate refuses the run file before any request
    env = dict(ENV, MIGRATE_SETTINGS=json.dumps({'WORKDAY_SERVICES_HOST': 'Evil.Example.net', 'WORKDAY_TENANT_URL': f'https://x.example.net/{TENANT}',
                                                 'WORKDAY_CLIENT_ID': CLIENT}))
    t = replay(tmp_path, raw, host='evil.example.net')
    code, said = dp.run({'template': 'demo-people'}, '0003-x.json', tmp_path / 'o1', env=env, transport=t, today=TODAY)
    assert code == 1 and t.requests == [] and any(s.startswith('REFUSED: tenant.host must be a Workday services host') for s in said)
    assert (tmp_path / 'o1' / 'refused.txt').is_file() and not (tmp_path / 'o1' / 'extract').exists()
    # a template that is not on main, or a path, is refused before anything is read
    for name in ('nope', '../demo-people', None):
        code, said = dp.run({'template': name}, '0004-x.json', tmp_path / f'o-{name and name[-4:]}', env=ENV, transport=t, today=TODAY)
        assert code == 1 and t.requests == [] and said[-1].startswith('FAILED: ValueError')
    # a tenant error message is kept out of the log; the request line is shown with the tenant replaced
    class Down:
        requests = []

        def __call__(self, method, url, body=None, headers=None):
            if url.endswith('/token'):
                return {'access_token': 'notreal-test-access-token-0001'}
            raise RuntimeError(f'GET /ccx/api/wql/v1/{TENANT}/data: HTTP 500 (Worker Jane Example could not be read)')
    code, said = dp.run({'template': 'demo-people'}, '0005-x.json', tmp_path / 'o3', env=ENV, transport=Down(), today=TODAY)
    last = said[-1]
    assert code == 1 and last == 'FAILED: RuntimeError: GET /ccx/api/wql/v1/<tenant>/data: HTTP 500'
    assert 'Jane Example' in (tmp_path / 'o3' / 'failed.txt').read_text() and (tmp_path / 'o3' / 'pull.log').is_file()
    failed = list((tmp_path / 'o3').glob('pull_record.failed-*.json'))
    assert len(failed) == 1, 'a failed pull still leaves its signed record'
    # ... and the key that signed it was kept before the pull started, so that record can be verified
    key = (tmp_path / 'o3' / 'record_key.txt').read_text().strip()
    rec = json.loads(failed[0].read_text())
    assert rec['status'] == 'failed' and record.verify(rec, key) and (tmp_path / 'o3' / 'record_key.README.txt').is_file()


def test_the_asserted_grant_runs_only_as_stage_2_of_the_pull_workflow(tmp_path, raw, monkeypatch):
    """The grant is asserted from the plan, which is only honest on the demo tenant: outside the stage 2 workflow run
    the driver refuses before a request, a file or even the output folder exists."""
    for k in ('GITHUB_ACTIONS', 'GITHUB_WORKFLOW', 'GITHUB_EVENT_NAME'):
        monkeypatch.delenv(k, raising=False)
    wrong = [{k: v for k, v in ENV.items() if not k.startswith('GITHUB_')},
             dict(ENV, GITHUB_ACTIONS='false'), dict(ENV, GITHUB_WORKFLOW='capture'), dict(ENV, GITHUB_WORKFLOW='assessment-pull-request'),
             dict(ENV, GITHUB_EVENT_NAME='push'), dict(ENV, GITHUB_EVENT_NAME='workflow_dispatch')]
    t = replay(tmp_path, raw)
    for i, env in enumerate(wrong):
        out = tmp_path / f'no{i}'
        code, said = dp.run({'template': 'demo-people'}, '0007-x.json', out, env=env, transport=t, today=TODAY)
        assert code == 1 and len(said) == 1 and said[0].startswith('REFUSED: demo_pull.py asserts the grant'), said
        assert t.requests == [] and not out.exists()
    # from the command line, with a customer-style environment and no workflow context: the same refusal
    req = tmp_path / '0008-x.json'
    req.write_text('{"template": "demo-people"}')
    for k, v in ENV.items():
        if not k.startswith('GITHUB_'):
            monkeypatch.setenv(k, v)
    assert dp.main([str(req), str(tmp_path / 'cli')]) == 1 and not (tmp_path / 'cli').exists()
    text = Path(dp.__file__).read_text()
    assert 'argparse' not in text and '--' not in re.sub(r'(?m)#.*$', '', text.split('def demo_context')[1]), 'no command-line override'


def test_the_output_folder_is_checked_before_the_first_byte(tmp_path, raw):
    t = replay(tmp_path, raw)
    inside = ROOT / 'assessment' / 'connector' / 'never-written'
    other = tmp_path / 'repo'
    other.mkdir()
    subprocess.run(['git', 'init', '-q', str(other)], check=True)
    for out in (inside, other / 'out', tmp_path / 'public' / 'out'):
        code, said = dp.run({'template': 'demo-people'}, '0009-x.json', out, env=ENV, transport=t, today=TODAY)
        assert code == 1 and said == ['REFUSED: the output folder must be a private folder outside the repository and any git work tree']
        assert t.requests == [] and not out.exists(), out
    assert not inside.exists() and list(other.iterdir()) == [other / '.git']


def test_the_shaper_command_refuses_to_write_where_git_tracks(tmp_path, raw, capsys):
    src = tmp_path / 'extract.jsonl'
    src.write_text(''.join(json.dumps(r) + '\n' for r in raw))
    other = tmp_path / 'repo'
    other.mkdir()
    subprocess.run(['git', 'init', '-q', str(other)], check=True)
    inside = ROOT / 'assessment' / 'people-never-written.tsv'
    for out, report in ((inside, None), (other / 'p.tsv', None), (tmp_path / 'public' / 'p.tsv', None),
                        (tmp_path / 'ok.tsv', ROOT / 'diff-never-written.md'), (tmp_path / 'ok.tsv', other / 'd.md')):
        argv = [str(src), str(out)] + (['--report', str(report)] if report else [])
        assert shape.main(argv) == 1 and 'REFUSED' in capsys.readouterr().err
        assert not out.exists() and not (report and report.exists())
    assert shape.main([str(src), str(tmp_path / 'ok.tsv'), '--report', str(tmp_path / 'd.md')]) == 0
    assert capsys.readouterr().out.strip() == 'wrote ok.tsv and d.md' and (tmp_path / 'ok.tsv').is_file()


def test_a_mapping_that_reads_outside_the_plan_is_refused(tmp_path, raw, monkeypatch):
    bad = copy.deepcopy(MAPPING)
    bad['columns']['org'] = {'field': 'nationalID', 'take': 'text', 'stands_for': 'worker.national_id'}
    monkeypatch.setattr(dp.shapemod, 'load_mapping', lambda p=None: bad)
    t = replay(tmp_path, raw)
    code, said = dp.run({'template': 'demo-people'}, '0006-x.json', tmp_path / 'o', env=ENV, transport=t, today=TODAY)
    assert code == 1 and t.requests == [] and 'REFUSED: the mapping reads fields outside the plan for these packs: org' in said


def test_the_fetch_script_deletes_the_artifact_only_after_the_files_are_stored():
    p = ROOT / 'assessment' / 'connector' / 'fetch_pull.sh'
    t = p.read_text()
    assert subprocess.run(['bash', '-n', str(p)]).returncode == 0
    assert t.index('mv "$tmp/x" "$dest"') < t.index('gh api -X DELETE')
    assert '/mnt/project-files/assessment-pulls' in t and 'rev-parse --show-toplevel' in t and 'set -euo pipefail' in t


# ---------------------------------------------------------------- CONN-004: through the read broker --------------

CONN, PIN = 'c_0123456789ab', 'tp_' + 'B' * 22
BROKER_ENV = {'GITHUB_ACTIONS': 'true', 'GITHUB_WORKFLOW': 'assessment-pull', 'GITHUB_EVENT_NAME': 'workflow_run'}


class FakeBroker:
    """Stands in for tenant_access.broker.Broker: answers wql_data from the synthetic rows, in the pages asked for."""

    def __init__(self, raw, too_large_over=None, stop=False):
        self.raw, self.sent, self.too_large_over, self.stop = raw, [], too_large_over, stop

    def read_json(self, tool, args):
        sys.path.insert(0, str(ROOT))
        from tenant_access.broker import BrokerError, BrokerStop
        self.sent.append((tool, dict(args)))
        if self.stop:
            raise BrokerStop('broker refused: HTTP 403 not_eligible')
        if tool != 'wql_data':
            raise BrokerError(400, 'rule')
        if self.too_large_over and args['limit'] > self.too_large_over:
            raise BrokerError(502, 'too_large')
        return {'total': len(self.raw), 'data': self.raw[args['offset']:args['offset'] + args['limit']]}


def test_a_broker_request_pulls_through_the_gate_with_no_workday_secret(tmp_path, raw, monkeypatch):
    for k in ('MIGRATE_SETTINGS', 'WORKDAY_MIGRATE_CLIENT_SECRET', 'WORKDAY_REFRESH_TOKEN'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(dp, 'settings', lambda env=None: pytest.fail('a broker request read the tenant-write settings'))
    fake = FakeBroker(raw, too_large_over=40)
    t = cx.BrokerTransport(fake, PIN)
    out = tmp_path / 'out'
    code, said = dp.run({'template': 'demo-people', 'connection': CONN, 'pin': PIN}, '0011-demo-people.json', out,
                        env=BROKER_ENV, transport=t, today=TODAY, now=lambda: NOW)
    assert code == 0, said
    # no token call and no Workday host: one gated GET on the stand-in host, sent as broker reads in sub-pages
    assert t.requests == [('GET', f'/ccx/api/wql/v1/{PIN}/data')]
    assert all(tool == 'wql_data' and a['query'] == shape.query(MAPPING) for tool, a in fake.sent)
    assert sum(1 for _, a in fake.sent if a['limit'] <= 40) >= len(raw) // 40, 'a too-large sub-page was halved'
    assert not any(line.startswith('::add-mask::') for line in said), 'nothing to mask: the pin is public'
    cfg = json.loads((out / 'run.json').read_text())
    assert cfg['tenant'] == {'host': 'broker', 'name': PIN} and 'read broker' in cfg['runner']['integration_user']
    rec = json.loads((out / 'pull_record.json').read_text())
    assert record.verify(rec, (out / 'record_key.txt').read_text().strip()) and rec['status'] == 'complete'
    assert [(o['source'], o['rows']) for o in rec['objects']] == [('wql:any', len(raw))]
    assert 'people pack: ok' in '\n'.join(said)


def test_the_broker_route_refuses_what_the_gate_or_the_broker_refuses(tmp_path, raw):
    # a connection without its pin, or a bad pin: refused before anything is read or written
    for i, req in enumerate(({'template': 'demo-people', 'connection': CONN}, {'template': 'demo-people', 'pin': PIN},
                             {'template': 'demo-people', 'connection': CONN, 'pin': 'demo_t1'})):
        fake = FakeBroker(raw)
        code, said = dp.run(req, '0012-x.json', tmp_path / f'r{i}', env=BROKER_ENV, transport=cx.BrokerTransport(fake, PIN), today=TODAY)
        assert code == 1 and said[-1].startswith('REFUSED: a broker request needs both') and fake.sent == []
    # the broker refuses the job (401/403): the pull stops, refused, with no fallback
    fake = FakeBroker(raw, stop=True)
    code, said = dp.run({'template': 'demo-people', 'connection': CONN, 'pin': PIN}, '0013-x.json', tmp_path / 's', env=BROKER_ENV,
                        transport=cx.BrokerTransport(fake, PIN), today=TODAY)
    assert code == 1 and any('read broker refused this job' in s for s in said) and len(fake.sent) == 1
    # the transport sends nothing but the gated WQL GET and a report of the connection's report owner
    t = cx.BrokerTransport(FakeBroker(raw), PIN)
    for method, url in (('POST', f'https://broker/ccx/oauth2/{PIN}/token'), ('POST', f'https://broker/ccx/service/{PIN}/Human_Resources/v45.1'),
                        ('GET', f'https://broker/ccx/api/common/v1/{PIN}/workers'), ('GET', f'https://evil.example/ccx/api/wql/v1/{PIN}/data?query=x&limit=1&offset=0'),
                        ('GET', f'https://broker/ccx/api/wql/v1/tp_{"C" * 22}/data?query=x&limit=1&offset=0'),
                        ('GET', f'https://broker/ccx/service/customreport2/{PIN}/someone/TB_X?format=json'),
                        ('GET', f'https://broker/ccx/api/wql/v1/{PIN}/data?query=x&limit=1&offset=0&extra=1')):
        with pytest.raises(cx.gatemod.PullRefused):
            t(method, url)
    with pytest.raises(cx.gatemod.PullRefused):
        cx.BrokerTransport(FakeBroker(raw), 'demo_t1')
    # the real transport never sends to the stand-in host, and the gate takes the stand-in only with a pin
    with pytest.raises(cx.gatemod.PullRefused):
        cx.HttpTransport()('GET', f'https://broker/ccx/api/wql/v1/{PIN}/data?query=x&limit=1&offset=0')
    cfg = copy.deepcopy(TEMPLATE['run'])
    cfg.update(run_id='pull-x', tenant={'host': 'broker', 'name': 'acme_demo7'})
    cfg['store']['delete_by'] = '2027-01-09'
    with pytest.raises(cx.gatemod.PullRefused, match='tenant pin'):
        cx.gatemod.load_config(cfg)
    # the tenant-write route never uses the broker
    assert dp.broker_route({'template': 'demo-people'}) is None


def test_a_broker_pin_with_a_trailing_newline_is_refused():
    pin = 'tp_' + 'a' * 22
    assert cx.gatemod.BROKER_PIN.fullmatch(pin)
    assert not cx.gatemod.BROKER_PIN.fullmatch(pin + '\n')
