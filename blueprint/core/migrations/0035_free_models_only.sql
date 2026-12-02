-- AI-040, migration 0035: the owner's standing rule is no paid services, so the tenant ships with a model budget
-- of 0, and a 0 budget means "free models only", not "no model at all".
--
-- * A run says whether its model is paid (agent_run.paid). The model gateway (mcp/act/trace.mjs) declares it from the
--   model's price, so the gateway is trusted to price models honestly; the core then enforces the budget:
--   - a paid run is opened, recorded or continued only while every applicable budget has something left
--     (spend < limit), so a 0 budget refuses every paid run before the first call;
--   - a free run never counts against a limit and can never record a cost, so free models keep working whatever was
--     spent before, and no session can spend through a run it opened as free;
--   - model_budget.allow_free = false stops free runs too (the kill switch 0 used to be). Budgets that were already
--     0 before this migration keep their meaning: they get allow_free = false.
-- * core_begin_agent_run(..., p_paid) is the new form; the 0032 form opens a paid run.
-- * The default tenant budget is added here, once: an owner who later sets a figure, or deletes the row (no limit),
--   keeps that.
-- * model_budget.currency becomes an ISO code check instead of a reference: the budget is added before the
--   reference data is seeded.

alter table model_budget drop constraint model_budget_currency_fkey,
  add constraint model_budget_currency_code check (currency ~ '^[A-Z]{3}$'),
  add column allow_free boolean not null default true;
comment on column model_budget.allow_free is 'Whether free (zero-cost) models may run under this budget. false stops every model call for its scope. AI-040.';
comment on column model_budget.monthly_limit is 'Paid model spend allowed per calendar month (UTC), in currency. 0 allows free models only: every paid run is refused. AI-040.';
update model_budget set allow_free = false where monthly_limit = 0;

alter table agent_run add column paid boolean not null default true;
comment on column agent_run.paid is 'Whether the run''s model is priced. A free run can never record a cost and never counts against a limit. Runs from before 0035 count as paid. AI-040.';

-- In the currency the existing budgets already use, so it never clashes with them.
insert into model_budget (scope, monthly_limit, currency, note)
select 'tenant', 0, coalesce((select min(currency) from model_budget), 'USD'),
       'No paid model spend (owner rule: no paid services). Free models only.'
 where not exists (select 1 from model_budget where scope = 'tenant');

-- Whether a run is paid is fixed when it opens: changing it later would lift the budget for a paid run.
create function core_agent_run_paid_fixed() returns trigger language plpgsql as $$
begin
  if new.paid is distinct from old.paid then
    raise exception 'agent_run.paid is set when the run opens and cannot change' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger agent_run_paid_fixed before update of paid on agent_run for each row execute function core_agent_run_paid_fixed();

-- Raises MODEL_BUDGET_EXCEEDED when a run of this kind may not start or go on: a paid run once spend has reached a
-- limit (at once with a 0 limit), a free run only where a budget has allow_free = false.
create function core_model_budget_check(p_paid boolean) returns void language plpgsql stable security definer as $$
declare
  me uuid := core_person_id();
  b model_budget;
  spent numeric;
begin
  for b in select * from model_budget where scope = 'tenant' or person_id = me order by scope desc loop
    if not coalesce(p_paid, true) then
      if not b.allow_free then
        raise exception 'MODEL_BUDGET_EXCEEDED: the % model budget stops every model call, free models included', b.scope
          using errcode = 'P0001', hint = 'Do the task without the model: call the command directly.';
      end if;
      continue;
    end if;
    spent := core_model_spend(case when b.scope = 'person' then b.person_id end, b.currency);
    if spent >= b.monthly_limit then
      raise exception 'MODEL_BUDGET_EXCEEDED: the % model budget for this month (% %) allows no more paid model spend (% spent)',
        b.scope, b.monthly_limit, b.currency, spent
        using errcode = 'P0001', hint = 'Use a free model, do the task without the model, or ask the owner to raise the budget.';
    end if;
  end loop;
end $$;
comment on function core_model_budget_check(boolean) is 'Raises MODEL_BUDGET_EXCEEDED when the tenant or the signed-in person may not start or continue a run: a paid run once this month''s spend has reached a limit (at once with 0), a free run only where allow_free is false. AI-040.';

create or replace function core_model_budget_check() returns void language sql stable security definer as $$
  select core_model_budget_check(true)
$$;
comment on function core_model_budget_check() is 'The check for a paid run: core_model_budget_check(true). AI-011, AI-040.';

create function core_begin_agent_run(p_model text, p_model_version text, p_prompt_version text, p_tool_schema_version text,
  p_process text, p_case_ref text, p_cost_currency char(3), p_paid boolean)
returns uuid language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  agent text := core_via_agent();
  r uuid;
begin
  if me is null or agent is null then
    raise exception 'core_begin_agent_run: only an agent session signed in as a person opens a run' using errcode = 'insufficient_privilege';
  end if;
  if p_paid is null then
    raise exception 'core_begin_agent_run: say whether the model is paid' using errcode = 'check_violation';
  end if;
  -- Paid runs only: a free run reads no spend, so it takes no lock and needs no currency match, and nothing another
  -- session holds can keep free models waiting.
  if p_paid then
    -- One paid opening at a time, so parallel runs cannot all pass the check at the limit.
    perform pg_advisory_xact_lock(hashtextextended('core_model_budget', 0));
    -- A budget counts runs in its own currency: a run in any other currency would escape it.
    if exists (select 1 from model_budget where currency <> coalesce(p_cost_currency, 'USD')) then
      raise exception 'core_begin_agent_run: runs must be costed in the budget currency (%)',
        (select string_agg(distinct currency, ', ') from model_budget) using errcode = 'check_violation';
    end if;
  end if;
  perform core_model_budget_check(p_paid);
  insert into agent_run (person_id, agent, model, model_version, prompt_version, tool_schema_version, process, case_ref,
                         cost_currency, started_at, paid)
  values (me, agent, p_model, p_model_version, p_prompt_version, p_tool_schema_version, p_process, p_case_ref,
          coalesce(p_cost_currency, 'USD'), now(), p_paid)
  returning id into r;
  return r;
end $$;
comment on function core_begin_agent_run(text, text, text, text, text, text, char, boolean) is 'Opens a traced run for the signed-in person through their agent, after the budget check for a paid or a free model. Returns the run id. AI-011, AI-040.';

create or replace function core_begin_agent_run(p_model text, p_model_version text, p_prompt_version text, p_tool_schema_version text,
  p_process text, p_case_ref text default null, p_cost_currency char(3) default 'USD')
returns uuid language sql volatile security definer as $$
  select core_begin_agent_run(p_model, p_model_version, p_prompt_version, p_tool_schema_version, p_process, p_case_ref,
                              p_cost_currency, true)
$$;
comment on function core_begin_agent_run(text, text, text, text, text, text, char) is 'Opens a traced run for a paid model (the 0032 form). AI-011.';

create or replace function core_add_agent_run_usage(p_run uuid, p_input_tokens int, p_output_tokens int, p_cost numeric)
returns boolean language plpgsql volatile security definer as $$
declare r agent_run := core_open_own_run(p_run);
begin
  if p_input_tokens is null or p_output_tokens is null or p_cost is null or p_cost = 'NaN'::numeric
     or p_input_tokens < r.input_tokens or p_output_tokens < r.output_tokens or p_cost < r.cost then
    raise exception 'core_add_agent_run_usage: usage totals only grow' using errcode = 'check_violation';
  end if;
  if not r.paid and p_cost > 0 then
    raise exception 'core_add_agent_run_usage: a run opened for a free model cannot record a cost' using errcode = 'check_violation';
  end if;
  update agent_run set input_tokens = p_input_tokens, output_tokens = p_output_tokens, cost = p_cost where id = p_run;
  begin
    perform core_model_budget_check(r.paid);
    return true;
  exception when raise_exception then
    return false;
  end;
end $$;

create or replace function core_complete_agent_run(p_run uuid, p_input_tokens int, p_output_tokens int, p_cost numeric,
  p_outcome text, p_latency_ms int) returns void language plpgsql volatile security definer as $$
declare r agent_run := core_open_own_run(p_run);
begin
  if p_cost is null or p_cost < 0 or p_cost = 'NaN'::numeric then
    raise exception 'core_complete_agent_run: a run needs a cost (0 for a free model)' using errcode = 'check_violation';
  end if;
  if not r.paid and p_cost > 0 then
    raise exception 'core_complete_agent_run: a run opened for a free model cannot record a cost' using errcode = 'check_violation';
  end if;
  if p_input_tokens is null or p_output_tokens is null
     or p_cost < r.cost or p_input_tokens < r.input_tokens or p_output_tokens < r.output_tokens then
    raise exception 'core_complete_agent_run: tokens and cost cannot go below what was already recorded' using errcode = 'check_violation';
  end if;
  update agent_run set input_tokens = p_input_tokens, output_tokens = p_output_tokens,
                       cost = p_cost, outcome = p_outcome, latency_ms = greatest(coalesce(p_latency_ms, 0), 0),
                       completed_at = now()
   where id = p_run;
end $$;

-- A closed run recorded in one call: paid when it carries a cost.
create or replace function core_record_agent_run(p_model text, p_prompt_version text, p_tool_schema_version text,
  p_input_tokens int default 0, p_output_tokens int default 0, p_cost numeric default 0, p_cost_currency char(3) default 'USD')
returns uuid language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  agent text := core_via_agent();
  is_paid boolean := coalesce(p_cost, 0) > 0;
  r uuid;
begin
  if me is null or agent is null then
    raise exception 'core_record_agent_run: only an agent session signed in as a person records a run'
      using errcode = 'insufficient_privilege';
  end if;
  if p_cost = 'NaN'::numeric or p_cost < 0 then
    raise exception 'core_record_agent_run: a run needs a cost' using errcode = 'check_violation';
  end if;
  if is_paid then
    perform pg_advisory_xact_lock(hashtextextended('core_model_budget', 0));
    if exists (select 1 from model_budget where currency <> coalesce(p_cost_currency, 'USD')) then
      raise exception 'core_record_agent_run: runs must be costed in the budget currency' using errcode = 'check_violation';
    end if;
  end if;
  perform core_model_budget_check(is_paid);
  insert into agent_run (person_id, agent, model, prompt_version, tool_schema_version, input_tokens, output_tokens, cost, cost_currency,
                         started_at, completed_at, outcome, paid)
  values (me, agent, p_model, p_prompt_version, p_tool_schema_version, coalesce(p_input_tokens, 0), coalesce(p_output_tokens, 0),
          coalesce(p_cost, 0), coalesce(p_cost_currency, 'USD'), now(), now(), 'answered', is_paid)
  returning id into r;
  return r;
end $$;

create function core_model_budget_remaining() returns numeric language sql stable security definer as $$
  select min(b.monthly_limit - core_model_spend(case when b.scope = 'person' then b.person_id end, b.currency))
    from model_budget b where b.scope = 'tenant' or b.person_id = core_person_id()
$$;
comment on function core_model_budget_remaining() is 'Paid model spend the tenant''s and the signed-in person''s budgets still allow this month (the smallest); null when none applies. AI-040.';

create or replace function core_model_budget_used() returns numeric language sql stable security definer as $$
  -- At most one tenant budget (model_budget_one_per_scope). A 0 budget is used up once anything is spent.
  select case when monthly_limit = 0 then (core_model_spend(null, currency) > 0)::int::numeric
              else round(core_model_spend(null, currency) / monthly_limit, 4) end
    from model_budget where scope = 'tenant'
$$;
comment on function core_model_budget_used() is 'Tenant paid model spend this month as a share of the tenant budget (1 means used up; with a 0 budget, 1 once anything is spent), for a hosting quota page; null when no tenant budget is set. AI-011, AI-040.';

do $$ declare f text; begin
  foreach f in array array['core_model_budget_check(boolean)', 'core_model_budget_check()', 'core_model_budget_remaining()',
                           'core_model_budget_used()', 'core_begin_agent_run(text, text, text, text, text, text, char, boolean)',
                           'core_begin_agent_run(text, text, text, text, text, text, char)',
                           'core_add_agent_run_usage(uuid, int, int, numeric)',
                           'core_complete_agent_run(uuid, int, int, numeric, text, int)',
                           'core_record_agent_run(text, text, text, int, int, numeric, char)', 'core_agent_run_paid_fixed()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_agent_run_paid_fixed() from public;
revoke execute on function core_model_budget_check(boolean), core_model_budget_remaining(),
  core_begin_agent_run(text, text, text, text, text, text, char, boolean) from public;
grant execute on function core_model_budget_check(boolean), core_model_budget_remaining(),
  core_begin_agent_run(text, text, text, text, text, text, char, boolean) to core_app;
