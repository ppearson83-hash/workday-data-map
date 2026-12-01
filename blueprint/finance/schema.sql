-- Free-to-run, AI-native Finance core schema (Postgres). Blueprint derived from the Workday Finance KB.
-- Design: append-only ledger, dimensions as rows (not 137 worktag columns), one party table, typed documents,
-- generic workflow state + policy-as-code, bitemporal master data, actor_type on every audit row.

create extension if not exists pgcrypto;

-- ---------- reference / setup ----------
create table currency (code char(3) primary key, name text not null, minor_units int not null default 2);
create table company (
  id uuid primary key default gen_random_uuid(), code text unique not null, name text not null,
  base_currency char(3) not null references currency, parent_id uuid references company,   -- company hierarchy
  valid_from date not null default current_date, valid_to date, external_ids jsonb not null default '{}');
create table fiscal_period (
  id uuid primary key default gen_random_uuid(), company_id uuid not null references company,
  year int not null, period int not null, starts_on date not null, ends_on date not null,
  status text not null default 'open' check (status in ('future','open','closing','closed')), unique (company_id, year, period));
create table currency_rate (from_ccy char(3) references currency, to_ccy char(3) references currency, rate_type text not null default 'spot',
  effective_on date not null, rate numeric(20,10) not null, primary key (from_ccy, to_ccy, rate_type, effective_on));
create table ledger_account (
  id uuid primary key default gen_random_uuid(), code text unique not null, name text not null,
  account_type text not null check (account_type in ('asset','liability','equity','revenue','expense')),
  parent_id uuid references ledger_account,   -- replaces account sets / summaries
  is_retained_earnings boolean default false, valid_from date not null default current_date, valid_to date);

-- ---------- dimensions (Workday worktags) ----------
create table dimension_type (code text primary key, name text not null, is_hierarchical boolean default false); -- cost_center, fund, project, grant, region, custom_01..
create table dimension_value (
  id uuid primary key default gen_random_uuid(), dimension_type text not null references dimension_type,
  code text not null, name text not null, parent_id uuid references dimension_value, company_id uuid references company,
  manager_party_id uuid, valid_from date not null default current_date, valid_to date, unique (dimension_type, code));
create table dimension_rule (  -- which dimensions are required/allowed, e.g. per ledger account or spend category
  id uuid primary key default gen_random_uuid(), applies_to text not null, applies_to_id uuid,
  dimension_type text not null references dimension_type, requirement text not null check (requirement in ('required','optional','not_allowed')));

-- ---------- parties (supplier, customer, worker-as-payee, ad hoc payee) ----------
create table party (
  id uuid primary key default gen_random_uuid(), name text not null, tax_id text, country char(2),
  roles text[] not null default '{}',   -- {'supplier','customer','worker','payee'}
  status text not null default 'active', default_currency char(3) references currency,
  payment_terms_days int, external_ids jsonb not null default '{}', valid_from date not null default current_date, valid_to date);
create table party_bank_account (id uuid primary key default gen_random_uuid(), party_id uuid not null references party,
  iban text, account_number text, routing text, currency char(3) references currency, is_default boolean default false);
create table category (  -- spend categories, revenue categories, expense items, purchase items
  id uuid primary key default gen_random_uuid(), kind text not null check (kind in ('spend','revenue','expense_item','purchase_item')),
  code text unique not null, name text not null);

-- ---------- documents (requisition, PO, receipt, supplier invoice, customer invoice, expense report, ...) ----------
create table document (
  id uuid primary key default gen_random_uuid(),
  doc_type text not null check (doc_type in ('requisition','purchase_order','receipt','supplier_invoice','customer_invoice',
     'expense_report','spend_authorization','supplier_contract','ad_hoc_payment','misc_payment_request','budget_amendment')),
  company_id uuid not null references company, party_id uuid references party, number text,
  doc_date date not null, due_date date, currency char(3) not null references currency, total numeric(20,4),
  state text not null default 'draft',   -- draft|submitted|approved|posted|paid|closed|canceled|reversed
  source_document_id uuid references document,   -- PO -> receipt -> invoice chain
  created_by uuid, created_by_type text not null default 'human' check (created_by_type in ('human','agent','integration')),
  external_ids jsonb not null default '{}', created_at timestamptz not null default now());
create table document_line (
  id uuid primary key default gen_random_uuid(), document_id uuid not null references document on delete cascade,
  line_no int not null, category_id uuid references category, description text, quantity numeric(20,6), unit_price numeric(20,6),
  amount numeric(20,4) not null, tax_code text, ledger_account_id uuid references ledger_account,
  source_line_id uuid references document_line,  -- 3-way match: invoice line -> receipt line -> PO line
  unique (document_id, line_no));
create table line_dimension (  -- splits: one line can carry several rows with share < 1
  line_id uuid not null references document_line on delete cascade, dimension_type text not null references dimension_type,
  value_id uuid not null references dimension_value, share numeric(9,6) not null default 1, primary key (line_id, dimension_type, value_id));

-- ---------- ledger (append-only) ----------
create table posting_rule (  -- replaces account posting rules: e.g. spend category -> expense account
  id uuid primary key default gen_random_uuid(), doc_type text not null, match jsonb not null, debit_account_id uuid references ledger_account,
  credit_account_id uuid references ledger_account, priority int not null default 100, valid_from date not null default current_date, valid_to date);
create table journal (
  id uuid primary key default gen_random_uuid(), company_id uuid not null references company, fiscal_period_id uuid not null references fiscal_period,
  journal_source text not null,  -- manual, supplier_invoice, settlement, depreciation, allocation, revaluation, ...
  source_document_id uuid references document, accounting_date date not null, memo text,
  reverses_journal_id uuid references journal, posted_at timestamptz not null default now(), posted_by uuid, posted_by_type text not null default 'human');
create table journal_line (
  id uuid primary key default gen_random_uuid(), journal_id uuid not null references journal, ledger_account_id uuid not null references ledger_account,
  debit numeric(20,4) not null default 0, credit numeric(20,4) not null default 0, currency char(3) not null references currency,
  txn_amount numeric(20,4), base_amount numeric(20,4) not null, dimensions jsonb not null default '{}',  -- denormalised copy for fast reporting
  check (debit = 0 or credit = 0));
-- immutability: no update/delete on posted ledger rows (corrections are reversing journals)
create rule journal_line_no_update as on update to journal_line do instead nothing;
create rule journal_line_no_delete as on delete to journal_line do instead nothing;

-- ---------- cash, banking, settlement ----------
create table bank_account (id uuid primary key default gen_random_uuid(), company_id uuid not null references company, name text not null,
  iban text, currency char(3) not null references currency, ledger_account_id uuid references ledger_account);
create table payment (
  id uuid primary key default gen_random_uuid(), bank_account_id uuid not null references bank_account, party_id uuid references party,
  direction text not null check (direction in ('out','in')), method text, amount numeric(20,4) not null, currency char(3) not null,
  payment_date date not null, state text not null default 'draft', settlement_run_id uuid);
create table payment_application (payment_id uuid references payment, document_id uuid references document, amount numeric(20,4) not null,
  primary key (payment_id, document_id));
create table bank_statement_line (id uuid primary key default gen_random_uuid(), bank_account_id uuid not null references bank_account,
  booked_on date not null, amount numeric(20,4) not null, reference text, counterparty text, raw jsonb);
create table reconciliation_match (statement_line_id uuid references bank_statement_line, payment_id uuid references payment,
  journal_line_id uuid references journal_line, matched_by_type text not null default 'agent', confidence numeric(4,3), confirmed_by uuid);

-- ---------- assets & budgets ----------
create table asset (id uuid primary key default gen_random_uuid(), company_id uuid not null references company, tag text unique, name text not null,
  asset_class text not null, in_service_on date, cost numeric(20,4), useful_life_months int, method text default 'straight_line',
  source_line_id uuid references document_line, state text not null default 'registered');
create table asset_event (id uuid primary key default gen_random_uuid(), asset_id uuid not null references asset,
  event_type text not null check (event_type in ('register','place_in_service','depreciate','transfer','adjust','impair','dispose')),
  effective_on date not null, amount numeric(20,4), journal_id uuid references journal, details jsonb);
create table budget (id uuid primary key default gen_random_uuid(), company_id uuid not null references company, name text not null,
  fiscal_year int not null, kind text not null default 'operating', state text not null default 'draft');
create table budget_line (budget_id uuid references budget, ledger_account_id uuid references ledger_account, fiscal_period_id uuid references fiscal_period,
  dimensions jsonb not null default '{}', amount numeric(20,4) not null);

-- ---------- workflow, policy, audit ----------
create table approval_policy (  -- policy-as-code mirror; source of truth lives in the repo
  id text primary key, doc_type text not null, rule jsonb not null, version int not null);
create table workflow_event (  -- append-only state transitions for every document (replaces BP event history)
  id bigserial primary key, document_id uuid not null references document, from_state text, to_state text not null,
  action text not null, actor uuid, actor_type text not null check (actor_type in ('human','agent','system')),
  policy_id text references approval_policy, comment text, at timestamptz not null default now());
create table outbox (id bigserial primary key, event_type text not null, subject_id uuid not null, payload jsonb not null,
  created_at timestamptz not null default now(), delivered_at timestamptz);
create table audit_log (id bigserial primary key, table_name text not null, row_id uuid, action text not null,
  actor uuid, actor_type text not null, before jsonb, after jsonb, at timestamptz not null default now());

-- reporting views (examples)
create view v_trial_balance as
  select j.company_id, j.fiscal_period_id, l.ledger_account_id, sum(l.debit) debit, sum(l.credit) credit, sum(l.debit - l.credit) net
  from journal_line l join journal j on j.id = l.journal_id group by 1,2,3;
create view v_ap_open as
  select d.id, d.party_id, d.company_id, d.due_date, d.total - coalesce(sum(pa.amount),0) open_amount
  from document d left join payment_application pa on pa.document_id = d.id
  where d.doc_type = 'supplier_invoice' and d.state in ('approved','posted') group by d.id;
