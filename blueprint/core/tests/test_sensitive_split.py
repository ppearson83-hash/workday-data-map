"""SEC-031: migration 0019 moves person_sensitive rows into person_statutory and person_special_category. Applies the
migrations before 0019, loads person_sensitive with the values a Workday load brings, applies 0019 and checks every
row that comes out.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_sensitive_split.py -q
"""
import glob, os, subprocess, uuid
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
MIGRATIONS = sorted(glob.glob(os.path.join(ROOT, 'blueprint', 'core', 'migrations', '[0-9]*.sql')))
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')

# gender, ethnicity, disability (jsonb text) -> legal_sex, then {category: (value, prefer_not_to_say, purpose)}
CASES = [
    ('Female', 'White British', None, 'female', {'ethnicity': ('"White British"', False, 'equality_monitoring')}),
    ('M', None, '{"type": "visual"}', 'male', {'disability': ('{"type": "visual"}', False, 'reasonable_adjustment')}),
    (' male', '', 'null', 'male', {}),
    ('x', 'Not_Declared', None, 'x', {'ethnicity': (None, True, 'equality_monitoring')}),
    ('Not_Declared', None, None, 'not_known', {}),
    ('', None, None, 'not_known', {}),
    (None, None, None, 'not_known', {}),
    ('Non-binary', 'Prefer not to say', None, 'not_known',
     {'gender_identity': ('"Non-binary"', False, 'equality_monitoring'), 'ethnicity': (None, True, 'equality_monitoring')}),
]


def psql(db, sql=None, file=None):
    # A migration file runs in one transaction, as migrate.sh runs it.
    args = ['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db] + (['-f', '-'] if file else ['-c', sql])
    r = subprocess.run(args, capture_output=True, text=True, input=f'begin;\n{open(file).read()}\ncommit;\n' if file else None)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture(scope='module')
def db():
    name = f'core_split_{uuid.uuid4().hex[:10]}'
    psql('postgres', f'create database {name}')
    try:
        for f in MIGRATIONS:
            if os.path.basename(f) >= '0019':
                break
            psql(name, file=f)
        q = lambda v: 'null' if v is None else "'" + v.replace("'", "''") + "'"
        for i, (g, e, d, *_rest) in enumerate(CASES):
            psql(name, f"""insert into person (id, public_id, preferred_name, legal_name)
                           values ('00000000-0000-0000-0000-{i:012d}', 'P-{i}', 'p{i}', '{{}}');
                         insert into person_sensitive (person_id, date_of_birth, gender, ethnicity, disability)
                           values ('00000000-0000-0000-0000-{i:012d}', date '1990-01-01' + {i}, {q(g)}, {q(e)}, {q(d)}::jsonb);""")
        psql(name, file=[f for f in MIGRATIONS if os.path.basename(f).startswith('0019')][0])
        yield name
    finally:
        psql('postgres', f'drop database if exists {name} with (force)')


@pytest.mark.parametrize('i', range(len(CASES)))
def test_each_row_moves_to_the_right_place(db, i):
    g, e, d, legal, special = CASES[i]
    pid = f'00000000-0000-0000-0000-{i:012d}'
    assert psql(db, f"select date_of_birth - date '1990-01-01' || ' ' || legal_sex || ' ' || source || ' ' || coalesce(declared_by::text, '-') from person_statutory where person_id = '{pid}'") \
        == f'{i} {legal} load -'
    got = psql(db, f"""select category || '|' || coalesce(value::text, '-') || '|' || prefer_not_to_say || '|' || purpose
                         from person_special_category where person_id = '{pid}' order by category""")
    want = [f"{c}|{v or '-'}|{'true' if p else 'false'}|{u}" for c, (v, p, u) in sorted(special.items())]
    assert (got.splitlines() if got else []) == want, (g, e, d)


def test_every_moved_row_is_in_history_and_person_sensitive_is_gone(db):
    assert psql(db, "select count(*) from person_statutory_history where change = 'insert'") == str(len(CASES))
    assert psql(db, 'select (select count(*) from person_special_category) = (select count(*) from person_special_category_history)') == 't'
    assert psql(db, "select to_regclass('person_sensitive') is null") == 't'
