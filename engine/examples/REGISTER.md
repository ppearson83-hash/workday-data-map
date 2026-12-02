# Disclosure register

Which recipient receives which personal field, across every integration built here (INT-014). Rebuilt by `python -m ie build`; the detail is in each `out/DISCLOSURE.md`.

| What it is | census (Group risk insurer salary census (illustrative)) | papdis (PAPDIS (UK workplace pension providers)) | scim (SCIM 2.0 identity target (any SaaS app with a SCIM /Users endpoint)) |
|---|---|---|---|
| Account active (SCIM active) |  |  | active (public) |
| Additional voluntary contribution amount |  | AdditionalVoluntaryContributionsAmount (compensation) |  |
| Annual base salary | AnnualSalary (employment) |  |  |
| Auto-enrolment assessment category (worker type) |  | AssessmentCode (compensation) |  |
| Auto-enrolment event code |  | EventCode (compensation) |  |
| Auto-enrolment event date |  | EventDate (compensation) |  |
| Auto-enrolment opt-out date |  | AEOptOutDate (compensation) |  |
| Date of birth | DateOfBirth (special_category) | BirthDate (special_category) |  |
| Department or supervisory organization |  |  | enterprise:department (public) |
| Employee ID or payroll number | EmployeeId (employment) | EmployeeId (employment) | externalId (employment) |
| Employee contribution amount |  | EmployeeContributionsAmount (compensation) |  |
| Employer contribution amount |  | EmployerContributionsAmount (compensation) |  |
| Gender (legal or sex) | Gender (special_category) | Gender (special_category) |  |
| Gross qualifying earnings |  | TotalGrossQualifyingEarningsAmount (compensation) |  |
| Hire date (most recent) |  | EmploymentStartDate (employment) |  |
| Home address line 1 |  | Address1 (contact) |  |
| Home address line 2, or town when there is no line 2 |  | Address2 (contact) |  |
| Job title or business title |  |  | title (employment) |
| Legal first name | Forename (public) | Forename1 (public) |  |
| Legal last name (surname) | Surname (public) | Surname (public) |  |
| Manager employee ID |  |  | enterprise:manager.value (employment) |
| Pension scheme exit date |  | ExitDate (employment) |  |
| Pension scheme exit reason |  | ExitReasonCode (employment) |  |
| Pensionable earnings |  | PensionableEarningsAmount (compensation) |  |
| Postcode or ZIP |  | Postcode (contact) |  |
| Postponement (deferral) end date |  | DeferralDate (compensation) |  |
| Preferred first name |  |  | name.givenName (public) |
| Preferred full name or display name |  |  | displayName (public) |
| Preferred last name |  |  | name.familyName (public) |
| Title or salutation |  | Title (public) |  |
| User name or login |  |  | userName (internal) |
| Work email address |  |  | emails.work.value (contact) |

Each cell names the supplier field and its sensitivity class; empty means not sent.
