-- SEC-029: a register of service accounts for unattended jobs. Every job has one named person who answers for it,
-- a narrow grant, ceilings, an expiry date, and never decides anything.
--
-- Before this migration, event_log.actor_service was free text: any writer could put any name in it, and a job
-- that connected with the schema owner's rights could read and write everything.
--
-- After it:
-- * service_account names every non-person actor. event_log.actor_service references it, and an event that names an
--   unknown account, or one past its expiry date, is refused. Built-in accounts ('seed', 'load', 'finance_journal_load',
--   'owner') are the core's own owner-run seeds, loads and hand changes; they hold no login and no grant.
-- * A job connects as its own database login (login_role), which is a member of core_service and nothing else.
--   core_service has no login. Rights work like this:
--     - It may read and write (select, insert, update; never delete or truncate) only the tables named in the
--       account's tables list.
--     - Each such table has a policy for core_service that checks the list, and the account must not be expired.
--     - It is never given special category tables, the security tables (roles, segregation of duties, autonomy,
--       sensitivity, this register) or the bitemporal assignment tables. The register refuses them.
--   A login that is a member of core_service but registered for no account sees nothing.
-- * In a service session the database stamps event_log: actor_service is the session's account, and there is no
--   person, no agent and no caller-supplied recorded time. The account's last use is recorded. A job appends events
--   through core_service_append_event; event_log itself is never in its grant.
-- * core_service_gate(command, rows, amount) is the check a job calls before a write, as agents call
--   core_autonomy_gate. It refuses:
--     - a command not in the account's list;
--     - any human_only command;
--     - a command unknown to the autonomy policy;
--     - rows or an amount over the account's or the command's ceiling.
-- * A service session never decides a process step: bp_task refuses a decision from it, whatever the grants.
-- * core_register_service_account(...) is the only way an application session adds or changes an account. It needs
--   a person holding security_admin, never an agent, and records the change as an event.
-- * core_service_account_review lists every account with its owner, grants, ceilings, last use and days to expiry.
--   It flags an account with no owner, one that has expired or expires within 30 days, one past its secret
--   rotation date, and one never used.

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'core_service') then
    create role core_service nologin;
  end if;
end $$;

create table service_account (
  name text primary key check (name ~ '^[a-z][a-z0-9_.-]{1,62}$'),
  purpose text not null check (length(purpose) between 3 and 500),
  owner_person_id uuid references person,          -- the person who answers for the job; the review flags none
  login_role text unique check (login_role is null or login_role ~ '^[a-z_][a-z0-9_]{1,62}$'),
  commands text[] not null default '{}',           -- autonomy_command ids the job may run (core_service_gate)
  tables text[] not null default '{}',             -- the only tables it may read and write
  max_rows int check (max_rows > 0),
  max_amount numeric check (max_amount >= 0),
  expires_on date,
  rotate_secret_by date,
  built_in boolean not null default false,         -- the core's own owner-run loads: no login, no grant, no expiry
  last_used_at timestamptz,
  created_at timestamptz not null default now(),
  check (built_in or expires_on is not null),
  check (not built_in or (login_role is null and tables = '{}' and commands = '{}')));
comment on table service_account is 'SEC-029: every non-person actor. event_log.actor_service references it; a job runs as its login_role (a member of core_service), limited to its tables and commands, until expires_on.';

insert into service_account (name, purpose, built_in) values
  ('seed', 'Demo data loaded by blueprint/core/seed.sh and the area seeds, run by the schema owner', true),
  ('load', 'History backfills in migrations (HR-024) and loads written in a core_loader batch (FIN-023)', true),
  ('finance_journal_load', 'Journals posted by a Finance load through its core_loader batch (FIN-023)', true),
  ('owner', 'Changes made in the schema owner''s own session with no signed-in person, such as a kill switch set by hand (SEC-006); the login is in the event''s rationale', true);

alter table service_account enable row level security;
alter table service_account force row level security;
-- A security admin sees every account; an owner sees the accounts they answer for. Nobody writes directly.
create policy service_account_read on service_account for select to core_app
  using (core_has_role('security_admin') or owner_person_id = core_person_id());
grant select on service_account to core_app;
revoke insert, update, delete, truncate on service_account from core_app;

alter table event_log add constraint event_log_actor_service_registered
  foreign key (actor_service) references service_account (name) not valid;

-- SEC-006's switch audit named an owner session as free text ('owner session (<login>)'). It now names the built-in
-- 'owner' account and keeps the login in the rationale, so the evidence is the same and actor_service stays registered.
create or replace function core_autonomy_switch_audit() returns trigger language plpgsql security definer as $$
begin
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, previous, rationale,
                         actor_person_id, actor_service, via_agent, recorded_at)
  values ('autonomy.switch_changed', 'autonomy_switch', null, current_date,
          case when tg_op = 'DELETE' then '{}'::jsonb else to_jsonb(new) end,
          case when tg_op = 'INSERT' then null else to_jsonb(old) end,
          case when core_person_id() is null then tg_op || ' in owner session (' || session_user || ')' else tg_op end,
          core_person_id(),
          case when core_person_id() is null then 'owner' end,
          core_via_agent(), now());
  return null;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The service session.
-- A login that could act as the owner or a person is never a job's login: a superuser or BYPASSRLS role, the owner of
-- event_log or a member of it, or a member of core_app or core_loader. (A superuser and, on Postgres 16, the role
-- that created core_service both count as its members, so membership alone proves nothing.)
create function core_service_login_unsafe(p_login text) returns boolean language sql stable security definer as $$
  select exists (select 1 from pg_roles r where r.rolname = p_login
                 and (r.rolsuper or r.rolbypassrls
                      or pg_has_role(r.oid, (select relowner from pg_class where oid = 'event_log'::regclass), 'member')
                      or pg_has_role(r.oid, 'core_app', 'member') or pg_has_role(r.oid, 'core_loader', 'member')))
$$;
comment on function core_service_login_unsafe(text) is 'SEC-029: the login is a superuser, holds BYPASSRLS, is or belongs to the schema owner, or belongs to core_app or core_loader, so it can never be a service account''s login.';

create function core_service_account() returns text language sql stable security definer as $$
  -- The account whose login this session uses, or null. Token claims always win: a signed-in request is a person.
  select a.name from service_account a
  where a.login_role = session_user and not a.built_in and not core_in_session()
    and pg_has_role(session_user, 'core_service', 'member') and not core_service_login_unsafe(session_user)
$$;
comment on function core_service_account() is 'SEC-029: the service account this session runs as (its login is the account''s login_role and a member of core_service), or null.';

-- 0013's writer kind counted a job's login as the owner (it is neither core_app nor core_loader). It is now 'service',
-- so owner-only paths (0021's report, 0024's switch) refuse it, and 0013's stamps leave its events to the stamp below.
create or replace function core_writer_kind() returns text language sql stable security definer as $$
  select case
    when core_in_session() then 'app'
    when core_service_account() is not null then 'service'
    when (select rolsuper or rolbypassrls from pg_roles where rolname = session_user) then 'owner'
    when pg_has_role(session_user, (select relowner from pg_class where oid = 'event_log'::regclass), 'usage') then 'owner'
    when pg_has_role(session_user, 'core_app', 'member') then 'app'
    when pg_has_role(session_user, 'core_loader', 'member') then 'loader'
    else 'owner' end
$$;

create function core_service_live(p_name text) returns boolean language sql stable security definer as $$
  select exists (select 1 from service_account a where a.name = p_name
                 and (a.built_in or (a.expires_on >= current_date and a.owner_person_id is not null)))
$$;
comment on function core_service_live(text) is 'SEC-029: the account exists, has an owner and has not expired (built-in accounts never expire).';

create function core_service_may(p_table text) returns boolean language sql stable security definer as $$
  select exists (select 1 from service_account a
                 where a.name = core_service_account() and core_service_live(a.name) and p_table = any (a.tables))
$$;
comment on function core_service_may(text) is 'SEC-029: the service session''s account is live and lists this table. Used by the core_service policies.';

-- The event is one this session's job wrote (outbox rows a job may see and touch).
create function core_service_own_event(p_event bigint) returns boolean language sql stable security definer as $$
  select p_event is not null and exists (select 1 from event_log e where e.id = p_event and e.actor_service = core_service_account())
$$;
comment on function core_service_own_event(bigint) is 'SEC-029: the event was written by this service session''s account.';

-- Tables a service account may never be given.
create function core_service_forbidden_table(p_table text) returns boolean language sql stable security definer as $$
  select p_table like '%special_category%'
      or exists (select 1 from sensitivity_register r where r.table_name = p_table and r.class = 'special_category')
      -- Tables security/sensitivity/register.csv classes as special category (health: leave and absence reasons).
      -- blueprint/core/tests/test_service_accounts.py fails when the register names one this list misses.
      or p_table in ('leave_request', 'leave_of_absence', 'leave_idempotency', 'worker_unavailability')
      or p_table in ('service_account', 'role_assignment', 'role_definition', 'role_permission', 'sensitivity_register',
                     'sensitivity_class', 'core_schema_migration', 'load_batch', 'assignment', 'org_assignment',
                     'event_log', 'bp_task', 'bp_instance', 'bp_definition', 'agent_run')
      -- Approval routes and decisions, process history, and bank details (a changed bank account diverts a payment).
      or p_table in ('fin_document_approval', 'fin_approval_route', 'workflow_event', 'party_bank_account')
      or p_table like '%approval%' or p_table like '%bank\_account%'
      -- Internal markers the core's own triggers set while they write (never granted to anyone).
      or p_table like '%\_writing'
      or p_table like 'sod\_%' or p_table like 'autonomy\_%'
$$;
comment on function core_service_forbidden_table(text) is 'SEC-029: special category, security, audit and bitemporal tables are never in a service account''s grant. event_log and process tables are written through core functions, not granted.';

-- Grant core_service on every row-secured table it may ever be given, mirroring what the application may do there,
-- column by column: select where core_app may select, and insert or update only on the columns core_app may insert or
-- update (so a table the application changes through commands, such as person, stays read-only to a job). A job never
-- writes a person's sign-in id. Each table gets a policy that checks the account's tables list (core_service_may).
-- Every run first revokes what it granted before, so a table that becomes read-only or forbidden loses the grant.
-- Rerun after a migration adds tables; it is idempotent.
create function core_service_sync() returns int language plpgsql security definer as $$
declare t record; n int := 0; cols text; sel text; ins text; upd text;
  -- Who a person is, what they hold and who approves for them: a job reads these and never writes them, because a
  -- job's policy covers every row of a listed table (core_app's own writes are fenced row by row).
  structural constant text[] := array['person', 'employment', 'position', 'org_unit', 'org_closure', 'party',
                                      'job_profile', 'manager_source_exception', 'approval_setting'];
begin
  for t in select c.oid, c.relname, c.relkind, core_service_forbidden_table(c.relname) as forbidden,
                  c.relkind in ('r', 'p') and c.relrowsecurity as secured
           from pg_class c join pg_namespace s on s.oid = c.relnamespace
           where s.nspname = current_schema() and c.relkind in ('r', 'p', 'v', 'm') order by 2 loop
    select string_agg(quote_ident(attname), ', ' order by attnum) into cols
      from pg_attribute where attrelid = t.oid and attnum > 0 and not attisdropped;
    execute format('revoke all on %I from core_service', t.relname);
    if cols is not null and t.relkind <> 'm' then
      execute format('revoke all (%s) on %I from core_service', cols, t.relname);
    end if;
    if t.relkind in ('r', 'p') then
      execute format('drop policy if exists core_service_access on %I', t.relname);
    end if;
    continue when t.forbidden or not t.secured or not has_table_privilege('core_app', t.oid, 'select');
    select string_agg(quote_ident(attname), ', ' order by attnum) filter (where has_column_privilege('core_app', t.oid, attnum, 'insert')),
           string_agg(quote_ident(attname), ', ' order by attnum) filter (where has_column_privilege('core_app', t.oid, attnum, 'update'))
           , string_agg(quote_ident(attname), ', ' order by attnum) filter (where has_column_privilege('core_app', t.oid, attnum, 'select'))
      into ins, upd, sel
      from pg_attribute where attrelid = t.oid and attnum > 0 and not attisdropped and attname <> 'auth_user_id';
    if t.relname = any (structural) or t.relname like 'role%' then
      ins := null; upd := null;
    elsif t.relname = 'outbox' then
      -- A job queues messages (stamped by the outbox trigger) and marks them processed; it never rewrites one.
      ins := (select string_agg(c, ', ') from unnest(string_to_array(replace(ins, ' ', ''), ',')) c
              where c in ('topic', 'event_id', 'subject_id', 'payload'));
      upd := (select string_agg(c, ', ') from unnest(string_to_array(replace(upd, ' ', ''), ',')) c
              where c in ('processed_at', 'attempts', 'last_error'));
    end if;
    continue when sel is null;
    execute format('grant select (%s) on %I to core_service', sel, t.relname);
    if ins is not null then
      execute format('grant insert (%s) on %I to core_service', ins, t.relname);
    end if;
    if upd is not null then
      execute format('grant update (%s) on %I to core_service', upd, t.relname);
    end if;
    if t.relname = 'outbox' then
      -- Only the job's own messages: each must carry one of its events. Other messages stay unseen and untouched.
      execute 'create policy core_service_access on outbox to core_service using (core_service_may(''outbox'') and core_service_own_event(event_id)) with check (core_service_may(''outbox'') and core_service_own_event(event_id))';
    elsif ins is not null or upd is not null then
      execute format('create policy core_service_access on %I to core_service using (core_service_may(%L)) with check (core_service_may(%L))',
                     t.relname, t.relname, t.relname);
    else
      execute format('create policy core_service_access on %I for select to core_service using (core_service_may(%L))',
                     t.relname, t.relname);
    end if;
    n := n + 1;
  end loop;
  return n;
end $$;
comment on function core_service_sync() is 'SEC-029: (re)grants core_service on every row-secured table a service account may be given, mirroring core_app column by column (never auth_user_id; read-only on person, employment, position, org units, party and role tables; outbox only queued and marked processed), each behind a policy that checks the account''s tables list. Revokes first, so a narrowed or forbidden table loses the grant. Owner only; migrate.sh runs it after each migration run.';
select core_service_sync();

-- ---------------------------------------------------------------------------------------------------------------
-- event_log: who a service event is from comes from the session; a named account must be registered and live.
create function core_event_log_service() returns trigger language plpgsql security definer as $$
declare me text := core_service_account();
begin
  if me is not null then
    if not core_service_live(me) then
      raise exception 'event_log: service account % has expired or has no owner', me using errcode = 'insufficient_privilege';
    end if;
    new.actor_service := me;
    new.actor_person_id := null;
    new.via_agent := null;
    new.recorded_at := now();
    update service_account set last_used_at = now()
      where name = me and (last_used_at is null or last_used_at < now() - interval '1 minute');
  elsif new.actor_service is not null and new.actor_person_id is null then
    if not exists (select 1 from service_account where name = new.actor_service) then
      raise exception 'event_log: % is not a registered service account (SEC-029: register it first)', new.actor_service
        using errcode = 'foreign_key_violation';
    end if;
    if not core_service_live(new.actor_service) then
      raise exception 'event_log: service account % has expired or has no owner', new.actor_service
        using errcode = 'insufficient_privilege';
    end if;
    update service_account set last_used_at = now()
      where name = new.actor_service and (last_used_at is null or last_used_at < now() - interval '1 minute');
  end if;
  return new;
end $$;
-- Runs after event_log_agent_check and event_log_detail_guard and before event_log_stamp (triggers fire by name).
create trigger event_log_service before insert on event_log for each row execute function core_event_log_service();

-- A service session never decides a step, whatever it has been granted.
create function core_bp_task_no_service_decision() returns trigger language plpgsql security definer as $$
begin
  if core_service_account() is not null
     and (new.decision is not null or new.decided_at is not null or new.decided_by is not null)
     and (tg_op = 'INSERT' or new.decision is distinct from old.decision or new.decided_at is distinct from old.decided_at
          or new.decided_by is distinct from old.decided_by) then
    raise exception 'bp_task: service account % cannot decide a step (SEC-029); a person decides', core_service_account()
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger bp_task_no_service_decision before insert or update on bp_task
  for each row execute function core_bp_task_no_service_decision();

-- ---------------------------------------------------------------------------------------------------------------
-- The gate a job calls before it writes.
create function core_service_gate(p_command text, p_rows int, p_amount numeric) returns jsonb
language plpgsql volatile security definer as $$
declare
  me text := core_service_account();
  a service_account;
  c autonomy_command;
begin
  if me is null then
    raise exception 'core_service_gate: not a service session (connect as the account''s login)' using errcode = 'insufficient_privilege';
  end if;
  select * into a from service_account where name = me;
  if not core_service_live(me) then
    return jsonb_build_object('ok', false, 'code', 'SERVICE_EXPIRED', 'reason', me || ' has expired or has no owner');
  end if;
  if coalesce(p_rows, 0) < 0 or coalesce(p_amount, 0) < 0 or p_amount = 'NaN'::numeric then
    return jsonb_build_object('ok', false, 'code', 'CEILING_EXCEEDED', 'reason', 'rows and amount must be numbers of zero or more');
  end if;
  select * into c from autonomy_command where command_id = p_command;
  if not found then
    return jsonb_build_object('ok', false, 'code', 'UNKNOWN_COMMAND', 'reason', p_command || ' is not in the autonomy policy');
  end if;
  if c.tier = 'human_only' then
    return jsonb_build_object('ok', false, 'code', 'HUMAN_ONLY', 'reason', p_command || ' is human_only: a person submits it');
  end if;
  if not (p_command = any (a.commands)) then
    return jsonb_build_object('ok', false, 'code', 'NOT_GRANTED', 'reason', format('%s may not run %s', me, p_command));
  end if;
  if (a.max_rows is not null and coalesce(p_rows, 0) > a.max_rows) or (c.max_rows is not null and coalesce(p_rows, 0) > c.max_rows) then
    return jsonb_build_object('ok', false, 'code', 'CEILING_EXCEEDED',
      'reason', format('%s writes %s rows; the ceiling is %s', p_command, p_rows, least(a.max_rows, c.max_rows)));
  end if;
  if (a.max_amount is not null and coalesce(p_amount, 0) > a.max_amount) or (c.max_amount is not null and coalesce(p_amount, 0) > c.max_amount) then
    return jsonb_build_object('ok', false, 'code', 'CEILING_EXCEEDED',
      'reason', format('%s moves %s; the ceiling is %s', p_command, p_amount, least(a.max_amount, c.max_amount)));
  end if;
  update service_account set last_used_at = now() where name = me;
  return jsonb_build_object('ok', true, 'account', me, 'owner_person_id', a.owner_person_id);
end $$;
comment on function core_service_gate(text, int, numeric) is 'SEC-029: call before a job writes. Refuses a command outside the account''s list, any human_only or unknown command, and rows or amounts over the account''s or the command''s ceiling.';

-- How a job records what it did. event_log is not in any account's grant: a job appends through this function, and
-- the stamp above names the account. The account must be live; the subject is the job's own business (its tables
-- list already bounds what it can touch).
create function core_service_append_event(p_event_type text, p_subject_type text, p_subject_id uuid,
                                          p_effective_date date, p_payload jsonb) returns bigint
language plpgsql volatile security definer as $$
declare me text := core_service_account(); id bigint;
begin
  if me is null then
    raise exception 'core_service_append_event: not a service session' using errcode = 'insufficient_privilege';
  end if;
  if not core_service_live(me) then
    raise exception 'core_service_append_event: % has expired or has no owner', me using errcode = 'insufficient_privilege';
  end if;
  -- A job records its own work under its own prefix, 'svc.<account>.<what>', so a job's event is never read as a
  -- business event (hire, job change, decision, personal detail) that the core's own commands record.
  if p_event_type is null or p_subject_type is null or left(p_event_type, length('svc.' || me || '.')) <> 'svc.' || me || '.'
     or length(p_event_type) <= length('svc.' || me || '.') then
    raise exception 'core_service_append_event: % is not a job''s event (name it svc.%.<what>)', p_event_type, me
      using errcode = 'insufficient_privilege';
  end if;
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
  values (p_event_type, p_subject_type, p_subject_id, coalesce(p_effective_date, current_date), coalesce(p_payload, '{}'::jsonb), me)
  returning event_log.id into id;
  return id;
end $$;
comment on function core_service_append_event(text, text, uuid, date, jsonb) is 'SEC-029: a job appends an event; actor_service is its account, never a person or agent.';

-- ---------------------------------------------------------------------------------------------------------------
-- Registering an account (a security admin, never an agent).
create function core_register_service_account(p_name text, p_purpose text, p_owner uuid, p_login text,
    p_commands text[], p_tables text[], p_max_rows int, p_max_amount numeric, p_expires_on date, p_rotate_by date)
returns void language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  bad text;
begin
  if me is null then
    raise exception 'core_register_service_account: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'core_register_service_account: an agent session cannot register a service account' using errcode = 'insufficient_privilege';
  end if;
  if not core_has_role('security_admin') then
    raise exception 'core_register_service_account: needs the security_admin role' using errcode = 'insufficient_privilege';
  end if;
  if p_owner is null or not exists (select 1 from person where id = p_owner) then
    raise exception 'core_register_service_account: a service account needs one named owner' using errcode = 'check_violation';
  end if;
  if p_expires_on is null or p_expires_on <= current_date or p_expires_on > current_date + 366 then
    raise exception 'core_register_service_account: expiry must be within the next year' using errcode = 'check_violation';
  end if;
  select string_agg(t, ', ') into bad from unnest(coalesce(p_tables, '{}')) t where core_service_forbidden_table(t)
    or not exists (select 1 from pg_policy where polrelid = to_regclass(t) and polname = 'core_service_access');
  if bad is not null then
    raise exception 'core_register_service_account: a service account cannot be given %', bad using errcode = 'insufficient_privilege';
  end if;
  select string_agg(x, ', ') into bad from unnest(coalesce(p_commands, '{}')) x
    where not exists (select 1 from autonomy_command c where c.command_id = x and c.tier <> 'human_only');
  if bad is not null then
    raise exception 'core_register_service_account: % is human_only or not in the autonomy policy', bad using errcode = 'insufficient_privilege';
  end if;
  if p_login is not null and core_service_login_unsafe(p_login) then
    raise exception 'core_register_service_account: % can act as the owner or a person; a job needs a login of its own', p_login
      using errcode = 'insufficient_privilege';
  end if;
  if exists (select 1 from service_account where name = p_name and built_in) then
    raise exception 'core_register_service_account: % is built in', p_name using errcode = 'insufficient_privilege';
  end if;
  insert into service_account (name, purpose, owner_person_id, login_role, commands, tables, max_rows, max_amount,
                               expires_on, rotate_secret_by)
  values (p_name, p_purpose, p_owner, p_login, coalesce(p_commands, '{}'), coalesce(p_tables, '{}'), p_max_rows,
          p_max_amount, p_expires_on, p_rotate_by)
  on conflict (name) do update set purpose = excluded.purpose, owner_person_id = excluded.owner_person_id,
    login_role = excluded.login_role, commands = excluded.commands, tables = excluded.tables,
    max_rows = excluded.max_rows, max_amount = excluded.max_amount, expires_on = excluded.expires_on,
    rotate_secret_by = excluded.rotate_secret_by;
  insert into event_log (event_type, subject_type, payload)
  values ('service_account.registered', 'service_account',
          jsonb_build_object('name', p_name, 'owner_person_id', p_owner, 'login_role', p_login, 'commands', p_commands,
                             'tables', p_tables, 'max_rows', p_max_rows, 'max_amount', p_max_amount,
                             'expires_on', p_expires_on, 'rotate_secret_by', p_rotate_by));
end $$;
comment on function core_register_service_account(text, text, uuid, text, text[], text[], int, numeric, date, date) is
  'SEC-029: adds or changes a service account. A security_admin person, never an agent; one owner; expiry within a year; no special category, security or audit table; no human_only command. The deployer then creates the login and grants it core_service.';

-- outbox (0012): a job queues messages only for events it wrote, stamped now and unprocessed, as a person's session does.
create or replace function core_outbox_stamp() returns trigger language plpgsql security definer as $$
declare me text := core_service_account();
begin
  if me is not null then
    if new.event_id is not null and not exists (select 1 from event_log where id = new.event_id and actor_service = me) then
      raise exception 'outbox: event % was not written by %', new.event_id, me using errcode = 'insufficient_privilege';
    end if;
  elsif not core_in_session() then
    return new;
  elsif new.event_id is not null and not exists (
       select 1 from event_log where id = new.event_id and actor_person_id = core_person_id()) then
    raise exception 'outbox: event % was not written by you', new.event_id using errcode = 'insufficient_privilege';
  end if;
  new.created_at := now();
  new.processed_at := null;
  new.attempts := 0;
  new.last_error := null;
  return new;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The review.
create view core_service_account_review with (security_invoker = true) as
select a.name, a.purpose, a.owner_person_id, a.login_role, a.commands, a.tables, a.max_rows, a.max_amount,
       a.expires_on, a.expires_on - current_date as days_to_expiry, a.rotate_secret_by, a.last_used_at, a.built_in,
       array_remove(array[
         case when not a.built_in and a.owner_person_id is null then 'no_owner' end,
         case when not a.built_in and a.expires_on < current_date then 'expired' end,
         case when not a.built_in and a.expires_on >= current_date and a.expires_on < current_date + 30 then 'expires_soon' end,
         case when not a.built_in and a.rotate_secret_by < current_date then 'rotation_overdue' end,
         case when not a.built_in and a.last_used_at is null then 'never_used' end], null) as flags
from service_account a;
comment on view core_service_account_review is 'SEC-029: each service account with its owner, grants, ceilings, last use and days to expiry, and flags for no owner, expired, expiring within 30 days, secret rotation overdue and never used.';
grant select on core_service_account_review to core_app;

do $$ declare f text; begin
  foreach f in array array['core_service_login_unsafe(text)', 'core_writer_kind()', 'core_outbox_stamp()', 'core_service_account()', 'core_service_live(text)', 'core_service_may(text)',
                           'core_service_forbidden_table(text)', 'core_service_own_event(bigint)', 'core_service_sync()', 'core_event_log_service()',
                           'core_bp_task_no_service_decision()', 'core_service_gate(text, int, numeric)',
                           'core_service_append_event(text, text, uuid, date, jsonb)', 'core_autonomy_switch_audit()',
                           'core_register_service_account(text, text, uuid, text, text[], text[], int, numeric, date, date)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function core_service_account(), core_service_live(text), core_service_may(text) to core_app, core_service;
grant execute on function core_service_own_event(bigint) to core_service;
grant execute on function core_service_gate(text, int, numeric), core_service_append_event(text, text, uuid, date, jsonb) to core_service;
grant execute on function core_register_service_account(text, text, uuid, text, text[], text[], int, numeric, date, date) to core_app;
