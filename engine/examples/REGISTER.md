# Disclosure register

Which recipient receives which personal field, across every integration built here (INT-014). Rebuilt by `python -m ie build`; the detail is in each `out/DISCLOSURE.md`.

| What it is | bank_payment_fixed (Payroll bank credit file (UK, fixed width)) | blueprint_employment (Free-to-run blueprint schema) | blueprint_external_ref (Free-to-run blueprint schema) | blueprint_person (Free-to-run blueprint schema) | census (Group risk insurer salary census (illustrative)) | papdis (PAPDIS (UK workplace pension providers)) | payment_pain001 (Supplier payment file (ISO 20022 pain.001 credit transfer)) | payroll_export_xero (Xero Payroll UK (period payroll export)) | scim (SCIM 2.0 identity target (any SaaS app with a SCIM /Users endpoint)) |
|---|---|---|---|---|---|---|---|---|---|
| Account active (SCIM active) |  |  |  |  |  |  |  |  | active (public) |
| Additional voluntary contribution amount |  |  |  |  |  | AdditionalVoluntaryContributionsAmount (compensation) |  |  |  |
| Annual base salary |  |  |  |  | AnnualSalary (employment) |  |  | salaryAndWages.annualSalary (compensation) |  |
| Auto-enrolment event code |  |  |  |  |  | EventCode (compensation) |  |  |  |
| Auto-enrolment event date |  |  |  |  |  | EventDate (compensation) |  |  |  |
| Auto-enrolment worker assessment category |  |  |  |  |  | AssessmentCode (compensation) |  |  |  |
| Bank account holder name | DestinationName (public) |  |  |  |  |  |  |  |  |
| Bank account number | DestinationAccount (bank) |  |  |  |  |  |  |  |  |
| Bank sort code or routing number | DestinationSortCode (bank) |  |  |  |  |  |  |  |  |
| Cdtr |  |  |  |  |  |  | Cdtr (contact) |  |  |
| Date of birth |  |  |  |  | DateOfBirth (special_category) | BirthDate (special_category) |  | employee.dateOfBirth (gov_id) |  |
| Department or supervisory organization |  |  |  |  |  |  |  |  | enterprise:department (public) |
| Effective from |  |  |  |  |  |  |  | salaryAndWages.effectiveFrom (compensation) |  |
| Employee ID or payroll number |  | worker_number (employment) | external_id (public) |  | EmployeeId (employment) | EmployeeId (employment) |  | employment.employeeNumber (internal) | externalId (employment) |
| Employee contribution amount |  |  |  |  |  | EmployeeContributionsAmount (compensation) |  |  |  |
| Employer contribution amount |  |  |  |  |  | EmployerContributionsAmount (compensation) |  |  |  |
| Employment status (active or terminated) |  | status (public) |  |  |  |  |  |  |  |
| End to end id |  |  |  |  |  |  | EndToEndId (internal) |  |  |
| Gender (legal or sex) |  |  |  |  | Gender (special_category) |  |  | employee.gender (gov_id) |  |
| Gross qualifying earnings |  |  |  |  |  | TotalGrossQualifyingEarningsAmount (compensation) |  |  |  |
| Hire date (most recent) |  | hire_date (employment) |  |  |  | EmploymentStartDate (employment) |  | employment.startDate (employment) |  |
| Home address line 1 |  |  |  |  |  | Address1 (contact) |  |  |  |
| Home address line 2, or town when there is no line 2 |  |  |  |  |  | Address2 (contact) |  |  |  |
| IBAN |  |  |  |  |  |  | CdtrAcct (bank) |  |  |
| Instd amt |  |  |  |  |  |  | InstdAmt (internal) |  |  |
| Internal id |  |  | internal_id (public) |  |  |  |  |  |  |
| Job title or business title |  | business_title (employment) |  |  |  |  |  |  | title (employment) |
| Legal first name |  |  |  |  | Forename (public) | Forename1 (public) |  | employee.firstName (internal) |  |
| Legal last name (surname) |  |  |  |  | Surname (public) | Surname (public) |  | employee.lastName (internal) |  |
| Legal name family |  |  |  | legal_name__family (public) |  |  |  |  |  |
| Legal name given |  |  |  | legal_name__given (public) |  |  |  |  |  |
| Manager employee ID |  |  |  |  |  |  |  |  | enterprise:manager.value (employment) |
| Net pay for period | Amount (compensation) |  |  |  |  |  |  |  |  |
| Opt-out date |  |  |  |  |  | AEOptOutDate (compensation) |  |  |  |
| Original hire date |  | original_hire_date (employment) |  |  |  |  |  |  |  |
| Pay currency |  |  |  |  |  |  | Ccy (internal) |  |  |
| Payment type |  |  |  |  |  |  |  | salaryAndWages.paymentType (compensation) |  |
| Pension scheme exit date |  |  |  |  |  | ExitDate (employment) |  |  |  |
| Pension scheme exit reason |  |  |  |  |  | ExitReasonCode (employment) |  |  |  |
| Pensionable earnings or pensionable pay |  |  |  |  |  | PensionableEarningsAmount (compensation) |  |  |  |
| Person id |  | person_id (public) |  |  |  |  |  |  |  |
| Postcode or ZIP |  |  |  |  |  | Postcode (contact) |  |  |  |
| Postponement or deferral date |  |  |  |  |  | DeferralDate (compensation) |  |  |  |
| Preferred family name |  |  |  | preferred_family_name (public) |  |  |  |  |  |
| Preferred first name |  |  |  |  |  |  |  |  | name.givenName (public) |
| Preferred full name or display name |  |  |  | preferred_name (public) |  |  |  |  | displayName (public) |
| Preferred given name |  |  |  | preferred_given_name (public) |  |  |  |  |  |
| Preferred last name |  |  |  |  |  |  |  |  | name.familyName (public) |
| Public id |  |  |  | public_id (employment) |  |  |  |  |  |
| Reporting gender, or gender when none is recorded |  |  |  |  |  | Gender (special_category) |  |  |  |
| Start date |  |  |  |  |  |  |  | employee.startDate (employment) |  |
| Termination or leaving date |  | termination_date (employment) |  |  |  |  |  | employee.endDate (employment) |  |
| Title or salutation |  |  |  |  |  | Title (public) |  |  |  |
| User name or login |  |  |  | work_email (contact) |  |  |  |  | userName (internal) |
| Ustrd |  |  |  |  |  |  | Ustrd (internal) |  |  |
| Work email address |  |  |  |  |  |  |  | employee.email (internal) | emails.work.value (contact) |
| Workday internal ID (WID) |  | id (public) |  | id (public) |  |  |  |  |  |
| Worker type (employee or contingent) |  | worker_type (employment) |  |  |  |  |  |  |  |

Each cell names the supplier field and its sensitivity class; empty means not sent.
