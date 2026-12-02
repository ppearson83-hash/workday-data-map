# Technical Design: SCIM 2.0 identity target (any SaaS app with a SCIM /Users endpoint) interface

Integration `INT_SCIM_2_0_USER_Outbound` · spec `scim-2.0-user` · map `map-5158ae5021` (catalog export 2026-12-01) · DRAFT

## 1. Pattern
**Custom report as RaaS web service (REST/SOAP) pulled by an external iPaaS or serverless job**.

Chosen by selection rule 8: *direction == 'outbound' and transport.method == 'https_api'*. Without Orchestrate, a RaaS report pulled by iPaaS/serverless keeps data selection as config and puts only the API call in code.

| Fact used | Value |
|---|---|
| direction | outbound |
| domain | identity |
| fmt | json |
| mode | delta |
| transport | https_api |
| n_records | 1 |
| per_period | False |
| supplier_connector | False |
| external_payroll | False |
| idp_connector | False |
| orchestrate | False |
| single_op | False |
| population | workers |

Effort estimate (pattern knowledge base): 2-6 days. Skills: report writer + iPaaS/serverless developer.

Known limits of this pattern:
- delta logic, state (last run timestamp) and error handling live outside Workday
- RaaS is read-only; large reports can time out (synchronous call), so page by prompts
- external hosting, monitoring and credential rotation add run cost
- report-based change detection has the same blind spots as eib_outbound

Alternatives considered: . The same `mapping.yaml` drives the external runtime, so switching to an external job needs no remapping.

## 2. Components
| Component | Name | Built from |
|---|---|---|
| Integration System User | `ISU_INT_SCIM_2_0_USER_Outbound` | manual (tenant) |
| Integration System Security Group (unconstrained) | `ISSG_INT_SCIM_2_0_USER_Outbound` | `out/TDD.md` section 6, `out/security/summary.json` |
| Custom report, web-service enabled | `INT_SCIM_2_0_USER_Outbound` | `out/build/report_definition.yaml` |
| Integration system (raas_external_pull) | `INT_SCIM_2_0_USER_Outbound` | `out/build/integration.yaml` |
| External runtime (alternative) | engine `ie.runtime` | `out/build/integration.yaml` + `mapping.yaml` |

## 3. Source extraction
Data source: **All Active and Terminated Workers**, primary business object **Worker**. Prompts: none.

| XML alias | Report field | Catalog column | Ref? | Domain |
|---|---|---|---|---|
| `external_id` | Employee ID | `worker.employee_id` |  | Worker Data: Current Staffing Information |
| `user_name` | User Name | `worker.user_name` |  | Manage: Flex Teams |
| `given_name` | Preferred Name - First Name | `worker.preferred_name_first_name` |  | Public Reporting Items |
| `family_name` | Preferred Name - Last Name | `worker.preferred_name_last_name` |  | Public Reporting Items |
| `display_name` | Preferred Full Name | `worker.preferred_full_name` |  | Public Reporting Items |
| `title` | Business Title | `position.business_title` |  | Worker Data: All Positions |
| `email_work` | Email - Primary Work | `worker.email_primary_work` |  | Person Data: Work Email |
| `active` | Currently Active | `worker.currently_active` |  | Public Reporting Items |
| `department` | Supervisory Organization | `worker.supervisory_organization` | yes | Public Reporting Items |
| `manager_id` | Manager ID | `position.manager_id` |  | Worker Data: All Positions |

RaaS endpoint: `https://{host}/ccx/service/customreport2/{tenant}/{ISU}/INT_SCIM_2_0_USER_Outbound?format=json`. Reference fields are read from `@wd:Descriptor` (XML) or the descriptor string (JSON).

Read APIs over the same tables (for an API-based alternative): `get_common_workers`, `staffing_get_workers`, `staffing_get_positions`, `recruiting_get_positions`, `human_resources_get_workers`, `recruiting_get_job_requisitions`, `time_tracking_get_time_requests`, `get_common_workers_organizations`.

## 4. Transformation
Each field is `source -> ops`. Ops come from a fixed vocabulary (trim, upper, lower, remove_chars, truncate, map, date, number, default) that compiles identically to Python and XSLT 1.0.

| # | Field | Source | Ops | Match | Confidence |
|---|---|---|---|---|---|
| 1 | externalId | `wd:external_id` | trim | hint | high |
| 2 | userName | `wd:user_name` | trim | hint | high |
| 3 | name.givenName | `wd:given_name` | trim | hint | high |
| 4 | name.familyName | `wd:family_name` | trim | hint | high |
| 5 | displayName | `wd:display_name` | trim | synonym | medium |
| 6 | title | `wd:title` | trim | hint | high |
| 7 | emails.work.value | `wd:email_work` | trim | hint | high |
| 8 | active | `wd:active` | map(6 values) | hint | high |
| 9 | enterprise:employeeNumber | *blank* | none | minimised | high |
| 10 | enterprise:costCenter | *blank* | none | minimised | high |
| 11 | enterprise:department | `wd:department` | trim | synonym | high |
| 12 | enterprise:manager.value | `wd:manager_id` | trim | hint | high |

## 5. Output
Format **json**, encoding utf-8, line ending lf. One record per per_worker.

## 6. Security
ISSG `ISSG_INT_SCIM_2_0_USER_Outbound` (unconstrained) needs **Get** only, on the smallest domain set that covers the fields sent. Domain classes come from the SEC-004 crosswalk (inferred, not read from a tenant); confirm each domain in the tenant's policy before go-live.

Why unconstrained: Every worker needs an account in the target app, so the population is the whole workforce

| Domain | Class | Fields | Catalog columns it exposes | Per mapped field |
|---|---|---|---|---|
| Public Reporting Items | public | name.givenName, name.familyName, displayName, active, enterprise:department | 618 | 123.6 ⚠ |
| Worker Data: All Positions | employment | title, enterprise:manager.value | 479 | 239.5 ⚠ |
| Manage: Flex Teams | internal | userName | 1 | 1.0 |
| Worker Data: Worker ID | employment | externalId | 1 | 1.0 |
| Person Data: Work Email | contact | emails.work.value | 9 | 9.0 |

- ⚠ Public Reporting Items exposes 618 catalog columns for 5 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them
- ⚠ Worker Data: All Positions exposes 479 catalog columns for 2 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them

Classes sent: **public** (5), **internal** (1), **employment** (3), **contact** (1). Highest: **contact**.

Transport: https_api, credential owner Identity and access management lead (holds the app's SCIM bearer token). Keys and credentials live in the tenant's credential store, never in the repository.

Owners: integration Identity and access management lead; data Head of HR operations.

| Exception setting | Reason | Rotation | Owner |
|---|---|---|---|
| ISU password expiry off | Scheduled runs fail on an expired ISU password; the ISU cannot sign in to the UI | Rotate the ISU password and the SCIM token every 90 days and when anyone who knew them leaves | Identity and access management lead |

## 7. Change detection
Either (a) a report prompt such as 'changed since' fed with the job's stored last-run timestamp, or (b) the external job keeps a snapshot and diffs full extracts itself (reliable, catches deletes, costs storage). Workday transaction log is not available to RaaS directly (uncertain: some teams use reports on business process events as a proxy).

## 8. Error handling
- Missing mandatory value: integration event message (warning) per worker and field; run continues.
- Unmapped code: default sent, warning logged with the Workday value.
- Transport failure: integration event fails, retried by the schedule; notification to the integration owner.

## 9. Test results (automated, synthetic data)
- Rows: 6; JSON output validated against the spec: **fail**, 1 violations
- Runtime vs in-Workday XSLT output: **n/a (no XSLT for this format)**
- DEC-004 (exception) on active: 1 of 6 people affected
- row 4 · active: mandatory field is blank

Files: `out/test/raas_sample.xml|json`, `out/test/output_runtime.json`, `out/test/test_report.json`.

## 10. Deployment checklist (manual; the engine never writes to a tenant)
0. **Do not deploy anything below before the mapping is signed off** (INT-015). Sign-off now: **unsigned** for mapping `391ebee89f1d`; needs hr_owner. The engine's runtime refuses to run without it, but it cannot stop a report, EIB or XSLT being deployed inside the tenant, so this step is on the person deploying.
1. Create ISU and ISSG; add the domains in section 6; activate pending security policy changes.
2. Build the custom report from `report_definition.yaml`; enable as web service; share with the ISU.
4. Configure the Custom report as RaaS web service (REST/SOAP) pulled by an external iPaaS or serverless job integration system, launch parameters and transport.
5. Run in a sandbox with the parallel test file; compare with the supplier's validator; sign off; schedule.

## 11. Traceability
Supplier field -> concept -> Workday column -> domain, in `out/mapping.yaml`.