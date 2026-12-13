# Tenant connections (CONN-001)

`/connections` on the Worker is where the owner chooses which Workday tenants this deployment can reach and how each
one signs in. Until now the tenant was fixed in Worker variables and the `MIGRATE_SETTINGS` secret, and the refresh
token was set by hand.

This first slice adds the page, encrypted storage, the **Authorise** button and **Test connection**. Nothing else reads
the registry yet. The follow-ups below wire up the consumers.

## Sign-in methods

| Method | Use | What the owner enters | What is stored (sealed) | Test |
|---|---|---|---|---|
| Authorise (Workday sign-in) | interactive only: the signed-in person's | API client id and secret (or "use this site's own API client" for the site's own tenant), optional PKCE | client secret, then the refresh token Workday issues | refresh, then `GET common/v1/{tenant}/workers/me` |
| API Client for Integrations and refresh token | unattended service account | client id, secret and refresh token, **owner of record and grant** | client secret, refresh token (a rotated one replaces it) | the same |
| Direct login (Integration System User) | unattended service account | ISU user name and password, **owner of record and grant** | password | SOAP `Get_Server_Timestamp` (Integrations) with a WS-Security UsernameToken |

Who owns each kind, and what it may be used for, is decided in
[backlog/decisions/CONN-001-connection-credentials.md](../backlog/decisions/CONN-001-connection-credentials.md).
In short: an Authorise token is the person's and is never used for a job.

**Job eligibility** (`jobEligibility()` in connections/eligibility.mjs, re-exported by server.mjs; CONN-002 must call
it): a connection is eligible for unattended jobs only if all of these hold. Anything unknown counts as "no".
- It is an ISU or an API Client for Integrations connection.
- The owner ticked "belongs to an Integration System User, not a person". Ticking or unticking it is kept in history.
- Its last test passed.
- For a refresh-token connection, the last test's `workers/me` check (`person_check`) found **no worker** (HTTP 403
  or 404). A 200 marks the token as a person's (`person`), and that mark stays until the secrets or the API client
  change. A network error, 5xx, 429 or any other answer is `inconclusive`, which is also "no". The person mark is
  written before the rest of the result, and a test whose secrets were replaced meanwhile is dropped, so a save and a
  test racing cannot lose or forge it.
  If a test finds a person while a new token is being saved, the new token gets the mark too (erring safe).
- The mark follows the token, not the connection (L1). A token found to be a person's is remembered by a keyed hash
  (HMAC under a key derived from `CONNECTIONS_SEALING_KEY`, over host, tenant and token; the token is never stored in
  clear). Pasting it again, into this or any other connection on the same tenant, marks that connection at once,
  before its test, because a later 403 from `workers/me` may only mean the API client lacks the scope. A token Workday
  rotates on a marked connection is remembered too. Only a different token clears the mark. During a sealing key
  rotation the old key's hashes still match; once the old key is removed, findings made before the rotation are
  forgotten, so test refresh-token connections again after a rotation. The CONN-002 broker asks the same question
  (`isPersonToken()` in connections/server.mjs) before it hands out a token.
- An ISU has no technical person check: Workday ISUs are not workers, so eligibility rests on the owner's attestation,
  the owner of record and the grant.

The page shows the verdict on each connection. Jobs (CONN-002) may use only the two
service-account kinds, through the main-only `tenant-write` stage 2 jobs.

Hosts must be Workday tenant hosts: `<name>[.wdNNN].myworkday.com`, `.myworkdaygov.com`, or
`[wdN-]impl[-servicesN].workday.com`. The sign-in and services hosts must be in the same data centre.

The Authorise sign-in returns on the same redirect URI the live MCP's API client already has,
`https://workday-data-map.wdmap.workers.dev/oauth/workday/callback`. `worker/index.js` hands it states sealed as
`cstate` to `connectionsCallback()`. The round trip is bound to the browser that started it by a short-lived
`HttpOnly` cookie whose hash is sealed in the state, and to the connection as it was (method, tenant and hosts). If the
connection changes during sign-in, nothing is stored.

x509 / JWT bearer sign-in is not built yet. It slots in as a fourth method.

## How secrets are kept

- Secrets are typed into the page by the owner and sealed at once (AES-256-GCM, key derived by HKDF from
  `CONNECTIONS_SEALING_KEY`, a secret of its own). Claude never sees or types them.
- The connection id, method, tenant and both hosts are the blob's additional authenticated data. A blob cannot be
  moved to another connection, and it stops opening if the host or tenant is changed in storage.
- Editing a connection's tenant, hosts or method clears its secrets, so stored secrets never follow a connection to
  another host. Changing the API client clears its secret and refresh token.
- The page shows only whether secrets are stored, never their values, and the secret inputs are write-only.
- Workday's error descriptions are never shown or logged (they can echo input). Only Workday's error code from a
  fixed set appears.
- The registry is a SQLite Durable Object, `TenantConnections` (binding `TENANT_CONNECTIONS`, one object named
  `registry`). It holds the sealed blob and cannot open it. A history table keeps the last 200 changes: when, which
  connection, what, and which owner. It never keeps a value.
- Log lines (`audit: "tenant_connection"`) carry an owner pseudonym (an HMAC under a key derived from the sealing
  key), the connection id and the action, never an email or a secret.
- Two "Test connection" requests racing cannot both store a rotated refresh token: the store compares and swaps on
  the blob that was read.
- The sign-in round trip clears its cookie on every answer, its state can be used once (its hash is kept until it
  expires), and the person who started it must still be on `CONNECTIONS_OWNERS` when Workday returns.
- The page has its own rate limit (60 a minute per owner and per address), separate from the public `/mcp` limit.
- Everyone on `CONNECTIONS_OWNERS` shares **one** registry: any owner can test, re-authorise, change or delete any
  connection. Re-authorising replaces the stored token with the new signer's. History shows who did what.

### Rotating the sealing key

`CONNECTIONS_SEALING_KEY` is separate from the live MCP's `LIVE_SEALING_KEY`, so rotating one never touches the
other. Every blob carries the id of the key that sealed it.

1. Set the current value as `CONNECTIONS_SEALING_KEY_OLD` and a new random value (`openssl rand -base64 48`) as
   `CONNECTIONS_SEALING_KEY`. Both are Worker Secrets that the owner pastes.
2. Open `/connections`. A banner shows that a rotation is in progress. Press **Re-seal all now**. Any blob also
   gets re-sealed whenever it is used.
3. When the page says everything is re-sealed, delete `CONNECTIONS_SEALING_KEY_OLD`.

If the key itself may have leaked, do the same, and also rotate the secrets stored under it in Workday (client
secrets, ISU passwords, refresh tokens).

## Who can use it

Two locks, both required:

1. **A verified sign-in.** By default this is **GitHub sign-in**. It is free and needs no payment method. The owner
   registers a GitHub OAuth App, and the Worker runs the whole round trip itself (connections/github.mjs):
   - The sign-in asks for no scopes. It uses PKCE, and its state is sealed and bound to the browser by a 10-minute
     cookie. Each state can be used once.
   - The Worker uses the GitHub token once, to ask `GET /user` who signed in, and then revokes it at once (a failed
     revoke is logged). The token is never stored. The state is claimed only after GitHub accepts the code.
   - The sign-in and callback answer GET only.
   - The session is a sealed cookie, `__Host-wdmap_csess`. It is HttpOnly, Secure and SameSite=Lax, and it lasts
     8 hours.
   - **Sign out** clears it and records its session id in the registry, so a copy of the cookie stops working at
     once. Rotating `CONNECTIONS_SEALING_KEY` signs everyone out.

   Cloudflare Access still works as an alternative, and the Worker verifies its `Cf-Access-Jwt-Assertion` header
   itself. Zero Trust asks for a payment method even on its free plan, which is why it is not the default. **If
   both are set up, both are required** on every request (Access header and GitHub session); GitHub's identity is
   the one recorded.
2. **The account must be on the owner list, checked on every request.** For GitHub, that is
   `CONNECTIONS_GITHUB_OWNERS`. For Access, it is `CONNECTIONS_OWNERS`.
   - Removing an entry locks that account out at once, even mid-session.
   - GitHub owners are **numeric account ids only**, which never change. A login name is not accepted, because a
     login can be renamed and then registered by someone else. An entry that is not a number is ignored, and with
     no valid id the page answers 503 naming the setting.

The Workday **Authorise** round trip also checks that the same owner is still signed in (and not signed out) when
Workday sends them back.

Every POST also needs this site's `Origin` and a form token sealed for the same owner (an hour). The page has no
script. Its CSP allows forms only to itself and to the sign-in hosts of its Authorise connections.

Without a complete lock, the sealing key or the Durable Object, the page answers 503. It names the missing settings
only to a verified owner. Everyone else sees a generic page, and the list goes to the log.

## Owner setup (once)

1. **GitHub OAuth App.** Go to GitHub, Settings, Developer settings, OAuth Apps, New OAuth App:
   - Application name: `Workday Data Map connections`.
   - Homepage URL: `https://workday-data-map.wdmap.workers.dev`.
   - Authorization callback URL: `https://workday-data-map.wdmap.workers.dev/connections/github/callback`.
   - Leave "Enable Device Flow" off.
   - Register it, then press **Generate a new client secret**.
2. **Your GitHub account id.** Open `https://api.github.com/users/<your-login>` and copy the number after `"id":`.
3. **Worker settings.** Go to Workers, workday-data-map, Settings, Variables and Secrets:
   - `GITHUB_OAUTH_CLIENT_ID` (Text): the OAuth App's Client ID.
   - `GITHUB_OAUTH_CLIENT_SECRET` (**Secret**): the client secret you just generated. You paste it; Claude never
     sees it.
   - `CONNECTIONS_GITHUB_OWNERS` (Text): your account id from step 2. Use a comma list for more than one owner.
   - `CONNECTIONS_SEALING_KEY` (**Secret**): 32 or more random characters you make (`openssl rand -base64 48`) and
     paste. It must differ from `LIVE_SEALING_KEY`, `WORKDAY_CLIENT_SECRET` and `AUDIT_PSEUDONYM_KEY`.
4. **Deploy.** Merging to main deploys, and the first deploy creates the Durable Object.
5. Open `https://workday-data-map.wdmap.workers.dev/connections` and press **Sign in with GitHub**. Then add the
   demo tenant: choose "Authorise", tick "Use this site's own API client", and press Authorise.

**Cloudflare Access instead (optional).** Set up a Zero Trust team, which asks for a payment method. Add a
self-hosted Access application for the path `connections` only, with a one-time PIN policy for your email. Then set
`ACCESS_TEAM_DOMAIN` (`<team>.cloudflareaccess.com`), `ACCESS_AUD` (the app's AUD tag) and `CONNECTIONS_OWNERS`
(your email). Do not use the Worker's "Protect this Worker behind Access" switch, because that would lock the whole
public site. If both locks are set up, both are required.

`LIVE_SEALING_KEY` is not used here.

## Live tenant tools per connection (CONN-003)

An Authorise connection can be offered to the live tenant tools (mcp/LIVE.md). Tick **Offer to the live tenant tools**
in its Authorise section and save. The card then shows its connector URL, `<site>/t/<connection id>/live/mcp`
(`/atlas/mcp` works the same), its Tenant health page, `<site>/t/<connection id>/health`, and the redirect URI to add to that connection's API client in Workday
(`<site>/oauth/workday/callback`, shared by every connection).

- Each person signs in to Workday as themselves through that connection's API client (SEC-001), for the tools and
  for Tenant health. Health keeps its sign-in cookie and browser history under `/t/<id>/health`, and ignores
  `HEALTH_TENANT_SETTINGS`, which describe the Worker's own tenant. The connection's own
  stored refresh token is never used for this.
- Only an Authorise connection can be offered. Any other id, an unticked one or one whose secrets cannot be opened
  answers exactly like an unknown path, so ids reveal nothing.
- The connection has its own issuer (`<site>/t/<id>`), so its tokens are sealed under a key of their own and never
  open for another connection or for the default `/live/mcp`.
- Writes keep every guard of mcp/LIVE.md. They are on only for a tenant named on `WRITE_TENANTS`.
- Sessions, the write ledger and `WRITE_TENANTS` go by tenant name, so a tenant name offered on two different hosts
  (or also the Worker's own tenant on other hosts) is refused. `AUDIT_READERS` applies to the Worker's own tenant
  only; a connection's tenant has no audit readers.
- Unticking stops new and existing sessions within a minute (the Worker keeps a 60 second cache per isolate). Lookups
  of uncached ids are rate limited per address.

## Read broker for Actions jobs (CONN-002)

Jobs on main read a tenant through `POST /broker/v1/read` instead of holding Workday secrets. The job sends one read
call; the Worker checks it and makes that single Workday read itself, so no job ever holds a Workday token
(connections/broker.mjs; design agreed with the Security thread 2026-12-05).

- **Who may call.** A GitHub Actions OIDC token (audience `workday-data-map-broker`) from this repository, on `main`,
  from one of `capture.yml`, `migrate-run.yml`, `migrate-sync.yml`, `tenant-daily.yml`, `assessment-pull.yml` (both
  `workflow_ref` and `job_workflow_ref`), in environment `tenant-read`, for a `workflow_dispatch`, `schedule`,
  `workflow_run` or `push` event. Everything else gets 401.
- **Which connection.** Only a `refresh_token` connection that is job-eligible, whose `workers/me` check found no
  worker (`not_worker`; `person`, `inconclusive` and never-checked are refused), whose token is not on the person list,
  and for which the owner ticked that workflow under "Jobs on main that may read through the broker". An Authorise
  connection is refused by design. ISU (direct login) connections are not served yet.
- **One run, one connection, one tenant.** The call names its tenant, or the connection's **tenant pin** (`pin`,
  shown on the connection's card): a keyed hash of the connection's id, method, tenant and hosts, so a request file in
  the public repository never names the tenant. The pin is compared in constant time, changes when the sealing key is
  rotated, and both the current and old key's pin work during a rotation. A run (any attempt) is bound to the first
  connection it used, and is capped at 3,000 calls and 500 MB.
- **Bulk reads (step 2).** `wql_data` (a checked WQL query, every page; integer `limit` 1 to 10,000 and `offset`),
  `wql_meta` (data sources, one source, its `fields` or `dataSourceFilters`; ids are one plain segment) and
  `report_data` (a custom report as JSON) pass Workday's body through as text, at most 5 MB per call, with the
  broker's own headers only. Every path is encoded and checked against its fixed shape before the one GET. A report's
  owner is the connection's **report owner** setting: the job sends only `{{tenant:report_owner}}` (or that same
  name), never another owner. Bytes are counted per run.
- **Read-only, enforced.** Only these read tools and `wql`, `rest`, `report` and `soap_get` exist. Arguments pass the shared rules
  (`tenant_access/rules.mjs`), every URL is built from the connection's own services host, SOAP is a catalogue `Get_`
  whose envelope the Worker builds (inner XML: `wd:` elements only, no declarations), and nothing sends PUT, PATCH,
  DELETE or any other POST.
- **Logged.** Every call writes one log line (run, attempt, workflow, commit, actor pseudonym, connection, tool,
  source name, outcome, row count; no query text, data or token), and the registry keeps one row per run attempt with
  its calls, rows and refusals.
- **Replies hold tenant data.** A job's logs are public: the client must never print rows. Replies are `no-store`.
- Refusals are fixed codes: `unauthorized`, `bad_request`, `not_eligible`, `method_not_served`,
  `not_allowed_for_workflow`, `tenant_mismatch`, `run_bound_to_other_connection`, `run_call_cap`, `run_byte_cap`,
  `rule`, `too_large`, `workday_error` (with Workday's HTTP status, never its text), `workday_sign_in_failed`.

**The job side** is `tenant_access/broker.py` (stdlib). It prints nothing; errors carry the HTTP status and the
broker's fixed code only. The OIDC token is reused for at most 4 minutes and kept in memory. A 401 or 403 stops the job
without a retry; only 502 and 503 are retried, with a capped backoff. **Capture** uses it when a request names
`connection` and `pin` (capture/README.md): `capture.yml`'s route job picks `capture-broker` (environment
`tenant-read`, permissions `id-token: write` and `contents: read`, no secret) for such a request and the old
`tenant-write` job only for a request without them. A broker refusal fails the run; nothing falls back to the
secrets. security/tests/test_broker_jobs.py holds these rules.

Owner setup, once: create the GitHub environment `tenant-read` limited to `main` (it holds no secret; done
2026-12-05), add a service-account connection here (an API Client for Integrations backed by an Integration System
User), set its report owner and tick the jobs it serves. Until that connection exists, broker requests fail closed
with `not_eligible`.

### Step 3: which jobs read through the broker (CONN-002, CONN-004)

| Job | Through the broker when | Without it |
| --- | --- | --- |
| `capture.yml` | the request names `connection` and `pin` (job `capture-broker`) | job `capture`, tenant-write secrets |
| `tenant-daily.yml` | the repository variables `BROKER_READ_CONNECTION` and `BROKER_READ_PIN` are set (job `snapshot-broker`); the Tenant Atlas history is then pushed with the job's OIDC token (audience `workday-data-map-atlas`, accepted on `/atlas/ingest` only from tenant-daily.yml on main in tenant-read), so `ATLAS_INGEST_KEY` is not needed | job `snapshot`, tenant-write secrets and `ATLAS_INGEST_KEY` |
| `assessment-pull.yml` | the request names `connection` and `pin` (job `pull-broker`, CONN-004): the gate's run file names the tenant as host `broker` and the pin, every request still passes the gate with its read source, and `connector.BrokerTransport` sends it as a broker read (WQL data and the connection's own report owner only; no token call, no SOAP) | job `pull`, tenant-write secrets |
| `migrate-run.yml`, `migrate-sync.yml` | not yet: see below | tenant-write secrets |
| `tenant-build.yml` | never for apply: it writes, and the broker is read-only by design | tenant-write secrets |

In every row exactly one job runs, chosen by a job with no secret; a broker refusal fails the run and nothing falls
back to the secrets (security/tests/test_broker_jobs.py, security/tests/test_write_workflows.py). The two variables
are public values: the connection id and its keyed tenant pin, never the tenant name.

**Why migrate is not on the broker yet.** A migrate run also reads and writes its target (Business Central,
Salesforce, ServiceNow, HubSpot, SCIM), with that target's secrets and the company settings in `MIGRATE_SETTINGS`.
The broker accepts only jobs in `tenant-read`, and a tenant-read job holds no secret (Security rule, held by
`test_every_tenant_read_job_anywhere_has_no_secret_and_only_id_token_and_contents`). A job cannot be both, and a
Workday extract cannot be handed from a tenant-read job to a tenant-write job without a key that one side would have
to hold. Two ways forward need an owner and Security decision: (a) a second broker environment (say `migrate-read`)
that may hold target secrets but no Workday secret, accepted by the broker for migrate-run.yml and migrate-sync.yml
only; or (b) keep migrate on its own API client in tenant-write and accept that its Workday secret stays. Tenant
Build stays on tenant-write either way, because its apply writes to the tenant and its reads (raw SOAP Get_ replies
and WSDL) are not broker tools.

**Secrets the owner can delete, and when.**

| Secret | Deletable when |
| --- | --- |
| `ATLAS_INGEST_KEY` (GitHub tenant-write and the Worker) | once tenant-daily runs through the broker (the two variables are set and a daily run has pushed its history) |
| `WORKDAY_REFRESH_TOKEN`, `WORKDAY_MIGRATE_CLIENT_SECRET`, the Workday keys in `MIGRATE_SETTINGS` | not yet: migrate-run, migrate-sync and tenant-build still sign in with them (above). Capture, the daily snapshot and the assessment pull stop using them once they run through the broker. |
| `WORKDAY_REPORT_OWNER` | once no capture request is pushed without a connection (the broker uses the connection's report owner setting) |

Nothing else changes: the target secrets (`BC_*`, `SF_*`, `SN_*`, `SCIM_*`, `HUBSPOT_TOKEN`), `TB_INPUT_KEY` and
the automerge token are not tenant read credentials.

**The service-account connection the live path needs** (tenant writes, so each needs the owner's go-ahead):
1. In the tenant: create an Integration System User for read jobs (no UI sessions), an integration system security
   group holding it, and Get/View on exactly the domains the daily snapshot, the capture requests and the assessment
   plans read; activate the pending security policy changes.
2. Share the custom reports the jobs call with that user (or make it their owner), with required prompts defaulted
   and "Do Not Prompt at Runtime", as TB-009 found.
3. Register an API Client for Integrations with non-expiring refresh tokens and the functional-area scopes those
   domains need (Tenant Non-Configurable included, for reports), and issue a refresh token for the Integration System
   User.
4. Here: add a connection of method "API client with refresh token", the owner pasting the client id, secret and
   refresh token; tick the service-account attestation; Test (it must find no worker behind the token); set the report
   owner; tick capture.yml, tenant-daily.yml and assessment-pull.yml.
5. In GitHub: set the repository variables `BROKER_READ_CONNECTION` and `BROKER_READ_PIN` from the connection's card.

## What a connection does not do

- It does not switch writes on. Writes still need the tenant on `WRITE_TENANTS` and every guard in mcp/LIVE.md and
  security/workflows/README.md.
- It does not bypass the tenant pull gate (SEC-020). A pull still checks the pinned tenant, the granted domains and
  the issued notice.
- The kind `production` is allowed for read connections. It changes nothing else.

## Follow-ups

- **CONN-002 next steps.** Capture, the daily snapshot and the assessment pull are on the broker (step 3). Migrate
  waits on the decision above; ISU (direct login) connections are still `method_not_served`.
- **CONN-004 done** differently from the first plan: the assessment connector never receives a token
  (`WDPULL_ACCESS_TOKEN`); each gated request is sent as a broker read, so no Workday token leaves the Worker.
