-- Free-to-run HR core schema (Postgres). Extracted from blueprint/hr/design.md section 3.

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
create table person_sensitive (person_id uuid primary key references person, date_of_birth date, gender text, ethnicity text, disability jsonb); -- class: special_category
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

-- Example queries (illustrative, not DDL; $1 is a bind parameter):
-- "What was Jane's job on 2025-06-30, as we know it today?"
-- select * from assignment
-- where employment_id = $1 and valid_during @> date '2025-06-30' and upper_inf(recorded_during);

-- "...as we believed it on 2025-07-15 (before a later correction)?"  -> audit / payroll reconciliation
-- select * from assignment
-- where employment_id = $1 and valid_during @> date '2025-06-30' and recorded_during @> timestamptz '2025-07-15';

-- Future-dated changes are just ranges starting in the future; "current worker" is a view:
create view worker_current as
select e.*, a.position_id, a.job_profile_id, a.supervisory_org_id, a.manager_employment_id
from employment e
left join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during);
