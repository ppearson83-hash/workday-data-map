-- HR-010 slice 1, migration 0074: the period payroll export. One company, one pay period (a calendar month until a
-- pay calendar exists), a locked record per version, control totals, and after a correction a version that holds
-- only what changed.
--
-- Before: payroll_export (0027) only said "this period went to payroll" so that corrections, bank changes and
-- self-service could see it. Nothing produced the file or kept what was sent.
--
-- After:
-- * payroll_export_plan(company, month) is the preview and the hand-off to the integration engine
--   (engine/examples/payroll_export_xero): the employees of the company employed on any day of the month, with the
--   values in force on its last day (a leaver's on their last day), the control totals (employees, starters,
--   leavers, total annual base pay), the changes effective after the cut-off as a next-period list, the exceptions,
--   and a content hash. It writes nothing but the read log. A hire may be made without a company (0026 takes
--   company_id as optional); such an employee is in no company's export, so every plan lists them as an exception.
-- * payroll_export_lock(company, month, content hash, file hash, bytes) records a version: a person holding
--   payroll_admin over everyone, never an agent (SEC-002: no agent pay action). The plan is worked out again inside
--   the lock and must have the content hash the caller planned with, so the record is of the file that was made.
--   Version 1 is the full file. A later lock when records changed is a delta version of the changed employees only;
--   when nothing changed the lock records nothing and answers with the version that stands, and the file made from
--   the plan must have the recorded hash (a rerun is byte-identical or refused).
-- * payroll_export_version and payroll_export_line are append-only for everyone, the owner included. A line holds
--   the employment and a keyed hash of its record, never the record: names, dates of birth and pay stay where they
--   are (and where erasure, retention and the read log already reach them). payroll_export rows with a version
--   cannot be changed or deleted; rows without one (written before this migration, or by a test) are as before, so
--   the readers of 0027, 0042 and 0043 are unchanged.
-- * The hash is HMAC-SHA256 under a random key per company and period (payroll_export_key), made the first time a
--   person plans the period. A plain sha256 of a name, a date of birth and a salary can be tested against a guess by
--   anyone who sees it, also after the person is erased; a keyed one cannot without the key. The content hash is
--   taken over the keyed hashes, so it carries the same protection. The key is read by the export functions only.
--   Residual, stated plainly: whoever holds both the key and the line (the owner, a full backup) can still test a
--   guess while the key exists. payroll_export_key_destroy ends that for a period at the end of its retention: the
--   locked record stays, and the period can no longer be planned or locked.
-- * payroll_export_record(company, month) shows the export and its versions to those who may run it.
-- * An agent session (SEC-002, SEC-010) gets counts and lists from the plan and the record, never a pay figure: not
--   the employee records, not total_base_pay (after a correction the file total is one person's salary), and not
--   the content or file hashes (the sha256 of a one-record file can be tested against a guessed salary).
--
-- The population and the pay come from rpt_headcount_on and rpt_movements_between (0044), the one place headcount
-- is read from, so the file's totals are the people analytics totals for the same day; a test checks them against
-- an independent query over those functions.
--
-- Limits of this slice: a payroll administrator must hold the role over everyone (scope all); a company-scoped
-- payroll administrator is refused rather than given part of a payroll. No bank details, no National Insurance
-- number and no home address are read. Payslips coming back are slice 2.

-- ---------------------------------------------------------------------------------------------------------------
create unique index payroll_export_company_period on payroll_export (company_id, period) where company_id is not null;

create table payroll_export_version (
  id bigint generated always as identity primary key,
  export_id bigint not null references payroll_export,
  version int not null check (version >= 1),
  kind text not null check (kind in ('full', 'delta')),
  known_at timestamptz not null default now(),
  locked_by uuid not null references person,
  employee_count int not null check (employee_count >= 0),
  starters int not null check (starters >= 0),
  leavers int not null check (leavers >= 0),
  total_base_pay numeric(18,2) not null,
  currency char(3),
  file_lines int not null check (file_lines >= 0),
  file_total numeric(18,2) not null,
  next_period jsonb not null default '[]',
  content_sha256 text not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
  file_sha256 text check (file_sha256 ~ '^[0-9a-f]{64}$'),
  file_bytes int check (file_bytes > 0),
  event_id bigint references event_log,
  unique (export_id, version),
  check ((kind = 'full') = (version = 1)),
  check ((file_sha256 is null) = (file_lines = 0) and (file_sha256 is null) = (file_bytes is null)));
comment on table payroll_export_version is 'HR-010: one locked version of a company''s payroll export for a period: who locked it, the control totals as known then, and the hashes of the file made from it (owner: payroll). Append-only; read only through payroll_export_record, by payroll administrators. Company totals, no employee named. Sensitivity class: internal.';
comment on column payroll_export_version.id is 'Row id.';
comment on column payroll_export_version.export_id is 'The export (payroll_export.id): one company and period.';
comment on column payroll_export_version.version is 'Version number within the export, from 1.';
comment on column payroll_export_version.kind is 'full: every employee of the period (version 1). delta: only the employees whose record changed since the version before.';
comment on column payroll_export_version.known_at is 'The state of knowledge the version was read at: the moment of the lock.';
comment on column payroll_export_version.locked_by is 'The payroll administrator who locked it (person.id). Never an agent.';
comment on column payroll_export_version.employee_count is 'Control total: employees of the company employed on any day of the period, as known at known_at.';
comment on column payroll_export_version.starters is 'Control total: of those, the employees whose first day is in the period.';
comment on column payroll_export_version.leavers is 'Control total: of those, the employees whose last day is in the period.';
comment on column payroll_export_version.total_base_pay is 'Control total: the sum of their annual base pay on the cut-off date (a leaver''s on the last day).';
comment on column payroll_export_version.currency is 'Currency of the pay totals (one file is one currency); null when nobody had base pay.';
comment on column payroll_export_version.file_lines is 'Employee records in this version''s file: all of them for a full version, the changed ones for a delta.';
comment on column payroll_export_version.file_total is 'Sum of annual base pay over the records in this version''s file.';
comment on column payroll_export_version.next_period is 'Changes known at the lock that take effect after the period: [{employee_number, change, effective_date}]. No amounts.';
comment on column payroll_export_version.content_sha256 is 'sha256 over the export, version and the ordered record hashes of this version''s file: what the plan and the lock agreed on.';
comment on column payroll_export_version.file_sha256 is 'sha256 of the file the engine made from this version, as the payroll administrator recorded it; null only when the version has no records to send.';
comment on column payroll_export_version.file_bytes is 'Size of that file in bytes.';
comment on column payroll_export_version.event_id is 'The payroll.exported event that recorded the lock.';

create table payroll_export_line (
  version_id bigint not null references payroll_export_version,
  employment_id uuid not null references employment,
  change text not null check (change in ('new', 'changed', 'removed')),
  record_hmac text check (record_hmac ~ '^[0-9a-f]{64}$'),
  primary key (version_id, employment_id),
  check ((change = 'removed') = (record_hmac is null)));
create index payroll_export_line_employment on payroll_export_line (employment_id);
comment on table payroll_export_line is 'HR-010: which employments a payroll export version sent, and a keyed hash of each record as sent, so a rerun can tell what changed (owner: payroll). The record itself is not kept. Append-only; nobody reads it but the export functions. Sensitivity class: employment.';
comment on column payroll_export_line.version_id is 'The version (payroll_export_version.id).';
comment on column payroll_export_line.employment_id is 'The employment the record was for.';
comment on column payroll_export_line.change is 'new: first sent in this version. changed: sent before with other values. removed: sent before, no longer in the period (nothing is sent; the report names it).';
comment on column payroll_export_line.record_hmac is 'HMAC-SHA256 of the record as handed to the engine, under the period''s key (payroll_export_key); null for removed. Says nothing about the record without the key.';

create table payroll_export_key (
  company_id uuid not null references org_unit,
  period daterange not null,
  key bytea not null check (length(key) = 32),
  created_at timestamptz not null default now(),
  primary key (company_id, period));
comment on table payroll_export_key is 'HR-010: the random key the record hashes of one company''s payroll export for one period are made with (owner: payroll). Read by the export functions only, never returned. Destroyed at the end of the period''s retention by payroll_export_key_destroy, after which the line hashes can no longer be tested against a guess. Names no employee. Sensitivity class: internal.';
comment on column payroll_export_key.company_id is 'The company (org_unit.id).';
comment on column payroll_export_key.period is 'The pay period, as payroll_export.period.';
comment on column payroll_export_key.key is '32 random bytes: the HMAC-SHA256 key of this period''s record hashes. A secret.';
comment on column payroll_export_key.created_at is 'When the key was made: the first time a person planned the period.';
-- The version row holds company totals and names no employee (as merit_cycle's budget, 0063), so it has no register
-- row, and neither does the key; the line names an employment.
insert into sensitivity_register (table_name, class, person_column) values ('payroll_export_line', 'employment', 'employment_id');

alter table payroll_export_version enable row level security;
alter table payroll_export_version force row level security;
alter table payroll_export_line enable row level security;
alter table payroll_export_line force row level security;
alter table payroll_export_key enable row level security;
alter table payroll_export_key force row level security;
-- No grant and no policy: the tables are read and written only by the functions below, which run as the owner.
revoke all on payroll_export_version, payroll_export_line, payroll_export_key from public;

-- Locked means locked, for the owner too. Security invoker: nothing here needs the owner's rights.
create function payroll_export_locked() returns trigger language plpgsql security invoker as $$
begin
  if tg_table_name = 'payroll_export' then
    if tg_op = 'UPDATE' and not exists (select 1 from payroll_export_version v where v.export_id = old.id) then
      return new;
    end if;
    if tg_op = 'DELETE' and not exists (select 1 from payroll_export_version v where v.export_id = old.id) then
      return old;
    end if;
    raise exception 'payroll_export: export % has a locked version; it is kept as written', old.id
      using errcode = 'insufficient_privilege';
  end if;
  raise exception '%: a locked payroll export version is kept as written', tg_table_name using errcode = 'insufficient_privilege';
end $$;
comment on function payroll_export_locked() is 'HR-010: refuses any update, delete or truncate of a payroll export version or line, and of a payroll_export row that has a version.';
create trigger payroll_export_locked before update or delete on payroll_export
  for each row execute function payroll_export_locked();
create trigger payroll_export_version_locked before update or delete on payroll_export_version
  for each row execute function payroll_export_locked();
create trigger payroll_export_version_no_truncate before truncate on payroll_export_version
  for each statement execute function payroll_export_locked();
create trigger payroll_export_line_locked before update or delete on payroll_export_line
  for each row execute function payroll_export_locked();
create trigger payroll_export_line_no_truncate before truncate on payroll_export_line
  for each statement execute function payroll_export_locked();

-- A key is written once. It goes only by payroll_export_key_destroy (below), never by an update or a truncate.
create function payroll_export_key_kept() returns trigger language plpgsql security invoker as $$
begin
  if tg_op = 'DELETE' and coalesce(current_setting('payroll_export.destroying_key', true), '') = old.company_id::text || ':' || lower(old.period) then
    return old;
  end if;
  raise exception 'payroll_export_key: a key is kept as written; it is destroyed only by payroll_export_key_destroy'
    using errcode = 'insufficient_privilege';
end $$;
comment on function payroll_export_key_kept() is 'HR-010: refuses any update or truncate of a payroll export key, and any delete but the one payroll_export_key_destroy makes.';
create trigger payroll_export_key_kept before update or delete on payroll_export_key
  for each row execute function payroll_export_key_kept();
create trigger payroll_export_key_no_truncate before truncate on payroll_export_key
  for each statement execute function payroll_export_key_kept();

-- HMAC-SHA256 (RFC 2104) from the built-in sha256, so nothing depends on where pgcrypto is installed.
create function payroll_export_hmac(p_key bytea, p_text text) returns text language plpgsql immutable as $$
declare k bytea := p_key; ipad bytea := ''; opad bytea := ''; i int;
begin
  if p_key is null or p_text is null then return null; end if;
  if length(k) > 64 then k := sha256(k); end if;
  k := k || decode(repeat('00', 64 - length(k)), 'hex');
  for i in 0 .. 63 loop
    ipad := ipad || set_byte('\x00'::bytea, 0, get_byte(k, i) # 54);
    opad := opad || set_byte('\x00'::bytea, 0, get_byte(k, i) # 92);
  end loop;
  return encode(sha256(opad || sha256(ipad || convert_to(p_text, 'UTF8'))), 'hex');
end $$;
comment on function payroll_export_hmac(bytea, text) is 'HR-010: HMAC-SHA256 of a text under a key, as lower-case hex; null when either is null.';

-- The period's key, made on first use. Refused once the period has a locked version and no key: the key was
-- destroyed at the end of retention, and a new one would make every record look changed.
create function payroll_export_key_for(p_company uuid, p_from date, p_to date) returns bytea
language plpgsql volatile security definer as $$
declare k bytea;
begin
  select key into k from payroll_export_key where company_id = p_company and period = daterange(p_from, p_to + 1);
  if k is not null then return k; end if;
  if exists (select 1 from payroll_export e join payroll_export_version v on v.export_id = e.id
             where e.company_id = p_company and e.period = daterange(p_from, p_to + 1)) then
    raise exception 'payroll_export: the key of this period was destroyed at the end of its retention; the locked record stands and the period cannot be exported again'
      using errcode = 'invalid_parameter_value';
  end if;
  insert into payroll_export_key (company_id, period, key)
  values (p_company, daterange(p_from, p_to + 1),
          decode(replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', ''), 'hex'))
  on conflict do nothing;
  select key into k from payroll_export_key where company_id = p_company and period = daterange(p_from, p_to + 1);
  return k;
end $$;
comment on function payroll_export_key_for(uuid, date, date) is 'HR-010: the HMAC key of a company''s payroll export for a period, made (32 bytes from two random uuids) the first time it is asked for. Internal to payroll_export_plan and payroll_export_lock.';

-- End of retention for one period: the key goes, the locked record stays. Owner only (a retention job or a person
-- with the database owner's rights); no grant to core_app.
create function payroll_export_key_destroy(p_company uuid, p_month date) returns boolean
language plpgsql volatile security invoker as $$
declare d record; n int;
begin
  d := payroll_export_period(p_month);
  perform set_config('payroll_export.destroying_key', p_company::text || ':' || d.p_from, true);
  delete from payroll_export_key where company_id = p_company and period = daterange(d.p_from, d.p_to + 1);
  get diagnostics n = row_count;
  perform set_config('payroll_export.destroying_key', '', true);
  return n > 0;
end $$;
comment on function payroll_export_key_destroy(uuid, date) is 'HR-010: destroys the HMAC key of a company''s payroll export for the month holding p_month, at the end of its retention. The locked versions and lines stay; their record hashes can no longer be tested against a guess, and the period can no longer be planned or locked. Owner only. True when a key was destroyed.';

-- ---------------------------------------------------------------------------------------------------------------
-- Who may run a payroll export: a payroll administrator who reads employment, statutory and pay data of everyone.
-- A narrower holder would be handed part of a payroll with totals that look whole, so they are refused.
create function payroll_export_may() returns boolean language sql stable security definer as $$
  select core_person_id() is not null and core_has_role('payroll_admin')
     and core_reads_all('employment') and core_reads_all('statutory') and core_reads_all('compensation')
$$;
comment on function payroll_export_may() is 'HR-010: true for a signed-in payroll administrator who reads employment, statutory and compensation data of everyone (role scope all).';

-- The period's records, as known now: one row per employee of the company employed on any day of [p_from, p_to].
-- Internal (owner's rights, no caller check): only the plan and the lock call it.
create function payroll_export_rows(p_company uuid, p_from date, p_to date, p_key bytea)
returns table (employment_id uuid, person_id uuid, worker_number text, rec jsonb, rec_hmac text)
language sql stable security definer as $$
  with pop as (
    -- In headcount on the cut-off date.
    select h.employment_id, h.person_id, h.worker_number, h.hire_date, h.termination_date, h.annual_base_pay,
           h.pay_currency, p_to as on_day, 0 as pick
    from rpt_headcount_on(p_to, now()) h
    where h.company_id = p_company and h.worker_type = 'employee'
    union all
    -- Left earlier in the period: their values on the last day employed.
    select h.employment_id, h.person_id, h.worker_number, h.hire_date, h.termination_date, h.annual_base_pay,
           h.pay_currency, m.effective_date, 1
    from rpt_movements_between(p_from, p_to, now()) m
    cross join lateral rpt_headcount_on(m.effective_date, now()) h
    where m.movement = 'termination' and m.company_id = p_company and m.effective_date < p_to
      and h.employment_id = m.employment_id and h.worker_type = 'employee'),
  one as (select distinct on (employment_id) * from pop order by employment_id, pick),
  built as (
    select o.employment_id, o.person_id, o.worker_number,
           jsonb_build_object(
             'employee_number', o.worker_number,
             'first_name', coalesce(p.legal_name ->> 'given', ''),
             'last_name', coalesce(p.legal_name ->> 'family', ''),
             'date_of_birth', coalesce(to_char(ps.date_of_birth, 'YYYY-MM-DD'), ''),
             'legal_sex', coalesce(initcap(nullif(ps.legal_sex, 'not_known')), ''),
             'email', coalesce(p.work_email, ''),
             'start_date', coalesce(to_char(o.hire_date, 'YYYY-MM-DD'), ''),
             'end_date', case when o.termination_date between p_from and p_to then to_char(o.termination_date, 'YYYY-MM-DD') else '' end,
             'annual_salary', coalesce(to_char(o.annual_base_pay, 'FM9999999999990.00'), ''),
             'currency', coalesce(o.pay_currency::text, ''),
             'salary_effective_from', coalesce(to_char(lower(c.valid_during), 'YYYY-MM-DD'), ''),
             'payment_type', case when c.id is null then '' when c.frequency = 'hourly' then 'Hourly' else 'Salary' end) as rec
    from one o
    join person p on p.id = o.person_id
    left join person_statutory ps on ps.person_id = o.person_id
    left join compensation c on c.employment_id = o.employment_id and c.component = 'base'
                            and c.valid_during @> o.on_day and c.recorded_during @> now())
  select b.employment_id, b.person_id, b.worker_number, b.rec, payroll_export_hmac(p_key, b.rec::text)
  from built b
$$;
comment on function payroll_export_rows(uuid, date, date, bytea) is 'HR-010: the payroll records of a company for a period as known now, one per employee employed on any day of it, with the HMAC-SHA256 of each under p_key (null without a key). Reads names, statutory data and compensation with the owner''s rights; internal to payroll_export_build.';

-- Changes known now that take effect after the cut-off, for the company. No amounts.
create function payroll_export_next_period(p_company uuid, p_to date) returns jsonb
language sql stable security definer as $$
  select coalesce(jsonb_agg(jsonb_build_object('employee_number', e.worker_number, 'change', x.change,
                                               'effective_date', to_char(x.d, 'YYYY-MM-DD'))
                            order by x.d, e.worker_number collate "C", x.change), '[]')
  from (
    select m.employment_id, case m.movement when 'hire' then 'starter' when 'termination' then 'leaver' else 'job_change' end as change,
           m.effective_date as d
    from rpt_movements_between(p_to + 1, 'infinity', now()) m
    where m.company_id = p_company
    union
    -- A new base pay row that follows another one: a pay change, not a starter's first pay.
    select c.employment_id, 'pay_change', lower(c.valid_during)
    from compensation c
    join org_assignment co on co.employment_id = c.employment_id and co.org_type = 'company' and co.org_unit_id = p_company
                          and co.valid_during @> lower(c.valid_during) and co.recorded_during @> now()
    where c.component = 'base' and c.recorded_during @> now() and lower(c.valid_during) > p_to
      and exists (select 1 from compensation o where o.employment_id = c.employment_id and o.component = 'base'
                  and o.recorded_during @> now() and upper(o.valid_during) = lower(c.valid_during))) x
  join employment e on e.id = x.employment_id and e.worker_type = 'employee'
$$;
comment on function payroll_export_next_period(uuid, date) is 'HR-010: starters, leavers, job changes and pay changes of a company known now and effective after p_to, as [{employee_number, change, effective_date}]. Internal to payroll_export_build.';

-- The plan: what a lock now would record and the engine would send. Internal (owner's rights, no caller check).
-- Keys starting with _ are for payroll_export_plan and payroll_export_lock and never leave them.
create function payroll_export_build(p_company uuid, p_from date, p_to date) returns jsonb
language plpgsql stable security definer as $$
declare
  co org_unit; ex payroll_export; last payroll_export_version; kind text; ver int;
  exceptions jsonb; removed jsonb; file jsonb; reasons text[] := '{}';
  n int; n_start int; n_leave int; total numeric; ccy text; n_ccy int; n_changed int; no_dob int; no_pay int;
  f_lines int; f_total numeric; content text; k bytea;
begin
  select * into co from org_unit where id = p_company and org_type = 'company';
  -- No key yet (an agent's preview of a period no person has planned): the plan has counts and no hashes.
  select key into k from payroll_export_key where company_id = p_company and period = daterange(p_from, p_to + 1);
  select * into ex from payroll_export where company_id = p_company and period = daterange(p_from, p_to + 1) order by id limit 1;
  select * into last from payroll_export_version where export_id = ex.id order by version desc limit 1;

  -- The period as known now, against what the versions so far sent for each employment.
  with st as (
    select distinct on (l.employment_id) l.employment_id, l.change, l.record_hmac
    from payroll_export_line l join payroll_export_version v on v.id = l.version_id
    where v.export_id = ex.id order by l.employment_id, v.version desc),
  r as (
    select x.*, case when st.employment_id is null or st.change = 'removed' then 'new'
                     when st.record_hmac <> x.rec_hmac then 'changed' end as change
    from payroll_export_rows(p_company, p_from, p_to, k) x left join st on st.employment_id = x.employment_id),
  problems as (
    select r.worker_number, v.problem
    from r cross join lateral (values
      (case when r.rec ->> 'date_of_birth' = '' then 'no date of birth is recorded' end),
      (case when r.rec ->> 'annual_salary' = '' then 'no base pay on the cut-off date' end),
      (case when r.rec ->> 'legal_sex' not in ('Male', 'Female')
            then 'legal sex is not recorded as male or female, the only values the provider carries: sent blank, for a person to settle with the provider (decision DEC-001)' end)
    ) v (problem) where v.problem is not null
    union all
    -- An employee with no company on the cut-off date is on no company's export: say so on every one.
    select h.worker_number, 'has no company on the cut-off date, so is in no payroll export'
    from rpt_headcount_on(p_to, now()) h where h.company_id is null and h.worker_type = 'employee')
  select count(*), count(*) filter (where r.rec ->> 'start_date' between p_from::text and p_to::text),
         count(*) filter (where r.rec ->> 'end_date' <> ''),
         coalesce(sum(nullif(r.rec ->> 'annual_salary', '')::numeric), 0),
         min(nullif(r.rec ->> 'currency', '')), count(distinct nullif(r.rec ->> 'currency', '')),
         count(*) filter (where r.change is not null),
         count(*) filter (where r.rec ->> 'date_of_birth' = ''), count(*) filter (where r.rec ->> 'annual_salary' = ''),
         (select coalesce(jsonb_agg(jsonb_build_object('employee_number', q.worker_number, 'problem', q.problem)
                                    order by q.worker_number collate "C", q.problem), '[]') from problems q),
         (select coalesce(jsonb_agg(jsonb_build_object('employee_number', e.worker_number, '_employment_id', e.id)
                                    order by e.worker_number collate "C"), '[]')
          from st join employment e on e.id = st.employment_id
          where st.change <> 'removed' and not exists (select 1 from r r2 where r2.employment_id = st.employment_id))
    into n, n_start, n_leave, total, ccy, n_ccy, n_changed, no_dob, no_pay, exceptions, removed
  from r;

  if last.id is null then
    kind := 'full'; ver := 1;
  elsif n_changed = 0 and jsonb_array_length(removed) = 0 then
    kind := 'rerun'; ver := last.version;
  else
    kind := 'delta'; ver := last.version + 1;
  end if;

  -- This version's file: everyone (full), the changed (delta), or what the standing version sent (rerun).
  with st as (
    select distinct on (l.employment_id) l.employment_id, l.change, l.record_hmac
    from payroll_export_line l join payroll_export_version v on v.id = l.version_id
    where v.export_id = ex.id order by l.employment_id, v.version desc),
  f as (
    select x.*, case when kind = 'rerun' then ll.change
                     when st.employment_id is null or st.change = 'removed' then 'new' else 'changed' end as change
    from payroll_export_rows(p_company, p_from, p_to, k) x
    left join st on st.employment_id = x.employment_id
    left join payroll_export_line ll on ll.version_id = last.id and ll.employment_id = x.employment_id and ll.change <> 'removed'
    where case kind when 'full' then true when 'rerun' then ll.employment_id is not null
                    else st.employment_id is null or st.change = 'removed' or st.record_hmac <> x.rec_hmac end)
  select count(*), coalesce(sum(nullif(f.rec ->> 'annual_salary', '')::numeric), 0),
         coalesce(string_agg(f.worker_number || ':' || f.rec_hmac, ',' order by f.worker_number collate "C"), ''),
         coalesce(jsonb_agg(jsonb_build_object('employment_id', f.employment_id, 'person_id', f.person_id, 'change', f.change,
                                               'sha256', f.rec_hmac, 'rec', (f.rec - 'currency') || jsonb_build_object('change', f.change))
                            order by f.worker_number collate "C"), '[]')
    into f_lines, f_total, content, file
  from f;
  content := case when k is null then null else encode(sha256(convert_to(concat_ws('|', p_company, p_from, p_to, ver, content,
               (select coalesce(string_agg(x ->> 'employee_number', ',' order by x ->> 'employee_number' collate "C"), '')
                from jsonb_array_elements(case when kind = 'rerun' then '[]'::jsonb else removed end) x)), 'UTF8')), 'hex') end;
  if k is null and last.id is not null then
    reasons := reasons || 'the key of this period was destroyed at the end of its retention; the locked record stands'::text;
  end if;
  if kind = 'rerun' and content <> last.content_sha256 then   -- (not reached without a key: every record then reads as changed)
    -- Cannot happen while lines are append-only; if it does, the standing record wins and nothing is sent.
    reasons := reasons || 'the standing version cannot be reproduced from the record as it is now'::text;
  end if;

  if n = 0 then reasons := reasons || 'nobody was employed by this company in the period'::text; end if;
  if no_dob > 0 then reasons := reasons || format('%s employee(s) have no date of birth, which the provider requires', no_dob); end if;
  if no_pay > 0 then reasons := reasons || format('%s employee(s) have no base pay on the cut-off date', no_pay); end if;
  if n_ccy > 1 then reasons := reasons || 'base pay is in more than one currency; one file is one currency'::text; end if;

  return jsonb_build_object(
    'export', jsonb_build_object('company_id', p_company, 'company_code', co.code, 'period_start', to_char(p_from, 'YYYY-MM-DD'),
                                 'period_end', to_char(p_to, 'YYYY-MM-DD'), 'version', ver, 'kind', kind,
                                 'content_sha256', content,
                                 'recorded_file_sha256', case when kind = 'rerun' then last.file_sha256 end),
    'control', jsonb_build_object('employee_count', n, 'starters', n_start, 'leavers', n_leave,
                                  'total_base_pay', to_char(total, 'FM9999999999999990.00'), 'currency', ccy),
    'file', jsonb_build_object('lines', f_lines, 'total_base_pay', to_char(f_total, 'FM9999999999999990.00')),
    'employees', (select coalesce(jsonb_agg(x -> 'rec' order by o), '[]') from jsonb_array_elements(file) with ordinality t (x, o)),
    'removed', (select coalesce(jsonb_agg(x - '_employment_id' order by o), '[]')
                from jsonb_array_elements(case when kind = 'rerun' then '[]'::jsonb else removed end) with ordinality t (x, o)),
    'next_period', payroll_export_next_period(p_company, p_to),
    'exceptions', exceptions,
    'blocked', cardinality(reasons) > 0, 'reasons', to_jsonb(reasons),
    '_export_id', ex.id, '_last_version', last.version,
    '_file', (select coalesce(jsonb_agg(x - 'rec' order by o), '[]') from jsonb_array_elements(file) with ordinality t (x, o)),
    '_removed', case when kind = 'rerun' then '[]'::jsonb else removed end);
end $$;
comment on function payroll_export_build(uuid, date, date) is 'HR-010: the payroll export plan for a company and period as known now: version and kind (full, delta, rerun), control totals, this version''s records, removed employees, the next-period list, exceptions and a content hash over the keyed record hashes (null while the period has no key). Internal to payroll_export_plan and payroll_export_lock.';

-- The first and last day of the calendar month holding p_month.
create function payroll_export_period(p_month date, out p_from date, out p_to date) language sql immutable as $$
  select date_trunc('month', p_month)::date, (date_trunc('month', p_month) + interval '1 month' - interval '1 day')::date
$$;
comment on function payroll_export_period(date) is 'HR-010: the pay period holding a date: its calendar month, first and last day (until a pay calendar exists).';

-- The preview and the engine's hand-off. Writes nothing but the read log (SEC-008): every employee whose record is
-- returned is logged as a compensation read by the caller; and, the first time a person plans a period, its key.
-- An agent gets the counts and lists, never the records and never a pay figure: after a correction the file holds
-- one employee, so the file total is that person's salary, and no read of it would be logged. An agent's preview
-- writes nothing at all.
create function payroll_export_plan(p_company uuid, p_month date) returns jsonb
language plpgsql volatile security definer as $$
declare d record; plan jsonb;
begin
  if p_company is null or p_month is null or not payroll_export_may()
     or not exists (select 1 from org_unit where id = p_company and org_type = 'company') then
    raise exception 'payroll_export: no company % whose payroll you may export', p_company using errcode = 'insufficient_privilege';
  end if;
  d := payroll_export_period(p_month);
  if core_via_agent() is null then
    perform payroll_export_key_for(p_company, d.p_from, d.p_to);
  end if;
  plan := payroll_export_build(p_company, d.p_from, d.p_to);
  if core_via_agent() is not null then
    plan := (plan - 'employees') #- '{control,total_base_pay}' #- '{file,total_base_pay}' #- '{export,content_sha256}'
              #- '{export,recorded_file_sha256}'
            || jsonb_build_object('employees_withheld', 'An agent previews the counts and lists; the records go to the person.',
                                  'pay_withheld', 'An agent gets no pay figure: the pay totals and the content and file hashes go to the person.');
  else
    perform core_log.core_note_read((x ->> 'person_id')::uuid, 'compensation') from jsonb_array_elements(plan -> '_file') x;
  end if;
  return plan - '_export_id' - '_last_version' - '_file' - '_removed';
end $$;
comment on function payroll_export_plan(uuid, date) is 'HR-010: preview of a company''s payroll export for the month holding p_month, and the hand-off the integration engine makes the file from: control totals, this version''s employee records (full, or only the changed after a correction), the next-period list and exceptions. For a payroll administrator over everyone; an agent gets counts and lists only: no records, no pay totals, no hashes. Logs the compensation reads and, the first time a person plans a period, makes its key; writes nothing else.';

-- The export and its versions, for those who may run it. Null when the period was never locked.
create function payroll_export_record(p_company uuid, p_month date) returns jsonb
language plpgsql stable security definer as $$
declare d record; ex payroll_export; person boolean := core_via_agent() is null;
begin
  if p_company is null or p_month is null or not payroll_export_may() then
    raise exception 'payroll_export: no company % whose payroll you may export', p_company using errcode = 'insufficient_privilege';
  end if;
  d := payroll_export_period(p_month);
  select * into ex from payroll_export where company_id = p_company and period = daterange(d.p_from, d.p_to + 1) order by id limit 1;
  if ex.id is null or not exists (select 1 from payroll_export_version where export_id = ex.id) then
    return null;
  end if;
  return jsonb_build_object(
    'export_id', ex.id, 'company_id', ex.company_id, 'reference', ex.reference,
    'period_start', to_char(d.p_from, 'YYYY-MM-DD'), 'period_end', to_char(d.p_to, 'YYYY-MM-DD'), 'first_locked_at', ex.exported_at,
    'versions', (select jsonb_agg(jsonb_build_object(
        'version', v.version, 'kind', v.kind, 'locked_at', v.known_at, 'locked_by', v.locked_by,
        'control', jsonb_build_object('employee_count', v.employee_count, 'starters', v.starters, 'leavers', v.leavers, 'currency', v.currency)
                   || case when person then jsonb_build_object('total_base_pay', to_char(v.total_base_pay, 'FM9999999999999990.00')) else '{}' end,
        'file', jsonb_build_object('lines', v.file_lines, 'bytes', v.file_bytes)
                || case when person then jsonb_build_object('total_base_pay', to_char(v.file_total, 'FM9999999999999990.00'),
                                                            'sha256', v.file_sha256) else '{}' end,
        'next_period', v.next_period, 'event_id', v.event_id)
        || case when person then jsonb_build_object('content_sha256', v.content_sha256)
                else jsonb_build_object('pay_withheld', 'An agent gets no pay figure: the pay totals and the content and file hashes go to the person.') end
        || jsonb_build_object(
        'lines', (select jsonb_build_object('new', count(*) filter (where l.change = 'new'),
                                            'changed', count(*) filter (where l.change = 'changed'),
                                            'removed', count(*) filter (where l.change = 'removed'))
                  from payroll_export_line l where l.version_id = v.id)) order by v.version)
      from payroll_export_version v where v.export_id = ex.id));
end $$;
comment on function payroll_export_record(uuid, date) is 'HR-010: the locked payroll export of a company for the month holding p_month: each version with who locked it and when, its control totals, file hashes, line counts and next-period list. For a payroll administrator over everyone; an agent session gets the counts and lists without the pay totals and the content and file hashes. Null when the period was never locked.';

-- Lock a version. The plan is worked out again here, under a lock on the company and period, and must be the one
-- the caller planned with (p_content_sha256), so the record describes the file that was made from that plan.
create function payroll_export_lock(p_company uuid, p_month date, p_content_sha256 text, p_file_sha256 text default null,
                                    p_file_bytes int default null) returns jsonb
language plpgsql volatile security definer as $$
declare d record; plan jsonb; ex_id bigint; ver_id bigint; ev bigint; me uuid := core_person_id(); kind text; ver int;
begin
  if p_company is null or p_month is null or not payroll_export_may()
     or not exists (select 1 from org_unit where id = p_company and org_type = 'company') then
    raise exception 'payroll_export: no company % whose payroll you may export', p_company using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'payroll_export: a payroll export is locked by the person, not by an agent (human_only, SEC-002)'
      using errcode = 'insufficient_privilege';
  end if;
  d := payroll_export_period(p_month);
  perform pg_advisory_xact_lock(hashtext('payroll_export:' || p_company || ':' || d.p_from));
  perform payroll_export_key_for(p_company, d.p_from, d.p_to);
  plan := payroll_export_build(p_company, d.p_from, d.p_to);
  if (plan ->> 'blocked')::boolean then
    raise exception 'payroll_export: this period cannot be exported yet: %',
      (select string_agg(r, '; ') from jsonb_array_elements_text(plan -> 'reasons') r) using errcode = 'invalid_parameter_value';
  end if;
  if p_content_sha256 is distinct from plan -> 'export' ->> 'content_sha256' then
    raise exception 'payroll_export: the record changed since this plan was made (or it is not a plan of this period); plan again and make the file from the new plan'
      using errcode = 'invalid_parameter_value';
  end if;
  kind := plan -> 'export' ->> 'kind';
  ver := (plan -> 'export' ->> 'version')::int;
  if kind = 'rerun' then
    -- Nothing changed: nothing is recorded. The file made from the plan must be the recorded one, byte for byte.
    if p_file_sha256 is distinct from plan -> 'export' ->> 'recorded_file_sha256' then
      raise exception 'payroll_export: nothing changed since version %, so the file must be the recorded one; this file''s sha256 differs. The recorded file stands', ver
        using errcode = 'invalid_parameter_value';
    end if;
    return payroll_export_record(p_company, p_month) || jsonb_build_object('locked_version', ver, 'unchanged', true);
  end if;
  if (jsonb_array_length(plan -> '_file') = 0) <> (p_file_sha256 is null) or (p_file_sha256 is null) <> (p_file_bytes is null)
     or p_file_sha256 !~ '^[0-9a-f]{64}$' or p_file_bytes <= 0 then
    raise exception 'payroll_export: give the sha256 (64 hex characters) and size of the file made from the plan; a version with no records to send has no file'
      using errcode = 'invalid_parameter_value';
  end if;
  ex_id := (plan ->> '_export_id')::bigint;
  if ex_id is null then
    insert into payroll_export (company_id, period, reference)
    values (p_company, daterange(d.p_from, d.p_to + 1), (plan -> 'export' ->> 'company_code') || ' ' || to_char(d.p_from, 'YYYY-MM'))
    returning id into ex_id;
  end if;
  ev := core_append_event_owner('payroll.exported', 'org_unit', p_company, d.p_to,
          jsonb_build_object('export_id', ex_id, 'version', ver, 'kind', kind, 'period_start', plan -> 'export' -> 'period_start',
                             'period_end', plan -> 'export' -> 'period_end', 'employee_count', plan -> 'control' -> 'employee_count',
                             'starters', plan -> 'control' -> 'starters', 'leavers', plan -> 'control' -> 'leavers',
                             'file_lines', plan -> 'file' -> 'lines', 'removed', jsonb_array_length(plan -> '_removed'),
                             'content_sha256', p_content_sha256, 'file_sha256', p_file_sha256));
  insert into payroll_export_version (export_id, version, kind, locked_by, employee_count, starters, leavers, total_base_pay,
                                      currency, file_lines, file_total, next_period, content_sha256, file_sha256, file_bytes, event_id)
  values (ex_id, ver, kind, me, (plan -> 'control' ->> 'employee_count')::int, (plan -> 'control' ->> 'starters')::int,
          (plan -> 'control' ->> 'leavers')::int, (plan -> 'control' ->> 'total_base_pay')::numeric, plan -> 'control' ->> 'currency',
          (plan -> 'file' ->> 'lines')::int, (plan -> 'file' ->> 'total_base_pay')::numeric, plan -> 'next_period',
          p_content_sha256, p_file_sha256, p_file_bytes, ev)
  returning id into ver_id;
  insert into payroll_export_line (version_id, employment_id, change, record_hmac)
  select ver_id, (x ->> 'employment_id')::uuid, x ->> 'change', x ->> 'sha256' from jsonb_array_elements(plan -> '_file') x
  union all
  select ver_id, (x ->> '_employment_id')::uuid, 'removed', null from jsonb_array_elements(plan -> '_removed') x;
  return payroll_export_record(p_company, p_month) || jsonb_build_object('locked_version', ver, 'unchanged', false);
end $$;
comment on function payroll_export_lock(uuid, date, text, text, integer) is 'HR-010: lock a version of a company''s payroll export for the month holding p_month, with the content hash of the plan the file was made from and the file''s own sha256 and size. A person holding payroll_admin over everyone, never an agent. Version 1 is the full file; later, a delta of what changed; when nothing changed, nothing is recorded and the file must be the recorded one. Writes one payroll.exported event.';

do $$ declare f text; begin
  foreach f in array array['payroll_export_locked()', 'payroll_export_may()', 'payroll_export_rows(uuid, date, date, bytea)',
                           'payroll_export_key_kept()', 'payroll_export_hmac(bytea, text)',
                           'payroll_export_key_for(uuid, date, date)', 'payroll_export_key_destroy(uuid, date)',
                           'payroll_export_next_period(uuid, date)', 'payroll_export_build(uuid, date, date)',
                           'payroll_export_period(date)', 'payroll_export_plan(uuid, date)',
                           'payroll_export_record(uuid, date)', 'payroll_export_lock(uuid, date, text, text, integer)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function payroll_export_plan(uuid, date), payroll_export_record(uuid, date),
  payroll_export_lock(uuid, date, text, text, integer) to core_app;
