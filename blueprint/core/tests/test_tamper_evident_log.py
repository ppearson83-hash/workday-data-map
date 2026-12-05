"""SEC-007: the tamper-evident event log (core 0046), its verifier and its export.

* Every event_log and sod_audit row has one link in audit_chain, written at commit; the verifier walks it.
* Append-only for core_app, core_service, core_auditor and the owner, on the logs, the chain and the export marks.
* A changed row, a changed link, a deleted row and a whole rewritten chain (caught by an anchored head) are named.
* The export (gzipped JSONL + manifest) verifies offline, and an edited segment is named.
* Only core_audit_export records an export; core_app and core_service cannot write the bookkeeping table.
* An agent's event shows the agent and the person it acted for (v_event_audit).
The auditor's leak-suite case (reads everything it should, writes nothing, cannot be gained) is in test_access.py.
"""
import gzip
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
AUDIT = os.path.join(ROOT, 'security', 'audit')
sys.path.insert(0, AUDIT)
import verify_chain  # noqa: E402
import export_log  # noqa: E402

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TAG = uuid.uuid4().hex[:8]
APP, SVC, AUD, EXP = (f'{p}_{TAG}' for p in ('sec007_app', 'sec007_svc', 'sec007_aud', 'sec007_exp'))


def run(*cmd, check=True, stdin=None, env=None):
    r = subprocess.run(list(cmd), capture_output=True, text=True, input=stdin, env=env)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


class DB:
    def __init__(self, name):
        self.name = name

    def sql(self, q, check=True, role=None):
        pre = f'set role {role};\n' if role else ''
        return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-', check=check, stdin=pre + q)

    def val(self, q):
        return self.sql(q).stdout.strip()

    def as_person(self, person, q, agent=None):
        auth = self.val(f"select auth_user_id from person where id = '{person}'")
        claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
        return self.sql(f"begin; set local role {APP}; set local request.jwt.claims = '{claims}';\n{q}\ncommit;", check=False)

    def verify(self, *anchors, role=AUD):
        # The verifier connects as the auditor: PGOPTIONS sets the role at sign-in.
        env = {**os.environ, 'PGOPTIONS': f'-c role={role}'}
        return run(sys.executable, os.path.join(AUDIT, 'verify_chain.py'), '--db', self.name,
                   *sum((['--anchor', a] for a in anchors), []), check=False, env=env)

    def copy(self):
        name = f'{self.name}_{uuid.uuid4().hex[:6]}'
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name} template {self.name}')
        return DB(name)

    def drop(self):
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {self.name} with (force)', check=False)


@pytest.fixture(scope='module')
def base():
    db = DB(f'core_sec007_{TAG}')
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {db.name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', db.name)
        run(os.path.join(CORE, 'seed.sh'), '-d', db.name)
        db.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {APP} nologin; grant core_app to {APP};
          create role {SVC} nologin; grant core_service to {SVC};
          create role {AUD} nologin; grant core_auditor, core_audit_verifier to {AUD};
          create role {EXP} nologin; grant core_audit_export to {EXP};""")
        yield db
    finally:
        db.drop()
        for r in (APP, SVC, AUD, EXP):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


@pytest.fixture
def db(base):
    """A copy of the seeded database, for a test that changes or breaks it."""
    d = base.copy()
    try:
        yield d
    finally:
        d.drop()


def head(db):
    return db.val("select encode(row_hash, 'hex') from audit_chain order by seq desc limit 1")


def a_person(db):
    return db.val("select person_id from worker_current where status = 'active' order by person_id limit 1")


def test_every_row_is_linked_and_the_chain_verifies(base):
    rows = int(base.val('select (select count(*) from event_log) + (select count(*) from sod_audit)'))
    assert rows > 0 and base.val('select count(*) from audit_chain') == str(rows)
    assert base.val('select max(seq) from audit_chain') == str(rows)          # 1..n, no gaps
    r = base.verify()
    assert r.returncode == 0 and f'chain intact: {rows} links' in r.stdout, r.stdout + r.stderr


def test_a_link_is_written_at_commit_and_not_before(db):
    out = db.val("""begin;
      insert into event_log (event_type, subject_type, actor_service) values ('test.sec007', 'none', 'seed') returning id \\gset
      select count(*) from audit_chain where log = 'event_log' and row_id = :id;
      commit;
      select count(*) from audit_chain where log = 'event_log' and row_id = :id;""")
    assert out.split() == ['0', '1']
    # A rolled-back event leaves no link.
    db.sql("begin; insert into event_log (event_type, subject_type, actor_service) values ('test.sec007', 'none', 'seed'); rollback;")
    assert db.verify().returncode == 0


@pytest.mark.parametrize('role', ['app', 'service', 'auditor', 'owner'])
def test_the_logs_the_chain_and_the_marks_are_append_only_for_every_role(base, role):
    who = {'app': APP, 'service': SVC, 'auditor': AUD, 'owner': None}[role]
    for table, col in (('event_log', 'rationale'), ('sod_audit', 'op'), ('audit_chain', 'log'), ('audit_export_mark', 'rows_exported')):
        for q in (f'update {table} set {col} = {col}', f'delete from {table}', f'truncate {table} cascade'):
            r = base.sql(f'begin; {q}; rollback;', check=False, role=who)
            assert r.returncode != 0, (role, q)
            assert 'permission denied' in r.stderr or 'append-only' in r.stderr, (role, q, r.stderr)
    # The owner is refused by the triggers themselves, not by a missing grant.
    if role == 'owner':
        r = base.sql('begin; delete from audit_chain; rollback;', check=False)
        assert 'audit_chain is append-only' in r.stderr
    # Nobody but the owner adds a link by hand.
    if who:
        r = base.sql("insert into audit_chain (seq, log, row_id, prev_hash, row_hash) values (999999, 'event_log', 1, '\\x00', '\\x00');",
                     check=False, role=who)
        assert r.returncode != 0 and 'permission denied' in r.stderr, (role, r.stderr)


def test_an_edited_row_is_named_by_the_verifier(db):
    victim, seq = db.val("""select c.row_id || ' ' || c.seq from audit_chain c where c.log = 'event_log'
      order by c.seq offset 10 limit 1""").split()
    # Only the owner can do this, and only by switching the guard off first.
    db.sql(f"""alter table event_log disable trigger event_log_no_update_delete;
      update event_log set payload = coalesce(payload, '{{}}') || '{{"amount": 1000000}}' where id = {victim};
      alter table event_log enable trigger event_log_no_update_delete;""")
    r = db.verify()
    assert r.returncode == 1
    # Since core 0067 (SEC-011) a payload is covered by the link's salted digest, so the verifier names that.
    assert (f'first broken link: seq {seq} (event_log row {victim}): the row does not match its hash' in r.stdout
            or f"first broken link: seq {seq} (event_log row {victim}): the row's values do not match its personal digest"
            in r.stdout), r.stdout


def test_an_edited_link_a_deleted_row_and_a_missing_link_are_named(db):
    seq = db.val("select seq from audit_chain order by seq offset 20 limit 1")
    db.sql(f"""alter table audit_chain disable trigger audit_chain_append_only;
      update audit_chain set prev_hash = sha256('x') where seq = {seq};
      alter table audit_chain enable trigger audit_chain_append_only;""")
    r = db.verify()
    assert r.returncode == 1 and f'first broken link: seq {seq} ' in r.stdout and 'prev_hash' in r.stdout, r.stdout

    d2 = db.copy()
    try:
        # Put the link back, then delete a sod_audit row instead.
        db.sql("""alter table audit_chain disable trigger audit_chain_append_only;
          update audit_chain c set prev_hash = p.row_hash from audit_chain p where p.seq = c.seq - 1 and c.prev_hash <> p.row_hash;
          alter table audit_chain enable trigger audit_chain_append_only;""")
        assert db.verify().returncode == 0
        sod = db.val("select row_id || ' ' || seq from audit_chain where log = 'sod_audit' order by seq limit 1").split()
        db.sql(f"""alter table sod_audit disable trigger sod_audit_append_only;
          delete from sod_audit where id = {sod[0]};
          alter table sod_audit enable trigger sod_audit_append_only;""")
        r = db.verify()
        assert r.returncode == 1 and f'seq {sod[1]} (sod_audit row {sod[0]}): the row it links is missing' in r.stdout, r.stdout
        # A row written with the chain trigger off has no link.
        ev = d2.val("""alter table event_log disable trigger event_log_zz_chain;
          insert into event_log (event_type, subject_type, actor_service) values ('test.sec007', 'none', 'seed') returning id;""").split()[-1]
        d2.sql("alter table event_log enable trigger event_log_zz_chain;")
        d2.sql("""alter table audit_chain disable trigger audit_chain_append_only;
          update audit_chain c set prev_hash = p.row_hash from audit_chain p where p.seq = c.seq - 1 and c.prev_hash <> p.row_hash;
          alter table audit_chain enable trigger audit_chain_append_only;""")
        r = d2.verify()
        assert r.returncode == 1 and f'event_log row {ev}: the row has no link in the chain' in r.stdout, r.stdout
    finally:
        d2.drop()


def test_a_whole_rewrite_by_the_owner_is_caught_by_the_anchored_head(db):
    anchored = head(db)
    victim = db.val("select row_id from audit_chain where log = 'event_log' order by seq offset 5 limit 1")
    # The owner edits a row and rebuilds every link after it: the chain is consistent with itself again...
    db.sql(f"""alter table event_log disable trigger event_log_no_update_delete;
      update event_log set rationale = 'rewritten' where id = {victim};
      alter table event_log enable trigger event_log_no_update_delete;
      alter table audit_chain disable trigger audit_chain_append_only;
      delete from audit_chain;
      alter table audit_chain enable trigger audit_chain_append_only;
      alter table audit_salt disable trigger audit_salt_delete_only_erasing;
      delete from audit_salt;
      alter table audit_salt enable trigger audit_salt_delete_only_erasing;
      do $$ declare e event_log; s sod_audit; begin
        for e in select * from event_log order by id loop perform core_audit_chain_link_v2('event_log', e.id, core_audit_personal_event(e)); end loop;
        for s in select * from sod_audit order by id loop perform core_audit_chain_link_v2('sod_audit', s.id, core_audit_personal_sod(s)); end loop;
      end $$;""")
    assert db.verify().returncode == 0
    # ...but the head published before the rewrite is no longer in it.
    r = db.verify(anchored)
    assert r.returncode == 1 and f'the anchored head {anchored} is not in the chain' in r.stdout, r.stdout
    assert db.verify(head(db)).returncode == 0


def test_the_export_verifies_offline_and_an_edited_segment_is_named(base, tmp_path):
    out = tmp_path / 'full'
    m = export_log.export(base.name, str(out), full=True, segment_rows=200)
    assert m['through_seq'] == m['rows'] == int(base.val('select count(*) from audit_chain'))
    assert m['head_hash'] == head(base) and len(m['segments']) > 1
    assert verify_chain.main(['--export', str(out), '--anchor', head(base)]) == 0
    # The same chain gives the same bytes.
    again = export_log.export(base.name, str(tmp_path / 'again'), full=True, segment_rows=200)
    assert [s['sha256'] for s in again['segments']] == [s['sha256'] for s in m['segments']]

    # Edit one link's row text inside a segment, and fix the segment's sha256 in the manifest so only the chain can tell.
    seg = m['segments'][1]
    path = out / seg['file']
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        lines = f.read().splitlines()
    link = json.loads(lines[3])
    link['text'] = link['text'].replace('"id":', '"id": ', 1)
    lines[3] = json.dumps(link, separators=(',', ':'))
    with gzip.GzipFile(path, 'wb', mtime=0) as f:
        f.write(('\n'.join(lines) + '\n').encode('utf-8'))
    manifest = json.loads((out / 'manifest.json').read_text())
    manifest['segments'][1]['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    (out / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(verify_chain.Broken) as e:
        verify_chain.verify_export(str(out))
    assert f"seq {link['seq']} ({link['log']} row {link['row_id']}): the row does not match its hash" in str(e.value)
    # Without the manifest fix, the segment hash names the file.
    manifest['segments'][1]['sha256'] = '0' * 64
    (out / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(verify_chain.Broken) as e:
        verify_chain.verify_export(str(out))
    assert f"segment {seg['file']} does not match" in str(e.value)


def test_only_the_export_role_records_an_export(db, tmp_path):
    h, n = head(db), db.val('select max(seq) from audit_chain')
    call = f"select core_audit_export_mark({n}, '{h}', {n}, '{'a' * 64}');"
    for who in (APP, SVC, AUD):
        r = db.sql(call, check=False, role=who)
        assert r.returncode != 0 and 'permission denied' in r.stderr, (who, r.stderr)
        for q in (f"insert into audit_export_mark (through_seq, head_hash, rows_exported, manifest_sha256) values ({n}, '\\x00', 0, '{'a' * 64}')",
                  'update audit_export_mark set rows_exported = 0', 'delete from audit_export_mark'):
            r = db.sql(q + ';', check=False, role=who)
            assert r.returncode != 0 and 'permission denied' in r.stderr, (who, q, r.stderr)
    # The export role may, but only with the chain's own hash, and never backwards.
    r = db.sql(call.replace(h, 'ff' * 32), check=False, role=EXP)
    assert r.returncode != 0 and 'is not the chain' in r.stderr
    env = {**os.environ, 'PGOPTIONS': f'-c role={EXP}'}
    first = tmp_path / 'first'
    r = run(sys.executable, os.path.join(AUDIT, 'export_log.py'), '--db', db.name, '--out', str(first), '--mark', env=env)
    assert f'head {h}' in r.stdout
    assert db.val('select through_seq, rows_exported, exported_by from audit_export_mark') == f'{n}|{n}|postgres'
    # The next export starts after the mark and carries only new links.
    db.sql("insert into event_log (event_type, subject_type, actor_service) values ('test.sec007', 'none', 'seed');")
    second = tmp_path / 'second'
    run(sys.executable, os.path.join(AUDIT, 'export_log.py'), '--db', db.name, '--out', str(second), '--mark', env=env)
    m = json.loads((second / 'manifest.json').read_text())
    assert (m['from_seq'], m['rows'], m['start_prev_hash']) == (int(n) + 1, 1, h)
    assert verify_chain.main(['--export', str(second)]) == 0
    r = db.sql(call, check=False, role=EXP)
    assert r.returncode != 0 and 'already went past' in r.stderr


def test_an_agents_event_shows_the_agent_and_the_person_it_acted_for(db):
    me = a_person(db)
    emp = db.val(f"select id from employment where person_id = '{me}' limit 1")
    r = db.as_person(me, f"select core_append_event('note.added', 'employment', '{emp}', null, null, null, 'note', 'asked to note it');",
                     agent='sec007-agent')
    assert r.returncode == 0, r.stderr
    ev = r.stdout.strip().splitlines()[-1]
    row = db.val(f"""set role {AUD}; select actor_type, on_behalf_of, via_agent, reason_code, reason, chain_seq is not null
      from v_event_audit where event_id = {ev};""")
    assert row == f'agent|{me}|sec007-agent|note|asked to note it|t', row
    # The person's own event: actor_type person, on behalf of nobody.
    r = db.as_person(me, f"select core_append_event('note.added', 'employment', '{emp}');")
    ev2 = r.stdout.strip().splitlines()[-1]
    assert db.val(f"set role {AUD}; select actor_type || '|' || coalesce(on_behalf_of::text, '-') from v_event_audit where event_id = {ev2};") \
        == 'person|-'
    # core_app cannot read the audit view.
    assert 'permission denied' in db.as_person(me, 'select count(*) from v_event_audit;').stderr


def test_a_stale_snapshot_cannot_fork_the_chain(db):
    ins = "insert into event_log (event_type, subject_type, actor_service) values ('test.sec007', 'none', 'seed');"
    late = subprocess.Popen(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db.name, '-c',
                             f'begin isolation level repeatable read; select count(*) from audit_chain; select pg_sleep(1); {ins} commit;'],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(0.3)
    db.sql(ins)                                   # commits while the late session's snapshot is older
    out, err = late.communicate(timeout=60)
    assert late.returncode != 0 and 'audit chain: another transaction extended the chain' in err, (out, err)
    assert db.verify().returncode == 0


def test_every_new_function_is_pinned_owned_and_closed_to_the_app(base):
    rows = base.val("""select string_agg(format('%s|%s|%s|%s|%s', p.proname, p.proconfig::text,
        pg_get_userbyid(p.proowner) = pg_get_userbyid((select relowner from pg_class where oid = 'event_log'::regclass)),
        has_function_privilege('public', p.oid, 'execute') or has_function_privilege('core_app', p.oid, 'execute')
          or has_function_privilege('core_service', p.oid, 'execute'),
        has_function_privilege('core_auditor', p.oid, 'execute')), E'\\n' order by p.proname)
      from pg_proc p where p.proname like 'core_audit%'""").splitlines()
    assert len(rows) == 14, rows                  # 0046's seven, and 0067's (SEC-011) chain version 2
    for r in rows:
        name, config, owned, app, auditor = r.split('|')
        assert config == '{"search_path=public, pg_temp"}', r     # pinned, pg_temp last
        assert owned == 't' and app == 'f', r
        assert auditor == ('t' if name.startswith(('core_audit_text', 'core_audit_personal')) else 'f'), r


def test_a_replaced_text_function_cannot_hide_an_edit(db):
    """The owner edits a row and replaces core_audit_text_event to return the row's old text. The verifier builds the
    text from the raw columns with pg_catalog built-ins, so it still names the row, and new links written through the
    replaced function fail too."""
    d2 = db.copy()                                  # untouched, for the second half
    victim, seq = db.val("""select c.row_id || ' ' || c.seq from audit_chain c where c.log = 'event_log'
      order by c.seq offset 7 limit 1""").split()
    old_text = db.val(f'select core_audit_text_event(e) from event_log e where id = {victim}')
    lit = "'" + old_text.replace("'", "''") + "'"
    anchored = head(db)
    db.sql(f"""alter table event_log disable trigger event_log_no_update_delete;
      update event_log set rationale = 'rewritten' where id = {victim};
      alter table event_log enable trigger event_log_no_update_delete;
      alter function core_audit_text_event(event_log) rename to core_audit_text_event_real;
      create function core_audit_text_event(e event_log) returns text language sql stable as $f$
        select case when e.id = {victim} then {lit} else core_audit_text_event_real(e) end $f$;""")
    assert db.val(f'select core_audit_text_event(e) = {lit} from event_log e where id = {victim}') == 't'
    r = db.verify(anchored)
    assert r.returncode == 1, r.stdout
    assert (f'first broken link: seq {seq} (event_log row {victim}): the row does not match its hash' in r.stdout
            or f"first broken link: seq {seq} (event_log row {victim}): the row's values do not match its personal digest"
            in r.stdout), r.stdout
    # A function that changes every text makes every new link fail as soon as it is written.
    try:
        assert d2.verify().returncode == 0
        d2.sql("""create or replace function core_audit_text_event_v2(e event_log, d bytea) returns text language sql stable as $f$ select 'forged' $f$;
          insert into event_log (event_type, subject_type, actor_service) values ('test.sec007', 'none', 'seed');""")
        n = d2.val('select max(seq) from audit_chain')
        r = d2.verify()
        assert r.returncode == 1 and f'first broken link: seq {n} ' in r.stdout and 'does not match its hash' in r.stdout, r.stdout
    finally:
        d2.drop()


def test_the_verifier_reads_plain_tables_only(db):
    db.sql("""alter table event_log rename to event_log_real;
      create view event_log as select * from event_log_real;""")
    r = db.verify()
    assert r.returncode == 1 and 'event_log is not a plain table' in r.stdout, r.stdout


def test_odd_dates_keep_their_own_text(db):
    db.sql("""insert into event_log (event_type, subject_type, actor_service, effective_date)
      values ('test.sec007', 'none', 'seed', 'infinity'), ('test.sec007', 'none', 'seed', '0044-03-15 BC'),
             ('test.sec007', 'none', 'seed', '0044-03-15');""")
    texts = db.val("""select string_agg(core_audit_text_event(e)::jsonb ->> 'effective_date', ',' order by id)
      from event_log e where event_type = 'test.sec007'""")
    assert texts == 'infinity,0044-03-15 BC,0044-03-15 AD', texts
    assert db.verify().returncode == 0


def test_the_app_cannot_stall_the_chain(db):
    """The chain lock is a row only the owner can lock. The old advisory key, held by an app session, stalls nothing."""
    me = a_person(db)
    for q in ('select 1 from audit_chain_lock for update;', 'select count(*) from audit_chain_lock;'):
        r = db.as_person(me, q)
        assert r.returncode != 0 and 'permission denied' in r.stderr, (q, r.stderr)
    holder = subprocess.Popen(['psql', '-X', '-q', '-A', '-t', '-d', db.name, '-c',
                               f"set role {APP}; select pg_advisory_lock(hashtextextended('core_audit_chain', 0)); select pg_sleep(30);"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(0.5)
        r = run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db.name, '-c',
                "set lock_timeout = '3s'; insert into event_log (event_type, subject_type, actor_service) values ('test.sec007', 'none', 'seed');",
                check=False)
        assert r.returncode == 0, r.stderr
    finally:
        holder.kill()
        holder.communicate()
    assert db.verify().returncode == 0


def test_an_export_mark_must_add_up(db):
    n = int(db.val('select max(seq) from audit_chain'))
    h = head(db)
    for rows in (0, n - 1, n + 1, -1):
        r = db.sql(f"select core_audit_export_mark({n}, '{h}', {rows}, '{'a' * 64}');", check=False, role=EXP)
        assert r.returncode != 0 and 'cannot reach seq' in r.stderr, (rows, r.stderr)
    assert db.sql(f"select core_audit_export_mark({n}, '{h}', {n}, '{'a' * 64}');", check=False, role=EXP).returncode == 0
    # the same point again: 0 rows (incremental) or all of them (full) both add up
    for rows in (0, n):
        assert db.sql(f"select core_audit_export_mark({n}, '{h}', {rows}, '{'a' * 64}');", check=False, role=EXP).returncode == 0


def test_a_hashed_column_must_keep_its_builtin_type(db):
    """A type or domain the owner makes can bring its own cast to json, which resolves by type, not search_path, and
    so could map a forged value back to the old text. The verifier refuses any hashed column that is not its own
    built-in base type."""
    db.sql("""create domain sec007_dbu as text;
      alter table sod_audit alter column db_user type sec007_dbu;""")
    r = db.verify()
    assert r.returncode == 1 and 'sod_audit.db_user is public.sec007_dbu (not a built-in base type), not text' in r.stdout, r.stdout


def test_shape_problems_name_each_column():
    ok = [{'table': t, 'column': c, 'type': ty, 'builtin': True}
          for t, cols in verify_chain.HASHED.items() for c, ty in cols.items()]
    assert verify_chain.shape_problems(ok) == []
    # extra, unhashed columns are fine
    assert verify_chain.shape_problems(ok + [{'table': 'event_log', 'column': 'later', 'type': 'text', 'builtin': True}]) == []
    bad = [dict(c) for c in ok if (c['table'], c['column']) != ('event_log', 'txid')]
    for c in bad:
        if (c['table'], c['column']) == ('event_log', 'event_type'):
            c.update(type='evt', builtin=False)
        if (c['table'], c['column']) == ('audit_chain', 'row_hash'):
            c.update(type='text')
    assert verify_chain.shape_problems(bad) == [
        'event_log.event_type is evt (not a built-in base type), not text', 'event_log.txid is missing',
        'audit_chain.row_hash is text, not bytea']


def test_a_child_table_cannot_stand_in_for_a_forged_row(db):
    """The owner copies a row into a child table of event_log, forges the parent's row and lets the auditor see only
    the child's copy. The verifier reads with ONLY and refuses any child table."""
    victim, seq = db.val("""select c.row_id || ' ' || c.seq from audit_chain c where c.log = 'event_log'
      order by c.seq offset 4 limit 1""").split()
    db.sql(f"""create table sec007_shadow () inherits (event_log);
      grant select on sec007_shadow to core_auditor;
      alter table sec007_shadow disable trigger all;
      insert into sec007_shadow select * from only event_log where id = {victim};
      alter table event_log disable trigger event_log_no_update_delete;
      update only event_log set rationale = 'forged' where id = {victim};
      alter table event_log enable trigger event_log_no_update_delete;
      drop policy event_log_auditor_read on event_log;
      create policy event_log_auditor_read on event_log for select to core_auditor, core_audit_export
        using (tableoid <> 'event_log'::regclass or id <> {victim});""")
    r = db.verify()
    assert r.returncode == 1 and 'event_log is not a plain table' in r.stdout, r.stdout
    # Without the shape check, ONLY alone still finds the gap: the auditor cannot see the parent's row.
    rows = verify_chain.links_sql(0)
    assert 'from only "public".audit_chain' in rows and 'join only "public".event_log' in rows
