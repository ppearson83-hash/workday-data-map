-- 0066: pay in an inbox task is shown only to a reader of that pay, and each showing is a logged read (HR-033).
--
-- The tasks of a pay change, a one-time payment, a pay correction, and a hire or job change that sets pay carry the
-- amounts (summary, diff, context with the grade and HR-019 figures, and the request itself for the requester's own
-- to-dos). inbox_my_tasks() returned them to anyone who may decide the task: the assignee, a role holder, or a
-- delegate, with no compensation grant needed and nothing logged (the core review of #473, round 3). Merit tasks carry
-- no amounts since 0063. Now inbox_my_tasks():
--
-- * shows such a task in full only to a caller who may read the worker's compensation, and logs that read (SEC-008):
--   for an existing employment, core_note_read_employment; for a hire (no employment yet), a compensation grant over
--   the org of the position;
-- * otherwise shows the task with its pay hidden: a summary that says so, the pay lines of the diff without values,
--   no context panel and no request. The caller may still decide it, or send it back.
--
-- Other columns and tasks are unchanged. bp_task itself is read only by the assignee and the initiator (0009), who are
-- the people the route chose, and core_app reads pay through the logged views; the inbox is how a delegate or role
-- holder sees a task.

create function hr_task_carries_pay(i bp_instance) returns boolean language sql stable security definer as $$
  select i.bp_type in ('request_compensation_change', 'request_one_time_payment', 'pay_correction', 'compensation_review')
      or (i.bp_type in ('hire', 'change_job') and coalesce(jsonb_typeof(i.input -> 'request' -> 'pay'), '') = 'object')
$$;
comment on function hr_task_carries_pay(bp_instance) is 'HR-033: whether a process decides pay (pay changes, payments, pay corrections, merit cycles, a hire or job change that sets pay): its tasks show pay only to a reader of it, and its pay steps are decided only by one.';

-- A compensation grant over an org (for a hire, whose employment does not exist yet).
create function hr_reads_pay_in_org(p_org uuid) returns boolean language plpgsql stable security definer as $$
begin
  if p_org is null then
    return false;
  end if;
  if core_reads_all('compensation') then
    return true;
  end if;
  if core_walled_class('compensation') and core_agent_session() then
    return false;
  end if;
  return exists (select 1 from core_my_grants() g
                 where g.class = 'compensation'
                   and ((g.scope = 'org' and g.org_unit_id = p_org)
                        or (g.scope = 'org_subtree' and exists (select 1 from org_closure c
                                                                 where c.ancestor_id = g.org_unit_id and c.descendant_id = p_org))));
end $$;
comment on function hr_reads_pay_in_org(uuid) is 'HR-033: true when the caller holds a compensation grant covering the org (scope all, or org or org_subtree over it).';

-- May the caller see the pay in this process's tasks? Logs the read when they may and the worker exists.
create function hr_task_pay_shown(i bp_instance) returns boolean language plpgsql volatile security definer as $$
declare emp uuid;
begin
  if not hr_task_carries_pay(i) then
    return true;
  end if;
  if i.bp_type = 'hire' then
    if not hr_reads_pay_in_org((select p.supervisory_org_id from "position" p
                                where p.id::text = i.input -> 'request' ->> 'position_id')) then
      return false;
    end if;
    -- A rehire or a person created ahead of the hire: log the read against them (a new person has no row yet).
    begin
      perform core_log.core_note_read((i.input -> 'request' -> 'person' ->> 'person_id')::uuid, 'compensation');
    exception when invalid_text_representation then
      null;
    end;
    return true;
  end if;
  -- A merit cycle: a reader of every changed line's pay, each read logged (its tasks carry no amounts, but deciding
  -- its pay review decides them).
  if i.bp_type = 'compensation_review' then
    if exists (select 1 from merit_line l join merit_cycle c on c.id = l.cycle_id
               where c.bp_instance_id = i.id and l.proposed_amount is not null
                 and not core_can_employment_read(l.employment_id, 'compensation')) then
      return false;
    end if;
    return not exists (select 1 from merit_line l join merit_cycle c on c.id = l.cycle_id
                       where c.bp_instance_id = i.id and l.proposed_amount is not null
                         and not core_log.core_note_read_employment(l.employment_id, 'compensation'));
  end if;
  begin
    emp := (i.input -> 'request' ->> 'employment_id')::uuid;
  exception when invalid_text_representation then
    emp := null;
  end;
  if emp is null or not core_can_employment_read(emp, 'compensation') then
    return false;
  end if;
  return core_log.core_note_read_employment(emp, 'compensation');
end $$;
comment on function hr_task_pay_shown(bp_instance) is
  'HR-033: whether the caller may see the pay in the process''s inbox tasks; true for processes without pay. A shown read of a worker''s pay is logged (SEC-008).';

create or replace function inbox_my_tasks()
returns table (task_id uuid, bp_instance_id uuid, bp_type text, step_key text, step_type text, summary text,
               diff jsonb, context jsonb, waiting_on text, owning_role text, assignee_person_id uuid,
               on_behalf_of uuid, delegation_id bigint, initiator_person_id uuid, created_at timestamptz,
               due_at timestamptz, decided_so_far jsonb, requester_written boolean, input jsonb)
language plpgsql volatile security definer as $$
declare me uuid := core_person_id();
begin
  if me is null then
    raise exception 'inbox_my_tasks: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  return query
  with mine as materialized (
    select t, i, a.on_behalf_of, a.delegation_id
    from bp_task t
    join bp_instance i on i.id = t.bp_instance_id
    cross join lateral inbox_access(t.id, me) a
    where t.status = 'open' and i.status in ('draft', 'in_progress') and a.allowed),
  shown as materialized (
    -- Once per process, so one listing logs one read per worker.
    select (s.x).id, hr_task_pay_shown(s.x) as ok from (select distinct on ((m.i).id) m.i as x from mine m) s)
  select (m.t).id, (m.t).bp_instance_id, (m.i).bp_type, (m.t).step_key, (m.t).step_type,
         case when s.ok then
           coalesce((m.t).summary,
                    case when (m.i).bp_type = 'leave_request' then
                      (select format('%s: %s to %s (%s days)', pr.preferred_name, r.start_date, r.end_date, r.days)
                       from leave_request r join person pr on pr.id = r.requester_person_id where r.bp_task_id = (m.t).id) end,
                    (m.i).bp_type || ': ' || (m.t).step_key)
         else replace((m.i).bp_type, '_', ' ') || ': ' || (m.t).step_key
              || coalesce(' for ' || (select p.preferred_name || ' (' || p.public_id || ')' from employment e join person p on p.id = e.person_id
                                      where e.id::text = (m.i).input -> 'request' ->> 'employment_id'),
                          ' for ' || nullif(btrim(concat_ws(' ', (m.i).input -> 'request' -> 'person' ->> 'given',
                                                            (m.i).input -> 'request' -> 'person' ->> 'family')), ''), '')
              || case when (m.i).bp_type = 'compensation_review'
                      then '. Pay details are hidden: you may not read the pay of everyone in this cycle.'
                      else '. Pay details are hidden: you may not read this worker''s pay.' end
              || ' Decide only if you need no figures, or send it back.' end,
         case when s.ok then
           coalesce((m.t).diff, case when (m.i).bp_type = 'leave_request' then
                      (select jsonb_build_array(jsonb_build_object('field', 'leave', 'before', null,
                                'after', format('%s to %s', r.start_date, r.end_date)))
                       from leave_request r where r.bp_task_id = (m.t).id) end)
         -- An allowlist: the job fields stay; any other line (pay, or anything a later step adds) loses its values.
         else (select coalesce(jsonb_agg(case when x ->> 'field' in ('job_profile', 'position', 'supervisory_org', 'location',
                                                                     'fte', 'time_type', 'effective_date', 'manager',
                                                                     'worker_type', 'event')
                                              then x
                                              else jsonb_build_object('field', x ->> 'field', 'label', x ->> 'label',
                                                                      'before', null, 'after', 'hidden', 'hidden', true) end), '[]')
               from jsonb_array_elements(coalesce((m.t).diff, '[]')) x) end,
         case when s.ok then (m.t).context end,
         coalesce((m.t).waiting_on, 'approver'), coalesce((m.t).owning_role, (m.t).assignee_role),
         (m.t).assignee_person_id, m.on_behalf_of, m.delegation_id, (m.i).initiator_person_id, (m.t).created_at, (m.t).due_at,
         (select coalesce(jsonb_agg(jsonb_build_object('step_key', d.step_key, 'decision', d.status,
                                                        'decided_by', d.decided_by,
                                                        'decided_for', d.on_behalf_of_person_id,
                                                        'decided_at', d.decided_at) order by d.decided_at), '[]')
          from bp_task d where d.bp_instance_id = (m.t).bp_instance_id and d.decided_at is not null),
         (m.t).requester_written, case when (m.t).requester_written and s.ok then (m.i).input end
  from mine m join shown s on s.id = (m.i).id
  order by (m.t).due_at nulls last, (m.t).created_at;
end $$;
comment on function inbox_my_tasks() is
  'HR-003 and HR-033: open tasks the signed-in person may decide (assigned, by role, or delegated to them today), with summary, diff, context panel and the decisions taken so far. Pay in a task shows only to a reader of that pay, logged (SEC-008); otherwise it is hidden.';

-- Every pay review is decided only by someone who may read the pay: on a process that carries pay, any approval or
-- review step other than the manager's (pay_review for a pay change, payment or pay correction, grade_review for a
-- hire or job change that sets pay, and any HR step a later process adds), whoever decides it and whatever the
-- decision. A delegate without the grant may decide the manager step whose pay they cannot see; the pay review and
-- the pay guards still follow.
create function hr_pay_review_decider_check() returns trigger language plpgsql security definer as $$
declare i bp_instance;
begin
  -- Any decision (a to-do is marked done, not decided), whatever the step's type, except the manager's. The exemption
  -- is by step key: every HR process names its line manager's step manager_approval, and no HR step may take that name.
  if new.status is not distinct from old.status or new.status not in ('approved', 'denied', 'sent_back')
     or new.step_key = 'manager_approval' then
    return new;
  end if;
  select * into i from bp_instance where id = new.bp_instance_id;
  if hr_task_carries_pay(i) and not hr_task_pay_shown(i) then
    raise exception 'pay review: only someone who may read this worker''s pay can decide it' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger bp_task_pay_review_decider before update of status on bp_task
  for each row execute function hr_pay_review_decider_check();

-- Whether a person (not the caller) holds a compensation grant over any of the orgs: a role with the class granted,
-- scoped to them. Segment grants (0040) are not counted, so this fails closed.
create function hr_person_reads_pay(p_person uuid, p_orgs uuid[]) returns boolean language sql stable security definer as $$
  select exists (
    select 1 from role_assignment ra
    join "position" ps on ps.id = ra.position_id
    join assignment a on a.position_id = ra.position_id and a.valid_during @> current_date and upper_inf(a.recorded_during)
    join employment e on e.id = a.employment_id and e.status in ('active', 'on_leave')
    where e.person_id = p_person and ra.valid_during @> current_date
      and exists (select 1 from role_class_grant g where g.role_code = ra.role_code and g.class = 'compensation')
      and case ra.scope
            when 'all' then true
            when 'org' then coalesce(ra.org_unit_id, ps.supervisory_org_id) = any (p_orgs)
            when 'org_subtree' then exists (select 1 from org_closure c where c.ancestor_id = coalesce(ra.org_unit_id, ps.supervisory_org_id)
                                                                        and c.descendant_id = any (p_orgs))
            else false end)
$$;
comment on function hr_person_reads_pay(uuid, uuid[]) is 'HR-033: whether a person holds a compensation grant over any of the orgs (roles only; segment grants not counted).';

-- 0065's reassignment rule, plus: a leaver's pay review step goes only to someone who may read the pay.
create or replace function hr_task_take_refusal(p_task uuid, p_person uuid) returns text
language plpgsql stable security definer as $$
declare t bp_task; i bp_instance; c uuid; orgs uuid[];
begin
  select * into t from bp_task where id = p_task;
  select * into i from bp_instance where id = t.bp_instance_id;
  if p_person is null then
    return 'nobody';
  end if;
  if p_person = i.initiator_person_id or p_person is not distinct from inbox_subject_person(i.id) then
    return 'the requester or the person it is about';
  end if;
  if not hr_person_employed(p_person) then
    return 'not working here today';
  end if;
  if exists (select 1 from bp_task x where x.bp_instance_id = i.id and x.id <> t.id and x.step_type in ('approval', 'review')
             and ((x.status = 'open' and x.assignee_person_id = p_person)
                  or (x.status = 'approved' and p_person in (x.decided_by, x.on_behalf_of_person_id)))) then
    return 'holds or decided another step of the process';
  end if;
  if i.bp_type = 'compensation_review' then
    select m.id into c from merit_cycle m where m.bp_instance_id = i.id;
    if c is not null and merit_decider_in_cycle(c, p_person, null) then
      return 'the merit cycle changes their own pay';
    end if;
  end if;
  if i.bp_type = 'pay_correction' then
    return hr_pay_fix_decider_refusal(i, p_person);
  end if;
  if i.bp_type = 'compensation_review' and t.step_key <> 'manager_approval' then
    if exists (select 1 from merit_line l join merit_cycle m on m.id = l.cycle_id join employment e on e.id = l.employment_id
               where m.bp_instance_id = i.id and l.proposed_amount is not null
                 and not hr_person_reads_pay(p_person, array(select core_person_orgs(e.person_id)))) then
      return 'may not read the pay of everyone in the cycle';
    end if;
    return null;
  end if;
  if hr_task_carries_pay(i) and t.step_key <> 'manager_approval' then
    orgs := case when i.bp_type = 'hire'
                 then array(select p.supervisory_org_id from "position" p where p.id::text = i.input -> 'request' ->> 'position_id')
                 else array(select core_person_orgs(inbox_subject_person(i.id))) end;
    if not hr_person_reads_pay(p_person, orgs) then
      return 'may not read this worker''s pay';
    end if;
  end if;
  return null;
end $$;

-- A pay step nobody can decide is refused up front: the plan of a change that carries pay (hr_event_plan, 0045's
-- wrapper) gets an error when an HR step of its route goes to someone with no compensation grant over the worker,
-- such as the HR owner when no HR partner reaches them. The submit is then blocked with a message saying why, rather
-- than leaving a task that waits forever, and a change carried over at cutover (0062) is re-raised, not loaded.
create or replace function hr_event_plan(p_type text, p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language plpgsql stable security definer as $$
declare plan jsonb; extra jsonb; warns jsonb; ids text; orgs uuid[]; who text;
begin
  plan := hr_event_plan_base(p_type, p_input, p_initiator, p_check_access);
  extra := hr_people_warnings(p_type, p_input, p_initiator, plan);
  if p_type in ('request_compensation_change', 'request_one_time_payment')
     or (p_type in ('hire', 'change_job') and coalesce(jsonb_typeof(p_input -> 'pay'), '') = 'object') then
    orgs := case when p_type = 'hire'
                 then array(select x.supervisory_org_id from "position" x where x.id::text = p_input ->> 'position_id')
                 else array(select core_person_orgs(e.person_id) from employment e where e.id::text = p_input ->> 'employment_id') end;
    select string_agg(distinct r ->> 'step_key', ', ') into who
    from jsonb_array_elements(coalesce(plan -> 'route', '[]')) r
    where r ->> 'step_key' <> 'manager_approval' and r ->> 'type' in ('approval', 'review')
      and r ->> 'assignee_person_id' is not null
      and not hr_person_reads_pay((r ->> 'assignee_person_id')::uuid, orgs);
    if who is not null then
      extra := extra || jsonb_build_array(hr_rule('HR-033-NO-PAY-REVIEWER', null, 'error', null,
        format('Nobody who may read this worker''s pay can decide %s: it would go to someone with no compensation grant over '
               'them. Give an HR partner over the worker a role with that grant, then submit.', who)));
    end if;
  end if;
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
comment on function hr_event_plan(text, jsonb, uuid, boolean) is 'HR-019: HR-002''s plan (hr_event_plan_base) with the people-side rule warnings added, and (HR-033) an error when a pay step would go to someone who may not read the pay. Writes nothing.';

do $$ declare f text; begin
  foreach f in array array['hr_pay_review_decider_check()', 'hr_person_reads_pay(uuid, uuid[])', 'hr_task_take_refusal(uuid, uuid)',
                           'hr_task_carries_pay(bp_instance)', 'hr_reads_pay_in_org(uuid)', 'hr_task_pay_shown(bp_instance)',
                           'inbox_my_tasks()', 'hr_event_plan(text, jsonb, uuid, boolean)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function inbox_my_tasks() to core_app;
