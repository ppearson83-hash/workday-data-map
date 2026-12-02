# Hosting on Cloudflare Workers (free plan)

The site, the read-only map MCP (`/mcp`) and the live tenant MCP with its OAuth proxy (`/live/mcp`, `/oauth/*`,
`/.well-known/*`) run as one Cloudflare Worker with static assets. It replaces Vercel, whose free plan caps
deployments per day. Vercel keeps running until the Worker passes the Playwright smoke tests and the two
cut-over steps below are done.

## What runs where

| Path | Served by | Code |
|---|---|---|
| `/`, `/app.js`, `/data/*` | Workers static assets (free, unlimited, never invoke the Worker) | `public/`, built by `pipeline/publish.mjs` (SEC-003 allow-list) |
| `/mcp` | Worker | `worker/index.js` → `mcp/server.js` |
| `/live/mcp`, `/oauth/*`, `/.well-known/*` | Worker | `worker/index.js` → `mcp/live.js` |
| `/health`, `/health/run`, `/health/score`, `/health/signout` | Worker | `worker/index.js` → `health/server.mjs` (private, signed in; runs are chunked by the browser, at most 45 Workday calls per request; the Workday sign-in returns on `/oauth/workday/callback` and goes to `health/auth.mjs`) |
| anything else | 404 | `not_found_handling: none`, nothing outside `public/` is uploaded |

`wrangler.jsonc` lists the Worker paths in `assets.run_worker_first`. `pipeline/publish.mjs` checks that the
assets folder is the allow-listed output, that `worker/` holds only the allow-listed entry
(`publish.json` → `worker.main`), that no other wrangler config (`wrangler.json`, `wrangler.toml`, `.wrangler/deploy/config.json`) could take precedence, and writes `public/_headers` (cache and Arrow content type for `/data/*`).

## Free plan limits that matter

| Limit (free) | Our use |
|---|---|
| 100,000 Worker requests a day | MCP calls only; static files don't count |
| 10 ms CPU per request | `find_object` was ~20 ms, now 2-7 ms warm (search strings normalised once at load; the Worker warms the search code at startup so a fresh isolate doesn't pay JIT cost on the first request). Other tools < 1 ms. The live tools mostly wait on Workday, which is not CPU. |
| 1 s startup | Loading the 1.3 MB gzipped map takes ~150-200 ms at global scope |
| 50 external fetches per request | One live tool call makes 1-2 Workday calls. A tenant health run that makes hundreds of calls must be split into batches of under 50 per request, or move to Workers Paid ($5 a month: 30 s CPU, 10,000 fetches). |
| 128 MB memory | The map uses ~25 MB |
| 20,000 asset files, 25 MiB each | ~25 files, largest under 5 MB |
| Durable Objects: SQLite storage only, 5 GB, 100,000 requests a day | The write ledger (SEC-025): 2-3 small records per write |

No deployment cap: deploys come only from main through GitHub Actions.

**Spend cap: $0 a month.** The account stays on Workers Free, with no payment method. Going over a free limit gets an error (1027 for the daily request limit) and is never billed. Moving to Workers Paid needs the owner's say-so and a new cap recorded here.

**Rate limits for the anonymous `/mcp`** (SEC-017) are two rate limiting bindings in `wrangler.jsonc`, `MCP_RATE_CLIENT` and `MCP_RATE_ALL`. They need no dashboard setup. Invocation logs are off, so request metadata isn't stored; console lines stay 3 days. See mcp/README.md, Anonymous access.

## How a deploy happens

`.github/workflows/deploy-cloudflare.yml` runs on every push to main (and on demand): build `public/`, run the
MCP unit tests, `wrangler deploy` (pinned version), then the Playwright smoke tests against the deployed URL.
Without the `CLOUDFLARE_API_TOKEN` secret it skips the deploy with a notice. Pull requests and other branches never deploy. A failed `wrangler deploy` fails the run.

Local check before merging: `node pipeline/publish.mjs && npx wrangler@4.163.0 dev` serves the Worker on
http://localhost:8787 with the real Workers runtime; then `BASE_URL=http://127.0.0.1:8787 npx playwright test e2e/mcp.spec.js e2e/exposure.spec.js`.

## One-time setup (the owner does the sign-ins and secrets)

1. **Cloudflare account.** Sign up or sign in at dash.cloudflare.com (free plan). Workers & Pages → pick a
   `workers.dev` subdomain if asked. The subdomain appears in the public URL, so choose a neutral one.
2. **API token for GitHub Actions.** My Profile → API Tokens → Create Token → template "Edit Cloudflare Workers"
   → this account, all zones → Create. Copy it once.
3. **GitHub environment secret.** Repo Settings → Environments → New environment `cloudflare` → Deployment
   branches and tags: Selected branches, add `main` → Environment secrets → Add `CLOUDFLARE_API_TOKEN` = the token.
   Optional: `CLOUDFLARE_ACCOUNT_ID` (Workers & Pages overview). Keeping the token in an environment limited to
   main means a branch with an edited workflow can't reach it; the workflow also refuses to deploy from other refs.
4. **First deploy.** Actions → deploy-cloudflare → Run workflow (or merge anything to main). The log prints the
   URL, `https://workday-data-map.<subdomain>.workers.dev`; the smoke job tests it.
5. **Worker settings** (Workers & Pages → workday-data-map → Settings → Variables and Secrets):
   - Text: `WORKDAY_TENANT_URL`, `WORKDAY_SERVICES_HOST`, `WORKDAY_CLIENT_ID` (same values as on Vercel),
     `PUBLIC_BASE_URL` = the workers.dev URL.
   - Secret: `WORKDAY_CLIENT_SECRET`, pasted by the owner. `keep_vars: true` keeps these across deploys.
   - Text (writes, optional): `WRITE_TENANTS` = `<tenant>=demo` to allow the allow-listed writes on that
     non-production tenant (empty: read-only); `LIVE_WRITES` = `off` is the off switch. See mcp/LIVE.md "Writes".
   - Write ledger (SEC-025): the `WRITE_LEDGER` Durable Object needs no setup. Secret `AUDIT_PSEUDONYM_KEY` (32+
     random bytes, pasted by the owner) and text `AUDIT_READERS` (the owner's Workday ID) are set here. See
     mcp/LIVE.md "Write ledger".

## Cut-over (live MCP)

The Workday API client accepts one redirect URI, so the live MCP works on one host at a time.

1. In the tenant, task **Edit API Client** (or View API Clients → the client → Edit): change the redirect URI to
   `<worker URL>/oauth/workday/callback`. Add `<worker URL>` to the CORS domains if the field is there.
2. In Claude: Settings → Connectors → the live Workday map connector → remove it, then Add custom connector with
   URL `<worker URL>/live/mcp` and Connect (sign in to Workday). Claude Code: `claude mcp remove workday-live`, then
   `claude mcp add --transport http workday-live <worker URL>/live/mcp` and authenticate in `/mcp`.
3. The read-only connector (if added): replace the URL with `<worker URL>/mcp`.
4. Point the daily e2e run at the Worker (`PRODUCTION_URL` in `.github/workflows/e2e.yml`).
5. After a few days of green runs, disconnect the Vercel project from the repo (Vercel → project → Settings →
   Git → Disconnect) or delete it. Until then main also deploys to Vercel, which is harmless.

Rolling back: reverse step 1 and 2 to the Vercel URL; Vercel is untouched until step 5.
