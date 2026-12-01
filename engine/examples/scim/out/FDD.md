# Functional Design: SCIM 2.0 identity target (any SaaS app with a SCIM /Users endpoint) interface

| | |
|---|---|
| Integration | `INT_SCIM_2_0_USER_Outbound` |
| Supplier / standard | System for Cross-domain Identity Management, Core Schema RFC 7643 (User + Enterprise User extension) (https://datatracker.ietf.org/doc/html/rfc7643) |
| Direction | outbound (Workday to supplier) |
| Status | DRAFT, generated 2026-12-01 by the spec-to-integration engine. Needs functional sign-off. |

## 1. Purpose
Provision and deprovision worker accounts in a SaaS application that exposes a SCIM 2.0 /Users endpoint, so joiners get access on day one and leavers lose it on termination.


## 2. Scope and frequency
- **Frequency:** every 15 minutes (changes)
- **Delivery:** https_api
- **Mode:** delta (changes only)
## 3. Population
Employees and contingent workers, active or terminated in the last 30 days

- All active workers
- Workers terminated in the last 30 days (sent with active=false)

## 4. Field mapping
12 supplier fields. Sources: 12 workday. **1 need a functional decision or confirmation** (marked ⚠).

| # | Supplier field | Req | Meaning | Workday source | Rule |
|---|---|---|---|---|---|
| 1 | externalId | M | Identifier from the provisioning client (Workday employee ID) | Employee ID | trim |
| 2 | userName | M | Unique sign-in identifier | User Name | trim |
| 3 | name.givenName | O | Given name | Preferred Name - First Name | trim |
| 4 | name.familyName | O | Family name | Preferred Name - Last Name | trim |
| 5 | displayName | O | Name suitable for display | Preferred Full Name | trim |
| 6 | title | O | Job title | Business Title | trim |
| 7 | emails.work.value | O | Work email address | Email - Primary Work | trim |
| 8 | active | M | Administrative status | Currently Active | map(6 values) ⚠ |
| 9 | enterprise:employeeNumber | O | Employee number | Employee ID | trim |
| 10 | enterprise:costCenter | O | Cost center | Cost Center | trim |
| 11 | enterprise:department | O | Department (supervisory organization) | Supervisory Organization | trim |
| 12 | enterprise:manager.value | O | Manager's id | Manager ID | trim |

## 5. Value mappings
**active** (Currently Active)

| Workday value | Supplier code |
|---|---|
| Active | true |
| Inactive | false |
| 1 | true |
| 0 | false |
| *anything else* | "" |


## 6. Decisions and open questions
- **active** (M): value map proposed from supplier meanings; confirm against tenant reference values

## 7. Data protection
The file carries personal data to a third party. Fields and the Workday security domains that guard them:
- **Manage: Flex Teams**: userName
- **Person Data: Work Email**: emails.work.value
- **Public Reporting Items**: name.givenName, name.familyName, displayName, active, enterprise:costCenter, enterprise:department
- **Worker Data: All Positions**: title, enterprise:manager.value
- **Worker Data: Current Staffing Information**: externalId, enterprise:employeeNumber

Agree lawful basis, retention and the supplier's data processing terms before go-live. Transport must be encrypted (https_api).

## 8. Error handling (functional)
- Workers missing a mandatory value are reported on the integration event with the field name; the file is still sent for everyone else unless the supplier rejects partial files.
- Unmapped coded values are sent as the supplier's default and listed in the run's messages for HR to correct.
- The supplier's acknowledgement / rejection report is owned by the payroll/benefits team and checked each run.

## 9. Assumptions
Fields from RFC 7643 section 4.1 (User) and 4.3 (Enterprise User extension). The body is shown as one ListResponse-style document for testing; a real run POSTs/PUTs one User per worker (RFC 7644). active=false for terminated workers. userName assumed to be the work email.


## 10. Test scenarios
1. Joiner in period, all mandatory fields present.
2. Leaver in period (termination date set, still included for the final period).
3. Names with apostrophes, accents and hyphens; addresses containing commas and quotes.
4. Optional fields blank.
5. A coded value with no mapping (falls back to default and is reported).
6. Over-long values truncated to the supplier maximum.

Automated run on synthetic data: 6 rows, 0 spec violations, runtime and in-Workday transform outputs n/a (no XSLT for this format).

## 11. Sign-off
| Role | Name | Date |
|---|---|---|
| Business owner | | |
| Functional lead | | |
| Supplier | | |