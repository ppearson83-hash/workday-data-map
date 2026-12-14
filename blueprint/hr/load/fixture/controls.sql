-- HR-008 synthetic fixture: the "Workday totals" the reconciliation compares against, as a Workday report would
-- give them (headcount and FTE by supervisory organization, annual base pay by grade), keyed by Workday id. Worked
-- out on the synthetic source database, which stands in for the tenant, straight from the base tables and NOT
-- through the rpt views the reconciliation reads on the target, so the two sides are counted independently.
-- Counted: an employment hired on or before the date and not past its termination date. Output: metric,key,value.
\pset format csv
\pset tuples_only on
\pset footer off
with e as (
  select e.id, coalesce(a.fte, 1) as fte, a.supervisory_org_id,
         c.pay_grade, c.currency,
         round(c.amount * case c.frequency when 'annual' then 1 when 'semiannual' then 2 when 'quarterly' then 4
               when 'monthly' then 12 when 'semimonthly' then 24 when 'biweekly' then 26 when 'weekly' then 52
               when 'daily' then 260 when 'hourly' then 2080 * coalesce(a.fte, 1) end, 2) as annual
  from employment e
  left join assignment a on a.employment_id = e.id and a.valid_during @> :'as_of'::date and upper_inf(a.recorded_during)
  left join compensation c on c.employment_id = e.id and c.component = 'base' and c.valid_during @> :'as_of'::date
                          and upper_inf(c.recorded_during)
  where e.hire_date <= :'as_of'::date and (e.termination_date is null or :'as_of'::date <= e.termination_date))
select 'headcount_by_supervisory_org', coalesce(r.external_id, '(none)'), count(*)::text
from e left join external_ref r on r.system = 'workday' and r.object = 'organization' and r.internal_id = e.supervisory_org_id
group by 2
union all
select 'fte_by_supervisory_org', coalesce(r.external_id, '(none)'), round(sum(e.fte), 2)::text
from e left join external_ref r on r.system = 'workday' and r.object = 'organization' and r.internal_id = e.supervisory_org_id
group by 2
union all
select 'base_pay_by_grade', coalesce(e.pay_grade, '(none)') || ' ' || coalesce(e.currency, '---'), round(sum(e.annual), 2)::text
from e where e.annual is not null group by 2
union all
-- HR-015 (build.sh --history): each employment's time-off balance per plan on the date, keyed by the employment's
-- Workday id and the plan, summed from the ledger lines dated up to then.
select 'time_off_balance', r.external_id || ' ' || l.plan_code, sum(l.days)::text
from leave_ledger l join external_ref r on r.system = 'workday' and r.object = 'employment' and r.internal_id = l.employment_id
where :'time_off' = '1' and l.effective_date <= :'as_of'::date group by 2
order by 1, 2;
