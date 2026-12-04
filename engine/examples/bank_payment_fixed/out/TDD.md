# Technical Design: Payroll bank credit file (UK, fixed width) interface

Integration `INT_PAYROLL_BANK_CREDIT_FIXED_1_Outbound` · spec `payroll-bank-credit-fixed-1` · map `map-5158ae5021` (catalog export 2026-12-01) · DRAFT

## 1. Pattern
**EIB (Enterprise Interface Builder) outbound** + **Document Transformation (XSLT / Workday XTT) integration**.

Chosen by selection rule 11: *direction == 'outbound' and mode == 'full' and transport.method in ['sftp','email','portal_upload']*. Cheapest pattern: custom report + EIB, functional config only, 1-3 days for csv/xml with one record type. If format.type in ['fixed','json'] or records count > 1 (header/trailer), add document_transformation (XSLT) as the EIB transform step and record both patterns in the build.

| Fact used | Value |
|---|---|
| direction | outbound |
| domain | payroll |
| fmt | fixed |
| mode | full |
| transport | sftp |
| n_records | 3 |
| per_period | True |
| supplier_connector | False |
| external_payroll | False |
| idp_connector | False |
| orchestrate | False |
| single_op | False |
| population | workers |

Effort estimate (pattern knowledge base): 1-3 days + 1-4 days (document_transformation). Skills: functional config only (report writer); XSLT only for non-CSV layouts.

Known limits of this pattern:
- no built-in delta/change detection; deltas only by report filtering on effective/entry dates (e.g. 'changed since last run' prompts) which misses deletes and indirect changes
- single data source (one custom report) per EIB
- header/trailer/multi-record-type layouts or fixed width need custom XSLT (see document_transformation)
- limited error handling; no retry/branching logic
- no API push to a REST endpoint with auth flows such as OAuth (HTTPS delivery is a basic file POST) (uncertain on exact auth options)

Alternatives considered: **Custom report as RaaS web service (REST/SOAP) pulled by an external iPaaS or serverless job**, **Core Connector: Worker (template connector with change detection)**. The same `mapping.yaml` drives the external runtime, so switching to an external job needs no remapping.

## 2. Components
| Component | Name | Built from |
|---|---|---|
| Integration System User | `ISU_INT_PAYROLL_BANK_CREDIT_FIXED_1_Outbound` | manual (tenant) |
| Integration System Security Group (constrained) | `ISSG_INT_PAYROLL_BANK_CREDIT_FIXED_1_Outbound` | `out/TDD.md` section 6, `out/security/summary.json` |
| Custom report, web-service enabled | `INT_PAYROLL_BANK_CREDIT_FIXED_1_Outbound` | `out/build/report_definition.yaml` |
| Document transformation (XSLT 1.0) | `INT_PAYROLL_BANK_CREDIT_FIXED_1_Outbound_XSLT` | `out/build/transform.xslt` |
| Integration system (eib_outbound) | `INT_PAYROLL_BANK_CREDIT_FIXED_1_Outbound` | `out/build/integration.yaml` |
| External runtime (alternative) | engine `ie.runtime` | `out/build/integration.yaml` + `mapping.yaml` |

## 3. Source extraction
Data source: **All Active and Terminated Workers**, primary business object **account**. Prompts: file_serial, originating_account, originating_sort_code, originator_name, payment_date, payment_reference.

| XML alias | Report field | Catalog column | Ref? | Domain |
|---|---|---|---|---|
| `destination_sort_code` | Bank ID | `account.bank_id` |  | Public Reporting Items |
| `destination_account` | Settlement Bank Account Number | `account.settlement_bank_account_number` |  | View: Payee Bank Account for Settlement |
| `amount` | Amount in Payment Currency | `payroll_payment.amount_in_payment_currency` |  | Public Reporting Items |
| `destination_name` | Name On Account | `account.name_on_account` |  | Public Reporting Items |

RaaS endpoint: `https://{host}/ccx/service/customreport2/{tenant}/{ISU}/INT_PAYROLL_BANK_CREDIT_FIXED_1_Outbound?format=json`. Reference fields are read from `@wd:Descriptor` (XML) or the descriptor string (JSON).

Read APIs over the same tables (for an API-based alternative): none matched.

## 4. Transformation
Each field is `source -> ops`. Ops come from a fixed vocabulary (trim, upper, lower, remove_chars, truncate, map, date, number, default) that compiles identically to Python and XSLT 1.0.

| # | Field | Source | Ops | Match | Confidence |
|---|---|---|---|---|---|
| 1 | RecordType | `'HDR'` | none | spec | high |
| 2 | ProcessingDate | `$p_payment_date` | date(to=YYMMDD) | decision | high |
| 3 | OriginatingSortCode | `$p_originating_sort_code` | remove_chars(chars=- ) | decision | high |
| 4 | OriginatingAccount | `$p_originating_account` | none | decision | high |
| 5 | OriginatorName | `$p_originator_name` | upper; truncate(len=18) | decision | high |
| 6 | FileSerial | `$p_file_serial` | number(decimals=0) | decision | high |
| 7 | HeaderFiller | *blank* | none | decision | high |
| 1 | DestinationSortCode | `wd:destination_sort_code` | remove_chars(chars=- ) | hint | medium |
| 2 | DestinationAccount | `wd:destination_account` | remove_chars(chars=- ) | hint | medium |
| 3 | AccountType | `'0'` | none | spec | high |
| 4 | TransactionCode | `'99'` | none | spec | high |
| 5 | OriginatingSortCode | `$p_originating_sort_code` | remove_chars(chars=- ) | decision | high |
| 6 | OriginatingAccount | `$p_originating_account` | none | decision | high |
| 7 | FreeFormat | *blank* | none | decision | high |
| 8 | Amount | `wd:amount` | number(decimals=2); remove_chars(chars=.) | hint | low |
| 9 | OriginatorName | `$p_originator_name` | upper; truncate(len=18) | decision | high |
| 10 | PaymentReference | `$p_payment_reference` | upper; truncate(len=18) | decision | high |
| 11 | DestinationName | `wd:destination_name` | trim; unaccent; upper; truncate(len=18) | hint | medium |
| 1 | RecordType | `'TRL'` | none | spec | high |
| 2 | CreditCount | `count(Report_Entry)` | number(decimals=0) | spec | high |
| 3 | CreditTotal | `sum_amount(Report_Entry)` | number(decimals=0) | spec | high |
| 4 | TrailerFiller | *blank* | none | decision | high |

## 5. Output
Format **fixed**, encoding ascii, line ending crlf. One record per once.

## 6. Security
ISSG `ISSG_INT_PAYROLL_BANK_CREDIT_FIXED_1_Outbound` (constrained, scoped to Organisations of the pay groups paid by this employer's paying account) needs **Get** only, on the smallest domain set that covers the fields sent. Domain classes come from the SEC-004 crosswalk (inferred, not read from a tenant); confirm each domain in the tenant's policy before go-live.

| Domain | Class | Fields | Catalog columns it exposes | Per mapped field |
|---|---|---|---|---|
| Public Reporting Items | bank | DestinationSortCode, Amount, DestinationName | 618 | 206.0 ⚠ |
| View: Payee Bank Account for Settlement | bank | DestinationAccount | 6 | 6.0 |

- ⚠ Public Reporting Items exposes 618 catalog columns for 3 mapped field(s), more than 10 per field: check whether a narrower domain or a calculated field can serve them

Classes sent: **public** (4), **internal** (5), **compensation** (2), **bank** (4). Highest: **bank**.

Transport: sftp, payload encrypted with pgp, key owner Payroll systems lead (holds the bank's or bureau's public key; rotates on their notice). Keys and credentials live in the tenant's credential store, never in the repository.

Owners: integration HRIS integration lead; data Head of Payroll.

| Exception setting | Reason | Rotation | Owner |
|---|---|---|---|
| ISU password expiry off | Scheduled runs fail on an expired ISU password; the ISU cannot sign in to the UI | Rotate the ISU password every 90 days and when anyone who knew it leaves | HRIS integration lead |

## 7. Change detection
None native. Approximate with report prompts on 'Last Updated' / effective-date calculated fields and a launch parameter for the last run date; accept that terminations, deletes and retro changes may be missed. Use a Core Connector, PECI or Studio when the spec demands a true change file. json and fixed formats require custom XSLT.

## 8. Error handling
- Missing mandatory value: integration event message (warning) per worker and field; run continues.
- Unmapped code: default sent, warning logged with the Workday value.
- Transport failure: integration event fails, retried by the schedule; notification to the integration owner.

## 9. Test results (automated, synthetic data)
- Rows: 6; FIXED output validated against the spec: **pass**, 0 violations
- Runtime vs in-Workday XSLT output: **identical**

Files: `out/test/raas_sample.xml|json`, `out/test/output_runtime.txt`, `out/test/output_xslt.txt`, `out/test/test_report.json`.

## 10. Deployment checklist (manual; the engine never writes to a tenant)
0. **Do not deploy anything below before the mapping is signed off** (INT-015). Sign-off now: **unsigned** for mapping `7d7cb1a7f29a`; needs hr_owner and finance_owner. The engine's runtime refuses to run without it, but it cannot stop a report, EIB or XSLT being deployed inside the tenant, so this step is on the person deploying.
1. Create ISU and ISSG; add the domains in section 6; activate pending security policy changes.
2. Build the custom report from `report_definition.yaml`; enable as web service; share with the ISU.
3. Create the document transformation from `transform.xslt`.
4. Configure the EIB (Enterprise Interface Builder) outbound integration system, launch parameters and transport.
5. Run in a sandbox with the parallel test file; compare with the supplier's validator; sign off; schedule.

## 11. Traceability
Supplier field -> concept -> Workday column -> domain, in `out/mapping.yaml`.