"""INT-029: the one validator for the staging contract (version 1, staging/README.md).

Every reader of a staging run calls validate() before it loads anything, so the writer, the migration framework
(migrate/), the blueprint loaders and the Fabric build all hold runs to the same written contract:

  manifest      contract_version 1; run_id a plain id; as_of a date; schemas only core, hr, finance, psa
  each schema   a source label; a schema_hash equal to the hash of its tables' column names and Postgres types
  each table    a file inside the run at <schema>/<table>.parquet; its sha256 and row count as the manifest says; its
                Parquet columns exactly the file columns the manifest lists, in order; a primary key naming columns
                the table has; every column with its Postgres type, its file columns and a sensitivity class
                (a range column becomes <col>_from and <col>_to)

    python3 -m staging.validate <run dir>      exits 1 and lists every problem; prints a one-line summary when valid

Problems name the schema, table and column only, never a value (safe for public CI logs).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

import pyarrow.parquet as pq

CONTRACT_VERSION = 1
SCHEMAS = ('core', 'hr', 'finance', 'psa')
RUN_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,80}')
DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
NAME = re.compile(r'[a-z_][a-z0-9_]{0,62}')
# The classes security/sensitivity/check_register.py allows (SEC-004).
CLASSES = ('public', 'internal', 'contact', 'employment', 'statutory', 'compensation', 'bank', 'special_category', 'gov_id')
RANGES = ('daterange', 'tstzrange', 'tsrange', 'int4range', 'int8range', 'numrange')


class ContractError(ValueError):
    """The run does not meet the staging contract. The message lists every problem."""


def schema_hash(tables: dict) -> str:
    """The same hash staging/writer.py writes: table and column names and Postgres types."""
    shape = {t: [(c['name'], c['pg_type']) for c in e['columns']] for t, e in sorted(tables.items())}
    return hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _table(run: Path, schema: str, t: str, e, files: bool) -> list[str]:
    where, p = f'{schema}.{t}', []
    if not NAME.fullmatch(t):
        return [f'{schema}: table name {t[:40]!r} is not a plain lower-case name']
    if not isinstance(e, dict):
        return [f'{where}: the entry is not an object']
    if e.get('file') != f'{schema}/{t}.parquet':
        p.append(f'{where}: file must be {schema}/{t}.parquet')
    if not isinstance(e.get('rows'), int) or isinstance(e.get('rows'), bool) or e['rows'] < 0:
        p.append(f'{where}: rows must be a whole number')
    if not re.fullmatch(r'[0-9a-f]{64}', str(e.get('sha256', ''))):
        p.append(f'{where}: sha256 must be 64 lowercase hex characters')
    if not isinstance(e.get('source'), str) or not e['source'].strip():
        p.append(f'{where}: source is missing')
    cols = e.get('columns')
    if not isinstance(cols, list) or not cols:
        return p + [f'{where}: columns must list every column']
    names, file_cols = [], []
    for c in cols:
        if not isinstance(c, dict) or not isinstance(c.get('name'), str) or not NAME.fullmatch(c['name']) \
                or not isinstance(c.get('pg_type'), str) or not c['pg_type'].strip():
            p.append(f'{where}: a column needs a plain name and its Postgres type')
            continue
        n = c['name']
        names.append(n)
        want = [f'{n}_from', f'{n}_to'] if c['pg_type'] in RANGES else [n]
        if c.get('columns') != want:
            p.append(f'{where}.{n}: file columns must be {", ".join(want)}')
        file_cols += want
        if c.get('sensitivity_class') not in CLASSES:
            p.append(f'{where}.{n}: no sensitivity class from security/sensitivity/register.csv')
    if len(set(names)) != len(names):
        p.append(f'{where}: a column is listed twice')
    pk = e.get('primary_key')
    if not isinstance(pk, list) or not pk or any(k not in names for k in pk):
        p.append(f'{where}: primary_key must name columns of the table')
    if not files or p:
        return p
    path = run / e['file']
    if not path.is_file():
        return p + [f'{where}: {e["file"]} is missing']
    if not path.resolve().is_relative_to(run.resolve()):
        return p + [f'{where}: {e["file"]} points outside the run']
    if _sha256(path) != e['sha256']:
        return p + [f'{where}: sha256 does not match the file']
    try:
        meta = pq.read_metadata(path)
    except Exception:   # noqa: BLE001 - any unreadable file is a contract problem, never a traceback
        return p + [f'{where}: {e["file"]} is not a readable Parquet file']
    if meta.num_rows != e['rows']:
        p.append(f'{where}: the file holds {meta.num_rows} rows, the manifest says {e["rows"]}')
    if list(meta.schema.names) != file_cols:
        p.append(f'{where}: the file columns differ from the manifest')
    return p


def problems(run, files: bool = True) -> list[str]:
    """Every way the run at <run> breaks the contract; empty when it meets it. files=False checks the manifest only."""
    return _check(run, files)[0]


def _day(v) -> bool:
    if not isinstance(v, str) or not DAY.fullmatch(v):
        return False
    try:
        datetime.date.fromisoformat(v)
        return True
    except ValueError:
        return False


def _check(run, files: bool):
    """(problems, the manifest exactly as checked)."""
    run = Path(run)
    mpath = run / 'manifest.json'
    try:
        m = json.loads(mpath.read_text())
    except FileNotFoundError:
        return ['manifest.json is missing'], None
    except (ValueError, UnicodeDecodeError):
        return ['manifest.json is not JSON'], None
    if not isinstance(m, dict):
        return ['manifest.json is not an object'], None
    p = []
    if m.get('contract_version') != CONTRACT_VERSION:
        p.append(f'contract_version must be {CONTRACT_VERSION}')
    if not isinstance(m.get('run_id'), str) or not RUN_ID.fullmatch(m['run_id']):
        p.append('run_id must be letters, digits and . _ -')
    if not _day(m.get('as_of')):
        p.append('as_of must be a date, YYYY-MM-DD')
    schemas = m.get('schemas')
    if not isinstance(schemas, dict) or not schemas:
        return p + ['schemas must hold at least one schema'], m
    for schema, s in sorted(schemas.items()):
        if schema not in SCHEMAS:
            p.append(f'schema {schema[:20]!r} is not one of {", ".join(SCHEMAS)}')
            continue
        if not isinstance(s, dict) or not isinstance(s.get('tables'), dict):
            p.append(f'{schema}: needs its tables')
            continue
        if not isinstance(s.get('source'), str) or not s['source'].strip():
            p.append(f'{schema}: source is missing')
        tp = []
        for t, e in sorted(s['tables'].items()):
            tp += _table(run, schema, t, e, files)
        p += tp
        if not tp and s.get('schema_hash') != schema_hash(s['tables']):
            p.append(f'{schema}: schema_hash does not match its tables and columns')
    return p, m


# MIGRATION RULE MIG-11 (migrate/PLAYBOOK.md)
def validate(run, files: bool = True) -> dict:
    """The manifest, when the run meets the contract; ContractError listing every problem otherwise."""
    p, m = _check(run, files)
    if p:
        raise ContractError(f'{Path(run).name}: the staging run breaks the contract:\n- ' + '\n- '.join(p))
    return m


def main(argv):
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[-3].strip(), file=sys.stderr)
        return 2
    try:
        m = validate(argv[0])
    except ContractError as e:
        print(f'staging: {e}', file=sys.stderr)
        return 1
    n = sum(len(s['tables']) for s in m['schemas'].values())
    print(f"staging: run {m['run_id']} meets contract {CONTRACT_VERSION}: {len(m['schemas'])} schema(s), {n} tables")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
