# Microsoft Fabric target (FAB-001, FAB-002)

Turns a staging run (see `staging/README.md`) into a Fabric workspace: a lakehouse, a notebook that loads it and a
Power BI semantic model whose roles come from the core access model. Everything here is generated from the data
model and deployed by API, so a new staging run or a schema change rebuilds the same way.

```
staging run (Parquet + manifest)
   -> Files/staging/<run_id>/            bronze-as-delivered, in OneLake
   -> core_<table> Delta tables           silver: the blueprint tables, unchanged
   -> dim_* / fact_* / sec_*              gold: fabric/gold/*.sql
   -> Workforce semantic model            Direct Lake on OneLake, roles from role_definition + role_class_grant
```

## Files

| Path | What |
|---|---|
| `gold/NN_<table>.sql` | Gold tables, in SQL that runs in both Spark SQL and DuckDB. `{{date_add(d, n)}}` and `{{json_text(col, key)}}` are the dialect macros. |
| `model/columns.csv` | Every gold column: its source column (for the sensitivity class), whether it is hidden, a description. |
| `model/relationships.csv`, `model/measures.csv` | Model relationships and DAX measures. |
| `build.py` | Runs the gold SQL in DuckDB on a staging run, checks lineage and classes, writes `workspace/` and `out/`. |
| `workspace/` | **Generated.** fabric-cicd repository: `WorkdayLakehouse.Lakehouse`, `LoadStaging.Notebook`, `Workforce.SemanticModel` (TMDL), `parameter.yml`. |
| `out/model.json`, `out/lineage.csv` | **Generated.** Tables, columns, classes, row counts on the fixture, and what each role can see. |
| `model/report.json` | The Workforce report's pages and visuals (FAB-003): fields as `table[column]` or `table[Measure]`. |
| `workspace/Workforce.Report` | **Generated.** The report as a Power BI project report (PBIR), bound to the model by `../Workforce.SemanticModel`, which fabric-cicd swaps for the published model's id. |
| `out/report.json` | **Generated.** The report's fields, the roles that can use it (`audience`) and what each other role cannot see (`not_for`). |
| `gold/psa/`, `model/psa/` | The PSA model's gold SQL and lists (FAB-005); generated into `workspace/PSA.SemanticModel`, `out/psa/`. |
| `gold/finance/`, `model/finance/` | The Finance model's gold SQL and column, relationship and measure lists (FAB-004). |
| `workspace/Finance.SemanticModel`, `out/finance/` | **Generated.** The Finance model and its tables, classes and roles. |
| `deploy.py` | Publish with fabric-cicd, upload the run to OneLake, run the notebook, refresh the model. REST only. |

## Security

- **Columns (object-level security)**: each core role becomes a Power BI role. A column whose class (from
  `security/sensitivity/register.csv`, via `model/columns.csv`) the role is not granted in `role_class_grant` gets
  `columnPermission = none`; a table with nothing visible gets `metadataPermission: none`. Opaque `_id` keys stay so
  relationships work; the build fails if a role would hide any other column a relationship uses. Measures that use a hidden column are hidden with it.
- **Rows (row-level security)**: `gold/11_sec_scope.sql` mirrors `core_access_chain` (whoever holds a position holds
  its role assignments; scopes self, org, org_subtree, all) for `LOWER(USERPRINCIPALNAME())` and the role. Every
  table that names a person has its own filter, and the build refuses one without (see "History and leavers"
  below): the current row (`dim_worker_current`) for the people in scope today, the facts by person and month.
  `all_staff` has no row filter: it is the directory, with everything but internal columns hidden.
- **As of the run**: current assignments and role grants are judged on the run's `as_of` date, so a grant that ends
  after a load still applies until the next load. Reload at least daily where that matters.
- **The lakehouse is locked (FAB-008, SEC-041)**: `out/onelake_roles.json` holds no OneLake data access role (so no
  DefaultReader either). Each deploy applies it right after the lakehouse is published and before any data is uploaded,
  reads the whole set back (every page, 200 only) and fails on any difference, then checks it again at the end.
- **Workspace roles**: no Viewers and no groups at all, because workspace roles override model security and a group
  hides who is in it. Above Viewer only the deploy app and the Entra object ids in the `fabric` environment secret
  `FABRIC_ADMIN_OBJECT_IDS`. Deploy checks this before loading, after the lock and at the end, and prints counts only.
  Readers get item-level Read on their model only, through their role's group (FAB-007), never the lakehouse or its SQL endpoint.
- **Model shares (N6)**: at the end of each deploy the Power BI API lists everyone with access to the Workforce model
  (`GET groups/{ws}/datasets/{id}/users`). Anyone who is not one of the checked workspace role holders (matched by
  UPN for people, app id for apps) fails the deploy, and so does any group. A failed or malformed read fails too.
  Until FAB-007 the model has no readers, so the list holds only the admin and the app.
  The check runs on every semantic model in the workspace. Sharing the Workforce report also grants Read on its
  model, so report shares show up in that list too.
- **Who holds what** (from the allow-list, counts only): Admin, 1 named admin; Member, the deploy app "Workday Fabric
  Deploy" (Member because only Admin or Member may manage OneLake security); Viewer, none.
- **Portal-only settings** (no API to set or read them; re-check after any change to the endpoint):
  - SQL analytics endpoint data access mode = **User's identity** (OneLake security for tables). Set 2026-12-02.
    In this mode the endpoint applies OneLake security, so with no roles a non-admin reads no table through SQL.
  - OneLake security is on for WorkdayLakehouse (Manage OneLake security shows the roles page). Checked 2026-12-02.
  - Item-level shares on the lakehouse or endpoint: none. Fabric has no non-admin API to list them, so this is a
    portal audit (Lakehouse > Manage permissions) until FAB-007 adds one.
- **Readers get no SQL or OneLake access (FAB-009, SEC-041 decision A, Security ruling 2026-12-03)**: the model's
  generated RLS and OLS are the only way a reader reaches data. The SQL analytics endpoint stays in User identity
  mode with no OneLake roles, so a reader who holds item Read sees no table, column or file. Every deploy:
  - reads every item's permissions through the Fabric admin API and fails on a group, on anyone without a checked
    workspace role, or on the probe reader holding more than Read (ReadData, ReadAll, Reshare, Build) or holding
    anything beyond the lakehouse and its endpoint (`check_item_access`);
  - runs `fabric/probe.py` as a real reader app: it must see the lakehouse item (positive control), then every table
    folder over OneLake and every table over the endpoint (`INFORMATION_SCHEMA` and `SELECT TOP 1`) must give
    nothing. Any row, column name or file fails the run.
  - Known limits, seen live (run 47452074677): the reader's SQL **login is accepted** (item Read grants connect), so
    the SQL protection rests on every `SELECT` being refused, which the probe checks table by table. The endpoint
    also lists one system view to every login, `sys.dm_db_external_tables_log_status`; the probe excludes that exact
    name from the metadata check and instead requires it to refuse the reader or return no rows (`SYSTEM_VIEWS`).
    Right after a load the endpoint may drop sessions or report metadata sync (3961); the probe retries the SQL
    part up to 6 times and then fails closed.
  The endpoint's identity mode has no API, so the probe's outcome is the check: if someone switches it, the probe
  catches any access that results.
- **Analyst SQL is a later, separate change (decision B), never a portal switch.** Do not switch the endpoint to
  Delegated mode by hand. SQL access for analysts comes back only with its own Security review, a generated T-SQL
  security policy (views only, predicate on the signed-in user joined to `sec_scope`) with a drift check, grants on
  views only, and a leak test equal to the model's.
- **Paths the share check can't see** (tenant settings, set once by a Fabric admin; no API reads them for us):
  - *Publish to web*: an embed code makes a report public without adding a dataset user. Keep the tenant setting
    "Publish to web" off, or limited to an empty group.
  - *Organization-wide links* ("People in your organization") may not show as a named dataset user. Turn that link
    type off in the tenant sharing settings, or prove on the demo tenant that such a link appears in the users list
    and make `check_model_shares` refuse it.
- **Role members are set by the deploy (FAB-007)**, never in the portal. The `fabric` environment secret
  `FABRIC_ROLE_GROUPS` (a secret, because group ids and addresses identify the tenant) maps each model's roles to one
  mail-enabled Entra security group: `{"Workforce": {"manager": {"id": "<group object id>", "email": "<group
  address>"}}, "Finance": {...}}`. The deploy writes `member '<address>' = group` into a copy of the role's TMDL
  (the committed files never hold members), publishes, then gives each group Read on its own model only. The share
  and item checks accept exactly those groups with exactly Read on their own model; any other group, or a role group
  with Build or Reshare, or on the lakehouse or a report, still fails. Unset: no members, as before.
  - **One role per model**: Power BI refuses a viewer who gets row security from one role and column security from
    another, so the deploy fails if one group is mapped to two roles of the same model. The same group may hold
    roles in different models. Keep a person in one group per model too (Entra does not tell us who is in a group).
  - Groups must be mail-enabled: Power BI takes a TMDL group member by its address.
  - **Granting is idempotent**: a group already holding Read is left alone on a rerun. A group with more than Read
    is never downgraded by the deploy; the share check fails the run and a person removes it.
  - **Revoking**: take the role out of `FABRIC_ROLE_GROUPS` and redeploy (the member line goes), then remove the
    group's Read in the portal (model > Manage permissions). The deploy never deletes a share.
  - **Not covered yet**: Read on the model does not open the Workforce *report*; readers need the report shared
    through an org app (to be designed, and the item check must then accept it). The deploy does not yet read role
    members back after publishing, and the Direct Lake model's identity (fixed identity, so RLS applies) is checked
    only on the design page, not by the deploy. Until both are automated, check them by hand after the first live
    member deploy. Also check there that Power BI accepts a role's row filter on `dim_worker[employment_id]` while
    the same role hides that column (public-only roles such as `billing_admin`); the publish fails loudly if not.
- **Relationships carry filters through hidden keys**: where a role cannot read either key of a relationship, the
  table at the far end (a leaf, never a filtered or chain table) is hidden whole. In the Workforce model
  `all_staff` sees names and the org, job, location and company lists, with nothing that places a person in one. Each role's scope table shows only that role's own rows (Power BI unions a
  viewer's roles, which is one more reason a viewer holds one role per model). PSA `project_manager` therefore sees
  hours per project but not who booked them: the worker key is employment class, which core does not give that role.
- **Every column is secured by its class, keys included** (third review of FAB-007/010): a key such as
  `manager_employment_id` is an employment-class column, so a role without that class cannot read it. A table whose
  every column is hidden is hidden whole, unless it sits on a relationship chain (hiding a chain table breaks the
  model); then its columns are hidden one by one. The persona leak test (FAB-010) reads the generated role files,
  not the role's intended classes, so a column left readable by mistake fails it.
- **Limits** (checked on first deploy, see the design page): Sign-in names must equal `person.work_email`.

## History and leavers: the dated row scope (FAB-012)

A manager or HR partner sees a person **for the time that person sat in the org the viewer's role covers**, and for
no other time. So leavers and past team members stay in their history, and nobody learns what happened to a person
after they left the team.

- **Whose rows**: history is cut into one row per assignment slice per month, up to the run date. Each row belongs
  to the slice's own supervisory org (and to the cost centre, company and other org memberships held on the last
  day the row covers). A mover's rows up to the day of the move are the old manager's and the rows from it the new
  manager's, also inside the month of the move; neither sees a row of the other side. Nothing dated after the run
  date is in the model: a future-dated transfer shows to nobody new, a slice still running on the run date has a
  blank end, and an end date that has not passed is not carried.
- **Whose view**: the viewer's side is *today's*: who holds which position and role assignment on the run date, and
  today's org tree (core keeps no history of the tree). A manager who takes over an org sees its past months, its
  earlier leavers included; a manager who gives an org up sees none of it any more.
- **Tables**: `sec_scope_month` holds the viewer, role, assignment slice and month pairs, as one number
  (`slice_month_key`). `fact_assignment`, `fact_worker_event` (one row per hire and per leaver, tied to the slice
  the person started in or left from) and `fact_leave_request` (one row per assignment row the leave runs through) carry
  the same key and are filtered to it. A grant that
  is not tied to an org (self, all: `sec_scope.full_history`) keeps every month, so HR admin and each person's own
  record are unchanged.
- **Leave**: leave shows to the manager of the team it was taken in. Leave is cut at every move and every month end, so each part
  carries the key of the assignment row it was taken in and a viewer sees the days taken while the person sat in
  their scope and no date beyond them. Days are shared out by calendar days and the parts add up to the request.
  A transfer or an end date still to come cuts nothing: leave still to come stays whole on the row held on the run
  date, so today's manager sees it. Days dated when the person holds no assignment (after they left, or in a gap)
  are kept on one more row with no slice, which nobody with an org grant sees.
- **Nothing current leaks**: `dim_worker` holds identity only (name, numbers, hire dates) and is shown for anyone in
  either scope. Status, end date, date of birth and legal sex, and the current job, org, location, manager, FTE and
  company are in `dim_worker_current`, which a role sees only for people in its scope today (so an HR partner reads
  statutory details of current people only). A leaver's end date reaches their manager as the leave event, with the
  job, org and location they left from. The model holds no termination reason, rehire eligibility, final pay or
  settlement, for any role.
- **24 months**: a leaver whose end date is 24 months or more before the run date is no longer shown person by
  person under an org grant (manager and HR partner alike, the stricter reading, until SEC-011 sets the retention
  schedule); HR admin keeps them. They are still counted in headcount: `sec_hidden_month` holds, per viewer, how
  many such people were in scope, and the Headcount measure adds them to a month's total when no org, job, location
  or person slices it. Total FTE, Hires and Leavers count only the people a viewer can see.
- **Small numbers**: a viewer can count the people they do see, so a total gives the hidden part away. As in core
  (SEC-010, SEC-050), counts of people the viewer can list are not suppressed; the hidden part is coarsened until
  it cannot point at a person or a month. It is **one number per calendar year**: the smallest month-end count of
  hidden people in any month of that year, rounded **down to a multiple of five**, carried by every month of the
  year, and stored only where it is five or more. So one to four hidden people leave no trace, no month-on-month
  change of hidden people ever shows, and a step can fall only between two years, in fives. No hires, leavers or
  FTE of hidden people are stored: an event count would date a person, and an FTE average would give the true
  count away. **Totals for months more than 24 months back are therefore lower bounds.** What is still shown: that
  the year's smallest hidden count is in a given band of five. Whether that residue is acceptable is a Security
  call; the stricter alternative is to drop the hidden count and caption older months as leaving out leavers past
  retention.
- **The helper table** `scope_month_base` (every pair, with the 24-month flag) is a lakehouse table only. It is never
  in a semantic model, because it lists people a viewer may no longer see; the lakehouse stays admin-only and the
  reader probe (FAB-009) covers it like any other table.
- **Dimension tables**: every fact now points straight at org, job, location and company, so these four tables are
  no longer hidden from `all_staff` and `project_manager`. They hold reference data of class public or internal
  and nothing links them to a person for those roles (every table that could is hidden from them).
- **Tests** (`tests/test_dated_scope.py`): the whole scope is worked out a second time in Postgres on the core
  fixture and must match pair for pair; the seed's leaver, its mid-month mover (from both managers' side), a manager
  who took an org over and one who gave it up (`staging/fixture/extra.sql`), the leaver past 24 months and the
  future-dated transfer are checked row by row under the role's own filters; a made-up company covers a hire and a
  move in one month, a mover who later leaves, leave before and after a move, leave after the end date and leave
  still to come, leave that runs through a move, a month end, a past end date and an end date still to come, with the parts adding up to each request; the yearly rounding is checked on
  made-up counts; the month rows must add up to the unsplit history. Core has no dated scope and denies these people today, so the persona leak test (FAB-010)
  keeps comparing today's scope with core and leaves the dated part to this file.
- **Known limits**:
  - A change of cost centre or company inside a month, with no change of assignment, moves the whole row to the
    membership held on its last day.
  - The 24-month line is the employment's end date for every viewer. A person who moved from team A to team B and
    later left drops out of A's history 24 months after leaving B, so a manager of A who watched every load could
    work out that end date, two years late.
  - A hire dated before the person's first loaded assignment is tied to that first assignment, so a manager can
    count a hire in a month for which the person has no headcount row. A person with no assignment at all has a
    hire event only a grant over everyone sees.
  - The dated scope applies to every role with an org grant, not only manager and HR partner. An org-scoped
    `project_manager` reads names only, which `all_staff` reads for everyone.
  - Current status, time type and FTE (`dim_worker_current`) do not slice the facts: the facts carry their own
    job, org, location, time type and FTE for each month.
  - Leave days are shared out over the parts by calendar days, while core counts working days, so the days of one
    part are approximate (the request total is exact). A request has one row per part: count requests with a
    distinct count of `leave_request_id`.
  - Months come from `dim_date` (2015-01-01 to 2028-09-08): the build fails for a run date outside it, and history
    before 2015 starts in January 2015.
- **To check on the first deploy** (it cannot be run outside Fabric): that the row filters perform on a Direct
  Lake fact table at this size (about 120 scope rows per person in a viewer's tree for ten years of history);
  that `ISCROSSFILTERED` in Headcount is not set by row security alone (if it were, the hidden part would simply
  never be added: an undercount, not a leak); and that Power BI accepts the four dimension tables being visible
  to `all_staff` and `project_manager` while every table related to them is hidden from those roles.

## Persona leak test (FAB-010)

`tests/test_leak_parity.py` signs in to the core fixture database as one holder of every Workforce role and asks core
itself (`explain_access`, the function the core leak suite checks) what that person may read about themselves, a
person inside the role's Fabric row scope today and one outside it (and outside its dated scope), class by class. The generated Fabric role must show
nothing core denies (an extra row or column fails, naming persona, role, target and class) and must show everything
core grants through that same role. CI runs it in the `fabric` workflow on every change to `fabric/`, `staging/`,
`blueprint/core` or the register, so a deploy from main has passed it. The SQL endpoint and OneLake are covered live,
as a real reader, by the probe (FAB-009). Limit: the model's roles are checked as generated, not by querying the
deployed model as each persona; that needs persona accounts in the role groups (FAB-007).

## Finance model (FAB-004)

A second semantic model, **Finance**, on the same lakehouse: `gold/finance/*.sql` and `model/finance/*.csv`, written to
`workspace/Finance.SemanticModel` and `out/finance/`. Tables: companies, the chart of accounts, fiscal periods with their
close status, posted journal lines and a trial balance per company, period and account. The trial balance is summed
from the journal lines in gold, never copied from the source's derived `trial_balance`; `tests/test_finance_model.py`
checks it equals both the journal lines and the source's table on the fixture.

Security, generated from the core access model like Workforce:
- **Roles**: only core roles whose `area` is `finance` (today `invoice_approver` and `revenue_accountant`). A viewer
  who holds no finance role is in no role of this model and sees nothing (default deny). HR roles are not in it.
- **Columns**: finance tables are business data (class `internal`), which a finance role reads; a column of any higher
  class still follows the role's core class grants.
- **Rows**: every table with a `company_id` is filtered to the companies in `fin_sec_scope` for the signed-in person
  and that role. `fin_sec_scope` follows the role assignment's scope: `all` gives every company; as in core's
  `fin_controls_company`, only a company-type org unit gives a company, so `org` gives the unit's company when the unit
  is a company and `org_subtree` every company-type unit at or below it. A supervisory org, cost centre or team gives
  none. The chart of accounts (`fin_dim_ledger_account`, one for all companies) is the only table without a company;
  the build refuses any other table without `company_id`, and refuses a Finance model with no roles (Power BI would
  show every row).
- **Cost centres (FAB-011)**: a grant on a cost-centre org unit (`org`), or on a unit with cost centres below it
  (`org_subtree`), adds a `fin_sec_scope` row with that `cost_center_id` (the org unit). Such a row shows only the
  journal lines whose cost_center dimension value points at that org unit (matched through `dimension_value.org_unit_id`,
  never by code), in that company, plus the company's dimension rows. Every other table, the trial balance and any
  future fact included, needs a whole-company grant: the `'*'` filter in `MODELS` denies cost-centre rows by default. A company row shows everything of the company. Projects: the PSA model's rows
  follow who runs the project (FAB-005).
- **The one rule not from `role_class_grant`**: core grants classes of person data; finance tables are business data
  (`internal`), so a finance-area role reads them (`MODELS[...]['reads']` in `build.py`). For Security review.
- **Every run needs every area**: the notebook stops if a model's area (finance, psa) is missing from the run, so an
  earlier run's tables and row scope are never left behind.
- The staging fixture adds the finance seed's company to core (same id, as in one database), three journals, an
  invoice approver over that company and a revenue accountant over an empty company, who sees no company's rows.

## PSA model (FAB-005)

A third semantic model, **PSA**: `gold/psa/*.sql` and `model/psa/*.csv`, written to `workspace/PSA.SemanticModel` and
`out/psa/`. Tables: projects, the people who booked time (name only), hours by project, person and month from the
project ledger's time transactions, with billable hours and the actual cost. `tests/test_psa_model.py` checks the
hours equal the approved time entries person by person and month.

- **Roles**: only core roles whose `area` is `psa`. Columns follow the core class grants alone: `project_manager`
  reads `internal` (hours, projects), never `cost_amount` (class `compensation`), so the Actual cost measure is hidden
  from it. `billing_admin` holds no grant and no project scope, so it sees no PSA table.
- **Rows**: `psa_dim_project` and `psa_fact_hours` are filtered to `psa_sec_scope`, which mirrors `runs_project` in PSA
  migration 0010: the project's manager, a resource manager (every project) and a holder of the core
  `project_manager` role whose scope reaches the project's org. Every PSA row sits under the `project_manager` Power
  BI role, so its Entra group (FAB-007) must hold project managers named on projects and resource managers too, not
  only holders of the core role. The name list `psa_dim_worker` is the one shared table: names are class `internal`,
  which core's implicit `all_staff` role reads for everyone. Fabric roles do not merge implicit roles, so
  `billing_admin` does not get the names here (errs closed).

## Workforce report (FAB-003)

Four pages on the Workforce model: headcount and FTE (cards, a monthly trend, by organization), hires and leavers
(by month and job family), leave (by month, plan and organization), and headcount by location, job family and
management level. `build.py` writes it from `model/report.json` and refuses a field that is not in the model, a column
hidden from report authors, a visual type it does not know, or a visual off the page.

Rows follow the viewer's role: the report has no filters of its own, so a manager's numbers cover only their own org
tree, month by month (the dated row scope above; `tests/test_report.py` checks it on the fixture). Headcount by
organization, job or location uses the person's org, job and location in that month, not today's.
Columns: Power BI hides a measure that reads a column the role cannot see, and a visual built on it shows an error,
so the report's **audience** is the roles that see every field it uses (today `employee_self`, `hr_admin`,
`hr_partner` and `manager`). `out/report.json` lists them and what every other role is missing. Share the report
only with the audience's groups (FAB-007). Note that `employee_self` holds every worker, so it is a group of its own:
give a manager one role in this model, never `manager` and `employee_self` together.

Time axes use `dim_date[month_start]`, sorted oldest first, and Headcount and FTE are blank for months after today.
Managers and HR partners see leavers and the full monthly trend of their tree (FAB-012, above). The deploy publishes it with the model: add `Report` to the item types
after `SemanticModel` (the model must exist first, because fabric-cicd resolves the report's relative path to it).

## Reader probe setup (one time, by the Fabric admin)

1. Register a second app, "Workday Fabric Reader", with a client secret. It gets no API permissions and no
   workspace role.
2. Share **WorkdayLakehouse** with that app with no boxes ticked (Read only).
3. Add three secrets to the GitHub environment `fabric`: `FABRIC_READER_CLIENT_ID`, `FABRIC_READER_CLIENT_SECRET`,
   and `FABRIC_READER_OBJECT_ID` (the app's service principal object id, from Enterprise applications).
4. Tenant settings, Admin API settings: allow service principals to use read-only admin APIs, for the deploy app.
   `check_item_access` refuses to pass without it.

## Build and check

```bash
createdb staging_fixture && staging/fixture/build.sh /tmp/staging/demo-seed -d staging_fixture
python3 fabric/build.py --staging /tmp/staging/demo-seed          # rewrite workspace/ and out/
python3 fabric/build.py --staging /tmp/staging/demo-seed --check  # what CI runs
STAGING_RUN=/tmp/staging/demo-seed python3 -m pytest -q staging/tests fabric/tests
```

A PR that changes `blueprint/core`, the register or `fabric/` must commit the rebuilt `workspace/` and `out/`.

## Deploy (API only)

Run the `fabric` workflow by hand on main with **deploy** ticked. It needs, in the GitHub environment `fabric`:
secrets `FABRIC_TENANT_ID`, `FABRIC_CLIENT_ID`, `FABRIC_CLIENT_SECRET`, `FABRIC_WORKSPACE_ID` and
`FABRIC_ADMIN_OBJECT_IDS` (comma-separated Entra object ids of the named admins). Logs are public: deploy masks ids and
prints error codes, never response bodies or URLs with ids.
One-time setup that has no API for a trial user, so the owner does it: start a Fabric trial, create the workspace on
the trial capacity, allow service principals to use Fabric APIs (admin portal), add the app as workspace Member, and
switch the lakehouse's SQL analytics endpoint to User's identity access mode (Security > View data access mode). `deploy.py` refuses any staging run whose source is not `synthetic:` (SEC-003).

## Tenant health and usage, private workspace (FAB-006)

`fabric/health/` is a second, separate workspace for one tenant's health score by area and Workday usage. The repo
holds its model shape only; the data is built from the private store on a private machine. See
[fabric/health/README.md](health/README.md).
