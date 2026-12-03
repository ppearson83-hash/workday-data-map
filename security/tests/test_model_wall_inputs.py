"""SEC-010: the walled-column list and the input check that AI-007's embedding build (and anything else that feeds
a model) runs first; and the employee-facing statement of the rule, which must name these tests."""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'security', 'wall'))
import walled  # noqa: E402


def test_the_walled_list_is_every_special_category_bank_and_id_column():
    cols = walled.walled_columns()
    assert ('core', 'person_special_category', 'value') in cols
    assert ('core', 'person_bank_account', 'iban') in cols
    assert ('core', 'person_identity', 'id_value') in cols
    assert ('core', 'leave_request', 'reason') in cols
    assert ('finance', 'party_bank_account', 'iban') in cols
    assert not any(t == 'person_contact' for _, t, _ in cols)


def test_an_embedding_input_naming_a_walled_column_table_or_store_is_refused(tmp_path):
    ok = ['map.tables', 'core.person_contact.email', 'kb/snapshot/hr/kb_manifest.json', 'kb/snapshot/hr/docs']
    bad = ['person_special_category.value', 'core.person_bank_account.iban', 'person_identity',
           'core.leave_request.reason', 'leave_request', '/mnt/project-files/tenant-captures/x/workers.json',
           # Any case, quotes or schema; any column of a walled table (a new one, or *); a table the register does
           # not know; a column named like a walled value.
           'public.person_identity', '"PERSON_IDENTITY"."ID_VALUE"', 'person_identity.new_column', 'person_identity.*',
           'leave_request.start_date', 'no_such_table.x', 'map.person_identity', 'core.export.IBAN']
    assert walled.check(ok) == []
    assert [i for i, _ in walled.check(bad)] == bad
    # A file that carries a walled field by name is refused, whatever it is called.
    f = tmp_path / 'export.json'
    f.write_text(json.dumps([{'name': 'A', 'iban': 'GB82WEST12345698765432'}]))
    g = tmp_path / 'export.csv'
    g.write_text('name,sort_code,account_no\nA,12-34-56,31926819\n')
    f2 = tmp_path / 'upper.json'
    f2.write_text(json.dumps([{'name': 'A', 'IBAN': 'x'}]))
    g2 = tmp_path / 'upper.csv'
    g2.write_text('Name;IBAN\nA;x\n')
    h = tmp_path / 'notes.md'
    h.write_text('# How leave works\n\nA reason is optional.\n')
    assert [i for i, _ in walled.check([str(f), str(g), str(f2), str(g2), str(h)])] == [str(f), str(g), str(f2), str(g2)]
    # A folder is checked file by file; a pattern or a path that is not there yet cannot be checked, so is refused.
    d = tmp_path / 'dd'
    d.mkdir()
    (d / 'a.md').write_text('# Notes\n')
    clean = tmp_path / 'clean'
    clean.mkdir()
    (clean / 'a.md').write_text('# Notes\n')
    (d / 'b.json').write_text(json.dumps([{'iban': 'x'}]))
    link = tmp_path / 'linked'
    link.symlink_to(d, target_is_directory=True)                   # a link to a folder is followed
    nest = tmp_path / 'nest'
    nest.mkdir()
    (nest / 'inner').symlink_to(d, target_is_directory=True)        # and so is a link inside one
    bad_paths = [str(d), str(d / '*.json'), str(tmp_path / 'later.json'), str(link), str(nest)]
    assert [i for i, _ in walled.check(bad_paths + [str(clean)])] == bad_paths


def test_the_cli_fails_on_a_walled_input(tmp_path):
    p = tmp_path / 'inputs.json'
    p.write_text(json.dumps(['map.tables', 'person_special_category.value']))
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'security', 'wall', 'walled.py'), 'check', str(p)],
                       capture_output=True, text=True)
    assert r.returncode == 1 and 'walled: person_special_category.value is in person_special_category' in r.stdout and 'map.tables' not in r.stdout, r.stdout


def test_the_employee_statement_names_tests_that_exist():
    """security/wall/RULE.md is the rule as employees read it. Each promise names the test that keeps it; every named
    test must exist, and every SEC-010 test must be named, so the statement and the tests cannot drift apart."""
    text = open(os.path.join(ROOT, 'security', 'wall', 'RULE.md'), encoding='utf-8').read()
    named = set(re.findall(r'`((?:test_)[a-z0-9_]+)`', text))
    sources = {
        os.path.join(ROOT, 'blueprint', 'core', 'tests', 'test_model_wall.py'),
        os.path.join(ROOT, 'security', 'tests', 'test_model_wall_inputs.py'),
    }
    defined = set()
    for s in sources:
        defined |= set(re.findall(r'^def (test_[a-z0-9_]+)\(', open(s, encoding='utf-8').read(), re.M))
    # Other areas' tests the statement also names (HR-025: pronouns). They must exist; they need not all be named.
    elsewhere = set(re.findall(r'^def (test_[a-z0-9_]+)\(', open(os.path.join(ROOT, 'blueprint', 'core', 'tests',
                    'test_self_described_gender.py'), encoding='utf-8').read(), re.M))
    js = open(os.path.join(ROOT, 'security', 'wall', 'test', 'redact.test.mjs'), encoding='utf-8').read()
    js_named = set(re.findall(r"test\('([^']+)'", js))
    named_js = set(re.findall(r'"([^"]+)" \(redact\.test\.mjs\)', re.sub(r'\s+', ' ', text)))
    assert named and named <= defined | elsewhere, named - defined - elsewhere
    assert defined <= named, f'SEC-010 tests the statement does not name: {sorted(defined - named)}'
    assert named_js and named_js <= js_named and js_named <= named_js, (named_js, js_named)


def test_every_register_column_named_like_a_walled_value_is_walled():
    """A column called iban, id_value, ethnicity and so on anywhere in the register must carry a walled class, or the
    file check and the register would disagree about what such a field is."""
    import csv
    with open(walled.REGISTER, newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    wrong = sorted({f"{r['area']}.{r['table']}.{r['column']} ({r['sensitivity_class']})" for r in rows
                    if r['column'] in walled.VALUE_FIELDS and r['sensitivity_class'] not in walled.WALLED_CLASSES})
    assert wrong == [], wrong
