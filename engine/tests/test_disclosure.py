"""INT-014: disclosure record, staff sheet and register from every outbound build."""
import csv, json, os, re, sys
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import disclosure, security

EX = os.path.join(os.path.dirname(__file__), '..', 'examples')
OUTBOUND = ('papdis', 'scim', 'census')


def out(name, *f):
    return os.path.join(EX, name, 'out', *f)


def mapping(name):
    return yaml.safe_load(open(out(name, 'mapping.yaml')))


@pytest.mark.parametrize('name', OUTBOUND)
def test_disclosure_lists_exactly_the_sourced_fields(name):
    m, d = mapping(name), json.load(open(out(name, 'disclosure.json')))
    sourced = [(r['record'], r['field_id']) for r in m['fields'] if r['source']['kind'] == 'workday']
    assert [(f['record'], f['field_id']) for f in d['personal_fields']] == sourced
    assert [(f['record'], f['field_id']) for f in d['blank_fields']] == \
        [(r['record'], r['field_id']) for r in m['fields'] if r['source']['kind'] in ('blank', 'unmapped')]
    md = open(out(name, 'DISCLOSURE.md')).read()
    for f in d['personal_fields']:
        assert f"| {f['name']} |" in md
    for k in ('Recipient', 'Purpose', 'Frequency', 'Retention at the recipient', 'Fields left blank'):
        assert k in md
    assert '## Disclosure record' in open(out(name, 'FDD.md')).read()      # at the top of the FDD
    assert os.path.exists(out(name, 'STAFF_SHEET.md'))


@pytest.mark.parametrize('name', OUTBOUND)
def test_classes_come_from_the_security_design(name):
    sec = json.load(open(out(name, 'security', 'summary.json')))
    cls = {(f['record'], f['field_id']): f['class'] for f in sec['fields']}
    for f in json.load(open(out(name, 'disclosure.json')))['personal_fields']:
        assert f['class'] == cls[(f['record'], f['field_id'])]
        assert f['special_category'] == (f['class'] == 'special_category')


def test_a_field_without_a_class_is_shown_unclassified_not_dropped():
    m = {'map': {'map_version': 'x'}, 'fields': [
        {'record': 'd', 'field_id': 'a', 'name': 'NewThing', 'required': 'M', 'source': {'kind': 'workday'}, 'class': None}]}
    rec = disclosure.record({'spec_id': 's', 'supplier': {'name': 'S'}}, m, {}, {})
    assert rec['personal_fields'][0]['class'] is None
    assert '| unclassified |' in disclosure.disclosure_md(rec)
    assert '**Unclassified:** New thing' in disclosure.staff_md(rec)


@pytest.mark.parametrize('name', OUTBOUND)
def test_staff_sheet_has_no_system_names_or_field_codes(name):
    sheet = open(out(name, 'STAFF_SHEET.md')).read()
    m = mapping(name)
    banned = {'Workday', 'CF_', 'Worker >', 'Custom Object'}
    for r in m['fields']:
        s = r['source']
        for k in ('raas_field', 'table', 'column', 'ws_path', 'domain', 'was'):
            if s.get(k):
                banned.add(str(s[k]))
        if s.get('calculated_field'):
            banned.add(s['calculated_field'].split(':')[0])
        if r.get('security_domain'):
            banned.add(r['security_domain'])
        banned.add(r['field_id']) if '_' in r['field_id'] else None
    # code-like tokens only: object paths, domains, column codes and calculated field names (plain words such as
    # 'Gender' are both a report field and the everyday word)
    banned = {b for b in banned if b in ('Workday', 'CF_', 'Worker >', 'Custom Object') or re.search(r'[_:>.]', b)}
    hits = sorted(b for b in banned if len(b) > 3 and re.search(r'(?<![A-Za-z])' + re.escape(b) + r'(?![A-Za-z])', sheet))
    assert not hits, hits
    assert 'If something is wrong' in sheet and 'HR self-service' in sheet


def test_papdis_staff_sheet_lists_every_blank_field():
    d = json.load(open(out('papdis', 'disclosure.json')))
    sheet = open(out('papdis', 'STAFF_SHEET.md')).read()
    part = sheet.split('## What we do not send')[1].split('## If something is wrong')[0]
    assert len(d['blank_fields']) == 24 and len(re.findall(r'^- ', part, re.M)) == 24   # 18 agreed blank + 6 by INT-016


@pytest.mark.parametrize('name', OUTBOUND)
def test_staff_sheet_never_says_a_detail_is_both_sent_and_not_sent(name):
    sheet = open(out(name, 'STAFF_SHEET.md')).read()
    sent_part, rest = sheet.split('## What we do not send')
    not_sent = re.findall(r'^- (.+)$', rest.split('## If something is wrong')[0], re.M)
    sent = {lab for line in re.findall(r'^- \*\*.*?:\*\* (.+)$', sent_part, re.M) for lab in line.split(', ')}
    assert not (set(not_sent) & sent), set(not_sent) & sent


def test_tables_survive_a_pipe_and_register_keeps_fields_with_the_same_label(tmp_path):
    rec = {'recipient': 'A|B', 'personal_fields': [
        {'name': 'x|1', 'label': 'Same', 'class': 'public', 'special_category': False},
        {'name': 'x2', 'label': 'Same', 'class': 'public', 'special_category': False}]}
    os.makedirs(tmp_path / 'i' / 'out')
    (tmp_path / 'i' / 'out' / 'disclosure.json').write_text(json.dumps(rec))
    disclosure.write_register(str(tmp_path))
    md = (tmp_path / 'REGISTER.md').read_text().splitlines()
    head = next(l for l in md if l.startswith('| What it is'))
    row = next(l for l in md if l.startswith('| Same'))
    assert head.count('|') == 3 and row.count('|') == 3 and 'x/1 (public), x2 (public)' in row


def test_register_lists_supplier_by_field_for_every_example():
    rows = list(csv.DictReader(open(os.path.join(EX, 'register.csv'))))
    for name in OUTBOUND:
        d = json.load(open(out(name, 'disclosure.json')))
        assert [(r['supplier_field'], r['class']) for r in rows if r['integration'] == name] == \
            [(f['name'], f['class'] or 'unclassified') for f in d['personal_fields']]
    md = open(os.path.join(EX, 'REGISTER.md')).read()
    assert all(f'{n} (' in md for n in OUTBOUND)
    for r in rows:
        assert f"{r['supplier_field']} ({r['class']})" in md


def test_register_is_rebuilt_from_what_is_on_disk(tmp_path):
    for n in ('a', 'b'):
        os.makedirs(tmp_path / n / 'out')
        (tmp_path / n / 'out' / 'disclosure.json').write_text(json.dumps({'recipient': n.upper(), 'personal_fields': [
            {'name': 'F', 'label': 'Thing', 'class': None, 'special_category': False}]}))
    disclosure.write_register(str(tmp_path))
    assert (tmp_path / 'register.csv').read_text().splitlines()[1:] == ['a,A,Thing,F,unclassified,no', 'b,B,Thing,F,unclassified,no']
