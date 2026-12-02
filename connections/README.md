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
  If a test finds a person while a new token is being saved, the new token gets the mark too (erring safe); pasting
  the same token again keeps the mark, and only a different token or API client clears it.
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

1. **Cloudflare Access** in front of `/connections`. The Worker verifies the `Cf-Access-Jwt-Assertion` header itself
   (RS256 against the team's keys, the application's AUD tag, issuer, expiry), so a request that skips Access is
   refused.
2. The email in that token must be on `CONNECTIONS_OWNERS`. A loose Access policy still does not let anyone else in.

Every POST also needs this site's `Origin` and a form token sealed for the same owner (an hour). The page has no
script. Its CSP allows forms only to itself and to the sign-in hosts of its Authorise connections.

Without any one setting, the page answers 503. It names the missing setting only to a verified owner, when Access
itself is configured. Everyone else sees a generic page, and the list goes to the log.

## Owner setup (once)

1. **Zero Trust team.** In the Cloudflare dashboard, open Zero Trust and pick a team name (for example `wdmap`) on the
   Free plan. Cloudflare asks for payment details during onboarding even on the Free plan and does not charge them.
   docs/HOSTING.md records this exception to "no payment method".
2. **Access application for the path only.** Go to Zero Trust, Access, Applications, Add an application,
   Self-hosted. Set the domain to `workday-data-map.wdmap.workers.dev` and the path to `connections`. Add a policy:
   Allow, Emails, your email. Login method: One-time PIN (email code). Do **not** use the Worker's "Protect this
   Worker behind Access" switch: that would lock the whole public site. If the dashboard will not take a path on
   the `workers.dev` hostname, put the Worker on a custom domain in a Cloudflare zone and protect
   `<domain>/connections` there. Either way the Worker refuses any request without a valid Access token for
   `ACCESS_AUD`, so a wrong setup leaves the page shut, not open.
3. **Worker secret** `CONNECTIONS_SEALING_KEY` (type Secret): 32 or more random characters you make
   (`openssl rand -base64 48`) and paste. It must differ from `LIVE_SEALING_KEY`, `WORKDAY_CLIENT_SECRET` and
   `AUDIT_PSEUDONYM_KEY`.
   **Worker variables** (Workers, workday-data-map, Settings, Variables and Secrets, type Text):
   - `ACCESS_TEAM_DOMAIN` is `<team>.cloudflareaccess.com`, from Zero Trust, Settings.
   - `ACCESS_AUD` is the application's "Application Audience (AUD) Tag", found on the app's edit page under
     Additional settings.
   - `CONNECTIONS_OWNERS` is your email, the same one as the Access policy (a comma list for more than one).
4. **Deploy.** Merging to main deploys, and the first deploy creates the Durable Object.
5. Open `https://workday-data-map.wdmap.workers.dev/connections`, sign in with the emailed code, and add the demo
   tenant. Choose "Authorise" and tick "Use this site's own API client", then press Authorise.

`LIVE_SEALING_KEY` is not used here.

## What a connection does not do

- It does not switch writes on. Writes still need the tenant on `WRITE_TENANTS` and every guard in mcp/LIVE.md and
  security/workflows/README.md.
- It does not bypass the tenant pull gate (SEC-020). A pull still checks the pinned tenant, the granted domains and
  the issued notice.
- The kind `production` is allowed for read connections. It changes nothing else.

## Follow-ups

- **CONN-002 broker for GitHub Actions.** Stage 2 jobs (capture, tenant build, migrate, daily) ask the Worker for a
  short-lived access token for a named connection. They prove who they are with GitHub's OIDC token (this repository,
  main, environment `tenant-write`). Only API Client for Integrations and ISU connections are served, never an
  Authorise one. The refresh token never leaves the Worker, and `MIGRATE_SETTINGS` and `WORKDAY_REFRESH_TOKEN` can
  then go. The design is agreed with the Security thread first.
- **CONN-003 tenant picker** for the live MCP (`/live/<connection>/mcp`, signing each person in through that
  connection's API client, SEC-001) and for Tenant health.
- **CONN-004** feeds the assessment connector (ASM-004) a broker token through the pull gate's `WDPULL_ACCESS_TOKEN`.
