"""SEC-011 slice 2 (migration 0068): subject access export and "My data".

* core_subject_stores() finds every store from the schema; core_subject_export_gaps() is empty on the core, and
  names a vector column without subject_person_id and a person reference discovery cannot reach.
* A value planted in each kind of store (projection, history, a table added later, a table that hangs off a store,
  an embedding, events as subject, actor and named in the payload, sod_audit, read_log, a process and its tasks) is in
  the export; every table a whole-database search finds the value in is a store of the export.
* my_data() is the signed-in person's own record only, never through an agent, and writes nothing. It is read with
  the person's own rights: a draft merit line and an open termination about them, which the row rules hide from
  them, are not in it, and they are in the officer's export.
  core_subject_export(person) is a privacy officer's, as a person, never an agent; it logs the four class reads and
  writes person.data_exported.
* A "names" entry never carries another person's id or a classed value under keys.
Seed as in test_person_erasure.py: person 5 is a privacy officer, 7 an HR partner, 18 manages team 18.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_subject_export.py -q
"""
import json, os, uuid
from datetime import date, timedelta
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, pid, emp, uid, next_month

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
PRIV, HRP, SUBJECT, OTHER, STAFF, LEFT = 5, 7, 46, 45, 47, 48
TOKEN = 'Qzvxexporttoken'
HIDDEN = 'Qzvxhiddentoken'
TAG = uuid.uuid4().hex[:8]


@pytest.fixture(scope='module')
def w():
    name = f'core_sec011x_{uuid.uuid4().hex[:10]}'
    login = f'sec011x_login_{TAG}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        w.sql("update person set auth_user_id = gen_random_uuid()")
        w.sql(f"""
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, r.role, 'all' from assignment a join employment e on e.id = a.employment_id
          cross join (values ('{pid(HRP)}'::uuid, 'hr_partner'), ('{pid(PRIV)}'::uuid, 'privacy_officer')) r (person, role)
          where e.person_id = r.person and upper_inf(a.recorded_during);
        """)
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def found(w, needle):
    """The tables, in any schema, with a row that holds the value as text."""
    r = w.sql(f"""do $$ declare t text; n bigint; hits text := ''; begin
      for t in select format('%I.%I', c.relnamespace::regnamespace, c.relname) from pg_class c
                where c.relkind in ('r', 'p') and c.relnamespace not in ('pg_catalog'::regnamespace, 'information_schema'::regnamespace)
                  and c.relnamespace::regnamespace::text not like 'pg_toast%'
                  and c.relname not in ('audit_chain', 'audit_salt')
               order by 1 loop
        execute format('select count(*) from %s x where x::text ilike %L', t, '%{needle}%') into n;
        if n > 0 then hits := hits || t || ' '; end if;
      end loop;
      raise notice 'HITS[%]', hits;
    end $$;""")
    return r.stderr.split('HITS[')[1].split(']')[0].split()


def build(w, person):
    return json.loads(w.val(f"select core_subject_export_build('{person}')"))


def store(doc, name, column=None):
    return [s for s in doc['stores'] if s['store'] == name and (column is None or s['column'] == column)]


def test_discovery_covers_the_core_and_reports_no_gap(w):
    assert w.val("select count(*) from core_subject_export_gaps()") == '0', w.val("select string_agg(problem, '; ') from core_subject_export_gaps()")
    stores = w.val("select string_agg(distinct tbl, ',') from core_subject_stores() where role = 'about'").split(',')
    # The stores the decision record names, the history tables and the ones that hang off another store.
    for t in ('person_contact', 'person_contact_history', 'person_history', 'person_bank_account', 'compensation', 'employment',
              'assignment', 'leave_request', 'read_log', 'read_query', 'agent_run', 'agent_tool_call', 'checklist_item',
              'autonomy_agent_usage', 'merit_line', 'sod_override'):
        assert t in stores, t
    # Every foreign key to person or employment in the core is a store or one of the fixed stores: none is skipped.
    assert w.val("""select count(*) from pg_constraint k join pg_class c on c.oid = k.conrelid join pg_class ref on ref.oid = k.confrelid
                      join pg_attribute a on a.attrelid = k.conrelid and a.attnum = k.conkey[1]
                     where k.contype = 'f' and ref.relname in ('person', 'employment') and ref.relnamespace = 'public'::regnamespace
                       and not (c.relname = any (core_subject_fixed_stores())) and c.relname <> 'employment'
                       and not exists (select 1 from core_subject_stores() s where s.tbl = c.relname and s.col = a.attname)""") == '0'


def test_a_value_planted_in_each_kind_of_store_is_exported(w):
    d = date.today() + timedelta(days=60)
    start = (d + timedelta(days=(7 - d.weekday()) if d.weekday() >= 5 else 0)).isoformat()   # a weekday
    # Through the real commands: a leave request (process, task, events, outbox) and an HR note (an event about them).
    w.ok(SUBJECT, f"select leave_submit('ANNUAL', '{start}', '{start}', 'appointment {TOKEN}', '{uuid.uuid4()}');")
    w.ok(HRP, f"select core_append_event('note.hr', 'person', '{pid(SUBJECT)}', current_date, '{{}}', null, null, 'note {TOKEN}');")
    # A real read of their pay by the HR partner (read_log, as subject).
    w.ok(HRP, f"select count(*) from compensation where employment_id = '{emp(SUBJECT)}';")
    w.sql(f"""
      update person set preferred_name = '{TOKEN} Subject' where id = '{pid(SUBJECT)}';          -- person, person_history
      insert into person_contact (person_id, personal_email, phone)
      values ('{pid(SUBJECT)}', '{TOKEN.lower()}@home.example', '+44 7700 900046')
      on conflict (person_id) do update set personal_email = excluded.personal_email;             -- and its history
      -- An event they made about someone else, and one about someone else whose payload carries their id.
      insert into event_log (event_type, subject_type, subject_id, payload, actor_person_id)
      values ('note.hr', 'person', '{pid(OTHER)}', '{{"marker": "actor-{TAG}"}}', '{pid(SUBJECT)}'),
             ('note.hr', 'person', '{pid(OTHER)}', '{{"marker": "named-{TAG}", "buddy": "{pid(SUBJECT)}"}}', '{pid(HRP)}');
      -- sod_audit: a row on their record, and one they made on someone else's.
      insert into sod_audit (table_name, op, new_row, actor_person_id)
      values ('sod_override', 'INSERT', '{{"person_id": "{pid(SUBJECT)}", "reason": "{TOKEN}"}}', '{pid(HRP)}'),
             ('sod_override', 'INSERT', '{{"person_id": "{pid(OTHER)}", "reason": "made-{TAG}"}}', '{pid(SUBJECT)}');
      insert into outbox (topic, subject_id, payload) values ('notify.test', '{pid(SUBJECT)}', '{{"text": "outbox {TOKEN}"}}');
      -- read_log: a read they made of someone else.
      insert into read_log (reader_person_id, subject_person_id, class, purpose) values ('{pid(SUBJECT)}', '{pid(OTHER)}', 'compensation', 'test');
      -- A table a later migration adds, a table hanging off it, and an embedding store (pgvector's type by name).
      create table later_note (id uuid primary key default gen_random_uuid(), person_id uuid not null references person,
                               written_by uuid references person, body text);
      create table later_note_line (id bigint generated always as identity primary key,
                                    note_id uuid not null references later_note, line text);
      create domain vector as real[];
      create table later_embedding (id bigint generated always as identity primary key, subject_person_id uuid not null,
                                    chunk text, embedding vector);
      with n as (insert into later_note (person_id, written_by, body)
                 values ('{pid(SUBJECT)}', '{pid(HRP)}', 'about {TOKEN}'), ('{pid(OTHER)}', '{pid(SUBJECT)}', 'written by them')
                 returning id, person_id)
      insert into later_note_line (note_id, line) select id, 'line {TOKEN}' from n where person_id = '{pid(SUBJECT)}';
      insert into later_embedding (subject_person_id, chunk, embedding) values ('{pid(SUBJECT)}', 'chunk {TOKEN}', '{{0.1,0.2}}');
    """)
    assert w.val("select count(*) from core_subject_export_gaps()") == '0'
    doc = build(w, pid(SUBJECT))
    text = json.dumps(doc)
    assert doc['person']['preferred_name'] == f'{TOKEN} Subject'
    for name in ('public.person_contact', 'public.person_contact_history', 'public.person_history', 'public.leave_request',
                 'public.later_note', 'public.later_note_line', 'public.later_embedding'):
        got = store(doc, name)
        assert got and TOKEN.lower() in json.dumps(got).lower(), name
    # The note they wrote about someone else is listed by key only, never its text.
    wrote = store(doc, 'public.later_note', 'written_by')
    assert wrote and wrote[0]['role'] == 'names' and len(wrote[0]['keys']) == 1 and 'written by them' not in text
    # Events: theirs in full; the other two by id and role, without the payload.
    assert any(TOKEN in json.dumps(e) for e in doc['events']['about'])
    roles = {e['role'] for e in doc['events']['other']}
    assert roles == {'actor', 'named_in_payload'}, doc['events']['other']
    assert f'actor-{TAG}' not in text and f'named-{TAG}' not in text
    assert any(TOKEN in json.dumps(a) for a in doc['sod_audit']['about'])
    assert len(doc['sod_audit']['made']) == 1 and f'made-{TAG}' not in text
    assert any(l['reader_person_id'] == pid(HRP) and l['class'] == 'compensation' for l in doc['read_log']['about'])
    assert len(doc['read_log']['made']) == 1 and pid(OTHER) not in json.dumps(doc['read_log']['made'])
    assert doc['processes']['instances']
    assert doc['processes']['tasks'] and TOKEN in json.dumps(doc['outbox'])
    # Every table a whole-database search finds the value in is a store of the export, with rows.
    covered = {c['store'].split('.')[-1] for c in doc['coverage'] if c['rows'] > 0}
    hits = {t.split('.')[-1] for t in found(w, TOKEN)}
    assert hits and hits <= covered, sorted(hits - covered)
    # Nobody else's export carries the value.
    assert TOKEN.lower() not in json.dumps(build(w, pid(STAFF))).lower()


def test_a_hire_that_names_the_person_is_one_of_their_processes(w):
    # A hire's input nests the request: the person is input -> request -> person.
    w.sql(f"""insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
              values ('{uid('position', 9012)}', 'POS-SEC011X', '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                      'open', daterange('2020-01-01', null)) on conflict do nothing""")
    w.sql(f"update employment set status = 'terminated', termination_date = current_date - interval '1 year' where id = '{emp(LEFT)}'")
    inst = w.event(HRP, 'hire', {'person': {'person_id': pid(LEFT)}, 'position_id': uid('position', 9012),
                                 'hire_date': next_month().isoformat(), 'worker_type': 'employee', 'reason': 'test',
                                 'pay': {'amount': 40000, 'currency': 'GBP', 'frequency': 'annual'}}, dry_run=False)['bp_instance_id']
    assert w.val(f"select input -> 'request' -> 'person' ->> 'person_id' from bp_instance where id = '{inst}'") == pid(LEFT)
    doc = build(w, pid(LEFT))
    assert inst in [i['id'] for i in doc['processes']['instances']]
    assert inst not in [i['id'] for i in build(w, pid(STAFF))['processes']['instances']]
    w.decide(18, w.task(inst, 'manager_approval'), 'denied')


def test_a_vector_column_without_a_subject_and_an_unreachable_reference_are_gaps(w):
    w.sql("""create domain vector as real[];""", check=False)
    w.sql("""create table bad_embedding (id bigint primary key, chunk text, embedding vector);
             create table bad_arrays (id bigint primary key, person_id uuid, embeddings vector[]);
             create table bad_reference (id bigint primary key, coach_person_id uuid);""")
    try:
        gaps = w.val("select string_agg(problem, E'\n' order by problem) from core_subject_export_gaps()")
        assert 'bad_embedding.embedding is a vector column and the table has no subject_person_id' in gaps
        assert 'bad_arrays.embeddings is a vector column' in gaps
        assert 'bad_reference.coach_person_id looks like a reference to a person' in gaps
        assert len(gaps.splitlines()) == 3, gaps
        # The export itself says so, so an officer is never handed a document that silently skips a store.
        assert len(build(w, pid(STAFF))['gaps']) == 3
    finally:
        w.sql("drop table bad_embedding, bad_arrays, bad_reference")
    assert w.val("select count(*) from core_subject_export_gaps()") == '0'


def test_my_data_is_only_ones_own_never_an_agents_and_writes_nothing(w):
    before = w.val("select (select count(*) from read_log) || '/' || (select count(*) from event_log)")
    mine = json.loads(w.ok(SUBJECT, "select my_data();"))
    assert mine['subject_person_id'] == pid(SUBJECT) and mine['person']['id'] == pid(SUBJECT)
    assert 'exported_by' not in mine
    # In a read-only transaction too: nothing has to be logged for one's own record.
    auth = w.val(f"select auth_user_id from person where id = '{pid(SUBJECT)}'")
    r = w.sql(f"""begin read only; set local role {w.login}; set local request.jwt.claims = '{{"sub": "{auth}"}}';
                  select my_data() ->> 'subject_person_id'; commit;""")
    assert r.stdout.strip().splitlines()[-1] == pid(SUBJECT)
    assert w.val("select (select count(*) from read_log) || '/' || (select count(*) from event_log)") == before
    # There is no argument to ask for someone else; core_subject_export refuses a person who is not a privacy officer.
    assert w.val("select pronargs from pg_proc where proname = 'my_data'") == '0'
    r = w.as_(SUBJECT, f"select core_subject_export('{pid(OTHER)}');")
    assert r.returncode and 'only a privacy officer' in r.stderr
    r = w.as_(HRP, f"select core_subject_export('{pid(SUBJECT)}');")
    assert r.returncode and 'only a privacy officer' in r.stderr
    # Nobody produces the full document of their own record, a privacy officer included: it would show them what
    # the row rules hide from its subject.
    for n in (SUBJECT, PRIV):
        r = w.as_(n, f"select core_subject_export('{pid(n)}');")
        assert r.returncode and 'your own data is my_data()' in r.stderr
    assert w.val("select (select count(*) from read_log) || '/' || (select count(*) from event_log)") == before
    # It reads with the person's rights. As the owner (or from a definer function) it shows nothing.
    r = w.sql(f"""begin; set local request.jwt.claims = '{{"sub": "{auth}"}}'; select my_data(); commit;""", check=False)
    assert r.returncode and 'under row security' in r.stderr
    # Never through an agent, not even the person's own.
    for q in ("select my_data();", f"select core_subject_export('{pid(SUBJECT)}');"):
        r = w.session(pid(SUBJECT), q, agent='hr-helper')
        assert r.returncode and 'agent' in r.stderr, r.stderr
    # No session, and the internal builder, are refused.
    r = w.sql(f"begin; set local role {w.login}; select my_data(); commit;", check=False)
    assert r.returncode and 'no signed-in person' in r.stderr
    r = w.as_(PRIV, f"select core_subject_export_build('{pid(SUBJECT)}');")
    assert r.returncode and 'permission denied' in r.stderr


def test_my_data_shows_what_the_person_can_see_and_nothing_the_row_rules_hide(w):
    """SUBJECT's own rows, leave, processes and events are in my_data(). A merit line still in draft (0063 hides a
    person's own draft line) and a termination about them that their manager started (core_bp_involved hides a
    process they are not part of) are not, with their tasks and events; the officer's export has both."""
    cycle = w.ok(18, f"select merit_cycle_open('{uid('sup', 18)}', '2031-04-01');")
    w.ok(18, f"select merit_line_set('{cycle}', '{emp(SUBJECT)}', 51234, 'draft {HIDDEN} rise');")
    d = date.today() + timedelta(days=45)
    last = (d + timedelta(days=(7 - d.weekday()) if d.weekday() >= 5 else 0)).isoformat()
    term = w.event(18, 'termination', {'employment_id': emp(SUBJECT), 'last_day': last, 'reason_code': 'resignation'},
                   dry_run=False)['bp_instance_id']
    try:
        assert w.val(f"select status from bp_instance where id = '{term}'") == 'in_progress'
        w.sql(f"update bp_instance set input = input || '{{\"marker\": \"{HIDDEN} leaving\"}}' where id = '{term}'")
        assert w.val(f"select event_id is null from merit_line where cycle_id = '{cycle}' and employment_id = '{emp(SUBJECT)}'") == 't'
        # An event the process recorded about their employment: the event log's own row rule would show it to them
        # (it is their employment), so my_data must leave it out because its process is hidden from them.
        w.sql(f"""insert into event_log (event_type, subject_type, subject_id, payload, actor_person_id, bp_instance_id)
                  values ('note.hr', 'employment', '{emp(SUBJECT)}', '{{"marker": "{HIDDEN} step"}}', '{pid(18)}', '{term}')""")
        hidden_events = w.val(f"select string_agg(id::text, ',') from event_log where bp_instance_id = '{term}'").split(',')
        hidden_tasks = w.val(f"select string_agg(id::text, ',') from bp_task where bp_instance_id = '{term}'").split(',')
        assert hidden_events != [''] and hidden_tasks != ['']
        # The subject cannot read either through the tables.
        assert w.ok(SUBJECT, f"select count(*) from merit_line where employment_id = '{emp(SUBJECT)}';") == '0'
        assert w.ok(SUBJECT, f"select count(*) from bp_instance where id = '{term}';") == '0'

        mine = json.loads(w.ok(SUBJECT, "select my_data();"))
        text = json.dumps(mine)
        assert mine['scope'] == 'self_service'
        assert HIDDEN not in text and '51234' not in text and term not in text and cycle not in text
        assert not store(mine, 'public.merit_line')
        assert term not in [i['id'] for i in mine['processes']['instances']]
        assert not {str(t['id']) for t in mine['processes']['tasks']} & set(hidden_tasks)
        assert not {str(e['id']) for e in mine['events']['about'] + mine['events']['other']} & set(hidden_events)
        # What they can see is there: their own details, their leave request with its process, task and events,
        # their own events, and who read their pay (by name, as on their page).
        assert mine['person']['preferred_name'] == f'{TOKEN} Subject'
        for name in ('public.person_contact', 'public.employment', 'public.assignment', 'public.compensation', 'public.leave_request'):
            assert store(mine, name), name
        assert TOKEN.lower() in json.dumps(store(mine, 'public.person_contact')).lower()
        assert TOKEN in json.dumps(store(mine, 'public.leave_request'))
        assert any(i['bp_type'] == 'leave_request' for i in mine['processes']['instances']), [i['bp_type'] for i in mine['processes']['instances']]
        assert mine['processes']['tasks'] and any(TOKEN in json.dumps(e) for e in mine['events']['about'])
        assert any(l['class'] == 'compensation' and l['reader'] for l in mine['read_log']['about'])
        assert len(mine['read_log']['made']) == 1 and pid(OTHER) not in json.dumps(mine['read_log']['made'])
        # Stores the person cannot read are named, never counted.
        held = {x['store'] for x in mine['withheld']}
        assert {'sod_audit', 'outbox', 'erasure_register'} <= held
        assert all(set(x) <= {'store', 'column', 'role'} for x in mine['withheld'])
        assert not {'sod_audit', 'outbox', 'erasures'} & set(mine)
        assert not {c['store'] for c in mine['coverage']} & {'sod_audit', 'outbox', 'erasure_register'}

        # The officer's export of the same person has both.
        full = json.dumps(build(w, pid(SUBJECT)))
        assert f'draft {HIDDEN} rise' in full and f'{HIDDEN} leaving' in full and f'{HIDDEN} step' in full and term in full
        # The manager who started it sees the process in their own my_data only where it names them, not as theirs.
        boss = json.loads(w.ok(18, "select my_data();"))
        assert term not in [i['id'] for i in boss['processes']['instances']]
    finally:
        assert w.as_(18, f"select merit_cycle_cancel('{cycle}');").returncode == 0        # the termination stays open: nothing below minds


def test_a_names_entry_never_carries_another_persons_id_or_a_classed_value(w):
    """person_special_category's key is (person, category): listed under keys it would give the HR partner who
    recorded it someone else's category. Likewise person_relationship (person, related person, type) and
    merit_line (cycle, employment)."""
    cycle = w.ok(18, f"select merit_cycle_open('{uid('sup', 18)}', '2031-04-01');")
    try:
        w.ok(18, f"select merit_line_set('{cycle}', '{emp(OTHER)}', 50123, null);")
        # Planted as the owner with the triggers off: only the stored rows matter here.
        w.sql(f"""
          set session_replication_role = replica;
          insert into person_special_category (person_id, category, value, purpose, declared_by)
          values ('{pid(OTHER)}', 'disability', '"yes"', 'reasonable_adjustment', '{pid(HRP)}');
          insert into person_relationship (person_id, related_person_id, rel_type)
          values ('{pid(OTHER)}', '{pid(HRP)}', 'emergency_contact');""")
        ids = set(w.val("select string_agg(id::text, ',') from (select id from person union all select id from employment) x").split(','))
        stores = json.loads(w.val("select jsonb_agg(to_jsonb(s)) from core_subject_stores() s where s.role = 'names'"))
        by = {(s['tbl'], s['col']): s for s in stores}
        assert by[('person_special_category', 'declared_by')]['ref_cols'] == []
        assert by[('person_relationship', 'related_person_id')]['ref_cols'] == []
        assert by[('merit_line', 'set_by')]['ref_cols'] == []
        assert by[('leave_request', 'approver_person_id')]['ref_cols'] == ['id']       # a lone surrogate id stays
        for s in stores:                                                               # no key column is a person or employment
            assert not [k for k in s['ref_cols'] if 'person' in k or 'employment' in k], s
        for n in (HRP, 18, SUBJECT, PRIV):
            doc = build(w, pid(n))
            names = [s for s in doc['stores'] if s['role'] == 'names']
            for s in names:
                keys = json.dumps(s['keys'])
                assert 'rows' not in s and not [i for i in ids if i in keys], (n, s['store'], s['column'])
                assert 'disability' not in keys and 'emergency_contact' not in keys, (n, s['store'])
        doc = build(w, pid(HRP))
        assert store(doc, 'public.person_special_category', 'declared_by')[0]['keys'] == [{'row': 1}]
        assert store(doc, 'public.person_relationship', 'related_person_id')[0]['keys'] == [{'row': 1}]
        lines = store(build(w, pid(18)), 'public.merit_line', 'set_by')[0]['keys']     # the cancelled cycle's line too
        assert lines == [{'row': n + 1} for n in range(len(lines))] and lines
        # my_data() does not read a store that only names the person where that read is a logged read of someone
        # else's record: the HR partner's own copy lists it as withheld and logs nothing.
        before = w.val("select count(*) from read_log")
        mine = json.loads(w.ok(HRP, "select my_data();"))
        assert {'store': 'public.person_special_category', 'column': 'declared_by', 'role': 'names'} in mine['withheld']
        assert not store(mine, 'public.person_special_category', 'declared_by')
        assert pid(OTHER) not in json.dumps([s for s in mine['stores'] if s['role'] == 'names'])
        assert w.val("select count(*) from read_log") == before
    finally:
        assert w.as_(18, f"select merit_cycle_cancel('{cycle}');").returncode == 0
        w.sql(f"""set session_replication_role = replica;
                  delete from person_relationship where person_id = '{pid(OTHER)}' and related_person_id = '{pid(HRP)}';
                  delete from person_special_category where person_id = '{pid(OTHER)}' and declared_by = '{pid(HRP)}';""")


def test_a_privacy_officer_exports_another_person_logged_and_never_through_an_agent(w):
    r = w.session(pid(PRIV), f"select core_subject_export('{pid(SUBJECT)}');", agent='privacy-helper')
    assert r.returncode and 'agent session cannot export' in r.stderr
    reads = int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(PRIV)}'"))
    doc = json.loads(w.ok(PRIV, f"select core_subject_export('{pid(SUBJECT)}');"))
    assert doc['subject_person_id'] == pid(SUBJECT) and doc['exported_by'] == pid(PRIV)
    assert TOKEN in json.dumps(doc)
    # One logged read per logged class, by the officer, of the subject.
    assert w.val(f"""select string_agg(class, ',' order by class) || ' ' || min(purpose) from read_log
                     where reader_person_id = '{pid(PRIV)}' and subject_person_id = '{pid(SUBJECT)}'""") \
        == 'bank,compensation,gov_id,special_category subject_access_export'
    assert int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(PRIV)}'")) == reads + 4
    # The event: who exported whose data, counts only.
    ev = json.loads(w.val(f"""select to_jsonb(e) from event_log e where e.id = {doc['event_id']}"""))
    assert ev['event_type'] == 'person.data_exported' and ev['subject_id'] == pid(SUBJECT) and ev['actor_person_id'] == pid(PRIV)
    assert set(ev['payload']) == {'stores', 'rows'} and ev['payload']['rows'] > 10 and TOKEN not in json.dumps(ev)
    # The subject sees those reads on their own page.
    assert int(w.ok(SUBJECT, f"select count(*) from me_read_log() where reader is not null and purpose = 'subject_access_export';")) == 4
    # A read-only transaction cannot log the read, so it shows nothing.
    auth = w.val(f"select auth_user_id from person where id = '{pid(PRIV)}'")
    r = w.sql(f"""begin read only; set local role {w.login}; set local request.jwt.claims = '{{"sub": "{auth}"}}';
                  select core_subject_export('{pid(OTHER)}'); commit;""", check=False)
    assert r.returncode and 'read-only transaction' in r.stderr
    # An unknown person.
    r = w.as_(PRIV, f"select core_subject_export('{uuid.uuid4()}');")
    assert r.returncode and 'no person' in r.stderr


def test_every_store_that_holds_rows_is_in_the_export_of_a_person_it_holds(w):
    stores = json.loads(w.val("select jsonb_agg(to_jsonb(s)) from core_subject_stores() s"))
    assert len(stores) > 60
    checked = 0
    for s in stores:
        t = f'"{s["sch"]}"."{s["tbl"]}"'
        if s['via_tbl']:
            vs, vt, vk = s['via_tbl'].split('.')
            v = w.val(f'select v."{s["via_col"]}" from {t} t join "{vs}"."{vt}" v on v."{vk}" = t."{s["col"]}" limit 1')
        else:
            v = w.val(f'select t."{s["col"]}" from {t} t where t."{s["col"]}" is not null limit 1')
        if not v:
            continue
        person = v if s['target'] == 'person' else w.val(f"select person_id from employment where id = '{v}'")
        doc = build(w, person)
        got = store(doc, f'{s["sch"]}.{s["tbl"]}', s['col'])
        assert got and got[0]['role'] == s['role'] and len(got[0]['rows' if s['role'] == 'about' else 'keys']) > 0, s
        checked += 1
    assert checked >= 20, checked      # the seed fills 12; the tests above fill the rest
