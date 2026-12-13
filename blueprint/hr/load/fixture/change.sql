-- HR-015 synthetic fixture: one change in the source during a parallel run, for the next sync to carry over. On the
-- scratch source database, to the longest-serving worker history.sql gave a past, from 2026-11-02: a 4% base pay
-- rise and a move to another team; and a day off on 2026-11-10. Prints that employment's Workday id.
create temp table who as
select c.employment_id from compensation c
where c.component = 'base' and upper_inf(c.recorded_during) and lower(c.valid_during) = date '2026-04-01'
order by (select e.hire_date from employment e where e.id = c.employment_id),
         (select e.worker_number from employment e where e.id = c.employment_id) limit 1;
create temp table old_pay as
select c.* from compensation c join who using (employment_id)
where c.component = 'base' and upper_inf(c.recorded_during) and upper_inf(c.valid_during);
update compensation c set valid_during = daterange(lower(c.valid_during), date '2026-11-02') from old_pay o where c.id = o.id;
insert into compensation (employment_id, component, amount, currency, frequency, pay_grade, valid_during, event_id)
select employment_id, component, round(amount * 1.04, 2), currency, frequency, pay_grade, daterange(date '2026-11-02', null), event_id from old_pay;
create temp table old_job as
select a.* from assignment a join who using (employment_id) where upper_inf(a.recorded_during) and upper_inf(a.valid_during);
update assignment a set valid_during = daterange(lower(a.valid_during), date '2026-11-02') from old_job o where a.id = o.id;
insert into assignment (employment_id, position_id, job_profile_id, supervisory_org_id, manager_employment_id, time_type, fte,
                        location_id, valid_during, event_id)
select o.employment_id, o.position_id, o.job_profile_id,
       (select x.supervisory_org_id from assignment x where upper_inf(x.recorded_during) and upper_inf(x.valid_during)
          and x.supervisory_org_id <> o.supervisory_org_id order by x.supervisory_org_id limit 1),
       o.manager_employment_id, o.time_type, o.fte, o.location_id, daterange(date '2026-11-02', null), o.event_id
from old_job o;
insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note)
select employment_id, 'ANNUAL', 'adjustment', -1, date '2026-11-10', 'Time off taken (source system)' from who;
\pset tuples_only on
\pset format unaligned
select r.external_id from who w join external_ref r on r.system = 'workday' and r.object = 'employment' and r.internal_id = w.employment_id;
