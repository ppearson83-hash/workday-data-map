# Disclosure record: Xero Payroll UK (period payroll export)

| | |
|---|---|
| Recipient | Xero Payroll UK (period payroll export) |
| Purpose | Give the payroll provider the starters, leavers and base pay of one company for one pay period, from the HR record, so that nobody retypes them. A payroll administrator locks the period's export; a rerun gives the same bytes, and after a correction only what changed. It is a file only: nothing here pays anyone (SEC-002). |
| Frequency | per pay period, and again after a correction |
| Delivery | https_api |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-5a732fa309` |

## Personal fields sent (12)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| employee.firstName | Legal first name | internal | no | M |  |
| employee.lastName | Legal last name (surname) | internal | no | M |  |
| employee.dateOfBirth | Date of birth | gov_id | no | M |  |
| employee.gender | Gender (legal or sex) | gov_id | no | M |  |
| employee.email | Work email address | internal | no | O | The provider sends the payslip notice and the employee's sign-in invitation to this address |
| employee.startDate | Start date | employment | no | O | Pay for a starter is pro-rated from the start date |
| employee.endDate | Termination or leaving date | employment | no | O | Final pay for a leaver is worked out to the last day employed |
| employment.employeeNumber | Employee ID or payroll number | internal | no | M |  |
| employment.startDate | Hire date (most recent) | employment | no | M |  |
| salaryAndWages.annualSalary | Annual base salary | compensation | no | M |  |
| salaryAndWages.effectiveFrom | Effective from | compensation | no | M |  |
| salaryAndWages.paymentType | Payment type | compensation | no | M |  |

## Fields left blank (0)

- None

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
