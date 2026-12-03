# Demo company (AI-014)

A fictional 500-person organisation that anyone can build in under a minute and use to judge the product, run evals
and try the inbox. Nothing comes from a tenant.

```
createdb demo
blueprint/demo/build.sh -d demo          # core and PSA migrations, both seeds, then seed.sql; prints counts and a checksum
python3 blueprint/demo/scan.py -d demo   # real-looking personal data or tenant identifiers: expects "no findings"
```

## What is in it

| Part | From | What |
|---|---|---|
| Core organisation | `blueprint/core/seed/seed.sql` | 3 companies, a supervisory tree 4 levels deep, people 1 to 234 including the HR-023 awkward cases |
| Client Services division | `blueprint/demo/seed.sql` | people 235 to 440 in a division, 3 departments and 12 teams, with pay; 6 open requisitions |
| Consulting practice | `blueprint/psa/seed/seed.sql` | 60 consultants, 5 customers with contracts and rate cards, 20 live projects, 8 weeks of time, all of it still unbilled |

`blueprint/demo/expected_counts.csv` holds the numbers the build must hit (500 people, 4 levels, 10 open
requisitions, 20 live projects with a contract and unbilled time). `checksum.sql` hashes the content of every
table. It leaves out the columns a database fills in for itself (random uuids, write times, sequence numbers), so
two builds from empty print the same checksum.

Names come from the seeds' own generators: `Demo Person <n>` with `person<n>@demo.invalid` for the core and the
division, and the given and family lists in the PSA seed for the consultants. `scan.py` runs the SEC-022 detector
(`security/pii/detect.py`) on every table with those lists as the fictional allow list, and fails on Workday host
or tenant names.

Ids: every row's id is `md5(label:number)`, with the labels the core and PSA seeds already use. Their people and
projects keep the same ids here, and the demo's own people continue the core numbering (person 235 onwards; their
employment and position numbers are the person number plus 1000).

## Walk-through: hire to first invoice

```
python3 blueprint/demo/walk.py -d demo          # on a fresh build; one line per step, exit 1 on the first failure
python3 blueprint/demo/walk.py -d demo --json   # the same, as JSON
```

`walk.py` runs the story below in about two seconds. Each person signs in (an auth id derived from their public id,
as an identity provider link would hold) and acts through the app role, `core_app` with token claims, so row
security, separation of duties and the no-agent rules all apply. The roles come from `seed.sql`: every supervisory
org's manager holds `manager` over their org and below, persons 7 and 8 are HR partners, person 9 approves customer
invoices and person 10 sets up billing; project managers are named on the project.

| Step | Who | What |
|---|---|---|
| 1. Dry run the hire | HR partner P-000007 | `hr_event('hire', ..., dry_run => true)` into open requisition POS-001441 (Client Services team 1) from 2026-11-02: shows the route and any warnings (run after 2 November 2026 it warns that the hire is back-dated), writes nothing |
| 2. Hire | HR partner, then the team lead P-000239 in their inbox | `hr_event(..., false, key)`, then `inbox_decide`: one `worker.hired` event, new person P-000441 (W01441), the position filled |
| 3. Staff and log the first week | Owner step | An Analyst assignment on PRJ-001 and 5 days of 7 hours, submitted through `timesheet_submission`, then the weekly `time_route` run. No signed-in command writes staffing or time yet (PSA-003's `log_time` is a later row), so this is loaded the way the PSA seed loads time and prints as an owner step |
| 4. Approve time | PRJ-001's project manager | `approve_time` on the project's waiting tasks: week 8 of the seed and the new hire's week |
| 5. Draft the invoice | The project manager | `draft_invoice` through 2026-11-08: the lines sum to `get_unbilled`, and the new hire's 5 days are on it |
| 6. Approve the invoice | Invoice approver P-000009 | `approve_invoice`: status approved, one `customer_invoice.approved` event in the outbox for Finance (FIN-007) |

The story's dates are fixed, so two runs on fresh builds give the same people, hours and amounts; the invoice date,
decision times and date-based warnings follow the day it runs. A second run on the same database stops at the start, because the requisition is filled; build a fresh database to
walk again. The tests (`tests/test_demo.py`) run the walk on a fresh build and check that the scan stays clean
after it.

## Not yet

- Signed-in staffing and time entry (PSA-003 `log_time`): step 3 becomes two signed-in steps when they ship.
- The Finance ledger: the core and Finance seeds both name a company `DEMO-US`, so the Finance seed is not loaded
  here yet, and the invoice event waits in the outbox.
- ASM-001's synthetic tenant (`assessment/synthetic.py`) still uses its own `W0001` worker ids. Giving it the
  demo's worker numbers is a later slice.
