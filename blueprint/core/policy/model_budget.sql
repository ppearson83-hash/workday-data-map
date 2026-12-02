-- AI-011: the owner's standing rule is no paid services, so the tenant's monthly model budget is 0: only free
-- models (cost 0, such as the site's Workers AI allowance) may run. Applied by blueprint/core/migrate.sh after the
-- migrations. It only adds the budget when none is set, so an owner who later sets a figure keeps it.
do $$ begin
  if to_regclass('model_budget') is not null and not exists (select 1 from model_budget where scope = 'tenant') then
    insert into model_budget (scope, monthly_limit, currency, note)
    values ('tenant', 0, 'USD', 'No paid model spend (owner rule: no paid services). Free models only.');
  end if;
end $$;
