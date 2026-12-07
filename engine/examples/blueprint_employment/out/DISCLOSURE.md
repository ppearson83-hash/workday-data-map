# Disclosure record: Free-to-run blueprint schema

| | |
|---|---|
| Recipient | Free-to-run blueprint schema |
| Purpose | Extract Workday data into the blueprint table employment for a customer leaving Workday. The extract is written as a staging run that the target adapters read. |
| Frequency | once per migration run |
| Delivery | https_api |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-0f006e56a5` |

## Personal fields sent (9)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| id | Workday internal ID (WID) | public | no | M |  |
| person_id | Person id | public | no | M |  |
| worker_number | Employee ID or payroll number | employment | no | M |  |
| worker_type | Worker type (employee or contingent) | employment | no | M |  |
| status | Employment status (active or terminated) | public | no | M |  |
| hire_date | Hire date (most recent) | employment | no | O | The employment's start date; the new system dates the employment record from it |
| original_hire_date | Original hire date | employment | no | O | Service-based entitlements in the new system (leave accrual, long service) start from it |
| termination_date | Termination or leaving date | employment | no | O | A leaver must load as terminated with the date their employment ended |
| business_title | Job title or business title | employment | no | O | The title the worker shows on their profile; targets such as Salesforce Contact.Title read it (INT-042) |

## Fields left blank (0)

- None

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
