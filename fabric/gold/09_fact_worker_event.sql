-- Hires and leavers: one row per employment start and one per employment end that has passed on the run's as_of
-- date (FAB-012). Each carries the assignment slice the person started in or left from, with its job, org and
-- location, and slice_month_key: that slice with the month of the first day (hire) or last day (leave) the person
-- held it. The dated row scope is matched on it, so a manager sees a leaver's end date only when the person left
-- from the manager's own tree. Nothing about why a person left is here: the model carries no reason, rehire
-- eligibility, final pay or settlement.
with slice as (
  select a.id as assignment_id, a.employment_id, a.job_profile_id, a.supervisory_org_id, a.location_id, a.valid_during_from, a.valid_during_to
  from core_assignment a where a.recorded_during_to is null and a.valid_during_from <= {{as_of}}
), hire as (
  select e.id as employment_id, e.hire_date as event_date, s.assignment_id, s.job_profile_id, s.supervisory_org_id, s.location_id,
         case when s.valid_during_from > e.hire_date then s.valid_during_from else e.hire_date end as scope_day,
         row_number() over (partition by e.id order by s.valid_during_from) as rn
  from core_employment e
  left join slice s on s.employment_id = e.id and (s.valid_during_to is null or s.valid_during_to > e.hire_date)
  where e.hire_date is not null and e.hire_date <= {{as_of}}
), leave as (
  select e.id as employment_id, e.termination_date as event_date, s.assignment_id, s.job_profile_id, s.supervisory_org_id, s.location_id,
         case when s.valid_during_to is not null and s.valid_during_to <= e.termination_date
              then {{date_add(s.valid_during_to, -1)}} else e.termination_date end as scope_day,
         row_number() over (partition by e.id order by s.valid_during_from desc) as rn
  from core_employment e
  left join slice s on s.employment_id = e.id and s.valid_during_from <= e.termination_date
  where e.termination_date is not null and e.termination_date <= {{as_of}}
)
select employment_id, 'hire' as event_type, event_date, assignment_id,
       assignment_id * 1000000 + year(scope_day) * 100 + month(scope_day) as slice_month_key,
       job_profile_id, supervisory_org_id, location_id
from hire where rn = 1
union all
select employment_id, 'leave', event_date, assignment_id,
       assignment_id * 1000000 + year(scope_day) * 100 + month(scope_day),
       job_profile_id, supervisory_org_id, location_id
from leave where rn = 1
