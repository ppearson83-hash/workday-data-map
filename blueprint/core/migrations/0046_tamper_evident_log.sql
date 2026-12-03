-- SEC-007: a tamper-evident event log, an auditor role, and the bookkeeping for an export the app cannot reach.
--
-- The chain
-- * Every row of event_log and sod_audit gets one link in audit_chain: seq (1, 2, 3, ... with no gaps), which log
--   and row, the previous link's hash and its own: row_hash = sha256(prev_hash || row text of the row). The
--   first link's prev_hash is 32 zero bytes. Both logs share one chain, so one head hash covers both.
-- * The row text is a fixed list of columns built by core_audit_text_event / core_audit_text_sod (jsonb text,
--   times in UTC, dates as YYYY-MM-DD), so a column added later does not change old hashes. text_version says
--   which list a link used; a later migration that wants a new column in the hash adds version 2 for new rows.
-- * The link is written by a deferred constraint trigger, at commit, under one advisory lock, so links follow
--   commit order and the lock is held only for the moment of commit. A REPEATABLE READ or SERIALIZABLE transaction
--   whose snapshot is older than the chain's head gets 40001 (could not serialize) and retries, like any other
--   serialization failure; the act engine already retries those. The chain can never fork: seq and prev_hash are
--   unique.
-- * History tables (person_history and the other *_history tables) are tied in through event_id: every version
--   names the event that wrote it, and that event is in the chain. Their values are kept by their own append-only
--   rules (0022, 0040, 0043), not by the hash: an event names what changed, never the value.
--
-- Append-only, for every role
-- * event_log and sod_audit already refuse UPDATE, DELETE and TRUNCATE from everyone, the owner included (0005,
--   0021). audit_chain and audit_export_mark do the same here. The owner, or a superuser, can still disable a
--   trigger and rewrite rows and links together: the database cannot stop its own owner. What catches that is the
--   anchor outside it (security/audit/README.md): the head hash published every day by .github/workflows/
--   audit-anchor.yml no longer appears in a rewritten chain, and the verifier says so.
--
-- core_auditor
-- * NOLOGIN. Reads event_log, sod_audit, every *_history table, the chain, the export marks, v_event_audit and the
--   as-of functions (with the tables they read), through `for select to core_auditor using (true)` policies. It has
--   no write grant and no write policy anywhere, and execute on no command. A login is granted it by the owner.
-- * core_audit_export reads what an export carries (the two logs, the chain, the marks) and runs one command,
--   core_audit_export_mark, which records an export. It is what the anchor workflow's AUDIT_DB_URL login holds.
--   core_app and core_service are members of neither.
--
-- v_event_audit: one row per event with who did it (actor_type person, agent, service or system), for whom
-- (on_behalf_of, the signed-in person an agent acted for), the agent, the reason, the agent run and process
-- instance, the before (previous) and after (payload), and the event's link in the chain. Security invoker: the
-- reader's row security applies.

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'core_auditor') then
    create role core_auditor nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'core_audit_export') then
    create role core_audit_export nologin;
  end if;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Row text of a row. Explicit columns, fixed order inside jsonb (jsonb sorts its keys), no session settings.
create function core_audit_text_event(e event_log) returns text language sql stable as $$
  select pg_catalog.jsonb_build_object(
    'log', 'event_log', 'id', e.id, 'event_type', e.event_type, 'subject_type', e.subject_type,
    'subject_id', e.subject_id, 'effective_date', pg_catalog.to_char(e.effective_date, 'YYYY-MM-DD'),
    'recorded_at', pg_catalog.to_char(e.recorded_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
    'payload', e.payload, 'previous', e.previous, 'reason_code', e.reason_code,
    'actor_person_id', e.actor_person_id, 'actor_service', e.actor_service, 'via_agent', e.via_agent,
    'rationale', e.rationale, 'bp_instance_id', e.bp_instance_id, 'parent_event_id', e.parent_event_id,
    'corrects_event_id', e.corrects_event_id, 'rescinds_event_id', e.rescinds_event_id,
    'load_batch_id', e.load_batch_id, 'idempotency_key', e.idempotency_key, 'rule_id', e.rule_id,
    'rule_version', e.rule_version, 'agent_run_id', e.agent_run_id, 'txid', e.txid::text)::text
$$;
comment on function core_audit_text_event(event_log) is
  'SEC-007: the row text of an event_log row that the audit chain hashes (text_version 1). A fixed column list; times in UTC.';

create function core_audit_text_sod(s sod_audit) returns text language sql stable as $$
  select pg_catalog.jsonb_build_object(
    'log', 'sod_audit', 'id', s.id, 'table_name', s.table_name, 'op', s.op, 'old_row', s.old_row,
    'new_row', s.new_row, 'actor_person_id', s.actor_person_id, 'via_agent', s.via_agent, 'db_user', s.db_user,
    'at', pg_catalog.to_char(s.at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'))::text
$$;
comment on function core_audit_text_sod(sod_audit) is
  'SEC-007: the row text of a sod_audit row that the audit chain hashes (text_version 1). A fixed column list; times in UTC.';

-- ---------------------------------------------------------------------------------------------------------------
create table audit_chain (
  seq bigint primary key check (seq > 0),
  log text not null check (log in ('event_log', 'sod_audit')),
  row_id bigint not null,
  text_version smallint not null default 1 check (text_version = 1),
  prev_hash bytea not null unique check (length(prev_hash) = 32),
  row_hash bytea not null unique check (length(row_hash) = 32),
  chained_at timestamptz not null default now(),
  unique (log, row_id)
);
comment on table audit_chain is
  'SEC-007: one link per event_log and sod_audit row, in commit order: row_hash = sha256(prev_hash || row text). Append-only for every role; the published head hash (audit-anchor workflow) catches a rewrite by the owner.';

comment on column audit_chain.seq is 'Position in the chain: 1, 2, 3, ... with no gaps, in commit order.';
comment on column audit_chain.log is 'Which log the linked row is in: event_log or sod_audit.';
comment on column audit_chain.row_id is 'The linked row''s id in that log.';
comment on column audit_chain.text_version is 'Which fixed column list the hash covers (1: core_audit_text_event / core_audit_text_sod).';
comment on column audit_chain.prev_hash is 'The previous link''s row_hash; 32 zero bytes for the first link.';
comment on column audit_chain.row_hash is 'sha256(prev_hash || row text of the row, UTF-8).';
comment on column audit_chain.chained_at is 'When the link was written (the commit of the row''s transaction).';

create table audit_export_mark (
  id bigint generated always as identity primary key,
  through_seq bigint not null references audit_chain (seq),
  head_hash bytea not null check (length(head_hash) = 32),
  rows_exported bigint not null check (rows_exported >= 0),
  manifest_sha256 text not null check (manifest_sha256 ~ '^[0-9a-f]{64}$'),
  exported_at timestamptz not null default now(),
  exported_by text not null default session_user
);
comment on table audit_export_mark is
  'SEC-007: one row per export of the audit chain (security/audit/export_log.py): how far it went, the head hash and the manifest hash. Written only by core_audit_export_mark; append-only.';

comment on column audit_export_mark.id is 'Export number.';
comment on column audit_export_mark.through_seq is 'The last chain seq this export carried; the next export starts after it.';
comment on column audit_export_mark.head_hash is 'The chain''s row_hash at through_seq (checked by core_audit_export_mark).';
comment on column audit_export_mark.rows_exported is 'How many links this export carried.';
comment on column audit_export_mark.manifest_sha256 is 'sha256 of the export''s manifest.json, hex.';
comment on column audit_export_mark.exported_at is 'When the export was recorded.';
comment on column audit_export_mark.exported_by is 'The login that recorded it (session_user).';

create function core_audit_refuse() returns trigger language plpgsql as $$
begin
  raise exception '% is append-only: % is not allowed', tg_table_name, tg_op using errcode = 'insufficient_privilege';
end $$;
-- Per statement, so even an UPDATE or DELETE that matches no row is refused.
create trigger audit_chain_append_only before update or delete or truncate on audit_chain
  for each statement execute function core_audit_refuse();
create trigger audit_export_mark_append_only before update or delete or truncate on audit_export_mark
  for each statement execute function core_audit_refuse();

-- ---------------------------------------------------------------------------------------------------------------
-- One link. Under the lock a READ COMMITTED statement sees every link committed before it; an older snapshot
-- (REPEATABLE READ, SERIALIZABLE) may not, and then the insert collides on seq or prev_hash: that is a
-- serialization failure, raised as 40001 so the caller retries.
create function core_audit_chain_link(p_log text, p_id bigint, p_text text) returns void
language plpgsql volatile security definer as $$
declare head record; prev bytea; s bigint; c text;
begin
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('core_audit_chain', 0));
  select a.seq, a.row_hash into head from audit_chain a order by a.seq desc limit 1;
  prev := coalesce(head.row_hash, pg_catalog.decode(pg_catalog.repeat('00', 32), 'hex'));
  s := coalesce(head.seq, 0) + 1;
  if pg_catalog.current_setting('transaction_isolation') = 'read committed' then
    insert into audit_chain (seq, log, row_id, prev_hash, row_hash)
    values (s, p_log, p_id, prev, pg_catalog.sha256(prev || pg_catalog.convert_to(p_text, 'UTF8')));
    return;
  end if;
  begin
    insert into audit_chain (seq, log, row_id, prev_hash, row_hash)
    values (s, p_log, p_id, prev, pg_catalog.sha256(prev || pg_catalog.convert_to(p_text, 'UTF8')));
  exception when unique_violation then
    get stacked diagnostics c = constraint_name;
    if c in ('audit_chain_pkey', 'audit_chain_prev_hash_key') then
      raise exception 'audit chain: another transaction extended the chain after this one''s snapshot; retry'
        using errcode = 'serialization_failure';
    end if;
    raise;
  end;
end $$;
comment on function core_audit_chain_link(text, bigint, text) is
  'SEC-007: appends one link to audit_chain under the chain lock. Called only by the chain triggers.';

create function core_audit_chain_event() returns trigger language plpgsql volatile security definer as $$
begin
  perform core_audit_chain_link('event_log', new.id, core_audit_text_event(new));
  return null;
end $$;
create function core_audit_chain_sod() returns trigger language plpgsql volatile security definer as $$
begin
  perform core_audit_chain_link('sod_audit', new.id, core_audit_text_sod(new));
  return null;
end $$;
-- At commit: the row is final and the lock is held for the shortest time.
create constraint trigger event_log_zz_chain after insert on event_log deferrable initially deferred
  for each row execute function core_audit_chain_event();
create constraint trigger sod_audit_zz_chain after insert on sod_audit deferrable initially deferred
  for each row execute function core_audit_chain_sod();

-- Every row already there, in id order: event_log first, then sod_audit.
do $$ declare e event_log; s sod_audit; begin
  for e in select * from event_log order by id loop
    perform core_audit_chain_link('event_log', e.id, core_audit_text_event(e));
  end loop;
  for s in select * from sod_audit order by id loop
    perform core_audit_chain_link('sod_audit', s.id, core_audit_text_sod(s));
  end loop;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Recording an export. Only core_audit_export (and the owner) may call it; the head must be the chain's own hash at
-- that seq, and an export never goes backwards.
create function core_audit_export_mark(p_through_seq bigint, p_head_hash text, p_rows bigint, p_manifest_sha256 text)
returns bigint language plpgsql volatile security definer as $$
declare id bigint; h bytea;
begin
  select a.row_hash into h from audit_chain a where a.seq = p_through_seq;
  if h is null or pg_catalog.encode(h, 'hex') <> pg_catalog.lower(p_head_hash) then
    raise exception 'core_audit_export_mark: % is not the chain''s hash at seq %', p_head_hash, p_through_seq
      using errcode = 'invalid_parameter_value';
  end if;
  if exists (select 1 from audit_export_mark m where m.through_seq > p_through_seq) then
    raise exception 'core_audit_export_mark: an export already went past seq %', p_through_seq
      using errcode = 'invalid_parameter_value';
  end if;
  insert into audit_export_mark (through_seq, head_hash, rows_exported, manifest_sha256)
  values (p_through_seq, h, p_rows, pg_catalog.lower(p_manifest_sha256)) returning audit_export_mark.id into id;
  return id;
end $$;
comment on function core_audit_export_mark(bigint, text, bigint, text) is
  'SEC-007: records one export of the audit chain (security/audit/export_log.py). Execute: core_audit_export only.';

-- ---------------------------------------------------------------------------------------------------------------
create view v_event_audit with (security_invoker = true) as
select e.id as event_id, e.event_type, e.subject_type, e.subject_id, e.effective_date, e.recorded_at,
       case when e.via_agent is not null then 'agent'
            when e.actor_person_id is not null then 'person'
            when e.actor_service is not null then 'service'
            else 'system' end as actor_type,
       case when e.via_agent is not null then e.actor_person_id end as on_behalf_of,
       e.actor_person_id, e.via_agent, e.actor_service,
       e.reason_code, e.rationale as reason,
       e.agent_run_id, e.bp_instance_id, e.idempotency_key,
       e.previous as before, e.payload as after,
       e.parent_event_id, e.corrects_event_id, e.rescinds_event_id,
       c.seq as chain_seq, pg_catalog.encode(c.row_hash, 'hex') as chain_hash
from event_log e
left join audit_chain c on c.log = 'event_log' and c.row_id = e.id;
comment on view v_event_audit is
  'SEC-007: who did each event (actor_type person, agent, service or system), for whom (on_behalf_of: the person an agent acted for), the agent, reason, agent run (agent_run_id) and process instance (bp_instance_id), before (previous) and after (payload), and its link in the audit chain. Security invoker.';

-- ---------------------------------------------------------------------------------------------------------------
-- Grants. Nobody but the owner writes the chain or the marks; the auditor reads.
revoke all on audit_chain, audit_export_mark, v_event_audit from public;
alter table audit_chain enable row level security;
alter table audit_chain force row level security;
alter table audit_export_mark enable row level security;
alter table audit_export_mark force row level security;

do $$ declare t text; who text; begin
  for t in
    select c.relname from pg_class c
     where c.relnamespace = current_schema()::regnamespace and c.relkind in ('r', 'p')
       and (c.relname in ('event_log', 'sod_audit', 'audit_chain', 'audit_export_mark',
                          -- what the as-of functions read
                          'employment', 'employment_status', 'assignment', 'job_profile', 'job_profile_category',
                          'worker_category')
            or c.relname like '%\_history')
     order by 1 loop
    -- The export login reads only what it exports: the two logs, the chain and the marks. It is given these
    -- directly, not as a member of core_auditor, so a non-superuser owner never needs admin on an existing role.
    who := case when t in ('event_log', 'sod_audit', 'audit_chain', 'audit_export_mark')
                then 'core_auditor, core_audit_export' else 'core_auditor' end;
    execute format('grant select on %I to %s', t, who);
    if (select relrowsecurity from pg_class where oid = format('%I', t)::regclass) then
      execute format('create policy %I on %I for select to %s using (true)', t || '_auditor_read', t, who);
    end if;
  end loop;
end $$;
grant select on v_event_audit to core_auditor;
grant execute on function assignment_as_of(uuid, date, timestamptz), worker_as_of(date, timestamptz),
  employment_status_as_of(uuid, date, timestamptz), employment_category_as_of(date) to core_auditor;

do $$ declare f text; begin
  foreach f in array array['core_audit_text_event(event_log)', 'core_audit_text_sod(sod_audit)', 'core_audit_refuse()',
                           'core_audit_chain_link(text, bigint, text)', 'core_audit_chain_event()', 'core_audit_chain_sod()',
                           'core_audit_export_mark(bigint, text, bigint, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
revoke execute on function core_audit_chain_link(text, bigint, text), core_audit_chain_event(), core_audit_chain_sod(),
  core_audit_export_mark(bigint, text, bigint, text) from core_app, core_service, core_auditor;
grant execute on function core_audit_text_event(event_log), core_audit_text_sod(sod_audit) to core_auditor, core_audit_export;
grant execute on function core_audit_export_mark(bigint, text, bigint, text) to core_audit_export;
