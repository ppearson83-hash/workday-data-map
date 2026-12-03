"""MAP-035: per-operation flags from the private implementation catalogue are names and yes/no values only,
the source is recorded by name and hash, and data/apis.parquet carries the same flags."""
import csv, json, os, re
import pyarrow.parquet as pq

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
ROWS = list(csv.DictReader(open(os.path.join(ROOT, 'api_fields', 'impl_flags.csv'))))
SRC = json.load(open(os.path.join(ROOT, 'api_fields', 'impl_flags_source.json')))
APIS = pq.read_table(os.path.join(ROOT, 'data', 'apis.parquet'), columns=['name', 'impl_tooling', 'loader_only']).to_pylist()


def test_names_and_flags_only():
    assert list(ROWS[0]) == ['name', 'impl_tooling', 'loader_only']
    names = {a['name'] for a in APIS}
    for r in ROWS:
        assert r['name'] in names, r['name']
        assert r['impl_tooling'] in ('true', 'false') and r['loader_only'] in ('true', 'false')
        assert 'true' in (r['impl_tooling'], r['loader_only'])
    assert [r['name'] for r in ROWS] == sorted({r['name'] for r in ROWS})


def test_source_recorded_by_name_and_hash_only():
    assert re.fullmatch(r'[0-9a-f]{64}', SRC['sha256'])
    assert set(SRC) == {'_comment', 'source', 'sha256', 'bytes', 'components', 'impl_tooling_operations',
                        'loader_only_operations', 'loader_only_objects_without_operation'}
    assert SRC['impl_tooling_operations'] == sum(r['impl_tooling'] == 'true' for r in ROWS)
    assert SRC['loader_only_operations'] == sum(r['loader_only'] == 'true' for r in ROWS)


def test_apis_carry_the_flags():
    flags = {r['name']: r for r in ROWS}
    for a in APIS:
        f = flags.get(a['name'], {})
        assert a['impl_tooling'] == (f.get('impl_tooling') == 'true'), a['name']
        assert a['loader_only'] == (f.get('loader_only') == 'true'), a['name']
    assert sum(a['impl_tooling'] for a in APIS) > 1500 and sum(a['loader_only'] for a in APIS) > 0


def test_no_catalogue_copy_in_repo():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '.venv', 'vendor')]
        assert 'components_vs_map.csv' not in files, base
