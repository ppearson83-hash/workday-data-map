"""HR-010: the period payroll export file (examples/payroll_export_xero, ie/payroll_export.py).

Three parts:
- without a database: the spec against Xero's published schema extract, the schema check itself, JSON numbers, and
  the hand-off contract;
- with Postgres (PGHOST): every test of blueprint/core/tests/test_payroll_export.py again, with the real engine
  making each file (the `maker` fixture below replaces that file's stand-in), so the core's plan, lock, delta and
  rerun are proved against the bytes the engine writes;
- then the checks of those files: the provider's schema, control totals counted from the bytes, byte-identical
  reruns, the export report.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest engine/tests/test_payroll_export_file.py -q
"""
import copy, hashlib, json, os, re, subprocess, sys, uuid
from decimal import Decimal
import pytest
import yaml

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ENGINE)
sys.path.insert(0, os.path.join(os.path.dirname(ENGINE), 'blueprint', 'core', 'tests'))
from ie import build, decisions, money, payroll_export, runtime, specmodel, validate   # noqa: E402
import test_payroll_export as core_tests   # noqa: E402
from test_payroll_export import *   # noqa: E402,F401,F403  (the core's tests and fixtures: w, out, state)
from test_payroll_export import FROM, TO   # noqa: E402

EXAMPLE = os.path.join(ENGINE, 'examples', 'payroll_export_xero')
SPEC = yaml.safe_load(open(os.path.join(EXAMPLE, 'spec.yaml')))
MAPPING = yaml.safe_load(open(os.path.join(EXAMPLE, 'out', 'mapping.yaml')))
EXTRACT = json.load(open(os.path.join(ENGINE, 'schemas', 'xero', 'payroll-uk.extract.json')))
CAL, RATE = '00000000-0000-4000-8000-0000000000c1', '00000000-0000-4000-8000-0000000000e1'
PARAMS = {'company_code': 'DEMO-SYN', 'period_end': '2031-03-31', 'export_version': '1', 'payroll_calendar_id': CAL, 'earnings_rate_id': RATE}
needs_db = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
pytestmark = []   # not the core file's module-wide skip: the first tests here need no database
for _name in [n for n in dir(core_tests) if n.startswith('test_')]:
    globals()[_name] = needs_db(getattr(core_tests, _name))


def engine(*args, ok=True):
    r = subprocess.run([sys.executable, '-m', *args], cwd=ENGINE, capture_output=True, text=True)
    assert (r.returncode == 0) == ok, r.stdout + r.stderr
    return r


def make(plan, folder, reissue=False):
    """The plan as run inputs, the file from the spec and mapping (refused unless it validates against the provider's
    schema and ties to the control figures), and its sha256 from payroll-export-verify."""
    work = os.path.join(folder, f"v{plan['export']['version']}-{uuid.uuid4().hex[:6]}")
    os.makedirs(work)
    json.dump(plan, open(os.path.join(work, 'plan.json'), 'w'))
    engine('ie', 'payroll-export', os.path.join(work, 'plan.json'), work, '--payroll-calendar-id', CAL, '--earnings-rate-id', RATE)
    path = os.path.join(work, 'payroll.json')
    extra = ['--reissue-by', 'Test Payroll Admin', '--reissue-reason', 'rerun of the recorded file'] if reissue else []
    engine('ie.run_integration', EXAMPLE, os.path.join(work, 'entries.json'), '--params', os.path.join(work, 'params.yaml'),
           '--control', os.path.join(work, 'control.json'), '--runs', os.path.join(folder, 'runs'), '--synthetic', '-o', path, *extra)
    made = json.loads(engine('ie', 'payroll-export-verify', os.path.join(work, 'plan.json'), path).stdout)
    assert made['file_sha256'] == hashlib.sha256(open(path, 'rb').read()).hexdigest()
    return {**made, 'path': path, 'work': work}


@pytest.fixture(scope='module')
def maker():
    return make


def by_number(path):
    return {e['employment']['employeeNumber']: e for e in json.load(open(path))['employees']}


def person(i=0, **over):
    return {'employee_number': f'W9{i:04d}', 'first_name': 'Aisha', 'last_name': 'Patel', 'date_of_birth': '1990-04-02',
            'legal_sex': 'Female', 'email': f'person{i}@example.com', 'start_date': '2029-01-08', 'end_date': '',
            'annual_salary': '41000.00', 'salary_effective_from': '2030-04-01', 'payment_type': 'Salary', **over}


def plan_doc(people=None, **export):
    people = [dict(p, change='new') for p in (people or [person(0), person(1, start_date='2031-03-03'), person(2, end_date='2031-03-21')])]
    total = format(sum(float(p['annual_salary'] or 0) for p in people), '.2f')
    return {'export': {'company_code': 'DEMO-SYN', 'period_start': '2031-03-01', 'period_end': '2031-03-31', 'version': 1,
                       'kind': 'full', 'content_sha256': 'a' * 64, 'recorded_file_sha256': None, **export},
            'control': {'employee_count': len(people), 'starters': sum('2031-03-01' <= p['start_date'] <= '2031-03-31' for p in people),
                        'leavers': sum(p['end_date'] != '' for p in people), 'total_base_pay': total, 'currency': 'GBP'},
            'file': {'lines': len(people), 'total_base_pay': total}, 'employees': people, 'removed': [], 'next_period': [],
            'exceptions': [], 'blocked': False, 'reasons': []}


# --------------------------------------------------------------------------------------------------------------- no database
def test_the_spec_is_valid_and_every_field_is_a_property_of_the_published_schema():
    assert specmodel.validate(SPEC) == []
    js = SPEC['format']['json_schema']
    assert hashlib.sha256(open(os.path.join(ENGINE, 'schemas', js['file']), 'rb').read()).hexdigest() == js['sha256']
    assert EXTRACT['source']['licence'] == 'MIT' and EXTRACT['source']['version'] == SPEC['supplier']['version']
    assert EXTRACT['source']['commit'] in SPEC['supplier']['source_url']
    kinds = {'string': 'string', 'enum': 'string', 'date': 'string', 'decimal': 'number'}
    for f in runtime.layout(SPEC)[1]['fields']:
        part, prop = f['json_path'].split('.')
        assert f['name'] == f['json_path']
        p = EXTRACT['$defs'][js['parts'][part]]['properties'][prop]    # the property exists, with Xero's name
        assert p['type'] == kinds[f['type']], f['id']
        assert (p.get('format') == 'date') == (f['type'] == 'date'), f['id']
        if f['type'] == 'enum':
            assert sorted(a['code'] for a in f['allowed']) == sorted(p['enum']), f['id']
        need = prop in EXTRACT['$defs'][js['parts'][part]].get('required', [])
        assert (f['required'] == 'M') >= need, f"{f['id']}: Xero requires it"
    # Everything Xero requires is either a field of the spec or named as not held.
    sent = {f['json_path'] for f in runtime.layout(SPEC)[1]['fields']}
    for part, comp in js['parts'].items():
        for prop in EXTRACT['$defs'][comp]['required']:
            assert (f'{part}.{prop}' in sent) != (f'{part}.{prop}' in js['not_held']), f'{part}.{prop}'
    assert [p.split('.')[1] for p in js['not_held']] == list(payroll_export.NOT_HELD)
    # No bank, ID or address field in this slice.
    assert not any(k in p.lower() for p in sent for k in ('bank', 'nationalinsurance', 'address'))


def test_the_gender_field_follows_the_decision_register():
    row = next(r for r in MAPPING['fields'] if r['field_id'] == 'gender')
    assert row['decision'] == 'DEC-001' and row['source'] == {'kind': 'input', 'key': 'legal_sex'} or row['source']['kind'] == 'input'
    entries = [person(0), person(1, legal_sex='X'), person(2, legal_sex=''), person(3, legal_sex='Male')]
    text = runtime.render(SPEC, MAPPING, entries, PARAMS)
    assert [e['employee']['gender'] for e in json.loads(text)['employees']] == ['F', '', '', 'M']
    assert decisions.exception_cells(MAPPING, entries) == {(2, 'employee.gender'), (3, 'employee.gender')}
    assert decisions.affected(MAPPING, {('employee', 'gender'): next(d for d in decisions.load() if d['id'] == 'DEC-001')}, entries)[0]['people_affected'] == 2


def test_a_record_is_checked_against_the_published_schema_and_what_hr_does_not_hold_is_counted():
    good = runtime.render(SPEC, MAPPING, [person(0), person(1)], PARAMS)
    rep = validate.validate(SPEC, good)
    assert rep['status'] == 'pass' and rep['issues'] == []
    assert rep['schema']['not_held'] == {'employee.address': 2, 'employee.title': 2, 'employment.niCategories': 2,
                                         'salaryAndWages.numberOfUnitsPerWeek': 2}
    doc = json.loads(good)
    assert doc['employees'][0]['salaryAndWages']['annualSalary'] == 41000.0   # a JSON number, as the schema types it
    # Faults the spec's own checks cannot see, found by the schema: a wrong type, a bad uuid, a missing required part.
    bad = copy.deepcopy(doc)
    bad['employees'][0]['employment']['payrollCalendarID'] = 'calendar-1'
    del bad['employees'][1]['salaryAndWages']['earningsRateID']
    bad['employees'][1]['employee']['dateOfBirth'] = '1990-02-30'
    errs = {(i['row'], i['field'], i['error']) for i in validate.validate(SPEC, json.dumps(bad))['issues']}
    assert (1, 'employment.payrollCalendarID', 'schema Employment: fails format') in errs
    assert (2, 'employee.dateOfBirth', 'schema Employee: fails format') in errs
    assert any(r == 2 and f == 'salaryAndWages.earningsRateID' for r, f, _ in errs)
    assert not any('1990' in e or 'calendar-1' in e for _, _, e in errs)     # messages never quote a value
    # A required property that is not on the not-held list is an issue, not a count.
    strict = copy.deepcopy(SPEC)
    strict['format']['json_schema']['not_held'] = ['employee.title']
    rep = validate.validate(strict, good)
    assert rep['status'] == 'fail' and rep['schema']['not_held'] == {'employee.title': 2}
    assert {(i['field'], i['error']) for i in rep['issues']} == {
        ('employee.address', 'schema Employee: required property is missing'),
        ('employment.niCategories', 'schema Employment: required property is missing'),
        ('salaryAndWages.numberOfUnitsPerWeek', 'schema SalaryAndWage: required property is missing')}
    # A changed or missing schema file is an error, never a skipped check.
    wrong = copy.deepcopy(SPEC)
    wrong['format']['json_schema']['sha256'] = '0' * 64
    with pytest.raises(ValueError, match='does not match the sha256'):
        validate.validate(wrong, good)
    assert any('json_schema' in p for p in specmodel.validate({**SPEC, 'format': {**SPEC['format'], 'json_schema': {'file': 'x'}}}))


def test_the_hand_off_is_recounted_and_refused_whole_when_it_does_not_tie():
    entries, params, control, report = payroll_export.read(plan_doc(), CAL, RATE)
    assert len(entries) == 3 and 'change' not in entries[0] and params['export_version'] == '1'
    assert control == {'source': 'payroll_export', 'ref': 'DEMO-SYN 2031-03-31 v1', 'lines': 3, 'totals': {'annual_salary': '123000.00'}}
    assert report['control_totals'] == {'employee_count': 3, 'starters': 1, 'leavers': 1, 'total_base_pay': '123000.00', 'currency': 'GBP'}
    assert money.validate_spec(SPEC) == [] and money.read_control.__name__     # the money block accepts the source
    md = payroll_export.report_md(report)
    assert 'Employees: 3' in md and 'Aisha' not in md and '41000' not in md and 'title, address, niCategories, numberOfUnitsPerWeek' in md

    def refused(doc, *args):
        with pytest.raises(payroll_export.PlanRefused) as e:
            payroll_export.read(doc, *(args or (CAL, RATE)))
        assert 'Aisha' not in str(e.value) and '41000' not in str(e.value)
        return str(e.value)
    d = plan_doc(); d['control']['starters'] = 2
    assert 'counted from the employee records differ from control' in refused(d)
    d = plan_doc(); d['control']['total_base_pay'] = '123000.01'
    assert 'differ from control' in refused(d)
    d = plan_doc(); d['file']['lines'] = 2
    assert 'file.lines and file.total_base_pay are not the count' in refused(d)
    d = plan_doc(); d['employees'][1]['employee_number'] = d['employees'][0]['employee_number']
    assert 'repeats an earlier employee' in refused(d)
    d = plan_doc(); d['blocked'] = True; d['reasons'] = ['2 employee(s) have no date of birth']
    assert 'the plan is blocked' in refused(d)
    assert 'recorded_file_sha256' in refused(plan_doc(kind='rerun'))
    assert 'must be a uuid' in refused(plan_doc(), 'calendar', RATE)
    d = plan_doc(); d['employees'] = []
    assert 'employees is empty' in refused(d)
    # A delta carries the period's totals and only the changed records: the file figures tie, the totals need not.
    d = plan_doc([person(1)], kind='delta', version=2)
    d['employees'][0]['change'] = 'changed'
    d['control'] = plan_doc()['control']
    _, _, control, report = payroll_export.read(d, CAL, RATE)
    assert control['lines'] == 1 and report['changes'] == [{'employee_number': 'W90001', 'change': 'changed'}]


def test_amounts_are_written_into_the_file_digit_for_digit_never_through_a_float():
    """money.py: an amount is exact decimal text. The JSON number in the file has the digits the record had."""
    big = '9007199254740.99'                       # the most digits the decimal transform lets through (15)
    entries = [person(0, annual_salary='52500.00'), person(1, annual_salary=big), person(2, annual_salary='0.10')]
    text = runtime.render(SPEC, MAPPING, entries, PARAMS)
    assert re.findall(r'"annualSalary": (\S+?),?\n', text) == ['52500.00', big, '0.10']
    assert '52500.0,' not in text and '"52500.00"' not in text
    doc = json.loads(text, parse_float=Decimal)    # still one JSON document, and the same every time
    assert [str(e['salaryAndWages']['annualSalary']) for e in doc['employees']] == ['52500.00', big, '0.10']
    assert runtime.render(SPEC, MAPPING, entries, PARAMS) == text
    assert validate.validate(SPEC, text)['status'] == 'pass'
    # What is not a plain JSON number stays text for the validator to report; text that looks like a mark stays text.
    for odd in ('052500.00', '1e3', '52,500.00', '.5', '5.', '+5', ''):
        assert runtime.json_number('decimal', odd) == odd and not isinstance(runtime.json_number('decimal', odd), runtime.JsonNumber)
    assert not isinstance(runtime.json_number('integer', '007'), runtime.JsonNumber)
    # The writer itself has no float in it: a value no binary float holds comes out as it went in.
    wide = '90071992547409.93'
    assert repr(float(wide)) != wide and runtime.json_dumps([runtime.json_number('decimal', wide)]) == f'[{wide}]'
    assert runtime.json_dumps({'a': runtime.json_number('integer', '12'), 'b': runtime.json_number('decimal', '-3.50'),
                               'c': '3.50', 'd': 'x"3.50"', 'e': [runtime.json_number('decimal', '7.000')]}) \
        == '{"a": 12, "b": -3.50, "c": "3.50", "d": "x\\"3.50\\"", "e": [7.000]}'


def test_run_refuses_a_file_that_fails_the_schema_but_not_a_decision_exception(tmp_path):
    def run_with(people):
        work = tmp_path / uuid.uuid4().hex[:6]
        work.mkdir()
        doc = plan_doc(people)
        (work / 'plan.json').write_text(json.dumps(doc))
        engine('ie', 'payroll-export', str(work / 'plan.json'), str(work), '--payroll-calendar-id', CAL, '--earnings-rate-id', RATE)
        r = subprocess.run([sys.executable, '-m', 'ie.run_integration', EXAMPLE, str(work / 'entries.json'), '--params', str(work / 'params.yaml'),
                            '--control', str(work / 'control.json'), '--runs', str(tmp_path / f'runs-{work.name}'), '--synthetic',
                            '-o', str(work / 'payroll.json')], cwd=ENGINE, capture_output=True, text=True)
        return r, (work / 'payroll.json').exists()
    r, written = run_with([person(0), person(1, legal_sex='X')])
    assert r.returncode == 0 and written, r.stderr                 # DEC-001: sent blank, listed, not a fault of the file
    r, written = run_with([person(0), person(1, date_of_birth='')])
    assert r.returncode == 3 and not written and 'fails its schema or spec checks' in r.stderr and 'employee.dateOfBirth' in r.stderr
    assert 'Aisha' not in r.stderr


def test_the_example_builds_with_the_decision_and_masks_dates_of_birth():
    rep = json.load(open(os.path.join(EXAMPLE, 'out', 'test', 'test_report.json')))
    assert rep['decisions'] == [{'decision': 'DEC-001', 'field': 'employee.gender', 'handling': 'exception', 'people_affected': 1}]
    assert [(i['field'], i['error']) for i in rep['validation']['issues']] == [('employee.gender', 'mandatory field is blank')]
    assert rep['money']['status'] == 'released' and rep['masked']['values'] > 0
    out = json.load(open(os.path.join(EXAMPLE, 'out', 'test', 'output_runtime.json')))
    assert all(set(e['employee']['dateOfBirth'][:8]) == {'*'} for e in out['employees'])
    assert build.resolved_mapping(SPEC, yaml.safe_load(open(os.path.join(EXAMPLE, 'decisions.yaml'))))[0]['fields']


# --------------------------------------------------------------------------------------------------------------- the files the core's tests made
@needs_db
def test_the_blocked_plan_is_refused_by_the_engine_too(state, out):
    json.dump(state['blocked_plan'], open(os.path.join(out, 'blocked.json'), 'w'))
    r = engine('ie', 'payroll-export', os.path.join(out, 'blocked.json'), os.path.join(out, 'blocked'),
               '--payroll-calendar-id', CAL, '--earnings-rate-id', RATE, ok=False)
    assert r.returncode == 3 and 'the plan is blocked' in r.stderr and 'Demo' not in r.stderr
    assert not os.path.exists(os.path.join(out, 'blocked', 'entries.json'))


@needs_db
def test_the_full_file_validates_against_the_provider_schema_and_carries_the_control_totals(state):
    p, made = state['plan1'], state['v1']
    f, n = by_number(made['path']), state['n']
    # Control totals counted from the file's bytes are the record's, which are the people analytics totals.
    assert len(f) == n == p['control']['employee_count']
    assert sum(1 for e in f.values() if FROM <= e['employment']['startDate'] <= TO) == p['control']['starters'] == 1
    assert sum(1 for e in f.values() if 'endDate' in e['employee']) == p['control']['leavers'] == 1
    assert f"{sum(round(e['salaryAndWages']['annualSalary'] * 100) for e in f.values()) / 100:.2f}" == p['control']['total_base_pay']
    assert f['W00048']['employee']['endDate'] == '2031-03-21'
    assert f['W00047']['salaryAndWages'] == {'annualSalary': 51000.0, 'effectiveFrom': '2031-03-10', 'paymentType': 'Salary',
                                             'status': 'Active', 'earningsRateID': RATE}
    assert f['W00046']['salaryAndWages']['annualSalary'] != 47000.0        # the April rise is not in the March file
    # The provider's published schema: one cell fails, as decision DEC-001 records (legal sex X, sent blank).
    rep = validate.validate(SPEC, open(made['path']).read())
    assert rep['issues'] == [{'row': list(f).index('W00045') + 1, 'field': 'employee.gender', 'error': 'mandatory field is blank'}]
    assert f['W00045']['employee']['gender'] == ''
    assert rep['schema']['not_held'] == {'employee.address': n, 'employee.title': n, 'employment.niCategories': n,
                                         'salaryAndWages.numberOfUnitsPerWeek': n}
    # The export report: control totals, the next-period section, exceptions; no names and no individual pay.
    report = json.load(open(os.path.join(made['work'], 'report.json')))
    md = open(os.path.join(made['work'], 'report.md')).read()
    assert report['control_totals'] == p['control'] and report['export']['kind'] == 'full'
    assert {'employee_number': 'W00046', 'change': 'pay_change', 'effective_date': '2031-04-15'} in report['next_period']
    assert '- W00046: pay_change from 2031-04-15' in md and 'W00045' in md
    assert 'Demo' not in md and 'Rowan' not in md and '51000' not in md
    # The engine's run record ties the file to the export record's figures (INT-017).
    runs = os.path.join(os.path.dirname(made['work']), 'runs')
    recs = [json.load(open(os.path.join(d, x))) for d, _, names in os.walk(runs) for x in names if x.endswith('.json')]
    first = next(r for r in recs if r['source']['ref'].endswith(' v1') and not r.get('reissue'))
    assert first['status'] == 'cleared' and first['source']['lines'] == n and first['source']['totals'] == {'annual_salary': p['file']['total_base_pay']}


@needs_db
def test_the_rerun_file_is_byte_identical_and_a_different_file_is_refused(state, out):
    a, b = open(state['v1']['path'], 'rb').read(), open(state['rerun1']['path'], 'rb').read()
    assert a == b and state['rerun1']['file_sha256'] == state['v1']['file_sha256']
    # A file that is not the recorded one is refused by the verify step.
    plan = os.path.join(state['rerun1']['work'], 'plan.json')
    other = os.path.join(out, 'other.json')
    open(other, 'wb').write(b + b'\n')
    r = engine('ie', 'payroll-export-verify', plan, other, ok=False)
    assert r.returncode == 3 and 'sha256 differs' in r.stderr
    # A second file for the same version without a named re-issue is refused by the money block (INT-017).
    work = os.path.join(out, 'twice')
    os.makedirs(work)
    engine('ie', 'payroll-export', plan, work, '--payroll-calendar-id', CAL, '--earnings-rate-id', RATE)
    r = engine('ie.run_integration', EXAMPLE, os.path.join(work, 'entries.json'), '--params', os.path.join(work, 'params.yaml'),
               '--control', os.path.join(work, 'control.json'), '--runs', os.path.join(out, 'runs'), '--synthetic',
               '-o', os.path.join(work, 'payroll.json'), ok=False)
    assert r.returncode == 3 and not os.path.exists(os.path.join(work, 'payroll.json'))


@needs_db
def test_the_delta_file_holds_only_the_corrected_employee(state):
    f = by_number(state['v2']['path'])
    assert list(f) == ['W00047'] and f['W00047']['salaryAndWages']['annualSalary'] == 52500.0
    report = json.load(open(os.path.join(state['v2']['work'], 'report.json')))
    assert report['changes'] == [{'employee_number': 'W00047', 'change': 'changed'}] and report['this_file']['employee_records'] == 1
    assert report['control_totals'] == state['plan2']['control']
    assert validate.validate(SPEC, open(state['v2']['path']).read())['issues'] == []
