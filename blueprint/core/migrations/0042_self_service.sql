-- HR-011: an employee's own page. They see their own record, change their own contact details and preferred name,
-- and change the account they are paid into through a guarded flow.
--
-- Before this migration a worker could call person_set_bank_account on themselves (employee_self holds bank write),
-- and the change took effect at once. Anyone with the person's session (a stolen session, an agent tool, someone at
-- an unlocked laptop) could redirect their pay, and nobody was told.
--
-- After it:
-- * me_overview(person default null) returns the signed-in person's own record. It covers each current job with its
--   manager, contact details, emergency contacts, time-off balances, the pay account (masked), any bank change
--   waiting for its code, and every open request with the person or role it waits on. A request for another
--   person's id returns null, the same answer as no record at all. There is no person argument anywhere else: the
--   person is always the one in the verified token claims (core_person_id).
-- * me_change_contact and me_change_preferred_name preview a field-by-field diff by default, and on submit call the
--   HR-024 setters (person_set_contact, person_set_names). That writes one person_detail event with the employee as
--   the actor, plus a history version. An agent may preview only. Contact changes are draft_only, and personal
--   information is human_only (security/autonomy). Submitting a contact change also needs a fresh sign-in (3 a day), and
--   person_set_contact now sends a notice to the old personal email or phone when either changes, so a swap made
--   with someone else's session reaches the real person.
-- * A person's own bank account changes only through the self-service flow:
--   1. me_bank_change previews the change by default: the effective date, the first pay period it applies to
--      (core_pay_period_from), and the old and new account, masked. The change starts 5 days from today at the
--      earliest and never inside a pay period already sent to payroll (core_bank_self_hold), so HR and the person can
--      act on the notices before pay moves.
--   2. Submitting needs a fresh sign-in. The token's auth_time (or its newest amr timestamp) must be under 10
--      minutes old (core_auth_fresh). These are claims the API layer verified, never something the caller sends.
--      Submitting stores a bank_change_request awaiting confirmation. It queues a one-time code to a second channel,
--      the person's phone or else personal email, and a notice to every contact detail the person had in the last
--      30 days, the replaced ones too, and always to the work email and the person's in-app messages. If the phone
--      or personal email changed in the last 30 days, self-service refuses and the person asks HR. Only the code's hash is kept; it
--      expires after 30 minutes. Per person and rolling day there are at most 3 requests and 5 wrong codes across
--      them, so a new request never buys new guesses.
--   3. me_bank_change_confirm with the code applies the change. The account before it is closed the day before
--      (its range ends; it is never overwritten), the person_detail event names the employee, and a second notice
--      goes to the same contacts. me_bank_change_cancel withdraws a request.
--   person_set_bank_account now refuses the signed-in person's own account and names the self-service page.
--   For anyone else's account (the HR administrator) it works as before, and also queues the notice. An agent session
--   is refused at every step and told where the person does it.
-- * person_cancel_bank_change, like the set, refuses the caller's own account (HR cancels it).
-- * me_overview lists only processes the person is involved in (core_bp_involved), and an emergency contact's phone
--   only where the reader may see that person's contact details.
-- * Codes and notices go to the outbox. A security invoker trigger (core_outbox_topic_guard) refuses notify and notify.*
--   and non-canonical topics from anyone but the owner, so only these functions queue messages to people.
-- * person_set_contact on one's own record (as me_change_contact uses it) needs a fresh sign-in, refuses an agent
--   and allows 3 changes a rolling day. core_app cannot read the outbox (0008, row security with no policy), so a
--   session never sees a code. The sender delivers them; this blueprint has no sender yet.
-- * Pay periods are calendar months until a pay calendar exists. The first period is the one that holds the effective
--   date. If payroll_export shows that period was already sent to payroll, it is the next period not yet sent.

-- ---------------------------------------------------------------------------------------------------------------
-- Helpers.

-- True when the signed-in person proved who they are within p_max. Reads the token's auth_time, or the newest
-- timestamp in amr (Supabase), from the verified claims; a token with neither is not fresh.
create function core_auth_fresh(p_max interval default interval '10 minutes') returns boolean language sql stable as $$
  with c as (select nullif(current_setting('request.jwt.claims', true), '')::jsonb as j),
  t as (select greatest(
          case when jsonb_typeof(j -> 'auth_time') = 'number' then (j ->> 'auth_time')::numeric end,
          (select max((a ->> 'timestamp')::numeric) from jsonb_array_elements(
             case when jsonb_typeof(j -> 'amr') = 'array' then j -> 'amr' else '[]'::jsonb end) a
           where jsonb_typeof(a -> 'timestamp') = 'number')) as at
        from c)
  select coalesce(to_timestamp(at) between now() - p_max and now() + interval '1 minute', false) from t
$$;
comment on function core_auth_fresh(interval) is 'HR-011: true when the verified token says the person signed in (auth_time, or the newest amr timestamp) within p_max. Never a flag the caller sets.';

-- The first pay period a change from p_from reaches: the calendar month holding p_from, or the first later month
-- not yet exported to payroll.
create function core_pay_period_from(p_from date) returns daterange language plpgsql stable security definer as $$
declare m date := date_trunc('month', p_from)::date;
begin
  for i in 1..24 loop
    if not exists (select 1 from payroll_export pe where pe.period && daterange(m, (m + interval '1 month')::date)) then
      return daterange(m, (m + interval '1 month')::date);
    end if;
    m := (m + interval '1 month')::date;
  end loop;
  raise exception 'core_pay_period_from: no open pay period in the 24 months from %', p_from using errcode = 'data_exception';
end $$;
comment on function core_pay_period_from(date) is 'HR-011: the first pay period (a calendar month until a pay calendar exists) a change effective on p_from reaches, skipping periods already in payroll_export.';

-- The last characters of an account number, for showing and for notices.
create function core_mask_account(p_iban text, p_account_no text) returns text language sql immutable as $$
  select case when coalesce(p_iban, p_account_no) is null then null
              else '•••• ' || right(regexp_replace(coalesce(p_iban, p_account_no), '\s', '', 'g'), 4) end
$$;

-- Every contact value (personal email, phone) the person has had in the last 30 days, current ones first.
create function core_recent_contacts(p_person uuid) returns table (channel text, address text)
language sql stable security definer as $$
  with v as (
    select 'personal_email' as channel, c.personal_email as address, 0 as o from person_contact c where c.person_id = p_person
    union all select 'phone', c.phone, 0 from person_contact c where c.person_id = p_person
    union all select 'personal_email', h.data ->> 'personal_email', 1 from person_contact_history h
     where h.person_id = p_person and h.data is not null and upper(h.recorded_during) > now() - interval '30 days'
    union all select 'phone', h.data ->> 'phone', 1 from person_contact_history h
     where h.person_id = p_person and h.data is not null and upper(h.recorded_during) > now() - interval '30 days')
  select channel, address from v where nullif(address, '') is not null group by channel, address order by min(o), channel, address
$$;

-- Whether the person's phone or personal email changed since p_since: a version that set, changed or removed it,
-- made by a person. A load's first contact row (no person behind its event) does not count.
create function core_contact_changed_since(p_person uuid, p_channel text, p_since timestamptz) returns boolean
language sql stable security definer as $$
  select exists (
    select 1 from person_contact_history h join event_log e on e.id = h.event_id
    where h.person_id = p_person and lower(h.recorded_during) > p_since
      and (h.change <> 'insert' or e.actor_person_id is not null)
      and (h.data ->> p_channel) is distinct from (select h0.data ->> p_channel from person_contact_history h0
                                                   where h0.person_id = p_person and h0.row_key = h.row_key and h0.id < h.id
                                                   order by h0.id desc limit 1))
$$;

-- Queue a notice that the person's pay account changed, or is about to, to every recent personal contact and
-- always also to the work email and the person's in-app messages, which the person cannot change themselves.
create function core_bank_notice(p_person uuid, p_what text, p_payload jsonb) returns int
language plpgsql volatile security definer as $$
declare n int;
begin
  insert into outbox (topic, subject_id, payload)
  select 'notify.bank_change.notice', p_person,
         p_payload || jsonb_build_object('what', p_what, 'channel', r.channel, 'to', r.address,
                                         'text', 'Your pay account ' || p_what || '. If this was not you, contact HR now.')
  from (select c.channel, c.address from core_recent_contacts(p_person) c
        union all select 'work_email', p.work_email from person p where p.id = p_person and nullif(p.work_email, '') is not null
        union all select 'app', p_person::text) r;
  get diagnostics n = row_count;
  return n;
end $$;

-- Messages to people (codes and notices) are queued only by the owner's functions below. This trigger is security
-- invoker, so inside those (security definer) functions it sees the owner and lets the row through; a signed-in
-- session, an agent or a service account inserting directly is refused a notify.* topic, and every topic they queue
-- must be in the canonical form (lower case, dotted), so 'NOTIFY.x' or ' notify.x' cannot slip past a sender's
-- routing. One-role policies and core_service_access stay as they are.
create function core_outbox_topic_guard() returns trigger language plpgsql
set search_path = pg_catalog, pg_temp as $$
begin
  -- Qualified, with the search path pinned: an invoker function would otherwise resolve pg_class or an operator
  -- through a session's own temporary objects.
  if pg_catalog.pg_has_role(current_user, (select c.relowner from pg_catalog.pg_class c where c.oid = tg_relid), 'usage') then
    return new;
  end if;
  if new.topic is null or new.topic !~ '^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$' then
    raise exception 'outbox: topic % is not in the form area.event (lower case, dotted)', quote_literal(new.topic)
      using errcode = 'check_violation';
  end if;
  -- notify and notify.* are messages to people. The act engine queues its bare 'notify' as the owner (it writes
  -- command events, which a core_app session cannot), so a session never needs either.
  if new.topic ~ '^notify(\.|$)' then
    raise exception 'outbox: % is a message to a person; only the core''s own functions queue those', new.topic
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger outbox_topic_guard before insert on outbox for each row execute function core_outbox_topic_guard();

-- ---------------------------------------------------------------------------------------------------------------
-- Bank changes. The checks every bank command makes, now naming the page an agent or the person is sent to.
create or replace function core_bank_writer(p_person uuid, p_from date, p_what text) returns void language plpgsql stable
security definer as $$
begin
  perform core_detail_writer(p_person, 'bank', p_what);
  if core_via_agent() is not null then
    raise exception '%: an agent session cannot change bank details; the person does it themselves on the self-service page (/me/bank)', p_what
      using errcode = 'insufficient_privilege';
  end if;
  if p_from is null or p_from < current_date then
    raise exception '%: the change starts today or later', p_what using errcode = 'invalid_parameter_value';
  end if;
end $$;

-- Apply an account change from p_from. The callers check who may.
create function core_bank_apply(p_person uuid, p_iban text, p_sort_code text, p_account_no text, p_from date, p_what text)
returns bigint language plpgsql volatile security definer as $$
declare ev bigint; old text;
begin
  if exists (select 1 from person_bank_account where person_id = p_person and lower(valid_during) >= p_from) then
    raise exception '%: a change from % or later is already set; cancel it first', p_what, p_from
      using errcode = 'invalid_parameter_value';
  end if;
  select core_mask_account(iban, account_no) into old from person_bank_account where person_id = p_person and valid_during @> p_from;
  update person_bank_account set valid_during = daterange(lower(valid_during), p_from)
  where person_id = p_person and valid_during @> p_from;
  insert into person_bank_account (person_id, iban, sort_code, account_no, valid_during)
  values (p_person, p_iban, p_sort_code, p_account_no, daterange(p_from, null))
  returning event_id into ev;
  perform core_bank_notice(p_person, 'changes from ' || p_from,
    jsonb_build_object('effective_from', p_from, 'old_account', old, 'new_account', core_mask_account(p_iban, p_account_no),
                       'first_pay_period', core_pay_period_from(p_from)::text, 'event_id', ev));
  return ev;
end $$;

-- 0040's command, for an HR administrator on someone else's account. A person's own account goes through
-- me_bank_change.
create or replace function person_set_bank_account(p_person uuid, p_iban text, p_sort_code text, p_account_no text,
                                                   p_from date default null)
returns bigint language plpgsql volatile security definer as $$
begin
  p_from := coalesce(p_from, current_date);       -- today in UTC: the function pins its timezone
  perform core_bank_writer(p_person, p_from, 'person_set_bank_account');
  if p_person = core_person_id() then
    raise exception 'person_set_bank_account: your own pay account changes on the self-service page (/me/bank), with a fresh sign-in and a confirmation code'
      using errcode = 'insufficient_privilege';
  end if;
  return core_bank_apply(p_person, p_iban, p_sort_code, p_account_no, p_from, 'person_set_bank_account');
end $$;
-- 0040's cancel, for an HR administrator on someone else's account: a person's own planned change (perhaps one they
-- did not make) is taken back by HR, after they call; it is not one click away for whoever holds their session.
create or replace function person_cancel_bank_change(p_person uuid, p_from date default null)
returns int language plpgsql volatile security definer as $$
declare n int; prev uuid; first_removed date;
begin
  p_from := coalesce(p_from, current_date);
  perform core_bank_writer(p_person, p_from, 'person_cancel_bank_change');
  if p_person = core_person_id() then
    raise exception 'person_cancel_bank_change: a change to your own pay account is cancelled by HR; call them (a change still waiting for its code is cancelled on /me/bank)'
      using errcode = 'insufficient_privilege';
  end if;
  select min(lower(valid_during)) into first_removed from person_bank_account
  where person_id = p_person and lower(valid_during) >= p_from;
  delete from person_bank_account where person_id = p_person and lower(valid_during) >= p_from;
  get diagnostics n = row_count;
  if n = 0 then
    raise exception 'person_cancel_bank_change: no account starts on % or later', p_from using errcode = 'invalid_parameter_value';
  end if;
  select id into prev from person_bank_account where person_id = p_person and upper(valid_during) = first_removed
  order by lower(valid_during) desc limit 1;
  if prev is not null then
    update person_bank_account set valid_during = daterange(lower(valid_during), null) where id = prev;
  end if;
  return n;
end $$;

comment on function person_set_bank_account(uuid, text, text, text, date) is
  'SEC-030/HR-011: set another person''s pay account from a date (an HR administrator). Needs the bank write grant; refuses agent sessions (SEC-002) and the person''s own account (me_bank_change). Writes a person_detail event, a history version and a notice to the person''s recent contacts.';

create table bank_change_request (
  id uuid primary key default gen_random_uuid(),
  person_id uuid not null references person,
  iban text, sort_code text, account_no text,
  effective_from date not null,
  first_pay_period daterange not null,
  channel text not null check (channel in ('phone', 'personal_email')),
  code_hash text not null,
  attempts int not null default 0,
  expires_at timestamptz not null,
  status text not null default 'awaiting_code'
    check (status in ('awaiting_code', 'confirmed', 'cancelled', 'expired', 'locked')),
  requested_event_id bigint not null references event_log,
  applied_event_id bigint references event_log,
  created_at timestamptz not null default now(),
  closed_at timestamptz,
  check (iban is not null or account_no is not null),
  check ((status = 'confirmed') = (applied_event_id is not null)));
create unique index bank_change_request_one_open on bank_change_request (person_id) where status = 'awaiting_code';
comment on table bank_change_request is 'A person''s own pay account change waiting for its second-channel code (owner: HR; class: bank). HR-011; written only by the me_bank_change functions.';
comment on column bank_change_request.id is 'Row id; the person confirms this request.';
comment on column bank_change_request.person_id is 'The person whose pay account changes (always the one who asked).';
comment on column bank_change_request.iban is 'New IBAN, when the bank uses one.';
comment on column bank_change_request.sort_code is 'New routing code, when used.';
comment on column bank_change_request.account_no is 'New account number, when there is no IBAN.';
comment on column bank_change_request.effective_from is 'First day pay goes to the new account.';
comment on column bank_change_request.first_pay_period is 'The first pay period the change applies to, as shown to the person.';
comment on column bank_change_request.channel is 'Where the code was sent: phone or personal_email.';
comment on column bank_change_request.code_hash is 'SHA-256 of the request id and the code; the code itself is never stored.';
comment on column bank_change_request.attempts is 'Wrong codes entered; 5 locks the request.';
comment on column bank_change_request.expires_at is 'When the code stops working (30 minutes after the request).';
comment on column bank_change_request.status is 'awaiting_code, confirmed, cancelled, expired or locked.';
comment on column bank_change_request.requested_event_id is 'The person.bank_change_requested event.';
comment on column bank_change_request.applied_event_id is 'The person_detail event that changed the account, once confirmed.';
comment on column bank_change_request.created_at is 'When the person asked (server time).';
comment on column bank_change_request.closed_at is 'When it was confirmed, cancelled, expired or locked.';
alter table bank_change_request enable row level security;
alter table bank_change_request force row level security;
create policy bank_change_request_read on bank_change_request for select to core_app using (core_can_read(person_id, 'bank'));
grant select (id, person_id, iban, sort_code, account_no, effective_from, first_pay_period, channel, attempts, expires_at,
              status, requested_event_id, applied_event_id, created_at, closed_at) on bank_change_request to core_app;
insert into sensitivity_register (table_name, class, person_column) values ('bank_change_request', 'bank', 'person_id');

-- The signed-in person, or a refusal: no one signed in, or an agent where the step is the person's own.
create function core_me(p_what text, p_agent_ok boolean) returns uuid language plpgsql stable security definer as $$
declare me uuid := core_person_id();
begin
  if me is null then
    raise exception '%: no signed-in person', p_what using errcode = 'insufficient_privilege';
  end if;
  if not p_agent_ok and core_via_agent() is not null then
    raise exception '%: an agent session cannot change bank details; the person does it themselves on the self-service page (/me/bank)', p_what
      using errcode = 'insufficient_privilege';
  end if;
  return me;
end $$;

-- Wrong codes the person entered in the last day, across all their requests.
create function core_bank_wrong_codes(p_person uuid) returns int language sql stable security definer as $$
  select coalesce(sum(attempts), 0)::int from bank_change_request where person_id = p_person and created_at > now() - interval '1 day'
$$;

-- Close requests whose code has run out, so a new one can be made.
create function core_bank_requests_expire(p_person uuid) returns void language sql volatile security definer as $$
  update bank_change_request set status = 'expired', closed_at = now()
  where person_id = p_person and status = 'awaiting_code' and expires_at <= now()
$$;

-- Why a pay account change the person makes themselves cannot start on p_from, or null. It starts no earlier than
-- 5 days from today, so HR and the person have time to act on the notices before pay moves, and never where a pay
-- period it would reach (the one holding p_from or any later one) was already sent to payroll. Today is the UTC date
-- (the bank functions pin timezone), so a session's TimeZone cannot shorten the hold. (SEC-046 adds the same hold
-- to the HR path.)
create function core_bank_self_hold(p_from date) returns text language sql stable security definer as $$
  select case
    when p_from < current_date + 5 then
      'a change you make yourself starts 5 days from today at the earliest (' || (current_date + 5) || ')'
    when exists (select 1 from payroll_export pe
                 where pe.period && daterange(date_trunc('month', p_from)::date, null)) then
      'a pay period from ' || p_from || ' on was already sent to payroll; choose a date after the last period sent'
  end
$$;

-- Whether the person's own phone or personal email changed in the last 30 days. Every message about a self-service
-- bank change goes to those channels too, so a recent change sends the person to HR instead.
create function core_contact_recently_changed(p_person uuid) returns boolean language sql stable security definer as $$
  select core_contact_changed_since(p_person, 'phone', now() - interval '30 days')
      or core_contact_changed_since(p_person, 'personal_email', now() - interval '30 days')
$$;

create function me_bank_change(p_iban text, p_sort_code text, p_account_no text, p_from date default null,
                               p_dry_run boolean default true)
returns jsonb language plpgsql volatile security definer as $$
declare
  me uuid := core_me('me_bank_change', false);
  period daterange;
  cur text;
  ch record;
  req uuid := gen_random_uuid();
  code text;
  ev bigint;
  exp timestamptz := now() + interval '30 minutes';
  hold text;
  recent boolean;
begin
  p_from := coalesce(p_from, current_date + 5);
  perform core_bank_writer(me, p_from, 'me_bank_change');
  hold := core_bank_self_hold(p_from);
  if hold is not null then
    raise exception 'me_bank_change: %', hold using errcode = 'invalid_parameter_value';
  end if;
  p_iban := nullif(btrim(p_iban), ''); p_sort_code := nullif(btrim(p_sort_code), ''); p_account_no := nullif(btrim(p_account_no), '');
  if p_iban is null and p_account_no is null then
    raise exception 'me_bank_change: give an IBAN or an account number' using errcode = 'invalid_parameter_value';
  end if;
  if exists (select 1 from person_bank_account where person_id = me and lower(valid_during) >= p_from) then
    raise exception 'me_bank_change: a change from % or later is already set; ask HR to cancel it first', p_from
      using errcode = 'invalid_parameter_value';
  end if;
  period := core_pay_period_from(p_from);
  select core_mask_account(iban, account_no) into cur from person_bank_account where person_id = me and valid_during @> p_from;
  -- The code goes to the phone, else the personal email. If either changed in the last 30 days (as it would after a
  -- stolen session swapped them), self-service stops and the person asks HR: the code and the notices would reach
  -- whoever made that change.
  recent := core_contact_recently_changed(me);
  select x.channel, x.address into ch
  from (values ('phone', (select phone from person_contact where person_id = me)),
               ('personal_email', (select personal_email from person_contact where person_id = me))) x (channel, address)
  where nullif(x.address, '') is not null and not recent
  order by x.channel = 'phone' desc limit 1;
  if p_dry_run then
    return jsonb_build_object('dry_run', true, 'effective_from', p_from, 'earliest_from', current_date + 5,
      'first_pay_period', period::text, 'first_pay_period_start', lower(period), 'first_pay_period_end', upper(period) - 1,
      'current_account', cur, 'new_account', core_mask_account(p_iban, p_account_no),
      'code_channel', ch.channel, 'contact_recently_changed', recent,
      'needs', case when ch.channel is null then jsonb_build_array('HR to make this change: your phone or personal email changed in the last 30 days, or we have neither')
                    else jsonb_build_array('a sign-in in the last 10 minutes', 'the code we send to your ' || replace(ch.channel, '_', ' ')) end);
  end if;
  if not core_auth_fresh() then
    raise exception 'me_bank_change: sign in again to change your pay account (a sign-in in the last 10 minutes is needed)'
      using errcode = 'insufficient_privilege';
  end if;
  -- Per person, per rolling day: at most 3 requests and 5 wrong codes across all of them, so a new request never
  -- buys new guesses and nobody's contacts are flooded with notices.
  if (select count(*) from bank_change_request where person_id = me and created_at > now() - interval '1 day') >= 3 then
    raise exception 'me_bank_change: three changes were asked for in the last day; try again tomorrow or ask HR'
      using errcode = 'insufficient_privilege';
  end if;
  if core_bank_wrong_codes(me) >= 5 then
    raise exception 'me_bank_change: too many wrong codes in the last day; try again tomorrow or ask HR'
      using errcode = 'insufficient_privilege';
  end if;
  if recent then
    raise exception 'me_bank_change: your phone or personal email changed in the last 30 days; ask HR to change your pay account'
      using errcode = 'insufficient_privilege';
  end if;
  if ch.channel is null then
    raise exception 'me_bank_change: we have no phone or personal email to send your code to; ask HR to change your pay account'
      using errcode = 'invalid_parameter_value';
  end if;
  perform core_bank_requests_expire(me);
  update bank_change_request set status = 'cancelled', closed_at = now() where person_id = me and status = 'awaiting_code';
  code := lpad(((('x' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 8))::bit(32)::bigint) % 1000000)::text, 6, '0');
  ev := core_append_event('person.bank_change_requested', 'person', me, p_from,
          jsonb_build_object('request_id', req, 'effective_from', p_from, 'first_pay_period', period::text,
                             'new_account', core_mask_account(p_iban, p_account_no), 'code_channel', ch.channel));
  insert into bank_change_request (id, person_id, iban, sort_code, account_no, effective_from, first_pay_period, channel,
                                   code_hash, expires_at, requested_event_id)
  values (req, me, p_iban, p_sort_code, p_account_no, p_from, period, ch.channel,
          encode(sha256(convert_to(req::text || ':' || code, 'UTF8')), 'hex'), exp, ev);
  insert into outbox (topic, event_id, subject_id, payload)
  values ('notify.bank_change.code', ev, me, jsonb_build_object('channel', ch.channel, 'to', ch.address, 'code', code,
          'expires_at', exp, 'text', 'Your code to confirm your new pay account is ' || code || '. It works for 30 minutes.'));
  perform core_bank_notice(me, 'change was asked for, from ' || p_from,
    jsonb_build_object('request_id', req, 'effective_from', p_from, 'old_account', cur,
                       'new_account', core_mask_account(p_iban, p_account_no), 'first_pay_period', period::text));
  return jsonb_build_object('dry_run', false, 'request_id', req, 'status', 'awaiting_code', 'effective_from', p_from,
    'first_pay_period', period::text, 'first_pay_period_start', lower(period), 'first_pay_period_end', upper(period) - 1,
    'code_channel', ch.channel, 'expires_at', exp, 'event_id', ev);
end $$;
comment on function me_bank_change(text, text, text, date, boolean) is 'HR-011: the signed-in person asks to change their own pay account. Dry run (default) shows the date, first pay period and masked accounts. Submit needs a sign-in in the last 10 minutes, stores the request, starts 5 days from today at the earliest and outside exported pay periods; refused if the phone or personal email changed in 30 days; queues a code to the phone or personal email and a notice to recent contacts, the work email and in-app messages. Never an agent.';

create function me_bank_change_confirm(p_request uuid, p_code text) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := core_me('me_bank_change_confirm', false); r bank_change_request; ev bigint; wrong int; hold text; period daterange;
begin
  perform core_bank_requests_expire(me);
  select * into r from bank_change_request where id = p_request and person_id = me for update;
  if not found then
    return jsonb_build_object('ok', false, 'request_id', p_request, 'status', 'not_found', 'reason', 'No such change.');
  end if;
  -- Every outcome but success is returned, not raised, so the expiry, the counted try or the lock is kept.
  if r.status <> 'awaiting_code' then
    return jsonb_build_object('ok', false, 'request_id', r.id, 'status', r.status,
      'reason', 'This change is ' || replace(r.status, '_', ' ') || '; ask for it again.');
  end if;
  if r.code_hash <> encode(sha256(convert_to(r.id::text || ':' || coalesce(btrim(p_code), ''), 'UTF8')), 'hex') then
    wrong := core_bank_wrong_codes(me) + 1;              -- counted per person, across requests
    update bank_change_request set attempts = attempts + 1,
           status = case when wrong >= 5 then 'locked' else status end,
           closed_at = case when wrong >= 5 then now() end
    where id = r.id;
    return jsonb_build_object('ok', false, 'request_id', r.id,
      'status', case when wrong >= 5 then 'locked' else 'awaiting_code' end, 'tries_left', greatest(0, 5 - wrong),
      'reason', case when wrong >= 5 then 'Too many wrong codes. The change is locked; try again tomorrow or ask HR.'
                     else 'That code is not right.' end);
  end if;
  -- The hold and the contact rule are checked again: a day may have passed, a period been exported, or a contact
  -- changed since the request.
  perform core_bank_writer(me, r.effective_from, 'me_bank_change_confirm');   -- the bank write grant, again
  hold := core_bank_self_hold(r.effective_from);
  if hold is not null or core_contact_recently_changed(me) then
    update bank_change_request set status = 'expired', closed_at = now() where id = r.id;
    return jsonb_build_object('ok', false, 'request_id', r.id, 'status', 'expired',
      'reason', coalesce('This change can no longer start then: ' || hold || '. Ask for it again.',
                         'Your phone or personal email changed since you asked; ask HR to change your pay account.'));
  end if;
  period := core_pay_period_from(r.effective_from);
  ev := core_bank_apply(me, r.iban, r.sort_code, r.account_no, r.effective_from, 'me_bank_change_confirm');
  update bank_change_request set status = 'confirmed', applied_event_id = ev, closed_at = now(), first_pay_period = period where id = r.id;
  return jsonb_build_object('ok', true, 'request_id', r.id, 'status', 'confirmed', 'event_id', ev,
    'effective_from', r.effective_from, 'first_pay_period', period::text);
end $$;
comment on function me_bank_change_confirm(uuid, text) is 'HR-011: apply the signed-in person''s own bank change with the code sent to their second channel. A wrong code is counted (5 lock the request); the right one closes the old account the day before and writes the person_detail event. Never an agent.';

create function me_bank_change_cancel(p_request uuid) returns jsonb language plpgsql volatile security definer as $$
declare me uuid := core_me('me_bank_change_cancel', false); ev bigint;
begin
  update bank_change_request set status = 'cancelled', closed_at = now()
  where id = p_request and person_id = me and status = 'awaiting_code';
  if not found then
    raise exception 'me_bank_change_cancel: no request waiting for its code' using errcode = 'no_data_found';
  end if;
  ev := core_append_event('person.bank_change_cancelled', 'person', me, current_date, jsonb_build_object('request_id', p_request));
  return jsonb_build_object('request_id', p_request, 'status', 'cancelled', 'event_id', ev);
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Contact details and preferred name.
-- 0022's person_set_contact, now telling the old personal email and phone when either is changed or removed, so a
-- contact swap made with someone else's session reaches the real person before any bank code could.
-- A person's own phone and email receive bank codes and notices: changing them (directly or by restoring an earlier
-- value) needs a fresh sign-in, never an agent (hr/change_contact_information is draft_only), and at most 3 changes
-- a rolling day, so the notices cannot be turned into a stream of messages to a chosen number. The lock makes the
-- count and the change one step, so concurrent sessions cannot both pass at 2.
create function core_contact_self_check(p_person uuid, p_what text) returns void language plpgsql volatile security definer as $$
begin
  if p_person is distinct from core_person_id() then return; end if;
  -- The person's contact row, locked for update (core_app cannot take that lock itself); a person with no row yet
  -- has no history to count past, and two first inserts collide on the key.
  perform 1 from person_contact where person_id = p_person for update;
  if core_via_agent() is not null then
    raise exception '%: hr/change_contact_information is draft_only; the person saves it themselves (/me)', p_what
      using errcode = 'insufficient_privilege';
  end if;
  if not core_auth_fresh() then
    raise exception '%: sign in again to change your contact details (a sign-in in the last 10 minutes is needed)', p_what
      using errcode = 'insufficient_privilege';
  end if;
  if (select count(distinct h.event_id) from person_contact_history h join event_log e on e.id = h.event_id
      where h.person_id = p_person and e.actor_person_id = p_person and lower(h.recorded_during) > now() - interval '1 day') >= 3 then
    raise exception '%: your contact details were changed three times in the last day; try again tomorrow or ask HR', p_what
      using errcode = 'insufficient_privilege';
  end if;
end $$;

-- A notice to each old personal email or phone that a change replaced or removed.
create function core_contact_notices(p_person uuid, p_old person_contact, p_event bigint) returns void
language plpgsql volatile security definer as $$
declare cur person_contact;
begin
  select * into cur from person_contact where person_id = p_person;
  insert into outbox (topic, subject_id, payload)
  select 'notify.contact_change.notice', p_person,
         jsonb_build_object('channel', x.channel, 'to', x.old_value, 'event_id', p_event, 'field', x.channel,
                            'text', 'Your ' || replace(x.channel, '_', ' ') || ' on record was changed. If this was not you, contact HR now.')
  from (values ('personal_email', p_old.personal_email, cur.personal_email), ('phone', p_old.phone, cur.phone)) x (channel, old_value, new_value)
  where nullif(x.old_value, '') is not null and x.old_value is distinct from x.new_value;
end $$;

create or replace function person_set_contact(p_person uuid, p_home_address jsonb, p_personal_email text, p_phone text)
returns bigint language plpgsql volatile security definer as $$
declare old person_contact; ev bigint;
begin
  perform core_detail_writer(p_person, 'contact', 'person_set_contact');
  perform core_contact_self_check(p_person, 'person_set_contact');
  select * into old from person_contact where person_id = p_person;
  update person_contact set home_address = p_home_address, personal_email = p_personal_email, phone = p_phone
  where person_id = p_person;
  if not found then
    insert into person_contact (person_id, home_address, personal_email, phone)
    values (p_person, p_home_address, p_personal_email, p_phone);
  end if;
  ev := (select event_id from person_contact where person_id = p_person);
  perform core_contact_notices(p_person, old, ev);
  return ev;
end $$;

-- Restoring an earlier contact value is a contact change too: the same own-record rules and the same notices. The
-- 0022 function keeps its checks and does the work; it is no longer callable by the app directly.
alter function person_detail_restore(bigint) rename to core_detail_restore_any;
revoke execute on function core_detail_restore_any(bigint) from public, core_app;
create function person_detail_restore(p_event bigint) returns bigint language plpgsql volatile security definer as $$
declare pid uuid; contact boolean := false; old person_contact; ev bigint;
begin
  select e.subject_id, e.payload ->> 'table' = 'person_contact' into pid, contact
  from event_log e where e.id = p_event and e.event_type = 'person.detail.changed';
  if coalesce(contact, false) then
    perform core_contact_self_check(pid, 'person_detail_restore');
    select * into old from person_contact where person_id = pid;
  end if;
  ev := core_detail_restore_any(p_event);
  if coalesce(contact, false) and ev is not null then
    perform core_contact_notices(pid, old, ev);
  end if;
  return ev;
end $$;
comment on function person_detail_restore(bigint) is 'HR-024: put back the values from just before a person_detail event, as a new event that rescinds it (core_detail_restore_any). For contact details, HR-011''s own-record rules and change notices apply as in person_set_contact.';

create function me_change_contact(p_home_address jsonb default null, p_personal_email text default null,
                                  p_phone text default null, p_dry_run boolean default true)
returns jsonb language plpgsql volatile security definer as $$
declare me uuid := core_me('me_change_contact', true); c person_contact; diff jsonb := '[]'; a jsonb; e text; ph text; ev bigint;
begin
  select * into c from person_contact where person_id = me;
  -- A value not passed is kept; '' clears it.
  a := case when p_home_address is null then c.home_address when p_home_address = '{}'::jsonb then null else p_home_address end;
  e := case when p_personal_email is null then c.personal_email else nullif(btrim(p_personal_email), '') end;
  ph := case when p_phone is null then c.phone else nullif(btrim(p_phone), '') end;
  if e is not null and e !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' then
    raise exception 'me_change_contact: % is not an email address', e using errcode = 'invalid_parameter_value';
  end if;
  if ph is not null and ph !~ '^\+?[0-9 ()-]{6,20}$' then
    raise exception 'me_change_contact: % is not a phone number', ph using errcode = 'invalid_parameter_value';
  end if;
  if a is distinct from c.home_address then diff := diff || jsonb_build_object('field', 'home_address', 'before', c.home_address, 'after', a); end if;
  if e is distinct from c.personal_email then diff := diff || jsonb_build_object('field', 'personal_email', 'before', c.personal_email, 'after', e); end if;
  if ph is distinct from c.phone then diff := diff || jsonb_build_object('field', 'phone', 'before', c.phone, 'after', ph); end if;
  if p_dry_run or jsonb_array_length(diff) = 0 then
    return jsonb_build_object('dry_run', p_dry_run, 'changes', diff, 'nothing_to_change', jsonb_array_length(diff) = 0);
  end if;
  if core_via_agent() is not null then
    raise exception 'me_change_contact: hr/change_contact_information is draft_only; an agent may preview, and the person submits it themselves (/me)'
      using errcode = 'insufficient_privilege';
  end if;
  -- The phone and email receive bank codes and notices, so changing them needs the same fresh sign-in.
  if not core_auth_fresh() then
    raise exception 'me_change_contact: sign in again to change your contact details (a sign-in in the last 10 minutes is needed)'
      using errcode = 'insufficient_privilege';
  end if;
  ev := person_set_contact(me, a, e, ph);
  return jsonb_build_object('dry_run', false, 'changes', diff, 'event_id', ev);
end $$;
comment on function me_change_contact(jsonb, text, text, boolean) is 'HR-011: the signed-in person changes their own address, personal email or phone. Dry run (default) returns the field diff; submit writes one person_detail event with the person as actor (person_set_contact). Agents preview only.';

create function me_change_preferred_name(p_preferred_name text, p_dry_run boolean default true)
returns jsonb language plpgsql volatile security definer as $$
declare me uuid := core_me('me_change_preferred_name', true); before text; n text := nullif(btrim(p_preferred_name), ''); ev bigint;
begin
  select preferred_name into before from person where id = me;
  if n is null or length(n) > 120 then
    raise exception 'me_change_preferred_name: a preferred name is 1 to 120 characters' using errcode = 'invalid_parameter_value';
  end if;
  if p_dry_run or n = before then
    return jsonb_build_object('dry_run', p_dry_run, 'nothing_to_change', n = before,
      'changes', case when n = before then '[]'::jsonb else jsonb_build_array(jsonb_build_object('field', 'preferred_name', 'before', before, 'after', n)) end);
  end if;
  if core_via_agent() is not null then
    raise exception 'me_change_preferred_name: hr/change_personal_information is human_only; the person changes it themselves (/me)'
      using errcode = 'insufficient_privilege';
  end if;
  -- Self may change only the preferred name (employee_self reads internal data, so person_set_names would refuse).
  -- The person_detail trigger writes the event, with the person as actor, and the history version.
  update person set preferred_name = n where id = me;
  ev := (select event_id from person where id = me);
  return jsonb_build_object('dry_run', false, 'event_id', ev,
    'changes', jsonb_build_array(jsonb_build_object('field', 'preferred_name', 'before', before, 'after', n)));
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The page's data.
create function me_overview(p_person uuid default null) returns jsonb language plpgsql stable security definer as $$
declare me uuid := core_person_id();
begin
  if me is null or (p_person is not null and p_person <> me) then
    return null;                                   -- someone else's id answers like no record
  end if;
  return (select jsonb_build_object(
    'person_id', p.id, 'public_id', p.public_id, 'preferred_name', p.preferred_name,
    'jobs', (select coalesce(jsonb_agg(jsonb_build_object(
               'employment_id', w.id, 'worker_number', w.worker_number, 'status', w.status, 'primary', w.is_primary,
               'hire_date', w.hire_date, 'job_title', jp.title, 'position', pos.public_id, 'org', o.name, 'fte', w.fte,
               'manager', mp.preferred_name) order by w.is_primary desc, w.hire_date), '[]')
             from worker_current w
             left join job_profile jp on jp.id = w.job_profile_id
             left join position pos on pos.id = w.position_id
             left join org_unit o on o.id = w.supervisory_org_id
             left join employment me2 on me2.id = w.manager_employment_id
             left join person mp on mp.id = me2.person_id
             where w.person_id = p.id and w.status in ('active', 'on_leave')),
    'contact', (select jsonb_build_object('home_address', c.home_address, 'personal_email', c.personal_email, 'phone', c.phone)
                from person_contact c where c.person_id = p.id),
    'emergency_contacts', (select coalesce(jsonb_agg(jsonb_build_object('name', rp.preferred_name,
                                                     'phone', case when core_can_read(rp.id, 'contact') then rc.phone end)
                                                     order by rp.preferred_name), '[]')
                           from person_relationship r join person rp on rp.id = r.related_person_id
                           left join person_contact rc on rc.person_id = rp.id
                           where r.person_id = p.id and r.rel_type = 'emergency_contact' and r.valid_during @> current_date),
    'time_off', (select coalesce(jsonb_agg(jsonb_build_object('plan', lp.code, 'name', lp.name,
                                                              'balance', leave_balance_of(e.id, lp.code)) order by lp.code), '[]')
                 from employment e cross join leave_plan lp
                 where e.person_id = p.id and e.is_primary and e.status in ('active', 'on_leave')
                   and lp.active and lp.entitlement_days > 0),
    'pay_account', (select jsonb_build_object('account', core_mask_account(b.iban, b.account_no), 'from', lower(b.valid_during))
                    from person_bank_account b where b.person_id = p.id and b.valid_during @> current_date),
    'pay_account_changes', (select coalesce(jsonb_agg(jsonb_build_object('account', core_mask_account(b.iban, b.account_no),
                                              'from', lower(b.valid_during), 'first_pay_period', core_pay_period_from(lower(b.valid_during))::text)
                                            order by lower(b.valid_during)), '[]')
                            from person_bank_account b where b.person_id = p.id and lower(b.valid_during) > current_date),
    'bank_change_request', (select jsonb_build_object('request_id', q.id, 'account', core_mask_account(q.iban, q.account_no),
                                     'effective_from', q.effective_from, 'first_pay_period', q.first_pay_period::text,
                                     'code_channel', q.channel, 'expires_at', q.expires_at)
                            from bank_change_request q where q.person_id = p.id and q.status = 'awaiting_code' and q.expires_at > now()),
    'open_requests', (select coalesce(jsonb_agg(jsonb_build_object(
                        'bp_instance_id', i.id, 'process', replace(i.bp_type, '_', ' '), 'started', i.created_at, 'effective_date', i.effective_date,
                        'waiting_on', coalesce(ap.preferred_name, t.assignee_role), 'step', t.step_key, 'since', t.created_at)
                        order by i.created_at desc), '[]')
                      from bp_instance i
                      left join lateral (select * from bp_task t where t.bp_instance_id = i.id and t.status = 'open'
                                         order by t.created_at limit 1) t on true
                      left join person ap on ap.id = t.assignee_person_id
                      where i.status in ('draft', 'in_progress') and core_bp_involved(i.id)
                        and (i.initiator_person_id = p.id
                             or (i.subject_type = 'person' and i.subject_id = p.id)
                             or (i.subject_type = 'employment' and i.subject_id in (select id from employment where person_id = p.id)))),
    'documents', '[]'::jsonb)
  from person p where p.id = me);
end $$;
comment on function me_overview(uuid) is 'HR-011: the signed-in person''s own page: jobs, contact, emergency contacts, time off, pay account (masked), a bank change waiting for its code, open requests with who each waits on. Another person''s id returns null.';

do $$ declare f text; begin
  foreach f in array array['core_pay_period_from(date)', 'core_recent_contacts(uuid)', 'core_contact_changed_since(uuid, text, timestamptz)',
                           'core_bank_notice(uuid, text, jsonb)', 'core_bank_writer(uuid, date, text)',
                           'core_bank_apply(uuid, text, text, text, date, text)', 'person_set_bank_account(uuid, text, text, text, date)',
                           'core_me(text, boolean)', 'core_bank_self_hold(date)', 'core_contact_recently_changed(uuid)', 'core_bank_requests_expire(uuid)', 'core_bank_wrong_codes(uuid)',
                           'person_cancel_bank_change(uuid, date)', 'person_set_contact(uuid, jsonb, text, text)',
                           'core_contact_self_check(uuid, text)', 'core_contact_notices(uuid, person_contact, bigint)',
                           'person_detail_restore(bigint)',
                           'me_bank_change(text, text, text, date, boolean)', 'me_bank_change_confirm(uuid, text)',
                           'me_bank_change_cancel(uuid)', 'me_change_contact(jsonb, text, text, boolean)',
                           'me_change_preferred_name(text, boolean)', 'me_overview(uuid)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
do $$ declare f text; begin
  foreach f in array array['core_bank_writer(uuid, date, text)', 'core_bank_self_hold(date)', 'core_bank_apply(uuid, text, text, text, date, text)',
                           'me_bank_change(text, text, text, date, boolean)', 'me_bank_change_confirm(uuid, text)',
                           'me_bank_change_cancel(uuid)', 'person_set_bank_account(uuid, text, text, text, date)',
                           'person_cancel_bank_change(uuid, date)', 'core_pay_period_from(date)'] loop
    execute format('alter function %s set timezone = %L', f, 'UTC');
    execute format('alter function %s set datestyle = %L', f, 'ISO, YMD');   -- dates in payloads and notices
  end loop;
end $$;
grant execute on function me_bank_change(text, text, text, date, boolean), me_bank_change_confirm(uuid, text),
  me_bank_change_cancel(uuid), me_change_contact(jsonb, text, text, boolean), me_change_preferred_name(text, boolean),
  me_overview(uuid), person_set_bank_account(uuid, text, text, text, date), core_auth_fresh(interval),
  core_pay_period_from(date), person_detail_restore(bigint) to core_app;
