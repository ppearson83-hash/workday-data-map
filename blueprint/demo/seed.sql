-- The 500-person demo company (AI-014), on top of the core demo organisation (blueprint/core/seed.sh, people 1..234)
-- and the PSA consulting practice (blueprint/psa/seed.sh, 60 consultants with 20 live projects, contracts and time).
-- Fictional: no tenant data. Names come from the same generator as the core seed ('Demo Person <n>',
-- person<n>@demo.invalid); ids are md5(label:number) with the core seed's labels, so the people, projects and ids
-- of both seeds are unchanged and this file only adds to them.
--   Client Services division: sup 50 (director, person 235) > departments sup 51..53 (heads 236..238)
--   > teams sup 54..65 (leads 239..250) > 190 people 251..440, about 16 per team.
--   Six open positions (POS-001441..POS-001446) are open requisitions: approved headcount nobody fills yet.
-- Numbers: person n; its employment and position are n + 1000 (the core seed uses 1..305 for those).
-- Dates are fixed, so every run gives the same rows. Run through blueprint/demo/build.sh.

begin;

create or replace function pg_temp.uid(label text, n int) returns uuid language sql immutable
  as $$ select md5(label || ':' || n)::uuid $$;

-- sup 50 division under the executive office (sup 1), 51..53 departments, 54..65 teams (4 per department).
insert into org_unit (id, org_type, code, name, company_id, parent_id, valid_during)
select pg_temp.uid('sup', k), 'supervisory', 'SUP-' || lpad(k::text, 3, '0'),
       case when k = 50 then 'Client Services division'
            when k <= 53 then 'Client Services department ' || (k - 50)
            else 'Client Services team ' || (k - 53) end,
       pg_temp.uid('company', 2),
       pg_temp.uid('sup', case when k = 50 then 1 when k <= 53 then 50 else 51 + (k - 54) / 4 end),
       daterange('2020-01-06', null)
from generate_series(50, 65) k
order by k;

create temp table demo_staff on commit drop as
select n,
  case when n = 235 then 50 when n <= 238 then n - 185 when n <= 250 then n - 185 else 54 + (n - 251) % 12 end as org_k,
  case when n = 235 then 2 when n <= 238 then 3 when n <= 250 then 4 else 5 + n % 4 end as job_n,
  n % 3 + 1 as loc_n,
  1 + n % 5 as cc_n,
  date '2020-06-01' + (n * 53) % 2000 as hire_date
from generate_series(235, 440) n;
-- each manager's employment: the director reports to the CEO (person 1), heads to the director, leads to their head
alter table demo_staff add column manager_n int;
update demo_staff set manager_n = case
  when n = 235 then 1
  when n <= 238 then 235
  when n <= 250 then 236 + (org_k - 54) / 4
  else 239 + (org_k - 54) end;
-- leaders join first, so nobody is hired before their manager
update demo_staff set hire_date = date '2020-01-06' + (n - 235) * 7 where n <= 250;

insert into person (id, public_id, preferred_name, legal_name, work_email)
select pg_temp.uid('person', n), 'P-' || lpad(n::text, 6, '0'), 'Demo Person ' || n,
       jsonb_build_object('given', 'Demo', 'family', 'Person ' || n), 'person' || n || '@demo.invalid'
from demo_staff order by n;

insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
select pg_temp.uid('position', n + 1000), 'POS-' || lpad((n + 1000)::text, 6, '0'), pg_temp.uid('job', job_n),
       pg_temp.uid('sup', org_k), pg_temp.uid('location', loc_n), 'filled', daterange(hire_date, null)
from demo_staff order by n;

-- open requisitions: one engineer and one consultant seat in each of the first three teams
insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
select pg_temp.uid('position', 1440 + r), 'POS-' || lpad((1440 + r)::text, 6, '0'),
       pg_temp.uid('job', case when r % 2 = 1 then 5 else 7 end), pg_temp.uid('sup', 54 + (r - 1) / 2),
       pg_temp.uid('location', 1 + r % 3), 'open', daterange('2026-11-02', null)
from generate_series(1, 6) r order by r;

update org_unit o set manager_position_id = pg_temp.uid('position', s.n + 1000)
from demo_staff s where s.n <= 250 and o.id = pg_temp.uid('sup', s.org_k);

insert into employment (id, person_id, worker_number, worker_type, status, hire_date, original_hire_date)
select pg_temp.uid('employment', n + 1000), pg_temp.uid('person', n), 'W' || lpad((n + 1000)::text, 5, '0'),
       case when n % 10 = 0 then 'contingent' else 'employee' end, 'active', hire_date, hire_date
from demo_staff order by n;

insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code)
select 'worker.hired', 'employment', pg_temp.uid('employment', n + 1000), hire_date, hire_date::timestamptz,
       jsonb_build_object('worker_number', 'W' || lpad((n + 1000)::text, 5, '0'), 'position', 'POS-' || lpad((n + 1000)::text, 6, '0')),
       'seed', 'demo_load'
from demo_staff order by n;

insert into assignment (employment_id, position_id, job_profile_id, supervisory_org_id, manager_employment_id,
                        time_type, fte, location_id, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', s.n + 1000), pg_temp.uid('position', s.n + 1000), pg_temp.uid('job', s.job_n),
       pg_temp.uid('sup', s.org_k),
       pg_temp.uid('employment', case when s.manager_n = 1 then 1 else s.manager_n + 1000 end),
       'full_time', 1.0, pg_temp.uid('location', s.loc_n), daterange(s.hire_date, null),
       tstzrange(s.hire_date::timestamptz, null), e.id
from demo_staff s join event_log e on e.subject_id = pg_temp.uid('employment', s.n + 1000) and e.event_type = 'worker.hired'
order by s.n;

insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', s.n + 1000), x.org_unit_id, x.org_type, daterange(s.hire_date, null),
       tstzrange(s.hire_date::timestamptz, null), e.id
from demo_staff s
join event_log e on e.subject_id = pg_temp.uid('employment', s.n + 1000) and e.event_type = 'worker.hired'
cross join lateral (values
  ('company', pg_temp.uid('org_company', 2)),
  ('cost_center', pg_temp.uid('cost_center', s.cc_n))) x(org_type, org_unit_id)
order by s.n, x.org_type;

-- base pay from the core seed's grades (HR-002), GBP annual
insert into compensation (employment_id, component, amount, currency, frequency, pay_grade, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', s.n + 1000), 'base', round(g.mid_amount * (0.90 + (s.n % 5) * 0.05), -2), 'GBP', 'annual', g.code,
       daterange(s.hire_date, null), tstzrange(s.hire_date::timestamptz, null), e.id
from demo_staff s
join job_profile j on j.id = pg_temp.uid('job', s.job_n)
join pay_grade g on g.code = j.pay_grade
join event_log e on e.subject_id = pg_temp.uid('employment', s.n + 1000) and e.event_type = 'worker.hired'
order by s.n;

-- Who may act (the walk-through, walk.py): every supervisory org's manager holds the manager role over their org and
-- below; person 3 (the director of SUP-003) may also have company-wide people totals, never rows (workforce_analyst,
-- SEC-050); persons 7 and 8 are HR partners for everyone; person 9 approves customer invoices and person 10 sets up
-- contracts and rate cards (SEC-009 keeps those two apart). Fixed dates keep the checksum stable. Project managers need no role: psa.project names them.
insert into role_assignment (position_id, role_code, scope, valid_during)
select manager_position_id, 'manager', 'org_subtree', daterange('2020-01-06', null) from org_unit
where org_type = 'supervisory' and manager_position_id is not null order by code;
insert into role_assignment (position_id, role_code, scope, valid_during)
select a.position_id, x.role_code, 'all', daterange('2020-01-06', null)
from (values (3, 'workforce_analyst'), (7, 'hr_partner'), (8, 'hr_partner'), (9, 'invoice_approver'), (10, 'billing_admin')) x(n, role_code)
join assignment a on a.employment_id = pg_temp.uid('employment', x.n) and upper_inf(a.recorded_during)
order by x.n;

commit;
