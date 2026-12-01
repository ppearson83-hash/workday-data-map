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

## Integration engine (engine/)
- Core catalog has no pay result lines, UK auto-enrolment status or benefit election detail: tables like `payroll_result`, `retirement_savings_election` hold only id + name. A lookup table with only id/name means "not modelled"; flag a gap, don't map to something that sounds right.
- Several worker FKs can point at the same table (e.g. `address` from candidate and home address). Walk home/primary/current first, and take the security domain from the FK on Worker, not the target column (which is often just Public Reporting Items).
- Look-alike worker columns are wrong data: `legal_first_name`/`email_address` are candidate fields, `ssn` is masked; use `legal_name_*`, `email_primary_work`, `social_security_number`. Most job data lives on `position` via `worker.position`.
- Delta is what separates cheap patterns from the rest: EIB/RaaS have no real change detection; Core Connectors and PECI do. Delivered connectors emit Workday XML, so almost every supplier layout also needs an XSLT step.
- Keep the transform vocabulary tiny and twinned (Python + XSLT 1.0) and test them byte for byte; libxslt (lxml) runs here, Workday's Saxon runs 1.0 stylesheets too.
- papdis.org / plsa.co.uk and provider CDNs refuse the cloud proxy; a public copy of the PAPDIS 1.1 PDF is on pensionsync's help centre. Provider PDFs describe their own deviations, not the standard.
