-- HR-019, migration 0045: the people-side check rules run as live warnings in every Hire and Change Job dry run.
--
-- The assessment finds managers of one, teams with no manager, pay far from the midpoint, new hires above incumbents
-- and impossible dates after the fact. This runs the same checks on the proposed after-state of a hire or job change,
-- so the dry run can stop them being created:
-- * hr_people_rule holds one row per rule: the catalogue check it is (check_ref), the assessment check whose
--   thresholds it uses, the event types it applies to, its severity and its params. The rows come from
--   assessment/dryrun/rules.json through blueprint/core/policy/people_rules.sql, which migrate.sh loads on every run
--   (hr_load_people_rules), so a threshold changed in the assessment config changes the dry run with no code change.
-- * hr_people_warnings evaluates the rules for one plan. hr_event_plan (HR-002) is renamed hr_event_plan_base and
--   wrapped: the wrapper adds these warnings to the plan's own, so the dry run, the submit, the approver's task and
--   the event (which records the warning ids) all see them. A warning never writes anything and blocks only when
--   its rule's severity is 'error'.
-- * Submitting past a people-rule warning needs a reason (input.reason); the approved event records it with the ids.
-- * A rule that compares with data the signed-in person may not read (other people's pay, a date of birth) is not
--   evaluated for them: they get an info note naming someone who can see it, whenever the rule applies, whatever the
--   data says. Telling them "a pay rule fired" instead would let a repeated dry run binary-search the hidden figure.
--   For the same reason a rehire by someone who may not read the earlier employment is blocked whatever its dates,
--   and the team rules count on today, not the change's date, for a caller who may not read everyone they count.
--   Messages never carry another person's pay figure (they are copied to the approver's task); the figures key
--   carries it only for a reader who may see every row it was computed from. A hit seen on the approver's task still
--   says which side of the comparison the offer fell: one fact per submitted process, recorded, not repeatable.
-- Not a trigger on a core table and not a decision hook: the dry run is a read, so the rules run inside the plan.

-- ---------------------------------------------------------------------------------------------------------------
-- The rules.
create table hr_people_rule (
  rule_id text primary key check (rule_id ~ '^HR019-[A-Z0-9-]+$'),
  check_ref text not null check (check_ref ~ '^[A-Z]+-[0-9]+$'),
  assessment_check text check (assessment_check ~ '^ASM-[A-Z]+-[0-9]+$'),
  applies_to text[] not null check (cardinality(applies_to) > 0 and applies_to <@ array['hire', 'change_job']),
  severity text not null check (severity in ('info', 'warning', 'error')),
  params jsonb not null default '{}' check (jsonb_typeof(params) = 'object'),
  title text not null check (btrim(title) <> ''),
  why_it_matters text not null check (btrim(why_it_matters) <> ''),
  next_step text not null check (btrim(next_step) <> ''),
  enabled boolean not null default true);
comment on table hr_people_rule is 'HR-019: the people-side check rules the HR dry run evaluates, loaded from assessment/dryrun/rules.json by blueprint/core/policy/people_rules.sql (owner: HR, rules: assessment). No personal data.';
comment on column hr_people_rule.rule_id is 'Rule id, shown on each warning.';
comment on column hr_people_rule.check_ref is 'The check catalogue id (kb/library/assessment/checks.csv) the rule implements.';
comment on column hr_people_rule.assessment_check is 'The assessment check whose thresholds the rule uses, when the assessment runs the same check.';
comment on column hr_people_rule.applies_to is 'The HR events the rule runs on: hire, change_job.';
comment on column hr_people_rule.severity is 'info and warning never block; error blocks the submit.';
comment on column hr_people_rule.params is 'The thresholds, resolved from the assessment config or the catalogue by assessment/dryrun/build_rules_sql.py.';
comment on column hr_people_rule.title is 'What the rule finds, in plain words.';
comment on column hr_people_rule.why_it_matters is 'Why a hit matters, shown with the warning.';
comment on column hr_people_rule.next_step is 'What to do about a hit, shown with the warning.';
comment on column hr_people_rule.enabled is 'false switches the rule off; reloading the rules keeps it.';

alter table hr_people_rule enable row level security;
alter table hr_people_rule force row level security;
revoke all on hr_people_rule from public;
grant select on hr_people_rule to core_app;
create policy hr_people_rule_read on hr_people_rule for select to core_app using (core_person_id() is not null);

-- Replace every rule with the file's, keeping a rule's enabled switch. Owner only (migrate.sh).
create function hr_load_people_rules(p_rules jsonb) returns int
language plpgsql volatile security definer as $$
declare n int; off text[];
begin
  if jsonb_typeof(p_rules) <> 'array' then
    raise exception 'hr_load_people_rules: expected an array of rules' using errcode = 'invalid_parameter_value';
  end if;
  off := array(select rule_id from hr_people_rule where not enabled);
  delete from hr_people_rule;
  insert into hr_people_rule (rule_id, check_ref, assessment_check, applies_to, severity, params, title,
                              why_it_matters, next_step, enabled)
  select r ->> 'rule_id', r ->> 'check_ref', r ->> 'assessment_check',
         array(select jsonb_array_elements_text(r -> 'applies_to')), r ->> 'severity', coalesce(r -> 'params', '{}'),
         r ->> 'title', r ->> 'why_it_matters', r ->> 'next_step', not ((r ->> 'rule_id') = any (off))
  from jsonb_array_elements(p_rules) r;
  get diagnostics n = row_count;
  return n;
end $$;
comment on function hr_load_people_rules(jsonb) is 'HR-019: replace hr_people_rule with the rules of blueprint/core/policy/people_rules.sql, keeping switched-off rules off. Owner only.';

-- ---------------------------------------------------------------------------------------------------------------
-- Helpers.

-- The rule, when it is on for this event type; null otherwise.
create function hr_people_rule_on(p_rule text, p_type text) returns hr_people_rule
language sql stable security definer as $$
  select r from hr_people_rule r where r.rule_id = p_rule and r.enabled and p_type = any (r.applies_to)
$$;

-- One warning: HR-002's shape (rule_id, check_ref, severity, threshold, message) plus why it matters, what to do,
-- the assessment check and, for a reader allowed to see them, the figures behind it.
create function hr_people_hit(p_rule hr_people_rule, p_message text, p_figures jsonb default null) returns jsonb
language sql stable security definer as $$
  select jsonb_build_object('rule_id', p_rule.rule_id, 'check_ref', p_rule.check_ref, 'severity', p_rule.severity,
                            'threshold', p_rule.params, 'message', p_message, 'title', p_rule.title,
                            'why_it_matters', p_rule.why_it_matters, 'next_step', p_rule.next_step,
                            'assessment_check', p_rule.assessment_check, 'source', 'HR-019')
         || case when p_figures is not null then jsonb_build_object('figures', p_figures) else '{}' end
$$;

-- People in post on a date who report to a manager: current assignments on the date, employment not ended by then.
create function hr_people_span(p_manager uuid, p_on date, p_exclude uuid) returns int
language sql stable security definer as $$
  select count(distinct a.employment_id)::int
  from assignment a join employment e on e.id = a.employment_id
  where a.manager_employment_id = p_manager and a.valid_during @> p_on and upper_inf(a.recorded_during)
    and a.employment_id is distinct from p_exclude and a.employment_id <> p_manager
    and (e.termination_date is null or e.termination_date >= p_on)
$$;

-- The date the team rules count people on. Counting on the change's own date uses other people's future leaving
-- dates and planned moves, so a caller who may not read every employment that has reported to these managers or sat
-- in these teams (any date) counts on today instead: moving the date then changes nothing they see.
create function hr_people_on(p_on date, p_mgrs uuid[], p_orgs uuid[]) returns date
language sql stable security definer as $$
  select case when exists (
    select 1 from assignment a
    where upper_inf(a.recorded_during)
      and (a.manager_employment_id = any (coalesce(p_mgrs, '{}')) or a.supervisory_org_id = any (coalesce(p_orgs, '{}')))
      and not core_can_employment_read(a.employment_id, 'employment')) then current_date else p_on end
$$;

-- Who can see what the signed-in person cannot: someone holding a role with a grant on that class for everyone
-- (scope all), HR partners first, never the requester or the subject; 'HR' when nobody does.
create function hr_people_who_can_see(p_class text, p_exclude uuid[]) returns text
language sql stable security definer as $$
  select coalesce((
    select p.preferred_name || ' (' || p.public_id || ', ' || replace(ra.role_code, '_', ' ') || ')'
    from role_assignment ra
    join role_class_grant g on g.role_code = ra.role_code and g.class = p_class
    cross join lateral approver_holder(ra.position_id, current_date) h
    join person p on p.id = h.person_id
    where ra.scope = 'all' and ra.valid_during @> current_date and h.status = 'active'
      and not (h.person_id = any (coalesce(p_exclude, '{}')))
    order by ra.role_code <> 'hr_partner', p.public_id
    limit 1), 'HR')
$$;

-- A rule that would read data the signed-in person may not see is not evaluated for them: they get this note
-- whenever the rule applies, whatever the data says, so repeating a dry run with other figures or dates tells them
-- nothing (no oracle). Severity info: it neither blocks nor needs a reason. The person named sees the result.
create function hr_people_withheld(p_rule hr_people_rule, p_class text, p_exclude uuid[]) returns jsonb
language sql stable security definer as $$
  select jsonb_build_object('rule_id', p_rule.rule_id, 'check_ref', p_rule.check_ref, 'severity', 'info',
                            'threshold', p_rule.params, 'withheld', true, 'title', p_rule.title,
                            'message', 'Check ' || p_rule.check_ref || ' compares with data you cannot see, so it is not shown here. '
                                       || hr_people_who_can_see(p_class, p_exclude) || ' can see it and should check it.',
                            'why_it_matters', p_rule.why_it_matters, 'next_step', p_rule.next_step,
                            'assessment_check', p_rule.assessment_check, 'source', 'HR-019')
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- The rules, evaluated on a plan's after-state. Writes nothing.
create function hr_people_warnings(p_type text, p_input jsonb, p_initiator uuid, p_plan jsonb) returns jsonb
language plpgsql stable security definer as $$
declare
  inp jsonb := coalesce(p_input, '{}');
  d date := (p_plan ->> 'effective_date')::date;
  aft jsonb := p_plan -> 'after'; bef jsonb := p_plan -> 'before';
  e_id uuid := (p_plan -> 'person' ->> 'employment_id')::uuid;
  per_id uuid := (p_plan -> 'person' ->> 'person_id')::uuid;
  n_org uuid := (aft ->> 'supervisory_org_id')::uuid; o_org uuid := (bef ->> 'supervisory_org_id')::uuid;
  n_pos uuid := (aft ->> 'position_id')::uuid; o_pos uuid := (bef ->> 'position_id')::uuid;
  n_job uuid := (aft ->> 'job_profile_id')::uuid; o_job uuid := (bef ->> 'job_profile_id')::uuid;
  n_fte numeric := coalesce((aft ->> 'fte')::numeric, 1.0);
  pay jsonb := p_plan -> 'pay';
  moving boolean; cur assignment; old_mgr uuid; new_mgr uuid; span int; r hr_people_rule;
  out jsonb := '[]'; team text; o_team text; job text; missing text[]; total int; vacant int; vacant_before int; mgr_pay record;
  med numeric; n_inc int; unseen boolean; dob date; dup record; prev record; excl uuid[];
  amt numeric; ccy text; freq text; grade text; cr numeric; dv date;
begin
  if d is null or p_type not in ('hire', 'change_job') then
    return out;
  end if;
  moving := p_type = 'hire' or n_org is distinct from o_org;
  team := (select name from org_unit where id = n_org);
  o_team := (select name from org_unit where id = o_org);
  excl := array_remove(array[p_initiator, per_id], null);
  if p_type = 'change_job' then
    select * into cur from assignment x
    where x.employment_id = e_id and x.valid_during @> d and upper_inf(x.recorded_during);
    old_mgr := cur.manager_employment_id;
  end if;
  -- The manager after the change, as HR-002's apply sets it: the team's manager for a hire or a move, else unchanged.
  if moving then
    select h.employment_id into new_mgr from hr_org_manager(n_org, d, e_id) h;
  else
    new_mgr := old_mgr;
  end if;

  -- The team rules count people on dv: the change's date, or today for a caller who may not read them all.
  dv := hr_people_on(d, array_remove(array[new_mgr, old_mgr], null),
                     array_remove(array[o_org, (select supervisory_org_id from position where id = o_pos)], null));

  -- ORG-01: spans.
  if new_mgr is not null and new_mgr is distinct from old_mgr then
    span := hr_people_span(new_mgr, dv, e_id) + 1;
    r := hr_people_rule_on('HR019-ORG01-MANAGER-OF-ONE', p_type);
    if r.rule_id is not null and span = (r.params ->> 'span')::numeric then
      out := out || hr_people_hit(r, 'The manager of ' || coalesce(team, 'the new team')
                                            || ' would have one direct report: this person.');
    end if;
    r := hr_people_rule_on('HR019-ORG01-WIDE-SPAN', p_type);
    if r.rule_id is not null and span > (r.params ->> 'max_span')::numeric then
      out := out || hr_people_hit(r, 'The manager of ' || coalesce(team, 'the new team') || ' would have ' || span
                                            || ' direct reports, more than ' || (r.params ->> 'max_span') || '.');
    end if;
  end if;
  if old_mgr is not null and old_mgr is distinct from new_mgr then
    r := hr_people_rule_on('HR019-ORG01-MANAGER-OF-ONE', p_type);
    if r.rule_id is not null and hr_people_span(old_mgr, dv, e_id) = (r.params ->> 'span')::numeric then
      out := out || hr_people_hit(r, 'The manager of ' || coalesce(o_team, 'the old team')
                                            || ' would be left with one direct report.');
    end if;
  end if;

  -- ORG-03: a team with no manager of its own; a team left with nobody in it.
  if moving and n_org is not null then
    r := hr_people_rule_on('HR019-ORG03-NO-MANAGER', p_type);
    if r.rule_id is not null and not exists (
         select 1 from org_unit o
         where o.id = n_org and (o.manager_position_id = n_pos
                or exists (select 1 from approver_holder(o.manager_position_id, d) h
                           where h.status in ('active', 'on_leave') and h.employment_id is distinct from e_id))) then
      out := out || hr_people_hit(r, coalesce(team, 'The new team') || ' has no manager in its own manager seat on '
                                            || d || ': approvals for its people go to the manager above.');
    end if;
  end if;
  if p_type = 'change_job' and o_org is not null and n_org is distinct from o_org then
    r := hr_people_rule_on('HR019-ORG03-TEAM-LEFT-EMPTY', p_type);
    if r.rule_id is not null and not exists (
         select 1 from assignment x join employment e on e.id = x.employment_id
         where x.supervisory_org_id = o_org and x.valid_during @> dv and upper_inf(x.recorded_during)
           and x.employment_id <> e_id and (e.termination_date is null or e.termination_date >= dv)) then
      out := out || hr_people_hit(r, coalesce(o_team, 'The old team') || ' would have nobody in it after the move.');
    end if;
  end if;

  -- ORG-05: the manager seat vacated; the old team's vacancy share.
  if p_type = 'change_job' and o_pos is not null and n_pos is distinct from o_pos then
    r := hr_people_rule_on('HR019-ORG05-MANAGER-SEAT-VACATED', p_type);
    if r.rule_id is not null and exists (select 1 from org_unit o where o.manager_position_id = o_pos) then
      out := out || hr_people_hit(r, 'This person holds the manager seat of '
        || (select string_agg(o.name, ', ' order by o.name) from org_unit o where o.manager_position_id = o_pos)
        || '; after the move it would be empty.');
    end if;
    r := hr_people_rule_on('HR019-ORG05-VACANCY-LOAD', p_type);
    if r.rule_id is not null then
      -- Before: posts with nobody in them on the date. After: the person's old post is empty and the new one is not.
      select count(*)::int,
             count(*) filter (where not exists (
               select 1 from assignment x where x.position_id = p.id and x.valid_during @> dv
               and upper_inf(x.recorded_during)))::int,
             count(*) filter (where p.id is distinct from n_pos and not exists (
               select 1 from assignment x where x.position_id = p.id and x.valid_during @> dv
               and upper_inf(x.recorded_during) and x.employment_id is distinct from e_id))::int
        into total, vacant_before, vacant
      from position p
      where p.supervisory_org_id = (select supervisory_org_id from position where id = o_pos)
        and p.valid_during @> dv and p.status <> 'closed';
      if total > 0 and vacant > vacant_before
         and vacant::numeric / total > (r.params ->> 'max_vacancy_share')::numeric then
        out := out || hr_people_hit(r, vacant || ' of ' || total || ' positions in '
          || coalesce((select o.name from org_unit o join position p on p.supervisory_org_id = o.id
                       where p.id = o_pos), 'the old team')
          || ' would be vacant after the move (' || round(100.0 * vacant / total) || '%, above '
          || round(100 * (r.params ->> 'max_vacancy_share')::numeric) || '%).');
      end if;
    end if;
  end if;

  -- JA-01: the job profile is complete (HR-017's list of what a profile needs).
  if n_job is not null and (p_type = 'hire' or n_job is distinct from o_job) then
    r := hr_people_rule_on('HR019-JA01-PROFILE-INCOMPLETE', p_type);
    missing := hr_job_profile_missing(n_job, d);
    if r.rule_id is not null and cardinality(missing) > 0 then
      job := (select title from job_profile where id = n_job);
      out := out || hr_people_hit(r, 'Job ' || coalesce(job, '?') || ' has no ' || array_to_string(missing, ', ') || '.');
    end if;
  end if;

  -- Pay rules: only when pay is set, and only on what changes (new pay, a new job or a new manager).
  amt := (pay ->> 'amount')::numeric; ccy := pay ->> 'currency'; freq := pay ->> 'frequency'; grade := pay ->> 'grade';
  if amt is not null then
    -- RW-03: compa-ratio of the full-time pay against the grade midpoint (only when the plan found the grade
    -- comparable: same currency and frequency). Full-time, as the RW-04 rules, so a part-timer is not "below range".
    cr := case when pay ->> 'compa_ratio' is not null and n_fte > 0
               then round(amt / n_fte / (pay ->> 'mid')::numeric, 3) end;
    r := hr_people_rule_on('HR019-RW03-COMPA-RATIO', p_type);
    if r.rule_id is not null and cr is not null and ((pay ->> 'changing')::boolean or n_job is distinct from o_job)
       and (cr < (r.params ->> 'min_compa')::numeric or cr > (r.params ->> 'max_compa')::numeric) then
      out := out || hr_people_hit(r, 'Pay would be at compa-ratio ' || cr || ' of grade ' || grade || ', '
        || case when cr < (r.params ->> 'min_compa')::numeric then 'below ' || (r.params ->> 'min_compa')
                else 'above ' || (r.params ->> 'max_compa') end || '.');
    end if;

    -- RW-04: a new hire above the median of longer-serving people in the same job and grade (as the assessment's
    -- new_hire_premium: at least two of them, hired before the recent_years window).
    r := hr_people_rule_on('HR019-RW04-ABOVE-INCUMBENTS', p_type);
    if r.rule_id is not null and p_type = 'hire' then
      -- Withheld when the caller may not read the pay of anyone who has held the job, on any date: deciding it on the
      -- filtered incumbents would let the date or currency of a dry run probe their hire dates and pay currency.
      unseen := exists (select 1 from assignment x where x.job_profile_id = n_job and upper_inf(x.recorded_during)
                          and not core_can_employment_read(x.employment_id, 'compensation'));
      select percentile_cont(0.5) within group (order by c.amount / nullif(x.fte, 0)), count(*)::int
        into med, n_inc
      from assignment x
      join employment e on e.id = x.employment_id
      join compensation c on c.employment_id = x.employment_id and c.component = 'base'
        and c.valid_during @> d and upper_inf(c.recorded_during)
      where x.job_profile_id = n_job and x.valid_during @> d and upper_inf(x.recorded_during)
        and (e.termination_date is null or e.termination_date >= d)
        and e.hire_date < (d - make_interval(years => (r.params ->> 'recent_years')::int))::date
        and c.currency = ccy and c.frequency = freq and c.pay_grade is not distinct from grade;
      if unseen then
        out := out || hr_people_withheld(r, 'compensation', excl);
      elsif n_inc >= 2 and amt / nullif(n_fte, 0) > med then
        out := out || hr_people_hit(r, 'The offer is above the median full-time base pay of longer-serving people in the same job and grade (hired more than '
                                       || (r.params ->> 'recent_years') || ' years ago).',
                                    jsonb_build_object('incumbents', n_inc, 'median_fte_pay', round(med, 2), 'currency', ccy,
                                                       'frequency', freq));
      end if;
    end if;
  end if;
  -- RW-04: paid at or above the manager after the change (full-time equivalent, same currency and frequency).
  r := hr_people_rule_on('HR019-RW04-PAY-INVERSION', p_type);
  if r.rule_id is not null and pay is not null and new_mgr is not null
     and ((pay ->> 'changing')::boolean or new_mgr is distinct from old_mgr) then
    if not core_can_employment_read(new_mgr, 'compensation') then
      out := out || hr_people_withheld(r, 'compensation', excl);
    else
      select c.amount / nullif(x.fte, 0) as fte_pay into mgr_pay
      from compensation c
      join assignment x on x.employment_id = c.employment_id and x.valid_during @> d and upper_inf(x.recorded_during)
      where c.employment_id = new_mgr and c.component = 'base' and c.valid_during @> d and upper_inf(c.recorded_during)
        and c.currency = pay ->> 'currency' and c.frequency = pay ->> 'frequency';
      if mgr_pay.fte_pay is not null and (pay ->> 'amount')::numeric / nullif(n_fte, 0) >= mgr_pay.fte_pay then
        out := out || hr_people_hit(r, 'Full-time pay would be at or above the full-time pay of the manager of '
                                       || coalesce(team, o_team, 'the team') || '.',
                                    jsonb_build_object('manager_fte_pay', round(mgr_pay.fte_pay, 2),
                                                       'currency', pay ->> 'currency', 'frequency', pay ->> 'frequency'));
      end if;
    end if;
  end if;

  -- DQ-01: impossible dates and duplicates (a hire).
  if p_type = 'hire' and per_id is not null then
    r := hr_people_rule_on('HR019-DQ01-OVERLAPS-EARLIER-EMPLOYMENT', p_type);
    -- A blocking error stops impossible data. Whether it fires depends on the earlier employment's end date, so for a
    -- caller who may not read it the rehire is blocked whatever the date (else bisecting the hire date finds the end
    -- date): someone who can see it makes the hire.
    if r.rule_id is not null and not core_can_read(per_id, 'employment') then
      if exists (select 1 from employment e where e.person_id = per_id and e.status = 'terminated') then
        out := out || hr_people_hit(r, 'This is a rehire, and its dates must be checked against the earlier employment, '
                                       || 'which you cannot see. ' || hr_people_who_can_see('employment', excl)
                                       || ' can see it and should make the hire.');
      end if;
    elsif r.rule_id is not null then
      select e.worker_number, e.termination_date into prev from employment e
      where e.person_id = per_id and e.status = 'terminated' and e.termination_date >= d
      order by e.termination_date desc limit 1;
      if prev.termination_date is not null then
        out := out || hr_people_hit(r, 'The earlier employment ' || coalesce(prev.worker_number, '') || ' ends on '
                                       || prev.termination_date || ', on or after the hire date ' || d || '.');
      end if;
    end if;
    r := hr_people_rule_on('HR019-DQ01-AGE-AT-HIRE', p_type);
    if r.rule_id is not null and not core_can_read(per_id, 'statutory') then
      out := out || hr_people_withheld(r, 'statutory', excl);
    elsif r.rule_id is not null then
      select s.date_of_birth into dob from person_statutory s where s.person_id = per_id;
      -- The message is copied to the approver's task, so it says what to check, not the person's age.
      if dob is not null and extract(year from age(d, dob)) < (r.params ->> 'min_age_at_hire')::numeric then
        out := out || hr_people_hit(r, 'The date of birth on file needs checking against the hire date before the start.',
                                    jsonb_build_object('min_age_at_hire', r.params -> 'min_age_at_hire'));
      end if;
    end if;
  end if;
  if p_type = 'hire' and per_id is null then
    r := hr_people_rule_on('HR019-DQ01-POSSIBLE-DUPLICATE', p_type);
    if r.rule_id is not null then
      select p.id, p.public_id into dup from person p
      where lower(btrim(p.legal_name ->> 'given')) = lower(btrim(inp -> 'person' ->> 'given'))
        and lower(btrim(p.legal_name ->> 'family')) = lower(btrim(inp -> 'person' ->> 'family'))
      order by p.public_id limit 1;
      if dup.id is not null then
        out := out || hr_people_hit(r, 'Someone with the same name is already on file'
          || case when core_can_read(dup.id, 'internal') then ' (' || dup.public_id || ')' else '' end || '.');
      end if;
    end if;
  end if;
  return out;
end $$;
comment on function hr_people_warnings(text, jsonb, uuid, jsonb) is 'HR-019: the people-side rules (hr_people_rule) evaluated on the after-state of an HR-002 plan. Writes nothing. Pay figures of other people appear only under figures, and only for a reader who may see them.';

-- ---------------------------------------------------------------------------------------------------------------
-- The hook: every plan (dry run, submit and apply) carries the rules' warnings.
alter function hr_event_plan(text, jsonb, uuid, boolean) rename to hr_event_plan_base;
comment on function hr_event_plan_base(text, jsonb, uuid, boolean) is 'HR-002: the plan of a hire or job change with its own checks. HR-019 wraps it as hr_event_plan.';

create function hr_event_plan(p_type text, p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language plpgsql stable security definer as $$
declare plan jsonb; extra jsonb; warns jsonb; ids text;
begin
  plan := hr_event_plan_base(p_type, p_input, p_initiator, p_check_access);
  extra := hr_people_warnings(p_type, p_input, p_initiator, plan);
  if jsonb_array_length(extra) = 0 then
    return plan;
  end if;
  warns := (plan -> 'warnings') || extra;
  ids := (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info');
  return plan || jsonb_build_object(
    'warnings', warns,
    'blocked', exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' = 'error'),
    'summary', case when ids is null then plan ->> 'summary'
                    else regexp_replace(plan ->> 'summary', '(\. Warnings: [A-Z0-9, -]+)?\.$', '') || '. Warnings: ' || ids || '.' end);
end $$;
comment on function hr_event_plan(text, jsonb, uuid, boolean) is 'HR-019: HR-002''s plan (hr_event_plan_base) with the people-side rule warnings added. Writes nothing.';

-- Submitting past a people-rule warning needs a reason; the approved event records it (reason) with the warning ids.
alter function hr_event(text, jsonb, boolean, text) rename to hr_event_submit;
revoke execute on function hr_event_submit(text, jsonb, boolean, text) from core_app;
comment on function hr_event_submit(text, jsonb, boolean, text) is 'HR-002: the dry run and submit of a hire or job change. Called through hr_event (HR-019).';

create function hr_event(p_type text, p_input jsonb, p_dry_run boolean default true, p_idempotency_key text default null)
returns jsonb language plpgsql volatile security definer as $$
declare plan jsonb; ids text;
begin
  -- Not for an agent (hr_event_submit refuses it as human_only) and not for a replay of a key already used (it returns
  -- the first submission, whatever the rules say now).
  if not coalesce(p_dry_run, true) and core_person_id() is not null and core_via_agent() is null
     and not exists (select 1 from hr_event_request q where q.initiator_person_id = core_person_id()
                     and q.idempotency_key = p_idempotency_key) then
    plan := hr_event_plan(p_type, p_input, core_person_id(), true);
    ids := (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(plan -> 'warnings') w
            where w ->> 'source' = 'HR-019' and w ->> 'severity' = 'warning');
    if ids is not null and not (plan ->> 'blocked')::boolean and coalesce(btrim(p_input ->> 'reason'), '') = '' then
      raise exception 'hr_event: give a reason (input.reason) to submit past the warnings %', ids
        using errcode = 'check_violation';
    end if;
  end if;
  return hr_event_submit(p_type, p_input, p_dry_run, p_idempotency_key);
end $$;
comment on function hr_event(text, jsonb, boolean, text) is
  'HR-002: hire or change_job. dry_run (default true) returns the diff, route and warnings (HR-019 adds the people-side rules) and writes nothing; dry_run false submits it for approval and needs a reason when a people-side rule warns. The same idempotency key returns the first submission.';

do $$ declare f text; begin
  foreach f in array array['hr_load_people_rules(jsonb)', 'hr_people_rule_on(text, text)',
                           'hr_people_hit(hr_people_rule, text, jsonb)', 'hr_people_span(uuid, date, uuid)', 'hr_people_on(date, uuid[], uuid[])',
                           'hr_people_who_can_see(text, uuid[])', 'hr_people_withheld(hr_people_rule, text, uuid[])', 'hr_people_warnings(text, jsonb, uuid, jsonb)',
                           'hr_event_plan(text, jsonb, uuid, boolean)', 'hr_event(text, jsonb, boolean, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function hr_event(text, jsonb, boolean, text) to core_app;
