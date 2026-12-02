-- FIN-005 shared core, migration 0016: party moves into the core.
-- A party is anyone the business trades with or pays: supplier, customer, worker-as-payee or one-off payee.
-- Finance owns it; PSA points its customers at it (psa.customer is transitional, ownership.csv), and the Finance
-- dimension 'customer' and 'supplier' values point at it, so a customer is one row in every area.
-- A party that is a person (a worker paid expenses, a sole trader) links to person; the person's own pay account
-- stays in HR's person_bank_account (class bank), and Finance's party_bank_account holds counterparty accounts only.

create table party (
  id uuid primary key default gen_random_uuid(),
  party_number text unique not null,
  name text not null,
  roles text[] not null default '{}'
    check (roles <@ array['supplier', 'customer', 'worker', 'payee']::text[]),
  status text not null default 'active' check (status in ('prospect', 'active', 'inactive', 'blocked')),
  tax_id text,
  country char(2),
  default_currency char(3) references currency,
  payment_terms_days int check (payment_terms_days >= 0),
  person_id uuid references person,
  company_id uuid references company,
  valid_during daterange not null default daterange(current_date, null),
  created_at timestamptz not null default now(),
  check (not ('worker' = any (roles)) or person_id is not null));
create index party_person on party (person_id) where person_id is not null;
comment on table party is 'Supplier, customer, worker-as-payee or one-off payee, one row per counterparty (owner: Finance). Workday: supplier, customer, ad_hoc_payee. FIN-005.';
comment on column party.id is 'Surrogate key.';
comment on column party.party_number is 'Human-readable party number, e.g. S-000107 or C-000042.';
comment on column party.name is 'Legal or trading name. For a one-off payee who is a private individual with no person link, this is a private person''s name; SEC-005 will add the policy that limits who reads payee rows.';
comment on column party.roles is 'What the party is to us: supplier, customer, worker, payee. A party can hold several roles.';
comment on column party.status is 'prospect, active, inactive or blocked (blocked: no new documents or payments).';
comment on column party.tax_id is 'Tax registration number (class gov_id when the party is a person).';
comment on column party.country is 'ISO 3166-1 alpha-2 country of registration.';
comment on column party.default_currency is 'Default document currency.';
comment on column party.payment_terms_days is 'Default payment terms in days (Workday payment_terms).';
comment on column party.person_id is 'The person, when the party is one (required for the worker role).';
comment on column party.company_id is 'Our own company, when the party is an intercompany counterparty.';
comment on column party.valid_during is 'Business dates the party may be used on new documents.';
comment on column party.created_at is 'When the row was written.';

-- Deny by default (SEC-027): row-level security on and forced, because a party can point at a person; no policy
-- until SEC-005 adds Finance's. Deletes are never granted: an unused party becomes inactive. created_at is
-- server-set evidence (SEC-028): core_app can neither insert nor update it, so it always comes from the default.
grant select on party to core_app;
grant insert (id, party_number, name, roles, status, tax_id, country, default_currency, payment_terms_days, person_id,
              company_id, valid_during) on party to core_app;
grant update (party_number, name, roles, status, tax_id, country, default_currency, payment_terms_days, person_id,
              company_id, valid_during) on party to core_app;
alter table party enable row level security;
alter table party force row level security;
