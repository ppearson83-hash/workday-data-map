# Tenant connections (CONN-001)

`/connections` on the Worker is where the owner chooses which Workday tenants this deployment can reach and how each
one signs in. Until now the tenant was fixed in Worker variables and the `MIGRATE_SETTINGS` secret, and the refresh
token was set by hand.

This first slice adds the page, encrypted storage, the **Authorise** button and **Test connection**. Nothing else reads
the registry yet. The follow-ups below wire up the consumers.

## Sign-in methods

| Method | What the owner enters | What is stored (sealed) | Test |
|---|---|---|---|
| Authorise (Workday sign-in) | API client id and secret (or "use this site's own API client" for the site's own tenant), optional PKCE | client secret, then the refresh token Workday issues | refresh, then `GET common/v1/{tenant}/workers/me` |
| API client and refresh token | API Client for Integrations id, secret and refresh token | client secret, refresh token (rotated ones replace it) | the same |
| Direct login (Integration System User) | ISU user name and password | password | SOAP `Get_Server_Timestamp` (Integrations) with a WS-Security UsernameToken |

The Authorise sign-in returns on the same redirect URI the live MCP's API client already has,
`https://workday-data-map.wdmap.workers.dev/oauth/workday/callback`. `worker/index.js` hands it states sealed as
`cstate` to `connectionsCallback()`. The round trip is bound to the browser that started it by a short-lived
`HttpOnly` cookie whose hash is sealed in the state, and to the connection as it was (method, tenant and hosts). If the
connection changes during sign-in, nothing is stored.

x509 / JWT bearer sign-in is not built yet. It slots in as a fourth method.

## How secrets are kept

- Secrets are typed into the page by the owner and sealed at once (AES-256-GCM, key derived by HKDF from
  `LIVE_SEALING_KEY` for this purpose only). Claude never sees or types them.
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
- Log lines (`audit: "tenant_connection"`) carry an owner pseudonym, the connection id and the action, never an email
  or a secret.
- Rotating `LIVE_SEALING_KEY` makes every stored secret unreadable. Each connection then has to be set up again.

## Who can use it

Two locks, both required:

1. **Cloudflare Access** in front of `/connections`. The Worker verifies the `Cf-Access-Jwt-Assertion` header itself
   (RS256 against the team's keys, the application's AUD tag, issuer, expiry), so a request that skips Access is
   refused.
2. The email in that token must be on `CONNECTIONS_OWNERS`. A loose Access policy still does not let anyone else in.

Every POST also needs this site's `Origin` and a form token sealed for the same owner (an hour). The page has no
script. Its CSP allows forms only to itself and to the sign-in hosts of its Authorise connections.

Without any one setting, the page answers 503 and names the setting that is missing.

## Owner setup (once)

1. **Zero Trust team.** In the Cloudflare dashboard, open Zero Trust and pick a team name (for example `wdmap`) on the
   Free plan. Cloudflare asks for payment details during onboarding even on the Free plan and does not charge them.
   This changes the "no payment method" note in docs/HOSTING.md, so record the decision there.
2. **Access application for the path only.** Go to Zero Trust, Access, Applications, Add an application,
   Self-hosted. Set the domain to `workday-data-map.wdmap.workers.dev` and the path to `connections`. Add a policy:
   Allow, Emails, your email. Login method: One-time PIN (email code). Do **not** use the Worker's "Protect this
   Worker behind Access" switch: that would lock the whole public site.
3. **Worker variables** (Workers, workday-data-map, Settings, Variables and Secrets, type Text):
   - `ACCESS_TEAM_DOMAIN` is `<team>.cloudflareaccess.com`, from Zero Trust, Settings.
   - `ACCESS_AUD` is the application's "Application Audience (AUD) Tag", found on the app's edit page under
     Additional settings.
   - `CONNECTIONS_OWNERS` is your email, the same one as the Access policy (a comma list for more than one).
4. **Deploy.** Merging to main deploys, and the first deploy creates the Durable Object.
5. Open `https://workday-data-map.wdmap.workers.dev/connections`, sign in with the emailed code, and add the demo
   tenant. Choose "Authorise" and tick "Use this site's own API client", then press Authorise.

`LIVE_SEALING_KEY` is already set for the live MCP and is reused.

## What a connection does not do

- It does not switch writes on. Writes still need the tenant on `WRITE_TENANTS` and every guard in mcp/LIVE.md and
  security/workflows/README.md.
- It does not bypass the tenant pull gate (SEC-020). A pull still checks the pinned tenant, the granted domains and
  the issued notice.
- The kind `production` is allowed for read connections. It changes nothing else.

## Follow-ups

- **CONN-002 broker for GitHub Actions.** Stage 2 jobs (capture, tenant build, migrate, daily) ask the Worker for a
  short-lived access token for a named connection, proving who they are with GitHub's OIDC token (this repository,
  main, environment `tenant-write`). The refresh token never leaves the Worker, and `MIGRATE_SETTINGS` and
  `WORKDAY_REFRESH_TOKEN` can then go.
- **CONN-003 tenant picker** for the live MCP (`/live/<connection>/mcp`, signing each person in through that
  connection's API client, SEC-001) and for Tenant health.
- **CONN-004** feeds the assessment connector (ASM-004) a broker token through the pull gate's `WDPULL_ACCESS_TOKEN`.
