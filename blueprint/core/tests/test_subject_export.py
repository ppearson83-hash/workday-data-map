"""SEC-011 slice 2 (migration 0068): subject access export and "My data".

* core_subject_stores() finds every store from the schema; core_subject_export_gaps() is empty on the core, and
  names a vector column without subject_person_id and a person reference discovery cannot reach.
* A value planted in each kind of store (projection, history, a table added later, a table that hangs off a store,
  an embedding, events as subject, actor and named in the payload, sod_audit, read_log, a process and its tasks) is in
  the export; every table a whole-database search finds the value in is a store of the export.
* my_data() is the signed-in person's own record only, never through an agent, and writes nothing.
  core_subject_export(person) is a privacy officer's, as a person, never an agent; it logs the four class reads and
  writes person.data_exported.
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
    # On one's own id it is my_data.
    own = json.loads(w.ok(SUBJECT, f"select core_subject_export('{pid(SUBJECT)}');"))
    assert own['subject_person_id'] == pid(SUBJECT) and 'exported_by' not in own
    assert w.val("select (select count(*) from read_log) || '/' || (select count(*) from event_log)") == before
    # Never through an agent, not even the person's own.
    for q in ("select my_data();", f"select core_subject_export('{pid(SUBJECT)}');"):
        r = w.session(pid(SUBJECT), q, agent='hr-helper')
        assert r.returncode and 'agent' in r.stderr, r.stderr
    # No session, and the internal builder, are refused.
    r = w.sql(f"begin; set local role {w.login}; select my_data(); commit;", check=False)
    assert r.returncode and 'no signed-in person' in r.stderr
    r = w.as_(PRIV, f"select core_subject_export_build('{pid(SUBJECT)}');")
    assert r.returncode and 'permission denied' in r.stderr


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
