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
  `max_rows`, default 2000, and filtered), not both. `population` is optional for `metric: "count"`.
- `fail_when` ops: `eq`, `ne`, `in`, `not_in`, `empty`, `not_empty`, `gt`, `lt`, `older_than_days`
  (field is an ISO date, value is days before the run's `as_of`). Combine with `{"all": [...]}` or `{"any": [...]}`.
- A tool error gives status `error`; a check whose tool is unavailable gives `skipped`. Neither is a red.
- Dates in query args: write `{{as_of}}` or `{{as_of-30d}}`; the runner fills in ISO dates relative to the run date.
- Field names are what the live tool returns inside `untrusted_record`.
