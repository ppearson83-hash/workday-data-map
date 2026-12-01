# PSA data model (from the Workday data catalog)

Source: `source/psa_catalog.csv` (144 tables, 4,630 columns). Facts are `source=catalog` unless marked *(inferred)*.
Files in this folder:

| File | What it holds |
|---|---|
| `tables.csv` | 143 tables: subdomain, scope, importance (core / supporting / lookup / noise), PK, security domains, setup flag |
| `columns.csv` | all 4,630 columns: type, key, reference tables, description (300-character cut), column domains |
| `relationships.csv` | 3,128 FK edges from Key + Reference Table(s). `to_table_in_catalog=false` for 1,769 edges pointing outside the PSA extract |
| `entities.json` | 57 core/supporting entities with about 12 key fields, references and referenced_by |
| `postgres_schema.sql` | simplified 41-table AI-native schema plus 2 views. Tested on PostgreSQL 16 and DuckDB 2.0 |

Importance counts: core 30, supporting 27, lookup 63, noise 23 (absence/time off, workers' comp, job classification, change job, capital projects, letters of credit and similar).

## How to read Workday's catalog

- **Every table has `id` (PK, BIGINT), `workday_id` and `display_id`.** 63 tables are *stubs* with only those 3 columns. They are lookups or objects whose detail the catalog does not expose.
- **`FK[]` / `ARRAY(BIGINT)` = multi-valued reference (627 columns).** Most are really *parent -> children* lists, for example `customer_contract.contract_lines`, `billing_schedule.billing_installments_for_schedule` and `revenue_recognition_schedule.revenue_recognition_installment_for_schedule`. The relational model inverts them into a child FK. `relationships.csv` labels them `many_to_many` as the literal guess.
- **Worktags drive most columns.** Wide tables (customer_invoice_line 211, plan_entry_line 211, customer_contract_line 166) are mostly worktag columns (`*_as_worktag`, `custom_worktag_01..15`, `*_hierarchies`, fund/grant/gift/program). That is why `customer`, `cost_center` and `region` appear to "reference" project/task/role: those are *default worktags*, not ownership.
- **Polymorphic FKs:** `project_resource_plan_detail.project_member_resource -> cost_center | dynamic_resource_pool | job_profile | project_role | supervisory_organization`. `project_task_resource.project_resources -> unnamed_resource | worker`.

## Subdomains and chains

### projects (9 tables)
`project` (identity only!) -> `project_plan_phase` (project, project_phase, parent_project_plan_phase = WBS tree) -> `project_plan_task` (project, project_plan_phase, project_task, dates, percent_complete, total_hours_worked, is_billable, is_milestone, closed_for_time_entry).
`project_phase` and `project_task` are **reusable definitions** (name, description). `project_plan_*` are the per-project instances.
Grouping: `project_hierarchy`, `project_group`, `project_portfolio` (stubs). `project_role` (+ `project_role_category`) is used by staffing, rates and worktags.

### project_planning (12)
`project_plan_task` -> `project_task_resource` (task_resources[]).
Budgets: `plan_entry_line` (generic budget line with project/phase/task/role worktags, fiscal_period, debit/credit amounts) is classified by `project_budget_plan_line_attribute_{cost_revenue, labor_nonlabor, plan_actual}`, `plan_period` and `plan_structure`.
Milestones: `date_milestone`, `milestone_source`, `percent_complete_line` (stubs).

### resource_management (22)
`project_resource_plan` (used_by_projects[], project_hierarchy) -> `project_resource_plan_detail` (role, project_member_resource, dates, estimated_hours, pct_allocation, booking status, standard_cost_rate, contract_billing_rate, workers[], excluded_workers[], unnamed_resource[], to_be_hired)
-> `resource_forecast_line` (project, project_plan_task, project_role, worker | unnamed_resource) -> `resource_forecast_line_allocation` (date, forecasted_hours).
`project_task_resource.resource_plan_line -> project_resource_plan_detail` ties task assignments to demand.
Pools: `resource_pool`, `dynamic_resource_pool`, plus `unnamed_resource` (placeholder) and `project_booking_status`. HR-flavoured tables here (staffing_event, job_classification, change_job_*) are marked noise.

### time_tracking (15)
`time_block` contains only adjusted, calculated_quantity and comment. **It has no worker/project/task/date in the catalog.** The link runs the other way: `billing_line.time_blocks_for_worker -> time_block`, and billing_line carries worker, project, task and role. `incomplete_time_block` (worker, original_reported_quantity), `time_clock_event`, `time_type`/`time_type_subtype`, `time_profile` and `work_schedule_calendar` are supporting/lookup. The 6 time_off/absence tables are noise.

### project_costing (10)
`ad_hoc_project_transaction_header` -> `ad_hoc_project_transaction` (84 cols: project, phase, task, role, worker, hours, quantity, revenue/spend category, all_customer_invoice_lines[]).
`deferred_billable_project_cost` (customer_invoice, revenue_recognition_installment). Supplier side: `supplier_contract_line` and `supplier_invoice_line` (subcontractor cost with project worktags). `project_transaction_source` = origin type of a billable transaction.

### customer_contracts (17)
`opportunity` -> `customer_contract` (sold_to/bill_to customer, status, amounts, currency, dates, payment_terms, salesperson, contract_lines[], customer_contract_amendments[])
-> `customer_contract_line` (sales_item, contract_line_type, billable_project, project_plan_task, quantity, unit_cost, extended_amount, revenue_category, **contract_rate_sheet**, **billing_schedule**, **revenue_recognition_schedule**, usage_billing_rate).
`customer_contract_amendment` keeps versions (original_contract..., amendment_number/type/change_amount). Lookups: contract_line_type, contract_line_fee, contract_line_renewal, contract_discount_premium, contract_amendment_type, customer_contract_type, sales_item_price_list.

### billing (23)
Fixed/milestone: `customer_contract_line -> billing_schedule` (installment recurrence, retention, prepaid) `-> billing_installment` (date, amount, milestone, status) `-> billing_installment_line -> customer_invoice_line`.
T&M/expense: `time_block | expense line | ad_hoc_project_transaction -> billing_line` (79 cols: worker, project, task, role, hours_to_bill, billable_rate, billable_amount, customer_billing_status, customer_contract_line[]) `-> customer_invoice_line -> customer_invoice_document`.
Rates: `contract_rate_sheet`, `billing_rate_application`, `usage_billing_rate` (all stubs). Other: `unbillable_reason`, `customer_invoice_proposal`, `prepaid_mapping`.

### revenue_recognition (12)
`customer_contract_line -> revenue_recognition_schedule` (from/to dates, number_of_installments, distribution method, status, controlled_by) `-> revenue_recognition_installment` (date, status) `-> revenue_recognition_installment_line` (amount, contract_for_installment_line, billable_project, task, role, revenue_category). `billing_line` and `customer_contract_line` both point at installment lines. Lookups: revenue_category(+hierarchy), revenue_treatment, revenue_status, schedule_type, fair_value_price_list, revenue_adjustment_reason.

### project_expenses (3)
Only `expense_report` (header, worker, company, amounts, status), `expense_item` and `spend_category` are in scope. **The expense line object (`expense_report_lines_and_itemizations`) is referenced by billing_line but is not in the PSA extract.**

### shared context
worker (380 cols), customer (225), company (164), cost_center, region, supervisory_organization, location, job_profile, position, currency, sales_item, opportunity, fiscal_period, ledger_account and others. The PSA schema keeps a thin `worker`. That same table is the obvious seam for a separate free HR system.

## Core ER diagram (catalog-derived, about 30 tables)

```mermaid
erDiagram
  OPPORTUNITY ||--o{ CUSTOMER_CONTRACT : "opportunity"
  CUSTOMER ||--o{ CUSTOMER_CONTRACT : "sold_to/bill_to"
  COMPANY ||--o{ CUSTOMER_CONTRACT : "company"
  CUSTOMER_CONTRACT ||--o{ CUSTOMER_CONTRACT_LINE : "contract_lines[]"
  CUSTOMER_CONTRACT ||--o{ CUSTOMER_CONTRACT_AMENDMENT : "amendments[]"
  SALES_ITEM ||--o{ CUSTOMER_CONTRACT_LINE : "sales_item"
  CONTRACT_RATE_SHEET ||--o{ CUSTOMER_CONTRACT_LINE : "rate sheet"
  PROJECT ||--o{ CUSTOMER_CONTRACT_LINE : "billable_project"
  CUSTOMER_CONTRACT_LINE }o--|| BILLING_SCHEDULE : "billing_schedule"
  BILLING_SCHEDULE ||--o{ BILLING_INSTALLMENT : "installments[]"
  BILLING_INSTALLMENT ||--o{ BILLING_INSTALLMENT_LINE : "lines[]"
  BILLING_INSTALLMENT_LINE ||--o{ CUSTOMER_INVOICE_LINE : "billing_installment_line"
  CUSTOMER_INVOICE_DOCUMENT ||--o{ CUSTOMER_INVOICE_LINE : "lines[]"
  CUSTOMER ||--o{ CUSTOMER_INVOICE_DOCUMENT : "customer"
  CUSTOMER_CONTRACT_LINE }o--|| REVENUE_RECOGNITION_SCHEDULE : "rev schedule"
  REVENUE_RECOGNITION_SCHEDULE ||--o{ REVENUE_RECOGNITION_INSTALLMENT : "installments[]"
  REVENUE_RECOGNITION_INSTALLMENT ||--o{ REVENUE_RECOGNITION_INSTALLMENT_LINE : "lines[]"
  PROJECT ||--o{ PROJECT_PLAN_PHASE : "project"
  PROJECT_PHASE ||--o{ PROJECT_PLAN_PHASE : "definition"
  PROJECT_PLAN_PHASE ||--o{ PROJECT_PLAN_TASK : "phase"
  PROJECT_TASK ||--o{ PROJECT_PLAN_TASK : "definition"
  PROJECT_PLAN_TASK ||--o{ PROJECT_TASK_RESOURCE : "task_resources[]"
  WORKER }o--o{ PROJECT_TASK_RESOURCE : "workers[]"
  PROJECT ||--o{ PROJECT_RESOURCE_PLAN : "used_by_projects[]"
  PROJECT_RESOURCE_PLAN ||--o{ PROJECT_RESOURCE_PLAN_DETAIL : "plan"
  PROJECT_ROLE ||--o{ PROJECT_RESOURCE_PLAN_DETAIL : "role"
  PROJECT_RESOURCE_PLAN_DETAIL ||--o{ PROJECT_TASK_RESOURCE : "resource_plan_line"
  PROJECT_RESOURCE_PLAN_DETAIL ||--o{ RESOURCE_FORECAST_LINE : "resource_plan_line"
  WORKER ||--o{ RESOURCE_FORECAST_LINE : "worker"
  RESOURCE_FORECAST_LINE ||--o{ RESOURCE_FORECAST_LINE_ALLOCATION : "dated hours"
  TIME_BLOCK ||--o{ BILLING_LINE : "time_blocks_for_worker"
  AD_HOC_PROJECT_TRANSACTION ||--o{ BILLING_LINE : "ad_hoc_transaction"
  PROJECT ||--o{ BILLING_LINE : "billable_project"
  WORKER ||--o{ BILLING_LINE : "worker"
  PROJECT_ROLE ||--o{ BILLING_LINE : "role"
  BILLING_LINE }o--o{ CUSTOMER_CONTRACT_LINE : "contract line[]"
  BILLING_LINE }o--o{ CUSTOMER_INVOICE_LINE : "invoice line"
  PROJECT ||--o{ AD_HOC_PROJECT_TRANSACTION : "project worktag"
  PROJECT_PLAN_TASK ||--o{ PLAN_ENTRY_LINE : "budget line"
  EXPENSE_REPORT }o--|| WORKER : "payee"
  REVENUE_RECOGNITION_INSTALLMENT ||--o{ DEFERRED_BILLABLE_PROJECT_COST : "deferred cost"
```

## Gaps: PSA objects you would expect that are missing from the catalog extract

| Expected object | Status in catalog | Where it surfaces instead |
|---|---|---|
| **Project header fields** (name, status, customer, manager, dates, billing type, currency, budget) | `project` has only id/workday_id/display_id | Web services (Get_Projects) and BP data *(inferred)* |
| **Time sheet / weekly time submission** | absent | `time_block` (3 data cols) and the Enter Time BP. Approval state is not modelled |
| **Time entry links** (worker, date, project, task, time type on time_block) | absent on time_block | only reachable via `billing_line` and `incomplete_time_block.worker_2` |
| **Project billing rate sheet lines / rate rules** (role/worker/date rate) | `contract_rate_sheet`, `billing_rate_application` and `usage_billing_rate` are stubs | `project_resource_plan_detail.contract_billing_rate`, `billing_line.billable_rate` |
| **Project actuals / cost ledger** (hours, cost, revenue by period) | absent | spread over billing_line, ad_hoc_project_transaction, plan_entry_line (`plan_actual` attribute) and journals |
| **Expense report line** | `expense_report_lines_and_itemizations` is referenced but outside PSA scope (it exists in the full catalog) | add from `full_catalog_flat.csv` |
| **Quote / quote lines** | `quote` is referenced (from_quote_task, from_approved_quote_role_line) but missing (in full catalog) | add from full catalog |
| **Resource type** | `work_relationship_type` is referenced by plan detail/task resource, outside scope (in full catalog) | add |
| **Project resource plan header detail, resource request workflow** | plan header is a stub. No request/approval object | Manage: Project Resource Requests domain |
| **Skills on workers** (for staffing match) | `competency` stub. skill, skill_rating and skill_category are referenced but absent from the full catalog | worker profile web services |
| **Capacity / availability / utilisation targets** | absent (only work_schedule_calendar stub and time off) | reports |
| **Project status reports, risks, issues, dependencies** | absent (only generic `note`) | n/a |
| **Customer payments / cash application** | `customer_payment_application` is referenced, not present | Settlement module |
| **Project budget header / versions** | only `budget_amendment` and plan_entry_line | Manage: Project Budget domain |
| **Supplier contract / invoice headers** | only line tables are present | procurement |

## Simplified AI-native target (postgres_schema.sql)

About 140 Workday tables collapse into **41 tables**: company, org_unit, worker, skill, worker_skill, project_role, resource_pool(_member), customer, opportunity, service_item, rate_card(_line), customer_contract, contract_amendment, contract_line, project, project_phase, project_task, task_assignment, project_budget_line, resource_request, resource_assignment, resource_allocation, worker_unavailability, timesheet, time_entry, expense_report, expense_line, project_transaction (one actuals ledger), billing_schedule, billing_installment, billable_transaction, invoice, invoice_line, revenue_schedule, revenue_installment, note, ai_embedding, event_log, approval_task. Two views: `v_worker_week_load` (utilisation) and `v_project_actuals` (budget vs actual).

Design choices:
1. Each definition table is merged into its instance table: project_task with project_plan_task, and project_phase with project_plan_phase.
2. Arrays are inverted to child FKs, and worker arrays become one row per worker.
3. Worktags are replaced by explicit FKs plus `attributes jsonb`.
4. A single `ai_embedding` side table holds embeddings for project, worker, resource_request, time_entry, contract and note text. It is used for staffing match, auto-mapping of time to tasks, and contract Q&A.
5. `event_log` (actor = user | agent | system, with a rationale) and `approval_task` give agents an auditable, human-in-the-loop path in place of Workday BP inboxes.
6. Absence management is reduced to `worker_unavailability`. Full HR belongs in a separate system joined on `worker.id`.
