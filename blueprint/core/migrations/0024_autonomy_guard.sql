-- SEC-006: the SEC-002 autonomy policy enforced by the database, with ceilings and kill switches.
--
-- The policy lives in security/autonomy (commands.csv, rules.csv, ceilings.csv, agents.csv). It is loaded into the
-- tables below by blueprint/core/policy/autonomy_policy.sql, which security/autonomy/build_policy_sql.py generates and
-- migrate.sh applies after every migration run, so the database always holds the policy the files say.
--
-- What the database enforces, whoever writes:
--   * a step completed by a rule (bp_task.rule_id set) must name a rule in the policy at its current version, and no
--     kill switch may be on for that rule, for any command that uses it, for the agent that carried it, or for all;
--     a switch therefore stops every rule completion from the next statement on;
--   * core_autonomy_gate(...) is the check the act engine (and any other command layer) calls before a write: the
--     command must be in the policy, its declared row and amount ceilings hold, and for an agent the kill switches
--     and the agent's rate and amount ceilings hold. A passing agent call is counted against the agent's ceilings;
--   * kill switches change only through core_set_autonomy_switch(...), by a person holding security_admin, never in
--     an agent session; every change is an event in event_log.
-- What SEC-028 (0012) already enforces stays as it is: an agent session never decides an approval or review step.
--
-- Refusals raise insufficient_privilege. A refusal rolls back its own transaction, so the act engine records it as
-- an autonomy.refused event in a separate transaction; a refusal of a direct database call is in the Postgres log.

create table autonomy_rule (
  rule_id text primary key,
  version int not null check (version > 0),
  amount_limit numeric not null default 0,
  review_sample_rate numeric not null check (review_sample_rate between 0 and 1),
  accountable_role text not null,
  kill_switch text not null);
comment on table autonomy_rule is 'SEC-006: rules.csv as loaded; a rule completion must name a rule here at this version.';

create table autonomy_command (
  command_id text primary key,
  tier text not null check (tier in ('draft_only', 'rule_completed', 'human_only')),
  family text,
  rule_id text references autonomy_rule,
  max_rows int check (max_rows > 0),
  max_amount numeric check (max_amount >= 0),
  check (tier <> 'rule_completed' or rule_id is not null));
comment on table autonomy_command is 'SEC-006: commands.csv with the declared ceilings of ceilings.csv; null ceilings mean the command declares none (act commands must declare them).';

create table autonomy_agent_ceiling (
  agent text primary key,                      -- '*' is the default for any agent without a row of its own
  max_submits_per_hour int not null check (max_submits_per_hour >= 0),
  max_amount_per_day numeric not null check (max_amount_per_day >= 0));
comment on table autonomy_agent_ceiling is 'SEC-006: agents.csv; per-agent rate and amount ceilings over a rolling hour and day.';

create table autonomy_switch (
  scope text not null check (scope in ('all', 'agent', 'command', 'rule')),
  key text not null,                           -- '*' for scope all; the agent, command or rule id otherwise
  off boolean not null,
  reason text not null check (length(reason) between 3 and 500),
  set_by uuid references person,
  set_at timestamptz not null default now(),
  primary key (scope, key),
  check (scope <> 'all' or key = '*'));
comment on table autonomy_switch is 'SEC-006: kill switches. off=true stops agent writes (all, agent, command) and rule completions (all, rule, command). Changed only through core_set_autonomy_switch.';

create table autonomy_agent_usage (
  id bigserial primary key,
  agent text not null,
  person_id uuid not null,
  command_id text not null,
  amount numeric not null default 0,
  at timestamptz not null default now());
create index autonomy_agent_usage_at on autonomy_agent_usage (agent, at);
comment on table autonomy_agent_usage is 'SEC-006: one row per agent write that passed the gate, for the rolling ceilings.';

alter table autonomy_rule enable row level security;
alter table autonomy_rule force row level security;
alter table autonomy_command enable row level security;
alter table autonomy_command force row level security;
alter table autonomy_agent_ceiling enable row level security;
alter table autonomy_agent_ceiling force row level security;
alter table autonomy_switch enable row level security;
alter table autonomy_switch force row level security;
alter table autonomy_agent_usage enable row level security;
alter table autonomy_agent_usage force row level security;
-- The policy is not a secret: anyone signed in may read it and the switches. Nobody but the owner writes directly.
create policy autonomy_rule_read on autonomy_rule for select to core_app using (true);
create policy autonomy_command_read on autonomy_command for select to core_app using (true);
create policy autonomy_agent_ceiling_read on autonomy_agent_ceiling for select to core_app using (true);
create policy autonomy_switch_read on autonomy_switch for select to core_app using (true);
grant select on autonomy_rule, autonomy_command, autonomy_agent_ceiling, autonomy_switch to core_app;
revoke insert, update, delete, truncate on autonomy_rule, autonomy_command, autonomy_agent_ceiling, autonomy_switch,
  autonomy_agent_usage from core_app;

-- ---------------------------------------------------------------------------------------------------------------
-- Loading the policy (owner only; called by blueprint/core/policy/autonomy_policy.sql).
create function core_load_autonomy_policy(p jsonb) returns void language plpgsql security definer as $$
begin
  if p is null or jsonb_typeof(p -> 'commands') <> 'array' or jsonb_array_length(p -> 'commands') = 0 then
    raise exception 'autonomy policy: no commands';
  end if;
  delete from autonomy_command;
  delete from autonomy_rule;
  delete from autonomy_agent_ceiling;
  insert into autonomy_rule (rule_id, version, amount_limit, review_sample_rate, accountable_role, kill_switch)
  select r ->> 'rule_id', (r ->> 'version')::int, coalesce(nullif(r ->> 'amount_limit', '')::numeric, 0),
         (r ->> 'review_sample_rate')::numeric, r ->> 'accountable_role', r ->> 'kill_switch'
  from jsonb_array_elements(p -> 'rules') r;
  insert into autonomy_command (command_id, tier, family, rule_id, max_rows, max_amount)
  select c ->> 'command_id', c ->> 'tier', nullif(c ->> 'family', ''), nullif(c ->> 'rule_id', ''),
         nullif(c ->> 'max_rows', '')::int, nullif(c ->> 'max_amount', '')::numeric
  from jsonb_array_elements(p -> 'commands') c;
  insert into autonomy_agent_ceiling (agent, max_submits_per_hour, max_amount_per_day)
  select a ->> 'agent', (a ->> 'max_submits_per_hour')::int, (a ->> 'max_amount_per_day')::numeric
  from jsonb_array_elements(p -> 'agents') a;
  if not exists (select 1 from autonomy_agent_ceiling where agent = '*') then
    raise exception 'autonomy policy: agents.csv needs a default row for agent *';
  end if;
end $$;
comment on function core_load_autonomy_policy(jsonb) is 'SEC-006: replaces the loaded policy (commands, rules, ceilings); kill switches are kept. Owner only.';

-- ---------------------------------------------------------------------------------------------------------------
-- Kill switches.
create function core_autonomy_off(p_command text, p_rule text, p_agent text, p_for_rule boolean)
returns text language sql stable security definer as $$
  -- The first switch that is off, as 'scope:key', or null. Rule completions honour all, rule and command switches;
  -- agent writes honour all, agent and command switches. Both honour the agent's switch when an agent carried it.
  select s.scope || ':' || s.key
  from autonomy_switch s
  where s.off and (
        (s.scope = 'all')
     or (s.scope = 'command' and s.key = p_command)
     or (s.scope = 'agent' and s.key = lower(btrim(p_agent)))
     or (p_for_rule and s.scope = 'rule' and s.key = p_rule)
     or (p_for_rule and s.scope = 'command' and s.key in (select command_id from autonomy_command where rule_id = p_rule)))
  order by s.scope, s.key
  limit 1
$$;
comment on function core_autonomy_off(text, text, text, boolean) is 'SEC-006: the kill switch that stops this write or rule completion, or null.';

create function core_set_autonomy_switch(p_scope text, p_key text, p_off boolean, p_reason text)
returns void language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  before jsonb;
begin
  if me is null then
    raise exception 'core_set_autonomy_switch: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'core_set_autonomy_switch: an agent session cannot change a kill switch' using errcode = 'insufficient_privilege';
  end if;
  if not core_has_role('security_admin') then
    raise exception 'core_set_autonomy_switch: needs the security_admin role' using errcode = 'insufficient_privilege';
  end if;
  if p_scope = 'all' then
    p_key := '*';
  elsif p_scope = 'agent' then
    p_key := lower(btrim(p_key));                 -- agent switches match any case of the agent's name
    if coalesce(p_key, '') = '' then
      raise exception 'core_set_autonomy_switch: name the agent' using errcode = 'invalid_parameter_value';
    end if;
  elsif p_scope = 'rule' then
    if not exists (select 1 from autonomy_rule where rule_id = p_key) then
      raise exception 'core_set_autonomy_switch: % is not a rule in the autonomy policy', p_key using errcode = 'invalid_parameter_value';
    end if;
  elsif p_scope = 'command' then
    if not exists (select 1 from autonomy_command where command_id = p_key) then
      raise exception 'core_set_autonomy_switch: % is not a command in the autonomy policy', p_key using errcode = 'invalid_parameter_value';
    end if;
  else
    raise exception 'core_set_autonomy_switch: scope must be all, agent, command or rule' using errcode = 'invalid_parameter_value';
  end if;
  select to_jsonb(s) into before from autonomy_switch s where scope = p_scope and key = p_key;
  insert into autonomy_switch (scope, key, off, reason, set_by, set_at)
  values (p_scope, p_key, p_off, p_reason, me, now())
  on conflict (scope, key) do update set off = excluded.off, reason = excluded.reason, set_by = excluded.set_by,
    set_at = excluded.set_at;
  perform core_insert_event('autonomy.switch_set', 'autonomy_switch', null, current_date,
    jsonb_build_object('scope', p_scope, 'key', p_key, 'off', p_off, 'reason', p_reason), before,
    null, p_reason, null, null, null, null);
end $$;
comment on function core_set_autonomy_switch(text, text, boolean, text) is 'SEC-006: turn a kill switch off or back on; security_admin only, never an agent; audited.';

-- Every change to the switch table, however it is made (the owner too), is an event.
create function core_autonomy_switch_audit() returns trigger language plpgsql security definer as $$
begin
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, previous, rationale,
                         actor_person_id, actor_service, via_agent, recorded_at)
  values ('autonomy.switch_changed', 'autonomy_switch', null, current_date,
          case when tg_op = 'DELETE' then '{}'::jsonb else to_jsonb(new) end,
          case when tg_op = 'INSERT' then null else to_jsonb(old) end,
          tg_op, core_person_id(),
          case when core_person_id() is null then 'owner session (' || session_user || ')' end,
          core_via_agent(), now());
  return null;
end $$;
create trigger autonomy_switch_audit after insert or update or delete on autonomy_switch
  for each row execute function core_autonomy_switch_audit();
create function core_autonomy_switch_truncate() returns trigger language plpgsql as $$
begin
  raise exception 'autonomy_switch: delete switches one by one so each change is audited';
end $$;
create trigger autonomy_switch_no_truncate before truncate on autonomy_switch
  for each statement execute function core_autonomy_switch_truncate();

-- ---------------------------------------------------------------------------------------------------------------
-- The gate a command layer calls before it writes.
create function core_autonomy_gate(p_command text, p_rows int, p_amount numeric, p_agent text default null,
                                   p_person uuid default null, p_record boolean default false)
returns jsonb language plpgsql volatile security definer as $$
declare
  c autonomy_command;
  r autonomy_rule;
  v_agent text := p_agent;
  person uuid := p_person;
  ceil autonomy_agent_ceiling;
  used_n bigint;
  used_amount numeric;
  off text;
  rule_off text;
begin
  -- In a signed-in session the agent and the person come from the token, never from the caller.
  if core_in_session() then
    v_agent := core_via_agent();
    person := core_person_id();
  elsif core_writer_kind() <> 'owner'
     or (current_setting('role') <> 'none' and pg_has_role(current_setting('role'), 'core_app', 'member')) then
    -- The application role, or any role that is a member of it, without verified claims could name any agent,
    -- or none: it must sign in first. Only the owner's own connection (loads, the reference engine) asks unsigned.
    raise exception 'core_autonomy_gate: needs a signed-in session' using errcode = 'insufficient_privilege';
  end if;
  if coalesce(p_rows, 0) < 0 or coalesce(p_amount, 0) < 0 or p_amount = 'NaN'::numeric then
    return jsonb_build_object('ok', false, 'code', 'CEILING_EXCEEDED', 'reason', 'rows and amount must be numbers of zero or more');
  end if;
  select * into c from autonomy_command where command_id = p_command;
  if not found then
    return jsonb_build_object('ok', false, 'code', 'UNKNOWN_COMMAND', 'reason', p_command || ' is not in the autonomy policy');
  end if;
  if c.max_rows is not null and coalesce(p_rows, 0) > c.max_rows then
    return jsonb_build_object('ok', false, 'code', 'CEILING_EXCEEDED',
      'reason', format('%s writes %s rows; its ceiling is %s', p_command, p_rows, c.max_rows));
  end if;
  if c.max_amount is not null and coalesce(p_amount, 0) > c.max_amount then
    return jsonb_build_object('ok', false, 'code', 'CEILING_EXCEEDED',
      'reason', format('%s moves %s; its ceiling is %s', p_command, p_amount, c.max_amount));
  end if;
  if c.rule_id is not null then
    select * into r from autonomy_rule where rule_id = c.rule_id;
    rule_off := core_autonomy_off(p_command, c.rule_id, v_agent, true);
  end if;
  if v_agent is not null then
    off := core_autonomy_off(p_command, c.rule_id, v_agent, false);
    if off is not null then
      return jsonb_build_object('ok', false, 'code', 'AUTONOMY_OFF', 'reason', 'kill switch ' || off || ' is on');
    end if;
    select * into ceil from autonomy_agent_ceiling where agent = v_agent;
    if not found then
      select * into ceil from autonomy_agent_ceiling where agent = '*';
    end if;
    if not found then
      return jsonb_build_object('ok', false, 'code', 'AUTONOMY_OFF', 'reason', 'no agent ceilings are loaded');
    end if;
    -- One agent's submits are counted one at a time, so two parallel calls cannot both slip under a ceiling.
    perform pg_advisory_xact_lock(hashtextextended('autonomy_agent:' || v_agent, 0));
    select count(*), coalesce(sum(amount), 0) into used_n, used_amount from autonomy_agent_usage u
      where u.agent = v_agent and u.at > now() - interval '1 hour';
    if used_n >= ceil.max_submits_per_hour then
      return jsonb_build_object('ok', false, 'code', 'AGENT_RATE_LIMIT',
        'reason', format('agent %s made %s writes in the last hour; its ceiling is %s', v_agent, used_n, ceil.max_submits_per_hour));
    end if;
    select coalesce(sum(amount), 0) into used_amount from autonomy_agent_usage u
      where u.agent = v_agent and u.at > now() - interval '1 day';
    if used_amount + coalesce(p_amount, 0) > ceil.max_amount_per_day then
      return jsonb_build_object('ok', false, 'code', 'AGENT_AMOUNT_LIMIT',
        'reason', format('agent %s would move %s in a day; its ceiling is %s', v_agent, used_amount + coalesce(p_amount, 0), ceil.max_amount_per_day));
    end if;
    if p_record then
      if person is null then
        raise exception 'core_autonomy_gate: an agent write needs the person it acts for' using errcode = 'insufficient_privilege';
      end if;
      insert into autonomy_agent_usage (agent, person_id, command_id, amount) values (v_agent, person, p_command, coalesce(p_amount, 0));
    end if;
  end if;
  return jsonb_build_object('ok', true, 'tier', c.tier, 'rule_id', c.rule_id, 'rule_version', r.version,
    'rule_ok', rule_off is null, 'rule_off', rule_off);
end $$;
comment on function core_autonomy_gate(text, int, numeric, text, uuid, boolean) is
  'SEC-006: { ok, code, reason } for a planned write: the command is in the policy, its row and amount ceilings hold, and for an agent the kill switches and the agent ceilings hold; rule_ok says whether a rule may complete it. p_record counts a passing agent write.';

-- ---------------------------------------------------------------------------------------------------------------
-- A rule completion must name a live rule. This runs for every writer, the owner included.
create function core_bp_task_rule_guard() returns trigger language plpgsql security definer as $$
declare
  r autonomy_rule;
  off text;
begin
  if new.rule_id is null or new.status not in ('approved', 'denied', 'sent_back', 'done') or new.decided_by is not null or new.rule_version is null then
    return new;                                   -- not a rule completion, or one the table's checks refuse with their own names
  end if;
  if tg_op = 'UPDATE' and old.rule_id is not distinct from new.rule_id and old.status = new.status
     and old.rule_version is not distinct from new.rule_version then
    return new;                                   -- not a new completion
  end if;
  select * into r from autonomy_rule where rule_id = new.rule_id;
  if not found then
    raise exception 'bp_task: rule % is not in the autonomy policy, so it cannot complete a step', new.rule_id
      using errcode = 'insufficient_privilege';
  end if;
  if new.rule_version is distinct from r.version then
    raise exception 'bp_task: rule % is at version %, not %', new.rule_id, r.version, new.rule_version
      using errcode = 'insufficient_privilege';
  end if;
  off := core_autonomy_off(null, new.rule_id, new.via_agent, true);
  if off is not null then
    raise exception 'bp_task: rule completions are stopped by kill switch %', off using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger bp_task_autonomy_rule before insert or update on bp_task
  for each row execute function core_bp_task_rule_guard();

do $$ declare f text; begin
  foreach f in array array['core_load_autonomy_policy(jsonb)', 'core_autonomy_off(text, text, text, boolean)',
                           'core_set_autonomy_switch(text, text, boolean, text)', 'core_autonomy_switch_audit()',
                           'core_autonomy_gate(text, int, numeric, text, uuid, boolean)', 'core_bp_task_rule_guard()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_load_autonomy_policy(jsonb), core_autonomy_off(text, text, text, boolean),
  core_set_autonomy_switch(text, text, boolean, text), core_autonomy_gate(text, int, numeric, text, uuid, boolean)
  from public;
grant execute on function core_set_autonomy_switch(text, text, boolean, text),
  core_autonomy_gate(text, int, numeric, text, uuid, boolean) to core_app;


-- The policy as it stood when this migration was written, so every database built from the migrations alone has one.
-- blueprint/core/policy/autonomy_policy.sql (applied by migrate.sh after the migrations) brings it up to date.
select core_load_autonomy_policy($policy${
"agents": [
{
"agent": "*",
"max_amount_per_day": "10000",
"max_submits_per_hour": "60"
}
],
"commands": [
{
"command_id": "hr/create_job_requisition",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/job_application",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/offer",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/hire",
"family": "employment",
"max_amount": "0",
"max_rows": "3",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/onboarding",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/contract_contingent_worker",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/create_position",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/edit_position_restrictions",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/close_position",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/change_organization_assignments_for_worker",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/reorganization",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/change_job",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/add_additional_job",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/end_additional_job",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/propose_compensation_hire",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/propose_compensation_change",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/request_compensation_change",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/request_one_time_payment",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/compensation_review",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/request_time_off",
"family": "",
"max_amount": "0",
"max_rows": "2",
"rule_id": "R-TOFF-001",
"tier": "rule_completed"
},
{
"command_id": "hr/correct_time_off",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/place_worker_on_leave",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/return_from_leave",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/benefit_change",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/open_enrollment_event",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/change_personal_information",
"family": "identity_records",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/change_legal_name",
"family": "identity_records",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/change_preferred_name",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/change_contact_information",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/edit_government_ids",
"family": "identity_records",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/edit_worker_additional_data",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/performance_review",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/manage_goals",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "hr/assign_pay_group",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/payroll_input",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/request_on_demand_payment",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/termination",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/end_contingent_worker_contract",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/offboarding",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "hr/mass_operation_management",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/quote_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/customer_contract_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/customer_contract_amendment_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/contract_rate_sheet_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/create_project",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/edit_project",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/create_project_hierarchy",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/maintain_project_plan",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/project_resource_plan_line",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/project_resource_request",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/assign_worker_to_request",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/request_worker",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/resource_forecast_generation",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/rate_work",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/enter_time",
"family": "",
"max_amount": "20000",
"max_rows": "100",
"rule_id": "R-TIME-001",
"tier": "rule_completed"
},
{
"command_id": "psa/review_project_time",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/ad_hoc_project_transaction_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/project_transaction_adjustment_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/expense_report_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "R-EXP-001",
"tier": "rule_completed"
},
{
"command_id": "psa/supplier_invoice_event",
"family": "supplier_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/plan_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/budget_amendment_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/assign_plan_as_baseline_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/billing_schedule_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/review_billable_transactions",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/customer_invoice_proposal_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/create_customer_invoices_for_billing_installments",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/customer_invoice_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/revenue_recognition_schedule_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/revenue_recognition_installment_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/create_revenue_installments_for_billable_transactions",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/percent_complete_project_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/deferred_cost_installment_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/customer_contract_asset_liability_reclass_journal_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/customer_payment_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/close_project",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/accounting_journal_event",
"family": "journals",
"max_amount": "1000000",
"max_rows": "101",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_adjustment_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/period_close_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/record_intercompany_receipt_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/allocation_run",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/consolidation",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/ad_hoc_bank_transaction_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/ledger_account_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/company_accounting_details_update",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/recurring_journal_generation",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_request_event",
"family": "bank_details",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_event",
"family": "bank_details",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_change_event",
"family": "bank_details",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_invoice_event",
"family": "supplier_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_invoice_adjustment_event",
"family": "supplier_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_invoice_request_event",
"family": "supplier_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_accounts_match_event",
"family": "supplier_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_contract_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/supplier_contract_amendment_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/ad_hoc_payment_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/miscellaneous_payment_request_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_invoice_hold_allow_payment",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_request_event",
"family": "bank_details",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_event",
"family": "bank_details",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_contract_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_contract_amendment_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/billing_schedule_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/billing_schedule_amendment_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/revenue_recognition_schedule_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/recognize_revenue",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_invoice_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_invoice_email_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/consolidated_invoice_email_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_invoice_intercompany_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_invoice_maintenance_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_statement_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_payment_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_payment_application_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_overpayment_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_deposit_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/cash_sale_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/cash_sale_intercompany_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_refund_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bad_debt_write_off_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_dispute_collection_case",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/settlement_run_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/payment_release_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/payment_printing_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/print_checks_task",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/payment_stop_void",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_account_transfer_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_account_transfer_intercompany_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_account_transfer_for_settlement_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_statement_load",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_reconciliation",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_account_event",
"family": "bank_details",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_registration_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_transfer_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_disposal_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_issue_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_removal_retire",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/depreciate_assets",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_cost_adjustment_impairment",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/plan_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/budget_amendment_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/check_budget",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/expense_report_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "R-EXP-001",
"tier": "rule_completed"
},
{
"command_id": "finance/spend_authorization_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/receivable_repayment_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/credit_card_transaction_load",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/requisition_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/requisition_change_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/purchase_order_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/purchase_order_issue_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/purchase_order_xml_issue",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/purchase_order_acknowledgment_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/change_order",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/backorder_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/receipt",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/return_to_supplier",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/procurement_card_transaction_verification_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/request_for_quote_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/internal_service_delivery_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/create_project",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/project_budget_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/award_proposal_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/award_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/award_amendment_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/grant_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/award_costing_indirect_cost_run",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/award_billing",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/award_closeout_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/form_1099_adjustment",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/form_1099_electronic_filing_run_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/account_certification_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_journal_intercompany_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_journal_unpost_intercompany_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_journal_unpost_reverse_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/ad_hoc_bank_transaction_intercompany_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/advanced_ship_notice_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/allocation_finalize_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/allocation_finalize_intercompany_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/allocation_plan_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/allocation_plan_reprocess_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/allocation_run_intercompany_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_adjustment_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_assign_accounting_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_cost_adjustment_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_impairment_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_reclassification_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_removal_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_useful_life_update_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/assign_plan_as_baseline_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/average_daily_balance_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bad_debt_writeoff_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/budgetary_roll_forward_close_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/cash_basis_accounting_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/change_purchase_item_spend_category_request",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/create_change_order_from_contingent_worker_contract",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/create_purchase_order_from_contingent_worker_contract",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/create_supplier_contract_schedule_installments_for_receipt",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/cta_run_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_refund_document_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/direct_intercompany_netting_transaction_group_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/dock_logging_manifest_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/dunning_letter_email_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/equity_pickup_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/expense_report_intercompany_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/funding_source_reclassification_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/goods_delivery_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/goods_delivery_group",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/goods_delivery_run",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/interest_and_late_fee_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/internal_service_delivery_intercompany_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/mass_change_worker_on_procurement_document",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/mass_maintain_purchase_items_request",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/netting_transaction_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/new_hire_provisioning",
"family": "employment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/new_purchase_items_request",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/noncontrolling_interest_group_run_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/noncontrolling_interest_run_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/opportunity_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/payment_election_enrollment_event",
"family": "pay",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/position_budget_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/position_budget_group",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/prepaid_spend_amortization_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/prepaid_spend_amortization_schedule_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/procurement_card_transaction_verification_intercompany_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/procurement_document_mass_action_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/procurement_roll_forward",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/purchase_item_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/purchase_order_acknowledgement_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/purchase_order_intercompany_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/recall_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/recall_reaction",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/recall_response_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/receipt_accrual_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/receipt_adjustment",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/reconciliation_period_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/recurring_journal_template_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/recurring_supplier_invoice",
"family": "supplier_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/reopen_procurement_documents_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/request_for_quote_award_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/request_for_quote_response_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/requisition_intercompany_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/requisition_sourcing_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/revaluation_run_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/review_credit_card_transaction_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/source_from_storage_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/spend_authorization_mass_close_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/supplier_accounts_match_exception_override_event",
"family": "supplier_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_invoice_intercompany_event",
"family": "supplier_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_refund_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/tax_declaration_netting_transaction_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/transaction_match_write_off_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/update_supplier_items_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "psa/assign_roles",
"family": "role_assignment",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "psa/request_time_off",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "R-TOFF-001",
"tier": "rule_completed"
},
{
"command_id": "finance/accounting_center_batch_initiation_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_center_cancel_batch_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_center_detailed_accounting_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_center_detailed_journal_approval_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_center_detailed_journal_batch_initiation_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_center_enrichment_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/accounting_center_summarization_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/ad_hoc_bank_transaction_template_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/ad_hoc_payment_intercompany_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/ad_hoc_payment_template_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/ad_hoc_project_transaction_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/alternate_supplier_contract_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/asset_adjust_in_service_date_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_intercompany_transfer_in_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_intercompany_transfer_out_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_reinstatement_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/asset_share_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/award_billing_schedule_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_account_signatories_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_account_transfer_for_settlement_intercompany_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_account_transfer_for_settlement_template_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_account_transfer_template_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/bank_statement_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/carve_in_carve_out_or_foreign_currency_adjustment_journal_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/cash_balance_check_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/cash_forecast_event_2_0",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/cash_forecast_intercompany_event_2_0",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/cash_forecast_report_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/catalog_load",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/consolidation_data_journal_creation_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/contract_rate_sheet_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/convert_opportunity_project_to_project",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/create_project_hierarchy",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/customer_banking_change_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_contract_alternate_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_contract_asset_liability_reclass_journal_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_credit_change_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/customer_invoice_proposal_event",
"family": "customer_invoices",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_payment_change_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/customer_summary_change_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/edit_project",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/escheatment_item_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/express_settlement_run_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/intercompany_customer_contract_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/intraday_bank_statement_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/inventory_adjustment_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_change_base_uom_request",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_cost_adjustment_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_count_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_label_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_move_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_par_count_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_par_removal",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_pick_list_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_put_away_adjustment_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_put_away_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_quick_issue_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_receipt_put_away_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_return_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_return_to_supplier_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_shipment_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_stock_request_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/inventory_stock_request_work_area_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/order_from_supplier_connection_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/outsourced_payment_release_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/payment_return_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/payment_return_statement_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/percent_complete_project_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/period_close_notification_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/planning_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/prenote_run_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/project_resource_plan_line",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/project_transaction_adjustment_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/prospective_supplier_request_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/quick_issue",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/remit_to_supplier_connection_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/remittance_release_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/revenue_recognition_installment_event",
"family": "revenue",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/review_bank_statement_line",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/review_payment_acknowledgement",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/settlement_run_cancel_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/stop_item_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/supplier_alternate_name_change_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/supplier_classification_change_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/supplier_contact_info_change_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/supplier_contract_invoice_schedule_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/supplier_contract_purchase_order_schedule_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/supplier_lease_contract_cancellation_event",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/supplier_settlement_bank_account_change_event",
"family": "payments",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/tax_declaration_event",
"family": "journals",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "human_only"
},
{
"command_id": "finance/verify_capital_project_expense",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
},
{
"command_id": "finance/verify_project_labor_cost_summarization",
"family": "",
"max_amount": "",
"max_rows": "",
"rule_id": "",
"tier": "draft_only"
}
],
"rules": [
{
"accountable_role": "Project Manager",
"amount_limit": "2000",
"kill_switch": "AUTONOMY_OFF_R-TIME-001",
"review_sample_rate": "0.10",
"rule_id": "R-TIME-001",
"version": "1"
},
{
"accountable_role": "Manager",
"amount_limit": "0",
"kill_switch": "AUTONOMY_OFF_R-TOFF-001",
"review_sample_rate": "0.10",
"rule_id": "R-TOFF-001",
"version": "1"
},
{
"accountable_role": "Manager",
"amount_limit": "250",
"kill_switch": "AUTONOMY_OFF_R-EXP-001",
"review_sample_rate": "0.20",
"rule_id": "R-EXP-001",
"version": "1"
},
{
"accountable_role": "Tenant owner",
"amount_limit": "0",
"kill_switch": "LIVE_WRITES",
"review_sample_rate": "1.00",
"rule_id": "R-SETUP-001",
"version": "1"
},
{
"accountable_role": "Tenant owner",
"amount_limit": "0",
"kill_switch": "AUTONOMY_OFF_R_SETUP_002",
"review_sample_rate": "1.00",
"rule_id": "R-SETUP-002",
"version": "1"
}
]
}$policy$::jsonb);
