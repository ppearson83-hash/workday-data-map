-- AI-011 shared core, migration 0032: a trace for every agent run, and model-spend budgets that stop model calls.
--
-- * agent_run (0023) becomes the trace: it gains the model version, the process and case it ran for, the outcome,
--   the latency and the number of tool calls, and it is now opened before the first model call
--   (core_begin_agent_run, which checks the budgets) and closed once (core_complete_agent_run).
-- * agent_tool_call: one row per tool the run called, with latency, row count and an error code. No arguments and
--   no results: the trace holds metadata only.
-- * No prompt or response body can reach the trace store: every text column of agent_run and agent_tool_call is
--   an identifier (letters, digits and @ / . _ : + -, at most 200 characters), so free text such as a special
--   category answer is refused by the table itself, whoever writes it.
-- * model_budget: monthly model-spend limits for the tenant and for a person. Configuration only: the owner sets
--   them, nothing ships with a figure (the owner has not set a ceiling), and with no row there is no limit.
--   core_model_budget_check raises MODEL_BUDGET_EXCEEDED once spend this month has reached a limit; the act
--   engine's commands stay usable without a model (the person calls them directly).
-- * core_model_budget_used: tenant spend this month against the tenant budget as one number, for a hosting quota
--   page. core_cost_per_accepted_draft: cost per accepted draft by process, from trace and event-log rows only.

-- ---------------------------------------------------------------------------------------------------------------
-- The trace on agent_run.
alter table agent_run
  add column model_version text,
  add column process text,
  add column case_ref text,
  add column outcome text,
  add column latency_ms int check (latency_ms >= 0),
  add column tool_call_count int not null default 0 check (tool_call_count >= 0),
  add column started_at timestamptz,
  add column completed_at timestamptz;
-- Identifiers only. NOT VALID: rows recorded through 0023's function before this migration are left as they were.
alter table agent_run add constraint agent_run_identifiers_only check (
      agent ~ '^[A-Za-z0-9@/._:+-]{1,200}$' and model ~ '^[A-Za-z0-9@/._:+-]{1,200}$'
  and prompt_version ~ '^[A-Za-z0-9@/._:+-]{1,200}$' and tool_schema_version ~ '^[A-Za-z0-9@/._:+-]{1,200}$'
  and (model_version is null or model_version ~ '^[A-Za-z0-9@/._:+-]{1,200}$')
  and (process is null or process ~ '^[A-Za-z0-9@/._:+-]{1,200}$')
  and (case_ref is null or case_ref ~ '^[A-Za-z0-9@/._:+-]{1,200}$')) not valid;
alter table agent_run add constraint agent_run_outcome check (outcome in
  ('drafted', 'submitted', 'completed', 'answered', 'passed', 'failed', 'abandoned', 'error', 'budget_refused'));
alter table agent_run add constraint agent_run_complete_has_outcome check ((completed_at is null) = (outcome is null));
-- NaN sorts above every number in Postgres: one NaN cost would make every budget look used up for the month.
alter table agent_run add constraint agent_run_cost_is_a_number check (cost <> 'NaN'::numeric);
create index agent_run_month on agent_run (recorded_at);
comment on column agent_run.model_version is 'The model version the provider reported, or the pinned version. AI-011.';
comment on column agent_run.process is 'The process or eval suite the run was for, such as psa/enter_time or eval:map. AI-011.';
comment on column agent_run.case_ref is 'The case the run was for (an eval case id), when there is one. AI-011.';
comment on column agent_run.outcome is 'How the run ended: drafted, submitted, completed, answered, passed, failed, abandoned, error, budget_refused. AI-011.';
comment on column agent_run.latency_ms is 'Wall time of the run in milliseconds. AI-011.';
comment on column agent_run.tool_call_count is 'Tool calls recorded for the run (agent_tool_call). AI-011.';
comment on column agent_run.started_at is 'When the run was opened (server-set). AI-011.';
comment on column agent_run.completed_at is 'When the run was closed (server-set); a run is closed once. AI-011.';

create table agent_tool_call (
  run_id uuid not null references agent_run on delete cascade,
  seq int not null check (seq >= 1),
  tool text not null check (tool ~ '^[A-Za-z0-9@/._:+-]{1,200}$'),
  latency_ms int not null check (latency_ms >= 0),
  row_count int not null check (row_count >= 0),
  ok boolean not null,
  error_code text check (error_code ~ '^[A-Za-z0-9@/._:+-]{1,200}$'),
  recorded_at timestamptz not null default now(),
  primary key (run_id, seq));
comment on table agent_tool_call is 'One tool call of an agent run: tool, latency, row count, outcome. No arguments or results (owner: core). AI-011.';
comment on column agent_tool_call.run_id is 'The agent run. AI-011.';
comment on column agent_tool_call.seq is 'Order of the call within the run. AI-011.';
comment on column agent_tool_call.tool is 'The tool name. AI-011.';
comment on column agent_tool_call.latency_ms is 'How long the call took, in milliseconds. AI-011.';
comment on column agent_tool_call.row_count is 'Rows (or items) the call returned. AI-011.';
comment on column agent_tool_call.ok is 'Whether the call succeeded. AI-011.';
comment on column agent_tool_call.error_code is 'The error code when it failed (a code, never a message). AI-011.';
comment on column agent_tool_call.recorded_at is 'When the call was recorded (server-set). AI-011.';
alter table agent_tool_call enable row level security;
alter table agent_tool_call force row level security;
revoke all on agent_tool_call from public;
grant select on agent_tool_call to core_app;
create policy agent_tool_call_own on agent_tool_call for select to core_app
  using (exists (select 1 from agent_run r where r.id = run_id and r.person_id = core_person_id()));

-- ---------------------------------------------------------------------------------------------------------------
-- Budgets (configuration; the owner sets them).
create table model_budget (
  id uuid primary key default gen_random_uuid(),
  scope text not null check (scope in ('tenant', 'person')),
  person_id uuid references person,
  monthly_limit numeric(12, 6) not null check (monthly_limit >= 0),
  currency char(3) not null default 'USD' references currency,
  note text check (length(note) <= 500),
  set_at timestamptz not null default now(),
  check ((scope = 'person') = (person_id is not null)));
create unique index model_budget_one_per_scope on model_budget (scope, coalesce(person_id, '00000000-0000-0000-0000-000000000000'::uuid));
comment on table model_budget is 'Monthly model-spend limits for the tenant or one person. Configuration, set by the owner; no row, no limit (owner: core). AI-011.';
comment on column model_budget.id is 'Budget id. AI-011.';
comment on column model_budget.scope is 'tenant (all runs) or person (runs for one person). AI-011.';
comment on column model_budget.person_id is 'The person, for a person budget. AI-011.';
comment on column model_budget.monthly_limit is 'Spend allowed per calendar month (UTC), in currency. Zero stops every model call. AI-011.';
comment on column model_budget.currency is 'Currency of the limit; only runs costed in it count against it. AI-011.';
comment on column model_budget.note is 'Who set it and why. AI-011.';
comment on column model_budget.set_at is 'When it was set. AI-011.';
alter table model_budget enable row level security;
alter table model_budget force row level security;
revoke all on model_budget from public;

-- Spend this calendar month (UTC) in a currency, for the tenant (p_person null) or one person.
create function core_model_spend(p_person uuid default null, p_currency char(3) default 'USD') returns numeric
language sql stable security definer as $$
  select coalesce(sum(cost), 0) from agent_run
   where recorded_at >= date_trunc('month', now() at time zone 'UTC') at time zone 'UTC'
     and cost_currency = p_currency and (p_person is null or person_id = p_person)
$$;
comment on function core_model_spend(uuid, char) is 'Model spend this calendar month (UTC) in a currency, for the tenant or one person. AI-011.';

-- Raises MODEL_BUDGET_EXCEEDED when the tenant's or the signed-in person's spend this month has reached a limit.
create function core_model_budget_check() returns void language plpgsql stable security definer as $$
declare
  me uuid := core_person_id();
  b model_budget;
  spent numeric;
begin
  for b in select * from model_budget where scope = 'tenant' or person_id = me order by scope desc loop
    spent := core_model_spend(case when b.scope = 'person' then b.person_id end, b.currency);
    if spent >= b.monthly_limit then
      raise exception 'MODEL_BUDGET_EXCEEDED: the % model budget for this month (% %) is used up (% spent)',
        b.scope, b.monthly_limit, b.currency, spent
        using errcode = 'P0001', hint = 'Do the task without the model: call the command directly, or ask the owner to raise the budget.';
    end if;
  end loop;
end $$;
comment on function core_model_budget_check() is 'Raises MODEL_BUDGET_EXCEEDED when the tenant or the signed-in person has used this month''s model budget. Call before every model call. AI-011.';

-- One number for a hosting quota page: tenant spend this month over the tenant budget (1 = used up); null when no
-- tenant budget is set.
create function core_model_budget_used() returns numeric language sql stable security definer as $$
  -- At most one tenant budget (model_budget_one_per_scope); a zero budget is used up.
  select case when monthly_limit = 0 then 1::numeric else round(core_model_spend(null, currency) / monthly_limit, 4) end
    from model_budget where scope = 'tenant'
$$;
comment on function core_model_budget_used() is 'Tenant model spend this month as a share of the tenant budget (1 means used up), for a hosting quota page; null when no tenant budget is set. AI-011.';

-- ---------------------------------------------------------------------------------------------------------------
-- Opening, logging and closing a run, from an agent session; the person, agent and times come from the session.
create function core_begin_agent_run(p_model text, p_model_version text, p_prompt_version text, p_tool_schema_version text,
  p_process text, p_case_ref text default null, p_cost_currency char(3) default 'USD')
returns uuid language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  agent text := core_via_agent();
  r uuid;
begin
  if me is null or agent is null then
    raise exception 'core_begin_agent_run: only an agent session signed in as a person opens a run' using errcode = 'insufficient_privilege';
  end if;
  -- One opening at a time, so parallel runs cannot all pass the check at the limit.
  perform pg_advisory_xact_lock(hashtextextended('core_model_budget', 0));
  -- A budget counts runs in its own currency: a run in any other currency would escape it.
  if exists (select 1 from model_budget where currency <> coalesce(p_cost_currency, 'USD')) then
    raise exception 'core_begin_agent_run: runs must be costed in the budget currency (%)',
      (select string_agg(distinct currency, ', ') from model_budget) using errcode = 'check_violation';
  end if;
  perform core_model_budget_check();
  insert into agent_run (person_id, agent, model, model_version, prompt_version, tool_schema_version, process, case_ref,
                         cost_currency, started_at)
  values (me, agent, p_model, p_model_version, p_prompt_version, p_tool_schema_version, p_process, p_case_ref,
          coalesce(p_cost_currency, 'USD'), now())
  returning id into r;
  return r;
end $$;
comment on function core_begin_agent_run(text, text, text, text, text, text, char) is
  'Open an agent run for the signed-in person through the agent in the token, after the budget check. AI-011.';

create function core_open_own_run(p_run uuid) returns agent_run language plpgsql stable security definer as $$
declare r agent_run;
begin
  select * into r from agent_run where id = p_run and person_id = core_person_id() and agent = core_via_agent();
  if not found then
    raise exception 'agent run % is not this session''s', p_run using errcode = 'insufficient_privilege';
  end if;
  if r.completed_at is not null then
    raise exception 'agent run % is already closed', p_run using errcode = 'check_violation';
  end if;
  return r;
end $$;

create function core_record_agent_tool_call(p_run uuid, p_tool text, p_latency_ms int, p_row_count int, p_ok boolean,
  p_error_code text default null) returns int language plpgsql volatile security definer as $$
declare n int;
begin
  perform core_open_own_run(p_run);
  perform 1 from agent_run where id = p_run for update;     -- one call numbered at a time per run
  select coalesce(max(seq), 0) + 1 into n from agent_tool_call where run_id = p_run;
  insert into agent_tool_call (run_id, seq, tool, latency_ms, row_count, ok, error_code)
  values (p_run, n, p_tool, greatest(coalesce(p_latency_ms, 0), 0), greatest(coalesce(p_row_count, 0), 0), coalesce(p_ok, false), p_error_code);
  update agent_run set tool_call_count = n where id = p_run;
  return n;
end $$;
comment on function core_record_agent_tool_call(uuid, text, int, int, boolean, text) is
  'Record one tool call (name, latency, row count, ok, error code) of this session''s open run. AI-011.';

-- Running totals after each model call, so spend counts against the budgets while the run is still open.
-- Totals only grow.
-- Returns whether the budgets still allow another model call; the usage is kept either way (it was spent).
create function core_add_agent_run_usage(p_run uuid, p_input_tokens int, p_output_tokens int, p_cost numeric)
returns boolean language plpgsql volatile security definer as $$
declare r agent_run := core_open_own_run(p_run);
begin
  if p_input_tokens is null or p_output_tokens is null or p_cost is null or p_cost = 'NaN'::numeric
     or p_input_tokens < r.input_tokens or p_output_tokens < r.output_tokens or p_cost < r.cost then
    raise exception 'core_add_agent_run_usage: usage totals only grow' using errcode = 'check_violation';
  end if;
  update agent_run set input_tokens = p_input_tokens, output_tokens = p_output_tokens, cost = p_cost where id = p_run;
  begin
    perform core_model_budget_check();
    return true;
  exception when raise_exception then
    return false;
  end;
end $$;
comment on function core_add_agent_run_usage(uuid, int, int, numeric) is
  'Set the running token and cost totals of this session''s open run after a model call (totals only grow); returns false once a budget is used up, so the gateway makes no further model call. AI-011.';

create function core_complete_agent_run(p_run uuid, p_input_tokens int, p_output_tokens int, p_cost numeric,
  p_outcome text, p_latency_ms int) returns void language plpgsql volatile security definer as $$
begin
  perform core_open_own_run(p_run);
  if p_cost is null or p_cost < 0 or p_cost = 'NaN'::numeric then
    raise exception 'core_complete_agent_run: a run needs a cost (0 for a free model)' using errcode = 'check_violation';
  end if;
  if p_input_tokens is null or p_output_tokens is null or exists (select 1 from agent_run where id = p_run
       and (p_cost < cost or p_input_tokens < input_tokens or p_output_tokens < output_tokens)) then
    raise exception 'core_complete_agent_run: tokens and cost cannot go below what was already recorded' using errcode = 'check_violation';
  end if;
  update agent_run set input_tokens = p_input_tokens, output_tokens = p_output_tokens,
                       cost = p_cost, outcome = p_outcome, latency_ms = greatest(coalesce(p_latency_ms, 0), 0),
                       completed_at = now()
   where id = p_run;
end $$;
comment on function core_complete_agent_run(uuid, int, int, numeric, text, int) is
  'Close this session''s open run once, with tokens, cost and outcome. AI-011.';

-- 0023's one-shot recorder stays for callers that record a finished run, but it now passes the same budget check
-- and records the run closed, so it cannot be used to open a run that never passed the check.
create or replace function core_record_agent_run(p_model text, p_prompt_version text, p_tool_schema_version text,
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
  if p_cost = 'NaN'::numeric then
    raise exception 'core_record_agent_run: a run needs a cost' using errcode = 'check_violation';
  end if;
  perform pg_advisory_xact_lock(hashtextextended('core_model_budget', 0));
  if exists (select 1 from model_budget where currency <> coalesce(p_cost_currency, 'USD')) then
    raise exception 'core_record_agent_run: runs must be costed in the budget currency' using errcode = 'check_violation';
  end if;
  perform core_model_budget_check();
  insert into agent_run (person_id, agent, model, prompt_version, tool_schema_version, input_tokens, output_tokens, cost, cost_currency,
                         started_at, completed_at, outcome)
  values (me, agent, p_model, p_prompt_version, p_tool_schema_version, coalesce(p_input_tokens, 0), coalesce(p_output_tokens, 0),
          coalesce(p_cost, 0), coalesce(p_cost_currency, 'USD'), now(), now(), 'answered')
  returning id into r;
  return r;
end $$;

-- The trace columns are server-set or set through these functions only: a direct write by an application
-- session is refused (core_app has select only, so this guards the owner's own code paths too).
create function core_agent_run_stamp() returns trigger language plpgsql as $$
begin
  if tg_op = 'UPDATE' and (new.person_id, new.agent, new.model, new.prompt_version, new.tool_schema_version, new.started_at, new.recorded_at)
     is distinct from (old.person_id, old.agent, old.model, old.prompt_version, old.tool_schema_version, old.started_at, old.recorded_at) then
    raise exception 'agent_run: who, which model and when are fixed once recorded' using errcode = 'insufficient_privilege';
  end if;
  if tg_op = 'UPDATE' and old.completed_at is not null then
    raise exception 'agent_run: a closed run does not change' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger agent_run_stamp before update on agent_run for each row execute function core_agent_run_stamp();

-- ---------------------------------------------------------------------------------------------------------------
-- Cost per accepted draft, by process, from trace and event-log rows only. A run's draft is the event it wrote
-- (event_log.agent_run_id); it is accepted when a rule completed it or a person approved its process
-- (bp_task.decided with decision approved on the same process instance). Cost counts every run of the process,
-- including runs that drafted nothing.
create view core_cost_per_accepted_draft with (security_invoker = true) as
with drafts as (
  select e.agent_run_id as run_id, e.id as event_id,
         (e.event_type like '%.completed' or exists (
            select 1 from event_log d where d.event_type = 'bp_task.decided' and d.bp_instance_id = e.bp_instance_id
               and d.payload ->> 'decision' = 'approved')) as accepted
    from event_log e where e.agent_run_id is not null)
select r.process, r.cost_currency,
       count(distinct r.id) as runs,
       count(distinct d.event_id) as drafts,
       count(distinct d.event_id) filter (where d.accepted) as accepted,
       (select sum(x.cost) from agent_run x where x.process = r.process and x.cost_currency = r.cost_currency) as cost,
       round((select sum(x.cost) from agent_run x where x.process = r.process and x.cost_currency = r.cost_currency)
             / nullif(count(distinct d.event_id) filter (where d.accepted), 0), 6) as cost_per_accepted_draft
  from agent_run r left join drafts d on d.run_id = r.id
 where r.process is not null
 group by r.process, r.cost_currency;
comment on view core_cost_per_accepted_draft is 'Per process: agent runs, drafts, drafts accepted (by a rule or a person''s approval) and cost per accepted draft, from agent_run and event_log only. AI-011.';
revoke all on core_cost_per_accepted_draft from public;

-- Service accounts never get the trace tables or the budgets (SEC-029).
create or replace function core_service_forbidden_table(p_table text) returns boolean language sql stable security definer as $$
  select p_table like '%special_category%'
      or exists (select 1 from sensitivity_register r where r.table_name = p_table and r.class = 'special_category')
      -- Tables security/sensitivity/register.csv classes as special category (health: leave and absence reasons).
      -- blueprint/core/tests/test_service_accounts.py fails when the register names one this list misses.
      or p_table in ('leave_request', 'leave_of_absence', 'leave_idempotency', 'worker_unavailability')
      or p_table in ('service_account', 'role_assignment', 'role_definition', 'role_permission', 'sensitivity_register',
                     'sensitivity_class', 'core_schema_migration', 'load_batch', 'assignment', 'org_assignment',
                     'event_log', 'bp_task', 'bp_instance', 'bp_definition', 'agent_run', 'agent_tool_call', 'model_budget')
      -- Approval routes and decisions, process history, and bank details (a changed bank account diverts a payment).
      or p_table in ('fin_document_approval', 'fin_approval_route', 'workflow_event', 'party_bank_account')
      or p_table like '%approval%' or p_table like '%bank\_account%'
      -- Internal markers the core's own triggers set while they write (never granted to anyone).
      or p_table like '%\_writing'
      or p_table like 'sod\_%' or p_table like 'autonomy\_%'
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Pin and grant.
do $$ declare f text; begin
  foreach f in array array['core_model_spend(uuid, char)', 'core_model_budget_check()', 'core_model_budget_used()',
                           'core_begin_agent_run(text, text, text, text, text, text, char)', 'core_open_own_run(uuid)',
                           'core_record_agent_tool_call(uuid, text, int, int, boolean, text)',
                           'core_complete_agent_run(uuid, int, int, numeric, text, int)', 'core_agent_run_stamp()',
                           'core_add_agent_run_usage(uuid, int, int, numeric)',
                           'core_record_agent_run(text, text, text, int, int, numeric, char)',
                           'core_service_forbidden_table(text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_model_spend(uuid, char), core_model_budget_check(), core_model_budget_used(),
  core_begin_agent_run(text, text, text, text, text, text, char), core_open_own_run(uuid),
  core_record_agent_tool_call(uuid, text, int, int, boolean, text), core_complete_agent_run(uuid, int, int, numeric, text, int),
  core_add_agent_run_usage(uuid, int, int, numeric) from public;
grant execute on function core_model_budget_check(), core_model_budget_used(),
  core_begin_agent_run(text, text, text, text, text, text, char),
  core_record_agent_tool_call(uuid, text, int, int, boolean, text), core_complete_agent_run(uuid, int, int, numeric, text, int),
  core_add_agent_run_usage(uuid, int, int, numeric) to core_app;
