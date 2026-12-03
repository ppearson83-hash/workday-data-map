-- SEC-046 and SEC-047: the last bank-change gaps, and two checks that hold the core's own rules at call time.
--
-- SEC-046, bank changes
-- * The HR path (person_set_bank_account) gets the self-service hold: never into a pay period already sent to payroll,
--   and no sooner than 5 days from today unless the administrator gives an urgent reason (10 to 500 characters),
--   which is written as its own event (person.bank_change_urgent) next to the change.
-- * Payroll is told: every applied change (either path) queues 'payroll.bank_change' with the masked old and new
--   account, the date, the first pay period and whether it lands in the next period not yet sent to payroll. No
--   account number goes in it.
-- * A request that runs out of time or is locked by wrong codes writes an event (person.bank_change_expired,
--   person.bank_change_locked), so the person's record shows it as well as the request row.
-- * Erasure (core_bank_erase): a privacy_officer, as a person (never an agent, never on their own record, with a
--   reason), removes the account numbers of accounts that ended before a date. Ended accounts leave
--   person_bank_account (a person_detail event records the removal); their history versions, closed change requests
--   and the codes in sent messages lose the numbers. Who changed what and when stays: row ids, event ids, dates,
--   actors. The current and any planned account are never touched. One person.bank_erased event records the counts
--   and the reason. privacy_officer carries no data class, and a duty that cannot sit with changing bank details.
--
-- SEC-047, checks at call time
-- * The decision hook dispatcher (0039) re-checks the handler when it calls it: one uuid argument, returns void,
--   SECURITY DEFINER and owned by the owner of bp_decision_hook. A handler later altered (owner, security) is
--   refused, and with it the decision. Hooks fire only when a step goes from open to approved, denied or sent_back:
--   a step closed any other way (cancelled, done by the process itself) calls no hook.
-- * Outbox rows a signed-in session queues itself must belong to an event it wrote: event_id set, the topic equal to
--   that event's type, the subject (when given) equal to its subject, and the payload empty or the event's own. A
--   consumer reads the event, so a row cannot claim more than the event says. The core's and modules' own functions
--   (running as the owner), the act engine (the owner) and service accounts (0028's rules) are unchanged.

-- ---------------------------------------------------------------------------------------------------------------
-- Roles: privacy_officer.
insert into role_definition (code, area, description) values
  ('privacy_officer', 'core', 'Erases personal data the law no longer lets us keep (SEC-046); reads no HR data by role')
on conflict do nothing;
insert into sod_duty (code, description) values ('erase_personal_data', 'Erase personal data from history')
on conflict do nothing;
insert into sod_role_duty values ('privacy_officer', 'erase_personal_data') on conflict do nothing;
insert into sod_rule (code, kind, duty_a, duty_b, description) values
  ('erase_and_bank', 'toxic_pair', 'erase_personal_data', 'change_bank_details',
   'Erase bank history and change bank details: together they could hide a diverted payment')
on conflict do nothing;

-- ---------------------------------------------------------------------------------------------------------------
-- Payroll notice, from both paths. The next period not yet sent is the one a change effective today would reach.
create function core_bank_payroll_notice(p_person uuid, p_from date, p_old text, p_new text, p_event bigint)
returns void language plpgsql volatile security definer as $$
declare next_open daterange := core_pay_period_from(current_date); first daterange := core_pay_period_from(p_from);
begin
  insert into outbox (topic, event_id, subject_id, payload)
  values ('payroll.bank_change', p_event, p_person,
          jsonb_build_object('person_id', p_person, 'effective_from', p_from, 'first_pay_period', first::text,
                             'old_account', p_old, 'new_account', p_new, 'event_id', p_event,
                             'lands_in_open_period', next_open @> p_from));
end $$;
comment on function core_bank_payroll_notice(uuid, date, text, text, bigint) is
  'SEC-046: queues payroll.bank_change for an applied bank change: masked accounts, the date, the first pay period and whether it lands in the next period not yet sent to payroll. Never an account number.';

create or replace function core_bank_apply(p_person uuid, p_iban text, p_sort_code text, p_account_no text, p_from date, p_what text)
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
  perform core_bank_payroll_notice(p_person, p_from, old, core_mask_account(p_iban, p_account_no), ev);
  return ev;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The HR path, with the hold. The old five-argument command is replaced by one with an optional urgent reason, so
-- existing calls keep working.
drop function person_set_bank_account(uuid, text, text, text, date);
create function person_set_bank_account(p_person uuid, p_iban text, p_sort_code text, p_account_no text,
                                        p_from date default null, p_urgent_reason text default null)
returns bigint language plpgsql volatile security definer as $$
declare ev bigint; reason text := nullif(btrim(p_urgent_reason), '');
begin
  p_from := coalesce(p_from, current_date + 5);   -- today in UTC: the function pins its timezone
  perform core_bank_writer(p_person, p_from, 'person_set_bank_account');
  if p_person = core_person_id() then
    raise exception 'person_set_bank_account: your own pay account changes on the self-service page (/me/bank), with a fresh sign-in and a confirmation code'
      using errcode = 'insufficient_privilege';
  end if;
  if exists (select 1 from payroll_export pe where pe.period && daterange(date_trunc('month', p_from)::date, null)) then
    raise exception 'person_set_bank_account: a pay period from % on was already sent to payroll; choose a date after the last period sent', p_from
      using errcode = 'invalid_parameter_value';
  end if;
  if p_from < current_date + 5 then
    if reason is null then
      raise exception 'person_set_bank_account: a change starts 5 days from today at the earliest (%), so the person and payroll can act on the notices; give an urgent reason to start sooner', current_date + 5
        using errcode = 'invalid_parameter_value';
    end if;
    if length(reason) not between 10 and 500 then
      raise exception 'person_set_bank_account: the urgent reason is 10 to 500 characters' using errcode = 'invalid_parameter_value';
    end if;
  end if;
  ev := core_bank_apply(p_person, p_iban, p_sort_code, p_account_no, p_from, 'person_set_bank_account');
  if p_from < current_date + 5 then
    perform core_append_event('person.bank_change_urgent', 'person', p_person, p_from,
      jsonb_build_object('detail_event_id', ev, 'effective_from', p_from, 'days_notice', p_from - current_date),
      null, 'urgent', reason);
  end if;
  return ev;
end $$;
comment on function person_set_bank_account(uuid, text, text, text, date, text) is
  'SEC-030/HR-011/SEC-046: set another person''s pay account from a date (an HR administrator). Needs the bank write grant; refuses agent sessions (SEC-002), the person''s own account (me_bank_change), any pay period already sent to payroll, and a start sooner than 5 days from today unless an urgent reason (10-500 characters) is given, which is written as person.bank_change_urgent. Writes a person_detail event, a history version, a notice to the person and a payroll.bank_change notice.';

-- ---------------------------------------------------------------------------------------------------------------
-- Expiry and lock write events.
create or replace function core_bank_requests_expire(p_person uuid) returns void language plpgsql volatile security definer as $$
declare r record;
begin
  for r in update bank_change_request set status = 'expired', closed_at = now()
           where person_id = p_person and status = 'awaiting_code' and expires_at <= now()
           returning id, effective_from loop
    perform core_append_event('person.bank_change_expired', 'person', p_person, current_date,
      jsonb_build_object('request_id', r.id, 'effective_from', r.effective_from, 'why', 'the code ran out'));
  end loop;
end $$;

create or replace function me_bank_change_confirm(p_request uuid, p_code text) returns jsonb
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
    if wrong >= 5 then
      perform core_append_event('person.bank_change_locked', 'person', me, current_date,
        jsonb_build_object('request_id', r.id, 'effective_from', r.effective_from, 'wrong_codes', wrong));
    end if;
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
    perform core_append_event('person.bank_change_expired', 'person', me, current_date,
      jsonb_build_object('request_id', r.id, 'effective_from', r.effective_from,
                         'why', coalesce(hold, 'the phone or personal email changed since the request')));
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

-- ---------------------------------------------------------------------------------------------------------------
-- Erasure.
-- A closed request may lose its numbers; one still waiting for its code keeps them.
do $$ declare c text; begin
  select conname into c from pg_constraint where conrelid = 'bank_change_request'::regclass and contype = 'c'
     and pg_get_constraintdef(oid) = 'CHECK (((iban IS NOT NULL) OR (account_no IS NOT NULL)))';
  execute format('alter table bank_change_request drop constraint %I', c);
end $$;
alter table bank_change_request add constraint bank_change_request_number
  check (status <> 'awaiting_code' or iban is not null or account_no is not null);

-- History stays append-only, except that core_bank_erase (running as the owner, with its transaction marked) may set
-- the three number columns to null and change nothing else. Security invoker: a core_app session is never the owner.
create function core_bank_history_guard() returns trigger language plpgsql
set search_path = pg_catalog, pg_temp as $$
begin
  if tg_op = 'UPDATE'
     and pg_catalog.pg_has_role(current_user, (select c.relowner from pg_catalog.pg_class c where c.oid = tg_relid), 'usage')
     and pg_catalog.current_setting('core.bank_erasing', true) = pg_catalog.txid_current()::text
     and new.iban is null and new.sort_code is null and new.account_no is null
     and (pg_catalog.to_jsonb(new) - array['iban', 'sort_code', 'account_no']) = (pg_catalog.to_jsonb(old) - array['iban', 'sort_code', 'account_no']) then
    return new;
  end if;
  raise exception '% is append-only: % is not allowed', tg_table_name, tg_op using errcode = 'insufficient_privilege';
end $$;
drop trigger person_bank_account_history_no_change on person_bank_account_history;
create trigger person_bank_account_history_no_change before update or delete on person_bank_account_history
  for each row execute function core_bank_history_guard();

create function core_bank_erase(p_person uuid, p_before date, p_reason text) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); reason text := nullif(btrim(p_reason), '');
        n_live int; n_hist int; n_req int; n_msg int; ev bigint;
begin
  if me is null then
    raise exception 'core_bank_erase: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'core_bank_erase: an agent session cannot erase personal data' using errcode = 'insufficient_privilege';
  end if;
  if not core_has_role('privacy_officer') then
    raise exception 'core_bank_erase: only a privacy officer erases bank history' using errcode = 'insufficient_privilege';
  end if;
  if p_person = me then
    raise exception 'core_bank_erase: another privacy officer erases your own record' using errcode = 'insufficient_privilege';
  end if;
  if reason is null or length(reason) not between 10 and 500 then
    raise exception 'core_bank_erase: give a reason of 10 to 500 characters' using errcode = 'invalid_parameter_value';
  end if;
  if p_before is null or p_before > current_date then
    raise exception 'core_bank_erase: erase only accounts that ended before a date up to today' using errcode = 'invalid_parameter_value';
  end if;
  if not exists (select 1 from person where id = p_person) then
    raise exception 'core_bank_erase: no person %', p_person using errcode = 'no_data_found';
  end if;
  perform set_config('core.bank_erasing', txid_current()::text, true);
  -- Accounts that ended on or before p_before leave the live table (a person_detail removal event each).
  delete from person_bank_account
   where person_id = p_person and not upper_inf(valid_during) and upper(valid_during) <= p_before;
  get diagnostics n_live = row_count;
  -- Every version of an account no longer live loses its numbers; versions of the live accounts keep them.
  update person_bank_account_history h set iban = null, sort_code = null, account_no = null
   where h.person_id = p_person
     and (h.iban is not null or h.sort_code is not null or h.account_no is not null)
     and not exists (select 1 from person_bank_account b where b.id = h.account_id);
  get diagnostics n_hist = row_count;
  -- Closed requests that never applied, or whose applied account is no longer live; the request behind a live
  -- account keeps its numbers, like the account itself.
  update bank_change_request r set iban = null, sort_code = null, account_no = null
   where r.person_id = p_person and r.created_at::date < p_before
     and (r.status in ('cancelled', 'expired', 'locked')
          or (r.status = 'confirmed' and not exists (
                select 1 from person_bank_account_history h join person_bank_account b on b.id = h.account_id
                where h.event_id = r.applied_event_id)))
     and (r.iban is not null or r.sort_code is not null or r.account_no is not null);
  get diagnostics n_req = row_count;
  update outbox set payload = payload - array['code', 'text'] || jsonb_build_object('erased', true)
   where topic = 'notify.bank_change.code' and subject_id = p_person and processed_at is not null
     and payload ? 'code' and created_at::date < p_before;
  get diagnostics n_msg = row_count;
  perform set_config('core.bank_erasing', '', true);
  ev := core_append_event('person.bank_erased', 'person', p_person, current_date,
    jsonb_build_object('before', p_before, 'accounts_removed', n_live, 'history_versions', n_hist,
                       'change_requests', n_req, 'sent_codes', n_msg),
    null, 'erasure', reason);
  return jsonb_build_object('event_id', ev, 'accounts_removed', n_live, 'history_versions', n_hist,
                            'change_requests', n_req, 'sent_codes', n_msg);
end $$;
comment on function core_bank_erase(uuid, date, text) is
  'SEC-046: a privacy officer (a person, never an agent, never on their own record, with a reason) erases the account numbers of a person''s accounts that ended on or before a date: the ended accounts leave person_bank_account, their history versions, closed change requests and sent codes lose the numbers. Ids, events, dates and actors stay. Writes person.bank_erased with the counts and the reason.';

-- ---------------------------------------------------------------------------------------------------------------
-- SEC-047: the dispatcher re-checks the handler when it calls it.
create or replace function core_bp_decision_dispatch() returns trigger language plpgsql security definer as $$
declare h regprocedure; nsp name; fn name; ok boolean;
begin
  select k.handler into h
  from bp_instance i join bp_decision_hook k on k.bp_type = i.bp_type and k.step_key = new.step_key
  where i.id = new.bp_instance_id;
  if h is not null then
    -- Call exactly the registered function: its own schema and name, quoted, with the one uuid argument. It must
    -- still be what the registration allowed, and still belong to the owner of the hook table: a handler altered
    -- since (another owner, security invoker, other arguments) refuses the decision instead of running.
    select n.nspname, p.proname,
           p.pronargs = 1 and p.proargtypes[0] = 'uuid'::regtype and p.prorettype = 'void'::regtype and p.prosecdef
           and p.proowner = (select c.relowner from pg_class c where c.oid = 'bp_decision_hook'::regclass)
      into nsp, fn, ok
      from pg_proc p join pg_namespace n on n.oid = p.pronamespace where p.oid = h;
    if fn is null then
      raise exception 'bp_decision_hook: the handler for % / % no longer exists', new.step_key, new.bp_instance_id;
    end if;
    if not ok then
      raise exception 'bp_decision_hook: the handler % for % no longer takes one uuid, returns void, runs SECURITY DEFINER and belongs to the hook table''s owner; the decision is refused', h, new.step_key
        using errcode = 'insufficient_privilege';
    end if;
    execute format('select %I.%I($1::uuid)', nsp, fn) using new.id;
  end if;
  return new;
end $$;

create or replace function core_bp_decision_hook_check() returns trigger language plpgsql as $$
begin
  if not exists (select 1 from pg_proc p where p.oid = new.handler and p.pronargs = 1
                 and p.proargtypes[0] = 'uuid'::regtype and p.prorettype = 'void'::regtype and p.prosecdef
                 and p.proowner = (select c.relowner from pg_class c where c.oid = tg_relid)) then
    raise exception 'bp_decision_hook: % must take one uuid, return void, be SECURITY DEFINER and belong to the hook table''s owner', new.handler
      using errcode = '22023';
  end if;
  return new;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- SEC-047: what a session may write itself. core_append_event is the one way core_app writes event_log; until now it
-- took any event type but bp_task.* (and the few a trigger reserves), so a session could write an event shaped like
-- one only the core's or a module's functions write (payroll.bank_change, customer_invoice.approved, person.*) and
-- queue it. Now a session writes only the types on this list; the core's and modules' own functions (SECURITY
-- DEFINER, owned by the event_log owner) and the owner's own connection (the act engine, loads) write any. A new
-- session-written type is added here, in a core migration.
create function core_session_event_ok(p_event_type text) returns boolean language sql immutable as $$
  select p_event_type ~ '^note(\.[a-z0-9_]+)*$'
$$;
comment on function core_session_event_ok(text) is
  'SEC-047: the event types a signed-in session may write itself through core_append_event (notes). Every other type is written by the core''s or a module''s own functions, or by the owner.';

-- Who is calling is told by the role the call runs as, not by anything the caller writes. core_append_event becomes
-- a SECURITY INVOKER wrapper with the same signature, so every existing caller resolves to it unchanged:
--   * inside a definer function the event_log owner owns, and on the owner's own connection, it runs as the owner
--     and calls core_append_event_owner (any type; execute granted to nobody else);
--   * anywhere else (a direct call, a DO block, EXECUTE, a function the session made, even in pg_temp) it runs as
--     the session's role and calls core_append_event_session, which allows only core_session_event_ok types.
-- The owner variant is 0023's body unchanged.
create function core_append_event_owner(
  p_event_type text, p_subject_type text, p_subject_id uuid,
  p_effective_date date default current_date, p_payload jsonb default '{}', p_previous jsonb default null,
  p_reason_code text default null, p_rationale text default null, p_bp_instance_id uuid default null,
  p_parent_event_id bigint default null, p_corrects_event_id bigint default null, p_rescinds_event_id bigint default null,
  p_idempotency_key text default null, p_agent_run_id uuid default null)
returns bigint language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id();
  target bigint := coalesce(p_corrects_event_id, p_rescinds_event_id);
  t event_log;
  prior event_log;
  new_id bigint;
begin
  if me is null then
    raise exception 'core_append_event: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if p_event_type like 'bp_task.%' then
    raise exception 'core_append_event: % events are written by core_decide_task only', p_event_type
      using errcode = 'insufficient_privilege';
  end if;
  if p_idempotency_key is not null then
    select * into prior from event_log where actor_person_id = me and idempotency_key = p_idempotency_key;
    if found then
      if prior.event_type = p_event_type and prior.subject_type = p_subject_type
         and prior.subject_id is not distinct from p_subject_id and prior.payload = coalesce(p_payload, '{}') then
        return prior.id;
      end if;
      raise exception 'core_append_event: idempotency key % was already used for a different event', p_idempotency_key
        using errcode = 'unique_violation';
    end if;
  end if;
  if p_subject_id is not null and (
       (p_subject_type = 'employment' and not core_can_employment(p_subject_id, 'employment'))
       or (p_subject_type = 'person' and not core_can(p_subject_id, 'internal'))) then
    raise exception 'core_append_event: no access to % %', p_subject_type, p_subject_id
      using errcode = 'insufficient_privilege';
  end if;
  if p_bp_instance_id is not null and not core_bp_involved(p_bp_instance_id) then
    raise exception 'core_append_event: not involved in process %', p_bp_instance_id using errcode = 'insufficient_privilege';
  end if;
  if p_parent_event_id is not null and not core_event_visible(p_parent_event_id) then
    raise exception 'core_append_event: no access to event %', p_parent_event_id using errcode = 'insufficient_privilege';
  end if;
  if target is not null then
    select * into t from event_log where id = target;
    if not found or not core_event_visible(target)
       or not (t.actor_person_id = me
               or (t.subject_type = 'employment' and core_can_employment(t.subject_id, 'employment', true))
               or (t.subject_type = 'person' and core_can(t.subject_id, 'employment', true))) then
      raise exception 'core_append_event: you may not correct or rescind event %', target
        using errcode = 'insufficient_privilege';
    end if;
  end if;
  begin
    insert into event_log (event_type, subject_type, subject_id, effective_date, payload, previous, reason_code,
                           rationale, bp_instance_id, parent_event_id, corrects_event_id, rescinds_event_id,
                           actor_person_id, via_agent, recorded_at, idempotency_key, agent_run_id)
    values (p_event_type, p_subject_type, p_subject_id, coalesce(p_effective_date, current_date),
            coalesce(p_payload, '{}'), p_previous, p_reason_code, p_rationale, p_bp_instance_id, p_parent_event_id,
            p_corrects_event_id, p_rescinds_event_id, me, core_via_agent(), now(), p_idempotency_key, p_agent_run_id)
    returning event_log.id into new_id;
  exception when unique_violation then
    -- Two first uses of one key at once: the other committed first, so this is a replay of it (or a clash).
    select * into prior from event_log where actor_person_id = me and idempotency_key = p_idempotency_key;
    if found and prior.event_type = p_event_type and prior.subject_type = p_subject_type
       and prior.subject_id is not distinct from p_subject_id and prior.payload = coalesce(p_payload, '{}') then
      return prior.id;
    end if;
    raise;
  end;
  return new_id;
end $$;
comment on function core_append_event_owner(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid) is
  'SEC-047: 0023''s core_append_event, any event type. Reached through core_append_event only when it runs as the event_log owner (inside the core''s and modules'' definer functions, or on the owner''s connection). Not granted to core_app or core_service.';

-- The session variant writes, then refuses a type off the list (so the event_log guards answer first, with their own
-- messages; the refusal rolls the event back).
create function core_append_event_session(
  p_event_type text, p_subject_type text, p_subject_id uuid,
  p_effective_date date default current_date, p_payload jsonb default '{}', p_previous jsonb default null,
  p_reason_code text default null, p_rationale text default null, p_bp_instance_id uuid default null,
  p_parent_event_id bigint default null, p_corrects_event_id bigint default null, p_rescinds_event_id bigint default null,
  p_idempotency_key text default null, p_agent_run_id uuid default null)
returns bigint language plpgsql volatile security definer as $$
declare ev bigint;
begin
  ev := core_append_event_owner(p_event_type, p_subject_type, p_subject_id, p_effective_date, p_payload, p_previous, p_reason_code, p_rationale,
      p_bp_instance_id, p_parent_event_id, p_corrects_event_id, p_rescinds_event_id, p_idempotency_key, p_agent_run_id);
  if not core_session_event_ok(p_event_type) then
    raise exception 'core_append_event: % events are written by the core''s or a module''s own functions, not by a session (a session writes note events)', p_event_type
      using errcode = 'insufficient_privilege';
  end if;
  return ev;
end $$;
comment on function core_append_event_session(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid) is
  'SEC-047: core_append_event for a signed-in session: the same checks, and only the types core_session_event_ok allows (notes).';

drop function core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid);
create function core_append_event(
  p_event_type text, p_subject_type text, p_subject_id uuid,
  p_effective_date date default current_date, p_payload jsonb default '{}', p_previous jsonb default null,
  p_reason_code text default null, p_rationale text default null, p_bp_instance_id uuid default null,
  p_parent_event_id bigint default null, p_corrects_event_id bigint default null, p_rescinds_event_id bigint default null,
  p_idempotency_key text default null, p_agent_run_id uuid default null)
returns bigint language plpgsql volatile security invoker as $$
begin
  if pg_catalog.pg_has_role(current_user, (select c.relowner from pg_catalog.pg_class c where c.oid = 'event_log'::regclass), 'usage') then
    return core_append_event_owner(p_event_type, p_subject_type, p_subject_id, p_effective_date, p_payload, p_previous, p_reason_code, p_rationale,
      p_bp_instance_id, p_parent_event_id, p_corrects_event_id, p_rescinds_event_id, p_idempotency_key, p_agent_run_id);
  end if;
  return core_append_event_session(p_event_type, p_subject_type, p_subject_id, p_effective_date, p_payload, p_previous, p_reason_code, p_rationale,
      p_bp_instance_id, p_parent_event_id, p_corrects_event_id, p_rescinds_event_id, p_idempotency_key, p_agent_run_id);
end $$;
comment on function core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid) is
  'Append an event as the signed-in person (and the agent in the token, if any), recorded now. Checks the subject, the process and the events it points at. The same idempotency key returns the first event. The only way core_app writes event_log. Security invoker: running as the event_log owner (the core''s and modules'' definer functions, the owner''s connection) it writes any type; running as anyone else it writes only the types core_session_event_ok allows (SEC-047). SEC-028, AI-028.';

-- One session row per (event, topic): the claim a session takes for its outbox row, by primary key. core_app may
-- insert a claim only for an event it wrote (so a claim can only ever block the claimant's own message); it cannot
-- read, change or remove one. Owner rows may repeat.
create table outbox_session_claim (
  event_id bigint not null references event_log,
  topic text not null,
  claimed_at timestamptz not null default now(),
  primary key (event_id, topic));
comment on table outbox_session_claim is 'SEC-047: the outbox rows a signed-in session queued itself, one per event and topic (owner: core). Written by the outbox trigger, in the session.';
comment on column outbox_session_claim.event_id is 'The event the session queued a message for.';
comment on column outbox_session_claim.topic is 'The topic it queued (the event''s type).';
comment on column outbox_session_claim.claimed_at is 'When it was queued (server time).';
alter table outbox_session_claim enable row level security;
alter table outbox_session_claim force row level security;
revoke all on outbox_session_claim from public, core_app;
grant insert (event_id, topic) on outbox_session_claim to core_app;
create policy outbox_session_claim_own on outbox_session_claim for insert to core_app
  with check (exists (select 1 from event_log e where e.id = outbox_session_claim.event_id and e.actor_person_id = core_person_id()));
-- No person column: it is not in the database's sensitivity_register (person tables); its columns are in register.csv.

-- SEC-047: a session's own outbox rows belong to an event it wrote, and say no more than it. Security invoker, so it
-- sees who is really inserting (the owner, inside a definer function or the act engine, passes) and reads only what
-- the session may read: its own events, under event_log's row security.
create function core_outbox_event_match() returns trigger language plpgsql as $$
declare e record;
begin
  if pg_catalog.pg_has_role(current_user, (select c.relowner from pg_catalog.pg_class c where c.oid = tg_relid), 'usage') then
    return new;
  end if;
  if core_service_account() is not null then
    return new;                                    -- service accounts keep 0028's rule, checked by the stamp
  end if;
  if new.event_id is null then
    raise exception 'outbox: a session queues a message only for an event it wrote (event_id is missing)'
      using errcode = 'insufficient_privilege';
  end if;
  if not core_session_event_ok(new.topic) then
    raise exception 'outbox: % messages are queued by the core''s or a module''s own functions, not by a session', new.topic
      using errcode = 'insufficient_privilege';
  end if;
  select l.event_type, l.subject_id, l.payload into e from event_log l
   where l.id = new.event_id and l.actor_person_id = core_person_id();
  if not found or e.event_type <> new.topic or new.subject_id is distinct from e.subject_id
     or not (new.payload is null or new.payload = '{}'::jsonb or new.payload = e.payload) then
    raise exception 'outbox: the row must match event % that you wrote: its type as the topic, its subject, and its payload or none', new.event_id
      using errcode = 'insufficient_privilege';
  end if;
  begin
    insert into outbox_session_claim (event_id, topic) values (new.event_id, new.topic);
  exception when unique_violation then
    raise exception 'outbox: event % already has its % message', new.event_id, new.topic using errcode = 'insufficient_privilege';
  end;
  return new;
end $$;
-- Named to run after outbox_stamp and outbox_topic_guard (triggers fire in name order).
create trigger outbox_zz_event_match before insert on outbox for each row execute function core_outbox_event_match();

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['core_bank_payroll_notice(uuid, date, text, text, bigint)', 'core_bank_apply(uuid, text, text, text, date, text)',
                           'person_set_bank_account(uuid, text, text, text, date, text)', 'core_bank_requests_expire(uuid)',
                           'me_bank_change_confirm(uuid, text)', 'core_bank_erase(uuid, date, text)',
                           'core_bp_decision_dispatch()', 'core_bp_decision_hook_check()',
                           'core_outbox_event_match()', 'core_session_event_ok(text)',
                           'core_append_event_owner(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid)', 'core_append_event_session(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid)',
                           'core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
  foreach f in array array['core_bank_payroll_notice(uuid, date, text, text, bigint)', 'person_set_bank_account(uuid, text, text, text, date, text)',
                           'core_bank_erase(uuid, date, text)'] loop
    execute format('alter function %s set timezone = %L', f, 'UTC');
    execute format('alter function %s set datestyle = %L', f, 'ISO, YMD');
  end loop;
end $$;
revoke execute on function core_bank_history_guard() from public;
grant execute on function person_set_bank_account(uuid, text, text, text, date, text), core_bank_erase(uuid, date, text),
  core_session_event_ok(text), core_append_event_session(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid), core_append_event(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid) to core_app;
grant execute on function core_session_event_ok(text) to core_service;
revoke execute on function core_append_event_owner(text, text, uuid, date, jsonb, jsonb, text, text, uuid, bigint, bigint, bigint, text, uuid) from core_app, core_service;
