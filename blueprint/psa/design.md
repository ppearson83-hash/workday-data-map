# How an AI-native, free PSA would differ from Workday

All of this is design opinion (source = inferred). bp_ids match `business_processes.csv`.

## Design principles across the whole system

- **Events instead of BP instances.** Every change is an append-only event in Postgres or SQLite, for example `ContractAmended` or `TimeLogged`. Current state is a set of projections, so audit and "as of" queries come free. Workday's versioned contracts and BP history are a special case of this.
- **Agents draft, people approve exceptions.** Each Workday approval step becomes a policy check. If the check passes, the item auto-completes and the log records why. If it fails, the item goes to one human inbox with the agent's reasoning. This replaces chains of approvals that are mostly autocomplete.
- **One rules table instead of BP configuration.** Routing conditions live in data as condition → action → approver role, which an LLM can read and explain. "Why is this waiting on me?" gets a plain-language answer.
- **Natural language in, structured events out.** Chat, email and calendar become the ways people start processes. The agent fills the form, and the user confirms a diff.
- **A free stack.** Postgres or Supabase on a free tier, row-level security for the security domains, and a queue table for background jobs. Large language model (LLM) calls are optional and can be swapped for a local model.

## What changes for each business process

| BP | What the AI-native version does differently |
|---|---|
| quote_event / customer_contract_event | The agent reads the signed SOW or MSA PDF and drafts the contract lines, rate sheet, and billing and revenue templates. It flags non-standard terms such as caps, holdbacks and acceptance clauses. A human approves only the flagged items. (Workday now ships a Revenue Contract Agent for document-driven contracts, so it is moving this way too.) |
| customer_contract_amendment_event | A change order is a diff against the event log. The agent shows how billing, revenue and budget would change before anything is submitted. Downstream schedules are re-projected automatically, with no manual "auto-submit schedule" checkbox. |
| contract_rate_sheet_event | The agent suggests rates from past contracts and margin targets. Approval is needed only when a rate falls below the floor margin. |
| create_project / maintain_project_plan | The project is generated from the contract plus similar past projects: phases, tasks, milestones and a budget. The project manager edits a draft instead of filling in forms. No approval is needed unless the project is non-standard. |
| plan_event / budget_amendment_event | The budget is computed as the resource plan × cost rates + non-labor items. A re-forecast runs continuously from actuals, and the agent proposes an amendment when the estimate at completion (EAC) drifts past a threshold. |
| project_resource_request / project_resource_plan_line | The agent ranks candidates by skills, availability, cost, development goals and client history, and explains each match. A soft booking happens automatically. A hard booking needs the resource manager to accept. Requests that cannot be filled trigger a hiring or contractor suggestion (request_worker). |
| resource_forecast_generation | Capacity is a live projection, not a batch job. The agent warns about the bench and about overbooking weeks ahead. |
| enter_time / review_project_time | Natural-language or passive time capture ("4h on Acme discovery yesterday", or a draft built from calendar and commits). The agent pre-fills the timesheet from assignments, and the worker confirms. Entries are auto-approved when they are within the assignment and budget. Anomalies are routed to the project manager: a wrong project, more hours than the plan, or a weekend spike. |
| expense_report_event | The agent reads the receipt and infers the project worktag from the calendar and location. Policy checks run inline, and only violations go to an approver. |
| ad_hoc_project_transaction_event / project_transaction_adjustment_event | The agent proposes reclassifications ("these 6 entries look like they belong to project B") as one batch to accept or reject. |
| billing_schedule_event / review_billable_transactions | Billing lines are priced in real time as events arrive. The agent reviews WIP before the invoice run: it detects leakage (unbilled approved time), suggests write-downs and explains the variance. |
| customer_invoice_proposal_event / customer_invoice_event | The agent drafts the invoice and narrative ("work performed this period") from tasks and time notes. It approves automatically when the invoice matches the contract and is under a threshold, and sends by email with a portal link. |
| percent_complete_project_event | Percent complete is computed from hours or cost against the EAC, with the agent's estimate of the remaining effort. The project manager confirms only when the agent's estimate and the cost basis disagree. |
| revenue_recognition_* / deferred_cost / reclass | These become deterministic projections from the contract, schedule and actuals events, with no separate approval. An accountant reviews the period close summary the agent prepares. |
| customer_payment_event | The agent matches remittances to invoices with fuzzy references and partial payments, and drafts the collections email. |
| close_project | The agent checks that the project can close: no unbilled WIP, no open revenue, no open assignments. Then it proposes the close and a lessons-learned summary. |

## What to keep from Workday

- Worktags as dimensions: project, task, role and customer on every transaction.
- One billable-transaction hub table (`billing_line`).
- The template → schedule → installment pattern for both billing and revenue.
- Booking status (soft or hard) on assignments.
- Splitting approval events per project (*Create Independent Events*).

## What to drop

- Separate BP definitions for each object.
- Approval steps that are almost always autocomplete.
- Batch-only jobs for invoices, revenue and forecasts.
- Report-centric review screens, replaced by inbox items for exceptions.
