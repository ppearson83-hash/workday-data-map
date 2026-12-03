-- HR-007, migration 0044: governed people analytics. The rpt_* views and functions are the one place headcount,
-- movements, absence, pay bands, span of control and process cycle time are read from: by the headcount page, by
-- text-to-SQL (AI-009) and by budget versus actual (FIN-014).
--
-- * Every view runs with the caller's rights (security_invoker), and every function is security invoker: row-level
--   security on employment, assignment, org_assignment, compensation, leave_ledger and bp_task decides which rows a
--   person sees. A manager sees their subtree; pay columns come from compensation, so a reader without the pay grant
--   gets null pay, never someone's figure.
-- * As-of support: rpt_headcount_on(on, known_at) and rpt_movements_between(from, to, known_at) answer for any
--   business date, as the database knew it at any moment (HR-022's bitemporal history). The views rpt_headcount and
--   rpt_movements are the same for today, as known now, and their column comments document the functions' columns.
-- * Who counts in headcount on a date: an employment whose status version valid on that date (as known at known_at)
--   is active, on_leave, or pre_hire (a hire whose start date has come or, for a future date, will have come: a
--   pre_hire version only runs from the hire date). An employment with no history known at known_at (written before
--   HR-022 recorded it) falls back to its columns: hired on or before the date and not past its termination date.
--   An employment with history counts only from what was recorded by known_at, so a backdated hire is not counted
--   as known before it was written; for moments before 0014's backfill (an upgraded database) its columns answer.
-- * rpt_metric holds each measure's written definition and formula (public reference data); the page and the
--   question tool show it beside every figure.
-- * Pay is annualised from the component's frequency: annual 1, semiannual 2, quarterly 4, monthly 12, semimonthly
--   24, biweekly 26, weekly 52, daily 260, hourly 2080 x FTE. Compa-ratio is annual base / grade mid.
-- * Small-cell suppression (SEC-010) applies to aggregates over special-category data. No rpt view carries a
--   special-category column (absence leaves the plan out), so none is needed today.

-- ---------------------------------------------------------------------------------------------------------------
-- Annual amount of a pay component.
create function rpt_annualise(p_amount numeric, p_frequency text, p_fte numeric default 1) returns numeric
language sql immutable as $$
  select round(p_amount * case p_frequency
    when 'annual' then 1 when 'semiannual' then 2 when 'quarterly' then 4 when 'monthly' then 12
    when 'semimonthly' then 24 when 'biweekly' then 26 when 'weekly' then 52 when 'daily' then 260
    when 'hourly' then 2080 * coalesce(p_fte, 1) end, 2)
$$;
comment on function rpt_annualise(numeric, text, numeric) is 'HR-007: a pay amount as a year: annual 1, semiannual 2, quarterly 4, monthly 12, semimonthly 24, biweekly 26, weekly 52, daily 260, hourly 2080 x FTE.';

-- ---------------------------------------------------------------------------------------------------------------
-- When 0014 backfilled employment_status: the backfill's versions are recorded from the moment 0014 ran (the same
-- transaction as its core_schema_migration row), so on an upgraded database nothing is recorded before then. Null on
-- a database without the migration log.
create function rpt_status_backfill_at() returns timestamptz language plpgsql stable security definer as $$
declare t timestamptz;
begin
  if pg_catalog.to_regclass('core_schema_migration') is null then return null; end if;
  execute 'select applied_at from core_schema_migration where version = $1' into t using '0014_employment_status_history';
  return t;
end $$;
comment on function rpt_status_backfill_at() is 'HR-007: when migration 0014 backfilled employment_status (its versions are recorded from then); null without the migration log.';

-- ---------------------------------------------------------------------------------------------------------------
-- Headcount: one row per employment counted on p_on, as known at p_known_at.
create function rpt_headcount_on(p_on date default current_date, p_known_at timestamptz default now())
returns table (as_of date, known_at timestamptz, employment_id uuid, person_id uuid, worker_number text,
               worker_type text, status text, hire_date date, termination_date date, years_of_service numeric,
               is_primary boolean, fte numeric, position_id uuid, job_profile_id uuid, supervisory_org_id uuid,
               manager_employment_id uuid, location_id uuid, company_id uuid, cost_center_id uuid,
               annual_base_pay numeric, pay_currency char(3), pay_grade text)
language sql stable security invoker as $$
  select p_on, p_known_at, e.id, e.person_id, e.worker_number, e.worker_type,
         coalesce(h.status_on, e.status),
         coalesce(h.first_day, e.hire_date),
         case when h.first_day is null then e.termination_date else h.term_date end,
         round((p_on - coalesce(h.first_day, e.hire_date)) / 365.25, 2),
         e.is_primary, coalesce(a.fte, 1), a.position_id, a.job_profile_id, a.supervisory_org_id,
         a.manager_employment_id, a.location_id, co.org_unit_id, cc.org_unit_id,
         rpt_annualise(pay.amount, pay.frequency, a.fte), pay.currency, pay.pay_grade
  from employment e
  -- employment_status read once: whether any history exists, the first day and termination date as known at
  -- p_known_at, and the status on p_on.
  cross join lateral (
    select count(*) > 0 as has_history, min(lower(x.recorded_during)) as first_recorded,
           min(lower(x.valid_during)) filter (where x.recorded_during @> p_known_at) as first_day,
           max(x.termination_date) filter (where x.recorded_during @> p_known_at and x.status = 'terminated'
                                           and upper_inf(x.valid_during)) as term_date,
           max(x.status) filter (where x.recorded_during @> p_known_at and x.valid_during @> p_on) as status_on
    from employment_status x where x.employment_id = e.id) h
  cross join (select rpt_status_backfill_at() as at) b
  left join assignment a on a.employment_id = e.id and a.valid_during @> p_on and a.recorded_during @> p_known_at
  left join org_assignment co on co.employment_id = e.id and co.org_type = 'company' and co.valid_during @> p_on
                             and co.recorded_during @> p_known_at
  left join org_assignment cc on cc.employment_id = e.id and cc.org_type = 'cost_center' and cc.valid_during @> p_on
                             and cc.recorded_during @> p_known_at
  left join compensation pay on pay.employment_id = e.id and pay.component = 'base' and pay.valid_during @> p_on
                            and pay.recorded_during @> p_known_at
  -- An employment with history counts only from what was recorded by p_known_at, so a hire written later is not known
  -- earlier. The exception is the 0014 backfill: before it ran, history was kept only in employment's columns, so an
  -- employment whose first version is the backfill (or that has none) is read from its columns for earlier moments.
  where case when h.has_history and not (p_known_at < h.first_recorded and coalesce(h.first_recorded = b.at, false))
             then h.status_on in ('active', 'on_leave', 'pre_hire')
             else e.hire_date <= p_on and (e.termination_date is null or p_on <= e.termination_date) end
$$;
comment on function rpt_headcount_on(date, timestamptz) is 'HR-007: one row per employment counted in headcount on p_on (active, on leave, or a hire whose start date has come), as known at p_known_at, with its assignment, company, cost center and annual base pay on that date. Columns as rpt_headcount. Runs with the caller''s rights.';

create view rpt_headcount with (security_invoker = true) as select * from rpt_headcount_on(current_date, now());
comment on view rpt_headcount is 'HR-007: headcount today, as known now: one row per employment that is active, on leave, or a hire whose start date has come. For another date or an earlier state of knowledge use rpt_headcount_on(on, known_at). Headcount = count(*); FTE = sum(fte).';
comment on column rpt_headcount.as_of is 'The business date the row answers for.';
comment on column rpt_headcount.known_at is 'The moment of knowledge: the row is what the database recorded as true at this time.';
comment on column rpt_headcount.employment_id is 'The employment (employment.id). One person can hold more than one.';
comment on column rpt_headcount.person_id is 'The person (person.id).';
comment on column rpt_headcount.worker_number is 'The worker number, unique per employment.';
comment on column rpt_headcount.worker_type is 'employee or contingent.';
comment on column rpt_headcount.status is 'active, on_leave, or pre_hire (a hire on or after its start date not yet marked active) on as_of; all count in headcount.';
comment on column rpt_headcount.hire_date is 'First day of the employment, as known at known_at.';
comment on column rpt_headcount.termination_date is 'Last day employed when a termination is recorded or planned, as known at known_at; null otherwise.';
comment on column rpt_headcount.years_of_service is 'Length of service on as_of in years: (as_of - hire_date) / 365.25, two decimals.';
comment on column rpt_headcount.is_primary is 'True for the person''s primary employment. Headcount of people counts primary employments only.';
comment on column rpt_headcount.fte is 'Full-time equivalent of the assignment on as_of (1 when no assignment is recorded).';
comment on column rpt_headcount.position_id is 'The position held on as_of (position.id).';
comment on column rpt_headcount.job_profile_id is 'The job profile on as_of (job_profile.id).';
comment on column rpt_headcount.supervisory_org_id is 'The supervisory organisation on as_of (org_unit.id, org_type supervisory).';
comment on column rpt_headcount.manager_employment_id is 'The manager''s employment on as_of, as resolved on the assignment.';
comment on column rpt_headcount.location_id is 'The work location on as_of (org_unit.id, org_type location).';
comment on column rpt_headcount.company_id is 'The company membership on as_of (org_unit.id, org_type company).';
comment on column rpt_headcount.cost_center_id is 'The cost center membership on as_of (org_unit.id, org_type cost_center).';
comment on column rpt_headcount.annual_base_pay is 'Base pay on as_of as a yearly amount (rpt_annualise). Null when the reader has no pay grant or no base pay is recorded. Class compensation.';
comment on column rpt_headcount.pay_currency is 'Currency of annual_base_pay. Class compensation.';
comment on column rpt_headcount.pay_grade is 'The pay grade on the base pay row. Class compensation.';

-- ---------------------------------------------------------------------------------------------------------------
-- Movements: hires, terminations and changes of job, position or supervisory org with an effective date in
-- [p_from, p_to], as known at p_known_at.
create function rpt_movements_between(p_from date, p_to date, p_known_at timestamptz default now())
returns table (employment_id uuid, person_id uuid, movement text, effective_date date, from_job_profile_id uuid,
               to_job_profile_id uuid, from_position_id uuid, to_position_id uuid, from_supervisory_org_id uuid,
               to_supervisory_org_id uuid, event_id bigint, company_id uuid, cost_center_id uuid)
language sql stable security invoker as $$
  select m.*, co.org_unit_id, cc.org_unit_id
  from (
  -- Hire: the first day the employment is active, on leave or starting (pre_hire).
  select e.id, e.person_id, 'hire', f.first_day, null::uuid, a.job_profile_id, null::uuid, a.position_id, null::uuid,
         a.supervisory_org_id, f.event_id
  from employment e
  cross join lateral (select min(lower(x.valid_during)) as first_day, (array_agg(x.event_id order by lower(x.valid_during)))[1] as event_id
                      from employment_status x where x.employment_id = e.id and x.recorded_during @> p_known_at
                        and x.status in ('active', 'on_leave', 'pre_hire')) f
  left join assignment a on a.employment_id = e.id and a.valid_during @> f.first_day and a.recorded_during @> p_known_at
  where f.first_day between p_from and p_to
  union all
  -- Termination: the last day employed. The version that ends the employment runs from that day + 1.
  select e.id, e.person_id, 'termination', lower(x.valid_during) - 1, a.job_profile_id, null, a.position_id, null,
         a.supervisory_org_id, null, x.event_id
  from employment e
  join employment_status x on x.employment_id = e.id and x.recorded_during @> p_known_at and x.status = 'terminated'
   and lower(x.valid_during) - 1 between p_from and p_to
   and exists (select 1 from employment_status y where y.employment_id = e.id and y.recorded_during @> p_known_at
               and y.status in ('active', 'on_leave', 'pre_hire') and upper(y.valid_during) = lower(x.valid_during))
  left join assignment a on a.employment_id = e.id and a.valid_during @> (lower(x.valid_during) - 1) and a.recorded_during @> p_known_at
  union all
  -- A change of job profile, position or supervisory org: an assignment that starts where another one ends.
  select e.id, e.person_id,
         case when n.job_profile_id is distinct from o.job_profile_id then 'job_change'
              when n.position_id is distinct from o.position_id then 'position_change' else 'org_change' end,
         lower(n.valid_during), o.job_profile_id, n.job_profile_id, o.position_id, n.position_id,
         o.supervisory_org_id, n.supervisory_org_id, n.event_id
  from assignment n
  join employment e on e.id = n.employment_id
  join assignment o on o.employment_id = n.employment_id and upper(o.valid_during) = lower(n.valid_during)
                   and o.recorded_during @> p_known_at
  where n.recorded_during @> p_known_at and lower(n.valid_during) between p_from and p_to
    and (n.job_profile_id, n.position_id, n.supervisory_org_id) is distinct from (o.job_profile_id, o.position_id, o.supervisory_org_id)
  ) m (employment_id, person_id, movement, effective_date, from_job_profile_id, to_job_profile_id, from_position_id,
       to_position_id, from_supervisory_org_id, to_supervisory_org_id, event_id)
  left join org_assignment co on co.employment_id = m.employment_id and co.org_type = 'company'
                             and co.valid_during @> m.effective_date and co.recorded_during @> p_known_at
  left join org_assignment cc on cc.employment_id = m.employment_id and cc.org_type = 'cost_center'
                             and cc.valid_during @> m.effective_date and cc.recorded_during @> p_known_at
$$;
comment on function rpt_movements_between(date, date, timestamptz) is 'HR-007: hires, terminations and job, position or org changes effective between p_from and p_to (inclusive), as known at p_known_at. Columns as rpt_movements. Runs with the caller''s rights.';

create view rpt_movements with (security_invoker = true) as
  select * from rpt_movements_between((current_date - interval '1 year')::date, current_date, now());
comment on view rpt_movements is 'HR-007: movements in the last 12 months to today, as known now. Joiners = count of hire; leavers = count of termination. For other dates or an earlier state of knowledge use rpt_movements_between(from, to, known_at).';
comment on column rpt_movements.employment_id is 'The employment that moved.';
comment on column rpt_movements.person_id is 'The person (person.id).';
comment on column rpt_movements.movement is 'hire, termination, job_change (job profile changed), position_change or org_change (supervisory org only).';
comment on column rpt_movements.effective_date is 'For a hire the first day; for a termination the last day employed; for a change the first day of the new assignment.';
comment on column rpt_movements.from_job_profile_id is 'Job profile before the movement (null for a hire).';
comment on column rpt_movements.to_job_profile_id is 'Job profile after the movement (null for a termination).';
comment on column rpt_movements.from_position_id is 'Position before the movement (null for a hire).';
comment on column rpt_movements.to_position_id is 'Position after the movement (null for a termination).';
comment on column rpt_movements.from_supervisory_org_id is 'Supervisory org before the movement (null for a hire).';
comment on column rpt_movements.to_supervisory_org_id is 'Supervisory org after the movement (null for a termination).';
comment on column rpt_movements.company_id is 'The company membership on effective_date (org_unit.id).';
comment on column rpt_movements.cost_center_id is 'The cost center membership on effective_date (org_unit.id).';
comment on column rpt_movements.event_id is 'The event that recorded the movement, where one is linked (null for a status written before HR-022 or by a plain write).';

-- ---------------------------------------------------------------------------------------------------------------
-- Absence: days taken per employment and calendar month, from the time-off ledger. core_app has no right on
-- leave_ledger (0010: the leave functions are the only way in), so this one reader is security definer and applies
-- the employment read check itself: a row shows exactly where the employment does. The plan is left out: per person
-- per month it can tell sickness or parental leave (special category), so no rpt row carries it and small-cell
-- suppression (SEC-010) is not needed.
create function rpt_absence_rows() returns table (employment_id uuid, month date, days_taken numeric)
language sql stable security definer as $$
  select l.employment_id, date_trunc('month', l.effective_date)::date, -sum(l.days)
  from leave_ledger l
  where l.entry_type in ('taken', 'cancelled') and core_can_employment_read(l.employment_id, 'employment')
  group by l.employment_id, date_trunc('month', l.effective_date)
$$;
comment on function rpt_absence_rows() is 'HR-007: days of time off taken per employment and month, for the employments the caller may read (core_can_employment_read). No plan code. Behind rpt_absence.';

create view rpt_absence with (security_invoker = true) as
select m.employment_id, m.month, m.days_taken, w.working_days, round(m.days_taken / nullif(w.working_days, 0), 4) as absence_rate
from rpt_absence_rows() m
cross join lateral (select count(*)::int as working_days
                    from generate_series(m.month, (m.month + interval '1 month' - interval '1 day')::date, interval '1 day') d
                    where extract(isodow from d) < 6) w;
comment on view rpt_absence is 'HR-007: time off taken per employment and month, all plans together (a request counts on its start date; a cancelled request reverses its line), for the employments the reader may see. Absence rate = days taken / weekdays in the month. No plan code: per person it could show sickness or parental leave.';
comment on column rpt_absence.employment_id is 'The employment (employment.id).';
comment on column rpt_absence.month is 'First day of the calendar month.';
comment on column rpt_absence.days_taken is 'Days taken in the month across all plans: taken lines less cancelled ones.';
comment on column rpt_absence.working_days is 'Weekdays (Monday to Friday) in the month.';
comment on column rpt_absence.absence_rate is 'days_taken / working_days, four decimals.';

-- ---------------------------------------------------------------------------------------------------------------
-- Pay bands: each employment's base pay today against its grade.
create view rpt_comp_bands with (security_invoker = true) as
select c.employment_id, c.pay_grade, g.currency as grade_currency, c.currency as pay_currency,
       rpt_annualise(c.amount, c.frequency, a.fte) as annual_base_pay,
       rpt_annualise(g.min_amount, g.frequency) as band_min, rpt_annualise(g.mid_amount, g.frequency) as band_mid,
       rpt_annualise(g.max_amount, g.frequency) as band_max,
       case when c.currency = g.currency
            then round(rpt_annualise(c.amount, c.frequency, a.fte) / rpt_annualise(g.mid_amount, g.frequency), 3) end as compa_ratio,
       case when c.currency = g.currency and g.max_amount > g.min_amount
            then round((rpt_annualise(c.amount, c.frequency, a.fte) - rpt_annualise(g.min_amount, g.frequency))
                       / (rpt_annualise(g.max_amount, g.frequency) - rpt_annualise(g.min_amount, g.frequency)), 3) end as range_position
from compensation c
join pay_grade g on g.code = c.pay_grade
left join assignment a on a.employment_id = c.employment_id and a.valid_during @> current_date and upper_inf(a.recorded_during)
where c.component = 'base' and c.valid_during @> current_date and upper_inf(c.recorded_during);
comment on view rpt_comp_bands is 'HR-007: base pay today against the pay grade band, for each employment the reader may see the pay of. Compa-ratio = annual base / band mid; range position = (annual base - min) / (max - min). Class compensation.';
comment on column rpt_comp_bands.employment_id is 'The employment (employment.id).';
comment on column rpt_comp_bands.pay_grade is 'The pay grade on the base pay row (pay_grade.code).';
comment on column rpt_comp_bands.grade_currency is 'Currency of the grade band.';
comment on column rpt_comp_bands.pay_currency is 'Currency of the base pay. Ratios are null when it differs from the band''s.';
comment on column rpt_comp_bands.annual_base_pay is 'Base pay as a yearly amount (rpt_annualise). Class compensation.';
comment on column rpt_comp_bands.band_min is 'Grade minimum as a yearly amount.';
comment on column rpt_comp_bands.band_mid is 'Grade midpoint as a yearly amount.';
comment on column rpt_comp_bands.band_max is 'Grade maximum as a yearly amount.';
comment on column rpt_comp_bands.compa_ratio is 'annual_base_pay / band_mid, three decimals.';
comment on column rpt_comp_bands.range_position is '(annual_base_pay - band_min) / (band_max - band_min), three decimals: 0 at the minimum, 1 at the maximum.';

-- ---------------------------------------------------------------------------------------------------------------
-- Span of control: direct reports per manager today.
create view rpt_span_of_control with (security_invoker = true) as
select h.manager_employment_id, count(*)::int as direct_reports, round(sum(h.fte), 2) as direct_reports_fte
from rpt_headcount h where h.manager_employment_id is not null
group by h.manager_employment_id;
comment on view rpt_span_of_control is 'HR-007: direct reports per manager today, among the employments the reader may see. Span of control = direct_reports.';
comment on column rpt_span_of_control.manager_employment_id is 'The manager''s employment.';
comment on column rpt_span_of_control.direct_reports is 'Employments in headcount today whose assignment names this manager.';
comment on column rpt_span_of_control.direct_reports_fte is 'Sum of those employments'' FTE.';

-- ---------------------------------------------------------------------------------------------------------------
-- Process cycle time: how long each step takes, per process type, from the tasks the reader may see.
create view rpt_process_cycle_time with (security_invoker = true) as
select i.bp_type, t.step_key, count(*)::int as decided_tasks,
       round((extract(epoch from percentile_cont(0.5) within group (order by t.decided_at - t.created_at)) / 3600)::numeric, 2) as median_hours,
       round((extract(epoch from percentile_cont(0.9) within group (order by t.decided_at - t.created_at)) / 3600)::numeric, 2) as p90_hours,
       (select count(*) from bp_task o join bp_instance oi on oi.id = o.bp_instance_id
        where o.status = 'open' and oi.bp_type = i.bp_type and o.step_key = t.step_key)::int as open_tasks
from bp_task t join bp_instance i on i.id = t.bp_instance_id
where t.decided_at is not null
group by i.bp_type, t.step_key;
comment on view rpt_process_cycle_time is 'HR-007: per process type and step, the median and 90th percentile time from a task''s creation to its decision, and how many are open now. Cycle time = decided_at - created_at.';
comment on column rpt_process_cycle_time.bp_type is 'The process type (bp_instance.bp_type).';
comment on column rpt_process_cycle_time.step_key is 'The step (bp_task.step_key).';
comment on column rpt_process_cycle_time.decided_tasks is 'Tasks of this step that have been decided.';
comment on column rpt_process_cycle_time.median_hours is 'Median hours from task created to decided.';
comment on column rpt_process_cycle_time.p90_hours is '90th percentile hours from task created to decided.';
comment on column rpt_process_cycle_time.open_tasks is 'Tasks of this step open now.';

create view rpt_open_tasks with (security_invoker = true) as
select t.id as bp_task_id, i.bp_type, t.step_key, t.assignee_person_id, t.assignee_role, t.created_at as open_since,
       round((extract(epoch from now() - t.created_at) / 3600)::numeric, 1) as open_hours
from bp_task t join bp_instance i on i.id = t.bp_instance_id
where t.status = 'open';
comment on view rpt_open_tasks is 'HR-007: tasks open now with how long each has waited; order by open_hours desc for the longest open, by assignee.';
comment on column rpt_open_tasks.bp_task_id is 'The task (bp_task.id).';
comment on column rpt_open_tasks.bp_type is 'The process type.';
comment on column rpt_open_tasks.step_key is 'The step.';
comment on column rpt_open_tasks.assignee_person_id is 'The person it waits on, when assigned to a person.';
comment on column rpt_open_tasks.assignee_role is 'The role it waits on, when assigned to a role.';
comment on column rpt_open_tasks.open_since is 'When the task was created.';
comment on column rpt_open_tasks.open_hours is 'Hours since open_since.';

-- ---------------------------------------------------------------------------------------------------------------
-- Open positions on a date.
create view rpt_open_positions with (security_invoker = true) as
select p.id as position_id, p.public_id, p.job_profile_id, p.supervisory_org_id, p.location_id, p.fte
from position p where p.status = 'open' and p.valid_during @> current_date;
comment on view rpt_open_positions is 'HR-007: positions open (approved, not filled) today. Open positions = count(*).';
comment on column rpt_open_positions.position_id is 'The position (position.id).';
comment on column rpt_open_positions.public_id is 'The position''s public id.';
comment on column rpt_open_positions.job_profile_id is 'The position''s job profile.';
comment on column rpt_open_positions.supervisory_org_id is 'The supervisory org the position sits in.';
comment on column rpt_open_positions.location_id is 'The position''s location.';
comment on column rpt_open_positions.fte is 'The position''s FTE.';

-- ---------------------------------------------------------------------------------------------------------------
-- The written definitions.
create table rpt_metric (
  code text primary key check (code ~ '^[a-z][a-z0-9_]*$'),
  name text not null,
  definition text not null,
  formula text not null,
  source text not null,
  unit text not null);
comment on table rpt_metric is 'HR-007: the written definition of each people measure, its formula and the rpt view or function it comes from. Public reference data.';
comment on column rpt_metric.code is 'Short code for the measure.';
comment on column rpt_metric.name is 'The measure''s name as shown.';
comment on column rpt_metric.definition is 'What the measure means, in words.';
comment on column rpt_metric.formula is 'How it is worked out, as SQL over the source.';
comment on column rpt_metric.source is 'The rpt view or function it comes from.';
comment on column rpt_metric.unit is 'people, fte, ratio, days, hours or positions.';
alter table rpt_metric enable row level security;
alter table rpt_metric force row level security;
revoke all on rpt_metric from public;
grant select on rpt_metric to core_app;
create policy rpt_metric_read on rpt_metric for select to core_app using (true);

insert into rpt_metric (code, name, definition, formula, source, unit) values
  ('headcount', 'Headcount', 'Employments active, on leave or starting by the date (a pending hire counts from its start date), as known at the moment asked. A person with two employments counts twice; count primary employments only for people.', 'count(*)', 'rpt_headcount_on(on, known_at)', 'people'),
  ('fte', 'FTE', 'Full-time equivalent of the employments in headcount, from each one''s assignment on the date.', 'sum(fte)', 'rpt_headcount_on(on, known_at)', 'fte'),
  ('joiners', 'Joiners', 'Employments whose first active day falls in the period.', 'count(*) filter (where movement = ''hire'')', 'rpt_movements_between(from, to, known_at)', 'people'),
  ('leavers', 'Leavers', 'Employments whose last day employed falls in the period.', 'count(*) filter (where movement = ''termination'')', 'rpt_movements_between(from, to, known_at)', 'people'),
  ('turnover', 'Turnover rate', 'Leavers in the period divided by the average of headcount at its start and its end.', 'leavers / ((headcount(from) + headcount(to)) / 2.0)', 'rpt_movements_between and rpt_headcount_on', 'ratio'),
  ('length_of_service', 'Length of service', 'Years from the hire date to the date, for each employment in headcount.', 'avg(years_of_service)', 'rpt_headcount_on(on, known_at)', 'ratio'),
  ('absence_rate', 'Absence rate', 'Days of time off taken in a month divided by the weekdays in that month.', 'sum(days_taken) / sum(working_days)', 'rpt_absence', 'ratio'),
  ('span_of_control', 'Span of control', 'Direct reports in headcount per manager today.', 'avg(direct_reports)', 'rpt_span_of_control', 'people'),
  ('compa_ratio', 'Compa-ratio', 'Annual base pay divided by the midpoint of the pay grade band.', 'annual_base_pay / band_mid', 'rpt_comp_bands', 'ratio'),
  ('open_positions', 'Open positions', 'Positions approved and not yet filled today.', 'count(*)', 'rpt_open_positions', 'positions'),
  ('cycle_time', 'Process cycle time', 'Time from a task''s creation to its decision, per process type and step.', 'percentile_cont(0.5) within group (order by decided_at - created_at)', 'rpt_process_cycle_time', 'hours');

-- ---------------------------------------------------------------------------------------------------------------
do $$ declare f text; begin
  foreach f in array array['rpt_annualise(numeric, text, numeric)', 'rpt_headcount_on(date, timestamptz)', 'rpt_absence_rows()', 'rpt_status_backfill_at()',
                           'rpt_movements_between(date, date, timestamptz)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function rpt_annualise(numeric, text, numeric), rpt_headcount_on(date, timestamptz), rpt_absence_rows(), rpt_status_backfill_at(),
  rpt_movements_between(date, date, timestamptz) to core_app;
grant select on rpt_headcount, rpt_movements, rpt_absence, rpt_comp_bands, rpt_span_of_control, rpt_process_cycle_time,
  rpt_open_tasks, rpt_open_positions to core_app;
