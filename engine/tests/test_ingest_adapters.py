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
        want = {f: {k: [v['converted'], v['hand']] for k, v in kv.items()} for f, kv in (listed.get(c['out']) or {}).items()}
        assert got == want, c['out']
        assert all(v['why'] for kv in (listed.get(c['out']) or {}).values() for v in kv.values())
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
    assert 'NOT CONVERTED: attributes category' in gl['supplier']['source_notes']
    assert gl['format']['root'] == 'Members' and gl['records'][0]['xml_element'] == 'Member'


B = {'spec_id': 't', 'supplier': {'name': 'x'}, 'direction': 'outbound', 'format': {}}
XS = '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:t="urn:t" targetNamespace="urn:t">%s</xs:schema>'
WRAP = '<xs:element name="Ms"><xs:complexType><xs:sequence><xs:element name="Member" maxOccurs="unbounded">%s</xs:element></xs:sequence></xs:complexType></xs:element>'


def oa(schemas):
    return adapters.from_openapi(yaml.safe_dump({'openapi': '3.1.0', 'components': {'schemas': schemas}}), 'A', B)


def test_nothing_is_dropped_silently():
    """Review cases: every supplier field either converts or is marked unsure; unconvertible shapes stop with a reason."""
    f = oa({'A': {'allOf': [{'type': 'object', 'properties': {'z': {'type': 'string'}}}],
                  'properties': {'m': {'type': 'object', 'additionalProperties': True}, 'n': {'type': ['string', 'null']}}}})
    got = {x['json_path']: x for x in f['records'][0]['fields']}
    assert set(got) == {'z', 'm', 'n'} and got['m']['unsure'] and got['n']['type'] == 'string'
    for bad in ({'A': {'type': 'object', 'properties': {'s': {'$ref': '#/components/schemas/A'}}}}, {'A': {'type': 'object'}}):
        with pytest.raises(adapters.InvalidSpec):
            oa(bad)
    body = ('<xs:complexType name="Base"><xs:sequence><xs:element name="Id" type="xs:int"/></xs:sequence></xs:complexType>'
            '<xs:group name="G"><xs:sequence><xs:element name="GX" type="xs:string"/></xs:sequence></xs:group>'
            '<xs:element name="Ref1" type="xs:int"/><xs:simpleType name="string"><xs:restriction base="xs:string">'
            '<xs:maxLength value="3"/></xs:restriction></xs:simpleType>'
            + WRAP % ('<xs:complexType><xs:complexContent><xs:extension base="t:Base"><xs:sequence><xs:element ref="t:Ref1"/>'
                      '<xs:group ref="t:G"/><xs:choice><xs:element name="C1" type="xs:string"/><xs:element name="C2" type="xs:string"/>'
                      '</xs:choice><xs:sequence minOccurs="0"><xs:element name="S" type="xs:string"/></xs:sequence><xs:element name="Amt">'
                      '<xs:complexType><xs:simpleContent><xs:extension base="xs:decimal"><xs:attribute name="cur" type="xs:string"/>'
                      '</xs:extension></xs:simpleContent></xs:complexType></xs:element></xs:sequence></xs:extension>'
                      '</xs:complexContent></xs:complexType>'))
    s = adapters.from_xsd(XS % body, 'Member', B)
    got = {x['xml_path']: x for x in s['records'][0]['fields']}
    assert list(got) == ['Id', 'Ref1', 'GX', 'C1', 'C2', 'S', 'Amt']
    assert got['Id']['type'] == got['Ref1']['type'] == 'integer' and 'max_length' not in got['GX']
    assert got['C1']['required'] == got['S']['required'] == 'O' and got['C1']['unsure'] and got['Amt']['type'] == 'decimal'
    assert 'NOT CONVERTED' not in (s['supplier'].get('source_notes') or '')    # cur belongs to Amt, which is marked
    with pytest.raises(adapters.InvalidSpec):
        adapters.from_xsd(XS % ('<xs:complexType name="R"><xs:sequence><xs:element name="Kid" type="t:R" minOccurs="0"/>'
                                '</xs:sequence></xs:complexType>' + WRAP.replace('maxOccurs="unbounded">%s', 'maxOccurs="unbounded" type="t:R">')), 'Member', B)


def test_field_table_code_lists_and_gaps():
    t = lambda av, hdr='Field Name,Status,Type,Allowed Values': adapters.from_field_table(f'{hdr}\nX,M,Code,"{av}"\n', B)['records'][0]['fields'][0]
    assert [a['code'] for a in t('M;F;U')['allowed']] == ['M', 'F', 'U']
    assert [a['code'] for a in t('A, B, C')['allowed']] == ['A', 'B', 'C']
    assert t('Y=Yes, N=No')['allowed'] == [{'code': 'Y', 'meaning': 'Yes'}, {'code': 'N', 'meaning': 'No'}]
    assert 'no status column' in adapters.from_field_table('Field Name,Type\nX,Text\n', B)['records'][0]['fields'][0]['unsure']
    fx = adapters.from_field_table('Field Name,Status,Type,Length\nX,M,Text,5\n', {**B, 'format': {'type': 'fixed'}})
    assert 'start' in fx['records'][0]['fields'][0]['unsure']
    with pytest.raises(adapters.InvalidSpec, match='no header row'):
        adapters.from_field_table('a,b\n1,2\n', B)
