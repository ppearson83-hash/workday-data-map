# PSA table ownership (PSA-017, updated by PSA-001)

Which of the PSA blueprint's tables PSA keeps, which moved into the shared core, and which PSA gives up.
The machine-readable lists are `ownership.csv` (one row per table) and `fk_targets.csv` (one row per foreign key);
`check_ownership.py` keeps them in step with `schema.sql` and `load_check.md` is its checked-in proof.

## Where PSA lives

`schema.sql` creates everything in a `psa` schema and finds the shared core (blueprint/core) through the search_path,
so the core, HR, Finance and PSA load into one empty Postgres with no name clash and no PSA table outside `psa`.
Apps set `search_path = psa, <core schema>` or write `psa.project`.

## The decisions

| PSA table | Status | Replaced by | Removed by |
|---|---|---|---|
| company | shared-core (Finance owns) | core `company` | done (HR-001) |
| org_unit | shared-core (HR owns) | core `org_unit`, `org_type` team, practice or business_unit | done (HR-001) |
| event_log | shared-core | core `event_log` | done (HR-001) |
| worker | dropped | core `person` + `employment` (+ `assignment`, `org_assignment`), PSA-only facts in `psa.worker_profile` | done (PSA-001) |
| customer | dropped | Finance `party` with role customer, PSA-only facts in `psa.customer_account` | done (PSA-021) |
| approval_task | dropped | core `bp_task` (+ `bp_instance` for the subject) | done (PSA-001) |
| note, ai_embedding | psa-owned | | |
| worker_profile | psa-owned (PSA-001) | | |
| the other 33 | psa-owned | | |

PSA has no outbox of its own: it writes to the core `outbox`.

Since PSA-001, work rows (time entries, assignments, expenses) carry `employment_id` and people acting on a record
(approver, owner, manager, salesperson, author) carry `*_person_id`. Customer keys (`customer_id`,
`bill_to_customer_id`) point at core `party` since PSA-021, so no table is transitional any more
(`fk_targets.csv` names the target of every key).

What the shared tables lack, as input to PSA-001 and FIN-005 (full text in `ownership.csv`):

- **worker**: done. weekly_capacity_hours, cost_rate, cost_currency, location, bio and attributes moved to
  `psa.worker_profile` keyed by `employment_id`, so the core stays HR's. Worker type `placeholder` was not carried:
  an unnamed demand is a `resource_request` with `to_be_hired`.
- **customer**: done. category, billing_email, billing_address, notes and attributes are not on `party`, so they
  moved to `psa.customer_account` keyed by `party_id` (PSA-021).
- **approval_task**: `delegated` has no core status (the core reassigns `assignee_person_id` instead). Most PSA
  business processes in the tenant are initiation-only, so most PSA work creates a `bp_instance` with no `bp_task`;
  the approvals that exist go to roles such as Project Billing Specialist through `assignee_role`.
- **company**, **org_unit**: only `updated_at`.

## Re-run

```
python3 blueprint/psa/check_ownership.py                 # ownership.csv vs CREATE TABLEs
PGHOST=... python3 blueprint/psa/check_ownership.py --load   # load core, hr, finance, psa; migrate and seed; rewrite load_check.md
```
