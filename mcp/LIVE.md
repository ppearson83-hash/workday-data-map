# Live tenant MCP endpoint (read and write, sign-in required)

> **Tenant Atlas (AI-040):** this server is also served at `/atlas/mcp`, with a route planner, stored tenant history and provenance on every result. Add that URL to Claude. See [ATLAS.md](ATLAS.md).

`https://workday-data-map.wdmap.workers.dev/live/mcp` serves the six map tools from [README.md](README.md) **plus** seven read tools and two write tools on the Workday demo tenant, and three tools about the server's own records and sign-ins. A sign-in is read only unless write is asked for and agreed (SEC-026, "Sessions and scope"). Writes were switched on by the project owner's decision on 2026-12-01 ("full read and write"). The public `/mcp` endpoint is unchanged and stays catalog-only.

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
4. Claude exchanges that code (with its PKCE verifier) at `/oauth/token` for an access token (1 hour at most) and a refresh token that lasts to the end of the session (see "Sessions and scope").

A sign-in is **read only** (scope `tenant.read`) unless the client asks for `tenant.write` and the person agrees on this server's consent page, which comes before the Workday sign-in.

Client ids, codes and tokens are AES-256-GCM sealed blobs; the Workday tokens live only inside them. The sealing key is derived (HKDF) from `LIVE_SEALING_KEY`, a secret of its own, not from the Workday client secret. Two things are stored server-side: the session registry, one row per sign-in (session id, account pseudonym, client name, scope, times), never a token; and the write ledger (below).

The Workday round trip is bound to the browser that started it (a short-lived `HttpOnly` cookie whose hash is sealed in the Workday `state`), so a sign-in link forwarded to someone else fails. Refresh tokens only work with the client id they were issued to. Rate limits: per IP on the OAuth routes, per signed-in token on `/live/mcp` (claude.ai calls from shared IPs). The write tools have their own limit per Workday person (`WRITE_RATE`: 20 previews that issued a confirm_token an hour, counted from the write ledger so it holds across sessions and instances; refused calls don't count), so text planted in a record can't drive a run of writes (SEC-012; the red-team corpus in `security/redteam` checks it). A Workday error message is quoted and marked as tenant data, and a write preview marks `request`, `before` and `validation` as untrusted.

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

| `tenant_write_records` | The write ledger: your own records, or every account's for the owner role | none (the ledger) |
| `tenant_sessions` | Your sign-ins on this server: session id, scope, client, start, end, ended or not | `GET common/v1/workers/me` (to know whose sessions to list) |
| `tenant_end_session` | Ends one session (default: the one making the call) | `GET common/v1/workers/me` |

The two write tools are listed only when writes are on (see below) **and** the session has scope `tenant.write`.

## Sessions and scope (SEC-026)

The server enforces these; nothing here depends on what the client chooses to show.

- **Read only by default.** A sign-in with no `scope`, or `scope=tenant.read`, gets a token with scope `tenant.read`. `tools/list` for that token has no `tenant_soap_call` and no `tenant_rest_write`, and a direct call to either is refused with HTTP 403 `insufficient_scope` (and a `WWW-Authenticate` header naming `tenant.read tenant.write`, so a client can offer a new sign-in). Nothing reaches Workday, and the refusal is recorded in the write ledger. The 401 sign-in challenge asks for `tenant.read` only.
- **Write is a separate grant.** `tenant.write` is issued only when the client asks for it at `/oauth/authorize` **and** the person picks "Allow read and changes" on the consent page. The page names the client, the tenant, what write means and how long the session lasts, and offers "Read only" next to it. A client cannot agree for the person: the link that grants write carries a sealed token tied to a cookie the page sets in the person's browser and to that exact request. Where the server cannot issue write (writes off, tenant not on the list, no ledger, or no session registry) the request quietly gets `tenant.read`.
- **A refresh never widens the scope.** A refresh returns the scope the session has. Asking for `tenant.write` on a read-only session is refused (`invalid_scope`); asking for less narrows it, and it stays narrowed.
- **How long a session lasts.** A session has a fixed end, set at sign-in. Refreshing does not move it, and the refresh token expires exactly then.

  | Session | Refresh token and session lifetime |
  |---|---|
  | Read-only session (`tenant.read`) | 30 days |
  | Write session (`tenant.read tenant.write`) | 12 hours |
  | Read-only session on a server with no session registry (no `LIVE_SESSIONS`, e.g. the Vercel copy) | 24 hours, and it cannot be ended early |

  Access tokens last 1 hour at most (less when Workday's own token is shorter or the session ends sooner). The values are `SESSION_TTL` in `mcp/live.js`, and a test checks this table against them.
- **Ending one session.** Every sign-in has its own session id (also the `session` field of write ledger records). Once a session is ended, its access token and its refresh token are refused **from the next tool call** and the next refresh: the server asks the registry on every `tools/call` and every refresh, and the registry is a Durable Object, which is strongly consistent, so there is no cache to wait out. Other sessions are untouched. `initialize`, `ping` and `tools/list` answer from the token alone (they reach no tenant data), so an ended session can still list tool names until its access token expires (1 hour at most) but cannot run any tool.
- **Tokens stay on the host that issued them.** The sealing key is derived from `LIVE_SEALING_KEY` together with the server's public address, and every token says whether its server had a session registry; a server refuses a token whose flag differs from its own. So a token from the Worker does not work on a Vercel copy (which cannot check revocation), even if both were given the same secret. Give each host its own random value anyway.
- **Rate limit before the registry.** A shared per-session limit (the `MCP_RATE_CLIENT` binding, 60 a minute, keyed by session id) runs before each registry read, on top of the in-memory per-token limit.
- **Who can end a session, and how.**
  - *The person, for their own sessions:* ask the assistant to "end this session" (`tenant_end_session`), or list them first with `tenant_sessions` and end another by `session_id` (for example one on a lost laptop). Sessions are matched to the person by the pseudonym of their Workday account.
  - *The client:* `POST /oauth/revoke` with `token=<access or refresh token>` (RFC 7009) ends that token's session. Whoever holds a token can end its session, nobody else's.
  - *The owner role* (Workday IDs in `AUDIT_READERS`): `tenant_sessions` with `all_people: true` lists every session; `tenant_end_session` with a `session_id` ends any of them. The id of the session behind a suspicious write is in its ledger record.
  - *Everyone at once:* the owner rotates `LIVE_SEALING_KEY` without keeping the old value ("Incident procedure" below).
- **Fail closed.** A token with no session id, a session the registry does not know, or a registry that cannot be reached all mean the request is refused (401, or 503 while the registry is down). A sign-in that cannot be recorded gets no token.
- **What the registry holds.** `LiveSessions` Durable Object (`worker/index.js`, binding `LIVE_SESSIONS`), one per tenant: session id, account pseudonym (or `unknown` when Workday cannot name the account), client name, scope, start, end, when and by whom it was ended (`self`, `same_account`, `owner` or `token`). No token, no name. Rows are cleared a day after the session's end. Each ending also logs one `audit: "session_ended"` line.
- **Two secrets, two separate acts.**
  - *Rotate the Workday client secret* (developer console, then `WORKDAY_CLIENT_SECRET`): Workday stops honouring the old secret, so token refreshes with Workday need the new one. Tokens sealed by this server still open; nobody is signed out by this alone.
  - *Rotate the sealing key, keeping sign-ins* (AI-026): set the new value as `LIVE_SEALING_KEY` and the previous one as `LIVE_SEALING_KEY_OLD`. Every token is `v2<key id>-<data>`, where the key id is a hash naming the key it was sealed under, so the server opens each token under the right key. Existing sign-ins and client registrations keep working, and every token issued or refreshed from then on is sealed under the new key. Refresh tokens move over within 30 days; client registrations (the `client_id` Claude holds) stay under the old key until the connector is added again, so removing `LIVE_SEALING_KEY_OLD` later makes those clients register again. Use this for routine rotation.
  - *Rotate the sealing key, signing everyone out*: set a new `LIVE_SEALING_KEY` and no `LIVE_SEALING_KEY_OLD`. Every client registration, code, access token and refresh token from before stops opening at once, and everyone signs in again. The Workday client secret is untouched. Use this when the key itself may have leaked.
  - Tokens from before AI-026 carry no key id; they open under either key, so the first routine rotation signs nobody out either. Only the long-lived types (client registrations, access and refresh tokens, the Tenant health and Tenant connections session cookies) may lack the key id; codes, states and previews must carry it, so a token with its prefix stripped is never a second valid string. **Removing the no-key-id fallback:** once 30 days have passed since the deploy of AI-026, sign-ins and session cookies have all been reissued with a key id; client registrations last longer, so remove the fallback at the first rotation that signs everyone out, or after those clients have registered again.
- **Not covered.** The Tenant health page (`/health`) keeps its own one-hour cookie session with read tools only; it is sealed with the same key but is not in the registry. The Tenant connections page's Authorise sign-in (`connections/README.md`) also returns on `/oauth/workday/callback`, with its own state type (`cstate`), and stores a refresh token for a connection, not a session here.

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
- **Append-only.** The Worker can only call `append`, `find`, `verify` and `head`; there is no method that changes or deletes a record. The table's triggers refuse `UPDATE` and `DELETE` (`security/tests/test_write_ledger.py` runs the same schema in SQLite and shows it). Each record holds the hash of the one before it, so a record changed or removed out of band by someone with the Cloudflare account breaks the chain, and `verify()` names the first broken record. The chain is not keyed, so someone who can drop the triggers could still cut the latest records or rewrite every later hash. SEC-007 anchors it: `GET /api/ledger-head` returns the latest hash and nothing else, only to the `audit-anchor` workflow on main (its GitHub OIDC token, no secret), and that workflow publishes it every day beside the core chain's head. A rewrite after a published day no longer contains that day's hash (`security/audit/README.md`).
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

## Configuration (Worker variables and secrets; see docs/HOSTING.md)

| Variable | Example |
|---|---|
| `LIVE_SEALING_KEY` | Worker Secret, **required**: 32 or more random characters made by the owner (e.g. `openssl rand -base64 48`), different from the Workday client secret. Seals every token (SEC-026). Without it `/live/mcp`, `/oauth/*` and `/health` answer 503 and say so. |
| `LIVE_SEALING_KEY_OLD` | Worker Secret, optional (AI-026): the previous `LIVE_SEALING_KEY` during a rotation, so tokens sealed under it still open. Ignored when shorter than 32 characters or equal to the new key or the Workday client secret. Not set: a rotation signs everyone out. |
| `WORKDAY_CLIENT_ID` | from the developer console API client |
| `WORKDAY_CLIENT_SECRET` | from the developer console API client |
| `WORKDAY_TENANT_URL` | `https://<host>.myworkday.com/<tenant>` |
| `WORKDAY_SERVICES_HOST` | `<host>-services1.<dc>.myworkday.com` |
| `PUBLIC_BASE_URL` | optional, defaults to `https://workday-data-map.wdmap.workers.dev` |
| `WRITE_TENANTS` | optional text, e.g. `<tenant>=demo`; empty means writes off |
| `LIVE_WRITES` | optional, `off` switches writes off at once (reads keep working) |
| `AUDIT_PSEUDONYM_KEY` | Worker Secret, 32+ random bytes, pasted by the owner; keys the ledger's pseudonyms (SEC-025) |
| `AUDIT_READERS` | optional text, comma list of Workday IDs that may read every ledger record |

The `LIVE_SESSIONS` and `WRITE_LEDGER` Durable Object bindings come from `wrangler.jsonc`; the deploy creates them.

Without the Workday settings or the sealing key `/live/mcp` answers 503 (naming which is missing) and nothing else changes. Tenant names, endpoints and secrets are never in the repo (the repo root is served as the static site).

The Workday API client must be registered in the tenant itself (task Register API Client, Authorization Code Grant; a developer.workday.com console client gave the auth gateway an Internal Server Error on our Extend dev tenant). It needs redirect URI `https://workday-data-map.wdmap.workers.dev/oauth/workday/callback`, CORS domain `https://workday-data-map.wdmap.workers.dev`, and the functional-area scopes you want to read (System is needed for WQL).

## Adding it to Claude

- **claude.ai:** Settings, Connectors, Add custom connector. Name `Tenant Atlas`, URL `https://workday-data-map.wdmap.workers.dev/atlas/mcp` (the older `/live/mcp` URL is the same server). Click Connect and sign in to Workday.
- **Claude Code:** `claude mcp add --transport http workday-live https://workday-data-map.wdmap.workers.dev/live/mcp`, then run `/mcp`, pick `workday-live` and choose Authenticate.

Asking for write: a client gets `tenant.write` only by sending `scope=tenant.read tenant.write` at sign-in (Claude does this when a write tool call is refused with `insufficient_scope`, or when the connector is set up to ask for that scope) and the person agreeing on the consent page.

**Another tenant:** each connection offered on /connections has its own URL, `<site>/t/<connection id>/live/mcp`, with its own issuer and sign-in through that connection's API client (connections/README.md, CONN-003). Tokens from one URL do not open on another.

To end one session, see "Sessions and scope". To sign everyone out, rotate `LIVE_SEALING_KEY` without `LIVE_SEALING_KEY_OLD`.

## Incident procedure (AI-026)

For a suspicious write, a leaked token, a lost laptop or a leaked key. Each step works on its own and none needs a deploy; Worker secrets and variables are changed by the owner in the Cloudflare dashboard (Workers, workday-data-map, Settings, Variables and Secrets), never by Claude.

1. **Turn writes off.** Set the Worker variable `LIVE_WRITES` to `off`. From the next request the write tools vanish from `tools/list`, any write call is refused with `writes_switched_off` before Workday is called, and reads keep working. Turn it back by removing the variable.
2. **End the sign-in involved.** Find its session id in the write ledger record (`session`) or with `tenant_sessions` (`all_people: true`, owner role), and end it with `tenant_end_session` and that `session_id`; or send its token to `POST /oauth/revoke`. Its access and refresh tokens are refused from the next tool call and refresh; every other sign-in keeps working.
3. **Rotate the sealing key.** Routine, or when one token may have leaked and the session is already ended. **A routine rotation keeps every token working, leaked ones included: end the leaked session first (step 2).** put the current value in `LIVE_SEALING_KEY_OLD` and a new random value (`openssl rand -base64 48`) in `LIVE_SEALING_KEY`. Sign-ins keep working and move to the new key as they refresh. If the key itself may have leaked: set the new `LIVE_SEALING_KEY` and delete `LIVE_SEALING_KEY_OLD`; everyone signs in again.
4. **Workday side, if a Workday token may have leaked.** Rotate the API client secret in Workday and update `WORKDAY_CLIENT_SECRET`. That alone signs nobody out here; Workday refuses the old secret on the next refresh.
5. **Record it.** Note what happened, the session ids and the steps taken in the project's decision log.

**Drill run 2026-12-13** against the mocked Workday in `mcp/test/live.test.js` ("AI-026 drill"): with two write sign-ins, `LIVE_WRITES=off` refused a time-off write before any Workday call while reads answered 200; revoking one sign-in by its refresh token made its access token 401 and its refresh 400 while the other answered 200; rotating the key with `LIVE_SEALING_KEY_OLD` kept the other sign-in working and the ended one ended; rotating again without it made every token 401. The test runs on every pull request (`npm test` in the pipeline suite), so the drill is repeated with each change.

## Release path and cost (AI-026)

- **Tested before release.** `mcp/test/live.test.js` is part of `npm test`, which the pipeline suite runs on every pull request and every push to `main` (its paths cover the whole repository, `mcp/live.js`, `worker/` and the `/oauth` routes included). `deploy-cloudflare.yml` deploys only when the pipeline, engine, blueprint-schemas, e2e and redteam jobs pass, so a red live test blocks the release. A test in `live.test.js` checks that wiring.
- **One Worker, not two.** On Cloudflare the static site, `/mcp`, `/live/mcp` and `/oauth/*` are one Worker, so a merge that changes only static files still uploads a new Worker version, built from the same `mcp/live.js`. The Vercel concern behind AI-026 (a static change redeploying the token path on a host that could not check it) is gone: there is one host, deployed only from `main` after CI. A separate Worker for the live endpoint would also be free (the Workers Free plan allows 100 Workers, with the same 100,000 requests a day shared across them), but `LIVE_SESSIONS`, `WRITE_LEDGER` and the rate-limit bindings would have to move with it and `/health`, `/connections` and `/atlas` share its sealing and sessions. That split is not done; it is worth doing only when the live endpoint needs a release cadence of its own.
- **Cost.** Nothing. The endpoint, its Durable Objects (`LiveSessions`, `WriteLedger`) and the key rotation run on the Workers Free plan; the end conditions that would force a paid plan are under "Hosting decision" above.

### Moving to the separate sealing key (one time)

Before SEC-026 the sealing key was derived from `WORKDAY_CLIENT_SECRET`. Once this version is deployed and `LIVE_SEALING_KEY` is set, everything sealed under the old key stops opening: existing access and refresh tokens are refused, and so are existing client registrations. Everyone signs in again; if Claude shows "Unknown client", remove the connector and add it again. Until `LIVE_SEALING_KEY` is set the live endpoint and `/health` answer 503.
