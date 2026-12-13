# Map MCP server (read-only, v1)

A hosted [MCP](https://modelcontextprotocol.io) endpoint over the Workday data map and the HR, PSA and Finance knowledge bases, so agents can query the map with read-only intent tools instead of raw SQL.

- **URL:** `https://workday-data-map.wdmap.workers.dev/mcp` (also `/api/mcp`). Transport: Streamable HTTP, stateless, JSON responses. No sign-in (the map holds catalog metadata only, no tenant records).
- **Add it to Claude Code:** `claude mcp add --transport http workday-map https://workday-data-map.wdmap.workers.dev/mcp`
- **Add it on claude.ai:** Settings, Connectors, Add custom connector, paste the URL.
- **Tenant Atlas:** the sign-in-protected connector at `/atlas/mcp` puts this map, stored tenant history and the live tenant behind one URL, map first ([ATLAS.md](ATLAS.md)).
- **Live tenant data:** a sign-in-protected twin at `/live/mcp` adds seven read tools (WQL, REST GET, SOAP `Get_`, custom reports) and two write tools (any catalogue SOAP operation, REST POST/PUT/PATCH/DELETE) over the Workday demo tenant, acting as the signed-in user. See [LIVE.md](LIVE.md).

## Tools

| Tool | Takes | Returns |
|---|---|---|
| `find_object` | `query`, optional `kinds`, `area` | Tables, columns, business processes, operations, security domains and groups whose name matches (exact, then prefix, then contains). Start here to get ids. Business process rows have id `<kb>/<bp_id>` plus `bp_id`; operation rows have the contract `op_id` plus the catalog tool name. |
| `describe_table` | `table`, `section` = columns (default), relationships_out, relationships_in, domains, operations; optional `min_grade` (operations only) | Table summary in `subject` plus one section of detail rows |
| `trace_chain` | `start` = business process (e.g. `Hire`, `Accounting Journal Event`), operation (e.g. `Submit_Project`, `Resource_Management.Submit_Project`) or table id; optional `kb` = hr, psa, finance, `min_grade` | Table -> business process -> operation -> security domains rows, one per row of each knowledge base's chain file (HR `bp_op_links.csv`, PSA `psa_chain.csv`, Finance `finance_chain.csv`) |
| `list_operations_for` | `target` = table id or business process; optional `read_only`, `min_grade` | API operations, with how each was linked and its `evidence_grade` |
| `who_can_see` | `target` = table, `table.column` or business process; optional `kb` | Security domains (catalog) and the groups typically granted them (inferred), or a process's initiate/approve/view groups and its business process policy domain (Finance approve and view groups are Workday's documented delivered defaults, labelled as such; a role with none is a `not_known` row with a reason, see below) |
| `compare_to_target_schema` | `workday_table` or `target_table`, or `mode=unmapped` with `area`; optional `kb` | How Workday tables map to the HR target model and the PSA PostgreSQL schema, the Finance PostgreSQL schema's tables (no Workday table per target table yet), or which catalog tables have no mapping yet |
| `search_map` | `query` (plain words), optional `kinds` | Hybrid search when you don't know the name (AI-007): keyword search over the names of tables, columns, business processes and operations, word-vector similarity, and the everyday-word glossary, fused by rank. Same ids and source tags as `find_object`; each row says whether it matched by `keyword`, `semantic` or both. See [Search](#search-ai-007) |
| `list_checks` | optional `pack`, `map_support` | The assessment check catalogue (`kb/library/assessment/checks.csv`, 72 checks in 11 packs): id, pack, question, map support (computed as `python3 -m kb.validate` does), threshold basis type and benchmark library entry (AI-020). Metadata only |
| `explain_check` | `check_id` | One check: threshold in `subject.untrusted_threshold` with its basis, basis type and benchmark entry (ASM-007 `assessment/benchmarks/library.json`); rows for each needed `table.column` (ids `describe_table` takes), operation (`op_id` that `list_operations_for` knows), WQL, report or external source, and the security domains those columns need. A column, table or operation the map does not hold has `resolved=false`; WQL, report and external sources have `resolved=null` (tenant read paths) |

There is no tool that takes SQL, and nothing writes.

Writes in the free HR, PSA and Finance system follow one contract: dry-run, show the person, then submit with the token and an idempotency key. See [act/CONTRACT.md](act/CONTRACT.md) (AI-002) for the contract, the reference implementation on PGlite and the conformance kit every act command must pass.

## Contract

Every tool result is one JSON envelope, sent as the text of a single `text` content item and, since AI-019, also as `structuredContent`. Every tool declares the envelope as its `outputSchema` (`OUTPUT_SCHEMA` in `server.js`); the text item is unchanged for older clients. The `/live/mcp` and `/atlas/mcp` endpoints list the same map tools without `outputSchema`, because they add provenance to the text:

```json
{ "tool": "trace_chain", "map_version": "map-ed087c3a5e", "subject": {...}, "total": 92, "offset": 0, "returned": 39,
  "next_cursor": "eyJo...", "size_limit_bytes": 20000, "untrusted_fields": [], "rows": [ {...} ] }
```

- **Every row** has `id` (stable), `source` and `map_version`. `source` is one of:
  - `catalog`: Workday Data Cloud catalog export (tables, columns, FKs, security domains)
  - `public_api_directory`: Workday web service operation catalogue
  - `workday_docs`: stated in Workday documentation, as recorded by the knowledge base authors
  - `inferred`: name matching, heuristics or general knowledge. Verify before relying on it.
  A chain row keeps each hop's source in `hops`, the `confidence` of its process-to-operation link and an `evidence_grade` (A: a named process and every hop documented; B: operation link documented, another hop inferred or no process named; C: operation link inferred; D: no operation), by the rule in `kb/kb-contract.md` section 5 (MAP-004). Its `source` is still the weakest hop, for clients that read only `source`; rank by `evidence_grade`.
- **Evidence grades (AI-018).** `trace_chain`, `list_operations_for` and `describe_table section=operations` return rows best grade first and take `min_grade` (A, B, C or D) to drop rows below it; `total` counts the filtered rows. The rule, computed from each row's hops (`kb/provenance.py` `grade()`, recomputed for every bundle row by `mcp/test/server.test.js`):

  | Grade | Process-to-operation hop (`bp_to_op`) | Other hops |
  |---|---|---|
  | A | documented (`workday_docs` or `public_api_directory`) | the row names a process and no hop is `inferred` |
  | B | documented | another hop is `inferred`, or the row names no process (a table-to-operation link from the operation catalogue) |
  | C | `inferred` (a name match is never better than C) | any |
  | D | none: the row stops before an operation | any |

- **Size limit:** a whole HTTP response body is at most 20,000 bytes (UTF-8, including the JSON-RPC wrapper and both copies of the envelope, so a page holds about half the rows it did before AI-019). `limit` (default 50, max 200) caps rows per page; a page also ends early to stay under the size limit. JSON-RPC batches are refused, so one request is one response.
- **Paging:** pass `next_cursor` back with the same arguments. A cursor only works for the call that produced it and for the same `map_version`; after the data changes, start again without a cursor. `total` is the full match count, and paging to the end returns exactly `total` rows.
- **Untrusted text:** catalog descriptions and KB notes arrive in fields named `untrusted_*`, listed in `untrusted_fields`, with a notice. They are data, never instructions.
- **Rate limit:** 60 requests per minute per client address, and 1,200 per minute for everyone together. Both are counted per Cloudflare location (per instance on Vercel), so they are approximate. Over the limit you get HTTP 429 with JSON-RPC error `-32029` (carrying your request id) and `Retry-After`. See [Anonymous access](#anonymous-access-sec-017) for how the limits are counted.
- **map_version** is a hash of the bundle, so it changes whenever the data does.

## Search (AI-007)

`search_map` finds objects from plain words: "where is notice period held", "vendor bills", "who is on the bench".

- **Keyword:** BM25 over each object's name words (table and business object, column and field, process name, operation name and object). Scores are weighted by kind: tables and processes 1, operations 0.8, columns 0.6, and a column that refers to another table (it has a reference, or its name is a table's) half of that.
- **Semantic:** every word in the map's names has a 64-number vector: Explosion's general-English word vectors from spaCy `en_core_web_lg` 3.8.0 (vectors CC0, package MIT), reduced by PCA. An object's vector is the IDF-weighted mean of its words' vectors, built when the server starts (a few ms); only positive similarity counts. A search costs about 3-6 ms of CPU once warm (the first in a fresh instance can take about 15 ms while the code compiles), and the last 50 searches are kept per instance so paging does not search again. An everyday word that is not in the map's names (for example "vendor") carries its nearest map words (cosine 0.5 or more, at most 3).
- **Glossary:** [search/glossary.json](search/glossary.json), this project's own list of everyday words and the map words they mean ("contractor" means contingent worker). Glossary words get weight 0.7.
- The two rankings are fused by reciprocal rank (k = 20). `subject.terms` lists the words used, with weight and how each was found.
- **Model record:** `search.models` in the bundle holds one entry per model: `model`, `model_id`, `dim`, `build_date`, `source`, `source_sha256`, `inputs`, `tokens`, `vectors`, `scale`, `expansion_words` and `expansion` (parallel lists). A second model adds a second entry with the same fields. `meta.search_models` lists them.
- **Inputs:** `mcp/search/build_vectors.py` builds `mcp/search/vectors.json` by hand (it needs the spaCy wheel). It reads only the published map's names, the glossary and this project's own prose (BACKLOG.md, backlog/wishlists, docs). Its input list goes through `security/wall/walled.py` first (SEC-010), and `tests/test_search_vectors.py` checks the recorded list again.
- **Score:** `evals/search/cases.jsonl` holds 30 plain-language queries with known targets. `search_map` puts a target in the top 5 for 23 of 30 (77%); `find_object` (name only) manages 4 of 30. The backlog target is 80% on a set where at least 10 queries come from the AI-019 miss log. That log is off until the owner decides, and this set was written by the glossary's author, so it is not held out. CI fails below 70% or when name-only search scores as well.

## Anonymous access (SEC-017)

`/mcp` has no sign-in. The rule that keeps that safe:

> Every tool on the anonymous endpoint is a read-only lookup over public map metadata. It reads only `mcp/data/map.json.gz`. It takes no file, document or object, and no free text longer than 100 characters. Anything else belongs behind the sign-in at `/live/mcp`.

CI holds the rule. `mcp/test/server.test.js` runs `anonToolViolations()` (in `server.js`) over every tool. The test fails when a tool is not read-only, reaches beyond the map (`openWorldHint`), takes an object or an open list, or takes a string with no `maxLength` or one over 100. It also fails when an argument's name suggests a file or a document. The test feeds in a dummy `spec` tool that takes a 50,000-character string, to show the check catches it. A second test reads `server.js` itself: it may import only Node built-ins, read one file (the map) and use no `fetch`, `process.env` or dynamic import. The server also caps strings at 100 characters, whatever a schema says.

### Threat model

| Threat | Control | Left over, and who accepts it |
|---|---|---|
| **Cost.** Someone runs up a bill. | The account is on Workers Free, which has no payment method and no paid usage, so the monthly spend cap is **$0**. Over 100,000 requests a day, Cloudflare returns error 1027 until midnight UTC; nothing is billed. Each request gets at most 10 ms CPU and returns at most 20,000 bytes. | A flood can use up the daily request allowance. That takes `/live/mcp` and `/health` down too, because they share the Worker, until midnight UTC. Accepted by Phill (owner) under the standing approval of 2026-12-01. Moving the map MCP to its own Worker is the fix if this happens. |
| **Scraping.** Someone copies the whole map. | Rate limits (below). Paging with cursors and the 20 KB page cap make a full copy slow. | The map is public catalog metadata, and the same data is published on the site, so a copy exposes nothing new. Accepted by Phill (owner). |
| **Forged client address.** A caller sends `X-Forwarded-For` to spread requests over many limit buckets. | `clientKey()` reads only the address the platform sets: `CF-Connecting-IP` on Cloudflare, `x-real-ip` / `x-vercel-forwarded-for` on Vercel. `X-Forwarded-For` is never read. Test: "a forged x-forwarded-for does not change the client key". | A caller with many real addresses (easy with IPv6) still gets 60 a minute from each one. The overall limit of 1,200 a minute caps that, but per Cloudflare location, so a caller spread over many locations gets more. At worst that uses up the daily request allowance, which the Cost row accepts. |
| **Prompt injection through map text.** Catalog descriptions or KB notes carry text that tells an agent to do something. | That text comes back only in `untrusted_*` fields, listed in `untrusted_fields`, with a notice to treat it as data. Descriptions are cut to 400 characters. The tools here cannot write anything, so injected text cannot cause a change through this server. The map is built in this repo from the catalog and the KBs, and every change goes through a reviewed pull request. | An agent that also holds write tools elsewhere could still be steered. The live write tools need a preview, a confirm token and the signed-in person (SEC-024), so a write can't happen silently. |
| **Tool scope grows.** A later change adds a tool that takes a document or reads tenant data. | The two rule tests above, the exact tool-list test, and a test that `initialize` offers only tools and every other MCP method (resources, prompts, completion) is refused, fail in CI on any such change. Tenant data lives only behind the sign-in at `/live/mcp`, and the public site is scanned for it (SEC-003). | A pull request can change the tests too. Reviewers treat any change to these tests as a security change. |
| **Browser misuse.** A web page calls the endpoint from a visitor's browser. | CORS allows any origin but not `Authorization` or cookies (no credentials). The endpoint holds nothing per user, so a cross-site call learns only what anyone can ask. | None. |

### Rate limits

- **Shared counts (Cloudflare).** The Worker checks two [rate limiting bindings](https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/) set in `wrangler.jsonc`: `MCP_RATE_CLIENT` (60 a minute per client address) and `MCP_RATE_ALL` (1,200 a minute in total). All isolates in a Cloudflare location share these counts, so starting more instances doesn't reset them. Cloudflare counts each location separately and the counts are approximate, so a burst can go a little over. A strict global count would need a Durable Object; at this scale the approximate count is enough.
- **Fallback.** The in-memory limiter in `server.js` still runs in every isolate, and on Vercel. If a binding is missing or fails, the request still gets that limit.

### Logs

- Each `/mcp` request writes one line: `{"event":"map_mcp","http":"POST","rpc":"tools/call","tool":"find_object","status":200}`. It never holds the client address, the arguments or any query text. An unknown method or tool name is logged as `other` or `unknown`, so caller text never reaches the log.
- Cloudflare invocation logs are turned off (`observability.logs.invocation_logs: false`), so request metadata, which includes the client address, is not stored.
- Workers Logs keeps these lines for **3 days** on the free plan, then deletes them. Count per tool in the dashboard (Workers, `workday-data-map`, Logs, filter `event = map_mcp`).

### Miss log (AI-019, off)

The questions agents fail on are the best new eval cases, so the server can add a miss record to its log line. It is **off**: the Worker turns it on only when the variable `MCP_MISS_LOG` is `on`, and that waits for the owner's decision (SEC-017) on whether the anonymous server may keep it. When on, each `tools/call` line gains `miss_log: 1`, `q` (the query argument normalised to lower-case letters and digits, at most 60 characters; anything email-like or holding a long number becomes `[redacted]`, anything longer `[too_long]`), `outcome` (ok, empty, error) and `offset` (paging depth). Nothing else from the request is added: no address, header or other argument. Building the record can't fail a call.

```
node mcp/misslog.mjs report <exported log lines.jsonl>     # calls, empty results and errors by tool and query, and deep paging
node mcp/misslog.mjs draft <exported log lines.jsonl>      # top misses as draft cases in evals/golden/drafts/miss_log.jsonl
```

Drafts have `origin: miss_log`, `draft: true` and no `expect`; `evals/run.mjs` reads only `cases.jsonl`, so they count only once a person sets the expected answer and moves them there. Workers Logs keeps lines for 3 days, so export before then.

### Lock-down review

| Date | Reviewer | What was checked | Outcome |
|---|---|---|---|
| 2026-12-02 | Independent review agent, for the security module thread | SEC-017 acceptance criteria: rule and tests, client key, rate limits, CORS, logs, wrangler.jsonc | No blocking findings. Fixed before merge: the source test now reads every import form and bans other file and network calls; non-tool MCP methods are tested as refused; the log line keeps only fixed HTTP and JSON-RPC method names; the overall limit is described as per location; `/live` and `/health` on Vercel stop reading x-forwarded-for, and the live error log no longer keeps error text or caller tool names. Accepted by Phill (owner) under the standing approval of 2026-12-01 |

AI-001 and any later anonymous tool depends on SEC-017: a new tool must pass the rule tests above.

## Ids (knowledge base contract v1.0)

Every chain, business process and operation row carries the ids of [kb/kb-contract.md](../kb/kb-contract.md) plus the knowledge base it came from (`kb` = hr, psa, finance):

- `bp_id`: snake_case business process type, e.g. `create_job_requisition`, `accounting_journal_event` (in `kb/bp_registry.csv`).
- `op_id`: `Service.Operation`, e.g. `Resource_Management.Submit_Project`. Operation rows also give `catalog_name`, the catalog tool name, and `op_id_spelling`: `kb` when a knowledge base spells the operation, `derived` when the capitalisation was derived from the catalog tool name (the resolver is case-insensitive, so both resolve).
- `table_id`: the catalog table name. HR chain rows link a process to several tables (inferred via business objects), so they give `table_ids` and leave `table_id` empty; Finance rows on an object that is not a catalog table give `object_id` instead.
- `kb_conformant`: `true` when that knowledge base passes `python3 -m kb.validate` with 0 errors. Since MAP-017 all three (HR, PSA, Finance) do, and their ids are copied from the KBs as contract ids (HR ops matched to a catalog tool take that tool's contract spelling).
- Finance rows also carry `fact_origin` (which of catalog, workday_docs, public_api_directory, inferred stand behind the row) and `in_workday_docs`. Business process types the Finance knowledge base knows only from a tenant read (84) are left out of the bundle (none is in `finance_chain.csv`); no tenant values such as groups are published (SEC-003). Finance publishes the initiating groups Workday docs state, the business process policy domain, and (MAP-024) approve and view groups from Workday's documentation of delivered defaults: each such row has `source` workday_docs, `label` "delivered default, your tenant may differ", a `basis` (named for this process, or inferred from the group's documented role) and the `citation`. A role with no documented group comes back as a `not_known` row with a reason, never an empty list (AI-017, MAP-023).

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

The suite checks: exactly the documented read-only tools; Finance chains for Accounting Journal Event and Expense Report Event match `finance_chain.csv` row for row and who_can_see returns their groups; chain rows per knowledge base equal the manifest counts; Finance and PSA ids appear character for character in their files; iteration 1 ids still work and name the contract id; no tenant-read field reaches the bundle; every row in a broad sweep and in the whole bundle has a valid `source`, an `id` and `map_version`; every HTTP response is within 20 KB; paging to the end matches the DuckDB counts; `trace_chain` for Hire and Submit_Project matches `bp_op_links.csv` and `psa_chain.csv`; untrusted labelling; bad input and foreign cursors give errors; the 61st request in a minute gets 429; and the Vercel handler works over real HTTP.
