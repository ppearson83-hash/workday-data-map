# Technical Design: PAPDIS (UK workplace pension providers) interface

Integration `INT_PAPDIS_1_1_Outbound` · spec `papdis-1.1` · map `map-168f5de1c6` (catalog export 2026-12-01) · DRAFT

## 1. Pattern
**EIB (Enterprise Interface Builder) outbound** + **Document Transformation (XSLT / Workday XTT) integration**.

Chosen by selection rule 11: *direction == 'outbound' and mode == 'full' and transport.method in ['sftp','email','portal_upload']*. Cheapest pattern: custom report + EIB, functional config only, 1-3 days for csv/xml with one record type. If format.type in ['fixed','json'] or records count > 1 (header/trailer), add document_transformation (XSLT) as the EIB transform step and record both patterns in the build.

| Fact used | Value |
|---|---|
| direction | outbound |
| domain | payroll |
| fmt | csv |
| mode | full |
| transport | sftp |
| n_records | 1 |
| per_period | True |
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
| Integration System User | `ISU_INT_PAPDIS_1_1_Outbound` | manual (tenant) |
| Integration System Security Group (constrained) | `ISSG_INT_PAPDIS_1_1_Outbound` | `out/TDD.md` section 6, `out/security/summary.json` |
| Custom report, web-service enabled | `INT_PAPDIS_1_1_Outbound` | `out/build/report_definition.yaml` |
| Document transformation (XSLT 1.0) | `INT_PAPDIS_1_1_Outbound_XSLT` | `out/build/transform.xslt` |
| Integration system (eib_outbound) | `INT_PAPDIS_1_1_Outbound` | `out/build/integration.yaml` |
| External runtime (alternative) | engine `ie.runtime` | `out/build/integration.yaml` + `mapping.yaml` |

## 3. Source extraction
Data source: **All Active and Terminated Workers**, primary business object **Worker**. Prompts: employer_id, frequency_code, pay_period_end, pay_period_start, payment_date, scheme_group, tax_period.

| XML alias | Report field | Catalog column | Ref? | Domain |
|---|---|---|---|---|
| `title` | Legal Name - Title | `worker.legal_name_title` |  | Public Reporting Items |
| `forename1` | Legal Name - First Name | `worker.legal_name_first_name` |  | Public Reporting Items |
| `forename2` | Legal Name - Middle Name | `worker.legal_name_middle_name` |  | Public Reporting Items |
| `surname` | Legal Name - Last Name | `worker.legal_name_last_name` |  | Public Reporting Items |
| `employee_id` | Employee ID | `worker.employee_id` |  | Worker Data: Current Staffing Information |
| `birth_date` | Date of Birth | `worker.date_of_birth` |  | Person Data: Date of Birth |
| `gender` | Reporting Gender | `worker.reporting_gender` |  | Person Data: Reporting Gender |
| `national_insurance_number` | Identification Number | `national_identifier_interface.identification_number` |  | Person Data: Government IDs |
| `address1` | Address Line 1 | `address.address_line_1` |  | Person Data: Home Address |
| `address2` | Address Line 2 | `address.address_line_2` |  | Person Data: Home Address |
| `address3` | Address Line 3 | `address.address_line_3` |  | Person Data: Home Address |
| `address4` | Address Line 4 | `address.address_line_4` |  | Person Data: Home Address |
| `postcode` | Postal Code | `address.postal_code` |  | Person Data: Home Address |
| `country` | Country Code | `address.country_code` |  | Person Data: Home Address |
| `email_address` | Email - Primary Work | `worker.email_primary_work` |  | Person Data: Work Email |
| `employment_start_date` | Hire Date | `worker.hire_date` |  | Worker Data: Current Staffing Information |
| `exit_date` | Termination Date - All | `worker.termination_date` |  | Worker Data: Current Staffing Information |
| `exit_reason_code` | CF_PAPDIS_Exit_Reason | `(not in core catalog)` |  | None |
| `assessment_code` | UK Pension Enrolment > Assessment Category (custom object) | `(not in core catalog)` |  | None |
| `event_code` | UK Pension Enrolment > Enrolment Event Code where Event Date is in the pay period (custom object) | `(not in core catalog)` |  | None |
| `event_date` | UK Pension Enrolment > Enrolment Event Date (custom object) | `(not in core catalog)` |  | None |
| `deferral_date` | UK Pension Enrolment > Postponement End Date (custom object) | `(not in core catalog)` |  | None |
| `ae_opt_out_date` | UK Pension Enrolment > Opt-out Date (custom object) | `(not in core catalog)` |  | None |
| `employer_contributions_amount` | Payroll Results (Completed) | `worker.payroll_results_completed` |  | Reports: Pay Calculation Results for Worker (Results) |
| `employee_contributions_amount` | Payroll Results (Completed) | `worker.payroll_results_completed` |  | Reports: Pay Calculation Results for Worker (Results) |
| `additional_voluntary_contributions_amount` | Payroll Results (Completed) | `worker.payroll_results_completed` |  | Reports: Pay Calculation Results for Worker (Results) |
| `pensionable_earnings_amount` | Payroll Results (Completed) | `worker.payroll_results_completed` |  | Reports: Pay Calculation Results for Worker (Results) |
| `total_gross_qualifying_earnings_amount` | Payroll Results (Completed) | `worker.payroll_results_completed` |  | Reports: Pay Calculation Results for Worker (Results) |

RaaS endpoint: `https://{host}/ccx/service/customreport2/{tenant}/{ISU}/INT_PAPDIS_1_1_Outbound?format=json`. Reference fields are read from `@wd:Descriptor` (XML) or the descriptor string (JSON).

Read APIs over the same tables (for an API-based alternative): `get_common_workers`, `staffing_get_workers`, `human_resources_get_workers`, `time_tracking_get_time_requests`, `get_common_workers_organizations`, `resource_management_get_timesheets`, `get_timeTracking_workers_time_totals`, `resource_management_get_resource_notes`.

## 4. Transformation
Each field is `source -> ops`. Ops come from a fixed vocabulary (trim, upper, lower, remove_chars, truncate, map, date, number, default) that compiles identically to Python and XSLT 1.0.

| # | Field | Source | Ops | Match | Confidence |
|---|---|---|---|---|---|
| 1 | PAPDISVersion | `'PAP11'` | none | decision | high |
| 2 | PensionProviderId | *blank* | none | decision | high |
| 3 | EmployerId | `$p_employer_id` | truncate(len=40) | decision | high |
| 4 | Group | `$p_scheme_group` | truncate(len=40) | decision | high |
| 5 | SubGroup | *blank* | none | decision | high |
| 6 | PayPeriodStartDate | `$p_pay_period_start` | date(to=YYYY-MM-DD) | decision | high |
| 7 | PayPeriodEndDate | `$p_pay_period_end` | date(to=YYYY-MM-DD) | decision | high |
| 8 | ContributionDeductionDate | `$p_payment_date` | date(to=YYYY-MM-DD) | decision | high |
| 9 | FrequencyCode | `$p_frequency_code` | none | decision | high |
| 10 | TaxPeriod | `$p_tax_period` | none | decision | high |
| 11 | Title | `wd:title` | trim; truncate(len=35) | hint | high |
| 12 | Forename1 | `wd:forename1` | trim; truncate(len=35) | hint | high |
| 13 | Forename2 | `wd:forename2` | trim; truncate(len=35) | hint | high |
| 14 | Surname | `wd:surname` | trim; truncate(len=35) | hint | high |
| 15 | EmployeeId | `wd:employee_id` | trim; truncate(len=35) | hint | high |
| 16 | BirthDate | `wd:birth_date` | date(to=YYYY-MM-DD) | hint | high |
| 17 | Gender | `wd:gender` | trim; map(4 values) | decision | high |
| 18 | NationalInsuranceNumber | `wd:national_insurance_number` | remove_chars(chars= ); upper; trim; truncate(len=9) | hint | high |
| 19 | Address1 | `wd:address1` | trim; truncate(len=35) | hint | high |
| 20 | Address2 | `wd:address2` | trim; truncate(len=35) | decision | high |
| 21 | Address3 | `wd:address3` | trim; truncate(len=35) | hint | high |
| 22 | Address4 | `wd:address4` | trim; truncate(len=35) | hint | medium |
| 23 | Postcode | `wd:postcode` | trim; truncate(len=10) | hint | high |
| 24 | Country | `wd:country` | trim; truncate(len=35) | hint | high |
| 25 | EmailAddress | `wd:email_address` | trim; truncate(len=75) | hint | high |
| 26 | EmploymentStartDate | `wd:employment_start_date` | date(to=YYYY-MM-DD) | hint | high |
| 27 | ExitDate | `wd:exit_date` | date(to=YYYY-MM-DD) | decision | high |
| 28 | ExitReasonCode | `wd:exit_reason_code` | trim | decision | medium |
| 29 | AssessmentCode | `wd:assessment_code` | trim; map(10 values) | decision | medium |
| 30 | EventCode | `wd:event_code` | trim; default(value=0) | decision | medium |
| 31 | EventDate | `wd:event_date` | date(to=YYYY-MM-DD) | decision | medium |
| 32 | DeferralDate | `wd:deferral_date` | date(to=YYYY-MM-DD) | decision | medium |
| 33 | AEOptOutDate | `wd:ae_opt_out_date` | date(to=YYYY-MM-DD) | decision | medium |
| 34 | AEOptOutReference | *blank* | none | decision | high |
| 35 | EnrolmentCommunicationsIssuedDate | *blank* | none | decision | high |
| 36 | EmployerContributionsAmount | `wd:employer_contributions_amount` | number(decimals=2); default(value=0.00) | decision | high |
| 37 | EmployeeContributionsAmount | `wd:employee_contributions_amount` | number(decimals=2); default(value=0.00) | decision | high |
| 38 | AdditionalVoluntaryContributionsAmount | `wd:additional_voluntary_contributions_amount` | number(decimals=2) | decision | high |
| 39 | AdditionalVoluntaryContributionsPercent | *blank* | none | decision | high |
| 40 | PensionableEarningsAmount | `wd:pensionable_earnings_amount` | number(decimals=2) | decision | high |
| 41 | EmployerContributionsPercent | *blank* | none | decision | high |
| 42 | EmployeeContributionsPercent | *blank* | none | decision | high |
| 43 | SalarySacrificeIndicator | *blank* | none | decision | high |
| 44 | TotalGrossQualifyingEarningsAmount | `wd:total_gross_qualifying_earnings_amount` | number(decimals=2) | decision | high |
| 45 | WorkerExclusionCode | *blank* | none | decision | high |
| 46 | StatutoryLetterCode | *blank* | none | decision | high |
| 47 | IsIndividualAlreadyMemberOfQPS | *blank* | none | decision | high |
| 48 | ReenrolmentIndicator | *blank* | none | decision | high |
| 49 | SecondaryEmailAddress | *blank* | none | decision | high |
| 50 | StagingDate | *blank* | none | decision | high |
| 51 | CyclicalReenrolmentDate | *blank* | none | decision | high |
| 52 | MessageFunctionCode | `'0'` | none | decision | high |
| 53 | PayReferenceStartDate | *blank* | none | decision | high |
| 54 | PayReferenceEndDate | *blank* | none | decision | high |
| 55 | OptOutWindowEndDate | *blank* | none | decision | high |

## 5. Output
Format **csv**, delimiter `,`, quote `"` (only when needed, inner quotes doubled), header row True, encoding utf-8, line ending crlf. One record per per_worker_per_period.

## 6. Security
ISSG `ISSG_INT_PAPDIS_1_1_Outbound` (constrained, scoped to Organisations of the pay groups enrolled in this pension scheme) needs **Get** only, on the smallest domain set that covers the fields sent. Domain classes come from the SEC-004 crosswalk (inferred, not read from a tenant); confirm each domain in the tenant's policy before go-live.

| Domain | Class | Fields | Catalog columns it exposes | Per mapped field |
|---|---|---|---|---|
| Person Data: Home Address | contact | Address1, Address2, Address3, Address4, Postcode, Country | 62 | 10.3 ⚠ |
| Reports: Pay Calculation Results for Worker (Results) | compensation | EmployerContributionsAmount, EmployeeContributionsAmount, AdditionalVoluntaryContributionsAmount, PensionableEarningsAmount, TotalGrossQualifyingEarningsAmount | 84 | 16.8 ⚠ |
| Custom Object: UK Pension Enrolment | compensation (set in decisions) | AssessmentCode, EventCode, EventDate, DeferralDate, AEOptOutDate | not in catalog | n/a |
| Public Reporting Items | public | Title, Forename1, Forename2, Surname | 618 | 154.5 ⚠ |
| Worker Data: Current Staffing Information | employment | EmployeeId, EmploymentStartDate, ExitDate | 86 | 28.7 ⚠ |
| Worker Data: Terminations | employment | ExitReasonCode | 4 | 4.0 |
| Person Data: Work Email | contact | EmailAddress | 9 | 9.0 |
| Person Data: Government IDs | gov_id | NationalInsuranceNumber | 9 | 9.0 |
| Person Data: Reporting Gender | special_category | Gender | 1 | 1.0 |
| Person Data: Date of Birth | special_category | BirthDate | 3 | 3.0 |

- ⚠ Person Data: Home Address exposes 62 catalog columns for 6 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them
- ⚠ Reports: Pay Calculation Results for Worker (Results) exposes 84 catalog columns for 5 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them
- ⚠ Public Reporting Items exposes 618 catalog columns for 4 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them
- ⚠ Worker Data: Current Staffing Information exposes 86 catalog columns for 3 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them

Classes sent: **public** (6), **internal** (7), **employment** (4), **contact** (7), **compensation** (10), **gov_id** (1), **special_category** (2). Highest: **special_category**.

Transport: sftp, payload encrypted with pgp, key owner Payroll systems lead (holds the provider's public key; rotates on the provider's notice). Keys and credentials live in the tenant's credential store, never in the repository.

Owners: integration HRIS integration lead; data Head of Payroll.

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
- DEC-002 (unknown) on AssessmentCode: 1 of 6 people affected
- DEC-003 (default) on EventCode: 0 of 6 people affected
- row 4 · Gender: mandatory field is blank

Files: `out/test/raas_sample.xml|json`, `out/test/output_runtime.csv`, `out/test/output_xslt.csv`, `out/test/test_report.json`.

## 10. Deployment checklist (manual; the engine never writes to a tenant)
1. Create ISU and ISSG; add the domains in section 6; activate pending security policy changes.
2. Build the custom report from `report_definition.yaml`; enable as web service; share with the ISU.
3. Create the document transformation from `transform.xslt`.
4. Configure the EIB (Enterprise Interface Builder) outbound integration system, launch parameters and transport.
5. Run in a sandbox with the parallel test file; compare with the supplier's validator; sign off; schedule.

## 11. Traceability
Supplier field -> concept -> Workday column -> domain, in `out/mapping.yaml`.