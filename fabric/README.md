# Microsoft Fabric target (FAB-001, FAB-002)

Turns a staging run (see `staging/README.md`) into a Fabric workspace: a lakehouse, a notebook that loads it and a
Power BI semantic model whose roles come from the core access model. Everything here is generated from the data
model and deployed by API, so a new staging run or a schema change rebuilds the same way.

```
staging run (Parquet + manifest)
   -> Files/staging/<run_id>/            bronze-as-delivered, in OneLake
   -> core_<table> Delta tables           silver: the blueprint tables, unchanged
   -> dim_* / fact_* / sec_scope          gold: fabric/gold/*.sql
   -> Workforce semantic model            Direct Lake on OneLake, roles from role_definition + role_class_grant
```

## Files

| Path | What |
|---|---|
| `gold/NN_<table>.sql` | Gold tables, in SQL that runs in both Spark SQL and DuckDB. `{{date_add(d, n)}}` is the only dialect macro. |
| `model/columns.csv` | Every gold column: its source column (for the sensitivity class), whether it is hidden, a description. |
| `model/relationships.csv`, `model/measures.csv` | Model relationships and DAX measures. |
| `build.py` | Runs the gold SQL in DuckDB on a staging run, checks lineage and classes, writes `workspace/` and `out/`. |
| `workspace/` | **Generated.** fabric-cicd repository: `WorkdayLakehouse.Lakehouse`, `LoadStaging.Notebook`, `Workforce.SemanticModel` (TMDL), `parameter.yml`. |
| `out/model.json`, `out/lineage.csv` | **Generated.** Tables, columns, classes, row counts on the fixture, and what each role can see. |
| `model/report.json` | The Workforce report's pages and visuals (FAB-003): fields as `table[column]` or `table[Measure]`. |
| `workspace/Workforce.Report` | **Generated.** The report as a Power BI project report (PBIR), bound to the model by `../Workforce.SemanticModel`, which fabric-cicd swaps for the published model's id. |
| `out/report.json` | **Generated.** The report's fields, the roles that can use it (`audience`) and what each other role cannot see (`not_for`). |
| `deploy.py` | Publish with fabric-cicd, upload the run to OneLake, run the notebook, refresh the model. REST only. |

## Security

- **Columns (object-level security)**: each core role becomes a Power BI role. A column whose class (from
  `security/sensitivity/register.csv`, via `model/columns.csv`) the role is not granted in `role_class_grant` gets
  `columnPermission = none`; a table with nothing visible gets `metadataPermission: none`. Opaque `_id` keys stay so
  relationships work; the build fails if a role would hide any other column a relationship uses. Measures that use a hidden column are hidden with it.
- **Rows (row-level security)**: `gold/09_sec_scope.sql` mirrors `core_access_chain` (whoever holds a position holds
  its role assignments; scopes self, org, org_subtree, all). Each role filters `dim_worker` to the employments in
  `sec_scope` for `LOWER(USERPRINCIPALNAME())` and that role, and the filter flows to the facts. `all_staff` has no
  row filter: it is the directory, with everything but internal columns hidden.
- **As of the run**: current assignments and role grants are judged on the run's `as_of` date, so a grant that ends
  after a load still applies until the next load. Reload at least daily where that matters.
- **The lakehouse is locked (FAB-008, SEC-041)**: `out/onelake_roles.json` holds no OneLake data access role (so no
  DefaultReader either). Each deploy applies it right after the lakehouse is published and before any data is uploaded,
  reads the whole set back (every page, 200 only) and fails on any difference, then checks it again at the end.
- **Workspace roles**: no Viewers and no groups at all, because workspace roles override model security and a group
  hides who is in it. Above Viewer only the deploy app and the Entra object ids in the `fabric` environment secret
  `FABRIC_ADMIN_OBJECT_IDS`. Deploy checks this before loading, after the lock and at the end, and prints counts only.
  Readers will get item-level Read on the Workforce model only (FAB-007), never the lakehouse or its SQL endpoint.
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
- **Paths the share check can't see** (tenant settings, set once by a Fabric admin; no API reads them for us):
  - *Publish to web*: an embed code makes a report public without adding a dataset user. Keep the tenant setting
    "Publish to web" off, or limited to an empty group.
  - *Organization-wide links* ("People in your organization") may not show as a named dataset user. Turn that link
    type off in the tenant sharing settings, or prove on the demo tenant that such a link appears in the users list
    and make `check_model_shares` refuse it.
- **Limits** (checked on first deploy, see the design page): Power BI refuses a viewer who is in two roles where one
  secures columns and the other only rows, so give each viewer one role per model. Role members (Entra groups) are
  set at deploy, not here. Sign-in names must equal `person.work_email`.

## Workforce report (FAB-003)

Four pages on the Workforce model: headcount and FTE (cards, a monthly trend, by organization), hires and leavers
(by month and job family), leave (by month, plan and organization), and headcount by location, job family and
management level. `build.py` writes it from `model/report.json` and refuses a field that is not in the model, a column
hidden from report authors, a visual type it does not know, or a visual off the page.

Rows follow the viewer's role: the report has no filters of its own, so a manager's numbers cover only their own org
tree (the manager role's `dim_worker` filter flows to both facts; `tests/test_report.py` checks it on the fixture).
Columns: Power BI hides a measure that reads a column the role cannot see, and a visual built on it shows an error,
so the report's **audience** is the roles that see every field it uses (today `employee_self`, `hr_admin`,
`hr_partner` and `manager`). `out/report.json` lists them and what every other role is missing. Share the report
only with the audience's groups (FAB-007). Note that `employee_self` holds every worker, so it is a group of its own:
give a manager one role in this model, never `manager` and `employee_self` together.

Known limits, on purpose for now: the manager and HR partner scope (`sec_scope`) follows current assignments, so a
manager sees nobody who has left (Leavers stays blank for them) and the monthly trend counts, for past months, only
the people in their tree today. HR admin sees the full history. A history-aware manager scope is a Security change to
`gold/09_sec_scope.sql`, not a report change. Time axes use `dim_date[month_start]`, sorted oldest first, and
Headcount and FTE are blank for months after today. The deploy publishes it with the model: add `Report` to the item types
after `SemanticModel` (the model must exist first, because fabric-cicd resolves the report's relative path to it).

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
