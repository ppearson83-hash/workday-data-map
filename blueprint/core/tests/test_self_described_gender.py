"""HR-025 (core 0051): legal sex and self-described gender are separate, each with an explicit 'prefer not to say';
only the person sets their own gender identity and pronouns; colleagues see pronouns only when the person shows them.

Same setup as test_core.py: a Postgres reached through PGHOST and friends, skipped when PGHOST is not set.
"""
import json
import os
import uuid

import pytest

from test_core import CORE, run
from test_model_wall import DB, pid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TAG = uuid.uuid4().hex[:8]
APP = f'hr025_app_{TAG}'
ME, MANAGER, COLLEAGUE, HR, PAYROLL = 42, 18, 3, 1, 2   # 18 is 42's manager in the seed
AGENT = {'agent': 'hr025-agent'}
PRONOUNS = f'they/them {TAG}'


class People(DB):
    def session(self, n, q, agent=None, login=APP, claims_agent=None):
        return super().session(n, q, agent=agent, login=login)


def position_of(db, n):
    return db.val(f"""select a.position_id from assignment a join employment e on e.id = a.employment_id
      where e.person_id = '{pid(n)}' and upper_inf(a.recorded_during) and a.valid_during @> current_date limit 1""")


@pytest.fixture(scope='module')
def db():
    d = People(f'core_hr025_{TAG}')
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {d.name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', d.name)
        run(os.path.join(CORE, 'seed.sh'), '-d', d.name)
        d.sql(f"""update person set auth_user_id = gen_random_uuid() where auth_user_id is null;
          create role {APP} login; grant core_app to {APP};
          insert into role_assignment (position_id, role_code, scope) values
            ('{position_of(d, HR)}', 'hr_admin', 'all'), ('{position_of(d, PAYROLL)}', 'payroll_admin', 'all');""")
        yield d
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {d.name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {APP}', check=False)


def refused(r):
    assert r.returncode != 0 and 'only the person' in r.stderr, (r.stdout, r.stderr)
    return True


def set_gender(db, by, of, value, declined=False, **kw):
    v = 'null' if declined else f"to_jsonb('{value}'::text)"
    return db.session(by, f"select person_set_special_category('{pid(of)}', 'gender_identity', {v}, {str(declined).lower()}, 'equality_monitoring');", **kw)


# ---------------------------------------------------------------------------------------------------------------
def test_legal_sex_prefer_not_to_say_is_told_apart_from_not_known(db):
    other = 43
    assert db.ok(HR, f"select person_set_statutory('{pid(ME)}', '1990-01-01', 'prefer_not_to_say', 'self') is not null;") == 't'
    db.ok(HR, f"select person_set_statutory('{pid(other)}', '1990-01-01', 'not_known');")
    q = f"""select string_agg(legal_sex || ':' || (legal_sex = 'prefer_not_to_say')::text || ':' || source, ',' order by person_id)
            from person_statutory where person_id in ('{pid(ME)}', '{pid(other)}');"""
    got = sorted(db.ok(PAYROLL, q).split(','))       # payroll reads legal sex without the special-category grant
    assert got == sorted(['prefer_not_to_say:true:self', 'not_known:false:hr']), got
    # Only the listed values: anything else (a gender identity, a free-text "declined") is refused.
    for bad in ('declined', 'non-binary', ''):
        r = db.session(HR, f"select person_set_statutory('{pid(ME)}', '1990-01-01', '{bad}', 'hr');")
        assert r.returncode != 0 and 'legal_sex' in r.stderr, (bad, r.stderr)
    # The person reads their own, and cannot change it themselves (legal sex changes go through HR).
    assert db.ok(ME, f"select legal_sex from person_statutory where person_id = '{pid(ME)}';") == 'prefer_not_to_say'
    assert db.session(ME, f"select person_set_statutory('{pid(ME)}', '1990-01-01', 'female', 'self');").returncode != 0


def test_a_person_sets_or_declines_their_own_gender_and_hr_cannot(db):
    me, other = 44, 45
    assert set_gender(db, me, me, f'non-binary {TAG}').returncode == 0
    row = lambda: db.ok(me, f"""select coalesce(value #>> '{{}}', '<null>') || '|' || prefer_not_to_say || '|' || (declared_by = '{pid(me)}')
                               from person_special_category where person_id = '{pid(me)}' and category = 'gender_identity';""")
    assert row() == f'non-binary {TAG}|false|true'
    assert set_gender(db, me, me, None, declined=True).returncode == 0
    assert row() == '<null>|true|true'                  # declined: a row, so a query tells it from never answered
    assert db.ok(me, f"select count(*) from person_special_category where person_id = '{pid(other)}' and category = 'gender_identity';") == '0'
    # HR administrators hold special-category write, but not over someone's self-described gender.
    r = set_gender(db, HR, me, 'woman')
    assert refused(r)
    assert refused(set_gender(db, HR, other, 'woman'))
    assert row() == '<null>|true|true'
    # Other special categories are unchanged: HR still records them.
    assert db.session(HR, f"select person_set_special_category('{pid(other)}', 'disability', '{{\"adjustment\": \"desk\"}}', false, 'reasonable_adjustment');").returncode == 0
    # Nor can HR restore an earlier value of it; the person can.
    first = db.ok(me, f"""select min(event_id) from person_special_category_history
                          where person_id = '{pid(me)}' and category = 'gender_identity' and prefer_not_to_say;""")
    assert refused(db.session(HR, f'select person_detail_restore({first});'))
    assert db.session(me, f'select person_detail_restore({first});').returncode == 0
    assert row() == f'non-binary {TAG}|false|true'
    # An agent cannot set it even for the person it acts for (SEC-010).
    assert set_gender(db, me, me, 'x', **AGENT).returncode != 0


def test_pronouns_are_the_persons_and_colleagues_see_them_only_when_shown(db):
    me = 46
    see = lambda n, **kw: db.ok(n, f"select coalesce(string_agg(pronouns, ','), '<none>') from person_pronouns where person_id = '{pid(me)}';", **kw)
    assert db.ok(me, f"select person_set_pronouns('{pid(me)}', '{PRONOUNS}') is not null;") == 't'
    assert see(me) == PRONOUNS and see(HR) == PRONOUNS
    for n in (COLLEAGUE, MANAGER):                      # hidden by default
        assert see(n) == '<none>', n
    assert db.ok(me, f"select person_set_pronouns('{pid(me)}', '{PRONOUNS}', false, true) is not null;") == 't'
    for n in (COLLEAGUE, MANAGER):
        assert see(n) == PRONOUNS, n
        assert see(n, **AGENT) == '<none>', n           # never to an agent (SEC-010)
    # Changing the pronouns without saying who sees them keeps the person's earlier choice.
    assert db.ok(me, f"select person_set_pronouns('{pid(me)}', '{PRONOUNS} ');") != ''
    assert see(COLLEAGUE) == PRONOUNS
    assert see(me, **AGENT) == '<none>'
    # A colleague never reads legal sex, gender identity or the pronouns' history.
    for t in ('person_statutory', 'person_special_category', 'person_pronouns_history', 'person_statutory_history',
              'person_special_category_history'):
        assert db.ok(COLLEAGUE, f"select count(*) from {t} where person_id in ('{pid(me)}', '{pid(ME)}', '{pid(44)}');") == '0', t
    # Turned off again: gone for colleagues.
    assert db.ok(me, f"select person_set_pronouns('{pid(me)}', '{PRONOUNS}', false, false) is not null;") == 't'
    assert see(COLLEAGUE) == '<none>'
    # Declining: a row with no pronouns, which cannot be shown.
    assert db.ok(me, f"select person_set_pronouns('{pid(me)}', null, true, true) is not null;") == 't'
    assert db.ok(me, f"select coalesce(pronouns, '<null>') || '|' || prefer_not_to_say || '|' || shown_to_colleagues from person_pronouns where person_id = '{pid(me)}';") \
        == '<null>|true|false'
    for bad in (f"'{PRONOUNS}', true", "null, false", "'   ', false"):
        assert db.session(me, f"select person_set_pronouns('{pid(me)}', {bad});").returncode != 0, bad


def test_only_the_person_sets_their_pronouns(db):
    me = 47
    for by, kw in ((HR, {}), (MANAGER, {}), (COLLEAGUE, {}), (me, AGENT)):
        r = db.session(by, f"select person_set_pronouns('{pid(me)}', 'she/her');", **kw)
        assert r.returncode != 0, (by, kw)
    assert db.ok(me, f"select count(*) from person_pronouns where person_id = '{pid(me)}';") == '0'
    # core_app has no direct write on the table.
    r = db.session(me, f"insert into person_pronouns (person_id, pronouns) values ('{pid(me)}', 'she/her');")
    assert r.returncode != 0 and 'permission denied' in r.stderr
    # A load with no session (a migration from Workday) still brings them in, and that is recorded as a load.
    db.sql(f"insert into person_pronouns (person_id, pronouns) values ('{pid(me)}', 'she/her');")
    assert db.val(f"""select e.actor_service from person_pronouns p join event_log e on e.id = p.event_id
                      where p.person_id = '{pid(me)}';""") == 'load'


def test_every_change_is_an_event_that_holds_no_value(db):
    me = 48
    before = int(db.val(f"select count(*) from event_log where subject_id = '{pid(me)}' and event_type = 'person.detail.changed';"))
    db.ok(me, f"select person_set_pronouns('{pid(me)}', '{PRONOUNS}');")
    db.ok(me, f"select person_set_pronouns('{pid(me)}', '{PRONOUNS}');")            # the same again: no change, no event
    db.ok(me, f"select person_set_pronouns('{pid(me)}', '{PRONOUNS}', false, true);")
    assert set_gender(db, me, me, f'agender {TAG}').returncode == 0
    events = db.val(f"""select json_agg(json_build_object('payload', payload, 'actor', actor_person_id) order by id)
                        from event_log where subject_id = '{pid(me)}' and event_type = 'person.detail.changed';""")
    events = json.loads(events)[before:]
    assert [e['payload']['table'] for e in events] == ['person_pronouns', 'person_pronouns', 'person_special_category']
    assert [e['payload']['fields'] for e in events][:2] == [['person_id', 'prefer_not_to_say', 'pronouns', 'shown_to_colleagues'],
                                                            ['shown_to_colleagues']]
    assert all(e['actor'] == pid(me) for e in events)
    assert TAG not in json.dumps(events)                # payloads name fields, never values
    # Every version is kept, and the person lists their own history.
    hist = db.ok(me, f"""select string_agg(change || ':' || (data ->> 'shown_to_colleagues'), ',' order by recorded_during)
                         from person_detail_history('{pid(me)}') where table_name = 'person_pronouns';""")
    assert hist == 'insert:false,update:true'
    assert db.ok(COLLEAGUE, f"select count(*) from person_detail_history('{pid(me)}') where table_name = 'person_pronouns';") == '0'
    # History is append-only.
    r = db.sql(f"delete from person_pronouns_history where person_id = '{pid(me)}';", check=False)
    assert r.returncode != 0 and 'append-only' in r.stderr


def test_the_hr_loader_cannot_reach_legal_sex_gender_or_pronouns(db):
    # The guard lets a session with no person through as a load. The least-privilege HR loader (HR-028, 0047) is such
    # a session, so its column allowlist must never name these tables.
    for t in ('person_statutory', 'person_special_category', 'person_pronouns', 'person_pronouns_history'):
        assert db.val(f"select coalesce(array_length(hr_load_columns('{t}'), 1), 0);") == '0', t
