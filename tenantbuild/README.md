# Tenant Build

Take an empty Workday tenant to a built one from a menu of packages, then load customer data through simplified
templates and the Workday API, with a preview first and a read-back after every write. Design page: the Tenant
Build artifact linked from the project status page. Backlog: `backlog/areas/tenant-build.json` (TB-001 onward).

## The pieces

| Piece | Where | What it does |
|---|---|---|
| Package menu | `packages/catalogue.json` | Packages (foundation, jobs, security, business processes, HR core, compensation, absence, Finance core, PSA, integrations), their dependencies, ordered steps and report packs. Each step has a method: `api`, `eib`, `guided` or `delivered`, and a status: `ready`, `next` or `planned`. |
| Templates | `templates/<object>.json` | Plain column names and rules. `python3 -m tb.cli template location` prints the blank CSV and the column guide. |
| Demo data | `demo/<package>/*.csv` | Fictional records (keys start `TB_`) that fill a package on a demo tenant. |
| Workday schemas | `schemas.json`, `tb/schemas.py` | No Workday schema is kept in the repo (TB-012). `schemas.json` names, per operation, the service WSDL in Workday's public API directory, the root elements to cut from it and the sha256 of the cut. At run time `tb/schemas.py` fetches the WSDL, cuts the slice with `tb/xsd.py`, checks the hash and caches it outside the repo (`TB_SCHEMA_CACHE`, default `~/.cache/tenantbuild-schemas`). Every request is checked against it before it can be sent; if the slice can't be fetched or its hash differs, the writes it would have checked are blocked. |
| Client | `tb/client.py` | Sends only the token call, schema GETs, `Get_` reads, and the writes on `ops.json` when the run is an apply. |
| Runner | `tb/runner.py` | Plan, then (apply only) write once, read back, compare every owned field, ledger. |
| Write list | `ops.json` | The only write operations Tenant Build may send, each with its SEC-002 tier. Each must be a `security/autonomy/workday_write_ops.csv` row with the same tier, never `human_only`. A `draft_only` operation (one with Business_Process_Parameters, such as Submit_Job_Profile) is refused unless it sends Auto_Complete false. |

## Writes that failed their read-back (TB-015)

`python3 -m tb.readback <runs store> [--since YYYY-MM-DD] [--ledger <records.json>] [--out <dir>]` lists every write
whose read-back differed from what was sent: the object, when, each field as written and as read back, and why it
matters. Values come from the fetched runs' sealed reports; `--ledger` takes an export of the live
`tenant_write_records` tool (owner role, `all_people`, `event_type: tenant_write.verify_failed`, `since` the review's start, `limit: 200`; at most 200 come back, so a full page means a shorter period is needed) and marks each failure
recorded or missing in the write ledger, and lists ledger failures whose run was never fetched. The output holds tenant
values, so it stays in the private store; the command prints counts only, which is what the status page shows.

## Write ledger (TB-014)

Every apply also appends its run ledger to the site's write ledger (SEC-025), so one store holds every write to the
tenant. The last step of `tenant-build.yml`, after the sealed upload, runs `python3 -m tb.ledger_post`, which reads the `ledger.jsonl` this job
wrote (never a file from the handoff) and posts it to the Worker's `POST /api/tb-ledger` with the job's GitHub OIDC
token: only `tenant-build.yml` on main can call it, and no secret is involved. The Worker keeps only known fields
(event, operation, the record's reference id, outcome, hashes), records the integration system user's owner as the
actor, and skips a repost of the same run attempt. A failed post leaves a warning and "ledger not recorded" in the
run summary and never changes the run's result.

## Build order (TB-013)

Packages and steps follow Workday's own build sequence. Each step in `packages/catalogue.json` names the Workday
implementation types it loads (`implementation_types`, names only), and `tb/sequence.py` checks the menu against two
private inputs read from the tenant: the implementation types' precedence rules (read by API with
`capture/requests/0032-tb013-implementation-types.json`; a rule that loops binds neither way) and the implementation
suites' task order (the source of the Tenant Build Sequence report). A precedence rule is hard; a suite order counts
only when every suite holding both types disagrees. Where the menu differs on purpose, `sequence_exceptions` says why.
Neither input is committed: both stay in the private store.

```
python3 -m tb.sequence --types <capture run dir> --suite <implementation tasks csv>   # from tenantbuild/
```

## Run against the demo tenant

Ready today: `foundation` (locations, cost centres, location hierarchy, supervisory organisations) and `jobs` (job families, job family groups, job profiles) through the API;
`hr_core` workers as an EIB file and `security` as a guided checklist, both read back (see below).

The integration user needs Get and Put on the domain behind each operation (locations: Location; organisations: Organization Update Integration; jobs: Job
Information), and the API client needs the matching functional areas in its scope (Organizations and Roles; Jobs &
Positions; Integration for `Get_References`). A missing one shows as "The task submitted is not authorized".

Runs happen in GitHub Actions with the migration pipeline's credentials, because a cloud session has no tenant
credentials. Push a new file under `requests/` on a branch that is not main. Two workflows run (SEC-032):

1. `tenant-build-request` runs the branch's code with no credentials: it finds the request, runs the offline tests
   and hands the request file over.
2. `tenant-build` then runs from main's workflow and main's code (client, `ops.json`, `demo_tenants`, the SEC-002
   rules) with the credentials, on that request only. So new object code, new writes, templates, packages and data CSVs
   are used live only after they merge, and a branch can't change the guard. Use the `tenant-build` run's id with `fetch_run.sh`.

```json
{"command": "plan", "tenant": "<fingerprint>", "package": "foundation", "steps": ["locations"]}
{"command": "apply", "apply": true, "tenant": "<fingerprint>", "package": "foundation", "steps": ["locations"], "max_writes": 10}
```

`tenant` is the first 12 hex characters of sha256 of the tenant name, so a request can only run against the tenant it
names, and the name never appears in the public repo. The output (plan, requests, read-backs, ledger) holds tenant
records, so the workflow seals it before upload. `tenantbuild/fetch_run.sh <run_id> <store>` unseals it into the
private project store (`/mnt/project-files/tenant-build/runs/`).

## Dry run of an industry solution (IND-016)

```json
{"command": "dryrun", "tenant": "<fingerprint>", "solution": "saas"}
```

`tb/dryrun.py` takes every load file of `industry/solutions/<solution>/` in the solution's build order and reports
each as **would load** (Tenant Build has a ready api step for it: the rows are read through the step's template and
planned against what the tenant holds now, with the same plan code an apply uses), **would fail** (rows the template
rejects or the plan blocks, each with its reason) or **not supported yet** (a guided or eib step a person does, a step
that is only planned, or no step). `"components": [...]` narrows it. A draft write (a business process that waits on
people) is planned as created and carries a warning that an apply needs `confirm_drafts`.

It only reads: the client is made with `apply` false, which refuses any write before a byte is sent, `dryrun` refuses
`"apply": true` (here and in the handoff check), and each object is read once however many files load it. Solution
files are read only from their own folder by the names `solution.json` lists; they are fictional, in our own words.
A real load is a separate `plan`/`apply` request per package and needs the owner's go-ahead on a decision card. The
sealed output holds `report.json` and `summary.md`.

## Organisations (TB-007)

One template, `organization`, loads the location hierarchy, cost centres and supervisory organisations through
`Add_Update_Organization` (its request element is `Organization_Add_Update`, listed as `request_element` on
`ops.json` so the client's one-request guard accepts it). Each row names its superior by organisation ID.

- Rows load parent first, whatever their order in the file. A row is rejected, with the reason, when its superior is
  neither in the file nor in the tenant, is of another type, is itself rejected, or the rows form a loop.
- Organisations are created with no manager: a manager is a role assignment, human_only under SEC-002. The read-back
  checks name, type, subtype, superior, code, primary location and that there is still no manager. An existing
  organisation that has a manager is reported as a warning and not rewritten.
- An existing organisation is changed only when the request lists its ID in `update_existing`, never when it has a
  manager, and never moved under a new superior: those are reorganisations people make in Workday. Each step loads one
  type (`fixed` on the catalogue step). The live MCP server refuses this operation (`tenant_build_only`): only this
  fixed builder sends it, never free-form XML.
- Workday needs a staffing model (job or position management) to create a supervisory organisation and never lets
  it change. The `Staffing model` column (default Job management) is sent only when a supervisory organisation is
  created; an existing one whose model differs is refused.
- Companies (`Put_Company_Organization`) stay planned.

## Steps a person does: EIB files and guided checklists (TB-008)

Some steps are `human_only` under SEC-002, so Tenant Build prepares them and a person does them in Workday. It still
reads the tenant afterwards to confirm each row landed.

**`eib` steps** (ready: `hr_core` workers). The simplified template becomes an EIB spreadsheet a person loads:

```bash
cd tenantbuild && python3 -m tb.cli eib worker demo/hr_core/workers.csv /tmp/hire.xlsx
```

The worker template has 12 plain columns (employee ID, names, name country, hire date and reason, supervisory
organisation, optional position, job profile, location, employee type, time type). The workbook has an Instructions
sheet and a Hire Employee sheet: five header rows (area, label, required, type, element path) and one row per worker
from row 6, keyed by the Spreadsheet Key in column A. Workday's own template for a web service is generated in the
tenant (Create EIB, then Generate Spreadsheet Template), so the person checks its columns against row 5 and pastes the
rows in. Every row is also built as the Hire_Employee request it stands for and checked offline against Workday's
schema (the Staffing Hire_Employee slice, fetched at run time like every other schema).
Auto Complete is N: the hire goes through the tenant's own approvals. Contact details and pay load later, separately.

Read-back: push a plan request for the step. It reads each Employee_ID (one per call, because Workday faults a whole
request when any ID in it does not exist yet) and reports each row as `landed`, `differs` (with the fields) or
`missing`. It reads as of the hire date when that is in the future, and counts only supervisory organisations
where Workday gives the type. It never writes, under plan or apply. Missing is normal before the file is loaded; add
`"expect_loaded": true` to make it fail the run. The supervisory organisation passes when the worker belongs to it.
The workers file names supervisory organisations (`TB_SUP_*`), so load those first (TB-007).

```json
{"command": "plan", "tenant": "<fingerprint>", "package": "hr_core", "steps": ["workers"], "expect_loaded": true}
```

**`guided` steps** (ready: `security` groups, domain policies, activation). Workday has no web service to create
security groups or change domain policies, so the templates become a checklist of the exact Workday tasks:

```bash
cd tenantbuild && python3 -m tb.cli guided security /tmp/security        # checklist.md, capture-request.json, rejects.json
```

The checklist runs Maintain Assignable Roles (for role-based groups), Create Security Group per group, Maintain
Permissions for Security Group per group (Report/Task and Integration permissions per domain), then Activate Pending
Security Policy Changes. Members and role assignments are left out on purpose: they are personal and human_only.
Rows the builder can't turn into safe steps are rejected with the reason: a role-based group with no role, a role on
another type, a permission row that gives no access (removing access is a separate change), or a name with a quote.

Read-back: push `capture-request.json` as a new file in `capture/requests/` (WQL, GET only, through the existing
capture workflow), fetch it with `capture/fetch_artifact.sh`, then

```bash
cd tenantbuild && python3 -m tb.cli verify-guided security <store>/bulk/<capture run id>
```

It reports each group (`done`, or `differs` on type, role or inactive, or `missing`) and each domain permission
(`done` when the group holds that access and the domain's policy is enabled). It has not yet been shown whether WQL
shows a permission before Activate Pending Security Policy Changes runs, so the activation step is always reported as
`unconfirmed` and listed under `needs_person`: the person who activated confirms it.
It reads `allSecurityGroups` (displayID, type, inactive, assignableRole) and `domainSecurityPolicies` (the four
group lists: modify, view only, put, get only). Both were checked on the demo tenant on 2026-12-02: the demo groups
read as missing, and the Get and Put on Job Information granted (and activated) that morning read as done.

Real customer files for the offline commands go in `tenantbuild/local/`, which git ignores. Data paths must stay
inside `tenantbuild/`, and nothing customer-specific may be committed.

## Customer data, batches and the menu page (TB-011)

Demo files in `demo/` are fictional. A customer's file is sealed to the input key and only the ciphertext is
committed, under `inputs/` (`python3 -m tb.cli seal-input`, see `inputs/README.md`). A request names it per step
(`"data": {"locations": "inputs/0012-locations.csv.cms"}`) and the run opens it in memory with the `TB_INPUT_KEY`
secret, then plans and applies it exactly as a demo file. Plain data files are accepted only from `demo/`,
`tests/fixtures/` (both fictional) and `local/` (git ignores it). For a sealed input the public log says only how
each step went, never a count.

A large file loads over several runs: `"batch": {"size": 200, "number": 1}` plans only that slice of the rows,
taken after parents are ordered first, so a parent never waits for a later batch. Each run reads what the tenant
holds, so rows an earlier batch loaded show as `same`.

`python3 -m tb.cli menu <runs dir> <out.html>` writes the package menu page from the unsealed runs in the private
store: every package and step with its method and status, the last run per step and its counts, and a form that
builds request files for the steps a person ticks. It describes the tenant, so it is written outside the repository.

## Report library (TB-009)

Each package names a report pack in `packages/catalogue.json`. A pack lists its report definition files,
`reports/<pack>/<report>.json`, in the engine's `report_definition.yaml` shape: report name (`TB_<Name>`), type
Advanced, web service on, primary business object, data source, prompts, and columns of XML alias, field,
`catalog` (table.column in the reporting catalog, `data/columns.parquet`), path, reference field and the domain that
secures it. Each definition also says which package steps it `proves`. `tests/test_reports.py` checks every field,
domain and reference flag against the catalog. Data source names come from Workday's delivered data source list.

Workday has no web service that creates a custom report, so a person builds them (the tenant health RaaS reports were
built the same way), then the read-only capture workflow calls each one:

```
python3 -m tb.cli reports foundation_reports <dir>      # checklist.md (what to type, in order) + capture-request.json
# build the reports in Workday from checklist.md, then push capture-request.json as capture/requests/NNNN-*.json
python3 -m tb.cli verify-reports foundation_reports <capture run dir> <private store>/report-check.json
```

The capture request names the owner as `{{tenant:report_owner}}`; `capture/bulk.py` fills it from the
`WORKDAY_REPORT_OWNER` secret of the `tenant-write` environment (or a `WORKDAY_REPORT_OWNER` key of the
`MIGRATE_SETTINGS` secret), so no user name sits in the repository, and refuses the item when the setting is missing or the path is anything but `owner/Report_Name`.
`verify-reports` records, per report, its status (`ok`, `empty`, `error`, `not_run`), row count and the XML aliases no
row carried (RaaS leaves blank values out, so those are for a person to look at, not a failure). It writes counts and
column names only, never a row, and refuses an output path inside the repository.

Every report starts with Workday ID, so each object it returns is named. The domain on each column is the one the
checklist asks the integration user to hold, so it is the narrow reporting domain (Public Reporting Items, a Worker
Data domain, Security Configuration and so on), never a vendor service, development or payroll domain that happens to
cover the same field; the test checks that.

## Offline

```bash
python3 -m pytest -q tenantbuild/tests
cd tenantbuild && python3 -m tb.cli template location      # blank CSV + guide
cd tenantbuild && python3 -m tb.cli check location my.csv  # validate a filled CSV, no tenant needed
```

## Rules

- Preview before every write; the plan lists create, update, same, blocked and rejected rows with reasons.
- A create is sent with `Add_Only=true`. An update that would clear data the template does not carry (for a location:
  email, phone, coordinates, superior location, hierarchy, extra address parts, because Put_Location sends the whole
  record and replaces Contact_Data; for a job family: its job profiles; for a job profile: pay rates, classifications,
  qualifications, exempt and insider data, description) is blocked unless the run sets `allow_unowned_replace`.
- Steps run in catalogue order: the jobs package loads job families, then job family groups (which list families),
  then job profiles (which name their family). A reference the tenant has not shown yet is a plan warning, not a block.
- A `draft_only` write (Auto_Complete false) opens a business process that waits on people, and a rerun can't see it
  until they finish, so the plan blocks it unless the request lists the key in `confirm_drafts` (check Workday for an
  in-progress event first). Its read-back is reported as `awaiting_process`, not as a failure.
- Effective dates are sent but not compared: Workday's Get operations report the as-of date of the read.
- A failed write or a read-back that does not match stops the step; later rows are not sent.
- The workflow runs the offline tests before any tenant call, and the public log gets only statuses and counts.
- Writes are never retried. A rerun re-reads the tenant and re-plans, so a second run of the same file writes nothing.
- Every write is read back and compared field by field; a mismatch fails the run.
- Pay, invoice, payment, hire, compensation, security group and role assignment writes are `human_only` (SEC-002):
  those steps use `eib` or `guided` and a person does them.
- No tenant data in the repo: demo data is fictional, requests carry a fingerprint, outputs are sealed.

## Before and after (TB-010)

An apply reads every record of each object the package loads before its first write and again after its last
(`tb/beforeafter.py`, called by the runner; plans read nothing extra). The sealed output gets `capture_before.json`
and `capture_after.json` (one hash per record, not the records) and `before_after.json`. For each object,
`before_after.json` holds:
- the count before and after;
- the keys the run added (only keys it actually sent and Workday accepted, not every key in the file);
- the keys it changed, with the fields that changed, including fields the run does not own (`_unowned`);
- the keys whose only change is a figure that follows from the package's own writes (a knock-on, such as the
  number of job profiles in a family);
- the keys changed during the run by anything else, including rows of the file that were rejected, blocked or
  never sent;
- the keys that are gone;
- the before and after fields of those records only, and when each read was made.

Each kind says why it matters and what to do. `report.json` carries only the counts. The comparison's page reads
count against the request's `max_reads` (default 200); when they would pass it, or with `"before_after": false`,
the comparison is skipped and recorded, and the apply runs exactly as it would without it. A capture that fails is
recorded the same way and never changes the run's result or a write. Nothing from the comparison goes to the public
job log.

The health score is added offline, once the run is fetched into the private store and a TH-018 capture of the tenant
has been taken after it (and, for the difference, one from before):

```
python3 -m tb.beforeafter score <run dir> --after <capture store> [--before <capture store>] [--as-of D]
python3 -m tb.beforeafter page <run dir> > before_after.html     # private: it holds tenant records
```

`score` records the TH-003 offline score after the package and, given a before store, every health check whose
status got worse, with the catalogue's why and next step. It flags an after store captured (even partly) before the
run's last read, and a before store captured after its first read, and exits 1 when either happens or nothing was
scored. `beforeafter_sample.html` is the page for a made-up run
(`python3 -m tb.beforeafter page --sample`).
