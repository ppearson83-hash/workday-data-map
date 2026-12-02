"""INT-016: a build sends no more than the supplier requires."""
import copy as cp, json, os, sys
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import build, minimise, runtime, testdata, validate
from test_security_design import EX, copy

PAPDIS_BLANKED = ['forename2', 'national_insurance_number', 'address3', 'address4', 'country', 'email_address']


def report(name):
    return json.load(open(os.path.join(EX, name, 'out', 'test', 'test_report.json')))


def mapping(name):
    return yaml.safe_load(open(os.path.join(EX, name, 'out', 'mapping.yaml')))


def stops(tmp_path, name, change, *expect, signoff=None):
    d = copy(tmp_path, name, change)
    if signoff is not None:
        open(os.path.join(d, 'signoff.yaml'), 'w').write(yaml.safe_dump(signoff))
    with pytest.raises(build.DecisionMissing) as e:
        build.run(d)
    for x in expect:
        assert x in str(e.value), str(e.value)
    return d


def test_papdis_leaves_optional_fields_blank_and_says_which_changed():
    m, t = mapping('papdis'), report('papdis')
    assert [c['field_id'] for c in t['minimisation']['blanked_by_default']] == PAPDIS_BLANKED
    assert t['minimisation']['status'] == 'pass'
    for r in m['fields']:
        if r['required'] == 'O' and r['source']['kind'] == 'workday':
            assert r.get('send_reason'), r['name']            # every optional field still sent names its reason
        if r['field_id'] in PAPDIS_BLANKED:
            assert r['source'] == {'kind': 'blank', 'minimised': True, 'was': r['source']['was'], 'confidence': 'high'}
    rows = open(os.path.join(EX, 'papdis', 'out', 'test', 'output_runtime.csv')).read().splitlines()
    hdr = rows[0].split(',')
    for fid in ('NationalInsuranceNumber', 'EmailAddress', 'Country'):
        i = hdr.index(fid)
        assert all(r.split(',')[i] == '' for r in rows[1:] if r.count(',') == len(hdr) - 1), fid


def test_every_example_reports_minimisation_and_passes():
    for name in ('papdis', 'scim', 'census'):
        assert report(name)['minimisation']['status'] == 'pass', name
    assert [c['field_id'] for c in report('scim')['minimisation']['blanked_by_default']] == ['employee_number', 'cost_center']


def test_optional_field_sourced_in_decisions_without_a_reason_fails_naming_it(tmp_path):
    def chosen(d):   # an analyst-chosen source (not the concept's) with no reason
        d['fields']['exit_date'] = {'source': {'kind': 'workday', 'table': 'worker', 'column': 'termination_date'}}
    stops(tmp_path, 'papdis', chosen, 'ExitDate (exit_date)', 'send_reason')


def test_empty_reason_is_refused(tmp_path):
    stops(tmp_path, 'papdis', lambda d: d['fields']['title'].update(send_reason='  '), 'Title (title): send_reason is empty')


def test_government_id_with_a_reason_still_needs_sign_off(tmp_path):
    reason = lambda d: d['fields'].update(national_insurance_number={'send_reason': 'Provider matches members by NI number'})
    stops(tmp_path, 'papdis', reason, 'NationalInsuranceNumber', 'gov_id', 'sign-off')
    stops(tmp_path, 'papdis', reason, 'NationalInsuranceNumber', signoff={'sensitive_optional': [{'field': 'title'}]})
    d = copy(tmp_path, 'papdis', reason)
    open(os.path.join(d, 'signoff.yaml'), 'w').write(yaml.safe_dump({'sensitive_optional': [{'field': 'national_insurance_number'}]}))
    build.run(d)
    m = yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml')))
    ni = next(r for r in m['fields'] if r['field_id'] == 'national_insurance_number')
    assert ni['source']['kind'] == 'workday' and ni['class'] == 'gov_id'
    assert 'national_insurance_number' not in [c['field_id'] for c in m['minimised']]


def test_a_reason_alone_keeps_the_resolved_source(tmp_path):
    d = copy(tmp_path, 'papdis', lambda d: d['fields'].update(email_address={'send_reason': 'Provider sends statements by email'}))
    build.run(d)
    m = yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml')))
    em = next(r for r in m['fields'] if r['field_id'] == 'email_address')
    assert em['source']['kind'] == 'workday' and em['send_reason'] == 'Provider sends statements by email'


def _scim_as(fmt_type):
    spec = yaml.safe_load(open(os.path.join(EX, 'scim', 'spec.yaml')))
    m = mapping('scim')
    if fmt_type == 'xml':
        spec['format'] = {'type': 'xml', 'root': 'users'}
        for rec in spec['records']:
            for f in rec['fields']:
                f.pop('json_path', None)
                f['xml_path'] = f['id']
    entries, _ = testdata.generate(m, 3, spec=spec)
    return spec, m, entries


@pytest.mark.parametrize('fmt', ['csv', 'json', 'xml'])
def test_check_reads_the_produced_file_in_every_format(fmt):
    """A field the mapping sends but must be blank is caught in the produced file itself (INT-003 report)."""
    if fmt == 'csv':
        spec, m = yaml.safe_load(open(os.path.join(EX, 'papdis', 'spec.yaml'))), mapping('papdis')
        entries, _ = testdata.generate(m, 3, spec=spec)
        params = yaml.safe_load(open(os.path.join(EX, 'papdis', 'decisions.yaml')))['test_parameters']
        field = 'title'
    else:
        spec, m, entries = _scim_as(fmt)
        params, field = {}, 'title'
    text = runtime.render(spec, m, entries, params)
    assert minimise.report([], validate.validate(spec, text, minimise.must_be_blank(m)))['status'] == 'pass'
    res = validate.validate(spec, text, {(r['id'], field) for r in spec['records'] if any(f['id'] == field for f in r['fields'])})
    rep = minimise.report([], res)
    assert rep['status'] == 'fail' and rep['sent_without_reason'], res
    assert {i['field'] for i in rep['sent_without_reason']} == {next(f['name'] for r in spec['records'] for f in r['fields'] if f['id'] == field)}


def _census(tmp_path, change):
    from test_security_design import copy as cp_ex
    d = cp_ex(tmp_path, 'census')
    spec = yaml.safe_load(open(os.path.join(d, 'spec.yaml')))
    change(spec)
    open(os.path.join(d, 'spec.yaml'), 'w').write(yaml.safe_dump(spec, sort_keys=False))
    return d


def test_blank_check_is_per_record_so_a_header_constant_with_the_same_id_is_not_flagged(tmp_path):
    def change(spec):
        hdr = next(r for r in spec['records'] if r['id'] == 'header')
        det = next(r for r in spec['records'] if r['id'] == 'member')
        n = max(f['seq'] for f in hdr['fields']) + 1
        hdr['fields'].append({'id': 'scheme_ref', 'name': 'Scheme Ref', 'seq': n, 'type': 'string', 'required': 'O', 'value': 'SCH1'})
        m = max(f['seq'] for f in det['fields']) + 1
        det['fields'].append({'id': 'scheme_ref', 'name': 'Member Scheme Ref', 'seq': m, 'type': 'string', 'required': 'O', 'concept': 'person.legal_middle_name'})
    d = _census(tmp_path, change)
    build.run(d)
    t = json.load(open(os.path.join(d, 'out', 'test', 'test_report.json')))
    assert t['minimisation']['status'] == 'pass', t['minimisation']
    assert ('member', 'scheme_ref') in {(c['record'], c['field_id']) for c in t['minimisation']['blanked_by_default']}


def test_an_optional_field_a_trailer_sums_is_still_sent(tmp_path):
    d = _census(tmp_path, lambda spec: [f.update(required='O') for r in spec['records'] for f in r['fields'] if f['id'] == 'annual_salary'])
    build.run(d)
    m = yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml')))
    assert next(r for r in m['fields'] if r['field_id'] == 'annual_salary')['source']['kind'] == 'workday'
