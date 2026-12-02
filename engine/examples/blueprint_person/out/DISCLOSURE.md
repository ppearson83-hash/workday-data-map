# Disclosure record: Free-to-run blueprint schema

| | |
|---|---|
| Recipient | Free-to-run blueprint schema |
| Purpose | Extract Workday data into the blueprint table person for a customer leaving Workday. The extract is written as a staging run that the target adapters read. |
| Frequency | once per migration run |
| Delivery | https_api |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-5158ae5021` |

## Personal fields sent (8)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| id | Workday internal ID (WID) | public | no | M |  |
| public_id | Public id | employment | no | M |  |
| preferred_name | Preferred full name or display name | public | no | M |  |
| legal_name__given | Legal name given | public | no | O | The legal name is needed for payroll, contracts and statutory filings in the new system |
| legal_name__family | Legal name family | public | no | O | The legal name is needed for payroll, contracts and statutory filings in the new system |
| work_email | User name or login | contact | no | O | Work email is how people sign in to the new system and how the Business Central load matches users |
| preferred_given_name | Preferred given name | public | no | O | The new system shows people by the name they go by, split into given and family for sorting and search |
| preferred_family_name | Preferred family name | public | no | O | The new system shows people by the name they go by, split into given and family for sorting and search |

## Fields left blank (2)

- auth_user_id (Auth user id): no source yet
- event_id (Event id): no source yet

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
