-- Counts of the people a viewer's org grant covered but may no longer see person by person: leavers whose end date
-- is 24 months or more before as_of (FAB-012). Headcount adds these to a month's total so history does not fall away
-- as leavers age out. The viewer can already count the people they do see, so a total gives this hidden part away;
-- it is therefore coarsened so that it cannot point at a person or a month:
--   - one number per calendar year: the smallest month-end count of hidden people in any month of the year (so it
--     never counts someone who was not there), rounded down to a whole multiple of five. Every month of the year
--     carries that number. A step can therefore fall only between two years, and is always a multiple of five.
--   - a year has rows only where its number is five or more: fewer than five hidden people leave no row or trace.
--   - no hires, leavers or FTE of hidden people: an event count dates a person, and a sum of FTE over a rounded
--     headcount gives the true headcount away through its average.
-- A viewer who also holds a grant over everyone under the same role sees those people anyway: no rows for them.
-- Only the rounded numbers are stored: a viewer can read their own rows here.
with b as (
  select distinct s.viewer_email, s.role_code, s.employment_id, s.slice_month_key, s.month_start
  from scope_month_base s
  where s.aged_out and not exists (select 1 from sec_scope f where f.viewer_email = s.viewer_email
                                   and f.role_code = s.role_code and f.employment_id = s.employment_id and f.full_history)
), hc as (
  select b.viewer_email, b.role_code, b.month_start, count(distinct b.employment_id) as people
  from b
  join fact_assignment f on f.slice_month_key = b.slice_month_key
   and f.valid_from <= last_day(b.month_start) and (f.valid_to is null or f.valid_to > last_day(b.month_start))
  group by b.viewer_email, b.role_code, b.month_start
), yr as (
  select viewer_email, role_code, year(month_start) as year_number, count(*) as months_with_people, min(people) as fewest
  from hc group by viewer_email, role_code, year(month_start)
), m as (
  select distinct month_start, year_number from dim_date where month_start <= {{as_of}}
), span as (
  select year_number, count(*) as months_in_year from m group by year_number
)
select yr.viewer_email, yr.role_code, m.month_start, yr.fewest - yr.fewest % 5 as hidden_headcount
from yr
join span on span.year_number = yr.year_number and span.months_in_year = yr.months_with_people
join m on m.year_number = yr.year_number
where yr.fewest >= 5
