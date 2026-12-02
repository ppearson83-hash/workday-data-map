"""INT-002: machine-readable specs convert to a valid Interface Spec Model; converted PAPDIS and SCIM match the
hand-written specs except for listed differences; nothing reaches an adapter without passing the PII gate."""
import importlib.util, os, shutil, sys
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import adapters, build, ingest, specmodel  # noqa: E402

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(ENGINE)
ING = os.path.join(ENGINE, 'ingest')
CONV = yaml.safe_load(open(os.path.join(ING, 'conversions.yaml')))


@pytest.mark.parametrize('c', CONV, ids=[c['out'] for c in CONV])
def test_conversion_is_valid_and_committed(c):
    spec = adapters.convert(c)
    assert specmodel.validate(spec) == []
    assert open(os.path.join(ING, c['out']), encoding='utf-8').read() == adapters.dump(spec), \
        f"{c['out']} is stale: run `python3 -m ie convert-all` in engine/ and commit"


def test_converted_specs_match_hand_written_except_listed_differences():
    listed = yaml.safe_load(open(os.path.join(ING, 'differences.yaml')))
    compared = 0
    for c in CONV:
        if 'compare_to' not in c:
            continue
        got = adapters.differences(yaml.safe_load(open(os.path.join(ING, c['out']))),
                                   yaml.safe_load(open(os.path.join(ING, c['compare_to']))))
        assert {k: sorted(v) for k, v in got.items()} == {k: sorted(v) for k, v in (listed.get(c['out']) or {}).items()}, c['out']
        compared += 1
    assert compared == 2


def test_hand_written_examples_pass_the_validator():
    for ex in ('papdis', 'scim', 'census'):
        assert specmodel.validate(yaml.safe_load(open(os.path.join(ENGINE, 'examples', ex, 'spec.yaml')))) == []


def planted():
    spec = importlib.util.spec_from_file_location('pii_gate_tests', os.path.join(ROOT, 'security', 'tests', 'test_pii_gate.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_seeded_real_data_is_refused_before_conversion():
    """A field list that carries a pasted sample row (NI number, bank details) is refused outright, not scrubbed."""
    m = planted()
    base = yaml.safe_load(open(os.path.join(ING, 'fixtures', 'papdis_base.yaml')))
    table = open(os.path.join(ING, 'fixtures', 'papdis_fields.csv')).read()
    tainted = table + f"\nExample row: {m.PLANTED['first']} {m.PLANTED['last']}, NI {m.PLANTED['ni']}, " \
                      f"sort code {m.PLANTED['sort']} account {m.PLANTED['account']}\n"
    with pytest.raises(ingest.SampleRefused) as e:
        adapters.from_field_table(tainted, base)
    shown = str(e.value) + repr(e.value.report)
    assert all(v not in shown for v in m.PLANTED.values())
    assert {f['rule'] for f in e.value.report['found']} >= {'ni_number', 'uk_bank'}


def test_unsure_fields_are_marked_and_stop_the_build(tmp_path):
    scim = yaml.safe_load(open(os.path.join(ING, 'out', 'scim.spec.yaml')))
    assert specmodel.unsure(scim) == [('user', 'emails_work_value',
                                       "emails is a list: took the element with type 'work'; check which the supplier means")]
    (tmp_path / 'spec.yaml').write_text(yaml.safe_dump(scim))
    with pytest.raises(build.SpecNotReady, match='marked unsure'):
        build.run(str(tmp_path))


def test_validator_catches_broken_specs():
    s = yaml.safe_load(open(os.path.join(ENGINE, 'examples', 'scim', 'spec.yaml')))
    s['records'][0]['fields'][0]['type'] = 'text'
    s['records'][0]['fields'][1]['required'] = 'Y'
    s['records'][0]['fields'][2]['seq'] = 1
    s['format']['type'] = 'yaml'
    probs = specmodel.validate(s)
    assert any('type must be' in p for p in probs) and any('required must be' in p for p in probs)
    assert any('seq values repeat' in p for p in probs) and any('format.type' in p for p in probs)


def test_xsd_attributes_are_reported_not_dropped():
    gl = yaml.safe_load(open(os.path.join(ING, 'out', 'group_life.spec.yaml')))
    assert 'NOT CONVERTED: Member attributes category' in gl['supplier']['source_notes']
    assert gl['format']['root'] == 'Members' and gl['records'][0]['xml_element'] == 'Member'
