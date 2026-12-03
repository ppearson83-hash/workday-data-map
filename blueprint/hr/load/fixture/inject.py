"""HR-008 synthetic fixture: add two rows to a staging run that a real extract can carry and the core must refuse,
so the loader's rejects file and the reconciliation's reject count have something to show.

  - an employment (worker W-REJECT-1) whose person is not in the extract
  - a person (P-REJECT-2) with no Workday id in external_ref

Rewrites the two Parquet files with the same schema and updates their rows and sha256 in manifest.json.
    python3 blueprint/hr/load/fixture/inject.py <staging run>
"""
import hashlib
import json
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

EMPLOYMENT_ID = '0e000000-0000-4000-8000-00000000e001'
MISSING_PERSON = '0e000000-0000-4000-8000-00000000f001'
PERSON_ID = '0e000000-0000-4000-8000-00000000e002'


def add(run: Path, manifest: dict, table: str, extra: dict):
    entry = manifest['schemas']['core']['tables'][table]
    path = run / entry['file']
    t = pq.read_table(path)
    row = {c: extra.get(c) for c in t.column_names}
    t = pa.concat_tables([t, pa.Table.from_pylist([row], schema=t.schema)])
    pq.write_table(t, path)
    entry['rows'] = t.num_rows
    entry['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()


def main(run: Path):
    manifest = json.loads((run / 'manifest.json').read_text())
    import datetime as dt
    add(run, manifest, 'employment', {'id': EMPLOYMENT_ID, 'person_id': MISSING_PERSON, 'worker_number': 'W-REJECT-1',
                                      'worker_type': 'employee', 'status': 'active', 'hire_date': dt.date(2024, 1, 1),
                                      'is_primary': True})
    add(run, manifest, 'external_ref', {'system': 'workday', 'object': 'employment',
                                        'external_id': hashlib.md5(b'wd:employment:reject-1').hexdigest(),
                                        'internal_id': EMPLOYMENT_ID})
    add(run, manifest, 'person', {'id': PERSON_ID, 'public_id': 'P-REJECT-2', 'preferred_name': 'Reject Two',
                                  'legal_name': '{"given": "Reject", "family": "Two"}'})
    (run / 'manifest.json').write_text(json.dumps(manifest, indent=1, sort_keys=True) + '\n')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
