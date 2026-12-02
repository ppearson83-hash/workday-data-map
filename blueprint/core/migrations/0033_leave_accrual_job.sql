-- HR-005 follow-up: the daily job that posts time-off plan lines (grant, monthly accrual, carry-over expiry), run as a
-- registered SEC-029 service account.
--
-- Before this migration, leave_accrue() posted the due plan lines but only the schema owner could call it (the seed
-- and 0030 did), so a line fell due and stayed unposted until someone ran it by hand. Balances were still right,
-- because leave_balance_of counts due lines, but the ledger lagged and nothing recorded who posted what.
--
-- After it:
-- * leave_accrue_job(as_of, dry_run) is the only way a scheduler posts the lines. Only a service session may call it:
--   the login must be a registered, live service account's login_role (core_service_account()), so a person, an agent
--   or the application gets "not a service session".
-- * It runs as autonomy command job/accrue_time_off (security/autonomy), which must be rule_completed; the rule is the
--   one the policy names (R-ACCRUE-001 today). Before it writes:
--     - a kill switch on all, the rule or the command stops it; the stop is recorded and nothing is posted;
--     - core_service_gate checks the account lists the command and the due line count is under the account's and the
--       command's row ceilings. A refusal raises, so nothing is posted and the scheduled run fails visibly. If more
--       lines are posted than were counted (an employment started meanwhile), the run is undone and fails.
-- * The leave.accrued events it writes name the account as actor_service (the event_log stamp does that in a service
--   session), never a person, an agent or the built-in 'load'.
-- * Every run, posting or not, appends svc.<account>.accrual_run with the date, the lines due and the lines posted, so
--   each use of the account is in event_log.
-- * The result carries the account's expiry and secret rotation dates, so the scheduler warns before either lapses.
-- * as_of may not be after today: a job never posts a line before its date.
-- The account itself is registered by a security admin (core_register_service_account), and the deployer creates its
-- login; blueprint/core/jobs/README.md has the steps. .github/workflows/leave-accrue.yml runs it daily from main.

create function leave_accrue_job(p_as_of date default current_date, p_dry_run boolean default false) returns jsonb
language plpgsql volatile security definer as $$
declare
  me text := core_service_account();
  cmd autonomy_command;
  off text;
  gate jsonb;
  due int;
  posted int := 0;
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
  -- The policy decides how the job may run: only as a rule completion, under the rule the policy names now.
  select * into cmd from autonomy_command where command_id = 'job/accrue_time_off';
  if not found or cmd.tier <> 'rule_completed' or cmd.rule_id is null then
    raise exception 'leave_accrue_job: job/accrue_time_off is not a rule completion in the autonomy policy (tier %)', cmd.tier
      using errcode = 'insufficient_privilege';
  end if;
  off := core_autonomy_off(cmd.command_id, cmd.rule_id, null, true);
  if off is not null then
    ev := core_service_append_event('svc.' || me || '.accrual_run', 'leave_plan', null, p_as_of,
                                    jsonb_build_object('stopped_by', off, 'dry_run', p_dry_run));
    return jsonb_build_object('ok', false, 'code', 'SWITCHED_OFF', 'switch', off, 'account', me, 'event_id', ev);
  end if;
  select count(*) into due
  from employment e cross join leave_plan p
  cross join lateral leave_schedule(e.id, p.code, p_as_of) s
  where p.active and p.entitlement_days > 0 and e.status in ('active', 'on_leave') and s.status = 'due' and s.days <> 0;
  gate := core_service_gate('job/accrue_time_off', due, 0);
  if not (gate ->> 'ok')::boolean then
    raise exception 'leave_accrue_job: % (%)', gate ->> 'reason', gate ->> 'code' using errcode = 'insufficient_privilege';
  end if;
  if not p_dry_run then
    posted := leave_accrue(p_as_of);
    -- An employment that started between the count and the posting would add lines the gate never saw.
    if posted > due then
      raise exception 'leave_accrue_job: % lines became due while the run counted %; nothing posted, run again', posted, due
        using errcode = 'serialization_failure';
    end if;
  end if;
  ev := core_service_append_event('svc.' || me || '.accrual_run', 'leave_plan', null, p_as_of,
                                  jsonb_build_object('due', due, 'posted', posted, 'dry_run', p_dry_run));
  return jsonb_build_object('ok', true, 'account', me, 'as_of', p_as_of, 'due', due, 'posted', posted,
                            'dry_run', p_dry_run, 'event_id', ev,
                            'expires_on', (select expires_on from service_account where name = me),
                            'rotate_secret_by', (select rotate_secret_by from service_account where name = me));
end $$;
comment on function leave_accrue_job(date, boolean) is 'HR-005/SEC-029: the scheduled job that posts due time-off plan lines. Service sessions only; command job/accrue_time_off under rule R-ACCRUE-001, its kill switch and ceilings; logs every run as svc.<account>.accrual_run.';

do $$ begin
  execute format('alter function leave_accrue_job(date, boolean) set search_path = %I, pg_temp', current_schema());
end $$;
revoke execute on function leave_accrue_job(date, boolean) from public;
grant execute on function leave_accrue_job(date, boolean) to core_service;
