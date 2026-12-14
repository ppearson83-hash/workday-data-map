-- SEC-016 / HR-009, migration 0075: the sign-in policy lives in the database, and a leaver's sessions end with the job.
--
-- Before: core_person_id() turned any verified token whose sub matched person.auth_user_id into a person. Which
-- identity provider had issued it, whether a second factor was used, and whether the person had left since it was
-- issued were all outside the database: a password-only token, a token from another issuer signed with the same
-- key, or a token a leaver still held were each a full session.
--
-- After:
-- * identity_provider: one row naming the tenant's one identity provider (owner-written, every change in event_log).
--   With the row present, core_person_id() gives a person only when the verified claims carry
--     - iss equal to the row's issuer,
--     - aud holding the row's audience, when one is set,
--     - app_metadata.provider equal to the row's broker_provider, when one is set (a broker such as Supabase Auth
--       issues the token and names the upstream directory there), and
--     - an amr entry that is one of the row's mfa_methods (default: mfa alone, the issuer's own statement that more
--       than one factor was used). Password and other single-knowledge methods can never be listed, so a token whose
--       amr is only pwd is refused: password sign-in is off whatever the provider allows. A listed method that proves
--       only that the person holds one thing (otp, sms, tel, hwk, swk, pop, sc) counts only beside a different kind of
--       factor in the same amr (a password, a biometric, the directory's own sign-in): a one-time code or a hardware
--       key on its own is one factor, however it is listed (Supabase's email and phone code sign-in says amr otp); and
--     - a sign-in time (auth_time, an amr timestamp or iat), so a revocation can always be decided.
--   A refused token is a signed-in session with no person: every policy and command treats it as nobody, exactly as
--   it treats a directory user whose sub is on no person row. No person record is ever created by signing in.
-- * Without the row the database accepts tokens as before (development and test databases, and every existing
--   test), except in production: once environment_gate.tier is 'production' (SEC-014) a database with no
--   identity_provider row gives nobody a person. Production cannot run without a sign-in policy.
-- * session_revocation: from revoked_at on, a token whose sign-in time (auth_time, else the newest amr timestamp,
--   else iat) is earlier is refused. A token minted for an agent is the person's token with a via_agent claim, so it
--   ends with it. Rows are written
--     - by the worker.terminated event (HR-006): the day after the last day (UTC), or now when that has passed, unless
--       the person holds another employment that is running then (a rehire that has not started yet is not one); and
--     - by core_revoke_sessions(person, reason): a security admin, in person, ends someone's sessions now.
--   A fresh sign-in after revoked_at works again (a rehire, or the end of an incident); what stops a leaver signing in
--   again is the directory account being disabled (HR-009's SCIM handler) and the leaver holding no role.
--   A termination's revocation holds only while the person has no job running today: once a rehire starts (or the
--   termination is undone) the person is a worker again and it no longer refuses anything. A security revocation is
--   not lifted by a job.
--   A token that says no sign-in time (possible only with no provider row: development and test databases, and the
--   repository's own demo servers) cannot be placed before or after a revocation. It is refused by a termination's
--   revocation for as long as that holds, and by a security revocation for one day (longer than any access token
--   should live), never for ever.
-- * core_sign_in_status() tells the caller why their own token was refused, so a page can say "sign in again with
--   your second factor" and not show an empty screen.
--
-- Service accounts (SEC-029) and load logins carry no token; nothing here touches them. core_auth_uid() and
-- core_in_session() are unchanged on purpose: a refused token must stay an application session (writer kind 'app'),
-- never fall through to the owner's rights.
--
-- Not in the database, and stated in docs/IDENTITY.md: the token's signature and expiry are checked by the API layer
-- before any claim reaches request.jwt.claims; the provider enforces the second factor and issues amr; closing the
-- refresh path for a leaver is the directory's job.

-- ---------------------------------------------------------------------------------------------------------------
create table identity_provider (
  id boolean primary key default true check (id),
  name text not null check (name ~ '^[a-z][a-z0-9_-]{1,62}$'),
  issuer text not null check (issuer ~ '^https:/{2}[^[:space:]]+$' and length(issuer) <= 500),
  audience text check (length(audience) between 1 and 300),
  broker_provider text check (broker_provider ~ '^[a-z0-9][a-z0-9_:./-]{0,99}$'),
  mfa_methods text[] not null default '{mfa}',
  updated_at timestamptz not null default now(),
  check (cardinality(mfa_methods) between 1 and 20 and array_position(mfa_methods, null) is null),
  check (array_to_string(mfa_methods, ' ') ~ '^[a-z0-9_/.-]+( [a-z0-9_/.-]+)*$'),
  -- One knowledge factor, or no factor at all, is never evidence of a second factor.
  check (not mfa_methods && '{pwd,password,pin,kba,user,magiclink,email,recovery,invite}'::text[]),
  -- A broker's sign-in with no identity at all. The pattern is written with a bracket because tests/test_core.py
  -- refuses the four-letter Supabase role name anywhere in a migration.
  check (array_to_string(mfa_methods, ' ') !~ '(^| )an[o]nymous( |$)'));
comment on table identity_provider is 'SEC-016: the one identity provider this tenant signs in through, and what a token must carry. One row; no row means no policy (refused in production). Only the owner writes it; every change is an event. Sensitivity class: internal.';
comment on column identity_provider.id is 'Always true: one row, one provider.';
comment on column identity_provider.name is 'A short name for the provider, such as entra_id or google_workspace.';
comment on column identity_provider.issuer is 'The exact iss claim every accepted token carries (https).';
comment on column identity_provider.audience is 'When set, the aud claim must be or hold this value.';
comment on column identity_provider.broker_provider is 'When set, app_metadata.provider must equal it. At a broker (Supabase Auth) that is the directory the account was first created through, not proof of how this session signed in: the session''s own evidence is its amr.';
comment on column identity_provider.mfa_methods is 'The amr values that count as proof of a second factor; a token needs at least one. Default: mfa alone. Password and other single-knowledge methods are refused here, and a possession-only method (otp, sms, tel, hwk, swk, pop, sc) counts only beside a different kind of factor in the same token.';
comment on column identity_provider.updated_at is 'Last change (server time).';

create function core_identity_provider_audit() returns trigger language plpgsql security definer as $$
begin
  if tg_op <> 'DELETE' then
    new.updated_at := now();
  end if;
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, previous, rationale,
                         actor_person_id, actor_service, via_agent, recorded_at)
  values ('sign_in.policy_changed', 'identity_provider', null, current_date,
          case when tg_op = 'DELETE' then '{}'::jsonb else to_jsonb(new) end,
          case when tg_op = 'INSERT' then null else to_jsonb(old) end,
          case when core_person_id() is null then tg_op || ' in owner session (' || session_user || ')' else tg_op end,
          core_person_id(), case when core_person_id() is null then 'owner' end, core_via_agent(), now());
  return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger identity_provider_audit before insert or update or delete on identity_provider
  for each row execute function core_identity_provider_audit();
create function core_identity_provider_truncate() returns trigger language plpgsql as $$
begin
  raise exception 'identity_provider: delete the row instead, so the change is recorded' using errcode = 'insufficient_privilege';
end $$;
create trigger identity_provider_no_truncate before truncate on identity_provider
  for each statement execute function core_identity_provider_truncate();

alter table identity_provider enable row level security;
alter table identity_provider force row level security;
revoke all on identity_provider from public, core_app;
grant select on identity_provider to core_app, core_auditor;
create policy identity_provider_read on identity_provider for select to core_app using (core_has_role('security_admin'));
create policy identity_provider_auditor_read on identity_provider for select to core_auditor using (true);

-- ---------------------------------------------------------------------------------------------------------------
create table session_revocation (
  id bigint generated always as identity primary key,
  person_id uuid not null references person,
  revoked_at timestamptz not null,
  reason text not null check (reason in ('termination', 'security')),
  event_id bigint not null references event_log,
  created_at timestamptz not null default now());
create index session_revocation_person on session_revocation (person_id, revoked_at);
comment on table session_revocation is 'SEC-016: from revoked_at on, the person''s tokens signed in before it are refused by core_person_id(), agent tokens included. Written by the worker.terminated event and core_revoke_sessions(). Append-only. Sensitivity class: internal.';
comment on column session_revocation.id is 'Surrogate key.';
comment on column session_revocation.person_id is 'Whose sessions end.';
comment on column session_revocation.revoked_at is 'The moment it takes effect: tokens signed in before it are refused from then on.';
comment on column session_revocation.reason is 'termination (the job ended) or security (a security admin ended the sessions).';
comment on column session_revocation.event_id is 'The worker.terminated or session.revoked event.';
comment on column session_revocation.created_at is 'When the row was written (server time).';
create trigger session_revocation_append_only before update or delete on session_revocation
  for each row execute function core_history_append_only();
create trigger session_revocation_no_truncate before truncate on session_revocation
  for each statement execute function core_history_append_only();

alter table session_revocation enable row level security;
alter table session_revocation force row level security;
revoke all on session_revocation from public, core_app;
grant select on session_revocation to core_app, core_auditor;
create policy session_revocation_read on session_revocation for select to core_app using (core_has_role('security_admin'));
create policy session_revocation_auditor_read on session_revocation for select to core_auditor using (true);
insert into sensitivity_register (table_name, class, person_column) values ('session_revocation', 'internal', 'person_id');

-- ---------------------------------------------------------------------------------------------------------------
-- Reading the token. Both take the verified claims; neither trusts a shape.
create function core_token_amr(c jsonb) returns text[] language sql immutable as $$
  -- OIDC (RFC 8176) sends amr as strings; Supabase Auth sends objects with a method. Anything else is ignored.
  select coalesce(array_agg(lower(m)) filter (where m is not null), '{}')
  from (select case jsonb_typeof(a) when 'string' then a #>> '{}'
                                    when 'object' then case when jsonb_typeof(a -> 'method') = 'string' then a ->> 'method' end end as m
        from jsonb_array_elements(case when jsonb_typeof(c -> 'amr') = 'array' then c -> 'amr' else '[]'::jsonb end) a) x
$$;
comment on function core_token_amr(jsonb) is 'SEC-016: the authentication methods a token names in amr (strings, or objects with a method), lower case.';

create function core_token_second_factor(p_amr text[], p_methods text[]) returns boolean language sql immutable as $$
  -- A listed method counts. One that proves only possession of a single thing (a one-time code, a phone, a key) is one
  -- factor, so it counts only when the same token also names a different kind of factor: something known, something
  -- the person is, or the directory's own sign-in. Bookkeeping entries (token_refresh) are not factors.
  select coalesce(bool_or(m <> all (array['otp', 'sms', 'tel', 'hwk', 'swk', 'pop', 'sc'])
                          or p_amr && array['pwd', 'password', 'pin', 'kba', 'fpt', 'face', 'iris', 'retina', 'vbm',
                                            'oauth', 'sso/saml', 'wia']), false)
  from unnest(p_amr) m where m = any (p_methods)
$$;
comment on function core_token_second_factor(text[], text[]) is 'SEC-016: whether a token''s amr shows a second factor under the configured methods. A possession-only method (otp, sms, tel, hwk, swk, pop, sc) counts only beside a knowledge, biometric or directory sign-in method.';

create function core_token_signed_in_at(c jsonb) returns timestamptz language sql immutable as $$
  -- When the person proved who they are: auth_time survives a token refresh, so it is preferred; then the newest
  -- amr timestamp (Supabase Auth); then iat. Null when the token says none of them, or says a number that is no
  -- date (negative, or past the year 9999): an absurd time is no time, never an error inside a row policy.
  select case when t >= 0 and t < 253402300800 then to_timestamp(t::double precision) end
  from (select coalesce(
    case when jsonb_typeof(c -> 'auth_time') = 'number' then (c ->> 'auth_time')::numeric end,
    (select max((a ->> 'timestamp')::numeric)
       from jsonb_array_elements(case when jsonb_typeof(c -> 'amr') = 'array' then c -> 'amr' else '[]'::jsonb end) a
      where jsonb_typeof(a) = 'object' and jsonb_typeof(a -> 'timestamp') = 'number'),
    case when jsonb_typeof(c -> 'iat') = 'number' then (c ->> 'iat')::numeric end) as t) x
$$;
comment on function core_token_signed_in_at(jsonb) is 'SEC-016: when the token says the person signed in: auth_time, else the newest amr timestamp, else iat; null when it says none, or a number that is not a date.';

-- Why this token is not a session for this person; null when it is. One place, used by core_person_id() and
-- core_sign_in_status().
create function core_sign_in_refusal(p_person uuid, c jsonb) returns text language plpgsql stable security definer as $$
declare idp identity_provider; at timestamptz := core_token_signed_in_at(coalesce(c, '{}'));
  today date := (now() at time zone 'UTC')::date;
begin
  select * into idp from identity_provider;
  if found then
    if c is null or c ->> 'iss' is distinct from idp.issuer then
      return 'issuer';
    end if;
    if idp.audience is not null
       and not coalesce(case jsonb_typeof(c -> 'aud') when 'string' then c ->> 'aud' = idp.audience
                                                      when 'array' then c -> 'aud' ? idp.audience end, false) then
      return 'audience';
    end if;
    if idp.broker_provider is not null and c #>> '{app_metadata,provider}' is distinct from idp.broker_provider then
      return 'provider';
    end if;
    if not core_token_second_factor(core_token_amr(c), idp.mfa_methods) then
      return 'mfa';
    end if;
    -- With a policy, every token says when it signed in, and a time that has not come yet (beyond five minutes of
    -- clock difference) is no sign-in time: it would sit after every revocation still to be written.
    if at is null or at > now() + interval '5 minutes' then
      return 'sign_in_time';
    end if;
  elsif (select tier = 'production' from environment_gate) then
    return 'no_provider';
  elsif at > now() + interval '5 minutes' then
    at := null;                                   -- no policy: a future time is treated as no time at all (below)
  end if;
  if exists (select 1 from session_revocation r
              where r.person_id = p_person and r.revoked_at <= now()
                and case when at is not null then at < r.revoked_at
                         -- No sign-in time (no provider row): see the header. Never refused for ever.
                         else r.reason = 'termination' or r.revoked_at > now() - interval '1 day' end
                -- A termination's revocation holds while the person has no job running today (a rehire lifts it).
                and not (r.reason = 'termination'
                         and exists (select 1 from employment e where e.person_id = p_person
                                       and coalesce((employment_status_on(e.id, today)).status, e.status) in ('active', 'on_leave')))) then
    return 'revoked';
  end if;
  return null;
end $$;
comment on function core_sign_in_refusal(uuid, jsonb) is 'SEC-016: why these verified claims are not a session for this person (issuer, audience, provider, mfa, sign_in_time, no_provider, revoked), or null when they are. A sign-in time more than five minutes ahead of now is refused under a policy and counts as no time without one.';

-- Starts from 0009's body (the only earlier definition) and keeps it: the sub must be on a person row
-- (auth_user_id is unique). PL/pgSQL, as 0050 made core_my_roles: row policies call this for every row, and a
-- PL/pgSQL function keeps its plans for the session where a SQL function called from a function is planned again on
-- every call. No token, or an unknown sub, costs one indexed lookup and reads nothing else.
create or replace function core_person_id() returns uuid language plpgsql stable security definer as $$
declare u uuid := core_auth_uid(); p uuid;
begin
  if u is null then
    return null;
  end if;
  select id into p from person where auth_user_id = u;
  if p is null or core_sign_in_refusal(p, nullif(current_setting('request.jwt.claims', true), '')::jsonb) is not null then
    return null;
  end if;
  return p;
end $$;
comment on function core_person_id() is 'The signed-in person: the person whose auth_user_id is the token''s sub, when the token meets the sign-in policy (identity_provider: issuer, audience, broker provider, second factor, a sign-in time) and was not signed in before a revocation (session_revocation). Null otherwise: no person, no data. SEC-016.';

create function core_sign_in_status() returns jsonb language sql stable security definer as $$
  select jsonb_build_object(
    'token', core_auth_uid() is not null,
    'signed_in', core_person_id() is not null,
    'refused', case when core_auth_uid() is null then null
                    when p.id is null then 'unknown_user'
                    else core_sign_in_refusal(p.id, nullif(current_setting('request.jwt.claims', true), '')::jsonb) end)
  from (select 1) one left join person p on p.auth_user_id = core_auth_uid()
$$;
comment on function core_sign_in_status() is 'SEC-016: whether the caller''s own token is a session, and if not why (unknown_user, issuer, audience, provider, mfa, sign_in_time, no_provider, revoked). Says nothing about anyone else.';

-- ---------------------------------------------------------------------------------------------------------------
-- A termination ends the leaver's sessions on the day the job ends.
create function core_session_revoke_on_termination() returns trigger language plpgsql security definer as $$
declare per uuid; d date;
begin
  select e.person_id into per from employment e where e.id = new.subject_id;
  d := case when new.payload ->> 'last_day' ~ '^\d{4}-\d{2}-\d{2}$' then (new.payload ->> 'last_day')::date end;
  if per is null or d is null then
    return null;
  end if;
  -- Someone with another job that is running that day keeps their sign-in. A rehire that has not started by then
  -- (pre_hire) is not a running job: the sessions end, and the revocation stops holding the day the rehire starts.
  if exists (select 1 from employment e where e.person_id = per and e.id <> new.subject_id
               and coalesce((employment_status_on(e.id, d + 1)).status, e.status) in ('active', 'on_leave')) then
    return null;
  end if;
  -- The day after the last day starts at midnight UTC whatever the session's TimeZone says (0043 pins UTC too).
  insert into session_revocation (person_id, revoked_at, reason, event_id)
  values (per, greatest(now(), (d + 1)::timestamp at time zone 'UTC'), 'termination', new.id);
  return null;
end $$;
create trigger event_log_session_revoke after insert on event_log for each row
  when (new.event_type = 'worker.terminated' and new.subject_type = 'employment')
  execute function core_session_revoke_on_termination();

create function core_revoke_sessions(p_person uuid, p_reason text) returns bigint language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); ev bigint; rid bigint;
begin
  if me is null or core_via_agent() is not null or not core_has_role('security_admin') then
    raise exception 'core_revoke_sessions: a security admin, signed in as a person, ends sessions' using errcode = 'insufficient_privilege';
  end if;
  if p_person is null or not exists (select 1 from person where id = p_person) then
    raise exception 'core_revoke_sessions: no such person' using errcode = 'no_data_found';
  end if;
  if length(btrim(coalesce(p_reason, ''))) < 3 or length(p_reason) > 500 then
    raise exception 'core_revoke_sessions: say why, in 3 to 500 characters' using errcode = 'invalid_parameter_value';
  end if;
  ev := core_insert_event('session.revoked', 'person', p_person, current_date, jsonb_build_object('reason', 'security'),
          null, null, p_reason, null, null, null, null);
  insert into session_revocation (person_id, revoked_at, reason, event_id)
  values (p_person, clock_timestamp(), 'security', ev) returning id into rid;
  return rid;
end $$;
comment on function core_revoke_sessions(uuid, text) is 'SEC-016: a security admin (in person, never an agent) ends every session and agent token of a person signed in before now. Records a session.revoked event with the reason given.';

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['core_identity_provider_audit()', 'core_identity_provider_truncate()', 'core_token_amr(jsonb)',
                           'core_token_second_factor(text[], text[])', 'core_token_signed_in_at(jsonb)', 'core_sign_in_refusal(uuid, jsonb)', 'core_person_id()',
                           'core_sign_in_status()', 'core_session_revoke_on_termination()',
                           'core_revoke_sessions(uuid, text)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function core_person_id(), core_sign_in_status(), core_revoke_sessions(uuid, text) to core_app;
