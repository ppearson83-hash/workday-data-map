-- HR-009 / SEC-016, migration 0076: HR events drive directory accounts, and a report compares the two.
--
-- Before: an approved hire queued nothing for the directory, a termination queued provision.account_close that
-- nothing read, and nobody could say which directory accounts had no worker behind them.
--
-- After:
-- * An approved hire queues provision.account, an approved job change provision.account_update, and a termination
--   (0064) provision.account_close. Each outbox row carries ids and the date it is due: the hire date, the change's
--   effective date, the day after the last day. Events written by a seed or a load queue nothing; the reconciliation
--   report and a full sync cover those people. A rescinded hire, job change or termination (0027) queues
--   provision.account_update, due at once: the directory is told when HR takes a decision back, as it was told of
--   the decision.
-- * blueprint/core/jobs/directory_sync.py is the handler. It runs as the registered service account
--   directory-sync (SEC-029; command job/sync_directory, rule R-DIRECTORY-001 with its kill switch) and sees the core
--   only through the functions below:
--     - core_directory_due(): the due rows, with the worker numbers of each person;
--     - core_directory_extract(): the integration engine's own extract for the SCIM example
--       (engine/examples/scim/out/blueprint/extract.sql, copied here word for word; engine/tests/test_blueprint.py
--       fails when the two differ, and a new migration then replaces this function). The engine's runtime turns each
--       row into a SCIM 2.0 User, so the mapping, the transforms, the disclosure record and the sign-off are the
--       engine's, not a second connector's;
--     - core_directory_result(): what the directory answered. A success marks the row processed with its result. A
--       failure adds an attempt and the error, and the row is tried again on the next run, five times in all. Nothing
--       here touches the HR event: it committed before the handler ever ran.
--     - core_directory_listing(): the directory's own list of accounts, replaced whole on each reconciliation.
--     - core_directory_lock(): one run at a time. The job holds a session advisory lock for the whole run; a second
--       instance is told the lock is taken and sends nothing (two runs could each find no account and each create one).
-- * core_integration_failures() lists every directory message whose last attempt failed, with the error;
--   core_integration_retry() gives a row that ran out of attempts another five.
-- * core_directory_reconciliation() lists active directory accounts with no active employment and active employments
--   with no active account, from the last listing.
-- * Who reads these (directory_account, the two reports, the retry): a security admin, or an HR admin whose role
--   reaches everyone (scope all). An HR admin for one part of the organisation does not: the lists cover the whole
--   company. A security admin is told what the directory holds and which worker has no account, never why a worker
--   is not employed.
-- * An erasure (0067) clears the sign-in name this table holds for the person, and a later listing or call does not
--   put it back. The account in the directory itself is the directory's to delete; the job never deletes.
--
-- The job reads names, work emails, job titles, team names and manager numbers: exactly the fields in the engine's
-- disclosure record for the SCIM example, and nothing else. It holds no table grant.

alter table outbox add column result jsonb;
comment on column outbox.result is 'What the handler recorded when it processed the row, or on its last failed attempt: for a directory call, the action, the HTTP status and the directory''s id for the account. Never a name or an address.';

-- ---------------------------------------------------------------------------------------------------------------
-- Hire and Change Job queue their directory message, and so does taking one (or a termination) back with hr_rescind.
-- Only events a process wrote: a seed or a load queues nothing.
create function core_directory_queue() returns trigger language plpgsql security definer as $$
begin
  -- A rescind takes the decision back now, whatever date the decision carried: its message is due at once.
  insert into outbox (topic, event_id, subject_id, payload)
  select case new.event_type when 'worker.hired' then 'provision.account' else 'provision.account_update' end,
         new.id, e.id,
         jsonb_build_object('employment_id', e.id, 'person_id', e.person_id,
                            'from', case when new.event_type like '%.rescinded' then current_date
                                         else coalesce(new.effective_date, current_date) end,
                            'event_id', new.id)
  from employment e where e.id = new.subject_id;
  return null;
end $$;
create trigger event_log_directory_queue after insert on event_log for each row
  when (new.subject_type = 'employment'
        and ((new.event_type in ('worker.hired', 'job.changed') and new.bp_instance_id is not null)
             or (new.event_type in ('worker.hired.rescinded', 'job.changed.rescinded', 'worker.terminated.rescinded')
                 and new.rescinds_event_id is not null)))
  execute function core_directory_queue();

-- ---------------------------------------------------------------------------------------------------------------
-- What the directory holds, as last listed or last answered.
create table directory_account (
  directory_id text primary key check (length(directory_id) between 1 and 200),
  external_id text check (length(external_id) <= 200),
  user_name text check (length(user_name) <= 320),
  active boolean not null,
  source text not null check (source in ('listing', 'call')),
  seen_at timestamptz not null default now());
create index directory_account_external on directory_account (external_id);
comment on table directory_account is 'HR-009: the accounts in the tenant''s directory as the directory-sync job last saw them: replaced whole by each listing (reconciliation), and updated by each answered call. Read by security admins, HR admins for everyone (scope all) and the auditor. Sensitivity class: internal.';
comment on column directory_account.directory_id is 'The directory''s own id for the account (SCIM id).';
comment on column directory_account.external_id is 'The worker number the account carries (SCIM externalId), when it has one.';
comment on column directory_account.user_name is 'The sign-in name (SCIM userName): the work email. Null for the account of a person who has been erased (0067).';
comment on column directory_account.active is 'Whether the directory says the account can sign in.';
comment on column directory_account.source is 'listing (the directory''s own list) or call (the answer to a create, update or disable).';
comment on column directory_account.seen_at is 'When the job saw it (server time).';

-- Who reads the directory lists: a security admin, or an HR admin for everyone. core_has_role('hr_admin') is true for
-- an HR admin of one org as well, and these lists are about the whole company.
create function core_directory_reader() returns boolean language sql stable security definer as $$
  select core_person_id() is not null
     and exists (select 1 from core_my_roles() r
                  where r.role_code = 'security_admin' or (r.role_code = 'hr_admin' and r.scope = 'all'))
$$;
comment on function core_directory_reader() is 'HR-009: true for a signed-in security admin, or an HR admin whose role has scope all. An HR admin scoped to an org or a segment is not a reader of the company-wide directory lists.';
create function core_directory_hr_reader() returns boolean language sql stable security definer as $$
  select core_person_id() is not null
     and exists (select 1 from core_my_roles() r where r.role_code = 'hr_admin' and r.scope = 'all')
$$;
comment on function core_directory_hr_reader() is 'HR-009: true for a signed-in HR admin whose role has scope all: the reader who may be told a worker''s employment status in the reconciliation.';

alter table directory_account enable row level security;
alter table directory_account force row level security;
revoke all on directory_account from public, core_app;
grant select on directory_account to core_app, core_auditor;
create policy directory_account_read on directory_account for select to core_app
  using ((select core_directory_reader()));
create policy directory_account_auditor_read on directory_account for select to core_auditor using (true);

-- An erased person's sign-in name is not kept here. core_erase (0067) empties the person row inside its marked
-- transaction; this trigger rides on that update, so core_erase itself is not replaced or copied. The account is
-- found by the address being cleared or by one of the person's worker numbers (which stay, and name nobody).
create function core_directory_erase() returns trigger language plpgsql security definer as $$
begin
  if core_erasure_marked() then
    update directory_account a set user_name = null
     where a.user_name is not null
       and (lower(a.user_name) = lower(old.work_email)
            or a.external_id in (select e.worker_number from employment e where e.person_id = old.id));
  end if;
  return null;
end $$;
-- core_erase sets legal_name on every person it erases (with or without a work email); the marker decides.
create trigger person_directory_erase after update of legal_name on person for each row
  execute function core_directory_erase();

-- True when the worker number belongs to a person who has been erased: a listing or a call must not bring the
-- sign-in name back.
create function core_directory_erased(p_external_id text) returns boolean language sql stable security definer as $$
  select exists (select 1 from employment e join erasure_register r on r.kind = 'person' and r.subject_id = e.person_id
                  where e.worker_number = p_external_id)
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- The job's gate: the registered account, its command, the policy tier, and the kill switch. Returns the account, or
-- raises; 'off:<switch>' when a switch stops it (the caller reports that and does nothing).
create function core_directory_job(p_rows int) returns text language plpgsql volatile security definer as $$
declare me text := core_service_account(); cmd autonomy_command; gate jsonb; off text;
begin
  if me is null then
    raise exception 'directory_sync: not a service session (connect as the registered account''s login, SEC-029)'
      using errcode = 'insufficient_privilege';
  end if;
  select * into cmd from autonomy_command where command_id = 'job/sync_directory';
  if not found or cmd.tier <> 'rule_completed' or cmd.rule_id is null then
    raise exception 'directory_sync: job/sync_directory is not a rule completion in the autonomy policy (tier %)', cmd.tier
      using errcode = 'insufficient_privilege';
  end if;
  gate := core_service_gate(cmd.command_id, p_rows, 0);
  if not (gate ->> 'ok')::boolean then
    raise exception 'directory_sync: % (%)', gate ->> 'reason', gate ->> 'code' using errcode = 'insufficient_privilege';
  end if;
  off := core_autonomy_off(cmd.command_id, cmd.rule_id, null, true);
  if off is not null then
    return 'off:' || off;
  end if;
  return me;
end $$;

-- One run at a time. The job calls this on a connection it keeps open for the whole run (run, full-sync and
-- reconcile alike): a session advisory lock, released when that connection closes, however the run ends. False means
-- another run holds it; the caller sends nothing. Two runs side by side could each look for an account, find none,
-- and each create it.
create function core_directory_lock() returns boolean language plpgsql volatile security definer as $$
declare me text := core_directory_job(0);
begin
  return pg_try_advisory_lock(hashtextextended('core:directory-sync', 0));
end $$;
comment on function core_directory_lock() is 'HR-009: take the directory-sync run lock for this database session (a session advisory lock; released when the session ends). False when another run holds it. The job''s login only.';

create function core_directory_topic(p_topic text) returns boolean language sql immutable as $$
  select p_topic in ('provision.account', 'provision.account_update', 'provision.account_close')
$$;

create function core_directory_due(p_limit int default 200) returns jsonb language plpgsql volatile security definer as $$
declare me text := core_directory_job(0); rows jsonb;
begin
  if me like 'off:%' then
    return jsonb_build_object('ok', false, 'code', 'SWITCHED_OFF', 'switch', substr(me, 5));
  end if;
  select coalesce(jsonb_agg(jsonb_build_object(
           'outbox_id', o.id, 'topic', o.topic, 'attempts', o.attempts, 'due', o.payload ->> 'from',
           'external_ids', (select coalesce(jsonb_agg(e.worker_number order by e.worker_number), '[]')
                              from employment e where e.person_id = (o.payload ->> 'person_id')::uuid)) order by o.id), '[]')
    into rows
    from (select * from outbox x
           where core_directory_topic(x.topic) and x.processed_at is null and x.attempts < 5
             and coalesce((x.payload ->> 'from')::date, current_date) <= current_date
           order by x.id limit greatest(1, least(coalesce(p_limit, 200), 1000))) o;
  return jsonb_build_object('ok', true, 'account', me, 'rows', rows,
                            'expires_on', (select expires_on from service_account where name = me),
                            'rotate_secret_by', (select rotate_secret_by from service_account where name = me));
end $$;
comment on function core_directory_due(int) is 'HR-009: the directory messages due today (hire, job change, termination) that the directory-sync job has not delivered, oldest first, with each person''s worker numbers. The job''s login only.';

-- The engine's extract for the SCIM example, word for word between the markers (engine/tests/test_blueprint.py
-- compares them). p_external_ids keeps only those workers; null returns everyone (a full sync).
create function core_directory_extract(p_external_ids text[] default null) returns json language plpgsql volatile security definer as $$
declare me text := core_directory_job(0); entries json;
begin
  if me like 'off:%' then
    return '[]'::json;
  end if;
  entries := (
    -- engine extract begin
    select coalesce(json_agg(row_to_json(r)), '[]'::json)
    from (
      select
        (e.worker_number)::text as "external_id",
        (p.work_email)::text as "user_name",
        (person_given_name(p))::text as "given_name",
        (person_family_name(p))::text as "family_name",
        (p.preferred_name)::text as "display_name",
        (jp.title)::text as "title",
        (p.work_email)::text as "email_work",
        (case when e.status in ('active', 'on_leave') then 'true' else 'false' end)::text as "active",
        (sup.name)::text as "department",
        (mgr.worker_number)::text as "manager_id"
      from (select distinct on (w.person_id) w.* from worker_current w where w.is_primary
        order by w.person_id, (w.status <> 'terminated') desc, w.hire_date desc nulls last, w.worker_number desc) e
      join person p on p.id = e.person_id
      left join job_profile jp on jp.id = e.job_profile_id
      left join org_unit sup on sup.id = e.supervisory_org_id
      left join employment mgr on mgr.id = e.manager_employment_id
      order by e.worker_number) r
    -- engine extract end
  );
  return (select coalesce(json_agg(x), '[]'::json) from json_array_elements(entries) x
           where p_external_ids is null or x ->> 'external_id' = any (p_external_ids));
end $$;
comment on function core_directory_extract(text[]) is 'HR-009: the integration engine''s extract for its SCIM example (one row per worker, keyed by the engine''s report aliases), for the workers named or for everyone. The job''s login only; the fields are those in the example''s disclosure record.';

create function core_directory_result(p_outbox bigint, p_ok boolean, p_result jsonb, p_error text default null)
returns jsonb language plpgsql volatile security definer as $$
declare me text := core_directory_job(1); o outbox; r jsonb := coalesce(p_result, '{}');
begin
  if me like 'off:%' then
    return jsonb_build_object('ok', false, 'code', 'SWITCHED_OFF', 'switch', substr(me, 5));
  end if;
  select * into o from outbox where id = p_outbox for update;
  if not found or not core_directory_topic(o.topic) or o.processed_at is not null then
    raise exception 'directory_sync: outbox row % is not an open directory message', p_outbox using errcode = 'no_data_found';
  end if;
  -- Only what the call did: never a name or an address.
  r := jsonb_strip_nulls(jsonb_build_object('action', r ->> 'action', 'status', r -> 'status', 'directory_id', r ->> 'directory_id',
                                            'tries', r -> 'tries'));
  if p_ok then
    update outbox set processed_at = now(), attempts = attempts + 1, last_error = null, result = r where id = o.id;
    if p_result ->> 'directory_id' is not null and jsonb_typeof(p_result -> 'active') = 'boolean' then
      insert into directory_account (directory_id, external_id, user_name, active, source, seen_at)
      values (p_result ->> 'directory_id', p_result ->> 'external_id',
              case when not core_directory_erased(p_result ->> 'external_id') then p_result ->> 'user_name' end,
              (p_result ->> 'active')::boolean, 'call', now())
      on conflict (directory_id) do update set external_id = excluded.external_id, user_name = excluded.user_name,
        active = excluded.active, source = 'call', seen_at = now();
    end if;
  else
    update outbox set attempts = attempts + 1, last_error = left(coalesce(nullif(btrim(p_error), ''), 'failed'), 300), result = r
     where id = o.id;
  end if;
  return jsonb_build_object('ok', true, 'attempts', o.attempts + 1, 'gave_up', not p_ok and o.attempts + 1 >= 5);
end $$;
comment on function core_directory_result(bigint, boolean, jsonb, text) is 'HR-009: record what the directory answered for one message: done (with the action, status and directory id), or failed (an attempt and the error; tried again next run, five times in all). The job''s login only. Never changes the HR event.';

create function core_directory_listing(p_accounts jsonb) returns jsonb language plpgsql volatile security definer as $$
declare n int := case when jsonb_typeof(p_accounts) = 'array' then jsonb_array_length(p_accounts) end; me text; ev bigint;
        kept int; a_wo int; e_wo int;
begin
  if n is null then
    raise exception 'directory_sync: the listing is a JSON array of accounts' using errcode = 'invalid_parameter_value';
  end if;
  if n > 500000 then
    raise exception 'directory_sync: the listing holds % accounts; 500000 is the most one listing may hold', n
      using errcode = 'invalid_parameter_value';
  end if;
  -- One reconciliation, not n changed rows: the listing replaces the job's own copy of the directory and changes no
  -- HR row, so the account's row ceiling (set for the messages a run delivers) does not refuse a large directory.
  me := core_directory_job(1);
  if me like 'off:%' then
    return jsonb_build_object('ok', false, 'code', 'SWITCHED_OFF', 'switch', substr(me, 5));
  end if;
  delete from directory_account;
  -- An entry with no id cannot be an account (a client that prints a missing id sends 'None' or 'null'): skipped and
  -- counted. An id listed twice is kept once. An erased person's sign-in name is not brought back.
  insert into directory_account (directory_id, external_id, user_name, active, source)
  select distinct on (a ->> 'id') a ->> 'id', nullif(a ->> 'externalId', ''),
         case when not core_directory_erased(a ->> 'externalId') then nullif(a ->> 'userName', '') end,
         case when jsonb_typeof(a -> 'active') = 'boolean' then (a ->> 'active')::boolean else true end, 'listing'
  from jsonb_array_elements(p_accounts) with ordinality as x(a, i)
  where jsonb_typeof(a) = 'object' and jsonb_typeof(a -> 'id') in ('string', 'number')
    and btrim(a ->> 'id') not in ('', 'None', 'null', 'undefined') and length(a ->> 'id') <= 200
  order by a ->> 'id', i;
  get diagnostics kept = row_count;
  select count(*) filter (where c.kind = 'account_without_employment'), count(*) filter (where c.kind = 'employment_without_account')
    into a_wo, e_wo from core_directory_compare() c;
  ev := core_service_append_event('svc.' || me || '.directory_listing', 'directory', null, current_date,
          jsonb_build_object('accounts', kept, 'skipped', n - kept,
                             'account_without_employment', a_wo, 'employment_without_account', e_wo));
  return jsonb_build_object('ok', true, 'accounts', kept, 'skipped', n - kept, 'event_id', ev,
                            'account_without_employment', a_wo, 'employment_without_account', e_wo);
end $$;
comment on function core_directory_listing(jsonb) is 'HR-009: replace directory_account with the directory''s own list of accounts (id, externalId, userName, active) and log the run with the reconciliation counts. Entries with no id are skipped and counted. One reconciliation against the row ceiling, whatever the directory''s size. The job''s login only.';

-- ---------------------------------------------------------------------------------------------------------------
-- The comparison. An account belongs to a person when it carries one of their worker numbers or their work email.
create function core_directory_compare()
returns table (kind text, directory_id text, external_id text, user_name text, person_id uuid, worker_number text, detail text)
language sql stable security definer as $$
  with live as (
    select w.person_id, min(w.worker_number) as worker_number, array_agg(w.worker_number) as numbers, lower(p.work_email) as email
    from worker_current w join person p on p.id = w.person_id
    where w.status in ('active', 'on_leave') group by w.person_id, p.work_email),
  owned as (
    select a.*, (select l.person_id from live l
                  where a.external_id = any (l.numbers) or (a.user_name is not null and lower(a.user_name) = l.email) limit 1) as person_id
    from directory_account a where a.active)
  select 'account_without_employment', o.directory_id, o.external_id, o.user_name, null::uuid, null::text,
         case when exists (select 1 from employment e where e.worker_number = o.external_id)
              then 'the worker with this number is not employed today' else 'no worker has this number or sign-in name' end
  from owned o where o.person_id is null
  union all
  select 'employment_without_account', null, null, null, l.person_id, l.worker_number,
         case when l.email is null then 'no work email, so no account can be made'
              when exists (select 1 from directory_account a where not a.active
                            and (a.external_id = any (l.numbers) or lower(a.user_name) = l.email)) then 'the account is disabled'
              else 'no account' end
  from live l where not exists (select 1 from owned o where o.person_id = l.person_id)
  order by 1, 3, 6
$$;

create function core_directory_reconciliation()
returns table (kind text, directory_id text, external_id text, user_name text, person_id uuid, worker_number text, detail text, listed_at timestamptz)
language plpgsql stable security definer as $$
declare hr boolean := core_writer_kind() in ('owner', 'auditor') or core_directory_hr_reader();
begin
  if not (core_writer_kind() in ('owner', 'auditor') or core_directory_reader()) then
    raise exception 'core_directory_reconciliation: for security admins and HR admins for everyone (scope all)' using errcode = 'insufficient_privilege';
  end if;
  -- Why a worker number has nobody behind it (the worker left) is an employment fact: HR's, not a security admin's.
  return query select c.kind, c.directory_id, c.external_id, c.user_name, c.person_id, c.worker_number,
                      case when c.kind = 'account_without_employment' and not hr then 'no active worker matches this account' else c.detail end,
                      (select max(a.seen_at) from directory_account a where a.source = 'listing')
                 from core_directory_compare() c;
end $$;
comment on function core_directory_reconciliation() is 'HR-009 / SEC-016: active directory accounts with no active employment, and active employments with no active account, from the directory''s last listing (listed_at). For security admins, HR admins for everyone (scope all) and the auditor; only HR and the auditor are told that an orphan account''s worker has left.';

create function core_integration_failures()
returns table (outbox_id bigint, topic text, event_id bigint, subject_id uuid, created_at timestamptz, attempts int,
               last_error text, result jsonb, gave_up boolean)
language plpgsql stable security definer as $$
begin
  if not (core_writer_kind() in ('owner', 'auditor') or core_directory_reader()) then
    raise exception 'core_integration_failures: for security admins and HR admins for everyone (scope all)' using errcode = 'insufficient_privilege';
  end if;
  -- Directory messages only: other handlers' rows (payroll, notifications) are not these readers' to see.
  return query select o.id, o.topic, o.event_id, o.subject_id, o.created_at, o.attempts, o.last_error, o.result, o.attempts >= 5
                 from outbox o
                where core_directory_topic(o.topic) and o.processed_at is null and o.last_error is not null order by o.id;
end $$;
comment on function core_integration_failures() is 'HR-009: every directory message (provision.account, provision.account_update, provision.account_close) whose last attempt failed, with the error, the number of attempts and whether the handler has given up (five attempts). Other handlers'' outbox rows are not listed. For security admins, HR admins for everyone (scope all) and the auditor.';

create function core_integration_retry(p_outbox bigint) returns void language plpgsql volatile security definer as $$
begin
  if core_via_agent() is not null or not core_directory_reader() then
    raise exception 'core_integration_retry: a security admin or HR admin for everyone, signed in as a person, retries a message'
      using errcode = 'insufficient_privilege';
  end if;
  update outbox set attempts = 0 where id = p_outbox and processed_at is null and last_error is not null and core_directory_topic(topic);
  if not found then
    raise exception 'core_integration_retry: no failed directory message %', p_outbox using errcode = 'no_data_found';
  end if;
end $$;
comment on function core_integration_retry(bigint) is 'HR-009: give a failed directory message five more attempts. A security admin or an HR admin for everyone (scope all), in person.';

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['core_directory_queue()', 'core_directory_reader()', 'core_directory_hr_reader()', 'core_directory_erase()',
                           'core_directory_erased(text)', 'core_directory_lock()', 'core_directory_job(int)', 'core_directory_topic(text)', 'core_directory_due(int)',
                           'core_directory_extract(text[])', 'core_directory_result(bigint, boolean, jsonb, text)',
                           'core_directory_listing(jsonb)', 'core_directory_compare()', 'core_directory_reconciliation()',
                           'core_integration_failures()', 'core_integration_retry(bigint)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function core_directory_due(int), core_directory_extract(text[]), core_directory_result(bigint, boolean, jsonb, text),
  core_directory_listing(jsonb), core_directory_lock() to core_service;
grant execute on function core_directory_reconciliation(), core_integration_failures(), core_integration_retry(bigint),
  core_directory_reader() to core_app;
grant execute on function core_directory_reconciliation(), core_integration_failures() to core_auditor;
