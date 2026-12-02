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


def test_file_name_never_reaches_the_report(tmp_path):
    m = planted()
    p = tmp_path / f"{m.PLANTED['email']}.csv"
    p.write_text(m.CSV)
    r = subprocess.run([sys.executable, '-m', 'ie', 'ingest', str(p)], cwd=ENGINE, capture_output=True, text=True)
    out = r.stdout + r.stderr
    assert r.stderr and all(v not in out for v in m.PLANTED.values())


def test_refusal_sends_nothing(monkeypatch, tmp_path, capsys):
    """When the gate is not ok (values left after scrubbing), prepare raises and the CLI prints only the report."""
    det = ingest._detect()
    bad = {'file': 'sample.csv', 'found': [{'rule': 'ni_number'}], 'scrubbed': True, 'ok': False, 'left_after_scrub': [{'rule': 'ni_number'}]}
    monkeypatch.setattr(ingest, '_detect', lambda: type('D', (), {'gate': staticmethod(lambda t, n: ('UNSAFE TEXT', bad))}))
    with pytest.raises(ingest.SampleRefused) as e:
        ingest.prepare('x', 'sample.csv')
    assert e.value.report is bad and 'UNSAFE' not in str(e.value)
    p = tmp_path / 'sample.csv'
    p.write_text('x')
    assert ingest.main([str(p)]) == 1
    out = capsys.readouterr()
    assert out.out == '' and json.loads(out.err)['ok'] is False and 'UNSAFE' not in out.err
    assert det.gate  # the real module still loads


def test_fictional_names_cover_the_generator():
    m = planted()
    import yaml
    mapping = yaml.safe_load(open(os.path.join(ENGINE, 'examples', 'papdis', 'out', 'mapping.yaml')))
    rows, _ = testdata.generate(mapping, 8)
    keys = ('title', 'forename1', 'forename2', 'surname')
    names = {r[k] for r in rows for k in keys[1:] if r.get(k)}
    assert names and names <= testdata.FICTIONAL_NAMES, names - testdata.FICTIONAL_NAMES
    assert m.PLANTED['first'] not in testdata.FICTIONAL_NAMES
    assert {'QQ', 'example.com', '07700 900'} <= {w for w in ('QQ', 'example.com', '07700 900') if w in testdata.__doc__}
