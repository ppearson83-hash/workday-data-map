"""INT-009: inbound direction (supplier -> Workday). Requests validate against the published schema, the load
reconciles to the supplier's record count and control total, and nothing is submitted."""
import ast, copy, json, os, sys
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from lxml import etree
from ie import build, fieldcheck, inbound, pattern, specmodel, tools

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
EX = os.path.join(ENGINE, 'examples', 'time_off_inbound')
SPEC = yaml.safe_load(open(os.path.join(EX, 'spec.yaml')))
DEC = yaml.safe_load(open(os.path.join(EX, 'decisions.yaml')))
OP = inbound.operations()['Absence_Management.Enter_Time_Off']


def sample(spec=SPEC, dec=DEC):
    return inbound.synthetic_supplier_file(spec, dec)


def failed(report):
    return [c['check'] for c in report['checks'] if not c['ok']]


def test_example_builds_a_load_that_validates_and_reconciles():
    r = build.run(EX)
    assert (r['direction'], r['pattern'], r['submitted'], r['ready_for_human_step']) == ('inbound', 'eib_inbound', False, True)
    out = os.path.join(EX, 'out', 'load')
    reqs = sorted(f for f in os.listdir(out) if f.startswith('request_'))
    assert len(reqs) == r['requests'] > 1
    for f in reqs:
        doc = etree.parse(os.path.join(out, f))
        assert errors(doc.getroot()) == [], f
        assert doc.getroot().find(f'{{{inbound.WD}}}Business_Process_Parameters/{{{inbound.WD}}}Auto_Complete').text == 'false'
    ctl = json.load(open(os.path.join(out, 'control.json')))
    assert ctl['submitted'] is False and not failed(ctl)
    assert ctl['rows_in'] == ctl['rows_loaded'] + ctl['rows_rejected'] and ctl['rows_rejected'] >= 1
    assert all('STUDY' in x['reason'] for x in ctl['rejected'])
    t = ctl['control_total']
    assert t['loaded'] == t['requests'] and float(t['loaded']) + float(t['rejected']) == float(t['file'])
    doc = open(os.path.join(EX, 'out', 'LOAD.md')).read()
    assert 'Nothing has been submitted' in doc and 'human step' in doc.lower()


def test_supplier_control_mismatch_stops_the_load():
    text, ctl = sample()
    for key, bad in (('records', ctl['records'] + 1), ('total_hours', '1.25'), ('total_hours', 'abc')):
        _, rep = inbound.load(SPEC, DEC, text, {**ctl, key: bad})
        assert not rep['ready_for_human_step'] and rep['submitted'] is False
        assert len(failed(rep)) == 1
    _, rep = inbound.load(SPEC, DEC, text, {})
    assert not rep['ready_for_human_step']


def test_bad_rows_are_rejected_with_a_reason_and_still_reconcile():
    text, ctl = sample()
    lines = text.split('\r\n')
    hours = [l.split(',')[2] for l in lines[1:] if l]
    cells = lines[1].split(',')
    lines[1] = ','.join([cells[0], '2026-13-40'] + cells[2:])        # impossible date
    cells = lines[2].split(',')
    lines[2] = ','.join(cells[:2] + ['0'] + cells[3:])               # zero hours
    cells = lines[3].split(',')
    lines[3] = ','.join(cells[:3] + ['XYZ'] + cells[4:])             # code the spec doesn't allow
    text = '\r\n'.join(lines)
    from decimal import Decimal
    total = sum(Decimal(h) for h in hours) - Decimal(hours[1])        # row 2 now sends 0 hours
    _, rep = inbound.load(SPEC, DEC, text, {**ctl, 'total_hours': str(total)})
    rows = {x['row']: x['reason'] for x in rep['rejected']}
    assert {1, 2, 3} <= set(rows)
    assert 'date' in rows[1].lower() and 'more than zero' in rows[2] and 'XYZ' in rows[3]
    assert not failed(rep), failed(rep)
    assert Decimal(rep['control_total']['file']) == total


def test_short_rows_blank_lines_and_bad_amounts_are_rejected_not_crashed():
    text, ctl = sample()
    lines = text.split('\r\n')
    lines[1] = ','.join(lines[1].split(',')[:2])                     # too few columns
    lines.insert(2, '')                                              # blank line inside the file
    text = '\r\n'.join(lines)
    _, rep = inbound.load(SPEC, DEC, text, {**ctl, 'records': ctl['records'] + 1})
    assert {1, 2} <= {x['row'] for x in rep['rejected']}
    assert not rep['ready_for_human_step']
    assert any('is a number' in c for c in failed(rep))
    text, ctl = sample()
    lines = text.split('\r\n')
    cells = lines[1].split(',')
    lines[1] = ','.join(cells[:2] + ['abc'] + cells[3:])
    _, rep = inbound.load(SPEC, DEC, '\r\n'.join(lines), ctl)
    assert any('is a number' in c for c in failed(rep))


def test_control_count_must_be_a_whole_number():
    text, ctl = sample()
    n = ctl['records']
    for bad in ('one', n + 0.9, True, None, f'{n}.0', [n]):
        _, rep = inbound.load(SPEC, DEC, text, {**ctl, 'records': bad})
        assert failed(rep) == ['supplier record count = rows in the file'], bad
    for good in (n, str(n), f' {n} '):
        assert not failed(inbound.load(SPEC, DEC, text, {**ctl, 'records': good})[1])


def test_a_second_row_for_the_same_worker_and_day_is_rejected():
    text, ctl = sample()
    lines = text.split('\r\n')
    lines.insert(2, lines[1])
    from decimal import Decimal
    _, rep = inbound.load(SPEC, DEC, '\r\n'.join(lines), {'records': ctl['records'] + 1,
                          'total_hours': str(Decimal(ctl['total_hours']) + Decimal(lines[1].split(',')[2]))})
    assert any(x['row'] == 2 and 'duplicate of row 1' in x['reason'] for x in rep['rejected'])
    assert not failed(rep)


def test_an_empty_or_fully_rejected_file_is_not_ready():
    text, ctl = sample()
    header = text.split('\r\n')[0] + '\r\n'
    _, rep = inbound.load(SPEC, DEC, header, {'records': 0, 'total_hours': '0'})
    assert failed(rep) == ['at least one request to load']
    lines = text.split('\r\n')
    study = [l for l in lines[1:] if l and l.split(',')[3] == 'STUDY']
    assert study
    _, rep = inbound.load(SPEC, DEC, header + '\r\n'.join(study) + '\r\n',
                          {'records': len(study), 'total_hours': str(sum(float(l.split(',')[2]) for l in study))})
    assert failed(rep) == ['at least one request to load']


def test_codes_need_a_value_map_whatever_the_field_type():
    s = copy.deepcopy(SPEC)
    f = next(f for f in s['records'][0]['fields'] if f['id'] == 'absence_code')
    f['type'] = 'string'
    f.pop('allowed')
    d = copy.deepcopy(DEC)
    d['fields']['absence_code']['transform'] = [{'op': 'trim'}]
    with pytest.raises(inbound.LoadRefused, match='value map'):
        inbound.bind(s, OP, d)
    text, ctl = inbound.synthetic_supplier_file(SPEC, DEC)
    _, rep = inbound.load(s, DEC, text.replace(',HOL,', ',WHATEVER,'), ctl)
    assert any('WHATEVER' in x['reason'] for x in rep['rejected'])


def test_header_that_does_not_match_the_spec_stops_the_load():
    text, ctl = sample()
    text = text.replace('EmployeeID', 'EmpID', 1)
    _, rep = inbound.load(SPEC, DEC, text, ctl)
    assert failed(rep) == ['supplier file header and layout match the spec']


def test_mapping_gaps_stop_the_build():
    def broken(change):
        d = copy.deepcopy(DEC)
        change(d)
        with pytest.raises(inbound.LoadRefused):
            inbound.bind(SPEC, OP, d)
    broken(lambda d: d['fields'].pop('absence_code'))                                     # required slot unfilled
    broken(lambda d: d['fields']['absence_code'].update(transform=[{'op': 'trim'}]))         # codes without a value map
    broken(lambda d: d['fields']['absence_code']['transform'][2].update({'else': 'Time_Off_Type_Holiday'}))  # guessing
    broken(lambda d: d['fields']['note'].update(target='worker_id'))                       # slot filled twice
    s = copy.deepcopy(SPEC)
    s['context']['target_operation'] = 'Human_Resources.Hire_Employee'
    with pytest.raises(inbound.LoadRefused, match='target_operation'):
        inbound.operation(s)


def test_inbound_specs_need_a_control_block():
    s = copy.deepcopy(SPEC)
    assert specmodel.validate(s) == []
    s.pop('control')
    assert any('control' in p for p in specmodel.validate(s))
    s = copy.deepcopy(SPEC)
    s['control']['total_of'] = 'nope'
    assert any('total_of' in p for p in specmodel.validate(s))
    out = yaml.safe_load(open(os.path.join(ENGINE, 'examples', 'scim', 'spec.yaml')))
    out['control'] = SPEC['control']
    assert 'control applies to inbound specs only' in specmodel.validate(out)


def errors(r):
    return fieldcheck.check('Absence_Management.Enter_Time_Off', r, OP)


def test_field_list_check_is_strict_about_order_and_reference_types():
    reqs, _ = inbound.load(SPEC, DEC, *sample())
    r = copy.deepcopy(reqs[0])
    assert errors(r) == []
    entry = r.find(f'.//{{{inbound.WD}}}Enter_Time_Off_Entry_Data')
    date = entry.find(f'{{{inbound.WD}}}Date')
    entry.remove(date)
    entry.append(date)                                   # Date after Comment: out of schema order
    assert any('out of order' in e for e in errors(r))
    r = copy.deepcopy(reqs[0])
    r.find(f'.//{{{inbound.WD}}}Worker_Reference/{{{inbound.WD}}}ID').set(f'{{{inbound.WD}}}type', 'Badge_ID')
    assert any("'Badge_ID'" in e for e in errors(r))


def test_field_list_check_catches_wrong_values_paths_and_missing_elements():
    reqs, _ = inbound.load(SPEC, DEC, *sample())
    W = lambda t: f'{{{inbound.WD}}}{t}'
    r = copy.deepcopy(reqs[0])
    r.find(f'.//{W("Date")}').text = '02/11/2026'
    r.find(f'.//{W("Requested")}').text = '7.1234567'         # decimal(9,6): seven places
    assert any('not a date' in e for e in errors(r)) and any('decimal places' in e for e in errors(r))
    r = copy.deepcopy(reqs[0])
    r.find(f'.//{W("Enter_Time_Off_Entry_Data")}').append(etree.Element(W('Hours')))
    assert any('Hours: not an element' in e for e in errors(r))
    r = copy.deepcopy(reqs[0])
    data = r.find(W('Enter_Time_Off_Data'))
    data.remove(data.find(W('Worker_Reference')))
    assert any('Worker_Reference: required element missing' in e for e in errors(r))
    r = copy.deepcopy(reqs[0])
    r.append(copy.deepcopy(r.find(W('Enter_Time_Off_Data'))))
    assert any('allows one' in e for e in errors(r))


def test_fieldcheck_root_namespace_attributes_order_and_text():
    reqs, _ = inbound.load(SPEC, DEC, *sample())
    W = lambda t: f'{{{inbound.WD}}}{t}'
    assert errors(reqs[0]) == []
    r = copy.deepcopy(reqs[0]); r.set(W('version'), 'v44.0')
    assert any('wd:version' in e for e in errors(r))
    r = copy.deepcopy(reqs[0]); r.tag = W('Put_Location_Request')
    assert any('root element' in e for e in errors(r))
    r = copy.deepcopy(reqs[0]); r.find(W('Enter_Time_Off_Data')).set('onclick', 'x')
    assert any('unexpected attribute' in e for e in errors(r))
    r = copy.deepcopy(reqs[0]); r.find(W('Enter_Time_Off_Data')).append(etree.Element('{urn:other}Worker_Reference'))
    assert any('outside the' in e for e in errors(r))
    r = copy.deepcopy(reqs[0]); r.find(f'.//{W("Worker_Reference")}').text = 'stray'
    assert any('text inside a reference' in e for e in errors(r))
    r = copy.deepcopy(reqs[0]); r.find(f'.//{W("Worker_Reference")}/{W("ID")}').tail = 'stray'
    assert any('text inside a reference' in e for e in errors(r))
    r = copy.deepcopy(reqs[0]); d = r.find(W('Enter_Time_Off_Data')); d.text = 'stray'
    assert any('text inside a group element' in e for e in errors(r))
    r = copy.deepcopy(reqs[0]); d = r.find(W('Enter_Time_Off_Data')); w = d.find(W('Worker_Reference')); d.remove(w); d.append(w)
    assert any('out of order' in e for e in errors(r))


def test_decimal_digits_and_scale_are_separate():
    from ie.fieldcheck import value_error
    assert value_error('decimal(9,6)', '1234.5') is None
    assert value_error('decimal(9,6)', '1234.1234567')
    assert value_error('decimal(9,6)', '1234567.123')
    assert value_error('decimal(9,6)', '123.123456') is None
    assert value_error('date', '2026-02-31') and value_error('date', '2026-13-01') and value_error('date', '2026-02-28') is None


def test_no_copied_workday_schema_in_the_engine():
    """INT-035: copied schema slices stay private; the check runs from our own field list."""
    import subprocess
    tracked = subprocess.run(['git', '-C', ENGINE, 'ls-files', '--full-name', '*.xsd', '*.wsdl'], capture_output=True, text=True, check=True).stdout.split()
    assert [p for p in tracked if p != 'engine/ingest/fixtures/group_life.xsd'] == []   # our own synthetic fixture only


def test_inbound_code_never_reaches_a_tenant():
    """Submitting is a human step: the inbound build imports nothing that can make a network call."""
    tree = ast.parse(open(os.path.join(ENGINE, 'ie', 'inbound.py')).read())
    mods = {a.name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {(n.module or '').split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not mods & {'urllib', 'http', 'requests', 'socket', 'httpx', 'subprocess', 'ssl'}


def test_pattern_and_tools_handle_inbound(tmp_path):
    kb = yaml.safe_load(open(os.path.join(ENGINE, 'knowledge', 'patterns.yaml')))
    assert pattern.choose(SPEC, kb)['primary'] == 'eib_inbound'
    s = tools.Session('os:tester', str(tmp_path / 'runs'), str(tmp_path / 'audit.jsonl'))
    a = {'spec': open(os.path.join(EX, 'spec.yaml')).read(), 'decisions': open(os.path.join(EX, 'decisions.yaml')).read()}
    assert s.call('resolve', a)['binding']['time_off_type']['field'] == 'absence_code'
    r = s.call('compile', a)
    assert r['result']['submitted'] is False and 'load/control.json' in r['files']
    for rel in r['files']:
        assert open(os.path.join(r['out'], rel), 'rb').read() == open(os.path.join(EX, 'out', rel), 'rb').read(), rel
