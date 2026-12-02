# Runnable tenant health checks

`backlog/health/checks.json` says **what** to check. This folder makes checks **run**: each pack in `packs/`
turns catalogue checks into calls on the live tenant MCP tools (`tenant_wql_query`, `tenant_soap_get`,
`tenant_rest_get`, `tenant_run_report`, all read-only) plus a threshold rule. The same pack runs in two places:

- `runner.py`: Python, used by tests against recorded fixtures (`fixtures/`) and by offline runs.
- `runner.mjs`: JavaScript, used server-side by the private signed-in Tenant health page (`api/health.js`).
  It must give the same result as `runner.py` on every fixture (conformance test).

Nothing in this folder is published as a static file: only the private `/health` function bundles the code, the
generated modules below and nothing else (`pipeline/publish.json`). Fixtures are synthetic, never tenant data.

## Chunked runs (`/health/run`, `/health/score`)

The page has to work on a free Cloudflare Worker (at most 50 outbound fetches and about 10 ms CPU per request, no
file system) as well as on Vercel, so one run is many small requests driven by the browser:

1. `POST /health/run` with `{}` returns the **plan**: `{run, run_id, as_of, checks: [ids], packs: [{pack, title, checks}],
   budget, expires_in}`. No Workday call. `run` is a sealed run token bound to the session; it carries `as_of`,
   `run_id` and the start time, and expires after 10 minutes (`RUN_TTL_S`): the whole-run deadline.
2. `POST /health/run` with `{run, checks: [ids]}` runs those checks in order (`runner.mjs` `runCheck`) and returns
   `{run_id, as_of, results: {id: result}, remaining: [ids], calls, answered, unauthorized_calls}`. A batch makes at
   most `BATCH.calls` = 45 Workday calls (5 under the Worker's 50). Before each check after the first it stops when
   the check's worst case (`maxCalls`: 1 or 2 calls for a `failing` check, else 1 per 200 rows up to `max_rows`, plus
   the join) would not fit the calls left, after 15 checks, or after 20 s; the rest come back in `remaining`, which the
   browser sends next. A check that still runs past 45 calls ends as `error` with detail `CallBudgetExceeded`, never a
   crash; no Workday call is made after 30 s; a batch also stops starting checks once 1,500 rows were read, to keep CPU per request low (`DeadlineExceeded`).
3. `POST /health/score` with `{run, results: {id: {status}}, history}` returns `{meta, score, moved, trend, checks}`.
   Statuses only (scoring reads nothing else), so the body stays small; no Workday call. `meta` is the snapshot header
   (`run_id, extracted_at, as_of, scoring_version, catalogue_version, packs`); the browser adds the results it collected
   to make the same snapshot as before and keeps it (localStorage, last 12). `trend` is one point per history snapshot
   plus this run, each scored under today's catalogue and scoring version (`restated: true` when the snapshot was
   taken under another version, which history entries may name in `catalogue_version` / `scoring_version`). `checks`
   maps every catalogue id to `{title, pillar, severity, fix_hint}`; for runnable checks it adds the catalogue's
   insight text when present (`domain, why_it_matters, business_risk, affected, next_step, source, impact_area`) and
   `rule: {metric, green_max, amber_max}` from the pack. Query text never leaves the server.

## The page (`page.mjs`)

Server-side the page is a constant string with the CSP nonce spliced in; everything is drawn in the browser from
the `/health/score` answer, with `textContent` only and no `style=""` attributes (the CSP has no `unsafe-inline`).

- **Insights first**: a one-sentence headline, Top risks (`reason_codes` with status, severity, points lost, why it
  matters and the next step), Fix first (the three fixes worth the most points: a check's lost points come back and,
  for a severity-5 red, the cap may move; an estimate, hence "about"), and caps and coverage in plain words.
- **Visuals**: the 300 to 850 gauge with the five bands, cap mark and uncapped pointer; a card per pillar (sub-score
  on the band scale, status mix, coverage); the trend (band shading, restated and not-scored markers, hover values,
  table view); what moved as a diverging bar per check.
- **All checks**: grouped by pillar and severity (or status), filter by status, pillar and text, sort; each row opens
  to the result against the pack's thresholds, why it matters, business risk, who is affected, next step, fix hint,
  source and impact area. A check without `why_it_matters` shows general guidance from its pillar and severity,
  labelled as such, so no result is ever shown without a reason to care.
- Status is never colour alone (glyph and word on every pill); light and dark follow the system or the Theme button.
- `riskCard`, `fixCard`, `renderGauge`, `renderRow` and friends are small separate functions so a shared design
  system can replace them one at a time.

Workday answers 401 both for an expired sign-in and for a resource outside the API client's scopes. Each batch reports
`answered` and `unauthorized_calls`; when a whole run had 401s and nothing answered, the page treats the sign-in as
expired and posts `/health/signout`.

Guards on every POST: `Origin` must be this site (or `Sec-Fetch-Site: same-origin` without one), signed-in session,
`Content-Type: application/json` exactly, body at most 200 KB and a JSON object, run token valid for this session
(409 `run_expired` otherwise), check ids distinct and from the plan, results and history `{check id: {status}}` with
known statuses. Per session and 10 minutes (`RUN_LIMIT`, in memory per instance): 4 runs started, 40 requests to
`run` and `score`, and 4 x the runnable checks run; plus the per-IP limit of the map server.

Packs and the catalogue are imported, never read from disk: `pipeline/health_modules.py` (run by `pipeline/run.sh`)
writes `packs/index.mjs` from `packs/*.json` (not `example.json`) and `catalogue.mjs` from `catalogue.json`; edit the
JSON and rerun it (`tests/test_health_modules.py` fails on a stale module). Configuration comes in as
`handleHealth(req, env)`: `api/health.js` passes Node's environment, a Worker passes its `env`.

## Pack format (`packs/<pack>.json`)

```json
{"pack": "integration", "title": "Integration health", "catalogue_version": "0.1",
 "checks": [{
   "id": "HC-I-001",                       // catalogue id in backlog/health/checks.json (same pillar, severity)
   "title": "Integration events failing",
   "population": {"tool": "tenant_wql_query", "args": {"query": "SELECT ... FROM ..."}},
   "failing":    {"tool": "tenant_wql_query", "args": {"query": "SELECT ... WHERE ..."}},
   "fail_when":  {"field": "status", "op": "in", "value": ["Failed", "Error"]},
   "metric": "count",                      // "count" = failing rows, "rate" = failing / population (0..1)
   "green_max": 0, "amber_max": 2,         // metric <= green_max green, <= amber_max amber, else red
   "evidence_field": "workdayID",          // id field kept (sha256-hashed) for failing rows; never names
   "notes": "why this query, known limits"
 }]}
```

Rules:
- Give `failing` (its `total` is the failing count) **or** `fail_when` (rows of `population` are fetched, up to
  `max_rows`, default 2000, and filtered), not both. `population` is optional for `metric: "count"`. With a `join` (below), `fail_when` is optional.
- `fail_when` ops: `eq`, `ne`, `in`, `not_in`, `empty`, `not_empty`, `gt`, `lt`, `older_than_days`
  (field is an ISO date, value is days before the run's `as_of`). Combine with `{"all": [...]}` or `{"any": [...]}`.
- A tool error gives status `error`; a check whose tool is unavailable gives `skipped`. Neither is a red.
- Dates in query args: write `{{as_of}}` or `{{as_of-30d}}`; the runner fills in ISO dates relative to the run date.
- Field names are what the live tool returns inside `untrusted_record`.

## Joins (two queries in one check)

When one query can't answer a check (WQL can't join across data sources), a `fail_when` check can join its
`population` rows to the rows of a second read query:

```json
{"id": "HC-I-018", "title": "Integrations run as implementer accounts",
 "population": {"tool": "tenant_wql_query", "args": {"query": "SELECT ... FROM integrationEvents"}},
 "join": {"query": {"tool": "tenant_wql_query", "args": {"query": "SELECT ... FROM allWorkdayAccounts"}},
          "on": ["ranAsSystemUser", "account"],    // [population field, join field]; one string if both are the same
          "how": "inner",                           // "inner" (default), "left" or "anti"
          "prefix": "acct_",                        // join fields are merged as acct_<field>; default "j_"; must not be empty
          "max_rows": 2000},                        // optional; default the check's max_rows, then 2000
 "fail_when": {"field": "acct_isImplementer", "op": "eq", "value": true},
 "metric": "rate", "green_max": 0, "amber_max": 0, "evidence_field": "workdayID"}
```

- Both queries are fetched in full (up to `max_rows`). Rows match on equal field values: an instance
  `{descriptor, id}` compares by `id`, and a list of instances matches if any id matches. Strings and numbers never
  match each other (`"1"` is not `1`); empty values, booleans and objects without an `id` match nothing.
- `inner` keeps population rows with a match, `left` keeps all of them, `anti` keeps those with no match. A kept row
  fails when `fail_when` holds for it merged with any one of its matches (`left`: or with no join fields when it has
  none). Without `fail_when`, every kept row fails (the usual case for `anti`).
- Each population row is counted once, so `failing` never exceeds `population`, and `rate` is failing / population.
  Evidence comes from the merged row, so `evidence_field` may name a population field or a prefixed join field.
- If the join query has more rows than `max_rows` the check is an `error` (`JoinTruncated`), because matching
  against part of it would give false failures (`anti`) or false passes (`inner`). Errors and unavailable tools on
  the join query give `error` and `skipped`, as on the population query. `join` can't be combined with `failing`.
- `{{as_of}}` tokens work in the join query's args. `packs/example.json` has synthetic anti, inner and left joins.
