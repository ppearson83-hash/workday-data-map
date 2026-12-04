"""INT-015: a live run needs a named owner sign-off on the mapping exactly as it stands."""
import json, os, sys
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import build, run_integration, signoff
from test_security_design import EX, copy

OUTBOUND = ('papdis', 'scim', 'census')


def built(tmp_path, name, change=None):
    d = copy(tmp_path, name, change)
    build.run(d)
    return d


def sign(d, names=None):
    doc = signoff.request(d)
    names = names or {'hr_owner': 'Example HR Director', 'finance_owner': 'Example Finance Controller'}
    doc['signed'] = [{'role': s['role'], 'name': names[s['role']], 'at': '2026-12-02'} for s in doc['signed']]
    open(os.path.join(d, 'signoff.yaml'), 'w').write(yaml.safe_dump(doc, sort_keys=False))
    return doc


def control(d):
    """INT-017: a money file also needs the source's figures and a runs folder; here the synthetic extract's own."""
    spec = yaml.safe_load(open(os.path.join(d, 'spec.yaml')))
    if not spec.get('money'):
        return []
    rec = json.load(open(os.path.join(d, 'out', 'test', 'run_record.json')))
    p = os.path.join(d, 'control.json')
    json.dump({**rec['source'], 'ref': 'synthetic pay run'}, open(p, 'w'))
    prm = os.path.join(d, 'params.yaml')   # the launch parameters name the period
    yaml.safe_dump(yaml.safe_load(open(os.path.join(d, 'decisions.yaml')))['test_parameters'], open(prm, 'w'))
    return ['--control', p, '--runs', os.path.join(d, 'runs'), '--params', prm]


def run(d, *extra, capsys=None):
    rc = run_integration.main([d, os.path.join(d, 'out', 'test', 'raas_sample.json'), '-o', os.path.join(d, 'live.out'), *control(d), *extra])
    return rc, (capsys.readouterr().err if capsys else '')


@pytest.mark.parametrize('name', OUTBOUND)
def test_unsigned_mapping_is_refused_naming_the_missing_sign_off(tmp_path, capsys, name):
    d = built(tmp_path, name)
    rc, err = run(d, capsys=capsys)
    assert rc == 2 and 'no sign-off' in err and not os.path.exists(os.path.join(d, 'live.out'))
    assert json.load(open(os.path.join(EX, name, 'out', 'test', 'test_report.json')))['signoff']['status'] == 'unsigned'


@pytest.mark.parametrize('name', ('papdis', 'scim'))
def test_signed_mapping_runs_and_one_added_field_voids_it(tmp_path, capsys, name):
    d = built(tmp_path, name)
    sign(d)
    assert run(d, capsys=capsys)[0] == 0 and os.path.getsize(os.path.join(d, 'live.out')) > 0
    before = signoff.mapping_sha256(yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml'))))
    extra = {'papdis': ('email_address', 'Provider emails annual statements'), 'scim': ('cost_center', 'Charge-back by cost centre')}[name]
    dec = yaml.safe_load(open(os.path.join(d, 'decisions.yaml')))
    dec.setdefault('fields', {})[extra[0]] = {'send_reason': extra[1]}
    open(os.path.join(d, 'decisions.yaml'), 'w').write(yaml.safe_dump(dec, sort_keys=False))
    build.run(d)
    after = signoff.mapping_sha256(yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml'))))
    assert after != before
    rc, err = run(d, capsys=capsys)
    assert rc == 2 and 'mapping changed since sign-off' in err


def test_amounts_need_a_finance_owner_who_is_not_the_hr_owner(tmp_path, capsys):
    d = built(tmp_path, 'papdis')
    doc = sign(d)
    assert [s['role'] for s in doc['signed']] == ['hr_owner', 'finance_owner']
    doc['signed'] = [s for s in doc['signed'] if s['role'] == 'hr_owner']
    open(os.path.join(d, 'signoff.yaml'), 'w').write(yaml.safe_dump(doc))
    rc, err = run(d, capsys=capsys)
    assert rc == 2 and 'missing sign-off: finance_owner' in err
    sign(d, {'hr_owner': 'Sam Example', 'finance_owner': 'sam example '})
    rc, err = run(d, capsys=capsys)
    assert rc == 2 and 'cannot be the only sign-off for both' in err
    s = built(tmp_path, 'scim')                                  # no amounts: HR alone signs
    assert [x['role'] for x in sign(s, {'hr_owner': 'Example HR Director'})['signed']] == ['hr_owner']
    assert run(s, capsys=capsys)[0] == 0


def test_sign_off_records_who_when_hash_blanks_and_decisions(tmp_path):
    d = built(tmp_path, 'papdis')
    doc = sign(d)
    m = yaml.safe_load(open(os.path.join(d, 'out', 'mapping.yaml')))
    spec = yaml.safe_load(open(os.path.join(d, 'spec.yaml')))
    assert doc['mapping_sha256'] == signoff.mapping_sha256(m, spec)
    assert 'national_insurance_number' in doc['agreed_blanks'] and 'DEC-001' in doc['decisions_accepted']
    assert all(s['name'] and s['at'] for s in yaml.safe_load(open(os.path.join(d, 'signoff.yaml')))['signed'])
    doc['agreed_blanks'] = doc['agreed_blanks'][1:]
    open(os.path.join(d, 'signoff.yaml'), 'w').write(yaml.safe_dump(doc))
    assert any('agreed_blanks' in p for p in signoff.check(m, signoff.load(d), spec))
    doc['agreed_blanks'] = [1, 'a']                              # malformed: refused, not a crash
    open(os.path.join(d, 'signoff.yaml'), 'w').write(yaml.safe_dump(doc))
    assert any('agreed_blanks' in p for p in signoff.check(m, signoff.load(d), spec))


def test_synthetic_runs_are_exempt_and_marked(tmp_path, capsys):
    d = built(tmp_path, 'scim')
    rc, err = run(d, '--synthetic', capsys=capsys)
    assert rc == 0 and 'SYNTHETIC TEST RUN' in err
    t = json.load(open(os.path.join(d, 'out', 'test', 'test_report.json')))
    assert t['signoff']['test_run'].startswith('synthetic data: exempt')


@pytest.mark.parametrize('name', OUTBOUND)
def test_tdd_says_not_to_deploy_before_sign_off(name):
    tdd = open(os.path.join(EX, name, 'out', 'TDD.md')).read()
    assert 'Do not deploy anything below before the mapping is signed off' in tdd and 'cannot stop' in tdd


def test_a_map_refresh_that_only_renames_a_domain_keeps_the_sign_off():
    m = yaml.safe_load(open(os.path.join(EX, 'papdis', 'out', 'mapping.yaml')))
    h = signoff.mapping_sha256(m)
    for r in m['fields']:
        r['source'].pop('domain', None)
        r['source']['confidence'] = 'low'
    assert signoff.mapping_sha256(m) == h


def _edit_yaml(path, fn):
    doc = yaml.safe_load(open(path))
    fn(doc)
    open(path, 'w').write(yaml.safe_dump(doc, sort_keys=False))


@pytest.mark.parametrize('edit', ['swap_order', 'alias', 'delimiter'])
def test_any_change_the_runtime_reads_voids_the_sign_off(tmp_path, capsys, edit):
    d = built(tmp_path, 'census')
    sign(d)
    assert run(d, capsys=capsys)[0] == 0
    mp, sp = os.path.join(d, 'out', 'mapping.yaml'), os.path.join(d, 'spec.yaml')
    if edit == 'swap_order':
        def f(m):
            a, b = [r for r in m['fields'] if r['record'] == 'member'][1:3]
            a['seq'], b['seq'] = b['seq'], a['seq']
        _edit_yaml(mp, f)
    elif edit == 'alias':
        _edit_yaml(mp, lambda m: [r for r in m['fields'] if r['record'] == 'member'][2].update(alias='date_of_birth'))
    else:
        _edit_yaml(sp, lambda s: s['format'].update(delimiter=';'))
    rc, err = run(d, capsys=capsys)
    assert rc == 2 and 'mapping changed since sign-off' in err


def test_same_person_is_caught_through_spacing_and_case_but_two_people_pass(tmp_path, capsys):
    d = built(tmp_path, 'census')
    sign(d, {'hr_owner': 'Alice  Smith', 'finance_owner': 'ALICE SMITH'})
    rc, err = run(d, capsys=capsys)
    assert rc == 2 and 'cannot be the only sign-off for both' in err
    doc = yaml.safe_load(open(os.path.join(d, 'signoff.yaml')))
    doc['signed'] = [{'role': 'hr_owner', 'name': 'Alice Smith', 'at': 'x'}, {'role': 'hr_owner', 'name': 'Bob Jones', 'at': 'x'},
                     {'role': 'finance_owner', 'name': 'Bob Jones', 'at': 'x'}]
    open(os.path.join(d, 'signoff.yaml'), 'w').write(yaml.safe_dump(doc))
    assert run(d, capsys=capsys)[0] == 0                         # Alice (HR) and Bob (Finance) are two people
