# Staged entities: one Workday extract for every loader (INT-023)

`staging/README.md` defines the staging run (contract version 1: blueprint tables as Parquet plus `manifest.json`).
This page names what is staged, the key each row is matched on, and where in Workday it comes from. Every loader
reads the staged copy only: the Business Central pipeline (`migrate/`), the blueprint loaders (`blueprint/hr/load`,
`blueprint/finance/load`) and Microsoft Fabric (`fabric/`). None of them talks to Workday.

```
Workday ──(migrate/src/workday.js, the one extract client)──> stager ──> staging run in the private store
                                                                            ├──> Business Central (migrate/)
                                                                            ├──> blueprint loaders
                                                                            └──> Fabric
```

## Entities

The extraction order for the whole map is `data/extraction_plan.parquet` (MAP-016): one read-only operation per
table, ordered so referenced tables are extracted first. The *Workday source* column below is the source that is in
use today. The *plan operation* column is that plan's choice for the same table.

| Entity | Staged tables | Key (matched on) | Workday source in use | Plan operation (MAP-016) | Read by |
|---|---|---|---|---|---|
| `account` (chart of accounts) | `finance.ledger_account`, `core.external_ref` (object `ledger_account`) | account code (Workday `identifier`) | WQL `ledgerAccounts` (`setup.accounts` in `migrate/config/pipeline.json`, verified) | none: a gap in the map, so WQL or a custom report | Business Central setup (`setup --from-run`), `blueprint/finance/load/accounts.py` |
| `employee` | `core.person`, `core.employment`, `core.external_ref` (object `worker`) | Workday employee id | WQL (entity `employee`, verified) | `human_resources_get_workers` | Business Central masters (`--via staging`), Salesforce target |
| `currency` | `core.currency` | ISO 4217 code | REST `common/v1/currencies` (not yet verified) | `find_common_currencies` | Business Central masters |
| `customer` | `core.party` (role customer), `core.external_ref` (object `customer`) | Workday customer id | WQL over journal lines (verified) | `revenue_management_get_customers` | Business Central masters |
| `vendor`, `vendor_ledger` | `core.party` (role supplier), `core.external_ref` (object `supplier`) | Workday supplier id | WQL `suppliers1` and journal lines (verified) | none in the plan's table list | Business Central masters |
| journal lines (one period) | `finance.journal`, `finance.journal_line`, `finance.ledger_account`, `core.external_ref` (object `journal`) | journal key | WQL journal lines (`history.source`, verified) | none in the plan's table list | Business Central history |
| open items | `finance.document`, `core.party` | document number | WQL (`open_items`, payables and receivables) | none in the plan's table list | Business Central open items |
| `draft_document` (INT-043) | `core.company`, `finance.document` (state `draft`), `finance.document_line`; the company, supplier or worker, accounts and worktag codes stay as Workday codes in `document.external_ids` | Workday document id | WQL `staged_sources.draft_document` (not yet verified: a placeholder until checked against a tenant) | none in the plan's table list | `cutover/load.py --staging-run` (finance `fin_load_inflight`) |
| HR current state | `core.company`, `org_unit`, `job_profile`, `position`, `person`, `employment`, `currency`, `pay_grade`, `assignment`, `org_assignment`, `compensation`, `external_ref` | Workday id, through `core.external_ref` (objects `company`, `organization`, `job_profile`, `position`, `worker`, `employment`) | the engine's per-table report definitions (INT-019), run as custom reports | `human_resources_get_organizations`, `human_resources_get_job_profiles`, `staffing_get_positions`, `human_resources_get_workers` | `blueprint/hr/load/load.py` (HR-008), Fabric |

Each Business Central entity is staged when it runs with `--via staging`. Only `account` is extracted once and
**kept** for other loaders to read (`node migrate/cli.mjs stage --entity account --run-id <id>`). The other entities
move to the same route one at a time. Each move adds a row to `SHARED_ENTITIES` in `migrate/src/run.js` and a loader
on the blueprint side.

## Where a run lives

A staging run built from tenant data is tenant data. It lives in the private snapshot store (ASM-005), at
`<WDMAP_SNAPSHOT_DIR>/staging/<run id>`, which `python3 -m staging.location store-dir <run id>` creates.

`staging/location.py` refuses any tenant run that is inside this repository, a git work tree or a `public/` folder.
It is called by:

- the writer (`staging/writer.py`)
- the Business Central reader (`migrate/stage/export.py`)
- the HR loader
- the finance accounts loader

A run whose every schema source starts with `synthetic:` holds no tenant data and may live anywhere: the fixtures and
the engine examples. A run that does not say it is synthetic is treated as tenant data.

## One reconciliation shape

Every loader of a staged entity writes the same report, `staging-reconciliation/1`
(`staging/reconciliation.py`, `migrate/src/reconciliation.js`):

| Field | Meaning |
|---|---|
| `entity`, `run_id`, `table` | what was read |
| `target`, `mode` | `business_central` or `blueprint`; `dry_run` or `apply` |
| `source_rows`, `source_sha256` | the staged file's row count and hash, taken from the run's manifest |
| `to_create`, `to_update`, `unchanged` | the plan |
| `rejected` | reason to count |
| `balanced` | whether every staged row is accounted for |

Because `source_rows` and `source_sha256` come from the manifest, two loaders of one run show the same source
counts. `blueprint/finance/tests/test_shared_staging.py` checks this on a synthetic chart:

1. It extracts the chart once into a private store.
2. It plans the chart for Business Central as a dry run, against the fake Business Central.
3. It loads the chart into the blueprint ledger, then runs it again, and the second run changes nothing.
4. It compares the two reports.

## One extract client (decision)

**`migrate/src/workday.js` is the only migration extract client.** It can send the token request, WQL, REST GETs,
custom report (RaaS) GETs and SOAP `Get_` requests, and nothing else.

The other parts of the migration do not call Workday:

- **The engine (INT-019)** does not call Workday. It writes report definitions and specs. A migration runs those
  reports through this client (`kind: raas`) or through the customer's own scheduled job.
- **The blueprint loaders and Fabric** read staging runs only.

Some other code in the repository does reach Workday, but none of it is a second migration extractor:

| Code | What it does | Why it is not a migration extractor |
|---|---|---|
| `capture/`, `assessment/connector/`, `tenant_access/` | read configuration and metadata for the tenant health and assessment checks | not migration |
| `tenantbuild/` | writes to a demo tenant | builds a tenant, does not migrate one |
| `mcp/live.js` | serves a signed-in person | not migration |

A new migration source goes into `workday.js` as an `extract` kind, not into a client of its own.
