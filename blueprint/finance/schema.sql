-- Free-to-run, AI-native Finance core schema (Postgres). Blueprint derived from the Workday Finance KB.
-- Design: append-only ledger, dimensions as rows (not 137 worktag columns), one party table, typed documents,
-- generic workflow state + policy-as-code, bitemporal master data, actor_type on every audit row.
-- Loads on top of the shared core (blueprint/core, HR-001): blueprint/core/migrate.sh first, then this file.

create extension if not exists pgcrypto;

-- ---------- foundation (FIN-005): ledger target, fiscal calendar, rates, chart of accounts ----------
-- company, currency, org_unit, person, employment and party are in the shared core (blueprint/core, HR-001 and
-- FIN-005), applied before this file. Nothing here redefines them; the crosswalk is blueprint/finance/crosswalk.csv.

create table ledger_target_setting (
  company_id uuid primary key references company,
  target text not null check (target in ('builtin', 'business_central')),
  effective_from date not null,
  changed_by uuid not null,
  changed_at timestamptz not null default now());
comment on table ledger_target_setting is 'Where a company''s posted journals go (FIN-019): its own ledger or an external package. No row means builtin. New, no Workday source.';
comment on column ledger_target_setting.company_id is 'The company (shared core).';
comment on column ledger_target_setting.target is 'builtin (journal tables below) or business_central (journal export, blueprint/finance/ledger_target).';
comment on column ledger_target_setting.effective_from is 'First accounting date that goes to this target.';
comment on column ledger_target_setting.changed_by is 'Person who set it.';
comment on column ledger_target_setting.changed_at is 'When it was set.';

create table fiscal_year (
  id uuid primary key default gen_random_uuid(),
  company_id uuid not null references company,
  code text not null,
  starts_on date not null,
  ends_on date not null,
  status text not null default 'open' check (status in ('open', 'closed')),
  unique (company_id, code),
  check (ends_on > starts_on),
  exclude using gist (company_id with =, daterange(starts_on, ends_on, '[]') with &&));
comment on table fiscal_year is 'A company''s fiscal year; years of one company never overlap. Workday: fiscal_year (stub in the KB), fiscal_schedule (stub).';
comment on column fiscal_year.id is 'Surrogate key.';
comment on column fiscal_year.company_id is 'The company (shared core).';
comment on column fiscal_year.code is 'Year label, e.g. FY2026.';
comment on column fiscal_year.starts_on is 'First day of the year.';
comment on column fiscal_year.ends_on is 'Last day of the year.';
comment on column fiscal_year.status is 'open or closed (year-end close done).';

create table fiscal_period (
  id uuid primary key default gen_random_uuid(), company_id uuid not null references company,
  fiscal_year_id uuid not null references fiscal_year,
  year int not null, period int not null check (period between 1 and 12), starts_on date not null, ends_on date not null,
  status text not null default 'open' check (status in ('future','open','closing','closed')), unique (company_id, year, period),
  check (ends_on >= starts_on),
  exclude using gist (company_id with =, daterange(starts_on, ends_on, '[]') with &&));
comment on table fiscal_period is 'A posting period. Periods of one company never overlap and lie inside their fiscal year. Adjustment periods are out of scope for version 1. Workday: fiscal_period, ledger_period_status (stub).';
comment on column fiscal_period.id is 'Surrogate key.';
comment on column fiscal_period.company_id is 'The company (shared core); must equal the fiscal year''s.';
comment on column fiscal_period.fiscal_year_id is 'The year it belongs to.';
comment on column fiscal_period.year is 'Fiscal year number, e.g. 2026 (Workday monetary_year).';
comment on column fiscal_period.period is 'Period number in the year, 1 to 12 (Workday fiscal_posting_interval).';
comment on column fiscal_period.starts_on is 'First day (Workday fiscal_period_start_date).';
comment on column fiscal_period.ends_on is 'Last day (Workday fiscal_period_end_date).';
comment on column fiscal_period.status is 'future, open, closing or closed. Journals go only into open or closing periods (FIN-018). In keep-your-ledger mode this mirrors the external ledger (FIN-008).';

-- A period lies inside its fiscal year and belongs to the same company.
create function fin_period_in_year() returns trigger language plpgsql as $$
declare y fiscal_year;
begin
  select * into y from fiscal_year where id = new.fiscal_year_id;
  if y.company_id <> new.company_id then
    raise exception 'fiscal period and fiscal year belong to different companies' using errcode = 'check_violation';
  end if;
  if new.starts_on < y.starts_on or new.ends_on > y.ends_on then
    raise exception 'fiscal period % to % is outside fiscal year % (% to %)', new.starts_on, new.ends_on, y.code, y.starts_on, y.ends_on
      using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger fiscal_period_in_year before insert or update on fiscal_period for each row execute function fin_period_in_year();

create table currency_rate (from_ccy char(3) references currency, to_ccy char(3) references currency, rate_type text not null default 'spot',
  effective_on date not null, rate numeric(20,10) not null check (rate > 0), primary key (from_ccy, to_ccy, rate_type, effective_on),
  check (from_ccy <> to_ccy));
comment on table currency_rate is 'Exchange rate from one currency to another, by rate type and date. Workday: currency_rate_type (stub); rates themselves are API-only in the KB.';
comment on column currency_rate.from_ccy is 'Currency converted from (shared core currency).';
comment on column currency_rate.to_ccy is 'Currency converted to.';
comment on column currency_rate.rate_type is 'spot, average or budget (Workday currency_rate_type).';
comment on column currency_rate.effective_on is 'Date the rate applies from.';
comment on column currency_rate.rate is 'Units of to_ccy for one unit of from_ccy.';

create table ledger_account (
  id uuid primary key default gen_random_uuid(), code text unique not null, name text not null,
  account_type text not null check (account_type in ('asset','liability','equity','revenue','expense')),
  parent_id uuid references ledger_account,   -- replaces account sets / summaries
  is_posting boolean not null default true,
  is_retained_earnings boolean not null default false, external_code text,
  valid_from date not null, valid_to date,
  check (valid_to is null or valid_to >= valid_from));
comment on table ledger_account is 'Chart of accounts, one chart for all companies; summaries are rows with is_posting false. Workday: ledger_account, ledger_account_summary, account_set (stub), ledger_account_type (stub).';
comment on column ledger_account.id is 'Surrogate key.';
comment on column ledger_account.code is 'Account code, e.g. 6000 (Workday identifier / reference_id).';
comment on column ledger_account.name is 'Account name (Workday account_name).';
comment on column ledger_account.account_type is 'asset, liability, equity, revenue or expense; required (Workday ledger_account_type). Normal balance follows from it.';
comment on column ledger_account.parent_id is 'Summary account it rolls up to (Workday included_by_ledger_account_summary).';
comment on column ledger_account.is_posting is 'False for summary accounts, which journals cannot use.';
comment on column ledger_account.is_retained_earnings is 'The account year-end close moves profit and loss into (Workday target_for_year_end_closing_rule).';
comment on column ledger_account.external_code is 'Account number in the external ledger, for keep-your-ledger mode (FIN-019 account map).';
comment on column ledger_account.valid_from is 'First date the account can be used.';
comment on column ledger_account.valid_to is 'Last date the account can be used (Workday retired).';

-- ---------- dimensions (Workday worktags) ----------
-- Dimension values that are core objects point at them: a cost center is an org_unit, a worker an employment,
-- a customer or supplier a party. Approval routing reads dated role holders on the org_unit (core role_assignment,
-- FIN-021), so dimension_value has no manager column. A project is PSA's: project_id has no foreign key here,
-- because Finance loads before and without PSA; the combined deployment adds it.
create table dimension_type (code text primary key, name text not null, is_hierarchical boolean not null default false,
  source text not null default 'own' check (source in ('own', 'org_unit', 'employment', 'party', 'project')),
  external_code text);
comment on table dimension_type is 'A kind of dimension: cost_center, project, customer, supplier, worker, fund, region, custom_01.. . Workday: the worktag types and custom_worktag_01..15 (stubs).';
comment on column dimension_type.code is 'Dimension code, e.g. cost_center.';
comment on column dimension_type.name is 'Display name.';
comment on column dimension_type.is_hierarchical is 'Whether values have parents.';
comment on column dimension_type.source is 'Where its values come from: own rows, or a core object (org_unit, employment, party) or a PSA project.';
comment on column dimension_type.external_code is 'Dimension code in the external ledger, for keep-your-ledger mode (FIN-019 dimension map).';

create table dimension_value (
  id uuid primary key default gen_random_uuid(), dimension_type text not null references dimension_type,
  code text not null, name text not null, parent_id uuid references dimension_value, company_id uuid references company,
  org_unit_id uuid references org_unit, employment_id uuid references employment, party_id uuid references party,
  project_id uuid,
  valid_from date not null default current_date, valid_to date, unique (dimension_type, code),
  check (num_nonnulls(org_unit_id, employment_id, party_id, project_id) <= 1),
  check (valid_to is null or valid_to >= valid_from));
comment on table dimension_value is 'A value of a dimension, e.g. cost center CC100. Workday: cost_center, region, fund, project (stub), customer and the custom worktags.';
comment on column dimension_value.id is 'Surrogate key.';
comment on column dimension_value.dimension_type is 'Its dimension type.';
comment on column dimension_value.code is 'Value code, unique within the type.';
comment on column dimension_value.name is 'Display name.';
comment on column dimension_value.parent_id is 'Parent value, for hierarchical types.';
comment on column dimension_value.company_id is 'Company it is restricted to, if any.';
comment on column dimension_value.org_unit_id is 'The org_unit it is, when the type''s source is org_unit (cost center, region).';
comment on column dimension_value.employment_id is 'The employment it is, when the type''s source is employment (worker).';
comment on column dimension_value.party_id is 'The party it is, when the type''s source is party (customer, supplier).';
comment on column dimension_value.project_id is 'The PSA project it is, when the type''s source is project. No foreign key in this file (see above).';
comment on column dimension_value.valid_from is 'First date it can be used.';
comment on column dimension_value.valid_to is 'Last date it can be used.';

-- A value points at the core object its type names, and only that one.
create function fin_dimension_value_source() returns trigger language plpgsql as $$
declare src text;
begin
  select source into src from dimension_type where code = new.dimension_type;
  if (src = 'org_unit') <> (new.org_unit_id is not null)
     or (src = 'employment') <> (new.employment_id is not null)
     or (src = 'party') <> (new.party_id is not null)
     or (src = 'project') <> (new.project_id is not null) then
    raise exception 'dimension value %/% must point at its % (and nothing else)', new.dimension_type, new.code, src
      using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger dimension_value_source before insert or update on dimension_value for each row execute function fin_dimension_value_source();

create table dimension_rule (  -- which dimensions are required/allowed, e.g. per ledger account or spend category
  id uuid primary key default gen_random_uuid(), applies_to text not null, applies_to_id uuid,
  dimension_type text not null references dimension_type, requirement text not null check (requirement in ('required','optional','not_allowed')));
comment on table dimension_rule is 'Which dimensions a ledger account or category requires, allows or refuses. Workday: account posting rule conditions and worktag requirements (no table in the KB).';
comment on column dimension_rule.id is 'Surrogate key.';
comment on column dimension_rule.applies_to is 'ledger_account or category.';
comment on column dimension_rule.applies_to_id is 'The account or category; null means every one.';
comment on column dimension_rule.dimension_type is 'The dimension the rule is about.';
comment on column dimension_rule.requirement is 'required, optional or not_allowed.';

-- ---------- parties ----------
-- party is in the shared core (0016_party.sql). Worker payees are parties with the worker role and a person_id;
-- their pay account is HR's person_bank_account, so party_bank_account below holds counterparty accounts only.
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
  operation text not null check (operation in ('UPDATE','DELETE')), recorded_at timestamptz not null default now(),
  changed_by uuid,                -- core_person_id() of the session that made the change; null for an owner load
  changed_by_role text not null); -- the database login (session_user) that made the change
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
  amount numeric(20,4) not null,
  tax_code text,  -- out of scope for version 1: FIN-020 replaces it with tax_code_id references a dated tax_code table
  ledger_account_id uuid references ledger_account,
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
declare p fiscal_period; co text; led text := fin_journal_ledger(new.journal_source); ls text;
begin
  select * into p from fiscal_period where id = new.fiscal_period_id;
  select code into co from company where id = p.company_id;
  if p.status not in ('open', 'closing') then
    raise exception 'fiscal period %-% of company % is %: post to an open period', p.year, lpad(p.period::text, 2, '0'), co, p.status
      using errcode = 'check_violation';
  end if;
  if p.company_id <> new.company_id then
    raise exception 'fiscal period belongs to another company' using errcode = 'check_violation';
  end if;
  if new.accounting_date not between p.starts_on and p.ends_on then
    raise exception 'accounting date % is outside fiscal period %-%', new.accounting_date, p.year, p.period using errcode = 'check_violation';
  end if;
  -- A sub-ledger closed for the period (FIN-008) refuses its own postings while general journals still post.
  if led <> 'gl' then
    select status into ls from fiscal_period_ledger_status where fiscal_period_id = p.id and ledger = led;
    if ls = 'closed' then
      raise exception 'fiscal period %-% of company % is closed for %: post to an open period', p.year, lpad(p.period::text, 2, '0'), co, upper(led)
        using errcode = 'check_violation';
    end if;
  end if;
  -- An application session cannot choose when it posted (FIN-023): the lock compares against server time.
  if core_writer_kind() = 'app' then
    new.posted_at := now();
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

-- 3b. A line posts to a posting account (not a summary) that is valid on the journal's date (FIN-005).
create function fin_journal_line_account() returns trigger language plpgsql as $$
declare a ledger_account; d date;
begin
  select * into a from ledger_account where id = new.ledger_account_id;
  select accounting_date into d from journal where id = new.journal_id;
  if not a.is_posting then
    raise exception 'ledger account % is a summary account: post to one of its posting accounts', a.code using errcode = 'check_violation';
  end if;
  if d < a.valid_from or d > coalesce(a.valid_to, d) then
    raise exception 'ledger account % is not valid on %', a.code, d using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger journal_line_account before insert on journal_line for each row execute function fin_journal_line_account();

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

-- ---------- period status and locks (FIN-008) ----------
-- fiscal_period.status is the general ledger's status. A sub-ledger (AP, AR, assets, payroll) can be closed for a
-- period on its own, which stops its postings while general journals in the period still post. Status changes only
-- through fin_close_period and fin_reopen_period (the application role has no rights on these tables), each change is
-- written to fiscal_period_status_change by trigger, and a change by a signed-in person is also an event in event_log.
-- Workday: ledger_period_status (stub), ledger_period_status_activity; Submit_Mass_Update_Ledger_Period_Status.
create function fin_journal_ledger(p_journal_source text) returns text language sql immutable as $$
  select case p_journal_source when 'supplier_invoice' then 'ap' when 'customer_invoice' then 'ar'
                               when 'depreciation' then 'assets' when 'payroll' then 'payroll' else 'gl' end
$$;
comment on function fin_journal_ledger(text) is 'The ledger a journal source belongs to: ap, ar, assets, payroll, or gl for general journals.';

create table fiscal_period_ledger_status (
  fiscal_period_id uuid not null references fiscal_period,
  ledger text not null check (ledger in ('ap', 'ar', 'assets', 'payroll')),
  status text not null check (status in ('open', 'closing', 'closed')),
  primary key (fiscal_period_id, ledger));
comment on table fiscal_period_ledger_status is 'A sub-ledger''s status for a period, when it differs from open. No row means open. Workday: ledger_period_status (stub).';
comment on column fiscal_period_ledger_status.fiscal_period_id is 'The period.';
comment on column fiscal_period_ledger_status.ledger is 'ap, ar, assets or payroll.';
comment on column fiscal_period_ledger_status.status is 'open, closing or closed.';

create table period_control_setting (
  company_id uuid primary key references company,
  reopen_needs_second_person boolean not null default false);
comment on table period_control_setting is 'Per-company period control options. No row means the defaults. New, no Workday source.';
comment on column period_control_setting.company_id is 'The company (shared core).';
comment on column period_control_setting.reopen_needs_second_person is 'When true, the person who closed a period cannot reopen it.';

create table fiscal_period_status_change (
  id bigint generated by default as identity primary key,
  fiscal_period_id uuid not null references fiscal_period,
  ledger text not null check (ledger in ('gl', 'ap', 'ar', 'assets', 'payroll')),
  from_status text, to_status text not null,
  reason text,
  changed_by uuid,                 -- core_person_id() of the session; null for an owner or load session
  via_agent text,                  -- always null: agents cannot change period status
  changed_by_role text not null,   -- the database login (session_user)
  event_id bigint references event_log,
  recorded_at timestamptz not null default now());
comment on table fiscal_period_status_change is 'Every change of every period''s status, written by trigger; append-only. Workday: ledger_period_status_activity.';
comment on column fiscal_period_status_change.id is 'Surrogate key, in order of change.';
comment on column fiscal_period_status_change.fiscal_period_id is 'The period.';
comment on column fiscal_period_status_change.ledger is 'gl for the period itself, or the sub-ledger.';
comment on column fiscal_period_status_change.from_status is 'Status before (null when a sub-ledger row is first written, meaning open).';
comment on column fiscal_period_status_change.to_status is 'Status after.';
comment on column fiscal_period_status_change.reason is 'Why, required for a reopen.';
comment on column fiscal_period_status_change.changed_by is 'Signed-in person who made the change, from the session.';
comment on column fiscal_period_status_change.via_agent is 'Agent in the token; period changes refuse agents, so always null.';
comment on column fiscal_period_status_change.changed_by_role is 'Database login that made the change.';
comment on column fiscal_period_status_change.event_id is 'The event_log row for the change, when a person made it.';
comment on column fiscal_period_status_change.recorded_at is 'When the change was made (server time).';
create trigger fiscal_period_status_change_immutable before update or delete on fiscal_period_status_change
  for each row execute function fin_refuse_change();
create trigger fiscal_period_status_change_no_truncate before truncate on fiscal_period_status_change
  for each statement execute function fin_refuse_change();

-- Records every status change, whoever makes it. The reason and event id come from the command functions below,
-- through transaction-local settings that only they set (the application role cannot write these tables at all).
create function fin_period_status_log() returns trigger language plpgsql as $$
declare old_status text;
begin
  if tg_table_name = 'fiscal_period' then
    if tg_op = 'UPDATE' and new.status is not distinct from old.status then return new; end if;
    old_status := case when tg_op = 'UPDATE' then old.status end;
    insert into fiscal_period_status_change (fiscal_period_id, ledger, from_status, to_status, reason, changed_by, via_agent,
                                             changed_by_role, event_id)
    values (new.id, 'gl', old_status, new.status, nullif(current_setting('fin.period_reason', true), ''), core_person_id(),
            core_via_agent(), session_user, nullif(current_setting('fin.period_event', true), '')::bigint);
  else
    if tg_op = 'UPDATE' and new.status is not distinct from old.status then return new; end if;
    old_status := case when tg_op = 'UPDATE' then old.status end;
    insert into fiscal_period_status_change (fiscal_period_id, ledger, from_status, to_status, reason, changed_by, via_agent,
                                             changed_by_role, event_id)
    values (new.fiscal_period_id, new.ledger, old_status, new.status, nullif(current_setting('fin.period_reason', true), ''),
            core_person_id(), core_via_agent(), session_user, nullif(current_setting('fin.period_event', true), '')::bigint);
  end if;
  return new;
end $$;
create trigger fiscal_period_status_logged after insert or update of status on fiscal_period
  for each row execute function fin_period_status_log();
create trigger fiscal_period_ledger_status_logged after insert or update of status on fiscal_period_ledger_status
  for each row execute function fin_period_status_log();
create trigger fiscal_period_ledger_status_no_delete before delete or truncate on fiscal_period_ledger_status
  for each statement execute function fin_refuse_change();

insert into role_definition (code, area, description)
  values ('finance_controller', 'finance', 'Closes and reopens fiscal periods (FIN-008)') on conflict do nothing;

-- Whether the signed-in person holds finance_controller for a company: scope all, or an org or org subtree that
-- is (or contains) the company's own org unit (org_type company). A cost center inside the company is not enough.
create function fin_controls_company(p_company uuid) returns boolean language sql stable security definer as $$
  select exists (
    select 1 from core_my_roles() r
     where r.role_code = 'finance_controller'
       and (r.scope = 'all'
            or (r.scope = 'org' and exists (select 1 from org_unit o
                                             where o.id = r.org_unit_id and o.org_type = 'company' and o.company_id = p_company))
            or (r.scope = 'org_subtree' and exists (
                  select 1 from org_unit o
                   where o.org_type = 'company' and o.company_id = p_company
                     and (o.id = r.org_unit_id
                          or exists (select 1 from org_closure c where c.ancestor_id = r.org_unit_id and c.descendant_id = o.id))))))
$$;

-- The one way an application changes period status. Security definer: the caller needs no rights on the tables.
-- It refuses without a signed-in person (SEC-028), refuses an agent, needs the finance_controller role, and a reopen
-- (closed to open or closing) needs a reason and, when the company asks for it, a different person from the closer.
create function fin_set_period_status(p_period uuid, p_ledger text, p_status text, p_reason text)
returns bigint language plpgsql security definer as $$
declare
  me uuid := core_person_id();
  p fiscal_period; co text; cur text; closer uuid; second boolean; ev bigint;
begin
  if me is null then
    raise exception 'period status: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'period status: an agent cannot close or reopen a period; a person must' using errcode = 'insufficient_privilege';
  end if;
  if p_ledger not in ('gl', 'ap', 'ar', 'assets', 'payroll') or p_status not in ('open', 'closing', 'closed') then
    raise exception 'period status: unknown ledger % or status %', p_ledger, p_status using errcode = 'check_violation';
  end if;
  select * into p from fiscal_period where id = p_period for update;
  if not found then
    raise exception 'period status: no fiscal period %', p_period using errcode = 'no_data_found';
  end if;
  select code into co from company where id = p.company_id;
  if not fin_controls_company(p.company_id) then
    raise exception 'period status: needs the finance_controller role for company %', co using errcode = 'insufficient_privilege';
  end if;
  p_reason := nullif(btrim(p_reason), '');
  if length(p_reason) > 500 then
    raise exception 'period status: the reason is % characters; keep it to 500', length(p_reason) using errcode = 'check_violation';
  end if;
  if p_ledger = 'gl' then cur := p.status;
  else select coalesce((select status from fiscal_period_ledger_status where fiscal_period_id = p.id and ledger = p_ledger), 'open') into cur;
  end if;
  if cur = p_status then
    raise exception 'period status: %-% of company % (%) is already %', p.year, p.period, co, p_ledger, cur using errcode = 'check_violation';
  end if;
  if cur = 'closed' then                                   -- a reopen
    if p_reason is null then
      raise exception 'period status: reopening %-% of company % needs a reason', p.year, p.period, co using errcode = 'check_violation';
    end if;
    select coalesce((select reopen_needs_second_person from period_control_setting where company_id = p.company_id), false) into second;
    select changed_by into closer from fiscal_period_status_change
      where fiscal_period_id = p.id and ledger = p_ledger and to_status = 'closed' order by id desc limit 1;
    if second and closer = me then
      raise exception 'period status: % closed %-% of company %, so a second person must reopen it', me, p.year, p.period, co
        using errcode = 'insufficient_privilege';
    end if;
  end if;
  ev := core_append_event(case when cur = 'closed' then 'fiscal_period.reopened' else 'fiscal_period.status_changed' end,
                          'fiscal_period', p.id, current_date,
                          jsonb_build_object('company', co, 'year', p.year, 'period', p.period, 'ledger', p_ledger, 'status', p_status),
                          jsonb_build_object('status', cur), null, p_reason);
  perform set_config('fin.period_reason', coalesce(p_reason, ''), true);
  perform set_config('fin.period_event', ev::text, true);
  if p_ledger = 'gl' then
    update fiscal_period set status = p_status where id = p.id;
  else
    insert into fiscal_period_ledger_status (fiscal_period_id, ledger, status) values (p.id, p_ledger, p_status)
      on conflict (fiscal_period_id, ledger) do update set status = excluded.status;
  end if;
  perform set_config('fin.period_reason', '', true);
  perform set_config('fin.period_event', '', true);
  return ev;
end $$;
create function fin_close_period(p_period uuid, p_ledger text default 'gl', p_reason text default null)
returns bigint language sql as $$ select fin_set_period_status(p_period, p_ledger, 'closed', p_reason) $$;
create function fin_reopen_period(p_period uuid, p_ledger text default 'gl', p_reason text default null)
returns bigint language sql as $$ select fin_set_period_status(p_period, p_ledger, 'open', p_reason) $$;
comment on function fin_set_period_status(uuid, text, text, text) is 'Change a period''s status for the general ledger or a sub-ledger, as the signed-in finance controller; logged and evented. FIN-008.';
revoke execute on function fin_set_period_status(uuid, text, text, text), fin_close_period(uuid, text, text),
  fin_reopen_period(uuid, text, text), fin_period_status_log(), fin_controls_company(uuid) from public;
grant execute on function fin_set_period_status(uuid, text, text, text), fin_close_period(uuid, text, text),
  fin_reopen_period(uuid, text, text) to core_app;
do $$
declare path text := (select string_agg(quote_ident(n), ', ') from unnest(current_schemas(false)) n);
begin
  execute format('alter function fin_set_period_status(uuid, text, text, text) set search_path = %s, pg_temp', path);
  execute format('alter function fin_period_status_log() set search_path = %s, pg_temp', path);
  execute format('alter function fin_controls_company(uuid) set search_path = %s, pg_temp', path);
end $$;

create view v_fiscal_period_status_history as
  select c.id, co.code as company, p.year, p.period, c.ledger, c.from_status, c.to_status, c.reason,
         c.changed_by, c.changed_by_role, c.event_id, c.recorded_at
  from fiscal_period_status_change c join fiscal_period p on p.id = c.fiscal_period_id join company co on co.id = p.company_id;
comment on view v_fiscal_period_status_history is 'Every change of every period''s status, with actor and time (FIN-008).';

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
-- security definer: search_path is pinned below (pg_temp last) and the history table is qualified with the trigger
-- table's own schema, so a role that can create objects elsewhere cannot plant a same-named table or function.
create function fin_bank_account_change() returns trigger language plpgsql security definer as $$
begin
  if tg_op = 'UPDATE' and (new.iban, new.account_number, new.routing, new.currency)
                          is distinct from (old.iban, old.account_number, old.routing, old.currency) then
    new.approved_by := null; new.approved_at := null;
  end if;
  execute format('insert into %I.party_bank_account_history (id, party_id, iban, account_number, routing, currency, is_default,
                    valid_from, valid_to, created_by, created_at, approved_by, approved_at, operation, changed_by, changed_by_role)
                  values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16)', tg_table_schema)
    using old.id, old.party_id, old.iban, old.account_number, old.routing, old.currency, old.is_default, old.valid_from, old.valid_to,
          old.created_by, old.created_at, old.approved_by, old.approved_at, tg_op, core_person_id(), session_user::text;
  return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger party_bank_account_versions before update or delete on party_bank_account
  for each row execute function fin_bank_account_change();
-- Exempt from SEC-028's rule that an area's security definer function refuses to run without core_person_id():
-- it is a trigger function only (nobody can call it on its own, and execute is revoked), it runs inside an update or
-- delete the caller was already allowed to make, and it only writes history. The actor comes from the session
-- (core_person_id(), or the login for an owner load), never from a column the caller sets.
-- search_path is pinned to the schemas this file was loaded with (the finance and core schemas), pg_temp last.
revoke execute on function fin_bank_account_change() from public;
do $$ begin
  execute format('alter function fin_bank_account_change() set search_path = %s, pg_temp',
                 (select string_agg(quote_ident(n), ', ') from unnest(current_schemas(false)) n));
end $$;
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
