# Runnable tenant health checks

`backlog/health/checks.json` says **what** to check. This folder makes checks **run**: each pack in `packs/`
turns catalogue checks into calls on the live tenant MCP tools (`tenant_wql_query`, `tenant_soap_get`,
`tenant_rest_get`, `tenant_run_report`, all read-only) plus a threshold rule. The same pack runs in two places:

- `runner.py`: Python, used by tests against recorded fixtures (`fixtures/`) and by offline runs.
- `runner.mjs`: JavaScript, used server-side by the private signed-in Tenant health page (`api/health.js`).
  It must give the same result as `runner.py` on every fixture (conformance test).

Nothing in this folder is published: it is not in `pipeline/publish.json`. Fixtures are synthetic, never tenant data.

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
