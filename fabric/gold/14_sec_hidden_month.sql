-- Counts of the people a viewer's org grant covered in a month but may no longer see person by person: leavers
-- whose end date is 24 months or more before as_of (FAB-012). The measures add these to the monthly totals so
-- history does not fall away as leavers age out. The viewer can already count the people they do see, so a total
-- gives this hidden part away; it is therefore rounded so that it cannot point at a person:
--   - headcount: rounded down to a whole multiple of five (0, 5, 10, ...). Fewer than five hidden people are never
--     counted, and any two months differ by 0 or by a multiple of five hidden people, so taking one month from
--     another never gives a change of 1 to 4. FTE is scaled by the same share. headcount_rounded is true where
--     1 to 4 people were left out, so a report can say the total is a lower bound.
--   - hires and leavers: 1 to 4 hidden hires (or leavers) in a month count as none, and the flag is true.
-- Only the rounded numbers are stored: a viewer can read their own rows here.
with hc as (
  select b.viewer_email, b.role_code, b.month_start, count(distinct b.employment_id) as n, sum(f.fte) as fte
  from scope_month_base b
  join fact_assignment f on f.employment_id = b.employment_id and f.month_start = b.month_start
   and f.valid_from <= last_day(b.month_start) and (f.valid_to is null or f.valid_to > last_day(b.month_start))
  where b.aged_out
  group by b.viewer_email, b.role_code, b.month_start
), ev as (
  select b.viewer_email, b.role_code, make_date(year(v.event_date), month(v.event_date), 1) as month_start,
         sum(case when v.event_type = 'hire' then 1 else 0 end) as hires,
         sum(case when v.event_type = 'leave' then 1 else 0 end) as leavers
  from scope_month_base b
  join fact_worker_event v on v.employment_id = b.employment_id and v.month_start = b.month_start
  where b.aged_out
  group by b.viewer_email, b.role_code, make_date(year(v.event_date), month(v.event_date), 1)
), k as (
  select viewer_email, role_code, month_start from hc union select viewer_email, role_code, month_start from ev
), n as (
  select k.viewer_email, k.role_code, k.month_start, coalesce(hc.n, 0) as people, coalesce(hc.fte, 0) as fte,
         coalesce(ev.hires, 0) as hires, coalesce(ev.leavers, 0) as leavers
  from k
  left join hc on hc.viewer_email = k.viewer_email and hc.role_code = k.role_code and hc.month_start = k.month_start
  left join ev on ev.viewer_email = k.viewer_email and ev.role_code = k.role_code and ev.month_start = k.month_start
)
select viewer_email, role_code, month_start,
       people - people % 5 as hidden_headcount,
       case when people < 5 then 0 else round(fte * (people - people % 5) / people, 2) end as hidden_fte,
       people % 5 <> 0 as headcount_rounded,
       case when hires < 5 then 0 else hires end as hidden_hires,
       hires between 1 and 4 as hires_rounded,
       case when leavers < 5 then 0 else leavers end as hidden_leavers,
       leavers between 1 and 4 as leavers_rounded
from n
