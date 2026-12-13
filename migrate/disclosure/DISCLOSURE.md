# Disclosure record: Business Central (the customer's own tenant)

| | |
|---|---|
| Recipient | Business Central (the customer's own tenant) |
| Purpose | Employee records needed by finance in the target system: who the person is at work, and whether they are employed. |
| Frequency | once at cutover, with reruns until cutover is complete |
| Delivery | Business Central API, into the company's own Business Central tenant |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `f4a8771931fcd363` |

## Personal fields sent (8)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| number | Worker number | employment | no | M |  |
| givenName | First name | internal | no | M |  |
| surname | Last name | internal | no | M |  |
| email | Work email address | internal | no | M |  |
| jobTitle | Job title | internal | no | M |  |
| employmentDate | Hire date | employment | no | M |  |
| terminationDate | Leaving date | employment | no | M |  |
| status | Whether you are employed or on leave | employment | no | M |  |

## Fields left blank (7)

- Never moves (Date of birth, gender, ethnicity, disability and other special-category data): excluded by the people scope
- Never moves (Government and tax identifiers): excluded by the people scope
- Never moves (Bank details): excluded by the people scope
- Never moves (Pay, grade and compensation history): excluded by the people scope
- Never moves (Home address, personal email and phone): excluded by the people scope
- Never moves (Dependants, beneficiaries and emergency contacts): excluded by the people scope
- Never moves (Leave, absence and performance history): excluded by the people scope

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
