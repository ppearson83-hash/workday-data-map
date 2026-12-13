# Tenant Atlas (workday-data-map)

The open map of Workday, and the tools to check it, rebuild it and move off it. Organised in five sections: Map, Check, Build, Move and Platform ([docs/BRAND.md](docs/BRAND.md)). An independent project, not affiliated with Workday, Inc.

At its core: an explorable map of the Workday data model (tables, fields, relationships, security domains, API operations), plus blueprints for building free-to-run HR, Finance and PSA systems.

Static site: `index.html` + `app.js`, data in `data/`. Queries run in the browser with [DuckDB-WASM](https://duckdb.org/docs/api/wasm/overview); nothing server-side, so it hosts free on Vercel.

## Run it locally

You need Node 20 or later and the GitHub CLI (`gh`) signed in. No `npm install` is needed for this step.

```sh
gh repo clone ppearson83-hash/workday-data-map
cd workday-data-map
npm run local
```

Then open http://localhost:4000/hub. It links every page and document:

| URL | What |
| --- | --- |
| http://localhost:4000/hub | Index of everything below |
| http://localhost:4000/ | Data map explorer |
| http://localhost:4000/backlog/status/ | Project status (backlog, workstreams, waiting on you) |
| http://localhost:4000/docs/PLAYBOOK.md | Playbook (any `.md` file renders as a page) |
| http://localhost:4000/blueprint/ | HR, Finance and PSA blueprints (folders list their files) |

`local/serve.mjs` binds to 127.0.0.1 only and serves the whole private repo, so it is never part of the Vercel build (only `public/` from `pipeline/publish.mjs` is deployed). Use `PORT=5000 npm run local` if port 4000 is taken, `git pull` to get the latest, and Ctrl+C to stop. Everything is served from this repo, DuckDB-WASM and fonts included (MAP-010), so it works offline.

## Check before you push

`tools/precheck.sh` runs, on your own machine, the CI suites your committed branch will trigger (the same plan as
`ci.yml`): the cheap checks, the pipeline rebuild with its drift check and pytest, and, with a local Postgres, the
schema load, collision checks and the database tests you changed. `--quick` does the static checks in seconds;
`--db-all` adds every core database test. `--help` gives the one-line Postgres container. CI still runs everything
and `ci-gate` stays the required check; see `.github/CI_GATE.md`.

## Coverage scorecard

The explorer's **Coverage** view shows, for HR, Finance and PSA, how many catalog tables there are, how many are stubs, how many have a mapped API operation, and how many are in a knowledge base, with each number clickable to list the tables behind it. `pipeline/coverage.py` builds it into `data/coverage.parquet` (one row per table) and `data/coverage_areas.parquet` (one row per area), reading the KB conformance counts from `kb/reports/<kb>.json`.

A **stub** is a table with 3 columns or fewer (`n_columns <= 3`). The catalog publishes only its ids, so it has no business fields to map. Each area also says what, if anything, was read from a live system, linking to the KB file that says so. Finance process rows read from a demo system are counted separately and never added to the inferred figures.

## Rights and licence (SEC-019)

The code and documents written in this project are licensed under the Apache License 2.0 ([LICENSE](LICENSE)),
including the facts about Workday's product that they state in our own words. Material copied or derived from
Workday material (the catalog export and its column descriptions, the MCP tool catalogue, web service schema slices,
documentation, course manuals and demo tenant reads) stays under Workday's terms and is not cleared for commercial use
until the legal sign-off. [NOTICE](NOTICE) lists those folders. The register
[security/rights/register.csv](security/rights/register.csv) records each source and file group, the terms relied on
and the decision to publish, rewrite or withdraw it; `python3 security/rights/check_rights.py` fails when a file or a
source has no row. See [security/rights/README.md](security/rights/README.md).

## Publish boundary (SEC-003)

The public site, the `/mcp` function's bundle (`mcp/data/map.json.gz`) and the published data files hold Workday catalog metadata cleared of tenant data (SEC-003; the right to publish it is pending, SEC-019): no tenant host names, workers, e-mail addresses, security group membership, row counts or configuration read from a tenant. Vercel runs `node pipeline/publish.mjs`, which copies only the files named in `pipeline/publish.json` (index.html, app.js, data/*) into `public/` and serves that folder; backlog/, pipeline/, kb/, tests/ and blueprint/ are never served, and a file in a published folder that the allow-list does not name fails the build. `python pipeline/scan_public.py --kb kb/snapshot` then scans every published file cell by cell and fails on any hit not cleared with a reason in `pipeline/publish_clearances.json`. Both run in CI on every push and pull request. The knowledge-base snapshot in `kb/snapshot/` carries no tenant files or `tenant_*` columns (`kb.refresh` strips them); `source=tenant` rows keep only the Workday-delivered BP type name.

## Data

| File | What |
|---|---|
| `data/tables.parquet` | One row per table: business object, area/sub-area, security domains, column count, in/out link counts |
| `data/columns.parquet` | One row per column: field name, type, key (PK/FK/FK[]), referenced tables, description, column-level domains |
| `data/relationships.parquet` | FK edges between tables (`many` = multi-valued FK[], `polymorphic` = FK can point to several tables) |
| `data/domains.parquet` | Security domain to table/column assignments |
| `data/apis.parquet` | Workday API operations (from the Workday MCP catalog). `tables`, `table_match`, `source` and `confidence` come from `op_table_map.parquet`; `impl_tooling` and `loader_only` are yes/no flags from `api_fields/impl_flags.csv` (MAP-035) |
| `data/op_table_map.parquet`, `op_unmapped.parquet` | **Operation to table map (MAP-005)**: one row per link with `access`, `kb`, `match_method`, `score`, `source`, `confidence`; knowledge base links first, a name match only as a fallback. Every operation without a link is on the `op_unmapped` worklist with a reason. Hand-checked precision of the inferred links: 90% (`pipeline/README_op_table_map.md`) |
| `data/processes.parquet` | HR / Finance / PSA business processes: purpose, steps, initiating and approving security groups, source |
| `data/chain.parquet` | **The one chain dataset (MAP-007)**: table to business process to API operation to security domains, HR, PSA and Finance, in contract ids (`table_id`, `bp_id`, `op_id`, `domain_ids`). `origin = kb_chain` rows are every row of each KB's chain file, the same rows the MCP `trace_chain` tool answers from; `origin = process_link` rows are process links the KBs give outside their chain files. Each row has `kb`, per-hop sources (`src_table`, `src_table_to_bp`, `src_bp`, `src_bp_to_op`, `src_op`, `src_domains`), `confidence` and `evidence_grade` (MAP-004, `kb/kb-contract.md` section 5). Built by `pipeline/chain.py` |
| `data/process_tables.parquet`, `process_apis.parquet`, `process_steps.parquet` | Process to table and process to API operation (views of `chain.parquet`: its distinct pairs), and ordered steps |
| `data/security_groups.parquet` | Security groups per area with typical domains and processes |
| `data/health_checks.parquet` | Health check catalogue (from `backlog/health/checks.json`): pillar, domain, severity, metric, thresholds, query type and source, frameworks, tables. Tenant-free fields only; `pipeline/health_checks.py` fails the build if text from the demo tenant capture gets through |
| `data/security_crosswalk.parquet` | **Security crosswalk (MAP-012)**: one row per Workday security domain and knowledge base in `security/sensitivity/domain_classes.csv`, with its sensitivity class, the target roles that may read (`target_readers`) or change (`target_writers`) that class under the core access rules (`role_class_grant` in `blueprint/core/migrations`), a policy sentence, and `source = inferred`, `confidence = low` (classes come from domain names and KB labels, not a tenant). Catalog domains with no row are the unmapped list: `select distinct domain from dom anti join xwalk using (domain)`. Built by `pipeline/security_crosswalk.py`; shown on the Security tab; SQL view `xwalk` |
| `data/migration_coverage.parquet` | **Migration field coverage (MAP-009)**: one row per target column of `blueprint/finance/schema.sql`, the PSA KB's `postgres_schema.sql` and the HR schema (`blueprint/hr/schema.sql` and the core tables HR owns, column level since MAP-031), with `feed_type` (web_service, data_lake, raas_report, defaulted or none), the operation and response field or catalog column that would feed it, `match_basis`, `generated` for columns the new system makes, `source = inferred` and confidence medium (hand maps, including the migration maps `blueprint/finance/migration_map.csv` (MAP-030) and `blueprint/hr/migration_map.csv` (MAP-031), and the crosswalk) or low (name match). `defaulted` marks columns the loader or the new system sets (configuration, audit streams, constants). Built by `pipeline/migration_coverage.py`; shown in the Coverage view (percent covered per table, worst first, the worklist, and the set-by-system columns apart); SQL view `mig` |
| `data/extraction_plan.parquet` | **Extraction plan (MAP-016)**: one row per Workday table the HR, PSA and Finance crosswalks map, in foreign-key order (`step`; a referenced table comes first). Each names the read-only operation that returns it (`chosen_by`: a knowledge base's named operation from `pipeline/extraction_prefer.json`, else the best map link), `first_call` for the row that calls it, `depends_on` and `fk_reasons`, and `exceptions` for references in a cycle or to the table itself, loaded in a second pass. `gap` marks tables no read-only operation returns (custom report or Data Lake). Derived from the public map only; nothing here calls a tenant. Built by `pipeline/extraction_plan.py` |
| `data/api_fields.parquet` | **API field layer (MAP-019)**: one row per request or response field of the essential migration operations (154 operations: Finance from `blueprint/finance/apis.md`, HR from the HR KB's key operations, PSA from the PSA KB's migration pull order), with path, XSD type, minOccurs/maxOccurs, required, `version` of the published Workday schema it was read from, `source = public_api_directory`. The fields describe the published interface, not what a given tenant has configured. Lists and worklist in `api_fields/`; built by `pipeline/api_fields.py`; SQL view `fld`, and in a process's detail an operation with fields opens its field list |
| `data/blueprint/*.json` | Rendered Blueprint tab, one file per pane (from `blueprint/`) |
| `data/*.arrow` | Same data as Arrow IPC, used only if the browser can't load DuckDB's Parquet extension |

Parquet is the source of truth; open it with DuckDB, pandas, Polars, etc.

```sql
-- duckdb CLI
select area, subarea, count(*) from 'data/tables.parquet' group by all;
```

Trace one process through the chain (explorer SQL tab: use `chain` instead of the file path):

```sql
-- Expense Report Event: its tables, operations and security domains, each row naming its knowledge base
select kb, table_id, bp_access, op_id, domain_ids, evidence_grade, src_table_to_bp, src_bp_to_op
from 'data/chain.parquet' where bp_id = 'expense_report_event'
order by evidence_grade, table_id nulls last, op_id;
```

## MCP server

Agents can query the map through a read-only MCP endpoint at `https://workday-data-map.wdmap.workers.dev/mcp` with read-only tools (find_object, describe_table, trace_chain, list_operations_for, who_can_see, compare_to_target_schema, search_map, list_checks, explain_check). See `mcp/README.md`.

## Smoke tests (Playwright)
Headless browser checks that every explorer tab loads and queries through DuckDB-WASM (including the Arrow fallback) and that `/mcp` lists its tools and returns source-tagged rows. `e2e/exposure.spec.js` checks known non-public paths are not served once SEC-003 lands.

```
npm ci && npx playwright install chromium
npm run e2e                                              # local copy of the site (e2e/serve.mjs)
# once pipeline/publish.mjs exists, run `node pipeline/publish.mjs` first so public/ is current
BASE_URL=https://workday-data-map.wdmap.workers.dev npm run e2e # a live deployment
```
CI (`.github/workflows/e2e.yml`) runs them on every pull request against the local copy, after each push to main against production once Vercel has deployed that commit, and daily. Every test aborts and fails on a request to any host other than the site's own (MAP-010), so they need no internet against the local copy.

## Rebuild

`pipeline/run.sh` regenerates `data/` from the first-stage catalog tables (`data/{tables,columns,relationships,domains,apis}.parquet`) and the pinned snapshot of the HR / Finance / PSA knowledge bases in `kb/snapshot/`. It also renders `blueprint/` into `data/blueprint/` (one file per pane), then writes `data/manifest.json`.

The explorer pipeline, the MCP bundle and the validator all read the knowledge bases through one loader, `kb/snapshot.py`, from that one snapshot. `python3 -m kb.refresh` re-copies the masters from the research threads into it (without `source/`, `scripts/` or tenant files) and prints the diff; see `kb/kb-contract.md`, "Snapshot".

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.lock
. .venv/bin/activate
pipeline/run.sh        # rebuild data/ (Parquet, Arrow, manifest.json)
python -m pytest       # check the invariants and the manifest
```

- `requirements.lock` pins every package to an exact version. With those pins the build is byte-for-byte reproducible.
- `data/manifest.json` records the sha256 of every source file (and export date per source), the hash of each knowledge base snapshot (`knowledge_bases`, also in the MCP bundle's `meta.kb_snapshots`), a hash of `blueprint/`, the row count and sha256 of every output, and a hash of the pipeline code + lock file.
- The raw Workday exports (the Data Cloud catalog export and the API operation list) are not in this repository (SEC-035). They are kept in the project's private file store, and `pipeline/source/SOURCES.json` records each one's origin, export date, sha256, size and the first-stage files it builds. With `PIPELINE_SOURCE_DIR` pointing at them, `pipeline/run.sh` checks the hashes and rebuilds the first stage too; without it, every later stage runs from the committed first-stage outputs, which is all a blueprint or knowledge-base change needs. A test fails if a raw export, or any spreadsheet, is committed again. A new export means new hashes in `SOURCES.json` and new first-stage outputs in the same change.
- `tests/test_pipeline.py` asserts the invariants in `LESSONS.md` (header row 3, one PK per table, 1,250 tables, operation count, FK targets exist, Parquet = Arrow, manifest matches). Expected counts are constants at the top of the file; change them in the same commit as new source exports.
- CI (`.github/workflows/pipeline.yml`) runs the tests, validates the three snapshots (`python -m kb.validate --all --fail-on integrity`), rebuilds `data/`, `mcp/data/` and `kb/reports/`, and fails if the rebuild differs from what is committed.
- `python -m kb.reconcile` (MAP-006) writes `kb/reports/reconcile.csv` and `reconcile.md`: every table, process, operation, security domain and group that two knowledge bases both describe, with both values, sources and files, typed `table_area`, `bp_alias`, `op_link`, `domain_mapping`, `group_mapping` or `tenant_vs_inferred`, and an empty `proposed_resolution` column for a person. It reads the rebuilt `data/`, so CI runs it after `pipeline/run.sh` and checks it for drift. Values read from a tenant are withheld (SEC-003).

## Blueprint

`blueprint/README.md` is the shared design for free-to-run, AI-native HR, Finance and PSA systems. Each area folder has its detailed design, docs and a proposed Postgres `schema.sql`.

Area grouping is heuristic (regex over security domains and table names, plus overrides) in `pipeline/build.py`. Edit `RULES` / `OVERRIDES` and rerun.

See `LESSONS.md` for gotchas. How this was built, and how to repeat it: `docs/PLAYBOOK.md` and `docs/BUILD_LOG.md`.
