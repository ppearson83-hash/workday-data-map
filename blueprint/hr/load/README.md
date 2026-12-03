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
python3 blueprint/hr/load/load.py --run /tmp/hr-load/run --out /tmp/hr-load/out -d <core db>
python3 blueprint/hr/load/load.py --run /tmp/hr-load/run --out /tmp/hr-load/out --apply --run-by "<your name>" -d <core db>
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
compensation, external_ref. The loader connects as the core's owner (as `migrate.sh` and `seed.sh` do), takes a lock
so two loads never run at once, and opens and closes a `load_batch` that records who ran it (`--run-by`, required,
and `--run-by-person` when the person is in the core) and from what. The run id and as-of date are checked before
they reach SQL and are passed as settings, never pasted into it.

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

## Rules

- A staging run, rejects file or report built from tenant data stays under `/mnt/project-files/`, never in this
  repository (SEC-003). The rejects file holds keys and reasons only.
- Reading from Workday is the engine's job, as the signed-in person (SEC-001). The loader never talks to Workday.
- Until the least-privilege loader role exists (HR-028), `load.py` refuses any run whose manifest `source` is not
  `synthetic:` (the fixture and demo runs). No tenant load runs as the owner.
- Reasons the database gives are masked: quoted values (single or double quotes) and `(column)=(value)` details
  never reach `rejects.csv` or the log. Each table and key appears once in `rejects.csv`, with the first reason.

## Not in this slice

- Personal details beyond names (contact, identity, special category, bank), time-off balances and leave, history
  (`migration.history` events from staffing events) and worker or job profile categories.
- A dedicated least-privilege login for loads (HR-028). Today it runs as the owner, like `migrate.sh`, on synthetic
  runs only. Running as the owner leaves gaps a loader role closes: `person.detail.changed`
  events from the person trigger, `employment_status` versions written by the employment trigger, and in-place
  updates to company, org unit, position and job profile carry no `load_batch`, and `compensation` has no
  `load_batch_id` column (its rows reach the batch through their snapshot event).
- Workers with more than one employment, which need the position WID as the employment key (see the engine example).
- Running it against a real extract: that needs the engine's Workday extracts for org unit, position, job profile,
  assignment and compensation, beside the three worked examples.
