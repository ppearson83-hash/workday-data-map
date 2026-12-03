-- HR-008 synthetic fixture: the "Workday totals" the reconciliation compares against, as a Workday report would
-- give them (headcount and FTE by supervisory organization, base pay by grade), keyed by Workday id. Worked out on
-- the synthetic source database, which stands in for the tenant. Output: metric,key,value (CSV, no header).
\pset format csv
\pset tuples_only on
\pset footer off
with h as (select * from rpt_headcount_on(:'as_of'::date, now()))
select 'headcount_by_supervisory_org', coalesce(r.external_id, '(none)'), count(*)::text
from h left join external_ref r on r.system = 'workday' and r.object = 'organization' and r.internal_id = h.supervisory_org_id
group by 2
union all
select 'fte_by_supervisory_org', coalesce(r.external_id, '(none)'), round(sum(h.fte), 2)::text
from h left join external_ref r on r.system = 'workday' and r.object = 'organization' and r.internal_id = h.supervisory_org_id
group by 2
union all
select 'base_pay_by_grade', coalesce(h.pay_grade, '(none)') || ' ' || coalesce(h.pay_currency, '---'), round(sum(h.annual_base_pay), 2)::text
from h where h.annual_base_pay is not null group by 2
order by 1, 2;
