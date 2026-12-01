# Map MCP server (read-only, v1)

A hosted [MCP](https://modelcontextprotocol.io) endpoint over the Workday data map, so agents can query the map with six intent tools instead of raw SQL.

- **URL:** `https://workday-data-map.vercel.app/mcp` (also `/api/mcp`). Transport: Streamable HTTP, stateless, JSON responses. No sign-in (the map holds catalog metadata only, no tenant records).
- **Add it to Claude Code:** `claude mcp add --transport http workday-map https://workday-data-map.vercel.app/mcp`
- **Add it on claude.ai:** Settings, Connectors, Add custom connector, paste the URL.
- **Live tenant data:** a sign-in-protected twin at `/live/mcp` adds seven read tools (WQL, REST GET, SOAP `Get_`, custom reports) and two write tools (any catalogue SOAP operation, REST POST/PUT/PATCH/DELETE) over the Workday demo tenant, acting as the signed-in user. See [LIVE.md](LIVE.md).

## Tools

| Tool | Takes | Returns |
|---|---|---|
| `find_object` | `query`, optional `kinds`, `area` | Tables, columns, business processes, operations, security domains and groups whose name matches (exact, then prefix, then contains). Start here to get ids. |
| `describe_table` | `table`, `section` = columns (default), relationships_out, relationships_in, domains, operations | Table summary in `subject` plus one section of detail rows |
| `trace_chain` | `start` = business process (e.g. `Hire`), operation (e.g. `Submit_Project`) or table id; optional `kb` | Table -> business process -> operation -> security domains rows, from the HR and PSA knowledge bases |
| `list_operations_for` | `target` = table id or business process; optional `read_only` | API operations, with how each was linked |
| `who_can_see` | `target` = table, `table.column` or business process; optional `kb` | Security domains (catalog) and the groups typically granted them (inferred), or a process's initiate/approve/view groups |
| `compare_to_target_schema` | `workday_table` or `target_table`, or `mode=unmapped` with `area`; optional `kb` | How Workday tables map to the HR target model and the PSA PostgreSQL schema, or which catalog tables have no mapping yet |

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

## Data

`mcp/data/map.json.gz` (about 1.3 MB) is built by `mcp/build_bundle.py` from `data/*.parquet` and the HR and PSA knowledge bases in the pinned snapshot `kb/snapshot/` (read through `kb/snapshot.py`). `meta.kb_snapshots` records the snapshot hashes, the same values as `knowledge_bases` in `data/manifest.json`. `pipeline/run.sh` rebuilds it.

## Tests

```
pip install duckdb pandas
python3 mcp/build_bundle.py        # rebuild the bundle
python3 mcp/test/duckdb_counts.py  # expected row counts straight from DuckDB over the Parquet
npm test                           # node --test, no npm install needed
```

The suite checks: exactly six read-only tools; every row in a broad sweep and in the whole bundle has a valid `source`, an `id` and `map_version`; every HTTP response is within 20 KB; paging to the end matches the DuckDB counts; `trace_chain` for Hire and Submit_Project matches `bp_op_links.csv` and `psa_chain.csv`; untrusted labelling; bad input and foreign cursors give errors; the 61st request in a minute gets 429; and the Vercel handler works over real HTTP.
