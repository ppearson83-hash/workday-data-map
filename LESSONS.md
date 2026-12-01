# Lessons learned

Short, practical notes so we don't relearn things. Newest at the bottom of each section.

## Workday catalog export (Data Cloud "Core Workday Catalog" xlsx)
- Headers are on row 3 (`pd.read_excel(..., header=2)`). Sheet1 only.
- Multi-valued cells (domains, reference tables) are separated by blank lines (`\n\n`), not commas.
- `Key` values: `PK`, `FK` (single), `FK[]` (multi-valued, data type `ARRAY(BIGINT)`). Exactly one PK per table (1,250).
- An FK with several reference tables is polymorphic (e.g. a worktag that can point at many objects).
- "Public Reporting Items", "Audits: Workday Support" and "Internal Requests (public)" are on hundreds of tables; ignore them when classifying.
- Catalog has tables, fields, FKs and security domains, but no business process definitions and no security group to domain policies. Those live in the tenant.
- Student/academic objects are ~25% of tables; filter them out for HR/Finance/PSA work.

- The API operation source (3,362 rows) is the 4,571-tool Workday MCP catalogue minus Core Implementation Service and the student/academic segments (1,209 tools). Tests assert 3,362 and the reconciliation to 4,571.
- openpyxl `read_only=True` sees only the first cell of header row 3 in this export; load it normally.

## DuckDB
- `table` and `column` are reserved words; name columns `table_name` / `column_name` to avoid quoting everywhere.
- `GROUP BY ALL` only groups the SELECT list; anything in ORDER BY must be aggregated (e.g. `max(t.inbound)`).
- `sum()` of ints returns HUGEINT, which arrives in JS as a weird object; cast `::int` in SQL.
- DuckDB-WASM reads Parquet via an extension downloaded from extensions.duckdb.org at first use. If that host is blocked (corporate proxy, our build sandbox), Parquet fails with a network error and can leave the worker in a bad state. We keep Arrow IPC copies and fall back to `insertArrowFromIPCStream`, which needs no extension.
- Arrow IPC from pyarrow must be written uncompressed; the JS Arrow reader doesn't support compressed IPC buffers.

## Workday MCP
- `search_tools` with no segment and `limit` 1500 pages through the whole catalog fast (4,571 tools); per-segment paging is slower.
- Tool names are `<segment_slug>_<verb>_<object>` (SOAP-derived) or `<verb>_<object>` (REST). Strip the segment prefix and verb, then match the object (singularised) to a table name. About 57% of operations map to a catalog table this way.

## Environment / hosting
- This cloud session can't create GitHub repos via API; create via the GitHub web page in the user's Chrome, then attach with add_repo.
- cdn.jsdelivr.net is blocked in the build sandbox; tests route jsdelivr URLs to local node_modules via Playwright `page.route`.

## Reproducibility
- With requirements.lock pins (pandas 3.1.2, pyarrow 26.0.1) Parquet and Arrow output is byte-identical across rebuilds, so CI can `git diff --exit-code data/`. A different pyarrow/pandas version changes bytes (pandas metadata) but not content; rebuild and commit data/ when bumping pins.
- Keep data/manifest.json free of timestamps and git commit ids, or every rebuild drifts. It records a hash of the pipeline code instead; `git log -- pipeline requirements.lock` finds the commit.
- The drift check really depends on the lock: running pipeline/run.sh with pandas 3.0.5 instead of 3.1.2 changes every Parquet sha256. Always rebuild in a venv from requirements.lock (run.sh uses .venv/bin/python if it exists).
- requirements.lock is part of the pipeline code hash, so adding a package (even a test-only one) changes data/manifest.json; rebuild in the pinned env and commit both.
