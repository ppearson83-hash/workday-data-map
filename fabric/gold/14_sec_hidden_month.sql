-- Counts of the people a viewer's org grant covered in a month but may no longer see person by person: leavers
-- whose end date is 24 months or more before as_of (FAB-012). The measures add these to the monthly totals so
-- history does not fall away as leavers age out. The viewer can already count the people they do see, so a total
-- gives this hidden part away; it is therefore coarsened so that it cannot point at a person:
--   - every count (headcount at month end, hires, leavers) is rounded down to a whole multiple of five. Fewer than
--     five are never counted, and any two numbers here differ by 0 or a multiple of five, so no sum or difference of
--     them gives a change of 1 to 4.
--   - a month has a row only where some rounded count is five or more. There is no row, flag or other trace of a
--     month with one to four hidden people, so a single leaver's time in the org cannot be read from this table.
--   - no FTE: a sum of FTE over a rounded headcount gives the true headcount away through its average.
-- A viewer who also holds a grant over everyone under the same role sees those people anyway: no rows for them.
-- Only the rounded numbers are stored: a viewer can read their own rows here.
with b as (
  select distinct s.viewer_email, s.role_code, s.employment_id, s.assignment_id, s.month_start
  from scope_month_base s
  where s.aged_out and not exists (select 1 from sec_scope f where f.viewer_email = s.viewer_email
                                   and f.role_code = s.role_code and f.employment_id = s.employment_id and f.full_history)
), hc as (
  select b.viewer_email, b.role_code, b.month_start, count(distinct b.employment_id) as people
  from b
  join fact_assignment f on f.assignment_id = b.assignment_id and f.month_start = b.month_start
   and f.valid_from <= last_day(b.month_start) and (f.valid_to is null or f.valid_to > last_day(b.month_start))
  group by b.viewer_email, b.role_code, b.month_start
), ev as (
  select b.viewer_email, b.role_code, make_date(year(v.event_date), month(v.event_date), 1) as month_start,
         sum(case when v.event_type = 'hire' then 1 else 0 end) as hires,
         sum(case when v.event_type = 'leave' then 1 else 0 end) as leavers
  from b
  join fact_worker_event v on v.assignment_id = b.assignment_id and v.month_start = b.month_start
  group by b.viewer_email, b.role_code, make_date(year(v.event_date), month(v.event_date), 1)
), k as (
  select viewer_email, role_code, month_start from hc union select viewer_email, role_code, month_start from ev
), n as (
  select k.viewer_email, k.role_code, k.month_start, coalesce(hc.people, 0) as people,
         coalesce(ev.hires, 0) as hires, coalesce(ev.leavers, 0) as leavers
  from k
  left join hc on hc.viewer_email = k.viewer_email and hc.role_code = k.role_code and hc.month_start = k.month_start
  left join ev on ev.viewer_email = k.viewer_email and ev.role_code = k.role_code and ev.month_start = k.month_start
)
select viewer_email, role_code, month_start,
       people - people % 5 as hidden_headcount, hires - hires % 5 as hidden_hires, leavers - leavers % 5 as hidden_leavers
from n
where people >= 5 or hires >= 5 or leavers >= 5
