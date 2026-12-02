# Disclosure register

Which recipient receives which personal field, across every integration built here (INT-014). Rebuilt by `python -m ie build`; the detail is in each `out/DISCLOSURE.md`.

| What it is | census (Group risk insurer salary census (illustrative)) | papdis (PAPDIS (UK workplace pension providers)) | scim (SCIM 2.0 identity target (any SaaS app with a SCIM /Users endpoint)) |
|---|---|---|---|
| Account active (SCIM active) |  |  | active (public) |
| Additional voluntary contributions amount |  | AdditionalVoluntaryContributionsAmount (compensation) |  |
| Annual base salary | AnnualSalary (employment) |  |  |
| Auto-enrolment worker assessment category |  | AssessmentCode (compensation) |  |
| Date of birth | DateOfBirth (special_category) | BirthDate (special_category) |  |
| Department or supervisory organization |  |  | enterprise:department (public) |
| Employee ID or payroll number | EmployeeId (employment) | EmployeeId (employment) | externalId (employment) |
| Employee contribution amount |  | EmployeeContributionsAmount (compensation) |  |
| Employer contribution amount |  | EmployerContributionsAmount (compensation) |  |
| Event code |  | EventCode (compensation) |  |
| Event date |  | EventDate (compensation) |  |
| Exit date |  | ExitDate (employment) |  |
| Exit reason code |  | ExitReasonCode (employment) |  |
| Gender (legal or sex) | Gender (special_category) | Gender (special_category) |  |
| Hire date (most recent) |  | EmploymentStartDate (employment) |  |
| Home address line 1 |  | Address1 (contact) |  |
| Home address line 2 |  | Address2 (contact) |  |
| Job title or business title |  |  | title (employment) |
| Legal first name | Forename (public) | Forename1 (public) |  |
| Legal last name (surname) | Surname (public) | Surname (public) |  |
| Manager employee ID |  |  | enterprise:manager.value (employment) |
| Opt-out date |  | AEOptOutDate (compensation) |  |
| Pensionable earnings or pensionable pay |  | PensionableEarningsAmount (compensation) |  |
| Postcode or ZIP |  | Postcode (contact) |  |
| Postponement or deferral date |  | DeferralDate (compensation) |  |
| Preferred first name |  |  | name.givenName (public) |
| Preferred full name or display name |  |  | displayName (public) |
| Preferred last name |  |  | name.familyName (public) |
| Title or salutation |  | Title (public) |  |
| Total gross qualifying earnings amount |  | TotalGrossQualifyingEarningsAmount (compensation) |  |
| User name or login |  |  | userName (internal) |
| Work email address |  |  | emails.work.value (contact) |

Each cell names the supplier field and its sensitivity class; empty means not sent.
