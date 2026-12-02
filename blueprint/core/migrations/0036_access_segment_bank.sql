-- SEC-030 (first slice): the access rules reach bank accounts and the segment scope, and explain_access answers only
-- for people the caller may see.
--
-- 1. person_bank_account moves here from blueprint/hr/schema.sql (same columns, as HR-002 did for compensation), so
--    the bank class has a table with row rules that follow the bank grants of SEC-005: the worker and the HR
--    administrator read and write, payroll reads only (separation of duties, migration 0021), and a manager, an HR
--    partner or a project manager sees nothing.
-- 2. Scope 'segment' in role_assignment works. A segment is a JSON object naming worker attributes and the values
--    it covers, for example {"management_level": ["Executive"]} or {"pay_grade": ["E1", "E2"], "location": ["LOC-UK"]}.
--    A person is in the segment when one of their current employments matches every key (any listed value per key).
--    Keys: worker_type, management_level, job_level, pay_grade, job_profile (code), location (org code). Finance's
--    approval routing segment {"dimension_value_id": ...} (FIN-021) stays valid and still grants no data. Like the
--    org scopes, a match opens the class for the person, so pay on all of their employments. A segment
--    role grants data access only: business-process checks (hr_can_initiate, hr_can_act, route resolution) and
--    core_has_role ignore it, as before, so it never starts or approves a process.
-- 3. explain_access(person, field) refuses a person the caller cannot see (no person behind the token, or an id
--    that is not a person) with reason 'person not visible', the same answer for both.

-- ---------------------------------------------------------------------------------------------------------------
-- 1. Bank accounts.
create table person_bank_account (
  id uuid primary key default gen_random_uuid(),
  person_id uuid not null references person,
  iban text, sort_code text, account_no text,
  valid_during daterange not null,
  check (iban is not null or account_no is not null));
create index person_bank_account_person on person_bank_account (person_id);
comment on table person_bank_account is 'A person''s own pay account (owner: HR; class: bank). Moved from blueprint/hr/schema.sql by SEC-030. Finance party_bank_account holds counterparty accounts.';
insert into sensitivity_register (table_name, class, person_column) values ('person_bank_account', 'bank', 'person_id');

alter table person_bank_account enable row level security;
alter table person_bank_account force row level security;
grant select, insert, update on person_bank_account to core_app;
create policy person_bank_account_read on person_bank_account for select to core_app
  using (core_can(person_id, 'bank'));
create policy person_bank_account_insert on person_bank_account for insert to core_app
  with check (core_can(person_id, 'bank', true));
create policy person_bank_account_update on person_bank_account for update to core_app
  using (core_can(person_id, 'bank', true)) with check (core_can(person_id, 'bank', true));

-- ---------------------------------------------------------------------------------------------------------------
-- 2. The segment scope.
-- A people segment: worker attributes and the values it covers.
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
-- Either a people segment, or Finance's approval routing segment {"dimension_value_id": "<id>"} (FIN-021), which
-- routes approvals and never matches a person, so it grants no data access.
create function core_segment_valid(p_segment jsonb) returns boolean language sql immutable as $$
  select coalesce(core_segment_people(p_segment)
      or case when jsonb_typeof(p_segment) = 'object' then
           (select array_agg(k) from jsonb_object_keys(p_segment) k) = array['dimension_value_id']
           and jsonb_typeof(p_segment -> 'dimension_value_id') = 'string' else false end, false)
$$;

alter table role_assignment add constraint role_assignment_segment_shape check (
  case when scope = 'segment' then org_unit_id is null and core_segment_valid(segment) else segment is null end);
comment on column role_assignment.segment is
  'Scope segment only (SEC-030): {"<key>": ["value", ...]}; keys worker_type, management_level, job_level, pay_grade, job_profile, location.';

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

-- Segment roles the signed-in person holds today, through a position they hold (as core_my_roles, which keeps
-- leaving them out so that nothing reading it for processes changes).
create function core_my_segment_grants() returns table (role_code text, position_id uuid, segment jsonb, class text, access text)
language sql stable security definer as $$
  select ra.role_code, ra.position_id, ra.segment, g.class, g.access
  from employment e
  join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
  join role_assignment ra on ra.position_id = a.position_id and ra.scope = 'segment' and ra.valid_during @> current_date
  join role_class_grant g on g.role_code = ra.role_code
  where e.person_id = core_person_id() and core_person_id() is not null and e.status in ('active', 'on_leave')
$$;

create or replace function core_access_chain(p_person uuid, p_class text, p_write boolean default false)
returns table (role_code text, scope text, org_unit_id uuid, position_id uuid, access text)
language sql stable security definer as $$
  select g.role_code, g.scope, g.org_unit_id, g.position_id, g.access
  from core_my_grants() g
  where g.class = p_class and (not p_write or g.access = 'write')
    and case g.scope
          when 'all' then true
          when 'self' then p_person = core_person_id()
          when 'org' then g.org_unit_id in (select core_person_orgs(p_person))
          when 'org_subtree' then exists (select 1 from org_closure c
                                          where c.ancestor_id = g.org_unit_id
                                            and c.descendant_id in (select core_person_orgs(p_person)))
          else false end
  union all
  select s.role_code, 'segment', null::uuid, s.position_id, s.access
  from core_my_segment_grants() s
  where s.class = p_class and (not p_write or s.access = 'write') and core_segment_match(p_person, s.segment)
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- 3. explain_access answers only for a person the caller may see.
create or replace function explain_access(p_person uuid, p_field text) returns jsonb language plpgsql stable security definer as $$
declare
  t text := split_part(p_field, '.', 1);
  cls text;
  chain jsonb;
begin
  if core_person_id() is null or not exists (select 1 from person where id = p_person) or not core_can(p_person, 'internal') then
    return jsonb_build_object('field', p_field, 'allowed', false, 'reason', 'person not visible');
  end if;
  select class into cls from sensitivity_register where table_name = t;
  if cls is null then
    return jsonb_build_object('field', p_field, 'allowed', false, 'reason', 'no grant', 'detail', 'table not in sensitivity_register');
  end if;
  select jsonb_agg(jsonb_build_object('role', c.role_code, 'scope', c.scope, 'org_unit_id', c.org_unit_id,
                                      'position_id', c.position_id, 'access', c.access) order by c.role_code)
    into chain from core_access_chain(p_person, cls) c;
  if chain is null then
    return jsonb_build_object('field', p_field, 'class', cls, 'allowed', false, 'reason', 'no grant');
  end if;
  return jsonb_build_object('field', p_field, 'class', cls, 'allowed', true, 'grants', chain);
end $$;

do $$ declare f text; begin
  -- The two shape functions too: the role_assignment check calls them, and pg_restore runs with an empty search_path.
  foreach f in array array['core_segment_people(jsonb)', 'core_segment_valid(jsonb)',
                           'core_segment_match(uuid, jsonb)', 'core_my_segment_grants()',
                           'core_access_chain(uuid, text, boolean)', 'explain_access(uuid, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
-- Only core_access_chain (security definer, run as the owner) calls these. A session that could call
-- core_segment_match itself could test any person against any segment and learn their grade, job and location.
revoke execute on function core_segment_match(uuid, jsonb), core_my_segment_grants() from public;
