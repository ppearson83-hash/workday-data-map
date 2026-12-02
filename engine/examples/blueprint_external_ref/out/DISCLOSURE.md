# Disclosure record: Free-to-run blueprint schema

| | |
|---|---|
| Recipient | Free-to-run blueprint schema |
| Purpose | Extract Workday data into the blueprint table external_ref for a customer leaving Workday. The extract is written as a staging run that the target adapters read. |
| Frequency | once per migration run |
| Delivery | https_api |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-5158ae5021` |

## Personal fields sent (2)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| external_id | Employee ID or payroll number | public | no | M |  |
| internal_id | Internal id | public | no | M |  |

## Fields left blank (0)

- None

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
