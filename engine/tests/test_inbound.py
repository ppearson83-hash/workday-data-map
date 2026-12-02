"""INT-009: inbound direction (supplier -> Workday). Requests validate against the published schema, the load
reconciles to the supplier's record count and control total, and nothing is submitted."""
import ast, copy, json, os, sys
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from lxml import etree
from ie import build, inbound, pattern, specmodel, tools

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
EX = os.path.join(ENGINE, 'examples', 'time_off_inbound')
SPEC = yaml.safe_load(open(os.path.join(EX, 'spec.yaml')))
DEC = yaml.safe_load(open(os.path.join(EX, 'decisions.yaml')))
OP = inbound.operations()['Absence_Management.Enter_Time_Off']
SCHEMA = etree.XMLSchema(etree.parse(os.path.join(ENGINE, OP['xsd'])))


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
        assert SCHEMA.validate(doc), (f, SCHEMA.error_log)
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
    cells = lines[1].split(',')
    lines[1] = ','.join([cells[0], '2026-13-40'] + cells[2:])        # impossible date
    cells = lines[2].split(',')
    lines[2] = ','.join(cells[:2] + ['0'] + cells[3:])               # zero hours
    cells = lines[3].split(',')
    lines[3] = ','.join(cells[:3] + ['XYZ'] + cells[4:])             # code the spec doesn't allow
    text = '\r\n'.join(lines)
    old = ctl['total_hours']
    _, rep = inbound.load(SPEC, DEC, text, {**ctl, 'total_hours': inbound.load(SPEC, DEC, text, ctl)[1]['control_total']['file']})
    rows = {x['row']: x['reason'] for x in rep['rejected']}
    assert {1, 2, 3} <= set(rows)
    assert 'date' in rows[1].lower() and 'more than zero' in rows[2] and 'XYZ' in rows[3]
    assert not failed(rep), failed(rep)
    assert old != rep['control_total']['file']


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


def test_schema_subset_is_strict_about_order_and_reference_types():
    reqs, _ = inbound.load(SPEC, DEC, *sample())
    r = copy.deepcopy(reqs[0])
    assert SCHEMA.validate(r)
    entry = r.find(f'.//{{{inbound.WD}}}Enter_Time_Off_Entry_Data')
    date = entry.find(f'{{{inbound.WD}}}Date')
    entry.remove(date)
    entry.append(date)                                   # Date after Comment: out of schema order
    assert not SCHEMA.validate(r)
    r = copy.deepcopy(reqs[0])
    r.find(f'.//{{{inbound.WD}}}Worker_Reference/{{{inbound.WD}}}ID').set(f'{{{inbound.WD}}}type', 'Badge_ID')
    assert not SCHEMA.validate(r)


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
