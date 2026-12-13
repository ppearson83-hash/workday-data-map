# Load contracts, projects, time and billing from Workday and reconcile them (PSA-016, PSA-024)

One company's customers, contracts, contract lines, projects, rate cards, tasks, approved time, invoices and billable
transactions go from Workday into PSA, and a reconciliation shows per project that nothing was lost. It reruns weekly as a shadow of Workday until cutover.

```
recorded Workday responses ──(extract.py: engine, source map)──> staging run ──(load.py)──> PSA ──(reconcile.py)──> report
Get_Customers, Get_Customer_Contracts,      manifest.json, payloads.json,
Get_Projects, Get_Contract_Rate_Sheets,     core/party, psa/*.parquet
Get_Project_Plans, Get_Customer_Invoices,
PSA_Project_Time, PSA_Billable_Transactions,
PSA_Invoice_Proposals (RaaS)
```

## Run it

```bash
# 1. extract: recorded responses -> staging run (the fixture's, or a recording kept under /mnt/project-files/)
python3 blueprint/psa/load/extract.py --payloads blueprint/psa/load/fixture/payloads --out /tmp/psa-load/run \
    --run-id psa-load-demo --as-of 2026-11-30
# 2. load: a dry run first (everything runs and is counted, then rolled back), then --apply
python3 blueprint/psa/load/load.py --run /tmp/psa-load/run --out /tmp/psa-load/out --run-by "<your name>" -d <db>
python3 blueprint/psa/load/load.py --run /tmp/psa-load/run --out /tmp/psa-load/out --run-by "<your name>" --apply -d <db>
# 3. reconcile against Workday's totals for the same as-of date
python3 blueprint/psa/load/reconcile.py --controls blueprint/psa/load/fixture/controls.csv --out /tmp/psa-load/out \
    [--explained explained.csv] -d <db>
```

The database needs the core with its Workday ids for the company and workers (the HR load, HR-008, leaves them in
`external_ref`) and the PSA migrations. For the fixture: `blueprint/core/migrate.sh`, `blueprint/core/seed.sh`,
`blueprint/psa/migrate.sh`, then `psql -f blueprint/psa/load/fixture/workday_ids.sql`.

## Recording from a tenant (PSA-025)

`record.py` turns reads already made into the payload files above. It opens no connection and holds no credential:

| Source | How it is read | Where it lands |
|---|---|---|
| The six SOAP `Get_` operations | As the signed-in person, with the Tenant Atlas live tool `tenant_soap_get`, every page saved with `python3 health/capture.py put <store> tenant_soap_get <args> <response> --purpose psa-025` (put refuses any tool that is not a read and any SOAP operation that is not a `Get_`) | `<store>/calls/` |
| The three PSA reports (RaaS) | A capture request (`capture/bulk.py`, token and GET only), through the read broker when it names a read-only service-account connection (CONN-002), or `tenant_run_report` as the signed-in person | `<store>/bulk/<run>/` (`capture/fetch_artifact.sh`) or `<store>/calls/` |

```bash
python3 blueprint/psa/load/record.py plan --company <Company_Reference_ID> --from 2026-11-01 --to 2026-11-30
python3 blueprint/psa/load/record.py assemble <store> --out <store>/psa_payloads/<date> --run-by "<role>" [--bulk-run <run>]
python3 blueprint/psa/load/extract.py --payloads <store>/psa_payloads/<date> --out <store>/psa_runs/<date> --run-id ... --as-of ...
```

`plan` prints the live calls and the capture request. `assemble` runs with the network switched off and refuses,
writing nothing, when:

- a query's pages do not form one chain from the page asked without a cursor through each `next_cursor` to the
  last (a missing page, a loop, or a page from another recording that no cursor leads to);
- a page was saved again with different rows (`put` marks it `recaptured_differs`): record the query again into an
  empty store;
- the pages of one source, or the SOAP pages and the reports together, were captured more than `--window-hours`
  apart (default 6; a page saved again counts at its latest save);
- a row was cut to fit a live page, or the rows do not add up to Workday's total;
- the three reports do not come from one bulk run holding all three complete, or ask for different companies or
  end dates. A newer bulk run that holds a PSA report not complete stops the run rather than being skipped: name
  the run to use with `--bulk-run`;
- a bulk part differs from its manifest.

Rows are put in one order whatever Workday's order or paging (identical rows are kept), so the same reads always
give byte-identical payloads and the same staging run (`../tests/test_psa_record.py` replays recorded reads made from
the fixture and gets the fixture's run). The store and `--out` must be under the private store (`/mnt/project-files`;
`PSA_RECORD_ROOT` adds a root for tests, never a filesystem root or a home folder), never inside a repository (SEC-003), and a link left at a payload's path is
not written through. `--run-by` is one of the roles `psa lead`, `project owner`, `migration operator`, `finance controller` or `test`,
never a personal name. A malformed store (a missing part file, a broken call record) is refused like any other
problem. Each run, refused
ones too, appends one line to `<store>/psa_recordings.jsonl`: when, who (a role), ok or refused with the reason, the
recorded calls or bulk run behind each file, the capture window, and each file's row count and sha256; no row
values. The live reads themselves are logged where they are made (the Worker's tenant call log, the broker's
per-use log).

Limit: each SOAP page is its own request with no `As_Of_Entry_Moment` (the live tool builds the response filter), so
a change in the tenant while the pages are read can move a row from one page to another. A row added or removed is
caught by the total check, a row that moves is not: record when the tenant is quiet and keep the window short. The
window is in the log.

Check against the first live recording: the `Get_Customer_Contracts` request criteria element names, the default
response groups (contract lines, invoice lines, plan tasks), the prompt names of the three reports, and the reference
shapes (`record.py` turns the live tool's `{type: value}` IDs and RaaS `{"id", "descriptor"}` references into the
payload shape and drops descriptors).

## The extract

`extract.py` reads each column's Workday field from the PSA-015 source map (`../source_map/source_map.csv`: a web
service response path, or a custom report field) and writes each table with the integration engine's
`write_staging` (`engine/ie/target_table.py`), the writer every migration extract uses, so the run meets the staging
contract and `staging/validate.py` checks it. Its own rules, in one place in the file:

| Rule | Why |
|---|---|
| A row's id is its Workday id (WID, printed as a uuid); a contract line, which has no reference of its own in `Get_Customer_Contracts`, gets a uuid5 of the contract WID and line number. | Stable ids across weekly runs. |
| References hold the referenced WID. | The loader maps them through `external_ref`; a WID is never trusted as an id. |
| Each row keeps `attributes.workday_id` and `attributes.workday_record` (file, row element and Workday id, never a position, so a reordered or re-paged pull changes nothing), and `payloads.json` lists each payload's sha256. | Every loaded row traces back to the staged payload. |
| Text from a reference is its first non-WID ID, decoded by `values.csv`. | Workday IDs (`Net_30`, `Time_and_Materials`) are not PSA codes. |
| Customers become core `party` rows with the customer role (Finance owns party). | PSA-021 keys customers on party. |
| Contracts are requested with `Contract_Status = Approved` and load approved. | The response carries no status. |
| Only time Workday has approved loads (as `source = 'import'`); the rest is counted in `extract_summary.json` and loads the week after Workday approves it. | PSA must not run a second approval of Workday's time. |
| A NOT NULL column with nothing from Workday takes the default the source map names. | |

Four source map rows were set by hand for this (`../source_map/overrides.csv`): `project.code` from
`Workday_Project_ID`, `contract_line.line_type` and `.project_id` from the line's type and billable project, and
`customer_account.party_id` from the customer's own reference.

## The loader

| Step | What happens |
|---|---|
| Check | `staging/validate.py` (manifest, rows, sha256, columns). A run whose source is not `synthetic:` loads only as a PSA loader login (below); the owner may load synthetic runs. |
| Batch | One transaction under an advisory lock, in a `load_batch` naming who ran it. The whole run goes to the database as one JSON argument of `psa_load_apply` (PSA migration 0023), which holds the tables, columns and references a load may write as a constant. Every insert, update and new Workday id is listed in `load_batch_row`. |
| Match | On the Workday id in `external_ref` (objects `customer`, `customer_contract`, `customer_contract_line`, `project`, `rate_sheet`, `rate_sheet_line`, `project_task`, `time_block`, `customer_invoice`, `customer_invoice_line`, `billing_line`, `invoice_application`); a billing line for time is matched to PSA's own billable row (below). A second run updates in place and never duplicates; a new row gets its `external_ref` row. |
| References | Through `external_ref`: this run's rows, or `company`, `worker` (a person; a time block's worker books to that person's primary employment), `employment`, `project_task`, `project_role` already in the target. Not found rejects the row, and rows that need it fall out in load order: party, customer account, contract, project, contract line, time. A contract or project needs its customer's PSA account, so a rejected account rejects them. A Workday id whose target row was removed is rejected, never reported unchanged. |
| Write | Only the columns the source map fills (plus the rule columns above); keys the application added to `attributes` are kept. Approved time is billed by the usual trigger (on hold until rates load). A row the database refuses is rejected with its SQLSTATE and message, values masked. Approved time that Workday later changes is refused this way: a correction is a new entry. |
| Output | `rejects.csv` (table, staging key, Workday id, reason) and `load_report.json` (counts per table: inserted, updated, unchanged, rejected). Nothing is dropped silently. |

## Billing, rate cards and invoices (PSA-024, PSA migration 0024)

| Rule | Why |
|---|---|
| Rate sheets and their lines load before contract lines and time; a time and materials line names its rate sheet. | Approved time is priced as PSA bills it (the usual trigger), and a priced billable row never changes, so the rate must be there first. |
| A billing line for time (its `Time_Block`) is **matched** to the billable row PSA made for that time block and gets the billing line's Workday id; it is never inserted again. | One billable row per cost row (`ux_btxn_ptxn`); PSA is the billing record after cutover. |
| A matched row's quantity and amount must agree with Workday's; a difference is rejected (`Workday and PSA differ on quantity, amount`), never forced. | The priced row never changes; a difference is a rate to check, not a value to overwrite. |
| The one status step a load takes on a billable row is `unbilled` to `invoiced`, on an invoice line loaded with its invoice in the same run (or one of a draft), with a new invoice application in the same run naming that row on that line for its amount, and no open PSA reservation (a draft) on the row. If that application then fails to load, the whole load fails rather than leave a row invoiced without it. Rows on hold, written off or not to be billed stay as they are; Workday's holds and write-offs are rejected for a person to repeat in PSA. | Holds, releases, write-offs and do-not-bill are a person's decision with a reason (`billable_action`); an invoiced row always traces to its line. |
| A billing line with no time block (a fixed fee or milestone) is inserted as Workday has it. | Nothing in PSA made it. |
| Invoices load as Workday has them, with their totals (the lines' sum when the response has none). Lines and applications (invoice line to billing line) load only with their own invoice in the same run, are written once, and an application must be for a row this run names, for its amount, with no open reservation on it. A later run changes only an invoice's status, by the steps `invoice_guard` allows. | Approved invoices never change in PSA. Invoices from Workday do not post to the ledger from here: the ledger history moves with the Finance migration. |
| Contract line references on invoice and billing lines are left empty unless they resolve: Workday names a contract line by its own WID, which `Get_Customer_Contracts` does not return (PSA keys lines by contract and line number). | Confirm against a live response before go-live. |

Hand-set source map rows for this slice are in `../source_map/overrides.csv` (PSA-024); the rate sheet and task field
names are named for the fixture and marked to confirm against a live response. **The Workday rate card is not public**:
a tenant's rate sheets, its staging run, rejects and reports stay under `/mnt/project-files/` (SEC-003). The
fixture's rates are made up.

## The loader login (PSA-023)

`psa_loader` (PSA migration 0023) holds no table rights: only `USAGE` on the `psa` schema and `EXECUTE` on
`psa_load_apply(run)`. It is `SECURITY DEFINER`, needs an open load batch of the session, and uses no temporary
table or view, so a caller cannot plant one for the owner to run.
- The tables, keys, columns, Workday objects and reference columns a load may write are the constant `psa_load_config()`.
  A test keeps it equal to `load.py` and the source map.
- A load inserts new rows and changes only rows that carry a Workday id. Every reference resolves through
  `external_ref`, and an insert never takes an id already in use, so rows the application created are out of reach.
- Imported time is always `source = 'import'`. The time approval guard lets approved time in only from the owner or
  from inside `psa_load_apply`, which marks its transaction in the owner-only `psa.load_apply_marker` (a setting
  would not do: any session can set one).
- `load.py` refuses a tenant run unless the login is a `psa_loader` login and nothing above it: not a superuser,
  BYPASSRLS, the owner or an application login.

To set one up, as the owner:
`create role <login> login password '...'; grant core_loader, psa_loader to <login>;`
The tests that prove it are in `blueprint/psa/tests/test_psa_loader_access.py`.

## The reconciliation

`controls.csv` is Workday's side, from a Workday report for the same as-of date (no header): `metric,key,value`,
keyed by the project's WID, with `open_contract_value`, `unbilled_hours`, `unbilled_amount` and
`open_invoice_amount`. The PSA side is read for every project with a Workday id. Every metric and project goes to
`reconciliation.csv` with source, target and difference, and every non-zero difference is printed.
`explained.csv` (`metric,key,reason`, one line per key, no wildcards) records the ones someone has investigated; the
run exits 1 while any is unexplained. The report holds totals, WIDs and project codes, never names.

On the fixture it finds two differences, on purpose: the 5 hours of a worker who is in no target (rejected), and
their 750 unbilled. Everything else, priced time, the invoiced time and the invoiced fixed fee, agrees.

## The fixture

`fixture/payloads/` are made-up recorded responses (2 customers, 2 contracts, 3 lines, 2 projects, 7 time blocks:
5 approved, 1 submitted, 1 for a worker in no target; 1 rate sheet with 3 worker rates, 2 tasks, 1 approved invoice
with 2 lines, 7 billing lines: 5 for time, 1 for the worker in no target, 1 fixed fee; 2 invoice applications). `fixture/workday_ids.sql` gives the core seed's company and
three workers the WIDs the payloads use. `fixture/controls.csv` is Workday's side for them. The tests are
`blueprint/psa/tests/test_psa_load.py`.

## Rules

- A staging run, rejects file or report built from tenant data stays under `/mnt/project-files/`, never in this
  repository (SEC-003). Reading from Workday is the engine's job, as the signed-in person (SEC-001); the loader never
  talks to Workday.

## Not in this slice

- Project roles, phases, budgets, expenses and payments (an invoice's payment status loads once and follows Finance's
  cash application after that).
- Repricing time that an earlier run loaded on hold before its rate sheet existed (PSA-016 runs): a priced row never
  changes, so those billing lines are rejected as priced differently until PSA can reprice held time.
- The RaaS report definitions in the tenant (`../source_map/raas_reports.csv` has the proposals): a person builds
  them, as the Tenant Build report packs were (TB-009), before the first live recording.
