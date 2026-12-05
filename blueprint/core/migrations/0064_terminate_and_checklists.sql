-- HR-006, migration 0064: Terminate as an HR event, and onboarding and offboarding checklists that are enforced.
--
-- Terminate (`termination`, human_only) runs through hr_event like Hire and Change Job: a dry run that shows the last
-- day, notice warnings and everything the termination will move, then an HR partner's review (never the requester or
-- the leaver), then one commit. On approval:
--   - worker.terminated (reason code and last day; no personal data), employment_status terminated from the day after
--     the last day (0014), and the leaver's open assignment, org assignments and pay ended on the last day under that
--     event;
--   - every open inbox task assigned to the leaver goes to someone who could see it (task_reassignment records each);
--   - every process the leaver started that is still in progress is cancelled;
--   - two outbox rows carrying ids only: provision.account_close (de-provisioning, HR-009 will consume it) and
--     payroll.final_pay (HR-010's export);
--   - an offboarding checklist.
-- An approved hire gets an onboarding checklist the same way. A checklist item has an owner, a due date and a
-- confirmation record (who, when, a note, and a checklist.item_confirmed event). Items change only through
-- checklist_item_confirm; the account item can never be confirmed by the person it is about, and an offboarding
-- checklist cannot be complete while the account item is open. A pre-hire signed in as themselves confirms their own
-- items (checklist_mine), and nobody else's.
--
-- Rescinding or correcting a termination is not part of this slice: once a termination has ended the rows, HR-004's
-- rebuild refuses that employment (its rows carry a worker.terminated event), as it already does for loaded leavers.

-- ---------------------------------------------------------------------------------------------------------------
-- Settings: the notice period below which the dry run warns.
alter table hr_event_setting drop constraint hr_event_setting_key_check;
alter table hr_event_setting add constraint hr_event_setting_key_check
  check (key in ('payroll_cutoff_day', 'pay_change_review_pct', 'one_time_payment_review_pct', 'termination_notice_days'));
alter table hr_event_setting drop constraint hr_event_setting_value_check;
alter table hr_event_setting add constraint hr_event_setting_value_check
  check (case key when 'payroll_cutoff_day' then value between 1 and 31 else value between 0 and 1000 end);
insert into hr_event_setting (key, value) values ('termination_notice_days', 28);
comment on column hr_event_setting.key is 'Setting name: payroll_cutoff_day, pay_change_review_pct, one_time_payment_review_pct or termination_notice_days.';
comment on column hr_event_setting.value is 'Setting value: a day of the month from 1 to 31 for payroll_cutoff_day; a whole number from 0 to 1000 for the others (percentages for the two review limits, days for termination_notice_days).';

-- ---------------------------------------------------------------------------------------------------------------
-- Checklists.
create table checklist_template (
  kind text not null check (kind in ('onboarding', 'offboarding')),
  item_key text not null check (item_key ~ '^[a-z][a-z0-9_]{1,40}$'),
  label text not null check (length(label) between 3 and 200),
  owner_role text not null check (owner_role in ('self', 'manager', 'hr_partner', 'hr_admin', 'payroll_admin')),
  due_offset_days int not null check (due_offset_days between -90 and 90),
  is_account boolean not null default false,
  sort int not null default 0,
  primary key (kind, item_key));
comment on table checklist_template is 'HR-006: the items every onboarding or offboarding checklist starts with. Edited by the owner only.';
comment on column checklist_template.kind is 'onboarding (from an approved hire) or offboarding (from an approved termination).';
comment on column checklist_template.item_key is 'Stable key of the item.';
comment on column checklist_template.label is 'What has to be done, in plain words.';
comment on column checklist_template.owner_role is 'Who does it: self (the worker), manager, hr_partner, hr_admin or payroll_admin.';
comment on column checklist_template.due_offset_days is 'Due this many days from the hire date (onboarding) or the last day (offboarding); negative is before.';
comment on column checklist_template.is_account is 'The work account item: never confirmed by the worker, and an offboarding checklist is not complete without it.';
comment on column checklist_template.sort is 'Display order.';

insert into checklist_template (kind, item_key, label, owner_role, due_offset_days, is_account, sort) values
  ('onboarding', 'personal_details', 'Check your name, address and date of birth', 'self', -7, false, 10),
  ('onboarding', 'emergency_contact', 'Add an emergency contact', 'self', -7, false, 20),
  ('onboarding', 'bank_details', 'Add the account your pay goes to', 'self', -5, false, 30),
  ('onboarding', 'equipment', 'Order a laptop and equipment', 'manager', -5, false, 40),
  ('onboarding', 'account', 'Create the work account and sign-in', 'hr_admin', -1, true, 50),
  ('onboarding', 'first_week', 'Plan the first week and a buddy', 'manager', 0, false, 60),
  ('offboarding', 'handover', 'Hand over work, files and open requests', 'manager', -5, false, 10),
  ('offboarding', 'final_pay', 'Check final pay and the holiday balance', 'payroll_admin', -3, false, 20),
  ('offboarding', 'exit_conversation', 'Offer an exit conversation', 'hr_partner', -2, false, 30),
  ('offboarding', 'equipment_return', 'Collect the laptop, badge and equipment', 'manager', 0, false, 40),
  ('offboarding', 'account', 'Close the work account and every sign-in', 'hr_admin', 1, true, 50);

create table checklist (
  id uuid primary key default gen_random_uuid(),
  employment_id uuid not null references employment,
  kind text not null check (kind in ('onboarding', 'offboarding')),
  anchor_date date not null,
  bp_instance_id uuid references bp_instance,
  event_id bigint not null references event_log,
  status text not null default 'open' check (status in ('open', 'complete')),
  created_at timestamptz not null default now(),
  completed_at timestamptz,
  check ((status = 'complete') = (completed_at is not null)));
create unique index checklist_one_per_event on checklist (event_id, kind);
create index checklist_employment on checklist (employment_id);
comment on table checklist is 'HR-006: one onboarding checklist per approved hire and one offboarding checklist per approved termination. Complete when every item is done.';
comment on column checklist.id is 'Surrogate key.';
comment on column checklist.employment_id is 'The employment it is for.';
comment on column checklist.kind is 'onboarding or offboarding.';
comment on column checklist.anchor_date is 'The hire date or the last day; due dates count from it.';
comment on column checklist.bp_instance_id is 'The hire or termination process that created it.';
comment on column checklist.event_id is 'The worker.hired or worker.terminated event.';
comment on column checklist.status is 'open, or complete once every item is done.';
comment on column checklist.created_at is 'When it was created.';
comment on column checklist.completed_at is 'When its last item was confirmed.';

create table checklist_item (
  id uuid primary key default gen_random_uuid(),
  checklist_id uuid not null references checklist,
  item_key text not null,
  label text not null,
  owner_role text not null,
  owner_person_id uuid references person,
  due_date date not null,
  is_account boolean not null default false,
  status text not null default 'open' check (status in ('open', 'done')),
  confirmed_by uuid references person,
  confirmed_at timestamptz,
  note text check (length(note) <= 500),
  confirm_event_id bigint references event_log,
  sort int not null default 0,
  unique (checklist_id, item_key),
  check ((status = 'done') = (confirmed_by is not null and confirmed_at is not null and confirm_event_id is not null)));
comment on table checklist_item is 'HR-006: one thing to do for a starter or leaver, with an owner, a due date and a confirmation record. Changed only by checklist_item_confirm.';
comment on column checklist_item.id is 'Surrogate key.';
comment on column checklist_item.checklist_id is 'The checklist.';
comment on column checklist_item.item_key is 'The template item.';
comment on column checklist_item.label is 'What has to be done.';
comment on column checklist_item.owner_role is 'Who does it: self, manager, hr_partner, hr_admin or payroll_admin.';
comment on column checklist_item.owner_person_id is 'The person it was given to when the checklist was made; null when nobody held the role.';
comment on column checklist_item.due_date is 'When it is due.';
comment on column checklist_item.is_account is 'The work account item.';
comment on column checklist_item.status is 'open or done.';
comment on column checklist_item.confirmed_by is 'The signed-in person who confirmed it.';
comment on column checklist_item.confirmed_at is 'When it was confirmed.';
comment on column checklist_item.note is 'What the confirmer said.';
comment on column checklist_item.confirm_event_id is 'The checklist.item_confirmed event.';
comment on column checklist_item.sort is 'Display order.';

create table task_reassignment (
  id bigint generated by default as identity primary key,
  bp_task_id uuid not null references bp_task,
  from_person_id uuid not null references person,
  to_person_id uuid references person,
  reason text not null check (reason in ('leaver', 'leaver_no_owner')),
  event_id bigint not null references event_log,
  reassigned_at timestamptz not null default now(),
  check ((reason = 'leaver_no_owner') = (to_person_id is null)));
create index task_reassignment_task on task_reassignment (bp_task_id);
comment on table task_reassignment is 'HR-006: an open inbox task moved from a leaver to someone who can act on it, under the termination event. Append-only.';
comment on column task_reassignment.id is 'Surrogate key.';
comment on column task_reassignment.bp_task_id is 'The task.';
comment on column task_reassignment.from_person_id is 'The leaver it was assigned to.';
comment on column task_reassignment.to_person_id is 'Who has it now; null when nobody the process allows could take it (reason leaver_no_owner).';
comment on column task_reassignment.reason is 'Why: leaver (moved), or leaver_no_owner (it stays with the leaver and HR must act).';
comment on column task_reassignment.event_id is 'The worker.terminated event.';
comment on column task_reassignment.reassigned_at is 'When.';

-- checklist_item has no person column of its own; it is read only through its checklist (checklist_visible).
insert into sensitivity_register (table_name, class, person_column) values ('checklist', 'employment', 'employment_id');

-- Checklist rows change only through the functions below (the marker, never granted), never in a load, and a
-- confirmed item is never reopened.
create unlogged table checklist_writing (xact bigint primary key);
revoke all on checklist_writing from public;
alter table checklist_writing enable row level security;
comment on table checklist_writing is 'HR-006: set by the checklist functions for their own transaction; checklist rows refuse any other writer.';
comment on column checklist_writing.xact is 'The transaction id.';

create function checklist_guard() returns trigger language plpgsql security definer as $$
begin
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
create trigger checklist_guard before insert or update or delete on checklist for each row execute function checklist_guard();
create trigger checklist_item_guard before insert or update or delete on checklist_item for each row execute function checklist_guard();
create trigger task_reassignment_guard before insert or update or delete on task_reassignment for each row execute function checklist_guard();
create trigger checklist_no_truncate before truncate on checklist for each statement execute function core_history_append_only();
create trigger checklist_item_no_truncate before truncate on checklist_item for each statement execute function core_history_append_only();
create trigger task_reassignment_no_truncate before truncate on task_reassignment for each statement execute function core_history_append_only();

alter table checklist_template enable row level security;
alter table checklist enable row level security;
alter table checklist_item enable row level security;
alter table task_reassignment enable row level security;
revoke all on checklist_template, checklist, checklist_item, task_reassignment from public;
grant select on checklist_template, checklist, checklist_item, task_reassignment to core_app;
create policy checklist_template_read on checklist_template for select to core_app using (true);
-- A checklist: the worker, whoever may read the worker's employment data, and the owners of its items.
create function checklist_visible(p_checklist uuid) returns boolean language sql stable security definer as $$
  select exists (
    select 1 from checklist c join employment e on e.id = c.employment_id
    where c.id = p_checklist
      and (e.person_id = core_person_id() or core_can_employment(c.employment_id, 'employment')
           or exists (select 1 from checklist_item i where i.checklist_id = c.id and i.owner_person_id = core_person_id())))
$$;
create policy checklist_read on checklist for select to core_app using (checklist_visible(id));
create policy checklist_item_read on checklist_item for select to core_app using (checklist_visible(checklist_id));
create policy task_reassignment_read on task_reassignment for select to core_app
  using (from_person_id = core_person_id() or to_person_id = core_person_id()
         or core_bp_involved((select t.bp_instance_id from bp_task t where t.id = bp_task_id)));

-- ---------------------------------------------------------------------------------------------------------------
-- Who owns an item: the worker, the manager of their team (never themselves), or a holder of the role who reaches the
-- worker's orgs (hr_role_approver, so the HR owner when nobody does). Null when nobody can be found.
create function checklist_owner(p_role text, p_employment uuid, p_on date) returns uuid
language plpgsql stable security definer as $$
declare per uuid; org uuid; who uuid;
begin
  select e.person_id into per from employment e where e.id = p_employment;
  if p_role = 'self' then
    return per;
  end if;
  select a.supervisory_org_id into org from assignment a
  where a.employment_id = p_employment and upper_inf(a.recorded_during)
  order by a.valid_during @> least(p_on, coalesce(upper(a.valid_during) - 1, p_on)) desc, lower(a.valid_during) desc limit 1;
  if p_role = 'manager' then
    select h.person_id into who from hr_org_manager(org, current_date, p_employment) h;
    return who;
  end if;
  begin
    select r.assignee_person_id into who from hr_role_approver(p_role, core_person_orgs(per), array[per]) r;
  exception when others then
    who := null;
  end;
  return who;
end $$;

-- Make a checklist from the template (called on approval of a hire or a termination).
create function checklist_create(p_employment uuid, p_kind text, p_anchor date, p_instance uuid, p_event bigint) returns uuid
language plpgsql volatile security definer as $$
declare cid uuid;
begin
  insert into checklist_writing (xact) values (txid_current()) on conflict do nothing;
  insert into checklist (employment_id, kind, anchor_date, bp_instance_id, event_id)
  values (p_employment, p_kind, p_anchor, p_instance, p_event) returning id into cid;
  insert into checklist_item (checklist_id, item_key, label, owner_role, owner_person_id, due_date, is_account, sort)
  select cid, t.item_key, t.label, t.owner_role, checklist_owner(t.owner_role, p_employment, p_anchor),
         p_anchor + t.due_offset_days, t.is_account, t.sort
  from checklist_template t where t.kind = p_kind;
  delete from checklist_writing where xact = txid_current();
  return cid;
end $$;

-- May the signed-in person confirm this item? The item's owner; for an item of a role, any holder of it who may write
-- the worker's employment data; the worker only for their own (self) items. Never the account item for the worker it
-- is about, never an agent.
create function checklist_may_confirm(i checklist_item) returns boolean language plpgsql stable security definer as $$
declare me uuid := core_person_id(); c checklist; per uuid;
begin
  if me is null or core_via_agent() is not null then
    return false;
  end if;
  select * into c from checklist where id = i.checklist_id;
  select person_id into per from employment where id = c.employment_id;
  if i.is_account and me = per then
    return false;
  end if;
  if i.owner_role = 'self' then
    return me = per or core_can_employment(c.employment_id, 'employment', true);
  end if;
  if me = per then
    return false;
  end if;
  return i.owner_person_id = me
      or (i.owner_role <> 'manager' and core_has_role(i.owner_role) and core_can_employment(c.employment_id, 'employment', true))
      or (i.owner_role = 'manager' and core_can_employment(c.employment_id, 'employment', true));
end $$;

create function checklist_item_confirm(p_item uuid, p_note text default null) returns jsonb
language plpgsql volatile security definer as $$
declare i checklist_item; c checklist; ev bigint; left_open int;
begin
  if core_person_id() is null then
    raise exception 'checklist: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'checklist: an item is confirmed by a person, not by an agent' using errcode = 'insufficient_privilege';
  end if;
  select * into i from checklist_item where id = p_item for update;
  if i.id is null or not checklist_visible(i.checklist_id) then
    raise exception 'checklist: no item %', p_item using errcode = 'no_data_found';
  end if;
  select * into c from checklist where id = i.checklist_id for update;
  if not checklist_may_confirm(i) then
    raise exception 'checklist: you may not confirm "%"%', i.label,
      case when i.is_account then ' (the work account is confirmed by HR, never by the worker)' else '' end
      using errcode = 'insufficient_privilege';
  end if;
  if i.status = 'done' then
    return jsonb_build_object('item_id', i.id, 'status', 'done', 'already', true, 'checklist_status', c.status);
  end if;
  -- The marker first: the event guard admits checklist events only from these functions.
  insert into checklist_writing (xact) values (txid_current()) on conflict do nothing;
  ev := core_insert_event('checklist.item_confirmed', 'employment', c.employment_id, current_date,
          jsonb_build_object('checklist_id', c.id, 'kind', c.kind, 'item_key', i.item_key, 'is_account', i.is_account),
          null, null, nullif(btrim(p_note), ''), c.bp_instance_id, c.event_id, null, null);
  update checklist_item set status = 'done', confirmed_by = core_person_id(), confirmed_at = now(),
                            note = nullif(btrim(p_note), ''), confirm_event_id = ev
  where id = i.id;
  select count(*) into left_open from checklist_item where checklist_id = c.id and status <> 'done';
  if left_open = 0 then
    update checklist set status = 'complete', completed_at = now() where id = c.id;
  end if;
  delete from checklist_writing where xact = txid_current();
  return jsonb_build_object('item_id', i.id, 'status', 'done', 'already', false, 'open_items', left_open,
                            'checklist_status', case when left_open = 0 then 'complete' else 'open' end);
end $$;
comment on function checklist_item_confirm(uuid, text) is 'HR-006: confirm one checklist item you own, with an optional note. The work account item is never confirmed by the worker; the checklist completes with its last item.';

-- The items of one employment's checklists, or every checklist of the signed-in person (a pre-hire's own page).
create function checklist_view(p_employment uuid default null)
returns table (checklist_id uuid, kind text, checklist_status text, item_id uuid, item_key text, label text, owner_role text,
               owner_name text, due_date date, status text, overdue boolean, confirmed_by_name text, confirmed_at timestamptz,
               note text, is_account boolean, may_confirm boolean)
language sql stable security definer as $$
  select c.id, c.kind, c.status, i.id, i.item_key, i.label, i.owner_role, op.preferred_name, i.due_date, i.status,
         i.status = 'open' and i.due_date < current_date, cp.preferred_name, i.confirmed_at, i.note, i.is_account,
         i.status = 'open' and checklist_may_confirm(i)
  from checklist c join employment e on e.id = c.employment_id join checklist_item i on i.checklist_id = c.id
  left join person op on op.id = i.owner_person_id left join person cp on cp.id = i.confirmed_by
  where checklist_visible(c.id)
    and case when p_employment is null then e.person_id = core_person_id() else c.employment_id = p_employment end
  order by c.created_at, i.sort
$$;
comment on function checklist_view(uuid) is 'HR-006: checklist items with owner, due date and status for one employment you may see, or (no argument) your own.';

-- Overdue items HR should chase: open past their due date, for workers whose employment data you may read.
create function checklist_overdue()
returns table (employment_id uuid, worker_name text, kind text, item_id uuid, label text, owner_role text, owner_name text,
               due_date date, days_overdue int)
language sql stable security definer as $$
  select c.employment_id, p.preferred_name, c.kind, i.id, i.label, i.owner_role, op.preferred_name, i.due_date,
         current_date - i.due_date
  from checklist_item i join checklist c on c.id = i.checklist_id join employment e on e.id = c.employment_id
  join person p on p.id = e.person_id left join person op on op.id = i.owner_person_id
  where i.status = 'open' and i.due_date < current_date and core_can_employment(c.employment_id, 'employment')
  order by i.due_date, p.preferred_name, i.sort
$$;
comment on function checklist_overdue() is 'HR-006: open checklist items past their due date, for the workers you may see.';

-- ---------------------------------------------------------------------------------------------------------------
-- Terminate.
insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('termination', 1, true,
   '{"type":"object","required":["employment_id","last_day","reason_code"],"properties":{"employment_id":{"type":"string"},"last_day":{"type":"string","format":"date"},"reason_code":{"type":"string"},"notice_given_on":{"type":"string","format":"date"},"reason":{"type":"string"}}}',
   '[{"key":"hr_review","type":"approval","role":"hr_partner"},{"key":"commit","type":"system","handler":"hr_event_apply"}]');
insert into bp_action_policy (bp_type, action, role_code) values
  ('termination', 'initiate', 'manager'), ('termination', 'initiate', 'hr_partner'), ('termination', 'initiate', 'hr_admin');

create table termination_reason (
  code text primary key check (code ~ '^[a-z_]{3,40}$'),
  label text not null,
  voluntary boolean not null);
alter table termination_reason enable row level security;
revoke all on termination_reason from public;
grant select on termination_reason to core_app;
create policy termination_reason_read on termination_reason for select to core_app using (true);
comment on table termination_reason is 'HR-006: why an employment ended. Workday: termination reasons (primary reason).';
comment on column termination_reason.code is 'The code a termination names.';
comment on column termination_reason.label is 'Its name.';
comment on column termination_reason.voluntary is 'Whether the worker chose to leave.';
insert into termination_reason (code, label, voluntary) values
  ('resignation', 'Resignation', true), ('retirement', 'Retirement', true), ('mutual_agreement', 'Mutual agreement', true),
  ('end_of_contract', 'End of fixed-term contract', false), ('redundancy', 'Redundancy', false),
  ('dismissal', 'Dismissal', false), ('death', 'Death in service', false);

-- Is the person working on the day (active or on leave in one of their employments)?
create function hr_person_employed(p_person uuid, p_on date default current_date) returns boolean
language sql stable security definer as $$
  select exists (select 1 from employment e
                 where e.person_id = p_person
                   and coalesce((employment_status_on(e.id, p_on)).status, e.status) in ('active', 'on_leave'))
$$;
comment on function hr_person_employed(uuid, date) is 'HR-006: whether the person is active or on leave on the day in any employment.';

-- Why p_person may not take this open task, or null when they may. The process's own decider rules apply, so a
-- reassigned task never lands with someone who could not decide it: not the initiator or the subject, someone who
-- works here today, nobody who holds or already decided another step of the process (a second person means a second person),
-- and for a merit cycle nobody whose pay it changes. Later migrations add the rules of their processes.
create function hr_task_take_refusal(p_task uuid, p_person uuid) returns text
language plpgsql stable security definer as $$
declare t bp_task; i bp_instance; c uuid;
begin
  select * into t from bp_task where id = p_task;
  select * into i from bp_instance where id = t.bp_instance_id;
  if p_person is null then
    return 'nobody';
  end if;
  if p_person = i.initiator_person_id or p_person is not distinct from inbox_subject_person(i.id) then
    return 'the requester or the person it is about';
  end if;
  if not hr_person_employed(p_person) then
    return 'not working here today';
  end if;
  if exists (select 1 from bp_task x where x.bp_instance_id = i.id and x.id <> t.id and x.step_type in ('approval', 'review')
             and ((x.status = 'open' and x.assignee_person_id = p_person)
                  or (x.status = 'approved' and p_person in (x.decided_by, x.on_behalf_of_person_id)))) then
    return 'holds or decided another step of the process';
  end if;
  if i.bp_type = 'compensation_review' then
    select m.id into c from merit_cycle m where m.bp_instance_id = i.id;
    if c is not null and merit_decider_in_cycle(c, p_person, null) then
      return 'the merit cycle changes their own pay';
    end if;
  end if;
  return null;
end $$;
comment on function hr_task_take_refusal(uuid, uuid) is 'HR-006: why a person may not take a leaver''s open task (the process''s decider rules), or null.';

-- Who takes a leaver's open task: the first candidate the process's rules allow (hr_task_take_refusal), never the
-- leaver. Candidates, in order: holders of the task's HR role over the subject's orgs, or the managers above the
-- subject's team, nearest first; for a task about nobody, the managers above the leaver's team; then the HR owner.
-- All of these reach the subject by their scope, so they can see the task. Null when nobody qualifies: the plan says
-- so (HR-006-NO-TASK-OWNER) and the termination waits.
create function hr_term_new_assignee(p_task uuid, p_leaver_emp uuid) returns uuid
language plpgsql stable security definer as $$
declare t bp_task; i bp_instance; leaver uuid; subj uuid; orgs uuid[]; excl uuid[]; who uuid; h record; org uuid; n int := 0;
        role text;
begin
  select * into t from bp_task where id = p_task;
  select * into i from bp_instance where id = t.bp_instance_id;
  select person_id into leaver from employment where id = p_leaver_emp;
  subj := inbox_subject_person(i.id);
  excl := array_remove(array[leaver, i.initiator_person_id, subj], null);
  role := coalesce(t.owning_role, t.assignee_role);
  if subj is not null and role in ('hr_partner', 'hr_admin', 'payroll_admin') then
    orgs := array(select core_person_orgs(subj));
    -- The next holder each time one is refused (hr_role_approver gives one), at most 20 tries.
    loop
      n := n + 1;
      begin
        select r.assignee_person_id into who from hr_role_approver(role, orgs, excl) r where r.fallback_reason is null;
      exception when others then
        who := null;
      end;
      exit when who is null or n > 20;
      if hr_task_take_refusal(t.id, who) is null and who <> leaver then
        return who;
      end if;
      excl := excl || who;
    end loop;
  else
    if subj is not null then
      select a.supervisory_org_id into org from assignment a join employment e on e.id = a.employment_id
      where e.person_id = subj and a.valid_during @> current_date and upper_inf(a.recorded_during)
      order by e.is_primary desc limit 1;
    else
      select a.supervisory_org_id into org from assignment a
      where a.employment_id = p_leaver_emp and a.valid_during @> current_date and upper_inf(a.recorded_during) limit 1;
    end if;
    for h in select x.person_id, x.status from org_closure c join org_unit o on o.id = c.ancestor_id
             cross join lateral approver_holder(o.manager_position_id, current_date) x
             where c.descendant_id = org order by c.depth loop
      if h.status = 'active' and not (h.person_id = any (excl)) and hr_task_take_refusal(t.id, h.person_id) is null then
        return h.person_id;
      end if;
    end loop;
  end if;
  select p.id into who from approval_setting s join person p on p.public_id = s.value
  where s.key = 'hr_owner_public_id';
  if who is not null and not (who = any (excl)) and hr_task_take_refusal(t.id, who) is null then
    return who;
  end if;
  return null;
end $$;

-- The date a pending change takes effect (a payment's pay date), or null when it has none.
create function hr_term_pending_date(i bp_instance) returns date language plpgsql stable security definer as $$
begin
  return (i.input -> 'request' ->> case i.bp_type when 'request_one_time_payment' then 'payment_date' else 'effective_date' end)::date;
exception when invalid_datetime_format or datetime_field_overflow then
  return null;
end $$;

create function hr_term_plan(p_input jsonb, p_initiator uuid, p_check_access boolean) returns jsonb
language plpgsql stable security definer as $$
declare
  inp jsonb := coalesce(p_input, '{}'); emp employment; per person; last_day date; notice date; reason termination_reason;
  warns jsonb := '[]'; route jsonb := '[]'; orgs uuid[]; st employment_status; n int; ndays int; tasks jsonb; procs jsonb; roles jsonb;
  rv record; checklist jsonb; org uuid; about jsonb; delegs int; merit jsonb;
begin
  begin
    emp := (select e from employment e where e.id = (inp ->> 'employment_id')::uuid);
  exception when others then
    emp := null;
  end;
  if emp.id is null then
    raise exception 'termination: no employment %', left(inp ->> 'employment_id', 40) using errcode = 'invalid_parameter_value';
  end if;
  select * into per from person where id = emp.person_id;
  orgs := array(select core_person_orgs(emp.person_id));
  if p_check_access then
    if not hr_can_initiate('termination', orgs) or not core_can_employment(emp.id, 'employment') then
      raise exception 'termination: you may not terminate this worker' using errcode = 'insufficient_privilege';
    end if;
    if emp.person_id = p_initiator then
      raise exception 'termination: you cannot terminate your own employment here; resign through your manager or HR'
        using errcode = 'insufficient_privilege';
    end if;
  end if;
  begin
    last_day := (inp ->> 'last_day')::date;
    notice := (inp ->> 'notice_given_on')::date;
  exception when others then
    raise exception 'termination: last_day and notice_given_on are dates (YYYY-MM-DD)' using errcode = 'invalid_parameter_value';
  end;
  if last_day is null then
    raise exception 'termination: the last day is required' using errcode = 'invalid_parameter_value';
  end if;
  select * into reason from termination_reason where code = inp ->> 'reason_code';
  if reason.code is null then
    raise exception 'termination: reason_code is one of %', (select string_agg(code, ', ' order by code) from termination_reason)
      using errcode = 'invalid_parameter_value';
  end if;
  st := employment_status_on(emp.id, last_day);
  if emp.status not in ('active', 'on_leave') or coalesce(st.status, emp.status) not in ('active', 'on_leave') then
    warns := warns || hr_rule('HR-006-NOT-EMPLOYED', null, 'error', null,
               format('%s is %s on %s; only an active worker or one on leave can be terminated', per.preferred_name,
                      coalesce(st.status, emp.status), last_day));
  end if;
  if last_day < emp.hire_date then
    warns := warns || hr_rule('HR-006-BEFORE-HIRE', null, 'error', null,
               format('the last day %s is before the hire date %s', last_day, emp.hire_date));
  end if;
  if last_day < current_date then
    warns := warns || hr_rule('HR-006-BACKDATED', null, 'warning', jsonb_build_object('today', current_date),
               format('the last day %s is in the past: payroll may already have paid beyond it', last_day));
  end if;
  ndays := (select value from hr_event_setting where key = 'termination_notice_days');
  if notice is not null and notice > last_day then
    warns := warns || hr_rule('HR-006-NOTICE-AFTER-LAST-DAY', null, 'error', null, 'notice is given after the last day');
  elsif notice is not null and last_day - notice < ndays and reason.code not in ('death', 'mutual_agreement') then
    warns := warns || hr_rule('HR-006-SHORT-NOTICE', null, 'warning', jsonb_build_object('days', ndays),
               format('%s days of notice, under the %s-day minimum: check the contract and any pay in lieu', last_day - notice, ndays));
  elsif notice is null and reason.code not in ('death') then
    warns := warns || hr_rule('HR-006-NO-NOTICE-DATE', null, 'info', null, 'no notice date given: the notice period cannot be checked');
  end if;
  select count(*) into n from assignment a where a.manager_employment_id = emp.id and a.valid_during @> greatest(last_day + 1, current_date)
    and upper_inf(a.recorded_during);
  if n > 0 then
    warns := warns || hr_rule('HR-006-MANAGER-LEAVES', null, 'warning', jsonb_build_object('reports', n),
               format('%s manages %s people: their manager seat is empty from %s until it is filled', per.preferred_name, n, last_day + 1));
  end if;

  -- What approval will move, with nothing changed now.
  tasks := (select coalesce(jsonb_agg(jsonb_build_object('task_id', t.id, 'process', i.bp_type, 'step', t.step_key,
                                                          'to_person_id', hr_term_new_assignee(t.id, emp.id),
                                                          'to_name', (select preferred_name from person where id = hr_term_new_assignee(t.id, emp.id)))
                                        order by t.created_at), '[]')
            from bp_task t join bp_instance i on i.id = t.bp_instance_id
            where t.assignee_person_id = emp.person_id and t.status = 'open');
  procs := (select coalesce(jsonb_agg(jsonb_build_object('bp_instance_id', i.id, 'process', i.bp_type, 'started', i.created_at)
                                        order by i.created_at), '[]')
            from bp_instance i where i.initiator_person_id = emp.person_id and i.status in ('draft', 'in_progress')
              and i.bp_type <> 'compensation_review'
              and not exists (select 1 from bp_decision_hook k where k.bp_type = i.bp_type));
  -- The leaver's lines in merit cycles that take effect after the last day are dropped (nothing would be left to pay).
  merit := (select coalesce(jsonb_agg(jsonb_build_object('cycle_id', c.id, 'effective', c.effective_date) order by c.effective_date), '[]')
            from merit_line l join merit_cycle c on c.id = l.cycle_id
            where l.employment_id = emp.id and l.proposed_amount is not null and c.status in ('open', 'submitted')
              and c.effective_date > last_day);
  -- Pending changes about the leaver that take effect after the last day: nothing would be left to change.
  about := (select coalesce(jsonb_agg(jsonb_build_object('bp_instance_id', x.id, 'process', x.bp_type, 'effective', x.d)
                                       order by x.created_at), '[]')
            from (select i.id, i.bp_type, i.created_at, hr_term_pending_date(i) as d from bp_instance i
                  where i.status in ('draft', 'in_progress')
                    and i.bp_type in ('change_job', 'request_compensation_change', 'request_one_time_payment')
                    and i.input -> 'request' ->> 'employment_id' = emp.id::text) x
            where x.d is null or x.d > last_day);
  select count(*) into delegs from task_delegation d
  where d.revoked_at is null and emp.person_id in (d.delegator_person_id, d.delegate_person_id)
    and upper(d.valid_during) > last_day + 1;
  roles := (select coalesce(jsonb_agg(jsonb_build_object('role', ra.role_code, 'scope', ra.scope) order by ra.role_code), '[]')
            from role_assignment ra join assignment a on a.position_id = ra.position_id
            where a.employment_id = emp.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
              and ra.valid_during @> current_date);
  checklist := (select jsonb_agg(jsonb_build_object('item', t.label, 'owner_role', t.owner_role, 'due', last_day + t.due_offset_days)
                                 order by t.sort) from checklist_template t where t.kind = 'offboarding');
  if exists (select 1 from jsonb_array_elements(tasks) x where x ->> 'to_person_id' is null) then
    warns := warns || hr_rule('HR-006-NO-TASK-OWNER', null, 'error', null,
               'nobody other than the leaver can take one of their open tasks: set approval_setting hr_owner_public_id');
  end if;

  -- The review: an HR partner over the worker, never the requester or the leaver.
  begin
    select r.assignee_person_id, r.fallback_reason into rv from hr_role_approver('hr_partner', orgs, array[p_initiator, emp.person_id]) r;
    route := jsonb_build_array(jsonb_build_object('step_key', 'hr_review', 'type', 'approval', 'role', 'hr_partner',
               'assignee_person_id', rv.assignee_person_id, 'fallback_reason', rv.fallback_reason,
               'assignee_name', (select preferred_name from person where id = rv.assignee_person_id)));
  exception when others then
    warns := warns || hr_rule('HR-006-NO-REVIEWER', null, 'error', null,
               'no HR partner other than the requester and the leaver can review this termination');
  end;
  select a.supervisory_org_id into org from assignment a where a.employment_id = emp.id and upper_inf(a.recorded_during)
    and a.valid_during @> least(last_day, greatest(current_date, emp.hire_date)) limit 1;

  return jsonb_build_object(
    'bp_type', 'termination', 'effective_date', last_day,
    'person', jsonb_build_object('person_id', per.id, 'employment_id', emp.id, 'name', per.preferred_name,
                                 'worker_number', emp.worker_number, 'public_id', per.public_id),
    'last_day', last_day, 'terminated_from', last_day + 1, 'reason_code', reason.code, 'reason_label', reason.label,
    'voluntary', reason.voluntary, 'notice_given_on', notice,
    'notice_days', case when notice is not null then last_day - notice end, 'notice_minimum_days', ndays,
    'changes', jsonb_build_array(jsonb_build_object('field', 'status', 'label', 'Status',
                                                    'from', coalesce(st.status, emp.status), 'to', 'terminated from ' || (last_day + 1))),
    'tasks_to_reassign', tasks, 'processes_to_cancel', procs, 'processes_about_to_cancel', about,
    'delegations_to_end', delegs, 'merit_lines_to_drop', merit, 'roles_held', roles, 'offboarding', checklist,
    'outbox', jsonb_build_array('provision.account_close', 'payroll.final_pay'),
    'route', route, 'warnings', warns,
    'blocked', exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' = 'error'),
    'summary', format('Terminate %s (%s): last day %s, %s. %s open task(s) reassigned, %s process(es) cancelled.',
                      per.preferred_name, emp.worker_number, last_day, lower(reason.label), jsonb_array_length(tasks),
                      jsonb_array_length(procs) + jsonb_array_length(about))
             || case when exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info')
                     then ' Warnings: ' || (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info') || '.'
                     else '' end);
end $$;
comment on function hr_term_plan(jsonb, uuid, boolean) is 'HR-006: the plan of a termination: last day, notice checks, the tasks to reassign, processes to cancel, roles held and the offboarding checklist. Writes nothing.';

-- End a bitemporal table's current rows for an employment at the end of the last day, under the termination event.
create function hr_term_end_rows(p_table text, p_employment uuid, p_until date, p_event bigint) returns void
language plpgsql volatile security definer as $$
declare r record; cols text;
begin
  select string_agg(quote_ident(column_name), ', ' order by ordinal_position) into cols
  from information_schema.columns where table_schema = current_schema() and table_name = p_table
    and column_name not in ('id', 'valid_during', 'recorded_during', 'event_id');
  for r in execute format('select id, valid_during from %I where employment_id = $1 and upper_inf(recorded_during)
                             and (upper(valid_during) > $2 or upper_inf(valid_during)) for update', p_table)
           using p_employment, p_until loop
    execute format('update %I set recorded_during = tstzrange(lower(recorded_during), now()) where id = $1', p_table) using r.id;
    if lower(r.valid_during) < p_until then
      execute format('insert into %I (%s, valid_during, event_id) select %s, daterange(lower(valid_during), $2), $3 from %I where id = $1',
                     p_table, cols, cols, p_table) using r.id, p_until, p_event;
    end if;
  end loop;
end $$;

create function hr_term_apply(i bp_instance) returns bigint language plpgsql volatile security definer as $$
declare inp jsonb := i.input -> 'request'; plan jsonb; emp uuid; per uuid; d date; ev bigint; t record; who uuid; n int := 0;
begin
  plan := hr_term_plan(inp, i.initiator_person_id, false);
  if (plan ->> 'blocked')::boolean then
    raise exception 'termination: the approved termination can no longer be applied: %',
      (select string_agg(w ->> 'message', ' ') from jsonb_array_elements(plan -> 'warnings') w where w ->> 'severity' = 'error')
      using errcode = 'check_violation';
  end if;
  emp := (inp ->> 'employment_id')::uuid;
  per := (plan -> 'person' ->> 'person_id')::uuid;
  d := (plan ->> 'last_day')::date;
  perform pg_advisory_xact_lock(hashtext('hr_rebuild:' || emp));
  ev := core_insert_event('worker.terminated', 'employment', emp, d,
          jsonb_build_object('reason', plan ->> 'reason_code', 'last_day', d, 'voluntary', (plan ->> 'voluntary')::boolean,
                             'warnings', (select coalesce(jsonb_agg(w ->> 'rule_id'), '[]') from jsonb_array_elements(plan -> 'warnings') w)),
          null, plan ->> 'reason_code', inp ->> 'reason', i.id, null, null, null);
  perform employment_terminate(emp, d, ev);
  perform hr_term_end_rows('assignment', emp, d + 1, ev);
  perform hr_term_end_rows('org_assignment', emp, d + 1, ev);
  perform hr_term_end_rows('compensation', emp, d + 1, ev);

  -- Open tasks go to someone who can act on them; the leaver's own processes in flight are cancelled.
  insert into checklist_writing (xact) values (txid_current()) on conflict do nothing;
  for t in select x.id from bp_task x where x.assignee_person_id = per and x.status = 'open' for update loop
    who := hr_term_new_assignee(t.id, emp);
    if who is null or who = per then
      raise exception 'termination: nobody other than the leaver can take task %', t.id using errcode = 'check_violation';
    end if;
    update bp_task set assignee_person_id = who, normal_assignee_person_id = per, fallback_reason = null where id = t.id;
    insert into task_reassignment (bp_task_id, from_person_id, to_person_id, reason, event_id) values (t.id, per, who, 'leaver', ev);
    n := n + 1;
  end loop;
  delete from checklist_writing where xact = txid_current();
  -- Cancelled with their open tasks: the leaver's own processes, except those an area module decides through a hook
  -- (0039; a time sheet still needs approving for final pay), and changes about the leaver dated after the last day.
  for t in select x.id from bp_instance x
           where x.status in ('draft', 'in_progress') and x.id <> i.id
             and ((x.initiator_person_id = per and x.bp_type <> 'compensation_review'
                   and not exists (select 1 from bp_decision_hook k where k.bp_type = x.bp_type))
                  or x.id in (select (a ->> 'bp_instance_id')::uuid from jsonb_array_elements(plan -> 'processes_about_to_cancel') a))
           for update loop
    update bp_task set status = 'cancelled' where bp_instance_id = t.id and status = 'open';
    update bp_instance set status = 'cancelled' where id = t.id;
  end loop;
  -- The leaver's merit lines dated after the last day are dropped; the cycle itself goes on for everyone else (a merit
  -- cycle the leaver opened is not cancelled either: it is other people's pay, and a step sent back to the opener is
  -- moved like any task that reaches a leaver).
  update merit_line l set proposed_amount = null, note = 'Dropped: the worker leaves on ' || d || '.', set_at = now()
  from merit_cycle c
  where c.id = l.cycle_id and l.employment_id = emp and l.proposed_amount is not null and c.status in ('open', 'submitted')
    and c.effective_date > d;
  -- Payments dated after the last day are withdrawn (a terminated employment is not paid them).
  update one_time_payment set recorded_during = tstzrange(lower(recorded_during), now())
  where employment_id = emp and pay_date > d and upper_inf(recorded_during);
  -- Delegations to or from the leaver that run past the last day end now (inbox_access also refuses a delegate who
  -- no longer works here).
  for t in select x.id, x.delegator_person_id, x.delegate_person_id, x.event_id from task_delegation x
           where x.revoked_at is null and per in (x.delegator_person_id, x.delegate_person_id)
             and upper(x.valid_during) > d + 1 for update loop
    perform core_insert_event('inbox.delegation_revoked', 'person', t.delegator_person_id, current_date,
              jsonb_build_object('delegation_id', t.id, 'delegate', t.delegate_person_id, 'reason', 'leaver'), null, null, null,
              i.id, t.event_id, null, null);
    update task_delegation set revoked_at = now() where id = t.id;
  end loop;

  -- Ids only: the systems that act on these read what they need under their own grants.
  insert into outbox (topic, event_id, subject_id, payload) values
    ('provision.account_close', ev, emp, jsonb_build_object('employment_id', emp, 'person_id', per, 'from', d + 1, 'event_id', ev)),
    ('payroll.final_pay', ev, emp, jsonb_build_object('employment_id', emp, 'last_day', d, 'event_id', ev));
  perform checklist_create(emp, 'offboarding', d, i.id, ev);
  return ev;
end $$;
comment on function hr_term_apply(bp_instance) is 'HR-006: apply an approved termination: worker.terminated, status and rows ended, tasks reassigned, own processes cancelled, outbox rows and the offboarding checklist.';

-- The 0058 fallback reason check allows the reasons the inbox uses; a reassigned task keeps the leaver as its normal
-- assignee with no fallback reason, so nothing to widen.

-- ---------------------------------------------------------------------------------------------------------------
-- The dispatchers, guard and hooks of 0063 with termination added, and the onboarding checklist on an approved hire.
create or replace function hr_event_plan_base(p_type text, p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language sql stable security definer as $$
  select case when p_type in ('request_compensation_change', 'request_one_time_payment')
              then hr_pay_plan(p_type, p_input, p_initiator, p_check_access)
              when p_type = 'compensation_review' then merit_review_plan(p_input, p_initiator, p_check_access)
              when p_type = 'termination' then hr_term_plan(p_input, p_initiator, p_check_access)
              else hr_event_plan_reciprocal(p_type, p_input, p_initiator,
                                            hr_event_plan_staffing(p_type, p_input, p_initiator, p_check_access)) end
$$;
comment on function hr_event_plan_base(text, jsonb, uuid, boolean) is 'HR-002, HR-012 and HR-006: the plan of an HR event, by type (hr_event_plan_staffing, hr_pay_plan, merit_review_plan or hr_term_plan). HR-019 wraps it as hr_event_plan.';

-- A termination submits like a pay change: one employment, the plan's route as tasks (hr_pay_submit is generic).
create or replace function hr_event_submit(p_type text, p_input jsonb, p_dry_run boolean, p_idempotency_key text)
returns jsonb language plpgsql volatile security definer as $$
begin
  if p_type in ('request_compensation_change', 'request_one_time_payment', 'termination') then
    return hr_pay_submit(p_type, p_input, p_dry_run, p_idempotency_key);
  end if;
  if p_type = 'compensation_review' then
    return merit_review_submit(p_input, p_dry_run, p_idempotency_key);
  end if;
  return hr_event_submit_staffing(p_type, p_input, p_dry_run, p_idempotency_key);
end $$;

create or replace function hr_event_apply(i bp_instance) returns bigint language plpgsql volatile security definer as $$
begin
  if i.bp_type in ('request_compensation_change', 'request_one_time_payment') then
    return hr_pay_apply(i);
  end if;
  if i.bp_type = 'compensation_review' then
    return merit_review_apply(i);
  end if;
  if i.bp_type = 'termination' then
    return hr_term_apply(i);
  end if;
  return hr_event_apply_staffing(i);
end $$;

create or replace function hr_event_guard() returns trigger language plpgsql security definer as $$
declare typ text;
begin
  if not core_in_session() or exists (select 1 from hr_event_writing where xact = txid_current()) then
    return new;
  end if;
  if tg_table_name = 'bp_instance' then
    typ := new.bp_type;
  else
    select bp_type into typ from bp_instance where id = new.bp_instance_id;
  end if;
  if typ is null or typ not in ('hire', 'change_job', 'reorganization', 'request_compensation_change', 'request_one_time_payment',
                                'compensation_review', 'termination') then
    return new;
  end if;
  -- The inbox's own send-back flow: the to-do it creates for the requester, and the step asked again after it.
  if tg_table_name = 'bp_task' then
    if (new.step_key like '%:resubmit' and new.step_type = 'todo')
       or exists (select 1 from bp_task x where x.bp_instance_id = new.bp_instance_id
                  and x.step_key = new.step_key || ':resubmit' and x.status = 'done') then
      return new;
    end if;
  end if;
  raise exception '% is started with %, which checks who may start it and posts its approvals', typ,
    case when typ = 'reorganization' then 'hr_reorg_submit()' else 'hr_event()' end
    using errcode = 'insufficient_privilege';
end $$;

create or replace function hr_event_task_decided() returns trigger language plpgsql security definer as $$
declare i bp_instance;
begin
  if new.status is not distinct from old.status or new.status <> 'approved' then
    return null;
  end if;
  select * into i from bp_instance where id = new.bp_instance_id for update;
  if i.bp_type not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment', 'compensation_review',
                       'termination')
     or i.status <> 'in_progress' then
    return null;
  end if;
  if exists (select 1 from bp_task where bp_instance_id = i.id and status = 'open') then
    return null;
  end if;
  if exists (select 1 from jsonb_array_elements_text(i.input -> 'route') k
             where not exists (select 1 from bp_task x where x.bp_instance_id = i.id and x.step_key = k and x.status = 'approved')) then
    return null;
  end if;
  update bp_instance set status = 'approved' where id = i.id;
  return null;
end $$;

-- Approved: as 0063, plus the termination (its own rebuild lock in hr_term_apply) and an onboarding checklist for a
-- hire once its employment exists.
create or replace function hr_event_instance_approved() returns trigger language plpgsql security definer as $$
declare ev bigint; e event_log;
begin
  if new.bp_type not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment', 'compensation_review',
                         'termination')
     or new.status is not distinct from old.status then
    return new;
  end if;
  if old.status = 'completed' then
    new.status := 'completed';
    return new;
  end if;
  if new.bp_type = 'compensation_review' and new.status in ('denied', 'cancelled', 'rescinded') then
    update merit_cycle set status = 'denied' where bp_instance_id = new.id and status = 'submitted';
    return new;
  end if;
  if new.status = 'approved' then
    if new.bp_type not in ('hire', 'compensation_review', 'termination') then
      perform pg_advisory_xact_lock(hashtext('hr_rebuild:' || (new.input -> 'request' ->> 'employment_id')));
    end if;
    insert into hr_staffing_writing (xact) values (txid_current()) on conflict do nothing;
    ev := hr_event_apply(new);
    delete from hr_staffing_writing where xact = txid_current();
    new.status := 'completed';
    if new.subject_id is null and new.bp_type <> 'compensation_review' then
      new.subject_type := 'employment';
      new.subject_id := (select subject_id from event_log where id = ev);
    end if;
    if new.bp_type = 'hire' then
      select * into e from event_log where id = ev;
      perform checklist_create(e.subject_id, 'onboarding', e.effective_date, new.id, ev);
    end if;
  end if;
  return new;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- A leaver decides nothing: inbox_access (0020) as before, and an approval or review is open only to someone who
-- works here on the day, whether they hold the task, its role, or a delegation. The sign-in stays valid until the
-- account is closed (provision.account_close), so the inbox does not wait for that.
create or replace function inbox_access(p_task uuid, p_person uuid, p_on date default current_date,
                                        out allowed boolean, out on_behalf_of uuid, out delegation_id bigint)
language plpgsql stable security definer as $$
declare t bp_task; i bp_instance;
begin
  allowed := false;
  select * into t from bp_task where id = p_task;
  select * into i from bp_instance where id = t.bp_instance_id;
  if t.id is null or p_person is null then
    return;
  end if;
  -- Nobody approves or reviews a process they started or that is about them (a to-do, such as resubmitting what
  -- was sent back, is theirs to do).
  if t.step_type in ('approval', 'review')
     and (p_person = i.initiator_person_id or p_person is not distinct from inbox_subject_person(i.id)) then
    return;
  end if;
  if t.step_type in ('approval', 'review') and not hr_person_employed(p_person, p_on) then
    return;
  end if;
  -- A role task goes to holders of that role who may see the person it is about (core_has_role alone ignores the
  -- role's org scope).
  if t.assignee_person_id = p_person
     or (t.assignee_person_id is null and t.assignee_role is not null and p_person = core_person_id()
         and core_has_role(t.assignee_role)
         and (inbox_subject_person(i.id) is null or core_can(inbox_subject_person(i.id), 'employment'))) then
    allowed := true;
    return;
  end if;
  -- A delegate acts only while they work here, whatever the step.
  if not hr_person_employed(p_person, p_on) then
    return;
  end if;
  select d.id, d.delegator_person_id into delegation_id, on_behalf_of
  from task_delegation d
  where d.delegate_person_id = p_person and d.delegator_person_id = t.assignee_person_id and d.revoked_at is null
    and d.valid_during @> p_on and (d.bp_types is null or i.bp_type = any (d.bp_types))
    and hr_person_employed(d.delegator_person_id, p_on)
  order by d.id limit 1;
  allowed := delegation_id is not null;
end $$;

-- Someone whose termination is approved and whose last day is today or later, with no other employment going on:
-- their employment and the worker.terminated event.
create function hr_person_leaving(p_person uuid, out employment_id uuid, out event_id bigint, out last_day date)
language sql stable security definer as $$
  select e.id, ev.id, ev.effective_date from employment e
  join event_log ev on ev.subject_type = 'employment' and ev.subject_id = e.id and ev.event_type = 'worker.terminated'
  where e.person_id = p_person and ev.effective_date >= current_date
    and not exists (select 1 from employment o where o.person_id = p_person and o.id <> e.id and o.status in ('active', 'on_leave')
                    and not exists (select 1 from event_log x where x.subject_type = 'employment' and x.subject_id = o.id
                                                             and x.event_type = 'worker.terminated'))
  order by ev.id desc limit 1
$$;
comment on function hr_person_leaving(uuid) is 'HR-006: the employment, termination event and last day of someone whose approved termination is still ahead (or today); no rows otherwise.';

-- A task that reaches a leaver after their termination was approved moves, as their open tasks did at the approval:
-- otherwise it would wait with them and be stranded after the last day. It runs at commit (a deferred constraint
-- trigger), once every step of the process exists, so the process's rules see who holds the other steps and one person
-- never ends up with two. A to-do on the leaver's own process (a sent-back request to resubmit) stays with the leaver:
-- it is theirs to do, and handing it to a decider would let them both write and approve it. When nobody the process
-- allows can take a task, it stays too, and a task_reassignment row with no new owner records it for HR.
create function hr_task_to_leaver() returns trigger language plpgsql security definer as $$
declare l record; who uuid; mine boolean; t bp_task; i bp_instance;
begin
  select * into t from bp_task where id = new.id for update;
  if t.status is distinct from 'open' or t.assignee_person_id is null
     or t.assignee_person_id is distinct from new.assignee_person_id then
    return null;
  end if;
  select * into l from hr_person_leaving(t.assignee_person_id);
  if l.employment_id is null then
    return null;
  end if;
  select * into i from bp_instance where id = t.bp_instance_id;
  if t.step_type not in ('approval', 'review') and i.initiator_person_id = t.assignee_person_id then
    return null;
  end if;
  who := hr_term_new_assignee(t.id, l.employment_id);
  if who = t.assignee_person_id then
    return null;
  end if;
  mine := not exists (select 1 from checklist_writing where xact = txid_current());
  insert into checklist_writing (xact) values (txid_current()) on conflict do nothing;
  if who is null then
    insert into task_reassignment (bp_task_id, from_person_id, to_person_id, reason, event_id)
    values (t.id, t.assignee_person_id, null, 'leaver_no_owner', l.event_id);
  else
    update bp_task set assignee_person_id = who, normal_assignee_person_id = t.assignee_person_id, fallback_reason = null
    where id = t.id;
    insert into task_reassignment (bp_task_id, from_person_id, to_person_id, reason, event_id)
    values (t.id, t.assignee_person_id, who, 'leaver', l.event_id);
  end if;
  if mine then
    delete from checklist_writing where xact = txid_current();
  end if;
  return null;
end $$;
create constraint trigger bp_task_to_leaver after insert on bp_task deferrable initially deferred
  for each row execute function hr_task_to_leaver();

-- A backstop at decision time for the HR processes: nobody approves a step of a process when they approved (or a
-- delegate approved for them) another of its approval or review steps. A second person means a second person,
-- however the tasks were routed or moved.
create function hr_task_one_approver_check() returns trigger language plpgsql security definer as $$
declare ty text;
begin
  if new.status is distinct from 'approved' or old.status is not distinct from 'approved'
     or new.step_type not in ('approval', 'review') then
    return new;
  end if;
  select bp_type into ty from bp_instance where id = new.bp_instance_id;
  if ty not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment', 'compensation_review',
                'termination', 'pay_correction') then
    return new;
  end if;
  if exists (select 1 from bp_task x where x.bp_instance_id = new.bp_instance_id and x.id <> new.id
             and x.step_type in ('approval', 'review') and x.status = 'approved'
             and array_remove(array[x.decided_by, x.on_behalf_of_person_id], null)
                 && array_remove(array[new.decided_by, new.on_behalf_of_person_id], null)) then
    raise exception 'inbox: you approved another step of this process (or it was approved for you); a second person must decide this one'
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger bp_task_one_approver before update of status on bp_task for each row execute function hr_task_one_approver_check();

-- A delegation to or from a leaver ends by their last day.
create function hr_delegation_leaver_check() returns trigger language plpgsql security definer as $$
declare l record;
begin
  for l in select x.* from (values (new.delegator_person_id), (new.delegate_person_id)) v (p)
           cross join lateral hr_person_leaving(v.p) x where x.employment_id is not null loop
    if upper(new.valid_during) > l.last_day + 1 then
      raise exception 'inbox_delegate: a delegation involving someone who leaves on % must end by then', l.last_day
        using errcode = 'check_violation';
    end if;
  end loop;
  return new;
end $$;
create trigger task_delegation_leaver before insert on task_delegation for each row execute function hr_delegation_leaver_check();

-- The 0059 event guard, plus terminations and checklist events: in a session, worker.terminated only from an
-- approved termination (the hr_staffing_writing marker) and checklist.% only from the checklist functions (the
-- checklist_writing marker); a load login writes neither, nor rescinds or corrects them. Feed consumers (SEC-016,
-- HR-009) can then trust a worker.terminated row.
create or replace function hr_staffing_event_guard() returns trigger language plpgsql security definer as $$
declare
  marked boolean := exists (select 1 from hr_staffing_writing where xact = txid_current());
  types text[] := array['worker.hired%', 'job.changed%', 'pay.changed%', 'pay.one_time_payment%', 'worker.terminated%'];
  loader boolean := (pg_has_role(session_user, 'core_loader', 'member') or pg_has_role(session_user, 'core_hr_loader', 'member'))
                    and not coalesce((select r.rolsuper from pg_roles r where r.rolname = session_user), false);
begin
  if new.event_type like 'checklist.%'
     or exists (select 1 from event_log x where x.id in (new.corrects_event_id, new.rescinds_event_id) and x.event_type like 'checklist.%') then
    if loader then
      raise exception 'event_log: a load cannot write checklist events' using errcode = 'insufficient_privilege';
    end if;
    if core_in_session() and not exists (select 1 from checklist_writing where xact = txid_current()) then
      raise exception 'event_log: checklist events are recorded by checklist_item_confirm only' using errcode = 'insufficient_privilege';
    end if;
    return new;
  end if;
  if loader and new.event_type like 'worker.terminated%' then
    raise exception 'event_log: a load cannot record a termination; terminate through hr_event' using errcode = 'insufficient_privilege';
  end if;
  if marked then
    return new;
  end if;
  if core_in_session()
     and (new.event_type like any (types)
          or exists (select 1 from event_log x where x.id in (new.corrects_event_id, new.rescinds_event_id)
                     and x.event_type like any (types))) then
    raise exception 'event_log: hires, job changes and terminations are recorded by hr_event, hr_correct and hr_rescind only (pay changes and one-time payments by hr_event)'
      using errcode = 'insufficient_privilege';
  end if;
  -- HR-031: a load login (no session) never rescinds or corrects these events.
  if (new.corrects_event_id is not null or new.rescinds_event_id is not null) and loader
     and exists (select 1 from event_log x where x.id in (new.corrects_event_id, new.rescinds_event_id)
                 and x.event_type like any (types)) then
    raise exception 'event_log: a load cannot rescind or correct a hire, job change, pay event or termination; use hr_rescind or hr_correct'
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['checklist_guard()', 'checklist_visible(uuid)', 'checklist_owner(text, uuid, date)',
                           'checklist_create(uuid, text, date, uuid, bigint)', 'checklist_may_confirm(checklist_item)',
                           'checklist_item_confirm(uuid, text)', 'checklist_view(uuid)', 'checklist_overdue()',
                           'hr_person_employed(uuid, date)', 'hr_task_take_refusal(uuid, uuid)',
                           'hr_term_pending_date(bp_instance)', 'inbox_access(uuid, uuid, date)', 'hr_staffing_event_guard()',
                           'hr_person_leaving(uuid)', 'hr_task_to_leaver()', 'hr_task_one_approver_check()', 'hr_delegation_leaver_check()',
                           'hr_term_new_assignee(uuid, uuid)', 'hr_term_plan(jsonb, uuid, boolean)',
                           'hr_term_end_rows(text, uuid, date, bigint)', 'hr_term_apply(bp_instance)',
                           'hr_event_plan_base(text, jsonb, uuid, boolean)', 'hr_event_submit(text, jsonb, boolean, text)',
                           'hr_event_apply(bp_instance)', 'hr_event_guard()', 'hr_event_task_decided()',
                           'hr_event_instance_approved()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function checklist_item_confirm(uuid, text), checklist_view(uuid), checklist_overdue(),
  checklist_visible(uuid) to core_app;
