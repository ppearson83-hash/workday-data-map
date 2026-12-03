"""FAB-006: the Tenant health model for a private Fabric workspace.

The workspace items are schema only and checked fresh; the data path runs end to end on a synthetic health store
(health/synthetic_pull.py scored by health/extract.py) and the synthetic activity capture, never on tenant data."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('fabric_health_build', ROOT / 'fabric/health/build.py')
hb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hb)
ACTIVITY = ROOT / 'activity/fixtures/synthetic_capture.json'


@pytest.fixture(scope='module')
def store(tmp_path_factory):
    """Two scored runs of the synthetic pull, marked synthetic so the build may read it in Actions."""
    base = tmp_path_factory.mktemp('health')
    subprocess.run([sys.executable, 'health/synthetic_pull.py', str(base / 'pull')], cwd=ROOT, check=True, capture_output=True)
    for run, at in (('r1', '2026-12-01T06:00:00Z'), ('r2', '2026-12-02T06:00:00Z')):
        subprocess.run([sys.executable, 'health/extract.py', 'score', str(base / 'pull/extract'), str(base / 'pull/reads.json'),
                        str(base / 'store'), '--captured-at', at, '--run-id', run], cwd=ROOT, check=True, capture_output=True)
    (base / 'store/SYNTHETIC').write_text('made up by health/synthetic_pull.py\n')
    return base / 'store'


@pytest.fixture(scope='module')
def load(store, tmp_path_factory):
    out = tmp_path_factory.mktemp('out')
    mp = pytest.MonkeyPatch()
    mp.setenv('GITHUB_ACTIONS', 'true')          # the same path CI takes: allowed only because both inputs are synthetic
    try:
        hb.main(['data', str(store), '--activity', str(ACTIVITY), '--out', str(out), '--load-id', 'synthetic'])
    finally:
        mp.undo()
    return out / 'synthetic'


def table(load, name):
    con = duckdb.connect()
    return con.execute(f"select * from '{load / (name + '.parquet')}'").fetchdf()


def test_the_committed_workspace_is_fresh(tmp_path):
    hb.write_workspace(tmp_path / 'ws')
    assert hb.fb.same_tree(ROOT / 'fabric/health/workspace', tmp_path / 'ws') == []


def test_the_private_workspace_is_separate_from_the_demo_workspace():
    """Its own folder, item names and placeholder ids, and a fabric-cicd environment the demo deploy never uses."""
    assert hb.WS_PLACEHOLDER != hb.fb.WS_PLACEHOLDER and hb.LH_PLACEHOLDER != hb.fb.LH_PLACEHOLDER
    assert {hb.LAKEHOUSE, hb.MODEL} & {hb.fb.LAKEHOUSE, hb.fb.MODEL} == set()
    param = (ROOT / 'fabric/health/workspace/parameter.yml').read_text()
    assert 'private:' in param and 'demo:' not in param
    assert not (ROOT / 'fabric/workspace' / f'{hb.MODEL}.SemanticModel').exists()
    deploy = (ROOT / '.github/workflows/fabric.yml').read_text()
    assert 'fabric/health' not in deploy.split('deploy:')[-1]


def test_every_table_matches_the_spec_and_the_manifest(load):
    m = json.loads((load / 'manifest.json').read_text())
    assert set(m['tables']) == set(hb.SPEC['tables'])
    for t, e in m['tables'].items():
        f = load / e['file']
        assert hb.sha256(f) == e['sha256']
        df = table(load, t)
        assert list(df.columns) == [c[0] for c in hb.SPEC['tables'][t]['columns']]
        assert len(df) == e['rows'] and e['rows'] > 0, t


def test_the_model_shows_each_area_score_and_each_failing_check_with_why_and_what_to_do(load):
    runs, areas = table(load, 'dim_run'), table(load, 'fact_area_score')
    assert sorted(runs.run_id) == ['r1', 'r2']
    assert len(areas) == 2 * len(table(load, 'dim_area'))
    scored = areas.score.dropna()
    assert ((scored >= 300) & (scored <= 850)).all()
    checks, results = table(load, 'dim_check'), table(load, 'fact_check_result')
    assert set(results.check_id) <= set(checks.check_id)          # every result has a catalogue row to explain it
    assert checks.area.notna().all()
    failing = results[results.status.isin(['red', 'amber'])].merge(checks, on='check_id')
    assert len(failing) >= 10                                      # the synthetic pull plants ten findings per run
    assert failing.why_it_matters.notna().all() and failing.next_step.notna().all()
    # the area summary and the results agree on how many checks failed
    for run in ('r1', 'r2'):
        a = areas[areas.run_id == run]
        f = failing[failing.run_id == run]
        assert int(a.red.sum()) == int((f.status == 'red').sum()) and int(a.amber.sum()) == int((f.status == 'amber').sum())


def test_usage_tables_hold_counts_and_no_account_names(load):
    cap = json.loads(ACTIVITY.read_text())
    daily = table(load, 'fact_activity_daily')
    assert daily.events.sum() > 0 and set(daily.channel) <= {'agent', 'person'}
    assert {'delegated', 'signon'} <= set(daily.kind)
    sys.path.insert(0, str(ROOT))
    from activity.build import model
    names = {part for a in model(cap)['timelines'] for part in a.split(' / ')}
    assert names
    for f in load.glob('*.parquet'):
        text = json.dumps(duckdb.connect().execute(f"select * from '{f}'").fetchall(), default=str)
        assert not [n for n in names if n in text], f.name


def test_tenant_data_never_lands_in_a_git_checkout_or_runs_in_actions(store, tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match='inside a git checkout'):
        hb.guard(store, ROOT / 'fabric/health/out')
    (tmp_path / 'repo/.git').mkdir(parents=True)
    with pytest.raises(SystemExit, match='inside a git checkout'):
        hb.guard(store, tmp_path / 'repo/sub')
    real = tmp_path / 'real_store'
    real.mkdir()
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    with pytest.raises(SystemExit, match='GitHub Actions'):
        hb.guard(real, tmp_path / 'out')
    cap = json.loads(ACTIVITY.read_text())
    cap['synthetic'] = False
    (tmp_path / 'cap.json').write_text(json.dumps(cap))
    with pytest.raises(SystemExit, match='GitHub Actions'):
        hb.activity_rows(tmp_path / 'cap.json')


def test_a_load_is_never_overwritten(load):
    with pytest.raises(SystemExit, match='exists'):
        hb.write_data({}, load.parent, 'synthetic')


@pytest.mark.parametrize('change,needle', [
    (lambda s: s['measures'].append(['dim_run', 'Bad', '0', 'MAX ( dim_run[score_typo] )']), 'not a column'),
    (lambda s: s['measures'].append(['dim_run', 'Bad', '0', '[Missing] + 1']), 'not a measure'),
    (lambda s: s['relationships'].append(['fact_area_score', 'nope', 'dim_area', 'area']), 'not in the model'),
])
def test_the_build_refuses_a_bad_model_spec(change, needle, monkeypatch, tmp_path):
    bad = json.loads(json.dumps(hb.SPEC))
    change(bad)
    monkeypatch.setattr(hb, 'SPEC', bad)
    with pytest.raises(SystemExit, match=needle):
        hb.write_workspace(tmp_path / 'ws')


def test_rows_that_do_not_match_the_spec_are_refused(tmp_path):
    with pytest.raises(SystemExit, match='do not match'):
        hb.write_data({'dim_area': [{'area': 'x'}]}, tmp_path, 'bad')


def test_the_newest_run_is_picked_by_a_unique_order_even_when_two_runs_share_a_read_time(store, tmp_path):
    """Two snapshots replayed from one store can have the same extracted_at; run_order still tells them apart."""
    s2 = tmp_path / 'store'
    import shutil
    shutil.copytree(store, s2)
    for f in (s2 / 'snapshots').glob('*.json'):
        doc = json.loads(f.read_text())
        doc['snapshot']['extracted_at'] = '2026-12-02T06:00:00Z'
        f.write_text(json.dumps(doc))
    runs = hb.health_rows(s2)['dim_run']
    assert sorted(r['run_order'] for r in runs) == [1, 2]
    assert max(runs, key=lambda r: r['run_order'])['run_id'] == 'r2'      # later as_of wins, then run_id
    for t, name, fmt, expr in hb.SPEC['measures']:
        assert 'extracted_at' not in expr, name


def test_a_health_only_load_leaves_the_usage_tables_out(store, tmp_path):
    hb.main(['data', str(store), '--out', str(tmp_path), '--load-id', 'h'])
    m = json.loads((tmp_path / 'h/manifest.json').read_text())
    assert set(m['tables']) == set(hb.HEALTH_TABLES)
    nb = (ROOT / 'fabric/health/workspace/LoadHealth.Notebook/notebook-content.py').read_text()
    assert 'got - set(HEALTH) not in (set(), set(USAGE))' in nb


def test_dates_and_times_load_as_utc_types(load):
    con = duckdb.connect()
    kinds = dict(con.execute(f"select column_name, column_type from (describe select * from '{load / 'dim_run.parquet'}')").fetchall())
    assert kinds['as_of'] == 'DATE' and kinds['extracted_at'] == 'TIMESTAMP WITH TIME ZONE'
    assert hb.utc_day('2026-12-01T20:00:00-08:00') == '2026-12-02'
    assert hb.utc_day('2026-12-01T20:00:00Z') == '2026-12-01'
