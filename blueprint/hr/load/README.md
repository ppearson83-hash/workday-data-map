# Load current-state HR data from Workday and reconcile it (HR-008)

The first slice of the path off Workday: current-state workers, organisations, positions, job profiles and
reference data go from a Workday extract into the blueprint core, and a reconciliation shows that nothing was lost.

```
Workday ──(engine extracts, INT-019)──> staging run (INT-029) ──(load.py)──> core ──(reconcile.py)──> report
                                        manifest.json + core/*.parquet            rpt_headcount_on (HR-007)
```

The loader is the core's **target adapter**. It only reads a staging run, so any source that writes the staging
contract can feed it. Each table in a staging run is one extract defined per target table, in the form the
integration engine takes as an interface spec (`python3 -m ie target core <table>`; the worked examples are
`engine/examples/blueprint_person`, `blueprint_employment` and `blueprint_external_ref`). So migration extracts and
supplier interfaces share one mapping tool.

## Run it

```bash
# 1. a staging run: the synthetic one below, or a Workday extract kept under /mnt/project-files/ (never the repo)
blueprint/hr/load/fixture/build.sh /tmp/hr-load/run -d <empty scratch db>
# 2. load: a dry run first (everything runs and is counted, then rolled back), then --apply
#    as a login granted core_hr_loader (HR-028); the owner may load synthetic runs only
python3 blueprint/hr/load/load.py --run /tmp/hr-load/run --out /tmp/hr-load/out --run-by "<your name>" -U <loader login> -d <core db>
python3 blueprint/hr/load/load.py --run /tmp/hr-load/run --out /tmp/hr-load/out --apply --run-by "<your name>" -U <loader login> -d <core db>
# 3. reconcile against the Workday totals for the same as-of date
python3 blueprint/hr/load/reconcile.py --run /tmp/hr-load/run --controls /tmp/hr-load/run/controls.csv \
    --out /tmp/hr-load/out [--explained explained.csv] -d <core db>
```

## What the loader does

| Step | What happens |
|---|---|
| Check | `contract_version` 1, and each in-scope file's `rows` and `sha256` against the manifest. |
| Stage | Each in-scope table goes into a temporary `stg_<table>` as text, untouched. |
| Match | Every entity row is matched to the core by its **Workday id**: the run's `external_ref` (system `workday`) names it, and an id already in the target's `external_ref` maps to the same internal row. A second run updates, never duplicates. A row with no Workday id is rejected. |
| Reject | A reference to a person, employment, position, org unit, job profile, company or pay grade that is not in the extract (or was itself rejected) rejects the row, repeated until nothing more falls out. A worker loads whole: a bad assignment, org assignment or compensation version rejects its employment, and a person whose every employment is rejected goes too. A row the database refuses is rejected with the database's message (values masked); the whole run is then rolled back and run again with that row rejected up front, so its dependants fall out too (at most 10 tries). Every reject goes to `rejects.csv` with its table, staging key, Workday id and reason, and is counted. Nothing is dropped silently. |
| Load | Currency and pay grades by code. Company, org unit, job profile, position, person and employment are updated in place when something differs, else inserted. Self and forward references (org parent, manager position) are set in a second pass. The open versions of assignment, org assignment and compensation are compared per employment and replaced as a set when they differ: the old versions are closed in recorded time, never edited. |
| Events | Each employment that changes gets one `migration.snapshot` event, effective on the run's as-of date, from the built-in `load` service account, in the run's `load_batch`. The new versions point at it, and carry the batch where the table has the column. Bulk loads skip the business process engine: no approvals, no workflow quota. |
| Keys | `external_ref` gets a row for every loaded entity: `worker` (person), `employment`, `position`, `organization` (org unit), `job_profile`, `company`. |

Order: currency, pay grade, company, org unit, job profile, position, person, employment, assignment, org assignment,
compensation, external_ref. The loader connects as a login granted `core_hr_loader` (below), takes a lock so two
loads never run at once, and opens and closes a `load_batch` that records who ran it (`--run-by`, required,
and `--run-by-person` when the person is in the core) and from what. The run id and as-of date are checked before
they reach SQL and are passed as settings, never pasted into it.

## The loader login (HR-028)

`core_hr_loader` (migration 0047) holds no table rights. It reads and writes the core only through the `hr_load_*`
functions: `hr_load_refs`, `hr_load_taken`, `hr_load_codes` and `hr_load_open_versions` to see what is there, and
`hr_load_put`, `hr_load_replace` and `hr_load_ref` to write. Each one needs an open load batch the login owns. The
tables and columns they touch are a constant in the database; anything else is refused (no `auth_user_id`, no
contact, identity, special category or bank tables). A batch may insert rows, but may only change or read the
versions of a row that carries a Workday id or that the batch itself inserted, so rows the application created are out
of its reach, and so does every id it writes into a reference (a position, person, org unit). Reference codes
(currency, pay grade) it may add, and change only when a load added them. Its errors carry the SQLSTATE, message and
constraint only, never the failing row. The open versions it reads include compensation amounts, which the load needs to tell whether pay
changed.

Every row a load writes names its batch: `assignment`, `org_assignment`, `compensation` and `employment_status`
(including versions the employment trigger writes) carry `load_batch_id`; the `migration.snapshot` and
`person.detail.changed` events carry it in `event_log`; and every insert, in-place update, closed version and new
Workday id is listed in `load_batch_row`. `load.py` refuses a run whose manifest `source` is not `synthetic:` unless
the login is a `core_hr_loader` login (not the owner, not an application login). To set one up, as the owner:
`create role <login> login password '...'; grant core_loader, core_hr_loader to <login>;`.

## The reconciliation

`controls.csv` is what Workday says, from a Workday report for the same as-of date (no header):
`metric,key,value` with `headcount_by_supervisory_org` and `fte_by_supervisory_org` keyed by the supervisory org's
Workday id, and `base_pay_by_grade` keyed by `<grade> <currency>`. The core's side comes from `rpt_headcount_on` on
the as-of date. Every line shows source, target and the difference. `explained.csv` (`metric,key,reason`, one line
per key, no wildcard) records the differences someone has investigated. The run exits 1 while any difference is
unexplained. The report holds counts, totals and Workday ids, never names.

## The synthetic run

`fixture/build.sh` migrates an empty scratch database, loads the core seed (fictional people) as the stand-in
tenant, gives each row a made-up Workday id (`fixture/workday_ids.sql`), writes the core staging run with
`staging/writer.py`, adds two rows a real extract can carry and the core must refuse (`fixture/inject.py`: an
employment whose worker is not in the extract, a person with no Workday id), and writes `controls.csv` from the
source straight from its base tables, not through the `rpt` views the reconciliation reads (`fixture/controls.sql`). It is generated by the tests (`blueprint/core/tests/test_hr_load.py`), never
committed.

## History, the parallel run and the cutover gate (HR-015)

```bash
# the synthetic run with a past: 30 workers get earlier job, cost centre and base pay versions and time-off lines
blueprint/hr/load/fixture/build.sh /tmp/hr-load/run -d <empty scratch db> --history
# load history (dry run without --apply). Run it again after each new extract: that is the sync
python3 blueprint/hr/load/load.py --run /tmp/hr-load/run --out /tmp/hr-load/out --history --apply --run-by "<your name>" -U <loader login> -d <core db>
# reconcile the three domains and record the result for the gate
python3 blueprint/hr/load/reconcile.py --run /tmp/hr-load/run --controls /tmp/hr-load/run/controls.csv --out /tmp/hr-load/out \
    --domains core_hr,absence,compensation --record -d <core db>
psql -d <core db> -c "select * from cutover_gate()"
```

- **History.** With `--history` every version of assignment, org assignment and compensation the run holds (the ones
  the source still stands by: open in recorded time) is written through `hr_load_history` (core 0073) on a
  `migration.history` event dated the day that version started, one event per employment and date. The as-of readers
  (`assignment_as_of`, `rpt_headcount_on(date, known_at)`) then answer for a past date as the extract does. The
  employment row itself still gets its `migration.snapshot` event. No process is started: no `bp_instance`, `bp_task`
  or `outbox` row.
- **Time off.** The run's `leave_ledger` is brought over by `hr_load_leave`, per employment and plan, date by date. A
  date with no line in the target gets the source's lines: grant, accrual and expiry keep their type (so the core's
  own accrual job does not grant the same year again), anything else arrives as an adjustment. A date that already
  has lines gets one adjustment for the difference. The ledger is never edited. A plan the target lacks rejects those
  lines (`rejects.csv`, table `leave_ledger`).
- **Sync.** The load is rerunnable, so the parallel run's one-way sync is the same command on the next extract. A
  group whose versions are unchanged is not touched; a changed group has its old versions closed in recorded time and
  the new ones recorded, so what was known before the sync stays readable. Until a domain is cut over the source is
  the master: a leave line entered only in the target is reversed by the next sync.
- **Reconcile.** `--domains` picks the cutover domains: `core_hr` (headcount and FTE by supervisory org),
  `compensation` (base pay by grade) and `absence` (`time_off_balance`: each employment's balance per plan from the
  ledger lines dated up to the as-of date, keyed `<employment Workday id> <plan>`, so a difference is listed by
  person). The default is `core_hr,compensation`, as HR-008 ran. Run it as a login that reads the `rpt` views and the
  ledger for everyone (today the owner).
- **Gate.** `--record` stores each domain's result with `cutover_record`: the run, the date, the lines compared, the
  metric and key of each line that differs, and the sha256 of `reconciliation.json`. No figure goes into the core;
  the report stays in the private store. `cutover_gate()` says `open` or `closed` per domain: closed until it was
  reconciled, when its latest reconciliation compared no line (nothing reconciled), while any difference of that
  reconciliation is not signed off, and again when an HR load writes rows the reconciliation did not see.
  "Did not see" goes by load batch, not by the clock: `reconcile.py` reads `cutover_load_mark()` (the highest load
  batch that has written rows) in the same statement as the target totals and records it with the result, and the
  gate is closed while a later batch with rows exists. So a load that overlaps a reconciliation, or an old report
  recorded again, cannot leave the gate open. The domains of one run are recorded in one transaction, all or none,
  and `cutover_record` refuses while an HR load is running or a load batch is open (close it, then reconcile again).
  `cutover_differences('<domain>')` lists the differences;
  `cutover_sign_off(<difference id>, '<reason>')` signs one off and stores the person, the date and the reason. Only
  a signed-in HR admin for the whole company signs: never an agent, never someone named as the runner of an HR load
  (`--run-by-person`). `--record` takes no `--explained` file.

Not in this slice: the reconciliation is worked out by the script and recorded by the loader login or the owner, so
the gate is evidence someone recorded, as the production gate's evidence is (SEC-014). A sign-off holds for one
reconciliation, so the last sync before cutover is reconciled and signed again. The gate reports; nothing in the core
yet refuses a write to a domain whose gate is closed. Nor does the core record that a domain was cut over, so
`hr_load_leave` run after absence is cut over would still treat the source as the master and reverse a line the
target posted by itself: stop the sync at cutover (retire the loader login or revoke `core_hr_loader`). Refusing
`hr_load_leave` for a domain that is cut over is a later item. History is what the extract holds in valid time: versions the
source itself corrected away are not brought, nor are leave requests (their days arrive as adjustments). History
reconciliation at past dates is a test here (20 sampled workers at three dates), not yet a report. Tests:
`blueprint/core/tests/test_hr_history_load.py`.

## Rules

- A staging run, rejects file or report built from tenant data stays under `/mnt/project-files/`, never in this
  repository (SEC-003). The rejects file holds keys and reasons only.
- Reading from Workday is the engine's job, as the signed-in person (SEC-001). The loader never talks to Workday.
- A tenant run loads only as a `core_hr_loader` login. The owner may load synthetic runs (the fixture and demo
  runs); `person.detail.changed` events from an owner run carry no batch.
- Reasons the database gives are masked: quoted values (single or double quotes) and `(column)=(value)` details
  never reach `rejects.csv` or the log. Each table and key appears once in `rejects.csv`, with the first reason.

## Not in this slice

- Personal details beyond names (contact, identity, special category, bank) and worker or job profile categories.
  History and time off are loaded with `--history` (HR-015, above).
- Workers with more than one employment, which need the position WID as the employment key (see the engine example).
- Running it against a real extract: that needs the engine's Workday extracts for org unit, position, job profile,
  assignment and compensation, beside the three worked examples.
