# API design for a free, AI-native PSA (replacing the Workday PSA surface)

Design principles: write on Postgres (free: Supabase/Neon free tier or self-hosted), with three layers on the same domain model:
(1) resource-oriented REST/JSON (OpenAPI 3.1 is the contract), (2) an append-only **event stream** (outbox table, then webhooks or SSE), and
(3) an **MCP server** whose tools are task-shaped, not table-shaped. Workday combines BP events, Put upserts and async imports in one surface.
Here every mutation is a command that emits an event. Approval is a state on the record. It is not a separate process engine.

## 1. REST resources (plural nouns; `PATCH` = JSON Merge Patch; `If-Match` ETag; cursor pagination; `?updated_since=` on every list)
| Resource | Key sub-resources / actions | Replaces (Workday ops) |
|---|---|---|
| /projects | /{id}/phases, /tasks, /members; POST /{id}:submit | Submit_Project, Put_Project_Plan, Put_Project_Phase/Task, REST projects, planPhases, planTasks |
| /project-hierarchies, /portfolios | tree via `parent_id` | Submit_Workday_Project_Hierarchy, Put_Project_Portfolio |
| /roles, /resource-pools | /pools/{id}/members | Put_Project_Worker_Role, Put_Project_Role_Category, Put_Resource_Pool(_Hierarchy) |
| /resource-requests (plan lines) | :assign, :release; /requirements | Submit_Resource_Plan, Put_Requirements_for_Resource_Plan, REST resourcePlanLines |
| /assignments (task resources) | hours/% by date | Put_Project_Task_Resources, REST taskResources |
| /forecasts | /{id}/allocations (week buckets) | Import_Resource_Forecast, REST resourceForecastLines/allocations |
| /time-entries | :submit, :approve, :reject (bulk by ids) | Import_Reported_Time_Blocks, REST workerTimeBlocks, timeReviewEvents |
| /time-off (read-mostly, synced from HR) | balances | Enter_Time_Off, Get_Time_Off_Plan_Balances |
| /rate-cards | /rates (role, worker, rule, effective dates); cost and bill in one model | Put_Project_Billing_Rate_Sheet, Submit_Contract_Rate_Sheet, Put_Project_Standard_Cost_Rate_Sheet, Import_Worker_Billing_Rates |
| /contracts | /lines, /amendments; :activate | Submit_Customer_Contract(_Amendment/_Change_Order), Cancel_Customer_Contract |
| /billing-schedules, /revenue-schedules | /installments (embedded) | Submit_Billing_Schedule, Submit_Revenue_Recognition_Schedule |
| /billable-items | derived from time/expense/ad hoc; :hold, :write-off | REST billableTransactions, Put_Ad_Hoc_Project_Transaction, Put_Usage_Based_Transaction |
| /invoices | :draft (from billable items), :approve, :void; /lines | Submit_Customer_Invoice, Cancel_Customer_Invoice(_Proposal), Import_Customer_Invoice |
| /revenue-events | percent-complete snapshots, recognition postings | Submit_Percent_Complete_for_Revenue |
| /customers, /workers | synced reference data (from CRM/HR) | Get_Customers, Get_Workers |
Bulk: `POST /{resource}:batch` (NDJSON, idempotency key per row, per-row results). Replaces Import_* / Bulk_Import_* / EIB.

## 2. Event stream (outbox, then `GET /events?after=cursor`, webhooks, SSE)
CloudEvents envelope: `{id, type, subject, time, actor:{type:user|agent, id}, data, causation_id}`. Core types:
`project.created|status_changed`, `resource_request.opened|filled`, `assignment.changed`, `time_entry.submitted|approved|rejected`,
`billable_item.created|held`, `invoice.drafted|approved|sent|voided`, `contract.activated|amended`, `revenue.recognized`,
`capacity.alert` (over/under-allocation), `budget.threshold_crossed`. This replaces Workday BP completion notifications and RaaS
polling, and agents subscribe to it instead of polling.

## 3. MCP tools (task-level; every write supports `dry_run: true` and returns a diff + `requires_approval` flag)
| Tool | Inputs | Maps to Workday |
|---|---|---|
| search_projects | query, status?, customer_id?, manager_id? | Get_Projects / REST GET projects |
| get_project_health | project_id | Get_Projects + Get_Project_Plans + Get_Calculated_Time_Blocks + RaaS budget-vs-actual |
| create_project | name, customer_id, contract_id?, template_id?, start, end, billing_type | Submit_Project (+ Put_Project_Plan from template) |
| update_plan | project_id, phases[]/tasks[] ops (add/move/close) | Put_Project_Plan, REST planPhases/planTasks |
| log_time | worker_id?, entries[{date, hours, project_id, task_id?, note}] or free_text | Import_Reported_Time_Blocks / REST workerTimeBlocks |
| submit_timesheet | worker_id, period | REST timeReviewEvents (enter_time BP) |
| approve_time | entry_ids[] or filter, decision, comment | Enter Time BP approval step |
| find_available_people | role_id/skills[], start, end, hours_per_week, location? | Get_Resource_Pools + Get_Workers + Get_Time_Off_Plan_Balances + assignments |
| propose_staffing | resource_request_id or project_id, constraints | read-only ranking. Workday has no op for this (Resource Finder UI only) |
| assign_resource | request_id, worker_id, allocation | REST resourcePlanLines edit / Submit_Resource_Plan, Put_Project_Task_Resources |
| update_forecast | project_id, worker_id/role_id, weeks[{start, hours}] | Import_Resource_Forecast / REST forecast allocations |
| draft_contract | customer_id, lines[{type: T&M/fixed/milestone, amount, rate_card_id}], terms | Submit_Customer_Contract |
| amend_contract | contract_id, changes, effective_date | Submit_Customer_Contract_Amendment / _Change_Order |
| get_unbilled | project_id/customer_id, through_date | RaaS on billable transactions (no list op in WWS) |
| draft_invoice | contract_id or project_id, through_date, include_item_ids? | Workday invoice proposal + Submit_Customer_Invoice |
| explain_rate | billable_item_id | REST billableTransactions/billingRateApplication |
| recognize_revenue | project_id/contract_id, period, method?, percent_complete? | Submit_Percent_Complete_for_Revenue, Submit_Revenue_Recognition_Schedule |
| forecast_margin | project_id, scenario changes | none (computed from rates, forecast, actuals) |
| import_from_workday | object, since? | the Get_* ops in apis.md extraction order |

## Why this is better for agents than WWS
- One verb per user intent (log_time, draft_invoice), not 3 to 5 ops plus reference-ID resolution. IDs come back with human labels, which removes Workday's `ID type=...` reference wrappers.
- Approvals are data (`status`, `approval_policy`), so agents can draft and humans approve inside a single call contract, using `requires_approval`.
- Built-in reasoning reads that Workday lacks (`propose_staffing`, `get_unbilled`, `forecast_margin`, `explain_rate`). These are the high-value agent tasks and today need RaaS.
- Idempotency keys + dry-run diffs make agent retries safe, and every event stores the `actor` (user/agent) for audit, replacing BP history.
- Row-level security (Postgres RLS) maps Workday security domains to policies (domains/ part of the KB). MCP tools run as the calling user.
