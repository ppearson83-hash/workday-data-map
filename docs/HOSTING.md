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
| 20,000 asset files, 25 MiB each | ~40 files, largest the gzipped DuckDB .wasm at about 7 MB (MAP-010) |
| Durable Objects: SQLite storage only, 5 GB, 100,000 requests a day | The write ledger (SEC-025): 2-3 small records per write. The session registry (SEC-026): one read per `tools/call` and per refresh (not for `initialize`, `ping`, `tools/list` or notifications), one small row per sign-in. Both count toward the same daily 100,000; each adds one subrequest to a tool call (now 2-3 of 50). See "Session registry allowance" below. |

No deployment cap: deploys come only from main through GitHub Actions.

**Spend cap: $0 a month.** The account stays on Workers Free, with no payment method. Going over a free limit gets an error (1027 for the daily request limit) and is never billed. Moving to Workers Paid needs the owner's say-so and a new cap recorded here. The owner declined Cloudflare Zero Trust (2026-12-02) because it asks for a payment method, so `/connections` is locked with a free GitHub sign-in instead (CONN-001).

**Session registry allowance (SEC-026).** Every live tool call reads the registry once, and Durable Objects on the free plan allow 100,000 requests a day across the registry and the write ledger. The shared `MCP_RATE_CLIENT` limiter (60 a minute, keyed by session id on the live endpoint) runs before the read, so a client that floods is stopped with 429 before it costs a read. One session calling tools flat out at that limit for a whole day would still use about 86,000 reads, and two would use the allowance up. When it is used up, the registry cannot be read and every live tool call and refresh answers 503 until the daily reset (00:00 UTC): the endpoint fails closed, it never skips the check. Normal use is a few hundred calls a day. If the allowance is ever hit in normal use, that is a FIN-025 end condition (Workers Paid), not a reason to cache the check.

**Rate limits for the anonymous `/mcp`** (SEC-017) are two rate limiting bindings in `wrangler.jsonc`, `MCP_RATE_CLIENT` and `MCP_RATE_ALL`. They need no dashboard setup. Invocation logs are off, so request metadata isn't stored; console lines stay 3 days. See mcp/README.md, Anonymous access.

## Plain-English SQL (/api/nl2sql)

The explorer's SQL tab has an "Ask in plain English" box (AI-032, `nl2sql/`). The Worker sends the question and the list of views (`nl2sql/schema.mjs`: names, types, allowed values, no rows) to a model and returns one SQL query. The browser checks it (`nl2sql/guard.mjs`: read-only SELECT, map views only, then DuckDB's parser) before running it on the public data in the page.

- Default model: Workers AI through the `AI` binding in wrangler.jsonc, on the free daily allowance. Nothing to set up. AI-044: the box has its own share of the allowance (2,500 neurons a day, about a dozen questions, Durable Object `AiBudget`, nl2sql/budget.mjs) so it cannot use up the evals' share. When its share is spent it says so and when it resets (midnight UTC); `AI_BUDGET_NL2SQL` and `AI_BUDGET_EVAL` Worker variables change the shares.
- Claude instead: the owner adds an `ANTHROPIC_API_KEY` secret to the Worker in the Cloudflare dashboard (Workers, workday-data-map, Settings, Variables and Secrets, type Secret). Never paste it in chat or commit it. `NL2SQL_CLAUDE_MODEL` overrides the model; `NL2SQL_PROVIDER` (`claude`, `workers-ai`, `off`) forces one.
- Limits: `NL2SQL_RATE_CLIENT` 6 questions a minute per address, `NL2SQL_RATE_ALL` 120 a minute overall. Logs hold provider, outcome and time only.
- Score a deployment: `python3 evals/nl2sql/run.py --endpoint https://workday-data-map.wdmap.workers.dev/api/nl2sql`.
- Local: `ANTHROPIC_API_KEY=... npm run local` turns the box on at http://localhost:4000/; without a key it stays hidden.

## Eval model (/api/eval-model)

AI-039: the evals workflow runs its model turns on the free Workers AI allowance through this route (`evals/proxy/eval_model.mjs`). There is no secret to set. A call must carry a GitHub Actions OIDC token for this repository's `evals.yml` on main; any other caller gets 401. Only the models in `EVAL_MODELS` run, with at most 2,048 output tokens, and `EVAL_RATE_ALL` allows 60 calls a minute overall. A token whose claims are wrong is refused before any key fetch, and an unknown signing key refetches GitHub's keys at most every 5 minutes. Logs hold the model, outcome and time. When the evals' share of the daily allowance (AI-044, 7,000 neurons) or the allowance itself runs out, the route answers 503 and the evals report the run as skipped. evals/README.md has the details.

## Allowance counts (/api/ai-budget)

AI-043: `GET /api/ai-budget` shows today's use of the free Workers AI allowance by caller (`eval`, `nl2sql`) and by the GitHub event that started each eval call (`schedule`, `workflow_dispatch`, `push`), with spend, open holds and refusals. Counts only: no prompt, question or identity. It is rate limited like `/mcp`. 2,000 of the `eval` share are kept for scheduled and hand-started runs (`AI_BUDGET_EVAL_RESERVE`).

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
   - Secret, **required** (SEC-026): `LIVE_SEALING_KEY`, 32 or more random characters the owner makes and pastes
     (for example the output of `openssl rand -base64 48`). It must not be the Workday client secret, and **each
     host gets its own value**: never paste the Worker's value into Vercel or another deployment. It seals every
     token the live endpoint and the Tenant health page hand out. Until it is set, `/live/mcp`, `/oauth/*` and
     `/health` answer 503 and name it. Changing it later signs everyone out (that is how to sign everyone out).
   - Session registry (SEC-026): the `LIVE_SESSIONS` Durable Object (class `LiveSessions`, migration
     `v2-live-sessions` in `wrangler.jsonc`) needs no dashboard setup and no id; the deploy creates it. See
     mcp/LIVE.md "Sessions and scope".
   - Write ledger (SEC-025): the `WRITE_LEDGER` Durable Object needs no setup. Secret `AUDIT_PSEUDONYM_KEY` (32+
     random bytes, pasted by the owner) and text `AUDIT_READERS` (the owner's Workday ID) are set here. See
     mcp/LIVE.md "Write ledger".

## Tenant connections (/connections, CONN-001)

The owner-only page where tenants and their sign-in (Authorise, refresh token, or an Integration System User) are
set up. It is locked by a GitHub sign-in limited to the owner's GitHub account (free, no payment method): a GitHub
OAuth App plus the Worker settings `GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET` (Secret) and
`CONNECTIONS_GITHUB_OWNERS`. Cloudflare Access (`ACCESS_TEAM_DOMAIN`, `ACCESS_AUD`, `CONNECTIONS_OWNERS`) still works
as an alternative, but Zero Trust asks for a payment method, so it is not the default. It also needs its own Worker Secret `CONNECTIONS_SEALING_KEY` (not `LIVE_SEALING_KEY`), and the
`TENANT_CONNECTIONS` Durable Object, which the deploy creates. Without them it answers 503. Setup steps and the security model: [connections/README.md](../connections/README.md).

## Deploying SEC-026 (separate sealing key, sessions) the first time

1. Before or right after the deploy, add the Worker Secret `LIVE_SEALING_KEY` (step 5 above). Order does not
   matter for safety: without the secret the live endpoint and `/health` answer 503, they do not fall back to the
   old key.
2. Every token and client registration sealed under the old key (derived from the Workday client secret) stops
   working. Each person signs in again; if Claude says "Unknown client", remove the connector and add it again.
3. Sign-ins are now read only unless write is asked for and agreed (mcp/LIVE.md).

**Vercel copy.** Vercel has no Durable Objects, so there is no session registry and no write ledger there: the
Vercel copy issues read-only sign-ins that last 24 hours and cannot be ended early, `tenant_sessions`,
`tenant_end_session` and `/oauth/revoke` say so, and writes stay off. It needs a `LIVE_SEALING_KEY` environment
variable (Production, Sensitive) or it answers 503: make a **new random value for it, different from the
Worker's**, and set `PUBLIC_BASE_URL` to the Vercel address. Tokens do not cross hosts even if the values match
(the key is tied to the public address and tokens carry a registry flag), but separate values mean that never has
to be relied on: a session ended on the Worker must not stay usable somewhere that cannot check.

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

## Scheduled workflows (CI-002)

GitHub has never fired a `schedule` run in this repository, and we do not pay for GitHub. The Worker's cron
(`triggers.crons` in `wrangler.jsonc`, every 15 minutes, free plan) starts the scheduled workflows instead:
`.github/cron/dispatch.mjs` lists each workflow and its UTC time (a test checks they match the workflows' `cron:`
lines) and calls `workflow_dispatch` on `main` for those that fell due since the last tick. Logs carry only the
workflow names and HTTP status.

One-time setup (the owner; Claude never sees the token):

1. GitHub, Settings, Developer settings, Fine-grained tokens, Generate new token: repository access *Only select
   repositories* = `workday-data-map`; permissions *Actions: Read and write* (Metadata read is added
   automatically), nothing else; expiry up to a year.
2. Cloudflare dashboard, Workers and Pages, `workday-data-map`, Settings, Variables and Secrets, Add, type
   *Secret*, name `GH_DISPATCH_TOKEN`, paste the token, Deploy.

Without the secret the cron logs `GH_DISPATCH_TOKEN not set` and calls nothing. A dispatched run shows the event
`workflow_dispatch`, not `schedule`; a job gated on the schedule event needs a dispatch input to run.
