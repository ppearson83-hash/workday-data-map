# Functional Design: PAPDIS (UK workplace pension providers) interface

| | |
|---|---|
| Integration | `INT_PAPDIS_1_1_Outbound` |
| Supplier / standard | Payroll and Pension Data Interface Standard (PAPDIS) 1.1 (https://pensionsync.zendesk.com/hc/en-us/article_attachments/360020133078/PAPDIS_Version_1.1_FINAL__1_.pdf) |
| Direction | outbound (Workday to supplier) |
| Status | DRAFT, generated 2026-12-01 by the spec-to-integration engine. Needs functional sign-off. |

## 1. Purpose
Each pay period, send per-worker pension data from Workday payroll to a UK workplace pension provider (or middleware) in the PAPDIS CSV format: worker identity and address, employment dates, automatic enrolment assessment and events, opt-outs and exits, pensionable or qualifying earnings, and the employer, employee and AVC contributions deducted, so the provider can enrol members and reconcile contributions.

## 2. Scope and frequency
- **Frequency:** per pay period (one file per recipient per pay period; aggregate multiple pay runs in a tax period)
- **Delivery:** sftp, file name `PAPDIS_{employer_id}_{date:YYYYMMDD}_{seq}.csv`
- **Mode:** full (every run sends the full population for the period)
## 3. Population
Workers paid in the pay period who are in scope of automatic enrolment or in the pension scheme, for the employer(s) the recipient accepts.

- Workers paid in the pay period whose pay is assessed for automatic enrolment, including excluded workers when the recipient wants them (AssessmentCode 0)
- Active pension scheme members with contributions deducted in the period
- Leavers and members who ceased membership or opted out in the period (ExitDate / AEOptOutDate set)
- Full data in every submission, including unchanged address data
- Defined contribution schemes only
- Multiple employers in one file only if the recipient accepts it

## 4. Field mapping
55 supplier fields. Sources: 18 blank, 2 constant, 7 parameter, 28 workday. **6 need a functional decision or confirmation** (marked ⚠).

| # | Supplier field | Req | Meaning | Workday source | Rule |
|---|---|---|---|---|---|
| 1 | PAPDISVersion | M | Version of PAPDIS being used, 'PAP' + 2 digits; current version PAP11. File is rejected if missing or incorrec | Constant "PAP11" | none |
| 2 | PensionProviderId | O | Code or name identifying the pension provider (or middleware) that receives the file, so the recipient can che | Always blank | none |
| 3 | EmployerId | M | Employer identifier issued by the pension provider. | Run parameter *employer_id* | truncate(len=40) |
| 4 | Group | M | Employer/pension sub-identifier (group or scheme) the worker belongs to. Mandatory for MessageFunctionCode 0,  | Run parameter *scheme_group* | truncate(len=40) |
| 5 | SubGroup | O | Second sub-identifier, defined by the recipient. | Always blank | none |
| 6 | PayPeriodStartDate | M | Start date of the pay period containing the contribution deduction (pay) date. May differ from the pay referen | Run parameter *pay_period_start* | date(to=YYYY-MM-DD) |
| 7 | PayPeriodEndDate | M | End date of the pay period containing the contribution deduction (pay) date. May differ from the pay reference | Run parameter *pay_period_end* | date(to=YYYY-MM-DD) |
| 8 | ContributionDeductionDate | M | Pay date on which contributions were deducted. Used to detect duplicate submissions. | Run parameter *payment_date* | date(to=YYYY-MM-DD) |
| 9 | FrequencyCode | M | Frequency of the payroll period. | Run parameter *frequency_code* | none |
| 10 | TaxPeriod | M | Tax period of the contribution deduction. Monthly 01-12; weekly-based 01-56 (never 55). Used to detect duplica | Run parameter *tax_period* | none |
| 11 | Title | O | Employee's title, used in communications. Free text in the standard; individual recipients may restrict values | Legal Name - Title | trim; truncate(len=35) |
| 12 | Forename1 | M | Employee's first forename. A-Z, a-z, space, apostrophe, hyphen; first character must be alphabetic. | Legal Name - First Name | trim; truncate(len=35) |
| 13 | Forename2 | O | Employee's second forename, useful as a secondary identifier. Same character rules as Forename1. | Legal Name - Middle Name | trim; truncate(len=35) |
| 14 | Surname | M | Employee's surname. Same character rules as Forename1. | Legal Name - Last Name | trim; truncate(len=35) |
| 15 | EmployeeId | M | Primary identifier of the employee, unique within the employer's payroll (payroll, HR or RTI number). Must not | Employee ID | trim; truncate(len=35) |
| 16 | BirthDate | M | Employee's date of birth. Not in the future and not more than 130 years ago. | Date of Birth | date(to=YYYY-MM-DD) |
| 17 | Gender | M | Employee's current legal gender. | Reporting Gender | trim; map(4 values) |
| 18 | NationalInsuranceNumber | O | National Insurance number: 2 letters, 6 digits, then A, B, C, D or a space. Leave blank if not known; temporar | Identification Number | remove_chars(chars= ); upper; trim; truncate(len=9) |
| 19 | Address1 | M | Address line 1. Send the full address every time. | Address Line 1 | trim; truncate(len=35) |
| 20 | Address2 | M | Address line 2. | Address Line 2 | trim; truncate(len=35) |
| 21 | Address3 | O | Address line 3. | Address Line 3 | trim; truncate(len=35) |
| 22 | Address4 | O | Address line 4. | Address Line 4 | trim; truncate(len=35) |
| 23 | Postcode | O | Employee's UK postcode. Must be provided if known, otherwise blank. (Some providers allow 12 characters for no | Postal Code | trim; truncate(len=10) |
| 24 | Country | O | Country of residence for address purposes. | Country Code | trim; truncate(len=35) |
| 25 | EmailAddress | O | Primary email address. Pensions BIB recommends the individual's work email address. | Email - Primary Work | trim; truncate(len=75) |
| 26 | EmploymentStartDate | M | Date the employee started employment with the employer (original start date, including TUPE/payroll transfers) | Hire Date | date(to=YYYY-MM-DD) |
| 27 | ExitDate | O | Date the employee leaves the pension scheme. Complete when an exit occurs, otherwise blank. Not later than Pay | Termination Date - All | date(to=YYYY-MM-DD) |
| 28 | ExitReasonCode | C | Reason for leaving the scheme. AE opt-outs use AEOptOutDate, not code 2. | CF_PAPDIS_Exit_Reason | trim ⚠ |
| 29 | AssessmentCode | O | Automatic enrolment assessment outcome for the worker; used with EventCode (valid combinations in Appendix A). | UK Pension Enrolment > Assessment Category (custom object) | trim; map(10 values); truncate(len=1) ⚠ |
| 30 | EventCode | M | Enrolment event that occurred in the period. Codes 1-4 must be used when the worker was enrolled, otherwise 0. | UK Pension Enrolment > Enrolment Event Code where Event Date is in the pay period (custom object) | trim; default(value=0) ⚠ |
| 31 | EventDate | C | Date of the enrolment event. Not later than PayPeriodEndDate. | UK Pension Enrolment > Enrolment Event Date (custom object) | date(to=YYYY-MM-DD) ⚠ |
| 32 | DeferralDate | C | Deferred (next) assessment date after postponement: the day after the postponement period ends. | UK Pension Enrolment > Postponement End Date (custom object) | date(to=YYYY-MM-DD) ⚠ |
| 33 | AEOptOutDate | C | Date a valid automatic enrolment opt-out notice was received. | UK Pension Enrolment > Opt-out Date (custom object) | date(to=YYYY-MM-DD) ⚠ |
| 34 | AEOptOutReference | O | Opt-out reference issued by the pension provider, if used. Automatic enrolment opt-outs only. | Always blank | none |
| 35 | EnrolmentCommunicationsIssuedDate | O | Date enrolment communications were issued to the worker (not the postponement notice date). | Always blank | none |
| 36 | EmployerContributionsAmount | M | Employer pension contribution for the period, including sacrificed amounts under salary sacrifice. Negatives a | Payroll Results (Completed) | number(decimals=2); default(value=0.00) |
| 37 | EmployeeContributionsAmount | M | Employee pension contribution for the period (core, excluding AVCs); 0.00 under salary sacrifice. Negatives ma | Payroll Results (Completed) | number(decimals=2); default(value=0.00) |
| 38 | AdditionalVoluntaryContributionsAmount | O | Employee AVC amount, reported separately from core contributions. Should be 0.00 under salary sacrifice. | Payroll Results (Completed) | number(decimals=2) |
| 39 | AdditionalVoluntaryContributionsPercent | O | AVC percentage. | Always blank | none |
| 40 | PensionableEarningsAmount | O | Pensionable pay used to calculate contributions (banded amount if band earnings; pre-sacrifice amount under sa | Payroll Results (Completed) | number(decimals=2) |
| 41 | EmployerContributionsPercent | O | Employer contribution percentage; under salary sacrifice, the pre-sacrifice combined rate. | Always blank | none |
| 42 | EmployeeContributionsPercent | O | Core employee contribution percentage, excluding AVCs. Expected to be 0 under salary sacrifice. | Always blank | none |
| 43 | SalarySacrificeIndicator | C | Whether salary sacrifice applies to this worker's contributions. | Always blank | none |
| 44 | TotalGrossQualifyingEarningsAmount | O | Total gross (unbanded) qualifying earnings used to assess the worker, not banded qualifying earnings. Mandator | Payroll Results (Completed) | number(decimals=2) |
| 45 | WorkerExclusionCode | O | Reason the worker is excluded from assessment. Recommended when AssessmentCode is 0. | Always blank | none |
| 46 | StatutoryLetterCode | O | Statutory letter template to use for worker communications. | Always blank | none |
| 47 | IsIndividualAlreadyMemberOfQPS | O | Whether the worker is already an active member of a qualifying pension scheme. Mandatory for MessageFunctionCo | Always blank | none |
| 48 | ReenrolmentIndicator | O | Re-enrolment indicator (e.g. previously opted out / ceased; assess only at cyclical re-enrolment). | Always blank | none |
| 49 | SecondaryEmailAddress | O | Alternative email address, e.g. used if the primary address fails (typically personal email). | Always blank | none |
| 50 | StagingDate | O | Employer's automatic enrolment staging (duties start) date. Recommended if known; blank is treated as post-sta | Always blank | none |
| 51 | CyclicalReenrolmentDate | O | Employer's cyclical re-enrolment date on which all workers must be reassessed. If blank may be derived as stag | Always blank | none |
| 52 | MessageFunctionCode | O | Business purpose of the record/file. 5-99 reserved for PAPDIS; 100+ user-defined. This spec assumes 0. | Constant "0" | none |
| 53 | PayReferenceStartDate | O | Explicit start of the AE pay reference period. Mandatory for calendar-based pay reference periods; blank means | Always blank | none |
| 54 | PayReferenceEndDate | O | Explicit end of the AE pay reference period. Mandatory for calendar-based pay reference periods; blank means t | Always blank | none |
| 55 | OptOutWindowEndDate | O | Last day of the one-calendar-month statutory opt-out window. | Always blank | none |

## 5. Value mappings
**Gender** (Reporting Gender)

| Workday value | Supplier code |
|---|---|
| Male | M |
| Female | F |
| *anything else* | "" |

**AssessmentCode** (UK Pension Enrolment > Assessment Category (custom object))

| Workday value | Supplier code |
|---|---|
| Excluded | 0 |
| Eligible Jobholder | 1 |
| Non-Eligible Jobholder | 2 |
| Entitled Worker | 3 |
| Not provided / unknown |  |
| *anything else* | "" |


## 6. Decisions and open questions
- **ExitReasonCode** (C): source is a calculated field / custom object not in the core catalog; build and confirm in tenant
- **AssessmentCode** (O): source is a calculated field / custom object not in the core catalog; build and confirm in tenant; value map proposed from supplier meanings; confirm against tenant reference values
- **EventCode** (M): source is a calculated field / custom object not in the core catalog; build and confirm in tenant
- **EventDate** (C): source is a calculated field / custom object not in the core catalog; build and confirm in tenant
- **DeferralDate** (C): source is a calculated field / custom object not in the core catalog; build and confirm in tenant
- **AEOptOutDate** (C): source is a calculated field / custom object not in the core catalog; build and confirm in tenant

Decisions already taken (from `decisions.yaml`):
- `papdis_version`: Fixed by the standard
- `pension_provider_id`: Optional; provider identifies itself by EmployerId
- `employer_id`: Issued by the provider; held on the integration as a launch parameter
- `group`: One scheme group per integration run; split runs per group if a client has several
- `sub_group`: {'kind': 'blank'}
- `pay_period_start_date`: Prompt on the report; same value for every row
- `pay_period_end_date`: {'kind': 'parameter', 'name': 'pay_period_end'}
- `contribution_deduction_date`: {'kind': 'parameter', 'name': 'payment_date'}
- `frequency_code`: Pay group frequency is per run, not per worker
- `tax_period`: UK tax period of the payment date (01-12 / 01-56)
- `address2`: PAPDIS makes Address2 mandatory; many UK addresses have one line. Found by the engine's spec validator on synthetic data.
- `gender`: Decided 2026-12-01 (Phill: take the recommended option). PAPDIS accepts only M/F. Workday's Reporting Gender exists for binary-only statutory reporting, so use it, falling back to Gender. Any other value is sent blank and listed as an exception for HR to set Reporting Gender; the provider rejects that row until fixed.

- `exit_date`: {'kind': 'workday', 'table': 'worker', 'column': 'termination_date', 'calculated_field': 'CF_PAPDIS_Exit_Date: Termination Date if it falls on or before Pay Period End Date, else blank'}
- `exit_reason_code`: Code 2 (ceased membership, still employed) is a manual pension event; out of scope for v1
- `assessment_code`: {'kind': 'workday', 'calculated_field': 'UK Pension Enrolment > Assessment Category (custom object)', 'confidence': 'medium'}
- `event_code`: Default 0 (no enrolment event) keeps the mandatory field valid
- `event_date`: {'kind': 'workday', 'calculated_field': 'UK Pension Enrolment > Enrolment Event Date (custom object)', 'confidence': 'medium'}
- `deferral_date`: {'kind': 'workday', 'calculated_field': 'UK Pension Enrolment > Postponement End Date (custom object)', 'confidence': 'medium'}
- `ae_opt_out_date`: {'kind': 'workday', 'calculated_field': 'UK Pension Enrolment > Opt-out Date (custom object)', 'confidence': 'medium'}
- `ae_opt_out_reference`: {'kind': 'blank'}
- `enrolment_communications_issued_date`: {'kind': 'blank'}
- `employer_contributions_amount`: {'kind': 'workday', 'table': 'worker', 'column': 'payroll_results_completed', 'calculated_field': 'CF_PAPDIS_ER_Amount: sum of pay result lines, deduction code PEN_ER, payment date = prompt Payment Date'}
- `employee_contributions_amount`: {'kind': 'workday', 'table': 'worker', 'column': 'payroll_results_completed', 'calculated_field': 'CF_PAPDIS_EE_Amount: sum of pay result lines, deduction code PEN_EE, payment date = prompt Payment Date'}
- `additional_voluntary_contributions_amount`: {'kind': 'workday', 'table': 'worker', 'column': 'payroll_results_completed', 'calculated_field': 'CF_PAPDIS_AVC_Amount: sum of pay result lines, deduction code PEN_AVC'}
- `additional_voluntary_contributions_percent`: {'kind': 'blank'}
- `pensionable_earnings_amount`: {'kind': 'workday', 'table': 'worker', 'column': 'payroll_results_completed', 'calculated_field': 'CF_PAPDIS_Pensionable_Pay: sum of pay result lines in balance PENSIONABLE_PAY for the payment'}
- `employer_contributions_percent`: Amounts are sent; percentages optional
- `employee_contributions_percent`: {'kind': 'blank'}
- `salary_sacrifice_indicator`: No salary sacrifice scheme at this client (assumed)
- `total_gross_qualifying_earnings_amount`: {'kind': 'workday', 'table': 'worker', 'column': 'payroll_results_completed', 'calculated_field': 'CF_PAPDIS_QE: sum of pay result lines in balance QUALIFYING_EARNINGS'}
- `worker_exclusion_code`: {'kind': 'blank'}
- `statutory_letter_code`: {'kind': 'blank'}
- `is_individual_already_member_of_qps`: {'kind': 'blank'}
- `reenrolment_indicator`: {'kind': 'blank'}
- `secondary_email_address`: {'kind': 'blank'}
- `staging_date`: {'kind': 'blank'}
- `cyclical_reenrolment_date`: {'kind': 'blank'}
- `message_function_code`: Enrol / receive contributions
- `pay_reference_start_date`: {'kind': 'blank'}
- `pay_reference_end_date`: {'kind': 'blank'}
- `opt_out_window_end_date`: {'kind': 'blank'}

## 7. Data protection
The file carries personal data to a third party. Fields and the Workday security domains that guard them:
- **Custom object domain (define with the custom object)**: ExitReasonCode, AssessmentCode, EventCode, EventDate, DeferralDate, AEOptOutDate
- **Person Data: Date of Birth**: BirthDate
- **Person Data: Government IDs**: NationalInsuranceNumber
- **Person Data: Home Address**: Address1, Address2, Address3, Address4, Postcode, Country
- **Person Data: Reporting Gender**: Gender
- **Person Data: Work Email**: EmailAddress
- **Public Reporting Items**: Title, Forename1, Forename2, Surname
- **Reports: Pay Calculation Results for Worker (Results)**: EmployerContributionsAmount, EmployeeContributionsAmount, AdditionalVoluntaryContributionsAmount, PensionableEarningsAmount, TotalGrossQualifyingEarningsAmount
- **Worker Data: Current Staffing Information**: EmployeeId, EmploymentStartDate, ExitDate

Agree lawful basis, retention and the supplier's data processing terms before go-live. Transport must be encrypted (sftp).

## 8. Error handling (functional)
- Workers missing a mandatory value are reported on the integration event with the field name; the file is still sent for everyone else unless the supplier rejects partial files.
- Unmapped coded values are sent as the supplier's default and listed in the run's messages for HR to correct.
- The supplier's acknowledgement / rejection report is owned by the payroll/benefits team and checked each run.

## 9. Assumptions
Source: official PAPDIS Version 1.1 FINAL (Pensions BIB / BCS-IReeN-BASDA, dated 29 June 2015, PAPDISVersion value PAP11), read from a public copy hosted by pensionsync because papdis.org and plsa.co.uk could not be reached from this environment. No later public version (1.2 / PAP12) was found. Cross-checked against Smart Pension's "CSV Specification - PAPDIS 1.0 - PAP01" (Oct 2025) and its valid-papdis.csv template. Smart Pension uses only fields 1-43 (PAPDIS 1.0); the header spellings in that template match the 1.1 names used here. Assumptions and ambiguities: (1) M/C/O status is taken from Appendix D for MessageFunctionCode 0 (Enrol/ReceiveContributions), the normal per-pay-period file. Other message functions (1-4) change some statuses, for example TotalGrossQualifyingEarningsAmount and IsIndividualAlreadyMemberOfQPS are mandatory for 2 (assessment request). (2) The standard says CSV files have a title row of column names and "no header row and no trailer row", so this spec has one record type with header_row true. (3) Encoding and line ending are not specified. We assume utf-8 restricted to the HMRC character set, and CRLF line endings. File naming is "not specified, check with the recipient". (4) Quoting: text values (especially addresses) should be quoted, blank columns are left unquoted, and embedded quotes are not supported, so strip " from text values. (5) Every column must be present even when blank, because some recipients read by position. (6) Providers differ from the standard. Smart Pension marks AssessmentCode mandatory (the standard has O), uses Postcode length 12 (the standard has 10), treats PensionProviderId as rejected if wrong, and its sample CSV uses DD/MM/YYYY dates while every spec says YYYY-MM-DD. We follow the standard: YYYY-MM-DD, Postcode 10, AssessmentCode O. Override per provider. (7) Appendix D makes AEOptOutDate "C (28)", conditional on ExitReasonCode, although the notes say it is required whenever a member opts out. The condition text records both. (8) Gender allows only M/F (current legal gender). Workday values outside M/F need a client mapping decision. (9) Negative amounts are allowed with a leading minus but may be treated as zero, and must not be used for amendments. (10) TaxPeriod: monthly 01-12; weekly-based 01-56, never 55. Two digits, assumed zero-padded. (11) Defined contribution schemes only.

## 10. Test scenarios
1. Joiner in period, all mandatory fields present.
2. Leaver in period (termination date set, still included for the final period).
3. Names with apostrophes, accents and hyphens; addresses containing commas and quotes.
4. Optional fields blank.
5. A coded value with no mapping (falls back to default and is reported).
6. Over-long values truncated to the supplier maximum.

Automated run on synthetic data: 6 rows, 1 spec violations, runtime and in-Workday transform outputs identical.

## 11. Sign-off
| Role | Name | Date |
|---|---|---|
| Business owner | | |
| Functional lead | | |
| Supplier | | |