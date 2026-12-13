-- Leave requests and where they stand. Each row is tied to the assignment slice the person held on the first day
-- of leave (for leave that starts after the run's as_of date: the slice held on as_of), and to that day's month:
-- the dated row scope is matched on assignment_id and month_start (FAB-012). So leave taken in a team shows to that
-- team's manager, upcoming leave shows to today's manager, and leave dated when the person held no assignment
-- (after they left) shows to nobody with an org grant. supervisory_org_id is the org of that slice.
with r as (
  select q.*, case when q.start_date > {{as_of}} then {{as_of}} else q.start_date end as scope_day
  from core_leave_request q
)
select r.id as leave_request_id, r.employment_id, r.plan_code, r.start_date, r.end_date, r.days as leave_days,
       r.status as leave_status, r.reason as leave_reason,
       a.id as assignment_id, make_date(year(r.scope_day), month(r.scope_day), 1) as month_start, a.supervisory_org_id
from r
left join core_assignment a on a.employment_id = r.employment_id and a.recorded_during_to is null
 and a.valid_during_from <= r.scope_day and (a.valid_during_to is null or a.valid_during_to > r.scope_day)
