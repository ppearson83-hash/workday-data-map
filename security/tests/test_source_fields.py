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


@pytest.mark.parametrize('entry', [
    {'field': 'event_record.awaiting_persons', 'checks': ['BP-02'], 'personal': True, 'domains': ['Public Reporting Items']},
    {'field': 'event_record.awaiting_roles', 'checks': ['BP-02'], 'domains': ['Public Reporting Items']},   # personal stated
    {'field': 'event_record.awaiting_roles', 'checks': [], 'personal': False, 'domains': ['Public Reporting Items']},
    {'field': 'awaitingRoles', 'checks': ['BP-02'], 'personal': False, 'domains': ['Public Reporting Items']},
    {'field': 'event_record.awaiting_roles', 'checks': ['BP-02'], 'personal': False},   # no domains: never the table's
])
def test_a_person_field_or_an_unscoped_entry_is_refused(tmp_path, entry):
    f = tmp_path / 'source_fields.json'
    f.write_text(json.dumps({'fields': [entry]}))
    with pytest.raises(ValueError):
        plan.load_source_fields(f)


def test_a_field_of_a_table_the_catalog_lacks_is_refused():
    bad = [{'field': 'no_such_table.x', 'table': 'no_such_table', 'column': 'x', 'checks': ['BP-02'], 'personal': False,
            'domains': ['Public Reporting Items']}]
    with pytest.raises(ValueError):
        plan.build_plan(['BP-02'], extra=bad)
