"""INT-029: read tables of a staging run for a target adapter.

    python3 migrate/stage/export.py <run_dir> <out.json> core.person core.employment ...

A target must not trust a file it has not checked: each table's row count and sha256 are compared with
manifest.json first (staging contract, version 1). The output holds records, so it never leaves the work folder.
"""
import hashlib
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from staging.location import LocationError, require_private_run  # noqa: E402
from staging.validate import ContractError, validate  # noqa: E402


def main(run_dir, out, *names):
    run = Path(run_dir)
    try:
        require_private_run(run)   # INT-023: a tenant run is read only from the private store
    except LocationError as e:
        sys.exit(f'staging: {e}')
    try:
        manifest = validate(run, files=False)   # the one contract check (INT-029); the files are checked below
    except ContractError as e:
        sys.exit(f'staging: {e}')
    result = {'run_id': manifest['run_id'], 'as_of': manifest['as_of'], 'tables': {}, 'manifest': {}}
    for name in names:
        schema, table = name.split('.')
        entry = manifest['schemas'][schema]['tables'][table]
        path = run / entry['file']
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        rows = pq.read_table(path).to_pylist()
        if digest != entry['sha256'] or len(rows) != entry['rows']:
            sys.exit(f'{name}: file does not match the manifest')
        result['tables'][name] = rows
        result['manifest'][name] = {'rows': entry['rows'], 'sha256': entry['sha256']}
    Path(out).write_text(json.dumps(result, default=str))


if __name__ == '__main__':
    main(*sys.argv[1:])
