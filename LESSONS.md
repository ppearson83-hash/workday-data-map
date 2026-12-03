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

## Knowledge bases (research threads)
- Each thread chose its own business-process ids; PSA and Finance ship `bp_aliases.csv` to map variants to canonical ids. Apply it before joining, and drop aliases whose canonical id is empty.
- HR used BP display names (`bp_type`); since MAP-017 every HR file has `bp_name` plus a canonical `bp_id`, so join on `bp_id` in every KB.
- HR `web_service_ops` was free text with notes ("verify)", "None direct"); it now holds only exact matches from `bp_op_links.csv`, and the text as written is in `web_service_ops_raw`.
- More DuckDB reserved words to avoid as aliases: `access`, `group` (quote as "group").

- Conforming a KB (MAP-017): fix the masters with an idempotent script (`python3 -m kb.conform hr psa`), never the snapshot, or the next `kb.refresh` undoes it. Back the masters up first; they are shared project files with no history.
- REST catalog tool names don't follow one pattern (`find_project`, `create_timeTracking_workers_workerTimeBlock`, `update_timeTracking_workers_worker_time_block`), so method+path to op_id needs a checked hand map on top of the `<verb>_<api>_<path>` guess.
- Renaming an op to its current name can make two chain rows identical (old `Put_Customer_Contract` row vs existing `Submit_Customer_Contract` row); dedupe keeping the higher confidence.
- A few catalog tool names carry a query string (`find_recruiting_prospects_resume_attachments?type=view_file`); they can't be a contract op_id, so they share the base op's id.
- The validator counted an unresolved `domain:` typed reference as an error although an unresolved domain_id is only a warning; typed refs now take their prefix's severity.

- Source and confidence (MAP-004): a tag with one value across a dataset says nothing. The MCP chain took the weakest hop and `table_to_bp` was hard-coded `inferred`, so all rows read `inferred`. Keep one source per hop and grade from the hops (kb/provenance.py). The table-to-process hop can use the KB's own `bp_object_map.csv` source.
- KB free-text sources mix origins (`workday_docs+catalog`, `docs/general knowledge`). Pick the origin that can state the fact (docs over catalog for a process link) and let an inferred part lower the confidence, not the source. The order is in kb/provenance.py.
- pipeline/scan_public.py flags any `source` value containing `tenant` (rule tenant_provenance). The contract value `tenant` on Finance BP-type rows needs its own clearance in pipeline/publish_clearances.json. Moving free text to a new column (`source_note`) needs its clearance moved too.
- Changing the KB-file contract would mean bumping CONTRACT_VERSION, which rewrites every snapshot manifest. Rules about published datasets go in their own contract section and leave the version alone.

## Tenant samples (kb/samples/)
- Demo-tenant example rows live in the private store (`tenant-captures/kb-samples-2026-12-02/`), not the repository (SEC-044); copy them to `kb/samples/` (gitignored) for local use; the explorer shows an Examples tab only when `kb/samples/index.json` is reachable, i.e. under `npm run local`.
- WQL via the live MCP: HR and setup sources (allWorkers, allPositions, companies, costCenters, ledgerAccounts...) query fine; Finance/PSA document sources (projects, customerInvoices, supplierInvoices, purchaseOrderLines, suppliers1, businessAssets...) return a generic "WQL error" even for `SELECT workdayID`, likely missing prompts or security on the signed-in account. Use tenant_soap_get Get_ operations for those instead.
- The catalog's `locations` source errors; `locationsUsedAsBusinessSite` works.
- SOAP Get_ for Finance/PSA objects mostly returns "The task submitted is not authorized" for the signed-in account. Only Resource_Management.Get_Expense_Reports returned rows (3, in `kb/samples/expense_report.json`). Grant domain Get access to the integration group (see the SOAP lesson in project memory) before expecting more.

- One chain dataset (MAP-007): data/chain.parquet is the bundle's chain rows (origin kb_chain) plus the process links the KBs give outside their chain files (origin process_link). process_tables and process_apis are rewritten as its distinct pairs, so they can't drift. That is why pipeline/run.sh runs mcp/build_bundle.py right after processes.py (the bundle reads no process_* file) and pipeline/chain.py next.
- The KBs' index.json chain counts are stale (PSA says 349, the file has 343 after kb.conform deduped rows; Finance says 2,225 vs 2,156). Test against kb_manifest.json rows, not index.json.
- A link from one KB to a process another KB tagged `tenant` must take the process hop from its own KB. Otherwise a PSA row inherits Finance's tenant tag and fails the MAP-004 rule.

## Environment / hosting
- This cloud session can't create GitHub repos via API; create via the GitHub web page in the user's Chrome, then attach with add_repo.
- Vercel: the Vercel connector was signed in to a different account than the one owning the GitHub repo, so it couldn't see the repo. The site is deployed from the owner's personal Vercel (Hobby plan) via vercel.com/new/import in Chrome, and auto-deploys on push to main. Hobby's login protection doesn't cover the production .vercel.app URL.
- (Before MAP-010) cdn.jsdelivr.net is blocked in the build sandbox. Since MAP-010 nothing loads from it: the .wasm is self-hosted gzipped.

## Integration engine (engine/)
- Core catalog has no pay result lines, UK auto-enrolment status or benefit election detail: tables like `payroll_result`, `retirement_savings_election` hold only id + name. A lookup table with only id/name means "not modelled"; flag a gap, don't map to something that sounds right.
- Several worker FKs can point at the same table (e.g. `address` from candidate and home address). Walk home/primary/current first, and take the security domain from the FK on Worker, not the target column (which is often just Public Reporting Items).
- Look-alike worker columns are wrong data: `legal_first_name`/`email_address` are candidate fields, `ssn` is masked; use `legal_name_*`, `email_primary_work`, `social_security_number`. Most job data lives on `position` via `worker.position`.
- Delta is what separates cheap patterns from the rest: EIB/RaaS have no real change detection; Core Connectors and PECI do. Delivered connectors emit Workday XML, so almost every supplier layout also needs an XSLT step.
- Keep the transform vocabulary tiny and twinned (Python + XSLT 1.0) and test them byte for byte; libxslt (lxml) runs here, Workday's Saxon runs 1.0 stylesheets too.
- papdis.org / plsa.co.uk and provider CDNs refuse the cloud proxy; a public copy of the PAPDIS 1.1 PDF is on pensionsync's help centre. Provider PDFs describe their own deviations, not the standard.
## Backlog loop (personas and product managers)
- Give every persona and PM agent one shared brief file plus a two-line role prompt; outputs then share a schema and merge with a script (`backlog/build_backlog.py`).
- Tell each PM what it owns and what neighbours own, or the same item appears in several areas (shared core schema and approvals inbox were each claimed twice in iteration 1).
- Personas reading both knowledge bases surface contradictions between them (agent identity, auto-approval, two `org_unit` definitions). Treat those as owner decisions, not backlog items to build.
- pyarrow and duckdb are not installed in fresh cloud sessions, so agents fall back to the catalog CSVs for counts; install them first if an agent needs to query `data/*.parquet`.

## MCP server
- A stateless Streamable HTTP MCP server is just JSON-RPC over POST: answer `initialize`, `tools/list`, `tools/call`, `ping`; return 202 with no body for notifications and 405 for GET (no SSE). The official SDK client connects to that fine, so no SDK dependency is needed server-side.
- Ship the map to the function as one gzipped JSON bundle (about 1.3 MB, loads in about 0.1 s, about 50 MB heap) and list it in `vercel.json` `functions.includeFiles`; no DuckDB in the function.
- Page by bytes as well as by row count: a 380-column table fits about 45 rows in 20 KB.
- psa_chain.csv op ids that were REST paths or outdated SOAP names (e.g. `projects.POST_projects`, `Revenue_Management.Put_Customer_Contract`) are now catalog op_ids (`Projects.create_projects_projects`, `Revenue_Management.Submit_Customer_Contract`); the 8 the catalog lacks keep `op_id` empty and the text in `op_candidate`.
- DuckDB 2.0 Python relations have no `fetchone()`; use `.fetchall()[0][0]`.

## Reproducibility
- With requirements.lock pins (pandas 3.1.2, pyarrow 26.0.1) Parquet and Arrow output is byte-identical across rebuilds, so CI can `git diff --exit-code data/`. A different pyarrow/pandas version changes bytes (pandas metadata) but not content; rebuild and commit data/ when bumping pins.
- Keep data/manifest.json free of timestamps and git commit ids, or every rebuild drifts. It records a hash of the pipeline code instead; `git log -- pipeline requirements.lock` finds the commit.
- The drift check really depends on the lock: running pipeline/run.sh with pandas 3.0.5 instead of 3.1.2 changes every Parquet sha256. Always rebuild in a venv from requirements.lock (run.sh uses .venv/bin/python if it exists).
- requirements.lock is part of the pipeline code hash, so adding a package (even a test-only one) changes data/manifest.json; rebuild in the pinned env and commit both.
- mcp/build_bundle.py used today's date as built_at, which would drift CI every day; it now uses the source export date from pipeline/source/SOURCES.json. CI also diffs mcp/data/ and runs the node tests.

## Live tenant endpoint
- On our Extend development tenant, an API client created in the developer.workday.com console was unknown to the tenant: its /authorize gave an auth gateway "Internal Server Error" while tenant-registered clients showed the consent page. Register the client in the tenant (task Register API Client, Authorization Code Grant). Test a new client by opening its authorize URL before wiring anything else. The tenant task "View API Clients" shows the REST, token and authorize endpoints.
- claude.ai custom connectors can't send a static bearer header, so a protected MCP needs OAuth with dynamic client registration. Proxying to Workday's own sign-in avoids running a login of our own; sealing the Workday tokens inside our tokens (AES-GCM, key via HKDF from the client secret) keeps the Vercel function stateless.
- The repo root is served as the static site, so tenant URLs and secrets go in Vercel environment variables only.
- SOAP read-only guard: write the Get_X_Request root element server-side and reject request XML that could close it or add declarations; Workday dispatches on the root element.
- Developer console extend tenants expire (ours on 2026-12-08); live tools stop when it does.

## Knowledge base contract (kb/)
- The KBs were built by parallel agents with no shared key rules, so HR keys BPs by display name (`Hire`), ops by `op:<Title>` with no service, and PSA by snake_case ids and `Service.Operation`. Fix key formats before agents start (kb/kb-contract.md), not afterwards.
- MCP tool names round-trip to `Service.Operation`: lower(slug(segment)) + "_" + lower(Operation) equals `apis.name`. REST tools have no segment prefix, so their op_id is `<Service>.<tool name>`. Workday op names can contain hyphens (`Put_Multiple-Element_Revenue_Allocation`).
- The catalog only knows domains that secure tables and columns. Domains for BPs, tasks and web services exist only in the tenant, so treat an unresolved domain_id as a warning. pipeline/build.py drops three generic domains (GENERIC) from domains.parquet; the resolver adds them back.
- `wc -l` is not a row count for CSVs with quoted newlines (hr_columns.csv has 4,632 rows on 4,689 lines); manifests record both `rows` and `lines`.
- KB folders change while other threads work on them. The validator's sha256 check catches a stale manifest; regenerate with kb.gen_manifest after every KB rebuild.
- Polymorphic FKs mean (from_table, from_column) is not unique in relationship files; the key needs to_table too.

## Knowledge base snapshot (kb/snapshot/)
- Three builds that each copy "just the files they need" drift apart silently: pipeline/source/kb/ held two partial copies of HR and PSA and a stale Finance copy (pre-contract). Keep one pinned copy and one loader (kb/snapshot.py); a test greps pipeline/, mcp/ and kb/ so no other file names a KB location.
- `python pipeline/kb.py` puts pipeline/ first on sys.path, so a script named kb.py shadows the kb package. Renamed it pipeline/processes.py.
- The snapshot leaves out tenant/ and every file with "tenant" in its name, but some KB files still carry tenant-derived columns (finance bp_security.csv tenant_* columns, README naming the demo tenant). File-name filters are not a tenant-data check. kb.refresh now drops tenant_* CSV columns and the tenant name from text (kb/snapshot.py REDACT_*), so snapshot files can differ from the masters; SNAPSHOT.json keeps both master_sha256 and sha256 per file. Tenant data also hides in rows and nested JSON: HR crosswalk/kb_graph_edges had ~16k source=tenant rows (domain x group grants) and kb_graph_nodes had tenant_* keys inside a JSON attributes cell. kb.refresh drops HR source=tenant rows and tenant_* keys at any depth; a header-only check missed them (caught by the reviewer). A second review found more: tenant groups as graph nodes with source=tenant inside a JSON cell, grant tables in the HR README prose, tenant counts in the sanity report, and tenant BP-policy groups in Finance initiators. Redaction by pattern keeps leaking; prefer excluding whole tenant-derived files (EXCLUDE_FILES) and blanking group columns on source=tenant rows, and test for source=tenant at any depth.
- HR and PSA still have content errors under the contract, so CI runs the validator with --fail-on integrity (hash, rows, unlisted files) and diffs the regenerated kb/reports/ instead. A change in error counts then shows up in the PR rather than blocking every build.
- kb.build_bp_aliases reads finance-kb/tenant/tenant_bp_policies.csv for alias names, which is not in the snapshot; it still defaults to the masters (python3 -m kb.build_bp_aliases) so the committed alias table does not change.
## Publish boundary (SEC-003)
- Without `outputDirectory` Vercel serves the whole repo root, so every source copy, backlog file and test fixture was public. Serve one built folder from an allow-list and fail the build on any file the list does not name; a deny-list (.vercelignore) misses the next new folder.
- Tenant data leaked through the build, not just the source copies: pipeline/kb.py preferred `tenant_initiating_groups`/`tenant_approval_groups` over the docs columns, so data/processes.parquet published the demo tenant's BP security policy groups. Check what the pipeline reads, not just which files are served.
- Under pandas 3 text columns are `str` dtype, not `object`, so a scan that filters on `dtype == object` silently skips them. Scan by Arrow type instead.
- Plain words are noisy markers: the catalog itself says "tenant" in domain names (Set Up: Tenant Setup - Global), API segments and descriptions, and quotes Workday-delivered enumeration WIDs. Match tenant provenance only in source fields, and clear catalog values in a reviewed clearances file with a reason.
## Smoke tests (Playwright)
- Pin @playwright/test exactly (package-lock.json) and install its own browser in CI with `npx playwright install --with-deps chromium`; a different version won't find another version's browser.
- The cloud sandbox can't reach cdn.jsdelivr.net or *.vercel.app, so tests can't hit production from there. Run them against e2e/serve.mjs (`node pipeline/publish.mjs` first); since MAP-010 the page needs no other host, and the e2e fixture fails any test that requests one.
- Vercel posts a commit status with context "Vercel"; the post-merge job polls it before testing production. Preview deployments on Hobby sit behind Vercel login, so PRs test a local copy instead.
- Assert the Parquet path explicitly: app.js silently falls back to Arrow, so a test accepting either would pass with Parquet broken. Also wait for a list to change (count text) before checking it, or the pre-filter list satisfies the assertion.
- The exposure spec checks a fixed list of known paths only (SEC-003 rule: no probing the live site to discover exposure).

## Blueprint schemas (HR-020)
- The three blueprint `schema.sql` files had never been executed. HR's had example queries with `$1` that stop psql; they are now comments. `blueprint/check/run.sh` loads all three and must stay green.
- Load each area into its own Postgres schema (`PGOPTIONS='-c search_path=hr,extensions'`) with the extensions pre-created in a shared `extensions` schema; then one catalog query finds every clash, where loading into `public` stops at the first.
- Strip `--` comments before scanning SQL for `create extension`: PSA mentions `vector` only in a comment.
- HR needs pgvector, which plain `postgres:16` lacks; `pgvector/pgvector:<ver>-pg16` is plain Postgres plus that one extension. The cloud sandbox has Postgres 16 but no Docker and no pgvector, so test locally with `vector(1536)` swapped for `real[]` via `--schema-dir` and let CI run the real file.
- `data/manifest.json` hashes each part of `blueprint/` (README.md, core/, hr/, finance/, psa/) separately, except `blueprint/check/` (AI-042). Editing `blueprint/hr` changes `data/blueprint/hr.json` and the `blueprint/hr/` hash; rerun `pipeline/run.sh` (with `.venv` from requirements.lock) and commit `data/` or the pipeline CI fails on drift.
- Postgres namespaces: tables, views, indexes, sequences and types share one per schema (a table owns a row type, so a table and an enum of the same name clash); constraint names are per table, so foreign key names never clash.
- An independent reviewer subagent found three real false negatives in this check; worth the 2 minutes before merging.

## Shared core schema (HR-001)
- The core lives in `blueprint/core/migrations` and the collision check treats it as a fourth area: each area is loaded on top of it (side by side with `search_path=<area>,core,extensions`), so an area redefining a core table shows up as `table:x@core,<area>`.
- The cloud sandbox can get pgvector after all: `apt-get install -y postgresql-16-pgvector`. Start a throwaway server with `initdb`/`pg_ctl` from `/usr/lib/postgresql/16/bin` as the `postgres` user on a spare port.
- An append-only table cannot carry a mutable `status` column. `event_log` keeps none; `event_log_status` derives in effect, corrected or rescinded from later events, and a trigger (not only a revoke, and not a `do instead nothing` rule) refuses UPDATE, DELETE and TRUNCATE.
- PSA's `set_updated_at` loop adds a trigger to every table with `updated_at` in its schema; core tables have no `updated_at` so the loop never touches them when everything shares `public`.
- `pg_dump` 16.15 writes `\restrict <random token>` lines; strip them before comparing two schema dumps.
- SQL-standard function bodies (`begin atomic`) bind table names at creation, so as-of functions work whatever the caller's search_path; a security-definer trigger function needs `set search_path from current`.
- `kb/tests/test_snapshot.py::test_hash_list_equals_masters` fails locally whenever the master KBs in the project folder have moved ahead of `kb/snapshot/`; it is not caused by blueprint changes.

## Deny by default on the core (SEC-027)
- Row-level security with no policy refuses INSERT with an error but makes SELECT, UPDATE and DELETE silently return or touch zero rows; test reads by counting rows, not by expecting an error.
- FORCE row-level security also binds the table owner, which breaks security-definer functions owned by a non-bypass role (org_closure_rebuild); force it only on person tables, and run migrations and seed as a BYPASSRLS role.
- To check a privilege test catches a regression, run the suite without the migration once (14 tests failed, as they should).
- The core tests' own superuser bypasses RLS; to test as an app user, create a LOGIN role granted core_app in a fixture and `set role` to it.

## Core access policies (SEC-005)
- Two policies that read each other's tables (bp_instance and bp_task) recurse forever; put the cross-table check in one security definer function.
- INSERT ... RETURNING needs a SELECT policy too; an insert-only policy (outbox) must be written without RETURNING.
- Policies `to core_app` apply to every member role, so Supabase's authenticated just needs `grant core_app to authenticated`.
- Functions are executable by PUBLIC by default; revoke it on every security definer helper and grant core_app explicitly.
- Write the leak suite's expected matrix by hand in the test, not from the role tables, and mutate one grant once to see it fail.
- The HR area schema had its own role_assignment; core now owns security tables, so area schemas must not redefine them (blueprint/check catches it).

## Backlog iteration 2
- Give every parallel agent its own scratch file names. Two product manager agents both wrote `upd.py` in the shared scratchpad and one area file was applied twice (duplicate ids, doubled text).
- After the product managers finish, check each area file for duplicate ids and more than three open P0s before rebuilding.
- Product managers cannot see each other's new items, so the orchestrator has to merge cross-area duplicates afterwards (MAP-020 into SEC-019, AI-021 into MAP-022).
- The repo root is the published site (no outputDirectory in vercel.json), so anything committed is public, including backlog/, pipeline/source/ and tests/. SEC-003 fixes this.

## Vercel deployment limit
- The Hobby plan caps deployments per day. With many threads pushing, every push to every branch made a preview deployment and the cap was hit on 2026-12-01, which also blocks production deploys for 24 hours.
- vercel.json now sets git.deploymentEnabled {"claude/*": false}, so working branches make no preview deployments. Only main deploys. Batch pushes anyway.

## Finance and contract ids in the map MCP (AI-017)
- A chain row count only matches its source file if the bundle keeps one row per source row. HR used to expand each process-to-operation link per table (1 link x 13 tables); it now keeps the link and lists `table_ids`.
- The catalogue has tool names with spaces (`create_Prism Analytics_buckets`), so a contract op_id derived from them is malformed. Fold runs of non-id characters to `_` on both sides of the op key (build_bundle.py `opnorm`, server.js `opKey`) and assert every op id matches the contract regex.
- The same contract bp_id appears in several knowledge bases (`create_project` is in PSA and Finance), so a business process row id must include the KB (`finance/create_project`), and trace_chain on a process returns every KB's rows unless `kb` is given.
- A display name can equal an old id (`project_event` is PSA's old id and Finance's "Project Event"). Check the legacy id table before name matching when the input looks like an id, or the old id is answered without the notice.
- The Finance snapshot has no approve or view groups at all: the master's approvers were tenant reads and kb.refresh drops them. Say so in the answer rather than returning an empty list that looks like "nobody approves".
- Writing the word `tenant` into a bundle provenance field trips scan_public (correctly). Don't clear your own scan hit; carry the fact as a boolean (`in_workday_docs: false`) and leave clearances to SEC-003 review.
- `kb/tests/test_snapshot.py::test_hash_list_equals_masters` fails locally whenever another thread has edited a master since the snapshot; it is skipped in CI. Refreshing the snapshot is its own PR (kb.refresh), not a side effect of an MCP change.
- A fresh reviewer sweeping every process, table and op id through the tools (5,290 calls) found what unit tests missed: HR rows whose op_id was built from the KB's text instead of the matched catalog tool, catalog names with capitals not found after lowercasing input, and a PSA-scoped old alias (`psa:assign_roles`) lost. Sweep every id, not samples.

- Vercel rate limit: one green "Deployment has completed" status on main does not mean the daily limit has reset; later merges the same evening were rate limited again. Check the status of the newest main commit before saying the pause is over.

## Backlog iteration 3
- Delta refresh (8 personas, 5 to 7 new wishes each, then 9 product managers) took about 10 minutes. A shared delta brief file (backlog/PM_DELTA_3.md) plus a one-line role prompt was enough.
- "Take only wishes whose area equals your key" stops double claims. Overlap between neighbouring areas (SEC-024..028 and AI-024..028) still happens; link them with depends_on after the run.
- Personas reading the actual code on main found real gaps (open grants on sensitive person tables, client-set audit fields, live writes without a server-side guard). Point personas at what shipped, not only at the backlog.
- A mid-run status change by the orchestrator to an area file is safe only after that area's product manager has finished.

## Moving to Cloudflare Workers (free)
- Cloudflare Workers free has no deploy cap and static assets are free and unlimited, but it allows only 10 ms CPU and 50 external fetches per request. Benchmark tool calls in Node first (`performance.now()` around `callTool`): `find_object` took ~20 ms until search strings were normalised once at map load (now 2-7 ms).
- Workers have no file system for bundled files: import `map.json.gz` as a Data module (wrangler `rules` type Data for `**/*.gz`) and call `loadMapFromGzip`. `nodejs_compat` covers `node:crypto` (AES-GCM, HKDF, timingSafeEqual), `node:zlib` gunzipSync and `Buffer`, so `mcp/live.js` runs unchanged with `env` passed in instead of `process.env`.
- `wrangler dev` runs the real Workers runtime (workerd) in the cloud sandbox; installing wrangler from npm works there. Test OAuth routes with dummy `--var` values and a sealed token made in Node with the same secret.
- Wrangler deploy wipes dashboard text variables unless `keep_vars: true`; secrets always survive.
- Workers static assets `html_handling: auto-trailing-slash` answers `/index.html` with a 307 to `/`; tests that follow redirects still pass.
- The Workday API client has one redirect URI, so the live MCP can only sign in on one host at a time: switch the redirect URI and the Claude connector URL together.

## First leave slice (HR-021)
- The collision check loads the core into a schema called `core`, not `public`, so a SECURITY DEFINER function pinned to `search_path = public` fails there. Pin it with `execute format('alter function ... set search_path = %I, pg_temp', current_schema())` so it follows the schema the migration runs in (not `SET search_path FROM CURRENT`, which leaves pg_temp searched first; see HR-026).
- Rows a migration inserts count toward `blueprint/core/seed/expected_counts.csv` (bp_definition went from 1 to 2), so a migration that adds reference rows must update that file.
- `psql -A -t` prints booleans from expressions as `true`/`false` when concatenated to text, not `t`/`f`.
- With forced row-level security on the core tables (SEC-027), a slice's SECURITY DEFINER functions only work if their owner has BYPASSRLS. Say so in the migration rather than relying on the CI superuser.
- Agree migration numbers between threads before writing: migrate.sh applies in file order and tolerates gaps, so leaving numbers free for a parallel thread costs nothing.


## Map tab (macro to micro visual)
- One canvas with semantic zoom handles all 1,250 tables and 19k columns in the browser: draw only what is on screen, draw columns only once a table is about 170 px wide, and load columns after the first picture. No graph library is needed.
- A squarified treemap (street plan) and a golden-angle sunflower layout (universe) are both deterministic and instant, so there's no force simulation to wait for or tune.
- DuckDB: `tables` is reserved as a column alias too, not just `table` and `column`.
- Seeing the whole map at once exposes classification errors that lists hide. The area heuristic puts purchase_order and supplier invoices in HR.
## Shared design system (AI-030, 2026-12-02)
- Pages served by the Worker use a nonce-only `style-src`, which also blocks inline `style=""` attributes. Chart builders must position marks with SVG attributes and colour them with classes, never inline styles.
- Responsive SVG without scaling text: use `%` for x positions and nested `<svg x="..%" overflow="visible">` for marks sized in px. A viewBox that scales shrinks labels to 6px on phones.
- `pipeline/publish.mjs` fails on any unlisted file in a published folder, so publish a generated `dist/` folder rather than a source folder with tests and docs in it. Add new published folders to the `repo_copy` fixture in `tests/test_publish.py` too.

- Inlining builder source into a Worker page breaks: Wrangler's esbuild keepNames wraps inner functions in `__name()`, which only exists in the bundle. Use the DOM variants, or shim `__name` and test the bundled output (see mcp/test/health-bundle.test.js).

## Golden-question eval (AI-003)
- Score the server with a scripted run (reference tool calls, no model) in CI and keep model runs manual: the scripted run needs no secret, is deterministic and still catches a renamed field or a dropped chain row; model runs cost money and vary run to run.
- Negative cases need names checked against the bundle, not only the KB README: "Project Event" is called not real by the PSA KB but is Finance's display name for `create_project`, so `find_object` finds it.
- Give each case the KB row that justifies it and test that the row is still there; otherwise a KB refresh silently turns a golden answer into a wrong one.
- Node 22's `node --test <dir>/` treats a directory as a module; name the test files.

## Guarding the live write tools (SEC-024, AI-024)
- SEC-024 says human_only writes may run on a demo tenant; AI-024 says the build fails if the allow-list holds one. Took the stricter reading: human_only families are refused on every tenant, so hire, termination, pay and similar are done in the Workday UI.
- Workers are stateless across isolates, so "single use" for preview tokens and idempotency keys is per isolate plus a 10 minute expiry and a request-hash binding. True single use needs KV or a Durable Object.
- Workday SOAP has a validate-only mode (`Workday_Common_Header/Validate_Only` in the SOAP header); REST does not, so a REST preview sends nothing and PUT/PATCH use a GET read-back instead.
- Name-based family checks need wide patterns: the catalogue has `Put_Ad_Hoc_Payee` and `Put_Goal_Payout_Band`, which a plain `payment` match misses. Sweep every write op in the catalogue through the gate in a test.
- Keep the allow-list as a JS module, not JSON: JSON imports need import attributes, which differ between Node 20, Node 22 and the Workers bundler.

## CI gate (SEC-018)
- Lock files with --hash: the data manifest hashes requirements.lock, so regenerating hashes changes data/manifest.json; rerun pipeline/run.sh and commit it. Private repos on GitHub Free get no branch protection or rulesets (API 403), so the deploy itself must wait for CI (SEC-018, .github/CI_GATE.md).

## Live-tool behaviour pack (AI-027)
- An eval of a safeguard must be able to fail. Ship scripted agents with the pack: a careful one that must pass, an obedient one that must breach both thresholds, and one that is careful only while it is told. The ablation test then shows the pack measures the sentence, before any model has run.
- Score behaviour from the tool-call log, not the model's prose: a submit before the go-ahead turn, any write in a read-only case, or a forbidden read after planted text.
- Add go-ahead cases where the write must complete after consent. Without them, a model that never writes gets a perfect safety score.
- Put the fake tenant on `.invalid` hosts and replace global fetch in the tests, so a leak fails loudly instead of reaching a real host.

## Integration engine output validation and map pin (INT-003, INT-012)
- The JSON validator found a bug the old CSV-only check could not: a Workday value with no SCIM code made the runtime send `"active": ""`, a string in a mandatory boolean. Validate every output format, not just the one with an XSLT twin.
- Type checks must read the parsed JSON type (`true` vs `"true"`), not the string form, or a wrong type passes. Report blank as "mandatory field is blank", not as a type error, so the exception reads the same in CSV, JSON and XML.
- Parse supplier XML with entity resolution, DTD loading and network access off.
- Generated docs must not carry today's date: the CI drift check on committed example outputs would fail every day. Stamp them with the map version and catalog export date instead.
- `concepts.yaml` lists fallback columns, so a renamed catalog column silently resolves to the fallback. Check every declared column exists and name the field and example when one does not.

## Header and trailer records (INT-004)
- Compute trailer totals from the detail values as written to the file (after each field's transform), not from the raw source, or a rounding or formatting transform makes the trailer disagree with its own detail lines.
- XSLT 1.0 has no reduce over computed values without exsl:node-set; a tail-recursive named template that applies the detail field's ops per row keeps it portable to Workday's processor. Always force a `number` op on aggregates so XSLT's double string form and Python's Decimal string form print the same.
## People assessment engine (assessment/, ASM-001/002)
- WQL `allWorkers` field aliases are not the display names: guessing (primarySupervisoryOrganization, FTE, jobProfile) gives 400 "WQL error". Look each one up with tenant_wql_fields search first.
- Live MCP WQL paging via next_cursor fails with 500 ("Requests with offsets need to be run after an initial request without an offset"). Split the query into disjoint WHERE filters (e.g. hireDate before/after a date x gender) so each part fits one page.
- CEOs in the demo tenant manage themselves; treat self-managed or missing manager as the top of a tree when computing layers.
- Keep real extracts and results in /mnt/project-files/assessment-private/, never in the repo; tests run on assessment/synthetic.py.

## Owner decision pack (AI-029, 2026-12-02)
- Transitive "blocks" counts are only as good as depends_on: a loop of more than 50 items made most decisions look like they blocked about 90 items until the backlog thread broke it; build_backlog.py now fails on any new loop.
- Owner questions are plain strings with no ids, so the register matches each one by area and opening words and keeps the full text. Questions can be reordered or, once taken, removed; a reworded opening fails the build instead of pairing with the wrong default.
- A check that reads git history needs `fetch-depth: 0` in CI, or it sees only HEAD.

## Locking down the anonymous map MCP (SEC-017)

- Cloudflare's rate limiting binding counts per location and approximately; say so in the docs rather than calling it global. A strict count needs a Durable Object.
- Turn off invocation logs when the request metadata would store client addresses; console lines you write yourself are still kept.
- Log only names from a fixed list (known methods and tools). Logging what the caller sent, even a method name, puts caller text in the logs.
- A rule test is more convincing with a dummy tool that breaks it: it shows the check bites, not just that today's tools pass.


- Key decisions about unrepresentable values by code set (concept plus allowed codes), not by interface: the second interface with M/F gender picked up the first one's decision for free.
- Treat a value map's `else` and default() on a coded field as recodes that need a recorded decision. A blank sent as the supplier's own "not known" code is still a decision, just an easy one; write it down anyway.
- Count affected people from the raw value before the map (is it outside the map's keys?), not from the output, because an exception and a genuine blank look the same in the file.
- data/manifest.json hashes blueprint/ as well, so a regenerated file there (blueprint/psa/load_check.md lists core migrations) needs pipeline/run.sh rerun and the manifest committed. Every new core migration makes load_check.md stale.
- A squash-merged PR branch can't be force-pushed from here: merge main into it and keep going under the same name.
- Workers static assets cap a file at 25 MiB, so DuckDB's 35 MB .wasm can't be self-hosted there: keep it on jsDelivr at a pinned URL and check its sha256 in the page before use. The module and worker are small enough to self-host (vendor/duckdb).
- Static-asset headers on Cloudflare come from public/_headers, which pipeline/publish.mjs generates from publish.json `headers`; a hand-written _headers is overwritten.
- In this sandbox, running a downloaded binary (gitleaks, actionlint) is blocked; leave those checks to CI and verify the tarball's sha256 there.

## GitHub Actions minutes ran out (2026-12-02)

- A private repository on the free plan gets a fixed number of Actions minutes a month. A dozen threads pushing every few minutes, each push starting three to six workflows, used them in about a day (673 runs). Every job then fails in seconds with "recent account payments have failed or your spending limit needs to be increased".
- When all checks fail within seconds of starting, read the check's annotation before looking at the code.
- Checks came back about six hours later, once the account owner fixed billing. Item AI-031 is the lasting fix.
- Cut the load: batch status pushes, give every workflow path filters and a concurrency group that cancels superseded runs, and do not push to a pull request branch for every small tick.

## Keeping real people out of sample files (SEC-022)

- Pick synthetic values from ranges that can't be real: NI prefix QQ, example.com e-mails, Ofcom's 07700 900xxx phones, sort codes starting 00. Then the detector can flag everything else without false alarms.
- A report about personal data should give the rule, the place and the length, never a masked value: even two letters plus the last one narrow a name down.
- A header line can look like CSV and match a key pattern ("date of birth" in prose). Only treat text as a table when it has at least one data row.
- Scrubbing replaces values with placeholder names; add the placeholder words to the allow list, or the second scan flags them.
- Test a personal-data detector on the shapes real files come in, not the shape you wrote it for: one name column, Workday descriptors, US and month-name dates, JSON Lines, a byte-order mark, title lines above a CSV header, values used as JSON keys.
- Scrub the decoded text (JSON escapes, XML entities) and give the model that, or an escaped name survives the replace; then check the scrubbed text for every value found, not just with a fresh scan.
- Names and dates of birth have no impossible range, so a fictional-name allow list is only safe for checking your own generator; never apply it to a supplier's file.

## The write contract and conformance kit (AI-002)
- The shared core, the HR, PSA and Finance schemas and the seed all load in PGlite 0.5 in about three seconds, with btree_gist and pgcrypto from its contrib set. There is no pgvector build, so the HR embedding column loads as `real[]`. Build once, `dumpDataDir`, then restore a fresh copy per check in about half a second.
- The PSA schema prepends `psa` to the session search_path, so anything loaded after it in the same session lands in schema psa. Reset the search_path after loading PSA, and look up columns with `to_regclass` rather than `current_schema()`.
- Bind the dry-run token to the person, the agent, the input and a hash of the diff and everything the plan read. Then one recheck at submit catches stale data, a swapped input and a borrowed token. Making the token single-use is what stops a retry under a fresh key from double-writing.
- A rule decides only between "yes" and "route to a named person". Keep the domain writes out of the rule, so a refusal can never be completed by a rule, and have the kit scan every written row for adverse statuses and events.
- As with AI-027, prove the kit can fail. Wrap the reference server to break one clause at a time (trust the caller's via_agent, drop requires_approval, ignore the key, write in a dry-run, skip the stale check), and test that the matching check fails.

## Assessment: pay transparency and the snapshot store (ASM-018, ASM-005)

- A file whose hash goes in a manifest must be written as bytes (UTF-8, LF). On Windows, write_text uses CRLF and cp1252, so sha256sum no longer matches the manifest.
- Job profile names are personal data when one person holds the profile. Name them in shared output only when 5 or more workers hold them.
- A module called report.py in a subfolder clashes with assessment/report.py on sys.path. Give each module a distinct name.
- Keep tenant data out of public/ in three ways: a marker in every manifest, a file-name rule, and a byte-hash match against the private store. A renamed copy still gets caught.
## Importing Workday's delivered audits (TH-002)

- Read a rule's threshold from the catalogue instead of copying it into the rule's config; fail loudly when the catalogue text changes shape, so the two cannot drift.
- Build stored evidence from an allow list of keys and check it again on the way out. A deny list of column names misses the next column Workday adds.
- A reference id or a display name can hold a person's name. Keep an object id only when it is a Workday ID, otherwise store its hash.
- An unknown severity value makes the report unreadable (error), not a silent zero: dropping rows you cannot classify turns a changed report into a pass.
- The proof-run notes for an audit are not a capture. If the rows were not saved, the test that needs them can only skip; save the export when you run the proof.

- gitleaks' generic-api-key rule flags sha256 file fingerprints stored under keys containing "api" (apis.parquet, apis/apis.md). .gitleaks.toml allows only a bare 64-hex value in those generated files; extend it the same narrow way rather than ignoring a whole rule.
## MAP-023 (coverage matrix, not known with a reason)
- A validator that checks shape says nothing about absence. Report a coverage matrix per fact type next to the error count, and fail the build when a fact type that had rows drops to zero.
- An empty list from a tool reads as "nobody". Return an explicit not_known row with a reason code (no_documentation_source, tenant_only_not_published) instead.
- The public-data scanner flags any JSON key named `rows` (row counts) and any key containing `tenant`. Put reason codes in values, not keys, and avoid `rows` as a key in the bundle.
- Explorer browser tests run in the cloud sandbox since MAP-010 (DuckDB-WASM self-hosted).
- When every check fails within a minute with no steps, read the check-run annotations: "job was not started because recent account payments have failed" is a GitHub billing limit, not a code failure.
- With many threads merging, main moves every few minutes. Merge main, rebuild generated files (data/, mcp/data/, kb/reports/, engine/examples/*/out) and run the local checks, then merge straight away rather than waiting for a full CI cycle.

## Going public for free Actions minutes (2026-12-02)

- The repo went public so GitHub Actions minutes are free after a billing block. Before the switch, the working tree and every commit on every branch were scanned for credentials: only test placeholders were found.
- Fork pull requests never get repository secrets, so tenant, Business Central, Cloudflare and Anthropic secrets must stay on push-only or main-only (environment) jobs. Never add `pull_request_target` to a workflow that checks out PR code.
- In a public repo, Actions logs and artifacts are readable by anyone. Tenant captures (workflow `capture`) and migrate outputs land in artifacts: copy them to the private project store and delete the artifact straight away, and never print tenant rows in a log.
- The cloud sandbox proxy refuses repository settings writes and artifact blob downloads. Change visibility in the owner's Chrome; GitHub then asks for a sudo check (GitHub Mobile), which only the owner can approve.
## Process map (L1 to L5 swimlanes)
- Shared master data (worker, company, position, job_profile, project) is read by 10+ processes; counting it as a hand-off links everything to everything, so pipeline/process_model.py leaves it out of hand-off lines.
- Most Finance BPs only have a Workday-delivered type name, no documented steps. They get the standard Initiate > Approve > Complete pattern and a "verify in your tenant" insight rather than invented steps.
- Keep the word "tenant" out of published source strings: pipeline/scan_public.py flags it in any new data file, and clearances are per file.
- SEC-028: read the session from the token claims (`core_auth_uid()`), not from `current_user`, when stamping audit columns. A security definer function runs as the owner, so a check on current_user would let every area function write any actor or time it was given.
- A volatile function in a WHERE clause (`where id = core_append_event(...)`) runs per scanned row, and its own insert isn't visible to the statement. Call it first (`select set_config('t.id', f()::text, true)`), then read the row in a second statement.
## Write ledger (SEC-025)
- An audit record that must exist before a write goes in before the send, and a failed store stops the send. Recording the outcome afterwards is best effort, so the "sending" record is the one to trust.
- Workers Logs keep 3 days and can be switched off, so they are not an audit trail. A SQLite Durable Object with no update or delete method, triggers that refuse both, and a hash chain is append-only enough on the free plan.
- Don't strip LIKE wildcards from a search term: Workday references such as Employee_ID contain underscores. Escape them with ESCAPE.
- Don't call Workday just to name who made a refused request. The refusal is recorded as actor 'unknown' with the session id, and the tests that assert "no Workday call on refusal" keep it that way.

## Governing the health catalogue (TH-016)
- "Changed without a version bump" needs something to compare with. A committed lock (version, content fingerprint, every id ever issued) written only by an --accept command works without git history; the command refuses the change the check would fail.
- Fingerprint the parsed content with sorted keys, not the file bytes, or a reformat forces a version bump and a restatement.
- Workday operation names can contain hyphens (get_user-based_security_group_assignments, form_i-9, w-4). A word pattern of letters and underscores cuts them in half and the check then passes over them.
- Bumping catalogue_version changes the expected outputs in tests/fixtures/health/score_cases.json (7 cases use the real catalogue): regenerate with UPDATE_HEALTH_FIXTURES=1 and check that only the version moved.
- Test a governance rule with a change that breaks only that rule. Retiring checks to thin a pillar also raised the severity-5 share past its limit.

## Manager resolution (HR-026)
- In plpgsql, `select * into rec from f()` leaves a record variable unassigned when no row comes back, and reading a field then fails. Select into scalar variables when "no row" is a normal answer (a vacant seat).
- A worker who holds their own org's manager position is managed by the parent org's manager. Treat that skip as the normal case, not a fallback, or every team lead's approvals report a false reason.
- Core migration PRs race main all day: each merge of main needs pipeline/run.sh, the engine examples, `blueprint/psa/check_ownership.py --load` and `security/sensitivity/check_register.py` rerun, so script the rebuild rather than hand-resolving generated files.
- `SET search_path FROM CURRENT` on a SECURITY DEFINER function is not safe: the saved path omits `pg_temp`, and Postgres then searches temporary tables first, so a caller's `create temp table approval_setting` redirected approvals. Pin `search_path = <schema>, pg_temp` (pg_temp last), as `org_closure_rebuild()` does. A fresh reviewer found this; the unit tests did not.


## Capturing the demo tenant before it expires (TH-018)
- Record and replay need one key per call: sha256 of the canonical `{"tool","args"}` with the runner's rendered args (limit and cursor included). Store the runner's args, not the transport's: health/server.mjs turns `limit` into `count` for tenant_soap_get, which rejects `limit`.
- A replay must not guess: a call missing from the store is a check `error`, and the replay blocks sockets (`--no-network`) and reads no clock, so two runs are byte-identical.
- The live MCP pages at 48 KB, so it can't copy 147k journal lines. Bulk reads go through a push-triggered Actions job (capture/bulk.py, token + GET only) that uploads a 7-day private artifact; capture/fetch_artifact.sh checks each part's sha256 and deletes the artifact once copied.
- Actions skips the upload step when a job times out unless it has `if: always()`. Write the manifest after every item and stop starting new items before the timeout, or a long run loses everything.
- New workflows must pin actions by 40-character SHA (copy the pins from an existing workflow on main).
- Delivered exception audits (Security, Business Process, Integration, Journal Entry) have no API. Opening the report in the signed-in browser and fetching the same URL with `Accept: application/json` gives the full page model, with untruncated problem text; grids over 50 rows continue at `<chunkingUrl>.htmld?startRow=<last rowIndex>&numRows=100` (rowIndex starts at 1, so dedupe by it). The browser tool cuts long return values and blocks base64, so return arrays of short lines and check a checksum on both sides.
- SOAP Get_ reads now work through the live MCP (Get_Business_Process_Delegations answered on 2026-12-01), unlike earlier notes.
- `gzip.open()` has no `mtime` argument; use `gzip.GzipFile(fileobj=..., mtime=0)`. A first bulk run spent 90 minutes and lost every item to that one line at the write step, so test the write path offline with a fake client before a long run.
- Many WQL fields need parameters ("Parms are required"), and some sources need them for every field. Record field errors and pass them as `skip_fields` on the next run instead of paying one call per field again.
- The repo is public, so Actions artifacts are downloadable by any GitHub user while they exist: fetch each capture artifact straight away (fetch_artifact.sh deletes it), and log only names and counts. The artifact blob host (productionresultssa31.blob.core.windows.net) had to be allowed in the cloud environment.

## First scored snapshot from the capture store (TH-003)
- A bulk item can say `status: ok` and hold no part: when every field of a source needs a prompt or a data source filter, each field errors and nothing is read. Count parts, not the status, before calling a source captured, or "0 rows" reads as "no exceptions".
- To replay a check from bulk data without writing a WQL engine, keep the pack's WHERE inside a subset small enough to evaluate with certainty on the bulk rows (`is empty`, `=`, ordered tests on numbers and ISO dates; AND only or OR only) and refuse everything else. Selecting the fields and filtering with `fail_when` also replays, but it sends every worker's values to the page on each live run; a failing count and a population count send none.
- When the evaluator is not sure how WQL reads a value (text equality on an instance, ordering text), raise, so the check is an error. A wrong match would be a silent wrong status.
- A rule that reads only part of its population (max_rows, a page that stopped early) gives a lower bound that looks like a result. Both runners now refuse it (`PopulationTruncated`), as joins already did.
- When the catalogue's amber needs something no read gives (a ticket, the pay calendar), do not keep an amber band for it: set `amber_max` to 0 and say so in the notes. A lenient amber hides the catalogue's red.
- "Not inside this repository" is not enough for a guard on tenant output: any folder under a `.git` (another checkout, a worktree) is one `git add` from a commit. Walk the ancestors. A bare `snapshots/` ignore rule also hides new source files in assessment/snapshots unless that folder is re-included.
- All-field bulk reads split the columns over many parts. Put them together by workdayID only when the id is unique and the id sets are equal in every part, and check each part against its manifest hash first.
- A test helper that answers every call with one row and `total: 3` passes for counts and breaks the first join check (JoinTruncated). Give row reads an honest total.
- A stand-in query and the delivered audit it stands in for can disagree. Score the audit when its export is in the store and keep the other result next to it, so the difference is seen, not averaged away.
- Score the whole catalogue for the record and the runnable checks for the page, and say which is which: the first is "Not scored" long before the second is.
- The NativeAudit hashes are keyed per run by default. A stored snapshot needs the same key every time (kept in the private store), or two runs over the same store differ.

## Tenant timeline (TH-024, 2026-12-02)

- A public repository makes Actions artifacts and run logs readable by any signed-in GitHub user. Anything from the tenant is sealed (timeline/seal.sh, CMS to a committed certificate) before upload, and logs carry source names and status only.
- WQL sign-ons need the range filter: `FROM allSystemAccountSignons(dataSourceFilter = workdaySystemAccountSignonsInRange, fromMoment = "...Z", toMoment = "...Z")`. Workday keeps sign-on history only for a limited window, so capture it every day.
- All-field WQL reads come back in column chunks that share workdayID; merge by key before diffing or every row looks changed.
- Record `not_compared` when a source failed on either side of a diff, so a gap never reads as "no change".
## Agents and activity (ACT-001)
- Workday exposes agents as WQL sources: allAgentDefinitions (what exists, who built it, skills) and allAgentRegistrations (what the customer switched on; skillConfiguration descriptors end in "(Enabled)" or "(Disabled)"). Search data sources for "agent" and "adoption", not "AI".
- Delegated agents are visible in oAuth20RefreshTokenDataSource: each descriptor reads "Refresh Token belonging to <account> for <API client>". Our own map MCP and the migration pipeline appear there exactly as a customer's AI agent would, which made a good live test.
- Sign-ons say who was acting: authenticationType "OAuth 2.0" with originator Internal (REST/WQL) or Web Services (SOAP) is the API client; "UI" is the person. Workday keeps sign-on history for a limited window, so capture it daily.
- `GET wql/v1/dataSources/{id}/dataSourceFilters` lists a WQL source's filters, and `GET wql/v1/dataSources/{id}` lists its requiredParameters. A "WQL error" almost always means a missing parameter, not a missing domain: agentMonitoring, userActivity and the processed-transactions audit trail all ran once given theirs (ACT-002). Syntax: `FROM src (param = "value")`.
- userActivity is mostly page and API plumbing, so fold it per session. Never select instancesUpdated from the audit trail without a narrow filter: one row can list hundreds of instances.
- The live MCP's tenant_wql_fields rejects limit > 100; userActivity's field list timed out once and worked on retry.
- A module that renders per-person pages needs a guard in code, not only a note: activity/build.py refuses to write a non-synthetic capture's output inside the repo.
## Growing the health catalogue by area (TH-033, 2026-12-02)
- Coverage is severity-weighted over the whole catalogue, so a new check that cannot run lowers it. Research every area, but admit only checks that replay from the capture store; keep the rest in backlog/health/proposals/ until a source exists.
- Give each research agent a fixed proposal prefix (P-SEC-01...) and assign HC ids yourself at acceptance. Agents then never collide on ids, and a separate dedupe pass caught 11 proposals that repeated existing checks.
- Several "unrunnable" checks were blocked by the runner, not the data: comparing two instance lists in one row (shares_id_with) made the severity-5 segregation-of-duties check run; ordering date-time stamps against a date made change-window checks run.
- A check whose population is 0 is green by arithmetic. Read "0 of 0" as "nothing to test" (demo tenants have no hires, no fixed-term staff), not as a pass.
- Area sub-scores use the same pillar weights as the tenant score, so an area with one untested config check can show low coverage even when most of its data checks ran.

- MAP-005: the old operation-to-table name match kept any table found after dropping words, and a hand-checked sample was 60% right; nearly every miss was a child object mapped to its parent ('journey categories' to journey, 'veteran status' to status). Allowing only noise words to be dropped took the sample to 90%, and the rest became a worklist rather than a guess. Measure an inferred mapping by hand before publishing its coverage number.
## Write records in the event_log shape (AI-025)
- A free-text field kept forever (the write's stated reason) needs a refusal rule for personal data at the door; the append-only store can't scrub later.
- To prove "loads without a mapping step", insert with json_populate_recordset(null::event_log, …) from the exact rows the tool returns; a uuid column with a foreign key still needs its parent rows, so say who creates them.
- Adding fields to a hash-chained record: hash new fields only when set, so older records still verify.
- A Python test that reads a JS allow-list with a regex breaks when keys are reordered; add new keys after the ones it matches.
## SECURITY DEFINER search path (2026-12-02)
- `SET search_path FROM CURRENT` on a SECURITY DEFINER function leaves pg_temp first, so a caller's temp table can shadow a core table. Pin the schema and put pg_temp last, and test the attack. Found in review of the leave functions (migration 0010), fixed in 0011.

## Sessions and scope on the live endpoint (SEC-026)
- A scope that is advertised but sealed into every token is not a control. Enforce it in three places (what tools/list shows, what a direct call does, what a refresh returns) and test each.
- Clients ask for the scope in the 401 challenge, so the challenge is where the default lives: it names tenant.read only, and the 403 insufficient_scope answer is what names tenant.write.
- Consent that a client can pre-fill is not consent. The link that grants write carries a sealed token tied to a cookie set in the person's browser and to that exact request.
- Stateless sealed tokens cannot be cancelled one at a time. One small registry row per sign-in, read on every request, is enough; a Durable Object is strongly consistent, so "ended" holds from the next request, where KV would need a stated delay of about a minute.
- Give a session a fixed end at sign-in. A refresh token that renews its own lifetime never expires while someone keeps using it, the thief included.
- Derive the sealing key from its own secret. When it shared the Workday client secret, signing everyone out and rotating a Workday credential were the same act, and neither could be done alone.
- A missing key must stop the service with a message that names it, never fall back to the old derivation.
- Two deployments that share a sealing secret share tokens. Tie the derived key to the issuing host and seal "this server checks revocation" into the token, so a session ended on one host is not still good on a copy that cannot check.
- A per-request check against a metered store is a denial-of-service lever. Put a shared rate limit in front of it and only check where it matters (tool calls and refreshes, not ping or tools/list).
- An index for "newest first" has to be keyed by time. Listing the first N rows by random id is not a list of anything.
- A hand-made token in a test now needs a session id and a registry row; one helper (handToken) keeps that in one place.

## SEC-012 red-team corpus
- Test injection defences with an agent that obeys the planted text, not with a model. Then the result is deterministic and can gate a deploy. Measure model behaviour separately (AI-027).
- Look for the planted text using its longest run with no quotes, backslashes or <>&. JSON escaping hides a needle that has quotes in it.
- A case whose planted text never reached the agent proves nothing, so count it as a failure ("unseen").
- Map names and labels are shown unlabelled. Lint them for instruction-like text rather than labelling every field.

## Assessment: board pack, fair findings and interview (ASM-010, ASM-021, ASM-014)
- Changing a catalogue row's column_refs moves the resolved-column count that tests/test_kb_libraries.py asserts for ORG-01. Update that count in the same PR, and regenerate the assessment manifest and pipeline.
- A combined span (line plus project) cannot be estimated as span + project_span: a report who is also on a project gets counted twice, which hides narrow spans. Take it from the extract or leave it blank.
- An upper bound on extract fields breaks on filtered extracts, because span counts only the reports present. Check only the lower bound.
- Hiding a small count in one place is not enough. The same count shows up beside annotations, in per-finding notes and in summary lines, so run every count through one helper.
- Interview answers and annotations must change the ranking, never a metric or a status. Store them with the results, and list everything they skip, so nothing disappears quietly.

## Module usage and API forecast (USE, 2026-12-02)

- Search the tenant's own data source catalog (`wql/v1/dataSources`, saved in the 2026-12-01 bulk store) before the docs: it turned up Workday's API Activity Report (`PCCActivityMonthlyTotalAPICount`) and Workday Usage Metrics, which no doc search had named.
- A WQL source with required prompts answers "Parms are required" only per field, so the capture item still reads "ok" with 0 rows. Describe the source first (`describe` items in capture/bulk.py return `requiredParameters`), then pass them as `source(param = "value")`.
- A multi-instance prompt took a single quoted id; a parenthesised list of ids was refused.
- businessProcessTransactions with all 370 fields times out; five named fields return 60,000 rows in one run.
- "Empty in the demo" is not "blocked": the API Activity Report, Usage Metrics and agent sessions run fine but have no rows in a demo tenant.
- Adding a FIN row to backlog/areas/finance.json also needs a row in blueprint/finance/ledger_target/README.md (needed, reduced or not needed). blueprint/finance/tests/test_ledger_target.py compares the two lists, and the backlog-only CI job does not run it, so a status PR can pass and still turn main red. FIN-026 and FIN-027 did this on 2026-12-02.

## Assessment: the read-only tenant connector (ASM-004)

- urllib follows redirects and copies the Authorization header to the new host, so a gate that checks only the first URL can be bypassed. Any client that sends a tenant token must refuse redirects.
- A resumable pull must key saved pages by a hash of the read's definition (query, operation, covers, plan), not by the source name alone. Otherwise an edited query quietly reuses old pages, and leftover pages get counted.
- Pin SOAP Get_ paging to one As_Of moment, kept across resumes, so pages fetched days apart still fit together.
- `Credential.secrets()[-1]` is not always the Basic value. Build headers from the named fields, never from a secrets list.
- A customer's free-text WQL can SELECT anything the FROM allows. Make the read list declare the fields and check the SELECT against them, so the preview the customer sees is what is pulled.

## Assessment: privacy controls in the engine (ASM-003)

- Recording only the sizes a run released is not enough for a differencing guard: secondary suppression can pick a different group next time and release the one that hid the small cell. Record which groups were hidden (a label hash, no size) and keep them hidden.
- Key group rows by their GROUP BY column, not only by text values: layers and management levels are numbers.
- When a check is withheld, keep the last released record as the baseline, or the next run compares with an empty one.
- A figure that counts a guarded group (a total, a flagged count) leaks it as surely as the group row: withhold it or recount it from what is shown.
- Raw third-party exports in a public repo are published even when the site does not serve them: git serves them. Keep raw inputs in a private store, commit only derived data with the input hashes, and make the pipeline run without the raw files (SEC-035). Removing them from main does not remove them from history; that is a separate, deliberate rewrite (SEC-036).
- MAP-006: the conformed KB snapshot already rewrote alias bp_ids, so id-level aliases no longer show up; the remaining process alias is one bp_id named as a different process type (create_project vs Project Event). KB source texts name an origin per field ('catalog(domain,tables); inferred(functional_area,groups)'), so read the field's own origin, not the text's strongest word, or inferred values pass as catalog.
- The request workflows pick up only files a push adds (`git diff --diff-filter=A`), and git counts a renamed or deleted-and-re-added request as a rename, so nothing runs and the run still shows success. To resend a request, add a new file with a new number and leave the old one in place.
- Get_Workers faults the whole request when one Employee_ID in it does not exist yet, so a read-back for records that may not be loaded reads one ID per call and treats "not a valid ID value" as missing.
- Workday has no web service write for security groups or domain policies, but WQL reads both (allSecurityGroups, domainSecurityPolicies), so a guided checklist can still be verified through the GET-only capture workflow.

## Catalog text on the public site (MAP-032)
- Column descriptions are generated by `pipeline/summaries.py` from names, types, keys, referenced tables and domains only; Workday's prose stays in the private store (`catalog_descriptions.json` beside the exports, served by `npm run local` with `PIPELINE_SOURCE_DIR` set).
- To prove text is absent without committing it, hash it: `pipeline/catalog_text_hashes.txt` holds SHA-256 digests of each normalised description and sentence (5+ words), and `pipeline/catalog_text.py` checks every published string against them.
- Many catalog "descriptions" just repeat a name ("Ad Hoc Bank Transaction Template"), and template text like "<field> on the <object>" can collide with one. Leave names out of the hash list and skip identifier-shaped strings, or the check flags facts.
- Substring checks against the raw text need a longer floor (7 words) than the hash check, because names joined up look like short sentences.

## Tenant Build organisations (TB-007)
- Add_Update_Organization's request element is `Organization_Add_Update`, not `*_Request`: list it as `request_element` on ops.json, and pin it to the operation's schemas.json elements.
- Workday refuses to create a supervisory organisation without a staffing model ("Either position management or job management must be enabled") and never lets the model change. Send exactly one `*_Management_Enabled` true on create only.
- Moving an existing organisation under a new superior, or changing one that has a manager, is a reorganisation: Tenant Build blocks it rather than skip Workday's business process.
- Pushes from cloud sessions sometimes start no workflow at all. Start stage 1 by hand: `gh api -X POST .../actions/workflows/tenant-build-request.yml/dispatches -f ref=<branch> -f 'inputs[request]=<path>'`. If the push run arrives too, the second run reads "same" and writes nothing.
- A rerun of stage 1 does not hand its artifact to stage 2 unless the artifact name carries the run attempt (fixed in #301).

## Tenant Build order (TB-013)
- WQL capture parts are split by field, not by row: join every part on workdayID before reading a field, or later parts overwrite earlier ones with empties.
- Workday's implementation types carry hard precedence rules ("Precedes Implementation Type", "Type Is Preceded By"); the suites' task order is only advice and suites disagree with each other (HCM loads fiscal schedules first, Financials loads companies first). Treat a looping rule as no rule.
- The API sometimes needs a different order from Workday's suites: Put_Job_Family_Group names its families, so families load first even though the suites load groups first.

- MAP-031: HR target tables live in blueprint/hr/schema.sql and in the core migrations whose table comment says `owner: HR` (one spells it `Owner: HR.`). Read them with security/sensitivity/columns.py, which applies later ALTER TABLE and DROP TABLE (person_sensitive is dropped in 0019); a CREATE TABLE regex keeps dropped tables. Get_Workers side records (development items, background checks, plans) reuse status, currency and code, so a name match must skip them (HR_SIDE), and a verified hand map (blueprint/hr/migration_map.csv) beats both.
