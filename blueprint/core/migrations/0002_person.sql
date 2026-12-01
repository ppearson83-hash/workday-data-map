-- HR-001 shared core, migration 0002: person and its sensitivity-split satellites (design 3.2).
-- A person is a human. Finance's party (supplier, customer, payee) and PSA's customer stay in their areas;
-- PSA's worker and Finance's worker-as-payee point at person (PSA-001, FIN-005).

create table person (
  id uuid primary key default gen_random_uuid(),
  public_id text unique not null,              -- e.g. P-000123
  preferred_name text not null,
  legal_name jsonb not null,                   -- {given, family, ...}
  work_email text unique,
  auth_user_id uuid unique,                    -- the identity provider's user id (Supabase auth.users.id); agents act as this person (SEC-001)
  created_at timestamptz not null default now());
comment on table person is 'A human: worker, contingent worker, pre-hire, candidate or contact (owner: HR). Sensitivity class: internal.';

create table person_contact (                  -- class: contact
  person_id uuid primary key references person,
  home_address jsonb, personal_email text, phone text);
create table person_identity (                 -- class: gov_id
  person_id uuid not null references person,
  id_type text not null, id_value text not null, country char(2),
  primary key (person_id, id_type));
create table person_sensitive (                -- class: special_category
  person_id uuid primary key references person,
  date_of_birth date, gender text, ethnicity text, disability jsonb);
create table person_relationship (             -- dependent | beneficiary | emergency_contact
  person_id uuid not null references person,
  related_person_id uuid not null references person,
  rel_type text not null,
  valid_during daterange not null default daterange(current_date, null),
  primary key (person_id, related_person_id, rel_type));
comment on table person_contact is 'Sensitivity class: contact (owner: HR).';
comment on table person_identity is 'Sensitivity class: gov_id (owner: HR).';
comment on table person_sensitive is 'Sensitivity class: special_category (owner: HR).';
comment on table person_relationship is 'Dependents, beneficiaries, emergency contacts (owner: HR). Sensitivity class: contact.';
