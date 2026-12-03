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
  update bank_change_request set iban = null, sort_code = null, account_no = null
   where person_id = p_person and status <> 'awaiting_code' and created_at::date < p_before
     and (iban is not null or sort_code is not null or account_no is not null);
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
-- SEC-047: a session's own outbox rows belong to an event it wrote, and say no more than it.
create function core_outbox_event_ok(p_event bigint, p_topic text, p_subject uuid, p_payload jsonb) returns boolean
language sql stable security definer as $$
  select core_service_account() is not null          -- service accounts keep 0028's rule, checked by the stamp
      or exists (select 1 from event_log e
                 where e.id = p_event and e.actor_person_id = core_person_id()
                   and e.event_type = p_topic
                   and (p_subject is null or e.subject_id = p_subject)
                   and (p_payload is null or p_payload = '{}'::jsonb or p_payload = e.payload))
$$;
comment on function core_outbox_event_ok(bigint, text, uuid, jsonb) is
  'SEC-047: whether an outbox row a session queues matches an event that person wrote: same type, same subject when given, payload empty or the event''s own. Service accounts pass (0028''s stamp rule applies).';

-- Security invoker, so it sees who is really inserting: the owner (inside a definer function, or the act engine)
-- passes; anyone else needs a matching event.
create function core_outbox_event_match() returns trigger language plpgsql as $$
begin
  if pg_catalog.pg_has_role(current_user, (select c.relowner from pg_catalog.pg_class c where c.oid = tg_relid), 'usage') then
    return new;
  end if;
  if new.event_id is null and core_service_account() is null then
    raise exception 'outbox: a session queues a message only for an event it wrote (event_id is missing)'
      using errcode = 'insufficient_privilege';
  end if;
  if not core_outbox_event_ok(new.event_id, new.topic, new.subject_id, new.payload) then
    raise exception 'outbox: the row must match event % that you wrote: its type as the topic, its subject, and its payload or none', new.event_id
      using errcode = 'insufficient_privilege';
  end if;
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
                           'core_outbox_event_ok(bigint, text, uuid, jsonb)', 'core_outbox_event_match()'] loop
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
  core_outbox_event_ok(bigint, text, uuid, jsonb) to core_app;
grant execute on function core_outbox_event_ok(bigint, text, uuid, jsonb) to core_service;
