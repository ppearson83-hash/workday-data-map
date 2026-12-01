-- HR-001 shared core, migration 0001: extensions, reference codes, currency, company, external ids.
-- Plain Postgres 15+ (tested on 16; views use security_invoker). No Supabase-only features. Applied by blueprint/core/migrate.sh,
-- which records each file in core_schema_migration so a second run is a no-op.

create extension if not exists btree_gist;  -- exclusion constraints that mix = and && (bitemporal assignments)
create extension if not exists pgcrypto;    -- gen_random_uuid() on Postgres < 13; harmless on newer versions

-- 3.1 Reference data: one table replaces hundreds of Workday lookup stubs.
create table ref_code (
  domain text not null,                 -- 'worker_type', 'time_type', 'management_level', 'term_reason', ...
  code   text not null,
  label  text not null,
  attrs  jsonb not null default '{}',
  active boolean not null default true,
  primary key (domain, code));
comment on table ref_code is 'Shared lookup codes (owner: core). Replaces Workday lookup tables with an id and a name.';

create table currency (
  code char(3) primary key,             -- ISO 4217
  name text not null,
  minor_units int not null default 2);
comment on table currency is 'ISO 4217 currencies (owner: Finance). Shared by Finance documents, PSA rates and HR compensation.';

-- Legal entity. One table for Finance (ledger owner), PSA (contracts, projects) and HR (employing company).
create table company (
  id uuid primary key default gen_random_uuid(),
  code text unique not null,
  name text not null,
  base_currency char(3) not null references currency,
  country char(2),
  parent_id uuid references company,    -- company hierarchy (consolidation)
  valid_during daterange not null default daterange(current_date, null),
  attributes jsonb not null default '{}',
  created_at timestamptz not null default now());
comment on table company is 'Legal entity (owner: Finance). Workday: company. Its org tree node is org_unit with org_type = company.';

-- Workday WIDs and reference ids, and any other system's keys, for every core row.
create table external_ref (
  system text not null,                 -- 'workday', 'payroll_x', ...
  object text not null,                 -- 'worker', 'organization', 'company', ...
  external_id text not null,
  internal_id uuid not null,
  primary key (system, object, external_id));
create index external_ref_internal on external_ref (internal_id);
comment on table external_ref is 'External keys (Workday WID or reference id) for core rows (owner: core). Replaces external_ids jsonb columns.';
