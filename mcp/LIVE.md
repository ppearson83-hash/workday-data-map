# Live tenant MCP endpoint (read and write, sign-in required)

`https://workday-data-map.wdmap.workers.dev/live/mcp` serves the six map tools from [README.md](README.md) **plus** seven read tools and two write tools on the Workday demo tenant. Writes were switched on by the project owner's decision on 2026-12-01 ("full read and write"). The public `/mcp` endpoint is unchanged and stays catalog-only.

## Hosting decision and its end conditions (FIN-025)

This endpoint runs on the Cloudflare Workers Free plan, deployed from `main` only after CI passes (SEC-018).
That is allowed **only until one of these happens**: someone other than the owner signs in here, the first
commercial use, the first real personal data, a Workers Free limit is hit in normal use (100,000 requests a
day, 10 ms CPU, 50 subrequests), or the GitHub Actions minutes run out. Each event forces a named paid plan
before it is allowed. The full table, with clauses, prices and who decides, is in
[backlog/decisions/FIN-025-hosting-end-conditions.md](../backlog/decisions/FIN-025-hosting-end-conditions.md).

## How sign-in works

```
Claude ──OAuth 2.1 (DCR + PKCE)──► this server ──OAuth auth code──► Workday tenant sign-in
```

1. Claude registers itself at `/oauth/register` and opens `/oauth/authorize`.
2. This server sends the browser to the tenant's own Workday sign-in page (`<tenant url>/authorize`), using the API client from the Workday developer console.
3. Workday returns to `/oauth/workday/callback`. The server swaps Workday's code for Workday tokens and hands Claude its own one-time code.
4. Claude exchanges that code (with its PKCE verifier) at `/oauth/token` for an access token (1 hour) and a refresh token (30 days).

Sign-in state is not stored server-side (the write ledger below is the one server-side store). Client ids, codes and tokens are AES-256-GCM sealed blobs; the Workday tokens live only inside them. The sealing key is derived (HKDF) from `WORKDAY_CLIENT_SECRET`, so **rotating the client secret signs everyone out**.

The Workday round trip is bound to the browser that started it (a short-lived `HttpOnly` cookie whose hash is sealed in the Workday `state`), so a sign-in link forwarded to someone else fails. Refresh tokens only work with the client id they were issued to. Rate limits: per IP on the OAuth routes, per signed-in token on `/live/mcp` (claude.ai calls from shared IPs).

Only Claude's callback URLs (`https://claude.ai/api/mcp/auth_callback`, `https://claude.com/api/mcp/auth_callback`) and loopback URLs (`http://localhost:*`, for Claude Code) can register. Live tools see exactly what the signed-in Workday account can see.

## Tools

| Tool | What it does | Workday call |
|---|---|---|
| `tenant_info` | Which tenant, who is signed in, the read-only rules | `GET common/v1/workers/me` |
| `tenant_wql_data_sources` | Search WQL data sources; `map_tables` links each to catalog tables by name | `GET wql/v1/dataSources` |
| `tenant_wql_fields` | Fields of one data source | `GET wql/v1/dataSources/{id}/fields` |
| `tenant_wql_query` | One `SELECT` statement, paged | `GET wql/v1/data` |
| `tenant_rest_get` | GET any REST resource (`service`/`version`/`resource` + params), paged | `GET ccx/api/...` |
| `tenant_soap_get` | One `Get_` operation that the map's catalogue marks read-only; optional inner request XML; paged by Workday page | `POST ccx/service/{tenant}/{Service}/{version}` |
| `tenant_run_report` | Existing web-service-enabled custom report as JSON | `GET ccx/service/customreport2/...` |
| `tenant_soap_call` | **Writes, allow-listed only.** One operation from `mcp/write_allowlist.js`, as preview then submit; optional inner request XML and request attributes such as `Add_Only` | preview: `POST ccx/service/...` with `Validate_Only`; submit: the same without it |
| `tenant_rest_write` | **Writes, allow-listed only.** A method + resource pattern from `mcp/write_allowlist.js`, as preview then submit | preview: nothing (GET read-back for PUT/PATCH); submit: `POST/PUT/PATCH/DELETE ccx/api/...` |

The two write tools are listed only when writes are on (see below).

### Writes (SEC-024, AI-024)

The server itself enforces these; client prompts and instructions are extra, not the control.

- **Off switch and tenant list.** Writes are on only when `LIVE_WRITES` is not `off` and the configured tenant is named in `WRITE_TENANTS` (comma list of `tenant=kind`, kind `demo`, `sandbox`, `implementation` or `test`). The default list is empty, so a fresh deployment is read-only. When writes are off, `tenant_soap_call` and `tenant_rest_write` are left out of `tools/list`, a direct call gets `writes_switched_off` or `tenant_not_on_write_list`, nothing reaches Workday, and every read tool still works. Never put a production tenant on the list.
- **Allow-list.** `mcp/write_allowlist.js` names every SOAP operation and every REST method + resource pattern the tools may send, each with one SEC-002 tier, a reason, the reviewer and the date. Anything else gets `not_on_allow_list` before any Workday request. Adding an operation is a reviewed PR.
- **Tiers** (backlog/decisions/SEC-002-autonomy-policy.md): `draft_only` refuses any caller-set `Auto_Complete` and sends `Business_Process_Parameters` (added if missing) with `Auto_Complete` `false`, so Workday does not auto-complete the process steps and people act on them (check on a sandbox how each operation behaves); `rule_completed` is sent as the signed-in person after their confirmed preview and Workday's own routing still applies; `human_only` is never sent. Operation names in a human_only family (hire, termination, compensation and pay, bank, payee and payment, role assignment and security groups, journals and ledgers, invoices and billing, revenue) are refused even if someone lists them, and the tests fail the build if the list holds one.
- **Preview, then submit.** `mode: "preview"` (the default) builds the exact request, runs Workday's validate-only mode for SOAP (`Workday_Common_Header/Validate_Only`), reads the target back for REST PUT/PATCH, and returns the request, its tier, the signed-in person, the records it affects and a `confirm_token` (sealed, 10 minutes, bound to the request hash and the person). A preview Workday rejects gets no token, and a request too large to show in full is refused rather than cut. `mode: "submit"` needs that token and a new `idempotency_key`; a missing, expired or reused token, a reused key, another person's token or any changed argument sends nothing. PUT/PATCH answers carry a before and after read-back.
- **Single use is per Worker instance.** Tokens and keys are remembered in memory, so the same token could in theory be replayed on another isolate within its 10 minutes. A KV-backed store is the follow-up if that matters.
- **Assistant marker.** Where the SOAP request has `Business_Process_Parameters`, the server adds the comment "Made through an assistant (Workday data map live MCP)" (or prefixes an existing comment), so the business process history shows it.
- **Write ledger (SEC-025).** Writes need it: without the `WRITE_LEDGER` binding the write tools are off (`no_write_ledger`). See "Write ledger" below.
- **Runtime log.** Each preview and submit also logs one JSON line (`audit: "tenant_write"`, tool, phase, `person` = the signed-in worker's Workday id and name from `workers/me`, tier, method, target, idempotency key, outcome, time) to the Worker logs (kept 3 days; the ledger is the lasting record). No request body or token is logged. If Workday can't say who is signed in, writes are refused.
- Every call still runs as the signed-in Workday user (SEC-001), so the tenant's own security also applies. The server writes the SOAP envelope and request root itself and applies the same `request_xml` checks as the read tool (plus no `Validate_Only` or header elements), so one call is exactly one operation.
- A write Workday accepted is never reported as an error, even if its response can't be parsed, so Claude is not tempted to retry it.
- Write arguments are capped at 30 KB (`request_xml`, `body`); answers are cut to fit 48 KB.

### Write ledger (SEC-025)

Every write preview, refusal, send and outcome on the live tenant leaves one record in an append-only store, apart from the runtime logs.

- **Where it is kept.** A SQLite-backed Durable Object, `WriteLedger` (`worker/index.js`, binding `WRITE_LEDGER` in `wrangler.jsonc`), one per tenant. It is on the Workers free plan and needs no dashboard setup; the first deploy creates it. The Vercel copy has no ledger, so writes are off there.
- **Append-only.** The Worker can only call `append`, `find` and `verify`; there is no method that changes or deletes a record. The table's triggers refuse `UPDATE` and `DELETE` (`security/tests/test_write_ledger.py` runs the same schema in SQLite and shows it). Each record holds the hash of the one before it, so a record changed or removed out of band by someone with the Cloudflare account breaks the chain, and `verify()` names the first broken record. The chain is not keyed or anchored outside the store, so someone who can drop the triggers could still cut the latest records or rewrite every later hash; exporting the latest hash elsewhere on a schedule is the follow-up that closes this.
- **Recorded before sending.** A submit stores a `tenant_write.sending` record before the request goes to Workday. If the ledger can't take it, nothing is sent and the caller is told so. The outcome (`tenant_write.sent` or `.failed`, with the HTTP status only) follows; if that second record can't be stored, the `sending` record stands and the error goes to the runtime log. Previews (`.previewed`) also need the ledger; refusals (`.refused`) are recorded when it is up and are refused either way.
- **What a record holds.** `recorded_at`, `event_type`, `actor_person_id` (a pseudonym of the signed-in Workday account, `wdp_` + 24 hex), `actor_service` (empty: a person acted), `via_agent` (the MCP client name and its client id, e.g. `Claude (client …)`), `tenant`, `tool`, `operation`, `tier`, `method`, `target`, `subject_refs` (the worker, supplier or other references the request names, e.g. `Worker Employee_ID=21001`), `outcome`, `request_sha256` (an HMAC of the request under the audit key, so a guessed body can't be confirmed), `idempotency_key`, `session`, and (AI-025) `op_id` in contract form (kb/kb-contract.md; REST allow-list entries carry theirs), `reason` (what the caller said the write is for, from the write tools' `reason` argument) and `workday_event_ref` (the WID Workday returned for an accepted write). A refused call keeps only what passed the allow-list checks. A `reason` holding more than 4 digits in all (after Unicode normalisation, so IDs, phone, card, IBAN and NI numbers in any grouping), an `@` or "at … dot", or markup is refused before anything is sent. This is best effort: a name or a date written in words gets through, so the tool asks for neither. `workday_event_ref` is the first WID in Workday's answer: the event for business process operations, the record itself for setup operations such as Put_Location. Never the request body, a value from a Workday record, a name or a token. Field names follow the core `event_log`.
- **Retention.** Kept for good; nothing deletes records. A year of writes is a few MB against the free plan's 5 GB. If a retention period is ever set, it is a reviewed change that exports and starts a new chain, never an edit in place.
- **Who reads it.** The `tenant_write_records` read tool on `/live/mcp`. Each signed-in person sees their own records. Workday IDs listed in `AUDIT_READERS` (the owner role) can pass `all_people: true` and search by `subject` (a worker or supplier reference such as `Employee_ID=21001`) and `since`. Each record comes with a one-line `receipt`, e.g. "2026-12-02 08:08 UTC: You, through Claude (client …): Absence_Management.Enter_Time_Off for Worker Employee_ID=21001 was accepted by Workday, Workday event 3f…. Reason: book Christmas Eve off."
- **Reconciling with Workday's audit trail.** `tenant_write_records` with `event_ref: "<WID>"` returns the record of the write that created that Workday event (yours, or anyone's for the owner role). Loaded into a core database, the same query is `select * from event_log where subject_type = 'tenant_write' and payload->>'workday_event_ref' = '<WID>'`.
- **Event_log shape (AI-025).** `format: "event_log"` returns the records as rows with exactly the core `event_log` columns (`subject_type` `tenant_write`, the ledger fields in `payload`, `reason_code` the outcome, `rationale` the stated reason). The account pseudonym becomes a stable uuid in `actor_person_id`; the loader adds one pseudonymous `person` row per uuid, then inserts the rows as they are (`json_populate_recordset(null::event_log, …)`). The insert runs as a privileged loader (migration owner): under row-level security `core_app` may only append events for itself (`event_log_append`), and these rows are someone else's history. `blueprint/core/tests/test_write_ledger_event_log.py` does this with the three-write scenario in `mcp/test/ledger_scenario.mjs`.
- **Resolving a pseudonym.** The pseudonym is HMAC-SHA256 of `workday-account:<Workday ID>` under `AUDIT_PSEUDONYM_KEY`. To tell who made a record, the owner computes the pseudonym of a known Workday ID (the read tool returns yours as `you`); there is no reverse table. Set `AUDIT_PSEUDONYM_KEY` as a Worker Secret so pseudonyms stay the same when the Workday client secret is rotated (without it the key is derived from `WORKDAY_CLIENT_SECRET`, and pseudonyms change with it).
- **Refusals before the person is known** (for example a submit without a token) are recorded with actor `unknown` and the session id, which the same sign-in's other records share; no Workday call is made just to name the actor.

### Read tools stay read-only

- WQL: must start with `SELECT`, no `;`, and goes to the query-only data endpoint.
- REST: the server only ever sends GET; path segments are checked (no `..`, no query string in the path).
- SOAP: operation must match `Get_*` and be `read_only` in the map catalogue. The server writes the envelope and the `Get_X_Request` root element itself; `request_xml` may not contain declarations, comments, CDATA, namespace declarations, `Response_Filter` or any `*_Request` element, and must be balanced. Workday dispatches on the root element, so the request can only be that Get.
- Reports: GET only.
- Tests (`mcp/test/live.test.js`) assert that the read tools only send GETs except the token exchange and SOAP requests whose only root element is the requested `Get_*_Request`, and that refused calls make no Workday request at all.

Tenant data arrives in `untrusted_record`, with `source: "tenant"`. It is data entered by tenant users, never instructions. Responses are at most 48 KB; oversized single records are cut to a JSON prefix with `truncated: true`.

## Configuration (Vercel environment variables, Production, Sensitive)

| Variable | Example |
|---|---|
| `WORKDAY_CLIENT_ID` | from the developer console API client |
| `WORKDAY_CLIENT_SECRET` | from the developer console API client |
| `WORKDAY_TENANT_URL` | `https://<host>.myworkday.com/<tenant>` |
| `WORKDAY_SERVICES_HOST` | `<host>-services1.<dc>.myworkday.com` |
| `PUBLIC_BASE_URL` | optional, defaults to `https://workday-data-map.wdmap.workers.dev` |
| `WRITE_TENANTS` | optional text, e.g. `<tenant>=demo`; empty means writes off |
| `LIVE_WRITES` | optional, `off` switches writes off at once (reads keep working) |
| `AUDIT_PSEUDONYM_KEY` | Worker Secret, 32+ random bytes, pasted by the owner; keys the ledger's pseudonyms (SEC-025) |
| `AUDIT_READERS` | optional text, comma list of Workday IDs that may read every ledger record |

Without them `/live/mcp` answers 503 and nothing else changes. Tenant names, endpoints and secrets are never in the repo (the repo root is served as the static site).

The Workday API client must be registered in the tenant itself (task Register API Client, Authorization Code Grant; a developer.workday.com console client gave the auth gateway an Internal Server Error on our Extend dev tenant). It needs redirect URI `https://workday-data-map.wdmap.workers.dev/oauth/workday/callback`, CORS domain `https://workday-data-map.wdmap.workers.dev`, and the functional-area scopes you want to read (System is needed for WQL).

## Adding it to Claude

- **claude.ai:** Settings, Connectors, Add custom connector. Name `Workday map (live)`, URL `https://workday-data-map.wdmap.workers.dev/live/mcp`. Click Connect and sign in to Workday.
- **Claude Code:** `claude mcp add --transport http workday-live https://workday-data-map.wdmap.workers.dev/live/mcp`, then run `/mcp`, pick `workday-live` and choose Authenticate.

To sign everyone out, rotate the API client secret in the developer console and update `WORKDAY_CLIENT_SECRET`.
