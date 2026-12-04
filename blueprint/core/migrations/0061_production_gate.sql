-- SEC-014, migration 0061: no real personal data without backups, a tested restore, separate environments and a
-- named owner.
--
-- Before: nothing said whether a database was a pilot or production. Supabase Free has no backups and pauses idle
-- projects, so a pilot could quietly become the place real pay, bank and ID data lives.
--
-- After:
-- * environment_gate: one row per database saying what it is (development, test or production), who owns it, the
--   data region, when the data processing agreement was signed, when admin MFA was last reviewed and when it was last
--   confirmed that the lower environments hold no production data.
-- * gate_evidence: append-only proof the database cannot see for itself: a backup taken (security/gate/backup
--   evidence or the provider's point-in-time recovery), a restore drill (security/gate/restore_drill.py restores the
--   latest dump into a scratch database and compares row counts and the audit chain head), a scan for the
--   service-role key (security/gate/gate.py), and every tier change.
-- * core_gate_checks(): each check as pass or fail with its evidence. Setting tier = 'production' runs the checks on
--   the new row and is refused unless every one passes: the database refuses, a script only reports.
-- * Only the owner writes either table (nothing else has a write grant); the auditor (SEC-007) reads them and runs the
--   checks; nothing is granted to core_app, so the API cannot reach them.
--
-- Residuals, accepted (design.md): the checks are evidence that someone recorded, not proof (a backup row says a
-- backup ran; the restore drill is what proves one restores). A production database whose evidence goes stale is not
-- demoted: security/gate/gate.py fails and the owner is told, because demoting would not move any data. The DPA,
-- region and MFA review are attestations by the owner with a date.

create table environment_gate (
  id boolean primary key default true check (id),
  name text not null default 'unnamed' check (name ~ '^[a-z0-9][a-z0-9_-]{0,62}$'),
  tier text not null default 'development' check (tier in ('development', 'test', 'production')),
  owner_name text check (length(owner_name) between 1 and 200),
  owner_role text check (length(owner_role) between 1 and 200),
  data_region text check (length(data_region) between 1 and 100),
  dpa_signed_on date,
  admin_mfa_reviewed_on date,
  lower_envs_synthetic_on date,
  updated_at timestamptz not null default now()
);
insert into environment_gate default values;
comment on table environment_gate is 'SEC-014: what this database is (development, test or production) and the attestations the production gate needs. One row. Only the owner writes it; tier = production is refused unless core_gate_checks() all pass. Sensitivity class: internal.';
comment on column environment_gate.id is 'Always true: one row.';
comment on column environment_gate.name is 'A short name for the environment (lower case, digits, - and _).';
comment on column environment_gate.tier is 'development, test or production. Production only when every gate check passes.';
comment on column environment_gate.owner_name is 'The named owner accountable for this environment (a role-holder, not a login).';
comment on column environment_gate.owner_role is 'The owner''s role, e.g. Head of IT.';
comment on column environment_gate.data_region is 'Where the data lives, as the provider names it (e.g. eu-west-2).';
comment on column environment_gate.dpa_signed_on is 'When the data processing agreement with the hosting provider was signed.';
comment on column environment_gate.admin_mfa_reviewed_on is 'When it was last checked that every admin of the provider account uses MFA (90 days).';
comment on column environment_gate.lower_envs_synthetic_on is 'When it was last confirmed that development and test hold no production data (90 days).';
comment on column environment_gate.updated_at is 'Last change.';

create table gate_evidence (
  id bigserial primary key,
  kind text not null check (kind in ('backup', 'restore_drill', 'key_scan', 'tier_change')),
  at timestamptz not null default now(),
  ok boolean not null,
  detail jsonb not null default '{}' check (jsonb_typeof(detail) = 'object'),
  recorded_by text not null default session_user
);
create index gate_evidence_kind_at on gate_evidence (kind, at desc);
comment on table gate_evidence is 'SEC-014: append-only evidence for the production gate: backups, restore drills, service-role key scans and tier changes. Counts, hashes and timestamps only, never row contents. Sensitivity class: internal.';
comment on column gate_evidence.id is 'Sequence.';
comment on column gate_evidence.kind is 'backup, restore_drill, key_scan or tier_change.';
comment on column gate_evidence.at is 'When it happened (a backup: when it was taken).';
comment on column gate_evidence.ok is 'Whether it succeeded.';
comment on column gate_evidence.detail is 'What the script found: e.g. backup method, row counts compared, chain heads, files scanned.';
comment on column gate_evidence.recorded_by is 'The login that recorded it.';

insert into sensitivity_register (table_name, class, person_column) values
  ('environment_gate', 'internal', 'id'),
  ('gate_evidence', 'internal', 'id');

-- Row security on, not forced: the table owner (the migrations' login, and the definer functions below) bypasses
-- it and is the only writer, since nothing else is granted a write. The auditor reads through its select policy.
-- core_app is granted nothing.
alter table environment_gate enable row level security;
alter table gate_evidence enable row level security;
revoke all on environment_gate, gate_evidence from public;
revoke all on sequence gate_evidence_id_seq from public;
create policy environment_gate_auditor on environment_gate for select to core_auditor using (true);
create policy gate_evidence_auditor on gate_evidence for select to core_auditor using (true);
grant select on environment_gate, gate_evidence to core_auditor;

create function core_gate_evidence_append_only() returns trigger language plpgsql security invoker as $$
begin
  raise exception 'gate_evidence is append-only' using errcode = 'insufficient_privilege';
end $$;
create trigger gate_evidence_append_only before update or delete on gate_evidence
  for each row execute function core_gate_evidence_append_only();
create trigger gate_evidence_no_truncate before truncate on gate_evidence
  for each statement execute function core_gate_evidence_append_only();

-- Each check, for a given gate row (the trigger passes the row being written, before it is stored).
create function core_gate_checks_for(g environment_gate)
returns table (check_name text, pass boolean, evidence text)
language plpgsql stable security definer as $$
declare
  e gate_evidence;
  unwrapped text;
begin
  check_name := 'owner'; pass := g.owner_name is not null and g.owner_role is not null;
  evidence := coalesce(g.owner_role || ' (named)', 'no owner named'); return next;

  check_name := 'region'; pass := g.data_region is not null;
  evidence := coalesce(g.data_region, 'no data region named'); return next;

  check_name := 'dpa'; pass := coalesce(g.dpa_signed_on <= current_date, false);
  evidence := coalesce('signed ' || g.dpa_signed_on, 'no data processing agreement recorded'); return next;

  check_name := 'admin_mfa'; pass := coalesce(g.admin_mfa_reviewed_on > current_date - 90 and g.admin_mfa_reviewed_on <= current_date, false);
  evidence := coalesce('reviewed ' || g.admin_mfa_reviewed_on, 'admin MFA never reviewed') || ' (within 90 days)'; return next;

  check_name := 'separate_environments';
  pass := coalesce(g.lower_envs_synthetic_on > current_date - 90 and g.lower_envs_synthetic_on <= current_date, false);
  evidence := coalesce('lower environments confirmed synthetic ' || g.lower_envs_synthetic_on, 'never confirmed')
              || ' (within 90 days)'; return next;

  select * into e from gate_evidence x where x.kind = 'backup' and x.ok order by x.at desc limit 1;
  check_name := 'backup'; pass := e.at > now() - interval '26 hours';
  evidence := coalesce('last backup ' || to_char(e.at at time zone 'UTC', 'YYYY-MM-DD HH24:MI "UTC"') || ' by '
                       || coalesce(e.detail ->> 'method', 'unstated method'), 'no backup recorded') || ' (within 26 hours)';
  pass := coalesce(pass, false); return next;

  select * into e from gate_evidence x where x.kind = 'restore_drill' and x.ok order by x.at desc limit 1;
  check_name := 'restore_drill'; pass := coalesce(e.at > now() - interval '30 days', false);
  evidence := coalesce('last passing drill ' || to_char(e.at at time zone 'UTC', 'YYYY-MM-DD'), 'no passing restore drill')
              || ' (within 30 days)'; return next;

  select * into e from gate_evidence x where x.kind = 'key_scan' order by x.at desc limit 1;
  check_name := 'secret_key'; pass := coalesce(e.ok and e.at > now() - interval '7 days', false);
  evidence := coalesce(case when e.ok then 'no key found' else 'KEY FOUND' end || ' in ' || coalesce(e.detail ->> 'files', '?')
                       || ' files, scanned ' || to_char(e.at at time zone 'UTC', 'YYYY-MM-DD'), 'never scanned')
              || ' (within 7 days)'; return next;

  -- SEC-008: every read policy of a logged class calls the read logger (as test_read_log checks in CI).
  select string_agg(pol.tablename || '.' || pol.policyname, ', ' order by pol.tablename) into unwrapped
    from pg_policies pol join sensitivity_register r on r.table_name = pol.tablename
   where pol.schemaname = current_schema() and pol.cmd = 'SELECT' and 'core_app' = any (pol.roles)
     and r.class in ('compensation', 'bank', 'gov_id', 'special_category')
     and pol.tablename || '.' || pol.policyname <> 'person_pronouns.person_pronouns_shown'
     and pol.qual not like '%core_note_read%';
  check_name := 'read_log'; pass := unwrapped is null and to_regclass('read_log') is not null;
  evidence := coalesce('read policies not logged: ' || unwrapped, 'every read policy of pay, bank, ID and special-category data is logged');
  return next;
end $$;

create function core_gate_checks() returns table (check_name text, pass boolean, evidence text)
language sql stable security definer as $$
  select c.* from environment_gate g, core_gate_checks_for(g) c
$$;
comment on function core_gate_checks() is 'SEC-014: each production gate check for this database, pass or fail, with its evidence. The owner and the auditor run it; security/gate/gate.py prints it.';

create function core_environment_gate_guard() returns trigger language plpgsql security definer as $$
declare
  failing text;
begin
  new.updated_at := now();
  if new.tier = 'production' then
    select string_agg(c.check_name || ': ' || c.evidence, '; ') into failing from core_gate_checks_for(new) c where not c.pass;
    if failing is not null then
      raise exception 'environment_gate: this database cannot be marked production until every gate check passes (%)', failing
        using errcode = 'check_violation';
    end if;
  end if;
  if tg_op = 'UPDATE' and new.tier is distinct from old.tier then
    insert into gate_evidence (kind, ok, detail) values ('tier_change', true, jsonb_build_object('from', old.tier, 'to', new.tier));
  end if;
  return new;
end $$;
create trigger environment_gate_guard before insert or update on environment_gate
  for each row execute function core_environment_gate_guard();
create trigger environment_gate_no_delete before delete or truncate on environment_gate
  for each statement execute function core_gate_evidence_append_only();

do $$ begin
  execute format('alter function core_gate_checks_for(environment_gate) set search_path = %I, pg_temp', current_schema());
  execute format('alter function core_gate_checks() set search_path = %I, pg_temp', current_schema());
  execute format('alter function core_environment_gate_guard() set search_path = %I, pg_temp', current_schema());
  execute format('alter function core_gate_evidence_append_only() set search_path = %I, pg_temp', current_schema());
  execute 'revoke execute on function core_gate_checks_for(environment_gate), core_gate_checks(), core_environment_gate_guard(), core_gate_evidence_append_only() from public';
  execute 'grant execute on function core_gate_checks() to core_auditor';
end $$;
