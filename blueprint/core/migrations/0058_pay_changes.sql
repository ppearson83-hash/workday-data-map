-- HR-012 slice 1, migration 0058: off-cycle pay changes and one-time payments on the HR-002 event rails.
--
-- Two new processes go through hr_event(type, input, dry_run, idempotency_key), like hire and change_job:
-- * request_compensation_change: a new amount for one pay component (base, allowance, bonus_target, hourly) from a
--   date, with a reason code from pay_change_reason. Applied as one pay.changed event and its compensation rows.
-- * request_one_time_payment: one dated payment with a reason code. Applied as one pay.one_time_payment event and a
--   one_time_payment row.
-- The dry run shows the person, the change in words, pay against the grade, the change as a percentage, the route
-- and the warnings, and writes nothing. Both are human_only (SEC-002, security/autonomy/commands.csv): an agent may dry
-- run them for the person, and the person submits.
--
-- The extra approver (HR-012's first acceptance criterion): an HR partner also approves when the pay review applies,
-- and the dry run says why before anyone submits. For a pay change that is new base pay outside the grade, a rise
-- above hr_event_setting pay_change_review_pct, any cut, or pay that cannot be compared (no current amount, or another
-- currency or frequency). For a one-time payment that is more than one_time_payment_review_pct of annual base pay, or
-- no comparable base pay. The thresholds are settings, so HR changes them without a migration.
--
-- How it joins HR-002: hr_event_plan_base, hr_event_submit and hr_event_apply become dispatchers. Hire and change_job
-- go to the same functions as before (renamed *_staffing); the two pay processes go to hr_pay_plan, hr_pay_submit and
-- hr_pay_apply. The guard, the task trigger and the approval trigger learn the two new types. HR-004's fold
-- (hr_events_in_effect, hr_detail_record, hr_rebuildable) now includes pay.changed, so correcting or rescinding an
-- earlier hire or job change still rebuilds a worker whose pay was changed since.
--
-- Pay amounts never enter the event payload: pay.changed names the component, the reason code and the review reasons;
-- the amounts are in event_detail (class compensation) and compensation, read under the compensation grant.

-- ---------------------------------------------------------------------------------------------------------------
-- Settings: the two review limits next to the payroll cut-off.
alter table hr_event_setting drop constraint hr_event_setting_key_check;
alter table hr_event_setting drop constraint hr_event_setting_value_check;
alter table hr_event_setting add constraint hr_event_setting_key_check
  check (key in ('payroll_cutoff_day', 'pay_change_review_pct', 'one_time_payment_review_pct'));
alter table hr_event_setting add constraint hr_event_setting_value_check
  check (case key when 'payroll_cutoff_day' then value between 1 and 31 else value between 0 and 1000 end);
insert into hr_event_setting (key, value) values ('pay_change_review_pct', 10), ('one_time_payment_review_pct', 10);
comment on column hr_event_setting.key is 'Setting name: payroll_cutoff_day, pay_change_review_pct or one_time_payment_review_pct.';
comment on column hr_event_setting.value is 'Setting value: a day of the month from 1 to 31 for payroll_cutoff_day; a whole percentage from 0 to 1000 for the two review limits.';
comment on table hr_event_setting is 'Thresholds for the HR-002 and HR-012 dry-run checks (owner: HR). payroll_cutoff_day: after this day of the month, a change dated in this month or earlier misses this month''s payroll. pay_change_review_pct: a pay rise above this percentage also goes to an HR partner. one_time_payment_review_pct: a one-time payment above this percentage of annual base pay also goes to an HR partner.';

-- Pay amounts are numbers and currencies are ISO codes: NaN, a negative amount or an unknown currency is refused on
-- every new row (not valid: rows already there are not rechecked; a zero bonus target from a load stays allowed).
alter table compensation add constraint compensation_amount_check check (amount >= 0 and amount <> 'NaN') not valid;
alter table compensation add constraint compensation_currency_fkey foreign key (currency) references currency not valid;

-- The HR partner review falls back to the HR owner when nobody else holds the role (hr_role_approver): record why.
alter table bp_task drop constraint bp_task_fallback_reason_check;
alter table bp_task add constraint bp_task_fallback_reason_check
  check (fallback_reason in ('vacant','manager_terminated','manager_is_subject','manager_is_initiator','top_of_tree','no_assignment',
                             'no_role_holder'));

-- ---------------------------------------------------------------------------------------------------------------
-- Reason codes. Every pay change and one-time payment carries one; the merit worksheet (slice 2) uses 'merit'.
create table pay_change_reason (
  code text primary key check (code ~ '^[a-z][a-z0-9_]{1,40}$'),
  label text not null check (btrim(label) <> ''),
  applies_to text[] not null check (applies_to <@ array['request_compensation_change', 'request_one_time_payment']::text[]
                                    and cardinality(applies_to) > 0),
  active boolean not null default true);
comment on table pay_change_reason is 'Reason codes for pay changes and one-time payments (owner: HR; HR-012). A request names one; the applied event carries it as reason_code.';
comment on column pay_change_reason.code is 'Reason code, lower case with underscores, as requests and events carry it.';
comment on column pay_change_reason.label is 'The reason in words, as the dry run and the approver see it.';
comment on column pay_change_reason.applies_to is 'The processes this reason may be given for: request_compensation_change, request_one_time_payment or both.';
comment on column pay_change_reason.active is 'False for a reason no longer offered; events that carry it keep it.';
insert into pay_change_reason (code, label, applies_to) values
  ('merit', 'Merit increase', array['request_compensation_change']),
  ('market_adjustment', 'Market adjustment', array['request_compensation_change']),
  ('equity_adjustment', 'Equal pay adjustment', array['request_compensation_change']),
  ('retention', 'Retention', array['request_compensation_change', 'request_one_time_payment']),
  ('additional_duties', 'Additional duties', array['request_compensation_change']),
  ('correction', 'Correction of an earlier amount', array['request_compensation_change']),
  ('spot_award', 'Spot award', array['request_one_time_payment']),
  ('sign_on', 'Sign-on payment', array['request_one_time_payment']),
  ('referral', 'Referral payment', array['request_one_time_payment']),
  ('project_completion', 'Project completion', array['request_one_time_payment']);

-- One-time payments: dated, not ranges, so they live beside compensation rather than in it.
create table one_time_payment (
  id bigint generated by default as identity primary key,
  employment_id uuid not null references employment,
  amount numeric(14,2) not null check (amount > 0),
  currency char(3) not null references currency,
  pay_date date not null,
  reason_code text not null references pay_change_reason,
  recorded_during tstzrange not null default tstzrange(now(), null),
  event_id bigint not null references event_log);
create index one_time_payment_employment on one_time_payment (employment_id);
comment on table one_time_payment is 'Approved one-time payments, one row per pay.one_time_payment event (owner: HR; class: compensation; HR-012). Written only by hr_event''s approval.';
comment on column one_time_payment.id is 'Row id.';
comment on column one_time_payment.employment_id is 'The employment paid.';
comment on column one_time_payment.amount is 'Gross amount of the payment.';
comment on column one_time_payment.currency is 'ISO 4217 currency of the amount.';
comment on column one_time_payment.pay_date is 'The date the payment is due in payroll.';
comment on column one_time_payment.reason_code is 'Why it is paid (pay_change_reason).';
comment on column one_time_payment.recorded_during is 'When the row was believed true; closed when the payment is withdrawn (hr_rescind of its event).';
comment on column one_time_payment.event_id is 'The pay.one_time_payment event that recorded it.';
insert into sensitivity_register (table_name, class, person_column) values ('one_time_payment', 'compensation', 'employment_id');

-- The two processes: a manager, then an HR partner when the pay review applies, then the commit.
insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('request_compensation_change', 1, true,
   '{"type":"object","required":["employment_id","effective_date","pay","reason_code"],"properties":{"employment_id":{"type":"string"},"effective_date":{"type":"string","format":"date"},"component":{"enum":["base","allowance","bonus_target","hourly"]},"pay":{"type":"object","required":["amount"],"properties":{"amount":{"type":"number"},"currency":{"type":"string"},"frequency":{"type":"string"}}},"reason_code":{"type":"string"},"reason":{"type":"string"}}}',
   '[{"key":"manager_approval","type":"approval","role":"manager"},{"key":"pay_review","type":"approval","role":"hr_partner","condition":"pay_review"},{"key":"commit","type":"system","handler":"hr_event_apply"}]'),
  ('request_one_time_payment', 1, true,
   '{"type":"object","required":["employment_id","payment_date","amount","reason_code"],"properties":{"employment_id":{"type":"string"},"payment_date":{"type":"string","format":"date"},"amount":{"type":"number"},"currency":{"type":"string"},"reason_code":{"type":"string"},"reason":{"type":"string"}}}',
   '[{"key":"manager_approval","type":"approval","role":"manager"},{"key":"pay_review","type":"approval","role":"hr_partner","condition":"pay_review"},{"key":"commit","type":"system","handler":"hr_event_apply"}]');
insert into bp_action_policy (bp_type, action, role_code) values
  ('request_compensation_change', 'initiate', 'manager'), ('request_compensation_change', 'initiate', 'hr_partner'),
  ('request_compensation_change', 'initiate', 'hr_admin'),
  ('request_one_time_payment', 'initiate', 'manager'), ('request_one_time_payment', 'initiate', 'hr_partner'),
  ('request_one_time_payment', 'initiate', 'hr_admin');

-- Access: everyone signed in reads the reason list; pay is read under the compensation grant (AI-045 set form) and
-- each read of it is logged (SEC-008).
alter table pay_change_reason enable row level security;
alter table pay_change_reason force row level security;
alter table one_time_payment enable row level security;
alter table one_time_payment force row level security;
revoke all on pay_change_reason, one_time_payment from public;
grant select on pay_change_reason, one_time_payment to core_app;
create policy pay_change_reason_read on pay_change_reason for select to core_app using (core_person_id() is not null);
-- Wrapped for SEC-008's read log (0053) as every compensation read policy is: a row the reader may see is logged.
create policy one_time_payment_read on one_time_payment for select to core_app
  using (case when ((employment_id is not null and (select core_reads_all('compensation')))
                    or employment_id in (select core_readable_employments('compensation')))
              then core_log.core_note_read_employment(employment_id, 'compensation'::text) else false end);

-- ---------------------------------------------------------------------------------------------------------------
-- An amount a person typed: finite, above zero at two decimals, and within numeric(14,2).
create function hr_pay_amount(p_value text, p_field text) returns numeric language plpgsql immutable as $$
declare n numeric;
begin
  begin
    n := round(p_value::numeric, 2);
  exception when others then
    n := null;
  end;
  if n is null or n = 'NaN' or n <= 0 or n > 999999999999.99 then
    raise exception 'hr_event: % must be a number above zero and at most 999,999,999,999.99', p_field
      using errcode = 'invalid_parameter_value';
  end if;
  return n;
end $$;

-- A currency a person typed, or the one already in use: an ISO code in the currency table.
create function hr_pay_currency(p_value text) returns text language plpgsql stable as $$
declare c text := upper(btrim(p_value));
begin
  if c is null or not exists (select 1 from currency where code = c) then
    raise exception 'hr_event: currency % is not a known ISO 4217 code', coalesce(p_value, '(none)')
      using errcode = 'invalid_parameter_value';
  end if;
  return c;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- The plan of a pay change or one-time payment, in the shape of hr_event_plan_base's. Writes nothing.
create function hr_pay_plan(p_type text, p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language plpgsql stable security definer as $$
declare
  inp jsonb := coalesce(p_input, '{}');
  v int; d date; emp employment; per person; cur assignment; j job_profile; g pay_grade; comp compensation; base compensation;
  rsn pay_change_reason; comp_key text; amt numeric; ccy text; freq text; outside boolean := false; pct numeric;
  limit_pct int; cutoff int; annual numeric; orgs uuid[]; org_name text; who text; summary text; label text;
  warns jsonb := '[]'; changes jsonb := '[]'; route jsonb := '[]'; review jsonb := '[]'; st jsonb; a record; person_json jsonb;
  approvers uuid[];
begin
  if p_type not in ('request_compensation_change', 'request_one_time_payment') then
    raise exception 'hr_event: % is not a pay process', p_type using errcode = 'invalid_parameter_value';
  end if;
  if p_initiator is null then
    raise exception 'hr_event: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  select max(version) into v from bp_definition where bp_type = p_type and active;
  select value into cutoff from hr_event_setting where key = 'payroll_cutoff_day';
  select value into limit_pct from hr_event_setting
  where key = case p_type when 'request_compensation_change' then 'pay_change_review_pct' else 'one_time_payment_review_pct' end;

  -- An employment whose pay you may not change looks the same as one that does not exist. Starting it needs the
  -- initiate role over the person's orgs and the compensation grant over the person: nobody proposes pay they may not see.
  select * into emp from employment where id = (inp ->> 'employment_id')::uuid;
  if emp.id is null or (p_check_access and (emp.person_id = p_initiator
       or not hr_can_initiate(p_type, array(select core_person_orgs(emp.person_id)))
       or not core_can_employment(emp.id, 'compensation'))) then
    raise exception 'hr_event: no employment % whose pay you may change', inp ->> 'employment_id'
      using errcode = 'insufficient_privilege';
  end if;
  -- The plan returns the person's current pay (amount, change, grade range): a read of their compensation that the
  -- SEC-008 log records, as a table read would be. Re-planning at approval (p_check_access false) is not a read.
  if p_check_access then
    perform core_log.core_note_read_employment(emp.id, 'compensation');
  end if;
  d := (inp ->> case p_type when 'request_one_time_payment' then 'payment_date' else 'effective_date' end)::date;
  if d is null then
    raise exception 'hr_event: % is required', case p_type when 'request_one_time_payment' then 'payment_date' else 'effective_date' end
      using errcode = 'invalid_parameter_value';
  end if;
  select * into rsn from pay_change_reason r where r.code = inp ->> 'reason_code' and r.active and p_type = any (r.applies_to);
  if rsn.code is null then
    raise exception 'hr_event: reason_code must be one of %',
      (select string_agg(r.code, ', ' order by r.code) from pay_change_reason r where r.active and p_type = any (r.applies_to))
      using errcode = 'invalid_parameter_value';
  end if;
  select * into per from person where id = emp.person_id;
  orgs := array(select core_person_orgs(emp.person_id));
  select * into cur from assignment x where x.employment_id = emp.id and x.valid_during @> d and upper_inf(x.recorded_during);
  if cur.id is null then
    warns := warns || hr_rule('HR-012-NO-ASSIGNMENT', null, 'error', jsonb_build_object('date', d),
                              'There is no job on ' || d || ' to pay (before the hire date, or after the employment ended).');
  end if;
  if emp.hire_date is not null and d < emp.hire_date then
    warns := warns || hr_rule('HR-012-BEFORE-HIRE', 'DQ-01', 'error', jsonb_build_object('hire_date', emp.hire_date),
                              'The date is before the hire date ' || emp.hire_date || '.');
  end if;
  select * into j from job_profile where id = cur.job_profile_id;
  select * into g from pay_grade where code = j.pay_grade;
  select * into base from compensation c where c.employment_id = emp.id and c.component = 'base'
    and c.valid_during @> d and upper_inf(c.recorded_during);

  if p_type = 'request_compensation_change' then
    comp_key := coalesce(nullif(btrim(inp ->> 'component'), ''), 'base');
    if comp_key not in ('base', 'allowance', 'bonus_target', 'hourly') then
      raise exception 'hr_event: component is base, allowance, bonus_target or hourly' using errcode = 'invalid_parameter_value';
    end if;
    amt := hr_pay_amount(inp -> 'pay' ->> 'amount', 'pay.amount');
    select * into comp from compensation c where c.employment_id = emp.id and c.component = comp_key
      and c.valid_during @> d and upper_inf(c.recorded_during);
    if exists (select 1 from compensation c where c.employment_id = emp.id and c.component = comp_key
               and upper_inf(c.recorded_during) and lower(c.valid_during) > d) then
      warns := warns || hr_rule('HR-012-PLANNED-PAY', null, 'error', jsonb_build_object('date', d),
                                'A later change to this pay is already planned. Change or rescind it first.');
    end if;
    ccy := hr_pay_currency(coalesce(inp -> 'pay' ->> 'currency', comp.currency, case when comp_key = 'base' then g.currency end, base.currency));
    freq := coalesce(inp -> 'pay' ->> 'frequency', comp.frequency, case when comp_key = 'base' then g.frequency end,
                     case when comp_key = 'hourly' then 'hourly' else 'annual' end);
    if freq not in ('annual','semiannual','quarterly','monthly','semimonthly','biweekly','weekly','daily','hourly') then
      raise exception 'hr_event: pay.frequency % is not a pay frequency', freq using errcode = 'invalid_parameter_value';
    end if;
    if comp.id is not null and amt = comp.amount and ccy = comp.currency and freq = comp.frequency then
      warns := warns || hr_rule('HR-012-NO-CHANGE', null, 'error', '{}', 'Nothing would change.');
    end if;
    -- Base pay against the grade of the job held on the date.
    if comp_key = 'base' then
      if g.code is null then
        warns := warns || hr_rule('HR-012-NO-GRADE', 'RW-03', 'info', '{}',
                                  'Job ' || coalesce(j.title, '?') || ' has no pay grade, so pay is not checked against a range.');
      elsif g.currency <> ccy or g.frequency <> freq then
        review := review || '"grade_not_comparable"'::jsonb;
        warns := warns || hr_rule('HR-012-GRADE-NOT-COMPARABLE', 'RW-03', 'warning',
                                  jsonb_build_object('grade', g.code, 'currency', g.currency, 'frequency', g.frequency),
                                  'Grade ' || g.code || ' is in ' || g.currency || ' ' || g.frequency || '; pay is ' || ccy || ' ' || freq
                                  || ', so it cannot be checked against the range: an HR partner also approves.');
      elsif amt > g.max_amount or amt < g.min_amount then
        outside := true;
        review := review || '"outside_grade"'::jsonb;
        warns := warns || hr_rule('HR-012-PAY-OUTSIDE-GRADE', 'RW-03', 'warning',
                                  jsonb_build_object('grade', g.code, 'min', g.min_amount, 'max', g.max_amount, 'currency', g.currency,
                                                     'frequency', g.frequency),
                                  'Pay ' || hr_money(amt) || ' ' || ccy || ' is '
                                  || case when amt > g.max_amount then 'above the maximum ' || hr_money(g.max_amount)
                                          else 'below the minimum ' || hr_money(g.min_amount) end
                                  || ' of grade ' || g.code || ': an HR partner also approves.');
      end if;
    end if;
    -- Against the current amount of the same component.
    if comp.id is null or comp.currency <> ccy or comp.frequency <> freq then
      review := review || '"not_comparable"'::jsonb;
      warns := warns || hr_rule('HR-012-NOT-COMPARABLE', null, 'warning',
                                jsonb_build_object('component', comp_key, 'limit_pct', limit_pct),
                                case when comp.id is null then 'There is no current ' || replace(comp_key, '_', ' ') || ' pay to compare with'
                                     else 'The current ' || replace(comp_key, '_', ' ') || ' pay is in ' || comp.currency || ' ' || comp.frequency end
                                || ', so the size of the change cannot be checked: an HR partner also approves.');
    elsif amt <> comp.amount then
      pct := round((amt - comp.amount) / comp.amount * 100, 1);
      if pct < 0 then
        review := review || '"decrease"'::jsonb;
        warns := warns || hr_rule('HR-012-PAY-DECREASE', null, 'warning', jsonb_build_object('change_pct', pct),
                                  'Pay goes down by ' || abs(pct) || '%: an HR partner also approves. Check the person has agreed in writing.');
      elsif pct > limit_pct then
        review := review || '"increase_over_limit"'::jsonb;
        warns := warns || hr_rule('HR-012-INCREASE-OVER-LIMIT', null, 'warning',
                                  jsonb_build_object('change_pct', pct, 'limit_pct', limit_pct),
                                  'A rise of ' || pct || '% is above the ' || limit_pct || '% limit: an HR partner also approves.');
      end if;
    end if;
    label := case comp_key when 'base' then 'Base pay' when 'allowance' then 'Allowance' when 'bonus_target' then 'Bonus target'
                           else 'Hourly rate' end;
    if comp.id is null or amt is distinct from comp.amount or ccy is distinct from comp.currency or freq is distinct from comp.frequency then
      changes := jsonb_build_array(jsonb_build_object('field', 'pay', 'label', label,
        'from', case when comp.id is not null then hr_money(comp.amount) || ' ' || comp.currency || ' ' || comp.frequency end,
        'to', hr_money(amt) || ' ' || ccy || ' ' || freq || coalesce(' (' || case when pct > 0 then '+' else '' end || pct || '%)', '')));
    end if;
  else
    amt := hr_pay_amount(inp ->> 'amount', 'amount');
    ccy := hr_pay_currency(coalesce(inp ->> 'currency', base.currency, g.currency));
    annual := base.amount * case base.frequency when 'annual' then 1 when 'semiannual' then 2 when 'quarterly' then 4
                                                when 'monthly' then 12 when 'semimonthly' then 24 when 'biweekly' then 26
                                                when 'weekly' then 52 end;
    if annual is null or base.currency <> ccy then
      review := review || '"not_comparable"'::jsonb;
      warns := warns || hr_rule('HR-012-NOT-COMPARABLE', null, 'warning', jsonb_build_object('limit_pct', limit_pct),
                                'There is no annual base pay in ' || ccy || ' to compare with, so the size of the payment cannot be checked: an HR partner also approves.');
    else
      pct := round(amt / annual * 100, 1);
      if pct > limit_pct then
        review := review || '"payment_over_limit"'::jsonb;
        warns := warns || hr_rule('HR-012-PAYMENT-OVER-LIMIT', null, 'warning',
                                  jsonb_build_object('pct_of_annual_base', pct, 'limit_pct', limit_pct),
                                  'The payment is ' || pct || '% of annual base pay, above the ' || limit_pct || '% limit: an HR partner also approves.');
      end if;
    end if;
    if exists (select 1 from one_time_payment o where o.employment_id = emp.id and o.pay_date = d and o.amount = amt
               and o.reason_code = rsn.code and upper_inf(o.recorded_during)) then
      warns := warns || hr_rule('HR-012-POSSIBLE-DUPLICATE', null, 'warning', '{}',
                                'The same payment, for the same reason on the same date, has already been made.');
    end if;
    changes := jsonb_build_array(jsonb_build_object('field', 'one_time_payment', 'label', 'One-time payment (' || rsn.label || ')',
      'from', null, 'to', hr_money(amt) || ' ' || ccy || coalesce(' (' || pct || '% of annual base pay)', '')));
  end if;

  -- Dates, as for a job change.
  if d < current_date then
    warns := warns || hr_rule('HR-002-BACKDATED', null, 'warning', jsonb_build_object('today', current_date),
                              'Back-dated: effective ' || d || ', before today. Payroll may need a retro adjustment.');
  end if;
  if d <= (date_trunc('month', current_date) + interval '1 month - 1 day')::date
     and extract(day from current_date) > cutoff then
    warns := warns || hr_rule('HR-002-AFTER-CUTOFF', null, 'warning', jsonb_build_object('payroll_cutoff_day', cutoff),
                              'Past this month''s payroll cut-off (day ' || cutoff || '): the change reaches pay next month.');
  end if;

  -- The approval route, from the definition: the pay review step only when a reason for it was found.
  for st in select x from bp_definition dd, jsonb_array_elements(dd.steps) x
            where dd.bp_type = p_type and dd.version = v and x ->> 'type' in ('approval', 'review') loop
    if st ->> 'condition' is not null and not (st ->> 'condition' = 'pay_review' and jsonb_array_length(review) > 0) then
      continue;
    end if;
    if st ->> 'role' = 'manager' then
      select * into a from resolve_approver('manager', emp.id, p_initiator, current_date) limit 1;
      approvers := array_append(approvers, a.assignee_person_id);
      route := route || jsonb_build_object('step_key', st ->> 'key', 'type', st ->> 'type', 'role', 'manager',
        'assignee_person_id', a.assignee_person_id,
        'assignee', (select preferred_name || ' (' || public_id || ')' from person where id = a.assignee_person_id),
        'normal_assignee_person_id', a.normal_assignee_person_id, 'fallback_reason', a.fallback_reason);
    else
      -- The review is a second person: never the requester, the person paid, or the manager who approves first.
      select * into a from hr_role_approver(st ->> 'role', orgs,
                                           array_remove(array[p_initiator, per.id] || coalesce(approvers, '{}'), null)) limit 1;
      route := route || jsonb_build_object('step_key', st ->> 'key', 'type', st ->> 'type', 'role', st ->> 'role',
        'assignee_person_id', a.assignee_person_id,
        'assignee', (select preferred_name || ' (' || public_id || ', ' || replace(st ->> 'role', '_', ' ') || ')'
                     from person where id = a.assignee_person_id),
        'fallback_reason', a.fallback_reason, 'because', review);
    end if;
  end loop;

  org_name := (select name from org_unit where id = cur.supervisory_org_id);
  person_json := jsonb_build_object('person_id', per.id, 'name', per.preferred_name, 'public_id', per.public_id,
                                    'worker_number', emp.worker_number, 'employment_id', emp.id, 'team', org_name);
  who := per.preferred_name || ' (' || per.public_id || coalesce(', ' || emp.worker_number, '') || ', ' || coalesce(org_name, 'no team') || ')';
  summary := case p_type when 'request_compensation_change' then 'Change pay for ' else 'One-time payment to ' end
    || who || case p_type when 'request_compensation_change' then ' from ' else ' on ' end || to_char(d, 'FMDD Mon YYYY') || ': '
    || coalesce((select string_agg(c ->> 'label' || ' ' || coalesce(c ->> 'from', '-') || ' -> ' || coalesce(c ->> 'to', '-'), '; ')
                 from jsonb_array_elements(changes) c), 'no change')
    || '. Reason: ' || rsn.label
    || '. Approval: ' || coalesce((select string_agg(r ->> 'assignee', ', then ') from jsonb_array_elements(route) r), 'none')
    || case when exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info')
            then '. Warnings: ' || (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(warns) w where w ->> 'severity' <> 'info')
            else '' end || '.';

  return jsonb_build_object(
    'bp_type', p_type, 'bp_version', v, 'effective_date', d, 'person', person_json, 'summary', summary,
    'changes', changes, 'reason_code', rsn.code,
    'before', null,
    'after', jsonb_build_object('supervisory_org_id', cur.supervisory_org_id, 'position_id', cur.position_id,
                                'job_profile_id', cur.job_profile_id),
    'pay', jsonb_build_object(
             'component', coalesce(comp_key, 'one_time_payment'), 'amount', amt, 'currency', ccy, 'frequency', freq,
             'changing', true, 'current_amount', comp.amount, 'change_pct', pct,
             'grade', case when comp_key = 'base' then g.code end,
             'min', case when comp_key = 'base' then g.min_amount end, 'mid', case when comp_key = 'base' then g.mid_amount end,
             'max', case when comp_key = 'base' then g.max_amount end,
             'compa_ratio', case when comp_key = 'base' and g.code is not null and g.currency = ccy and g.frequency = freq
                                 then round(amt / g.mid_amount, 3) end,
             'outside_grade', outside, 'review_reasons', review, 'review_limit_pct', limit_pct),
    'route', route, 'warnings', warns,
    'blocked', exists (select 1 from jsonb_array_elements(warns) w where w ->> 'severity' = 'error'),
    'requires_approval', jsonb_array_length(route) > 0);
end $$;
comment on function hr_pay_plan(text, jsonb, uuid, boolean) is
  'HR-012: the plan of a pay change or one-time payment (pay against the grade and the current amount, the route with the HR partner review when it applies, warnings). Writes nothing.';

-- ---------------------------------------------------------------------------------------------------------------
-- Submit: as hr_event_submit does for a job change, with the employment as the subject (so the inbox never lets the
-- person approve their own pay) and the HR partner task posted only when the plan's route has it.
create function hr_pay_submit(p_type text, p_input jsonb, p_dry_run boolean, p_idempotency_key text)
returns jsonb language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id(); plan jsonb; req hr_event_request; h text; inst uuid; r jsonb; emp uuid; summary text;
  diff jsonb; ctx jsonb; mgr uuid;
begin
  if me is null then
    raise exception 'hr_event: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  plan := hr_event_plan(p_type, p_input, me, true);
  if coalesce(p_dry_run, true) then
    return plan || jsonb_build_object('dry_run', true);
  end if;
  if core_via_agent() is not null then
    raise exception 'hr_event: % is submitted by the person, not by an agent (human_only); a dry run is allowed', p_type
      using errcode = 'insufficient_privilege';
  end if;
  h := md5(p_type || ':' || coalesce(p_input, '{}')::text);
  if p_idempotency_key is not null then
    perform pg_advisory_xact_lock(hashtext('hr_event:' || me || ':' || p_idempotency_key));
    select * into req from hr_event_request where initiator_person_id = me and idempotency_key = p_idempotency_key;
    if found then
      if req.bp_type <> p_type or req.input_hash <> h then
        raise exception 'hr_event: idempotency key % was already used for a different request', p_idempotency_key
          using errcode = 'unique_violation';
      end if;
      return jsonb_build_object('dry_run', false, 'replayed', true, 'bp_instance_id', req.bp_instance_id,
                                'status', (select status from bp_instance where id = req.bp_instance_id));
    end if;
  end if;
  if (plan ->> 'blocked')::boolean then
    raise exception 'hr_event: cannot submit: %',
      (select string_agg(w ->> 'message', ' ') from jsonb_array_elements(plan -> 'warnings') w where w ->> 'severity' = 'error')
      using errcode = 'check_violation';
  end if;
  emp := (p_input ->> 'employment_id')::uuid;
  insert into hr_event_writing (xact) values (txid_current()) on conflict do nothing;
  inst := inbox_start(p_type, 'employment', emp,
                      jsonb_build_object('request', p_input,
                                         'route', (select coalesce(jsonb_agg(x ->> 'step_key'), '[]') from jsonb_array_elements(plan -> 'route') x)),
                      (plan ->> 'effective_date')::date);
  summary := plan ->> 'summary';
  diff := (select coalesce(jsonb_agg(jsonb_build_object('field', c ->> 'field', 'label', c ->> 'label',
                                                        'before', c -> 'from', 'after', c -> 'to')), '[]')
           from jsonb_array_elements(plan -> 'changes') c);
  ctx := jsonb_build_object('label', 'Checks before approval',
    'figures', (select coalesce(jsonb_agg(jsonb_build_object('label', w ->> 'rule_id', 'value', w ->> 'message',
                                                             'severity', w ->> 'severity', 'threshold', w -> 'threshold')), '[]')
                from jsonb_array_elements(plan -> 'warnings') w)
               || case when plan -> 'pay' ->> 'grade' is not null then jsonb_build_array(jsonb_build_object(
                    'label', 'Pay against grade ' || (plan -> 'pay' ->> 'grade'),
                    'value', hr_money((plan -> 'pay' ->> 'amount')::numeric) || ' (range ' || hr_money((plan -> 'pay' ->> 'min')::numeric)
                             || ' to ' || hr_money((plan -> 'pay' ->> 'max')::numeric) || ', compa-ratio '
                             || coalesce(plan -> 'pay' ->> 'compa_ratio', '-') || ')')) else '[]' end,
    'result', case when jsonb_array_length(plan -> 'warnings') = 0 then 'No warnings'
                   else jsonb_array_length(plan -> 'warnings') || ' warning(s): '
                        || (select string_agg(w ->> 'rule_id', ', ') from jsonb_array_elements(plan -> 'warnings') w) end);
  for r in select x from jsonb_array_elements(plan -> 'route') x loop
    mgr := (r ->> 'assignee_person_id')::uuid;
    insert into bp_task (bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status, summary, diff,
                         context, waiting_on, owning_role, normal_assignee_person_id, fallback_reason, requester_written)
    values (inst, r ->> 'step_key', r ->> 'type', case when mgr is null then r ->> 'role' end, mgr, 'open', summary, diff,
            ctx, case when r ->> 'role' = 'hr_partner' then 'hr_partner' else 'approver' end, r ->> 'role',
            (r ->> 'normal_assignee_person_id')::uuid, r ->> 'fallback_reason', true);
  end loop;
  delete from hr_event_writing where xact = txid_current();
  if p_idempotency_key is not null then
    insert into hr_event_request (initiator_person_id, idempotency_key, bp_type, input_hash, bp_instance_id)
    values (me, p_idempotency_key, p_type, h, inst);
  end if;
  return plan || jsonb_build_object('dry_run', false, 'replayed', false, 'bp_instance_id', inst,
                                    'status', (select status from bp_instance where id = inst));
end $$;
comment on function hr_pay_submit(text, jsonb, boolean, text) is
  'HR-012: the dry run and submit of a pay change or one-time payment. Called through hr_event.';

-- ---------------------------------------------------------------------------------------------------------------
-- Apply an approved pay change or one-time payment: one event and its rows, in the approver's transaction.
create function hr_pay_apply(i bp_instance) returns bigint
language plpgsql volatile security definer as $$
declare
  inp jsonb := i.input -> 'request'; plan jsonb; d date; ev bigint; emp_id uuid; comp compensation; k text; ids jsonb;
begin
  plan := hr_event_plan(i.bp_type, inp, i.initiator_person_id, false);
  if (plan ->> 'blocked')::boolean then
    raise exception 'hr_event: the approved % can no longer be applied: %', i.bp_type,
      (select string_agg(w ->> 'message', ' ') from jsonb_array_elements(plan -> 'warnings') w where w ->> 'severity' = 'error')
      using errcode = 'check_violation';
  end if;
  if exists (select 1 from jsonb_array_elements(plan -> 'route') r
             where not (i.input -> 'route') ? (r ->> 'step_key')) then
    raise exception 'hr_event: the approval route of this % has changed since it was submitted (pay against the grade or the review limit); submit it again',
      i.bp_type using errcode = 'check_violation';
  end if;
  d := (plan ->> 'effective_date')::date;
  emp_id := (inp ->> 'employment_id')::uuid;
  ids := (select coalesce(jsonb_agg(w ->> 'rule_id'), '[]') from jsonb_array_elements(plan -> 'warnings') w);

  if i.bp_type = 'request_compensation_change' then
    k := plan -> 'pay' ->> 'component';
    ev := core_insert_event('pay.changed', 'employment', emp_id, d,
            jsonb_build_object('fields', jsonb_build_array('pay'), 'component', k, 'reason_code', plan ->> 'reason_code',
                               'review', plan -> 'pay' -> 'review_reasons', 'warnings', ids),
            null, plan ->> 'reason_code', inp ->> 'reason', i.id, null, null, null);
    select * into comp from compensation c where c.employment_id = emp_id and c.component = k
      and c.valid_during @> d and upper_inf(c.recorded_during) for update;
    if comp.id is not null then
      update compensation set recorded_during = tstzrange(lower(recorded_during), now()) where id = comp.id;
      if lower(comp.valid_during) < d then
        insert into compensation (employment_id, component, amount, currency, frequency, pay_grade, valid_during, event_id)
        values (comp.employment_id, k, comp.amount, comp.currency, comp.frequency, comp.pay_grade,
                daterange(lower(comp.valid_during), d), comp.event_id);
      end if;
    end if;
    insert into compensation (employment_id, component, amount, currency, frequency, pay_grade, valid_during, event_id)
    values (emp_id, k, (plan -> 'pay' ->> 'amount')::numeric, plan -> 'pay' ->> 'currency', plan -> 'pay' ->> 'frequency',
            case when k = 'base' then plan -> 'pay' ->> 'grade' else comp.pay_grade end,
            daterange(d, case when comp.id is not null then upper(comp.valid_during) end), ev);
  else
    ev := core_insert_event('pay.one_time_payment', 'employment', emp_id, d,
            jsonb_build_object('fields', jsonb_build_array('one_time_payment'), 'reason_code', plan ->> 'reason_code',
                               'review', plan -> 'pay' -> 'review_reasons', 'warnings', ids),
            null, plan ->> 'reason_code', inp ->> 'reason', i.id, null, null, null);
    insert into one_time_payment (employment_id, amount, currency, pay_date, reason_code, event_id)
    values (emp_id, (plan -> 'pay' ->> 'amount')::numeric, plan -> 'pay' ->> 'currency', d, plan ->> 'reason_code', ev);
  end if;
  return ev;
end $$;
comment on function hr_pay_apply(bp_instance) is
  'HR-012: apply an approved pay change (pay.changed and its compensation rows) or one-time payment (pay.one_time_payment and its row).';

-- ---------------------------------------------------------------------------------------------------------------
-- HR-002's entry points dispatch on the process type. Hire and change_job reach the same code as before.
alter function hr_event_plan_base(text, jsonb, uuid, boolean) rename to hr_event_plan_staffing;
comment on function hr_event_plan_staffing(text, jsonb, uuid, boolean) is 'HR-002: the plan of a hire or job change with its own checks. Reached through hr_event_plan_base.';
create function hr_event_plan_base(p_type text, p_input jsonb, p_initiator uuid, p_check_access boolean)
returns jsonb language sql stable security definer as $$
  select case when p_type in ('request_compensation_change', 'request_one_time_payment')
              then hr_pay_plan(p_type, p_input, p_initiator, p_check_access)
              else hr_event_plan_staffing(p_type, p_input, p_initiator, p_check_access) end
$$;
comment on function hr_event_plan_base(text, jsonb, uuid, boolean) is 'HR-002 and HR-012: the plan of an HR event, by type (hr_event_plan_staffing or hr_pay_plan). HR-019 wraps it as hr_event_plan.';

alter function hr_event_submit(text, jsonb, boolean, text) rename to hr_event_submit_staffing;
comment on function hr_event_submit_staffing(text, jsonb, boolean, text) is 'HR-002: the dry run and submit of a hire or job change. Reached through hr_event_submit.';
create function hr_event_submit(p_type text, p_input jsonb, p_dry_run boolean, p_idempotency_key text)
returns jsonb language plpgsql volatile security definer as $$
begin
  if p_type in ('request_compensation_change', 'request_one_time_payment') then
    return hr_pay_submit(p_type, p_input, p_dry_run, p_idempotency_key);
  end if;
  return hr_event_submit_staffing(p_type, p_input, p_dry_run, p_idempotency_key);
end $$;
comment on function hr_event_submit(text, jsonb, boolean, text) is 'HR-002 and HR-012: the dry run and submit of an HR event, by type. Called through hr_event (HR-019).';

alter function hr_event_apply(bp_instance) rename to hr_event_apply_staffing;
comment on function hr_event_apply_staffing(bp_instance) is 'HR-002: apply an approved hire or job change. Reached through hr_event_apply.';
create function hr_event_apply(i bp_instance) returns bigint language plpgsql volatile security definer as $$
begin
  if i.bp_type in ('request_compensation_change', 'request_one_time_payment') then
    return hr_pay_apply(i);
  end if;
  return hr_event_apply_staffing(i);
end $$;
comment on function hr_event_apply(bp_instance) is 'HR-002 and HR-012: apply an approved HR event, by type.';

-- The guard (0026, 0049): the pay processes are started with hr_event() only.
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
  if typ is null or typ not in ('hire', 'change_job', 'reorganization', 'request_compensation_change', 'request_one_time_payment') then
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

-- A task decided (0026): the pay processes complete the same way.
create or replace function hr_event_task_decided() returns trigger language plpgsql security definer as $$
declare i bp_instance;
begin
  if new.status is not distinct from old.status or new.status <> 'approved' then
    return null;
  end if;
  select * into i from bp_instance where id = new.bp_instance_id for update;
  if i.bp_type not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment') or i.status <> 'in_progress' then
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

-- Approved (0027): applied with the staffing marker set, queued behind any correction or rebuild of the same worker.
create or replace function hr_event_instance_approved() returns trigger language plpgsql security definer as $$
declare ev bigint;
begin
  if new.bp_type not in ('hire', 'change_job', 'request_compensation_change', 'request_one_time_payment')
     or new.status is not distinct from old.status then
    return new;
  end if;
  if old.status = 'completed' then
    new.status := 'completed';
    return new;
  end if;
  if new.status = 'approved' then
    if new.bp_type <> 'hire' then
      perform pg_advisory_xact_lock(hashtext('hr_rebuild:' || (new.input -> 'request' ->> 'employment_id')));
    end if;
    insert into hr_staffing_writing (xact) values (txid_current()) on conflict do nothing;
    ev := hr_event_apply(new);
    delete from hr_staffing_writing where xact = txid_current();
    new.status := 'completed';
    if new.subject_id is null then
      new.subject_type := 'employment';
      new.subject_id := (select subject_id from event_log where id = ev);
    end if;
  end if;
  return new;
end $$;

-- Pay events are recorded by hr_event's approval only, like hires and job changes (0027).
create or replace function hr_staffing_event_guard() returns trigger language plpgsql security definer as $$
begin
  if core_in_session() and not exists (select 1 from hr_staffing_writing where xact = txid_current())
     and (new.event_type like any (array['worker.hired%', 'job.changed%', 'pay.changed%', 'pay.one_time_payment%'])
          or exists (select 1 from event_log x where x.id in (new.corrects_event_id, new.rescinds_event_id)
                     and x.event_type like any (array['worker.hired%', 'job.changed%', 'pay.changed%', 'pay.one_time_payment%']))) then
    raise exception 'event_log: hires and job changes are recorded by hr_event, hr_correct and hr_rescind only (pay changes and one-time payments by hr_event)'
      using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- HR-004's fold includes pay changes: their compensation rows are recorded as event detail and rebuilt like the rest.
create or replace function hr_events_in_effect(p_employment uuid, p_known_at timestamptz default now())
returns setof event_log language sql stable security definer as $$
  select e.* from event_log e
  where e.subject_type = 'employment' and e.subject_id = p_employment
    and e.event_type in ('worker.hired', 'job.changed', 'pay.changed') and e.recorded_at <= p_known_at
    and not exists (select 1 from event_log x where (x.rescinds_event_id = e.id or x.corrects_event_id = e.id)
                    and x.recorded_at <= p_known_at)
  order by e.effective_date, e.id
$$;

create or replace function hr_detail_record() returns trigger language plpgsql security definer as $$
declare e event_log;
begin
  if not upper_inf(new.recorded_during) or isempty(new.valid_during) then
    return null;
  end if;
  select * into e from event_log where id = new.event_id;
  if e.event_type in ('worker.hired', 'job.changed', 'pay.changed') and lower(new.valid_during) = e.effective_date then
    perform hr_detail_capture(e, new.employment_id, tg_table_name, to_jsonb(new));
  end if;
  return null;
end $$;

create or replace function hr_rebuildable(p_employment uuid) returns boolean language sql stable security definer as $$
  select not exists (
    select 1 from (select event_id from assignment where employment_id = p_employment and upper_inf(recorded_during)
                   union all select event_id from org_assignment where employment_id = p_employment and upper_inf(recorded_during)
                   union all select event_id from compensation where employment_id = p_employment and upper_inf(recorded_during)) r
    join event_log x on x.id = r.event_id where x.event_type not in ('worker.hired', 'job.changed', 'pay.changed'))
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Undo (HR-004's hr_rescind): an HR partner or HR admin rescinds a pay change or withdraws a one-time payment. A pay
-- change leaves the fold and hr_rebuild restores the pay before it (so a hire with a later pay change can be rescinded
-- once that change is); a withdrawn payment's row is closed. A pay change is not corrected in place: rescind it and
-- request the right one.
insert into bp_action_policy (bp_type, action, role_code) values
  ('request_compensation_change', 'rescind', 'hr_partner'), ('request_compensation_change', 'rescind', 'hr_admin'),
  ('request_one_time_payment', 'rescind', 'hr_partner'), ('request_one_time_payment', 'rescind', 'hr_admin');

create or replace function hr_fix_target(p_event bigint, p_action text)
returns event_log language plpgsql volatile security definer as $$
declare e event_log; typ text;
begin
  perform pg_advisory_xact_lock(hashtext('hr_rebuild:' || coalesce((select subject_id::text from event_log where id = p_event), '')));
  select * into e from event_log where id = p_event;
  typ := case e.event_type when 'worker.hired' then 'hire' when 'job.changed' then 'change_job'
                           when 'pay.changed' then 'request_compensation_change'
                           when 'pay.one_time_payment' then 'request_one_time_payment' end;
  -- An event you may not fix looks the same as one that does not exist.
  if e.id is null or typ is null or e.subject_type <> 'employment'
     or (select person_id from employment where id = e.subject_id) = core_person_id()
     or not hr_can_act(typ, case when e.event_type like 'pay.%' then 'rescind' else p_action end,
                       array(select core_person_orgs((select person_id from employment where id = e.subject_id)))) then
    raise exception 'hr_%: no event % that you may %', p_action, p_event, p_action using errcode = 'insufficient_privilege';
  end if;
  if not hr_rebuildable(e.subject_id) then
    raise exception 'hr_%: this worker has job or pay history from other processes (such as a transfer); % it there', p_action, p_action
      using errcode = 'feature_not_supported';
  end if;
  -- A worker's projection rows are closed once per transaction: one fix per worker per transaction.
  if exists (select 1 from event_log x where x.subject_type = 'employment' and x.subject_id = e.subject_id
             and x.recorded_at = now() and coalesce(x.corrects_event_id, x.rescinds_event_id) is not null
             and x.event_type like any (array['worker.hired%', 'job.changed%', 'pay.changed%', 'pay.one_time_payment%'])) then
    raise exception 'hr_%: this worker was already corrected in this transaction; % event % in a new one', p_action, p_action, p_event
      using errcode = 'invalid_parameter_value';
  end if;
  if exists (select 1 from event_log x where x.rescinds_event_id = e.id) then
    raise exception 'hr_%: event % is rescinded', p_action, p_event using errcode = 'invalid_parameter_value';
  end if;
  if exists (select 1 from event_log x where x.corrects_event_id = e.id) then
    raise exception 'hr_%: event % has been corrected; % the latest correction, event %', p_action, p_event, p_action,
      (select max(x.id) from event_log x where x.corrects_event_id = e.id) using errcode = 'invalid_parameter_value';
  end if;
  -- Undoing a pay decision takes someone other than those who made it: not the requester, not an approver.
  if e.event_type like 'pay.%' and core_person_id() in (
       select i.initiator_person_id from bp_instance i where i.id = e.bp_instance_id
       union all select t.decided_by from bp_task t where t.bp_instance_id = e.bp_instance_id and t.decided_by is not null) then
    raise exception 'hr_%: you asked for or approved event %; someone else must % it', p_action, p_event, p_action
      using errcode = 'insufficient_privilege';
  end if;
  if p_action = 'correct' and e.event_type like 'pay.%' then
    raise exception 'hr_correct: a pay change or payment is not corrected in place; rescind event % and request the right one', p_event
      using errcode = 'feature_not_supported';
  end if;
  return e;
end $$;

-- Withdrawing a one-time payment closes its row, in the rescind's transaction. Only hr_rescind's write counts: it
-- holds the staffing marker (never granted), and the rescinded event must be a payment to the same employment. A
-- rescind event written any other way (a load inserts into event_log outside a session) closes nothing.
create function hr_one_time_payment_withdrawn() returns trigger language plpgsql security definer as $$
begin
  if not exists (select 1 from hr_staffing_writing where xact = txid_current())
     or not exists (select 1 from event_log x where x.id = new.rescinds_event_id and x.event_type = 'pay.one_time_payment'
                    and x.subject_type = 'employment' and x.subject_id = new.subject_id) then
    return null;
  end if;
  update one_time_payment set recorded_during = tstzrange(lower(recorded_during), now())
  where event_id = new.rescinds_event_id and employment_id = new.subject_id and upper_inf(recorded_during);
  return null;
end $$;
create trigger event_log_one_time_payment_withdrawn after insert on event_log
  for each row when (new.event_type = 'pay.one_time_payment.rescinded' and new.rescinds_event_id is not null)
  execute function hr_one_time_payment_withdrawn();

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['hr_pay_plan(text, jsonb, uuid, boolean)', 'hr_pay_submit(text, jsonb, boolean, text)',
                           'hr_pay_apply(bp_instance)', 'hr_event_plan_base(text, jsonb, uuid, boolean)',
                           'hr_event_submit(text, jsonb, boolean, text)', 'hr_event_apply(bp_instance)',
                           'hr_event_guard()', 'hr_event_task_decided()', 'hr_event_instance_approved()',
                           'hr_staffing_event_guard()', 'hr_events_in_effect(uuid, timestamptz)', 'hr_detail_record()',
                           'hr_rebuildable(uuid)', 'hr_pay_amount(text, text)', 'hr_pay_currency(text)',
                           'hr_fix_target(bigint, text)', 'hr_one_time_payment_withdrawn()'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
