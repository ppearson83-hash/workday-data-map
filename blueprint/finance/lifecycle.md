# Workday Financials business processes: knowledge base

The files in this folder are a machine-readable map of Workday Financials **business processes (BPs)**. For each BP they record the business objects it touches, its security domains and groups, its accounting impact and its status lifecycle. The map is a blueprint for a free-to-run, AI-native finance system.

| File | Contents |
|---|---|
| `business_processes.json` | 93 records (76 real BP types and 17 tasks or jobs that behave like processes, flagged `is_business_process_type=false`). Also holds `object_edges`. |
| `business_processes.csv` | The same records, with lists pipe-separated (`a|b|c`). |
| `bp_object_edges.csv` | 306 rows of `bp_name, business_object, action` (creates / updates / reads / posts). |
| `security_groups.csv` | 51 security groups with type, responsibilities and typical domains. |

**Confidence.** `source_confidence` mostly measures how sure we are that the BP *name*, its steps and its statuses are right.
- `high` means the BP name appears on a fetched doc.workday.com page.
- `medium` means the name is well established but its page was not fetched.
- `low` means the name is inferred or the item is a task, not a BP.

Domain names written as `Process: X` are often inferred from Workday's naming pattern. Check them in a tenant with *View Security for Securable Item* or *Domain Security Policies for Functional Area*. Security group names are Workday's delivered defaults, and many customers rename them.

Generator: `../../scripts/build_bp_kb.py` (edit the data there, then rerun).

## How Workday business processes work

- **BP type and BP definition.** A BP type is a delivered workflow, such as *Supplier Invoice Event*. A **definition** is the tenant's configured copy of that workflow. A definition can be the default one or scoped to an organization. Workday searches from the target organization up its superior organizations and falls back to the default.
- **Event.** An event is one running instance of a BP, tied to its **business object**, such as a Supplier Invoice. When the event completes, Workday updates the object.
- **Step types:**
  - **Initiation:** always first and fixed. It sets who can start the BP.
  - **Action:** a task, or the launch of a subprocess.
  - **Approval / Approval Chain:** approve, send back or deny the whole BP.
  - **Review:** like an approval, but the reviewer can edit the data.
  - **To Do / Checklist:** manual tasks, inside or outside Workday.
  - **Service:** an automated Workday step, for example *Initiate Supplier Accounts Match Event* or *Print Customer Invoice Service*.
  - **Integration / Batch:** sends or receives data, or runs a job.
  - **Report:** runs one or more reports as a step.
  - **Consolidated approval:** combines several approvals for the same worker into one task.
  - **Notification:** a message to participants. These are separate from the steps.
- **Conditions:**
  - **Entry** conditions decide whether a step runs, for example "amount > 10,000 → Controller approval".
  - **Validation** conditions block a step until a rule passes.
  - **While-running** conditions skip approvers within an approval chain.
  - **Exit** conditions end a chain early.
  - Conditions can be saved to a rule library and reused.
- **Subprocesses.** A BP can launch child BPs. For example, a Supplier Invoice can launch a Match Event, Check Budget and Asset Registration, and a Settlement Run can launch Payment Release and Payment Printing.
- **Routing.** Steps are routed to **security groups**, not to named people. Most are **role-based** groups, assigned on an organization such as a company, cost center or supervisory organization, so the approver is whoever fills that role for the transaction's organization. Advanced routing can stop people from approving their own transactions.
- **Two kinds of security policy:**
  - A **BP security policy** controls who may initiate, approve, rescind, cancel, correct or view each BP type. Each action is granted per security group. A group must be in this policy before a definition can route steps to it.
  - A **domain security policy** controls View or Modify access to tasks, reports and fields, grouped into **functional areas** such as *Process: Supplier Invoice - Core* or *Set Up: Company Accounting*. Domains govern data access. BP policies govern workflow actions.
  - Both kinds take effect only after *Activate Pending Security Policy Changes* is run.
- **How accounting is generated:**
  - Operational BPs (invoices, payments, receipts, assets) create **operational journals** through **account posting rules**, which map, for example, spend category to ledger account.
  - The *Accounting Journal Event* creates **accounting journals** directly.
  - Every journal posts to a company ledger in an open ledger period. If the period is closed, the journal posts to the next open period or stops with an error.

## Core chains (ordered BP lists)

**Procure-to-pay (P2P)**
1. Supplier Request Event → Supplier Event (one-time setup)
2. Supplier Contract Event (optional)
3. Requisition Event, which runs Check Budget, then sources the requisition
4. Purchase Order Event, then Purchase Order Issue Event / Purchase Order XML Issue, then Purchase Order Acknowledgment Event
5. Change Order and Backorder Event, as needed
6. Receipt, which can trigger the Asset Registration Event
7. Supplier Invoice Event (or Supplier Invoice Request Event first), which runs the Supplier Accounts Match Event
8. Supplier Invoice Adjustment Event, if needed
9. Settlement Run Event, then Payment Release Event / Payment Printing Event
10. Bank Statement Load, then Bank Reconciliation

**Order-to-cash (O2C)**
1. Customer Request Event → Customer Event
2. Customer Contract Event, which creates a Billing Schedule Event and a Revenue Recognition Schedule Event
3. Customer Invoice Event, which runs the Customer Invoice Email Event, plus the Customer Invoice Intercompany Event when companies differ
4. Customer Invoice Adjustment Event / Customer Invoice Maintenance Event, as needed
5. Customer Payment Event, which can come from a bank statement line, then the Customer Payment Application Event (auto-apply)
6. Customer Overpayment Event, then Customer Refund Event, then Settlement Run Event
7. Customer Statement Event, then collections and disputes, then the Bad Debt Write off Event
8. Recognize Revenue (job)
9. Bank Reconciliation

**Record-to-report (R2R)**
1. Operational journals from the P2P, O2C, Expense and Asset chains
2. Accounting Journal Event (manual, EIB or recurring), then Accounting Adjustment Event
3. Ad Hoc Bank Transaction Event, then Bank Reconciliation
4. Bank Account Transfer Event / Bank Account Transfer Intercompany Event
5. Record Intercompany Receipt Event
6. Allocation Run
7. Depreciate Assets
8. Recognize Revenue
9. Accruals and reversals (Mass Post Reversal Journals)
10. Period Close Event (Open → Close in Progress → Closed)
11. Consolidation (translation and eliminations), then reporting
12. Plan Event / Budget Amendment Event, which supply the budget-vs-actual comparison

**Expense**
Spend Authorization Event (optional pre-approval) → Credit Card Transaction Load → Expense Report Event: Expense Partner audit, then manager / cost center approval, with Check Budget → Settlement Run Event (pays the employee or the card issuer) → Receivable Repayment Event, for unused advances or personal card charges

**Asset lifecycle**
Receipt or Supplier Invoice Event → Asset Registration Event: register, then assign accounting, which creates the asset → Asset Issue Event → Depreciate Assets, each period → Asset Transfer Event → Asset Cost Adjustment / Impairment → Asset Disposal Event or Asset Removal / Retire

**Grants (lighter coverage)**
Award Proposal Event → Award Event, which runs the Billing Schedule Event and the Plan Event → Award Amendment Event → Award Costing / Indirect Cost Run → Award Billing, which goes to the Customer Invoice Event → Award Closeout Event

## AI-native redesign notes

Workday's model is **configurable workflow metadata, routed to role-based humans**. In an AI-native system, the system itself does the routine work, and people see only exceptions and decisions where they are accountable.

1. **Event-sourced state machines in place of BP definitions.**
   - Each business object, such as an invoice, payment or asset, is an append-only event stream with a typed state machine, for example `draft → submitted → matched → approved → scheduled → paid → reconciled`.
   - BP "steps" become guarded transitions.
   - "Rescind", "Correct" and "Cancel" become compensating events, so you get an audit trail for free.
   - Workday's *In Progress / Approved / Canceled* statuses become projections of the stream.
   - Free stack: Postgres (Supabase or Neon free tier, or self-hosted), with an `events` table, a `projections` table, and `LISTEN/NOTIFY` or a lightweight queue.
2. **Policy-as-code in place of conditions, routing and security policies.**
   - Approval rules (amount thresholds, spend category, segregation of duties, budget availability) and data access live in versioned code. Options are OPA/Rego, Cedar, or plain TypeScript or Python predicates.
   - Each rule has its own unit tests.
   - The BP security policy and the domain security policy become one policy engine, evaluated as (actor, action, resource, context).
   - Role assignments on organizations become attributes, which gives attribute-based access control (ABAC) in place of copying role assignments to every company.
   - Postgres row-level security (RLS) enforces data access in the database.
3. **Agents for the work humans do today.**
   - Intake agent: OCR or LLM extraction of invoices and receipts into draft objects, reaching the Draft state without a human.
   - Coding agent: proposes spend category, ledger account and worktags, with a confidence score and a citation of the rule or past example used.
   - Matching agent: 2- or 3-way match and bank reconciliation, deterministic first, with an LLM only for fuzzy references.
   - Collections and dispute agent: drafts dunning letters and logs disputes.
   - Close agent: checklist, accrual suggestions, flux explanations, anomaly detection (comparable to Workday's Journal Insights).
   - Agents emit **proposed events**. Only the policy engine commits them.
4. **Exception-only human review.**
   - Straight-through processing applies when policy passes, the agent's confidence is above a threshold, and the amount is below a threshold.
   - Everything else goes to one prioritized exception inbox, which replaces Workday's per-BP My Tasks items.
   - Human decisions are stored as labelled data, which is used to tighten thresholds over time.
5. **Accounting as a pure function.**
   - `post(event, posting_rules) → journal lines` is deterministic and replayable, so it can be tested.
   - Corrections become reversal plus re-post, as in Workday.
   - Keep one double-entry ledger table with a period lock. Treat "operational" and "accounting" journals as source tags, not separate subsystems.
6. **Keep from Workday:**
   - worktag-style multi-dimensional coding (company, cost center, project, grant, spend category)
   - subprocess composition (match, budget check and asset registration as reusable sub-machines)
   - effective dating
   - segregation of duties
   - the closed-period → next-open-period rule
7. **Map to the KB.**
   - Each row in `business_processes.json` maps to one state machine.
   - `bp_object_edges.csv` defines which projections or tables each machine writes.
   - `typical_security_policy_domain` and `security_groups.csv` seed the initial policy-as-code roles and permissions.

## Sources that worked

doc.workday.com admin-guide and Workday Education course-manual pages render publicly, without a login. The pages used are listed per record in `source_url`. The most useful ones:
- Create Supplier Invoices and Concept: Supplier Invoices
- the course manuals for Procure-to-Pay (configuring, requisitions, order management), Customer Accounts (invoices, payments), Accounting Journals, Intercompany, Settlement and Business Process Overview
- the admin-guide pages Register Assets, Amend Plans or Budgets, Create Awards, Create Manual Settlement Runs, Record Bank Account Transfers, Concept: Journal Processing, and Reference: Security Domains for the Expense Report Event
