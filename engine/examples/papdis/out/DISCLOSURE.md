# Disclosure record: PAPDIS (UK workplace pension providers)

| | |
|---|---|
| Recipient | PAPDIS (UK workplace pension providers) |
| Purpose | Each pay period, send per-worker pension data from Workday payroll to a UK workplace pension provider (or middleware) in the PAPDIS CSV format: worker identity and address, employment dates, automatic enrolment assessment and events, opt-outs and exits, pensionable or qualifying earnings, and the employer, employee and AVC contributions deducted, so the provider can enrol members and reconcile contributions. |
| Frequency | per pay period (one file per recipient per pay period; aggregate multiple pay runs in a tax period) |
| Delivery | sftp |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-fafa4771a8` |

## Personal fields sent (22)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| Title | Title or salutation | public | no | O | Provider letters to members are addressed with the member's title |
| Forename1 | Legal first name | public | no | M |  |
| Surname | Legal last name (surname) | public | no | M |  |
| EmployeeId | Employee ID or payroll number | employment | no | M |  |
| BirthDate | Date of birth | special_category | yes | M |  |
| Gender | Reporting gender, or gender when none is recorded | special_category | yes | M |  |
| Address1 | Home address line 1 | contact | no | M |  |
| Address2 | Home address line 2, or town when there is no line 2 | contact | no | M |  |
| Postcode | Postcode or ZIP | contact | no | O | Statutory member letters go by post; an address without a postcode is not deliverable |
| EmploymentStartDate | Hire date (most recent) | employment | no | M |  |
| ExitDate | Pension scheme exit date | employment | no | O | The provider stops contributions and closes the membership on the leaving date |
| ExitReasonCode | Pension scheme exit reason | employment | no | C |  |
| AssessmentCode | Auto-enrolment worker assessment category | compensation | no | O | The provider applies the auto-enrolment duties (eligible, non-eligible, entitled) from this code |
| EventCode | Auto-enrolment event code | compensation | no | M |  |
| EventDate | Auto-enrolment event date | compensation | no | C |  |
| DeferralDate | Postponement or deferral date | compensation | no | C |  |
| AEOptOutDate | Opt-out date | compensation | no | C |  |
| EmployerContributionsAmount | Employer contribution amount | compensation | no | M |  |
| EmployeeContributionsAmount | Employee contribution amount | compensation | no | M |  |
| AdditionalVoluntaryContributionsAmount | Additional voluntary contribution amount | compensation | no | O | Members who pay AVCs must have them invested; the amount is the only way the provider learns of them |
| PensionableEarningsAmount | Pensionable earnings or pensionable pay | compensation | no | O | The provider checks contributions against pensionable pay for the scheme basis |
| TotalGrossQualifyingEarningsAmount | Gross qualifying earnings | compensation | no | O | Auto-enrolment contributions are assessed on qualifying earnings; the provider checks the minimum against it |

## Fields left blank (24)

- PensionProviderId (Pension provider id): agreed blank
- SubGroup (Sub group): agreed blank
- Forename2 (Legal middle name(s)): optional, no reason to send
- NationalInsuranceNumber (UK National Insurance number (NINO)): optional, no reason to send
- Address3 (Home address line 3): optional, no reason to send
- Address4 (Home address line 4): optional, no reason to send
- Country (Country): optional, no reason to send
- EmailAddress (Work email address): optional, no reason to send
- AEOptOutReference (AE opt out reference): agreed blank
- EnrolmentCommunicationsIssuedDate (Enrolment communications issued date): agreed blank
- AdditionalVoluntaryContributionsPercent (Additional voluntary contributions percent): agreed blank
- EmployerContributionsPercent (Employer contribution %): agreed blank
- EmployeeContributionsPercent (Employee contribution %): agreed blank
- SalarySacrificeIndicator (Salary sacrifice indicator): agreed blank
- WorkerExclusionCode (Worker exclusion code): agreed blank
- StatutoryLetterCode (Statutory letter code): agreed blank
- IsIndividualAlreadyMemberOfQPS (Is individual already member of QPS): agreed blank
- ReenrolmentIndicator (Reenrolment indicator): agreed blank
- SecondaryEmailAddress (Secondary email address): agreed blank
- StagingDate (Staging date): agreed blank
- CyclicalReenrolmentDate (Cyclical reenrolment date): agreed blank
- PayReferenceStartDate (Pay reference start date): agreed blank
- PayReferenceEndDate (Pay reference end date): agreed blank
- OptOutWindowEndDate (Opt out window end date): agreed blank

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
