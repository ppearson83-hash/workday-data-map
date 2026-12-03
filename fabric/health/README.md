# Tenant health and usage model, private workspace (FAB-006)

A second Fabric workspace, separate from the demo Workforce workspace, for one tenant's health score and Workday
usage. Health snapshots and the activity ledger are tenant data, so they never pass through this repository: the
repository holds the model's shape only, and the data is built and loaded from a private machine.

```
private health store (health/README.md)      <store>/snapshots/*.json, <store>/findings/<run>/areas.json
private activity store (activity/README.md)  <store>/daily/snapshots/*/  (or one capture.json)
   -> fabric/health/build.py data            Parquet + manifest in <private folder>/<load id>/
   -> Files/health/<load id>/                 uploaded to the private workspace's HealthLakehouse
   -> LoadHealth notebook                     checks each file's sha256 and row count, writes Delta tables
   -> TenantHealth semantic model             Direct Lake
```

## Files

| Path | What |
|---|---|
| `model.json` | The model's tables, columns, relationships and DAX measures. Schema only. |
| `build.py` | `data`: build a load from private stores. `workspace [--check]`: write `workspace/` from `model.json`. |
| `workspace/` | **Generated.** fabric-cicd items: `HealthLakehouse.Lakehouse`, `LoadHealth.Notebook`, `TenantHealth.SemanticModel`, `parameter.yml` (environment `private`). |

## Running it (private machine only)

```
python3 fabric/health/build.py data /mnt/project-files/tenant-captures/2026-12-01 \
    --activity /mnt/project-files/tenant-captures --out /mnt/project-files/fabric-health
python3 fabric/health/build.py workspace          # after changing model.json; commit workspace/
```

`data` writes `<out>/health-<newest extracted_at>/` (or `--load-id`) and never overwrites a load.

## What the model shows

- **Score by area**: `fact_area_score` holds each area's 300 to 850 sub-score, band and coverage per run
  (`health/areas.py`), and `dim_run` the whole tenant's score. `Tenant score` and `Area score` read the newest run in
  the filter. An area under 60% coverage is "Not scored" and has no number, never a zero.
- **Each failing check, why and what to do**: `fact_check_result` (status, metric, population, failing) joins
  `dim_check`, which carries the catalogue's `why_it_matters`, `business_risk` and `next_step`. `Red checks`,
  `Amber checks` and `Failing checks` count the newest run.
- **Usage**: `dim_agent` (Workday agents and which are switched on), `dim_api_client` (API clients people delegated
  to, with token counts) and `fact_activity_daily` (events per day by kind, source and channel, `agent` when an API
  client or Workday agent acted). Timelines are folded into counts: no account or person name is in any table.

## Security

- `data` refuses an output folder inside this repository or under any `.git`, and refuses to read a health store in
  GitHub Actions unless the store has a `SYNTHETIC` file, or an activity capture unless it says `synthetic: true`.
  The public repository's Actions therefore never read or upload a tenant's health or usage (SEC-003).
- The workspace is its own fabric-cicd folder with its own placeholder ids and environment name (`private`); the demo
  deploy (`.github/workflows/fabric.yml`) publishes only `fabric/workspace`. Deploying the private workspace (upload
  the load, run `LoadHealth` with `load_id`, refresh the model) belongs to the Fabric deploy work and runs from a
  private machine with the admin's own sign-in.
- No viewers and no roles: the model is for the workspace admin only. Health findings name weaknesses in a tenant's
  security, so share it only after a decision on who may see them.
- Tests (`fabric/tests/test_health_model.py`) run the whole data path on the synthetic pull
  (`health/synthetic_pull.py`) and the synthetic activity capture, and check that no account name reaches a table.
