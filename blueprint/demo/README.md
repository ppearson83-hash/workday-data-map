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

Steps 1 to 4 can be read in the built database now. Step 5 needs a signed-in invoice drafter, and the next slice
makes it scriptable.

| Step | What | Where |
|---|---|---|
| 1. Open requisition | An open position in a Client Services team | `select public_id, status from position where status = 'open'` |
| 2. Hire | The hire process fills a position: the `hire` business process (HR-002) writes the employment, assignment and `worker.hired` event | `bp_definition` where `bp_type = 'hire'`; every seeded person has a `worker.hired` event |
| 3. Staff a project | A consultant is assigned to a live project with a contract | `psa.resource_assignment`, `psa.project`, `psa.customer_contract` |
| 4. Log and approve time | Weekly timesheets, approved by the project manager; week 8 is still in the manager's inbox | `psa.timesheet`, `psa.time_entry`, `bp_task` |
| 5. Draft the first invoice | `psa.draft_invoice(project)` gathers the unbilled time into a draft with lines and tax; approval sends `customer_invoice.approved` to Finance (FIN-007) through the outbox | `psa.billable_transaction` where `status = 'unbilled'`; PSA-005 (`blueprint/psa/migrations/0013_draft_invoices.sql`) |

## Not yet

- A script that runs steps 2 to 5 as signed-in people, ending at an invoice draft with no hand edits (final slice).
- The Finance ledger: the core and Finance seeds both name a company `DEMO-US`, so the Finance seed is not loaded
  here yet.
- ASM-001's synthetic tenant (`assessment/synthetic.py`) still uses its own `W0001` worker ids. Giving it the
  demo's worker numbers is a later slice.
