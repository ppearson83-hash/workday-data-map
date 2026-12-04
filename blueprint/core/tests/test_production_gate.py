"""SEC-014 (core 0061): a database cannot be marked production until every gate check passes, the restore drill proves a
backup restores with the same rows and audit chain, and the key scan finds a service-role key in what browsers and
agents are given.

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

    ok, detail = restore_drill.drill(db.name)
    assert ok, detail
    assert detail['tables_differing'] == 0 and detail['source_head'] and detail['restored_chain']['head'] == detail['source_head']
    assert gate.main(['--db', db.name]) == 0
    assert all(db.checks().values()), db.checks()
    db.sql("update environment_gate set tier = 'production';")
    assert db.val("select detail ->> 'to' from gate_evidence where kind = 'tier_change' order by id desc limit 1") == 'production'


def test_stale_or_failed_evidence_fails_the_gate(db):
    db.sql("insert into gate_evidence (kind, ok, detail, at) values ('backup', true, '{\"method\": \"pitr\"}', now() - interval '3 days');")
    before = db.checks()
    # A newer failed key scan wins over an older clean one.
    db.sql("""insert into gate_evidence (kind, ok, detail) values ('key_scan', false, '{"files": 3, "found_in": ["x"]}');""")
    assert db.checks()['secret_key'] is False and before['backup'] is True
    db.sql("insert into gate_evidence (kind, ok, detail) values ('key_scan', true, '{\"files\": 3}');")
    assert db.checks()['secret_key'] is True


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
    assert db.as_login(AUDITOR, 'select count(*) from core_gate_checks();').stdout.strip() == '9'
    r = db.as_login(AUDITOR, "update environment_gate set tier = 'development';")
    assert r.returncode


def test_the_drill_fails_when_the_backup_lost_an_event(db, tmp_path):
    # A dump of a copy with one event removed from the chain's end: the counts differ and the source head is missing.
    bad = f'{db.name}_bad'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {bad} template {db.name}')
    run('psql', '-X', '-q', '-d', bad, '-c', """set session_replication_role = replica;
      delete from audit_chain where seq = (select max(seq) from audit_chain);""")
    dump = str(tmp_path / 'bad.dump')
    run('pg_dump', '-Fc', '-f', dump, '-d', bad)
    ok, detail = restore_drill.drill(db.name, dump)
    assert not ok and detail['tables_differing'] >= 1
    assert any('audit_chain' in p or 'chain' in p for p in detail['problems']), detail['problems']
    assert db.val("select ok from gate_evidence where kind = 'restore_drill' order by id desc limit 1") == 'f'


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
    # The shipped front end and agent configs are clean today.
    assert gate.main(['--scan-only']) == 0
