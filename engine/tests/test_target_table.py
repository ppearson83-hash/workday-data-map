"""INT-019: a blueprint table in, a Workday extract out, written as a staging run (staging/README.md, contract 1).

The parity test needs Postgres (PGHOST set, a user that can create databases) and is skipped without it; CI runs it
with the engine job's Postgres service. It loads the same rows into the real schema and checks that
staging/writer.py writes byte-identical parquet and the same manifest entry as the engine."""
import csv, hashlib, io, json, os, subprocess, sys, uuid
import pyarrow.parquet as pq
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from ie import build, specmodel, target_table as tt  # noqa: E402

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(ENGINE)
EX = os.path.join(ENGINE, 'examples', 'blueprint_employment')


def test_columns_come_from_the_migrations_in_order():
    cols = tt.table_columns('core', 'employment')
    assert [c['name'] for c in cols] == ['id', 'person_id', 'worker_number', 'worker_type', 'status', 'hire_date',
                                          'original_hire_date', 'termination_date', 'is_primary', 'business_title']
    by = {c['name']: c for c in cols}
    assert by['id']['pk'] and not by['id']['nullable'] and by['id']['udt'] == 'uuid'
    assert by['status']['allowed'] == ['pre_hire', 'active', 'on_leave', 'terminated']
    assert by['hire_date']['nullable'] and by['is_primary']['udt'] == 'bool'
    assert by['business_title']['nullable']  # INT-042, added by core 0060 with alter table


def test_alter_table_columns_and_ranges_are_followed():
    person = [c['name'] for c in tt.table_columns('core', 'person')]
    assert {'preferred_given_name', 'preferred_family_name'} <= set(person)      # added by a later ALTER TABLE
    asg = {c['name']: c for c in tt.table_columns('core', 'assignment')}
    assert [n for n, _, _ in tt.file_columns(asg['valid_during'])] == ['valid_during_from', 'valid_during_to']


def test_generated_spec_is_valid_and_committed():
    spec = tt.spec_for('core', 'employment')
    assert specmodel.validate(spec) == []
    f = {x['id']: x for x in spec['records'][0]['fields']}
    assert f['worker_number']['concept'] == 'worker.employee_id' and f['worker_number']['required'] == 'M'
    assert f['status']['type'] == 'enum' and f['hire_date']['type'] == 'date' and f['hire_date']['required'] == 'O'
    assert spec['format']['header_row'] is False
    committed = open(os.path.join(EX, 'spec.yaml')).read()
    assert committed == tt.HEADER + yaml.safe_dump(spec, sort_keys=False, allow_unicode=True, width=140), \
        'run: cd engine && python3 -m ie target core employment > examples/blueprint_employment/spec.yaml'


def test_every_column_is_classified_and_compared():
    rep = json.load(open(os.path.join(EX, 'out', 'blueprint', 'target_columns.json')))
    cls = {c['column']: c['class'] for c in rep['columns']}
    assert set(cls) == {c['name'] for c in tt.table_columns('core', 'employment')}
    assert set(cls.values()) <= set(tt.CLASSES)
    assert cls['id'] == cls['person_id'] == 'derived' and cls['is_primary'] == 'constant'
    assert cls['worker_number'] == 'sourced'
    cmp = rep['target_schema_mapping']
    assert cmp['mapping_rows'] and any('pre_hire' in d for d in cmp['differences'])


def test_example_builds_a_staging_run_that_checks_out():
    rep = json.load(open(os.path.join(EX, 'out', 'test', 'test_report.json')))
    st = rep['staging']
    mpath = os.path.join(EX, 'out', 'staging', 'manifest.json')
    if not os.path.exists(mpath):     # gitignored: only present after a local build (the sha256 is in test_report.json)
        return
    m = json.load(open(mpath))
    e = m['schemas']['core']['tables']['employment']
    assert m['contract_version'] == 1 and e['file'] == 'core/employment.parquet' and e['primary_key'] == ['id']
    assert e['sha256'] == st['sha256'] and e['rows'] == st['rows'] == 5
    assert st['rows_left_out'] == [{'line': 4, 'blank_not_null': ['status']}]   # DEC-005: never guessed, never loaded
    assert all(c['sensitivity_class'] for c in e['columns'])
    path = os.path.join(EX, 'out', 'staging', e['file'])
    if os.path.exists(path):
        assert hashlib.sha256(open(path, 'rb').read()).hexdigest() == e['sha256']
        t = pq.read_table(path)
        assert t.schema.field('hire_date').type == 'date32[day]' and str(t.schema.field('is_primary').type) == 'bool'
        assert all(len(v) == 36 for v in t.column('id').to_pylist())


def test_spec_that_drifts_from_the_table_is_refused():
    spec = tt.spec_for('core', 'employment')
    spec['records'][0]['fields'].pop()
    with pytest.raises(ValueError, match='do not match'):
        tt.write_staging(spec, '', '/tmp/never-written', 'r', '2026-12-01', 'synthetic:test')


def test_rows_the_database_would_refuse_are_left_out_and_booleans_read_workday_style(tmp_path):
    spec = tt.spec_for('core', 'employment')
    wid, other = 'abababab-abab-abab-abab-abababababab', 'cdcdcdcd-cdcd-cdcd-cdcd-cdcdcdcdcdcd'
    rendered = f'{wid},{wid},E1,employee,active,2020-01-01,,,1\n{other},{other},E2,employee,,,,,0\n'
    m, rejected = tt.write_staging(spec, rendered, str(tmp_path), 'r', '2026-12-01', 'synthetic:test')
    assert m['schemas']['core']['tables']['employment']['rows'] == 1
    assert rejected == [{'line': 2, 'blank_not_null': ['status']}]
    assert pq.read_table(tmp_path / 'core' / 'employment.parquet').column('is_primary').to_pylist() == [True]
    with pytest.raises(ValueError, match='is_primary'):
        tt.write_staging(spec, f'{wid},{wid},E1,employee,active,,,,maybe\n', str(tmp_path), 'r', '2026-12-01', 'synthetic:test')


def test_tables_the_extractor_cannot_match_byte_for_byte_are_refused(tmp_path):
    with pytest.raises(ValueError, match='blueprint_json.yaml'):          # a jsonb column with no configured keys
        tt.write_staging(tt.spec_for('core', 'person_contact'), '', str(tmp_path), 'r', '2026-12-01', 'synthetic:test')
    with pytest.raises(ValueError, match='lowercase letters and digits'):  # a text key the database collation could sort differently
        tt.write_staging(tt.spec_for('core', 'external_ref'), 'workday,Worker,abc,' + tt.uuid_text(hashlib.md5(b'k').hexdigest()) + '\n', str(tmp_path), 'r', '2026-12-01', 'synthetic:test')


def test_jsonb_columns_are_one_field_per_key_and_join_into_postgres_json_text(tmp_path):
    spec = tt.spec_for('core', 'person')
    ids = [f['id'] for f in spec['records'][0]['fields']]
    assert ids[3:5] == ['legal_name__given', 'legal_name__family']
    assert tt.pg_json_text({'given': 'A"b\\c\nd\x01é', 'family': 'x'}) == '{"given": "A\\"b\\\\c\\nd\\u0001é", "family": "x"}'
    assert tt.pg_json_text({'aa': 1, 'b': None, 'ab': [True]}) == '{"b": null, "aa": 1, "ab": [true]}'   # shortest key first
    with pytest.raises(TypeError):
        tt.pg_json_text({'a': 1.5})   # Postgres prints floats its own way
    wid = '0' * 31 + '1'
    m, rejected = tt.write_staging(spec, f'{wid},P-1,Ann,Ann,,,,2026-12-01T00:00:00Z,,,\n{wid[:-1]}2,P-2,Bo,,,,,2026-12-01T00:00:00Z,,,\n',
                                   str(tmp_path), 'r', '2026-12-01', 'synthetic:test')
    assert pq.read_table(tmp_path / 'core' / 'person.parquet').column('legal_name').to_pylist() == ['{"given": "Ann"}']
    assert rejected == [{'line': 2, 'blank_not_null': ['legal_name']}]   # no key at all: the NOT NULL column would be null
    m, rejected = tt.write_staging(spec, f'{wid},P-1,A\x00n,Ann,,,,2026-12-01T00:00:00Z,,,\n', str(tmp_path), 'r', '2026-12-01', 'synthetic:test')
    assert rejected == [{'line': 1, 'nul_character': ['preferred_name']}]   # Postgres text cannot hold NUL


def test_uuid_text():
    assert tt.uuid_text('F3F0DB46' + '2545' + '8CD9' + 'E9F5' + 'C93CA5DD0C5F') == 'f3f0db46-2545-8cd9-e9f5-c93ca5dd0c5f'
    assert tt.uuid_text('not a wid') == 'not a wid'


# ---- parity with staging/writer.py through a real database

ROWS = [  # id/person_id WIDs, worker_number, worker_type, status, hire, original hire, termination, is_primary
    (hashlib.md5(f'parity {i}'.encode()).hexdigest(), f'E{20001 + i}', ['employee', 'contingent'][i % 2],
     ['active', 'terminated', 'on_leave'][i % 3], f'201{i}-0{i + 1}-01', f'200{i}-0{i + 1}-15' if i % 2 else '',
     '2026-11-30' if i % 3 == 1 else '', ['true', 'false'][i == 2]) for i in range(5)]


PEOPLE = [(hashlib.md5(f'person {i}'.encode()).hexdigest(), ['Ann', 'Bo "B"', 'Siobhán', 'Zoë', 'Lee\tA\nB\x01'][i],
           ['Smith-Jones', "O''Neil", 'Nowak', 'Tan\\', 'Ng'][i], f'p{i}@example.com' if i % 2 == 0 else '')
          for i in range(5)]


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('needs a Postgres server (set PGHOST)')
    name = f'engine_tt_{uuid.uuid4().hex[:8]}'
    run = lambda *a: subprocess.run(list(a), capture_output=True, text=True, check=True)
    run('createdb', name)
    try:
        run(os.path.join(ROOT, 'blueprint', 'core', 'migrate.sh'), '-d', name)
        sql = []
        for i, (wid, num, wt, st, hd, ohd, td, prim) in enumerate(ROWS):
            u = tt.uuid_text(wid)
            sql.append(f"insert into person (id, public_id, preferred_name, legal_name) values "
                       f"('{u}', 'P-9{i:05d}', 'Person {i}', '{{\"given\": \"Person\", \"family\": \"{i}\"}}');")
            n = lambda v: f"'{v}'" if v else 'null'
            sql.append(f"insert into employment values ('{u}', '{u}', '{num}', '{wt}', '{st}', {n(hd)}, {n(ohd)}, {n(td)}, {prim});")
        for i, (wid, num, *_) in enumerate(ROWS):   # INT-034: a second set of people with every person column, and their WIDs
            u = tt.uuid_text(PEOPLE[i][0])
            pid, given, family, email = PEOPLE[i]
            sql.append(f"insert into person (id, public_id, preferred_name, legal_name, work_email, created_at, preferred_given_name, "
                       f"preferred_family_name) values ('{tt.uuid_text(pid)}', 'P-8{i:05d}', '{given} {family}', "
                       f"'{tt.pg_json_text({'given': given, 'family': family})}'::jsonb, {chr(39) + email + chr(39) if email else 'null'}, "
                       f"'2026-12-01T00:00:00Z', '{given}', '{family}');")
            sql.append(f"insert into external_ref values ('workday', 'worker', '{tt.uuid_text(pid)}', '{tt.uuid_text(pid)}');")
            sql.append(f"insert into external_ref values ('workday', 'worker', '{tt.uuid_text(wid)}', '{tt.uuid_text(wid)}');")
        run('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-c', '\n'.join(sql))
        yield name
    finally:
        subprocess.run(['dropdb', '--if-exists', name], capture_output=True)


def test_engine_and_staging_writer_write_identical_bytes(db, tmp_path):
    rendered = io.StringIO()
    w = csv.writer(rendered, lineterminator='\n')
    for wid, num, wt, st, hd, ohd, td, prim in reversed(ROWS):     # out of order: the writer sorts by key
        w.writerow([wid.upper(), wid, num, wt, st, hd, ohd, td, prim])
    spec = tt.spec_for('core', 'employment')
    eng, rejected = tt.write_staging(spec, rendered.getvalue(), str(tmp_path / 'engine'), 'parity', '2026-12-01', 'synthetic:test')
    subprocess.run([sys.executable, os.path.join(ROOT, 'staging', 'writer.py'), '--schema', 'core', '--run-id', 'parity',
                    '--out', str(tmp_path / 'db'), '--source', 'synthetic:test', '--as-of', '2026-12-01', '-d', db],
                   check=True, capture_output=True, text=True)
    assert rejected == []
    from staging.validate import problems     # INT-029: the engine's run and the writer's both meet the one contract
    assert problems(tmp_path / 'engine') == [] and problems(tmp_path / 'db') == []
    ref = json.loads((tmp_path / 'db' / 'manifest.json').read_text())
    a = eng['schemas']['core']['tables']['employment']
    b = ref['schemas']['core']['tables']['employment']
    assert a == b
    assert (tmp_path / 'engine' / a['file']).read_bytes() == (tmp_path / 'db' / b['file']).read_bytes()


def _run_writer(db, out):
    subprocess.run([sys.executable, os.path.join(ROOT, 'staging', 'writer.py'), '--schema', 'core', '--run-id', 'parity',
                    '--out', str(out), '--source', 'synthetic:test', '--as-of', '2026-12-01', '-d', db],
                   check=True, capture_output=True, text=True)
    return json.loads((out / 'manifest.json').read_text())


def _engine_person_rows(events):
    """The engine's rendered core.person rows for every person in the database: the parity rows from the employment
    fixture first, then PEOPLE (the CSV writer quotes; the engine reads it back as the runtime's output)."""
    rendered = io.StringIO()
    w = csv.writer(rendered, lineterminator='\n')
    for i, (wid, *_) in enumerate(ROWS):
        w.writerow([wid, f'P-9{i:05d}', f'Person {i}', 'Person', str(i), '', '', '2026-12-01T00:00:00Z', '', '', events[tt.uuid_text(wid)]])
    for i, (pid, given, family, email) in reversed(list(enumerate(PEOPLE))):
        w.writerow([pid.upper(), f'P-8{i:05d}', f'{given} {family}'.replace("''", "'"), given, family.replace("''", "'"), email, '',
                    '2026-12-01T00:00:00Z', given, family.replace("''", "'"), events[tt.uuid_text(pid)]])
    return rendered.getvalue()


def test_person_and_external_ref_match_the_staging_writer(db, tmp_path):
    """INT-034: core.person (jsonb legal_name) and core.external_ref (text key) from the engine, byte for byte."""
    # the employment fixture inserts its people with created_at = now(); give them the same fixed time first
    subprocess.run(['psql', '-X', '-q', '-d', db, '-c', "update person set created_at = '2026-12-01T00:00:00Z'"], check=True, capture_output=True)
    ref = _run_writer(db, tmp_path / 'db')
    # event_id is set by the database's own event trigger (HR-024); the engine leaves it blank on a real load, so the
    # test hands it the values the database chose, to compare everything else byte for byte
    out = subprocess.run(['psql', '-X', '-At', '-F', ',', '-d', db, '-c', 'select id, coalesce(event_id::text, \'\') from person'],
                         check=True, capture_output=True, text=True).stdout
    events = dict(line.split(',') for line in out.splitlines())
    eng, rejected = tt.write_staging(tt.spec_for('core', 'person'), _engine_person_rows(events), str(tmp_path / 'p'), 'parity', '2026-12-01', 'synthetic:test')
    assert rejected == []
    a, b = eng['schemas']['core']['tables']['person'], ref['schemas']['core']['tables']['person']
    assert a == b
    assert (tmp_path / 'p' / a['file']).read_bytes() == (tmp_path / 'db' / b['file']).read_bytes()
    rendered = io.StringIO()
    w = csv.writer(rendered, lineterminator='\n')
    for wid in [p[0] for p in PEOPLE] + [r[0] for r in ROWS]:
        w.writerow(['workday', 'worker', tt.uuid_text(wid), wid])   # the extract prints the key as text; uuid-shaped here
    eng, rejected = tt.write_staging(tt.spec_for('core', 'external_ref'), rendered.getvalue(), str(tmp_path / 'x'), 'parity', '2026-12-01', 'synthetic:test')
    a, b = eng['schemas']['core']['tables']['external_ref'], ref['schemas']['core']['tables']['external_ref']
    assert rejected == [] and a == b
    assert (tmp_path / 'x' / a['file']).read_bytes() == (tmp_path / 'db' / b['file']).read_bytes()
    # plain 32-hex keys (the lowercase letters and digits branch), the shape most Workday ids arrive in
    subprocess.run(['psql', '-X', '-q', '-d', db, '-c', "update external_ref set external_id = replace(external_id, '-', '')"],
                   check=True, capture_output=True)
    ref = _run_writer(db, tmp_path / 'db2')
    rendered = io.StringIO()
    w = csv.writer(rendered, lineterminator='\n')
    for wid in [p[0] for p in PEOPLE] + [r[0] for r in ROWS]:
        w.writerow(['workday', 'worker', wid, wid])
    eng, rejected = tt.write_staging(tt.spec_for('core', 'external_ref'), rendered.getvalue(), str(tmp_path / 'x2'), 'parity', '2026-12-01', 'synthetic:test')
    a, b = eng['schemas']['core']['tables']['external_ref'], ref['schemas']['core']['tables']['external_ref']
    assert rejected == [] and a == b
    assert (tmp_path / 'x2' / a['file']).read_bytes() == (tmp_path / 'db2' / b['file']).read_bytes()


def test_text_arrays_join_with_bars_and_open_range_bounds_are_allowed(tmp_path):
    # PSA-016 writes customer parties: roles is text[] (writer.py prints to_jsonb(roles)::text) and valid_during is open
    spec = tt.spec_for('core', 'party')
    pid = 'abababab-abab-abab-abab-abababababab'
    rendered = f'{pid},C-1,Customer One,customer|supplier,active,,,,,,,2026-01-01,,2026-01-01T00:00:00+00:00\n'
    m, rejected = tt.write_staging(spec, rendered, str(tmp_path), 'r', '2026-12-01', 'synthetic:test')
    assert rejected == [] and m['schemas']['core']['tables']['party']['rows'] == 1
    row = pq.read_table(tmp_path / 'core' / 'party.parquet').to_pylist()[0]
    assert row['roles'] == '["customer", "supplier"]' and row['valid_during_to'] is None
