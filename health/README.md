# Runnable tenant health checks

`backlog/health/checks.json` says **what** to check. This folder makes checks **run**: each pack in `packs/`
turns catalogue checks into calls on the live tenant MCP tools (`tenant_wql_query`, `tenant_soap_get`,
`tenant_rest_get`, `tenant_run_report`, all read-only) plus a threshold rule. The same pack runs in two places:

- `runner.py`: Python, used by tests against recorded fixtures (`fixtures/`) and by offline runs.
- `runner.mjs`: JavaScript, used server-side by the private signed-in Tenant health page (`api/health.js`).
  It must give the same result as `runner.py` on every fixture (conformance test).

The ten native audit checks (HC-C-025 to HC-C-030, HC-D-013, HC-D-037, HC-I-019, HC-I-020) can also be scored from
exported delivered audits with the NativeAudit rule (`assessment/controls/native_audit.py`, Python only); its
`health_results()` gives the `{check id: {status, detail?}}` shape the score takes. See `assessment/controls/README.md`.

Nothing in this folder is published as a static file: only the private `/health` function bundles the code, the
generated modules below and nothing else (`pipeline/publish.json`). Fixtures are synthetic, never tenant data.

## Offline: the scored snapshot of a capture store (`capture.py score`, `snapshot.py`)

`python3 health/capture.py score <store> [--as-of D] [--no-network] [--run-id R]` scores a private capture store
(`capture/README.md`) with no tenant connection and writes `<store>/snapshots/<run id>.json` and `.md`.

- **Pack checks** run from the store. A recorded call answers first. A query that is a plain
  `SELECT fields FROM source [WHERE ...]` and has no recording is answered from a bulk read of the same source and
  data source filter whose parts hold every field selected or tested; parts are put together by `workdayID`. The
  text after FROM must be the bulk read's own (white space outside quotes aside), or the bulk read had no WHERE and
  the query's WHERE is small enough to evaluate on its rows: tests joined by AND only or by OR only, each
  `field is empty`, `field is not empty` or `field = != < <= > >= literal` (true, false, a number, a quoted string;
  ordering only for numbers and ISO dates; text equality only on text values, never on an instance). `limit` and
  `cursor` page the answer as the live tool does. Of several bulk reads that fit, the newest `captured_at` answers.
- A bulk part that differs from its manifest hash, is incomplete or does not line up, and a WHERE test whose reading
  is not certain on the values, make the check an `error` (`BulkUnusable`). A query nothing in the store answers
  makes the check `skipped` with the reason "not in the store" (`capture.py replay` keeps it an `error`,
  `NotRecorded`). Write a new pack check as a failing count and a population count with a small WHERE when it
  should replay from bulk data (`packs/people_data.md`).
- **Delivered audits** exported to `<store>/native_audits` run through the NativeAudit importer. When a check has
  both, the audit wins over the pack's stand-in query and the other result is kept as `alternate`.
- **Everything else** is `skipped` with the reason from the store's `capture_list.json`.
- **Score**: `score` is SCORE.md over all 87 checks (not run lowers coverage, an untested severity-5 check caps,
  under 60% coverage is "Not scored"). `score_runnable` is the `/health` page's scope: the checks a pack or an
  exported audit could run, with `catalogue_reach`.
- **Format**: `snapshot` has the page's snapshot keys (`run_id, extracted_at, as_of, scoring_version,
  catalogue_version, parameter_set, packs, results`) plus `mode: "offline"`, so it is a valid history entry, and the
  file has the keys of the page's "Download snapshot JSON" (`snapshot, score, moved, trend`). Each result adds
  `sources` (store file names). Results hold statuses, counts, rates, hashed ids and file names, never a row.
- A snapshot is tenant data. `snapshot.write` refuses a folder inside this repository and any folder with a `.git`
  above it; `snapshots/` and `native_audit_salt` are in `.gitignore`.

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
3. `POST /health/score` with `{run, results: {id: {status, detail?}}, history, parameters?}` returns
   `{meta, score, moved, trend, checks}`. Statuses only (plus a result's error class name as `detail`, the reason a check was
   not tested), so the body stays small; no Workday call. `meta` is the snapshot header (`run_id, extracted_at, as_of,
   scoring_version, catalogue_version, parameter_set, packs`); the browser adds the results it collected to make the
   snapshot and keeps it (localStorage, last 12).
   - `parameters` is the run's parameter set: `{materiality: {overall, per_company: {company: amount}}, currency,
     set_by, set_at}`. It comes back cleaned as `meta.parameter_set` (`null` when none was sent), so it is stored with
     the run; a malformed one is a 400 `bad_parameters`. History entries may carry their own `parameter_set`.
   - `score` (see `backlog/health/SCORE.md`) carries `catalogue_version` and `scoring_version`, `not_tested` (each
     check that was skipped, errored or has no result, with its reason), `not_tested_cap_by` (the severity-5 ones,
     which cap the score at 669), `frameworks` (per framework: checks, tested, passed, amber, failed, not_tested),
     `not_run.line` (the people and payroll checks that did not run) and the fixed `disclaimer`. A run under 60%
     coverage has `band: "Not scored"` and `score`, `uncapped` and the pillar scores are `null`.
   - `score.catalogue_reach` is `{runnable, total, top_severity_not_runnable}`: the score covers the checks a pack can
     run, and the severity-5 checks no pack runs yet are named there because they are outside the score and its caps.
   - `moved` is `null` without history. When the previous run's parameter set differs (materiality or currency; who
     set it and when do not count) it is `{refused: "parameter_set", delta: null, moves: [], notes: [why]}`: the two
     runs are not compared until the earlier one is restated.
   - `trend` is one point per history snapshot
     plus this run, each scored under today's catalogue and scoring version (`restated: true` when the snapshot was
     taken under another version, which history entries may name in `catalogue_version` / `scoring_version`). `checks`
     maps every catalogue id to `{title, pillar, severity, fix_hint}`; for runnable checks it adds the catalogue's
     insight text when present (`domain, why_it_matters, business_risk, affected, next_step, source, impact_area`) and
     `rule: {metric, green_max, amber_max}` from the pack. Query text never leaves the server.

## The page (`page.mjs`)

Server-side the page is a constant string with the CSP nonce spliced in. It is on the shared design system
(`design/`, AI-030): `design/dist/design.mjs` gives the CSS and `ui.js` (theme toggle, tooltips), inlined in the one
nonce style and the one nonce script, and the page's own rules use its tokens only. The design system's builders
return HTML strings, and this page's data arrives in the browser, so `scoreGauge()` and `statTile()` run once at
module load as skeletons the script fills in, and the script builds findings with the markup of `insight()` and
`checkRow()` (`ds-insight`, `ds-check`), with `textContent` only and no `style=""` attributes (the CSP has no
`unsafe-inline`). A test compares that markup with the builders' output.

- **Insights first**: a one-sentence headline, Top risks (`reason_codes` as insight cards: status, severity, points
  lost, what we found, why it matters, what to do), Fix first (the three fixes worth the most points: a check's lost
  points come back and, for a severity-5 red, the cap may move; an estimate, hence "about"), and caps and coverage in
  plain words.
- **Visuals**: the 300 to 850 gauge with the five bands, cap mark and uncapped score; stat tiles for coverage,
  uncapped score, cap and points lost; a tile per pillar (sub-score on the band scale, status mix, coverage); the
  trend (band shading, restated and not-scored markers, hover values, table view); what moved as a diverging bar per
  check.
- **All checks**: grouped by pillar and severity (or status), filter by status, pillar and text, sort; each line
  shows why the check matters and opens to the full insight, the result against the pack's thresholds, business risk,
  who is affected, fix hint, source and impact area. A check without `why_it_matters` shows general guidance from its
  pillar and severity, labelled as such, so no result is ever shown without a reason to care.
- **Not scored**: under 60% coverage the gauge shows the coverage and "not scored", with no number and no pointer;
  the trend marks such a run on the baseline.
- **Caps** name what is behind them: red severity-5 checks and, separately, severity-5 checks that were not tested.
- **What was not tested**: every check of the run with no result and its reason, the people and payroll line
  (`not_run.line`), and "Critical checks we can't run yet" (severity-5 checks no pack runs, which the score does not
  cover). **By framework**: the per-framework table. The fixed disclaimer sits under the gauge and in the footer.
- History goes back to the server with each snapshot's versions and `parameter_set`; when the last run used another
  parameter set, "What moved" says the runs are not compared.
- Status is never colour alone (glyph and word on every pill); light and dark follow the system or the Theme button.
- `riskCard`, `fixCard`, `renderGauge`, `renderRow` and friends are small separate functions so a shared design
  system can replace them one at a time.

Workday answers 401 both for an expired sign-in and for a resource outside the API client's scopes. Each batch reports
`answered` and `unauthorized_calls`; when a whole run had 401s and nothing answered, the page treats the sign-in as
expired and posts `/health/signout`.

Guards on every POST: `Origin` must be this site (or `Sec-Fetch-Site: same-origin` without one), signed-in session,
`Content-Type: application/json` exactly, body at most 200 KB and a JSON object, run token valid for this session
(409 `run_expired` otherwise), check ids distinct and from the plan, results and history `{check id: {status}}` with
known statuses, and a well-formed parameter set where one is given. Per session and 10 minutes (`RUN_LIMIT`, in memory per instance): 4 runs started, 40 requests to
`run` and `score`, and 4 x the runnable checks run; plus the per-IP limit of the map server.

Packs, the catalogue and the scoring config are imported, never read from disk: `pipeline/health_modules.py` (run by
`pipeline/run.sh`) writes `packs/index.mjs` from `packs/*.json` (not `example.json`), `catalogue.mjs` from
`catalogue.json` and `scoring.mjs` from `scoring.json`; edit the JSON and rerun it (`tests/test_health_modules.py`
fails on a stale module). Configuration comes in as
`handleHealth(req, env)`: `api/health.js` passes Node's environment, a Worker passes its `env`.

## Scoring (`score.mjs`, `scoring.json`)

`score.mjs` is the JavaScript twin of `backlog/health/score.py`; design in `backlog/health/SCORE.md`.

- `scoring.json` is the one versioned config: pillar weights, severity weights, status credit (the amber credit),
  repeat-finding weight, minimum coverage, caps, bands, framework families and the people/payroll domains. Change a
  number there, bump `scoring_version` (and the `scoring_version` in `backlog/health/checks.json`), run
  `pipeline/run.sh`, and both implementations score with it; no code changes. It holds no tenant data.
- `catalogue.json` keeps each check's `frameworks` and `domain` for the framework table and the not-run line.
- Run records: `runRecord(catalogue, snapshot, parameterSet)` gives the row to store (versions, parameter set,
  results, score, `restated: false`); `restate(record, catalogue, parameterSet?, history?, config?, restatedAt?)`
  returns a new row with `restated: true` and `restates` (what the original was scored under) and never changes the
  original; `explainRuns(catalogue, prev, cur)` throws `NotComparable` when the two rows differ in parameter set,
  catalogue version or scoring version. They are pure functions over JSON: where the rows are kept is TH-011.
- Lockstep: `tests/fixtures/health/score_cases.json` holds synthetic cases with their expected outputs. Python
  (`tests/test_health_score.py`, full `checks.json`) and JS (`mcp/test/score.test.js`, trimmed `catalogue.json`) must
  both give them exactly; `tests/test_health_conformance.py` adds generated cases. After an intended change,
  `UPDATE_HEALTH_FIXTURES=1 python -m pytest tests/test_health_score.py` rewrites the expectations: review the diff.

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
- A `fail_when` check (with or without a join) must read its whole population: when the tool's `total` is more than
  the rows fetched (`max_rows`, or a page that stopped early) the check is an `error` (`PopulationTruncated`),
  because a count over part of the rows is only a lower bound. Raise `max_rows`, or use a `failing` count query.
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
