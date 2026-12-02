-- HR-005, migration 0030: time off on a ledger. The HR-021 slice (0010) gave one plan with a fixed opening balance;
-- this makes the balance the sum of dated ledger lines, adds the plan's rules (a yearly entitlement granted up front
-- or monthly, carry-over with a cap, carried days that expire), a projection to any future date shown line by line,
-- the team's overlapping absences for the approver, and cancelling a request with a reversing line.
--
-- * leave_plan gains entitlement_days, accrual ('upfront' or 'monthly'), carryover_max (null: no cap),
--   carryover_expiry_months (null: carried days never expire) and starts_on (rules apply from then; earlier years are
--   not rebuilt). ANNUAL: 25 days up front each calendar year, at most 5 carried over, expiring after 3 months.
-- * leave_ledger gains the rule lines: grant, accrual, expiry, plus cancelled (the reversal of a taken line) and
--   adjustment. A line is never edited or deleted. leave_schedule(employment, plan, to) works out every line up to a
--   date: posted ones, rule lines due but not yet posted, projected ones, and pending requests.
-- * leave_accrue(as_of) posts the rule lines that are due (a daily job; leave_submit posts the requester's own first,
--   and the seed runs it once). leave_balance_of: balance = the sum of the person's ledger lines (check:
--   leave_balance_check() returns no rows), available = balance + due - pending.
-- * leave_lines(date, plan, employment) is the balance line by line with a running total, to today or a future date.
-- * leave_team_overlap(request): approved or pending absences in the requester's team that overlap the request.
-- * leave_cancel(request, reason, dry_run): a pending request is withdrawn; an approved one gets a 'cancelled' line
--   that reverses its 'taken' line. The requester may cancel leave not yet started; started leave is HR's. Agents
--   may preview only (Correct Time Off is draft_only, SEC-002).
-- * Posted rule lines are the record: a request line that would land before one (approved late, or cancelled after
--   the year closed) is dated today. Known limits: no pro-rating, calendar plan years, a request counts on its start
--   date, and changing a plan's rules later adds lines rather than replacing posted ones.

alter table leave_plan
  add column entitlement_days numeric(6,2) not null default 0 check (entitlement_days >= 0),
  add column accrual text not null default 'upfront' check (accrual in ('upfront', 'monthly')),
  add column carryover_max numeric(6,2) check (carryover_max >= 0),
  add column carryover_expiry_months int check (carryover_expiry_months between 1 and 11),  -- expires within the year
  add column starts_on date not null default date_trunc('year', current_date)::date;
comment on column leave_plan.opening_balance is 'HR-021 only: replaced by entitlement_days and ledger lines (HR-005). Kept for old readers.';
update leave_plan set entitlement_days = opening_balance, accrual = 'upfront', carryover_max = 5, carryover_expiry_months = 3
where code = 'ANNUAL';

alter table leave_ledger drop constraint leave_ledger_entry_type_check;
alter table leave_ledger add constraint leave_ledger_entry_type_check
  check (entry_type in ('taken', 'cancelled', 'grant', 'accrual', 'expiry', 'adjustment'));
alter table leave_ledger alter column leave_request_id drop not null, alter column bp_task_id drop not null,
  alter column submit_event_id drop not null, alter column decision_event_id drop not null;
alter table leave_ledger add column note text,
  add column event_id bigint references event_log;              -- the leave.accrued event behind a rule line
-- A request's lines (taken, and cancelled when it is reversed) carry the request, its task and both events; rule
-- lines carry none.
alter table leave_ledger add constraint leave_ledger_request_lines check (
  (entry_type in ('taken', 'cancelled')) = (leave_request_id is not null)
  and (leave_request_id is null or (bp_task_id is not null and submit_event_id is not null and decision_event_id is not null))
  and (entry_type not in ('grant', 'accrual', 'expiry') or event_id is not null));
create unique index leave_ledger_rule_once on leave_ledger (employment_id, plan_code, entry_type, effective_date)
  where leave_request_id is null and entry_type in ('grant', 'accrual', 'expiry');
create index leave_ledger_employment on leave_ledger (employment_id, plan_code, effective_date);

-- A request line dated before a rule line already posted (approved late, or cancelled after the year closed) is
-- dated today instead: posted carry-over and expiry figures are the record and are never worked out again, so a
-- late line must not reach back behind them (it would take or give the same days twice).
create function leave_ledger_date_late_lines() returns trigger language plpgsql security definer as $$
declare last_rule date;
begin
  if new.entry_type in ('taken', 'cancelled', 'adjustment') then
    select max(l.effective_date) into last_rule from leave_ledger l
    where l.employment_id = new.employment_id and l.plan_code = new.plan_code and l.leave_request_id is null
      and l.entry_type in ('grant', 'accrual', 'expiry') and l.effective_date <= current_date;
    if last_rule is not null and new.effective_date < last_rule then
      new.note := coalesce(new.note || ' ', '') || format('(dated %s, after the plan lines already posted on %s)', new.effective_date, last_rule);
      new.effective_date := current_date;
    end if;
  end if;
  return new;
end $$;
create trigger leave_ledger_late_lines before insert on leave_ledger for each row execute function leave_ledger_date_late_lines();
comment on table leave_ledger is 'Leave balance movements (owner: HR). The balance is their sum. Taken and cancelled lines link the request, its task and events; grant, accrual and expiry lines come from the plan rules (leave_accrue). Never edited or deleted.';

alter table leave_request add column cancel_event_id bigint references event_log;
do $$ declare c text; begin
  -- 0010's unnamed checks on status, and on status against decision_event_id.
  for c in select conname from pg_constraint where conrelid = 'leave_request'::regclass and contype = 'c'
           and (pg_get_constraintdef(oid) like '%decision_event_id IS NULL%' or pg_get_constraintdef(oid) like '%''denied''%') loop
    execute format('alter table leave_request drop constraint %I', c);
  end loop;
end $$;
alter table leave_request add constraint leave_request_status_check
  check (status in ('submitted', 'approved', 'denied', 'cancelled'));
alter table leave_request add constraint leave_request_decided_check check (
  (status = 'submitted') = (decision_event_id is null and cancel_event_id is null)
  and (status = 'cancelled') = (cancel_event_id is not null));

-- ---------------------------------------------------------------------------------------------------------------
-- Every line of one employment's plan up to p_to: posted lines, the plan's rule lines (posted, due or projected),
-- and pending requests. status: posted, due (a rule line on or before today not yet posted), projected, pending.
create function leave_schedule(p_employment uuid, p_plan text, p_to date)
returns table (effective_date date, entry_type text, days numeric, status text, note text, leave_request_id uuid, ledger_id bigint)
language plpgsql stable security definer as $$
declare
  pl leave_plan; e employment; s date; stop date; y int; ys date; first boolean; bal numeric; carried numeric;
  amt numeric; used numeric; d date; k int; xd date;
  r_date date[] := '{}'; r_type text[] := '{}'; r_days numeric[] := '{}'; r_note text[] := '{}'; r_id bigint[] := '{}';
  posted leave_ledger;
begin
  select * into pl from leave_plan where code = p_plan;
  select * into e from employment where id = p_employment;
  if pl.code is null or e.id is null then
    return;
  end if;
  s := greatest(pl.starts_on, e.hire_date);
  stop := least(p_to, coalesce(e.termination_date, p_to));
  y := extract(year from s)::int;
  while pl.entitlement_days > 0 and make_date(y, 1, 1) <= stop loop
    ys := make_date(y, 1, 1);
    first := y = extract(year from s)::int;
    carried := 0;
    if not first then
      -- Year end: what is left carries over up to the cap; the rest expires on the first day of the year.
      bal := coalesce((select sum(l.days) from leave_ledger l where l.employment_id = p_employment and l.plan_code = p_plan
                         and l.entry_type not in ('grant', 'accrual', 'expiry') and l.effective_date < ys), 0)
             + coalesce((select sum(x) from unnest(r_days, r_date) u(x, dd) where dd < ys), 0);
      carried := greatest(least(bal, coalesce(pl.carryover_max, bal)), 0);
      if bal > carried then
        r_date := r_date || ys; r_type := r_type || 'expiry'::text; r_days := r_days || (carried - bal);
        r_note := r_note || format('Year end: %s days carried over, %s over the carry-over cap expire', carried, bal - carried);
      end if;
    end if;
    -- This year's entitlement.
    if pl.accrual = 'upfront' then
      d := greatest(ys, s);
      if d <= stop then
        r_date := r_date || d; r_type := r_type || 'grant'::text; r_days := r_days || pl.entitlement_days;
        r_note := r_note || format('%s entitlement for %s', pl.name, y);
      end if;
    else
      for k in 1..12 loop
        d := make_date(y, k, 1);
        if d >= s and d <= stop then
          r_date := r_date || d; r_type := r_type || 'accrual'::text; r_days := r_days || round(pl.entitlement_days / 12, 2);
          r_note := r_note || format('%s accrual for %s', pl.name, to_char(d, 'Mon YYYY'));
        end if;
      end loop;
    end if;
    -- Carried days not taken within the expiry window lapse.
    if carried > 0 and pl.carryover_expiry_months is not null then
      xd := (ys + make_interval(months => pl.carryover_expiry_months))::date;
      if xd <= stop then
        used := -coalesce((select sum(l.days) from leave_ledger l where l.employment_id = p_employment and l.plan_code = p_plan
                             and l.entry_type in ('taken', 'cancelled', 'adjustment') and l.effective_date >= ys and l.effective_date < xd), 0);
        amt := carried - greatest(used, 0);
        if amt > 0 then
          r_date := r_date || xd; r_type := r_type || 'expiry'::text; r_days := r_days || -amt;
          r_note := r_note || format('%s carried-over days not taken by %s expire', amt, xd);
        end if;
      end if;
    end if;
    -- A posted rule line is the record: use its figure from here on.
    for k in 1..coalesce(array_length(r_date, 1), 0) loop
      if k > coalesce(array_length(r_id, 1), 0) then
        select * into posted from leave_ledger l where l.employment_id = p_employment and l.plan_code = p_plan
          and l.leave_request_id is null and l.entry_type = r_type[k] and l.effective_date = r_date[k];
        r_id := r_id || posted.id;
        if posted.id is not null then
          r_days[k] := posted.days;
        end if;
      end if;
    end loop;
    y := y + 1;
  end loop;

  return query
    select u.dd, u.tt, u.xx, case when u.id is not null then 'posted' when u.dd <= current_date then 'due' else 'projected' end,
           u.nn, null::uuid, u.id
    from unnest(r_date, r_type, r_days, r_note, r_id) u(dd, tt, xx, nn, id)
    union all
    select l.effective_date, l.entry_type, l.days, 'posted', l.note, l.leave_request_id, l.id
    from leave_ledger l where l.employment_id = p_employment and l.plan_code = p_plan and l.effective_date <= p_to
      and l.entry_type not in ('grant', 'accrual', 'expiry')
    union all
    select r.start_date, 'pending', -r.days, 'pending', format('Requested %s to %s, waiting for approval', r.start_date, r.end_date), r.id, null::bigint
    from leave_request r where r.employment_id = p_employment and r.plan_code = p_plan and r.status = 'submitted'
      and r.start_date <= p_to
    -- Posted rule lines outside the plan's current rules (a plan changed later) still count.
    union all
    select l.effective_date, l.entry_type, l.days, 'posted', l.note, null::uuid, l.id
    from leave_ledger l where l.employment_id = p_employment and l.plan_code = p_plan and l.effective_date <= p_to
      and l.entry_type in ('grant', 'accrual', 'expiry') and not (l.id = any (r_id));
end $$;

-- Post the rule lines that are due, for everyone or one employment: one leave.accrued event per employment and plan
-- that has lines to post, and the lines linked to it. A daily job; safe to run again.
create function leave_accrue(p_as_of date default current_date, p_employment uuid default null) returns int
language plpgsql volatile security definer as $$
declare n int := 0; m int; x record; due jsonb; ev bigint;
begin
  for x in select e.id, p.code from employment e cross join leave_plan p
           where p.active and p.entitlement_days > 0 and e.status in ('active', 'on_leave')
             and (p_employment is null or e.id = p_employment) loop
    perform pg_advisory_xact_lock(hashtext('leave_accrue'), hashtext(x.id::text || x.code));
    select jsonb_agg(jsonb_build_object('effective_date', s.effective_date, 'entry_type', s.entry_type, 'days', s.days,
                                        'note', s.note) order by s.effective_date, s.entry_type) into due
    from leave_schedule(x.id, x.code, p_as_of) s where s.status = 'due' and s.days <> 0;
    if due is null then
      continue;
    end if;
    insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
    values ('leave.accrued', 'employment', x.id, p_as_of, jsonb_build_object('plan_code', x.code, 'lines', due), 'load')
    returning id into ev;
    insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note, event_id)
    select x.id, x.code, l ->> 'entry_type', (l ->> 'days')::numeric, (l ->> 'effective_date')::date, l ->> 'note', ev
    from jsonb_array_elements(due) l
    on conflict do nothing;
    get diagnostics m = row_count; n := n + m;
  end loop;
  return n;
end $$;

-- Balance for one employment and plan. balance is the sum of the ledger lines; available adds rule lines due but
-- not yet posted and takes off pending requests.
create or replace function leave_balance_of(p_employment_id uuid, p_plan_code text) returns jsonb
language sql stable security definer as $$
  select jsonb_build_object(
    'plan_code', p.code, 'plan_name', p.name,
    'opening', coalesce((select sum(l.days) from leave_ledger l where l.employment_id = p_employment_id and l.plan_code = p.code
                         and l.entry_type in ('grant', 'accrual')), 0),
    'taken', coalesce((select -sum(l.days) from leave_ledger l
                       where l.employment_id = p_employment_id and l.plan_code = p.code and l.entry_type in ('taken', 'cancelled')), 0),
    'expired', coalesce((select -sum(l.days) from leave_ledger l
                         where l.employment_id = p_employment_id and l.plan_code = p.code and l.entry_type = 'expiry'), 0),
    'balance', b.balance,
    'due', b.due,
    'pending', b.pending,
    'available', b.balance + b.due - b.pending)
  from leave_plan p,
  lateral (select coalesce((select sum(l.days) from leave_ledger l where l.employment_id = p_employment_id and l.plan_code = p.code), 0) balance,
                  coalesce((select sum(s.days) from leave_schedule(p_employment_id, p.code, current_date) s where s.status = 'due'), 0) due,
                  coalesce((select sum(r.days) from leave_request r
                            where r.employment_id = p_employment_id and r.plan_code = p.code and r.status = 'submitted'), 0) pending) b
  where p.code = p_plan_code
$$;

-- A reviewer's check: every employment and plan whose shown balance is not the sum of its ledger lines (none).
create function leave_balance_check() returns table (employment_id uuid, plan_code text, shown numeric, ledger_sum numeric)
language sql stable security definer as $$
  select x.employment_id, x.plan_code, (leave_balance_of(x.employment_id, x.plan_code) ->> 'balance')::numeric, x.s
  from (select e.id employment_id, p.code plan_code,
               coalesce((select sum(l.days) from leave_ledger l where l.employment_id = e.id and l.plan_code = p.code), 0) s
        from employment e cross join leave_plan p) x
  where (leave_balance_of(x.employment_id, x.plan_code) ->> 'balance')::numeric is distinct from x.s
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Whose leave the signed-in person may see: their own, or someone they may read employment data about.
create function leave_employment_for(p_employment uuid) returns uuid language plpgsql stable security definer as $$
declare me uuid := core_person_id(); emp uuid := p_employment;
begin
  if me is null then
    raise exception 'leave: not signed in' using errcode = 'insufficient_privilege';
  end if;
  if emp is null then
    select e.id into emp from employment e where e.person_id = me and e.status in ('active', 'on_leave', 'pre_hire')
    order by e.is_primary desc, e.hire_date limit 1;
  end if;
  if emp is null or not (exists (select 1 from employment e where e.id = emp and e.person_id = me)
                         or core_can_employment(emp, 'employment')) then
    raise exception 'leave: no employment % you may see', coalesce(p_employment::text, 'of yours') using errcode = 'insufficient_privilege';
  end if;
  return emp;
end $$;

-- The balance line by line with a running total, up to p_date (today by default; a future date projects).
create function leave_lines(p_date date default current_date, p_plan text default 'ANNUAL', p_employment uuid default null)
returns table (effective_date date, entry_type text, days numeric, balance numeric, status text, note text, leave_request_id uuid)
language sql stable security definer as $$
  select s.effective_date, s.entry_type, s.days,
         sum(s.days) over (order by s.effective_date, case s.entry_type when 'expiry' then 0 when 'grant' then 1 when 'accrual' then 1 else 2 end,
                                    s.ledger_id nulls last, s.leave_request_id rows between unbounded preceding and current row),
         s.status, s.note, s.leave_request_id
  from leave_schedule(leave_employment_for(p_employment), p_plan, p_date) s
  order by s.effective_date, case s.entry_type when 'expiry' then 0 when 'grant' then 1 when 'accrual' then 1 else 2 end,
           s.ledger_id nulls last, s.leave_request_id
$$;

-- The projected balance on a date, with the lines that make it.
create function leave_projection(p_date date, p_plan text default 'ANNUAL', p_employment uuid default null) returns jsonb
language sql stable security definer as $$
  select jsonb_build_object('date', p_date, 'plan_code', p_plan,
           'balance', coalesce(sum(l.days) filter (where l.status <> 'pending'), 0),
           'available', coalesce(sum(l.days), 0),
           'lines', coalesce(jsonb_agg(to_jsonb(l) - 'n' order by l.n), '[]'))
  from (select x.*, row_number() over () n from leave_lines(p_date, p_plan, p_employment) x) l
$$;

-- Approved or pending absences in the requester's team (their supervisory org on the start date) that overlap the
-- request. For the approver (or their delegate) and HR.
create function leave_team_overlap(p_request uuid)
returns table (leave_request_id uuid, person_name text, start_date date, end_date date, days numeric, status text)
language plpgsql stable security definer as $$
declare me uuid := core_person_id(); r leave_request; org uuid;
begin
  select * into r from leave_request where id = p_request;
  -- The approver, whoever may decide the task now (a delegate), or someone who may change the requester's
  -- employment data (HR). Not the requester: that would show them their teammates' absences.
  if r.id is null or me is null or not (r.approver_person_id = me
       or exists (select 1 from bp_task t where t.id = r.bp_task_id and t.assignee_person_id = me)
       or coalesce((select a.allowed from inbox_access(r.bp_task_id, me) a), false)
       or (r.requester_person_id <> me and core_can_employment(r.employment_id, 'employment', true))) then
    raise exception 'leave_team_overlap: no request % you may see', p_request using errcode = 'insufficient_privilege';
  end if;
  select a.supervisory_org_id into org from assignment a
  where a.employment_id = r.employment_id and upper_inf(a.recorded_during) and a.valid_during @> r.start_date;
  return query
    select o.id, p.preferred_name, o.start_date, o.end_date, o.days, o.status
    from leave_request o join employment e on e.id = o.employment_id join person p on p.id = e.person_id
    where o.id <> r.id and o.status in ('submitted', 'approved')
      and daterange(o.start_date, o.end_date, '[]') && daterange(r.start_date, r.end_date, '[]')
      and exists (select 1 from assignment a where a.employment_id = o.employment_id and upper_inf(a.recorded_during)
                  and a.supervisory_org_id = org and a.valid_during && daterange(o.start_date, o.end_date, '[]'))
    order by o.start_date, p.preferred_name;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Cancel a request: the requester, or someone who may write the requester's employment data. A pending request is
-- withdrawn (its process and task cancelled); an approved one gets a 'cancelled' line reversing its 'taken' line.
create function leave_cancel(p_request uuid, p_reason text default null, p_dry_run boolean default true) returns jsonb
language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); r leave_request; ev bigint; line bigint; warns jsonb := '[]';
begin
  -- Lock in the inbox's order (process, task, request) so a cancel and a decision cannot deadlock.
  perform 1 from bp_instance where id = (select bp_instance_id from leave_request where id = p_request) for update;
  perform 1 from bp_task where id = (select bp_task_id from leave_request where id = p_request) for update;
  select * into r from leave_request where id = p_request for update;
  -- The requester may cancel leave that has not started; leave that has started or passed is HR's to cancel.
  if r.id is null or me is null or not ((r.requester_person_id = me and r.start_date > current_date)
                                        or (r.requester_person_id <> me and core_can_employment(r.employment_id, 'employment', true))) then
    raise exception 'leave_cancel: no request % you may cancel (leave that has started is cancelled by HR)', p_request
      using errcode = 'insufficient_privilege';
  end if;
  if r.status not in ('submitted', 'approved') then
    raise exception 'leave_cancel: request % is %', p_request, r.status using errcode = 'invalid_parameter_value';
  end if;
  if r.start_date < current_date then
    warns := warns || jsonb_build_object('rule_id', 'HR-005-STARTED', 'severity', 'warning',
                                         'message', 'This leave started on ' || r.start_date || ': the days come back to the balance today.');
  end if;
  if coalesce(p_dry_run, true) then
    return jsonb_build_object('dry_run', true, 'leave_request_id', r.id, 'status', r.status,
                              'days_back', case when r.status = 'approved' then r.days else 0 end,
                              'balance_before', leave_balance_of(r.employment_id, r.plan_code), 'warnings', warns);
  end if;
  if core_via_agent() is not null then
    raise exception 'leave_cancel: a cancellation is made by the person, not by an agent (Correct Time Off is draft_only); a dry run is allowed'
      using errcode = 'insufficient_privilege';
  end if;
  ev := core_insert_event('leave.cancelled', 'leave_request', r.id, current_date,
          jsonb_build_object('was', r.status, 'days', r.days, 'start_date', r.start_date, 'end_date', r.end_date,
                             'employment_id', r.employment_id),
          null, coalesce(p_reason, 'cancelled'), null, r.bp_instance_id, null, null, null);
  if r.status = 'approved' then
    insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, leave_request_id, bp_task_id,
                              submit_event_id, decision_event_id, note)
    select l.employment_id, l.plan_code, 'cancelled', -l.days, l.effective_date, l.leave_request_id, l.bp_task_id,
           l.submit_event_id, ev, 'Cancelled: reverses the taken line ' || l.id
    from leave_ledger l where l.leave_request_id = r.id and l.entry_type = 'taken'
    returning id into line;
  else
    update bp_task set status = 'cancelled' where bp_instance_id = r.bp_instance_id and status = 'open';
    update bp_instance set status = 'cancelled' where id = r.bp_instance_id;
  end if;
  update leave_request set status = 'cancelled', cancel_event_id = ev where id = r.id;
  return jsonb_build_object('dry_run', false, 'leave_request_id', r.id, 'event_id', ev, 'ledger_id', line,
                            'balance', leave_balance_of(r.employment_id, r.plan_code), 'warnings', warns);
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Who is submitting: the signed-in person from the token when there is one (and app.person_id, if also set, must
-- name the same person); otherwise 0010's app.person_id, for callers not yet on tokens.
create function leave_submit_actor() returns uuid language plpgsql stable security definer as $$
declare tok uuid := core_person_id(); v text := nullif(current_setting('app.person_id', true), '');
begin
  if tok is not null then
    if v is not null and v::uuid <> tok then
      raise exception 'app.person_id names someone other than the signed-in person' using errcode = 'insufficient_privilege';
    end if;
    return tok;
  end if;
  return leave_actor();
end $$;

-- leave_submit (0011) with these changes: identity from the token when present, the requester's due rule lines are
-- posted first, the balance checked is the lowest projected one from the start date on, and a cancelled request no
-- longer blocks its dates.
create or replace function leave_submit(p_plan_code text, p_start_date date, p_end_date date, p_reason text default null,
                             p_idempotency_key text default null, p_dry_run boolean default false,
                             p_via_agent text default null)
returns jsonb language plpgsql volatile security definer as $$
declare
  me uuid := leave_submit_actor();
  params jsonb := jsonb_build_object('plan_code', p_plan_code, 'start_date', p_start_date, 'end_date', p_end_date,
                                     'reason', p_reason, 'via_agent', p_via_agent);
  prior leave_idempotency;
  emp uuid; appr record; n int; bal jsonb; avail numeric; horizon date;
  inst uuid; task uuid; req uuid := gen_random_uuid(); ev bigint; result jsonb;
begin
  if not p_dry_run then
    if p_idempotency_key is null then
      raise exception 'an idempotency key is required' using errcode = 'invalid_parameter_value';
    end if;
    select * into prior from leave_idempotency where person_id = me and action = 'submit' and key = p_idempotency_key;
    if found then
      if prior.params <> params then
        raise exception 'idempotency key % was already used with different arguments', p_idempotency_key
          using errcode = 'unique_violation';
      end if;
      return prior.result || '{"replayed": true}';
    end if;
  end if;

  if not exists (select 1 from leave_plan where code = p_plan_code and active) then
    raise exception 'unknown leave plan %', p_plan_code using errcode = 'invalid_parameter_value';
  end if;
  if p_start_date is null or p_end_date is null or p_end_date < p_start_date then
    raise exception 'the end date must be on or after the start date' using errcode = 'invalid_parameter_value';
  end if;
  if p_start_date < current_date then
    raise exception 'leave cannot start in the past' using errcode = 'invalid_parameter_value';
  end if;
  n := leave_weekdays(p_start_date, p_end_date);
  if n = 0 then
    raise exception 'the dates cover no working days' using errcode = 'invalid_parameter_value';
  end if;

  select e.id into emp from employment e
  where e.person_id = me and e.status = 'active' and e.is_primary order by e.hire_date limit 1;
  perform pg_advisory_xact_lock(hashtext('leave_submit'), hashtext(coalesce(emp::text, me::text)));
  if emp is null then
    raise exception 'you have no active employment' using errcode = 'insufficient_privilege';
  end if;
  if not p_dry_run then
    perform leave_accrue(current_date, emp);
  end if;
  select * into appr from resolve_approver('manager', emp, me);
  if exists (select 1 from leave_request r where r.employment_id = emp and r.status in ('submitted', 'approved')
             and daterange(r.start_date, r.end_date, '[]') && daterange(p_start_date, p_end_date, '[]')) then
    raise exception 'these dates overlap a request you already made' using errcode = 'invalid_parameter_value';
  end if;
  bal := leave_balance_of(emp, p_plan_code);
  -- What is free from the start date on: the lowest projected balance (pending requests counted) on the start date
  -- or any later line up to the last day already booked, so a request cannot overdraw a later month.
  horizon := greatest(p_end_date, (select max(r.end_date) from leave_request r where r.employment_id = emp
                                   and r.plan_code = p_plan_code and r.status in ('submitted', 'approved')));
  avail := (select min(x.rb) from (
              select s.effective_date, sum(s.days) over (order by s.effective_date, case s.entry_type when 'expiry' then 0
                       when 'grant' then 1 when 'accrual' then 1 else 2 end, s.ledger_id nulls last, s.leave_request_id
                       rows between unbounded preceding and current row) rb,
                     lead(s.effective_date) over (order by s.effective_date, case s.entry_type when 'expiry' then 0
                       when 'grant' then 1 when 'accrual' then 1 else 2 end, s.ledger_id nulls last, s.leave_request_id) nxt
              from leave_schedule(emp, p_plan_code, horizon) s) x
            where x.effective_date >= p_start_date or x.nxt is null or x.nxt > p_start_date);
  avail := coalesce(avail, 0);
  if avail < n then
    raise exception 'not enough leave: % days requested, % available', n, avail using errcode = 'invalid_parameter_value';
  end if;

  if p_dry_run then
    return jsonb_build_object('dry_run', true, 'ok', true, 'days', n, 'approver_person_id', appr.assignee_person_id,
                              'approver_name', (select preferred_name from person where id = appr.assignee_person_id),
                              'fallback_reason', appr.fallback_reason,
                              'balance_before', bal, 'available_from_start_date', avail, 'available_after', avail - n);
  end if;

  insert into bp_instance (bp_type, bp_version, subject_type, subject_id, initiator_person_id, via_agent, input, status, effective_date)
  values ('leave_request', 1, 'leave_request', req, me, p_via_agent, params - 'via_agent', 'in_progress', p_start_date)
  returning id into inst;
  insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status,
                       normal_assignee_person_id, fallback_reason)
  values (inst, 'manager_approval', 'approval', 'manager', appr.assignee_person_id, 'open',
          appr.normal_assignee_person_id, appr.fallback_reason)
  returning id into task;
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_person_id, via_agent, bp_instance_id)
  values ('leave.requested', 'leave_request', req, current_date,
          jsonb_build_object('plan_code', p_plan_code, 'start_date', p_start_date, 'end_date', p_end_date, 'days', n,
                             'reason', p_reason, 'employment_id', emp, 'approver_person_id', appr.assignee_person_id,
                             'fallback_reason', appr.fallback_reason, 'bp_task_id', task),
          me, p_via_agent, inst)
  returning id into ev;
  insert into leave_request (id, plan_code, employment_id, requester_person_id, approver_person_id, start_date, end_date,
                             days, reason, bp_instance_id, bp_task_id, submit_event_id)
  values (req, p_plan_code, emp, me, appr.assignee_person_id, p_start_date, p_end_date, n, p_reason, inst, task, ev);

  result := jsonb_build_object('ok', true, 'leave_request_id', req, 'status', 'submitted', 'days', n,
                               'bp_instance_id', inst, 'bp_task_id', task, 'event_id', ev,
                               'approver_person_id', appr.assignee_person_id, 'fallback_reason', appr.fallback_reason);
  insert into leave_idempotency (person_id, action, key, params, result) values (me, 'submit', p_idempotency_key, params, result);
  return result;
end $$;

-- Post what is due now, for everyone already employed.
select leave_accrue();

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['leave_schedule(uuid, text, date)', 'leave_accrue(date, uuid)', 'leave_balance_of(uuid, text)',
                           'leave_balance_check()', 'leave_employment_for(uuid)', 'leave_lines(date, text, uuid)',
                           'leave_projection(date, text, uuid)', 'leave_team_overlap(uuid)', 'leave_cancel(uuid, text, boolean)',
                           'leave_submit(text, date, date, text, text, boolean, text)', 'leave_submit_actor()',
                           'leave_ledger_date_late_lines()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function leave_lines(date, text, uuid), leave_projection(date, text, uuid), leave_team_overlap(uuid),
  leave_cancel(uuid, text, boolean), leave_submit(text, date, date, text, text, boolean, text) to core_app;
