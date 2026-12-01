# Workday Data Map

An explorable map of the Workday data model (tables, fields, relationships, security domains, API operations), plus blueprints for building free-to-run HR, Finance and PSA systems.

Static site: `index.html` + `app.js`, data in `data/`. Queries run in the browser with [DuckDB-WASM](https://duckdb.org/docs/api/wasm/overview); nothing server-side, so it hosts free on Vercel.

## Data

| File | What |
|---|---|
| `data/tables.parquet` | One row per table: business object, area/sub-area, security domains, column count, in/out link counts |
| `data/columns.parquet` | One row per column: field name, type, key (PK/FK/FK[]), referenced tables, description, column-level domains |
| `data/relationships.parquet` | FK edges between tables (`many` = multi-valued FK[], `polymorphic` = FK can point to several tables) |
| `data/domains.parquet` | Security domain to table/column assignments |
| `data/apis.parquet` | Workday API operations (from the Workday MCP catalog), with a best-effort match to tables by name |
| `data/processes.parquet` | HR / Finance / PSA business processes: purpose, steps, initiating and approving security groups, source |
| `data/process_tables.parquet`, `process_apis.parquet`, `process_steps.parquet` | Process to table, process to API operation, ordered steps |
| `data/security_groups.parquet` | Security groups per area with typical domains and processes |
| `data/blueprint.json` | Rendered Blueprint tab (from `blueprint/*.md`) |
| `data/*.arrow` | Same data as Arrow IPC, used only if the browser can't load DuckDB's Parquet extension |

Parquet is the source of truth; open it with DuckDB, pandas, Polars, etc.

```sql
-- duckdb CLI
select area, subarea, count(*) from 'data/tables.parquet' group by all;
```

## MCP server

Agents can query the map through a read-only MCP endpoint at `https://workday-data-map.vercel.app/mcp` with six tools (find_object, describe_table, trace_chain, list_operations_for, who_can_see, compare_to_target_schema). See `mcp/README.md`.

## Rebuild

`pipeline/run.sh` regenerates `data/` from `pipeline/source/`: the Data Cloud catalog export, the API operation list, and the HR / Finance / PSA knowledge bases built by the research threads (`pipeline/source/kb/`, copied from the project's shared files).

## Blueprint

`blueprint/README.md` is the shared design for free-to-run, AI-native HR, Finance and PSA systems. Each area folder has its detailed design, docs and a proposed Postgres `schema.sql`.

Area grouping is heuristic (regex over security domains and table names, plus overrides) in `pipeline/build.py`. Edit `RULES` / `OVERRIDES` and rerun.

See `LESSONS.md` for gotchas.
