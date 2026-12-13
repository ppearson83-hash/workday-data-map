-- Assignment history as known now (open in recorded time), split by month: one row per valid-time slice per
-- calendar month it touches, up to the month of the run's as_of date (FAB-012). The dated row scope
-- (sec_scope_month) is matched on slice_month_key (the slice and the month in one number), so a role sees a row only
-- where that slice sat in its scope in that month. valid_from and valid_to are the slice cut to the month, so Headcount keeps its date
-- logic. In the as_of month a slice that has not ended by as_of has a blank valid_to (still applies): nothing dated
-- after the run is carried, and the person stays counted where they were on the run date until the next load.
-- company_id and cost_center_id are the org memberships on the last day the row covers.
with m as (
  select distinct month_start, last_day(month_start) as month_end, {{date_add(last_day(month_start), 1)}} as next_month
  from dim_date where month_start <= {{as_of}}
), piece as (
  select a.id as assignment_id, a.employment_id, a.position_id, a.job_profile_id, a.supervisory_org_id, a.location_id,
         a.time_type, a.fte, m.month_start,
         case when a.valid_during_from > m.month_start then a.valid_during_from else m.month_start end as valid_from,
         case when a.valid_during_to is not null and a.valid_during_to <= m.next_month and a.valid_during_to <= {{as_of}}
                then a.valid_during_to
              when m.month_end >= {{as_of}} then null
              else m.next_month end as valid_to,
         case when a.valid_during_to is not null and a.valid_during_to <= m.next_month and a.valid_during_to <= {{as_of}}
                then {{date_add(a.valid_during_to, -1)}}
              when m.month_end >= {{as_of}} then {{as_of}}
              else m.month_end end as last_day_covered
  from core_assignment a
  join m on m.month_end >= a.valid_during_from and (a.valid_during_to is null or a.valid_during_to > m.month_start)
  where a.recorded_during_to is null and a.valid_during_from <= {{as_of}}
), org as (
  select p.assignment_id, p.month_start,
         max(case when o.org_type = 'company' then u.company_id end) as company_id,
         max(case when o.org_type = 'cost_center' then o.org_unit_id end) as cost_center_id
  from piece p
  join core_org_assignment o on o.employment_id = p.employment_id and o.recorded_during_to is null
   and o.valid_during_from <= p.last_day_covered and (o.valid_during_to is null or o.valid_during_to > p.last_day_covered)
  join core_org_unit u on u.id = o.org_unit_id
  group by p.assignment_id, p.month_start
)
select p.assignment_id, p.employment_id, p.position_id, p.job_profile_id, p.supervisory_org_id, p.location_id,
       org.company_id, org.cost_center_id, p.time_type, p.fte, p.month_start, p.valid_from, p.valid_to,
       p.assignment_id * 1000000 + year(p.month_start) * 100 + month(p.month_start) as slice_month_key
from piece p
left join org on org.assignment_id = p.assignment_id and org.month_start = p.month_start
