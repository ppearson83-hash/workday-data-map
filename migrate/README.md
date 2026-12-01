# Workday to Business Central pipeline

Copies a Workday company into Dynamics 365 Business Central: setup and master data first, then the
general ledger history one period at a time in date order, reconciling each period before the next.
Everything that varies is in `config/pipeline.json`; the runtime under `src/` is generic. No AI at run time.

Status: core library and tests. The Workday sources in the config are marked `verified: false` until
each has been run against a tenant.

## How a run works

1. **Masters** (`masters`): for each entity in load order, read from Workday, apply the field mapping,
   compare with what Business Central holds, and produce a plan of create, update and skip. `--apply`
   executes the plan and then checks that every source key exists in Business Central. A second run
   of the same data writes nothing.
2. **History** (`history`): for each period from oldest to newest, read the posted journal lines,
   shape them into a balanced journal batch, post it, and compare G/L entries by account with what
   was sent. A period that is unbalanced, has an unknown account or is already posted with different
   totals stops the run. Posted entries are never changed.
3. **Reconcile** (`reconcile`): trial balance by period, Workday's own control totals against
   Business Central G/L entries.

## Safety

- The Workday client can only send the token request, GETs and SOAP `Get_` requests it builds itself.
- The Business Central client is read-only unless a command runs with `--apply`, `MIGRATE_WRITE_ENABLED`
  is `1`, and the environment name is on `MIGRATE_ALLOWED_ENVIRONMENTS`.
- Reports hold counts, statuses and totals, not source records.
- No tenant names, ids or secrets are committed. `migrate/` is not on the public site allow-list.

## Commands

```bash
node migrate/cli.mjs check
node migrate/cli.mjs discover --search journal
node migrate/cli.mjs masters                      # dry run
node migrate/cli.mjs masters --apply
node migrate/cli.mjs history --from 2020-01 --to 2020-01 --apply
node migrate/cli.mjs reconcile --from 2020-01 --to 2020-12
node --test migrate/test/migrate.test.js
```

In GitHub Actions, push a new file under `migrate/requests/` to run one command (workflow `migrate`).

## Settings

Secrets: `BC_CLIENT_SECRET`, `WORKDAY_MIGRATE_CLIENT_SECRET`, `WORKDAY_REFRESH_TOKEN`.
Non-secret settings, as environment variables or as one JSON value in `MIGRATE_SETTINGS`:
`BC_TENANT_ID`, `BC_CLIENT_ID`, `BC_ENVIRONMENT`, `BC_COMPANY_NAME`, `MIGRATE_ALLOWED_ENVIRONMENTS`,
`MIGRATE_WRITE_ENABLED`, `WORKDAY_TENANT_URL`, `WORKDAY_SERVICES_HOST`, `WORKDAY_MIGRATE_CLIENT_ID`.

`MIGRATE_PARAMS` (a JSON object, inside `MIGRATE_SETTINGS` or on its own) carries tenant-specific run
parameters that the config refers to as `{name}`: `company` and `posted_status` are Workday instance ids
used by the journal line query. They stay out of the repo.

Journal lines come from WQL `journalLines(dataSourceFilter=journalLinesForBusinessView)`; without a data
source filter that source returns a WQL error. Operational journals have no journal number, so documents
are numbered per period in (date, journal id) order and the Workday journal id is kept as the external
document number.

## What does not map

Business Central has no home for positions, compensation, benefits, payroll, talent, Workday security
groups or business processes. Chart of accounts, dimensions, accounting periods and posting groups are
read-only in API v2.0 and need a configuration package (not built yet).
