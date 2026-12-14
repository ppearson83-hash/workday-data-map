"""FIN-012: the supplier payment file (ISO 20022 pain.001) is valid against the published schema, ties to the approved
payment run, and is made once per run; a camt.053 bank statement is taken whole only when it balances.
Every bank detail here is synthetic: IBAN check digits 00 (never issued) and bank code ZZZZ."""
import json, os, re, sys
from decimal import Decimal
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from lxml import etree
from ie import camt053, payment_run, run_integration, runtime, specmodel, testdata, validate
from test_examples import check, built as built_example
from test_signoff import built, sign

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(HERE, 'examples')
NAME = 'payment_pain001'
PAIN = '{urn:iso:std:iso:20022:tech:xsd:pain.001.001.09}'
XSD = 'iso20022/pain.001.001.09.xsd'
# The schema is fetched, not committed (its terms don't plainly allow redistribution); CI fetches it first.
# In CI an absent schema fails the tests instead (a broken fetch must not turn green).
needs_schema = pytest.mark.skipif(not os.path.isfile(os.path.join(HERE, 'schemas', XSD)) and not os.environ.get('CI'),
                                  reason='pain.001 schema not fetched: run python3 engine/schemas/iso20022/fetch.py')


def spec():
    return yaml.safe_load(open(os.path.join(EX, NAME, 'spec.yaml')))


def _good():
    """The synthetic file before masking (the committed copy has stars in its bank fields, so it fails the schema)."""
    built_example(NAME)
    mapping = yaml.safe_load(open(os.path.join(EX, NAME, 'out', 'mapping.yaml')))
    params = yaml.safe_load(open(os.path.join(EX, NAME, 'decisions.yaml')))['test_parameters']
    return runtime.render(spec(), mapping, testdata.generate(mapping, 6, spec=spec())[0], params)


# ------------------------------------------------------------------ pain.001 out
@needs_schema
def test_the_payment_file_builds_and_is_valid_against_the_published_schema():
    r, t = check(NAME)
    assert t['validation'] == {'format': 'xml', 'status': 'pass', 'records': 6, 'issues': []}
    doc = etree.fromstring(_good().encode())
    assert validate.xml_schema(XSD).validate(doc)
    hdr = doc.find(f'{PAIN}CstmrCdtTrfInitn/{PAIN}GrpHdr')
    amts = [Decimal(a.text) for a in doc.iter(f'{PAIN}InstdAmt')]
    assert hdr.findtext(f'{PAIN}NbOfTxs') == '6' and Decimal(hdr.findtext(f'{PAIN}CtrlSum')) == sum(amts)
    assert all(a.get('Ccy') == 'EUR' for a in doc.iter(f'{PAIN}InstdAmt'))
    assert len(doc.findall(f'.//{PAIN}PmtInf')) == 1 and len(doc.findall(f'.//{PAIN}PmtInf/{PAIN}CdtTrfTxInf')) == 6
    assert all(len(u.text) <= 140 for u in doc.iter(f'{PAIN}Ustrd'))   # a long list of invoices is cut, not refused by the bank


def test_the_test_run_ties_the_file_to_the_payment_run_and_masks_bank_details():
    _, t = built_example(NAME)
    rec = json.load(open(os.path.join(EX, NAME, 'out', 'test', 'run_record.json')))
    assert t['money']['status'] == 'released' and rec['control_source'] == 'payment_run'
    assert rec['period'] == {'payment_run_id': 'PRUN-SYN-2026-11-001'} and rec['difference']['totals'] == {'amount': '0.00'}
    raw = re.compile(r'GB00ZZZZ\d{8}|ZZZZGB00')
    for root, _, files in os.walk(os.path.join(EX, NAME, 'out')):
        for f in files:
            text = open(os.path.join(root, f), encoding='utf-8').read()
            assert not raw.search(text), (f, raw.search(text).group())


def _issues(text):
    return validate.validate(spec(), text)['issues']


@needs_schema
def test_the_schema_and_the_spec_catch_a_broken_file():
    good = _good()
    assert _issues(good) == []
    swapped = re.sub(r'(<Cdtr>.*?</Cdtr>)(\s*)(<CdtrAcct>.*?</CdtrAcct>)', r'\3\2\1', good, count=1, flags=re.S)
    assert any('schema' in i['error'] and 'Cdtr' in i['error'] and 'not expected' in i['error'] for i in _issues(swapped))     # element order
    bad_iban = re.sub(r'<IBAN>GB00', '<IBAN>gb00', good, count=1)
    assert any('schema' in i['error'] and 'IBAN' in i['error'] for i in _issues(bad_iban))
    m = re.search(r'<CtrlSum>([\d.]+)</CtrlSum>', good)
    off = good.replace(m.group(0), f'<CtrlSum>{Decimal(m.group(1)) + Decimal("0.01")}</CtrlSum>')
    assert any(i['field'] == 'CtrlSum' and 'does not equal the sum of InstdAmt' in i['error'] for i in _issues(off))
    nb = good.replace('<NbOfTxs>6</NbOfTxs>', '<NbOfTxs>5</NbOfTxs>')
    assert any(i['field'] == 'NbOfTxs' and 'number of detail records' in i['error'] for i in _issues(nb))
    no_ccy = re.sub(r' Ccy="EUR"', '', good, count=1)
    assert any(i['row'] == 1 and i['field'] == 'Ccy' and 'mandatory field is blank' in i['error'] for i in _issues(no_ccy))
    two = good.replace('</PmtInf>', '</PmtInf><PmtInf/>', 1)
    assert any('2 PmtInf elements, spec says one' in i['error'] for i in _issues(two))


def test_a_spec_whose_schema_is_not_under_engine_schemas_is_refused():
    s = spec()
    s['format']['xsd'] = '../../security/pii/engine_clearances.json'
    with pytest.raises(ValueError, match='not a file under engine/schemas'):
        validate.validate(s, _good())


def test_a_schema_that_is_absent_is_skipped_and_one_that_differs_from_its_pin_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(validate, '_pinned', lambda: {'iso20022/absent.xsd': '0' * 64, XSD: '0' * 64})
    assert validate.xml_schema('iso20022/absent.xsd') is None
    s = dict(spec(), format=dict(spec()['format'], xsd='iso20022/absent.xsd'))
    rep = validate.validate(s, _good())   # checked without its schema: passes on the spec's checks, and says so
    assert rep['status'] == 'pass' and rep['notes'] == [
        'schema iso20022/absent.xsd not fetched: schema checks skipped (run engine/schemas/iso20022/fetch.py)']
    with pytest.raises(ValueError, match='no pinned sha256'):
        validate.xml_schema('iso20022/unpinned.xsd')
    if os.path.isfile(os.path.join(HERE, 'schemas', XSD)):
        with pytest.raises(ValueError, match='does not match its pinned sha256'):
            validate.xml_schema(XSD)


def test_no_schema_file_is_committed():
    import subprocess
    tracked = subprocess.run(['git', 'ls-files', os.path.join(HERE, 'schemas')], capture_output=True, text=True, check=True).stdout
    assert '.xsd' not in tracked


# ------------------------------------------------------------------ the payment run hand-off
def run_doc(**over):
    pays = [{'end_to_end_id': f'PAY-{i}', 'amount': a, 'currency': 'EUR',
             'creditor': {'name': testdata.SUPPLIER[i], 'iban': f'GB00ZZZZ9999000{i}', 'bic': 'ZZZZGB00'},
             'remittance': [f'INV-{100 + i}', f'INV-{200 + i}']} for i, a in enumerate(['1200.00', '35.10', '0.99'])]
    doc = {'run': {'id': 'PRUN-SYN-2026-12-007', 'state': 'released', 'execution_date': '2026-12-08',
                   'released_at': '2026-12-04T10:15:00Z'},
           'debtor_account': {'name': 'Example Company Ltd', 'iban': 'GB00ZZZZ99990001', 'bic': 'ZZZZGB00', 'currency': 'EUR'},
           'payments': pays, 'count': 3, 'control_sum': '1236.09'}
    doc.update(over)
    return doc


def test_a_released_run_becomes_entries_parameters_and_the_runs_own_control_figures(tmp_path):
    entries, params, control = payment_run.read(run_doc())
    assert control == {'source': 'payment_run', 'ref': 'PRUN-SYN-2026-12-007', 'lines': 3, 'totals': {'amount': '1236.09'}}
    assert params['payment_run_id'] == 'PRUN-SYN-2026-12-007' and params['execution_date'] == '2026-12-08'
    assert entries[1]['amount'] == '35.10' and entries[0]['remittance'] == 'INV-100; INV-200'
    p = tmp_path / 'run.json'   # JSON numbers are read as exact decimals, never floats
    p.write_text(json.dumps(run_doc(control_sum=None)).replace('"control_sum": null', '"control_sum": 1236.09'))
    assert payment_run.read(payment_run.load(p))[2]['totals'] == {'amount': '1236.09'}


@pytest.mark.parametrize('change, why', [
    ({'run': {**run_doc()['run'], 'state': 'approved'}}, "only a released (approved and locked) run"),
    ({'payments': []}, 'payments is empty'),
    ({'payments': [dict(run_doc()['payments'][0], currency='GBP')]}, 'currency differs'),
    ({'payments': [dict(run_doc()['payments'][0], amount='10.005')]}, 'positive figure in whole cents'),
    ({'payments': [dict(run_doc()['payments'][0], amount='-5.00')]}, 'positive figure in whole cents'),
    ({'payments': [dict(run_doc()['payments'][0], amount=12.5)]}, 'positive figure in whole cents'),   # a float
    ({'payments': [run_doc()['payments'][0]] * 2}, 'end_to_end_id repeats'),
    ({'control_sum': 'about 1236'}, 'control_sum must be'),
])
def test_a_run_that_cannot_make_a_safe_file_is_refused_whole(change, why):
    with pytest.raises(payment_run.RunRefused, match=re.escape(why)) as e:
        payment_run.read(run_doc(**change))
    assert 'GB00' not in str(e.value) and '1200' not in str(e.value)   # no bank details or amounts in the message


def _live(tmp_path, doc):
    d = built(tmp_path, NAME)
    sign(d)
    src, io = tmp_path / 'run.json', str(tmp_path / 'io')
    src.write_text(json.dumps(doc))
    assert payment_run.main([str(src), io]) == 0
    out = str(tmp_path / 'pain.xml')
    args = [d, os.path.join(io, 'entries.json'), '--params', os.path.join(io, 'params.yaml'),
            '--control', os.path.join(io, 'control.json'), '--runs', str(tmp_path / 'runs'), '-o', out]
    return args, out


def test_a_signed_run_writes_one_valid_file_per_payment_run(tmp_path, capsys):
    args, out = _live(tmp_path, run_doc())
    assert run_integration.main(args) == 0
    text = open(out).read()
    assert validate.validate(spec(), text)['status'] == 'pass'
    assert '<MsgId>PRUN-SYN-2026-12-007</MsgId>' in text and '<CtrlSum>1236.09</CtrlSum>' in text
    os.remove(out)
    assert run_integration.main(args) == 3 and not os.path.exists(out)    # no second file for a released run
    assert 'period already produced by run' in capsys.readouterr().err


def test_a_file_that_does_not_tie_to_the_run_is_not_written(tmp_path, capsys):
    args, out = _live(tmp_path, run_doc(control_sum='1236.10'))   # the run's approved total differs by a cent
    assert run_integration.main(args) == 3 and not os.path.exists(out)
    err = capsys.readouterr().err
    assert 'refused' in err and '1236' not in err


def test_the_payment_run_folder_must_be_outside_git():
    with pytest.raises(SystemExit, match='inside a git checkout'):
        payment_run.main([os.path.join(EX, NAME, 'spec.yaml'), os.path.join(EX, NAME, 'io')])


# ------------------------------------------------------------------ camt.053 in
CAMT = 'urn:iso:std:iso:20022:tech:xsd:camt.053.001.08'


def _bal(code, amt, ind='CRDT', day='2026-12-01'):
    return (f'<Bal><Tp><CdOrPrtry><Cd>{code}</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">{amt}</Amt>'
            f'<CdtDbtInd>{ind}</CdtDbtInd><Dt><Dt>{day}</Dt></Dt></Bal>')


def _ntry(amt, ind, e2e='', sts='<Sts><Cd>BOOK</Cd></Sts>', ccy='EUR'):
    party = 'Cdtr' if ind == 'DBIT' else 'Dbtr'
    return (f'<Ntry><NtryRef>N-{e2e or amt}</NtryRef><Amt Ccy="{ccy}">{amt}</Amt><CdtDbtInd>{ind}</CdtDbtInd>{sts}'
            f'<BookgDt><Dt>2026-12-01</Dt></BookgDt><AcctSvcrRef>BANKREF-{e2e or amt}</AcctSvcrRef>'
            f'<NtryDtls><TxDtls><Refs><EndToEndId>{e2e}</EndToEndId></Refs>'
            f'<RltdPties><{party}><Pty><Nm>{testdata.SUPPLIER[0]}</Nm></Pty></{party}></RltdPties>'
            f'<RmtInf><Ustrd>INV-100</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>')


def statement(sid='STMT-SYN-001', opening='1000.00', closing='2.50', entries=None, summary='', ns=CAMT):
    entries = entries if entries is not None else [_ntry('1200.00', 'DBIT', 'PAY-0'), _ntry('202.50', 'CRDT')]
    return (f'<Stmt><Id>{sid}</Id><CreDtTm>2026-12-02T06:00:00</CreDtTm>'
            f'<Acct><Id><IBAN>GB00ZZZZ99990001</IBAN></Id><Ccy>EUR</Ccy></Acct>'
            f'{_bal("OPBD", opening)}{_bal("CLBD", closing)}{summary}{"".join(entries)}</Stmt>')


def camt(*stmts, ns=CAMT):
    return f'<?xml version="1.0"?><Document xmlns="{ns}"><BkToCstmrStmt><GrpHdr><MsgId>M1</MsgId></GrpHdr>{"".join(stmts)}</BkToCstmrStmt></Document>'


def test_a_statement_that_balances_is_read_with_signed_lines_for_reconciliation():
    res = camt053.read(camt(statement(summary='<TxsSummry><TtlNtries><NbOfNtries>2</NbOfNtries><Sum>1402.50</Sum>'
                                              '<TtlNetNtry><Amt>997.50</Amt><CdtDbtInd>DBIT</CdtDbtInd></TtlNetNtry></TtlNtries></TxsSummry>')))
    s = res['statements'][0]
    assert (s['id'], s['currency'], s['opening'], s['closing']) == \
        ('STMT-SYN-001', 'EUR', {'amount': '1000.00', 'date': '2026-12-01'}, {'amount': '2.50', 'date': '2026-12-01'})
    a, b = s['lines']
    assert (a['amount'], a['end_to_end_id'], a['reference'], a['counterparty']) == ('-1200.00', 'PAY-0', 'BANKREF-PAY-0', testdata.SUPPLIER[0])
    assert b['amount'] == '202.50' and b['booked_on'] == '2026-12-01' and b['raw'].startswith('<Ntry')
    od = statement(opening='50.00', closing='947.50', entries=[_ntry('997.50', 'DBIT')]).replace(
        '<Amt Ccy="EUR">947.50</Amt><CdtDbtInd>CRDT', '<Amt Ccy="EUR">947.50</Amt><CdtDbtInd>DBIT')
    assert camt053.read(camt(od))['statements'][0]['closing']['amount'] == '-947.50'


@pytest.mark.parametrize('text, why', [
    (camt(statement(closing='2.51')), 'opening balance plus the entries does not equal the closing balance'),
    (camt(statement(), statement(sid='STMT-SYN-002', closing='9.99')), 'STMT-SYN-002: opening balance plus'),
    (camt(statement(entries=[_ntry('1200.00', 'DBIT', 'PAY-0', sts='<Sts><Cd>PDNG</Cd></Sts>'), _ntry('202.50', 'CRDT')])), 'status PDNG'),
    (camt(statement(entries=[_ntry('1200.00', 'DBIT', 'PAY-0', ccy='GBP'), _ntry('202.50', 'CRDT')])), 'currency differs'),
    (camt(statement(summary='<TxsSummry><TtlNtries><NbOfNtries>3</NbOfNtries></TtlNtries></TxsSummry>')), 'summary entry count'),
    (camt(statement(summary='<TxsSummry><TtlNtries><Sum>1402.49</Sum></TtlNtries></TxsSummry>')), 'summary sum of entries'),
    (camt(statement(), statement()), 'appears twice'),
    (camt(statement().replace(_bal('CLBD', '2.50'), '')), '0 closing booked balances'),
    (camt(statement(), ns='urn:iso:std:iso:20022:tech:xsd:camt.052.001.08'), 'not an ISO 20022 camt.053'),
    (camt(), 'no statements'),
    ('<Document', 'not well-formed'),
])
def test_a_statement_that_does_not_add_up_is_refused_whole(text, why):
    with pytest.raises(camt053.StatementRefused, match=re.escape(why)) as e:
        camt053.read(text)
    assert 'GB00' not in str(e.value) and '1200' not in str(e.value)


def test_the_older_camt_version_and_its_plain_status_are_read():
    old = 'urn:iso:std:iso:20022:tech:xsd:camt.053.001.02'
    st = statement(entries=[_ntry('1200.00', 'DBIT', 'PAY-0', sts='<Sts>BOOK</Sts>'), _ntry('202.50', 'CRDT', sts='<Sts>BOOK</Sts>')])
    assert len(camt053.read(camt(st, ns=old))['statements'][0]['lines']) == 2


def test_a_statement_file_with_an_external_entity_is_not_expanded():
    xxe = ('<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
           + camt(statement(sid='&x;')).split('?>', 1)[1])
    with pytest.raises(camt053.StatementRefused) as e:
        camt053.read(xxe)
    assert 'root:' not in str(e.value)


def test_a_record_inside_a_parent_that_is_not_written_once_before_it_is_a_spec_error():
    s = spec()
    assert specmodel.validate(s) == []
    s['records'][2]['xml_parent'] = 'Nowhere'
    assert specmodel.validate(s) == ['credit_transfer: xml_parent Nowhere must be the element of a record that occurs once, earlier in the spec']


# ------------------------------------------------------------------ fresh review of #436
@pytest.mark.parametrize('change, why', [
    ({'payments': [dict(run_doc()['payments'][0], amount='1E+1')]}, 'positive figure in whole cents'),
    ({'payments': [dict(run_doc()['payments'][0], amount='1e30')]}, 'positive figure in whole cents'),
    ({'payments': [dict(run_doc()['payments'][0], amount='12345678901234.00')]}, 'positive figure in whole cents'),
    ({'run': {**run_doc()['run'], 'execution_date': '05/12/2026'}}, 'execution_date must be a date'),
    ({'run': {**run_doc()['run'], 'released_at': '2026-12-04'}}, 'released_at must be an ISO date and time'),
    ({'run': 'x'}, 'run must be an object'),
    ({'debtor_account': ['x']}, 'debtor_account must be an object'),
    ({'payments': [dict(run_doc()['payments'][0], creditor='S')]}, 'creditor must be objects'),
])
def test_odd_amounts_dates_and_types_are_refused_cleanly(change, why):
    with pytest.raises(payment_run.RunRefused, match=re.escape(why)):
        payment_run.read(run_doc(**change))


def test_amounts_are_written_as_plain_decimals():
    entries, _, control = payment_run.read(run_doc(payments=[dict(run_doc()['payments'][0], amount=Decimal('1200.0'))],
                                                   count=1, control_sum=Decimal('1200.00')))
    assert entries[0]['amount'] == '1200.0' and control['totals'] == {'amount': '1200.00'}


@needs_schema
def test_a_file_that_fails_its_schema_does_not_use_up_the_run(tmp_path, capsys, monkeypatch):
    args, out = _live(tmp_path, run_doc())
    real = runtime.render
    monkeypatch.setattr(runtime, 'render', lambda *a, **k: real(*a, **k).replace('<PmtMtd>TRF</PmtMtd>', ''))
    assert run_integration.main(args) == 3 and not os.path.exists(out)
    assert 'fails its schema or spec checks' in capsys.readouterr().err
    monkeypatch.setattr(runtime, 'render', real)
    assert run_integration.main(args) == 0     # the period was not used up


@needs_schema
def test_a_bank_file_is_refused_on_any_issue_whatever_a_register_decision_says(tmp_path, capsys, monkeypatch):
    """FIN-012 stays strict: the HR-010 allowance for a cell a register decision leaves blank is for a file checked
    against a published JSON schema, never for a bank file (xsd). Here every cell is claimed as such an exception."""
    class Everything(set):
        def __contains__(self, cell):
            return True
    asked = []
    monkeypatch.setattr(run_integration.decisions, 'exception_cells', lambda *a, **k: asked.append(1) or Everything())
    args, out = _live(tmp_path, run_doc())
    real = runtime.render
    monkeypatch.setattr(runtime, 'render', lambda *a, **k: real(*a, **k).replace('<PmtMtd>TRF</PmtMtd>', ''))
    assert run_integration.main(args) == 3 and not os.path.exists(out)
    assert 'fails its schema or spec checks' in capsys.readouterr().err and not asked


def test_a_money_file_is_not_written_inside_git(tmp_path, capsys):
    args, out = _live(tmp_path, run_doc())
    args[-1] = os.path.join(EX, NAME, 'live.xml')
    assert run_integration.main(args) == 3 and not os.path.exists(args[-1])
    assert 'inside a git checkout' in capsys.readouterr().err


@pytest.mark.parametrize('text, why', [
    (camt(statement(opening='1000.00', closing='1000.00', entries=[
        _ntry('5<!---->00.00', 'DBIT'), _ntry('5.00', 'CRDT')])), 'opening balance plus the entries'),    # a comment no longer hides digits
    (camt(statement(opening='1000000.00', closing='1000000.00', entries=[_ntry('0.00000000000000000000000001', 'CRDT')])),
     'no readable amount'),
    (camt(statement(entries=[_ntry('1E+3', 'DBIT'), _ntry('202.50', 'CRDT')])), 'no readable amount'),
    ('<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x "0">]>' + camt(statement()).split('?>', 1)[1], 'has a DOCTYPE'),
    (camt(statement().replace('<Ccy>EUR</Ccy>', '').replace(' Ccy="EUR"', '')), 'no account currency'),
])
def test_amounts_the_bank_cannot_have_meant_are_refused(text, why):
    with pytest.raises(camt053.StatementRefused, match=re.escape(why)):
        camt053.read(text)


def test_a_libxml_message_that_quotes_the_file_is_not_shown():
    with pytest.raises(camt053.StatementRefused) as e:
        camt053.read(camt(statement(sid='&GB29NWBK60161331926819;')))
    assert 'GB29' not in str(e.value) and 'line' in str(e.value)


def test_every_statement_carries_the_sha256_of_the_file_it_came_from():
    import hashlib
    text = camt(statement())
    raw = text if isinstance(text, bytes) else text.encode('utf-8')
    res = camt053.read(raw)
    assert {s['file_sha256'] for s in res['statements']} == {hashlib.sha256(raw).hexdigest()}
