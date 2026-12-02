-- PSA-004: decision hooks. A module reacts to a decided step of its own process without changing the core schema.
--
-- Before this, a module that needed to act when a person decided one of its steps (PSA's time approval: approve or
-- return the entries behind the task) had to put its own trigger on bp_task, which changes a core table from a module
-- schema (blueprint/check/check_schemas.py refuses that). Now the core has one trigger that, when a step goes from
-- open to approved, denied or sent_back, looks up a hook for the process type and step and calls it with the task id,
-- in the same transaction: an exception in the hook refuses the decision.
--
-- Hooks are rows (data, not schema), written only by the schema owner, typically in the module's own migration:
--   insert into core.bp_decision_hook (bp_type, step_key, handler, purpose)
--   values ('psa_time_approval', 'approve', 'psa.time_apply_decision(uuid)', '...');
-- The handler takes the task id (uuid) and returns void. It runs with the owner's rights, so it must check what it does.

create table bp_decision_hook (
  bp_type text not null,
  step_key text not null,
  handler regprocedure not null,
  purpose text not null check (length(purpose) between 3 and 500),
  created_at timestamptz not null default now(),
  primary key (bp_type, step_key));
comment on table bp_decision_hook is 'PSA-004: per process type and step, the module function called with the task id when a person decides that step. Owner only.';

comment on column bp_decision_hook.bp_type is 'The process type the hook is for, such as psa_time_approval.';
comment on column bp_decision_hook.step_key is 'The step of that process whose decision calls the hook.';
comment on column bp_decision_hook.handler is 'The function called with the task id: one uuid argument, returns void, SECURITY DEFINER.';
comment on column bp_decision_hook.purpose is 'What the hook does, in plain words.';
comment on column bp_decision_hook.created_at is 'When the hook was registered.';

alter table bp_decision_hook enable row level security;
alter table bp_decision_hook force row level security;
create policy bp_decision_hook_read on bp_decision_hook for select to core_app using (true);
grant select on bp_decision_hook to core_app;
revoke insert, update, delete, truncate on bp_decision_hook from core_app;

create function core_bp_decision_dispatch() returns trigger language plpgsql security definer as $$
declare h regprocedure; nsp name; fn name;
begin
  select k.handler into h
  from bp_instance i join bp_decision_hook k on k.bp_type = i.bp_type and k.step_key = new.step_key
  where i.id = new.bp_instance_id;
  if h is not null then
    -- Call exactly the registered function: its own schema and name, quoted, with the one uuid argument.
    select n.nspname, p.proname into nsp, fn from pg_proc p join pg_namespace n on n.oid = p.pronamespace where p.oid = h;
    if fn is null then
      raise exception 'bp_decision_hook: the handler for % / % no longer exists', new.step_key, new.bp_instance_id;
    end if;
    execute format('select %I.%I($1::uuid)', nsp, fn) using new.id;
  end if;
  return new;
end $$;
comment on function core_bp_decision_dispatch() is 'PSA-004: calls the bp_decision_hook handler for a step that a person just decided.';
do $$ begin
  execute format('alter function core_bp_decision_dispatch() set search_path = %I, pg_temp', current_schema());
end $$;
revoke execute on function core_bp_decision_dispatch() from public;

-- A hook must name a function of one uuid argument that returns void and runs SECURITY DEFINER: a wrong registration
-- fails here, with a clear message, instead of at the first decision.
create function core_bp_decision_hook_check() returns trigger language plpgsql as $$
begin
  if not exists (select 1 from pg_proc p where p.oid = new.handler and p.pronargs = 1
                 and p.proargtypes[0] = 'uuid'::regtype and p.prorettype = 'void'::regtype and p.prosecdef) then
    raise exception 'bp_decision_hook: % must take one uuid, return void and be SECURITY DEFINER', new.handler
      using errcode = '22023';
  end if;
  return new;
end $$;
do $$ begin
  execute format('alter function core_bp_decision_hook_check() set search_path = %I, pg_temp', current_schema());
end $$;
revoke execute on function core_bp_decision_hook_check() from public;
create trigger bp_decision_hook_check before insert or update on bp_decision_hook
  for each row execute function core_bp_decision_hook_check();

create trigger bp_task_decision_hook after update of status on bp_task
  for each row when (old.status = 'open' and new.status in ('approved', 'denied', 'sent_back'))
  execute function core_bp_decision_dispatch();
