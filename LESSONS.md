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

## MCP server
- A stateless Streamable HTTP MCP server is just JSON-RPC over POST: answer `initialize`, `tools/list`, `tools/call`, `ping`; return 202 with no body for notifications and 405 for GET (no SSE). The official SDK client connects to that fine, so no SDK dependency is needed server-side.
- Ship the map to the function as one gzipped JSON bundle (about 1.3 MB, loads in about 0.1 s, about 50 MB heap) and list it in `vercel.json` `functions.includeFiles`; no DuckDB in the function.
- Page by bytes as well as by row count: a 380-column table fits about 45 rows in 20 KB.
- psa_chain.csv op ids that are REST paths or outdated SOAP names (e.g. `projects.POST_projects`, `Revenue_Management.Put_Customer_Contract`) don't resolve to the operation catalogue; they keep `op_id` null and an `inferred` op hop.
- DuckDB 2.0 Python relations have no `fetchone()`; use `.fetchall()[0][0]`.
