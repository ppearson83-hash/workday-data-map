# Disclosure register

Which recipient receives which personal field, across every integration built here (INT-014). Rebuilt by `python -m ie build`; the detail is in each `out/DISCLOSURE.md`.

| What it is | census (Group risk insurer salary census (illustrative)) | papdis (PAPDIS (UK workplace pension providers)) | scim (SCIM 2.0 identity target (any SaaS app with a SCIM /Users endpoint)) |
|---|---|---|---|
| Account active (SCIM active) |  |  | public |
| Additional voluntary contributions amount |  | compensation |  |
| Annual base salary | employment |  |  |
| Auto-enrolment worker assessment category |  | compensation |  |
| Date of birth | special_category | special_category |  |
| Department or supervisory organization |  |  | public |
| Employee ID or payroll number | employment | employment | employment |
| Employee contribution amount |  | compensation |  |
| Employer contribution amount |  | compensation |  |
| Event code |  | compensation |  |
| Event date |  | compensation |  |
| Exit date |  | employment |  |
| Exit reason code |  | employment |  |
| Gender (legal or sex) | special_category | special_category |  |
| Hire date (most recent) |  | employment |  |
| Home address line 1 |  | contact |  |
| Home address line 2 |  | contact |  |
| Job title or business title |  |  | employment |
| Legal first name | public | public |  |
| Legal last name (surname) | public | public |  |
| Manager employee ID |  |  | employment |
| Opt-out date |  | compensation |  |
| Pensionable earnings or pensionable pay |  | compensation |  |
| Postcode or ZIP |  | contact |  |
| Postponement or deferral date |  | compensation |  |
| Preferred first name |  |  | public |
| Preferred full name or display name |  |  | public |
| Preferred last name |  |  | public |
| Title or salutation |  | public |  |
| Total gross qualifying earnings amount |  | compensation |  |
| User name or login |  |  | internal |
| Work email address |  |  | contact |

Cells show the sensitivity class of the field sent; empty means not sent.
