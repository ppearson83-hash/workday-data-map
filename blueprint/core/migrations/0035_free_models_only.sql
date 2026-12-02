-- AI-011 follow-up, migration 0035: a zero budget means "no paid model spend", not "no model at all".
--
-- The owner's standing rule is no paid services, so the shipped policy (blueprint/core/policy/model_budget.sql) sets
-- the tenant's monthly model budget to 0. A run on a free model (cost 0, such as the site's Workers AI allowance)
-- must still pass; any paid spend must not.
-- * core_model_budget_check: a budget is used up when spend exceeds it, or, for a budget above 0, reaches it.
--   With a 0 budget, free runs pass and the first paid cost makes every later check fail.
-- * core_model_budget_remaining(): what the tenant's and the signed-in person's budgets still allow this month
--   (the smallest), null when none applies. The gateway refuses a paid model when it is 0 or less, so no paid call
--   is made at all, rather than one paid call before the check notices.
-- * core_model_budget_used(): with a 0 budget, 0 while nothing has been spent and 1 once anything has.
-- * model_budget.currency is an ISO code check instead of a reference, so the policy can set it before seed data.

-- The policy adds the budget right after the migrations, before any seed or reference data: a budget names its
-- currency by ISO code, not through the currency table.
alter table model_budget drop constraint model_budget_currency_fkey,
  add constraint model_budget_currency_code check (currency ~ '^[A-Z]{3}$');

create or replace function core_model_budget_check() returns void language plpgsql stable security definer as $$
declare
  me uuid := core_person_id();
  b model_budget;
  spent numeric;
begin
  for b in select * from model_budget where scope = 'tenant' or person_id = me order by scope desc loop
    spent := core_model_spend(case when b.scope = 'person' then b.person_id end, b.currency);
    if spent > b.monthly_limit or (b.monthly_limit > 0 and spent >= b.monthly_limit) then
      raise exception 'MODEL_BUDGET_EXCEEDED: the % model budget for this month (% %) is used up (% spent)',
        b.scope, b.monthly_limit, b.currency, spent
        using errcode = 'P0001', hint = 'Do the task without the model: call the command directly, or ask the owner to raise the budget.';
    end if;
  end loop;
end $$;
comment on function core_model_budget_check() is 'Raises MODEL_BUDGET_EXCEEDED when the tenant or the signed-in person has used this month''s model budget. A 0 budget allows free (zero-cost) runs only. Call before every model call. AI-011.';

create function core_model_budget_remaining() returns numeric language sql stable security definer as $$
  select min(b.monthly_limit - core_model_spend(case when b.scope = 'person' then b.person_id end, b.currency))
    from model_budget b where b.scope = 'tenant' or b.person_id = core_person_id()
$$;
comment on function core_model_budget_remaining() is 'What the tenant''s and the signed-in person''s model budgets still allow this month (the smallest); null when none applies. A paid model is refused at 0 or less. AI-011.';

create or replace function core_model_budget_used() returns numeric language sql stable security definer as $$
  -- At most one tenant budget (model_budget_one_per_scope). A 0 budget is used up once anything is spent.
  select case when monthly_limit = 0 then (core_model_spend(null, currency) > 0)::int::numeric
              else round(core_model_spend(null, currency) / monthly_limit, 4) end
    from model_budget where scope = 'tenant'
$$;
comment on function core_model_budget_used() is 'Tenant model spend this month as a share of the tenant budget (1 means used up; with a 0 budget, 1 once anything is spent), for a hosting quota page; null when no tenant budget is set. AI-011.';

do $$ declare f text; begin
  foreach f in array array['core_model_budget_check()', 'core_model_budget_remaining()', 'core_model_budget_used()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_model_budget_remaining() from public;
grant execute on function core_model_budget_remaining() to core_app;
