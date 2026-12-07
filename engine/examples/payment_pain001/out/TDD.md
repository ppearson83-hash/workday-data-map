# Technical Design: Supplier payment file (ISO 20022 pain.001 credit transfer) interface

Integration `INT_SUPPLIER_PAYMENT_PAIN001_Outbound` · spec `supplier-payment-pain001` · map `map-0f006e56a5` (catalog export 2026-12-01) · DRAFT

## 1. Pattern
**EIB (Enterprise Interface Builder) outbound** + **Document Transformation (XSLT / Workday XTT) integration**.

Chosen by selection rule 11: *direction == 'outbound' and mode == 'full' and transport.method in ['sftp','email','portal_upload']*. Cheapest pattern: custom report + EIB, functional config only, 1-3 days for csv/xml with one record type. If format.type in ['fixed','json'] or records count > 1 (header/trailer), add document_transformation (XSLT) as the EIB transform step and record both patterns in the build.

| Fact used | Value |
|---|---|
| direction | outbound |
| domain | finance |
| fmt | xml |
| mode | full |
| transport | portal_upload |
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
| Integration System User | `ISU_INT_SUPPLIER_PAYMENT_PAIN001_Outbound` | manual (tenant) |
| Integration System Security Group (constrained) | `ISSG_INT_SUPPLIER_PAYMENT_PAIN001_Outbound` | `out/TDD.md` section 6, `out/security/summary.json` |
| Custom report, web-service enabled | `INT_SUPPLIER_PAYMENT_PAIN001_Outbound` | `out/build/report_definition.yaml` |
| Integration system (eib_outbound) | `INT_SUPPLIER_PAYMENT_PAIN001_Outbound` | `out/build/integration.yaml` |
| External runtime (alternative) | engine `ie.runtime` | `out/build/integration.yaml` + `mapping.yaml` |

## 3. Source extraction
Data source: **All Active and Terminated Workers**, primary business object **None**. Prompts: created_at, debtor_bic, debtor_iban, debtor_name, execution_date, payment_run_id.

| XML alias | Report field | Catalog column | Ref? | Domain |
|---|---|---|---|---|

RaaS endpoint: `https://{host}/ccx/service/customreport2/{tenant}/{ISU}/INT_SUPPLIER_PAYMENT_PAIN001_Outbound?format=json`. Reference fields are read from `@wd:Descriptor` (XML) or the descriptor string (JSON).

Read APIs over the same tables (for an API-based alternative): none matched.

## 4. Transformation
Each field is `source -> ops`. Ops come from a fixed vocabulary (trim, upper, lower, remove_chars, truncate, map, date, number, default) that compiles identically to Python and XSLT 1.0.

| # | Field | Source | Ops | Match | Confidence |
|---|---|---|---|---|---|
| 1 | MsgId | `$p_payment_run_id` | truncate(len=35) | decision | high |
| 2 | CreDtTm | `$p_created_at` | none | decision | high |
| 3 | NbOfTxs | `count(Report_Entry)` | number(decimals=0) | spec | high |
| 4 | CtrlSum | `sum_amount(Report_Entry)` | number(decimals=2) | spec | high |
| 5 | InitgPty | `$p_debtor_name` | truncate(len=140) | decision | high |
| 1 | PmtInfId | `$p_payment_run_id` | truncate(len=35) | decision | high |
| 2 | PmtMtd | `'TRF'` | none | spec | high |
| 3 | ReqdExctnDt | `$p_execution_date` | date(to=YYYY-MM-DD) | decision | high |
| 4 | Dbtr | `$p_debtor_name` | truncate(len=140) | decision | high |
| 5 | DbtrAcct | `$p_debtor_iban` | remove_chars(chars= ); upper | decision | high |
| 6 | DbtrAgt | `$p_debtor_bic` | upper | decision | high |
| 1 | EndToEndId | *input* | truncate(len=35) | decision | high |
| 2 | InstdAmt | *input* | number(decimals=2) | decision | high |
| 3 | Ccy | *input* | upper | decision | high |
| 4 | CdtrAgt | *blank* | none | decision | high |
| 5 | Cdtr | *input* | trim; truncate(len=140) | decision | high |
| 6 | CdtrAcct | *input* | remove_chars(chars= ); upper | decision | high |
| 7 | Ustrd | *input* | truncate(len=140); trim | decision | high |

## 5. Output
Format **xml**, encoding utf-8, line ending lf. One record per once.

## 6. Security
ISSG `ISSG_INT_SUPPLIER_PAYMENT_PAIN001_Outbound` (constrained, scoped to Companies whose payment runs this file pays) needs **Get** only, on the smallest domain set that covers the fields sent. Domain classes come from the SEC-004 crosswalk (inferred, not read from a tenant); confirm each domain in the tenant's policy before go-live.

| Domain | Class | Fields | Catalog columns it exposes | Per mapped field |
|---|---|---|---|---|


Classes sent: **public** (1), **internal** (12), **contact** (1), **bank** (3). Highest: **bank**.

Transport: portal_upload, payload encrypted with pgp, key owner Treasury lead (holds the bank's public key for file upload; rotates on the bank's notice). Keys and credentials live in the tenant's credential store, never in the repository.

Owners: integration Finance systems lead; data Financial controller.

No exception settings.

## 7. Change detection
None native. Approximate with report prompts on 'Last Updated' / effective-date calculated fields and a launch parameter for the last run date; accept that terminations, deletes and retro changes may be missed. Use a Core Connector, PECI or Studio when the spec demands a true change file. json and fixed formats require custom XSLT.

## 8. Error handling
- Missing mandatory value: integration event message (warning) per worker and field; run continues.
- Unmapped code: default sent, warning logged with the Workday value.
- Transport failure: integration event fails, retried by the schedule; notification to the integration owner.

## 9. Test results (automated, synthetic data)
- Rows: 6; XML output validated against the spec: **pass**, 0 violations
- Runtime vs in-Workday XSLT output: **n/a (no XSLT for this format)**

Files: `out/test/raas_sample.xml|json`, `out/test/output_runtime.xml`, `out/test/test_report.json`.

## 10. Deployment checklist (manual; the engine never writes to a tenant)
0. **Do not deploy anything below before the mapping is signed off** (INT-015). Sign-off now: **unsigned** for mapping `96775f74dd9f`; needs hr_owner and finance_owner. The engine's runtime refuses to run without it, but it cannot stop a report, EIB or XSLT being deployed inside the tenant, so this step is on the person deploying.
1. Create ISU and ISSG; add the domains in section 6; activate pending security policy changes.
2. Build the custom report from `report_definition.yaml`; enable as web service; share with the ISU.
4. Configure the EIB (Enterprise Interface Builder) outbound integration system, launch parameters and transport.
5. Run in a sandbox with the parallel test file; compare with the supplier's validator; sign off; schedule.

## 11. Traceability
Supplier field -> concept -> Workday column -> domain, in `out/mapping.yaml`.