# PSA security: how Workday does it, and a simpler model for a free AI-native PSA

Files in this folder (join keys follow `../README_FOR_AGENTS.md`):

| file | rows | what |
|---|---|---|
| `domains.csv` | 418 | every security domain named in `psa_catalog.csv`, with functional area, subdomain, kind, tables secured, typical groups and access |
| `table_domain_map.csv` | 1,023 | table_id -> domain_id at `table` or `column` level (column level includes a column count) |
| `bp_security.csv` | 26 | PSA business processes with initiating, approving, view and cancel/rescind groups |
| `security_groups.csv` | 28 | group name, type, what it is assigned on, typical domains and BPs |

Sources: domain names and table links come from the catalog. Functional areas, BP names and some group names
were checked against doc.workday.com (Project Billing and Project Tracking security pages, the role-based security course).
Everything else is marked `inferred`. Only 90 of the 418 domains are PSA-relevant (`psa_relevant=yes`). The rest secure
shared tables (worker, customer, company) or single HR/payroll columns.

## 1. How Workday secures PSA

**Two kinds of policy.**
- **Domain security policies** protect data, reports and tasks. Each domain gives security groups *View* (Get) and/or
  *Modify* (Put) access. Domain names start with their kind:
  `Set Up:` (configuration), `Manage:` (maintain master data such as projects and resource pools),
  `Process:` (transactional data, often split into `- Core` (do it) and `- View` (see it)), `Reports:`, `View:`,
  `Self-Service:` (own data) and `Worker Data:` (data about other workers).
  Domains are grouped into **functional areas** such as Projects, Project Billing, Customer Contracts, Revenue
  Management, Time Tracking and Expenses. A functional area has to be enabled before its domains apply.
- **Business process (BP) security policies** control who can *initiate*, *approve*, *view*, *cancel*,
  *rescind* or *correct* each step of a workflow. Examples are Customer Contract Event, Customer Invoice Proposal Event,
  Project Resource Plan Line and Enter Time. A user needs the domain access to see the data and the BP permission to act on it.

**Security group types.**
- *Role-based (constrained)*: you hold an assignable role on an object, and access is limited to that object
  and optionally its subordinates. This is the backbone of PSA security. **Project Manager, Project Owner and Project Resource Manager
  are assigned on a project or a project hierarchy**, so a PM sees only their projects. Resource Manager is assigned
  on a resource pool. Manager, Time Tracking Partner and HR Partner are assigned on a supervisory org. Accountants and
  Revenue Accountants are assigned on a company.
- *Role-based (unconstrained)*: the same role, but it gives access to every instance.
- *User-based*: named people (Project Administrator, Security Administrator, Business Process Administrator).
- *Job-based*: membership follows job profile or job family.
- *Intersection*: the AND of groups, for example Billing Specialist AND company X.
- *Segment-based*: groups that see only a *security segment* of an object, for example
  `Access Customer (Segmented)` and `Access Expense Item (Segmented)` in the catalog.
- *Self* roles (Employee as Self, Contingent Worker as Self) cover self-service time, time off, expenses and own project tasks.

**What the catalog shows.**
- The project core is narrow. `project` sits under `Manage: Project Details`. Tasks and phases sit under `Manage: Project Plan`
  and `View: Project`. Resource plans sit under `Manage: Project Resources` and `Manage: Project Resource Requests`.
- Billing is broad. `Process: Project Billing - View` secures 18 tables, from billing lines and schedules to rate
  sheets and invoices. `Process: Customer Contract - View` and `Process: Customer Invoice - View` cover 8 tables each.
- Revenue is secured by `Process: Revenue Schedule - View` (7 tables) and `Reports: Revenue`.
- Time data sits under `Worker Data: Time Calendar`, `Self-Service: Time Calendar` and `Reports: Time Tracking`. Time data is
  secured by **worker and supervisory org**, not by project. That is why Workday routes project time approval through BP
  routing to the Project Manager and does not use the domain for it.
- `Public Reporting Items` and `Internal Requests (public)` are attached at column level to all 143 tables. These are
  low-sensitivity attributes (ids, names) that anyone may report on.
- Many shared tables carry sensitive columns, each under its own `Person Data:` or `Worker Data:` domain (for example
  `worker` columns for gender, ethnicity and compensation). This is **column-level security**, and a PSA has to respect it when it joins to HR.

## 2. Recommended model for a free AI-native PSA (Postgres / Supabase)

Workday's model is powerful but heavy: about 90 PSA domains, around 25 BPs and many group types. A small PSA can get the
same protection with **RBAC + Postgres row-level security (RLS)**, keyed on three relationships:
`project_member(project_id, user_id, project_role)`, `org_member(org_unit_id, user_id, org_role)` (company, cost center,
resource pool, supervisory org) and `customer_contact(customer_id, user_id)`.

**Principles**
1. **Deny by default.** RLS is on for every table. Policies use `auth.uid()` together with membership tables, not app code.
2. **Scope instead of separate domains.** A role is a set of permissions on a *scope* (project, project subtree, org, company,
   customer, self). This covers Workday's constrained role-based groups (scope plus subtree = "on project hierarchy").
3. **Separate verbs.** Keep `read`, `write`, `submit`, `approve` and `admin` as separate permissions (Workday's view/modify and its
   initiate/approve split). Approval rules live in a small `workflow_rule` table. No one approves their own submission
   (segregation of duties).
4. **Sensitive columns in views.** Expose cost rates, salary, margin and PII through security-barrier views or column
   grants, as Workday does with its column-level domains.
5. **Audit everything.** An append-only `audit_log` (actor, actor_type human|agent, on_behalf_of, action, before/after, reason)
   is written by triggers.

**Roles and their Workday equivalents**

| role | scope | can do | Workday groups | key Workday domains / BPs |
|---|---|---|---|---|
| consultant | self + projects where member | read assigned projects and tasks; write own time and expenses; submit | Employee as Self, Contingent Worker as Self, Project Team Member | Self-Service: Time Calendar, Self-Service: Project, Self-Service: Expense Report; enter_time, expense_report_event |
| project_manager | own projects (+ subtree if PM on a hierarchy) | edit plan, tasks and budget; request resources; approve project time and expenses; review invoice proposals; read project financials | Project Manager, Project Owner, Project Assistant | Manage: Project Plan, Manage: Project Details, Manage: Project Budget, View: Project, Process: Project Billing - View; project_resource_plan_line, customer_invoice_proposal_event (review) |
| resource_manager | resource pools / org units | read skills and availability; approve and fill resource requests; forecast | Resource Manager, Project Resource Manager | Manage: Resource Pool, Manage: Project Resources, Manage: Project Resource Forecast; project_resource_plan_line (approve) |
| billing_specialist | company / customer segment | rate sheets, billing schedules, invoice proposal to invoice, adjustments | Billing Specialist, Project Billing Specialist, AR Specialist, Customer Contract Specialist (lines) | Process: Project Billing - Invoicing / - Invoice Proposal, Process: Billing - Rate Sheet, Process: Customer Contract - View; customer_invoice_proposal_event, customer_invoice_event |
| revenue_accountant | company | contracts (approve), revenue schedules, recognition, deferrals, period close | Revenue Accountant, Revenue Specialist, Accountant | Process: Revenue Schedule - View, Reports: Revenue, Process: Customer Contract - View; revenue_recognition_*_event, customer_contract_event (approve) |
| finance_admin | tenant | setup: project types, billing rules, revenue categories, price lists, fiscal calendar, roles | Project Administrator, Finance Administrator, Security Administrator, BP Administrator | all `Set Up:` PSA domains; assign_roles, cancel/rescind on all BPs |
| customer_portal | own customer's contracts | read own invoices, project status and approved timesheets; approve deliverables and milestones | (no Workday equivalent; nearest are Supplier Portal and Customer Collection) | read-only slice of Process: Customer Invoice - View and View: Project |
| ai_agent | scope inherited from the delegating human, narrowed per task | read within scope; *draft* writes only; approvals by humans | Workday has no agent group; treat as an Integration System User with a constrained group | see below |

## 3. Granting AI agents least-privilege, auditable, human-in-the-loop access

- **Separate identity.** Each agent runs as its own principal (`actor_type='agent'`) with a short-lived token that
  carries `on_behalf_of=user_id`, `scopes` (for example `time:draft`, `invoice:draft`, `project:read`) and an expiry. RLS
  checks the intersection of the agent's grants and the delegating user's rights. It never sees the union.
- **Draft by default.** Agents write rows with `status='draft'` or `'proposed'` (time suggestions, staffing
  recommendations, invoice proposals, revenue forecasts). Moving a row to `submitted`, `approved` or `posted` requires a human actor, enforced by a
  trigger. Typical tasks:
  - *Agent allowed to submit:* reminders and nudges, timesheet prefill drafts, data-quality fixes on non-financial fields (below a threshold).
  - *Human approval required:* invoices, contract and rate changes, revenue postings, staffing confirmations, anything outward-facing to customers.
- **Tool-level permissions.** Expose agent actions as named tools (`propose_invoice`, `suggest_staffing`, `flag_time_anomaly`),
  not raw SQL. Each tool declares its required scope and its maximum blast radius (rows and amount).
- **Column masking.** Agents get the masked views by default (no salary, PII or cost rates) unless a task's scope requires them.
- **Audit and explain.** Every agent action logs its prompt and task id, inputs read (row ids), output and rationale to
  `audit_log`. Approvers see the rationale next to the diff. Logs are append-only and reviewable by auditors.
- **Kill switch and budgets.** Agents have per-agent rate limits and spend or amount ceilings, and an admin can revoke them instantly.
  Access reviews include agents as well as people.
