"""INT-029: the one contract validator. Builds a tiny synthetic run, then breaks it one way at a time."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from staging.validate import ContractError, problems, schema_hash, validate  # noqa: E402

COLUMNS = [{'name': 'id', 'pg_type': 'uuid', 'columns': ['id'], 'sensitivity_class': 'internal'},
           {'name': 'name', 'pg_type': 'text', 'columns': ['name'], 'sensitivity_class': 'internal'},
           {'name': 'valid_during', 'pg_type': 'daterange', 'columns': ['valid_during_from', 'valid_during_to'],
            'sensitivity_class': 'internal'}]


def make_run(tmp_path):
    run = tmp_path / 'run-1'
    (run / 'core').mkdir(parents=True)
    table = pa.table({'id': ['a', 'b'], 'name': ['x', 'y'], 'valid_during_from': ['2026-01-01'] * 2,
                      'valid_during_to': [None, None]})
    f = run / 'core' / 'organization.parquet'
    pq.write_table(table, f)
    tables = {'organization': {'file': 'core/organization.parquet', 'rows': 2, 'source': 'synthetic:test',
                               'sha256': hashlib.sha256(f.read_bytes()).hexdigest(), 'primary_key': ['id'],
                               'columns': json.loads(json.dumps(COLUMNS))}}
    m = {'contract_version': 1, 'run_id': 'run-1', 'as_of': '2026-07-01',
         'schemas': {'core': {'source': 'synthetic:test', 'schema_hash': schema_hash(tables), 'tables': tables}}}
    (run / 'manifest.json').write_text(json.dumps(m))
    return run, m


def rewrite(run, m):
    (run / 'manifest.json').write_text(json.dumps(m))


def test_a_good_run_passes(tmp_path):
    run, m = make_run(tmp_path)
    assert problems(run) == [] and validate(run)['run_id'] == 'run-1'


def test_a_tampered_manifest_fails_the_schema_hash(tmp_path):
    run, m = make_run(tmp_path)
    m['schemas']['core']['tables']['organization']['columns'][1]['pg_type'] = 'varchar'
    rewrite(run, m)
    assert problems(run) == ['core: schema_hash does not match its tables and columns']


def test_a_changed_file_fails_its_sha256(tmp_path):
    run, m = make_run(tmp_path)
    pq.write_table(pa.table({'id': ['a'], 'name': ['x'], 'valid_during_from': ['d'], 'valid_during_to': [None]}),
                   run / 'core' / 'organization.parquet')
    assert problems(run) == ['core.organization: sha256 does not match the file']
    assert problems(run, files=False) == []          # the manifest alone is still well formed


def test_a_column_without_a_sensitivity_class_fails(tmp_path):
    run, m = make_run(tmp_path)
    del m['schemas']['core']['tables']['organization']['columns'][1]['sensitivity_class']
    rewrite(run, m)
    assert problems(run) == ['core.organization.name: no sensitivity class from security/sensitivity/register.csv']


def test_file_columns_must_match_the_manifest(tmp_path):
    run, m = make_run(tmp_path)
    cols = m['schemas']['core']['tables']['organization']['columns']
    cols.pop(1)
    m['schemas']['core']['schema_hash'] = schema_hash(m['schemas']['core']['tables'])
    rewrite(run, m)
    assert problems(run) == ['core.organization: the file columns differ from the manifest']


def test_a_range_needs_its_from_and_to_columns(tmp_path):
    run, m = make_run(tmp_path)
    m['schemas']['core']['tables']['organization']['columns'][2]['columns'] = ['valid_during']
    rewrite(run, m)
    assert problems(run) == ['core.organization.valid_during: file columns must be valid_during_from, valid_during_to']


def test_rows_paths_versions_and_schemas_are_checked(tmp_path):
    run, m = make_run(tmp_path)
    e = m['schemas']['core']['tables']['organization']
    e['rows'], e['file'], e['primary_key'] = 3, '../x.parquet', ['nope']
    m['contract_version'], m['as_of'] = 2, 'soon'
    m['schemas']['payroll'] = {'source': 's', 'tables': {}}
    rewrite(run, m)
    got = problems(run)
    assert 'contract_version must be 1' in got and 'as_of must be a date, YYYY-MM-DD' in got
    assert "schema 'payroll' is not one of core, hr, finance, psa" in got
    assert 'core.organization: file must be core/organization.parquet' in got
    assert 'core.organization: primary_key must name columns of the table' in got
    with pytest.raises(ContractError):
        validate(run)


def test_the_row_count_is_read_from_the_file(tmp_path):
    run, m = make_run(tmp_path)
    m['schemas']['core']['tables']['organization']['rows'] = 5
    rewrite(run, m)
    assert problems(run) == ['core.organization: the file holds 2 rows, the manifest says 5']


def test_the_cli_names_no_values(tmp_path):
    run, m = make_run(tmp_path)
    m['schemas']['core']['tables']['organization']['rows'] = 5
    rewrite(run, m)
    r = subprocess.run([sys.executable, '-m', 'staging.validate', str(run)], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 1 and 'manifest says 5' in r.stderr and "'x'" not in r.stderr


@pytest.mark.skipif(not os.environ.get('STAGING_RUN'), reason='set STAGING_RUN to a staging run (staging/fixture/build.sh)')
def test_the_fixture_run_meets_the_contract():
    assert problems(os.environ['STAGING_RUN']) == []


def test_nulls_unknown_classes_impossible_dates_links_and_bad_files_fail(tmp_path):
    run, m = make_run(tmp_path)
    m['run_id'], m['as_of'] = None, '2026-99-99'
    cols = m['schemas']['core']['tables']['organization']['columns']
    cols[0]['sensitivity_class'], cols[1]['pg_type'] = 'bogus', None
    rewrite(run, m)
    got = problems(run)
    assert 'run_id must be letters, digits and . _ -' in got and 'as_of must be a date, YYYY-MM-DD' in got
    assert 'core.organization.id: no sensitivity class from security/sensitivity/register.csv' in got
    assert 'core.organization: a column needs a plain name and its Postgres type' in got
    run, m = make_run(tmp_path / 'link')
    outside = tmp_path / 'outside.parquet'
    (run / 'core' / 'organization.parquet').rename(outside)
    (run / 'core' / 'organization.parquet').symlink_to(outside)
    assert problems(run) == ['core.organization: core/organization.parquet points outside the run']
    run, m = make_run(tmp_path / 'junk')
    f = run / 'core' / 'organization.parquet'
    f.write_bytes(b'not parquet')
    m['schemas']['core']['tables']['organization']['sha256'] = hashlib.sha256(b'not parquet').hexdigest()
    rewrite(run, m)
    assert problems(run) == ['core.organization: core/organization.parquet is not a readable Parquet file']
