# Technical Design: Free-to-run blueprint schema interface

Integration `INT_BLUEPRINT_CORE_EMPLOYMENT_Outbound` · spec `blueprint-core-employment` · map `map-5158ae5021` (catalog export 2026-12-01) · DRAFT

## 1. Pattern
**Custom report as RaaS web service (REST/SOAP) pulled by an external iPaaS or serverless job**.

Chosen by selection rule 8: *direction == 'outbound' and transport.method == 'https_api'*. Without Orchestrate, a RaaS report pulled by iPaaS/serverless keeps data selection as config and puts only the API call in code.

| Fact used | Value |
|---|---|
| direction | outbound |
| domain | other |
| fmt | csv |
| mode | full |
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
| Integration System User | `ISU_INT_BLUEPRINT_CORE_EMPLOYMENT_Outbound` | manual (tenant) |
| Integration System Security Group (unconstrained) | `ISSG_INT_BLUEPRINT_CORE_EMPLOYMENT_Outbound` | `out/TDD.md` section 6, `out/security/summary.json` |
| Custom report, web-service enabled | `INT_BLUEPRINT_CORE_EMPLOYMENT_Outbound` | `out/build/report_definition.yaml` |
| Document transformation (XSLT 1.0) | `INT_BLUEPRINT_CORE_EMPLOYMENT_Outbound_XSLT` | `out/build/transform.xslt` |
| Integration system (raas_external_pull) | `INT_BLUEPRINT_CORE_EMPLOYMENT_Outbound` | `out/build/integration.yaml` |
| External runtime (alternative) | engine `ie.runtime` | `out/build/integration.yaml` + `mapping.yaml` |

## 3. Source extraction
Data source: **All Active and Terminated Workers**, primary business object **Worker**. Prompts: none.

| XML alias | Report field | Catalog column | Ref? | Domain |
|---|---|---|---|---|
| `id` | Workday ID | `worker.workday_id` |  | Public Reporting Items |
| `person_id` | Workday ID | `worker.workday_id` |  | Public Reporting Items |
| `worker_number` | Employee ID | `worker.employee_id` |  | Worker Data: Current Staffing Information |
| `worker_type` | Employee Type | `position.employee_type` | yes | Worker Data: All Positions |
| `status` | Currently Active | `worker.currently_active` |  | Public Reporting Items |
| `hire_date` | Hire Date | `worker.hire_date` |  | Worker Data: Current Staffing Information |
| `original_hire_date` | Original Hire Date | `worker.original_hire_date` |  | Worker Data: Current Staffing Information |
| `termination_date` | Termination Date | `worker.termination_date_1` |  | Worker Data: Current Staffing Information |
| `business_title` | Business Title | `position.business_title` |  | Worker Data: All Positions |

RaaS endpoint: `https://{host}/ccx/service/customreport2/{tenant}/{ISU}/INT_BLUEPRINT_CORE_EMPLOYMENT_Outbound?format=json`. Reference fields are read from `@wd:Descriptor` (XML) or the descriptor string (JSON).

Read APIs over the same tables (for an API-based alternative): `get_common_workers`, `staffing_get_workers`, `staffing_get_positions`, `recruiting_get_positions`, `human_resources_get_workers`, `recruiting_get_job_requisitions`, `time_tracking_get_time_requests`, `get_common_workers_organizations`.

## 4. Transformation
Each field is `source -> ops`. Ops come from a fixed vocabulary (trim, upper, lower, remove_chars, truncate, map, date, number, default) that compiles identically to Python and XSLT 1.0.

| # | Field | Source | Ops | Match | Confidence |
|---|---|---|---|---|---|
| 1 | id | `wd:id` | trim | decision | high |
| 2 | person_id | `wd:person_id` | trim | decision | high |
| 3 | worker_number | `wd:worker_number` | trim | hint | high |
| 4 | worker_type | `wd:worker_type` | trim; map(1 values) | decision | high |
| 5 | status | `wd:status` | lower; map(4 values) | decision | high |
| 6 | hire_date | `wd:hire_date` | date(to=YYYY-MM-DD) | hint | high |
| 7 | original_hire_date | `wd:original_hire_date` | date(to=YYYY-MM-DD) | synonym | high |
| 8 | termination_date | `wd:termination_date` | date(to=YYYY-MM-DD) | synonym | high |
| 9 | is_primary | `'true'` | none | decision | high |
| 10 | business_title | `wd:business_title` | trim | synonym | high |

## 5. Output
Format **csv**, delimiter `,`, quote `"` (only when needed, inner quotes doubled), header row False, encoding utf-8, line ending lf. One record per per_worker.

## 6. Security
ISSG `ISSG_INT_BLUEPRINT_CORE_EMPLOYMENT_Outbound` (unconstrained) needs **Get** only, on the smallest domain set that covers the fields sent. Domain classes come from the SEC-004 crosswalk (inferred, not read from a tenant); confirm each domain in the tenant's policy before go-live.

Why unconstrained: The whole company leaves Workday, so every worker record is in the migration scope

| Domain | Class | Fields | Catalog columns it exposes | Per mapped field |
|---|---|---|---|---|
| Worker Data: Current Staffing Information | employment | worker_number, hire_date, original_hire_date, termination_date | 86 | 21.5 ⚠ |
| Public Reporting Items | public | id, person_id, status | 618 | 206.0 ⚠ |
| Worker Data: All Positions | employment | worker_type, business_title | 479 | 239.5 ⚠ |

- ⚠ Worker Data: Current Staffing Information exposes 86 catalog columns for 4 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them
- ⚠ Public Reporting Items exposes 618 catalog columns for 3 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them
- ⚠ Worker Data: All Positions exposes 479 catalog columns for 2 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them

Classes sent: **public** (4), **employment** (6). Highest: **employment**.

Transport: https_api, credential owner Migration lead (holds the run's Workday API client). Keys and credentials live in the tenant's credential store, never in the repository.

Owners: integration Migration lead; data HR data owner (client).

No exception settings.

## 7. Change detection
Either (a) a report prompt such as 'changed since' fed with the job's stored last-run timestamp, or (b) the external job keeps a snapshot and diffs full extracts itself (reliable, catches deletes, costs storage). Workday transaction log is not available to RaaS directly (uncertain: some teams use reports on business process events as a proxy).

## 8. Error handling
- Missing mandatory value: integration event message (warning) per worker and field; run continues.
- Unmapped code: default sent, warning logged with the Workday value.
- Transport failure: integration event fails, retried by the schedule; notification to the integration owner.

## 9. Test results (automated, synthetic data)
- Rows: 6; CSV output validated against the spec: **fail**, 1 violations
- Runtime vs in-Workday XSLT output: **identical**
- DEC-005 (exception) on status: 1 of 6 people affected
- row 4 · status: mandatory field is blank

Files: `out/test/raas_sample.xml|json`, `out/test/output_runtime.csv`, `out/test/output_xslt.csv`, `out/test/test_report.json`.

## 10. Deployment checklist (manual; the engine never writes to a tenant)
0. **Do not deploy anything below before the mapping is signed off** (INT-015). Sign-off now: **unsigned** for mapping `aff6a3ef6ef4`; needs hr_owner. The engine's runtime refuses to run without it, but it cannot stop a report, EIB or XSLT being deployed inside the tenant, so this step is on the person deploying.
1. Create ISU and ISSG; add the domains in section 6; activate pending security policy changes.
2. Build the custom report from `report_definition.yaml`; enable as web service; share with the ISU.
3. Create the document transformation from `transform.xslt`.
4. Configure the Custom report as RaaS web service (REST/SOAP) pulled by an external iPaaS or serverless job integration system, launch parameters and transport.
5. Run in a sandbox with the parallel test file; compare with the supplier's validator; sign off; schedule.

## 11. Traceability
Supplier field -> concept -> Workday column -> domain, in `out/mapping.yaml`.