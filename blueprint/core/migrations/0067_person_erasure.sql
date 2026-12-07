-- SEC-011 slice 2: erasure on the append-only, hash-chained log (docs/decisions/SEC-011-erasure-and-retention.md).
--
-- Chain text version 2
-- * From this migration on, every new event_log and sod_audit row is linked with text_version 2. Its row text is the
--   version 1 text with the personal columns (event_log: payload, previous, rationale; sod_audit: old_row, new_row)
--   replaced by personal_digest = sha256(salt || personal text), where the personal text is
--   jsonb_build_object of those columns, as text. The text also carries 'text_version': 2, so a link relabelled from
--   one version to the other rebuilds a different text and fails.
-- * The salt is 32 bytes from two gen_random_uuid() values (244 random bits; a built-in, no extension), one row per
--   linked row in audit_salt. It is never rotated: a salt is lost only by erasure, and a lost salt is the erasure
--   guarantee itself, since the digest can then never be checked against a guess. A salt missing without a tombstone
--   is a broken chain (the verifier says so).
-- * The digest is kept on the link (audit_chain.personal_digest), so after erasure the chain still verifies in full:
--   who, what type, which subject, when, the process and the causal links are all still proven; only the values
--   are gone. Version 1 links (rows written before this migration) stay version 1. Once a version 2 link exists,
--   every later link is version 2 (a check here and in the verifier), so the boundary cannot be reset.
-- * Readers: audit_salt is readable only by core_audit_verifier, a NOLOGIN role the verifier's login holds next to
--   core_auditor, and by the owner (the chain trigger and the erasure). No app, agent, service, loader, auditor or
--   export role reads it; no salt goes into an event, a log line or an export. An export of a version 2 link carries
--   its text, which has the digest and none of the values, so the export store holds no personal values.
--
-- Erasure
-- * core_erase_plan(kind, id) is the dry run: what would be erased, store by store, the holds that refuse it, and a
--   token. core_erase(kind, id, reason, token) runs it only with that token, so what runs is what was seen.
--   kind 'person' erases a person; kind 'candidate' erases a hire process that was denied or cancelled (a rejected
--   candidate, who never became a person row).
-- * Only a privacy_officer, as a person, never an agent, never on their own record, a hire they started, decided or
--   were asked to decide, or records they acted in, with a reason of 10 to 500 characters that does not name the
--   person (it is kept). The token is bound to the officer and the day.
-- * Holds win over erasure: a live or pre-hire employment, an open process about the person, a one-time payment
--   not yet paid, version 1 history, and retention: employment and pay records are kept 6 years after the employment
--   ends, a rejected candidate 6 months after the rejection (security/privacy/retention.csv). A hire that names an
--   existing person is not a candidate: it is erased with that person, under their holds. A partial, class-by-class
--   erasure inside the retention period is a later slice.
-- * What goes. The person row stays as a stub so every id that points at it (other people's events, approvals,
--   assignments) still resolves: names become 'Erased person', the legal name {}, work email and sign-in link null.
--   Their contact, identity, pronouns, relationships, special-category, statutory and bank rows go, with every
--   history version of them and of the person row, and their bank change requests. Pay rows (compensation,
--   one_time_payment, merit_line) and event_detail rows of their employments go. Employment, assignment, status and
--   org rows stay (job facts under an id that now names nobody) without the business title. Their leave idempotency
--   rows go; their manager-source exception reasons, their questions about reads of their data (read_query.note), a
--   party record that is them (name and tax id) and their agent runs' case references are blanked. Other people's
--   tasks that name them (a merit cycle's checks) keep the task with the name replaced.
-- * Which log rows. Events are about the person when their subject is the person, an employment, a process about
--   them, or any row of their own stores, found from the schema (every table with a person_id or employment_id
--   foreign key to person or employment: leave requests, bank change requests, agent runs and later tables), or when
--   they belong to such a process. The personal columns of those events, and of sod_audit rows on their records, are
--   erased and their salts deleted; outbox rows about them lose their payload; processes about them lose their input,
--   their tasks the summary, diff, context, comment and recommendation, and their idempotency rows the input hash.
--   Leave requests lose the reason and ledger lines the note.
-- * Kept on purpose: control records (sod_override, role_assignment) with their sod_audit rows, as evidence of a
--   control exception; read_log rows whole, since who read the person's data, why and when is the readers'
--   accountability; erasure events themselves, whose payload is counts and row ids only. Rows linked before this
--   migration (chain text version 1) hash their values in clear, so a person with any in scope is held (v1_history);
--   SEC-014 starts production empty, so only demo and test data has them.
-- * reason_code is hashed in clear and never erased, so it must be a code: free text a command passes there is moved
--   to rationale (a personal column) on insert, and a check holds new rows to it.
-- * Each erased log row gets a tombstone in audit_erasure; erasure_register keeps the person or process id, the
--   date and the counts, never a name, and is what a restore re-applies (docs/PRODUCTION_GATE.md, SEC-014).
-- * The append-only guards of the tables erasure touches allow an UPDATE of exactly the erasable columns (or a
--   DELETE where the store is deleted) only to the table's owner inside an erasure transaction, marked by a row in
--   erasure_marker that only core_erase (running as the owner) writes and removes; no session setting can open it.
--   Every other UPDATE, DELETE or TRUNCATE is refused as before.

-- ---------------------------------------------------------------------------------------------------------------
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'core_audit_verifier') then
    create role core_audit_verifier nologin;
  end if;
end $$;

alter table audit_chain drop constraint audit_chain_text_version_check;
alter table audit_chain add constraint audit_chain_text_version_check check (text_version in (1, 2));
alter table audit_chain add column personal_digest bytea;
alter table audit_chain add constraint audit_chain_personal_digest_check
  check ((text_version = 2) = (personal_digest is not null) and (personal_digest is null or length(personal_digest) = 32));
comment on column audit_chain.text_version is
  'Which fixed column list the hash covers (1: core_audit_text_event / core_audit_text_sod, values included; 2: the same with the personal columns replaced by personal_digest, SEC-011).';
comment on column audit_chain.personal_digest is
  'Version 2 only: sha256(salt || personal text) of the linked row (event_log payload, previous, rationale; sod_audit old_row, new_row). Hashed into row_hash; survives erasure.';

create table audit_salt (
  log text not null check (log in ('event_log', 'sod_audit')),
  row_id bigint not null,
  salt bytea not null check (length(salt) = 32),
  primary key (log, row_id)
);
comment on table audit_salt is
  'SEC-011: the random salt of each version 2 link''s personal digest. Read only by core_audit_verifier and the owner; a row is deleted only by erasure, which makes the digest uncheckable against a guess.';
comment on column audit_salt.log is 'Which log the row is in: event_log or sod_audit.';
comment on column audit_salt.row_id is 'The row''s id in that log.';
comment on column audit_salt.salt is '32 random bytes.';

create table erasure_register (
  id bigint generated always as identity primary key,
  kind text not null check (kind in ('person', 'candidate')),
  subject_id uuid not null,
  erased_at timestamptz not null default now(),
  erased_by uuid not null references person (id),
  event_id bigint not null references event_log (id),
  counts jsonb not null check (jsonb_typeof(counts) = 'object'),
  unique (kind, subject_id)
);
comment on table erasure_register is
  'SEC-011: one row per erasure: the person or hire process id, when, by whom and the counts per store, never a name. Re-applied after any restore before the database takes traffic. Append-only.';
comment on column erasure_register.id is 'Erasure number.';
comment on column erasure_register.kind is 'person (a person and everything about them) or candidate (a denied or cancelled hire process).';
comment on column erasure_register.subject_id is 'The person id or the hire process id.';
comment on column erasure_register.erased_at is 'When.';
comment on column erasure_register.erased_by is 'The privacy officer.';
comment on column erasure_register.event_id is 'The erasure''s own event (person.erased or candidate.erased).';
comment on column erasure_register.counts is 'Rows touched per store.';

create table audit_erasure (
  log text not null check (log in ('event_log', 'sod_audit')),
  row_id bigint not null,
  erasure_id bigint not null references erasure_register (id),
  primary key (log, row_id)
);
comment on table audit_erasure is
  'SEC-011: a tombstone per erased event_log or sod_audit row, naming the erasure. The verifier accepts a row without values and salt only with one. Append-only.';
comment on column audit_erasure.log is 'Which log the erased row is in.';
comment on column audit_erasure.row_id is 'The erased row''s id.';
comment on column audit_erasure.erasure_id is 'The erasure that erased it.';

create trigger audit_salt_no_change before update or truncate on audit_salt
  for each statement execute function core_audit_refuse();
create trigger erasure_register_append_only before update or delete or truncate on erasure_register
  for each statement execute function core_audit_refuse();
create trigger audit_erasure_append_only before update or delete or truncate on audit_erasure
  for each statement execute function core_audit_refuse();

-- ---------------------------------------------------------------------------------------------------------------
-- An erasure is marked by a row only the owner can write (core_erase inserts its transaction id and deletes it at the
-- end), never by a setting a session could set itself. No role but the owner has any right on it.
create table erasure_marker (xact xid8 primary key);
comment on table erasure_marker is
  'SEC-011: the transaction id of an erasure in progress, written and removed by core_erase. Owner only; no grants.';
comment on column erasure_marker.xact is 'The erasure''s transaction id.';
revoke all on erasure_marker from public;
create function core_erasure_marked() returns boolean language sql stable security definer as $$
  select exists (select 1 from erasure_marker m where m.xact = pg_catalog.pg_current_xact_id())
$$;
comment on function core_erasure_marked() is
  'SEC-011: true inside the transaction of a running core_erase (its marker row exists). Owner''s rights, so any guard can ask.';

-- Is this the table owner, inside an erasure transaction? Security invoker, so the owner check is the caller's: a
-- core_app session is never the owner. In a SECURITY DEFINER guard the owner check always holds, so the marker,
-- which only core_erase can write, is what decides.
create function core_erasing(p_rel oid) returns boolean language sql stable as $$
  select pg_catalog.pg_has_role(current_user, (select c.relowner from pg_catalog.pg_class c where c.oid = p_rel), 'usage')
     and core_erasure_marked()
$$;
comment on function core_erasing(oid) is
  'SEC-011: true only for the table''s owner inside an erasure transaction (marked in erasure_marker by core_erase).';

-- The salt delete: only inside an erasure.
create function core_audit_salt_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'DELETE' and core_erasing(tg_relid) then
    return old;
  end if;
  raise exception 'audit_salt: a salt is deleted only by erasure' using errcode = 'insufficient_privilege';
end $$;
create trigger audit_salt_delete_only_erasing before delete on audit_salt
  for each row execute function core_audit_salt_guard();

-- ---------------------------------------------------------------------------------------------------------------
-- Version 2 row text. Built-ins only, like version 1, so the verifier can build the same text from raw columns.
-- An erasure's own event (person.erased, candidate.erased) has no personal payload: counts and the ids of the rows it
-- erased. Its payload is hashed in clear (the 'erasure' key of the row text), so the verifier, live or from an export,
-- can check every tombstone against it.
create function core_audit_personal_event(e event_log) returns text language sql stable as $$
  select pg_catalog.jsonb_build_object(
    'payload', case when e.event_type in ('person.erased', 'candidate.erased') then null else e.payload end,
    'previous', e.previous, 'rationale', e.rationale)::text
$$;
create function core_audit_personal_sod(s sod_audit) returns text language sql stable as $$
  select pg_catalog.jsonb_build_object('old_row', s.old_row, 'new_row', s.new_row)::text
$$;
create function core_audit_text_event_v2(e event_log, d bytea) returns text language sql stable as $$
  select (pg_catalog.jsonb_build_object(
    'log', 'event_log', 'text_version', 2, 'id', e.id, 'event_type', e.event_type, 'subject_type', e.subject_type,
    'subject_id', e.subject_id,
    'effective_date', case when pg_catalog.isfinite(e.effective_date) then pg_catalog.to_char(e.effective_date, 'YYYY-MM-DD BC')
                           else e.effective_date::text end,
    'recorded_at', case when pg_catalog.isfinite(e.recorded_at)
                        then pg_catalog.to_char(e.recorded_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z" BC')
                        else e.recorded_at::text end,
    'personal', pg_catalog.encode(d, 'hex'), 'reason_code', e.reason_code,
    'actor_person_id', e.actor_person_id, 'actor_service', e.actor_service, 'via_agent', e.via_agent,
    'bp_instance_id', e.bp_instance_id, 'parent_event_id', e.parent_event_id,
    'corrects_event_id', e.corrects_event_id, 'rescinds_event_id', e.rescinds_event_id)
    || pg_catalog.jsonb_build_object(
    'load_batch_id', e.load_batch_id, 'idempotency_key', e.idempotency_key, 'rule_id', e.rule_id,
    'rule_version', e.rule_version, 'agent_run_id', e.agent_run_id, 'txid', e.txid::text,
    'erasure', case when e.event_type in ('person.erased', 'candidate.erased') then e.payload end))::text
$$;
create function core_audit_text_sod_v2(s sod_audit, d bytea) returns text language sql stable as $$
  select pg_catalog.jsonb_build_object(
    'log', 'sod_audit', 'text_version', 2, 'id', s.id, 'table_name', s.table_name, 'op', s.op,
    'personal', pg_catalog.encode(d, 'hex'), 'actor_person_id', s.actor_person_id, 'via_agent', s.via_agent,
    'db_user', s.db_user,
    'at', case when pg_catalog.isfinite(s.at) then pg_catalog.to_char(s.at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z" BC')
               else s.at::text end)::text
$$;
comment on function core_audit_personal_event(event_log) is 'SEC-011: the personal text of an event_log row (payload, previous, rationale; an erasure event''s payload is hashed in clear instead) that its salted digest covers.';
comment on function core_audit_personal_sod(sod_audit) is 'SEC-011: the personal text of a sod_audit row (old_row, new_row) that its salted digest covers.';
comment on function core_audit_text_event_v2(event_log, bytea) is 'SEC-011: the row text of an event_log row for chain text version 2: version 1 without the personal columns, with the personal digest.';
comment on function core_audit_text_sod_v2(sod_audit, bytea) is 'SEC-011: the row text of a sod_audit row for chain text version 2.';

create function core_audit_salt() returns bytea language sql volatile as $$
  select pg_catalog.decode(pg_catalog.replace(pg_catalog.gen_random_uuid()::text || pg_catalog.gen_random_uuid()::text, '-', ''), 'hex')
$$;
comment on function core_audit_salt() is 'SEC-011: 32 bytes from two random uuids (244 random bits).';

-- One version 2 link, under the chain lock. The 0046 link function is replaced: every new link is version 2.
create function core_audit_chain_link_v2(p_log text, p_id bigint, p_personal text) returns void
language plpgsql volatile security definer as $$
declare head record; prev bytea; s bigint; c text; salt bytea := core_audit_salt(); d bytea; t text;
begin
  d := pg_catalog.sha256(salt || pg_catalog.convert_to(p_personal, 'UTF8'));
  if p_log = 'event_log' then
    t := core_audit_text_event_v2((select e from event_log e where e.id = p_id), d);
  else
    t := core_audit_text_sod_v2((select x from sod_audit x where x.id = p_id), d);
  end if;
  insert into audit_salt (log, row_id, salt) values (p_log, p_id, salt);
  perform 1 from audit_chain_lock l where l.id = 1 for update;
  select a.seq, a.row_hash into head from audit_chain a order by a.seq desc limit 1;
  prev := coalesce(head.row_hash, pg_catalog.decode(pg_catalog.repeat('00', 32), 'hex'));
  s := coalesce(head.seq, 0) + 1;
  begin
    insert into audit_chain (seq, log, row_id, text_version, prev_hash, row_hash, personal_digest)
    values (s, p_log, p_id, 2, prev, pg_catalog.sha256(prev || pg_catalog.convert_to(t, 'UTF8')), d);
  exception when unique_violation then
    get stacked diagnostics c = constraint_name;
    if c in ('audit_chain_pkey', 'audit_chain_prev_hash_key') then
      raise exception 'audit chain: another transaction extended the chain after this one''s snapshot; retry'
        using errcode = 'serialization_failure';
    end if;
    raise;
  end;
end $$;
comment on function core_audit_chain_link_v2(text, bigint, text) is
  'SEC-011: appends one version 2 link (salted personal digest) to audit_chain under the chain lock. Called only by the chain triggers.';

create or replace function core_audit_chain_event() returns trigger language plpgsql volatile security definer as $$
begin
  perform core_audit_chain_link_v2('event_log', new.id, core_audit_personal_event(new));
  return null;
end $$;
create or replace function core_audit_chain_sod() returns trigger language plpgsql volatile security definer as $$
begin
  perform core_audit_chain_link_v2('sod_audit', new.id, core_audit_personal_sod(new));
  return null;
end $$;
drop function core_audit_chain_link(text, bigint, text);

-- No version 1 link after a version 2 one.
create function core_audit_chain_version_order() returns trigger language plpgsql as $$
begin
  if new.text_version = 1 and exists (select 1 from audit_chain a where a.text_version = 2 and a.seq < new.seq) then
    raise exception 'audit chain: a version 1 link cannot follow a version 2 link' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger audit_chain_version_order before insert on audit_chain
  for each row execute function core_audit_chain_version_order();

-- ---------------------------------------------------------------------------------------------------------------
-- The append-only guards, each with exactly one erasure path.
create or replace function event_log_append_only() returns trigger language plpgsql as $$
begin
  if tg_level = 'ROW' and tg_op = 'UPDATE' and core_erasing(tg_relid)
     and old.event_type not in ('person.erased', 'candidate.erased')
     and new.payload = '{"erased": true}'::jsonb and new.previous is null and new.rationale is null
     and (to_jsonb(new) - array['payload', 'previous', 'rationale']) = (to_jsonb(old) - array['payload', 'previous', 'rationale']) then
    return new;
  end if;
  raise exception 'event_log is append-only: % is not allowed; write a correcting or rescinding event instead', tg_op
    using errcode = 'insufficient_privilege';
end $$;

create or replace function sod_audit_refuse() returns trigger language plpgsql as $$
begin
  if tg_level = 'ROW' and tg_op = 'UPDATE' and core_erasing(tg_relid)
     and new.old_row is null and new.new_row is null
     and (to_jsonb(new) - array['old_row', 'new_row']) = (to_jsonb(old) - array['old_row', 'new_row']) then
    return new;
  end if;
  raise exception 'sod_audit is append-only' using errcode = 'insufficient_privilege';
end $$;

create or replace function core_detail_history_guard() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if tg_op = 'INSERT' then
    new.recorded_during := tstzrange(now(), null);  -- transaction time is the server's, whatever the writer sent
    return new;
  end if;
  -- (A version opened and closed in the same transaction closes to an empty range.)
  if tg_op = 'UPDATE' and upper_inf(old.recorded_during)
     and ((upper(new.recorded_during) = now() and lower(new.recorded_during) = lower(old.recorded_during))
          or (isempty(new.recorded_during) and lower(old.recorded_during) = now()))
     and (to_jsonb(new) - 'recorded_during') = (to_jsonb(old) - 'recorded_during') then
    return new;
  end if;
  if tg_op = 'DELETE' and core_erasing(tg_relid) then
    return old;
  end if;
  raise exception '% is append-only: % is not allowed', tg_table_name, tg_op using errcode = 'insufficient_privilege';
end $$;

create or replace function core_history_append_only() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if tg_level = 'ROW' and tg_op = 'DELETE' and core_erasing(tg_relid) then
    return old;
  end if;
  raise exception '% is append-only: % is not allowed', tg_table_name, tg_op using errcode = 'insufficient_privilege';
end $$;

create or replace function core_bank_history_guard() returns trigger language plpgsql as $$
begin
  if tg_op = 'UPDATE'
     and pg_catalog.pg_has_role(current_user, (select c.relowner from pg_catalog.pg_class c where c.oid = tg_relid), 'usage')
     and pg_catalog.current_setting('core.bank_erasing', true) = pg_catalog.txid_current()::text
     and new.iban is null and new.sort_code is null and new.account_no is null
     and (pg_catalog.to_jsonb(new) - array['iban', 'sort_code', 'account_no']) = (pg_catalog.to_jsonb(old) - array['iban', 'sort_code', 'account_no']) then
    return new;
  end if;
  if tg_op = 'DELETE' and core_erasing(tg_relid) then
    return old;
  end if;
  raise exception '% is append-only: % is not allowed', tg_table_name, tg_op using errcode = 'insufficient_privilege';
end $$;

create or replace function core_read_log_append_only() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if tg_op = 'DELETE' and tg_table_name = 'read_log' and current_setting('core.read_log_purge', true) = 'on'
     and old.at < now() - interval '2 years' then
    return old;
  end if;
  -- read_log rows are kept whole (who read the person's data, why and when: the readers' accountability outlives the
  -- erasure). The person's own questions about those reads (read_query.note) are theirs and are erased.
  if tg_level = 'ROW' and tg_op = 'UPDATE' and tg_table_name = 'read_query' and core_erasing(tg_relid)
     and new.note = 'erased' and (to_jsonb(new) - 'note') = (to_jsonb(old) - 'note') then
    return new;
  end if;
  raise exception '%: append-only (SEC-008)', tg_table_name using errcode = 'insufficient_privilege';
end $$;

create or replace function core_self_described_guard() returns trigger language plpgsql security definer
set search_path = public, pg_temp as $$
declare
  r jsonb := to_jsonb(case when tg_op = 'DELETE' then old else new end);
begin
  if tg_op = 'DELETE' and core_erasing(tg_relid) then
    return old;
  end if;
  if tg_table_name = 'person_special_category' and r ->> 'category' is distinct from 'gender_identity'
     and (tg_op <> 'UPDATE' or to_jsonb(old) ->> 'category' is distinct from 'gender_identity') then
    return case when tg_op = 'DELETE' then old else new end;
  end if;
  if core_auth_uid() is not null and (core_person_id() is null or (r ->> 'person_id')::uuid is distinct from core_person_id()) then
    raise exception '%: only the person can set their own self-described gender or pronouns', tg_table_name
      using errcode = 'insufficient_privilege';
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- reason_code is a code, hashed in clear in the chain text and never erased, so only a known code may stay there: a
-- row of event_reason_code (core and module codes), a pay change reason (0058) or a termination reason (0064, when
-- present). Anything else a command passed there (leave_cancel's reason, a hire's or job change's reason, a session's
-- note reason, an HR-019 override reason) is moved to rationale, which is personal and erasable, and reason_code
-- becomes 'free_text'. A one-word reason such as a diagnosis is free text too: the shape of a code is not enough.
create table event_reason_code (
  code text primary key check (code ~ '^[a-z][a-z0-9_]{1,40}$'),
  source text not null check (btrim(source) <> ''),
  label text not null check (btrim(label) <> '')
);
comment on table event_reason_code is
  'SEC-011: the reason codes an event may carry in reason_code, besides pay change and termination reasons. Any other value is free text and is moved to rationale. Owner (migrations) adds rows; never a person''s words.';
comment on column event_reason_code.code is 'The code, lower case with underscores.';
comment on column event_reason_code.source is 'Which part of the system writes it.';
comment on column event_reason_code.label is 'The code in words.';
insert into event_reason_code (code, source, label) values
  ('free_text', 'core 0067', 'The reason was free text; it is in rationale'),
  ('erasure', 'core 0067', 'Erasure by a privacy officer'),
  ('urgent', 'core 0043', 'Urgent bank change past the hold'),
  ('cancelled', 'core 0030', 'Leave cancelled'),
  ('correction', 'core 0027', 'Correction'),
  ('rescind', 'core 0027', 'Rescinded'),
  ('merit', 'core 0063', 'Merit cycle'),
  ('override', 'core 0067', 'Submitted past a people-rule warning'),
  ('note', 'core 0043', 'A note (its words are in rationale)'),
  ('demo_load', 'demo seed', 'Demo data load'),
  ('new_hire', 'core 0026', 'New hire'),
  ('rehire', 'core 0026', 'Rehire'),
  ('promotion', 'core 0026', 'Promotion'),
  ('demotion', 'core 0026', 'Demotion'),
  ('transfer', 'core 0026', 'Transfer'),
  ('lateral_move', 'core 0026', 'Lateral move'),
  ('reorganisation', 'core 0049', 'Reorganisation'),
  ('data_change', 'core 0026', 'Data change'),
  ('conversion', 'core 0026', 'Contingent to employee conversion'),
  ('ok', 'mcp/ledger.js', 'Tenant write succeeded'),
  ('failed', 'mcp/ledger.js', 'Tenant write failed'),
  ('refused', 'mcp/ledger.js', 'Tenant write refused'),
  ('previewed', 'mcp/ledger.js', 'Tenant write previewed'),
  ('sending', 'mcp/ledger.js', 'Tenant write sending'),
  ('create', 'mcp/ledger.js', 'Tenant build create'),
  ('update', 'mcp/ledger.js', 'Tenant build update'),
  ('mismatched', 'mcp/ledger.js', 'Tenant build read-back mismatch'),
  ('awaiting_process', 'mcp/ledger.js', 'Tenant build awaiting a process'),
  ('unrecognised', 'mcp/ledger.js', 'Tenant write outcome not recognised');
alter table event_reason_code enable row level security;
alter table event_reason_code force row level security;
revoke all on event_reason_code from public;
grant select on event_reason_code to core_app;
create policy event_reason_code_read on event_reason_code for select to core_app using (core_person_id() is not null);

create function core_reason_code_known(p_code text) returns boolean language plpgsql stable security definer as $$
declare ok boolean;
begin
  if p_code is null then
    return true;
  end if;
  if exists (select 1 from event_reason_code where code = p_code) or exists (select 1 from pay_change_reason where code = p_code) then
    return true;
  end if;
  if to_regclass(format('%I.termination_reason', current_schema())) is not null then
    execute format('select exists (select 1 from %I.termination_reason where code = $1)', current_schema()) into ok using p_code;
    return ok;
  end if;
  return false;
end $$;
comment on function core_reason_code_known(text) is
  'SEC-011: true for a known reason code (event_reason_code, pay_change_reason, termination_reason). Anything else in an event''s reason_code is free text.';

create function event_log_reason_is_code() returns trigger language plpgsql security definer as $$
begin
  if not core_reason_code_known(new.reason_code) then
    new.rationale := case when new.rationale is null then new.reason_code
                          else new.rationale || E'\n' || new.reason_code end;
    new.reason_code := 'free_text';
  end if;
  return new;
end $$;
create trigger event_log_reason_is_code before insert on event_log
  for each row execute function event_log_reason_is_code();
alter table event_log add constraint event_log_reason_code_is_code
  check (reason_code is null or reason_code ~ '^[A-Za-z0-9_.:-]{1,64}$') not valid;

-- ---------------------------------------------------------------------------------------------------------------
-- 0064's checklist guard, with one addition: an erasure may empty a checklist item's note (the rest as in 0064).
create or replace function checklist_guard() returns trigger language plpgsql security definer as $$
begin
  -- SEC-011 (0067): inside an erasure, the owner may empty a checklist item's note, which is the confirmer's free
  -- text about the person, and change nothing else.
  if tg_op = 'UPDATE' and tg_table_name = 'checklist_item' and core_erasing(tg_relid) then
    if to_jsonb(new) ->> 'note' is null and (to_jsonb(new) - 'note') = (to_jsonb(old) - 'note') then
      return new;
    end if;
  end if;
  if pg_has_role(session_user, 'core_loader', 'member') or pg_has_role(session_user, 'core_hr_loader', 'member') then
    if not coalesce((select r.rolsuper from pg_roles r where r.rolname = session_user), false) then
      raise exception '%: a load cannot create or confirm checklist items', tg_table_name using errcode = 'insufficient_privilege';
    end if;
  end if;
  if core_in_session() and not exists (select 1 from checklist_writing where xact = txid_current()) then
    raise exception '%: changed only by the checklist functions (checklist_item_confirm)', tg_table_name
      using errcode = 'insufficient_privilege';
  end if;
  if tg_op = 'DELETE' then
    raise exception '%: rows are never deleted', tg_table_name using errcode = 'insufficient_privilege';
  end if;
  if tg_op = 'UPDATE' and tg_table_name = 'checklist_item' then
    if old.status = 'done' then
      raise exception 'checklist_item: a confirmed item stays confirmed' using errcode = 'insufficient_privilege';
    end if;
    if (new.checklist_id, new.item_key, new.label, new.owner_role, new.owner_person_id, new.due_date, new.is_account)
       is distinct from (old.checklist_id, old.item_key, old.label, old.owner_role, old.owner_person_id, old.due_date, old.is_account) then
      raise exception 'checklist_item: only the confirmation changes' using errcode = 'insufficient_privilege';
    end if;
  end if;
  if tg_op = 'UPDATE' and tg_table_name = 'checklist' then
    if old.status = 'complete' or (new.employment_id, new.kind, new.anchor_date, new.event_id)
                                   is distinct from (old.employment_id, old.kind, old.anchor_date, old.event_id) then
      raise exception 'checklist: only an open checklist becomes complete' using errcode = 'insufficient_privilege';
    end if;
    if new.status = 'complete' and exists (select 1 from checklist_item i where i.checklist_id = new.id and i.status <> 'done') then
      raise exception 'checklist: % item(s) are still open, so it is not complete%',
        (select count(*) from checklist_item i where i.checklist_id = new.id and i.status <> 'done'),
        case when exists (select 1 from checklist_item i where i.checklist_id = new.id and i.is_account and i.status <> 'done')
             then ' (the work account is not confirmed)' else '' end
        using errcode = 'check_violation';
    end if;
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Retention: employment and pay records are kept 6 years after the employment ends (security/privacy/retention.csv,
-- employee employment and compensation rows). Changing the period here needs the CSV changed with it
-- (security/tests/test_retention.py checks both).
create function core_retention_employment_years() returns int language sql immutable as $$ select 6 $$;
comment on function core_retention_employment_years() is
  'SEC-011: years employment and pay records are kept after an employment ends (security/privacy/retention.csv).';

-- Candidates: kept 6 months after the rejection (security/privacy/retention.csv, candidate row), to answer a claim.
create function core_retention_candidate_months() returns int language sql immutable as $$ select 6 $$;
comment on function core_retention_candidate_months() is
  'SEC-011: months a rejected candidate''s hire process is kept after the rejection (security/privacy/retention.csv).';

-- The person's own stores, found from the schema: the id of every row, in any schema, whose person_id or
-- employment_id column is a foreign key to this schema's person or employment (leave requests, bank change requests,
-- agent runs and the like, and any table a later migration adds). Events and processes about those rows are about the
-- person. The control record sod_override is left out: it is kept (see core_erase_scope).
create function core_erase_owned_ids(p_people uuid[], p_employments uuid[]) returns uuid[]
language plpgsql stable security definer as $$
declare r record; ids uuid[] := '{}'; got uuid[];
begin
  for r in
    select n.nspname as sch, c.relname as tbl, a.attname as col, ref.relname as target
      from pg_constraint k
      join pg_class c on c.oid = k.conrelid
      join pg_namespace n on n.oid = c.relnamespace
      join pg_class ref on ref.oid = k.confrelid
      join pg_attribute a on a.attrelid = k.conrelid and a.attnum = k.conkey[1]
     where k.contype = 'f' and cardinality(k.conkey) = 1
       and ref.relnamespace = current_schema()::regnamespace and ref.relname in ('person', 'employment')
       and a.attname in ('person_id', 'employment_id')
       and not (n.oid = current_schema()::regnamespace and c.relname in ('employment', 'sod_override'))
       and exists (select 1 from pg_attribute i where i.attrelid = c.oid and i.attname = 'id' and not i.attisdropped
                     and i.atttypid = 'uuid'::regtype)
     order by 1, 2, 3
  loop
    execute format('select coalesce(array_agg(t.id), ''{}'') from %I.%I t where t.%I = any ($1)', r.sch, r.tbl, r.col)
      into got using case r.target when 'person' then p_people else p_employments end;
    ids := ids || got;
  end loop;
  return ids;
end $$;
comment on function core_erase_owned_ids(uuid[], uuid[]) is
  'SEC-011: ids of the rows in the person''s own stores, found from the foreign keys to person and employment. Internal to core_erase_scope.';

-- What an erasure would touch, store by store, and what holds it. Owner's rights; the caller gate is in core_erase_plan.
-- A whole name in text: not inside a longer word or name ('Ann' never matches 'Annual', 'Ann-Marie' or 'O''Ann').
-- Case-sensitive, as names are.
create function core_erase_name_re(p_name text) returns text language sql immutable as $$
  select '(^|[^[:alnum:]_''-])(?:' || regexp_replace(p_name, '([.^$*+?(){}|\\[\]-])', '\\\1', 'g') || ')(?=$|[^[:alnum:]_''-])'
$$;
comment on function core_erase_name_re(text) is 'SEC-011: a regular expression matching the name as a whole word (group 1 is the character before it).';

-- Another process's task names the erased person when it refers to them by id (its diff or context carries one of
-- their ids, as a merit cycle's checks do) and shows one of their names as a whole word.
create function core_erase_task_names(t bp_task, p_instances uuid[], p_subjects uuid[], p_names text[]) returns boolean
language sql stable as $$
  select not (t.bp_instance_id = any (p_instances))
     and exists (select 1 from unnest(p_subjects) x
                  where strpos(coalesce(t.diff::text, '') || coalesce(t.context::text, ''), x::text) > 0)
     and exists (select 1 from unnest(p_names) n
                  where coalesce(t.summary, '') ~ core_erase_name_re(n)
                     or coalesce(t.diff::text, '') || ' ' || coalesce(t.context::text, '')
                        ~ core_erase_name_re(substr(to_jsonb(n)::text, 2, length(to_jsonb(n)::text) - 2)))
$$;
comment on function core_erase_task_names(bp_task, uuid[], uuid[], text[]) is
  'SEC-011: true when another process''s task refers to an erased person by id and shows one of their names as a whole word.';

create function core_erase_scope(p_kind text, p_id uuid, out holds jsonb, out counts jsonb, out people uuid[],
                                 out employments uuid[], out instances uuid[], out events bigint[], out sods bigint[],
                                 out subjects uuid[], out names text[])
language plpgsql stable security definer as $$
declare i bp_instance; owned uuid[] := '{}'; p person; rejected timestamptz;
begin
  holds := '[]';
  people := '{}'; employments := '{}'; instances := '{}'; names := '{}';
  if p_kind = 'person' then
    select * into p from person where id = p_id;
    if not found then
      raise exception 'erase: no person %', p_id using errcode = 'no_data_found';
    end if;
    people := array[p_id];
    names := array[p.preferred_name, p.preferred_given_name, p.preferred_family_name,
                   p.legal_name ->> 'given', p.legal_name ->> 'family'];
    select coalesce(array_agg(e.id), '{}') into employments from employment e where e.person_id = p_id;
    owned := core_erase_owned_ids(people, employments);
    select coalesce(array_agg(b.id), '{}') into instances from bp_instance b
     where b.subject_id = any (people || employments || owned)
        or b.input -> 'request' ->> 'employment_id' = any (employments::text[])
        or b.input -> 'request' -> 'person' ->> 'person_id' = p_id::text;
    if exists (select 1 from employment e where e.person_id = p_id and e.status in ('pre_hire', 'active', 'on_leave')) then
      holds := holds || jsonb_build_object('hold', 'live_employment', 'why', 'The person has a live or pre-hire employment.');
    end if;
    if exists (select 1 from employment e where e.person_id = p_id and e.status = 'terminated'
                 and (e.termination_date is null
                      or e.termination_date > current_date - make_interval(years => core_retention_employment_years()))) then
      holds := holds || jsonb_build_object('hold', 'retention',
        'why', format('Employment and pay records are kept %s years after the employment ends (security/privacy/retention.csv).',
                      core_retention_employment_years()));
    end if;
    if exists (select 1 from one_time_payment o where o.employment_id = any (employments) and o.pay_date >= current_date) then
      holds := holds || jsonb_build_object('hold', 'unpaid_payment', 'why', 'A one-time payment has not been paid yet.');
    end if;
  elsif p_kind = 'candidate' then
    select * into i from bp_instance where id = p_id;
    if not found then
      raise exception 'erase: no process %', p_id using errcode = 'no_data_found';
    end if;
    if i.bp_type <> 'hire' then
      raise exception 'erase: a candidate is erased through their hire process, not a %', i.bp_type using errcode = 'invalid_parameter_value';
    end if;
    if i.input -> 'request' -> 'person' ->> 'person_id' is not null then
      raise exception 'erase: this hire names an existing person; erase the person instead (kind person), under their holds'
        using errcode = 'invalid_parameter_value';
    end if;
    instances := array[p_id];
    names := array[i.input -> 'request' -> 'person' ->> 'given', i.input -> 'request' -> 'person' ->> 'family'];
    if i.status not in ('denied', 'cancelled', 'rescinded') then
      holds := holds || jsonb_build_object('hold', 'not_rejected', 'why', format('The hire is %s: only a denied, cancelled or rescinded hire is a rejected candidate.', i.status));
    else
      -- The rejection: the last decision or the last event of the process (a cancel), whichever is later.
      rejected := coalesce(greatest((select max(t.decided_at) from bp_task t where t.bp_instance_id = p_id),
                                    (select max(e.recorded_at) from event_log e where e.bp_instance_id = p_id)), i.created_at);
      if rejected > now() - make_interval(months => core_retention_candidate_months()) then
        holds := holds || jsonb_build_object('hold', 'retention',
          'why', format('A rejected candidate''s data is kept %s months after the rejection (security/privacy/retention.csv).',
                        core_retention_candidate_months()));
      end if;
    end if;
  else
    raise exception 'erase: kind is person or candidate' using errcode = 'invalid_parameter_value';
  end if;
  subjects := people || employments || owned || instances;
  names := array(select n from unnest(names) n where length(btrim(n)) >= 3 and n <> 'Erased person');
  if exists (select 1 from bp_instance b where b.id = any (instances) and b.status in ('draft', 'in_progress')) then
    holds := holds || jsonb_build_object('hold', 'open_process', 'why', 'A process about them is still open.');
  end if;
  if exists (select 1 from erasure_register r where r.kind = p_kind and r.subject_id = p_id) then
    holds := holds || jsonb_build_object('hold', 'already_erased', 'why', 'This was erased already.');
  end if;
  -- Every event about them (their person, employments, own rows or processes), except erasure events.
  select coalesce(array_agg(e.id order by e.id), '{}') into events from event_log e
   where (e.subject_id = any (subjects) or e.bp_instance_id = any (instances))
     and e.event_type not in ('person.erased', 'candidate.erased')
     and not exists (select 1 from audit_erasure t where t.log = 'event_log' and t.row_id = e.id);
  -- sod_audit rows on their records. Control records (sod_override, role_assignment) are kept with their audit rows:
  -- they are the evidence of a control exception (the event_log metadata and legal-obligation row of retention.csv).
  select coalesce(array_agg(s.id order by s.id), '{}') into sods from sod_audit s
   where (s.old_row ->> 'person_id' = any (people::text[]) or s.new_row ->> 'person_id' = any (people::text[])
          or s.old_row ->> 'employment_id' = any (employments::text[]) or s.new_row ->> 'employment_id' = any (employments::text[]))
     and s.table_name not in ('sod_override', 'role_assignment')
     and not exists (select 1 from audit_erasure t where t.log = 'sod_audit' and t.row_id = s.id);
  -- A row linked before 0067 (chain text version 1) hashes its values in clear, so it cannot be erased with the
  -- chain still proving it. Before production these are demo and test rows only (SEC-014 starts production empty).
  if exists (select 1 from audit_chain a where a.text_version = 1
               and ((a.log = 'event_log' and a.row_id = any (events)) or (a.log = 'sod_audit' and a.row_id = any (sods)))) then
    holds := holds || jsonb_build_object('hold', 'v1_history',
      'why', 'Some of their events were written before chain text version 2 (0067) and cannot be erased without breaking the chain.');
  end if;
  counts := jsonb_build_object(
    'person', cardinality(people),
    'person_details', (select count(*) from person_contact where person_id = any (people))
                    + (select count(*) from person_identity where person_id = any (people))
                    + (select count(*) from person_pronouns where person_id = any (people))
                    + (select count(*) from person_relationship where person_id = any (people))
                    + (select count(*) from person_special_category where person_id = any (people))
                    + (select count(*) from person_statutory where person_id = any (people))
                    + (select count(*) from person_bank_account where person_id = any (people)),
    'bank_change_requests', (select count(*) from bank_change_request where person_id = any (people)),
    'pay_rows', (select count(*) from compensation where employment_id = any (employments))
              + (select count(*) from one_time_payment where employment_id = any (employments))
              + (select count(*) from merit_line where employment_id = any (employments)),
    'event_details', (select count(*) from event_detail where employment_id = any (employments)),
    'employments', cardinality(employments),
    'processes', cardinality(instances),
    'tasks', (select count(*) from bp_task where bp_instance_id = any (instances)),
    'events', cardinality(events),
    'sod_audit', cardinality(sods),
    'outbox', (select count(*) from outbox o where (o.subject_id = any (subjects) or o.event_id = any (events))
                                               and o.payload <> '{"erased": true}'::jsonb),
    'other_rows', (select count(*) from leave_idempotency where person_id = any (people))
                + (select count(*) from checklist_item ci join checklist cl on cl.id = ci.checklist_id
                    where cl.employment_id = any (employments) and ci.note is not null)
                + (select count(*) from manager_source_exception where employment_id = any (employments) and reason <> 'erased')
                + (select count(*) from read_query where person_id = any (people) and note <> 'erased')
                + (select count(*) from party where person_id = any (people) and name <> 'Erased person')
                + (select count(*) from agent_run where person_id = any (people) and case_ref is not null),
    'named_tasks', (select count(*) from bp_task t where core_erase_task_names(t, instances, subjects, names)));
end $$;
comment on function core_erase_scope(text, uuid) is
  'SEC-011: what an erasure of a person or a rejected candidate''s hire process would touch, and the holds that refuse it. Internal to core_erase_plan and core_erase.';

create function core_erase_gate(p_kind text, p_id uuid) returns void language plpgsql stable security definer as $$
declare me uuid := core_person_id();
begin
  if me is null then
    raise exception 'erase: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'erase: an agent session cannot erase personal data' using errcode = 'insufficient_privilege';
  end if;
  if not core_has_role('privacy_officer') then
    raise exception 'erase: only a privacy officer erases personal data' using errcode = 'insufficient_privilege';
  end if;
  if p_kind = 'person' and p_id = me then
    raise exception 'erase: another privacy officer erases your own record' using errcode = 'insufficient_privilege';
  end if;
  if p_kind = 'candidate' and exists (select 1 from bp_instance b where b.id = p_id and b.initiator_person_id = me) then
    raise exception 'erase: another privacy officer erases a hire you started' using errcode = 'insufficient_privilege';
  end if;
  if p_kind = 'candidate' and exists (select 1 from bp_task t where t.bp_instance_id = p_id
                                        and me in (t.assignee_person_id, t.decided_by, t.on_behalf_of_person_id)) then
    raise exception 'erase: another privacy officer erases a hire you decided or were asked to decide'
      using errcode = 'insufficient_privilege';
  end if;
end $$;

create function core_erase_plan(p_kind text, p_id uuid) returns jsonb language plpgsql stable security definer as $$
declare s record; me uuid := core_person_id();
begin
  perform core_erase_gate(p_kind, p_id);
  s := core_erase_scope(p_kind, p_id);
  -- An officer who acted in what would be erased (a decision, a change about the person) leaves it to another. (Once
  -- erased, the erasure's own detail events name the officer; the already_erased hold answers then.)
  if not s.holds @> '[{"hold": "already_erased"}]'
     and exists (select 1 from event_log e where e.id = any (s.events) and e.actor_person_id = me) then
    raise exception 'erase: you acted in records about this person; another privacy officer erases them'
      using errcode = 'insufficient_privilege';
  end if;
  return jsonb_build_object('kind', p_kind, 'id', p_id, 'holds', s.holds, 'counts', s.counts,
    'erasable', jsonb_array_length(s.holds) = 0,
    'token', pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
               jsonb_build_object('kind', p_kind, 'id', p_id, 'counts', s.counts, 'events', to_jsonb(s.events),
                                  'sod', to_jsonb(s.sods), 'officer', me, 'on', current_date)::text, 'UTF8')), 'hex'));
end $$;
comment on function core_erase_plan(text, uuid) is
  'SEC-011: the dry run of an erasure (privacy_officer, a person, never an agent, never their own record or one they acted in): counts per store, holds, and the token core_erase needs, bound to the officer and the day. Writes nothing.';

create function core_erase(p_kind text, p_id uuid, p_reason text, p_token text) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); why text := nullif(btrim(p_reason), ''); plan jsonb; s record;
        reg bigint; ev bigint; n text;
begin
  plan := core_erase_plan(p_kind, p_id);
  if why is null or length(why) not between 10 and 500 then
    raise exception 'erase: give a reason of 10 to 500 characters' using errcode = 'invalid_parameter_value';
  end if;
  if not (plan ->> 'erasable')::boolean then
    raise exception 'erase: held: %', (select string_agg(h ->> 'why', ' ') from jsonb_array_elements(plan -> 'holds') h)
      using errcode = 'check_violation';
  end if;
  if p_token is distinct from plan ->> 'token' then
    raise exception 'erase: the plan changed since the dry run, or it was another officer''s or another day''s; run core_erase_plan again'
      using errcode = 'invalid_parameter_value';
  end if;
  s := core_erase_scope(p_kind, p_id);
  -- The reason is kept for good, so it must not name the person.
  foreach n in array s.names loop
    if strpos(lower(why), lower(n)) > 0 then
      raise exception 'erase: the reason must not name the person (it is kept after the erasure)'
        using errcode = 'invalid_parameter_value';
    end if;
  end loop;
  insert into erasure_marker (xact) values (pg_current_xact_id());

  -- Other people's tasks that name them (a merit cycle's checks): the name goes, the task stays.
  -- Only a task that refers to them by id (its diff or context names one of their ids), and only whole names.
  foreach n in array s.names loop
    update bp_task t set summary = regexp_replace(t.summary, core_erase_name_re(n), '\1Erased person', 'g'),
                         diff = regexp_replace(t.diff::text, core_erase_name_re(substr(to_jsonb(n)::text, 2, length(to_jsonb(n)::text) - 2)),
                                               '\1Erased person', 'g')::jsonb,
                         context = regexp_replace(t.context::text, core_erase_name_re(substr(to_jsonb(n)::text, 2, length(to_jsonb(n)::text) - 2)),
                                                  '\1Erased person', 'g')::jsonb
     where core_erase_task_names(t, s.instances, s.subjects, array[n]);
  end loop;

  -- People: details and their history go, the person row becomes a stub.
  delete from person_contact where person_id = any (s.people);
  delete from person_identity where person_id = any (s.people);
  delete from person_pronouns where person_id = any (s.people);
  delete from person_relationship where person_id = any (s.people);
  delete from person_special_category where person_id = any (s.people);
  delete from person_statutory where person_id = any (s.people);
  delete from person_bank_account where person_id = any (s.people);
  delete from bank_change_request where person_id = any (s.people);
  update person set preferred_name = 'Erased person', legal_name = '{}'::jsonb, work_email = null, auth_user_id = null,
                    preferred_given_name = null, preferred_family_name = null
   where id = any (s.people);
  delete from person_contact_history where person_id = any (s.people);
  delete from person_identity_history where person_id = any (s.people);
  delete from person_pronouns_history where person_id = any (s.people);
  delete from person_relationship_history where person_id = any (s.people);
  delete from person_special_category_history where person_id = any (s.people);
  delete from person_statutory_history where person_id = any (s.people);
  delete from person_bank_account_history where person_id = any (s.people);
  delete from person_history where person_id = any (s.people);
  -- Their other rows: replayable requests, notes and questions, a party record that is them, agent case references.
  delete from leave_idempotency where person_id = any (s.people);
  -- Their checklists stay (who confirmed what, when); the confirmers' notes about them go (0064).
  update checklist_item ci set note = null from checklist cl
   where cl.id = ci.checklist_id and cl.employment_id = any (s.employments) and ci.note is not null;
  update manager_source_exception set reason = 'erased' where employment_id = any (s.employments) and reason <> 'erased';
  update read_query set note = 'erased' where person_id = any (s.people) and note <> 'erased';
  update party set name = 'Erased person', tax_id = null where person_id = any (s.people) and name <> 'Erased person';
  update agent_run set case_ref = null where person_id = any (s.people) and case_ref is not null;

  -- Employments: pay rows and recorded values go; job facts stay under an id that names nobody.
  delete from event_detail where employment_id = any (s.employments);
  delete from compensation where employment_id = any (s.employments);
  delete from one_time_payment where employment_id = any (s.employments);
  delete from merit_line where employment_id = any (s.employments);
  update employment set business_title = null where id = any (s.employments) and business_title is not null;
  update leave_request set reason = null where employment_id = any (s.employments) and reason is not null;
  update leave_ledger set note = null where employment_id = any (s.employments) and note is not null;

  -- Processes about them.
  update bp_instance set input = '{"erased": true}'::jsonb where id = any (s.instances);
  update bp_task set summary = null, diff = null, context = null, comment = null, ai_recommendation = null,
                     recommendation = null, human_outcome = null
   where bp_instance_id = any (s.instances);
  update hr_event_request set input_hash = 'erased' where bp_instance_id = any (s.instances);

  -- The erasure's own event first (counts and the ids of the log rows it erases, hashed in clear so the verifier can
  -- check every tombstone), then the register naming it, then the logs.
  ev := core_append_event(case p_kind when 'person' then 'person.erased' else 'candidate.erased' end,
                          case p_kind when 'person' then 'person' else 'bp_instance' end, p_id, current_date,
                          jsonb_build_object('counts', s.counts,
                                             'erased', jsonb_build_object('event_log', to_jsonb(s.events),
                                                                          'sod_audit', to_jsonb(s.sods),
                                                                          'subjects', to_jsonb(s.subjects))),
                          null, 'erasure', why);
  insert into erasure_register (kind, subject_id, erased_by, event_id, counts)
  values (p_kind, p_id, me, ev, s.counts) returning id into reg;

  -- The logs: values out, salts out, a tombstone each.
  update outbox set payload = '{"erased": true}'::jsonb
   where (subject_id = any (s.subjects) or event_id = any (s.events))
     and payload <> '{"erased": true}'::jsonb;
  update event_log set payload = '{"erased": true}'::jsonb, previous = null, rationale = null where id = any (s.events);
  update sod_audit set old_row = null, new_row = null where id = any (s.sods);
  delete from audit_salt where (log = 'event_log' and row_id = any (s.events)) or (log = 'sod_audit' and row_id = any (s.sods));
  insert into audit_erasure (log, row_id, erasure_id)
  select 'event_log', x, reg from unnest(s.events) x
  union all select 'sod_audit', x, reg from unnest(s.sods) x;

  -- The events the deletions above wrote (person.detail.changed: which table and key changed, never a value) and
  -- the erasure's own event are not erased: they record that the erasure happened.
  delete from erasure_marker where xact = pg_current_xact_id();
  return jsonb_build_object('erasure_id', reg, 'event_id', ev, 'counts', s.counts);
end $$;
comment on function core_erase(text, uuid, text, text) is
  'SEC-011: erases a person, or a rejected candidate''s hire process, after core_erase_plan: a privacy officer, as a person, never an agent, never their own record or one they acted in, with a reason that does not name them and the plan''s token; refused while any hold stands. Writes person.erased or candidate.erased with the counts and the erased log rows, and a row in erasure_register.';

-- ---------------------------------------------------------------------------------------------------------------
-- What the live verifier checks beyond the chain (an owner can write a chained erasure event, so the event alone is
-- not proof): each erasure's officer held privacy_officer on the day, and every id in its scope is the subject, one
-- of their employments, or a process about those, never another person, another person's employment or a process
-- about someone else. Ids of rows that are gone (deleted stores) cannot be checked and pass. One row per problem.
create function core_erasure_problems() returns table (erasure_id bigint, problem text)
language sql stable security definer as $$
  with reg as (
    select r.id, r.kind, r.subject_id, r.erased_by, r.erased_at::date as on_day,
           coalesce(array(select jsonb_array_elements_text(e.payload -> 'erased' -> 'subjects'))::uuid[], '{}') as scope
    from erasure_register r join event_log e on e.id = r.event_id),
  emps as (
    select reg.id, array_agg(m.id) filter (where m.id is not null) as ids
    from reg left join employment m on reg.kind = 'person' and m.person_id = reg.subject_id group by reg.id)
  select reg.id, 'the officer did not hold privacy_officer on the day of the erasure'
  from reg
  where not exists (select 1 from role_assignment ra join assignment a on a.position_id = ra.position_id
                      join employment m on m.id = a.employment_id
                     where m.person_id = reg.erased_by and ra.role_code = 'privacy_officer'
                       and ra.valid_during @> reg.on_day and a.valid_during @> reg.on_day)
  union all
  select reg.id, 'its scope names another person or their employment'
  from reg join emps using (id), unnest(reg.scope) x
  where (exists (select 1 from person p where p.id = x) and x <> reg.subject_id)
     or exists (select 1 from employment m where m.id = x and not (x = any (coalesce(emps.ids, '{}'))))
  union all
  select reg.id, 'its scope names a process about someone else'
  from reg join emps using (id), unnest(reg.scope) x join bp_instance b on b.id = x
  where x <> reg.subject_id
    and not (b.subject_id = any (reg.scope))
    and coalesce(b.input -> 'request' -> 'person' ->> 'person_id', '') <> reg.subject_id::text
    and not (coalesce(b.input -> 'request' ->> 'employment_id', '') = any (coalesce(emps.ids, '{}')::text[]))
$$;
comment on function core_erasure_problems() is
  'SEC-011: erasures whose officer did not hold privacy_officer that day, or whose scope names another person, their employment or a process about someone else. Read by the live verifier (core_audit_verifier).';

-- ---------------------------------------------------------------------------------------------------------------
-- Grants. The salt: the owner and core_audit_verifier only. The register and the tombstones: the auditor and the
-- export read them (the verifier needs the tombstones); a privacy officer reads the register through core_app.
revoke all on audit_salt, erasure_register, audit_erasure from public;
alter table audit_salt enable row level security;
alter table audit_salt force row level security;
grant select on audit_salt to core_audit_verifier;
create policy audit_salt_verifier_read on audit_salt for select to core_audit_verifier using (true);
alter table audit_erasure enable row level security;
alter table audit_erasure force row level security;
grant select on audit_erasure to core_auditor, core_audit_export;
create policy audit_erasure_auditor_read on audit_erasure for select to core_auditor, core_audit_export using (true);
alter table erasure_register enable row level security;
alter table erasure_register force row level security;
grant select on erasure_register to core_auditor, core_audit_export, core_app;
create policy erasure_register_auditor_read on erasure_register for select to core_auditor, core_audit_export using (true);
create policy erasure_register_privacy_read on erasure_register for select to core_app
  using (core_has_role('privacy_officer') and core_via_agent() is null);

do $$ declare f text; begin
  foreach f in array array['core_erasure_marked()', 'core_erasing(oid)', 'core_audit_salt_guard()', 'core_audit_personal_event(event_log)',
                           'core_audit_personal_sod(sod_audit)', 'core_audit_text_event_v2(event_log, bytea)',
                           'core_audit_text_sod_v2(sod_audit, bytea)', 'core_audit_salt()',
                           'core_audit_chain_link_v2(text, bigint, text)', 'core_audit_chain_event()', 'core_audit_chain_sod()',
                           'core_audit_chain_version_order()', 'event_log_append_only()', 'sod_audit_refuse()',
                           'core_detail_history_guard()', 'core_history_append_only()', 'core_bank_history_guard()',
                           'core_read_log_append_only()', 'core_self_described_guard()', 'core_retention_employment_years()', 'event_log_reason_is_code()',
                           'core_reason_code_known(text)', 'checklist_guard()', 'core_erasure_problems()', 'core_erase_name_re(text)', 'core_erase_task_names(bp_task, uuid[], uuid[], text[])',
                           'core_retention_candidate_months()', 'core_erase_owned_ids(uuid[], uuid[])', 'core_erase_scope(text, uuid)', 'core_erase_gate(text, uuid)', 'core_erase_plan(text, uuid)',
                           'core_erase(text, uuid, text, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
-- core_erasing (and the marker check it calls) stay executable by everyone: the guards run as the caller inside
-- triggers and call them, and they answer false for anyone but a table's owner inside a running core_erase.
grant execute on function core_erasing(oid), core_erasure_marked() to public;
grant execute on function core_erasure_problems() to core_audit_verifier;
grant execute on function core_erase_plan(text, uuid), core_erase(text, uuid, text, text) to core_app;
grant execute on function core_audit_text_event_v2(event_log, bytea), core_audit_text_sod_v2(sod_audit, bytea),
  core_audit_personal_event(event_log), core_audit_personal_sod(sod_audit) to core_auditor, core_audit_export;
