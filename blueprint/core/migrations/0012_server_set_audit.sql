-- SEC-028 shared core, migration 0012: the audit columns are evidence, set by the database from the session.
--
-- Before this migration, actor_person_id, via_agent, decided_by, recorded_at and recorded_during were plain columns
-- the caller filled in (row-level security checked some of them), core_app could insert into event_log and update
-- bp_task directly, and the agent marker came from app.via_agent, a setting any session can change.
--
-- After it:
-- * The session is the request's verified token claims (request.jwt.claims, or the older per-claim settings
--   request.jwt.claim.*, set by the API layer: PostgREST, Supabase or the MCP server, never by the caller).
--   core_person_id() is the claims' sub (0009); core_via_agent() is the claims' via_agent, which the tool layer puts
--   in the token it mints for an agent. app.via_agent is no longer read.
-- * Whenever a session is present, triggers overwrite event_log.actor_person_id, actor_service, via_agent and
--   recorded_at; bp_instance.initiator_person_id, via_agent and created_at; bp_task.decided_by, decided_at and
--   via_agent; outbox.created_at and its processing columns; and the start of recorded_during on assignment and
--   org_assignment, which an application session may only close at now(). This holds for every writer, security
--   definer functions included, because the session is read from the claims, not from current_user.
--   Owner sessions with no claims (migrations, seed.sh, loads) are not changed here; FIN-023 puts loads in their own
--   logged role. An area's security definer function must still refuse to run without core_person_id().
-- * core_app has no INSERT on event_log (it calls core_append_event, which checks the subject and the events it
--   points at) and no UPDATE on bp_task (it calls core_decide_task, which refuses an agent session). It has no
--   write on bp_definition: process definitions change by migration only, because MCP tool schemas come from them.
-- * A process starts as draft or in_progress, never already decided.
-- * A decided approval or review never carries via_agent, and every decided step names a person or a rule
--   (rule_id and rule_version, for the rule_completed tier), never neither and never both.

-- ---------------------------------------------------------------------------------------------------------------
-- The session.
create function core_via_agent() returns text language sql stable as $$
  select nullif(coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'via_agent',
                         nullif(current_setting('request.jwt.claim.via_agent', true), '')), '')
$$;
comment on function core_via_agent() is 'The agent acting for the signed-in person, from the verified token claims (claim via_agent, in request.jwt.claims or request.jwt.claim.via_agent); null when the person acts directly. SEC-028.';
create function core_in_session() returns boolean language sql stable security definer as $$
  select core_auth_uid() is not null
$$;
comment on function core_in_session() is 'True when the request carries verified token claims, so the audit columns are set from them. SEC-028.';

-- ---------------------------------------------------------------------------------------------------------------
-- event_log: who, through which agent, and when, come from the session.
create function core_event_log_stamp() returns trigger language plpgsql security definer as $$
begin
  if not core_in_session() then
    return new;
  end if;
  new.actor_person_id := core_person_id();
  if new.actor_person_id is null then
    raise exception 'event_log: the signed-in token names no person' using errcode = 'insufficient_privilege';
  end if;
  new.actor_service := null;
  new.via_agent := core_via_agent();
  new.recorded_at := now();
  return new;
end $$;
create trigger event_log_stamp before insert on event_log for each row execute function core_event_log_stamp();

-- Who may see an event (the read rule of 0009's event_log_read, as a function for the checks below).
create function core_event_visible(p_event bigint) returns boolean language sql stable security definer as $$
  select exists (select 1 from event_log e where e.id = p_event and (
    e.actor_person_id = core_person_id()
    or (e.subject_type = 'employment' and core_can_employment(e.subject_id, 'employment'))
    or (e.subject_type = 'person' and core_can(e.subject_id, 'employment'))))
$$;

-- The insert itself, shared by core_append_event and core_decide_task. Not granted to core_app.
create function core_insert_event(
  p_event_type text, p_subject_type text, p_subject_id uuid, p_effective_date date, p_payload jsonb, p_previous jsonb,
  p_reason_code text, p_rationale text, p_bp_instance_id uuid, p_parent_event_id bigint, p_corrects_event_id bigint,
  p_rescinds_event_id bigint)
returns bigint language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  new_id bigint;
begin
  if me is null then
    raise exception 'event_log: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, previous, reason_code,
                         rationale, bp_instance_id, parent_event_id, corrects_event_id, rescinds_event_id,
                         actor_person_id, via_agent, recorded_at)
  values (p_event_type, p_subject_type, p_subject_id, coalesce(p_effective_date, current_date),
          coalesce(p_payload, '{}'), p_previous, p_reason_code, p_rationale, p_bp_instance_id, p_parent_event_id,
          p_corrects_event_id, p_rescinds_event_id, me, core_via_agent(), now())
  returning event_log.id into new_id;
  return new_id;
end $$;

-- The one write path for applications. Who and when come from the session; what it is about must be something
-- the person may see, and a correction or rescind needs write access to the subject (or must be of their own event).
create function core_append_event(
  p_event_type text, p_subject_type text, p_subject_id uuid,
  p_effective_date date default current_date, p_payload jsonb default '{}', p_previous jsonb default null,
  p_reason_code text default null, p_rationale text default null, p_bp_instance_id uuid default null,
  p_parent_event_id bigint default null, p_corrects_event_id bigint default null, p_rescinds_event_id bigint default null)
returns bigint language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  target bigint := coalesce(p_corrects_event_id, p_rescinds_event_id);
  t event_log;
begin
  if me is null then
    raise exception 'core_append_event: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if p_event_type like 'bp_task.%' then
    raise exception 'core_append_event: % events are written by core_decide_task only', p_event_type
      using errcode = 'insufficient_privilege';
  end if;
  if p_subject_id is not null and (
       (p_subject_type = 'employment' and not core_can_employment(p_subject_id, 'employment'))
       or (p_subject_type = 'person' and not core_can(p_subject_id, 'internal'))) then
    raise exception 'core_append_event: no access to % %', p_subject_type, p_subject_id
      using errcode = 'insufficient_privilege';
  end if;
  if p_bp_instance_id is not null and not core_bp_involved(p_bp_instance_id) then
    raise exception 'core_append_event: not involved in process %', p_bp_instance_id using errcode = 'insufficient_privilege';
  end if;
  if p_parent_event_id is not null and not core_event_visible(p_parent_event_id) then
    raise exception 'core_append_event: no access to event %', p_parent_event_id using errcode = 'insufficient_privilege';
  end if;
  if target is not null then
    select * into t from event_log where id = target;
    if not found or not core_event_visible(target)
       or not (t.actor_person_id = me
               or (t.subject_type = 'employment' and core_can_employment(t.subject_id, 'employment', true))
               or (t.subject_type = 'person' and core_can(t.subject_id, 'employment', true))) then
      raise exception 'core_append_event: you may not correct or rescind event %', target
        using errcode = 'insufficient_privilege';
    end if;
  end if;
  return core_insert_event(p_event_type, p_subject_type, p_subject_id, p_effective_date, p_payload, p_previous,
                           p_reason_code, p_rationale, p_bp_instance_id, p_parent_event_id, p_corrects_event_id,
                           p_rescinds_event_id);
end $$;
comment on function core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint) is
  'Append an event as the signed-in person (and the agent in the token, if any), recorded now. Checks the subject, the process and the events it points at. The only way core_app writes event_log. SEC-028.';

revoke insert on event_log from core_app;
drop policy event_log_append on event_log;

-- ---------------------------------------------------------------------------------------------------------------
-- bp_instance: started by the signed-in person, now, and not already decided.
create function core_bp_instance_stamp() returns trigger language plpgsql security definer as $$
begin
  if core_in_session() then
    if new.status not in ('draft', 'in_progress') then
      raise exception 'bp_instance: a process starts as draft or in_progress, not %', new.status
        using errcode = 'insufficient_privilege';
    end if;
    new.initiator_person_id := core_person_id();
    new.via_agent := core_via_agent();
    new.created_at := now();
  end if;
  return new;
end $$;
create trigger bp_instance_stamp before insert on bp_instance for each row execute function core_bp_instance_stamp();
drop policy bp_instance_start on bp_instance;
create policy bp_instance_start on bp_instance for insert to core_app with check (
  initiator_person_id = core_person_id() and via_agent is not distinct from core_via_agent()
  and status in ('draft', 'in_progress'));

-- ---------------------------------------------------------------------------------------------------------------
-- bp_task: a rule or a person decides, an agent never decides an approval or a review.
alter table bp_task
  add column rule_id text,
  add column rule_version int,
  add constraint bp_task_rule_has_version check ((rule_id is null) = (rule_version is null)),
  add constraint bp_task_decided_by_person_or_rule check (
    status not in ('approved', 'denied', 'sent_back', 'done') or ((decided_by is null) <> (rule_id is null))),
  add constraint bp_task_no_agent_decision check (
    step_type not in ('approval', 'review') or status not in ('approved', 'denied', 'sent_back', 'done')
    or via_agent is null);
comment on column bp_task.rule_id is 'The rule that decided a step under the rule_completed tier (SEC-002); set instead of decided_by. SEC-028.';
comment on column bp_task.rule_version is 'Version of rule_id that decided. SEC-028.';

create function core_bp_task_stamp() returns trigger language plpgsql security definer as $$
begin
  if not core_in_session() then
    return new;
  end if;
  if new.status in ('approved', 'denied', 'sent_back', 'done')
     and (tg_op = 'INSERT' or old.status is distinct from new.status) then
    -- A decision, now, by the session.
    if core_via_agent() is not null and new.step_type in ('approval', 'review') then
      raise exception 'bp_task: an agent session cannot decide an % step', new.step_type
        using errcode = 'insufficient_privilege';
    end if;
    new.decided_by := core_person_id();
    new.decided_at := now();
    new.rule_id := null;
    new.rule_version := null;
    new.via_agent := core_via_agent();
  elsif tg_op = 'UPDATE' then
    -- Not a decision: who decided, when, and through which agent stay as they were.
    new.decided_by := old.decided_by;
    new.decided_at := old.decided_at;
    new.rule_id := old.rule_id;
    new.rule_version := old.rule_version;
    new.via_agent := old.via_agent;
  else
    new.decided_by := null;
    new.decided_at := null;
    new.rule_id := null;
    new.rule_version := null;
    new.via_agent := core_via_agent();
  end if;
  if tg_op = 'INSERT' then
    new.created_at := now();
  end if;
  return new;
end $$;
create trigger bp_task_stamp before insert or update on bp_task for each row execute function core_bp_task_stamp();

-- The one way core_app decides a step.
create function core_decide_task(p_task uuid, p_decision text, p_comment text default null)
returns uuid language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  t bp_task;
  i bp_instance;
begin
  if me is null then
    raise exception 'core_decide_task: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'core_decide_task: an agent session cannot decide a step; the person decides it themselves'
      using errcode = 'insufficient_privilege';
  end if;
  select * into t from bp_task where id = p_task for update;
  if not found or not (t.assignee_person_id = me
                       or (t.assignee_person_id is null and t.assignee_role is not null and core_has_role(t.assignee_role))) then
    raise exception 'core_decide_task: no open step % assigned to you', p_task using errcode = 'insufficient_privilege';
  end if;
  if t.status <> 'open' then
    raise exception 'core_decide_task: step % is already %', p_task, t.status;
  end if;
  if (t.step_type in ('approval', 'review') and p_decision not in ('approved', 'denied', 'sent_back'))
     or (t.step_type not in ('approval', 'review') and p_decision <> 'done') then
    raise exception 'core_decide_task: % is not a decision for a % step', p_decision, t.step_type;
  end if;
  select * into i from bp_instance where id = t.bp_instance_id;
  if i.status not in ('draft', 'in_progress') then
    raise exception 'core_decide_task: process % is %', i.id, i.status;
  end if;
  if t.step_type = 'approval' and i.initiator_person_id = me then
    raise exception 'core_decide_task: you cannot approve your own request' using errcode = 'insufficient_privilege';
  end if;
  update bp_task set status = p_decision, decision = p_decision, comment = coalesce(p_comment, comment),
                     assignee_person_id = coalesce(assignee_person_id, me)
   where id = p_task;
  perform core_insert_event('bp_task.decided', 'bp_task', p_task, current_date,
    jsonb_build_object('decision', p_decision, 'step_key', t.step_key, 'step_type', t.step_type),
    null, null, null, t.bp_instance_id, null, null, null);
  return p_task;
end $$;
comment on function core_decide_task(uuid, text, text) is
  'Decide an open step assigned to the signed-in person (or to a role they hold). Refuses agent sessions, self-approval, decisions that do not fit the step, and closed processes. Records a bp_task.decided event. SEC-028.';

revoke update on bp_task from core_app;
drop policy bp_task_decide on bp_task;

-- ---------------------------------------------------------------------------------------------------------------
-- outbox: written now, unprocessed, and only for an event this session wrote (or none).
create function core_outbox_stamp() returns trigger language plpgsql security definer as $$
begin
  if not core_in_session() then
    return new;
  end if;
  if new.event_id is not null and not exists (
       select 1 from event_log where id = new.event_id and actor_person_id = core_person_id()) then
    raise exception 'outbox: event % was not written by you', new.event_id using errcode = 'insufficient_privilege';
  end if;
  new.created_at := now();
  new.processed_at := null;
  new.attempts := 0;
  new.last_error := null;
  return new;
end $$;
create trigger outbox_stamp before insert on outbox for each row execute function core_outbox_stamp();

-- ---------------------------------------------------------------------------------------------------------------
-- assignment and org_assignment: an application session records now, and may only close a version at now.
create function core_recorded_during_stamp() returns trigger language plpgsql security definer as $$
begin
  if not core_in_session() then
    return new;
  end if;
  if tg_op = 'INSERT' then
    new.recorded_during := tstzrange(now(), null);
    return new;
  end if;
  if (to_jsonb(new) - 'recorded_during') is distinct from (to_jsonb(old) - 'recorded_during') then
    raise exception '%: a recorded version is never edited; close it and insert a new version', tg_table_name
      using errcode = 'insufficient_privilege';
  end if;
  if new.recorded_during is distinct from old.recorded_during then
    if not upper_inf(old.recorded_during) then
      raise exception '%: this version is already closed', tg_table_name using errcode = 'insufficient_privilege';
    end if;
    if lower(old.recorded_during) >= now() then
      raise exception '%: a version cannot be closed in the transaction that recorded it', tg_table_name;
    end if;
    new.recorded_during := tstzrange(lower(old.recorded_during), now());
  end if;
  return new;
end $$;
create trigger assignment_recorded_stamp before insert or update on assignment
  for each row execute function core_recorded_during_stamp();
create trigger org_assignment_recorded_stamp before insert or update on org_assignment
  for each row execute function core_recorded_during_stamp();

-- ---------------------------------------------------------------------------------------------------------------
-- bp_definition: process definitions (and the MCP tool schemas generated from them) change by migration only.
revoke insert, update, delete, truncate on bp_definition from core_app;

-- Pin every function to this schema, temp last. Trigger functions are security definer so any role that writes
-- these tables (core_app, a loader, an integration service) can run them; only the two write functions are granted.
do $$ declare f text; begin
  foreach f in array array['core_via_agent()', 'core_in_session()', 'core_event_log_stamp()', 'core_event_visible(bigint)',
                           'core_insert_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint)',
                           'core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint)',
                           'core_bp_instance_stamp()', 'core_bp_task_stamp()', 'core_decide_task(uuid, text, text)',
                           'core_outbox_stamp()', 'core_recorded_during_stamp()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_via_agent(), core_in_session(), core_event_visible(bigint),
  core_insert_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint),
  core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint),
  core_decide_task(uuid, text, text) from public;
grant execute on function core_via_agent(), core_in_session(),
  core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint),
  core_decide_task(uuid, text, text) to core_app;
