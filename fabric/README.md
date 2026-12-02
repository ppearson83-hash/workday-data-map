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
- **The lakehouse is locked (FAB-008, SEC-041)**: `out/onelake_roles.json` holds no OneLake data access role, so
  nobody below Contributor reads bronze, silver or gold files or tables directly; people read only through the
  semantic model and its roles. Each deploy applies it, reads it back, and fails if the workspace has more principals
  above Viewer than the service principal plus `FABRIC_ADMIN_COUNT` (default 1). Workspace roles override model
  security, so readers get **Viewer**, never more.
- **Who holds what** (update when it changes): Admin, the owner (1 person); Contributor, the deploy app
  "Workday Fabric Deploy"; Viewer, nobody yet (role members come with FAB-007). Report consumers will read through a
  fixed-identity connection (next step), so they need model Read only, never lakehouse access.
- **Limits** (checked on first deploy, see the design page): Power BI refuses a viewer who is in two roles where one
  secures columns and the other only rows, so give each viewer one role per model. Role members (Entra groups) are
  set at deploy, not here. Sign-in names must equal `person.work_email`.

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
secrets `FABRIC_TENANT_ID`, `FABRIC_CLIENT_ID`, `FABRIC_CLIENT_SECRET` and `FABRIC_WORKSPACE_ID` (a secret, so job
logs mask it; the old variable of the same name is read only while the secret is missing).
One-time setup that has no API for a trial user, so the owner does it: start a Fabric trial, create the workspace on
the trial capacity, allow service principals to use Fabric APIs (admin portal), and add the app as workspace
Contributor; then, once, switch on OneLake security for WorkdayLakehouse (Manage OneLake security, preview), which has
no API either. `deploy.py` refuses any staging run whose source is not `synthetic:` (SEC-003).
