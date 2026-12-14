"""INT-018: the same spec builds against the blueprint schema and gives the same output as the Workday build on
equivalent synthetic data. The database test needs Postgres (PGHOST set, a user that can create databases, the
btree_gist and pgcrypto extensions) and is skipped without it; CI runs it with a Postgres service."""
import json, os, subprocess, sys, uuid
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import blueprint, runtime  # noqa: E402

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(ENGINE)
SCIM = os.path.join(ENGINE, 'examples', 'scim')

# Synthetic people (fictional names, example.com). Two managers plus workers in each state.
PEOPLE = [
    # worker_number, given, family, status, title, department, cost centre, manager
    ('E10001', 'Emma', 'Okafor', 'active', 'Head of Finance', 'Finance', 'CC100 Finance', None),
    ('E10002', 'Liam', 'Brown', 'active', 'People Director', 'People Team', 'CC200 People', 'E10001'),
    ('E10021', 'Aisha', "O'Neill", 'active', 'Analyst', 'Finance', 'CC100 Finance', 'E10001'),
    ('E10022', 'Tom', 'Patel', 'terminated', 'Payroll Manager', 'People Team', 'CC200 People', 'E10002'),
    ('E10023', 'Siobhán', 'Smith-Jones', 'on_leave', 'Consultant', 'Delivery', 'CC300 Delivery', 'E10001'),
    ('E10024', 'Raj', 'Nowak', 'active', 'Analyst', 'Delivery', None, None),
]


def workday_entries():
    """What the Workday report returns for these people (Workday's own representations, e.g. Active as 1/0)."""
    out = []
    for i, (num, given, family, status, title, dept, cc, mgr) in enumerate(PEOPLE):
        e = {'external_id': num, 'user_name': f'person{i}@example.com', 'given_name': given, 'family_name': family,
             'display_name': f'{given} {family}', 'title': title, 'email_work': f'person{i}@example.com',
             'active': '0' if status == 'terminated' else '1', 'employee_number': num, 'department': dept}
        if cc:
            e['cost_center'] = cc
        if mgr:
            e['manager_id'] = mgr
        out.append(e)
    return out


def q(s):
    return "'" + s.replace("'", "''") + "'"


def blueprint_inserts():
    """The same people in the blueprint schema, written through the event log as the design requires."""
    sql = ["insert into event_log (id, event_type, subject_type, actor_service) overriding system value "
           "values (1, 'worker.hired', 'employment', 'seed');",
           # Later events (HR-024 records every change to a person's details) take ids after it.
           "select setval(pg_get_serial_sequence('event_log', 'id'), 1);"]
    orgs = {}
    for _, _, _, _, title, dept, cc, _ in PEOPLE:
        orgs.setdefault(('supervisory', dept), None)
        if cc:
            orgs.setdefault(('cost_center', cc), None)
    for i, (t, name) in enumerate(orgs):
        orgs[(t, name)] = f'00000000-0000-0000-0001-{i:012d}'
        sql.append(f"insert into org_unit (id, org_type, code, name) values ('{orgs[(t, name)]}', '{t}', 'O{i}', {q(name)});")
    jobs = {}
    for _, _, _, _, title, *_ in PEOPLE:
        if title not in jobs:
            jobs[title] = f'00000000-0000-0000-0002-{len(jobs):012d}'
            sql.append(f"insert into job_profile (id, code, title) values ('{jobs[title]}', 'J{len(jobs)}', {q(title)});")
    emp = {num: f'00000000-0000-0000-0003-{i:012d}' for i, (num, *_) in enumerate(PEOPLE)}
    for i, (num, given, family, status, title, dept, cc, mgr) in enumerate(PEOPLE):
        pid = f'00000000-0000-0000-0004-{i:012d}'
        legal = {'given': given, 'family': family, **({'middle': 'Zoë'} if i == 4 else {})}
        preferred_given = 'null'
        if i == 1:   # HR-027: legal given name William, goes by Liam; everyone else falls back to the legal name
            legal['given'], preferred_given = 'William', q(given)
        sql.append(f"insert into person (id, public_id, preferred_name, legal_name, work_email, preferred_given_name) values ('{pid}', 'P-{i:06d}', "
                   f"{q(given + ' ' + family)}, {q(json.dumps(legal))}::jsonb, 'person{i}@example.com', {preferred_given});")
        sql.append(f"insert into employment (id, person_id, worker_number, worker_type, status, hire_date) values "
                   f"('{emp[num]}', '{pid}', '{num}', 'employee', '{status}', date '2024-01-0{i + 1}');")
    # A rehire: person 0 also holds an older, terminated employment that is still marked primary (the default).
    sql.append("insert into employment (id, person_id, worker_number, worker_type, status, hire_date, termination_date) values "
               "('00000000-0000-0000-0003-999999999999', '00000000-0000-0000-0004-000000000000', 'E09001', 'employee', "
               "'terminated', date '2019-05-01', date '2021-06-30');")
    # Sensitive satellites for the PAPDIS-only bindings (fictional values).
    sql.append("insert into person_statutory (person_id, date_of_birth, legal_sex) values "
               "('00000000-0000-0000-0004-000000000004', date '1990-02-03', 'female'), "
               "('00000000-0000-0000-0004-000000000005', date '1991-03-04', 'prefer_not_to_say');")
    # HR-025: the person who declined legal sex has a self-described gender, which no interface may recode from.
    sql.append("insert into person_special_category (person_id, category, value, purpose) values "
               "('00000000-0000-0000-0004-000000000005', 'gender_identity', to_jsonb('female'::text), 'equality_monitoring');")
    sql.append("insert into person_contact (person_id, home_address) values ('00000000-0000-0000-0004-000000000004', "
               "'{\"line1\": \"1 Example Street\", \"city\": \"Exampleton\", \"postcode\": \"ZZ1 1ZZ\", \"country\": \"GB\"}'::jsonb);")
    sql.append("insert into person_identity (person_id, id_type, id_value, country) values "
               "('00000000-0000-0000-0004-000000000004', 'NINO', 'QQ123456C', 'GB'), "
               "('00000000-0000-0000-0004-000000000004', 'PASSPORT', 'X1', 'GB');")
    for num, given, family, status, title, dept, cc, mgr in PEOPLE:
        sql.append(f"insert into assignment (employment_id, job_profile_id, supervisory_org_id, manager_employment_id, valid_during, event_id) "
                   f"values ('{emp[num]}', '{jobs[title]}', '{orgs[('supervisory', dept)]}', {q(emp[mgr]) if mgr else 'null'}, "
                   f"daterange(date '2024-01-01', null), 1);")
        if cc:
            sql.append(f"insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id) values "
                       f"('{emp[num]}', '{orgs[('cost_center', cc)]}', 'cost_center', daterange(date '2024-01-01', null), 1);")
    return '\n'.join(sql)


def scim():
    spec = yaml.safe_load(open(os.path.join(SCIM, 'spec.yaml')))
    mapping = yaml.safe_load(open(os.path.join(SCIM, 'out', 'mapping.yaml')))
    return spec, mapping


def test_bindings_point_at_real_blueprint_columns():
    assert blueprint.check_bindings() == []


def test_coverage_is_reported_for_every_example():
    for ex, bound in (('scim', 10), ('papdis', 9)):   # INT-016 sends optional fields blank unless a reason is named
        cov = json.load(open(os.path.join(ENGINE, 'examples', ex, 'out', 'blueprint', 'coverage.json')))
        assert cov['summary']['bound'] == bound and cov['summary']['unbound'] == 0, (ex, cov['summary'])
        assert all(f['reason'] for f in cov['fields'] if f['blueprint'] == 'gap')


def test_extract_sql_is_committed_and_current():
    spec, mapping = scim()
    assert open(os.path.join(SCIM, 'out', 'blueprint', 'extract.sql')).read() == blueprint.extract_sql(mapping)


@pytest.fixture(scope='module')
def db():
    if not os.environ.get('PGHOST'):
        pytest.skip('needs a Postgres server (set PGHOST)')
    name = f'engine_bp_{uuid.uuid4().hex[:8]}'
    run = lambda *a: subprocess.run(list(a), capture_output=True, text=True, check=True)
    run('createdb', name)
    try:
        run(os.path.join(ROOT, 'blueprint', 'core', 'migrate.sh'), '-d', name)
        run('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-c', blueprint_inserts())
        yield name
    finally:
        subprocess.run(['dropdb', '--if-exists', name], capture_output=True)


def test_the_core_directory_job_runs_this_examples_extract_word_for_word():
    """HR-009: core_directory_extract() (the newest core migration that defines it) holds this example's extract
    between two markers, so the SCIM handler reads exactly what the engine built. When this fails, the example's
    extract changed: add a core migration that replaces the function with the new text."""
    import glob, re
    migs = [m for m in sorted(glob.glob(os.path.join(ROOT, 'blueprint', 'core', 'migrations', '*.sql')))
            if 'function core_directory_extract(' in open(m).read()]
    assert migs, 'no core migration defines core_directory_extract'
    pinned = open(migs[-1]).read().split('-- engine extract begin\n')[1].split('-- engine extract end')[0]
    lines = lambda t: [l.strip() for l in t.strip().rstrip(';').splitlines() if l.strip() and not l.strip().startswith('--')]
    assert lines(pinned) == lines(blueprint.extract_sql(scim()[1]))


def test_scim_output_is_identical_from_workday_and_blueprint(db):
    spec, mapping = scim()
    bp = blueprint.extract(blueprint.extract_sql(mapping), '-d', db)
    gaps = {f['alias'] for f in blueprint.coverage(mapping)['fields'] if f['blueprint'] == 'gap'}
    assert gaps == set()                                    # HR-027 closed the preferred given/family name gaps
    assert len(bp) == len(PEOPLE)                           # one row per person: the rehire's old employment is not sent
    assert runtime.render(spec, mapping, bp) == runtime.render(spec, mapping, workday_entries())
    # the person with a different legal given name is sent by the name they use
    assert next(e for e in bp if e['external_id'] == 'E10002')['given_name'] == 'Liam'


def test_every_binding_runs_against_the_schema(db):
    """Every bound expression (not only the SCIM ones) runs on the migrated schema and reads the right value."""
    rows = {r['worker.employee_id']: r for r in blueprint.extract(blueprint.all_bindings_sql(), '-d', db)}
    assert set(rows) == {p[0] for p in PEOPLE}
    r = rows['E10023']
    assert (r['person.legal_first_name'], r['person.legal_middle_name'], r['person.legal_last_name']) == ('Siobhán', 'Zoë', 'Smith-Jones')
    assert (r['person.date_of_birth'], r['person.gender'], r['person.national_insurance_number']) == ('1990-02-03', 'Female', 'QQ123456C')
    assert (r['worker.hire_date'], r['identity.active'], r['job.manager_id']) == ('2024-01-05', 'true', 'E10001')
    assert rows['E10001']['identity.active'] == 'true' and 'person.gender' not in rows['E10001']
    assert (r['address.line1'], r['address.city'], r['address.postcode'], r['address.country']) == ('1 Example Street', 'Exampleton', 'ZZ1 1ZZ', 'GB')
    assert 'address.line2' not in r and 'address.line1' not in rows['E10001']
    assert (rows['E10002']['person.preferred_first_name'], rows['E10002']['person.legal_first_name']) == ('Liam', 'William')
    assert rows['E10001']['person.preferred_first_name'] == 'Emma'   # no preferred name set: the legal one


def test_a_pension_file_reads_legal_sex_only(db):
    """HR-025: PAPDIS's gender comes from legal sex alone. A declined legal sex is kept apart from not_known, is never
    recoded from the person's self-described gender, and leaves the field blank under DEC-001, which counts it."""
    from ie import decisions
    folder = os.path.join(ENGINE, 'examples', 'papdis')
    sql = open(os.path.join(folder, 'out', 'blueprint', 'extract.sql')).read()
    assert 'person_special_category' not in sql and 'gender_identity' not in sql
    mapping = yaml.safe_load(open(os.path.join(folder, 'out', 'mapping.yaml')))
    row = next(r for r in mapping['fields'] if r['field_id'] == 'gender')
    rows = {r['worker.employee_id']: r for r in blueprint.extract(blueprint.all_bindings_sql(), '-d', db)}
    assert rows['E10024']['person.gender'] == 'Prefer_Not_To_Say'      # declined: told apart from nothing recorded
    assert 'person.gender' not in rows['E10001']                         # not_known: nothing
    assert rows['E10023']['person.gender'] == 'Female'
    # Declined and missing are both counted under DEC-001 (the run record lists the people affected); Female is not.
    assert decisions.hit(row, 'Prefer_Not_To_Say') and decisions.hit(row, None) and not decisions.hit(row, 'Female')
    assert transforms_out(row, 'Prefer_Not_To_Say') == ''                # sent blank, never F from her gender identity
    assert transforms_out(row, 'Female') == 'F'


def transforms_out(row, raw):
    from ie import transforms
    return transforms.apply(row['transform'], raw)
