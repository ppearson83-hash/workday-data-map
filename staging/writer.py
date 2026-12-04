"""Write one staging run: every base table of a blueprint schema in Postgres to Parquet, plus manifest.json (INT-029).

Staging is the hub between source extractors (Workday today) and target adapters (Business Central in migrate/,
Microsoft Fabric in fabric/). An adapter only ever reads a staging folder; it never talks to the source.

    python3 -m staging.writer --schema core --run-id demo-seed --out /tmp/staging/demo-seed \
        --source synthetic:blueprint/core/seed/seed.sql [--as-of 2026-12-01] [--pin-after 2026-12-02T09:00:00Z] [psql args...]

Layout: <out>/<schema>/<table>.parquet and <out>/manifest.json. A second call with another --schema adds to the same
manifest. Type rules (so every target reads the same thing):
  - range columns (daterange, tstzrange) become two columns <col>_from and <col>_to, upper bound exclusive, null = open;
    an empty range becomes from = to = 1970-01-01 (zero length, so it is never current); a range with an inclusive
    upper or exclusive lower bound is refused (blueprint ranges are all [) )
  - uuid -> string, jsonb/json/arrays -> JSON text, numeric -> decimal128(38, scale) (scale 6 when unconstrained)
  - rows are sorted by primary key (or every column), so the same database gives the same bytes
  - only the tables the chosen schema owns (CREATE TABLE in its SQL, read by security/sensitivity/columns.py)
--pin-after replaces any timestamp at or after that instant with --as-of midnight UTC. Use it only for synthetic
fixtures, whose load-time stamps (created_at = now()) would otherwise change every run.

A run from tenant data (any --source not starting synthetic:) is refused inside the repository, a git work tree or
a public/ folder (SEC-003, INT-023): keep it in the private store, python3 -m staging.location store-dir <run id>.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import decimal
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'security/sensitivity'))
from columns import all_columns  # noqa: E402
CONTRACT_VERSION = 1
SKIP_TABLES = {'core_schema_migration',  # migration bookkeeping, not part of the model
               'aggregate_noise_key',  # SEC-050: the noise key never leaves the database
               'environment_gate', 'gate_evidence', 'gate_writing'}  # SEC-014: about this database, not the model
REGISTER = ROOT / 'security/sensitivity/register.csv'
NAMESPACE = {'psa': 'psa'}  # Postgres schema each blueprint area lives in; the rest share public with core


def psql_json(sql: str, psql_args: list[str]) -> list:
    out = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *psql_args, '-c', sql],
                         check=True, capture_output=True, text=True).stdout.strip()
    # parse_float keeps numeric digits exact (a float would round anything past ~15 significant digits)
    return json.loads(out, parse_float=decimal.Decimal) if out else []


def tables(psql_args, ns='public'):
    return psql_json(f"""select coalesce(json_agg(c.relname order by c.relname), '[]') from pg_class c
        join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = '{ns}' and c.relkind in ('r', 'p') and not c.relispartition""", psql_args)


def columns(table, psql_args, ns='public'):
    return psql_json(f"""select coalesce(json_agg(json_build_object('name', column_name, 'udt', udt_name,
        'type', data_type, 'scale', numeric_scale, 'nullable', is_nullable = 'YES') order by ordinal_position), '[]')
        from information_schema.columns where table_schema = '{ns}' and table_name = '{table}'""", psql_args)


def primary_key(table, psql_args, ns='public'):
    return psql_json(f"""select coalesce(json_agg(a.attname order by k.ord), '[]') from pg_index i
        cross join lateral unnest(i.indkey) with ordinality k(attnum, ord)
        join pg_attribute a on a.attrelid = i.indrelid and a.attnum = k.attnum
        where i.indrelid = '{ns}.{table}'::regclass and i.indisprimary""", psql_args)


def arrow_fields(col):
    """(select expressions, arrow fields) for one Postgres column."""
    n, udt, typ = col['name'], col['udt'], col['type']
    q = f'"{n}"'
    if udt in ('daterange', 'tsrange', 'tstzrange', 'int4range', 'int8range', 'numrange'):
        inner = {'daterange': pa.date32(), 'tsrange': pa.timestamp('us'), 'tstzrange': pa.timestamp('us', tz='UTC'),
                 'int4range': pa.int32(), 'int8range': pa.int64(), 'numrange': pa.decimal128(38, 6)}[udt]
        empty = "'1970-01-01'" + ('::date' if udt == 'daterange' else '::timestamptz') if udt in ('daterange', 'tstzrange', 'tsrange') else None
        lo, hi = f'lower({q})', f'upper({q})'
        if empty:
            lo = f'case when isempty({q}) then {empty} else lower({q}) end'
            hi = f'case when isempty({q}) then {empty} else upper({q}) end'
        return ([f'{lo} as "{n}_from"', f'{hi} as "{n}_to"'],
                [pa.field(f'{n}_from', inner), pa.field(f'{n}_to', inner)])
    simple = {'uuid': pa.string(), 'text': pa.string(), 'varchar': pa.string(), 'bpchar': pa.string(),
              'citext': pa.string(), 'bool': pa.bool_(), 'int2': pa.int16(), 'int4': pa.int32(), 'int8': pa.int64(),
              'float4': pa.float32(), 'float8': pa.float64(), 'date': pa.date32(),
              'timestamp': pa.timestamp('us'), 'timestamptz': pa.timestamp('us', tz='UTC')}
    if udt in simple:
        expr = f'{q}::text' if udt == 'uuid' else q
        return [f'{expr} as {q}'], [pa.field(n, simple[udt])]
    if udt == 'numeric':
        scale = col['scale'] if col['scale'] is not None else 6
        return [f'{q} as {q}'], [pa.field(n, pa.decimal128(38, scale))]
    # jsonb, json, arrays, enums, intervals, vectors and anything else: JSON text
    return [f'to_jsonb({q})::text as {q}'], [pa.field(n, pa.string())]


def convert(value, field: pa.Field, pin_after, pin_to):
    if value is None:
        return None
    t = field.type
    if pa.types.is_date32(t):
        return dt.date.fromisoformat(value)
    if pa.types.is_timestamp(t):
        v = dt.datetime.fromisoformat(value)
        if t.tz and v.tzinfo is None:
            v = v.replace(tzinfo=dt.timezone.utc)
        if pin_after is not None and v.tzinfo is not None and v >= pin_after:
            v = pin_to
        return v
    if pa.types.is_floating(t):
        return float(value)
    if pa.types.is_decimal(t):
        return decimal.Decimal(str(value)).quantize(decimal.Decimal(1).scaleb(-t.scale))
    return value


def sensitivity(area: str) -> dict:
    out = {}
    if REGISTER.exists():
        with REGISTER.open(newline='') as f:
            for r in csv.DictReader(f):
                if r['area'] == area:
                    out[(r['table'], r['column'])] = r['sensitivity_class']
    return out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def owned_tables(schema):
    return {t for area, _, t, _ in all_columns() if area == schema}


def check_bounds(t, cols, psql_args, ns='public'):
    for c in cols:
        if c['udt'].endswith('range'):
            n = f'"{c["name"]}"'
            bad = psql_json(f'select count(*) from "{ns}"."{t}" where not isempty({n}) and '
                            f'((lower({n}) is not null and not lower_inc({n})) or upper_inc({n}))', psql_args)
            if bad:
                sys.exit(f'{t}.{c["name"]}: {bad} rows have a range that is not [from, to); the contract cannot carry them')


def write_schema(schema, out: Path, psql_args, source, pin_after=None, pin_to=None):
    classes = sensitivity(schema)
    entries = {}
    owned = owned_tables(schema)
    ns = NAMESPACE.get(schema, 'public')
    (out / schema).mkdir(parents=True, exist_ok=True)
    for t in tables(psql_args, ns):
        if t in SKIP_TABLES or t not in owned:
            continue
        cols = columns(t, psql_args, ns)
        check_bounds(t, cols, psql_args, ns)
        exprs, fields, col_meta = [], [], []
        for c in cols:
            e, f = arrow_fields(c)
            exprs += e; fields += f
            col_meta.append({'name': c['name'], 'pg_type': c['udt'], 'columns': [x.name for x in f],
                             'sensitivity_class': classes.get((t, c['name']))})
        pk = primary_key(t, psql_args, ns) or [c['name'] for c in cols if c['udt'] not in ('jsonb', 'json')]
        order = ', '.join(f'"{k}"' for k in pk) or '1'
        rows = psql_json(f'select coalesce(json_agg(r), \'[]\') from (select {", ".join(exprs)} from "{ns}"."{t}" '
                         f'order by {order}) r', psql_args)
        schema_ = pa.schema(fields)
        data = {f.name: [convert(r.get(f.name), f, pin_after, pin_to) for r in rows] for f in fields}
        table = pa.Table.from_pydict(data, schema=schema_)
        path = out / schema / f'{t}.parquet'
        pq.write_table(table, path, compression='zstd', write_statistics=True)
        entries[t] = {'file': f'{schema}/{t}.parquet', 'rows': table.num_rows, 'sha256': sha256(path),
                      'primary_key': pk, 'source': source, 'columns': col_meta}
    return entries


def schema_hash(entries: dict) -> str:
    shape = {t: [(c['name'], c['pg_type']) for c in e['columns']] for t, e in sorted(entries.items())}
    return hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--schema', required=True, choices=['core', 'hr', 'finance', 'psa'])
    ap.add_argument('--run-id', required=True)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--source', required=True, help='what the rows came from, e.g. synthetic:blueprint/core/seed/seed.sql '
                    'or workday:capture/<run> (one value for every table; an extractor may edit per-table sources)')
    ap.add_argument('--as-of', default=dt.date.today().isoformat())
    ap.add_argument('--pin-after', help='ISO instant: timestamps at or after it become --as-of (synthetic fixtures only)')
    args, psql_args = ap.parse_known_args(argv)
    pin_after = dt.datetime.fromisoformat(args.pin_after.replace('Z', '+00:00')) if args.pin_after else None
    pin_to = dt.datetime.fromisoformat(args.as_of).replace(tzinfo=dt.timezone.utc)
    # INT-023: a run from tenant data is written only to the private store, never into the repository or public/.
    sys.path.insert(0, str(ROOT))   # also when run as a script, not with -m
    from staging.location import LocationError, manifest_sources, require_private
    try:
        require_private(args.out, [*manifest_sources(args.out), args.source])
    except LocationError as e:
        sys.exit(f'staging: {e}')
    args.out.mkdir(parents=True, exist_ok=True)
    mpath = args.out / 'manifest.json'
    manifest = json.loads(mpath.read_text()) if mpath.exists() else {
        'contract_version': CONTRACT_VERSION, 'run_id': args.run_id, 'as_of': args.as_of, 'schemas': {}}
    if manifest['run_id'] != args.run_id:
        sys.exit(f'{mpath} belongs to run {manifest["run_id"]}, not {args.run_id}')
    entries = write_schema(args.schema, args.out, psql_args, args.source, pin_after, pin_to)
    manifest['schemas'][args.schema] = {'source': args.source, 'schema_hash': schema_hash(entries), 'tables': entries}
    mpath.write_text(json.dumps(manifest, indent=1, sort_keys=True) + '\n')
    print(f'{args.schema}: {len(entries)} tables, {sum(e["rows"] for e in entries.values())} rows -> {args.out}')


if __name__ == '__main__':
    main()
