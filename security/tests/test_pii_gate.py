"""SEC-022: sample files reach a model only after the real-people check (run by pytest in CI)."""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses look the module up
    spec.loader.exec_module(mod)
    return mod


detect = load('pii_detect', ROOT / 'security' / 'pii' / 'detect.py')
testdata = load('engine_testdata', ROOT / 'engine' / 'ie' / 'testdata.py')
# Our generator's vocabulary: every word in engine/ie/testdata.py and in the specs it generates for. Only our own
# generated files are checked with it; a supplier sample is always checked without it.
VOCAB_SRC = (ROOT / 'engine' / 'ie' / 'testdata.py').read_text() + ''.join(
    p.read_text() for p in (ROOT / 'engine' / 'examples').glob('*/*.yaml'))
FICTIONAL = set(getattr(testdata, 'FICTIONAL_NAMES', ())) | {
    w.strip("'’-") for w in re.findall(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’-]*", VOCAB_SRC)} | {"O'Neill", 'Smith-Jones'}

# A planted sample shaped like a real supplier file: every value is in a range a real person could hold.
PLANTED = {
    'ni': 'AB 12 34 56 C', 'email': 'm.thornbury@gmail.com', 'sort': '20-45-77', 'account': '41236985',
    'iban': 'GB33BUKB20201555555555', 'first': 'Margaret', 'last': 'Thornbury', 'dob': '1971-04-12',
}
CSV = ('forename,surname,birth_date,ni_number,email,sort_code,account_number,iban\n'
       '{first},{last},{dob},{ni},{email},{sort},{account},{iban}\n').format(**PLANTED)
JSON = json.dumps({'Report_Entry': [{'first_name': PLANTED['first'], 'last_name': PLANTED['last'],
                                     'date_of_birth': PLANTED['dob'], 'national_insurance_number': PLANTED['ni'],
                                     'email_address': PLANTED['email']}]})
XML = ('<wd:Report_Data xmlns:wd="urn:com.workday.report/x"><wd:Report_Entry>'
       f'<wd:Legal_First_Name>{PLANTED["first"]}</wd:Legal_First_Name><wd:Legal_Last_Name>{PLANTED["last"]}</wd:Legal_Last_Name>'
       f'<wd:Date_of_Birth>{PLANTED["dob"]}</wd:Date_of_Birth><wd:NI>{PLANTED["ni"]}</wd:NI>'
       '</wd:Report_Entry></wd:Report_Data>')
TEXT = f'Sample record: {PLANTED["first"]} {PLANTED["last"]}, date of birth 12/04/1971, NI {PLANTED["ni"]}, bank {PLANTED["sort"]} {PLANTED["account"]}'


def test_planted_samples_are_caught_in_every_format_and_scrubbed_before_a_model_reads_them():
    for name, text, rules in [('planted.csv', CSV, {'ni_number', 'email', 'uk_bank', 'iban', 'name_with_dob'}),
                              ('planted.json', JSON, {'ni_number', 'email', 'name_with_dob'}),
                              ('planted.xml', XML, {'ni_number', 'name_with_dob'}),
                              ('planted.txt', TEXT, {'ni_number', 'uk_bank', 'name_with_dob'})]:
        found = detect.scan_text(text, name)
        assert {f.rule for f in found} >= rules, (name, {f.rule for f in found})
        safe, report = detect.gate(text, name)
        assert report['scrubbed'] and report['ok'], report
        prompt_log = safe + json.dumps(report)  # everything a model or a log would see
        for k, v in PLANTED.items():
            if v in text:
                assert v not in prompt_log, f'{name}: planted {k} reached the prompt'
        assert detect.scan_text(safe, name) == []


# Shapes real supplier files come in (review of PR #72): each must be caught, and scrubbed with nothing left.
M, T, NI = PLANTED['first'], PLANTED['last'], PLANTED['ni']
SHAPES = {
    'single name column': f'Employee,DOB,Dept\n{M} {T},1971-04-12,Finance\n',
    'worker name column': f'Worker_Name,Date_of_Birth\n{M} {T},12/04/1971\n',
    'nested JSON name': json.dumps({'name': {'first': M, 'last': T}, 'date_of_birth': '1971-04-12'}),
    'Workday RaaS descriptor': f'<wd:Report_Data xmlns:wd="urn:com.workday.report/x"><wd:Report_Entry><wd:Worker wd:Descriptor="{M} {T}"><wd:ID wd:type="WID">abc</wd:ID></wd:Worker><wd:Date_of_Birth>1971-04-12-08:00</wd:Date_of_Birth></wd:Report_Entry></wd:Report_Data>',
    'US date': f'first_name,last_name,birth_date\n{M},{T},04/25/1971\n',
    'dashed date': f'first_name,last_name,birth_date\n{M},{T},12-04-1971\n',
    'slashed ISO': f'first_name,last_name,birth_date\n{M},{T},1971/04/12\n',
    'short date': f'first_name,last_name,birth_date\n{M},{T},4/12/1971\n',
    'month name': f'first_name,last_name,birth_date\n{M},{T},12 Apr 1971\n',
    'compact date': f'first_name,last_name,birth_date\n{M},{T},19710412\n',
    'JSON lists': json.dumps({'emails': [PLANTED['email']], 'nis': [NI.replace(' ', '')]}),
    'JSON arrays': json.dumps([[f'{M} {T}', '1971-04-12', NI.replace(' ', '')]]),
    'JSON lines': json.dumps({'first_name': M, 'last_name': T, 'dob': '1971-04-12'}) + '\n' + json.dumps({'first_name': 'X', 'last_name': 'Y', 'dob': '1980-01-01'}) + '\n',
    'byte-order mark': '\ufeff' + JSON,
    'XML attributes': f'<Workers><Worker name="{M} {T}" dob="1971-04-12"/></Workers>',
    'XML attribute NI': f'<Worker ni="{NI.replace(" ", "")}"/>',
    'XML loose text': f'<Entry>NI {NI}<x/></Entry>',
    'semicolon CSV': f'first_name;last_name;birth_date\n{M};{T};1971-04-12\n',
    'title above header': f'Monthly file\n\nfirst_name,last_name,birth_date\n{M},{T},1971-04-12\n',
    'no header': f'{M},{T},1971-04-12,Finance\nJohn,Ashworth,1985-06-30,People\n',
    'two columns': f'name,dob\n{M} {T},1971-04-12\n',
    'capitals in text': f'{M.upper()} {T.upper()} DOB 12/04/1971',
    'value as JSON key': json.dumps({PLANTED['email']: {'first_name': M, 'last_name': T, 'dob': '1971-04-12'}}),
    'NI as JSON key': json.dumps({'workers': {NI.replace(' ', ''): {'first_name': M}}}),
    'escaped JSON': json.dumps([{'first_name': 'Siân', 'last_name': T, 'date_of_birth': '1971-04-12'}]),
    'XML entity': f'<r><e><first_name>{M}</first_name><last_name>O&apos;Brien</last_name><dob>1971-04-12</dob></e></r>',
    'e-mail with apostrophe': "contact: margaret.o'brien@gmail.com",
    'e-mail with accent': 'contact: zoë.thornbury@gmail.com',
    'lowercase NI': 'ni: ab123456c',
    'dashed NI': 'ni: AB-12-34-56-C',
    'NI field without suffix': 'name,ni_number\nX,AB123456\n',
    'sort code without dashes': 'sort_code,account_number\n204577,41236985\n',
    'spaced bank details': 'bank 20 45 77 41236985',
    'account column': 'name,sort_code,acct_no\nX,20-45-77,41236985\n',
    'lowercase IBAN': 'iban gb33bukb20201555555555',
    # second review
    'XML with an escaped ampersand': f'<R><E><Dept>R&amp;D</Dept><Legal_First_Name>{M}</Legal_First_Name><Date_of_Birth>1971-04-12</Date_of_Birth></E></R>',
    'nickname in brackets': f'full_name,birth_date\n{M} (Peggy) {T},1971-04-12\n',
    'nickname in quotes': f'full_name,birth_date\n"{M} ""Peggy"" {T}",1971-04-12\n',
    'nickname in JSON': json.dumps([{'full_name': f'{M} "Peggy" {T}', 'ni': NI.replace(' ', '')}]),
    'letters beyond Latin-1': 'first_name,last_name,birth_date\nŁukasz,Wiśniewski,1971-04-12\n',
    'XML nested name': f'<R><E><Name><First>{M}</First><Last>{T}</Last></Name><Date_of_Birth>1971-04-12</Date_of_Birth></E></R>',
    'two-digit year': f'first_name,last_name,birth_date\n{M},{T},12/04/71\n',
    'one headerless row': f'{M},{T},1971-04-12,Finance',
    'Workday National_ID': f'Worker,National_ID\n{M} {T},AB123456\n',
    'one column of NI numbers': 'national_insurance_number\nAB123456\n',
    'lowercase name in text': f'{M.lower()} {T.lower()}, dob 12/04/1971',
}
SECRETS = [M, T, M.upper(), T.upper(), 'Siân', "O'Brien", 'O&apos;Brien', 'ab123456c', 'AB123456', 'AB-12-34-56-C', NI,
           NI.replace(' ', ''), PLANTED['email'], "margaret.o'brien", 'zoë.thornbury', '41236985', '204577', '20-45-77',
           '20 45 77', 'gb33bukb20201555555555', '1971', 'Ashworth', M.lower(), T.lower(), 'Peggy', 'Łukasz', 'Wiśniewski', '/71']


def test_supplier_file_shapes_are_caught_and_scrubbed_with_nothing_left():
    for label, text in SHAPES.items():
        assert detect.scan_text(text, label), f'{label}: missed'
        safe, report = detect.gate(text, label)
        assert report['ok'], (label, report)
        leaked = [v for v in SECRETS if v in safe or v in json.dumps(report)]
        assert not leaked, f'{label}: {len(leaked)} planted values left after scrubbing'


def test_values_used_as_keys_never_reach_the_report():
    for key in ['mthornbury', 'margaret.thornbury', 'Margaret', PLANTED['email'], NI.replace(' ', '')]:
        found = detect.scan_text(json.dumps({key: {'date_of_birth': '1971-04-12'}}), 'k.json')
        assert found and all(key not in json.dumps(f.public()) for f in found), key


def test_safe_ranges_pass():
    ok = ('forename,surname,birth_date,ni_number,email,sort_code,account_number\n'
          'Aisha,Patel,1980-01-01,QQ 12 34 56 A,person1@example.com,00-12-34,00000000\n'
          'Tom,Nowak,1990-05-05,,someone@acme.test,,\n')
    assert detect.scan_text(ok, 'ok.csv', FICTIONAL) == []
    assert detect.scan_text('IBAN GB82WEST12345698765432 from the documentation', 'doc.txt') == []   # published example
    assert detect.scan_text('IBAN GB00BUKB20201555555555', 'bad.txt') == []                          # check digits fail
    # a fictional name without a date of birth, or a real-looking name without one, is not a person record
    assert detect.scan_text('first_name,last_name,start_date\nMargaret,Thornbury,2020-01-01\n', 'x.csv') == []
    # a date of birth that makes no living adult (age under 16 or over 100) is not counted
    assert detect.scan_text('first_name,last_name,birth_date\nMargaret,Thornbury,1890-01-01\n', 'x.csv') == []
    for prefix in ['QQ', 'DA', 'FA', 'AD', 'AO', 'BG', 'GB', 'NK', 'TN', 'ZZ']:
        assert detect.scan_text(f'NI {prefix} 12 34 56 A', 'ni.txt') == [], prefix


def test_every_committed_engine_file_holds_no_real_looking_people():
    files = [p for p in (ROOT / 'engine').rglob('*') if p.is_file() and p.suffix in {'.csv', '.json', '.xml', '.yaml', '.md', '.xslt', '.txt'}]
    assert len(files) > 20
    hits = []
    for p in files:
        hits += [f.public() for f in detect.scan_text(p.read_text(encoding='utf-8'), str(p.relative_to(ROOT)), FICTIONAL)]
    assert hits == []


def test_generator_values_come_from_ranges_no_real_person_holds():
    # NI numbers start QQ (HMRC never issues Q), e-mails use example.com, phones the Ofcom drama range.
    rows, _ = testdata.generate({'fields': [
        {'alias': a, 'record': 'r', 'field_id': a, 'type': 'text', 'concept': a, 'transform': [], 'source': {'kind': 'workday'}}
        for a in ['national_insurance_number', 'email', 'phone', 'first_name', 'last_name']]}, n=12)
    for r in rows:
        assert r['national_insurance_number'].startswith('QQ')
        assert r['email'].endswith('@example.com')
        assert r['phone'].startswith('07700 900')
        assert r['first_name'] in FICTIONAL and r['last_name'] in FICTIONAL


def test_sec003_scan_covers_the_engine_folder():
    out = subprocess.run([sys.executable, str(ROOT / 'pipeline' / 'scan_public.py'), '--clearances',
                          str(ROOT / 'security' / 'pii' / 'engine_clearances.json'), str(ROOT / 'engine')],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]


def test_cli_check_fails_on_a_real_looking_sample(tmp_path):
    f = tmp_path / 'sample.csv'
    f.write_text(CSV)
    out = subprocess.run([sys.executable, str(ROOT / 'security' / 'pii' / 'detect.py'), 'check', str(f)], capture_output=True, text=True)
    assert out.returncode == 1
    assert all(v not in out.stdout for v in PLANTED.values())
    out = subprocess.run([sys.executable, str(ROOT / 'security' / 'pii' / 'detect.py'), 'scrub', str(f), '--out', str(tmp_path / 'safe.csv')], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout
    assert all(v not in (tmp_path / 'safe.csv').read_text() for v in PLANTED.values())
