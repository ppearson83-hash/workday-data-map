"""INT-029: the staging run that staging/fixture/build.sh writes. Needs STAGING_RUN (CI sets it); skips without."""
import csv
import hashlib
import json
import os
from pathlib import Path

import pyarrow.parquet as pq
import pytest

ROOT = Path(__file__).resolve().parents[2]
RUN = Path(os.environ['STAGING_RUN']) if os.environ.get('STAGING_RUN') else None
pytestmark = pytest.mark.skipif(RUN is None, reason='set STAGING_RUN to a staging run folder (staging/fixture/build.sh)')


@pytest.fixture(scope='module')
def manifest():
    return json.loads((RUN / 'manifest.json').read_text())


def test_manifest_shape(manifest):
    assert manifest['contract_version'] == 1 and manifest['run_id'] == 'demo-seed'
    core = manifest['schemas']['core']
    assert core['source'].startswith('synthetic:')
    assert len(core['schema_hash']) == 64
    assert 'core_schema_migration' not in core['tables']


def test_every_file_matches_its_hash_and_row_count(manifest):
    for schema, s in manifest['schemas'].items():
        for t, e in s['tables'].items():
            path = RUN / e['file']
            assert hashlib.sha256(path.read_bytes()).hexdigest() == e['sha256'], t
            assert pq.read_metadata(path).num_rows == e['rows'], t


def test_row_counts_match_the_seed(manifest):
    # The PSA seed adds its consultants, practice and customer to core tables, so the core seed's counts are a floor.
    tables = manifest['schemas']['core']['tables']
    with (ROOT / 'blueprint/core/seed/expected_counts.csv').open() as f:
        for r in csv.reader(f):
            if r and r[0] in tables:
                assert tables[r[0]]['rows'] >= int(r[1]), r[0]
    psa = manifest['schemas']['psa']['tables']
    with (ROOT / 'blueprint/psa/seed/expected_counts.csv').open() as f:
        for r in csv.reader(f):
            if r and r[0] in psa:
                assert psa[r[0]]['rows'] == int(r[1]), r[0]


def test_every_area_is_in_the_run(manifest):
    import sys
    sys.path.insert(0, str(ROOT / 'security/sensitivity'))
    from columns import all_columns
    owned = {}
    for area, _, t, _ in all_columns():
        owned.setdefault(area, set()).add(t)
    for area, names in owned.items():
        # core_log.may_read is the read logger's per-statement cache (SEC-008), in its own schema and not data;
        # aggregate_noise_key (SEC-050) never leaves the database; the SEC-014 gate tables describe the database itself.
        assert set(manifest['schemas'][area]['tables']) == names - {'core_schema_migration', 'may_read', 'aggregate_noise_key', 'environment_gate', 'gate_evidence', 'gate_writing'}, area
    assert manifest['schemas']['finance']['tables']['ledger_account']['rows'] > 0


def test_ranges_are_split_and_every_column_has_a_class(manifest):
    tables = manifest['schemas']['core']['tables']
    cols = {c['name']: c for c in tables['assignment']['columns']}
    assert cols['valid_during']['columns'] == ['valid_during_from', 'valid_during_to']
    names = pq.read_schema(RUN / tables['assignment']['file']).names
    assert 'valid_during_from' in names and 'valid_during' not in names
    missing = [f'{t}.{c["name"]}' for t, e in tables.items() for c in e['columns'] if not c['sensitivity_class']]
    assert not missing, f'columns without a sensitivity class: {missing}'


def test_load_time_stamps_are_pinned(manifest):
    t = pq.read_table(RUN / manifest['schemas']['core']['tables']['person']['file'])
    assert {v.as_py().date().isoformat() for v in t.column('created_at')} == {manifest['as_of']}


def test_conversion_keeps_numeric_digits_and_floats():
    import decimal
    import json as _json
    import sys
    import pyarrow as pa
    sys.path.insert(0, str(ROOT))
    from staging.writer import convert
    v = _json.loads('[12345678901234567.123456]', parse_float=decimal.Decimal)[0]
    assert convert(v, pa.field('x', pa.decimal128(38, 6)), None, None) == decimal.Decimal('12345678901234567.123456')
    assert convert(decimal.Decimal('1.5'), pa.field('x', pa.float64()), None, None) == 1.5


def test_writer_only_takes_the_schemas_own_tables():
    import sys
    sys.path.insert(0, str(ROOT))
    from staging.writer import owned_tables
    core, hr = owned_tables('core'), owned_tables('hr')
    assert 'person' in core and 'person' not in hr and not core & hr
