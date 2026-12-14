-- HR-015 synthetic fixture: give 30 seeded workers a past, as a Workday history extract would carry it. Run on the
-- scratch source database (the core seed, fictional people) before the staging run is written. Nothing is tenant data.
-- For each of the 30 longest-serving active workers with one open job and base pay version:
--   job (assignment):  hire .. 2025-03-03 at 0.8 FTE in a neighbour's team; then to 2026-02-02 in a neighbour's job
--                      profile; then today's job
--   cost centre:       a neighbour's cost centre until 2025-09-01, then today's
--   base pay:          90% of today's until 2025-04-01, 95% until 2026-04-01, then today's
--   time off:          a 2025 grant of 25 days, 21 taken in August 2025, and 2 and 1.5 days taken in 2026
-- The new versions reuse the event of the version they split: the loader never reads the source's events.
create temp table hist as
select e.id as employment_id, row_number() over (order by e.hire_date, e.worker_number) as n
from employment e
where e.status = 'active' and e.hire_date < date '2024-06-01'
  and (select count(*) from assignment a where a.employment_id = e.id and upper_inf(a.recorded_during)) = 1
  and (select count(*) from compensation c where c.employment_id = e.id and c.component = 'base' and upper_inf(c.recorded_during)) = 1
  and (select count(*) from org_assignment o where o.employment_id = e.id and o.org_type = 'cost_center' and upper_inf(o.recorded_during)) = 1
  and exists (select 1 from leave_ledger l where l.employment_id = e.id and l.plan_code = 'ANNUAL')
order by e.hire_date, e.worker_number limit 30;

-- Job: three versions.
create temp table asg as
select a.*, h.n from assignment a join hist h using (employment_id) where upper_inf(a.recorded_during);
update assignment a set valid_during = daterange(date '2026-02-02', upper(a.valid_during))
from asg where a.id = asg.id;
insert into assignment (employment_id, position_id, job_profile_id, supervisory_org_id, manager_employment_id, time_type, fte,
                        location_id, valid_during, event_id)
select a.employment_id, a.position_id, a.job_profile_id, nb.supervisory_org_id, a.manager_employment_id, a.time_type, 0.8,
       a.location_id, daterange(lower(a.valid_during), date '2025-03-03'), a.event_id
from asg a join asg nb on nb.n = a.n % 30 + 1
union all
select a.employment_id, a.position_id, nb.job_profile_id, a.supervisory_org_id, a.manager_employment_id, a.time_type, a.fte,
       a.location_id, daterange(date '2025-03-03', date '2026-02-02'), a.event_id
from asg a join asg nb on nb.n = a.n % 30 + 1;

-- Cost centre: two versions.
create temp table oa as
select o.*, h.n from org_assignment o join hist h using (employment_id)
where upper_inf(o.recorded_during) and o.org_type = 'cost_center';
update org_assignment o set valid_during = daterange(date '2025-09-01', upper(o.valid_during)) from oa where o.id = oa.id;
insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id)
select o.employment_id, nb.org_unit_id, o.org_type, daterange(lower(o.valid_during), date '2025-09-01'), o.event_id
from oa o join oa nb on nb.n = o.n % 30 + 1;

-- Base pay: three versions.
create temp table pay as
select c.*, h.n from compensation c join hist h using (employment_id)
where upper_inf(c.recorded_during) and c.component = 'base';
update compensation c set valid_during = daterange(date '2026-04-01', upper(c.valid_during)) from pay where c.id = pay.id;
insert into compensation (employment_id, component, amount, currency, frequency, pay_grade, valid_during, event_id)
select employment_id, component, round(amount * 0.90, 2), currency, frequency, pay_grade, daterange(lower(valid_during), date '2025-04-01'), event_id from pay
union all
select employment_id, component, round(amount * 0.95, 2), currency, frequency, pay_grade, daterange(date '2025-04-01', date '2026-04-01'), event_id from pay;

-- Time off: last year's grant and holiday, and two absences this year.
insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note, event_id)
select h.employment_id, 'ANNUAL', 'grant', 25, date '2025-01-01', 'Annual leave entitlement for 2025',
       (select l.event_id from leave_ledger l where l.employment_id = h.employment_id and l.entry_type = 'grant' limit 1)
from hist h;
-- The source is a stand-in for Workday, which dates a past absence on its own day: the core's rule that dates a late
-- line today (0030) is off for this insert only.
alter table leave_ledger disable trigger leave_ledger_late_lines;
insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note)
select h.employment_id, 'ANNUAL', 'adjustment', x.days, x.d, 'Time off taken (source system)'
from hist h, (values (-21, date '2025-08-11'), (-2, date '2026-04-07'), (-1.5, date '2026-06-16')) x(days, d);
alter table leave_ledger enable trigger leave_ledger_late_lines;
