# PSA blueprint (blueprint/psa)

The PSA module's schema on the shared core (blueprint/core). Owned by the PSA app module.

| File | What it is |
|---|---|
| `migrations/0001_core_slice.sql` | PSA-001 core slice: worker_profile, customer, roles, rate cards, contracts and lines, projects, phases, tasks, resource assignments, timesheets, time entries |
| `migrations/0002_full_blueprint.sql` | The rest: skills, pools, opportunities, planning, resource requests, expenses, actuals, billing, revenue, notes, embeddings, views, grants to `core_app` |
| `migrate.sh` | Applies the migrations once each (after `blueprint/core/migrate.sh`) |
| `schema.sql` | Generated from the migrations by `build_schema.py`, for blueprint/check and the Blueprint tab. Do not edit |
| `seed.sh`, `seed/` | Rerunnable demo consulting practice: 60 consultants, 5 customers, 20 projects, 8 weeks of time, 54 open timesheet approvals in the core inbox. `seed/expected_counts.csv` holds the counts |
| `queries/consultant_rates.sql` | Consultant to assignment to project to contract line to rate card line: bill rate, cost rate and margin |
| `ownership.csv`, `ownership.md`, `fk_targets.csv` | Which PSA tables PSA owns, which moved to the core, and where every foreign key points (PSA-017) |
| `security/sensitivity/register.csv` (psa rows) | The SEC-004 class of every PSA column; PSA keeps its rows current when its columns change |
| `crosswalk.csv` | Each PSA table and the Workday table(s) it replaces; every id is in kb/snapshot/psa/data_model/tables.csv (`gap` rows have none) |
| `check_ownership.py`, `load_check.md` | The check behind all of the above, and its committed output |

```
blueprint/core/migrate.sh -d mydb && blueprint/psa/migrate.sh -d mydb && blueprint/psa/seed.sh -d mydb
psql -d mydb -c 'set search_path = psa, public' -v worker_number=PSA-0001 -f blueprint/psa/queries/consultant_rates.sql
PGHOST=... python3 blueprint/psa/check_ownership.py --load
```

What the demo shows: every consultant's hours roll up to a project on a T&M contract line priced from the
customer's rate card, so bill rate, cost rate and margin per hour come from one join. Week-8 timesheets wait in the
core `bp_task` inbox for the project manager role, which is how PSA approvals work now that `approval_task` is gone.
