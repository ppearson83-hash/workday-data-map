# Workday HR Business Processes

What this covers: how Workday's business process (BP) framework works, and a catalogue of the HR business processes, ordered from hire to retire. The structured data is in `../data/business_processes_hr.json`, `../data/business_processes_hr.csv` and `../data/bp_steps_hr.csv`, which hold 40 BPs and 166 typical steps.

> Sources: Workday admin guides and course manuals on doc.workday.com (paraphrased; see the URLs below and in the JSON `sources` field), plus implementation knowledge, which is marked `general-knowledge`. The web service operation names marked "(verify)" should be checked against the Workday Web Services directory for the tenant's WWS version.

## 1. How the BP framework works

**Business process type and definition.** A *BP type* is a Workday-delivered event, such as Hire, Change Job or Termination. A *BP definition* is a tenant's configured workflow for that type. A definition can be set on the top-level organization or on a specific organization. At run time Workday picks the definition for the subject's organization. If that organization has none, it walks up through the superior organizations, and if none of them has one it uses the default definition. Each definition has an effective date, so changes to a workflow are themselves versioned. [BP framework](https://doc.workday.com/workday-education/en-us/course-manuals/hcm-core-for-administrators/business-process-framework.html)

**Steps.** Steps are ordered by letter (a, b, c…). Steps that share a letter run in parallel. Step *a* is always **Initiation**, and exactly one step is marked **Completion**. The step types are:
- Action: launches a subprocess or a task, such as Propose Compensation Hire.
- Approval, Approval Chain, Consolidated Approval and Consolidated Approval Chain. A consolidated approval bundles the parent's subprocesses into one approval, and the chain variants route up the management chain.
- To Do: a checklist reminder. Workday does not enforce it.
- Review Documents: acknowledgement or e-signature.
- Service: a system action, such as Create Workday Account or Terminate User Account. Service steps run as the *Business Process Execution User*.
- Integration: an outbound integration that runs under an Integration System User (ISU).
- Checklist, Report, Batch/Job and Autocomplete. Autocomplete skips steps for standardized cases.

In `bp_steps_hr.csv`, service steps are stored as `integration` with the label "(service step)", to keep to the agreed list of step types. [Hire guidelines](https://doc.workday.com/admin-guide/en-us/manage-workday/business-processes/business-processes-guidelines/hire-business-process-guidelines--new-.html)

**Conditions.**
- *Entry* conditions decide whether a step runs, for example "the change is above 10% of salary".
- *Validation* conditions block the process when the data is wrong. They apply only to Initiation and Action steps.
- *While-running* conditions skip approvers in a chain who don't need to approve.
- *Exit* conditions end an approval chain or an integration step early.

Each rule is built and tested with the Rule Tester.

**Routing.** Each step is routed to a security group, which can be role-based (Manager, HR Partner), user-based (HR Administrator) or a self-service group (Employee As Self). *Advanced routing restrictions* stop an initiator, a previous approver or the subject of the event from approving it. When people are away, delegation lets someone else take their tasks. The Business Process Status report shows processes that have stalled.

**BP security policies.** Each BP type has exactly one *business process security policy*, which every definition of that type shares. The policy belongs to a functional area, such as Staffing, Compensation, Time Off and Leave, Benefits, Personal Data, Recruiting, Onboarding or Performance Enhancement. For each action, it lists the security groups that may take it:
- Initiate, including separate initiating actions such as Request Transfer
- Approve, Deny and Ad Hoc Approve
- View All and View Completed Only
- Cancel, Rescind and Correct
- Reassign, Send Back and Delegate

A definition can route a step only to a group that the policy includes. Changes to a policy take effect only after someone runs **Activate Pending Security Policy Changes**. *Domain* security policies are separate from BP security policies. They control who can see or edit data, such as Worker Data: Compensation, outside a business process. [Security framework](https://doc.workday.com/workday-education/en-us/course-manuals/hcm-core-for-administrators/configurable-security-framework.html)

**Effective dating.** Staffing, compensation, organization and pay group events carry an effective date, and Workday stores a dated history for each worker. Future-dated events are allowed. Some events can be corrected out of sequence, as long as the chronological order still holds. Earlier events can be blocked from changing if later events depend on them; for example, a hire date correction can conflict with later events.

**Cancel, rescind and correct.**
- **Cancel** stops an in-progress process. The process has to be resubmitted, and steps that were already completed have to be redone.
- **Rescind** reverses a completed event, including the subprocesses it launched, and restores the earlier data.
- **Correct** changes the details of a completed event and can be used repeatedly.

Workday recommends *correct* over *rescind* for terminations, because a rescinded termination has to be re-entered in full. [BP actions](https://doc.workday.com/admin-guide/en-us/manage-workday/business-processes/business-process-framework-concepts/mee1553714361673.html), [Termination](https://doc.workday.com/workday-education/en-us/course-manuals/hcm-core-supplemental-for-administrators/termination-and-business-process-templates.html)

## 2. HR BP catalogue, hire to retire

| Stage | Business processes (main web service op) |
|---|---|
| **1 Plan & recruit** | Create Position (`Create_Position`), Edit Position Restrictions, Close Position, Create Job Requisition (`Create_Job_Requisition`), Job Application (with stages Screen → Interview → Offer → Background Check → Ready for Hire and dispositions; `Move_Candidate`), Offer |
| **2 Hire & onboard** | Hire (`Hire_Employee`), Contract Contingent Worker (`Contract_Contingent_Worker`), Propose Compensation Hire, Assign Pay Group, Edit Government IDs, Onboarding |
| **3 Manage & move** | Change Job (transfer, promotion, demotion, lateral; `Change_Job`), Add/End Additional Job, Change Organization Assignments for Worker, Reorganization (Create Subordinate, Assign Superior, Inactivate Organization), Request Compensation Change, Request One-Time Payment, Request/Correct Time Off (`Enter_Time_Off`), Place Worker on Leave and Return from Leave, Benefit Change, Change Personal Information, Change Legal Name, Change Preferred Name, Change Contact Information, Edit Worker Additional Data, Payroll Input (`Put_Payroll_Input`), Mass Operation Management |
| **4 Develop & reward** | Compensation Review (merit, bonus, stock), Performance Review, Manage Goals, Open Enrollment |
| **5 Separate** | Termination (`Terminate_Employee`), End Contingent Worker Contract, Offboarding, On-Demand Payment (final pay) |

**Typical security groups.** The groups that come up most often in the data:

| Group | What it usually does |
|---|---|
| HR Partner | Initiates and approves most staffing events |
| Manager | Initiates job changes, terminations and compensation requests, and approves time off |
| Compensation Partner | Approves pay changes |
| Benefits Partner, Absence Partner, Payroll Partner | Handle their own areas |
| Recruiter | Requisitions, candidates and offers |
| Employee As Self, Pre-Hire As Self | Self-service changes and onboarding tasks |
| HR Administrator | View all, cancel, rescind and correct |

## 3. Hire flow

```mermaid
flowchart TD
  A[Ready for Hire / Hire Employee<br/>Initiation: HR Partner or Recruiter] --> B[Propose Compensation Hire]
  A --> C[Change Organization Assignments]
  A --> D[Assign Pay Group]
  A --> E[Edit Government IDs]
  B & C & D & E --> F{Consolidated Approval<br/>Manager / HR / Comp}
  F -- send back --> A
  F -- approve --> G[Completion: Worker + Position filled<br/>effective = hire date]
  G --> H[Service: Create Workday Account]
  H --> I[Onboarding<br/>personal info, payment elections,<br/>docs e-sign, I-9]
  H --> J[Benefit Event: New Hire]
  G --> K[Integrations: payroll, IT provisioning]
  G --> L[To Do: workspace / equipment]
```

## 4. Termination flow

```mermaid
flowchart TD
  A[Terminate Employee - Manager/HR<br/>or Submit Resignation - Employee] --> R{Worker-initiated?}
  R -- yes --> RV[Review Worker Initiated Termination<br/>Manager]
  R -- no --> AP
  RV --> AP{HR Partner approval}
  AP --> C[Completion: status terminated<br/>from 00:00 day after termination date]
  C --> M[Manage BPs for Worker<br/>cancel or reassign pending]
  C --> RO[Assign Roles: move managed roles]
  C --> BE[Benefit Event: Termination]
  C --> OT[One-Time Payment: payout / severance]
  C --> TU[Service: Terminate User Account]
  C --> OF[Offboarding: exit interview, equipment]
  C --> PY[Integration / final pay]
  C --> POS[Position vacated: backfill requisition or Close Position]
```

## 5. Notes for an AI-native rebuild

- **Model BPs as data, not code.** Store an event table with `event_type`, `subject`, `effective_date`, `status` and `parent_event`. Store step definitions with order, type, condition and assignee group. Store a policy table that maps each (event_type, action) pair to a set of groups. This mirrors Workday's split between definition and policy, and it fits on a free Postgres or SQLite database.
- **Treat effective-dated history as a primitive.** Keep a bitemporal history for each worker (valid time and transaction time). Correct then means writing a new transaction-time version, and rescind means writing a compensating event.
- **Let agents initiate, and keep humans on approvals.** An AI assistant can draft the initiation payload, for example "promote Jane to Senior Analyst, +8%", and pre-check validation and entry conditions. The approval steps still route to people. Workday's To Do and Review Documents steps can be replaced by agent-generated checklists, with a confirmation record for each item.
- **Use subprocesses as composable events.** Hire produces a set of child events (compensation, organization assignment, pay group, account, onboarding, benefits). Model these as an event DAG rather than as one monolithic transaction.
