"""python3 -m pytest engine/tests  (or python3 engine/tests/test_examples.py)
Rebuilds every example and checks: the two build targets agree, the output meets the supplier spec (CSV, JSON or XML,
one report shape), every catalog column the spec relies on still exists, and every artefact is pinned to the map version."""
import copy, gzip, json, os, sys
from decimal import Decimal
import yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from lxml import etree
from ie import build, catalog, decisions, mapver, runtime, testdata, transforms, validate, xslt

EX = os.path.join(os.path.dirname(__file__), '..', 'examples')
EXAMPLES = ('papdis', 'scim', 'census')
# Known, documented spec violations per example. Both come from the synthetic 'Not Known Value' row: a Workday value
# with no supplier code is sent blank and reported as an exception for HR to correct (PAPDIS Gender, SCIM active).
EXPECTED = {'papdis': {('Gender', 'mandatory field is blank')},
            'scim': {('active', 'mandatory field is blank')},
            'census': {('Gender', 'mandatory field is blank')}}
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
    assert r['pattern'] == 'raas_external_pull' and r['summary']['by_kind'] == {'blank': 2, 'workday': 10}   # INT-016: employee_number, cost_center sent blank
    # INT-003: the SCIM JSON output is validated against its spec in the test run
    assert t['validation']['format'] == 'json' and t['validation']['records'] == 6


def test_census():
    r, t = check('census')
    assert r['pattern'] == 'eib_outbound' and t['runtime_vs_xslt'] == 'identical'
    assert t['validation']['format'] == 'csv' and t['validation']['records'] == 6
    lines = open(os.path.join(r['out'], 'test', 'output_runtime.csv'), newline='').read().split('\r\n')[:-1]
    assert lines[0].startswith('H,') and lines[-1].startswith('T,') and all(l.startswith('D,') for l in lines[1:-1])
    details = [l.split(',') for l in lines[1:-1]]
    _, count, total = lines[-1].split(',')
    assert int(count) == len(details) == 6
    assert total == f"{sum(Decimal(d[6]) for d in details):.2f}"


# ---------------------------------------------------------------- INT-004: header and trailer records
def census():
    folder = os.path.join(EX, 'census')
    spec = yaml.safe_load(open(os.path.join(folder, 'spec.yaml')))
    mapping = yaml.safe_load(open(os.path.join(folder, 'out', 'mapping.yaml')))
    params = yaml.safe_load(open(os.path.join(folder, 'decisions.yaml')))['test_parameters']
    xsl = etree.XSLT(etree.parse(os.path.join(folder, 'out', 'build', 'transform.xslt')))
    name = build.report_name(spec)

    def both(entries):
        rt = runtime.render(spec, mapping, entries, params)
        refs = {r['alias']: r['source'].get('reference', False) for r in mapping['fields'] if r['source']['kind'] == 'workday'}
        xo = bytes(xsl(etree.fromstring(testdata.to_xml(entries, refs, name).encode()),
                       **{f'p_{k}': etree.XSLT.strparam(str(v)) for k, v in params.items()})).decode()
        assert xo == rt, 'runtime and XSLT disagree'
        return rt
    return spec, mapping, both


def trailer(text):
    return text.split('\r\n')[-2].split(',')


def test_changing_a_detail_row_changes_the_trailer_in_both_targets():
    spec, mapping, both = census()
    entries, _ = testdata.generate(mapping, 6, spec=spec)
    before = trailer(both(entries))
    entries[2]['annual_salary'] = f"{Decimal(entries[2]['annual_salary']) + Decimal('1000.25'):.2f}"
    after = trailer(both(entries))
    assert Decimal(after[2]) - Decimal(before[2]) == Decimal('1000.25') and after[1] == before[1]
    entries.append(dict(entries[0], employee_id='E99999', annual_salary='50000'))
    added = trailer(both(entries))
    assert added[1] == '7' and Decimal(added[2]) - Decimal(after[2]) == Decimal('50000.00')


def test_large_file_totals_in_both_targets():
    # the XSLT sum must not recurse once per row: libxslt stops at depth 3000
    spec, mapping, both = census()
    entries, _ = testdata.generate(mapping, 5000, spec=spec)
    t = trailer(both(entries))
    assert t[1] == '5000' and t[2] == f"{sum(Decimal(e['annual_salary']) for e in entries):.2f}"


def test_blank_and_unformatted_detail_amounts_total_the_same_in_both_targets():
    spec, mapping, both = census()
    entries, _ = testdata.generate(mapping, 4, spec=spec)
    entries[0]['annual_salary'], entries[1]['annual_salary'] = '', '42000.1'   # blank skipped; 42000.1 written as 42000.10
    text = both(entries)
    assert trailer(text)[2] == f"{sum(Decimal(e['annual_salary']) for e in entries[1:]):.2f}"
    rep = validate.validate(spec, text)
    assert {(i['field'], i['error']) for i in rep['issues']} - {('Gender', 'mandatory field is blank')} == {('AnnualSalary', 'mandatory field is blank')}


def test_validator_catches_a_trailer_that_does_not_match_the_details():
    spec, mapping, both = census()
    entries, _ = testdata.generate(mapping, 3, spec=spec)
    lines = both(entries).split('\r\n')
    t = lines[-2].split(',')
    lines[-2] = ','.join([t[0], '4', f"{Decimal(t[2]) + 1:.2f}"])
    got = {(i['field'], i['error'].split(' does not')[0]) for i in validate.validate(spec, '\r\n'.join(lines))['issues']}
    assert got == {('RecordCount', '4'), ('TotalAnnualSalary', f"{Decimal(t[2]) + 1:.2f}")}


def test_fixed_width_header_and_trailer_agree_in_both_targets():
    spec, mapping, _ = census()
    spec = copy.deepcopy(spec)
    spec['format'] = {'type': 'fixed', 'line_ending': 'crlf'}
    widths = {'record_type': 1, 'policy_number': 12, 'file_date': 8, 'employee_id': 10, 'surname': 20, 'forename': 15,
              'date_of_birth': 8, 'gender': 1, 'annual_salary': 12, 'record_count': 8, 'total_salary': 15}
    for rec in spec['records']:
        for f in rec['fields']:
            f['position'] = {'length': widths[f['id']]}
            if f['id'] in ('annual_salary', 'record_count', 'total_salary'):
                f['pad'] = 'zero'
    entries, refs = testdata.generate(mapping, 5, spec=spec)
    params = yaml.safe_load(open(os.path.join(EX, 'census', 'decisions.yaml')))['test_parameters']
    rt = runtime.render(spec, mapping, entries, params)
    name = build.report_name(spec)
    xsl = etree.XSLT(etree.fromstring(xslt.compile_xslt(spec, mapping, name).encode()))
    xo = bytes(xsl(etree.fromstring(testdata.to_xml(entries, refs, name).encode()),
                   **{f'p_{k}': etree.XSLT.strparam(str(v)) for k, v in params.items()})).decode()
    assert xo == rt
    lines = rt.split('\r\n')[:-1]
    assert [len(l) for l in lines] == [21] + [67] * 5 + [24]
    assert lines[-1][1:9] == '00000005'
    assert Decimal(lines[-1][9:]) == sum(Decimal(l[55:67]) for l in lines[1:-1])


def test_spec_needs_one_detail_record():
    spec, _, _ = census()
    spec = copy.deepcopy(spec)
    spec['records'][1]['occurs'] = 'once'
    try:
        runtime.layout(spec)
        raise AssertionError('expected a failure')
    except ValueError as e:
        assert 'exactly one repeating' in str(e)


# ---------------------------------------------------------------- INT-027: one rounding rule in both targets
NUM_SPEC = {'spec_id': 'num-test', 'format': {'type': 'csv', 'delimiter': ',', 'line_ending': 'lf'},
            'records': [{'id': 'r', 'fields': [{'id': f'd{d}', 'name': f'D{d}', 'seq': i, 'type': 'decimal'}
                                               for i, d in enumerate((0, 2, 3), 1)]}]}
NUM_MAPPING = {'fields': [{'record': 'r', 'field_id': f'd{d}', 'name': f'D{d}', 'seq': i, 'type': 'decimal', 'required': 'O',
                           'alias': 'amount', 'source': {'kind': 'workday'}, 'transform': [{'op': 'number', 'decimals': d}]}
                          for i, d in enumerate((0, 2, 3), 1)]}
NUM_VALUES = ['0.005', '0.015', '0.025', '0.0005', '0.0015', '2.5', '0.5', '1.005', '-0.005', '-0.015', '-0.025', '-2.5',
              '-0.5', '-0.004', '-0.0005', '123456.785', '+5', ' +5 ', '+-5', '++5', '5.', '.5', '-.5', '1e3', '1,000',
              'NaN', 'inf', '', ' ', '-', '+', '0', '-0', '99999999.9995', '1.235', '1.265', '1.1725', '-1.0695',
              '792907269023.', '0.285', '999.995', '007.5', '1234567890123.45', '12345678901234', '123456789012345',
              '1' * 40, '-' + '9' * 40 + '.5', '0.' + '4' * 30 + '5', '0000000000000001.5', '000000000000001.5',
              '\u0663', '\uff15', '\xa05', '1\xa0', '\u20025', '\t7\n', '999999999999999.5']
NUM_VALUES += [f"{s}{i}.{f}" for s in ('', '-') for i in (0, 1, 7, 42, 999, 123456789) for f in
               ('005', '015', '0249', '0251', '9995', '4449', '5', '05', '995', '1725', '0695', '285')]


def test_number_rounding_is_identical_in_both_targets():
    name = 'NUM'
    entries = [{'amount': v} for v in NUM_VALUES]
    rt = runtime.render(NUM_SPEC, NUM_MAPPING, entries)
    xsl = etree.XSLT(etree.fromstring(xslt.compile_xslt(NUM_SPEC, NUM_MAPPING, name).encode()))
    xml = testdata.to_xml(entries, {'amount': False}, name)
    xo = bytes(xsl(etree.fromstring(xml.encode()))).decode()
    # RaaS omits empty values, so '' and ' ' arrive as a missing element; both give blank either way
    assert xo == rt, [(v, a, b) for v, a, b in zip(NUM_VALUES, rt.splitlines(), xo.splitlines()) if a != b]
    got = dict(zip(NUM_VALUES, rt.splitlines()))
    assert got['0.015'] == '0,0.02,0.015' and got['-0.015'] == '0,-0.02,-0.015' and got['-0.005'] == '0,-0.01,-0.005'
    assert got['2.5'].split(',')[0] == '3' and got['-2.5'].split(',')[0] == '-3'     # half away from zero
    assert got['1.235'] == '1,1.24,1.235' and got['1.1725'] == '1,1.17,1.173'      # decimal text, not doubles
    assert got['-0.004'] == '0,0.00,-0.004'                                        # never a negative zero
    assert got['0000000000000001.5'] == '2,1.50,1.500' and got['\u0663'] == got['\xa05'] == ',,'  # ASCII only
    assert got['12345678901234'] == '12345678901234,,' and got['1' * 40] == ',,'   # over 15 digits: blank
    assert got['+5'] == got[' +5 '] == '5,5.00,5.000'                             # one leading '+' is ignored
    assert got['-0'] == '0,0.00,0.000'                                             # never a negative zero
    for bad in ('+-5', '++5', '1e3', '1,000', 'NaN', 'inf', '-', '+'):
        assert got[bad] == ',,', bad                                               # not a number: blank in both


# ---------------------------------------------------------------- INT-013: decision register
def register_with(tmp_path, change):
    reg = yaml.safe_load(open(decisions.REGISTER))
    change(reg['decisions'])
    p = tmp_path / 'register.yaml'
    p.write_text(yaml.safe_dump(reg))
    return str(p)


def build_error(folder, register):
    try:
        build.run(os.path.join(EX, folder), register=register)
    except build.DecisionMissing as e:
        return str(e)
    raise AssertionError('expected the build to stop')


def test_papdis_stops_until_gender_decision_has_owner_and_outcome(tmp_path):
    def blank(ds):
        d = next(d for d in ds if d['id'] == 'DEC-001')
        d['owner'], d['outcome'] = '', ''
    msg = build_error('papdis', register_with(tmp_path, blank))
    assert 'papdis' in msg and 'field Gender' in msg and 'DEC-001' in msg and 'owner or outcome' in msg
    # with the recorded decision (the committed register) the same build passes
    assert built('papdis')[1]['decisions'][0]['decision'] == 'DEC-001'


def test_unmapped_values_without_a_decision_stop_the_build(tmp_path):
    msg = build_error('papdis', register_with(tmp_path, lambda ds: ds.remove(next(d for d in ds if d['id'] == 'DEC-001'))))
    assert 'field Gender' in msg and 'no entry for code set person.gender' in msg


def test_default_on_a_coded_field_needs_a_register_entry_that_allows_it(tmp_path):
    def no_default(ds):
        next(d for d in ds if d['id'] == 'DEC-003')['handling'] = 'exception'
    msg = build_error('papdis', register_with(tmp_path, no_default))
    assert 'field EventCode' in msg and "default() to '0'" in msg and 'DEC-003' in msg


def test_default_decision_does_not_allow_a_value_map_else(tmp_path):
    spec = yaml.safe_load(open(os.path.join(EX, 'papdis', 'spec.yaml')))
    m = {'fields': [{'record': spec['records'][0]['id'], 'field_id': 'event_code', 'name': 'EventCode',
                     'concept': 'pension.enrolment_event_code', 'source': {'kind': 'workday'},
                     'transform': [{'op': 'map', 'values': {'1': '1'}, 'else': '0'}]}]}
    _, problems = decisions.link(spec, m, decisions.load())
    assert any('EventCode' in p and 'must not be recoded' in p for p in problems)


def test_coded_fields_are_never_truncated():
    for name in EXAMPLES:
        spec = yaml.safe_load(open(os.path.join(EX, name, 'spec.yaml')))
        coded = {(r['id'], f['id']) for r in spec['records'] for f in r['fields'] if f.get('allowed')}
        m = yaml.safe_load(open(os.path.join(EX, name, 'out', 'mapping.yaml')))
        for r in m['fields']:
            if (r['record'], r['field_id']) in coded:
                assert not any(o['op'] == 'truncate' for o in r['transform']), (name, r['name'])


def test_malformed_register_entry_is_named(tmp_path):
    try:
        decisions.link({'records': []}, {'fields': []}, [{'id': 'DEC-X', 'handling': 'exception'}])
        raise AssertionError('expected a failure')
    except ValueError as e:
        assert 'DEC-X' in str(e) and 'code_set' in str(e)


def test_value_map_that_lets_an_unmapped_value_through_fails_the_test_stage():
    spec, mapping, _ = census()
    mapping = copy.deepcopy(mapping)
    row = next(r for r in mapping['fields'] if r['field_id'] == 'gender')
    for o in row['transform']:
        o.pop('else', None)                              # pass-through: no recode, so no decision applies
    entries, _ = testdata.generate(mapping, 6, spec=spec)
    rep = validate.validate(spec, runtime.render(spec, mapping, entries, {'policy_number': 'P', 'census_date': '2026-12-01'}))
    # 'Not Known Value' passes through unchanged (coded fields are never truncated) and the spec check rejects it
    assert ('Gender', "value 'Not Known Value' not in allowed codes") in {(i['field'], i['error']) for i in rep['issues']}


def test_second_example_reuses_the_gender_decision_without_its_own_entry():
    dec = yaml.safe_load(open(os.path.join(EX, 'census', 'decisions.yaml')))
    assert 'gender' not in dec['fields']
    _, t = built('census')
    assert [d['decision'] for d in t['decisions'] if d['field'] == 'Gender'] == ['DEC-001']
    m = yaml.safe_load(open(os.path.join(EX, 'census', 'out', 'mapping.yaml')))
    assert next(r for r in m['fields'] if r['field_id'] == 'gender')['decision'] == 'DEC-001'


def test_run_record_counts_people_per_decision_without_names():
    for name in EXAMPLES:
        r, t = built(name)
        for d in t['decisions']:
            assert set(d) == {'decision', 'field', 'handling', 'people_affected'} and isinstance(d['people_affected'], int)
        entries = json.load(open(os.path.join(r['out'], 'test', 'raas_sample.json')))['Report_Entry']
        people = {str(v) for e in entries for k, v in e.items() if 'name' in k or 'id' in k}
        assert not any(p and p in json.dumps(t['decisions']) for p in people)
    assert {d['decision']: d['people_affected'] for d in built('papdis')[1]['decisions']}['DEC-001'] == 1


def test_fdd_lists_each_decision_with_owner_reason_and_date():
    reg = {d['id']: d for d in decisions.load()}
    for name in EXAMPLES:
        fdd = open(os.path.join(built(name)[0]['out'], 'FDD.md')).read()
        for d in built(name)[1]['decisions']:
            row = next(l for l in fdd.splitlines() if l.startswith(f"| {d['decision']} "))
            e = reg[d['decision']]
            assert e['owner'] in row and e['date'] in row and e['reason'].split('.')[0] in row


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


def test_value_maps_match_delivered_reference_values():
    """INT-006: every delivered reference value recorded in knowledge/value_maps_verified.yaml still lands where the file
    says: the mapped code, or blank with the named register decision."""
    v = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), '..', 'knowledge', 'value_maps_verified.yaml')))
    reg = {d['id']: d for d in decisions.load()}
    checked = 0
    for ex in EXAMPLES:
        m = yaml.safe_load(open(os.path.join(EX, ex, 'out', 'mapping.yaml')))
        for r in m['fields']:
            entry = v['maps'].get(r.get('code_set_of') or r.get('concept'))
            if not entry or not any(o['op'] == 'map' for o in r['transform']):
                continue
            for value, lands in entry['delivered_values'].items():
                got = transforms.apply(r['transform'], value)
                if lands.startswith('exception '):
                    dec = reg[lands.split()[1]]
                    assert got == '' and dec['handling'] == 'exception' and r.get('decision') == dec['id'], (ex, value)
                else:
                    assert got == lands, (ex, r['name'], value, got)
                checked += 1
    assert checked == 8                                    # gender in two examples (3 values each), SCIM active (2)
    # pay frequency is a launch parameter: every code the file names must be one PAPDIS allows
    spec = yaml.safe_load(open(os.path.join(EX, 'papdis', 'spec.yaml')))
    allowed = {a['code'] for r in spec['records'] for f in r['fields'] if f['id'] == 'frequency_code' for a in f['allowed']}
    codes = {c for c in v['maps']['payroll.pay_frequency']['delivered_values'].values() if len(c) == 2}
    assert codes and codes <= allowed, codes - allowed
