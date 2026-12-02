# Blueprint: a free-to-run, AI-native HR system

This is a design for a separate HR (HCM) system that costs nothing to run at small scale. It uses this knowledge base (KB) as its map of Workday's model. It covers what to copy from Workday and what to simplify, the stack, a core schema, business processes, the API, security, the AI layer, migration and a phased roadmap.

Inputs: `docs/data-model.md`, `docs/business-processes.md`, `docs/web-services.md`, `docs/security-model.md` and the `data/` files they describe. The object-by-object mapping is in `data/target_schema_mapping.csv`.

---

## 1. Principles: copy the ideas, not the shape

Workday's *concepts* are sound. Its *physical shape* comes from 20 years of enterprise configurability. An AI-native rebuild keeps the concepts and drops the weight.

| Workday does | Keep | Simplify to |
|---|---|---|
| A flattened `worker` snapshot (380 columns, 183 column security domains) plus `*_event` tables that carry `effective_date`, `*_proposed` and `*_previous` | Effective dating, before and after values, entry time versus effective time | **One append-only `event_log`** plus small **effective-dated projection tables** (assignment, compensation, org membership). Current state is a view (`as_of = today`), not a 380-column row. |
| 9 organization types (company, cost_center, region, supervisory, matrix, pay_group, custom, location_hierarchy, retiree) that most references point at polymorphically | Many org dimensions per worker | **One `org_unit` table** with `org_type`, a `parent_id`, and an **`org_closure`** table for "everything under X" checks. |
| 1,072 security domains (438 for HR), 38 security group patterns, and an activation step | Field-level security, self-service twins, roles that sit on positions, policy versioning | **About 8 sensitivity classes** and about 9 roles with scopes (`self`, `org_subtree`, `all`). Policy lives as code in migrations. |
| BP definitions (steps, conditions, routing, BP security policies) configured in the tenant | BPs as **data**, with subprocesses, approvals, and correct, rescind and cancel | `bp_definition` rows (versioned JSON) and a small **state machine** in Postgres. Subprocesses become **event handlers**. |
| About 1,670 HR web service operations, 129 that launch BPs, and an 860 KB Hire schema | Typed requests, reference ids, a change log | **About 20 intent-level endpoints** (one `POST /events`) and MCP tools whose inputs stay under about 30 fields. |
| Hundreds of lookup and configuration stubs (247 of 380 HR tables are identity-only) | Typed reference data | **One generic `ref_code` table** (domain, code, label, attrs) plus a few real configuration tables (job profiles, plans). |
| Candidate, pre-hire and worker as separate objects, with no worker-to-person FK | Separate role lifecycles | **One `person`**, with roles attached: `application` (candidate), `employment` (pre-hire, then active, then terminated). |

Further design rules:

- **Bitemporal where it matters.** Assignment and compensation carry `valid_during` (business time) and `recorded_during` (transaction time). A correction closes the old *recorded* version. A rescind writes a compensating event. Rows are never updated in place.
- **Each sensitivity class gets its own table.** Compensation, bank details, government IDs and special-category data live in their own tables. Postgres row-level security (RLS) then also gives field-level security, with no per-column policy machinery.
- **Metadata-first.** Every table and column has a description and a sensitivity class in the database (`COMMENT ON` plus `field_sensitivity`). Humans, the API generator and the AI all read the same catalog. This mirrors how this KB was built from Workday's catalog.
- **Agents are just users.** An AI never holds a superuser key. It acts with the requesting person's JWT, and RLS applies to it unchanged.

---

## 2. Recommended free stack

### Primary pick: Postgres on Supabase Free, with the app on Vercel

| Layer | Choice | Free-tier facts (checked Dec 2026) |
|---|---|---|
| Database | **Supabase Postgres** (RLS, `pgvector`, `pg_cron`, Queues/pgmq, `btree_gist` built in) | 500 MB database per project, 2 active projects, 50k auth MAU, 1 GB file storage, 5 GB egress. **Paused after 1 week of inactivity. No backups.** Pro costs $25/month. [supabase.com/pricing](https://supabase.com/pricing), [pausing FAQ](https://supabase.com/kb/faqs/platform/free-project-pausing) |
| Auth | **Supabase Auth**, with Microsoft Entra ID / Google OAuth for staff and magic link for candidates | Included in the 50k MAU. The JWT feeds RLS directly. |
| App and API | **Next.js on Vercel**: route handlers for the API, a separate route for the MCP server | Hobby: 1M function invocations, 4 active-CPU hours, 300 s maximum duration, 100 GB transfer. [vercel.com/docs/plans/hobby](https://vercel.com/docs/plans/hobby) |
| Workflow | **BP state in Postgres** (`bp_instance`, `bp_task`), plus an outbox drained by **Supabase Queues (pgmq) and `pg_cron`**, or by Vercel Workflow | Vercel Workflow on Hobby: 50k workflow events and 1 GB written per month, with no compute used while waiting. [vercel.com/docs/workflows/pricing](https://vercel.com/docs/workflows/pricing) |
| Retrieval | **pgvector** in the same database | No extra service. One security model covers it. |
| Analytics and explorer | Existing plan: a static site plus **Parquet and DuckDB-WASM**. A nightly export of the `rpt.*` views writes the Parquet files. | Runs entirely in the browser at no cost |

**Why this pick.** A single Postgres instance gives one place for data, auth claims, row security, queues, cron and vectors. HR at small or medium scale (up to a few thousand employees) is tiny. Five years of events for 1,000 people is tens of MB, well under 500 MB. Postgres is also the most portable choice: the same SQL runs on Neon, self-hosted Supabase, any managed Postgres, or PGlite for demos.

**Why approvals don't need a durable workflow engine.** Approvals are waits on a human that can last for days. A wait like that is a row (`bp_task.status = 'open'`), not a running process. Only side effects such as provisioning, emails and payroll export need retries. A transactional **outbox** table, drained by pgmq and `pg_cron` (or by a Vercel Workflow per BP instance if you prefer code-defined steps), covers this. Inngest (free: 50k executions/month, 5 concurrent steps, [inngest.com/pricing](https://www.inngest.com/pricing)) and Trigger.dev (free: $5 of credit, Apache-2.0, can be self-hosted, [trigger.dev/pricing](https://trigger.dev/pricing)) are good alternatives. Temporal (MIT) is too heavy for this scale. pg-boss and Graphile Worker (both MIT, Postgres-backed) are good, but they need a long-running worker process, which Vercel functions are not.

**Alternative database: Neon Free.** It gives 1 GB per project, 100 CU-hours per project per month, scale to zero after 5 minutes, and 6 hours of point-in-time restore ([neon.com/docs/introduction/free-tier](https://neon.com/docs/introduction/free-tier)). It has more headroom and real restore, but auth, queues and storage have to be added separately, for example Auth.js with Entra ID.

### Cost cliffs: read these before going live

1. **Vercel Hobby is for personal, non-commercial use only** (Vercel Terms: *"You shall only use the Services under a Hobby plan for your personal or non-commercial use"*). An HR system for a company is commercial use. Budget **Pro at $20 per developer seat per month** (viewer seats are free), or host the same Next.js app on a platform whose free tier allows commercial use. Keep the app portable.
2. **Supabase Free has no backups and pauses idle projects.** Add a nightly `pg_dump` (GitHub Actions to private object storage). Treat Free as suitable for a pilot only. For production HR data, Pro ($25/month, daily backups) is the realistic floor.
3. **Storage and egress.** HR documents (contracts, IDs) fill 1 GB of file storage quickly. Keep documents in object storage that has its own free tier, or keep them in SharePoint and store links.
4. **Queue and workflow counts.** A Hire uses roughly 20–40 workflow events, so 50k a month covers about 1,000 BP instances. Bulk migration should bypass the workflow engine (section 8).

### Fully offline, zero-cost alternative

- **SQLite (a single file) with the same schema.** RLS doesn't exist in SQLite, so the API layer enforces scope and sensitivity using the same policy tables. This suits a laptop, a Raspberry Pi or an air-gapped demo. Hosted SQLite options: **Turso Free** (100 databases, 5 GB, 500M rows read and 10M rows written per month, and databases are *blocked* when a limit is exceeded, [turso.tech/pricing](https://turso.tech/pricing)) or **Cloudflare D1 Free** (5 GB, 5M rows read and 100k rows written per day, with queries failing at the limit since 1 Sep 2026, [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/), [enforcement](https://developers.cloudflare.com/changelog/post/2026-09-01-d1-free-tier-limit-enforcement/)).
- **DuckDB and Parquet** for read-only analytics and the explorer. It isn't a system of record, because it has no concurrent writes.
- **Self-hosted Supabase or plain Postgres in Docker** gives the full primary design at no cost, if someone can run a server.

### Open-source HR systems to learn from (not to fork blindly)

| Project | Licence | Take from it |
|---|---|---|
| Frappe HR (on the Frappe framework) | **GPL-3.0** ([ref](https://ideaproof.io/open-source/project/frappe-hr)) | Leave policy and allocation model, payroll structure. Copyleft applies if you distribute it. |
| OrangeHRM Starter | **GPL-3.0** ([ref](https://www.linuxlinks.com/orangehrm/)) | PIM, leave and recruitment UX |
| Odoo HR (Community) | **LGPL-3.0**. Enterprise modules are proprietary. | Contract, allocation and approval patterns |

All three are CRUD-first and not effective-dated in Workday's sense. Use them for features and UX, and use the design in this document for the data model.

---

## 3. Core schema (Postgres DDL sketch)

```sql
create extension if not exists btree_gist;  -- exclusion constraints on ranges
create extension if not exists vector;      -- pgvector

-- 3.1 Reference data: replaces ~250 Workday lookup stubs
create table ref_code (
  domain text not null,            -- 'worker_type','time_type','management_level','leave_type','term_reason',...
  code   text not null,
  label  text not null,
  attrs  jsonb not null default '{}',
  active boolean not null default true,
  primary key (domain, code));

-- 3.2 Person and its sensitivity-split satellites
create table person (
  id uuid primary key default gen_random_uuid(),
  public_id text unique not null,               -- e.g. P-000123
  preferred_name text not null,
  legal_name jsonb not null,                    -- {given, family, ...}
  work_email text unique,
  auth_user_id uuid unique,                     -- auth.users.id
  created_at timestamptz not null default now());
create table person_contact   (person_id uuid primary key references person, home_address jsonb, personal_email text, phone text);           -- class: contact
create table person_identity  (person_id uuid references person, id_type text, id_value text, country char(2), primary key (person_id,id_type)); -- class: gov_id
create table person_statutory (person_id uuid primary key references person, date_of_birth date, legal_sex text, source text, declared_by uuid, declared_at timestamptz); -- class: statutory (payroll reads it)
create table person_special_category (person_id uuid references person, category text, value jsonb, prefer_not_to_say boolean, purpose text, declared_by uuid, declared_at timestamptz, primary key (person_id, category)); -- ethnicity|disability|gender_identity, class: special_category
-- (SEC-031, migration 0019: both keep every version in an append-only *_history table)
create table person_relationship (person_id uuid references person, related_person_id uuid references person, rel_type text, valid_during daterange, primary key (person_id, related_person_id, rel_type)); -- dependent|beneficiary|emergency_contact
create table external_ref (system text, object text, external_id text, internal_id uuid not null, primary key (system, object, external_id)); -- Workday WIDs / reference ids
create table bank_account     (id uuid primary key default gen_random_uuid(), person_id uuid references person, iban text, sort_code text, account_no text, valid_during daterange not null); -- class: bank

-- 3.3 Organisation: one table + closure, replaces 9 org tables
create table org_unit (
  id uuid primary key default gen_random_uuid(),
  org_type text not null,      -- supervisory|company|cost_center|region|location|pay_group|matrix|custom
  code text not null, name text not null,
  parent_id uuid references org_unit,
  manager_position_id uuid,    -- FK added after position
  valid_during daterange not null default daterange(current_date, null),
  unique (org_type, code));
create table org_closure (     -- rebuilt by trigger on parent change
  ancestor_id uuid references org_unit, descendant_id uuid references org_unit, depth int not null,
  primary key (ancestor_id, descendant_id));

-- 3.4 Jobs and positions
create table job_profile (
  id uuid primary key default gen_random_uuid(), code text unique not null, title text not null,
  job_family text, management_level text, job_level text, pay_grade text,
  attrs jsonb not null default '{}', active boolean default true);
create table position (
  id uuid primary key default gen_random_uuid(), public_id text unique not null,
  job_profile_id uuid references job_profile, supervisory_org_id uuid references org_unit,
  location_id uuid references org_unit, fte numeric(4,2) default 1.0,
  status text not null default 'open',          -- open|filled|frozen|closed
  valid_during daterange not null);

-- 3.5 Employment (worker role) and the effective-dated assignment
create table employment (
  id uuid primary key default gen_random_uuid(),
  person_id uuid not null references person, worker_number text unique not null,
  worker_type text not null,                    -- ref_code worker_type: employee|contingent
  status text not null,                         -- pre_hire|active|on_leave|terminated
  hire_date date, original_hire_date date, termination_date date,
  is_primary boolean not null default true);

create table assignment (                       -- bitemporal: replaces worker's *_current columns
  id bigserial primary key,
  employment_id uuid not null references employment,
  position_id uuid references position, job_profile_id uuid references job_profile,
  supervisory_org_id uuid references org_unit, manager_employment_id uuid references employment,
  time_type text, fte numeric(4,2), location_id uuid references org_unit,
  valid_during daterange not null,              -- business time
  recorded_during tstzrange not null default tstzrange(now(), null), -- transaction time
  event_id bigint not null,                     -- the event that produced this version
  exclude using gist (employment_id with =, valid_during with &&)
    where (upper_inf(recorded_during)));        -- no overlapping *current* versions

create table org_assignment (                   -- company/cost_center/region/pay_group memberships
  employment_id uuid references employment, org_unit_id uuid references org_unit, org_type text not null,
  valid_during daterange not null, recorded_during tstzrange not null default tstzrange(now(), null),
  event_id bigint not null,
  exclude using gist (employment_id with =, org_type with =, valid_during with &&) where (upper_inf(recorded_during)));

-- 3.6 Compensation (class: compensation)
create table compensation (
  id bigserial primary key, employment_id uuid not null references employment,
  component text not null,                      -- base|allowance|bonus_target|hourly
  amount numeric(14,2) not null, currency char(3) not null, frequency text not null,
  pay_grade text, valid_during daterange not null,
  recorded_during tstzrange not null default tstzrange(now(), null), event_id bigint not null);

-- 3.7 Absence: requests + ledger (balance = sum(ledger))
create table time_off_plan (code text primary key, name text, unit text, accrual_rule jsonb, carryover_rule jsonb);
create table time_off_request (
  id uuid primary key default gen_random_uuid(), employment_id uuid references employment,
  plan_code text references time_off_plan, days daterange not null, quantity numeric(6,2) not null,
  status text not null default 'submitted', bp_instance_id uuid);
create table time_off_ledger (                  -- accrual | taken | adjustment | carryover | expiry
  id bigserial primary key, employment_id uuid, plan_code text, entry_type text, quantity numeric(6,2),
  effective_date date not null, source_request_id uuid, event_id bigint not null);
create table leave_of_absence (
  id uuid primary key default gen_random_uuid(), employment_id uuid references employment,
  leave_type text not null, expected_during daterange not null, actual_return date, event_id bigint not null);

-- 3.8 Benefits (phase 2)
create table benefit_plan (code text primary key, plan_type text, provider text, attrs jsonb);
create table benefit_election (
  id bigserial primary key, employment_id uuid, plan_code text references benefit_plan,
  coverage_level text, dependents uuid[], employee_cost numeric(10,2),
  valid_during daterange not null, recorded_during tstzrange not null default tstzrange(now(),null), event_id bigint not null);

-- 3.9 Recruiting (phase 2): candidate = person + application
create table requisition (
  id uuid primary key default gen_random_uuid(), public_id text unique, position_id uuid references position,
  hiring_manager_id uuid references employment, recruiter_id uuid references employment,
  status text not null default 'draft', target_start date, posting jsonb);
create table application (
  id uuid primary key default gen_random_uuid(), requisition_id uuid references requisition,
  person_id uuid references person, stage text not null default 'applied', -- screen|interview|offer|background|ready_for_hire|hired|declined
  disposition text, offer jsonb, resume_doc_id uuid);

-- 3.10 Event log: the system of record for *changes*
create table event_log (
  id bigserial primary key,
  event_type text not null,                     -- 'worker.hired','job.changed','worker.terminated','time_off.requested',...
  subject_type text not null, subject_id uuid not null,
  effective_date date not null,                 -- business time
  recorded_at timestamptz not null default now(), -- transaction time
  payload jsonb not null,                       -- typed per event_type (JSON Schema in bp_definition)
  previous jsonb,                               -- before-values (Workday *_previous)
  reason_code text,
  actor_person_id uuid not null, via_agent text,-- e.g. 'mcp:claude' when an AI drafted it
  bp_instance_id uuid, parent_event_id bigint references event_log,
  corrects_event_id bigint references event_log, rescinds_event_id bigint references event_log,
  status text not null default 'pending');      -- pending|completed|rescinded|cancelled
-- append-only: revoke update, delete on event_log from authenticated;

-- 3.11 Business processes as data
create table bp_definition (
  bp_type text, version int, active boolean default false,
  input_schema jsonb not null,                  -- JSON Schema → API validation + MCP tool schema
  steps jsonb not null,                         -- [{key,type:approval|subprocess|todo|integration, role, condition, on_complete}]
  primary key (bp_type, version));
create table bp_instance (
  id uuid primary key default gen_random_uuid(), bp_type text, bp_version int,
  subject_id uuid, initiator_person_id uuid, via_agent text,
  input jsonb not null, status text not null default 'in_progress', -- draft|in_progress|approved|completed|denied|cancelled|rescinded
  effective_date date, created_at timestamptz default now(), parent_instance_id uuid references bp_instance);
create table bp_task (
  id uuid primary key default gen_random_uuid(), bp_instance_id uuid references bp_instance,
  step_key text not null, step_type text not null, assignee_role text, assignee_person_id uuid,
  status text not null default 'open', decided_by uuid, decision text, comment text,
  due_at timestamptz, decided_at timestamptz);
create table outbox (id bigserial primary key, topic text, payload jsonb, created_at timestamptz default now(), processed_at timestamptz, attempts int default 0);

-- 3.12 Security
create table role_assignment (
  person_id uuid references person, role text not null,   -- employee_self|manager|hr_partner|hr_admin|comp_partner|payroll_admin|recruiter|security_admin|integration_agent
  scope text not null,                                     -- self|org_subtree|all|requisition
  org_unit_id uuid references org_unit, valid_during daterange not null,
  primary key (person_id, role, org_unit_id, valid_during));
create table role_grant (role text, sensitivity_class text, action text, primary key (role, sensitivity_class, action)); -- read|write
create table bp_policy  (bp_type text, action text, role text, primary key (bp_type, action, role)); -- initiate|approve|view|cancel|correct|rescind
create table field_sensitivity (table_name text, column_name text, sensitivity_class text not null, description text, primary key (table_name, column_name));
create table access_log (id bigserial primary key, at timestamptz default now(), person_id uuid, via_agent text, action text, object text, subject_ids uuid[], classes text[], purpose text);

-- 3.13 Knowledge for the AI
create table doc_chunk (id bigserial primary key, source text, title text, chunk text,
  sensitivity_class text not null default 'internal', org_scope uuid, embedding vector(1536));
```

### Effective dating and as-of queries

```sql
-- "What was Jane's job on 2025-06-30, as we know it today?"
select * from assignment
where employment_id = $1 and valid_during @> date '2025-06-30' and upper_inf(recorded_during);

-- "...as we believed it on 2025-07-15 (before a later correction)?"  -> audit / payroll reconciliation
select * from assignment
where employment_id = $1 and valid_during @> date '2025-06-30' and recorded_during @> timestamptz '2025-07-15';

-- Future-dated changes are just ranges starting in the future; "current worker" is a view:
create view worker_current as
select e.*, a.position_id, a.job_profile_id, a.supervisory_org_id, a.manager_employment_id
from employment e
left join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during);
```

**Event-sourcing approach: events plus synchronous projections.** Each command writes the event and updates its projections in **one transaction**. For example, `job.changed` closes the current `assignment` range on `effective_date - 1` and inserts a new one. A **correction** sets `upper(recorded_during) = now()` on the affected versions and inserts new versions, linked by `corrects_event_id`. A **rescind** reverses the event's projections the same way and marks the event `rescinded`. Projections can always be rebuilt by replaying `event_log`. At HR scale, synchronous projection avoids eventual-consistency bugs, and the log still gives a full audit trail and a change feed.

---

## 4. Business processes as data, and the workflow engine

A `bp_definition` is a small JSON document. Here is Hire, condensed from `data/business_processes_hr.json`:

```json
{ "bp_type": "hire", "version": 3,
  "input_schema": { "required": ["person","position_id","hire_date","worker_type"],
    "properties": { "person": {"$ref":"#/defs/person_min"}, "position_id": {"type":"string"},
      "hire_date": {"type":"string","format":"date"}, "worker_type": {"enum":["employee","contingent"]},
      "compensation": {"$ref":"#/defs/comp"}, "reason_code": {"type":"string"} } },
  "steps": [
    {"key":"validate",  "type":"system",     "handler":"hire.validate"},
    {"key":"comp",      "type":"subprocess", "bp":"propose_compensation", "role":"hr_partner", "skip_if":"input.compensation != null"},
    {"key":"approve",   "type":"approval",   "role":"manager_of(position)", "then":[{"role":"hr_partner"},{"role":"comp_partner","condition":"comp.amount > grade.max"}]},
    {"key":"commit",    "type":"system",     "handler":"hire.commit"},
    {"key":"pay_group", "type":"subprocess", "bp":"assign_pay_group", "role":"payroll_admin"},
    {"key":"account",   "type":"integration","topic":"provision.account"},
    {"key":"onboarding","type":"todo",       "role":"employee_self", "checklist":"onboarding.default"},
    {"key":"benefits",  "type":"subprocess", "bp":"benefit_event_new_hire", "optional":true}
  ] }
```

**Engine loop.** It is a few hundred lines of TypeScript plus SQL.

1. `POST /events {type:"hire", ...}` resolves the active `bp_definition`, validates against `input_schema`, and checks `bp_policy(hire, initiate)` against the caller's roles and scope. It then inserts `bp_instance` and runs the `system` steps.
2. An `approval` step creates `bp_task` rows. Role resolution walks the org tree: `manager_of(position)` resolves to the manager position of the position's supervisory org, or to the next superior through `org_closure` if that is vacant. Conditions are small expressions evaluated against the input (CEL or JSONLogic). Don't use arbitrary JS.
3. When a task is approved, the engine advances. When one is denied, the instance becomes `denied`. Each transition is written to `event_log`.
4. A `commit` handler writes the domain event (`worker.hired`) and its projections (employment, assignment, org_assignment, compensation) in one transaction.
5. **Subprocesses become handlers.** `worker.hired` puts topics on the `outbox`: `assign_pay_group`, `provision.account`, `benefit_event_new_hire`, `onboarding`. Each either spawns a child `bp_instance` (if it needs people) or runs a system handler (if it doesn't). This is the event DAG suggested in `business-processes.md` §5.
6. **Change Job** uses the same pattern. Its required subprocesses are Change Organization Assignments and Propose Compensation Change. Optional ones (Assign Pay Group, Benefit Change) run when `condition` evaluates true (for example, the company changed).
7. **Terminate** commits on approval and then fans out: role reassignment (from `role_assignment` plus open `bp_task`s), cancelling pending BPs, de-provisioning, a benefits termination event, and a final-pay export row.

Cancel, correct and rescind are generic operations on any instance, gated by `bp_policy`. Versioning a definition never affects in-flight instances, because they pin `bp_version`.

---

## 5. API surface (about 20 endpoints replace the HR operations)

| Endpoint / MCP tool | Replaces (from `data/web_services_key_ops.json`) |
|---|---|
| `POST /events` with `type`: `hire`, `contract_contingent`, `change_job`, `terminate`, `request_comp_change`, `request_time_off`, `request_leave`, `return_from_leave`, `change_benefits`, `change_personal_info`, `change_contact`, `create_position`, `create_requisition` | Hire_Employee, Contract_Contingent_Worker, Change_Job, Terminate_Employee, Request_Compensation_Change, Enter_Time_Off, Request_Leave_of_Absence, Change_Benefits, Change_Personal_Information, Change_Home_Contact_Information, Create_Position, Create_Job_Requisition |
| `POST /events?dry_run=true` | A Workday validation pass without submit. Returns the diff, routing and warnings. |
| `GET /workers?as_of=&org=&include=` and `GET /workers/{id}?as_of=` | Get_Workers (its ~60 include_* flags become an `include` list) |
| `GET /org-units?type=&as_of=` and `PUT /org-units/{id}` | Get_Organizations, Add_Update_Organization |
| `GET/PUT /job-profiles`, `GET /positions` | Get_Job_Profiles, Submit_Job_Profile, Get_Positions |
| `GET/PUT /ref/{domain}` | About 440 `Put_*` and `Get_*` lookup operations |
| `PUT /applications`, `GET /requisitions` | Put_Candidate, Put_Applicant (pre-hire), Get_Job_Requisitions |
| `POST /roles/assign` | Assign_Roles |
| `GET /tasks?mine`, `POST /tasks/{id}/decide` | Inbox, Approve_Business_Process, Deny |
| `POST /bp/{id}/cancel\|rescind\|correct` | Cancel_Business_Process_Event, Rescind, Correct |
| `GET /changes?since=` | Transaction_Log_Criteria / `include_transaction_log_data` |
| `GET /exports/payroll?period=` | Get_Payroll_Results and a Payroll Interface-style feed (payroll is not built) |
| `POST /query` (read-only SQL over `rpt.*`) | Custom reports, RaaS |

Use stable `public_id`s (`P-`, `E-`, `POS-`, `REQ-`) and internal UUIDs. Workday's WID and reference ids are kept in `external_ref(system, object, external_id, internal_id)` for migration and coexistence.

---

## 6. Security

- **Built in the shared core (SEC-005).** The tables and policies below now live in `blueprint/core/migrations/0009_access_policies.sql` as `role_assignment` (on positions), `role_class_grant` and `sensitivity_class`; this section is the design they came from.
- **Roles plus scope plus sensitivity.** `role_assignment` gives a role with a scope (`self`, `org_subtree` anchored at an `org_unit`, `all`, `requisition`). `role_grant` gives each role a set of `(sensitivity_class, read|write)` pairs. The classes are: `public`, `internal`, `contact`, `employment`, `compensation`, `bank`, `gov_id`, `special_category`. The role set is the one in `security-model.md` §5.
- **RLS enforces rows, and the table split enforces fields.** For example:

```sql
create function app.can_access(target_employment uuid, cls text, act text) returns boolean
language sql stable security definer as $$
  select exists (
    select 1 from role_assignment ra
    join role_grant g on g.role = ra.role and g.sensitivity_class = cls and g.action = act
    join employment me on me.person_id = ra.person_id
    where ra.person_id = app.current_person() and ra.valid_during @> current_date
      and ( (ra.scope = 'self' and target_employment = me.id)
         or  ra.scope = 'all'
         or (ra.scope = 'org_subtree' and exists (
               select 1 from assignment a join org_closure c on c.descendant_id = a.supervisory_org_id
               where a.employment_id = target_employment and c.ancestor_id = ra.org_unit_id
                 and a.valid_during @> current_date and upper_inf(a.recorded_during)))));
$$;
alter table compensation enable row level security;
create policy comp_read on compensation for select using (app.can_access(employment_id, 'compensation', 'read'));
```

- Writes go only through `POST /events` (security-definer functions check `bp_policy`). The `authenticated` role cannot insert into projection tables directly.
- **Agents act as the requesting user.** The MCP server forwards the user's Supabase JWT, so every query sees exactly what that person can see. A separate `integration_agent` role (the Workday ISSG pattern) with narrow grants covers unattended jobs. By default it never gets `special_category` or `bank`.
- **Audit.** `event_log` records every change. `access_log` records every read of `compensation`, `bank`, `gov_id` and `special_category`, including reads by an AI that were used to build an answer (`via_agent`, `purpose`). Policy changes ship as migrations, which gives a reviewable diff. That replaces "Activate Pending Security Policy Changes".
- **"Why can I see this?"** comes from the chain role assignment → scope → grant. It is easy to generate because each part is a row.

---

## 7. The AI-native layer

1. **An MCP tool server** (a Vercel route, Streamable HTTP, OAuth with the same auth). It offers intent tools, not CRUD:
   - Read: `find_people`, `get_worker(as_of)`, `org_chart(unit, depth)`, `my_team`, `time_off_balance`, `run_report(question)`, `explain_access(target)`.
   - Act: `hire_worker`, `propose_job_change`, `terminate_worker`, `request_time_off`, `request_comp_change`, `create_requisition`, `move_candidate`.
   - Workflow: `list_my_tasks`, `summarize_bp(id)`, `decide_task` (needs human confirmation, see below).
   - Knowledge: `ask_policy(question)`.

   **The schemas for the act tools are generated from `bp_definition.input_schema`.** When a new BP version is added, the tool updates with no code change. Each tool keeps under about 30 fields, and sub-steps are separate tools, unlike Workday's 860 KB Hire schema.
2. **Draft, then confirm, then route.** Act tools run `dry_run` first. They return a human-readable diff ("Jane: Analyst → Senior Analyst, from 1 Jan; base £42,000 → £45,360 (+8%), within grade; approvals: Manager → HR Partner"). A submit only happens on the user's explicit confirmation. The event records `via_agent`. **Approvals stay human.** `decide_task` requires an interactive confirmation from the assignee and cannot be auto-called by an agent loop.
3. **Natural-language reporting with text-to-SQL over safe views.** The `rpt` schema has denormalised, documented views (`rpt.headcount`, `rpt.movements`, `rpt.absence`, `rpt.comp_bands`), with `COMMENT ON` for every column and its sensitivity class. The model generates SQL. A parser allows only `SELECT` on `rpt.*` and adds `LIMIT` and `statement_timeout`. The query runs **as the user**, so RLS applies. Small-cell suppression (n < 5) applies to aggregates over `special_category`.
4. **A semantic layer and metadata catalog.** This KB (`hr_tables.csv`, `hr_columns.csv`, the crosswalk, and the business process and security docs) is loaded into `doc_chunk` and a `catalog` view. The AI then knows what "cost center", "supervisory org" or "Change Job" mean, how Workday names map to this system, and which class each field is in. The AI's map is the same document humans read.
5. **Policy Q&A with pgvector.** Handbook, leave policy and contracts are chunked and embedded. Each chunk carries a `sensitivity_class` and an optional `org_scope`, and retrieval filters on the caller's grants *before* similarity ranking. `special_category` content is never embedded or sent to a model unless the caller holds that grant.
6. **Guardrails.** Treat all text from records and documents as data, never as instructions (this mitigates prompt injection). Apply per-user rate limits on act tools. Have a deterministic validator (the same validator the API uses) check every write the model proposes. Model calls should go through a gateway that logs prompts and redacts `gov_id` and `bank` values. Keep an eval set of HR questions with expected answers or SQL, and run it in CI.
7. **Proactive agents (later).** These are scheduled jobs running as `integration_agent`: nudges for overdue approvals, anomaly checks (pay outside grade, a manager with more than 15 direct reports, probation ending), and data-quality fixes that are proposed as draft events for HR to confirm.

---

## 8. Migration from Workday

1. **Extract.** Use Get_Workers with `include_*` groups and `As_Of` dates for the current snapshot, plus `include_transaction_log_data` or custom reports (RaaS) for history: staffing events, compensation history, time-off entries and balances, leave events. Also extract Get_Organizations, Get_Positions, Get_Job_Profiles and the reference data. Land the raw JSON or CSV in `stg_*` tables untouched.
2. **Map.** Use `data/target_schema_mapping.csv` (object to table) and the KB's column-level crosswalk. Store Workday WIDs and reference ids in `external_ref`. Load the ~250 stub lookups as `ref_code` domains.
3. **Load as events.** For each worker, write `migration.history` events from staffing events (hire, job changes, transfers) with their original effective dates, then a `migration.snapshot` event at the cutover date to reconcile anything missing. Projections are built by the same handlers, so history and as-of queries work from day one. Bulk loads bypass the BP engine (direct handler calls under a migration role) so they don't consume workflow quota or create approvals.
4. **Reconcile.** Compare headcount by org, FTE, salary totals by grade, and time-off balances between Workday reports and `rpt.*` views. Investigate every difference above zero.
5. **Coexist, then cut over.** Use one-way sync (Workday → new system via `updated_since`) for a parallel run, then cut over by domain: core HR first, then absence, then compensation.

---

## 9. Phased roadmap

| Phase | Weeks | Scope | Exit criteria |
|---|---|---|---|
| **0. Foundations** | 1–2 | Supabase project, auth (Entra ID), schema §3.1–3.5 and §3.10–3.12, RLS, nightly backup, `rpt` views, Parquet export to the explorer | RLS test suite passes for all 9 roles |
| **1. MVP core** | 3–6 | Person, employment, position, job profile, org tree; Hire, Change Job, Terminate, Change Personal/Contact; time-off request, approval and ledger; inbox; migration of current state from Workday | One real team runs leave and changes in it. The as-of org chart is correct. |
| **2. AI layer v1** | 5–8 (overlaps phase 1) | MCP server with read tools plus draft-and-confirm act tools; `ask_policy` over the handbook; text-to-SQL over `rpt` | Eval set ≥ 90% correct. No out-of-scope rows returned in red-team tests. |
| **3. Compensation and recruiting** | 9–14 | Comp components and grades, comp change BP, merit cycle as bulk events; requisition, application, offer, hire hand-off (candidate → pre-hire → employee) | Offer to hire without re-keying |
| **4. Benefits and leave** | 15–20 | Benefit plans, elections, life events, open enrollment; leave of absence and return | First open enrollment completed |
| **5. Payroll by export** | ongoing | Period payroll export (changes, comp, time off, bank details) to the existing payroll provider. **Do not build a payroll engine.** | Payroll provider accepts the file with no manual fixes |

Talent and learning (111 tables in Workday's catalog) are deliberately left until last. They are large and well served by dedicated tools.

---

### Sources (free tiers checked 1 Dec 2026)

[Supabase pricing](https://supabase.com/pricing) · [Supabase project pausing](https://supabase.com/kb/faqs/platform/free-project-pausing) · [Neon Free plan](https://neon.com/docs/introduction/free-tier) · [Vercel Hobby](https://vercel.com/docs/plans/hobby) · [Vercel Terms (Hobby non-commercial)](https://vercel.com/terms) · [Vercel Workflow pricing](https://vercel.com/docs/workflows/pricing) · [Cloudflare D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/) · [D1 free-tier enforcement](https://developers.cloudflare.com/changelog/post/2026-09-01-d1-free-tier-limit-enforcement/) · [Turso pricing](https://turso.tech/pricing) · [Inngest pricing](https://www.inngest.com/pricing) · [Trigger.dev pricing](https://trigger.dev/pricing) · [Frappe HR licence](https://ideaproof.io/open-source/project/frappe-hr) · [OrangeHRM licence](https://www.linuxlinks.com/orangehrm/). Licences for Temporal (MIT), pg-boss and Graphile Worker (MIT), and Odoo Community (LGPL-3.0) are from general knowledge. Check them before you rely on them.
