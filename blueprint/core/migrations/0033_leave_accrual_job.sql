-- HR-005 follow-up: the daily job that posts time-off plan lines (grant, monthly accrual, carry-over expiry), run as a
-- registered SEC-029 service account.
--
-- Before this migration, leave_accrue() posted the due plan lines but only the schema owner could call it (the seed
-- and 0030 did), so a line fell due and stayed unposted until someone ran it by hand. Balances were still right,
-- because leave_balance_of counts due lines, but the ledger lagged and nothing recorded who posted what. It also took
-- one advisory lock for every active employment and plan, due or not, and held them all to commit: a few thousand
-- people exhaust Postgres's lock table ("out of shared memory") and block leave_submit while it runs.
--
-- After it:
-- * leave_accrue takes the lock only for an employment and plan with lines due (checked first without it). Posting
--   one employment's lines is leave_post_due, shared by leave_accrue and the job.
-- * leave_accrue_job(as_of, dry_run, batch) is the only way a scheduler posts the lines. Only a service session may
--   call it: the login must be a registered, live service account's login_role (core_service_account()), so a
--   person, an agent or the application gets "not a service session" (or no execute right at all).
-- * It runs as autonomy command job/accrue_time_off (security/autonomy), which must be rule_completed; the rule is the
--   one the policy names (R-ACCRUE-001 today). In order:
--     - core_service_gate with no rows: the account must be live and hold the command, or the call is refused;
--     - a kill switch on all, the rule or the command stops it; the stop is recorded and nothing is posted;
--     - it takes at most `batch` employment and plan pairs with lines due (500 by default, at most 1000), locks them,
--       and collects their due lines under the lock, so the count is exactly what it posts;
--     - core_service_gate with that count checks the account's and the command's row ceilings. A refusal raises, so
--       nothing is posted and the scheduled run fails visibly.
--   The result says whether more pairs are due ('more'); the scheduler calls again, each call its own transaction,
--   so no transaction holds more than `batch` locks. A dry run counts every due line without locking or posting.
-- * The leave.accrued events it writes name the account as actor_service (the event_log stamp does that in a service
--   session), never a person, an agent or the built-in 'load'.
-- * Every call, posting or not, appends svc.<account>.accrual_run with the date and the lines due and posted, so each
--   use of the account is in event_log. A refused call is rolled back and leaves only the scheduler's log.
-- * The result carries the account's expiry and secret rotation dates, so the scheduler warns before either lapses.
-- * as_of may not be after today: a job never posts a line before its date.
-- The account itself is registered by a security admin (core_register_service_account), and the deployer creates its
-- login; blueprint/core/jobs/README.md has the steps. .github/workflows/leave-accrue.yml runs it daily from main.

-- Post one employment's due plan lines (collected by the caller under the employment and plan's lock) with their
-- leave.accrued event. Lines already posted are skipped by leave_ledger_rule_once.
create function leave_post_due(p_employment uuid, p_plan text, p_as_of date, p_lines jsonb) returns int
language plpgsql volatile security definer as $$
declare ev bigint; m int;
begin
  insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
  values ('leave.accrued', 'employment', p_employment, p_as_of, jsonb_build_object('plan_code', p_plan, 'lines', p_lines), 'load')
  returning id into ev;
  insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note, event_id)
  select p_employment, p_plan, l ->> 'entry_type', (l ->> 'days')::numeric, (l ->> 'effective_date')::date, l ->> 'note', ev
  from jsonb_array_elements(p_lines) l
  on conflict do nothing;
  get diagnostics m = row_count;
  return m;
end $$;

-- The due lines of one employment and plan, as leave_post_due takes them, or null.
create function leave_due_lines(p_employment uuid, p_plan text, p_as_of date) returns jsonb
language sql stable security definer as $$
  select jsonb_agg(jsonb_build_object('effective_date', s.effective_date, 'entry_type', s.entry_type, 'days', s.days,
                                      'note', s.note) order by s.effective_date, s.entry_type)
  from leave_schedule(p_employment, p_plan, p_as_of) s where s.status = 'due' and s.days <> 0
$$;

-- 0030's leave_accrue, locking only where lines are due.
create or replace function leave_accrue(p_as_of date default current_date, p_employment uuid default null) returns int
language plpgsql volatile security definer as $$
declare n int := 0; x record; due jsonb;
begin
  for x in select e.id, p.code from employment e cross join leave_plan p
           where p.active and p.entitlement_days > 0 and e.status in ('active', 'on_leave')
             and (p_employment is null or e.id = p_employment) loop
    if leave_due_lines(x.id, x.code, p_as_of) is null then
      continue;
    end if;
    perform pg_advisory_xact_lock(hashtext('leave_accrue'), hashtext(x.id::text || x.code));
    due := leave_due_lines(x.id, x.code, p_as_of);      -- again under the lock: another run may have posted them
    if due is not null then
      n := n + leave_post_due(x.id, x.code, p_as_of, due);
    end if;
  end loop;
  return n;
end $$;

create function leave_accrue_job(p_as_of date default current_date, p_dry_run boolean default false,
                                 p_batch int default 500) returns jsonb
language plpgsql volatile security definer as $$
declare
  me text := core_service_account();
  cmd autonomy_command;
  off text;
  gate jsonb;
  x record;
  todo jsonb := '[]';
  lines jsonb;
  due int := 0;
  pairs int := 0;
  posted int := 0;
  more boolean := false;
  ev bigint;
begin
  if me is null then
    raise exception 'leave_accrue_job: not a service session (connect as the registered account''s login, SEC-029)'
      using errcode = 'insufficient_privilege';
  end if;
  if p_as_of is null or p_as_of > current_date then
    raise exception 'leave_accrue_job: as_of % is after today; a line is never posted before its date', p_as_of
      using errcode = 'invalid_parameter_value';
  end if;
  if p_batch is null or p_batch not between 1 and 1000 then
    raise exception 'leave_accrue_job: batch must be 1 to 1000 employment and plan pairs' using errcode = 'invalid_parameter_value';
  end if;
  -- The policy decides how the job may run: only as a rule completion, under the rule the policy names now.
  select * into cmd from autonomy_command where command_id = 'job/accrue_time_off';
  if not found or cmd.tier <> 'rule_completed' or cmd.rule_id is null then
    raise exception 'leave_accrue_job: job/accrue_time_off is not a rule completion in the autonomy policy (tier %)', cmd.tier
      using errcode = 'insufficient_privilege';
  end if;
  -- The account must be live and hold the command before anything is written, even a stop.
  gate := core_service_gate(cmd.command_id, 0, 0);
  if not (gate ->> 'ok')::boolean then
    raise exception 'leave_accrue_job: % (%)', gate ->> 'reason', gate ->> 'code' using errcode = 'insufficient_privilege';
  end if;
  off := core_autonomy_off(cmd.command_id, cmd.rule_id, null, true);
  if off is not null then
    ev := core_service_append_event('svc.' || me || '.accrual_run', 'leave_plan', null, p_as_of,
                                    jsonb_build_object('stopped_by', off, 'dry_run', p_dry_run));
    return jsonb_build_object('ok', false, 'code', 'SWITCHED_OFF', 'switch', off, 'account', me, 'event_id', ev);
  end if;
  if p_dry_run then
    select count(*), count(distinct (e.id, p.code)) into due, pairs
    from employment e cross join leave_plan p
    cross join lateral leave_schedule(e.id, p.code, p_as_of) s
    where p.active and p.entitlement_days > 0 and e.status in ('active', 'on_leave') and s.status = 'due' and s.days <> 0;
  else
    for x in select e.id, p.code from employment e cross join leave_plan p
             where p.active and p.entitlement_days > 0 and e.status in ('active', 'on_leave')
               and leave_due_lines(e.id, p.code, p_as_of) is not null
             order by e.id, p.code
             limit p_batch + 1 loop
      if pairs = p_batch then
        more := true;
        exit;
      end if;
      perform pg_advisory_xact_lock(hashtext('leave_accrue'), hashtext(x.id::text || x.code));
      lines := leave_due_lines(x.id, x.code, p_as_of);   -- under the lock: exactly what will be posted
      if lines is not null then
        todo := todo || jsonb_build_object('employment', x.id, 'plan', x.code, 'lines', lines);
        due := due + jsonb_array_length(lines);
        pairs := pairs + 1;
      end if;
    end loop;
  end if;
  if not p_dry_run then                                  -- a dry run writes nothing, so it may count past the ceiling
    gate := core_service_gate(cmd.command_id, due, 0);
    if not (gate ->> 'ok')::boolean then
      raise exception 'leave_accrue_job: % (%)', gate ->> 'reason', gate ->> 'code' using errcode = 'insufficient_privilege';
    end if;
  end if;
  for x in select t from jsonb_array_elements(todo) t loop
    posted := posted + leave_post_due((x.t ->> 'employment')::uuid, x.t ->> 'plan', p_as_of, x.t -> 'lines');
  end loop;
  if posted <> due and not p_dry_run then
    raise exception 'leave_accrue_job: counted % lines but posted %; nothing posted', due, posted using errcode = 'internal_error';
  end if;
  ev := core_service_append_event('svc.' || me || '.accrual_run', 'leave_plan', null, p_as_of,
                                  jsonb_build_object('due', due, 'posted', posted, 'pairs', pairs, 'more', more,
                                                     'dry_run', p_dry_run));
  return jsonb_build_object('ok', true, 'account', me, 'as_of', p_as_of, 'due', due, 'posted', posted, 'pairs', pairs,
                            'more', more, 'dry_run', p_dry_run, 'event_id', ev,
                            'expires_on', (select expires_on from service_account where name = me),
                            'rotate_secret_by', (select rotate_secret_by from service_account where name = me));
end $$;
comment on function leave_accrue_job(date, boolean, int) is 'HR-005/SEC-029: the scheduled job that posts due time-off plan lines, at most `batch` employment and plan pairs a call (call again while more is true). Service sessions only; command job/accrue_time_off as a rule completion, its kill switch and ceilings; logs every call as svc.<account>.accrual_run.';

do $$ declare f text; begin
  foreach f in array array['leave_post_due(uuid, text, date, jsonb)', 'leave_due_lines(uuid, text, date)',
                           'leave_accrue(date, uuid)', 'leave_accrue_job(date, boolean, int)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function leave_accrue_job(date, boolean, int) to core_service;
