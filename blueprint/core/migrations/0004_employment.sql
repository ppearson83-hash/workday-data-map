-- HR-001 shared core, migration 0004: jobs, positions, employment and the bitemporal assignment (design 3.4, 3.5).

create table job_profile (
  id uuid primary key default gen_random_uuid(),
  code text unique not null,
  title text not null,
  job_family text, management_level text, job_level text, pay_grade text,
  attrs jsonb not null default '{}',
  active boolean not null default true);
comment on table job_profile is 'Job catalogue (owner: HR). PSA job_title and project roles map to it.';

create table position (
  id uuid primary key default gen_random_uuid(),
  public_id text unique not null,
  job_profile_id uuid references job_profile,
  supervisory_org_id uuid references org_unit,
  location_id uuid references org_unit,
  fte numeric(4,2) not null default 1.0,
  status text not null default 'open' check (status in ('open','filled','frozen','closed')),
  valid_during daterange not null default daterange(current_date, null));
comment on table position is 'Headcount slot in a supervisory org (owner: HR).';

alter table org_unit add constraint org_unit_manager_position_fkey
  foreign key (manager_position_id) references position;

create table employment (
  id uuid primary key default gen_random_uuid(),
  person_id uuid not null references person,
  worker_number text unique not null,
  worker_type text not null,                   -- ref_code worker_type: employee | contingent
  status text not null check (status in ('pre_hire','active','on_leave','terminated')),
  hire_date date, original_hire_date date, termination_date date,
  is_primary boolean not null default true);
create index employment_person on employment (person_id);
comment on table employment is 'A worker role held by a person (owner: HR). One person can hold several (rehire, concurrent jobs).';
