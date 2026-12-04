"""INT-017: a money-carrying file ties to its source total, a period is produced once unless re-issued by a named
person, and committed test output masks bank and government id values."""
import json, os, sys
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import money, run_integration, signoff, specmodel
from test_signoff import built, sign, control

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def papdis_spec():
    return yaml.safe_load(open(os.path.join(HERE, 'examples', 'papdis', 'spec.yaml')))


def test_the_spec_declares_its_control_source_amounts_and_period():
    spec = papdis_spec()
    assert specmodel.validate(spec) == []
    bad = dict(spec, money={'control_source': 'bank_feed', 'amounts': ['surname', 'nope'], 'period': []})
    probs = specmodel.validate(bad)
    assert any('control_source must be one of' in p for p in probs)
    assert any('surname, which is not a decimal or integer field' in p for p in probs)
    assert any('nope, which is not a detail field' in p for p in probs)
    assert any('money.period must list' in p for p in probs)
    assert specmodel.validate(dict(spec, money={**spec['money'], 'extra': 1})) == ['money takes control_source, amounts, period and minor_units only']


def test_the_build_writes_a_run_record_that_ties_the_file_to_the_extract():
    rec = json.load(open(os.path.join(HERE, 'examples', 'papdis', 'out', 'test', 'run_record.json')))
    assert rec['status'] == 'released' and rec['synthetic'] and rec['control_source'] == 'pay_results'
    assert rec['source']['totals'] == rec['file']['totals'] and rec['source']['lines'] == rec['file']['lines'] == 6
    assert set(rec['difference']['totals'].values()) == {'0.00'} and rec['difference']['lines'] == 0
    assert rec['period'] == {'employer_id': 'EMP0001234', 'scheme_group': 'MAIN', 'pay_period_end': '2026-11-30'}


def _signed(tmp_path):
    d = built(tmp_path, 'papdis')
    sign(d)
    return d, control(d)


def _run(d, args, *extra):
    return run_integration.main([d, os.path.join(d, 'out', 'test', 'raas_sample.json'), '-o', os.path.join(d, 'live.out'), *args, *extra])


def test_a_file_that_misses_the_source_by_a_penny_is_refused_and_not_written(tmp_path, capsys):
    d, args = _signed(tmp_path)
    c = json.load(open(args[1]))
    c['totals']['employer_contributions_amount'] = str(money.Decimal(c['totals']['employer_contributions_amount']) - money.Decimal('0.01'))
    json.dump(c, open(args[1], 'w'))
    assert _run(d, args) == 3 and not os.path.exists(os.path.join(d, 'live.out'))
    err = capsys.readouterr().err
    assert 'papdis-1.1-00001 refused, no file written' in err and 'employer_contributions_amount' in err and '0.01' not in err
    rec = json.load(open(os.path.join(d, 'runs', 'papdis-1.1', 'papdis-1.1-00001.json')))
    assert rec['status'] == 'refused' and rec['difference']['totals']['employer_contributions_amount'] == '0.01'
    assert rec['mapping_sha256'] == signoff.mapping_sha256(yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml'))), papdis_spec())


def test_a_wrong_count_or_a_control_file_from_another_source_is_refused(tmp_path, capsys):
    d, args = _signed(tmp_path)
    c = json.load(open(args[1]))
    json.dump(dict(c, lines=c['lines'] + 1), open(args[1], 'w'))
    assert _run(d, args) == 3 and 'number of detail records' in capsys.readouterr().err
    json.dump(dict(c, source='ledger_control'), open(args[1], 'w'))
    assert _run(d, args) == 3 and 'source must be pay_results' in capsys.readouterr().err
    json.dump(dict(c, totals={'employer_contributions_amount': '1.00'}), open(args[1], 'w'))
    assert _run(d, args) == 3 and 'exactly the spec' in capsys.readouterr().err
    assert run_integration.main([d, os.path.join(d, 'out', 'test', 'raas_sample.json'), '-o', os.path.join(d, 'live.out')]) == 3
    assert '--control' in capsys.readouterr().err and not os.path.exists(os.path.join(d, 'live.out'))


def test_a_second_run_of_the_period_is_refused_with_the_first_run_id_until_a_named_reissue(tmp_path, capsys):
    d, args = _signed(tmp_path)
    assert _run(d, args) == 0 and os.path.getsize(os.path.join(d, 'live.out')) > 0
    os.remove(os.path.join(d, 'live.out'))
    assert _run(d, args) == 3 and not os.path.exists(os.path.join(d, 'live.out'))
    assert 'period already produced by run papdis-1.1-00001' in capsys.readouterr().err
    assert _run(d, args, '--reissue-by', 'Example Payroll Manager') == 3                 # no reason
    assert 'must name a person and a reason' in capsys.readouterr().err
    assert _run(d, args, '--reissue-by', 'Example Payroll Manager', '--reissue-reason', 'provider rejected the upload') == 0
    rec = next(r for r in money.ledger(os.path.join(d, 'runs'), 'papdis-1.1')[1] if r['run_id'] == 'papdis-1.1-00004')
    assert rec['status'] == 'released' and os.path.exists(os.path.join(d, 'runs', 'papdis-1.1', 'papdis-1.1-00004.released')) and rec['reissue'] == {'by': 'Example Payroll Manager', 'reason': 'provider rejected the upload',
                                                              'replaces': 'papdis-1.1-00001'}
    # another period is free
    prm = yaml.safe_load(open(args[5]))
    yaml.safe_dump(dict(prm, pay_period_end='2026-12-31'), open(args[5], 'w'))
    assert _run(d, args) == 0
    # a re-issue of a period never released is refused
    yaml.safe_dump(dict(prm, pay_period_end='2027-01-31'), open(args[5], 'w'))
    assert _run(d, args, '--reissue-by', 'X', '--reissue-reason', 'y') == 3


def test_a_run_record_is_never_overwritten(tmp_path):
    spec = papdis_spec()
    os.makedirs(tmp_path / 'papdis-1.1')
    (tmp_path / 'papdis-1.1' / 'papdis-1.1-00001.json').write_text('{"seq": 0}')   # a damaged ledger: seq says 0
    with pytest.raises(FileExistsError):
        money.release(spec, {'fields': []}, [], {'employer_id': 'E', 'scheme_group': 'G', 'pay_period_end': 'P'},
                      {'source': 'pay_results', 'ref': 'r', 'lines': 0, 'totals': {}}, str(tmp_path))


def test_the_finance_sign_off_names_the_run_record(tmp_path):
    d, args = _signed(tmp_path)
    mapping = yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml')))
    spec = yaml.safe_load(open(os.path.join(d, 'spec.yaml')))
    doc = yaml.safe_load(open(os.path.join(d, 'signoff.yaml')))
    assert doc['evidence']['run_record'] == 'out/test/run_record.json'
    assert signoff.check(mapping, doc, spec, d) == []
    assert any('integration folder was not given' in p for p in signoff.check(mapping, doc, spec))
    assert any('does not name the current test run record' in p
               for p in signoff.check(mapping, dict(doc, evidence={'run_record_sha256': '0' * 64}), spec, d))
    rec = json.load(open(os.path.join(d, 'out', 'test', 'run_record.json')))
    json.dump(dict(rec, status='refused', reasons=['the file does not tie to the extract']), open(os.path.join(d, 'out', 'test', 'run_record.json'), 'w'))
    assert any('does not tie to its source' in p for p in signoff.check(mapping, doc, spec, d))
    assert signoff.request(d)['signed'][0]['name'] == ''   # new evidence: the owners sign again


def test_bank_and_government_id_values_are_masked_keeping_length():
    mapping = {'fields': [
        {'record': 'd', 'field_id': 'acct', 'alias': 'acct', 'class': 'bank', 'source': {'kind': 'workday'}, 'transform': [{'op': 'trim'}]},
        {'record': 'd', 'field_id': 'ni', 'alias': 'ni', 'class': 'gov_id', 'source': {'kind': 'workday'}, 'transform': [{'op': 'upper'}]},
        {'record': 'd', 'field_id': 'name', 'alias': 'name', 'class': 'contact', 'source': {'kind': 'workday'}, 'transform': []}]}
    entries = [{'acct': ' 12345678', 'ni': 'qq123456c', 'name': 'Ann'}, {'acct': '', 'ni': 'QQ12', 'name': 'Bo'}]
    vals = money.sensitive_values(mapping, entries, {})
    assert vals == {' 12345678', '12345678', 'qq123456c', 'QQ123456C', 'QQ12'}
    text = money.mask_text('Ann,12345678,QQ123456C\nBo,,QQ12\n', vals)
    assert text == 'Ann,******78,*******6C\nBo,,**12\n'
    assert len(money.mask('12345678')) == 8 and money.mask('ab') == '**'


def test_the_period_is_the_same_however_its_parameters_are_written():
    import datetime
    spec = papdis_spec()
    base = {'employer_id': 'EMP1', 'scheme_group': 'MAIN', 'pay_period_end': '2026-11-30'}
    same = [dict(base, employer_id=' EMP1 '), dict(base, pay_period_end=datetime.date(2026, 11, 30)),
            dict(base, pay_period_end='2026-11-30T00:00:00Z'), dict(base, pay_period_end=datetime.datetime(2026, 11, 30))]
    assert all(money.period_of(spec, p) == money.period_of(spec, base) for p in same)
    with pytest.raises(money.MoneyRefused, match='must be text'):
        money.period_of(spec, dict(base, employer_id=83))            # YAML 0123 without quotes
    with pytest.raises(money.MoneyRefused, match='time of day'):
        money.period_of(spec, dict(base, pay_period_end=datetime.datetime(2026, 11, 30, 9)))


def test_a_runs_folder_inside_a_git_checkout_is_refused(tmp_path):
    with pytest.raises(money.MoneyRefused, match='inside a git checkout'):
        money.runs_folder(os.path.join(HERE, 'runs'))
    assert money.runs_folder(str(tmp_path)) == str(tmp_path)


def test_a_control_total_that_is_not_a_finite_amount_is_refused(tmp_path):
    spec = papdis_spec()
    for bad in ('NaN', 'sNaN', 'Infinity', '-inf', ' ', '1,000.00'):
        p = tmp_path / 'c.json'
        p.write_text(json.dumps({'source': 'pay_results', 'ref': 'r', 'lines': 1,
                                 'totals': {a: bad for a in spec['money']['amounts']}}))
        with pytest.raises(money.MoneyRefused, match='finite decimal'):
            money.read_control(str(p), spec)
    assert money.compare({'lines': 2, 'totals': {'a': '1E+28'}}, {'lines': 2, 'totals': {'a': str(money.CTX.add(money.Decimal('1E+28'), money.Decimal('0.01')))}})['totals']['a'] == '0.01'


def test_a_fixed_width_amount_longer_than_its_field_is_not_counted_as_written():
    spec = {'spec_id': 'x', 'format': {'type': 'fixed'}, 'money': {'amounts': ['amt']},
            'records': [{'id': 'd', 'occurs': 'per_worker', 'fields': [{'id': 'amt', 'position': {'length': 7}, 'pad': 'zero'}]}]}
    mapping = {'fields': [{'record': 'd', 'field_id': 'amt', 'seq': 1, 'alias': 'amt', 'source': {'kind': 'workday'}, 'transform': []}]}
    fig, bad = money.file_figures(spec, mapping, [{'amt': '12345.67'}, {'amt': '1.00'}], {})
    assert bad == [{'field': 'amt', 'entry': 1}] and fig['totals'] == {'amt': '1.00'}


def test_the_sign_off_refuses_a_run_record_from_another_mapping(tmp_path):
    d, _ = _signed(tmp_path)
    mapping = yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml')))
    spec = yaml.safe_load(open(os.path.join(d, 'spec.yaml')))
    p = os.path.join(d, 'out', 'test', 'run_record.json')
    json.dump(dict(json.load(open(p)), mapping_sha256='0' * 64), open(p, 'w'))
    doc = signoff.request(d)
    doc['signed'] = [{'role': s['role'], 'name': s['role'] + ' person', 'at': '2026-12-04'} for s in doc['signed']]
    assert any('from another mapping' in x for x in signoff.check(mapping, doc, spec, d))


def test_a_synthetic_run_never_blocks_the_real_period(tmp_path):
    spec = papdis_spec()
    prm = {'employer_id': 'E', 'scheme_group': 'G', 'pay_period_end': '2026-11-30'}
    src = {'source': 'pay_results', 'ref': 'r', 'lines': 0, 'totals': {a: '0' for a in spec['money']['amounts']}}
    mapping = yaml.safe_load(open(os.path.join(HERE, 'examples', 'papdis', 'out', 'mapping.yaml')))
    syn = money.release(spec, mapping, [], prm, src, str(tmp_path), synthetic=True)
    assert syn['status'] == 'cleared'
    money.released(str(tmp_path), syn, 'test')
    real = money.release(spec, mapping, [], prm, src, str(tmp_path))
    assert real['status'] == 'cleared'
    # cleared but never written or delivered: a plain retry is allowed
    assert money.release(spec, mapping, [], prm, src, str(tmp_path))['status'] == 'cleared'
