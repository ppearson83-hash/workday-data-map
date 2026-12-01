-- Free-to-run HR module schema (Postgres). Extracted from blueprint/hr/design.md section 3.
-- Loads on top of the shared core (blueprint/core, HR-001): blueprint/core/migrate.sh first, then this file.

create extension if not exists vector;      -- pgvector

-- 3.1 to 3.5 (reference data, person and satellites, org_unit and org_closure, job_profile, position, employment,
-- assignment, org_assignment) are the shared core: blueprint/core/migrations, applied before this file (HR-001).

-- A person's own pay account. Finance's bank_account is a company's account; Finance party_bank_account is the
-- counterparty equivalent (FIN-005 decides whether worker payees use this table or party_bank_account).
create table person_bank_account (id uuid primary key default gen_random_uuid(), person_id uuid references person, iban text, sort_code text, account_no text, valid_during daterange not null); -- class: bank

-- 3.6 Compensation (class: compensation)
create table compensation (
  id bigserial primary key, employment_id uuid not null references employment,
  component text not null,                      -- base|allowance|bonus_target|hourly
  amount numeric(14,2) not null, currency char(3) not null, frequency text not null,
  pay_grade text, valid_during daterange not null,
  recorded_during tstzrange not null default tstzrange(now(), null), event_id bigint not null references event_log);

-- 3.7 Absence: requests + ledger (balance = sum(ledger))
create table time_off_plan (code text primary key, name text, unit text, accrual_rule jsonb, carryover_rule jsonb);
create table time_off_request (
  id uuid primary key default gen_random_uuid(), employment_id uuid references employment,
  plan_code text references time_off_plan, days daterange not null, quantity numeric(6,2) not null,
  status text not null default 'submitted', bp_instance_id uuid);
create table time_off_ledger (                  -- accrual | taken | adjustment | carryover | expiry
  id bigserial primary key, employment_id uuid, plan_code text, entry_type text, quantity numeric(6,2),
  effective_date date not null, source_request_id uuid, event_id bigint not null references event_log);
create table leave_of_absence (
  id uuid primary key default gen_random_uuid(), employment_id uuid references employment,
  leave_type text not null, expected_during daterange not null, actual_return date, event_id bigint not null references event_log);

-- 3.8 Benefits (phase 2)
create table benefit_plan (code text primary key, plan_type text, provider text, attrs jsonb);
create table benefit_election (
  id bigserial primary key, employment_id uuid, plan_code text references benefit_plan,
  coverage_level text, dependents uuid[], employee_cost numeric(10,2),
  valid_during daterange not null, recorded_during tstzrange not null default tstzrange(now(),null), event_id bigint not null references event_log);

-- 3.9 Recruiting (phase 2): candidate = person + application
create table requisition (
  id uuid primary key default gen_random_uuid(), public_id text unique, position_id uuid references position,
  hiring_manager_id uuid references employment, recruiter_id uuid references employment,
  status text not null default 'draft', target_start date, posting jsonb);
create table application (
  id uuid primary key default gen_random_uuid(), requisition_id uuid references requisition,
  person_id uuid references person, stage text not null default 'applied', -- screen|interview|offer|background|ready_for_hire|hired|declined
  disposition text, offer jsonb, resume_doc_id uuid);

-- 3.10 and 3.11 (event_log, bp_definition, bp_instance, bp_task, outbox) are in the shared core (HR-001).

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

-- As-of queries ("what was Jane's job on 2025-06-30, as we know it today / as we believed it on 2025-07-15") are
-- core functions: assignment_as_of(employment_id, on_date, known_at) and worker_as_of(on_date, known_at).
-- worker_current is a core view.
