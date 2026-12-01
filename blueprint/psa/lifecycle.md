# PSA lifecycle in Workday: quote to cash and staff to bill

IDs used here match `business_processes.csv` (bp_id) and the catalog (table_id).
Each step is marked [D] for Workday docs, [C] for the catalog, or [I] for inferred.

## 1. Business processes, tasks and background jobs

In Workday, a business process (BP) is a configurable event. It has an initiator, approval and review steps, conditions, to-dos, notifications and subprocesses, and you set it up with *Edit Business Processes*. Many PSA actions are not BPs. They are tasks that run with no routing, or jobs you can run now or on a schedule.

- **BPs [D]:** Create Project, Edit Project, Create Project Hierarchy, Project Resource Plan Line, Project Resource Request, Request Worker, Rate Work, Enter Time, Ad Hoc Project Transaction Event, Project Transaction Adjustment Event, Plan Event, Budget Amendment Event, Assign Plan as Baseline Event, Customer Contract Event, Customer Contract Amendment Event, Contract Rate Sheet Event, Billing Schedule Event, Customer Invoice Proposal Event, Customer Invoice Event, Revenue Recognition Schedule Event, Revenue Recognition Installment Event, Percent Complete Project Event, Deferred Cost Installment Event, and Customer Contract Asset and Liability Reclassification Journal Event. Quote Event (Services CPQ), Expense Report Event, Supplier Invoice Event and Customer Payment Event sit next to PSA.
- **Tasks, with no BP of their own:** project plan maintenance (phases, tasks and milestones are not approval-routed [D]), Review Project Time, Find Available Workers, Review Billable Transactions and Review Percent Complete for Revenue. Close Project is not its own BP either. You close a project by setting its status to Closed in Edit Project [I].
- **Background or batch jobs:** Create Customer Invoices for Billing Installments, Create Revenue Installments for Billable Transactions, and the resource forecast roll-up [I].
- **Names that do not exist in Workday:** "Project Event", "Project Plan Event", "Project Budget Amendment" and "Project Time Approval". The real equivalents are Create Project and Edit Project, plan tasks, Budget Amendment Event, and Enter Time. Enter Time is routed to project managers, who approve in the Review Project Time report [D].

## 2. Quote to cash, step by step

1. **Opportunity and quote.** A deal is tracked as an `opportunity` (a shared table). With Services CPQ, a **Quote Event** prices `sales_item` lines and can start **Project Resource Request** as a subprocess. That creates `unnamed_resource` placeholders so the deal can be staffed before it is won [D].
2. **Contract.** **Customer Contract Event** creates `customer_contract` and `customer_contract_line`. Each line points to a `contract_line_type` (fixed fee, T&M, prepaid and so on), a `sales_item`, a `revenue_category`, a `billing_schedule_template`, a `revenue_recognition_schedule_template` and a billable `project` [C]. Billing rates come from **Contract Rate Sheet Event**, which writes `contract_rate_sheet` and `billing_rate_application`.
3. **Project.** **Create Project** writes `project`, plus `project_plan_phase` and `project_plan_task` from a template. The project rolls up through `project_hierarchy` and `project_portfolio`. The contract line and the project link both ways (`customer_contract_line.project_plan_task` and `project_hierarchy` [C]).
4. **Budget.** **Plan Event** writes `plan_entry_line` with `plan_structure` and `plan_period`. **Assign Plan as Baseline Event** marks one plan as the baseline. **Budget Amendment Event** writes `budget_amendment` [D].
5. **Billing schedule.** **Billing Schedule Event** creates `billing_schedule`.
   - The *Installment* type (fixed fee, milestones, prepaid) writes `billing_installment` and `billing_installment_line`.
   - The *Transaction* type (T&M or usage) bills from priced transactions [D].
6. **Revenue schedule.** **Revenue Recognition Schedule Event** creates `revenue_recognition_schedule` from the template, using `revenue_treatment`.
7. **Delivery.** This is the staff-to-bill flow in section 3. It produces approved `time_block`s, expense lines, supplier invoice lines and ad hoc transactions.
8. **Pricing.** Billable transactions are rated into `billing_line`, the billable-transaction hub [C]. `billing_line` has FKs to `time_block`, `expense_report_lines_and_itemizations`, `ad_hoc_project_transaction`, `project_role`, `billing_schedule`, `revenue_status` and `customer_invoice_line`. Billing specialists can hold a line, adjust it, or mark it unbillable (`unbillable_reason`).
9. **Invoice.** There are two paths:
   - **Customer Invoice Proposal Event** groups billing lines or installments into a `customer_invoice_proposal`. A progress bill also goes through this path.
   - The **Create Customer Invoices for Billing Installments** job turns installments that are due into invoices.

   Both paths end in **Customer Invoice Event**, which writes `customer_invoice_document` and `customer_invoice_line`. The link back to the contract is `customer_contract_line_invoice_application`.
10. **Revenue.** Revenue recognition follows these steps:
    1. **Percent Complete Project Event** writes `percent_complete_line`, using the hours or cost method.
    2. The **Create Revenue Installments for Billable Transactions** job runs.
    3. **Revenue Recognition Installment Event** writes `revenue_recognition_installment` and `revenue_recognition_installment_line`.

    At period end, two more BPs run. **Deferred Cost Installment Event** releases `deferred_billable_project_cost`. **Customer Contract Asset and Liability Reclassification Journal Event** reclassifies unbilled and deferred balances.
11. **Cash.** **Customer Payment Event** [I] writes `customer_payment_for_invoices` and `customer_payment_application`, which are in the full catalog but outside psa_core. It closes the invoice.
12. **Change and close.** **Customer Contract Amendment Event** creates a new contract version. You cannot submit it while a billing installment, revenue installment or invoice is in progress [D]. **Edit Project** with status Closed ends the project once all billing and revenue are complete [I].

## 3. Staff to bill, step by step

1. **Demand.** **Project Resource Request** asks for a `project_role` with skills, dates and hours. It creates `project_resource_plan_detail` lines on the `project_resource_plan`, held by `unnamed_resource`. Workday recommends putting approvals in this BP [D].
2. **Supply search.** The resource manager runs **Find Available Workers for Project** [D]. It reads `worker`, `competency`, `resource_pool` and `dynamic_resource_pool`, plus `work_schedule_calendar` and `time_off_entry` for capacity.
3. **Fill.** **Project Resource Plan Line**, the assignment step, swaps the unnamed resource for a named worker and sets the `project_booking_status` (soft or hard). A `staffing_event` record is created [C]. If no one can fill the role, **Request Worker** sends it to sourcing.
4. **Forecast.** Resource plan lines roll up into `resource_forecast_line` and `resource_forecast_line_allocation` for capacity-versus-demand reporting [I].
5. **Time.** **Enter Time** creates a `time_block` with project, task, role and `time_type`. *Create Independent Events* splits approvals per project. The routing depends on who approves:
   - The project manager approves in **Review Project Time**.
   - The line manager approves in **Review Time** [D].

   The project's time-entry window comes from the resource plan, plan task or task resource dates [D].
6. **Expense and cost.** These BPs add billable cost lines to `billing_line`:
   - **Expense Report Event**, for lines with project worktags.
   - **Supplier Invoice Event**, for billable supplier lines.
   - **Ad Hoc Project Transaction Event**, which writes `ad_hoc_project_transaction_header` and `ad_hoc_project_transaction`.

   **Project Transaction Adjustment Event** corrects lines after they are posted.
7. **Bill and recognize.** This continues at quote-to-cash steps 8 to 10.
8. **Feedback.** **Rate Work** captures the project manager's rating of the worker. **Budget Amendment Event** re-forecasts the budget when actuals drift.

## 4. Flowchart

```mermaid
flowchart LR
  OPP[opportunity] --> QE[quote_event]
  QE -->|subprocess| PRR[project_resource_request]
  QE --> CCE[customer_contract_event]
  CCE --> CRS[contract_rate_sheet_event]
  CCE --> BSE[billing_schedule_event]
  CCE --> RRS[revenue_recognition_schedule_event]
  CCE --> CP[create_project]
  CP --> PLAN[maintain_project_plan task]
  CP --> PE[plan_event budget]
  PE --> BA[budget_amendment_event]
  CP --> PRR
  PRR --> FILL[assign_worker_to_request task]
  FILL --> PRPL[project_resource_plan_line]
  PRR -.unfillable.-> RW[request_worker]
  PRPL --> RF[(resource_forecast job)]
  PRPL --> ET[enter_time]
  ET --> RPT[review_project_time]
  EXP[expense_report_event] --> BL[(billing_line)]
  SUP[supplier_invoice_event] --> BL
  AH[ad_hoc_project_transaction_event] --> BL
  RPT --> BL
  CRS -. rates .-> BL
  BL --> PTA[project_transaction_adjustment_event]
  BSE -->|installment| CIBI[(create_customer_invoices_for_billing_installments job)]
  BL --> CIP[customer_invoice_proposal_event]
  CIBI --> CIE[customer_invoice_event]
  CIP --> CIE
  CIE --> PAY[customer_payment_event]
  ET --> PCT[percent_complete_project_event]
  PCT --> CRI[(create_revenue_installments job)]
  BL --> CRI
  RRS --> RRI[revenue_recognition_installment_event]
  CRI --> RRI
  RRI --> DCI[deferred_cost_installment_event]
  RRI --> RECL[contract_asset_liability_reclass]
  CCE -. change .-> CCA[customer_contract_amendment_event]
  CCA --> BSE
  CCA --> RRS
  PAY --> CLOSE[close_project via edit_project]
```

## 5. Patterns to reuse in a free system

- **One billable-transaction hub.** Workday funnels all sources into `billing_line`. Copy this as one `billable_txn` table with a `source_type` and `source_id`.
- **Schedules generate installments.** Billing and revenue both follow the same pattern: template → schedule → installment → approval. One generic "schedule engine" can serve both.
- **Two kinds of approval.** Most routing in PSA is a cheap approval on a high-volume record (time, expense, resource line) or a finance control on a low-volume record (contract, invoice, revenue). The first kind suits auto-approval with exception routing.
- **A version lock on contracts.** Amendments are blocked while downstream installments are in flight. An event-sourced design needs the same guard.
