-- SEC-030 (first slice): the access rules reach bank accounts and the segment scope, and explain_access answers only
-- for people the caller may see.
--
-- 1. person_bank_account moves here from blueprint/hr/schema.sql (as HR-002 did for compensation). Reads follow the
--    bank grants of SEC-005: the worker, the HR administrator and payroll; never a manager, an HR partner or a
--    project manager. Writes go only through person_set_bank_account, like every personal detail since HR-024
--    (0022): it checks the bank write grant (the worker and the HR administrator; payroll reads only, separation of
--    duties 0021), refuses an agent session (SEC-002: bank_details is human only), writes a person_detail event with
--    no values in it, and keeps every version in person_bank_account_history (class bank, append-only). One account
--    per person per day (exclusion constraint). person_cancel_bank_change takes back a planned or same-day account (a
--    wrong or fraudulent one). person_detail_restore does not restore bank details (the table has no generic
--    history, so it finds no version; a test holds this): a person sets the account again.
-- 2. Scope 'segment' in role_assignment opens data for reading. A people segment names worker attributes and the
--    values it covers, for example {"management_level": ["Executive"]} or {"pay_grade": ["E1"], "location": ["LOC-UK"]}.
--    A person is in it when one of their current employments matches every key (any listed value per key); like the
--    org scopes, a match opens the class for the person, so pay on all of their employments. Keys: worker_type,
--    management_level, job_level, pay_grade, job_profile (code), location (org code).
--    Only the row policies that read (FOR SELECT) honour segments, through core_can_read and
--    core_can_employment_read; this migration switches every existing read policy that used core_can or
--    core_can_employment to them, and new read policies should use them too. core_can, core_access_chain,
--    core_my_roles and core_has_role are unchanged, so a segment role never writes, decides a task, cancels leave,
--    corrects or rescinds an event, or starts or approves a process.
--    Finance's approval routing segment {"dimension_value_id": ...} (FIN-021) stays valid and matches no person.
-- 3. explain_access(person, field) refuses a person the caller cannot see (no person behind the token, an id that is
--    not a person, or a person outside the caller's directory) with reason 'person not visible', the same answer for
--    each, and reports segment grants.

-- ---------------------------------------------------------------------------------------------------------------
-- 1. Bank accounts. A database that ran an older blueprint/hr/schema.sql already has the table: it is brought up to
-- this shape rather than created. Rows the new rules cannot hold stop the upgrade with a list of them; accounts that
-- overlap (the old table never ended one) are ended where the next one starts.
create table if not exists person_bank_account (
  id uuid primary key default gen_random_uuid(),
  person_id uuid references person,
  iban text, sort_code text, account_no text,
  valid_during daterange not null);
do $$ declare bad text; begin
  select string_agg(id::text, ', ') into bad from person_bank_account
   where person_id is null or (iban is null and account_no is null) or valid_during is null
      or isempty(valid_during) or lower_inf(valid_during)
      -- Two accounts from the same day: which one pay goes to cannot be told, so a person decides.
      or exists (select 1 from person_bank_account o where o.person_id = person_bank_account.person_id and o.id <> person_bank_account.id
                 and lower(o.valid_during) = lower(person_bank_account.valid_during));
  if bad is not null then
    raise exception 'person_bank_account: rows % have no person, no account number, no start date or an empty range, or start on the same day as another account of the same person; fix or remove them before this migration (SEC-030)', bad
      using errcode = 'check_violation';
  end if;
end $$;
update person_bank_account b set valid_during = daterange(lower(b.valid_during), n.next_from)
from (select id, lead(lower(valid_during)) over (partition by person_id order by lower(valid_during), id) as next_from
      from person_bank_account) n
where n.id = b.id and n.next_from is not null and (upper_inf(b.valid_during) or upper(b.valid_during) > n.next_from);
alter table person_bank_account alter column person_id set not null;
alter table person_bank_account add column if not exists event_id bigint references event_log;
alter table person_bank_account add constraint person_bank_account_number check (iban is not null or account_no is not null);
alter table person_bank_account add constraint person_bank_account_one_at_a_time
  exclude using gist (person_id with =, valid_during with &&);
create index if not exists person_bank_account_person on person_bank_account (person_id);
comment on table person_bank_account is 'A person''s own pay account, one at a time (owner: HR; class: bank). Moved from blueprint/hr/schema.sql by SEC-030; written only by person_set_bank_account and person_cancel_bank_change. Finance party_bank_account holds counterparty accounts.';
comment on column person_bank_account.id is 'Row id.';
comment on column person_bank_account.person_id is 'The person paid into this account.';
comment on column person_bank_account.iban is 'International bank account number, when the bank uses one.';
comment on column person_bank_account.sort_code is 'Bank or branch routing code (sort code, ABA routing number), when used.';
comment on column person_bank_account.account_no is 'Account number, when there is no IBAN.';
comment on column person_bank_account.valid_during is 'The days pay goes to this account; one account per person per day.';
comment on column person_bank_account.event_id is 'The event that made these values (SEC-030, as HR-024).';
insert into sensitivity_register (table_name, class, person_column) values ('person_bank_account', 'bank', 'person_id')
  on conflict (table_name) do nothing;

create table person_bank_account_history (
  id bigint generated by default as identity primary key,
  person_id uuid not null references person,
  account_id uuid not null,
  iban text, sort_code text, account_no text,
  valid_during daterange,
  change text not null check (change in ('insert', 'update', 'delete')),
  event_id bigint references event_log,
  recorded_at timestamptz not null default now());
create index person_bank_account_history_person on person_bank_account_history (person_id, id);
comment on table person_bank_account_history is 'Every version of person_bank_account, append-only (owner: HR; class: bank). SEC-030.';
comment on column person_bank_account_history.id is 'Row id.';
comment on column person_bank_account_history.person_id is 'The person.';
comment on column person_bank_account_history.account_id is 'The person_bank_account row this version is of.';
comment on column person_bank_account_history.iban is 'IBAN at this version.';
comment on column person_bank_account_history.sort_code is 'Routing code at this version.';
comment on column person_bank_account_history.account_no is 'Account number at this version.';
comment on column person_bank_account_history.valid_during is 'The account''s days at this version.';
comment on column person_bank_account_history.change is 'insert, update or delete.';
comment on column person_bank_account_history.event_id is 'The event that made this version (a load event for rows from before 0040).';
comment on column person_bank_account_history.recorded_at is 'When the version was recorded (server time).';
insert into sensitivity_register (table_name, class, person_column) values ('person_bank_account_history', 'bank', 'person_id');

-- Rows that were there before this migration: one load event each (as 0022 did) and a first version.
do $$ declare r record; ev bigint; begin
  for r in select * from person_bank_account loop
    insert into event_log (event_type, subject_type, subject_id, payload, actor_service)
    values ('person.detail.changed', 'person_detail', r.person_id,
            jsonb_build_object('table', 'person_bank_account', 'key', '{}'::jsonb, 'change', 'insert', 'fields', '[]'::jsonb,
                               'backfill', true), 'load')
    returning id into ev;
    update person_bank_account set event_id = ev where id = r.id;
    insert into person_bank_account_history (person_id, account_id, iban, sort_code, account_no, valid_during, change, event_id)
    values (r.person_id, r.id, r.iban, r.sort_code, r.account_no, r.valid_during, 'insert', ev);
  end loop;
end $$;

-- Events come from 0022's trigger (subject person_detail, field names only); the version is kept here.
create function core_person_bank_account_keep() returns trigger language plpgsql security definer as $$
declare r person_bank_account := case when tg_op = 'DELETE' then old else new end;
begin
  if tg_op = 'UPDATE' and new.event_id is not distinct from old.event_id then
    return null;
  end if;
  insert into person_bank_account_history (person_id, account_id, iban, sort_code, account_no, valid_during, change, event_id)
  values (r.person_id, r.id, r.iban, r.sort_code, r.account_no, r.valid_during, lower(tg_op),
          case when tg_op = 'DELETE' then
            (select e.id from event_log e where e.event_type = 'person.detail.changed' and e.subject_id = r.person_id
               and e.payload ->> 'table' = 'person_bank_account' and e.payload ->> 'change' = 'remove'
             order by e.id desc limit 1)
          else r.event_id end);
  return null;
end $$;
create trigger person_bank_account_detail_event before insert or update or delete on person_bank_account
  for each row execute function core_detail_event();
create trigger person_bank_account_detail_keep after insert or update or delete on person_bank_account
  for each row execute function core_person_bank_account_keep();
create trigger person_bank_account_history_no_change before update or delete on person_bank_account_history
  for each row execute function core_history_append_only();
create trigger person_bank_account_history_no_truncate before truncate on person_bank_account_history
  for each statement execute function core_history_append_only();

alter table person_bank_account enable row level security;
alter table person_bank_account force row level security;
alter table person_bank_account_history enable row level security;
alter table person_bank_account_history force row level security;
revoke all on person_bank_account, person_bank_account_history from public;
revoke insert, update, delete on person_bank_account from core_app;
grant select on person_bank_account, person_bank_account_history to core_app;
create policy person_bank_account_read on person_bank_account for select to core_app
  using (core_can(person_id, 'bank'));
create policy person_bank_account_history_read on person_bank_account_history for select to core_app
  using (core_can(person_id, 'bank'));

-- The checks both bank commands make: a signed-in person with the bank write grant, never an agent (SEC-002), and
-- never the past.
create function core_bank_writer(p_person uuid, p_from date, p_what text) returns void language plpgsql stable
security definer as $$
begin
  perform core_detail_writer(p_person, 'bank', p_what);
  if core_via_agent() is not null then
    raise exception '%: an agent session cannot change bank details; the person does it themselves', p_what
      using errcode = 'insufficient_privilege';
  end if;
  if p_from is null or p_from < current_date then
    raise exception '%: the change starts today or later', p_what using errcode = 'invalid_parameter_value';
  end if;
end $$;

-- Set the account a person is paid into from p_from (today or later). The account that covers p_from ends the day
-- before; a change already planned from p_from or later is refused rather than overwritten.
create function person_set_bank_account(p_person uuid, p_iban text, p_sort_code text, p_account_no text,
                                        p_from date default current_date)
returns bigint language plpgsql volatile security definer as $$
declare ev bigint;
begin
  perform core_bank_writer(p_person, p_from, 'person_set_bank_account');
  if exists (select 1 from person_bank_account where person_id = p_person and lower(valid_during) >= p_from) then
    raise exception 'person_set_bank_account: a change from % or later is already set; cancel it with person_cancel_bank_change first', p_from
      using errcode = 'invalid_parameter_value';
  end if;
  update person_bank_account set valid_during = daterange(lower(valid_during), p_from)
  where person_id = p_person and valid_during @> p_from;
  insert into person_bank_account (person_id, iban, sort_code, account_no, valid_during)
  values (p_person, p_iban, p_sort_code, p_account_no, daterange(p_from, null))
  returning event_id into ev;
  return ev;
end $$;
comment on function person_set_bank_account(uuid, text, text, text, date) is
  'SEC-030: set a person''s pay account from a date. Needs the bank write grant; refuses agent sessions (SEC-002). Writes a person_detail event and a history version.';

-- Take back a change that has not started yet, or that started today (a wrong or fraudulent account): the accounts
-- from p_from on are removed, each with its own event and history version, and the account before them runs on.
-- An account that started before today is replaced with person_set_bank_account instead, so pay history stays true.
create function person_cancel_bank_change(p_person uuid, p_from date default current_date)
returns int language plpgsql volatile security definer as $$
declare n int; prev uuid; first_removed date;
begin
  perform core_bank_writer(p_person, p_from, 'person_cancel_bank_change');
  select min(lower(valid_during)) into first_removed from person_bank_account
  where person_id = p_person and lower(valid_during) >= p_from;
  delete from person_bank_account where person_id = p_person and lower(valid_during) >= p_from;
  get diagnostics n = row_count;
  if n = 0 then
    raise exception 'person_cancel_bank_change: no account starts on % or later', p_from using errcode = 'invalid_parameter_value';
  end if;
  -- The account that ran up to the first removed one runs on, so pay always has an account.
  select id into prev from person_bank_account where person_id = p_person and upper(valid_during) = first_removed
  order by lower(valid_during) desc limit 1;
  if prev is not null then
    update person_bank_account set valid_during = daterange(lower(valid_during), null) where id = prev;
  end if;
  return n;
end $$;
comment on function person_cancel_bank_change(uuid, date) is
  'SEC-030: remove bank account changes starting on p_from (today or later) and let the previous account run on. Same checks as person_set_bank_account; one event and history version per row.';

-- ---------------------------------------------------------------------------------------------------------------
-- 2. The segment scope.
create function core_segment_people(p_segment jsonb) returns boolean language sql immutable as $$
  select case when coalesce(jsonb_typeof(p_segment) = 'object', false) then
      exists (select 1 from jsonb_object_keys(p_segment))
      and not exists (
        select 1 from jsonb_each(p_segment) kv
         where kv.key not in ('worker_type', 'management_level', 'job_level', 'pay_grade', 'job_profile', 'location')
            or jsonb_typeof(kv.value) <> 'array'
            or (jsonb_typeof(kv.value) = 'array' and (jsonb_array_length(kv.value) = 0
                or exists (select 1 from jsonb_array_elements(kv.value) v where jsonb_typeof(v) <> 'string'))))
    else false end
$$;
-- A people segment, or Finance's routing segment {"dimension_value_id": "<id>" or null}, which matches no person.
create function core_segment_valid(p_segment jsonb) returns boolean language sql immutable as $$
  select coalesce(core_segment_people(p_segment)
      or case when jsonb_typeof(p_segment) = 'object' then
           (select array_agg(k) from jsonb_object_keys(p_segment) k) = array['dimension_value_id']
           and jsonb_typeof(p_segment -> 'dimension_value_id') in ('string', 'null') else false end, false)
$$;
do $$ declare f text; begin
  -- Pinned: the role_assignment check calls them, and pg_restore runs with an empty search_path.
  foreach f in array array['core_segment_people(jsonb)', 'core_segment_valid(jsonb)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;

-- New rows are always checked. Rows from before are checked too unless some do not fit: then they are named here
-- and left for security to fix, rather than stopping the upgrade.
alter table role_assignment add constraint role_assignment_segment_shape check (
  case when scope = 'segment' then org_unit_id is null and core_segment_valid(segment) else segment is null end) not valid;
do $$ declare bad text; begin
  select string_agg(id::text, ', ') into bad from role_assignment
   where not case when scope = 'segment' then org_unit_id is null and core_segment_valid(segment) else segment is null end;
  if bad is null then
    alter table role_assignment validate constraint role_assignment_segment_shape;
  else
    raise warning 'role_assignment_segment_shape: rows % do not fit the segment rules (SEC-030); fix them, then validate the constraint', bad;
  end if;
end $$;
comment on column role_assignment.segment is
  'Scope segment only (SEC-030): {"<key>": ["value", ...]} with keys worker_type, management_level, job_level, pay_grade, job_profile, location; or Finance''s {"dimension_value_id": ...} routing segment (FIN-021), which opens no data.';

-- Is p_person in the segment today? One current employment must match every key.
create function core_segment_match(p_person uuid, p_segment jsonb) returns boolean
language sql stable security definer as $$
  select core_segment_people(p_segment) and exists (
    select 1
    from employment e
    join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
    left join job_profile jp on jp.id = a.job_profile_id
    left join org_unit loc on loc.id = a.location_id
    where e.person_id = p_person and e.status in ('active', 'on_leave')
      and (not p_segment ? 'worker_type'      or e.worker_type      in (select jsonb_array_elements_text(p_segment -> 'worker_type')))
      and (not p_segment ? 'management_level' or jp.management_level in (select jsonb_array_elements_text(p_segment -> 'management_level')))
      and (not p_segment ? 'job_level'        or jp.job_level        in (select jsonb_array_elements_text(p_segment -> 'job_level')))
      and (not p_segment ? 'pay_grade'        or jp.pay_grade        in (select jsonb_array_elements_text(p_segment -> 'pay_grade')))
      and (not p_segment ? 'job_profile'      or jp.code             in (select jsonb_array_elements_text(p_segment -> 'job_profile')))
      and (not p_segment ? 'location'         or loc.code            in (select jsonb_array_elements_text(p_segment -> 'location'))))
$$;

-- Read grants the signed-in person holds today through a segment role on a position they hold.
create function core_my_segment_grants() returns table (role_code text, position_id uuid, segment jsonb, class text, access text)
language sql stable security definer as $$
  select ra.role_code, ra.position_id, ra.segment, g.class, g.access
  from employment e
  join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
  join role_assignment ra on ra.position_id = a.position_id and ra.scope = 'segment' and ra.valid_during @> current_date
  join role_class_grant g on g.role_code = ra.role_code
  where e.person_id = core_person_id() and core_person_id() is not null and e.status in ('active', 'on_leave')
    and core_segment_people(ra.segment)
$$;

-- core_access_chain plus the segment grants that reach p_person (for explain_access).
create function core_read_chain(p_person uuid, p_class text)
returns table (role_code text, scope text, org_unit_id uuid, position_id uuid, access text)
language sql stable security definer as $$
  select * from core_access_chain(p_person, p_class)
  union all
  select s.role_code, 'segment', null::uuid, s.position_id, s.access
  from core_my_segment_grants() s
  where s.class = p_class and core_segment_match(p_person, s.segment)
$$;

-- For row policies that read. A caller with no segment role pays one small lookup and nothing more.
create function core_can_read(p_person uuid, p_class text, p_write boolean default false) returns boolean
language plpgsql stable security definer as $$
begin
  if core_can(p_person, p_class, p_write) then
    return true;
  end if;
  if p_write or p_person is null then
    return false;                                   -- a segment role never writes
  end if;
  return exists (select 1 from core_my_segment_grants() s
                 where s.class = p_class and core_segment_match(p_person, s.segment));
end $$;
create function core_can_employment_read(p_employment uuid, p_class text, p_write boolean default false) returns boolean
language sql stable security definer as $$
  select core_can_read((select person_id from employment where id = p_employment), p_class, p_write)
$$;

-- Every existing read policy that used core_can or core_can_employment now uses the read variants.
do $$ declare p record; q text; begin
  for p in select schemaname, tablename, policyname, qual from pg_policies
           where schemaname = current_schema() and cmd = 'SELECT' and qual ~ 'core_can(_employment)?\(' loop
    q := regexp_replace(p.qual, 'core_can_employment\(', 'core_can_employment_read(', 'g');
    q := regexp_replace(q, 'core_can\(', 'core_can_read(', 'g');
    execute format('alter policy %I on %I.%I using (%s)', p.policyname, p.schemaname, p.tablename, q);
  end loop;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- 3. explain_access answers only for a person the caller may see, and names segment grants.
create or replace function explain_access(p_person uuid, p_field text) returns jsonb language plpgsql stable security definer as $$
declare
  t text := split_part(p_field, '.', 1);
  cls text;
  chain jsonb;
begin
  if core_person_id() is null or not exists (select 1 from person where id = p_person) or not core_can_read(p_person, 'internal') then
    return jsonb_build_object('field', p_field, 'allowed', false, 'reason', 'person not visible');
  end if;
  select class into cls from sensitivity_register where table_name = t;
  if cls is null then
    return jsonb_build_object('field', p_field, 'allowed', false, 'reason', 'no grant', 'detail', 'table not in sensitivity_register');
  end if;
  select jsonb_agg(jsonb_build_object('role', c.role_code, 'scope', c.scope, 'org_unit_id', c.org_unit_id,
                                      'position_id', c.position_id, 'access', c.access) order by c.role_code)
    into chain from core_read_chain(p_person, cls) c;
  if chain is null then
    return jsonb_build_object('field', p_field, 'class', cls, 'allowed', false, 'reason', 'no grant');
  end if;
  return jsonb_build_object('field', p_field, 'class', cls, 'allowed', true, 'grants', chain);
end $$;

do $$ declare f text; begin
  foreach f in array array['core_segment_match(uuid, jsonb)', 'core_my_segment_grants()', 'core_read_chain(uuid, text)',
                           'core_can_read(uuid, text, boolean)', 'core_can_employment_read(uuid, text, boolean)',
                           'explain_access(uuid, text)', 'core_person_bank_account_keep()',
                           'core_bank_writer(uuid, date, text)', 'person_set_bank_account(uuid, text, text, text, date)',
                           'person_cancel_bank_change(uuid, date)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
-- A session that could call core_segment_match or core_read_chain itself could test any person against any
-- segment and learn their grade, job and location: only the definer functions above call them.
revoke execute on function core_segment_match(uuid, jsonb), core_my_segment_grants(), core_read_chain(uuid, text),
  core_can_read(uuid, text, boolean), core_can_employment_read(uuid, text, boolean),
  core_person_bank_account_keep(), core_bank_writer(uuid, date, text), person_set_bank_account(uuid, text, text, text, date),
  person_cancel_bank_change(uuid, date) from public;
-- The policies run as the caller, so the caller needs these two. They answer only yes or no for a class the caller
-- may read, which the row policy answers anyway.
grant execute on function core_can_read(uuid, text, boolean), core_can_employment_read(uuid, text, boolean),
  person_set_bank_account(uuid, text, text, text, date), person_cancel_bank_change(uuid, date) to core_app;
