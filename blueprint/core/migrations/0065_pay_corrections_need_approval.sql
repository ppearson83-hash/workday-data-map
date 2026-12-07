-- 0065: a correction or rescind that changes pay goes through approval and the pay guards (HR-032).
--
-- HR-004 (0027, with 0053's read log) lets an HR partner or HR admin correct a recorded hire or job change, pay included,
-- and rescind a job change or (0058) a pay change or one-time payment, in one step with no second person. That was a
-- side door around HR-012: a correction could raise a colleague's pay, backdated, with no approver and no reciprocity
-- check (the core review of #473, round 3). Now:
--
-- * hr_correct and hr_rescind keep their signatures and their dry run. A fix that touches pay is not applied when it is
--   asked for: it is submitted as a `pay_correction` process (returned as bp_instance_id) and applied, by the same HR-004
--   engine run as the requester, only when an HR partner outside the exclusion set approves it. A fix touches pay
--   (hr_fix_touches_pay) when it corrects pay; moves the date of a hire with pay or of a job change that changed base
--   pay; rescinds a pay change, a one-time payment, a job change that changed base pay or a started hire with pay; or,
--   for someone paid by the hour or day, changes FTE or time type.
-- * The plan runs HR-004's own dry run as the requester (every 0027/0058 check still applies), refuses a requester who
--   would return a raise (HR-012-RECIPROCAL; merit_reciprocal counts pay corrections too), and routes to an HR partner
--   outside hr_pay_fix_excluded: the requester, the worker, the makers of the event being fixed, and anyone in a pay
--   pair with the worker. A bp_task trigger refuses an approval by or for anyone else, delegates included.
-- * The task names the event and the fields, never an amount. The reviewer reads the amounts through
--   pay_correction_preview, a logged read (SEC-008); the requester's preview is logged as in 0053; the apply logs none.
-- * A load login cannot use it: hr_event needs a signed-in person, and 0059 still refuses a load's own rescind or
--   correction rows.

-- ---------------------------------------------------------------------------------------------------------------
insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('pay_correction', 1, true,
   '{"type":"object","required":["employment_id","action","event_id"],"properties":{"employment_id":{"type":"string"},"action":{"enum":["correct","rescind"]},"event_id":{"type":"integer"},"changes":{"type":"object"},"reason":{"type":"string"}}}',
   '[{"key":"pay_review","type":"approval","role":"hr_partner"},{"key":"commit","type":"system","handler":"hr_event_apply"}]');
insert into bp_action_policy (bp_type, action, role_code) values
  ('pay_correction', 'initiate', 'hr_partner'), ('pay_correction', 'initiate', 'hr_admin');

-- Marks the transaction in which an approved pay correction is applied, with its process (never granted).
create unlogged table hr_pay_fix_approved (xact bigint primary key, bp_instance_id uuid not null);
alter table hr_pay_fix_approved enable row level security;
revoke all on hr_pay_fix_approved from public;
comment on table hr_pay_fix_approved is 'HR-032: marker that the running transaction applies an approved pay correction (never granted; emptied by the apply).';
comment on column hr_pay_fix_approved.xact is 'The transaction applying the fix.';
comment on column hr_pay_fix_approved.bp_instance_id is 'The approved pay_correction process.';

-- HR-004's one-step functions stay as the engine; the public names gain the approval gate.
alter function hr_correct(bigint, jsonb, boolean) rename to core_hr_correct_logged;
revoke all on function core_hr_correct_logged(bigint, jsonb, boolean) from public, core_app;
alter function hr_rescind(bigint, text, boolean) rename to core_hr_rescind_direct;
revoke all on function core_hr_rescind_direct(bigint, text, boolean) from public, core_app;

-- Does this fix change pay? p_changes is the preview's list of changed fields (corrections only).
create function hr_fix_touches_pay(p_event bigint, p_action text, p_changes jsonb) returns boolean
language plpgsql stable security definer as $$
declare
  e event_log; root bigint; ev_comp jsonb; b_comp jsonb; ev_asg jsonb; b_asg jsonb; freq text; by_time boolean;
  fields text[] := array(select x ->> 'field' from jsonb_array_elements(coalesce(p_changes, '[]')) x);
begin
  select * into e from event_log where id = p_event;
  if e.id is null then
    return false;
  end if;
  if e.event_type in ('pay.changed', 'pay.one_time_payment') then
    return true;
  end if;
  if p_action = 'correct' and 'pay' = any (fields) then
    return true;
  end if;
  if e.event_type not in ('worker.hired', 'job.changed') then
    return false;
  end if;
  root := hr_event_root(e.id);
  select d.data into ev_comp from event_detail d where d.event_id = e.id and d.table_name = 'compensation' and d.row_key = 'base';
  select d.data into ev_asg from event_detail d where d.event_id = e.id and d.table_name = 'assignment';
  b_comp := hr_state_before(e.subject_id, 'compensation', 'base', e.effective_date, root);
  b_asg := hr_state_before(e.subject_id, 'assignment', '', e.effective_date, root);
  -- Pay by the hour or day is paid on hours: there FTE and time type are pay too.
  freq := coalesce(ev_comp ->> 'frequency', b_comp ->> 'frequency');
  by_time := freq in ('hourly', 'daily');
  if e.event_type = 'worker.hired' then
    if ev_comp ->> 'amount' is null then
      return false;
    end if;
    -- Moving a hire with pay moves when pay starts; rescinding one that has started takes back pay already due.
    return case p_action
             when 'correct' then 'effective_date' = any (fields) or (by_time and fields && array['fte', 'time_type'])
             else e.effective_date <= current_date end;
  end if;
  -- A job change that changed base pay (amount, currency or frequency), or the hours of someone paid by time.
  if (ev_comp is not null and (ev_comp ->> 'amount', ev_comp ->> 'currency', ev_comp ->> 'frequency')
                              is distinct from (b_comp ->> 'amount', b_comp ->> 'currency', b_comp ->> 'frequency'))
     or (by_time and (coalesce(ev_asg, '{}') || '{}') ->> 'fte' is distinct from b_asg ->> 'fte' and ev_asg ? 'fte')
     or (by_time and ev_asg ? 'time_type' and ev_asg ->> 'time_type' is distinct from b_asg ->> 'time_type') then
    return p_action = 'rescind' or fields && array['effective_date', 'fte', 'time_type'];
  end if;
  return p_action = 'correct' and by_time and fields && array['fte', 'time_type'];
end $$;

-- A dry run that needs approval also shows the approval's own checks and its reviewer, so a clean preview does not
-- fail on submit.
create function hr_pay_fix_preview_approval(r jsonb, p_event bigint, p_action text, p_extra jsonb, p_needs boolean)
returns jsonb language plpgsql volatile security definer as $$
declare plan jsonb; extra jsonb;
begin
  if not p_needs then
    return r || jsonb_build_object('needs_approval', false);
  end if;
  plan := hr_event_plan('pay_correction', jsonb_build_object('employment_id', (select subject_id from event_log where id = p_event),
                                                             'action', p_action, 'event_id', p_event) || p_extra,
                        core_person_id(), true);
  extra := (select coalesce(jsonb_agg(w), '[]') from jsonb_array_elements(plan -> 'warnings') w
            where w ->> 'rule_id' like 'HR-032-%' or w ->> 'rule_id' = 'HR-012-RECIPROCAL');
  return r || jsonb_build_object('needs_approval', true, 'warnings', coalesce(r -> 'warnings', '[]') || extra,
                                 'blocked', coalesce((r ->> 'blocked')::boolean, false)
                                            or exists (select 1 from jsonb_array_elements(extra) w where w ->> 'severity' = 'error'),
                                 'route', plan -> 'route');
end $$;

create function hr_correct(p_event bigint, p_changes jsonb, p_dry_run boolean default true) returns jsonb
language plpgsql volatile security definer as $$
declare r jsonb; sub uuid;
begin
  if exists (select 1 from hr_pay_fix_approved where xact = txid_current()) then
    return core_hr_correct_logged(p_event, p_changes, p_dry_run);
  end if;
  if coalesce(p_dry_run, true) then
    r := core_hr_correct_logged(p_event, p_changes, true);
    return hr_pay_fix_preview_approval(r, p_event, 'correct', jsonb_build_object('changes', coalesce(p_changes, '{}')),
                                       hr_fix_touches_pay(p_event, 'correct', r -> 'changes'));
  end if;
  r := core_hr_correct_unlogged(p_event, p_changes, true);
  if not hr_fix_touches_pay(p_event, 'correct', r -> 'changes') then
    return core_hr_correct_logged(p_event, p_changes, false);
  end if;
  select subject_id into sub from event_log where id = p_event;
  return hr_event('pay_correction', jsonb_build_object('employment_id', sub, 'action', 'correct', 'event_id', p_event,
                                                       'changes', coalesce(p_changes, '{}')), false, null)
         || jsonb_build_object('needs_approval', true);
end $$;
comment on function hr_correct(bigint, jsonb, boolean) is
  'HR-004 and HR-032: corrects a recorded Hire or Change Job (dry run first). A correction that changes pay is submitted for approval as a pay_correction process instead of applied (needs_approval in the preview). A change of pay shows the pay before it, a logged read (SEC-008).';

create function hr_rescind(p_event bigint, p_reason text default null, p_dry_run boolean default true) returns jsonb
language plpgsql volatile security definer as $$
declare r jsonb; sub uuid;
begin
  if exists (select 1 from hr_pay_fix_approved where xact = txid_current()) then
    return core_hr_rescind_direct(p_event, p_reason, p_dry_run);
  end if;
  if coalesce(p_dry_run, true) then
    r := core_hr_rescind_direct(p_event, p_reason, true);
    return hr_pay_fix_preview_approval(r, p_event, 'rescind', jsonb_build_object('reason', coalesce(p_reason, 'rescind')),
                                       hr_fix_touches_pay(p_event, 'rescind', null));
  end if;
  if not hr_fix_touches_pay(p_event, 'rescind', null) then
    return core_hr_rescind_direct(p_event, p_reason, false);
  end if;
  perform core_hr_rescind_direct(p_event, p_reason, true);
  select subject_id into sub from event_log where id = p_event;
  return hr_event('pay_correction', jsonb_build_object('employment_id', sub, 'action', 'rescind', 'event_id', p_event,
                                                       'reason', coalesce(p_reason, 'rescind')), false, null)
         || jsonb_build_object('needs_approval', true);
end $$;
comment on function hr_rescind(bigint, text, boolean) is
  'HR-004 and HR-032: rescinds a recorded event (dry run first). A rescind that changes pay is submitted for approval as a pay_correction process instead of applied.';

-- ---------------------------------------------------------------------------------------------------------------
-- Who may not review a fix of this event for this requester: the requester, the worker, whoever asked for, approved or
-- approved on someone's behalf the event being fixed, and any HR partner or admin in a reciprocal pay pair with the
-- worker (either way round).
-- The event and every event it corrects, back to the original: a second fix excludes the people of the first fix and
-- of the original event alike.
create function hr_event_chain(p_event bigint) returns setof bigint language sql stable security definer as $$
  with recursive r (id, up) as (
    select id, corrects_event_id from event_log where id = p_event
    union all
    select e.id, e.corrects_event_id from event_log e join r on e.id = r.up)
  select id from r
$$;

create function hr_pay_fix_excluded(p_event bigint, p_initiator uuid, p_worker uuid) returns uuid[]
language sql stable security definer as $$
  select array[p_initiator, p_worker]
      || array(select i.initiator_person_id from bp_instance i join event_log e on e.bp_instance_id = i.id
               where e.id in (select hr_event_chain(p_event)))
      || array(select t.decided_by from bp_task t join event_log e on e.bp_instance_id = t.bp_instance_id
               where e.id in (select hr_event_chain(p_event)) and t.decided_by is not null)
      || array(select t.on_behalf_of_person_id from bp_task t join event_log e on e.bp_instance_id = t.bp_instance_id
               where e.id in (select hr_event_chain(p_event)) and t.on_behalf_of_person_id is not null)
      -- Whoever wrote each version, a one-step correction included (it keeps the original's process).
      || array(select e.actor_person_id from event_log e where e.id in (select hr_event_chain(p_event)) and e.actor_person_id is not null)
      || array(select distinct m.person_id
               from role_assignment ra
               join assignment a on a.position_id = ra.position_id and a.valid_during @> current_date and upper_inf(a.recorded_during)
               join employment m on m.id = a.employment_id and m.status in ('active', 'on_leave')
               where ra.role_code in ('hr_partner', 'hr_admin') and ra.valid_during @> current_date
                 and (merit_reciprocal(m.person_id, p_worker) or merit_reciprocal(p_worker, m.person_id)))
$$;

-- Why p_person may not decide (or be decided for) this pay correction, or null when they may: an HR partner or HR admin
-- over the worker with the compensation grant, outside the exclusion set.
create function hr_pay_fix_decider_refusal(i bp_instance, p_person uuid) returns text
language plpgsql stable security definer as $$
declare inp jsonb := i.input -> 'request'; worker uuid; orgs uuid[];
begin
  if p_person is null then
    return null;
  end if;
  select person_id into worker from employment where id::text = inp ->> 'employment_id';
  if p_person = any (hr_pay_fix_excluded((inp ->> 'event_id')::bigint, i.initiator_person_id, worker)) then
    return 'the requester, the worker, those who made the event being fixed and anyone in a pay pair with the worker cannot decide it';
  end if;
  orgs := array(select core_person_orgs(worker));
  if not exists (
       select 1 from role_assignment ra
       join "position" ps on ps.id = ra.position_id
       join assignment a on a.position_id = ra.position_id and a.valid_during @> current_date and upper_inf(a.recorded_during)
       join employment e on e.id = a.employment_id and e.status in ('active', 'on_leave')
       where e.person_id = p_person and ra.role_code in ('hr_partner', 'hr_admin') and ra.valid_during @> current_date
         and exists (select 1 from role_class_grant g where g.role_code = ra.role_code and g.class = 'compensation')
         and case ra.scope
               when 'all' then true
               when 'org' then coalesce(ra.org_unit_id, ps.supervisory_org_id) = any (orgs)
               when 'org_subtree' then exists (select 1 from org_closure c where c.ancestor_id = coalesce(ra.org_unit_id, ps.supervisory_org_id)
                                                                            and c.descendant_id = any (orgs))
               else false end) then
    return 'only an HR partner or HR admin over the worker with the compensation grant can decide it';
  end if;
  return null;
end $$;

create function hr_pay_fix_decider_check() returns trigger language plpgsql security definer as $$
declare i bp_instance; why text;
begin
  if new.status is not distinct from old.status or new.status not in ('approved', 'denied', 'sent_back') then
    return new;
  end if;
  select * into i from bp_instance where id = new.bp_instance_id;
  if i.bp_type is distinct from 'pay_correction' then
    return new;
  end if;
  why := coalesce(hr_pay_fix_decider_refusal(i, new.decided_by), hr_pay_fix_decider_refusal(i, new.on_behalf_of_person_id));
  if why is not null then
    raise exception 'pay_correction: %', why using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger bp_task_pay_fix_decider before update of status on bp_task
  for each row execute function hr_pay_fix_decider_check();

-- ---------------------------------------------------------------------------------------------------------------
-- The plan of a pay correction: HR-004's own preview as the requester, the reciprocity rule and the review.
create function hr_pay_fix_plan(p_input jsonb, p_initiator uuid, p_check_access boolean) returns jsonb
language plpgsql volatile security definer as $$
declare
  inp jsonb := coalesce(p_input, '{}'); act text := inp ->> 'action'; e event_log; ev bigint; emp employment; per person;
  probe jsonb := '{}'; warns jsonb := '[]'; route jsonb := '[]'; orgs uuid[]; rv record; excl uuid[]; fields text;
begin
  if act is null or act not in ('correct', 'rescind') then
    raise exception 'pay_correction: action is correct or rescind' using errcode = 'invalid_parameter_value';
  end if;
  begin
    ev := (inp ->> 'event_id')::bigint;
  exception when others then
    ev := null;
  end;
  select * into e from event_log where id = ev;
  if e.id is null or e.subject_type <> 'employment' or e.subject_id::text is distinct from inp ->> 'employment_id' then
    raise exception 'pay_correction: no event % for that employment that you may %', left(inp ->> 'event_id', 20), act
      using errcode = 'insufficient_privilege';
  end if;
  select * into emp from employment where id = e.subject_id;
  select * into per from person where id = emp.person_id;
  orgs := array(select core_person_orgs(emp.person_id));
  if p_check_access then
    if not hr_can_initiate('pay_correction', orgs) then
      raise exception 'pay_correction: no event % for that employment that you may %', ev, act using errcode = 'insufficient_privilege';
    end if;
    -- HR-004's own checks, as the requester: who may fix it, not their own record, not a pay event they asked for or
    -- approved, the order of events and the rest.
    probe := case act when 'correct' then core_hr_correct_unlogged(ev, coalesce(inp -> 'changes', '{}'), true)
                      else core_hr_rescind_direct(ev, inp ->> 'reason', true) end;
    warns := coalesce(probe -> 'warnings', '[]');
    if exists (select 1 from jsonb_array_elements(coalesce(probe -> 'changes', '[]')) x where x ->> 'field' = 'pay')
       and not core_log.core_note_read_employment(emp.id, 'compensation') then
      raise exception 'pay_correction: no access to this worker''s pay' using errcode = 'insufficient_privilege';
    end if;
    if not hr_fix_touches_pay(ev, act, probe -> 'changes') then
      warns := warns || hr_rule('HR-032-NOT-PAY', null, 'error', '{}',
                                'This ' || act || ' does not change pay: use hr_' || act || ' directly.');
    end if;
  end if;
  if merit_reciprocal(p_initiator, emp.person_id) then
    warns := warns || hr_rule('HR-012-RECIPROCAL', null, 'error', '{}',
                              per.preferred_name || ' has proposed or made a pay change for you in the last twelve months, so the two of you may not change each other''s pay; ask someone else.');
  end if;

  -- The review: an HR partner over the worker outside the exclusion set (hr_pay_fix_excluded). The HR owner fallback
  -- does not count: the decider must hold the role (hr_pay_fix_decider_check).
  excl := hr_pay_fix_excluded(e.id, p_initiator, emp.person_id);
  begin
    select r.assignee_person_id, r.fallback_reason into rv from hr_role_approver('hr_partner', orgs, excl) r;
    if rv.fallback_reason is not null then
      raise exception 'no role holder';
    end if;
    route := jsonb_build_array(jsonb_build_object('step_key', 'pay_review', 'type', 'approval', 'role', 'hr_partner',
               'assignee_person_id', rv.assignee_person_id, 'fallback_reason', rv.fallback_reason,
               'assignee_name', (select preferred_name from person where id = rv.assignee_person_id)));
  exception when others then
    warns := warns || hr_rule('HR-032-NO-REVIEWER', null, 'error', '{}',
                              'No HR partner over this worker can review it: not the requester, the worker, those who made the event being fixed, or anyone in a pay pair with the worker.');
  end;
  fields := case act when 'rescind' then 'rescind'
                 else (select string_agg(x ->> 'field', ', ') from jsonb_array_elements(coalesce(probe -> 'changes', '[]')) x) end;
  return jsonb_build_object(
    'bp_type', 'pay_correction', 'effective_date', e.effective_date, 'action', act, 'event_id', e.id, 'event_type', e.event_type,
    'person', jsonb_build_object('person_id', per.id, 'employment_id', emp.id, 'name', per.preferred_name,
                                 'worker_number', emp.worker_number, 'public_id', per.public_id),
    -- The requester's own preview (with pay, a logged read above); the task gets only the field names.
    'preview', probe,
    'changes', case act when 'rescind'
                 then jsonb_build_array(jsonb_build_object('field', 'event', 'label', e.event_type || ' of ' || e.effective_date, 'from', null, 'to', 'rescinded'))
                 else (select coalesce(jsonb_agg(jsonb_build_object('field', x ->> 'field', 'label', x ->> 'field', 'from', null, 'to', 'corrected')), '[]')
                       from jsonb_array_elements(coalesce(probe -> 'changes', '[]')) x) end,
    'route', route, 'warnings', warns,
    'blocked', exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' = 'error'),
    'summary', format('%s %s (%s): %s of %s (%s). Open the pay correction preview to see the amounts you may read.',
                      initcap(act), per.preferred_name, emp.worker_number, e.event_type, e.effective_date, coalesce(fields, 'nothing'))
             || case when exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info')
                     then ' Warnings: ' || (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info') || '.'
                     else '' end);
end $$;
comment on function hr_pay_fix_plan(jsonb, uuid, boolean) is
  'HR-032: the plan of a pay correction (a correct or rescind that changes pay): HR-004''s preview as the requester, HR-012-RECIPROCAL and an HR partner review. The task carries field names, not amounts.';

-- Approved: the decider is checked again, then HR-004 applies it as the requester, so its access and self checks are
-- the requester's (a requester who has since lost the grant is refused), the event names the requester as actor, and
-- the marker gives the event the pay_correction process. The apply uses HR-004's unlogged engine: nobody reads pay
-- here, so no read is logged for anyone; the reviewer's read is logged where they read it (pay_correction_preview).
create function hr_pay_fix_apply(i bp_instance) returns bigint language plpgsql volatile security definer as $$
declare inp jsonb := i.input -> 'request'; r jsonb; claims text := current_setting('request.jwt.claims', true); auth uuid;
begin
  if merit_reciprocal(i.initiator_person_id, (select person_id from employment where id = (inp ->> 'employment_id')::uuid)) then
    raise exception 'pay_correction: the requester and the worker have since changed each other''s pay; deny this request'
      using errcode = 'check_violation';
  end if;
  if exists (select 1 from bp_task t where t.bp_instance_id = i.id and t.status = 'approved'
             and coalesce(hr_pay_fix_decider_refusal(i, t.decided_by), hr_pay_fix_decider_refusal(i, t.on_behalf_of_person_id)) is not null) then
    raise exception 'pay_correction: it was approved by someone who may not decide it' using errcode = 'insufficient_privilege';
  end if;
  select auth_user_id into auth from person where id = i.initiator_person_id;
  if auth is null then
    raise exception 'pay_correction: the requester can no longer sign in; deny this request' using errcode = 'insufficient_privilege';
  end if;
  insert into hr_pay_fix_approved (xact, bp_instance_id) values (txid_current(), i.id)
    on conflict (xact) do update set bp_instance_id = excluded.bp_instance_id;
  -- The only place the core acts as another person, and only here: applying a process a second person approved. The
  -- approver's other claims stay; only sub changes, and via_agent is dropped on purpose (the inbox refuses an agent
  -- decider on a human_only process, so it is never set here anyway).
  perform set_config('request.jwt.claims',
                     ((coalesce(nullif(claims, ''), '{}')::jsonb - 'via_agent') || jsonb_build_object('sub', auth))::text, true);
  r := case inp ->> 'action'
         when 'correct' then core_hr_correct_unlogged((inp ->> 'event_id')::bigint, coalesce(inp -> 'changes', '{}'), false)
         else core_hr_rescind_direct((inp ->> 'event_id')::bigint, inp ->> 'reason', false) end;
  perform set_config('request.jwt.claims', coalesce(claims, ''), true);
  delete from hr_pay_fix_approved where xact = txid_current();
  return (r ->> 'event_id')::bigint;
end $$;
comment on function hr_pay_fix_apply(bp_instance) is 'HR-032: apply an approved pay correction through HR-004''s engine, as the requester, after checking the decider again.';

-- What a reviewer (or the requester) sees of a pay correction: the pay on the event and the pay asked for, under their
-- own compensation grant, a logged read (SEC-008), as merit_worksheet does for a merit cycle.
create function pay_correction_preview(p_instance uuid) returns jsonb language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); i bp_instance; inp jsonb; e event_log; cur jsonb; before_ jsonb; effect jsonb;
begin
  select * into i from bp_instance where id = p_instance and bp_type = 'pay_correction';
  if me is null or i.id is null
     or not (i.initiator_person_id = me
             or exists (select 1 from bp_task t cross join lateral inbox_access(t.id, me) a
                        where t.bp_instance_id = i.id and t.status = 'open' and a.allowed)) then
    raise exception 'pay_correction_preview: no pay correction % for you', p_instance using errcode = 'insufficient_privilege';
  end if;
  inp := i.input -> 'request';
  if not core_can_employment_read((inp ->> 'employment_id')::uuid, 'compensation')
     or not core_log.core_note_read_employment((inp ->> 'employment_id')::uuid, 'compensation') then
    raise exception 'pay_correction_preview: you may not read this worker''s pay' using errcode = 'insufficient_privilege';
  end if;
  select * into e from event_log where id = (inp ->> 'event_id')::bigint;
  select d.data into cur from event_detail d where d.event_id = e.id and d.table_name = 'compensation' and d.row_key = 'base';
  before_ := hr_state_before(e.subject_id, 'compensation', 'base', e.effective_date, hr_event_root(e.id));
  -- What the fix would change, as HR-004's dry run shows it: effective values before and after (pay with its currency
  -- and frequency, dates, FTE, time type). Read under the logged read above; null once the process is closed.
  if i.status = 'in_progress' then
    begin
      effect := case inp ->> 'action'
                  when 'correct' then core_hr_correct_unlogged(e.id, coalesce(inp -> 'changes', '{}'), true)
                  else core_hr_rescind_direct(e.id, inp ->> 'reason', true) end -> 'changes';
    exception when others then
      effect := null;
    end;
  end if;
  return jsonb_build_object('bp_instance_id', i.id, 'action', inp ->> 'action', 'event_id', e.id, 'event_type', e.event_type,
                            'effective_date', e.effective_date, 'pay_before_event', before_, 'pay_on_event', cur,
                            'asked', case inp ->> 'action' when 'correct' then inp -> 'changes' else jsonb_build_object('rescind', true) end,
                            'effect', effect, 'status', i.status);
end $$;
comment on function pay_correction_preview(uuid) is
  'HR-032: the pay before and on the event a pay correction fixes, what is asked, and its effect (effective values before and after, as HR-004''s dry run shows them), for its requester or a decider who may read the worker''s pay; a logged read (SEC-008).';

-- The correction or rescind event written under an approved pay correction carries that process.
create function hr_pay_fix_event_instance() returns trigger language plpgsql security definer as $$
declare inst uuid;
begin
  select bp_instance_id into inst from hr_pay_fix_approved where xact = txid_current();
  if inst is not null and (new.corrects_event_id is not null or new.rescinds_event_id is not null) then
    new.bp_instance_id := inst;
  end if;
  return new;
end $$;
create trigger event_log_pay_fix_instance before insert on event_log for each row
  when (new.corrects_event_id is not null or new.rescinds_event_id is not null) execute function hr_pay_fix_event_instance();

-- 0063's reciprocity, counting pay corrections too.
create or replace function merit_reciprocal(p_person uuid, p_subject uuid) returns boolean language sql stable security definer as $$
  select exists (
    select 1 from merit_cycle c join merit_line l on l.cycle_id = c.id join employment e on e.id = l.employment_id
    where c.opened_by = p_subject and e.person_id = p_person
      and (c.status in ('open', 'submitted')
           or (c.status = 'approved' and l.event_id is not null and c.opened_at > now() - interval '12 months')))
  or exists (
    select 1 from bp_instance i join employment e on e.id = (i.input -> 'request' ->> 'employment_id')::uuid
    where i.initiator_person_id = p_subject and e.person_id = p_person
      and (i.bp_type in ('request_compensation_change', 'request_one_time_payment', 'pay_correction')
           or (i.bp_type = 'change_job' and jsonb_typeof(i.input -> 'request' -> 'pay') = 'object'))
      and i.status in ('in_progress', 'approved', 'completed') and i.created_at > now() - interval '12 months')
$$;

-- 0064's reassignment rule, plus pay corrections: a leaver's pay review goes only to someone who may decide it.
create or replace function hr_task_take_refusal(p_task uuid, p_person uuid) returns text
language plpgsql stable security definer as $$
declare t bp_task; i bp_instance; c uuid;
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
  return null;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The dispatchers, guard and hooks of 0064 with pay_correction added.
create or replace function hr_event_plan_base(p_type text, p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language sql stable security definer as $$
  select case when p_type in ('request_compensation_change', 'request_one_time_payment')
              then hr_pay_plan(p_type, p_input, p_initiator, p_check_access)
              when p_type = 'compensation_review' then merit_review_plan(p_input, p_initiator, p_check_access)
              when p_type = 'termination' then hr_term_plan(p_input, p_initiator, p_check_access)
              when p_type = 'pay_correction' then hr_pay_fix_plan(p_input, p_initiator, p_check_access)
              else hr_event_plan_reciprocal(p_type, p_input, p_initiator,
                                            hr_event_plan_staffing(p_type, p_input, p_initiator, p_check_access)) end
$$;
comment on function hr_event_plan_base(text, jsonb, uuid, boolean) is 'HR-002, HR-012, HR-006 and HR-032: the plan of an HR event, by type (hr_event_plan_staffing, hr_pay_plan, merit_review_plan, hr_term_plan or hr_pay_fix_plan). HR-019 wraps it as hr_event_plan.';

create or replace function hr_event_submit(p_type text, p_input jsonb, p_dry_run boolean, p_idempotency_key text)
returns jsonb language plpgsql volatile security definer as $$
begin
  if p_type in ('request_compensation_change', 'request_one_time_payment', 'termination', 'pay_correction') then
    return hr_pay_submit(p_type, p_input, p_dry_run, p_idempotency_key);
  end if;
  if p_type = 'compensation_review' then
    return merit_review_submit(p_input, p_dry_run, p_idempotency_key);
  end if;
  return hr_event_submit_staffing(p_type, p_input, p_dry_run, p_idempotency_key);
end $$;

create or replace function hr_event_apply(i bp_instance) returns bigint language plpgsql volatile security definer as $$
begin
  if i.bp_type in ('request_compensation_change', 'request_one_time_payment') then
    return hr_pay_apply(i);
  end if;
  if i.bp_type = 'compensation_review' then
    return merit_review_apply(i);
  end if;
  if i.bp_type = 'termination' then
    return hr_term_apply(i);
  end if;
  if i.bp_type = 'pay_correction' then
    return hr_pay_fix_apply(i);
  end if;
  return hr_event_apply_staffing(i);
end $$;

create or replace function hr_event_guard() returns trigger language plpgsql security definer as $$
declare typ text;
begin
  if not core_in_session() or exists (select 1 from hr_event_writing where xact = txid_current()) then
    return new;
  end if;
  if tg_table_name = 'bp_instance' then
    typ := new.bp_type;
  else
    select bp_type into typ from bp_instance where id = new.bp_instance_id;
  end if;
  if typ is null or typ not in ('hire', 'change_job', 'reorganization', 'request_compensation_change', 'request_one_time_payment',
                                'compensation_review', 'termination', 'pay_correction') then
    return new;
  end if;
  -- The inbox's own send-back flow: the to-do it creates for the requester, and the step asked again after it.
  if tg_table_name = 'bp_task' then
    if (new.step_key like '%:resubmit' and new.step_type = 'todo')
       or exists (select 1 from bp_task x where x.bp_instance_id = new.bp_instance_id
                  and x.step_key = new.step_key || ':resubmit' and x.status = 'done') then
      return new;
    end if;
  end if;
  raise exception '% is started with %, which checks who may start it and posts its approvals', typ,
    case when typ = 'reorganization' then 'hr_reorg_submit()' else 'hr_event()' end
    using errcode = 'insufficient_privilege';
end $$;

create or replace function hr_event_task_decided() returns trigger language plpgsql security definer as $$
declare i bp_instance;
begin
  if new.status is not distinct from old.status or new.status <> 'approved' then
    return null;
  end if;
  select * into i from bp_instance where id = new.bp_instance_id for update;
  if i.bp_type not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment', 'compensation_review',
                       'termination', 'pay_correction')
     or i.status <> 'in_progress' then
    return null;
  end if;
  if exists (select 1 from bp_task where bp_instance_id = i.id and status = 'open') then
    return null;
  end if;
  if exists (select 1 from jsonb_array_elements_text(i.input -> 'route') k
             where not exists (select 1 from bp_task x where x.bp_instance_id = i.id and x.step_key = k and x.status = 'approved')) then
    return null;
  end if;
  update bp_instance set status = 'approved' where id = i.id;
  return null;
end $$;

create or replace function hr_event_instance_approved() returns trigger language plpgsql security definer as $$
declare ev bigint; e event_log;
begin
  if new.bp_type not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment', 'compensation_review',
                         'termination', 'pay_correction')
     or new.status is not distinct from old.status then
    return new;
  end if;
  if old.status = 'completed' then
    new.status := 'completed';
    return new;
  end if;
  if new.bp_type = 'compensation_review' and new.status in ('denied', 'cancelled', 'rescinded') then
    update merit_cycle set status = 'denied' where bp_instance_id = new.id and status = 'submitted';
    return new;
  end if;
  if new.status = 'approved' then
    if new.bp_type not in ('hire', 'compensation_review', 'termination') then
      perform pg_advisory_xact_lock(hashtext('hr_rebuild:' || (new.input -> 'request' ->> 'employment_id')));
    end if;
    insert into hr_staffing_writing (xact) values (txid_current()) on conflict do nothing;
    ev := hr_event_apply(new);
    delete from hr_staffing_writing where xact = txid_current();
    new.status := 'completed';
    if new.subject_id is null and new.bp_type <> 'compensation_review' then
      new.subject_type := 'employment';
      new.subject_id := (select subject_id from event_log where id = ev);
    end if;
    if new.bp_type = 'hire' then
      select * into e from event_log where id = ev;
      perform checklist_create(e.subject_id, 'onboarding', e.effective_date, new.id, ev);
    end if;
  end if;
  return new;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['hr_fix_touches_pay(bigint, text, jsonb)', 'hr_correct(bigint, jsonb, boolean)',
                           'hr_rescind(bigint, text, boolean)', 'hr_pay_fix_plan(jsonb, uuid, boolean)',
                           'hr_pay_fix_apply(bp_instance)', 'hr_pay_fix_event_instance()', 'merit_reciprocal(uuid, uuid)',
                           'hr_event_chain(bigint)', 'hr_task_take_refusal(uuid, uuid)',
                           'hr_pay_fix_excluded(bigint, uuid, uuid)', 'hr_pay_fix_decider_refusal(bp_instance, uuid)',
                           'hr_pay_fix_decider_check()', 'pay_correction_preview(uuid)',
                           'hr_pay_fix_preview_approval(jsonb, bigint, text, jsonb, boolean)',
                           'hr_event_plan_base(text, jsonb, uuid, boolean)', 'hr_event_submit(text, jsonb, boolean, text)',
                           'hr_event_apply(bp_instance)', 'hr_event_guard()', 'hr_event_task_decided()',
                           'hr_event_instance_approved()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function hr_correct(bigint, jsonb, boolean), hr_rescind(bigint, text, boolean), pay_correction_preview(uuid) to core_app;
