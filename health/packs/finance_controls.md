# Finance close and controls pack (TH-006): notes

Pack: `finance_controls.json`. Fixture: `../fixtures/finance_controls.json` (synthetic). Every query in the pack was run
read-only on the demo tenant on 2026-12-01 through `tenant_wql_query` and returned rows. Date windows use `{{as_of-Nd}}`.

## How the WQL sources were made to run

- Most finance data sources need a data source filter (`filterIsRequired`). A query without one fails with a bare
  "WQL error". The filters and their prompts come from `tenant_rest_get` service `wql`, version `v1`, resource
  `dataSources/{id}`. Filters that need no prompts: `journalLines(dataSourceFilter = journalLinesForBusinessView)` and
  `suppliers1(dataSourceFilter = defaultFilter)`. `supplierInvoices` uses
  `openSupplierInvoicesForSettlementFilter`, which needs one company.
- `tenant_wql_fields` matches the alias loosely and can describe the wrong source. For example, `payments` returned the
  fields of `bonusPayments` and `businessProcessTransactions` returned another source's fields. Field lists for this pack
  come from `tenant_rest_get` `wql/v1/dataSources/{id}/fields` instead. This is a bug in the MCP server and worth fixing.
- WQL accepts `GROUP BY` with `COUNT()`. The tenant firewall blocks `HAVING` (HTTP 403), and currency fields cannot be
  grouped. Grouped checks therefore filter the groups in the runner with `fail_when` on `COUNT(workdayID)`.
- WQL `WHERE` cannot compare one field with another, for example initiator with approver.
- SOAP `Financial_Management Get_Journals` returns "The task submitted is not authorized" for this account.
- The WIDs for business process types, journal statuses, ledger account types, the ledger accounts 1100, 1050 and 2450,
  and the US company all come from this tenant. Map them again before running the pack on another tenant.

## Checks built

| id | what the pack measures | proxy / limit |
|---|---|---|
| HC-D-001 | Journal and supplier invoice events completed in the last 365 days that have no approver recorded | The pack cannot test "approved by own initiator" directly because no field-to-field compare is available |
| HC-D-002 | More than one non-canceled payment to the same supplier on the same day (last 365 days) | Amount cannot be part of the key, so this is a screen. No evidence is kept |
| HC-D-003 | Supplier's current version changed the settlement bank account while "do not pay during bank account updates" is off | The approver of the change and payments within 30 days of it are not checked |
| HC-D-004 | Unposted journal lines (Created or In Progress) with an accounting date more than 30 days ago | Counts lines, not journals. Ledger period status is not covered (see below) |
| HC-D-005 | Asset and liability accounts with no account certification definition | Coverage only. Certification status, item age and preparer = reviewer are not covered |
| HC-D-006 | Posted lines on the Suspense account in the last 365 days. The population is lines on suspense and clearing accounts | A posting count, not a balance or ageing test |
| HC-D-008 | Supplier groups with the same exact name | No name normalisation. Tax ID and bank matching are left out on purpose |
| HC-D-009 | Open supplier invoices more than 60 days past due, for one company only | Rate by count, not value. AR is not covered |
| HC-D-010 | Posted expense-account journal lines with no cost center (last 365 days) | Spend category is not checked. Supplier invoice lines returned 0 rows |

## Checks that cannot be expressed with the available read tools

- **HC-D-013, Journal Entry Exception Audit.** This is a delivered report that is not web-service enabled.
  `tenant_run_report` only runs RaaS-enabled custom reports, so a RaaS copy would have to be made in the tenant first.
- **HC-D-004, period part (late or reopened ledger periods).** No WQL data source exposes ledger period status.
  The SOAP route `Get_Ledger_Year_and_Ledger_Periods`, like `Get_Journals`, is in a Financial_Management area that this
  account is not authorised for.
- **HC-D-006, balance part.** `ledgerAccounts.endingBalance` gives a WQL error without its company and period context.
  The runner has no sum or aggregate, and WQL cannot group currency.
- **HC-D-005, certification status and reconciling items.** No WQL source exposes account reconciliations or
  certification results. The SOAP reads for account certification are in the same unauthorised Financial_Management
  area.
- **HC-D-001, true self-approval.** This needs the initiator compared with the approver on each event. Neither WQL nor
  the runner (`fail_when` has no field-to-field operator) can do that.
- **HC-D-002, invoice duplicates by supplier, invoice number and amount.** The only invoice source runs for one company
  at a time, open invoices only, and amounts cannot be grouped.
- **HC-D-003, bank change followed by payment within 30 days.** This needs a join between the supplier change history
  and payments, which neither the runner nor WQL can do.
- **HC-D-008, tax ID and bank account matches.** These are possible with `GROUP BY taxID`, but they are left out so that
  tax IDs and bank data never pass through the runner.
- **HC-D-009, AR ageing.** The `customerInvoices` ageing filter needs organization, report mode and reporting date
  prompts.
