-- HR-026, migration 0011: turn the approver role 'manager' into a named person when a task is created, with a stated
-- fallback, so an approval never lands on nobody or on the person asking.
--
-- Who is the manager (the single source): the person holding, today, the manager position of the worker's
-- supervisory org (org_unit.manager_position_id, held by the employment whose current assignment is that position).
-- When the worker holds that position themselves (they manage their own org), it is the manager of the parent org.
-- assignment.manager_employment_id is a projection of that answer, kept for reporting; manager_source_disagreement
-- lists every employment where the two differ without a reason recorded in manager_source_exception.
--
-- Fallbacks, tried in order, walking up the supervisory tree through org_closure:
--   vacant             the org's manager position is empty or unfilled
--   manager_terminated the holder's employment is terminated
--   manager_is_subject the holder is the person the task is about
--   manager_is_initiator the holder started the process
-- Past the top of the tree the task goes to the configured HR owner (approval_setting 'hr_owner_public_id'),
-- never to nobody. The task records the reason and the person it would normally have gone to.
--
-- SEC-005 (role_assignment on positions) may later replace "the employment whose assignment holds the position"
-- inside approver_holder(); callers and the bp_task columns do not change.

alter table bp_task add column on_behalf_of_person_id uuid references person;   -- HR-003 delegation fills it
alter table bp_task add column normal_assignee_person_id uuid references person; -- who it would normally have gone to
alter table bp_task add column fallback_reason text
  check (fallback_reason in ('vacant','manager_terminated','manager_is_subject','manager_is_initiator','top_of_tree','no_assignment'));
comment on column bp_task.on_behalf_of_person_id is 'The person the assignee acts for under a dated delegation (HR-003). Null when they act for themselves.';
comment on column bp_task.normal_assignee_person_id is 'Who the role would normally resolve to, recorded when a fallback was used.';
comment on column bp_task.fallback_reason is 'Why the task did not go to the normal assignee (HR-026). Null when it did.';

-- An open approval task routed by role must name its assignee.
create function bp_task_require_assignee() returns trigger language plpgsql as $$
begin
  if new.status = 'open' and new.step_type = 'approval' and new.assignee_role is not null and new.assignee_person_id is null then
    raise exception 'an open approval task for role % must name its assignee (use resolve_approver)', new.assignee_role
      using errcode = 'not_null_violation';
  end if;
  return new;
end $$;
create trigger bp_task_require_assignee before insert or update on bp_task
  for each row execute function bp_task_require_assignee();

create table approval_setting (
  key text primary key check (key in ('hr_owner_public_id')),
  value text not null);
comment on table approval_setting is 'Approval routing settings (owner: HR). hr_owner_public_id: person.public_id of the HR owner who takes tasks past the top of the tree.';
alter table approval_setting enable row level security;
revoke all on approval_setting from public;
insert into approval_setting (key, value) values ('hr_owner_public_id', 'P-000002');

create table manager_source_exception (
  employment_id uuid primary key references employment,
  reason text not null check (length(reason) > 0),
  recorded_at timestamptz not null default now());
comment on table manager_source_exception is 'Employments where assignment.manager_employment_id may differ from the org manager position, with the reason (owner: HR).';
alter table manager_source_exception enable row level security;
alter table manager_source_exception force row level security;
revoke all on manager_source_exception from public;

-- The active primary employment holding a position today, or null.
create function approver_holder(p_position_id uuid, p_on date default current_date)
returns table (employment_id uuid, person_id uuid, status text)
language sql stable security definer set search_path from current
begin atomic
  select e.id, e.person_id, e.status
  from assignment a join employment e on e.id = a.employment_id
  where a.position_id = p_position_id and a.valid_during @> p_on and upper_inf(a.recorded_during)
  order by (e.status = 'active') desc, e.is_primary desc, e.hire_date
  limit 1;
end;

-- The manager of an employment by the single source above: (employment_id, person_id), or nothing at the top.
create function org_manager_of(p_employment_id uuid, p_on date default current_date)
returns table (employment_id uuid, person_id uuid)
language sql stable security definer set search_path from current
begin atomic
  select h.employment_id, h.person_id
  from assignment a
  join org_closure c on c.descendant_id = a.supervisory_org_id
  join org_unit o on o.id = c.ancestor_id
  cross join lateral approver_holder(o.manager_position_id, p_on) h
  where a.employment_id = p_employment_id and a.valid_during @> p_on and upper_inf(a.recorded_during)
    and h.employment_id <> p_employment_id
  order by c.depth
  limit 1;
end;

-- Resolve an approver role for a subject employment to a named person, with the fallback reason and the person it
-- would normally have gone to. Only role 'manager' is defined today; any other role is an error, never nobody.
create function resolve_approver(p_role text, p_subject_employment_id uuid, p_initiator_person_id uuid default null,
                                 p_on date default current_date)
returns table (assignee_person_id uuid, normal_assignee_person_id uuid, fallback_reason text)
language plpgsql stable security definer set search_path from current as $$
declare
  subject_person uuid;
  org record; h_emp uuid; h_person uuid; h_status text;
  normal uuid; first_seen boolean := false; saw_org boolean := false; reason text; owner uuid;
begin
  if p_role is distinct from 'manager' then
    raise exception 'no resolution rule for approver role %', p_role using errcode = 'invalid_parameter_value';
  end if;
  select e.person_id into subject_person from employment e where e.id = p_subject_employment_id;
  if subject_person is null then
    raise exception 'unknown employment %', p_subject_employment_id using errcode = 'invalid_parameter_value';
  end if;

  for org in
    select o.id, o.manager_position_id, c.depth
    from assignment a
    join org_closure c on c.descendant_id = a.supervisory_org_id
    join org_unit o on o.id = c.ancestor_id
    where a.employment_id = p_subject_employment_id and a.valid_during @> p_on and upper_inf(a.recorded_during)
    order by c.depth
  loop
    saw_org := true;
    h_emp := null; h_person := null; h_status := null;
    if org.manager_position_id is not null then
      select x.employment_id, x.person_id, x.status into h_emp, h_person, h_status
      from approver_holder(org.manager_position_id, p_on) x;
    end if;
    -- The subject's own seat is not a manager for them: their manager is one level up, and that is normal.
    if h_emp is not null and h_emp = p_subject_employment_id then
      continue;
    end if;
    if not first_seen then
      first_seen := true;
      normal := h_person;               -- null when the seat is vacant
    end if;
    if h_emp is null then
      reason := coalesce(reason, 'vacant');
    elsif h_status = 'terminated' then
      reason := coalesce(reason, 'manager_terminated');
    elsif h_person = subject_person then
      reason := coalesce(reason, 'manager_is_subject');
    elsif h_person = p_initiator_person_id then
      reason := coalesce(reason, 'manager_is_initiator');
    elsif h_status = 'active' then
      return query select h_person, case when reason is null then null else normal end, reason;
      return;
    else
      reason := coalesce(reason, 'vacant');
    end if;
  end loop;

  -- The HR owner must still be employed: a departed owner is the same as none.
  select p.id into owner from approval_setting s join person p on p.public_id = s.value
  where s.key = 'hr_owner_public_id'
    and exists (select 1 from employment e where e.person_id = p.id and e.status = 'active');
  if owner is null then
    raise exception 'no approver for %: the top of the tree was reached and no active HR owner is configured', p_subject_employment_id
      using errcode = 'invalid_parameter_value';
  end if;
  if owner = subject_person or owner = p_initiator_person_id then
    raise exception 'no approver for %: the HR owner is the subject or the initiator', p_subject_employment_id
      using errcode = 'invalid_parameter_value';
  end if;
  return query select owner, normal, coalesce(reason, case when saw_org then 'top_of_tree' else 'no_assignment' end);
end $$;
comment on function resolve_approver(text, uuid, uuid, date) is 'HR-026: the named approver for a role and subject, the person it would normally be, and why a fallback was used. Use it whenever a task is created.';

-- Employments whose projected manager differs from the org manager position, with no recorded reason.
create view manager_source_disagreement with (security_invoker = true) as
select a.employment_id, a.manager_employment_id as projected_manager_employment_id,
       m.employment_id as org_manager_employment_id
from assignment a
left join lateral org_manager_of(a.employment_id) m on true
where a.valid_during @> current_date and upper_inf(a.recorded_during)
  and a.manager_employment_id is distinct from m.employment_id
  and not exists (select 1 from manager_source_exception x where x.employment_id = a.employment_id);
comment on view manager_source_disagreement is 'HR-026 check: should be empty. assignment.manager_employment_id is a projection of the org manager position.';

revoke execute on function approver_holder(uuid, date), org_manager_of(uuid, date), resolve_approver(text, uuid, uuid, date),
  bp_task_require_assignee() from public;

-- The leave slice (HR-021) now routes through resolve_approver: the CEO's request goes to the HR owner, a vacant or
-- departed manager's to the next one up, and the task records why.
create or replace function leave_submit(p_plan_code text, p_start_date date, p_end_date date, p_reason text default null,
                             p_idempotency_key text default null, p_dry_run boolean default false,
                             p_via_agent text default null)
returns jsonb language plpgsql volatile security definer
set search_path from current as $$
declare
  me uuid := leave_actor();
  params jsonb := jsonb_build_object('plan_code', p_plan_code, 'start_date', p_start_date, 'end_date', p_end_date,
                                     'reason', p_reason, 'via_agent', p_via_agent);
  prior leave_idempotency;
  emp uuid; appr record; n int; bal jsonb;
  inst uuid; task uuid; req uuid := gen_random_uuid(); ev bigint; result jsonb;
begin
  if not p_dry_run then
    if p_idempotency_key is null then
      raise exception 'an idempotency key is required' using errcode = 'invalid_parameter_value';
    end if;
    select * into prior from leave_idempotency where person_id = me and action = 'submit' and key = p_idempotency_key;
    if found then
      if prior.params <> params then
        raise exception 'idempotency key % was already used with different arguments', p_idempotency_key
          using errcode = 'unique_violation';
      end if;
      return prior.result || '{"replayed": true}';
    end if;
  end if;

  if not exists (select 1 from leave_plan where code = p_plan_code and active) then
    raise exception 'unknown leave plan %', p_plan_code using errcode = 'invalid_parameter_value';
  end if;
  if p_start_date is null or p_end_date is null or p_end_date < p_start_date then
    raise exception 'the end date must be on or after the start date' using errcode = 'invalid_parameter_value';
  end if;
  if p_start_date < current_date then
    raise exception 'leave cannot start in the past' using errcode = 'invalid_parameter_value';
  end if;
  n := leave_weekdays(p_start_date, p_end_date);
  if n = 0 then
    raise exception 'the dates cover no working days' using errcode = 'invalid_parameter_value';
  end if;

  select e.id into emp from employment e
  where e.person_id = me and e.status = 'active' and e.is_primary order by e.hire_date limit 1;
  perform pg_advisory_xact_lock(hashtext('leave_submit'), hashtext(coalesce(emp::text, me::text)));
  if emp is null then
    raise exception 'you have no active employment' using errcode = 'insufficient_privilege';
  end if;
  select * into appr from resolve_approver('manager', emp, me);
  if exists (select 1 from leave_request r where r.employment_id = emp and r.status <> 'denied'
             and daterange(r.start_date, r.end_date, '[]') && daterange(p_start_date, p_end_date, '[]')) then
    raise exception 'these dates overlap a request you already made' using errcode = 'invalid_parameter_value';
  end if;
  bal := leave_balance_of(emp, p_plan_code);
  if (bal->>'available')::numeric < n then
    raise exception 'not enough leave: % days requested, % available', n, bal->>'available'
      using errcode = 'invalid_parameter_value';
  end if;

  if p_dry_run then
    return jsonb_build_object('dry_run', true, 'ok', true, 'days', n, 'approver_person_id', appr.assignee_person_id,
                              'fallback_reason', appr.fallback_reason,
                              'balance_before', bal, 'available_after', (bal->>'available')::numeric - n);
  end if;

  insert into bp_instance (bp_type, bp_version, subject_type, subject_id, initiator_person_id, via_agent, input, status, effective_date)
  values ('leave_request', 1, 'leave_request', req, me, p_via_agent, params - 'via_agent', 'in_progress', p_start_date)
  returning id into inst;
  insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status,
                       normal_assignee_person_id, fallback_reason)
  values (inst, 'manager_approval', 'approval', 'manager', appr.assignee_person_id, 'open',
          appr.normal_assignee_person_id, appr.fallback_reason)
  returning id into task;
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_person_id, via_agent, bp_instance_id)
  values ('leave.requested', 'leave_request', req, current_date,
          jsonb_build_object('plan_code', p_plan_code, 'start_date', p_start_date, 'end_date', p_end_date, 'days', n,
                             'reason', p_reason, 'employment_id', emp, 'approver_person_id', appr.assignee_person_id,
                             'fallback_reason', appr.fallback_reason, 'bp_task_id', task),
          me, p_via_agent, inst)
  returning id into ev;
  insert into leave_request (id, plan_code, employment_id, requester_person_id, approver_person_id, start_date, end_date,
                             days, reason, bp_instance_id, bp_task_id, submit_event_id)
  values (req, p_plan_code, emp, me, appr.assignee_person_id, p_start_date, p_end_date, n, p_reason, inst, task, ev);

  result := jsonb_build_object('ok', true, 'leave_request_id', req, 'status', 'submitted', 'days', n,
                               'bp_instance_id', inst, 'bp_task_id', task, 'event_id', ev,
                               'approver_person_id', appr.assignee_person_id, 'fallback_reason', appr.fallback_reason);
  insert into leave_idempotency (person_id, action, key, params, result) values (me, 'submit', p_idempotency_key, params, result);
  return result;
end $$;

-- Pin every security definer function of the leave slice and of this migration to the core schema with pg_temp
-- last. SET search_path FROM CURRENT (0010) left pg_temp implicit, which Postgres searches first, so a caller's
-- temporary table named approval_setting, org_unit or leave_request could have redirected them. Same pattern as
-- org_closure_rebuild() in 0003.
do $$ declare f text; begin
  foreach f in array array[
    'leave_actor()', 'leave_balance_of(uuid, text)',
    'leave_submit(text, date, date, text, text, boolean, text)', 'leave_decide(uuid, text, text, text, boolean, text)',
    'leave_me()', 'leave_my_requests()', 'leave_my_approvals()', 'leave_demo_sign_in(text)',
    'approver_holder(uuid, date)', 'org_manager_of(uuid, date)', 'resolve_approver(text, uuid, uuid, date)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
