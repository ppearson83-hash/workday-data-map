"""HR-024 (migration 0022): personal details change only through events.

Seed people: person n has id md5('person:'||n). Person 6 is given hr_admin here; person 42 acts for themselves.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_person_detail_events.py -q
"""
import hashlib, json, os, uuid
import pytest

from test_server_set_audit import CORE, W, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
AGENT = 'claude-test-agent'
TABLES = ('person_contact', 'person_identity', 'person_relationship', 'person_statutory', 'person_special_category')


def pid(n):
    return str(uuid.UUID(hashlib.md5(f'person:{n}'.encode()).hexdigest()))


class Details(W):
    def as_(self, n, q, agent=None):
        return self.session(pid(n), q, agent=agent)

    def ok(self, n, q, agent=None):
        r = self.as_(n, q, agent)
        assert r.returncode == 0, r.stderr
        return self.last(r)

    def history(self, n, viewer, table):
        out = self.ok(viewer, f"""select coalesce(jsonb_agg(h), '[]') from person_detail_history('{pid(n)}') h
                                 where h.table_name = '{table}';""")
        return json.loads(out)


@pytest.fixture(scope='module')
def w():
    name = f'core_hr024_{uuid.uuid4().hex[:10]}'
    login = f'hr024_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Details(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_admin', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(6)}' and upper_inf(a.recorded_during) limit 1;""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def test_direct_writes_are_refused(w):
    for t in TABLES:
        for q in (f"update {t} set person_id = person_id;", f"delete from {t};",
                  f"insert into {t} (person_id) values ('{pid(42)}');"):
            r = w.as_(42, q)
            assert r.returncode and 'permission denied' in r.stderr, (q, r.stderr)
    for q in ("update person set preferred_name = 'x';", "delete from person;"):
        r = w.as_(42, q)
        assert r.returncode and 'permission denied' in r.stderr, q
    for h in ('person_contact_history', 'person_identity_history'):
        r = w.as_(42, f"insert into {h} (person_id, change, data, event_id) values ('{pid(42)}', 'insert', '{{}}', 1);")
        assert r.returncode and 'permission denied' in r.stderr


def test_changing_an_address_writes_one_event_and_a_new_version(w):
    before = int(w.val('select count(*) from event_log'))
    w.ok(42, f"""select person_set_contact('{pid(42)}', '{{"line1": "1 Old Road", "country": "GB"}}', 'old@example.test', null);""")
    ev = int(w.ok(42, f"""select person_set_contact('{pid(42)}', '{{"line1": "2 New Road", "country": "GB"}}', 'old@example.test', null);""",
                  agent=AGENT))
    assert int(w.val('select count(*) from event_log')) == before + 2
    e = json.loads(w.val(f"select row_to_json(e) from event_log e where id = {ev}"))
    assert (e['event_type'], e['actor_person_id'], e['via_agent'], e['subject_id']) == \
           ('person.detail.changed', pid(42), AGENT, pid(42))
    assert e['payload'] == {'table': 'person_contact', 'key': {}, 'change': 'update', 'fields': ['home_address']}
    assert 'Road' not in json.dumps(e['payload']) and e['previous'] is None      # no value in the general log
    h = w.history(42, 42, 'person_contact')
    assert [x['data']['home_address']['line1'] for x in h] == ['1 Old Road', '2 New Road']
    assert h[0]['recorded_during'].endswith(')') and not h[0]['recorded_during'].endswith(',)')   # closed
    assert h[1]['recorded_during'].endswith(',)') and h[1]['via_agent'] == AGENT                    # open, by the agent
    # The live row says which event made it.
    assert int(w.val(f"select event_id from person_contact where person_id = '{pid(42)}'")) == ev
    # Writing the same values again is no change: no event, no version.
    w.ok(42, f"""select person_set_contact('{pid(42)}', '{{"line1": "2 New Road", "country": "GB"}}', 'old@example.test', null);""")
    assert int(w.val('select count(*) from event_log')) == before + 2


def test_restore_is_a_new_event_and_nothing_is_removed(w):
    w.ok(6, f"select person_set_identity('{pid(43)}', 'national_id', 'AB123456C', 'GB');")
    wrong = int(w.ok(6, f"select person_set_identity('{pid(43)}', 'national_id', 'ZZ999999Z', 'GB');"))
    rows_before = int(w.val("select count(*) from person_identity_history"))
    events_before = int(w.val('select count(*) from event_log'))
    back = int(w.ok(6, f"select person_detail_restore({wrong});"))
    assert w.val(f"select id_value from person_identity where person_id = '{pid(43)}'") == 'AB123456C'
    assert int(w.val(f"select rescinds_event_id from event_log where id = {back}")) == wrong
    assert int(w.val('select count(*) from event_log')) == events_before + 1
    assert int(w.val("select count(*) from person_identity_history")) == rows_before + 1
    h = w.history(43, 6, 'person_identity')
    assert [x['data']['id_value'] for x in h] == ['AB123456C', 'ZZ999999Z', 'AB123456C']
    assert h[-1]['reverses_event_id'] == wrong
    # The person sees their own history; someone without gov_id access does not, and cannot restore.
    assert len(w.history(43, 43, 'person_identity')) == 3
    assert w.history(43, 44, 'person_identity') == []
    r = w.as_(44, f"select person_detail_restore({wrong});")
    assert r.returncode and 'no write access' in r.stderr


def test_an_employee_cannot_change_their_own_identity_or_someone_elses_contact(w):
    r = w.as_(42, f"select person_set_identity('{pid(42)}', 'national_id', 'X');")
    assert r.returncode and 'no write access' in r.stderr
    r = w.as_(42, f"select person_set_contact('{pid(43)}', null, 'x@example.test', null);")
    assert r.returncode and 'no write access' in r.stderr


def test_a_relationship_is_ended_not_deleted(w):
    w.ok(42, f"select person_set_relationship('{pid(42)}', '{pid(45)}', 'emergency_contact', current_date - 10);")
    w.ok(42, f"select person_end_relationship('{pid(42)}', '{pid(45)}', 'emergency_contact');")
    assert w.val(f"""select (upper(valid_during) = current_date + 1)::text from person_relationship
                     where person_id = '{pid(42)}' and related_person_id = '{pid(45)}'""") == 'true'
    assert [x['change'] for x in w.history(42, 42, 'person_relationship')] == ['insert', 'update']


def test_history_only_grows_and_its_time_is_the_servers(w):
    for q in ("update person_contact_history set data = '{}'", "delete from person_contact_history",
              "truncate person_identity_history", "update person_history set recorded_during = tstzrange('2000-01-01', null)"):
        r = w.sql(q + ';', check=False)                                       # even the owner
        assert r.returncode and 'append-only' in r.stderr, q
    # A history row written by hand (the owner) gets the server's time, not the one it brings.
    ev = w.val("insert into event_log (event_type, subject_type, actor_service) values ('x', 'person', 'svc') returning id")
    got = w.val(f"""insert into person_history (person_id, row_key, data, change, event_id, recorded_during)
                    values ('{pid(50)}', '{{"probe": 1}}', '{{}}', 'update', {ev}, tstzrange('2000-01-01', null))
                    returning (lower(recorded_during) > now() - interval '1 minute')::text""")
    assert got == 'true'


def test_loads_are_recorded_too(w):
    # The owner (a load: no session) writes directly; the change still gets an event and a version.
    w.sql(f"update person set preferred_name = 'Loaded Name' where id = '{pid(50)}'")
    e = json.loads(w.val(f"""select row_to_json(e) from event_log e where subject_id = '{pid(50)}'
                             and event_type = 'person.detail.changed' order by id desc limit 1"""))
    assert e['actor_service'] == 'load' and e['payload']['fields'] == ['preferred_name']
    assert w.val(f"""select data ->> 'preferred_name' from person_history where person_id = '{pid(50)}'
                     and upper_inf(recorded_during)""") == 'Loaded Name'


def test_every_existing_row_got_a_first_version(w):
    for live, hist, pk in (('person', 'person_history', 'id'), ('person_identity', 'person_identity_history', 'person_id')):
        missing = w.val(f"""select count(*) from {live} x where not exists (select 1 from {hist} h
                            where h.person_id = x.{pk} and upper_inf(h.recorded_during))""")
        assert missing == '0', live


def test_special_category_before_values_stay_in_their_class(w):
    w.ok(42, f"""select person_set_special_category('{pid(42)}', 'disability', '{{"adjustment": "screen reader"}}', false,
                 'reasonable_adjustment');""")
    ev = int(w.ok(42, f"select person_set_special_category('{pid(42)}', 'disability', null, true, 'reasonable_adjustment');"))
    e = json.loads(w.val(f"select row_to_json(e) from event_log e where id = {ev}"))
    assert 'screen reader' not in json.dumps(e)
    assert w.val(f"""select string_agg(prefer_not_to_say::text, ',' order by id) from person_special_category_history
                     where person_id = '{pid(42)}' and category = 'disability' and event_id is not null""") == 'false,true'
    back = int(w.ok(42, f"select person_detail_restore({ev});"))
    assert w.val(f"""select value ->> 'adjustment' from person_special_category
                     where person_id = '{pid(42)}' and category = 'disability'""") == 'screen reader'
    assert int(w.val(f"select rescinds_event_id from event_log where id = {back}")) == ev
