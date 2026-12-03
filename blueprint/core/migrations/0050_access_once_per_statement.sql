-- AI-045, migration 0050: row-secured reads work out the caller's access once per statement, not once per row.
--
-- Before: every read policy called core_can_read or core_can_employment_read for each row. Each call walked
-- core_access_chain -> core_my_grants -> core_my_roles, and because those were SQL functions called from other
-- functions, Postgres planned each of them again on every call (about 1 ms a row). On the 500-person demo company an
-- HR partner waited 3 s for select count(*) from rpt_headcount and 8 s for a year of rpt_movements_between.
--
-- After, two changes. Neither changes what anyone can see: the rules of 0009 and 0040 are the same, asked another way.
-- 1. The set form. core_reads_all(class) answers "does a grant with scope all cover this class" and
--    core_readable_people(class) / core_readable_employments(class) return the people and employments the caller
--    reaches through the self, org, org_subtree and segment scopes. Every read policy that called core_can_read or
--    core_can_employment_read with a fixed class now reads
--        (col is not null and (select core_reads_all(class))) or col in (select core_readable_people(class))
--    so Postgres evaluates the grants once (an InitPlan) and builds the reachable set once (a hashed SubPlan), then
--    checks each row with a hash probe. With scope all the set is never built. A column with no foreign key to
--    employment (event_log.subject_id) uses col in (select core_readable_employments(class)) alone, which lists every
--    employment under scope all, so an id that is not an employment stays hidden as before.
--    New read policies should be written this way; core_can_read stays for a check on one person.
-- 2. The row form is cheaper where it is still used (write policies, event_detail, PSA policies, checks inside
--    commands). core_my_roles, core_my_grants, core_person_orgs, core_access_chain, core_my_segment_grants and
--    core_segment_match keep their queries word for word and become PL/pgSQL, which keeps their plans for the session.
--
-- Agent sessions: from 0048 (SEC-010) the read path walls special-category, bank and ID data off from an agent
-- session. core_reads_all and core_readable_people put the same wall in front (core_walled_class(class) and
-- core_agent_session(), as in 0048's core_can_read), so the set form answers exactly what the row form does for an
-- agent too; core_readable_employments inherits it. What else an agent may not do is refused by the commands and the
-- autonomy guard (0024, 0031), which this migration does not touch.

-- ---------------------------------------------------------------------------------------------------------------
-- 2 first: the same queries as 0009 and 0040, with their plans kept. (create or replace drops the search_path
-- setting, so every function is pinned again at the end.)
create or replace function core_my_roles() returns table (role_code text, scope text, org_unit_id uuid, position_id uuid)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  return query
  with me as (select core_person_id() as pid),
  held as (                                       -- positions I hold today, through a current assignment
    select a.position_id, p.supervisory_org_id
    from me join employment e on e.person_id = me.pid and e.status in ('active', 'on_leave')
    join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
    join position p on p.id = a.position_id)
  select r.code, r.implicit_scope, null::uuid, null::uuid
  from role_definition r, me where r.implicit_scope is not null and me.pid is not null
  union all
  select ra.role_code, ra.scope,
         case when ra.scope in ('org', 'org_subtree') then coalesce(ra.org_unit_id, h.supervisory_org_id) end,
         ra.position_id
  from role_assignment ra join held h on h.position_id = ra.position_id
  where ra.valid_during @> current_date and ra.scope <> 'segment';
end $$;

create or replace function core_my_grants() returns table (role_code text, scope text, org_unit_id uuid, position_id uuid,
                                                           class text, access text)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  return query
  select r.role_code, r.scope, r.org_unit_id, r.position_id, g.class, g.access
  from core_my_roles() r join role_class_grant g on g.role_code = r.role_code;
end $$;

create or replace function core_person_orgs(p_person uuid) returns setof uuid language plpgsql stable security definer as $$
begin
  return query
  select a.supervisory_org_id from employment e
    join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
   where e.person_id = p_person and a.supervisory_org_id is not null
  union
  select oa.org_unit_id from employment e
    join org_assignment oa on oa.employment_id = e.id and oa.valid_during @> current_date and upper_inf(oa.recorded_during)
   where e.person_id = p_person;
end $$;

create or replace function core_access_chain(p_person uuid, p_class text, p_write boolean default false)
returns table (role_code text, scope text, org_unit_id uuid, position_id uuid, access text)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  return query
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
          else false end;
end $$;

create or replace function core_segment_match(p_person uuid, p_segment jsonb) returns boolean
language plpgsql stable security definer as $$
begin
  return core_segment_people(p_segment) and exists (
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
      and (not p_segment ? 'location'         or loc.code            in (select jsonb_array_elements_text(p_segment -> 'location'))));
end $$;

create or replace function core_my_segment_grants() returns table (role_code text, position_id uuid, segment jsonb, class text, access text)
language plpgsql stable security definer as $$
#variable_conflict use_column
begin
  return query
  select ra.role_code, ra.position_id, ra.segment, g.class, g.access
  from employment e
  join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
  join role_assignment ra on ra.position_id = a.position_id and ra.scope = 'segment' and ra.valid_during @> current_date
  join role_class_grant g on g.role_code = ra.role_code
  where e.person_id = core_person_id() and core_person_id() is not null and e.status in ('active', 'on_leave')
    and core_segment_people(ra.segment);
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- 1. The set form.
-- The reachable set joins from an org to the people in it today; the row form went the other way (from a person).
create index assignment_supervisory_org_current on assignment (supervisory_org_id) where upper_inf(recorded_during);
create index org_assignment_org_unit_current on org_assignment (org_unit_id) where upper_inf(recorded_during);

create function core_reads_all(p_class text, p_write boolean default false) returns boolean
language plpgsql stable security definer as $$
begin
  if core_walled_class(p_class) and core_agent_session() then
    return false;                                   -- SEC-010 wall (0048)
  end if;
  return exists (select 1 from core_my_grants() g
                 where g.class = p_class and g.scope = 'all' and (not p_write or g.access = 'write'));
end $$;
comment on function core_reads_all(text, boolean) is
  'AI-045: true when a grant with scope all gives the signed-in person the class (p_write: the write grant), so core_can_read is true for every person. Read policies call it as (select core_reads_all(class)), once per statement.';

-- Everyone core_can_read(person, p_class, p_write) is true for through a grant that is not scope all:
-- self, org (the person is in the org today), org_subtree (in the org or below) and, for reading, a segment.
create function core_readable_people(p_class text, p_write boolean default false) returns setof uuid
language plpgsql stable security definer as $$
begin
  if core_walled_class(p_class) and core_agent_session() then
    return;                                         -- SEC-010 wall (0048): nobody, segment roles included
  end if;
  return query
  with g as materialized (
    select m.scope, m.org_unit_id from core_my_grants() m
     where m.class = p_class and (not p_write or m.access = 'write') and m.scope in ('self', 'org', 'org_subtree')),
  orgs as materialized (
    select g.org_unit_id as id from g where g.scope = 'org' and g.org_unit_id is not null
    union
    select c.descendant_id from g join org_closure c on c.ancestor_id = g.org_unit_id where g.scope = 'org_subtree'),
  seg as materialized (                           -- a segment role never writes (0040)
    select s.segment from core_my_segment_grants() s where not p_write and s.class = p_class)
  select core_person_id() where exists (select 1 from g where g.scope = 'self') and core_person_id() is not null
  union
  -- core_person_orgs, from the org's side: a current supervisory org or org membership of any of their employments.
  select e.person_id from orgs
    join assignment a on a.supervisory_org_id = orgs.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
    join employment e on e.id = a.employment_id
  union
  select e.person_id from orgs
    join org_assignment oa on oa.org_unit_id = orgs.id and oa.valid_during @> current_date and upper_inf(oa.recorded_during)
    join employment e on e.id = oa.employment_id
  union
  -- core_segment_match, for everyone at once: one current employment matches every key of the segment.
  select e.person_id from seg
    join employment e on e.status in ('active', 'on_leave')
    join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
    left join job_profile jp on jp.id = a.job_profile_id
    left join org_unit loc on loc.id = a.location_id
   where core_segment_people(seg.segment)
     and (not seg.segment ? 'worker_type'      or e.worker_type      in (select jsonb_array_elements_text(seg.segment -> 'worker_type')))
     and (not seg.segment ? 'management_level' or jp.management_level in (select jsonb_array_elements_text(seg.segment -> 'management_level')))
     and (not seg.segment ? 'job_level'        or jp.job_level        in (select jsonb_array_elements_text(seg.segment -> 'job_level')))
     and (not seg.segment ? 'pay_grade'        or jp.pay_grade        in (select jsonb_array_elements_text(seg.segment -> 'pay_grade')))
     and (not seg.segment ? 'job_profile'      or jp.code             in (select jsonb_array_elements_text(seg.segment -> 'job_profile')))
     and (not seg.segment ? 'location'         or loc.code            in (select jsonb_array_elements_text(seg.segment -> 'location')));
end $$;
comment on function core_readable_people(text, boolean) is
  'AI-045: the people the signed-in person reaches for the class through the self, org, org_subtree and (reading only) segment scopes: the same people core_can_read answers true for, without scope all (core_reads_all answers that). Read policies use it as col in (select core_readable_people(class)), built once per statement.';

-- The employments core_can_employment_read(employment, p_class, p_write) is true for: every employment of a
-- reachable person, and every employment there is under scope all.
create function core_readable_employments(p_class text, p_write boolean default false) returns setof uuid
language plpgsql stable security definer as $$
begin
  if core_reads_all(p_class, p_write) then
    return query select e.id from employment e;
  else
    return query select e.id from employment e
                  where e.person_id in (select core_readable_people(p_class, p_write));
  end if;
end $$;
comment on function core_readable_employments(text, boolean) is
  'AI-045: the employments the signed-in person may read the class of: the same employments core_can_employment_read answers true for (all of them under scope all). Read policies use it as col in (select core_readable_employments(class)), built once per statement.';

-- Every read policy that calls core_can_read or core_can_employment_read with a fixed class moves to the set form.
-- A call whose class is a column (event_detail) stays on the row form.
do $$
declare p record; m record; q text; has_fk boolean;
  args constant text := '(\w+), (''\w+''::text(?:, true)?)\)';
begin
  for p in select schemaname, tablename, policyname, qual from pg_policies
           where schemaname = current_schema() and cmd = 'SELECT' and qual ~ 'core_can(_employment)?_read\('
           order by tablename, policyname loop
    q := p.qual;
    for m in select distinct r[1] as col, r[2] as args from regexp_matches(p.qual, 'core_can_employment_read\(' || args, 'g') r loop
      -- With a foreign key to employment a value that is not null is an employment, so scope all needs no lookup.
      select exists (select 1 from pg_constraint c
                     join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[1]
                     where c.contype = 'f' and c.conrelid = format('%I.%I', p.schemaname, p.tablename)::regclass
                       and c.confrelid = 'employment'::regclass and array_length(c.conkey, 1) = 1 and a.attname = m.col)
        into has_fk;
      q := replace(q, format('core_can_employment_read(%s, %s)', m.col, m.args),
                   case when has_fk
                        then format('(((%1$s IS NOT NULL) AND (SELECT core_reads_all(%2$s))) OR (%1$s IN (SELECT core_readable_employments(%2$s))))', m.col, m.args)
                        else format('(%1$s IN (SELECT core_readable_employments(%2$s)))', m.col, m.args) end);
    end loop;
    for m in select distinct r[1] as col, r[2] as args from regexp_matches(p.qual, 'core_can_read\(' || args, 'g') r loop
      -- core_can_read under scope all is true for any id that is not null, a person or not.
      q := replace(q, format('core_can_read(%s, %s)', m.col, m.args),
                   format('(((%1$s IS NOT NULL) AND (SELECT core_reads_all(%2$s))) OR (%1$s IN (SELECT core_readable_people(%2$s))))', m.col, m.args));
    end loop;
    if q <> p.qual then
      execute format('alter policy %I on %I.%I using (%s)', p.policyname, p.schemaname, p.tablename, q);
    end if;
  end loop;
end $$;

-- rpt_absence is read through a definer function that checked each ledger line; it asks once now.
create or replace function rpt_absence_rows() returns table (employment_id uuid, month date, days_taken numeric)
language sql stable security definer as $$
  select l.employment_id, date_trunc('month', l.effective_date)::date, -sum(l.days)
  from leave_ledger l
  where l.entry_type in ('taken', 'cancelled')
    and l.employment_id in (select core_readable_employments('employment'))
  group by l.employment_id, date_trunc('month', l.effective_date)
$$;

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['core_my_roles()', 'core_my_grants()', 'core_person_orgs(uuid)',
                           'core_access_chain(uuid, text, boolean)', 'core_segment_match(uuid, jsonb)',
                           'core_my_segment_grants()', 'core_reads_all(text, boolean)',
                           'core_readable_people(text, boolean)', 'core_readable_employments(text, boolean)',
                           'rpt_absence_rows()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
-- The policies run as the caller, so core_app needs the three. Each answers only for the signed-in person and a
-- class they hold: the people and employments it lists are the ones whose rows of that class the caller may read.
revoke execute on function core_reads_all(text, boolean), core_readable_people(text, boolean),
  core_readable_employments(text, boolean) from public;
grant execute on function core_reads_all(text, boolean), core_readable_people(text, boolean),
  core_readable_employments(text, boolean) to core_app;
