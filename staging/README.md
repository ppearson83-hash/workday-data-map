# Staging: the hub between sources and targets (INT-029)

Every migration or analytics target reads one thing: a **staging run**, the blueprint tables written as files.
Source extractors (Workday today) write it; target adapters (Business Central in `migrate/`, Microsoft Fabric in
`fabric/`) read it and never talk to the source.

```
<run>/manifest.json
<run>/<schema>/<table>.parquet      schema = core | hr | finance | psa
```

## Contract (version 1)

- **Tables and columns are the blueprint's own**: `blueprint/core/migrations` and `blueprint/{hr,finance,psa}/schema.sql`,
  same names. Only base tables; `core_schema_migration` is left out, as is `core_log.may_read` (the SEC-008 read logger's cache).
- **Types**: range columns (`daterange`, `tstzrange`) become `<col>_from` and `<col>_to` (upper bound exclusive,
  null = open); uuid is text; jsonb, json and arrays are JSON text; numeric is decimal(38, scale).
- **Rows** are sorted by primary key, so the same database gives the same bytes.
- **manifest.json** holds `contract_version`, `run_id`, `as_of`, and per schema its `source`, a `schema_hash` (table
  and column names and Postgres types) and per table: `file`, `rows`, `sha256`, `primary_key`, `source` (the query
  or capture it came from) and per column the Postgres type, the file columns it became and its
  `sensitivity_class` from `security/sensitivity/register.csv`. A target checks `sha256` and `rows` before it loads.

## Checking a run (INT-029)

```bash
python3 -m staging.validate <run dir>     # exits 1 and lists every problem, naming tables and columns, never values
```

`staging/validate.py` is the one written check of this contract. Every reader that loads a run calls `validate(run)` first:
the migration framework's exporter (`migrate/stage/export.py`), the Fabric build (`fabric/build.py`), the HR loader
and the finance accounts loader. It checks the manifest's version, run id, date and schemas; each schema's
`schema_hash`; each table's path, row count, sha256 and primary key; every column's type, file columns and sensitivity
class; and that each Parquet file holds exactly the rows and columns the manifest says. The `fabric` workflow runs it
on the synthetic run, and `staging/tests/test_validate.py` breaks a run one way at a time.

## Writing a run

```bash
python3 -m staging.writer --schema core --run-id <id> --out <dir> --source <what it came from> [--as-of YYYY-MM-DD] -d <db>
```

Run it once per schema into the same folder; the manifest collects them.

## The synthetic fixture

`staging/fixture/build.sh <out> -d <empty db>` writes run `demo-seed` with every blueprint area (137 tables):
core, HR and PSA from one database (core seed, HR schema with no seed yet, PSA migrations and seed, then
`staging/fixture/extra.sql`: dates of birth and role assignments, all fictional), and Finance from a second database
`<db>_finance` that the script creates, because the Finance seed brings its own company and cost centres. The writer
reads PSA from the `psa` Postgres schema (`NAMESPACE` in writer.py) and the rest from `public`.
It is deterministic (load-time stamps are pinned to `as_of`) and **generated, never committed**: CI builds it in the
`fabric` workflow and uploads it as the `staging-demo-seed` artifact. Tests read it through `STAGING_RUN`.

## Rules

- What is staged, its keys and Workday sources, the private store and the shared reconciliation report:
  `staging/ENTITIES.md` (INT-023).
- A staging run built from tenant data never goes in this repository (SEC-003). It lives in the private store,
  `<WDMAP_SNAPSHOT_DIR>/staging/<run id>` (`python3 -m staging.location store-dir <run id>`); the writer and the
  readers refuse a tenant run inside the repository, a git work tree or a `public/` folder.
- Adapters only read the folder. Anything a target needs that staging lacks is a change to the blueprint schema
  (with its register rows), not a side channel to the source.
