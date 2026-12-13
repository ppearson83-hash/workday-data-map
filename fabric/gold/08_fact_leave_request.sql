-- Leave requests and where they stand, one row per fact_assignment row the leave runs through (FAB-012): the leave
-- is cut at every move and at every month end, so each row carries the same slice_month_key as the assignment row
-- it was taken in, and a viewer sees the days taken while the person sat in their scope and no date beyond them.
-- Nothing dated after the run's as_of date cuts a row: a transfer or an end date still to come is not shown, and
-- leave still to come stays whole on the row the person holds on as_of. Days are shared out by calendar days,
-- rounded so the rows of one request add up to the request. Days of a request dated when the person holds no
-- assignment row (after they left, or in a gap) are kept on one more row with no slice and the request's own
-- dates, which nobody with an org grant sees.
with part as (
  select r.id as leave_request_id, f.assignment_id, f.supervisory_org_id, f.slice_month_key,
         case when f.valid_from > r.start_date then f.valid_from else r.start_date end as part_start,
         case when f.valid_to is not null and f.valid_to <= r.end_date
              then {{date_add(f.valid_to, -1)}} else r.end_date end as part_end,
         {{days_between(r.start_date, r.end_date)}} + 1 as all_days
  from core_leave_request r
  join fact_assignment f on f.employment_id = r.employment_id
   and f.valid_from <= r.end_date and (f.valid_to is null or f.valid_to > r.start_date)
), run as (
  select p.*, sum({{days_between(p.part_start, p.part_end)}} + 1)
                over (partition by p.leave_request_id order by p.part_start, p.assignment_id) as days_so_far
  from part p
), cut as (
  select u.leave_request_id, u.assignment_id, u.supervisory_org_id, u.slice_month_key, u.part_start, u.part_end,
         u.days_so_far, u.all_days,
         u.days_so_far - ({{days_between(u.part_start, u.part_end)}} + 1) as days_before
  from run u
), covered as (
  select leave_request_id, max(days_so_far) as days_covered from cut group by leave_request_id
)
select r.id as leave_request_id, r.employment_id, r.plan_code, c.part_start as start_date, c.part_end as end_date,
       cast(round(r.days * c.days_so_far / c.all_days, 2) - round(r.days * c.days_before / c.all_days, 2)
            as decimal(6,2)) as leave_days,
       r.status as leave_status, r.reason as leave_reason, c.assignment_id, c.supervisory_org_id, c.slice_month_key
from core_leave_request r join cut c on c.leave_request_id = r.id
union all
select r.id, r.employment_id, r.plan_code, r.start_date, r.end_date,
       cast(r.days - round(r.days * coalesce(v.days_covered, 0) / ({{days_between(r.start_date, r.end_date)}} + 1), 2)
            as decimal(6,2)),
       r.status, r.reason, cast(null as bigint), cast(null as bigint), cast(null as bigint)
from core_leave_request r left join covered v on v.leave_request_id = r.id
where coalesce(v.days_covered, 0) < {{days_between(r.start_date, r.end_date)}} + 1
