-- SEC-010 follow-ups, migration 0052: from the core review of 0048.
--
-- Before:
-- * core_via_agent() counted any MEMBER of core_agent as an agent. On PostgreSQL 16 a CREATEROLE owner (the Supabase
--   postgres pattern) is made an admin-option member of every role it creates, so the owner would read as an agent
--   and be refused its own work.
-- * me_overview showed an agent session the dates of the person's pay account, its scheduled changes and a bank
--   change waiting for its code (accounts were already masked to no digits). Every column of bank_change_request is
--   walled, and the timing of a bank change is part of it.
--
-- After:
-- * A login that owns the core (it holds the role that owns event_log, as core_writer_kind decides 'owner') or is a
--   superuser is never an agent, and on PostgreSQL 16 an admin-option-only membership does not make one. Every
--   other member of core_agent, NOINHERIT and BYPASSRLS included, still is.
-- * me_overview in an agent session leaves out pay_account, pay_account_changes and bank_change_request and says
--   why (bank: 'walled from agent sessions (SEC-010)'). The person reading their own page sees all of it, as before.

-- Which memberships make an agent: on PostgreSQL 16 and later, one that carries INHERIT or SET (a NOINHERIT login
-- still has SET), not an admin-option-only one; PostgreSQL 15 has neither option and grants no automatic admin, so
-- MEMBER there. BYPASSRLS is no exception: after SET ROLE core_app row security runs as core_app, so the login's
-- BYPASSRLS protects nothing and an exception would only open the wall (core review of #402).
do $do$
declare member_test text := case when current_setting('server_version_num')::int >= 160000
  then $t$(pg_catalog.pg_has_role(session_user, 'core_agent', 'USAGE') or pg_catalog.pg_has_role(session_user, 'core_agent', 'SET'))$t$
  else $t$pg_catalog.pg_has_role(session_user, 'core_agent', 'MEMBER')$t$ end;
begin
  execute format($f$
create or replace function core_via_agent() returns text language sql stable as $$
  select coalesce(
    nullif(coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'via_agent',
                    nullif(current_setting('request.jwt.claim.via_agent', true), '')), ''),
    case when %s
              and not coalesce((select r.rolsuper from pg_catalog.pg_roles r where r.rolname = session_user), false)
              and not pg_catalog.pg_has_role(session_user, (select c.relowner from pg_catalog.pg_class c
                                                            where c.oid = 'event_log'::regclass), 'USAGE')
         then 'core_agent:' || session_user end)
$$$f$, member_test);
end $do$;
comment on function core_via_agent() is
  'The agent acting for the signed-in person: the via_agent claim of the verified token, else core_agent:<login> when the login is a member of core_agent and does not own the core (SEC-010, 0052); null when the person acts directly. SEC-028.';

-- me_overview (0042) keeps its body; the published name now takes the bank keys out for an agent session.
alter function me_overview(uuid) rename to core_me_overview_full;
revoke execute on function core_me_overview_full(uuid) from public, core_app;
comment on function core_me_overview_full(uuid) is 'HR-011''s me_overview body (0042); called only by me_overview, which walls the bank keys from agent sessions (0052).';

create function me_overview(p_person uuid default null) returns jsonb language sql stable security definer as $$
  select case when r is null or not core_agent_session() then r
              else (r - array['pay_account', 'pay_account_changes', 'bank_change_request'])
                   || jsonb_build_object('bank', 'walled from agent sessions (SEC-010)') end
  from core_me_overview_full(p_person) r
$$;
comment on function me_overview(uuid) is 'HR-011: the signed-in person''s own page: jobs, contact, emergency contacts, time off, pay account (masked), a bank change waiting for its code, open requests with who each waits on. Another person''s id returns null. In an agent session the pay account, its changes and a waiting bank change are left out (SEC-010, 0052).';

do $$ declare f text; begin
  foreach f in array array['core_via_agent()', 'me_overview(uuid)', 'core_me_overview_full(uuid)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function me_overview(uuid) to core_app;
