# Workday PSA APIs: summary

Files: `operations.csv` has 223 operations (181 SOAP, 42 REST). `op_table_map.csv` has 489 operation-to-table links.
Ids follow `README_FOR_AGENTS.md`. op_id is `<Service>.<Operation>`. REST ops use `<restService>.<VERB>_<resource>`, for example `projects.POST_resourcePlanLines`.

## How the operations were checked
- The public WWS directory (community.workday.com .../productionapi) and the REST directory could not be fetched. The first is blocked by robots.txt, and the second is a JavaScript app that needs a browser.
- I checked operation names against the **Workday MCP tool catalog** connected to this project, which lists the tenant's published WWS and REST operations. Every row marked `source=public_api_directory` has a matching catalog tool, and `source_url` points to that tool (`mcp://Workday_MCP/<tool>`). Descriptions are paraphrased.
- 172 SOAP ops are confirmed (confidence high). 42 REST ops are confirmed by tool name, but their **paths come from Workday's REST URL pattern**: `/ccx/api/<service>/<ver>/{tenant}/<resource>`. That is why REST rows are confidence med. The versions (projects v1, timeTracking v4, revenue v1, customerAccounts v1) are assumptions to check.
- 9 ops are `inferred`/low. These are names suggested in the brief or from memory that are **not** in the catalog: Put/Get_Project_Group(s), Put_Project_Role, Import_Ad_Hoc_Project_Time_Transactions, Get_Time_Entry_Codes, Get_Billing_Installments, Get_Revenue_Recognition_Installments, Put_Customer_Contract, Put_Customer_Invoice. Workday's current equivalents are:
  - project roles → `Put_Project_Worker_Role`
  - contracts → `Submit_Customer_Contract`
  - invoices → `Submit_Customer_Invoice`
  - installments → returned inside the `Get_Billing_Schedules` and `Get_Revenue_Recognition_Schedules` responses
  - external project time → REST `projects.POST_adHocProjectTimeTransactions` or `Revenue_Management.Put_Ad_Hoc_Project_Transaction`

## By service
**Resource_Management (SOAP, 57 ops).** Despite the name, this service holds projects, procurement and expenses. For PSA:
- Projects: `Submit_Project`, `Get_Projects`, `Submit_Workday_Project_Hierarchy`, portfolios, notes and templates.
- Plans: `Put_Project_Plan` (phases and tasks), `Put_Project_Phase`, `Put_Project_Task`, `Put_Project_Task_Resources`.
- Staffing: `Submit_Resource_Plan` and its bulk variant, `Put_Requirements_for_Resource_Plan`, `Import_Resource_Forecast`, `Put_Resource_Pool` and its hierarchy, `Put_Project_Worker_Role` and its category, utilization targets.
- Costing: standard cost and transfer-pricing rate sheets, project budget templates.
- Legacy timesheets: `Get_Project_Timesheets`, `Get_Timesheets`.

**Revenue_Management (SOAP, 106 ops).** Covers the order-to-cash side of PSA:
- Customer contracts: Submit, Amendment, Change_Order, Cancel, Alternate, Intercompany.
- Contract terms: renewals, discounts, line fees, date milestones.
- Rates: contract rate sheets, project billing rate sheets and their configuration lines, project rate categories, worker and worker-rule billing rates, usage rates.
- Billing: billing schedules, ad hoc project transactions, usage transactions, customer invoices and adjustments.
- Revenue recognition: revenue recognition schedules, percent complete, MEA/SSP allocation.
- Setup: sales items, price lists, revenue categories.
The service also contains grants and awards, CPQ quotes and AR payments. I left those out unless they touch PSA tables.

**Time_Tracking (SOAP, 10 ops).**
- Time blocks: `Import_Reported_Time_Blocks` is the integration path. `Put_Reported_Time_Blocks_for_Worker` is interactive, and Workday advises against using it for integrations.
- Reading time: `Get_Calculated_Time_Blocks`.
- Clock events: `Put_Time_Clock_Events` and `Import_Time_Clock_Events`.
- Schedules and requests: `Assign_Work_Schedule`, `Import_Ad_Hoc_Schedules`, Put/Get_Time_Requests.

**Other SOAP.**
- Absence_Management: Enter/Adjust/Import time off and `Get_Time_Off_Plan_Balances`, which give staffing capacity.
- Human_Resources: `Get_Workers`.
- Financial_Management: `Put_Basic_Project`, which creates a worktag-only project with no plan, billing or time. Also `Get_Project_Asset_Assignment_Rules`.

**REST.**
- `projects` (24 ops): projects create/edit events, plan phases and tasks, task resources, resource plan lines (create/edit events), forecast line allocations, ad hoc project time.
- `timeTracking` (11 ops): worker time blocks, time totals, time review events, clock events, validations.
- `revenue` (3 ops): billable transactions and their billing-rate application.
- `customerAccounts` (4 ops): invoices, print runs, payments, customers.
REST uses OAuth 2.0 and JSON. It supports single-instance CRUD with PATCH, and its write calls often create an *event* instead of changing the record directly.

## Ops that launch a business process vs. direct writes
42 ops have a `related_bp_id`. These go through BP routing, approvals and validations, and their result is a pending event, not a finished record:
- `Submit_Project` and REST `POST_projects`/`edit` → `project_event`
- `Submit_Workday_Project_Hierarchy` → `project_hierarchy_event`
- `Submit_Resource_Plan` → `project_resource_plan_event`
- REST `resourcePlanLines` → `project_resource_plan_line_event`
- `Submit_Customer_Contract` and `Cancel_Customer_Contract` → `customer_contract_event`
- `Submit_Customer_Contract_Amendment` and `Change_Order` → `customer_contract_amendment_event`
- `Submit_Billing_Schedule` → `billing_schedule_event`
- `Submit_Revenue_Recognition_Schedule` → `revenue_recognition_schedule_event`
- `Submit_Customer_Invoice`, `Import_Customer_Invoice` and the bulk variant → `customer_invoice_event`
- `Submit_Customer_Invoice_Adjustment` → `customer_invoice_adjustment_event`
- `Submit_Contract_Rate_Sheet` → `contract_rate_sheet_event`
- `Submit_Ad_Hoc_Project_Transactions_by_Header` → `ad_hoc_project_transaction_event`
- `Submit_Percent_Complete_for_Revenue` → `percent_complete_event`
- time ops → `enter_time` and `assign_work_schedule`
- absence ops → `request_time_off` and `correct_time_off`

The BP ids are snake_case names from the BP naming. Check them against the BP part of the knowledge base.

**Direct writes** (`Put_*`, no BP) cover setup and master data: roles, pools, phases and tasks, plans, task resources, rate sheets, sales items, revenue categories, templates, renewal terms, discounts, ad hoc transactions, usage transactions and notes. A `Put_*` usually *upserts* by Reference ID. Many accept `Add_Only` or `Replace_All` flags; `Put_Project_Task_Resources`, for example, takes both.

## Batch and import patterns
- **`Import_*`** (Resource_Forecast, Reported_Time_Blocks, Time_Clock_Events, Customer_Invoice, Worker_Billing_Rates, Time_Off_Request_Event_Batch) is asynchronous. The response is only a receipt. Results and errors show up in the background process / integration event. Rows are keyed by Spreadsheet Key (v38.2+) or by Header/Line Key in older versions.
- **`Bulk_Import_Submit_*`** (Resource_Plan, Ad_Hoc_Project_Transactions_by_Header, Customer_Invoice) is the asynchronous many-instance version of a Submit op. It still launches one BP event per instance.
- **EIB** (Enterprise Interface Builder) wraps any Put/Submit/Import op in a spreadsheet template. This is the usual way to load data at go-live.
- **Header/lines** ops such as `Submit_Ad_Hoc_Project_Transactions_by_Header` group many cost or billable lines under one header, giving one approval and one audit unit.
- **`*_without_Dependencies`** Get ops (project plans, hierarchies, portfolios, resource pool hierarchies) export objects without the objects that depend on them. They exist so data can be reloaded tenant-to-tenant without circular references.

## How a migration or sync tool should pull PSA data
1. **Setup and reference data first, through Get_* in dependency order:**
   - revenue categories → sales items and price lists
   - project role categories → project worker roles
   - project phases and tasks
   - resource pools and hierarchies
   - project hierarchies (without_Dependencies)
   - rate sheets (standard cost, project billing, contract, worker billing)
   - billing and revenue schedule templates
   - customer contract and amendment types
2. **Master data:** `Get_Customers`, `Get_Workers`, `Get_Projects`, `Get_Project_Plans`, `Get_Resource_Plans` with `Get_Requirements_for_Resource_Plan`, `Get_Project_Task_Resources`, and `Get_Resource_Forecasts`.
3. **Commercial data:** `Get_Customer_Contracts` with amendments, renewal terms and discounts, then `Get_Billing_Schedules` and `Get_Revenue_Recognition_Schedules`. Both schedule responses include their installments and lines.
4. **Transactions:**
   - `Get_Calculated_Time_Blocks` for approved time
   - `Get_Ad_Hoc_Project_Transactions(_by_Header)` and `Get_Usage_Based_Transactions`
   - `Get_Customer_Invoices` and `Get_Customer_Invoice_Adjustments`
   - `Get_Percent_Complete_for_Revenue`
   Page through results with `Response_Filter` (Page/Count) and use `As_Of_Effective_Date` and `As_Of_Entry_DateTime` for point-in-time pulls.
5. **Gaps that need RaaS (custom reports exposed as web services), Prism, or the Data Lake catalog:**
   - billable transactions and billing lines as a list (REST only reads one by ID)
   - customer invoice proposals
   - deferred billable cost
   - project actuals and budget-vs-actual
   - staffing events
   - utilization
   The `psa_catalog.csv` tables marked "Eligible for Materialization in Data Lake" are the best source for bulk read-only extraction. Use RaaS for incremental feeds filtered on last-updated date.
6. **Incremental sync:**
   - Use the Get ops' `Transaction_Log_Criteria` (updated-from/through) where it is offered, or RaaS reports with a prompt on a last-functionally-updated date.
   - Use REST only for single-record reads and writes driven by agents.
   - Workday has no general outbound change stream for PSA. Use BP-completion outbound subscriptions or integration-event notifications to approximate one.

## Versioning
- WWS is versioned per release (v4x.y) and published twice a year (R1/R2). Endpoint pattern: `https://<host>/ccx/service/<tenant>/<Service>/v<NN.N>`.
- Pin one version for all services. Older versions stay callable for several years, but fields and options get deprecated. Examples from the catalog: `Put_Order_Fulfillment_Transaction (Do Not Use)` and Add_Update_Expense_Report, which is being retired.
- Names change across versions. Put_* contract and invoice loads became Submit_*. Project roles are exposed as "Project Worker Role". Pin and regression-test before every Workday release.
- REST services are versioned by path (`/projects/v1`, `/timeTracking/v4`). Some fields carry a confidence level ("Production") in the schema.
- The `~Project~` style tokens in Workday descriptions are tenant-renamable labels. Field names do not change.
