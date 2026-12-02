# Disclosure record: Group risk insurer salary census (illustrative)

| | |
|---|---|
| Recipient | Group risk insurer salary census (illustrative) |
| Purpose | Send the insurer every covered employee's annual salary once a year (and on request) so group life and income protection cover is priced on current salaries. |
| Frequency | annual, on the policy renewal date |
| Delivery | sftp |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-afa96ce69a` |

## Personal fields sent (6)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| EmployeeId | Employee ID or payroll number | employment | no | M |  |
| Surname | Legal last name (surname) | public | no | M |  |
| Forename | Legal first name | public | no | M |  |
| DateOfBirth | Date of birth | special_category | yes | M |  |
| Gender | Gender (legal or sex) | special_category | yes | M |  |
| AnnualSalary | Annual base salary | employment | no | M |  |

## Fields left blank (0)

- None

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
