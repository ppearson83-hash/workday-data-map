# Disclosure record: SCIM 2.0 identity target (any SaaS app with a SCIM /Users endpoint)

| | |
|---|---|
| Recipient | SCIM 2.0 identity target (any SaaS app with a SCIM /Users endpoint) |
| Purpose | Provision and deprovision worker accounts in a SaaS application that exposes a SCIM 2.0 /Users endpoint, so joiners get access on day one and leavers lose it on termination. |
| Frequency | every 15 minutes (changes) |
| Delivery | https_api |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-bca21afb98` |

## Personal fields sent (10)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| externalId | Employee ID or payroll number | employment | no | M |  |
| userName | User name or login | internal | no | M |  |
| name.givenName | Preferred first name | public | no | O | Shown on the user's profile and in sharing dialogs in the app |
| name.familyName | Preferred last name | public | no | O | Shown on the user's profile and in sharing dialogs in the app |
| displayName | Preferred full name or display name | public | no | O | The name colleagues search for in the app directory |
| title | Job title or business title | employment | no | O | Shown in the app directory so colleagues can tell people with the same name apart |
| emails.work.value | Work email address | contact | no | O | The app sends sign-in links and notifications to the work email |
| active | Account active (SCIM active) | public | no | M |  |
| enterprise:department | Department or supervisory organization | public | no | O | The app grants group access by department |
| enterprise:manager.value | Manager employee ID | employment | no | O | Approvals in the app route to the user's manager |

## Fields left blank (2)

- enterprise:employeeNumber (Employee ID or payroll number): optional, no reason to send
- enterprise:costCenter (Cost center): optional, no reason to send

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
