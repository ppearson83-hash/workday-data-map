-- Leave requests and where they stand, one row per assignment slice the leave runs through (FAB-012): leave that
-- spans a move is cut at the move, so each manager sees the days taken in their own team and no date beyond them.
-- Days are shared out by calendar days. Slices that start after the run's as_of date are not used: leave still to
-- come is on the slice the person holds on as_of, if that slice still runs when the leave starts. The dated row
-- scope is matched on slice_month_key: the slice, and the month the part starts in (the run month when it is still
-- to come). Leave, or a part of it, dated when the person holds no such slice (after they left, or after a
-- transfer still to come) keeps one row with no slice, which nobody with an org grant sees.
with part as (
  select r.id as leave_request_id, a.id as assignment_id, a.supervisory_org_id,
         case when a.valid_during_from > r.start_date then a.valid_during_from else r.start_date end as part_start,
         case when a.valid_during_to is not null and a.valid_during_to <= r.end_date
              then {{date_add(a.valid_during_to, -1)}} else r.end_date end as part_end
  from core_leave_request r
  join core_assignment a on a.employment_id = r.employment_id and a.recorded_during_to is null
   and a.valid_during_from <= {{as_of}}
   and a.valid_during_from <= r.end_date and (a.valid_during_to is null or a.valid_during_to > r.start_date)
), x as (
  select r.id as leave_request_id, r.employment_id, r.plan_code, r.status as leave_status, r.reason as leave_reason,
         p.assignment_id, p.supervisory_org_id,
         coalesce(p.part_start, r.start_date) as start_date, coalesce(p.part_end, r.end_date) as end_date,
         cast(case when p.assignment_id is null then r.days
                   else round(r.days * ({{days_between(p.part_start, p.part_end)}} + 1)
                              / ({{days_between(r.start_date, r.end_date)}} + 1), 2) end as decimal(6,2)) as leave_days
  from core_leave_request r left join part p on p.leave_request_id = r.id
), y as (
  select x.*, case when x.start_date > {{as_of}} then {{as_of}} else x.start_date end as scope_day from x
)
select leave_request_id, employment_id, plan_code, start_date, end_date, leave_days, leave_status, leave_reason,
       assignment_id, supervisory_org_id,
       assignment_id * 1000000 + year(scope_day) * 100 + month(scope_day) as slice_month_key
from y
