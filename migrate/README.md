# Workday to Business Central pipeline

Copies a Workday company into Dynamics 365 Business Central: setup and master data first, then the
general ledger history one period at a time in date order, reconciling each period before the next.
Everything that varies is in `config/pipeline.json`; the runtime under `src/` is generic. No AI at run time.
The rules every migration follows and the lessons from this one, for whoever adds the next target: `PLAYBOOK.md` (INT-033).

Status: ledger setup and G/L history have run end to end against a sandbox company. Sources in the config
marked `verified: false` (customers, vendors, currencies) have not yet been run against a tenant.

## How a run works

0. **Setup** (`setup`): chart of accounts, dimensions with their values, and accounting periods. The standard
   API cannot write these, so the records missing from the target are built into a RapidStart configuration
   package and loaded through the automation API, then read back. An account that already exists but cannot
   take postings (heading, blocked, no direct posting) stops the run. `inspect` shows what the target holds
   (counts; `--samples` adds rows).
1. **Masters** (`masters`): for each entity in load order, read from Workday, apply the field mapping,
   compare with what Business Central holds, and produce a plan of create, update and skip. `--apply`
   executes the plan and then checks that every source key exists in Business Central. A second run
   of the same data writes nothing.
2. **History** (`history`): for each period from oldest to newest, read the posted journal lines,
   shape them into a balanced journal batch, post it, and compare G/L entries by account with what
   was sent. A period that is unbalanced, has an unknown account or is already posted with different
   totals stops the run. Posted entries are never changed. Just before posting, the staged batch is read
   back and must match the plan in line count and per-account totals, because posting cannot be undone. A real load
   (`--apply`) also needs the verified independent control (`history.control`) and stops on any trial balance
   difference that is not signed off (INT-024, below); a dry run reports `independent_control` and plans only.
3. **Reconcile** (`reconcile`): trial balance by period, Workday's own control totals against
   Business Central G/L entries, with the same reconciliation rows and sign-off verdict as a load.

## Safety

- The Workday client can only send the token request, GETs and SOAP `Get_` requests it builds itself.
- The Business Central client is read-only unless a command runs with `--apply`, `MIGRATE_WRITE_ENABLED`
  is `1` or `true`, and the environment name is on `MIGRATE_ALLOWED_ENVIRONMENTS`.
- Request files run only from branches other than main, one at a time across the repository; a merge to
  main never runs a request. Push one request and let it finish before the next: GitHub keeps only the
  newest waiting run.
- Writes are never retried after a gateway timeout; the next run rebuilds the unposted batch.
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
node migrate/cli.mjs approvals                     # plan only: approval workflows and a cannot-map report
node migrate/cli.mjs verify --person <name hash>   # read only: field by field, source against target
node migrate/cli.mjs stage --entity account --run-id <id>     # INT-023: extract once into the private staging store
node migrate/cli.mjs cutover-extract --run-id <id>           # INT-026: open approvals and delegations at cutover, into the private store (cutover/README.md)
node migrate/cli.mjs setup --from-run <staging run>             # the chart of accounts from that staged copy
node --test migrate/test/migrate.test.js
```

`workday.js` is the one migration extract client in the repository (INT-023): a staged copy kept in the private store
is read by this pipeline and the blueprint loaders alike, with the same reconciliation report (`staging/ENTITIES.md`).

In GitHub Actions, push a new file under `migrate/requests/` on a working branch to run one command. The `migrate`
workflow (the branch's code, no secrets) hands the request file to `migrate-run`, which runs main's pipeline code with
the credentials from the environment `tenant-write` (SEC-034), so new pipeline code runs live only after it merges.
The result is in the `migrate-run` run (listed under main in Actions): `migrate/tools/fetch_run.sh <its run id> <dir>`.

## Settings

Secrets, in the `tenant-write` environment: `BC_CLIENT_SECRET`, `WORKDAY_MIGRATE_CLIENT_SECRET`, `WORKDAY_REFRESH_TOKEN`.
Tenant settings, as environment variables or as one JSON value in `MIGRATE_SETTINGS`. In GitHub Actions
`MIGRATE_SETTINGS` must be a secret (in the `tenant-write` environment), never a variable: the repository is public and a variable is
printed in every job log. The settings are:
`BC_TENANT_ID`, `BC_CLIENT_ID`, `BC_ENVIRONMENT`, `BC_COMPANY_NAME`, `MIGRATE_ALLOWED_ENVIRONMENTS`,
`MIGRATE_WRITE_ENABLED`, `WORKDAY_TENANT_URL`, `WORKDAY_SERVICES_HOST`, `WORKDAY_MIGRATE_CLIENT_ID`.

`MIGRATE_PARAMS` (a JSON object, inside `MIGRATE_SETTINGS` or on its own) carries tenant-specific run
parameters that the config refers to as `{name}`: `company` and `posted_status` are Workday instance ids
used by the journal line query. They stay out of the repo.

Public logs: in Actions (`MIGRATE_SEAL_DIR` set) every result is written to a file, sealed with
`timeline/seal.sh` and printed as base64. Only a scrubbed copy is printed in clear: statuses, codes, dates, flags
and the size band of each count (66 prints as `10-99`; only zero prints as itself, SEC-048), with names, ids,
amounts, field lists and error text left out. Exact counts are in the sealed result. A failure prints its HTTP
status and code only. `migrate/tools/fetch_run.sh <run_id> <dir>` opens the full result with the private key from
the private store. Run locally, results print in full.

Journal lines come from WQL `journalLines(dataSourceFilter=journalLinesForBusinessView)`; without a data
source filter that source returns a WQL error. Operational journals have no journal number, so documents
are numbered per period in (date, journal id) order and the Workday journal id is kept as the external
document number.

## What does not map

Business Central has no home for positions, compensation, benefits, payroll, talent, Workday security
groups or business processes. Chart of accounts, dimensions and accounting periods are
read-only in API v2.0 and go in by configuration package (`setup`); posting groups are not loaded yet.

## Open invoices

`node migrate/cli.mjs open-items [--apply]` loads the invoices Workday still expects to settle (`open_items` in
`config/pipeline.json`). The ledger history already carries their value on the payables and receivables control
accounts, so each open item is posted against its supplier or customer with that same control account as the
balancing account: the general ledger nets to zero and stays equal to Workday, and the sub-ledgers gain the open
items. A payee the supplier sources do not list (for example a contingent worker paid as a supplier) is created
with a number made from its Workday id. A rerun skips documents that are already posted.

Known limits: the journal API has no document type or due date, so items post as plain open entries dated on the
invoice date; only customers and suppliers with ledger activity or open invoices are loaded.

## The whole run in one command

`node migrate/cli.mjs sync [--apply]` is the whole migration run for a cutover or a rehearsal: setup, suppliers and
customers, the last `sync.months_back` months that have settled, then open invoices. It stops at the first step
that is not clean. In Actions its full result is sealed and only statuses, codes and size bands print (INT-044);
read it with `migrate/tools/fetch_run.sh <run id> <dir>`. This is a migration tool for moving off Workday, not an
ongoing sync, so nothing runs on a schedule: `.github/workflows/migrate-sync.yml` runs only when a person starts
it (Actions, migrate-sync, Run workflow; it is a dry run unless "apply" is ticked). A month is loaded once and
never amended, so it only counts as ended `sync.settle_days` days after its last day. Payments are not copied
across: an invoice part-paid in Workday after the load stays at its loaded amount.

## One company per run (INT-032)

Every run that reads or writes a company's records (`setup`, `stage`, `sync`, `open-items`, `masters`, `history`,
`verify`, `reconcile`) moves exactly one source company (one Workday company id) into exactly one target company
(`BC_COMPANY_NAME`), and refuses to start otherwise (`one_company_per_run`). For several companies, the settings hold
`MIGRATE_COMPANIES`, keyed by a short lower-case name:

    "MIGRATE_COMPANIES": { "usa": { "company": "<Workday company id>", "BC_COMPANY_NAME": "<target company>",
                                    "ledger_map_file": "ledger_map.usa.json", "params": { } } }

and each run names one with `--company usa` (the `company` input of migrate-sync, or `args.company` in a request
file). Each company can have its own ledger map, a `config/ledger_map.<name>.json` of the shared shape; without one it
uses `config/ledger_map.json`. Staging run ids start with the company key (`usa-gh-<run>`), so two companies land in
separate folders with separate manifests and are checked and signed off separately. Without `MIGRATE_COMPANIES`, the
single `company` in `MIGRATE_PARAMS` and `BC_COMPANY_NAME` are the one company, under the key `default`.

Keys are lower-case letters, digits and `_` (no `-`), so one company's run ids never start with another's key, and
`setup --from-run` takes only a run staged for the same company. Sources Workday keeps tenant-wide (suppliers, the
ledger account list, cost centres) have no company filter: each company's run copies the same list into its own target
company, and the company's ledger map decides which accounts it uses.

## The shared ledger map (INT-024)

`config/ledger_map.json` holds the account and dimension mapping for the company being loaded, in the same shape
the Finance app's Business Central export uses (`blueprint/finance/ledger_target/business_central.json`, FIN-019):
`account_map` is source account code to Business Central G/L account number, `dimension_map` is source dimension
type to Business Central dimension code. Setup, history, the control check and open invoices all read it, so the
chart that is created, the lines that are posted and the totals that are compared can never use different codes.
`account_map._default: "same_code"` copies the chart as it is; list an account only to send it somewhere else.
A map that would merge two accounts is refused. A test checks both files against the same rules.

The Finance app's export resolves accounts with the same rules: `ledger_target.py` has `map_account` and
`map_dimension` (including `_default: "same_code"`), and `load_ledger_map(<company map file>)` makes the company's
ledger map the one the export uses. `migrate/test/tbcontrol.test.js` asks both sides to resolve the same accounts
through each map and fails if any answer differs.

## Trial balance control and sign-off (INT-024)

Every history load, `reconcile` and `sync` writes a reconciliation (`reconciliation` in the result, and
`reconciliation.json` beside the sealed result in Actions), shape `ledger-reconciliation/1`: one row per company,
account and period with Workday's trial balance movement for the period (`workday_movement`: debit minus credit,
from the independent control query), the loaded movement (`loaded_movement`: the Business Central G/L entries this
load posted for the period) and the difference (loaded minus Workday). It also carries the open payables and
receivables item counts with their absolute (`open_total`) and signed (`net_total`) totals, read without writing,
and `open_items_status`: a read that failed says `failed`, never an empty list that looks like nothing open. It
holds account numbers and amounts only, never a supplier, customer or worker name, and no login: `run_by` says
only how the runner was known (`actions` or not) and `signed_off` names the signer's role.

A real load stops when the control is not verified (`no_verified_control`). Every period in the run is compared
by account, including an empty one (no lines to load, so Workday must show no movement either); a non-zero
difference stops the run there (`trial_balance_differs`, with the company, period, account and difference listed
under `unreconciled`). A run that starts after the first history period first checks every earlier period and
stops (`previous_period_unreconciled`) without writing anything.

A difference lets the load go on only when `config/tb_signoffs.json` holds a sign-off for that company, period,
account and exact difference, naming who signed (a role: the repository is public), the account they signed with,
the date and the reason. The sign-off is checked, not taken on trust:

- the runner is the account Actions reports (`GITHUB_TRIGGERING_ACTOR`, so a re-run counts as whoever pressed
  re-run, else `GITHUB_ACTOR`). Outside Actions `MIGRATE_RUN_BY` is only a label: no sign-off counts
  (`run_by_unknown`) and a real `history` or `sync` load is refused;
- a sign-off by the runner does not count (`signer_ran_the_load`, case and spacing ignored);
- every line of the entry must have been committed by the account it names, by `git blame`. Only the login in a
  GitHub noreply address counts: the author name is whatever a profile says, so a name alone never vouches for
  anyone. A line by another login gives `signoff_not_committed_by_signer`; a line with no login, or a history that
  cannot tell (uncommitted file, shallow clone: the load jobs check out the full history for this), gives
  `signoff_unverified`;
- the file must hold one `signoffs` list, and each entry as written in the text must be the entry that is read;
  a repeated `signoffs` key or a mismatch stops the config;
- a different amount needs a new sign-off (`signed_difference_differs`); with several sign-offs for one
  difference, any valid one is enough.

Limits, stated plainly:

- git authorship is what a commit says. It holds only while main takes nothing but reviewed, squash-merged pull
  requests behind branch protection, whose author GitHub sets. A rebase or merge commit keeps whatever author the
  branch's commits carried, and anyone able to push to main directly could write a commit in another account's
  name. Keep main squash-only and protected while sign-offs are in use.
- a squash merge is authored by the pull request's author. So the signer opens the pull request that adds the
  sign-off, under their own GitHub account.
- under `workflow_run` the runner Actions reports is whoever pushed or merged to main (the request file's merge),
  not whoever wrote the request. If the owner both merges the load request and signs the difference, every sign-off
  fails with `signer_ran_the_load`: a different account must merge or re-run the load.
- cost: a run that starts after the first history period re-reads Workday's trial balance for every earlier period
  each time (correct, but one read per month of history per run). A sealed earlier result is not reused, because a
  result the run cannot verify must not stand in for the control. Accepted sign-offs are copied into the run's reconciliation (`signed_off`). Playbook rule MIG-22.

## Data dictionary

`DATA_DICTIONARY.md` lists every field the pipeline moves: Workday source and field, the blueprint (staging) column
that holds the same value, the Business Central field, the rule the code applies and whether the Workday query
has been run against the tenant. The pipeline does not write the staging tables yet (INT-029), so the blueprint
column says where the value will sit, not where it passes today. The list of fields, their sources and the entity
targets come from the config; the rule text and the other targets are written in `config/dictionary.json`.
`node migrate/tools/dictionary.mjs` rebuilds it, and CI fails when it is out of date, names a blueprint column
that does not exist, or a field's transform steps changed without its rule being reviewed. Planned rows (people,
approval processes) are marked as such.

## People data scope (INT-025)

`PEOPLE_SCOPE.md` is the published list of worker fields the migration may move, generated from
`config/people_scope.json`. Loading the config fails, naming the field, if a person-related entity reads or writes
a field that is not on the allow list, or one whose blueprint column is classed special category, government id,
bank, compensation, contact or statutory in `security/sensitivity/register.csv` (a column with no class counts as
excluded). A dry run of a person-related entity is always allowed. A real load stops with
`people_scope_not_signed_off` until `sign_off` in the scope file names who signed (a role, not a personal name: the
repository is public), the date and the scope id; changing the allow list changes the scope id and voids the
sign-off. An entity counts as person-related when it writes a people resource or reads a worker data source,
whatever its target is called.

Limits, stated plainly: the sign-off is a record in this repository, so it shows who agreed and to what, but it
does not stop someone with push access from writing one; and the scope id covers which fields move and where, not
which workers (the company filter is ordinary config). A blank value from Workday never clears a value already in
Business Central (for example a leaving date after a rehire). The first load request (0037) was pushed before
this gate existed and was cancelled before it ran; the load that ran (0038) came after the sign-off.
The same tool writes the INT-014 disclosure record and staff sheet for Business Central as recipient
(`disclosure/DISCLOSURE.md`, `disclosure/STAFF_SHEET.md`, `disclosure/disclosure.json`): exactly the allow-listed
fields with their register class, and what never moves. The plain wording lives in the scope file's `disclosure`
block (not part of the scope id); a field without a plain label stops the build. The record has the engine's shape and
`engine/tests/test_migrate_disclosure.py` renders it with the engine's own code, so the pages cannot drift from INT-014.
Retention at the recipient shows as not recorded until it is agreed with the customer.

## Through staging (INT-029)

`masters --via staging` takes the hub route for every master entity (employees, currencies, customers, suppliers): Workday rows become rows
of the blueprint tables (`src/stage.js`, ids derived from the source key, so the same rows always give the same staged files),
`stage/build.sh` loads them into a throwaway Postgres with the core migrations and writes a staging run with
`staging/writer.py` (contract in `staging/README.md`), `stage/export.py` checks each file against the manifest,
and the Business Central mapping (`staging_fields` in `config/pipeline.json`) reads only staged columns. The
report adds the run id, the row count and sha256 of each staged table, and a `cannot_map` list of source fields
the blueprint has no column for. It needs `psql` (PG* variables) and the Python packages in `requirements.lock`.
A row the stager cannot stage (no id, no active flag, an unreadable date, a work email already used by another
worker) is counted as a `staging_` reject and stops a real load, as a rejected row does on the direct route. Job
title has no blueprint column, so the staged route does not send it. Currencies stage to `currency`
(ISO 4217 codes only: any other code is refused, never shortened), and customers and suppliers stage to `party`
with the matching role and their Workday key in `external_ref`; each entity is staged on its own run, so a
supplier seen in both supplier sources is the same party both times. The staged route is stricter than the direct
one where the blueprint is: a party or currency with no name is refused (`no_party_name`, `no_currency_name`). The rows read back from the run must equal the rows
staged, or the run stops with `staging_readback_mismatch`. A route other than `staging` or `direct` stops with
`unknown_route`.

`history --via staging` does the same for the ledger: each period's journals are staged into the blueprint's own
ledger tables (`journal`, `journal_line`, with the chart in `ledger_account`, a `company`, its fiscal year and
the period), so the hub's ledger rules run on them before Business Central sees anything: a journal that does
not balance, an account missing from the chart or of an unknown type, a date outside the period or two dates
on one journal each refuse that journal, and a refused journal stops the period. The lines read back from the
run are then mapped (account map, dimension map, document numbering) exactly as on the direct route, so both
routes give Business Central the same accounts, dates, documents, dimensions and amounts. Line memos have no
blueprint column: they are counted in `cannot_map` and not sent. Lines with no amount are counted in
`left_out`; a journal made only of such lines still takes its document number, so numbering matches the direct route. The ledger currency comes from the run parameter `base_currency`, else `history.base_currency`.

`open-items --via staging` does it for unpaid invoices: each planned item becomes a blueprint `document`
(`supplier_invoice` or `customer_invoice`, state `posted`) against its `party`, and Business Central is posted
from the documents read back. The blueprint has no open-amount column, so the amount still open is staged as
the document total; the original invoice total and payments already made are not migrated, and the report says
so under `cannot_map`. A party is staged here by number only (no payee name is staged); its name arrives with the master data step.
A date that is not a real calendar day is refused at staging. A request file asks for it with `"via": "staging"`. Without it, the direct path runs as before.

Staged files are byte for byte the same for the same source rows on one database; `staging/writer.py` sorts by the
database's own text ordering, so two databases with different locales can order rows differently and give
different sha256 values for the same rows. Compare hashes only between runs built on the same kind of database.

## Checking a load field by field (INT-030)

`verify` reads the source rows and the target's records and compares them field by field. It writes nothing
and always runs on a read-only client, whatever flags it is given. For each entity (employees unless
`--entities` says otherwise) the report counts records in the source, in the target, missing, equal on every
compared field, with a difference, and held only by the target, then per field how many are the same, different
or not compared. It passes only when nothing is missing, different or rejected.

What is compared is what a load would write and could still correct, so `verify` and a dry run agree: a field
the source leaves empty is not sent and so not compared (a value the target holds there is not a difference), a
field written only on create is left alone, and a field the target does not return is not compared. After a
load made through staging, pass `--via staging`: that route sends only the fields staging holds (no job title). The
values are still read from the source, so text the stager cleaned (control characters) shows as a difference.

To ask "is this person there?", pass `--person` with a hash of their name, never the name, because a request
file is public. `node migrate/cli.mjs name-hash --name "Given Family"` prints the hash on your own machine and
refuses to run in GitHub Actions. The name is matched as the source holds it and as it was sent (so a name the
target shortened is still found), in lower case with single spaces; accents and punctuation count, so `Zoë` is
not `Zoe`. Each person with that name is checked on their own record. The step then says how many are in the
source, how many of those are in the target, whether every compared field is equal, and whether the target
holds the name on some other record. A source row with that name which the load would refuse is counted apart
(`refused_in_source`), and `keyed` says whether a key was in use, since a hash made without the key finds no one.

The hash keeps a name out of plain sight; it is not secret. Without a key anyone can test a list of names
against it, so two things hold. The answer about the person lives only inside the step, which the public log
never prints (it shows the mode, the number of steps, the overall status and a reason code, and those are about
the records and the request alone). And on a real tenant set `MIGRATE_NAME_KEY` in the settings and on your own machine: the hash
is then keyed, and a name list is no use without the key. No name, number or field value appears in the report.

## Approval processes (INT-031)

Approval chains are configuration, not records, so they are mapped, not loaded. `approvals` reads each process
definition from Workday, stages it as a blueprint `bp_definition` row, and plans a target approval workflow from
the staged row where the target has one. It writes nothing to either system: `--apply` is refused
(`approvals_plan_only`), because creating workflows in a target is a separate step that needs a named go-ahead.

**Every in-scope process ends one of two ways, never neither:** a workflow in the plan, or an entry in the
cannot-map report that says why. A process with a workflow can still have steps and gaps in the report.

| Where it comes from | What | Why it can be trusted |
|---|---|---|
| The tenant's process definitions | each definition, its steps in order, each step's type | it is the tenant's own configuration |
| The tenant's step history (step letter and group only) | which group each approval step was routed to | it is what the tenant actually did, over the period read |
| Documentation | nothing | documented approvers were mostly wrong against a real tenant |

An approval step that has never run has no known approver: it is reported as `approver_not_observed`, never
guessed. The history query selects no person, subject, date or comment.

History has limits, and the report shows them. The approver planned for a step is the group it was routed to
most often since `history_start` in `config/approvals.json`; any other group seen on that step is reported as
`step_also_routed_to_another_group`, which is also how a step re-pointed to a new group shows up. Set
`history_start` to the date of the last change to make the history recent. The history is read whole, which is
fine on the demo tenant and may need a narrower period on a large one. History on a step letter that is no
longer an approval step is left out and counted.

| Report level | Reasons |
|---|---|
| `process` (no workflow is planned) | `not_in_source`, `only_non_default_definitions_in_source`, `inactive_in_source`, `no_target_workflow_for_this_record`, `no_approval_step_in_source`, `no_approver_could_be_mapped` |
| `step` (left out of the workflow) | `step_type_has_no_equivalent` (actions, to-dos, integrations, services, consolidated approvals), `approver_not_observed`, `approver_kind_has_no_equivalent` |
| `gap` (planned, but not the same) | `step_conditions_not_readable` (a step's entry conditions cannot be read through the API, so every planned step is unconditional), `role_is_resolved_per_organisation_in_source` (the target needs a user group filled in by hand), `manager_comes_from_target_user_setup` (the target takes "the manager" from its own approval user setup, not from the organisation), `approval_chain_becomes_one_approval`, `second_level_manager_becomes_direct_approver`, `steps_at_one_order_become_sequential`, `alternative_steps_become_one_approval`, `step_also_routed_to_another_group`, `rule_based_definition` |
| `variant` | `definition_for_one_organisation_or_purpose` (a second definition of the same process; only the default one is planned) |

The files: `config/approvals.json` lists the processes in scope, how a source step type is read and which
groups mean "the requester's own manager"; `config/approval_targets/business_central.json` says what Business
Central workflows can hold, from Microsoft's documentation. Business Central has no documented API for creating
a workflow (they are made from templates or imported as a file in the client), so the plan says so on every
workflow; how they get created is a decision to take with the owner, not something this command does.
Another target tool is one more file in `config/approval_targets/`.

The run stops, with a reason, when it read no definitions, no step history, or rows missing what the plan
depends on (a process type, a group on any step): a source user without access reads as "nothing exists",
which is not a finding. It also stops when a definition of an in-scope process could not be
read or staged. A refused definition of a process outside the scope is only counted.

The staged row keeps what the blueprint can hold (the steps, their order, type and role), under a key that
starts `workday_` so it can never collide with one of the blueprint's own. Who may start a
process has no column on the definition row and is reported under staging's own `cannot_map`. The blueprint
ships seed definitions of its own; only the rows a run staged are read back, and each must come back exactly as
staged or the run stops (`staging_readback_mismatch`). `--via direct` plans without a staging run.

The report names processes, steps and groups, which are configuration. It is sealed like every run result, and
the public log shows counts only.

## Target adapters (INT-029)

The master data step reaches its target through five calls (`src/adapter.js`); `plan`, `apply` and `reconcile` are the ones a run uses, `capabilities` and `inspect` describe the target without changing it:

| Call | What it does | Writes |
|---|---|---|
| `capabilities()` | what the target can take, per entity, and what it cannot hold | no |
| `inspect()` | what the target holds now, as counts | no |
| `plan(entity, rows)` | compares rows with the target: create, update, skip, reject | no |
| `apply(entity, plan)` | carries out a plan | yes |
| `reconcile(entity, keys)` | reads back and says pass or fail | no |

`masters` takes an adapter (Business Central when none is given) and keeps everything else for itself: the
extract, the staging run and its read-back check, the people scope gate, the reject rules and the stops. So a
second target is added by writing those five calls against staged (blueprint) columns and nothing else. A test
shows it with a made-up in-memory target: the same staged rows load into it, a second run skips every row, a row
refused at staging never reaches its `apply`, and no worker is loaded into it without a signed-off people scope. An
adapter missing a call is refused with `adapter_incomplete`. A target other than Business Central runs through
staging only: on any other route the run stops with `target_needs_staging` before anything is read. The people
scope sign-off names its recipient (`target` in the scope, Business Central when absent, and part of the signed
scope id), so worker data stops with `people_scope_names_another_target` when the sign-off is for a different
target. Another target is not handed worker rows even on a dry run unless the scope names it. The name is the adapter's own, so an adapter is reviewed code in this repo, never something a run file can choose; the commands pass none. An adapter may also offer `open()`, called before any source read. Ledger history and open invoices still call Business Central directly; they move behind the same
five calls next.

## Connector packs (INT-037)

Every prebuilt connector is a target adapter plus one pack file in `config/targets/`. The pack's shape is in
`config/targets/pack.schema.json`. `src/packs.js` `validatePack` checks that shape, plus three rules a schema can't:

- every field comes from a column the staging run gives that entity, never a Workday field;
- the match key is one of the mapped fields;
- the people scope names this target.

`test/packs.test.js` runs it on every pack in CI. `node migrate/tools/build_connectors.mjs` writes
`connectors.json`, the public list behind the site's Move, Connectors page. Business Central comes first, read from
its own pipeline config. Rerun the script after changing a pack; CI fails while the list is stale. A new connector
needs only a pack, an adapter in `src/targets/` and its tests; the page lists it from the pack.

## Prebuilt connectors: Salesforce (INT-038)

A prebuilt connector is a target adapter (the five calls in `src/adapter.js`) plus a pack in `config/targets/`. The
pack names the objects the connector writes, maps them from staged blueprint columns (never Workday fields), lists
what it cannot carry and carries its own people scope. Business Central was the first target; Salesforce is the first
prebuilt connector: `src/targets/salesforce.js` with `config/targets/salesforce.json`.

- Workers become Contacts and customers become Accounts, through the REST API. Each record is matched on an
  external-ID field (`Workday_Worker_Number__c`, `Workday_Customer_Number__c`) and written by upsert, so a create sent
  twice still makes one record and a rerun of the same rows writes nothing. A leaver gets `Workday_Active__c = false`;
  nothing is ever deleted.
- It runs through staging only, dry run by default. Writes also need `MIGRATE_WRITE_ENABLED` and the org's host on
  `SF_ALLOWED_HOSTS`, so an org nobody listed is never written to.
- Worker rows reach Salesforce only when the pack's own `people_scope` (target `salesforce`) is signed off. The
  Business Central sign-off does not carry over. Customers load without it.

```bash
node migrate/cli.mjs inspect --target salesforce            # read only: counts and the custom fields still missing
node migrate/cli.mjs masters --target salesforce             # dry run: plan per entity
node migrate/cli.mjs masters --target salesforce --apply     # load, then read back every key
node --test migrate/test/salesforce.test.js                  # against a fake org, no network
```

Settings: `SF_LOGIN_URL` (the org's My Domain URL), `SF_CLIENT_ID`, `SF_ALLOWED_HOSTS` (the login host and the org host, as in the
instance URL), optional `SF_API_VERSION` (default from the pack); secret `SF_CLIENT_SECRET`. Same rules as the other
settings: secrets and tenant-identifying values never go in a repository variable.

Setting up a free test org (once, by a person):
1. Sign up for a free Developer Edition at https://developer.salesforce.com/signup.
2. Setup, Object Manager: add the custom fields listed under `setup` in the pack (two on Contact, one on Account),
   ticking External ID and Unique on the number fields.
3. Setup, External Client App Manager: create an app with OAuth, enable the client credentials flow, give it the
   `api` scope and choose a run-as user whose profile can edit Contacts and Accounts and those fields.
4. Put the consumer key and secret in the GitHub environment the run uses. Claude never handles the secret.

In GitHub Actions a Salesforce run is a request file like `{"command": "inspect", "args": {"target": "salesforce"}}`.
It runs in `migrate-run` with the `tenant-write` environment: add `SF_LOGIN_URL`, `SF_CLIENT_ID`, `SF_ALLOWED_HOSTS` and
`SF_CLIENT_SECRET` there as four secrets of their own (a secret can't be read back, so editing the `MIGRATE_SETTINGS` JSON
would mean retyping it). The mask step masks the hosts and labels in the first three, as it does for `MIGRATE_SETTINGS`.

## Prebuilt connectors: any SCIM 2.0 app (INT-041)

`src/targets/scim.js` with `config/targets/scim.json` loads workers into any app that provisions users over SCIM 2.0
(RFC 7643 and 7644): identity providers, chat and ticketing tools, and the many SaaS apps that offer SCIM and nothing else.
It is the same five calls and the same rules as Salesforce.

- Workers become SCIM Users, matched on `externalId` (the Workday worker number). `userName` is the work email, so a
  worker with none is rejected. A new user is a POST; a changed one is one PATCH with only the attributes that changed.
  A leaver is set `active: false`; nothing is ever deleted. Users the app already has without an `externalId` are not
  matched or changed.
- Attributes: externalId, userName, name.givenName, name.familyName, emails (one work address), title and active.
  Groups, roles and the enterprise extension are not written.
- The pack's own `people_scope` (target `scim`) ships unsigned. The customer's HR owner signs it for the app they name
  before any real load.
- `inspect` reports user counts, how many carry an `externalId`, and whether the app takes PATCH.

```bash
node migrate/cli.mjs inspect --target scim             # read only
node migrate/cli.mjs masters --target scim             # dry run
node migrate/cli.mjs masters --target scim --apply     # load, then read back every key
node --test migrate/test/scim.test.js                  # against a fake SCIM server, no network
```

Settings: `SCIM_BASE_URL` (the app's SCIM base, https, ending before `/Users`), `SCIM_ALLOWED_HOSTS` (its host) and
the secret `SCIM_TOKEN` (the provisioning token the app issues). Optional `SCIM_PAGE_SIZE` (default 100). In GitHub
Actions they are three secrets of their own in `tenant-write`. The mask step masks the host in the first two. The
token goes only to a listed host, redirects are refused, and writes also need `--apply` and `MIGRATE_WRITE_ENABLED`.

## Prebuilt connectors: ServiceNow (INT-040)

`src/targets/servicenow.js` with `config/targets/servicenow.json` loads workers into ServiceNow as users (the `sys_user`
table) through the Table API, so tickets, approvals and assets name the right person. Same five calls, same rules.

- Workers are matched on `employee_number` (the Workday worker number). `user_name` is the work email, so a worker with
  none is rejected. A new user is a POST; a changed one is one PATCH with only the fields that changed. A leaver is set
  `active: false`; nothing is ever deleted. Users without an employee number are not listed, matched or changed.
- Fields: employee_number, user_name, first_name, last_name, email, title and active. Roles, groups, manager,
  department, location and passwords are not written.
- Departments (INT-045): supervisory organisations are staged once into `core.org_unit` (the `organization` shared
  entity, source in `pipeline.json` `staged_sources`, so any connector can read them) and become `cmn_department`
  records matched on the department `id` (the Workday organisation code). The parent goes as the parent department's
  sys_id, looked up by its code; departments run parents first and ahead of users, so a new parent exists before its
  children. A parent not on the instance as one of ours fails that department with `parent_not_found`. A bad tree
  (missing parent, loop, duplicate code) is refused at staging, by code, before anything is written. Department heads,
  companies and cost centres are not written, and a department is never deleted.
- A sys_id from the instance goes into a URL only when it is 32 hex characters. A refused write is reported as its
  HTTP status only, because the Table API's error message can quote a record value.
- The pack's own `people_scope` (target `servicenow`) ships unsigned. The customer's HR owner signs it first.

```bash
node migrate/cli.mjs inspect --target servicenow             # read only: user and department counts
node migrate/cli.mjs masters --target servicenow             # dry run
node migrate/cli.mjs masters --target servicenow --apply     # load, then read back every key
node --test migrate/test/servicenow*.test.js                 # against a fake instance, no network
```

Settings: `SN_INSTANCE_URL` (the instance root, like `https://dev12345.service-now.com`), `SN_ALLOWED_HOSTS` (its host),
`SN_CLIENT_ID` and the secret `SN_CLIENT_SECRET`. Optional `SN_PAGE_SIZE` (default 200). In GitHub Actions they are four
secrets of their own in `tenant-write`; the mask step masks the first three.

To set up a free test instance:

1. Request a Personal Developer Instance at developer.servicenow.com (free; it sleeps when idle and is reclaimed after
   about ten days without use).
2. Set the system property `glide.oauth.inbound.client.credential.grant_type.enabled` to `true`.
3. Make an integration user with the `user_admin` role, then under System OAuth, Application Registry, add an
   "OAuth API endpoint for external clients" with the client credentials grant and that user as its OAuth
   application user. Its client ID and secret are the two `SN_CLIENT_*` values.

## Prebuilt connectors: HubSpot (INT-039)

`src/targets/hubspot.js` with `config/targets/hubspot.json` loads customers into HubSpot as Companies and workers as
Contacts through the CRM v3 API. Same five calls, same rules.

- Customers are matched on `workday_customer_number` and workers on `workday_worker_number`: custom properties with
  "unique value" set, made once in the account. A new record is a batch upsert on that property, so a create sent twice
  still makes one record. A changed record is one PATCH with only the properties that changed, addressed by the
  Workday id, so a record whose id was cleared since the plan is not changed.
- A leaver is marked `workday_active: false`. Nothing is deleted or archived. Records without the Workday id are never
  matched or changed. Contacts are not associated with companies (workers are staff, not the customers' people).
- HubSpot holds contact email unique: a worker whose work email another contact already has is refused as `CONFLICT`.
- Errors carry HubSpot's category (such as `VALIDATION_ERROR`) or the status only, never the message.
- Writes are spaced 120 ms apart (`HUBSPOT_WRITE_GAP_MS`) to stay under the free plan's 100 calls per 10 seconds, and a
  429 is waited out and resent, because HubSpot refuses it before doing anything.
- The pack's own `people_scope` (target `hubspot`) ships unsigned; workers load only once it is signed.

```bash
node migrate/cli.mjs inspect --target hubspot             # read only: counts and the properties still to set up
node migrate/cli.mjs masters --target hubspot             # dry run
node migrate/cli.mjs masters --target hubspot --apply     # load, then read back every key
node --test migrate/test/hubspot.test.js                  # against a fake HubSpot, no network
```

The only setting is the secret `HUBSPOT_TOKEN`: the access token of a private app. The host is fixed to
`api.hubapi.com` in the code, so no setting can send the token anywhere else. To set up a free account:

1. Sign up for the free HubSpot CRM.
2. Under Settings, Properties, add `workday_customer_number` (company, single-line text, unique value),
   `workday_worker_number` (contact, single-line text, unique value) and `workday_active` (contact, single checkbox).
3. Under Settings, Integrations, Private apps, create an app with the `crm.objects.companies.read/write`,
   `crm.objects.contacts.read/write` and `crm.schemas.companies.read`/`crm.schemas.contacts.read` scopes. Its access
   token is `HUBSPOT_TOKEN`, a secret of its own in `tenant-write`.
