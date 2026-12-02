# Example rows (demo tenant samples)

Small read-only samples pulled from the Workday **demo tenant** (`zjgldxrbhk_extdev`) with WQL
(`tenant_wql_query`, limit 10) on 2026-12-01, so the data-map explorer can show "example rows" per table.

**Private.** These files hold live demo-tenant values. They are not in the public publish allow-list.
Do not add them to it without review.

Each file is `{"table", "data_source", "fields", "rows"}`. Reference fields are flattened to their
descriptor string, and multi-instance fields to a list of descriptor strings. Values are kept as
returned. A field that the tenant left empty is `null`.

Excluded on purpose: national/government IDs, date of birth, age, gender, ethnicity, disability,
marital status, home address, personal email/phone, compensation/pay amounts, bank account and
routing numbers, tax IDs. The bank_account sample has only name, type, currency, owning company
and the closed flag.

| table | WQL data source | rows |
|---|---|---|
| worker | allWorkers | 10 |
| position | allPositions | 10 |
| job_profile | allJobProfiles | 10 |
| supervisory_organization | supervisoryOrganizations | 10 |
| location | locationsUsedAsBusinessSite (the `locations` source returns a WQL error for every query) | 10 |
| company | companies | 4 (all in tenant) |
| cost_center | costCenters | 10 |
| region | regions | 10 |
| job_requisition | allJobRequisitions | 10 |
| ledger_account | ledgerAccounts | 10 |
| bank_account | bankAccounts | 5 (all in tenant) |

## Not sampled

- **project, project_plan_task, project_resource_plan**: the `projects`, `projectPlanTasks` and
  `resourcePlanDetails` sources return a WQL error for every query, even `SELECT workdayID`.
  They probably need prompt parameters or more security access.
- **project_task**: `projectTask` returns 0 rows.
- **customer_contract, customer_invoice, supplier_invoice, purchase_order, expense_report,
  procurement_supplier, business_asset**: `customerContracts`, `customerInvoices`, `supplierInvoices`,
  `purchaseOrderLines`, `expenseReportLinesAndItemizations`, `suppliers1`, `supplier` and
  `businessAssets` (and the line-level sources) all return a WQL error for every query.
- **customer, spend_category, time_off_plan**: no matching WQL data source found by name search.
