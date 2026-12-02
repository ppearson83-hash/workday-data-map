-- AI-028 shared core, migration 0017: what an agent ran, what it recommended, and what the person did with it.
--
-- * agent_run: one agent run (model, prompt version, tool-schema version, tokens, cost) for the signed-in person
--   through a named agent. Written only by core_record_agent_run, from an agent session; the person, the agent and
--   the time come from the session (SEC-028).
-- * event_log gains an idempotency key (the same key from the same actor gives one event: AI-002's kit), a rule id
--   and version (an event a rule completed must name both: SEC-002), and the agent run it came from.
-- * bp_task gains a structured recommendation (summary, evidence, checks passed, checks failed, agent run), set
--   only by core_recommend, and the human outcome (accepted, edited, rejected), set only when the person decides
--   it through core_decide_task.
-- * core_agent_draft_outcomes: per agent and model, the share of recommendations accepted, edited and rejected,
--   and the cost per accepted one.
-- event_log stays append-only for every role: nothing here grants update or delete on it.

-- ---------------------------------------------------------------------------------------------------------------
-- Agent runs.
create table agent_run (
  id uuid primary key default gen_random_uuid(),
  person_id uuid not null references person,      -- the signed-in person the agent acted for
  agent text not null,                            -- the agent's name from the token (via_agent)
  model text not null check (btrim(model) <> ''),
  prompt_version text not null check (btrim(prompt_version) <> ''),
  tool_schema_version text not null check (btrim(tool_schema_version) <> ''),
  input_tokens int not null default 0 check (input_tokens >= 0),
  output_tokens int not null default 0 check (output_tokens >= 0),
  cost numeric(12, 6) not null default 0 check (cost >= 0),
  cost_currency char(3) not null default 'USD' references currency,
  recorded_at timestamptz not null default now());
create index agent_run_person on agent_run (person_id, recorded_at);
comment on table agent_run is 'One agent run for a person: model, prompt and tool-schema versions, tokens and cost (owner: core). AI-028.';
comment on column agent_run.person_id is 'The signed-in person the agent acted for (from the token).';
comment on column agent_run.agent is 'The agent, from the token''s via_agent claim.';
comment on column agent_run.model is 'Model identifier the run used.';
comment on column agent_run.prompt_version is 'Version of the agent''s prompt.';
comment on column agent_run.tool_schema_version is 'Version of the tool schemas the agent saw.';
comment on column agent_run.input_tokens is 'Tokens sent to the model.';
comment on column agent_run.output_tokens is 'Tokens the model returned.';
comment on column agent_run.cost is 'What the run cost, in cost_currency.';
comment on column agent_run.cost_currency is 'Currency of cost.';
comment on column agent_run.recorded_at is 'When the run was recorded (server-set).';

alter table agent_run enable row level security;
alter table agent_run force row level security;
revoke all on agent_run from public;
grant select on agent_run to core_app;
create policy agent_run_own on agent_run for select to core_app using (person_id = core_person_id());

create function core_record_agent_run(p_model text, p_prompt_version text, p_tool_schema_version text,
  p_input_tokens int default 0, p_output_tokens int default 0, p_cost numeric default 0, p_cost_currency char(3) default 'USD')
returns uuid language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  agent text := core_via_agent();
  r uuid;
begin
  if me is null or agent is null then
    raise exception 'core_record_agent_run: only an agent session signed in as a person records a run'
      using errcode = 'insufficient_privilege';
  end if;
  insert into agent_run (person_id, agent, model, prompt_version, tool_schema_version, input_tokens, output_tokens, cost, cost_currency)
  values (me, agent, p_model, p_prompt_version, p_tool_schema_version, coalesce(p_input_tokens, 0), coalesce(p_output_tokens, 0),
          coalesce(p_cost, 0), coalesce(p_cost_currency, 'USD'))
  returning id into r;
  return r;
end $$;
comment on function core_record_agent_run(text, text, text, int, int, numeric, char) is
  'Record one agent run for the signed-in person through the agent in the token. AI-028.';

-- A run this session may point at: its own person and its own agent.
create function core_own_agent_run(p_run uuid) returns boolean language sql stable security definer as $$
  select exists (select 1 from agent_run where id = p_run and person_id = core_person_id() and agent = core_via_agent())
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- event_log: idempotency key, rule, agent run.
alter table event_log
  add column idempotency_key text check (btrim(idempotency_key) <> '' and length(idempotency_key) <= 200),
  add column rule_id text,
  add column rule_version int,
  add column agent_run_id uuid references agent_run,
  add constraint event_log_rule_has_version check ((rule_id is null) = (rule_version is null)),
  add constraint event_log_rule_completed_names_rule check (
    (payload -> 'completed_by' ->> 'kind') is distinct from 'rule' or rule_id is not null);
-- One event per key and actor (a person, or a named service for unattended jobs).
create unique index event_log_idempotency on event_log
  ((coalesce(actor_person_id::text, 'service:' || actor_service)), idempotency_key) where idempotency_key is not null;
comment on column event_log.idempotency_key is 'Caller''s key for this write: the same key from the same actor gives one event. AI-028.';
comment on column event_log.rule_id is 'The rule that completed this event under the rule_completed tier (SEC-002). AI-028.';
comment on column event_log.rule_version is 'Version of rule_id. AI-028.';
comment on column event_log.agent_run_id is 'The agent run this event came from. AI-028.';

-- The stamp (0013) runs first; an application session cannot name a rule, and may only point at its own run.
create function core_event_log_agent_check() returns trigger language plpgsql security definer as $$
begin
  if core_writer_kind() = 'app' then
    if new.rule_id is not null then
      raise exception 'event_log: an application session cannot record a rule completion' using errcode = 'insufficient_privilege';
    end if;
    if new.agent_run_id is not null and not core_own_agent_run(new.agent_run_id) then
      raise exception 'event_log: agent run % is not this session''s', new.agent_run_id using errcode = 'insufficient_privilege';
    end if;
  end if;
  return new;
end $$;
create trigger event_log_agent_check before insert on event_log for each row execute function core_event_log_agent_check();

-- core_append_event gains the idempotency key and the agent run. Same checks as 0012; a replay with the same key
-- returns the first event when it is the same write, and is refused when it is not.
drop function core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint);
create function core_append_event(
  p_event_type text, p_subject_type text, p_subject_id uuid,
  p_effective_date date default current_date, p_payload jsonb default '{}', p_previous jsonb default null,
  p_reason_code text default null, p_rationale text default null, p_bp_instance_id uuid default null,
  p_parent_event_id bigint default null, p_corrects_event_id bigint default null, p_rescinds_event_id bigint default null,
  p_idempotency_key text default null, p_agent_run_id uuid default null)
returns bigint language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  target bigint := coalesce(p_corrects_event_id, p_rescinds_event_id);
  t event_log;
  prior event_log;
  new_id bigint;
begin
  if me is null then
    raise exception 'core_append_event: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if p_event_type like 'bp_task.%' then
    raise exception 'core_append_event: % events are written by core_decide_task only', p_event_type
      using errcode = 'insufficient_privilege';
  end if;
  if p_idempotency_key is not null then
    select * into prior from event_log where actor_person_id = me and idempotency_key = p_idempotency_key;
    if found then
      if prior.event_type = p_event_type and prior.subject_type = p_subject_type
         and prior.subject_id is not distinct from p_subject_id and prior.payload = coalesce(p_payload, '{}') then
        return prior.id;
      end if;
      raise exception 'core_append_event: idempotency key % was already used for a different event', p_idempotency_key
        using errcode = 'unique_violation';
    end if;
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
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, previous, reason_code,
                         rationale, bp_instance_id, parent_event_id, corrects_event_id, rescinds_event_id,
                         actor_person_id, via_agent, recorded_at, idempotency_key, agent_run_id)
  values (p_event_type, p_subject_type, p_subject_id, coalesce(p_effective_date, current_date),
          coalesce(p_payload, '{}'), p_previous, p_reason_code, p_rationale, p_bp_instance_id, p_parent_event_id,
          p_corrects_event_id, p_rescinds_event_id, me, core_via_agent(), now(), p_idempotency_key, p_agent_run_id)
  returning event_log.id into new_id;
  return new_id;
end $$;
comment on function core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid) is
  'Append an event as the signed-in person (and the agent in the token, if any), recorded now. Checks the subject, the process and the events it points at. The same idempotency key returns the first event. The only way core_app writes event_log. SEC-028, AI-028.';

-- ---------------------------------------------------------------------------------------------------------------
-- bp_task: a structured recommendation and the person's outcome.
alter table bp_task
  add column recommendation jsonb check (recommendation is null or jsonb_typeof(recommendation) = 'object'),
  add column checks_passed text[],
  add column checks_failed text[],
  add column agent_run_id uuid references agent_run,
  add column human_outcome text check (human_outcome in ('accepted', 'edited', 'rejected')),
  add constraint bp_task_outcome_needs_recommendation check (human_outcome is null or recommendation is not null),
  add constraint bp_task_outcome_when_decided check (human_outcome is null or status in ('approved', 'denied', 'sent_back', 'done'));
comment on column bp_task.recommendation is 'An agent''s recommendation: {"summary": text, "evidence": [{"source", "ref", "note"}], ...}. Set by core_recommend. AI-028.';
comment on column bp_task.checks_passed is 'Checks the recommendation passed. AI-028.';
comment on column bp_task.checks_failed is 'Checks the recommendation failed. AI-028.';
comment on column bp_task.agent_run_id is 'The agent run that made the recommendation. AI-028.';
comment on column bp_task.human_outcome is 'What the person who decided did with the recommendation: accepted, edited or rejected. AI-028.';

-- Recommendation and outcome change only through the functions below. The 0012 stamp keeps decided_by and the
-- rest; this one keeps the new columns unless the function that owns them set core.ai028_writer for this statement.
create function core_bp_task_ai_stamp() returns trigger language plpgsql security definer as $$
declare writer text := coalesce(current_setting('core.ai028_writer', true), '');
begin
  if not core_in_session() then
    return new;
  end if;
  if tg_op = 'INSERT' then
    if writer <> 'recommend' then
      new.recommendation := null; new.checks_passed := null; new.checks_failed := null; new.agent_run_id := null;
    end if;
    new.human_outcome := null;
    return new;
  end if;
  if writer <> 'recommend' then
    new.recommendation := old.recommendation; new.checks_passed := old.checks_passed;
    new.checks_failed := old.checks_failed; new.agent_run_id := old.agent_run_id;
  end if;
  if writer <> 'decide' then
    new.human_outcome := old.human_outcome;
  end if;
  return new;
end $$;
create trigger bp_task_ai_stamp before insert or update on bp_task for each row execute function core_bp_task_ai_stamp();

create function core_recommend(p_task uuid, p_recommendation jsonb, p_checks_passed text[] default '{}',
  p_checks_failed text[] default '{}', p_agent_run_id uuid default null)
returns uuid language plpgsql volatile security definer as $$
declare t bp_task;
begin
  if core_person_id() is null or core_via_agent() is null then
    raise exception 'core_recommend: only an agent session signed in as a person recommends' using errcode = 'insufficient_privilege';
  end if;
  if p_agent_run_id is not null and not core_own_agent_run(p_agent_run_id) then
    raise exception 'core_recommend: agent run % is not this session''s', p_agent_run_id using errcode = 'insufficient_privilege';
  end if;
  select * into t from bp_task where id = p_task for update;
  if not found or not core_bp_involved(t.bp_instance_id) then
    raise exception 'core_recommend: no step % in a process you are part of', p_task using errcode = 'insufficient_privilege';
  end if;
  if t.status <> 'open' then
    raise exception 'core_recommend: step % is already %', p_task, t.status;
  end if;
  perform set_config('core.ai028_writer', 'recommend', true);
  update bp_task set recommendation = p_recommendation, checks_passed = coalesce(p_checks_passed, '{}'),
                     checks_failed = coalesce(p_checks_failed, '{}'), agent_run_id = p_agent_run_id
   where id = p_task;
  perform set_config('core.ai028_writer', '', true);
  return p_task;
end $$;
comment on function core_recommend(uuid, jsonb, text[], text[], uuid) is
  'An agent session attaches its recommendation to an open step in a process the person is part of. AI-028.';

-- core_decide_task gains the outcome. A step with a recommendation must say what was done with it.
drop function core_decide_task(uuid, text, text);
create function core_decide_task(p_task uuid, p_decision text, p_comment text default null, p_outcome text default null)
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
  if t.recommendation is not null and p_outcome is null then
    raise exception 'core_decide_task: step % has a recommendation; say whether you accepted, edited or rejected it', p_task;
  end if;
  if t.recommendation is null and p_outcome is not null then
    raise exception 'core_decide_task: step % has no recommendation to accept, edit or reject', p_task;
  end if;
  select * into i from bp_instance where id = t.bp_instance_id;
  if i.status not in ('draft', 'in_progress') then
    raise exception 'core_decide_task: process % is %', i.id, i.status;
  end if;
  if t.step_type = 'approval' and i.initiator_person_id = me then
    raise exception 'core_decide_task: you cannot approve your own request' using errcode = 'insufficient_privilege';
  end if;
  perform set_config('core.ai028_writer', 'decide', true);
  update bp_task set status = p_decision, decision = p_decision, comment = coalesce(p_comment, comment),
                     assignee_person_id = coalesce(assignee_person_id, me), human_outcome = p_outcome
   where id = p_task;
  perform set_config('core.ai028_writer', '', true);
  perform core_insert_event('bp_task.decided', 'bp_task', p_task, current_date,
    jsonb_strip_nulls(jsonb_build_object('decision', p_decision, 'step_key', t.step_key, 'step_type', t.step_type,
                                         'human_outcome', p_outcome)),
    null, null, null, t.bp_instance_id, null, null, null);
  return p_task;
end $$;
comment on function core_decide_task(uuid, text, text, text) is
  'Decide an open step assigned to the signed-in person (or to a role they hold), with the outcome of any recommendation (accepted, edited, rejected). Refuses agent sessions, self-approval, decisions that do not fit the step, and closed processes. Records a bp_task.decided event. SEC-028, AI-028.';

-- ---------------------------------------------------------------------------------------------------------------
-- How agent recommendations fare, and what an accepted one costs.
create view core_agent_draft_outcomes with (security_invoker = true) as
select r.agent, r.model, r.prompt_version,
       count(*) as decided,
       round(avg((t.human_outcome = 'accepted')::int), 4) as share_accepted,
       round(avg((t.human_outcome = 'edited')::int), 4) as share_edited,
       round(avg((t.human_outcome = 'rejected')::int), 4) as share_rejected,
       sum(r.cost) as cost,
       round(sum(r.cost) / nullif(count(*) filter (where t.human_outcome = 'accepted'), 0), 6) as cost_per_accepted,
       min(r.cost_currency) as cost_currency
  from bp_task t join agent_run r on r.id = t.agent_run_id
 where t.human_outcome is not null
 group by r.agent, r.model, r.prompt_version;
comment on view core_agent_draft_outcomes is 'Per agent, model and prompt version: recommendations decided, the share accepted, edited and rejected, and cost per accepted recommendation (AI-011). AI-028.';
revoke all on core_agent_draft_outcomes from public;

-- ---------------------------------------------------------------------------------------------------------------
-- Pin and grant.
do $$ declare f text; begin
  foreach f in array array['core_record_agent_run(text, text, text, int, int, numeric, char)', 'core_own_agent_run(uuid)',
                           'core_event_log_agent_check()',
                           'core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid)',
                           'core_bp_task_ai_stamp()', 'core_recommend(uuid, jsonb, text[], text[], uuid)',
                           'core_decide_task(uuid, text, text, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_record_agent_run(text, text, text, int, int, numeric, char), core_own_agent_run(uuid),
  core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid),
  core_recommend(uuid, jsonb, text[], text[], uuid), core_decide_task(uuid, text, text, text) from public;
grant execute on function core_record_agent_run(text, text, text, int, int, numeric, char),
  core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid),
  core_recommend(uuid, jsonb, text[], text[], uuid), core_decide_task(uuid, text, text, text) to core_app;
