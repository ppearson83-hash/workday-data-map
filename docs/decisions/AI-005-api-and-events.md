# AI-005: one API document and one event catalogue

Status: decided, 2 December 2026. Owner: Platform. Generated files: `mcp/act/registry/generated/openapi.json` and
`mcp/act/registry/generated/events.json`, both written by `node mcp/act/registry/build.mjs` from the command registry.

## The question

The HR blueprint (`kb/snapshot/hr/docs/ai-native-design.md`, section 5) and the PSA blueprint
(`kb/snapshot/psa/apis/api_design_ai_native.md`) each sketched an API. They agree on the ideas: commands that emit
events, approval as data, dry runs, and agents subscribing to events instead of polling. They differ on the shape. An
agent or an integration should meet one shape, so this record picks one and lists every difference.

## Decision

1. **Writes are commands; reads are resources.**
   - Every change goes through a registry command under the act/1 contract (`mcp/act/CONTRACT.md`):
     - `POST /commands/{module}/{name}/dry-run` returns the diff, the routing and a token;
     - `POST /commands/{module}/{name}/submit` takes the same input, the token and an `idempotency_key`, all in the
       body, exactly as the engine and the MCP tools take them.
   - Reads are plain resources (`/catalog/tables`, `/events`, and later `/workers`, `/projects` and so on) with
     cursor pagination.
2. **One event envelope: CloudEvents 1.0, structured JSON.**
   - The standard attributes are `id`, `source`, `type`, `subject`, `time`, `dataschema` and `data`. `dataschema`
     carries the catalogue's version for the type, and is left out for a type the catalogue does not list.
   - Extensions carry the business date (`effectivedate`), the actor (`actortype` person, agent, service or system;
     `actorid`, `viaagent`), the rule that completed a step (`ruleid`, `ruleversion`) and the causal chain
     (`causationid`, `correctsid`, `rescindsid`, `bpinstanceid`).
   - Command events (`<prefix>.drafted`, `.submitted`, `.completed`) are written only by the act engine. Core 0037
     refuses them from a signed-in session or a service account, so a person cannot append one that looks like a
     command outcome.
   - Every event type has a catalogue entry with a schema version, a data schema and an example. Each entry names
     the registry command that emits it, or is marked system-emitted with the core function or job that does.
3. **One change feed: `GET /events?after=<cursor>&limit=<n>`.**
   - `event_log` is append-only (core 0005). Its ids come from a sequence, so a transaction still in flight can hold
     a lower id than one already committed; a cursor on the id alone could move past it and miss it for good.
   - Core 0037 records the writing transaction on every row (`event_log.txid`). The feed returns only rows written
     by transactions older than every transaction still running (`pg_snapshot_xmin`), ordered by `(txid, id)`. A row
     that commits later always sorts after the cursor. A time-based settle window was rejected: `recorded_at` is the
     transaction's start time, so a long transaction could still slip behind the cursor.
   - The cursor is opaque (`<txid>-<id>`, `0` for the start). Reading the same cursor twice returns the same events,
     and pages join up with no gap or repeat.
   - Row-level security decides what each reader sees, because the feed runs as the signed-in person.
4. **Versioning.**
   - The API document has its own version (1.0.0). The act contract inside it is versioned separately (act/1).
   - The catalogue is semver. A new event type is a minor bump. A changed data schema gives that type a new `vN`
     (the old one stays readable). A changed envelope is a major bump.

## Why

- **Commands for writes.** Both blueprints put every mutation through a command that writes an event. The act/1
  contract already enforces who the actor is, the tier, the rule, the dry-run token and idempotency, and the
  database backs each of these (core 0012, 0024). The PSA sketch's `PATCH` with JSON Merge Patch on resources would
  bypass that: an agent could change a status column with no dry run, no routing and no event. A resource-style
  write could only be a thin alias for a command, so we expose the command.
- **CloudEvents.** It is the one standard envelope that queues, webhooks and SSE gateways already understand. The
  PSA sketch already used it. The HR sketch's own fields fit into it as extensions.
- **A cursor, not a timestamp.** `GET /changes?since=<time>` (HR) is ambiguous: many events share a timestamp, and
  clocks differ. An id cursor gives a total order and an exact resume point.

## Where HR and PSA differ, and the resolution

| # | HR blueprint | PSA blueprint | Resolution |
|---|---|---|---|
| 1 | `POST /events` with `type: hire`, `change_job` and so on: one endpoint, typed body. | Resource verbs: `POST /projects/{id}:submit`, `/time-entries:approve`. | One path per registry command: `/commands/hr/hire/...`. Like HR, a write is a named intent. Like PSA, each intent has its own documented schema. |
| 2 | `POST /events?dry_run=true`. | Every MCP write takes `dry_run: true` and returns a diff and `requires_approval`. | A separate `dry-run` operation that returns a single-use token. The submit must present the token, so the preview the person saw is the change that happens (act/1 `STALE_DIFF`). |
| 3 | No concurrency control named. | `If-Match` ETags on `PATCH`. | The dry-run token is bound to a hash of the diff, and the submit fails with `STALE_DIFF` if the data changed. This does the ETag's job for commands. ETags return when resource writes exist (none are planned). |
| 4 | Idempotency not named. | An idempotency key per row in `:batch`. | An `idempotency_key` in every submit body, 8 to 200 characters, as the engine and the MCP tools take it. A replay returns the first answer. |
| 5 | Bulk not covered (EIB is replaced by loads). | `POST /{resource}:batch` with NDJSON. | Deferred. Bulk loads go through `core_open_load_batch` (FIN-023), which is logged. An agent-facing batch is a later item and would wrap the same command per row. |
| 6 | `GET /changes?since=<timestamp>`. | `GET /events?after=<cursor>`, webhooks and SSE. | `GET /events?after=<cursor>` only. Webhooks and SSE are later delivery channels over the same feed and the same envelope. |
| 7 | An outbox table, read by integrations. | Outbox, then webhooks. | The outbox stays the integration hand-off, written in the same transaction (core 0005). The public feed reads `event_log`, so it also carries events that have no outbox row. |
| 8 | Event names like `hire` and `change_job` (the request). | Past-tense facts: `time_entry.approved`, `invoice.sent`. | Past tense, `<thing>.<what happened>`: `worker.hired`, `job.changed`, `time_entry.completed`. A command's events are `<prefix>.drafted`, `.submitted` and `.completed`. |
| 9 | Actor fields on the event row (`actor_person_id`, `via_agent`). | `actor: {type: user|agent, id}` in the envelope. | Flat CloudEvents extensions `actortype` (person, agent or service), `actorid` and `viaagent`, filled from the database row. They are never taken from the request. |
| 10 | Corrections and rescinds as their own endpoints (`/bp/{id}/correct`). | Not covered. | Corrections keep the original type and set `correctsid`; rescinds append `.rescinded` and set `rescindsid` (core 0027). |
| 11 | `public_id`s such as `P-` and `E-`, next to UUIDs. | UUIDs. | Payloads carry UUIDs. `public_id` stays a display field, and `subject` is `<type>/<uuid>`. |
| 12 | `POST /query` with read-only SQL. | Reasoning reads (`get_unbilled`, `forecast_margin`). | Out of scope for this document. The catalogue endpoints (AI-010) describe the schema an agent queries. |

## What this does not do yet

- Resource reads beyond the catalogue and the event feed are not in the document yet. Each module adds its own as
  it builds them, through the same generator.
- Webhooks, SSE and agent-facing batch writes.
- A server: the document describes the contract that `mcp/act/engine.mjs` and `mcp/act/events.mjs` implement on
  the reference stack.

## Checks

- `node mcp/act/registry/build.mjs --check` fails when either generated file is stale (act.yml).
- `npm ci --prefix tools/openapi-lint && npm --prefix tools/openapi-lint run lint`: Redocly CLI with its recommended
  rules, zero errors (act.yml).
- `node --test mcp/act/test/events.test.mjs` checks:
  - every catalogue entry has a version and an example, and names a registry command or is system-emitted;
  - every event type the reference stack writes (seed, fixtures and each command's example) is in the catalogue;
  - every event type any blueprint SQL file or act command module (registered or not) can write is in the
    catalogue, by a static scan;
  - reading a cursor twice returns the same ordered events, and pages join up with no gap or repeat;
  - a signed-in person cannot append a command event.
- `blueprint/core/tests/test_event_feed.py` (real Postgres, two connections) checks that an event committed late
  with a lower id is still delivered after the cursor has moved on.
