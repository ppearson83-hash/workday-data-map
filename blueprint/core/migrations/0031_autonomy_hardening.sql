-- SEC-042: autonomy guard hardening, the low findings left from the SEC-006 review (security-reviews/pr242-sec006.md).
--
-- L2  The agent ceilings were race-safe only under READ COMMITTED: a REPEATABLE READ caller that waited for the
--     advisory lock still counted from its old snapshot. Every recorded agent write now also bumps a per-agent
--     counter row; a caller whose snapshot predates another write for the same agent fails with a serialization
--     error (40001) instead of slipping under the ceiling. The engine already retries 40001.
-- L6  Usage rows could be deleted or truncated by the owner, resetting every ceiling, and were kept forever. Rows
--     still inside the daily window (25 hours) cannot be deleted, truncate is refused, and core_autonomy_usage_purge() is the
--     retention path. The person columns of the autonomy tables are in the database's sensitivity register.
-- D5  The act engine writes at most one refusal per agent, person, command and reason a minute and caps an agent's
--     refusals a minute; it trusts the autonomy.refused rows already written, so a signed-in session (an agent
--     through core_append_event) can no longer write one.
-- (L5 and the D5 dedup are in the act engine, mcp/act/engine.mjs.)
--
-- The owner (the migration role, and today the act engine's connection) needs BYPASSRLS: the counter forces row-level
-- security with no policy. The owner can still disable these triggers; that is accepted for the migration role and
-- recorded in security/autonomy-policy.md.

create table autonomy_agent_counter (
  agent text primary key,
  writes bigint not null default 0,
  last_at timestamptz not null default now());
comment on table autonomy_agent_counter is
  'SEC-042: one row per agent, bumped by every recorded agent write, so concurrent ceiling checks conflict on it.';
alter table autonomy_agent_counter enable row level security;
alter table autonomy_agent_counter force row level security;
revoke all on autonomy_agent_counter from core_app;

create function core_autonomy_usage_bump() returns trigger language plpgsql security definer as $$
begin
  -- Under REPEATABLE READ or SERIALIZABLE, updating a row another transaction changed after this one's snapshot
  -- raises 40001; under READ COMMITTED the gate's advisory lock already orders the writers.
  insert into autonomy_agent_counter as c (agent, writes, last_at) values (new.agent, 1, now())
    on conflict (agent) do update set writes = c.writes + 1, last_at = now();
  return new;
end $$;
create trigger autonomy_agent_usage_bump before insert on autonomy_agent_usage
  for each row execute function core_autonomy_usage_bump();

create function core_autonomy_usage_keep() returns trigger language plpgsql security definer as $$
begin
  if tg_op = 'TRUNCATE' then
    raise exception 'autonomy_agent_usage cannot be truncated: it holds the agent ceilings; use core_autonomy_usage_purge()'
      using errcode = 'insufficient_privilege';
  end if;
  if tg_op = 'UPDATE' then
    raise exception 'autonomy_agent_usage rows are not changed' using errcode = 'insufficient_privilege';
  end if;
  if old.at > now() - interval '25 hours' then
    raise exception 'autonomy_agent_usage row % is still inside the daily ceiling window (25 hours, so a daylight-saving day is covered) and cannot be deleted', old.id
      using errcode = 'insufficient_privilege';
  end if;
  return old;
end $$;
create trigger autonomy_agent_usage_keep before update or delete on autonomy_agent_usage
  for each row execute function core_autonomy_usage_keep();
create trigger autonomy_agent_usage_no_truncate before truncate on autonomy_agent_usage
  for each statement execute function core_autonomy_usage_keep();

-- Retention: usage older than p_keep (at least 25 hours, the daily window the ceilings read on any day) is removed.
-- Owner only.
create function core_autonomy_usage_purge(p_keep interval default interval '30 days') returns bigint
language plpgsql security definer as $$
declare n bigint;
begin
  if p_keep is null or p_keep < interval '25 hours' then
    raise exception 'core_autonomy_usage_purge: keep at least 25 hours, the window the ceilings read' using errcode = 'invalid_parameter_value';
  end if;
  delete from autonomy_agent_usage where at < now() - p_keep;
  get diagnostics n = row_count;
  return n;
end $$;

-- Refusal rows are written by the act engine only (the owner's connection), never from a signed-in session, a load
-- or a service account; any case or spacing of the name counts.
create function core_autonomy_refused_guard() returns trigger language plpgsql security definer as $$
begin
  if lower(btrim(new.event_type)) like 'autonomy.refused%' and core_writer_kind() <> 'owner' then
    raise exception 'event_log: % events are written by the act engine only', new.event_type using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger event_log_autonomy_refused_guard before insert on event_log
  for each row execute function core_autonomy_refused_guard();

do $$ declare f text; begin
  foreach f in array array['core_autonomy_usage_bump()', 'core_autonomy_usage_keep()', 'core_autonomy_usage_purge(interval)',
                           'core_autonomy_refused_guard()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
  end loop;
end $$;
revoke execute on function core_autonomy_usage_bump(), core_autonomy_usage_keep(), core_autonomy_usage_purge(interval),
  core_autonomy_refused_guard() from public;

insert into sensitivity_register (table_name, class, person_column) values
  ('autonomy_agent_usage', 'internal', 'person_id'),
  ('autonomy_switch', 'internal', 'set_by')
on conflict (table_name) do nothing;
