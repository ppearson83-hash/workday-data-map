-- HR-017: worker categories of equal value as a versioned object, and a gate on job profile activation.
--
-- Before this migration, the pay comparator was the grade (pay_grade on job_profile), and job_profile's family,
-- management level and grade were free text and nullable, so a profile could be active with none of them and a pay
-- gap worked out per group had no category of work of equal value to stand on (EU Pay Transparency Directive
-- 2023/970, Art. 4: comparable work judged on skills, effort, responsibility and working conditions).
--
-- After it:
-- * worker_category holds each category of work of equal value in dated versions: code, name, the four objective
--   criteria (skills, effort, responsibility, working conditions), a scoring note, who approved it and the event that
--   made it. Versions of one code never overlap (exclusion constraint); a change closes the open version on its
--   effective date and starts a new one, so earlier versions stay readable.
-- * job_profile_category assigns each job profile to one category over a date range, exactly one at any date
--   (exclusion constraint), each version with its event.
-- * hr_worker_category_set(code, name, criteria, effective, dry_run) and
--   hr_job_profile_category_set(profile, category, effective, dry_run) are the only writers. They need an HR admin
--   (never an agent, who may only preview), write worker_category.changed or job_profile.category_changed through
--   core_append_event, and refuse a date before the open version starts. approved_by is the HR admin who made the
--   change: one person defines and approves today; a second approver through the inbox is a follow-up. Changes take
--   effect today or later: the versions are not bitemporal, so a past date would rewrite what was reported.
-- * A job profile cannot be made or kept active by a person (or a service job) without job family, management level,
--   pay grade and a category today. The check runs at commit (a deferred constraint trigger), so a profile and its
--   category can be created in one transaction, and the refusal names every missing field. Owner seeds and
--   core_loader loads are not refused: a load from Workday brings profiles as they are. A service job can never
--   activate a profile, since only a signed-in HR admin assigns a category.
-- * hr_job_profiles_incomplete() lists active profiles missing any of the four (the JA-01 check); on the demo data it
--   is empty.
-- * employment_category_as_of(date) gives every employment its job profile and category version on a date, from the
--   assignment in force (as now known).
-- Existing active profiles are not changed by this migration: on an upgraded database without categories,
-- hr_job_profiles_incomplete() lists them, which is the finding to fix. They can still be edited; an edit may not
-- empty a field that was set, and a profile is activated only when complete.

create table worker_category (
  id bigserial primary key,
  code text not null check (code ~ '^[A-Z][A-Z0-9_]{1,30}$'),
  name text not null check (length(btrim(name)) between 2 and 120),
  skills text not null check (length(btrim(skills)) >= 3),
  effort text not null check (length(btrim(effort)) >= 3),
  responsibility text not null check (length(btrim(responsibility)) >= 3),
  working_conditions text not null check (length(btrim(working_conditions)) >= 3),
  scoring_note text,
  approved_by uuid not null references person,
  event_id bigint not null references event_log,
  valid_during daterange not null check (not isempty(valid_during) and not lower_inf(valid_during)),
  exclude using gist (code with =, valid_during with &&));
comment on table worker_category is 'HR-017 (owner: HR): categories of work of equal value (EU 2023/970 Art. 4), in dated versions with the four objective criteria and who approved them. Written only by hr_worker_category_set.';

create table job_profile_category (
  id bigserial primary key,
  job_profile_id uuid not null references job_profile,
  category_code text not null,
  event_id bigint not null references event_log,
  valid_during daterange not null check (not isempty(valid_during) and not lower_inf(valid_during)),
  exclude using gist (job_profile_id with =, valid_during with &&));
comment on table job_profile_category is 'HR-017 (owner: HR): which category of equal value a job profile belongs to, one at any date. Written only by hr_job_profile_category_set.';
create index job_profile_category_code on job_profile_category (category_code);

alter table worker_category enable row level security;
alter table worker_category force row level security;
alter table job_profile_category enable row level security;
alter table job_profile_category force row level security;
-- Like the job catalogue: anyone signed in reads it; nobody writes it directly.
create policy worker_category_read on worker_category for select to core_app using (core_person_id() is not null);
create policy job_profile_category_read on job_profile_category for select to core_app using (core_person_id() is not null);
grant select on worker_category, job_profile_category to core_app;
revoke insert, update, delete, truncate on worker_category, job_profile_category from core_app;


comment on column worker_category.id is 'One version of a category.';
comment on column worker_category.code is 'The category''s code; one version of a code in force at any date.';
comment on column worker_category.name is 'The category''s name.';
comment on column worker_category.skills is 'Criterion 1 (EU 2023/970 Art. 4): skills the work needs.';
comment on column worker_category.effort is 'Criterion 2: mental and physical effort the work needs.';
comment on column worker_category.responsibility is 'Criterion 3: responsibility the work carries.';
comment on column worker_category.working_conditions is 'Criterion 4: working conditions.';
comment on column worker_category.scoring_note is 'How the criteria were scored to place work in this category.';
comment on column worker_category.approved_by is 'The HR admin who made and approved this version (one person today; see design.md).';
comment on column worker_category.event_id is 'The worker_category.changed event that made this version.';
comment on column worker_category.valid_during is 'When this version is in force (business time); closed when a new version starts.';
comment on column job_profile_category.id is 'One version of a profile''s assignment.';
comment on column job_profile_category.job_profile_id is 'The job profile.';
comment on column job_profile_category.category_code is 'The worker_category code the profile belongs to while this version is in force.';
comment on column job_profile_category.event_id is 'The job_profile.category_changed event that made this version.';
comment on column job_profile_category.valid_during is 'When this assignment is in force (business time); one per profile at any date.';

insert into sensitivity_register (table_name, class, person_column) values
  ('worker_category', 'internal', 'approved_by')
on conflict (table_name) do nothing;

-- ---------------------------------------------------------------------------------------------------------------
-- What an active profile lacks: the names of the missing fields, or an empty array. Both read functions run with the
-- caller's rights, so row security on the catalogue applies (nothing for a session with nobody signed in).
create function hr_job_profile_missing(p_profile uuid, p_on date default current_date) returns text[]
language sql stable security invoker as $$
  select array_remove(array[
           case when nullif(btrim(j.job_family), '') is null then 'job family' end,
           case when nullif(btrim(j.management_level), '') is null then 'management level' end,
           case when nullif(btrim(j.pay_grade), '') is null then 'pay grade' end,
           case when not exists (select 1 from job_profile_category c join worker_category w on w.code = c.category_code
                                 where c.job_profile_id = j.id and c.valid_during @> p_on and w.valid_during @> p_on)
                then 'category' end], null)
  from job_profile j where j.id = p_profile
$$;

-- The JA-01 check: active job profiles missing family, management level, grade or a category today.
create function hr_job_profiles_incomplete(p_on date default current_date)
returns table (job_profile_id uuid, code text, missing text[])
language sql stable security invoker as $$
  select j.id, j.code, hr_job_profile_missing(j.id, p_on) from job_profile j
  where j.active and cardinality(hr_job_profile_missing(j.id, p_on)) > 0
  order by j.code
$$;

-- The gate, at commit: a profile that is (or becomes) active must be complete.
create function hr_job_profile_gate() returns trigger language plpgsql security definer as $$
declare j job_profile; missing text[];
begin
  -- People in the application and service jobs are gated. Owner seeds and core_loader loads (a migration from Workday
  -- brings profiles as they are) are not: hr_job_profiles_incomplete() reports what they leave incomplete.
  if core_writer_kind() not in ('app', 'service') then
    return null;
  end if;
  select * into j from job_profile where id = new.id;
  if not found or not j.active then
    return null;
  end if;
  missing := hr_job_profile_missing(j.id);
  -- An edit to a profile that stays active is refused only for what the edit itself leaves missing, so a profile
  -- loaded or upgraded without a category can still be edited (hr_job_profiles_incomplete lists it) but not emptied.
  -- Inserting or activating needs everything.
  if tg_op = 'UPDATE' and old.active then
    missing := array(select m from unnest(missing) m
                     where (m = 'job family' and nullif(btrim(old.job_family), '') is not null)
                        or (m = 'management level' and nullif(btrim(old.management_level), '') is not null)
                        or (m = 'pay grade' and nullif(btrim(old.pay_grade), '') is not null));
  end if;
  if cardinality(missing) > 0 then
    raise exception 'job profile % cannot be active without: %', j.code, array_to_string(missing, ', ')
      using errcode = 'check_violation', hint = 'set the missing fields and assign a category (hr_job_profile_category_set) in the same transaction';
  end if;
  return null;
end $$;
create constraint trigger job_profile_activation_gate after insert or update of active, job_family, management_level, pay_grade
  on job_profile deferrable initially deferred for each row execute function hr_job_profile_gate();

-- ---------------------------------------------------------------------------------------------------------------
-- Writers. Both need a signed-in HR admin; an agent only previews.
create function hr_category_writer(p_dry_run boolean) returns uuid language plpgsql stable security definer as $$
declare me uuid := core_person_id();
begin
  if me is null then
    raise exception 'no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if not core_has_role('hr_admin') then
    raise exception 'categories of equal value are set by an HR admin' using errcode = 'insufficient_privilege';
  end if;
  if not p_dry_run and core_via_agent() is not null then
    raise exception 'an agent may preview a category change, not make it (draft_only)' using errcode = 'insufficient_privilege';
  end if;
  return me;
end $$;

create function hr_worker_category_set(p_code text, p_name text, p_criteria jsonb, p_effective date default current_date,
                                       p_dry_run boolean default true) returns jsonb
language plpgsql volatile security definer as $$
declare
  me uuid := hr_category_writer(p_dry_run);
  cur worker_category;
  k text;
  ev bigint;
  nid bigint;
begin
  if p_effective is null or p_effective < current_date then
    raise exception 'a category change takes effect today or later (versions are not bitemporal, so the past is not rewritten)'
      using errcode = 'invalid_parameter_value';
  end if;
  if p_code is null or p_code !~ '^[A-Z][A-Z0-9_]{1,30}$' then
    raise exception 'category code % must be 2 to 31 capital letters, digits or _, starting with a letter', p_code
      using errcode = 'check_violation';
  end if;
  if length(btrim(coalesce(p_name, ''))) not between 2 and 120 then
    raise exception 'category % needs a name of 2 to 120 characters', p_code using errcode = 'check_violation';
  end if;
  foreach k in array array['skills', 'effort', 'responsibility', 'working_conditions'] loop
    if length(btrim(coalesce(p_criteria ->> k, ''))) < 3 then
      raise exception 'a category of equal value needs all four criteria; % is missing', replace(k, '_', ' ')
        using errcode = 'check_violation';
    end if;
  end loop;
  perform pg_advisory_xact_lock(hashtext('worker_category'), hashtext(p_code));
  select * into cur from worker_category where code = p_code and upper_inf(valid_during);
  if found and p_effective <= lower(cur.valid_during) then
    raise exception 'category % has a version from %; a change takes effect after it', p_code, lower(cur.valid_during)
      using errcode = 'check_violation';
  end if;
  if not found and exists (select 1 from worker_category where code = p_code and upper(valid_during) > p_effective) then
    raise exception 'category % already has a version after %', p_code, p_effective using errcode = 'check_violation';
  end if;
  if p_dry_run then
    return jsonb_build_object('ok', true, 'dry_run', true, 'code', p_code, 'effective', p_effective,
                              'before', case when cur.id is null then null else to_jsonb(cur) - 'event_id' end,
                              'after', jsonb_build_object('name', p_name, 'skills', p_criteria ->> 'skills',
                                'effort', p_criteria ->> 'effort', 'responsibility', p_criteria ->> 'responsibility',
                                'working_conditions', p_criteria ->> 'working_conditions',
                                'scoring_note', p_criteria ->> 'scoring_note'));
  end if;
  ev := core_append_event('worker_category.changed', 'worker_category', null, p_effective,
                          jsonb_build_object('code', p_code, 'name', p_name, 'criteria', p_criteria),
                          case when cur.id is null then null else to_jsonb(cur) - 'event_id' end);
  if cur.id is not null then
    update worker_category set valid_during = daterange(lower(valid_during), p_effective) where id = cur.id;
  end if;
  insert into worker_category (code, name, skills, effort, responsibility, working_conditions, scoring_note, approved_by,
                               event_id, valid_during)
  values (p_code, p_name, p_criteria ->> 'skills', p_criteria ->> 'effort', p_criteria ->> 'responsibility',
          p_criteria ->> 'working_conditions', p_criteria ->> 'scoring_note', me, ev, daterange(p_effective, null))
  returning id into nid;
  return jsonb_build_object('ok', true, 'dry_run', false, 'code', p_code, 'version_id', nid, 'event_id', ev,
                            'closed_version_id', cur.id);
end $$;

create function hr_job_profile_category_set(p_profile_code text, p_category text, p_effective date default current_date,
                                            p_dry_run boolean default true) returns jsonb
language plpgsql volatile security definer as $$
declare
  me uuid := hr_category_writer(p_dry_run);
  prof job_profile;
  cur job_profile_category;
  ev bigint;
  nid bigint;
begin
  if p_effective is null or p_effective < current_date then
    raise exception 'a category assignment takes effect today or later (versions are not bitemporal, so the past is not rewritten)'
      using errcode = 'invalid_parameter_value';
  end if;
  select * into prof from job_profile where code = p_profile_code;
  if not found then
    raise exception 'no job profile %', p_profile_code using errcode = 'no_data_found';
  end if;
  if not exists (select 1 from worker_category where code = p_category and valid_during @> p_effective) then
    raise exception 'category % is not in force on %', p_category, p_effective using errcode = 'check_violation';
  end if;
  perform pg_advisory_xact_lock(hashtext('job_profile_category'), hashtext(prof.id::text));
  select * into cur from job_profile_category where job_profile_id = prof.id and upper_inf(valid_during);
  if found and p_effective <= lower(cur.valid_during) then
    raise exception 'job profile % is in category % from %; a change takes effect after it', p_profile_code,
      cur.category_code, lower(cur.valid_during) using errcode = 'check_violation';
  end if;
  if found and cur.category_code = p_category then
    raise exception 'job profile % is already in category %', p_profile_code, p_category using errcode = 'check_violation';
  end if;
  if not found and exists (select 1 from job_profile_category where job_profile_id = prof.id and upper(valid_during) > p_effective) then
    raise exception 'job profile % already has an assignment after %', p_profile_code, p_effective using errcode = 'check_violation';
  end if;
  if p_dry_run then
    return jsonb_build_object('ok', true, 'dry_run', true, 'job_profile', p_profile_code, 'effective', p_effective,
                              'before', cur.category_code, 'after', p_category,
                              'employments_now', (select count(*) from employment_category_as_of(greatest(p_effective, current_date)) x
                                                  where x.job_profile_id = prof.id));
  end if;
  ev := core_append_event('job_profile.category_changed', 'job_profile', prof.id, p_effective,
                          jsonb_build_object('job_profile', p_profile_code, 'category', p_category),
                          case when cur.id is null then null else jsonb_build_object('category', cur.category_code,
                                                                                     'from', lower(cur.valid_during)) end);
  if cur.id is not null then
    update job_profile_category set valid_during = daterange(lower(valid_during), p_effective) where id = cur.id;
  end if;
  insert into job_profile_category (job_profile_id, category_code, event_id, valid_during)
  values (prof.id, p_category, ev, daterange(p_effective, null))
  returning id into nid;
  return jsonb_build_object('ok', true, 'dry_run', false, 'job_profile', p_profile_code, 'category', p_category,
                            'version_id', nid, 'event_id', ev);
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Each employment's job profile and category on a date (business time, as now known). Row security on assignment
-- and employment applies to the caller: a person sees the employments they may read.
create function employment_category_as_of(p_on date default current_date)
returns table (employment_id uuid, job_profile_id uuid, job_profile_code text, category_code text,
               category_name text, category_version_id bigint)
language sql stable security invoker as $$
  select a.employment_id, a.job_profile_id, j.code, c.category_code, w.name, w.id
  from assignment a
  join job_profile j on j.id = a.job_profile_id
  left join job_profile_category c on c.job_profile_id = a.job_profile_id and c.valid_during @> p_on
  left join worker_category w on w.code = c.category_code and w.valid_during @> p_on
  where a.valid_during @> p_on and upper_inf(a.recorded_during)
$$;
comment on function employment_category_as_of(date) is 'HR-017: every employment''s job profile and category of equal value on a date (the assignment in force, as now known). Runs with the caller''s rights.';

do $$ declare f text; begin
  foreach f in array array['hr_job_profile_missing(uuid, date)', 'hr_job_profiles_incomplete(date)', 'hr_job_profile_gate()',
                           'hr_category_writer(boolean)', 'hr_worker_category_set(text, text, jsonb, date, boolean)',
                           'hr_job_profile_category_set(text, text, date, boolean)', 'employment_category_as_of(date)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function hr_job_profile_missing(uuid, date), hr_job_profiles_incomplete(date),
  hr_worker_category_set(text, text, jsonb, date, boolean), hr_job_profile_category_set(text, text, date, boolean),
  employment_category_as_of(date) to core_app;
