"""SEC-015 exit guarantee: the one-command export lists every table with counts and checksums, restores on plain
Postgres with the same rows and audit chain head, fails when the export was altered, and holds nothing of an erased
person. The leak suite on the restored copy runs in security/exit/drill.sh (the exit-drill workflow): it takes five
minutes, so it is not repeated here.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest security/tests/test_exit_export.py -q
"""
import json, os, shutil, subprocess, sys, uuid
from datetime import date, timedelta
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'blueprint' / 'core' / 'tests'))
sys.path.insert(0, str(ROOT / 'security' / 'exit'))
from test_server_set_audit import CORE, run            # noqa: E402
from test_hire_and_change_job import Hr, pid, emp      # noqa: E402
import export as ex                                    # noqa: E402
import restore_check as rc                             # noqa: E402

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
PRIV, HRP, LEAVER = 5, 7, 46
TOKEN = 'Qzvxexittoken'
TAG = uuid.uuid4().hex[:8]


@pytest.fixture(scope='module')
def w():
    name = f'core_sec015_{uuid.uuid4().hex[:10]}'
    login = f'sec015_login_{TAG}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        w.sql("update person set auth_user_id = gen_random_uuid()")
        w.sql(f"""
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, r.role, 'all' from assignment a join employment e on e.id = a.employment_id
          cross join (values ('{pid(HRP)}'::uuid, 'hr_partner'), ('{pid(PRIV)}'::uuid, 'privacy_officer')) r (person, role)
          where e.person_id = r.person and upper_inf(a.recorded_during);""")
        # A leaver past the retention period, with a planted value in their name, contact details, an event's
        # rationale and a leave request, written through the real commands where there is one.
        d = date.today() + timedelta(days=60)
        start = (d + timedelta(days=(7 - d.weekday()) if d.weekday() >= 5 else 0)).isoformat()   # a weekday
        req = json.loads(w.ok(LEAVER, f"select leave_submit('ANNUAL', '{start}', '{start}', 'appointment {TOKEN}', "
                                      f"'{uuid.uuid4()}');"))['leave_request_id']
        w.ok(LEAVER, f"select leave_cancel('{req}', 'cancel {TOKEN}', false);")
        w.ok(HRP, f"select core_append_event('note.hr', 'person', '{pid(LEAVER)}', current_date, '{{}}', null, null, 'note {TOKEN}');")
        w.sql(f"""
          update employment set hire_date = current_date - interval '12 years', original_hire_date = current_date - interval '12 years'
           where id = '{emp(LEAVER)}';
          update employment set status = 'terminated', termination_date = current_date - interval '7 years'
           where id = '{emp(LEAVER)}';
          update person set preferred_name = '{TOKEN} Leaver', legal_name = '{{"given": "{TOKEN}", "family": "Leaver"}}'
           where id = '{pid(LEAVER)}';
          insert into person_contact (person_id, personal_email, phone) values ('{pid(LEAVER)}', '{TOKEN.lower()}@home.example', '')
          on conflict (person_id) do update set personal_email = excluded.personal_email, phone = excluded.phone;""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


@pytest.fixture(scope='module')
def before(w, tmp_path_factory):
    """An export taken while the leaver's data is still there."""
    return ex.export(w.name, str(tmp_path_factory.mktemp('exit_before')))


def holds(folder, needle):
    """The files of an export that hold the value: the dump as bytes, every Parquet file as its text."""
    import pyarrow.parquet as pq
    n = needle.lower()
    hits = []
    for path in sorted(Path(folder).rglob('*')):
        if path.suffix == '.parquet':
            t = pq.read_table(path)
            if any(n in str(v).lower() for col in t.columns for v in col.to_pylist() if v is not None):
                hits.append(path.name)
        elif path.is_file() and n.encode() in path.read_bytes().lower():
            hits.append(path.name)
    return hits


def quiet_check(folder, **kw):
    ok, report = rc.check(str(folder), 'postgres', **kw)
    return ok, {r['check']: r for r in report}


def test_the_manifest_lists_every_table_with_counts_and_checksums(w, before):
    folder, m = before
    in_db = set(w.val("""select string_agg(n.nspname || '.' || c.relname, ',') from pg_class c
                         join pg_namespace n on n.oid = c.relnamespace
                         where c.relkind in ('r', 'p') and not c.relispartition
                           and n.nspname !~ '^pg_' and n.nspname <> 'information_schema'""").split(','))
    listed = {f"{t['schema']}.{t['table']}" for t in m['tables']}
    assert listed == in_db and m['table_count'] == len(in_db) > 100
    assert {'public', 'core_log'} <= set(m['schemas'])
    for t in m['tables']:
        assert len(t['content_sha256']) == 64 and len(t['file_sha256']) == 64 and (Path(folder) / t['file']).is_file(), t['table']
        assert t['rows'] == int(w.val(f'select count(*) from "{t["schema"]}"."{t["table"]}"')), t['table']
    # Each group the backlog row names is there: the event log, audit logs, policy tables and projections.
    by = {t['table']: t['group'] for t in m['tables']}
    assert by['event_log'] == 'event_log' and by['sod_audit'] == 'audit' and by['read_log'] == 'audit' and by['audit_chain'] == 'audit'
    assert by['autonomy_command'] == 'policy' and by['role_class_grant'] == 'policy' and by['person'] == 'projection'
    assert set(m['groups']) == {'audit', 'event_log', 'policy', 'projection'}
    assert m['audit_chain']['seq'] == int(w.val('select max(seq) from audit_chain'))
    assert m['dump']['sha256'] == ex.sha256_file(os.path.join(folder, 'dump.sql'))
    # The roles file creates group roles only: no login and no password.
    roles = (Path(folder) / 'roles.sql').read_text()
    assert 'create role "core_app" nologin' in roles and 'password' not in roles.lower().replace('no password', '')
    assert w.login not in m['roles']['names'] or f'create role "{w.login}" nologin' in roles


def test_the_export_is_readable_by_its_owner_only(w, tmp_path):
    """The export holds the whole database, so no file or folder of it is open to the group or to others, even
    under a permissive umask, and the caller's umask is put back."""
    import stat
    old = os.umask(0o022)
    try:
        folder, _ = ex.export(w.name, str(tmp_path / 'made' / 'here'))
        assert os.umask(0o022) == 0o022
    finally:
        os.umask(old)
    paths = [Path(folder)] + sorted(Path(folder).rglob('*'))
    names = {p.name for p in paths}
    assert {'dump.sql', 'roles.sql', 'manifest.json', 'parquet', 'public.bank_change_request.parquet', 'public.audit_salt.parquet'} <= names
    for p in paths:
        mode = stat.S_IMODE(p.stat().st_mode)
        assert mode == (0o700 if p.is_dir() else 0o600), (p.name, oct(mode))
    assert not [p.name for p in paths if p.name.endswith('.tmp')]


def test_parquet_holds_the_rows_as_text_with_null_apart_from_empty(w, before):
    import pyarrow.parquet as pq
    folder, m = before
    t = pq.read_table(os.path.join(folder, 'parquet', 'public.person_contact.parquet')).to_pylist()
    row = [r for r in t if r['person_id'] == pid(LEAVER)][0]
    assert row['personal_email'] == f'{TOKEN.lower()}@home.example' and row['phone'] == '' and row['home_address'] is None
    people = pq.read_table(os.path.join(folder, 'parquet', 'public.person.parquet'))
    assert people.num_rows == int(w.val('select count(*) from person'))
    assert all(str(f.type) in ('string', 'large_string') for f in people.schema)


def test_the_export_restores_on_plain_postgres_with_the_same_rows_and_chain_head(w, before):
    folder, m = before
    ok, r = quiet_check(folder)
    assert ok, r
    assert list(r) == ['target is plain PostgreSQL', 'files match the manifest', 'restores with stock extensions only',
                       'every table, row count and content checksum', 'audit chain verifies and ends at the recorded head',
                       'smoke tests']
    assert 'btree_gist' in r['restores with stock extensions only']['note']
    assert f"head at seq {m['audit_chain']['seq']}" in r['audit chain verifies and ends at the recorded head']['note']
    # Nothing is left behind on the server.
    assert w.val("select count(*) from pg_database where datname like 'exit_check_%'") == '0'


def test_an_extension_the_platform_adds_is_not_created(w, before, tmp_path):
    folder, m = before
    copy = tmp_path / 'e'
    shutil.copytree(folder, copy)
    m2 = {**m, 'extensions': m['extensions'] + [{'name': 'pg_graphql', 'version': '1.5', 'schema': 'graphql'}]}
    (copy / 'manifest.json').write_text(json.dumps(m2))
    ok, r = quiet_check(copy)
    assert ok and 'not created (not stock): pg_graphql' in r['restores with stock extensions only']['note']


def test_an_altered_export_fails(w, before, tmp_path):
    folder, m = before
    # A Parquet file changed after the export.
    a = tmp_path / 'a'
    shutil.copytree(folder, a)
    with open(a / 'parquet' / 'public.person.parquet', 'ab') as f:
        f.write(b'x')
    ok, r = quiet_check(a)
    assert not ok and 'does not match its checksum' in r['files match the manifest']['problems'][0]
    # A dump that loads but holds different rows, with its checksum in the manifest brought into line: the content
    # checksum of the table catches it, and so does the chain when an event goes missing.
    b = tmp_path / 'b'
    shutil.copytree(folder, b)
    with open(b / 'dump.sql', 'a') as f:
        f.write("\nupdate public.currency set name = name || ' (changed)';\n"
                "alter table public.event_detail disable trigger user;\n"
                "delete from public.event_detail where ctid = (select min(ctid) from public.event_detail);\n")
    m2 = json.loads(json.dumps(m))
    m2['dump']['sha256'] = ex.sha256_file(str(b / 'dump.sql'))
    (b / 'manifest.json').write_text(json.dumps(m2))
    ok, r = quiet_check(b)
    problems = r['every table, row count and content checksum']['problems'][0]
    assert not ok and 'public.currency' in problems and 'content differs' in problems and 'public.event_detail' in problems
    # A table the manifest does not know.
    c = tmp_path / 'c'
    shutil.copytree(folder, c)
    with open(c / 'dump.sql', 'a') as f:
        f.write('\ncreate table public.smuggled (id int);\n')
    m3 = json.loads(json.dumps(m))
    m3['dump']['sha256'] = ex.sha256_file(str(c / 'dump.sql'))
    (c / 'manifest.json').write_text(json.dumps(m3))
    ok, r = quiet_check(c)
    assert not ok and 'public.smuggled' in r['every table, row count and content checksum']['problems'][0]


def test_a_server_with_the_platforms_roles_is_refused(w, before):
    folder, _ = before
    w.sql('create role supabase_admin nologin')
    try:
        ok, r = quiet_check(folder)
        assert not ok and list(r) == ['target is plain PostgreSQL']
    finally:
        w.sql('drop role supabase_admin')


def test_the_export_honours_erasure(w, before, tmp_path):
    folder, _ = before
    # Before the erasure the export holds the planted value, in the dump and in several tables.
    had = holds(folder, TOKEN)
    assert 'dump.sql' in had and {'public.person.parquet', 'public.person_contact.parquet', 'public.event_log.parquet'} <= set(had)
    plan = json.loads(w.ok(PRIV, f"select core_erase_plan('person', '{pid(LEAVER)}');"))
    assert plan['erasable'], plan
    w.ok(PRIV, f"select core_erase('person', '{pid(LEAVER)}', 'subject asked for erasure; retention period has ended', '{plan['token']}');")
    after, m = ex.export(w.name, str(tmp_path))
    # After it, no file of a new export holds it, and that export still restores and its chain still verifies.
    assert holds(after, TOKEN) == []
    assert m['erasures_registered'] == 1
    ok, r = quiet_check(after)
    assert ok, r


def test_the_command_line_prints_counts_and_hashes_and_never_the_password(w, tmp_path):
    secret = 'Zq-not-a-real-password'
    # A login of its own with this password, so the URI works whether the server trusts local connections (a
    # developer's database) or checks passwords (CI's service, where PGPASSWORD is the superuser's).
    w.sql("drop role if exists sec015_cli")
    w.sql(f"create role sec015_cli login superuser password '{secret}'")
    try:
        _the_command_line(w, tmp_path, secret)
    finally:
        w.sql("drop role sec015_cli")


def _the_command_line(w, tmp_path, secret):
    uri = f"postgresql://sec015_cli:{secret}@{os.environ['PGHOST']}:{os.environ.get('PGPORT', '5432')}/{w.name}"
    r = subprocess.run([sys.executable, str(ROOT / 'security' / 'exit' / 'export.py'), '--db', uri, '--out', str(tmp_path / 'o')],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert 'exported' in r.stdout and 'audit chain head: seq' in r.stdout and secret not in r.stdout + r.stderr
    r = subprocess.run([sys.executable, str(ROOT / 'security' / 'exit' / 'export.py'), '--db', uri.replace(w.name, 'no_such_db_sec015'),
                        '--out', str(tmp_path / 'o2')], capture_output=True, text=True)
    assert r.returncode == 2 and secret not in r.stdout + r.stderr
