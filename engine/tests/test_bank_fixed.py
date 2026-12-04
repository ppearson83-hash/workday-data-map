"""INT-011: a fixed-width bank credit file with header and trailer, built end to end, validated by position and padding,
tied to its payment run (INT-017), and with bank details masked in everything committed."""
import json, os, re, sys
import yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from lxml import etree
from ie import build, runtime, testdata, transforms, validate
from test_examples import check, built

EX = os.path.join(os.path.dirname(__file__), '..', 'examples')
NAME = 'bank_payment_fixed'


def spec():
    return yaml.safe_load(open(os.path.join(EX, NAME, 'spec.yaml')))


def test_the_bank_file_builds_end_to_end_and_validates_by_position():
    r, t = check(NAME)
    assert t['runtime_vs_xslt'] == 'identical'
    assert t['validation'] == {'format': 'fixed', 'status': 'pass', 'records': 6, 'issues': []}
    lines = open(os.path.join(r['out'], 'test', 'output_runtime.txt'), newline='').read().split('\r\n')
    assert lines[-1] == '' and all(len(x) == 100 for x in lines[:-1]) and len(lines) == 9
    assert lines[0].startswith('HDR') and lines[-2].startswith('TRL') and lines[-2][3:10] == '0000006'
    assert sum(int(x[35:46]) for x in lines[1:-2]) == int(lines[-2][10:23])          # trailer total in pence
    assert all(x[14:17] == '099' and x[31:35] == '    ' for x in lines[1:-2])        # account type 0, code 99, free format


def test_the_file_ties_to_the_payment_run_in_pounds_while_it_writes_pence():
    _, t = built(NAME)
    rec = json.load(open(os.path.join(EX, NAME, 'out', 'test', 'run_record.json')))
    assert t['money']['status'] == 'released' and rec['control_source'] == 'payment_run'
    assert rec['source']['totals'] == {'amount': rec['file']['totals']['amount']} and rec['difference']['totals'] == {'amount': '0.00'}
    assert rec['period'] == {'originating_account': '******01', 'payment_date': '2026-11-27'}   # masked like the file


def test_bank_details_are_masked_in_every_committed_file():
    built(NAME)
    out = os.path.join(EX, NAME, 'out')
    raw = re.compile(r'00-99-\d\d|0099\d\d|9999\d{4}')
    for root, _, files in os.walk(out):
        for f in files:
            text = open(os.path.join(root, f), encoding='utf-8').read()
            assert not raw.search(text), (f, raw.search(text).group())
    t = open(os.path.join(out, 'test', 'output_runtime.txt'), newline='').read()
    assert t.count('******') >= 12 and 'SIOBHAN SMITH-JONE' in t       # names stay; accents dropped for ASCII


def _good():
    """The synthetic file before masking (the committed copy has stars in its zero-padded bank fields)."""
    built(NAME)
    mapping = yaml.safe_load(open(os.path.join(EX, NAME, 'out', 'mapping.yaml')))
    params = yaml.safe_load(open(os.path.join(EX, NAME, 'decisions.yaml')))['test_parameters']
    return runtime.render(spec(), mapping, testdata.generate(mapping, 6, spec=spec())[0], params)


def _errors(text, s=None):
    return {(i['row'], i['field'], i['error'].split(' (')[0]) for i in validate.validate(s or spec(), text)['issues']}


def test_the_validator_checks_positions_padding_and_totals():
    good = _good()
    assert validate.validate(spec(), good)['status'] == 'pass'
    lines = good.split('\r\n')
    short = '\r\n'.join([lines[0], lines[1][:99]] + lines[2:])
    assert (2, '*', '99 characters, record credit is 100') in _errors(short)
    shifted = '\r\n'.join([lines[0], lines[1][:82] + ' ' + lines[1][82:99]] + lines[2:])   # name pushed one place right
    assert any(f == 'DestinationName' and 'not left-aligned' in e for _, f, e in _errors(shifted))
    letters = '\r\n'.join([lines[0], lines[1][:35] + '0000019686X' + lines[1][46:]] + lines[2:])
    assert any(f == 'Amount' and 'not zero-padded digits' in e for _, f, e in _errors(letters))
    total = '\r\n'.join(lines[:-2] + [lines[-2][:22] + str((int(lines[-2][22]) + 1) % 10) + lines[-2][23:], ''])
    assert any(f == 'CreditTotal' and 'does not equal the sum of Amount' in e for _, f, e in _errors(total))
    accent = '\r\n'.join([lines[0], lines[1][:82] + 'É' + lines[1][83:]] + lines[2:])
    assert (2, '*', 'characters outside ASCII') in _errors(accent)
    assert any('does not end with the line ending' in e for _, _, e in _errors(good[:-2]))


def test_a_spec_whose_positions_leave_a_gap_is_reported():
    s = spec()
    s['records'][1]['fields'][1]['position']['start'] = 8
    assert any('starts at 8, the field before it ends at 6' in e for _, _, e in _errors(_good(), s))


def test_unaccent_is_the_same_in_python_and_xslt():
    probe = transforms.ACCENTED + ' Zoë Ångström-Łukasz ß €'
    xp = etree.XPath('translate($v, $a, $b)')
    assert xp(etree.Element('x'), v=probe, a=transforms.ACCENTED, b=transforms.PLAIN) == transforms.apply([{'op': 'unaccent'}], probe)
    assert transforms.apply([{'op': 'unaccent'}], 'Zoë Ångström') == 'Zoe Angstrom'


def _rows():
    built(NAME)
    mapping = yaml.safe_load(open(os.path.join(EX, NAME, 'out', 'mapping.yaml')))
    params = yaml.safe_load(open(os.path.join(EX, NAME, 'decisions.yaml')))['test_parameters']
    return mapping, params, testdata.generate(mapping, 6, spec=spec())[0]


def test_values_the_padded_file_would_hide_are_caught_before_padding():
    mapping, params, entries = _rows()
    assert validate.fixed_values(spec(), mapping, entries, params) == []
    bad = [dict(entries[0], destination_account='1234567890'),    # a 10-digit account would lose its first two digits
           dict(entries[1], destination_sort_code=''),            # a blank sort code would be written as 000000
           dict(entries[2], amount='-5'),                         # a negative credit
           dict(entries[3], amount='1,234.50')]                   # not a number: the number op gives blank
    got = {(i['row'], i['field'], i['error'].split(':')[0].split(' (')[0]) for i in validate.fixed_values(spec(), mapping, bad, params)}
    assert (2, 'DestinationAccount', 'value is 10 characters, the field holds 8') in got
    assert (3, 'DestinationSortCode', 'mandatory field is blank') in got
    assert (4, 'Amount', 'not digits') in got
    assert (5, 'Amount', 'mandatory field is blank') in got
    lines = _good().split('\r\n')
    neg = '\r\n'.join([lines[0], lines[1][:35] + '-0000000500' + lines[1][46:]] + lines[2:])
    assert any(f == 'Amount' and 'not zero-padded digits' in e for _, f, e in _errors(neg))


def test_an_amount_the_extract_cannot_count_stops_the_test_record_tying():
    from ie import money
    mapping, params, entries = _rows()
    entries = [dict(entries[0], amount='1,234.50')] + entries[1:]
    rec = money.test_record(spec(), mapping, entries, params, 'x')
    assert rec['status'] == 'refused' and rec['source']['totals'] == {'amount': None}
