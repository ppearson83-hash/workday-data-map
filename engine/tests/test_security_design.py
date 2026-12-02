"""SEC-023: least-privilege security design per generated integration; the build fails when a control is missing."""
import json, os, shutil, sys, tempfile
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import build, security

EX = os.path.join(os.path.dirname(__file__), '..', 'examples')
OUTBOUND = ('papdis', 'scim', 'census')


def copy(tmp_path, name, change=None):
    from pathlib import Path
    d = Path(tempfile.mkdtemp(dir=tmp_path)) / name
    d.mkdir()
    shutil.copy(os.path.join(EX, name, 'spec.yaml'), d / 'spec.yaml')
    dec = yaml.safe_load(open(os.path.join(EX, name, 'decisions.yaml')))
    if change:
        change(dec)
    (d / 'decisions.yaml').write_text(yaml.safe_dump(dec, sort_keys=False))
    return str(d)


def stops(tmp_path, name, change, *expect):
    with pytest.raises(build.SpecNotReady) as e:
        build.run(copy(tmp_path, name, change))
    for x in expect:
        assert x in str(e.value), str(e.value)


@pytest.mark.parametrize('name', OUTBOUND)
def test_every_sent_field_has_one_class_and_a_domain(name):
    m = yaml.safe_load(open(os.path.join(EX, name, 'out', 'mapping.yaml')))
    for f in m['fields']:
        if f['source']['kind'] == 'blank':
            assert f['class'] is None
            continue
        assert f['class'] in security.CLASSES, f['name']
        if f['source']['kind'] == 'workday':
            assert f.get('security_domain') and f['security_domain'] != 'None', f['name']


@pytest.mark.parametrize('name', OUTBOUND)
def test_summary_lists_domains_classes_recipient_transport_and_owners(name):
    s = json.load(open(os.path.join(EX, name, 'out', 'security', 'summary.json')))
    for k in ('domains', 'classes_sent', 'recipient', 'transport', 'owners', 'exceptions', 'group', 'highest_class'):
        assert s.get(k) is not None, k
    assert s['permission'] == 'Get only' and all(d['permission'] == 'Get' for d in s['domains'])
    assert s['owners']['integration_owner'] and s['owners']['data_owner']
    sent = {f['name'] for f in s['fields']}
    covered = {x for d in s['domains'] for x in d['fields']}
    assert covered == {f['name'] for f in s['fields'] if f['source'] == 'workday'} <= sent
    for d in s['domains']:
        if d['columns_per_mapped_field'] is not None and d['columns_per_mapped_field'] > security.EXPOSURE_RATIO:
            assert 'warning' in d and d['warning'] in s['warnings']
        else:
            assert 'warning' not in d


@pytest.mark.parametrize('name', OUTBOUND)
def test_domain_set_is_no_larger_than_one_domain_per_resolved_domain(name):
    s = json.load(open(os.path.join(EX, name, 'out', 'security', 'summary.json')))
    m = yaml.safe_load(open(os.path.join(EX, name, 'out', 'mapping.yaml')))
    resolved = {f['source'].get('domain') for f in m['fields'] if f['source']['kind'] == 'workday' and f['source'].get('domain')}
    dec = yaml.safe_load(open(os.path.join(EX, name, 'decisions.yaml')))
    named = {(v.get('security') or {}).get('domain') for v in (dec.get('fields') or {}).values()} - {None}
    inputs = sum(len(f['source'].get('also_reads') or []) for f in m['fields'] if f['source']['kind'] == 'workday')
    assert len(s['domains']) <= len(resolved | named) + inputs   # a calculated field's other inputs may add a domain
    for f in m['fields']:
        if f['source']['kind'] == 'workday' and f['source'].get('table'):
            assert f['security_domain'] in security.candidates(f['source'])


def test_least_sensitive_data_domain_wins_a_tie():
    s = json.load(open(os.path.join(EX, 'scim', 'out', 'security', 'summary.json')))
    assert not any(d['domain'] in ('Global Payroll System',) for d in s['domains'])
    assert s['highest_class'] == 'contact'
    c = json.load(open(os.path.join(EX, 'census', 'out', 'security', 'summary.json')))
    assert all(d['domain'].startswith(security.DATA_DOMAINS) for d in c['domains'])


def test_no_security_block_stops_the_build(tmp_path):
    stops(tmp_path, 'papdis', lambda d: d.pop('security'), 'security.group.type', 'payload encryption', 'key owner',
          'owners.integration_owner', 'owners.data_owner')


def test_file_transport_needs_encryption_and_key_owner(tmp_path):
    def plain(d):
        d['security']['transport'] = {'encryption': 'none', 'key_owner': 'Payroll systems lead'}
    stops(tmp_path, 'census', plain, 'payload encryption')
    stops(tmp_path, 'census', lambda d: d['security']['transport'].pop('key_owner'), 'key owner')
    stops(tmp_path, 'scim', lambda d: d['security']['transport'].pop('credential_owner'), 'credential owner')


def test_group_and_exceptions_need_their_reasons(tmp_path):
    stops(tmp_path, 'scim', lambda d: d['security']['group'].pop('reason'), 'unconstrained without a reason')
    stops(tmp_path, 'census', lambda d: d['security']['group'].pop('scope'), 'constrained but has no scope')
    stops(tmp_path, 'papdis', lambda d: d['security']['exceptions'][0].pop('rotation'), 'password expiry off', 'missing rotation')


def test_field_without_a_domain_or_class_stops_the_build(tmp_path):
    custom = {'kind': 'workday', 'calculated_field': 'UK Pension Enrolment > Assessment Category (custom object)'}
    stops(tmp_path, 'papdis', lambda d: d['fields']['assessment_code'].update(source=custom), 'AssessmentCode: no security domain')
    stops(tmp_path, 'papdis', lambda d: d['fields']['assessment_code'].update(
        source=custom, security={'domain': 'Custom Object: UK Pension Enrolment'}),
          "Custom Object: UK Pension Enrolment' is not in the sensitivity crosswalk")


def test_a_decision_may_raise_a_class_but_never_lower_it(tmp_path):
    def lower(d):
        d['fields'].setdefault('birth_date', {})['security'] = {'class': 'public'}
    stops(tmp_path, 'papdis', lower, 'lowers the class from special_category to public')
    def raise_(d):
        d['fields'].setdefault('forename', {})['security'] = {'class': 'contact'}
    r = build.run(copy(tmp_path, 'census', raise_))
    m = yaml.safe_load(open(os.path.join(r['out'], 'mapping.yaml')))
    assert next(f for f in m['fields'] if f['field_id'] == 'forename')['class'] == 'contact'


def test_tdd_shows_the_design():
    t = open(os.path.join(EX, 'papdis', 'out', 'TDD.md')).read()
    assert 'Get** only' in t and 'constrained' in t and 'Rotate the ISU password' in t and '⚠' in t
    assert 'password expiry off, UI sessions disabled' not in t


def test_a_domain_override_must_secure_the_column(tmp_path):
    def swap(d):
        d['fields'].setdefault('birth_date', {})['security'] = {'domain': 'Public Reporting Items'}
    stops(tmp_path, 'papdis', swap, "names domain 'Public Reporting Items', which does not secure")


def test_aggregates_follow_a_raised_class_and_their_own_record(tmp_path):
    def raise_salary(d):
        d['fields'].setdefault('annual_salary', {})['security'] = {'class': 'bank'}
    r = build.run(copy(tmp_path, 'census', raise_salary))
    m = yaml.safe_load(open(os.path.join(r['out'], 'mapping.yaml')))
    cls = {f['field_id']: f['class'] for f in m['fields']}
    assert cls['annual_salary'] == 'bank' and cls['total_salary'] == 'bank' and cls['record_count'] == 'internal'
    def lower_total(d):
        d['fields'].setdefault('total_salary', {})['security'] = {'class': 'public'}
    r = build.run(copy(tmp_path, 'census', lower_total))
    m = yaml.safe_load(open(os.path.join(r['out'], 'mapping.yaml')))
    assert next(f for f in m['fields'] if f['field_id'] == 'total_salary')['class'] == 'employment'


def test_unknown_transport_method_stops_the_build(tmp_path):
    from ie import security
    spec = yaml.safe_load(open(os.path.join(EX, 'census', 'spec.yaml')))
    dec = yaml.safe_load(open(os.path.join(EX, 'census', 'decisions.yaml')))
    m = yaml.safe_load(open(os.path.join(EX, 'census', 'out', 'mapping.yaml')))
    for method in ('ftps', 'SFTP', None):
        spec['transport']['method'] = method
        with pytest.raises(security.SecurityIncomplete, match='is not one the security design knows'):
            security.design(spec, m, dec, 'x')


def test_blank_or_wrong_typed_owners_and_exceptions_stop_the_build(tmp_path):
    stops(tmp_path, 'census', lambda d: d['security']['transport'].update(key_owner='  '), 'key owner')
    stops(tmp_path, 'census', lambda d: d['security']['owners'].update(data_owner={'name': 'x'}), 'owners.data_owner')
    stops(tmp_path, 'census', lambda d: d['security'].update(exceptions=['ISU password expiry off']), 'must be a mapping')
    stops(tmp_path, 'census', lambda d: d['security'].update(exceptions={'setting': 'x'}), 'must be a list')
    stops(tmp_path, 'census', lambda d: d['security'].pop('exceptions'), 'must be a list')
    stops(tmp_path, 'census', lambda d: d['security'].update(exceptions=[]), 'no_exceptions_reason')
    def none_with_reason(d):
        d['security'].update(exceptions=[], no_exceptions_reason='ISU password expires and is rotated by the integration owner')
    assert build.run(copy(tmp_path, 'census', none_with_reason))['out']


def test_exposure_counts_table_level_grants():
    from ie import security
    # Home Address secures the whole address table at table level, not only its column-level grants.
    n_address = security.catalog.con().execute("select count(*) from columns where table_name = 'address'").fetchone()[0]
    assert security.exposure('Person Data: Home Address') >= n_address
