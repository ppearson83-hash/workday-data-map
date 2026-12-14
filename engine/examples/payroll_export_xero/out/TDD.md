# Technical Design: Xero Payroll UK (period payroll export) interface

Integration `INT_PAYROLL_EXPORT_XERO_UK_Outbound` · spec `payroll-export-xero-uk` · map `map-5a732fa309` (catalog export 2026-12-01) · DRAFT

**The source of this integration is the HR record, not a Workday report.** The run is given the hand-off `payroll_export_plan` and the engine's runtime writes the file. Sections 1 to 3, 6, 7 and 10 below are what the engine's pattern knowledge base, which is written for Workday tenants, derives for an integration of this shape (integration system user, custom report, change detection by report prompt): they do not describe how this integration runs and nothing in them is to be built. Change detection is the hand-off's own: it holds the full period or only the records that changed.

## 1. Pattern
**Custom report as RaaS web service (REST/SOAP) pulled by an external iPaaS or serverless job**.

Chosen by selection rule 8: *direction == 'outbound' and transport.method == 'https_api'*. Without Orchestrate, a RaaS report pulled by iPaaS/serverless keeps data selection as config and puts only the API call in code.

| Fact used | Value |
|---|---|
| direction | outbound |
| domain | payroll |
| fmt | json |
| mode | full_with_changes |
| transport | https_api |
| n_records | 1 |
| per_period | True |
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
| Integration System User | `ISU_INT_PAYROLL_EXPORT_XERO_UK_Outbound` | manual (tenant) |
| Integration System Security Group (constrained) | `ISSG_INT_PAYROLL_EXPORT_XERO_UK_Outbound` | `out/TDD.md` section 6, `out/security/summary.json` |
| Custom report, web-service enabled | `INT_PAYROLL_EXPORT_XERO_UK_Outbound` | `out/build/report_definition.yaml` |
| Integration system (raas_external_pull) | `INT_PAYROLL_EXPORT_XERO_UK_Outbound` | `out/build/integration.yaml` |
| External runtime (alternative) | engine `ie.runtime` | `out/build/integration.yaml` + `mapping.yaml` |

## 3. Source extraction
Data source: **All Active and Terminated Workers**, primary business object **None**. Prompts: earnings_rate_id, payroll_calendar_id.

| XML alias | Report field | Catalog column | Ref? | Domain |
|---|---|---|---|---|

RaaS endpoint: `https://{host}/ccx/service/customreport2/{tenant}/{ISU}/INT_PAYROLL_EXPORT_XERO_UK_Outbound?format=json`. Reference fields are read from `@wd:Descriptor` (XML) or the descriptor string (JSON).

Read APIs over the same tables (for an API-based alternative): none matched.

## 4. Transformation
Each field is `source -> ops`. Ops come from a fixed vocabulary (trim, upper, lower, remove_chars, truncate, map, date, number, default) that compiles identically to Python and XSLT 1.0.

| # | Field | Source | Ops | Match | Confidence |
|---|---|---|---|---|---|
| 1 | employee.firstName | *input* | trim | decision | high |
| 2 | employee.lastName | *input* | trim | decision | high |
| 3 | employee.dateOfBirth | *input* | date(to=YYYY-MM-DD) | decision | high |
| 4 | employee.gender | *input* | trim; map(2 values) | decision | high |
| 5 | employee.email | *input* | trim | decision | high |
| 6 | employee.startDate | *input* | date(to=YYYY-MM-DD) | decision | high |
| 7 | employee.endDate | *input* | date(to=YYYY-MM-DD) | decision | high |
| 8 | employment.employeeNumber | *input* | none | decision | high |
| 9 | employment.startDate | *input* | date(to=YYYY-MM-DD) | decision | high |
| 10 | employment.payrollCalendarID | `$p_payroll_calendar_id` | none | decision | high |
| 11 | salaryAndWages.annualSalary | *input* | number(decimals=2) | decision | high |
| 12 | salaryAndWages.effectiveFrom | *input* | date(to=YYYY-MM-DD) | decision | high |
| 13 | salaryAndWages.paymentType | *input* | trim | decision | high |
| 14 | salaryAndWages.status | `'Active'` | none | spec | high |
| 15 | salaryAndWages.earningsRateID | `$p_earnings_rate_id` | none | decision | high |

## 5. Output
Format **json**, encoding utf-8, line ending lf. One record per per_worker_per_period.

## 6. Security
ISSG `ISSG_INT_PAYROLL_EXPORT_XERO_UK_Outbound` (constrained, scoped to The company whose payroll period is exported) needs **Get** only, on the smallest domain set that covers the fields sent. Domain classes come from the SEC-004 crosswalk (inferred, not read from a tenant); confirm each domain in the tenant's policy before go-live.

| Domain | Class | Fields | Catalog columns it exposes | Per mapped field |
|---|---|---|---|---|


Classes sent: **public** (1), **internal** (6), **employment** (3), **compensation** (3), **gov_id** (2). Highest: **gov_id**.

Transport: https_api, payload encrypted with tls, key owner , credential owner Payroll lead (holds the provider API connection; rotates it on the provider's notice). Keys and credentials live in the tenant's credential store, never in the repository.

Owners: integration HR systems lead; data Payroll lead.

No exception settings.

## 7. Change detection
Either (a) a report prompt such as 'changed since' fed with the job's stored last-run timestamp, or (b) the external job keeps a snapshot and diffs full extracts itself (reliable, catches deletes, costs storage). Workday transaction log is not available to RaaS directly (uncertain: some teams use reports on business process events as a proxy).

## 8. Error handling
- Missing mandatory value: integration event message (warning) per worker and field; run continues.
- Unmapped code: default sent, warning logged with the HR record value.
- Transport failure: integration event fails, retried by the schedule; notification to the integration owner.

## 9. Test results (automated, synthetic data)
- Rows: 6; JSON output validated against the spec: **fail**, 1 violations
- Runtime vs XSLT output: **n/a (no XSLT for this format)**
- DEC-001 (exception) on employee.gender: 1 of 6 people affected
- row 4 · employee.gender: mandatory field is blank

Files: `out/test/raas_sample.xml|json`, `out/test/output_runtime.json`, `out/test/test_report.json`.

## 10. Deployment checklist (manual; the engine never writes to a tenant)
0. **Do not deploy anything below before the mapping is signed off** (INT-015). Sign-off now: **unsigned** for mapping `d3c4263cc01b`; needs hr_owner and finance_owner. The engine's runtime refuses to run without it, but it cannot stop a report, EIB or XSLT being deployed inside the tenant, so this step is on the person deploying.
1. Create ISU and ISSG; add the domains in section 6; activate pending security policy changes.
2. Build the custom report from `report_definition.yaml`; enable as web service; share with the ISU.
4. Configure the Custom report as RaaS web service (REST/SOAP) pulled by an external iPaaS or serverless job integration system, launch parameters and transport.
5. Run in a sandbox with the parallel test file; compare with the supplier's validator; sign off; schedule.

## 11. Traceability
Supplier field -> concept -> HR record key, in `out/mapping.yaml`.