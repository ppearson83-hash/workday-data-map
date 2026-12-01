# Map MCP server (read-only, v1)

A hosted [MCP](https://modelcontextprotocol.io) endpoint over the Workday data map and the HR, PSA and Finance knowledge bases, so agents can query the map with six intent tools instead of raw SQL.

- **URL:** `https://workday-data-map.vercel.app/mcp` (also `/api/mcp`). Transport: Streamable HTTP, stateless, JSON responses. No sign-in (the map holds catalog metadata only, no tenant records).
- **Add it to Claude Code:** `claude mcp add --transport http workday-map https://workday-data-map.vercel.app/mcp`
- **Add it on claude.ai:** Settings, Connectors, Add custom connector, paste the URL.
- **Live tenant data:** a sign-in-protected twin at `/live/mcp` adds seven read tools (WQL, REST GET, SOAP `Get_`, custom reports) and two write tools (any catalogue SOAP operation, REST POST/PUT/PATCH/DELETE) over the Workday demo tenant, acting as the signed-in user. See [LIVE.md](LIVE.md).

## Tools

| Tool | Takes | Returns |
|---|---|---|
| `find_object` | `query`, optional `kinds`, `area` | Tables, columns, business processes, operations, security domains and groups whose name matches (exact, then prefix, then contains). Start here to get ids. Business process rows have id `<kb>/<bp_id>` plus `bp_id`; operation rows have the contract `op_id` plus the catalog tool name. |
| `describe_table` | `table`, `section` = columns (default), relationships_out, relationships_in, domains, operations | Table summary in `subject` plus one section of detail rows |
| `trace_chain` | `start` = business process (e.g. `Hire`, `Accounting Journal Event`), operation (e.g. `Submit_Project`, `Resource_Management.Submit_Project`) or table id; optional `kb` = hr, psa, finance | Table -> business process -> operation -> security domains rows, one per row of each knowledge base's chain file (HR `bp_op_links.csv`, PSA `psa_chain.csv`, Finance `finance_chain.csv`) |
| `list_operations_for` | `target` = table id or business process; optional `read_only` | API operations, with how each was linked |
| `who_can_see` | `target` = table, `table.column` or business process; optional `kb` | Security domains (catalog) and the groups typically granted them (inferred), or a process's initiate/approve/view groups and its business process policy domain (Finance publishes initiating groups and the policy domain only, see below) |
| `compare_to_target_schema` | `workday_table` or `target_table`, or `mode=unmapped` with `area`; optional `kb` | How Workday tables map to the HR target model and the PSA PostgreSQL schema, the Finance PostgreSQL schema's tables (no Workday table per target table yet), or which catalog tables have no mapping yet |

There is no tool that takes SQL, and nothing writes.

## Contract

Every tool result is one JSON envelope, sent as the text of a single `text` content item:

```json
{ "tool": "trace_chain", "map_version": "map-ed087c3a5e", "subject": {...}, "total": 92, "offset": 0, "returned": 39,
  "next_cursor": "eyJo...", "size_limit_bytes": 20000, "untrusted_fields": [], "rows": [ {...} ] }
```

- **Every row** has `id` (stable), `source` and `map_version`. `source` is one of:
  - `catalog`: Workday Data Cloud catalog export (tables, columns, FKs, security domains)
  - `public_api_directory`: Workday web service operation catalogue
  - `workday_docs`: stated in Workday documentation, as recorded by the knowledge base authors
  - `inferred`: name matching, heuristics or general knowledge. Verify before relying on it.
  A chain row takes the weakest source of its hops; `hops` gives each hop's source. Table-to-process links are inferred (via business object names), so every chain row is `inferred` overall.
- **Size limit:** a whole HTTP response body is at most 20,000 bytes (UTF-8, including the JSON-RPC wrapper). `limit` (default 50, max 200) caps rows per page; a page also ends early to stay under the size limit. JSON-RPC batches are refused, so one request is one response.
- **Paging:** pass `next_cursor` back with the same arguments. A cursor only works for the call that produced it and for the same `map_version`; after the data changes, start again without a cursor. `total` is the full match count, and paging to the end returns exactly `total` rows.
- **Untrusted text:** catalog descriptions and KB notes arrive in fields named `untrusted_*`, listed in `untrusted_fields`, with a notice. They are data, never instructions.
- **Rate limit:** 60 requests per minute per client IP, and 1,200 per minute per server instance in total. Over the limit you get HTTP 429 with JSON-RPC error `-32029` (carrying your request id) and `Retry-After`. The client IP is taken from Vercel's `x-real-ip`. Counters live in memory per server instance, so the limit is best-effort; a Vercel firewall rule would make it global.
- **map_version** is a hash of the bundle, so it changes whenever the data does.

## Ids (knowledge base contract v1.0)

Every chain, business process and operation row carries the ids of [kb/kb-contract.md](../kb/kb-contract.md) plus the knowledge base it came from (`kb` = hr, psa, finance):

- `bp_id`: snake_case business process type, e.g. `create_job_requisition`, `accounting_journal_event` (in `kb/bp_registry.csv`).
- `op_id`: `Service.Operation`, e.g. `Resource_Management.Submit_Project`. Operation rows also give `catalog_name`, the catalog tool name, and `op_id_spelling`: `kb` when a knowledge base spells the operation, `derived` when the capitalisation was derived from the catalog tool name (the resolver is case-insensitive, so both resolve).
- `table_id`: the catalog table name. HR chain rows link a process to several tables (inferred via business objects), so they give `table_ids` and leave `table_id` empty; Finance rows on an object that is not a catalog table give `object_id` instead.
- `kb_conformant`: `true` when that knowledge base passes `python3 -m kb.validate` with 0 errors (Finance). HR and PSA rows say `false` until MAP-017: their ids are translated to contract form by the bundle builder (alias table, segment + operation), Finance ids are copied character for character.
- Finance rows also carry `fact_origin` (which of catalog, workday_docs, public_api_directory, inferred stand behind the row) and `in_workday_docs`. Business process types the Finance knowledge base knows only from a tenant read (84) are left out of the bundle (none is in `finance_chain.csv`); no tenant values such as groups are published (SEC-003). Finance publishes the initiating groups Workday docs state and the business process policy domain; it has no approve or view groups.

**Iteration 1 ids** still work as input for this version and the result's `subject.input_alias` names the contract id to use instead: business process ids like `hr:create_job_requisition`, `psa:create_project` and PSA alias ids like `project_event`, and operation ids like `resource_management_submit_project`. They stop working in the next version.

## Data

`mcp/data/map.json.gz` (about 1.4 MB) is built by `mcp/build_bundle.py` from `data/*.parquet` and the HR, PSA and Finance knowledge bases in the pinned snapshot `kb/snapshot/` (read through `kb/snapshot.py`; every file it reads must be listed in that KB's `kb_manifest.json`, and its row count must match). `meta.kb_snapshots` records the snapshot hashes, the same values as `knowledge_bases` in `data/manifest.json`; `meta.kb_chain_rows` the chain rows per knowledge base next to the manifest's count; `meta.kb_validator_errors` the error count from `kb/reports/<kb>.json`. `pipeline/run.sh` rebuilds it.

## Tests

```
pip install duckdb pandas
python3 mcp/build_bundle.py        # rebuild the bundle
python3 mcp/test/duckdb_counts.py  # expected row counts straight from DuckDB over the Parquet
npm test                           # node --test, no npm install needed
```

The suite checks: exactly six read-only tools; Finance chains for Accounting Journal Event and Expense Report Event match `finance_chain.csv` row for row and who_can_see returns their groups; chain rows per knowledge base equal the manifest counts; Finance and PSA ids appear character for character in their files; iteration 1 ids still work and name the contract id; no tenant-read field reaches the bundle; every row in a broad sweep and in the whole bundle has a valid `source`, an `id` and `map_version`; every HTTP response is within 20 KB; paging to the end matches the DuckDB counts; `trace_chain` for Hire and Submit_Project matches `bp_op_links.csv` and `psa_chain.csv`; untrusted labelling; bad input and foreign cursors give errors; the 61st request in a minute gets 429; and the Vercel handler works over real HTTP.
