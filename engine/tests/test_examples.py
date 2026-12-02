"""python3 -m pytest engine/tests  (or python3 engine/tests/test_examples.py)
Rebuilds every example and checks: the two build targets agree, the output meets the supplier spec (CSV, JSON or XML,
one report shape), every catalog column the spec relies on still exists, and every artefact is pinned to the map version."""
import copy, gzip, json, os, sys
import yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import build, catalog, mapver, runtime, validate

EX = os.path.join(os.path.dirname(__file__), '..', 'examples')
EXAMPLES = ('papdis', 'scim')
# Known, documented spec violations per example. Both come from the synthetic 'Not Known Value' row: a Workday value
# with no supplier code is sent blank and reported as an exception for HR to correct (PAPDIS Gender, SCIM active).
EXPECTED = {'papdis': {('Gender', 'mandatory field is blank')},
            'scim': {('active', 'mandatory field is blank')}}
_built = {}


def built(name):
    if name not in _built:
        r = build.run(os.path.join(EX, name))
        _built[name] = (r, json.load(open(os.path.join(r['out'], 'test', 'test_report.json'))))
    return _built[name]


def check(name):
    r, t = built(name)
    assert not t['catalog_check'], f'{name}: ' + '; '.join(
        f"field {c['field']} uses {c['column']} ({c['via']}): {c['error']}" for c in t['catalog_check'])
    assert t['runtime_vs_xslt'] in ('identical', 'n/a (no XSLT for this format)'), t
    got = {(i['field'], i['error']) for i in t['validation']['issues']}
    extra = got - EXPECTED.get(name, set())
    assert not extra, f'{name}: spec violations ' + '; '.join(f'field {f}: {e}' for f, e in sorted(extra))
    return r, t


def test_papdis():
    r, t = check('papdis')
    assert r['pattern'] == 'eib_outbound' and r['add_ons'] == ['document_transformation']
    assert t['validation']['format'] == 'csv' and t['validation']['records'] == 6


def test_scim():
    r, t = check('scim')
    assert r['pattern'] == 'raas_external_pull' and r['summary']['by_kind'] == {'workday': 12}
    # INT-003: the SCIM JSON output is validated against its spec in the test run
    assert t['validation']['format'] == 'json' and t['validation']['records'] == 6


# ---------------------------------------------------------------- INT-012: map version pin
def bundle_version():
    with gzip.open(mapver.BUNDLE) as f:
        return json.load(f)['meta']['map_version']


def test_map_version_pinned_in_every_artefact():
    v = bundle_version()   # what the MCP server reports for this data/ commit (mcp/server.js loadMap().version)
    assert mapver.pin()['map_version'] == v
    assert not mapver.pin()['data_files_not_matching_manifest'], 'data/*.parquet differ from data/manifest.json'
    for name in EXAMPLES:
        out = built(name)[0]['out']
        m = yaml.safe_load(open(os.path.join(out, 'mapping.yaml')))
        assert m['map']['map_version'] == v, name
        for doc in ('FDD.md', 'TDD.md'):
            assert v in open(os.path.join(out, doc)).read(), f'{name}/{doc} does not show {v}'


def test_renamed_catalog_column_names_field_and_example(monkeypatch):
    spec = yaml.safe_load(open(os.path.join(EX, 'papdis', 'spec.yaml')))
    decisions = yaml.safe_load(open(os.path.join(EX, 'papdis', 'decisions.yaml')))
    concepts = yaml.safe_load(open(os.path.join(build.ENGINE, 'knowledge', 'concepts.yaml')))
    real = catalog.column.__wrapped__
    monkeypatch.setattr(catalog, 'column', lambda t, c: None if (t, c) == ('worker', 'employee_id') else real(t, c))
    missing = build.catalog_check(spec, concepts, decisions)
    assert missing and all(m['column'] == 'worker.employee_id' for m in missing)
    field = missing[0]['field']
    assert any(f['name'] == field for f in spec['records'][0]['fields'])
    # and the example test fails with the example and field in the message
    _built['papdis'] = (built('papdis')[0], {**built('papdis')[1], 'catalog_check': missing})
    try:
        check('papdis')
        raise AssertionError('expected a failure')
    except AssertionError as e:
        assert 'papdis' in str(e) and field in str(e) and 'worker.employee_id' in str(e), e
    finally:
        _built.pop('papdis')


# ---------------------------------------------------------------- INT-003: JSON and XML validation
def scim():
    spec = yaml.safe_load(open(os.path.join(EX, 'scim', 'spec.yaml')))
    out = json.load(open(os.path.join(built('scim')[0]['out'], 'test', 'output_runtime.json')))
    return spec, out


def test_json_wrong_field_type_fails_with_field_named():
    spec, out = scim()
    bad = copy.deepcopy(out)
    bad['Resources'][0]['active'] = 'true'                  # string where SCIM says boolean
    bad['Resources'][1]['externalId'] = 10022               # number where SCIM says string
    rep = validate.validate(spec, json.dumps(bad))
    assert rep['status'] == 'fail'
    got = {(i['row'], i['field'], i['error']) for i in rep['issues']}
    assert (1, 'active', 'type string, spec says boolean') in got
    assert (2, 'externalId', 'type integer, spec says string') in got


def test_json_missing_mandatory_and_unknown_field():
    spec, out = scim()
    bad = copy.deepcopy(out)
    del bad['Resources'][0]['userName']
    bad['Resources'][0]['password'] = 'x'                   # not in the spec: also what INT-016 minimisation looks for
    got = {(i['row'], i['field'], i['error']) for i in validate.validate(spec, json.dumps(bad))['issues']}
    assert (1, 'userName', 'mandatory field is blank') in got
    assert (1, 'password', 'field not in spec') in got


def test_json_nested_paths_resolve():
    spec, out = scim()
    found, v = validate.json_get(out['Resources'][0], 'emails[type=work].value')
    assert found and '@' in v
    found, v = validate.json_get(out['Resources'][0], 'urn:ietf:params:scim:schemas:extension:enterprise:2.0:User.manager.value')
    assert found and v


XML_SPEC = {
    'spec_id': 'xml-test', 'format': {'type': 'xml', 'root': 'Employees', 'line_ending': 'lf'},
    'records': [{'id': 'emp', 'xml_element': 'Employee', 'fields': [
        {'id': 'id', 'name': 'EmployeeID', 'seq': 1, 'type': 'string', 'required': 'M', 'max_length': 6},
        {'id': 'first', 'name': 'FirstName', 'seq': 2, 'xml_path': 'Name/First', 'type': 'string', 'required': 'O'},
        {'id': 'start', 'name': 'StartDate', 'seq': 3, 'type': 'date', 'format': 'YYYY-MM-DD', 'required': 'M'},
        {'id': 'hours', 'name': 'Hours', 'seq': 4, 'type': 'decimal', 'required': 'O'},
        {'id': 'active', 'name': 'Active', 'seq': 5, 'type': 'boolean', 'required': 'M'}]}]}
XML_MAPPING = {'fields': [{'record': 'emp', 'field_id': f['id'], 'name': f['name'], 'seq': f['seq'], 'type': f['type'],
                           'required': f['required'], 'alias': f['id'], 'source': {'kind': 'workday'}, 'transform': []}
                          for f in XML_SPEC['records'][0]['fields']]}


def xml_out(**over):
    e = {'id': 'E1', 'first': "Aisha & Co <O'Neill>", 'start': '2024-01-31', 'hours': '37.5', 'active': 'true', **over}
    return runtime.render(XML_SPEC, XML_MAPPING, [e])


def test_xml_runtime_output_is_valid():
    rep = validate.validate(XML_SPEC, xml_out())
    assert rep == {'format': 'xml', 'status': 'pass', 'records': 1, 'issues': []}


def test_xml_wrong_field_type_fails_with_field_named():
    got = {(i['field'], i['error']) for i in validate.validate(XML_SPEC, xml_out(hours='lots', start='31/01/2024', active='yes'))['issues']}
    assert ("Hours", "'lots' is not a decimal") in got
    assert ("StartDate", "'31/01/2024' does not match YYYY-MM-DD") in got
    assert ("Active", "'yes' is not a boolean") in got


def test_xml_refuses_entities():
    evil = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><Employees><Employee><EmployeeID>&e;</EmployeeID></Employee></Employees>'
    rep = validate.validate(XML_SPEC, evil)
    # the external entity is never resolved, so no file content can reach the report
    assert rep['status'] == 'fail' and all('root:' not in json.dumps(i) for i in rep['issues'])


def test_report_shape_is_the_same_for_csv_json_and_xml():
    keys = {'format', 'status', 'records', 'issues'}
    reps = [built('papdis')[1]['validation'], built('scim')[1]['validation'], validate.validate(XML_SPEC, xml_out())]
    assert [r['format'] for r in reps] == ['csv', 'json', 'xml']
    for r in reps:
        assert set(r) == keys, r
        assert all(set(i) == {'row', 'field', 'error'} for i in r['issues'])


if __name__ == '__main__':
    sys.exit(__import__('pytest').main([__file__, '-q']))
