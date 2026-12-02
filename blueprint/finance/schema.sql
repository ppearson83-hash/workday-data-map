-- Free-to-run, AI-native Finance core schema (Postgres). Blueprint derived from the Workday Finance KB.
-- Design: append-only ledger, dimensions as rows (not 137 worktag columns), one party table, typed documents,
-- generic workflow state + policy-as-code, bitemporal master data, actor_type on every audit row.
-- Loads on top of the shared core (blueprint/core, HR-001): blueprint/core/migrate.sh first, then this file.

create extension if not exists pgcrypto;

-- ---------- reference / setup ----------
-- currency and company are in the shared core (blueprint/core, HR-001), applied before this file.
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
-- Bank details are a fraud target (FIN-018): each version has validity dates, who entered it and who approved it
-- (never the same person), changing the details clears the approval, and every earlier version is kept.
create table party_bank_account (id uuid primary key default gen_random_uuid(), party_id uuid not null references party,
  iban text, account_number text, routing text, currency char(3) references currency, is_default boolean default false,
  valid_from date not null default current_date, valid_to date,
  created_by uuid not null, created_at timestamptz not null default now(), approved_by uuid, approved_at timestamptz,
  check (valid_to is null or valid_to >= valid_from),
  check ((approved_by is null) = (approved_at is null)),
  check (approved_by is null or approved_by <> created_by));
create table party_bank_account_history (  -- one row per earlier version, written by a trigger; append-only
  id uuid not null, party_id uuid not null, iban text, account_number text, routing text, currency char(3), is_default boolean,
  valid_from date not null, valid_to date, created_by uuid not null, created_at timestamptz not null, approved_by uuid, approved_at timestamptz,
  operation text not null check (operation in ('UPDATE','DELETE')), recorded_at timestamptz not null default now());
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
  state text not null default 'draft'
    check (state in ('draft','submitted','approved','posted','paid','closed','canceled','reversed')),
  source_document_id uuid references document,   -- PO -> receipt -> invoice chain
  created_by uuid, created_by_type text not null check (created_by_type in ('human','agent','integration')),  -- no default: say who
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
  reverses_journal_id uuid unique references journal,  -- a correction is a reversing journal; each journal is reversed at most once
  posted_at timestamptz not null default now(), posted_by uuid,
  posted_by_type text not null check (posted_by_type in ('human','agent','integration','system')));  -- no default: say who
create table journal_line (
  id uuid primary key default gen_random_uuid(), journal_id uuid not null references journal, ledger_account_id uuid not null references ledger_account,
  debit numeric(20,4) not null default 0, credit numeric(20,4) not null default 0, currency char(3) not null references currency,
  txn_amount numeric(20,4), base_amount numeric(20,4) not null, dimensions jsonb not null default '{}',  -- denormalised copy for fast reporting
  check (debit >= 0 and credit >= 0 and (debit = 0 or credit = 0) and debit + credit > 0));

-- ---------- ledger controls (FIN-018) ----------
-- Triggers fire for every role, the table owner included; only a superuser who disables them gets round them.
-- 1. Posted rows are immutable: update, delete and truncate raise an error (not "zero rows changed").
create function fin_refuse_change() returns trigger language plpgsql as $$
begin
  raise exception '% on % is not allowed: posted rows are immutable; correct a journal by posting one with reverses_journal_id',
    tg_op, tg_table_name using errcode = 'restrict_violation';
end $$;
create trigger journal_immutable before update or delete on journal for each row execute function fin_refuse_change();
create trigger journal_no_truncate before truncate on journal for each statement execute function fin_refuse_change();
create trigger journal_line_immutable before update or delete on journal_line for each row execute function fin_refuse_change();
create trigger journal_line_no_truncate before truncate on journal_line for each statement execute function fin_refuse_change();

-- 2. A journal goes only into an open (or closing) period of its own company, dated inside the period.
create function fin_journal_period_check() returns trigger language plpgsql as $$
declare p fiscal_period;
begin
  select * into p from fiscal_period where id = new.fiscal_period_id;
  if p.status not in ('open', 'closing') then
    raise exception 'fiscal period %-% is %: post to an open period', p.year, p.period, p.status using errcode = 'check_violation';
  end if;
  if p.company_id <> new.company_id then
    raise exception 'fiscal period belongs to another company' using errcode = 'check_violation';
  end if;
  if new.accounting_date not between p.starts_on and p.ends_on then
    raise exception 'accounting date % is outside fiscal period %-%', new.accounting_date, p.year, p.period using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger journal_period_check before insert on journal for each row execute function fin_journal_period_check();

-- 3. Lines are written with their journal, in the same transaction, never added to a journal posted earlier.
--    (Insert a journal and its lines without a savepoint between them.)
create function fin_journal_line_same_transaction() returns trigger language plpgsql as $$
begin
  if not exists (select 1 from journal j where j.id = new.journal_id
                 and j.xmin::text = (pg_current_xact_id()::text::bigint % 4294967296)::text) then
    raise exception 'journal % was posted in an earlier transaction: post a reversing journal instead of adding lines', new.journal_id
      using errcode = 'restrict_violation';
  end if;
  return new;
end $$;
create trigger journal_line_same_transaction before insert on journal_line for each row execute function fin_journal_line_same_transaction();

-- 4. Debits equal credits, checked at commit for every journal touched, and a journal has at least two lines.
create function fin_journal_balanced() returns trigger language plpgsql as $$
declare jid uuid; d numeric; c numeric; n int;
begin
  if tg_table_name = 'journal' then jid := new.id; else jid := new.journal_id; end if;
  select coalesce(sum(debit), 0), coalesce(sum(credit), 0), count(*) into d, c, n from journal_line where journal_id = jid;
  if n < 2 then
    raise exception 'journal % has % line(s): a journal needs at least two', jid, n using errcode = 'check_violation';
  end if;
  if d <> c then
    raise exception 'journal % does not balance: debits %, credits %', jid, d, c using errcode = 'check_violation';
  end if;
  return null;
end $$;
create constraint trigger journal_balanced after insert on journal deferrable initially deferred
  for each row execute function fin_journal_balanced();
create constraint trigger journal_line_balanced after insert on journal_line deferrable initially deferred
  for each row execute function fin_journal_balanced();

-- ---------- cash, banking, settlement ----------
create table bank_account (id uuid primary key default gen_random_uuid(), company_id uuid not null references company, name text not null,
  iban text, currency char(3) not null references currency, ledger_account_id uuid references ledger_account);
create table payment (
  id uuid primary key default gen_random_uuid(), bank_account_id uuid not null references bank_account, party_id uuid references party,
  direction text not null check (direction in ('out','in')), method text, amount numeric(20,4) not null, currency char(3) not null,
  payment_date date not null, settlement_run_id uuid,
  state text not null default 'draft' check (state in ('draft','approved','released','settled','rejected','returned','canceled')));
create table payment_application (payment_id uuid references payment, document_id uuid references document, amount numeric(20,4) not null,
  primary key (payment_id, document_id));
create table bank_statement_line (id uuid primary key default gen_random_uuid(), bank_account_id uuid not null references bank_account,
  booked_on date not null, amount numeric(20,4) not null, reference text, counterparty text, raw jsonb);
-- A match is a proposal until a person confirms it; an agent's match never counts on its own (FIN-018).
create table reconciliation_match (id uuid primary key default gen_random_uuid(),
  statement_line_id uuid references bank_statement_line, payment_id uuid references payment, journal_line_id uuid references journal_line,
  matched_by uuid, matched_by_type text not null check (matched_by_type in ('human','agent','integration')),  -- no default: say who
  confidence numeric(4,3), status text not null default 'proposed' check (status in ('proposed','confirmed','rejected')),
  confirmed_by uuid, confirmed_by_type text check (confirmed_by_type in ('human','agent','integration')), confirmed_at timestamptz,
  check (status <> 'confirmed' or (confirmed_by is not null and confirmed_by_type is not null and confirmed_at is not null)),
  check (status <> 'confirmed' or matched_by_type = 'human' or confirmed_by_type = 'human'),
  check (confirmed_by is null or matched_by is null or confirmed_by <> matched_by));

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
-- outbox is in the shared core (HR-001): topic = event type, processed_at = delivered.
create table audit_log (id bigserial primary key, table_name text not null, row_id uuid, action text not null,
  actor uuid, actor_type text not null, before jsonb, after jsonb, at timestamptz not null default now());

-- Bank details: a change to the account clears the approval; every earlier version goes to the history, which is append-only.
-- security definer: search_path is pinned to pg_catalog and the history table is qualified with the trigger table's own
-- schema, so a role that can create objects elsewhere cannot plant a same-named table or function.
create function fin_bank_account_change() returns trigger language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if tg_op = 'UPDATE' and (new.iban, new.account_number, new.routing, new.currency)
                          is distinct from (old.iban, old.account_number, old.routing, old.currency) then
    new.approved_by := null; new.approved_at := null;
  end if;
  execute format('insert into %I.party_bank_account_history (id, party_id, iban, account_number, routing, currency, is_default,
                    valid_from, valid_to, created_by, created_at, approved_by, approved_at, operation)
                  values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)', tg_table_schema)
    using old.id, old.party_id, old.iban, old.account_number, old.routing, old.currency, old.is_default, old.valid_from, old.valid_to,
          old.created_by, old.created_at, old.approved_by, old.approved_at, tg_op;
  return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger party_bank_account_versions before update or delete on party_bank_account
  for each row execute function fin_bank_account_change();
create trigger party_bank_account_history_immutable before update or delete on party_bank_account_history
  for each row execute function fin_refuse_change();
create trigger party_bank_account_history_no_truncate before truncate on party_bank_account_history
  for each statement execute function fin_refuse_change();
-- Bank class data (SEC-004): the history gets the same access as party_bank_account, never a wider one. Both deny by
-- default (row-level security on, no policies) until the SEC-005 policies exist, and SEC-005 gives the history no
-- select policy for application roles (an audit role only); the trigger above writes the
-- history as the owner (security definer), so an application role never needs rights on it.
alter table party_bank_account enable row level security;
alter table party_bank_account_history enable row level security;
revoke all on party_bank_account, party_bank_account_history from public;

-- reporting views (examples)
create view v_trial_balance as
  select j.company_id, j.fiscal_period_id, l.ledger_account_id, sum(l.debit) debit, sum(l.credit) credit, sum(l.debit - l.credit) net
  from journal_line l join journal j on j.id = l.journal_id group by 1,2,3;
create view v_ap_open as
  select d.id, d.party_id, d.company_id, d.due_date, d.total - coalesce(sum(pa.amount),0) open_amount
  from document d left join payment_application pa on pa.document_id = d.id
  where d.doc_type = 'supplier_invoice' and d.state in ('approved','posted') group by d.id;
