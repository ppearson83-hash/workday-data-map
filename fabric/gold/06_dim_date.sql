-- Calendar from 2015-01-01 for 5,000 days (to 2028-09-08). Built from digits so it runs in Spark SQL and DuckDB.
with d as (select 0 as n union all select 1 union all select 2 union all select 3 union all select 4
           union all select 5 union all select 6 union all select 7 union all select 8 union all select 9),
     k as (select a.n + 10 * b.n + 100 * c.n + 1000 * e.n as n from d a cross join d b cross join d c cross join d e
           where a.n + 10 * b.n + 100 * c.n + 1000 * e.n < 5000),
     x as (select {{date_add(date '2015-01-01', k.n)}} as date_key from k)
select x.date_key, year(x.date_key) as year_number, month(x.date_key) as month_number,
       year(x.date_key) * 100 + month(x.date_key) as year_month,
       make_date(year(x.date_key), month(x.date_key), 1) as month_start
from x
