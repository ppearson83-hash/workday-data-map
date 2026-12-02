-- SEC-028 shared core, migration 0012: the audit columns are evidence, set by the database from the session.
--
-- Before this migration, actor_person_id, via_agent, decided_by, recorded_at and recorded_during were plain columns
-- the caller filled in (row-level security checked some of them), core_app could insert into event_log and update
-- bp_task directly, and the agent marker came from app.via_agent, a setting any session can change.
--
-- After it:
-- * The session is the request's verified token claims (request.jwt.claims, set by the API layer: PostgREST,
--   Supabase or the MCP server, never by the caller). core_person_id() is the claims' sub (0009);
--   core_via_agent() is the claims' via_agent, which the tool layer puts in the token it mints for an agent.
--   app.via_agent is no longer read.
-- * Whenever a session is present, triggers overwrite event_log.actor_person_id, actor_service, via_agent and
--   recorded_at; bp_instance.initiator_person_id, via_agent and created_at; bp_task.decided_by, decided_at and
--   via_agent; and the start of recorded_during on assignment and org_assignment, which an application session
--   may only close at now(). This holds for every writer, security definer functions included, because the session
--   is read from the claims, not from current_user. Owner sessions with no claims (migrations, seed.sh, loads) are
--   not changed here; FIN-023 puts loads in their own logged role.
-- * core_app has no INSERT on event_log (it calls core_append_event) and no UPDATE on bp_task (it calls
--   core_decide_task, which refuses an agent session). It has no write on bp_definition: process definitions change
--   by migration only, because MCP tool schemas are generated from them.
-- * A decided approval or review step never carries via_agent, and every decided step names a person or a rule
--   (rule_id and rule_version, for the rule_completed tier), never neither and never both.

-- ---------------------------------------------------------------------------------------------------------------
-- The session.
create function core_via_agent() returns text language sql stable as $$
  select nullif(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'via_agent', '')
$$;
comment on function core_via_agent() is 'The agent acting for the signed-in person, from the verified token claims (claim via_agent); null when the person acts directly. SEC-028.';
create function core_in_session() returns boolean language sql stable as $$
  select core_auth_uid() is not null
$$;
comment on function core_in_session() is 'True when the request carries verified token claims, so the audit columns are set from them. SEC-028.';

-- ---------------------------------------------------------------------------------------------------------------
-- event_log: who, through which agent, and when, come from the session.
create function core_event_log_stamp() returns trigger language plpgsql as $$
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

-- The one write path for applications. Everything about who and when is taken from the session.
create function core_append_event(
  p_event_type text, p_subject_type text, p_subject_id uuid,
  p_effective_date date default current_date, p_payload jsonb default '{}', p_previous jsonb default null,
  p_reason_code text default null, p_rationale text default null, p_bp_instance_id uuid default null,
  p_parent_event_id bigint default null, p_corrects_event_id bigint default null, p_rescinds_event_id bigint default null)
returns bigint language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  new_id bigint;
begin
  if me is null then
    raise exception 'core_append_event: no signed-in person' using errcode = 'insufficient_privilege';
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
comment on function core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint) is
  'Append an event as the signed-in person (and the agent in the token, if any), recorded now. The only way core_app writes event_log. SEC-028.';

revoke insert on event_log from core_app;
drop policy event_log_append on event_log;

-- ---------------------------------------------------------------------------------------------------------------
-- bp_instance: started by the signed-in person, now.
create function core_bp_instance_stamp() returns trigger language plpgsql as $$
begin
  if core_in_session() then
    new.initiator_person_id := core_person_id();
    new.via_agent := core_via_agent();
    new.created_at := now();
  end if;
  return new;
end $$;
create trigger bp_instance_stamp before insert on bp_instance for each row execute function core_bp_instance_stamp();
drop policy bp_instance_start on bp_instance;
create policy bp_instance_start on bp_instance for insert to core_app with check (
  initiator_person_id = core_person_id() and via_agent is not distinct from core_via_agent());

-- ---------------------------------------------------------------------------------------------------------------
-- bp_task: a rule or a person decides, an agent never decides an approval or a review.
alter table bp_task
  add column rule_id text,
  add column rule_version int,
  add constraint bp_task_rule_has_version check ((rule_id is null) = (rule_version is null)),
  add constraint bp_task_decided_by_person_or_rule check (
    status not in ('approved', 'denied', 'sent_back', 'done') or ((decided_by is null) <> (rule_id is null))),
  add constraint bp_task_no_agent_decision check (
    step_type not in ('approval', 'review') or status not in ('approved', 'denied', 'sent_back') or via_agent is null);
comment on column bp_task.rule_id is 'The rule that decided a step under the rule_completed tier (SEC-002); set instead of decided_by. SEC-028.';
comment on column bp_task.rule_version is 'Version of rule_id that decided. SEC-028.';

create function core_bp_task_stamp() returns trigger language plpgsql as $$
begin
  if not core_in_session() then
    return new;
  end if;
  if new.status in ('approved', 'denied', 'sent_back', 'done')
     and (tg_op = 'INSERT' or old.status is distinct from new.status) then
    if core_via_agent() is not null and new.step_type in ('approval', 'review') then
      raise exception 'bp_task: an agent session cannot decide an % step', new.step_type
        using errcode = 'insufficient_privilege';
    end if;
    new.decided_by := core_person_id();
    new.decided_at := now();
    new.rule_id := null;
    new.rule_version := null;
  elsif tg_op = 'UPDATE' then
    new.decided_by := old.decided_by;
    new.decided_at := old.decided_at;
    new.rule_id := old.rule_id;
    new.rule_version := old.rule_version;
  else
    new.decided_by := null;
    new.decided_at := null;
    new.rule_id := null;
    new.rule_version := null;
  end if;
  new.via_agent := core_via_agent();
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
begin
  if me is null then
    raise exception 'core_decide_task: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'core_decide_task: an agent session cannot decide a step; the person decides it themselves'
      using errcode = 'insufficient_privilege';
  end if;
  if p_decision not in ('approved', 'denied', 'sent_back', 'done') then
    raise exception 'core_decide_task: decision must be approved, denied, sent_back or done, not %', p_decision;
  end if;
  select * into t from bp_task where id = p_task for update;
  if not found or t.assignee_person_id is distinct from me then
    raise exception 'core_decide_task: no open step % assigned to you', p_task using errcode = 'insufficient_privilege';
  end if;
  if t.status <> 'open' then
    raise exception 'core_decide_task: step % is already %', p_task, t.status;
  end if;
  update bp_task set status = p_decision, decision = p_decision, comment = coalesce(p_comment, comment)
   where id = p_task;
  perform core_append_event('bp_task.decided', 'bp_task', p_task, current_date,
    jsonb_build_object('decision', p_decision, 'step_key', t.step_key, 'step_type', t.step_type),
    null, null, null, t.bp_instance_id);
  return p_task;
end $$;
comment on function core_decide_task(uuid, text, text) is
  'Decide an open step assigned to the signed-in person. Refuses agent sessions. Records a bp_task.decided event. SEC-028.';

revoke update on bp_task from core_app;
drop policy bp_task_decide on bp_task;

-- ---------------------------------------------------------------------------------------------------------------
-- assignment and org_assignment: an application session records now, and may only close a version at now.
create function core_recorded_during_stamp() returns trigger language plpgsql as $$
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

-- Pin the functions to this schema, temp last, and give core_app only the two write functions.
do $$ declare f text; begin
  foreach f in array array['core_via_agent()', 'core_in_session()', 'core_event_log_stamp()', 'core_bp_instance_stamp()',
                           'core_bp_task_stamp()', 'core_recorded_during_stamp()',
                           'core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint)',
                           'core_decide_task(uuid, text, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_via_agent(), core_in_session(),
  core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint),
  core_decide_task(uuid, text, text) from public;
grant execute on function core_via_agent(), core_in_session(),
  core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint),
  core_decide_task(uuid, text, text) to core_app;
