"""INT-028: supplier material reaches a model only through ie.ingest.prepare (the SEC-022 PII gate)."""
import importlib.util, json, os, subprocess, sys
import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import ingest, testdata  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENGINE = os.path.join(ROOT, 'engine')


def planted():
    """The Security module's planted real-looking samples (kept in one place, security/tests/test_pii_gate.py)."""
    spec = importlib.util.spec_from_file_location('pii_gate_tests', os.path.join(ROOT, 'security', 'tests', 'test_pii_gate.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_real_looking_people_never_reach_the_model():
    m = planted()
    for shape in ('CSV', 'JSON', 'XML', 'TEXT'):
        try:
            safe, report = ingest.prepare(getattr(m, shape), shape)
        except ingest.SampleRefused as e:
            safe, report = '', e.report
        seen = safe + json.dumps(report)
        assert report['found'], shape
        for v in m.PLANTED.values():
            assert v not in seen, (shape, 'planted value visible to the model')


def test_synthetic_sample_passes_unchanged():
    text = 'externalId,title\nE10021,Analyst\n'
    assert ingest.prepare(text, 'ok.csv') == (text, {'file': 'ok.csv', 'found': [], 'scrubbed': False,
                                                     'ok': True, 'left_after_scrub': []})


def test_refused_sample_exits_nonzero_without_values(tmp_path):
    m = planted()
    p = tmp_path / 'sample.csv'
    p.write_text(m.CSV)
    r = subprocess.run([sys.executable, '-m', 'ie', 'ingest', str(p)], cwd=ENGINE, capture_output=True, text=True)
    out = r.stdout + r.stderr
    assert all(v not in out for v in m.PLANTED.values())
    if r.returncode == 0:
        assert m.PLANTED['ni'] not in r.stdout and r.stderr        # scrubbed: report shown, values gone
    else:
        assert r.stdout == '' and json.loads(r.stderr)['ok'] is False


def test_fictional_names_cover_the_generator():
    assert testdata.FICTIONAL_NAMES == frozenset(testdata.FIRST + testdata.LAST)
    assert {'QQ', 'example.com', '07700 900'} <= {w for w in ('QQ', 'example.com', '07700 900') if w in testdata.__doc__}
