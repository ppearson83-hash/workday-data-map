# Technical Design: Group risk insurer salary census (illustrative) interface

Integration `INT_SALARY_CENSUS_HDT_Outbound` · spec `salary-census-hdt` · map `map-7a9140edbb` (catalog export 2026-12-01) · DRAFT

## 1. Pattern
**EIB (Enterprise Interface Builder) outbound** + **Document Transformation (XSLT / Workday XTT) integration**.

Chosen by selection rule 11: *direction == 'outbound' and mode == 'full' and transport.method in ['sftp','email','portal_upload']*. Cheapest pattern: custom report + EIB, functional config only, 1-3 days for csv/xml with one record type. If format.type in ['fixed','json'] or records count > 1 (header/trailer), add document_transformation (XSLT) as the EIB transform step and record both patterns in the build.

| Fact used | Value |
|---|---|
| direction | outbound |
| domain | benefits |
| fmt | csv |
| mode | full |
| transport | sftp |
| n_records | 3 |
| per_period | False |
| supplier_connector | False |
| external_payroll | False |
| idp_connector | False |
| orchestrate | False |
| single_op | False |
| population | workers |

Effort estimate (pattern knowledge base): 1-3 days + 1-4 days (document_transformation). Skills: functional config only (report writer); XSLT only for non-CSV layouts.

Known limits of this pattern:
- no built-in delta/change detection; deltas only by report filtering on effective/entry dates (e.g. 'changed since last run' prompts) which misses deletes and indirect changes
- single data source (one custom report) per EIB
- header/trailer/multi-record-type layouts or fixed width need custom XSLT (see document_transformation)
- limited error handling; no retry/branching logic
- no API push to a REST endpoint with auth flows such as OAuth (HTTPS delivery is a basic file POST) (uncertain on exact auth options)

Alternatives considered: **Custom report as RaaS web service (REST/SOAP) pulled by an external iPaaS or serverless job**, **Core Connector: Worker (template connector with change detection)**. The same `mapping.yaml` drives the external runtime, so switching to an external job needs no remapping.

## 2. Components
| Component | Name | Built from |
|---|---|---|
| Integration System User | `ISU_INT_SALARY_CENSUS_HDT_Outbound` | manual (tenant) |
| Integration System Security Group (constrained) | `ISSG_INT_SALARY_CENSUS_HDT_Outbound` | `out/TDD.md` section 6, `out/security/summary.json` |
| Custom report, web-service enabled | `INT_SALARY_CENSUS_HDT_Outbound` | `out/build/report_definition.yaml` |
| Document transformation (XSLT 1.0) | `INT_SALARY_CENSUS_HDT_Outbound_XSLT` | `out/build/transform.xslt` |
| Integration system (eib_outbound) | `INT_SALARY_CENSUS_HDT_Outbound` | `out/build/integration.yaml` |
| External runtime (alternative) | engine `ie.runtime` | `out/build/integration.yaml` + `mapping.yaml` |

## 3. Source extraction
Data source: **All Active and Terminated Workers**, primary business object **Worker**. Prompts: census_date, policy_number.

| XML alias | Report field | Catalog column | Ref? | Domain |
|---|---|---|---|---|
| `employee_id` | Employee ID | `worker.employee_id` |  | Worker Data: Current Staffing Information |
| `surname` | Legal Name - Last Name | `worker.legal_name_last_name` |  | Public Reporting Items |
| `forename` | Legal Name - First Name | `worker.legal_name_first_name` |  | Public Reporting Items |
| `date_of_birth` | Date of Birth | `worker.date_of_birth` |  | Person Data: Date of Birth |
| `gender` | Gender | `worker.gender` | yes | Person Data: Gender |
| `annual_salary` | Total Base Pay Annualized - Amount | `position.total_base_pay_annualized_amount` |  | Worker Data: All Positions |

RaaS endpoint: `https://{host}/ccx/service/customreport2/{tenant}/{ISU}/INT_SALARY_CENSUS_HDT_Outbound?format=json`. Reference fields are read from `@wd:Descriptor` (XML) or the descriptor string (JSON).

Read APIs over the same tables (for an API-based alternative): `get_common_workers`, `staffing_get_workers`, `staffing_get_positions`, `recruiting_get_positions`, `human_resources_get_workers`, `recruiting_get_job_requisitions`, `time_tracking_get_time_requests`, `get_common_workers_organizations`.

## 4. Transformation
Each field is `source -> ops`. Ops come from a fixed vocabulary (trim, upper, lower, remove_chars, truncate, map, date, number, default) that compiles identically to Python and XSLT 1.0.

| # | Field | Source | Ops | Match | Confidence |
|---|---|---|---|---|---|
| 1 | RecordType | `'H'` | none | spec | high |
| 2 | PolicyNumber | `$p_policy_number` | truncate(len=12) | decision | high |
| 3 | FileDate | `$p_census_date` | date(to=YYYYMMDD) | decision | high |
| 1 | RecordType | `'D'` | none | spec | high |
| 2 | EmployeeId | `wd:employee_id` | trim; truncate(len=20) | hint | high |
| 3 | Surname | `wd:surname` | trim; truncate(len=35) | hint | high |
| 4 | Forename | `wd:forename` | trim; truncate(len=35) | hint | high |
| 5 | DateOfBirth | `wd:date_of_birth` | date(to=YYYYMMDD) | hint | high |
| 6 | Gender | `wd:gender` | trim; map(4 values) | hint | high |
| 7 | AnnualSalary | `wd:annual_salary` | number(decimals=2) | hint | high |
| 1 | RecordType | `'T'` | none | spec | high |
| 2 | RecordCount | `count(Report_Entry)` | number(decimals=0) | spec | high |
| 3 | TotalAnnualSalary | `sum_annual_salary(Report_Entry)` | number(decimals=2) | spec | high |

## 5. Output
Format **csv**, delimiter `,`, quote `"` (only when needed, inner quotes doubled), header row False, encoding utf-8, line ending crlf. One record per once.

## 6. Security
ISSG `ISSG_INT_SALARY_CENSUS_HDT_Outbound` (constrained, scoped to Organisations whose workers are covered by this group life policy) needs **Get** only, on the smallest domain set that covers the fields sent. Domain classes come from the SEC-004 crosswalk (inferred, not read from a tenant); confirm each domain in the tenant's policy before go-live.

| Domain | Class | Fields | Catalog columns it exposes | Per mapped field |
|---|---|---|---|---|
| Public Reporting Items | public | Surname, Forename | 618 | 309.0 ⚠ |
| Worker Data: Worker ID | employment | EmployeeId | 1 | 1.0 |
| Worker Data: All Positions | employment | AnnualSalary | 479 | 479.0 ⚠ |
| Person Data: Date of Birth | special_category | DateOfBirth | 3 | 3.0 |
| Person Data: Gender | special_category | Gender | 4 | 4.0 |

- ⚠ Public Reporting Items exposes 618 catalog columns for 2 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them
- ⚠ Worker Data: All Positions exposes 479 catalog columns for 1 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them

Classes sent: **public** (3), **internal** (3), **employment** (3), **special_category** (2). Highest: **special_category**.

Transport: sftp, payload encrypted with pgp, key owner Benefits systems lead (holds the insurer's public key). Keys and credentials live in the tenant's credential store, never in the repository.

Owners: integration HRIS integration lead; data Head of Reward.

| Exception setting | Reason | Rotation | Owner |
|---|---|---|---|
| ISU password expiry off | Scheduled runs fail on an expired ISU password; the ISU cannot sign in to the UI | Rotate the ISU password every 90 days and when anyone who knew it leaves | HRIS integration lead |

## 7. Change detection
None native. Approximate with report prompts on 'Last Updated' / effective-date calculated fields and a launch parameter for the last run date; accept that terminations, deletes and retro changes may be missed. Use a Core Connector, PECI or Studio when the spec demands a true change file. json and fixed formats require custom XSLT.

## 8. Error handling
- Missing mandatory value: integration event message (warning) per worker and field; run continues.
- Unmapped code: default sent, warning logged with the Workday value.
- Transport failure: integration event fails, retried by the schedule; notification to the integration owner.

## 9. Test results (automated, synthetic data)
- Rows: 6; CSV output validated against the spec: **fail**, 1 violations
- Runtime vs in-Workday XSLT output: **identical**
- DEC-001 (exception) on Gender: 1 of 6 people affected
- row 5 · Gender: mandatory field is blank

Files: `out/test/raas_sample.xml|json`, `out/test/output_runtime.csv`, `out/test/output_xslt.csv`, `out/test/test_report.json`.

## 10. Deployment checklist (manual; the engine never writes to a tenant)
0. **Do not deploy anything below before the mapping is signed off** (INT-015). Sign-off now: **unsigned** for mapping `89bc3266ad4b`; needs hr_owner and finance_owner. The engine's runtime refuses to run without it, but it cannot stop a report, EIB or XSLT being deployed inside the tenant, so this step is on the person deploying.
1. Create ISU and ISSG; add the domains in section 6; activate pending security policy changes.
2. Build the custom report from `report_definition.yaml`; enable as web service; share with the ISU.
3. Create the document transformation from `transform.xslt`.
4. Configure the EIB (Enterprise Interface Builder) outbound integration system, launch parameters and transport.
5. Run in a sandbox with the parallel test file; compare with the supplier's validator; sign off; schedule.

## 11. Traceability
Supplier field -> concept -> Workday column -> domain, in `out/mapping.yaml`.