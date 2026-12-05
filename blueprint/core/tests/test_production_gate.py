"""SEC-014 (core 0061): a database cannot be marked production until every gate check passes, the restore drill proves a
kept backup restores with the rows and audit chain recorded with it, the server stamps and chains every piece of
evidence, and the key scan finds a secret key in what browsers and agents are given.

Same setup as test_core.py: a Postgres reached through PGHOST and friends, skipped when PGHOST is not set.
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import uuid

import pytest

from test_core import CORE, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
ROOT = os.path.normpath(os.path.join(CORE, '..', '..'))
GATE = os.path.join(ROOT, 'security', 'gate')
sys.path.insert(0, GATE)
import gate  # noqa: E402
import restore_drill  # noqa: E402

TAG = uuid.uuid4().hex[:8]
APP, AUDITOR = f'sec014_app_{TAG}', f'sec014_aud_{TAG}'
HRA = 10


def pid(n):
    return str(uuid.UUID(hashlib.md5(f'person:{n}'.encode()).hexdigest()))


class DB:
    def __init__(self, name):
        self.name = name

    def sql(self, q, check=True):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-F', '|', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-'],
                           input=q, capture_output=True, text=True)
        if check and r.returncode:
            raise AssertionError(f'psql failed:\n{r.stdout}\n{r.stderr}')
        return r

    def val(self, q):
        return self.sql(q).stdout.strip()

    def as_login(self, login, q, role=None, claims=None):
        return self.sql(f"""begin; set local session authorization {login};
          {f'set local role {role};' if role else ''}
          {f"set local request.jwt.claims = '{json.dumps(claims)}';" if claims else ''}
          {q}
          commit;""", check=False)

    def checks(self):
        return {r.split('|')[0]: r.split('|')[1] == 't' for r in self.val('select check_name, pass from core_gate_checks()').splitlines()}


@pytest.fixture(scope='module')
def db():
    d = DB(f'core_sec014_{TAG}')
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {d.name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', d.name)
        run(os.path.join(CORE, 'seed.sh'), '-d', d.name)
        d.sql(f"""update person set auth_user_id = gen_random_uuid() where auth_user_id is null;
          create role {APP} login; grant core_app to {APP};
          create role {AUDITOR} login; grant core_auditor to {AUDITOR};""")
        yield d
    finally:
        for x in (d.name, f'{d.name}_bad'):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {x} with (force)', check=False)
        for r in (APP, AUDITOR):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {r}', check=False)


BACKUPS = None


@pytest.fixture(autouse=True, scope='module')
def backups(tmp_path_factory):
    global BACKUPS
    BACKUPS = tmp_path_factory.mktemp('backups')


ATTEST = """update environment_gate set name = 'acme-prod', owner_name = 'A. Owner', owner_role = 'Head of IT',
  data_region = 'eu-west-2', dpa_signed_on = current_date - 10, admin_mfa_reviewed_on = current_date - 5,
  lower_envs_synthetic_on = current_date - 5;"""


def test_production_is_refused_until_every_check_passes(db):
    assert db.val('select tier from environment_gate') == 'development'
    r = db.sql("update environment_gate set tier = 'production';", check=False)
    assert r.returncode and 'cannot be marked production' in r.stderr and 'owner' in r.stderr
    db.sql(ATTEST)
    # Attestations alone are not enough: no backup, drill or key scan yet.
    r = db.sql("update environment_gate set tier = 'production';", check=False)
    assert r.returncode and 'backup' in r.stderr and 'restore_drill' in r.stderr and 'secret_key' in r.stderr
    # A stale attestation fails too, in the same statement that sets production.
    r = db.sql("update environment_gate set tier = 'production', admin_mfa_reviewed_on = current_date - 120;", check=False)
    assert r.returncode and 'admin_mfa' in r.stderr

    ok, detail = restore_drill.drill(db.name, out=str(BACKUPS))
    assert ok, detail
    assert detail['tables_differing'] == 0 and detail['counts_compared'] and detail['restored_chain']['links'] > 0
    backup = json.loads(db.val(f"select detail from gate_evidence where id = {detail['backup_id']}"))
    assert os.path.isfile(backup['artifact']) and backup['sha256'] == restore_drill.sha256(backup['artifact'])
    assert backup['chain_head'] == detail['restored_chain']['head']
    assert gate.main(['--db', db.name, '--scan', 'worker', 'mcp']) == 0
    assert all(db.checks().values()), db.checks()
    db.sql("update environment_gate set tier = 'production';")
    assert db.val("select detail ->> 'to' from gate_evidence where kind = 'tier_change' order by id desc limit 1") == 'production'


def test_stale_or_failed_evidence_fails_the_gate(db):
    db.sql("insert into gate_evidence (kind, ok, detail, at) values ('backup', true, '{\"method\": \"pitr\", \"artifact\": \"b-1\"}', now() - interval '3 days');")
    before = db.checks()
    # A newer failed key scan wins over an older clean one.
    db.sql("""insert into gate_evidence (kind, ok, detail) values ('key_scan', false, '{"files": 3, "found_in": ["x"]}');""")
    assert db.checks()['secret_key'] is False and before['backup'] is True
    db.sql("insert into gate_evidence (kind, ok, detail) values ('key_scan', true, '{\"files\": 3}');")
    assert db.checks()['secret_key'] is True
    # While production, stale evidence does not block an update, but breaking a passing attestation does.
    assert db.val('select tier from environment_gate') == 'production'
    db.sql("update environment_gate set admin_mfa_reviewed_on = current_date;")
    r = db.sql("update environment_gate set dpa_signed_on = null;", check=False)
    assert r.returncode and 'break a gate check' in r.stderr and 'dpa' in r.stderr


def test_the_server_stamps_evidence_and_chains_it(db):
    # A future date, a forged recorder, a hand-written tier change and a backup that names nothing are refused or
    # overwritten; a later failed scan is the one that counts, whatever date it claims.
    r = db.sql("insert into gate_evidence (kind, ok, detail, at) values ('backup', true, '{\"method\": \"pitr\", \"artifact\": \"b\"}', now() + interval '10 years');", check=False)
    assert r.returncode and 'future' in r.stderr
    r = db.sql("insert into gate_evidence (kind, ok, detail) values ('backup', true, '{\"method\": \"pitr\"}');", check=False)
    assert r.returncode and 'names what was kept' in r.stderr
    r = db.sql("insert into gate_evidence (kind, ok, detail) values ('backup', true, '{\"method\": \"dump\", \"artifact\": \"/x.dump\"}');", check=False)
    assert r.returncode and 'sha256' in r.stderr
    # A dump that says nothing about what it held (a schema-only dump, say) cannot be recorded as a backup.
    r = db.sql("insert into gate_evidence (kind, ok, detail) values ('backup', true, '{\"method\": \"dump\", \"artifact\": \"/x.dump\", \"sha256\": \"" + 'a' * 64 + "\"}');", check=False)
    assert r.returncode and 'row counts and audit chain head' in r.stderr
    # Only the gate writes gate.evidence events: a loader (or anyone) adding one is refused, so evidence_intact cannot
    # be broken for good from outside.
    r = db.sql("insert into event_log (event_type, subject_type, payload, actor_service) values ('gate.evidence', 'environment', '{}', 'owner');", check=False)
    assert r.returncode and 'production gate only' in r.stderr
    r = db.sql("insert into gate_evidence (kind, ok, detail) values ('tier_change', true, '{\"to\": \"production\"}');", check=False)
    assert r.returncode and 'recorded by the gate itself' in r.stderr
    r = db.sql("insert into gate_evidence (kind, ok, detail) values ('restore_drill', true, '{\"backup_id\": 999999}');", check=False)
    assert r.returncode and 'names the recorded backup' in r.stderr
    db.sql("insert into gate_evidence (kind, ok, detail, at, recorded_by) values ('key_scan', true, '{\"files\": 1}', now() + interval '10 years', 'someone_else');")
    row = db.val("select at <= now() + interval '1 second', recorded_by = session_user from gate_evidence order by id desc limit 1")
    assert row == 't|t', row
    db.sql("""insert into gate_evidence (kind, ok, detail) values ('key_scan', false, '{"found_in": ["app.js"]}');""")
    assert db.checks()['secret_key'] is False
    db.sql("insert into gate_evidence (kind, ok, detail) values ('key_scan', true, '{\"files\": 3}');")
    # Every row is in the audit chain; a row changed behind the triggers' back no longer matches its event.
    assert db.val("select count(*) from gate_evidence g join event_log e on e.id = g.event_id and e.event_type = 'gate.evidence'") \
        == db.val('select count(*) from gate_evidence')
    assert db.checks()['evidence_intact'] is True
    assert db.val("select count(*) from gate_writing") == '0'
    db.sql("""begin; set local session_replication_role = replica;
      update gate_evidence set ok = true where id = (select max(id) from gate_evidence where kind = 'key_scan' and not ok); commit;""")
    assert db.checks()['evidence_intact'] is False
    db.sql("""begin; set local session_replication_role = replica;
      update gate_evidence set ok = false where id = (select max(id) from gate_evidence where kind = 'key_scan' and detail ? 'found_in'
        and detail -> 'found_in' @> '["app.js"]'); commit;""")
    assert db.checks()['evidence_intact'] is True


def test_evidence_is_append_only_and_the_gate_is_owner_only(db):
    for q in ('update gate_evidence set ok = true;', 'delete from gate_evidence;', 'truncate gate_evidence;',
              'delete from environment_gate;'):
        r = db.sql(q, check=False)
        assert r.returncode and 'append-only' in r.stderr, (q, r.stderr)
    auth = db.val(f"select auth_user_id from person where id = '{pid(HRA)}'")
    for q in ('select count(*) from environment_gate;', 'select count(*) from gate_evidence;', 'select * from core_gate_checks();',
              "update environment_gate set tier = 'development';",
              "insert into gate_evidence (kind, ok) values ('backup', true);"):
        r = db.as_login(APP, q, role='core_app', claims={'sub': auth})
        assert r.returncode and 'permission denied' in r.stderr, (q, r.stderr)
    # The auditor reads both and runs the checks, and writes nothing.
    assert db.as_login(AUDITOR, 'select count(*) from environment_gate;').stdout.strip() == '1'
    assert int(db.as_login(AUDITOR, 'select count(*) from gate_evidence;').stdout.strip()) > 0
    assert db.as_login(AUDITOR, 'select count(*) from core_gate_checks();').stdout.strip() == '10'
    r = db.as_login(AUDITOR, "update environment_gate set tier = 'development';")
    assert r.returncode


def test_the_drill_fails_when_the_backup_lost_an_event(db, tmp_path):
    # The file kept under a recorded backup's sha256 is a dump of a copy with the chain's last event removed: the
    # counts and the chain head recorded with the backup no longer match what it restores.
    good = json.loads(db.val("select detail from gate_evidence where kind = 'backup' and detail ? 'counts' order by id desc limit 1"))
    bad = f'{db.name}_bad'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {bad} template {db.name}')
    run('psql', '-X', '-q', '-d', bad, '-c', """set session_replication_role = replica;
      delete from audit_chain where seq = (select max(seq) from audit_chain);""")
    dump = str(tmp_path / 'bad.dump')
    run('pg_dump', '-Fc', '-f', dump, '-d', bad)
    forged = {**good, 'artifact': dump, 'sha256': restore_drill.sha256(dump)}
    db.sql(f"insert into gate_evidence (kind, ok, detail, at) values ('backup', true, '{json.dumps(forged)}', now() - interval '1 hour');")
    ok, detail = restore_drill.drill(db.name, dump=dump)
    assert not ok and detail['tables_differing'] >= 1
    assert any('chain' in p for p in detail['problems']), detail['problems']
    assert db.val("select ok from gate_evidence where kind = 'restore_drill' order by id desc limit 1") == 'f'
    # A dump nobody recorded as a backup is not drilled at all.
    (tmp_path / 'stray.dump').write_bytes(b'not a recorded backup')
    ok, detail = restore_drill.drill(db.name, dump=str(tmp_path / 'stray.dump'))
    assert not ok and 'not a recorded backup' in detail['problems'][0]


def test_a_failure_never_prints_the_password(db, tmp_path, capsys):
    # pg_dump fails (a version mismatch, say) on a URI that carries a password: the error names neither.
    shim = tmp_path / 'bin'
    shim.mkdir()
    (shim / 'pg_dump').write_text('#!/bin/sh\necho "pg_dump: error: connection to postgresql://u:s3cr3t-pw@h/db failed" >&2\nexit 1\n')
    (shim / 'pg_dump').chmod(0o755)
    env = {**os.environ, 'PATH': f"{shim}:{os.environ['PATH']}"}
    uri = f"postgresql://{os.environ.get('PGUSER', 'postgres')}:{os.environ.get('PGPASSWORD', '')}@{os.environ['PGHOST']}/{db.name}"
    r = subprocess.run([sys.executable, os.path.join(GATE, 'restore_drill.py'), '--db', uri, '--out', str(tmp_path / 'b')],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 2 and 'pg_dump failed' in r.stderr, r.stderr
    assert 's3cr3t-pw' not in r.stdout + r.stderr and uri not in r.stdout + r.stderr


def test_the_key_scan_finds_a_secret_key_and_never_prints_it(tmp_path, capsys):
    def jwt(role):
        enc = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip('=')
        return f"{enc({'alg': 'HS256', 'typ': 'JWT'})}.{enc({'role': role, 'iss': 'supabase'})}.c2lnbmF0dXJlc2lnbmF0dXJl"
    (tmp_path / 'anon.js').write_text(f'const key = "{jwt("anon")}";')
    assert gate.main(['--scan-only', str(tmp_path)]) == 0
    (tmp_path / 'site').mkdir()
    (tmp_path / 'site' / 'config.json').write_text(json.dumps({'key': jwt('service_role')}))
    assert gate.main(['--scan-only', str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert 'config.json' in out and 'eyJ' not in out
    (tmp_path / 'site' / 'config.json').write_text('SUPABASE_KEY=sb_secret_' + 'a' * 32)
    assert gate.main(['--scan-only', str(tmp_path)]) == 1
    (tmp_path / 'site' / 'config.json').write_text('{}')
    # Every text file is read, whatever its name: Wrangler's .dev.vars, source maps, .tsx, .py.
    for name, text in (('.dev.vars', f'SUPABASE_KEY={jwt("service_role")}'), ('app.js.map', json.dumps({'s': [jwt('service_role')]})),
                       ('App.tsx', 'const db = "postgresql://postgres:Pr0d-pa55@db.abcd.supabase.co:5432/postgres";'),
                       ('cfg.py', 'SUPABASE_JWT_SECRET = "' + 'k' * 40 + '"')):
        (tmp_path / 'site' / name).write_text(text)
        assert gate.main(['--scan-only', str(tmp_path / 'site')]) == 1, name
        (tmp_path / 'site' / name).unlink()
    assert gate.main(['--scan-only', str(tmp_path / 'site')]) == 0
    # Nothing to read, or a path that is not there, fails.
    (tmp_path / 'empty').mkdir()
    assert gate.main(['--scan-only', str(tmp_path / 'empty')]) == 1
    assert gate.main(['--scan-only', str(tmp_path / 'not-built')]) == 1
    assert 'Pr0d-pa55' not in capsys.readouterr().out
    # The Worker and the agent tool layers are clean today.
    assert gate.main(['--scan-only', 'worker', 'mcp', 'ask', 'apps']) == 0


def test_read_log_check_sees_through_disguised_policies(db):
    def check(ddl):
        r = db.sql(f"begin; {ddl}; select pass from core_gate_checks() where check_name = 'read_log'; rollback;", check=False)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip().splitlines()[-1] == 't'
    assert check('select 1')
    # A first WHEN that lets every row through before the logger is reached.
    assert not check("""create policy x on person_bank_account for select to core_app using (case when true then true
      when person_id is not null then core_log.core_note_read(person_id, 'bank') else false end)""")
    # A policy for a role core_app inherits.
    assert not check("""create role sec014_inherited_%s; grant sec014_inherited_%s to core_app;
      create policy x on person_bank_account for select to sec014_inherited_%s using (true)""" % (TAG, TAG, TAG))
    # A policy for a role that is itself core_app (as Supabase's authenticated is).
    assert not check("""create role sec014_member_%s; grant core_app to sec014_member_%s;
      create policy x on person_bank_account for select to sec014_member_%s using (true)""" % (TAG, TAG, TAG))
    # FOR ALL and TO PUBLIC.
    assert not check("create policy x on person_bank_account for all to core_app using (true)")
    assert not check("create policy x on person_bank_account for select to public using (core_log.core_note_read(person_id, 'bank') or true)")
    # A restrictive policy only narrows what is read: not flagged.
    assert check("create policy x on person_bank_account as restrictive for select to core_app using (person_id is not null)")
    assert not check("alter table compensation disable row level security")
