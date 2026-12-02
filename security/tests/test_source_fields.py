"""SEC-043: a field a data source returns that the catalog lacks enters the read plan only as security decided it."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'security' / 'pull_gate'))
import pull_notice as notice  # noqa: E402
import pull_plan as plan  # noqa: E402

PERSON_FIELDS = ('awaiting_persons', 'assigned', 'assigned_to_worker', 'completed_by')


def test_bp_02_reads_the_awaiting_roles_and_no_person_field_with_the_same_domains():
    with_role = plan.build_plan(['BP-02'])
    without = plan.build_plan(['BP-02'], extra=[])
    assert 'event_record.awaiting_roles' in with_role['fields'] and 'event_record.awaiting_roles' not in without['fields']
    assert with_role['domains'] == without['domains'], 'the role field is secured by its table: no new grant'
    assert not [f for f in with_role['fields'] if f.split('.', 1)[1] in PERSON_FIELDS]
    # only the check security named gets it
    assert 'event_record.awaiting_roles' not in plan.build_plan(['BP-06'])['fields']


def test_every_source_field_is_organisation_data_of_a_catalog_table():
    entries = plan.load_source_fields()
    assert entries, 'SEC-043 added one'
    cat = plan.default_catalog()
    for e in entries:
        assert e['personal'] is False and cat.has(e['table']) and not cat.has(e['table'], e['column'])
        assert e['column'] not in PERSON_FIELDS and e['label'] and e['why'] and e['decided'] and e['domains']
        assert not notice.personal(e['table'], e['column']), 'the notice lists it under the organisation'


DOM = ['Public Reporting Items']


@pytest.mark.parametrize('entry', [
    {'field': 'event_record.awaiting_persons', 'checks': ['BP-02'], 'personal': True, 'domains': DOM},
    {'field': 'event_record.awaiting_persons', 'checks': ['BP-02'], 'personal': False, 'domains': DOM},   # F2: by name
    {'field': 'event_record.assigned_to_worker', 'checks': ['BP-02'], 'personal': False, 'domains': DOM},
    {'field': 'event_record.completed_by_user', 'checks': ['BP-02'], 'personal': False, 'domains': DOM},
    {'field': 'event_record.awaiting_roles', 'checks': ['BP-02'], 'domains': DOM},      # personal must be stated
    {'field': 'event_record.awaiting_roles', 'checks': [], 'personal': False, 'domains': DOM},
    {'field': 'event_record.awaiting_roles', 'checks': 'BP-02', 'personal': False, 'domains': DOM},       # F3: a string
    {'field': 'event_record.awaiting_roles', 'checks': ['BP-02'], 'personal': False, 'domains': 'Public Reporting Items'},
    {'field': 'event_record.awaiting_roles', 'checks': ['BP-02'], 'personal': False, 'domains': ['']},
    {'field': 'awaitingRoles', 'checks': ['BP-02'], 'personal': False, 'domains': DOM},
    {'field': 'event_record.awaiting_roles', 'checks': ['BP-02'], 'personal': False},   # no domains: never the table's
])
def test_a_person_field_a_loose_type_or_an_unscoped_entry_is_refused(tmp_path, entry):
    f = tmp_path / 'source_fields.json'
    f.write_text(json.dumps({'fields': [entry]}))
    with pytest.raises(ValueError):
        plan.load_source_fields(f)


def entry(field, checks=('BP-02',), domains=('Worker Data: Workers',)):
    t, c = field.split('.', 1)
    return {'field': field, 'table': t, 'column': c, 'checks': list(checks), 'personal': False, 'domains': list(domains)}


def test_an_entry_never_overrides_the_catalog_or_reaches_other_checks():
    # F1: the review's probe. A catalog column with a made-up check would have added a domain to BP-02's grant
    for bad in (entry('event_record.status', checks=['ZZ-99']), entry('event_record.status'),
                entry('no_such_table.x'), entry('event_record.awaiting_roles', checks=['ZZ-99'])):
        with pytest.raises(ValueError):
            plan.build_plan(['BP-02'], extra=[bad])
    # an entry for another check adds nothing, and its domains never reach this plan
    base = plan.build_plan(['BP-02'], extra=[])
    other = plan.build_plan(['BP-02'], extra=[entry('event_record.awaiting_roles', checks=['BP-06'])])
    assert (other['fields'], other['domains']) == (base['fields'], base['domains'])
    # for its own check it adds the field with its own domains only
    own = plan.build_plan(['BP-02'], extra=[entry('event_record.awaiting_roles')])
    assert set(own['fields']) - set(base['fields']) == {'event_record.awaiting_roles'}
    assert {d['domain'] for d in own['domains']} - {d['domain'] for d in base['domains']} == {'Worker Data: Workers'}


def test_a_source_field_never_relabels_a_catalog_field_in_the_notice(tmp_path, monkeypatch):
    f = tmp_path / 'source_fields.json'
    f.write_text(json.dumps({'fields': [{'field': 'event_record.status', 'label': 'Something Else', 'checks': ['BP-02'],
                                         'personal': False, 'domains': DOM}]}))
    monkeypatch.setattr(plan, 'SOURCE_FIELDS', f)
    monkeypatch.setattr(plan.load_source_fields, '__defaults__', (f,))
    assert notice.field_labels(['event_record.status'])['event_record.status'] == 'Status'


def test_a_source_field_on_a_person_table_is_refused_by_the_notice(tmp_path, monkeypatch):
    f = tmp_path / 'source_fields.json'
    f.write_text(json.dumps({'fields': [{'field': 'worker.awaiting_roles', 'checks': ['BP-02'], 'personal': False,
                                         'domains': DOM}]}))
    monkeypatch.setattr(plan.load_source_fields, '__defaults__', (f,))
    with pytest.raises(ValueError):
        notice.refuse_personal_source_fields()
