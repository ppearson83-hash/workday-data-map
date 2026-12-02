"""SEC-022: sample files reach a model only after the real-people check (run by pytest in CI)."""
import importlib.util
import json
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
# The generator's declared fictional names. 'Jane' is its middle name (engine/ie/testdata.py guess()).
FICTIONAL = set(getattr(testdata, 'FICTIONAL_NAMES', [*testdata.FIRST, *testdata.LAST, 'Jane']))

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


def test_safe_ranges_pass():
    ok = ('forename,surname,birth_date,ni_number,email,sort_code,account_number\n'
          'Aisha,Patel,1980-01-01,QQ 12 34 56 A,person1@example.com,00-12-34,12345678\n'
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


def test_every_committed_engine_example_holds_no_real_looking_people():
    files = [p for p in (ROOT / 'engine' / 'examples').rglob('*') if p.is_file()]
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
