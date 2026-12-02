-- Demo organisation for the shared core (HR-001). Fictional: no tenant data.
-- Deterministic: ids are md5 hashes of a label and a number, dates are arithmetic, so every run gives the same rows.
-- 3 companies, 3 locations, 8 cost centers, a supervisory tree 4 levels deep (1 + 4 + 12 + 24 orgs),
-- 209 people each with one position, employment, assignment, company and cost center membership and a hire event.
-- Run through blueprint/core/seed.sh, which also checks the row counts against expected_counts.csv.

begin;

create or replace function pg_temp.uid(label text, n int) returns uuid language sql immutable
  as $$ select md5(label || ':' || n)::uuid $$;

insert into currency (code, name, minor_units) values
  ('GBP', 'Pound sterling', 2), ('USD', 'US dollar', 2), ('EUR', 'Euro', 2);

insert into ref_code (domain, code, label) values
  ('worker_type', 'employee', 'Employee'), ('worker_type', 'contingent', 'Contingent worker'),
  ('time_type', 'full_time', 'Full time'), ('time_type', 'part_time', 'Part time'),
  ('management_level', 'executive', 'Executive'), ('management_level', 'director', 'Director'),
  ('management_level', 'manager', 'Manager'), ('management_level', 'individual_contributor', 'Individual contributor'),
  ('term_reason', 'resignation', 'Resignation'), ('term_reason', 'redundancy', 'Redundancy');

insert into company (id, code, name, base_currency, country, parent_id, valid_during) values
  (pg_temp.uid('company', 1), 'DEMO-GROUP', 'Demo Group', 'GBP', 'GB', null, daterange('2015-01-01', null)),
  (pg_temp.uid('company', 2), 'DEMO-UK', 'Demo Group UK', 'GBP', 'GB', pg_temp.uid('company', 1), daterange('2015-01-01', null)),
  (pg_temp.uid('company', 3), 'DEMO-US', 'Demo Group US', 'USD', 'US', pg_temp.uid('company', 1), daterange('2017-01-01', null));

-- Company org units mirror the company tree.
insert into org_unit (id, org_type, code, name, company_id, parent_id, valid_during)
select pg_temp.uid('org_company', c.n), 'company', c.code, c.name, pg_temp.uid('company', c.n),
       case when c.n > 1 then pg_temp.uid('org_company', 1) end, daterange('2015-01-01', null)
from (values (1, 'DEMO-GROUP', 'Demo Group'), (2, 'DEMO-UK', 'Demo Group UK'), (3, 'DEMO-US', 'Demo Group US')) c(n, code, name);

insert into org_unit (id, org_type, code, name, valid_during)
select pg_temp.uid('location', l.n), 'location', l.code, l.name, daterange('2015-01-01', null)
from (values (1, 'LOC-LON', 'London'), (2, 'LOC-MAN', 'Manchester'), (3, 'LOC-NYC', 'New York')) l(n, code, name);

-- Cost centers 1-5 belong to the UK company, 6-8 to the US company.
insert into org_unit (id, org_type, code, name, company_id, valid_during)
select pg_temp.uid('cost_center', n), 'cost_center', 'CC' || (n * 100), 'Cost center ' || (n * 100),
       pg_temp.uid('company', case when n <= 5 then 2 else 3 end), daterange('2015-01-01', null)
from generate_series(1, 8) n;

-- Supervisory tree. k = 1 root; 2..5 divisions; 6..17 departments (3 per division); 18..41 teams (2 per department).
create temp table sup as
select k,
  case when k = 1 then 0 when k <= 5 then 1 when k <= 17 then 2 else 3 end as level,
  case when k = 1 then null when k <= 5 then 1 when k <= 17 then 2 + (k - 6) / 3 else 6 + (k - 18) / 2 end as parent_k
from generate_series(1, 41) k;

insert into org_unit (id, org_type, code, name, company_id, parent_id, valid_during)
select pg_temp.uid('sup', k), 'supervisory', 'SUP-' || lpad(k::text, 3, '0'),
       (array['Executive office', 'Division', 'Department', 'Team'])[level + 1] || ' ' || k,
       pg_temp.uid('company', 1), case when parent_k is not null then pg_temp.uid('sup', parent_k) end,
       daterange('2015-01-01', null)
from sup;

insert into job_profile (id, code, title, job_family, management_level) values
  (pg_temp.uid('job', 1), 'CEO', 'Chief executive', 'Leadership', 'executive'),
  (pg_temp.uid('job', 2), 'DIR', 'Division director', 'Leadership', 'director'),
  (pg_temp.uid('job', 3), 'HEAD', 'Department head', 'Management', 'manager'),
  (pg_temp.uid('job', 4), 'LEAD', 'Team lead', 'Management', 'manager'),
  (pg_temp.uid('job', 5), 'ENG', 'Engineer', 'Engineering', 'individual_contributor'),
  (pg_temp.uid('job', 6), 'ANL', 'Analyst', 'Finance', 'individual_contributor'),
  (pg_temp.uid('job', 7), 'CON', 'Consultant', 'Services', 'individual_contributor'),
  (pg_temp.uid('job', 8), 'SPC', 'Specialist', 'Operations', 'individual_contributor');

-- People 1..41 manage supervisory org n; people 42..209 sit in team 18 + (n - 42) / 7, seven to a team.
create temp table staff as
select n,
  case when n <= 41 then n else 18 + (n - 42) / 7 end as org_k,
  case when n <= 41 then (select parent_k from sup where k = n) else 18 + (n - 42) / 7 end as manager_k,
  case when n = 1 then 1 when n <= 5 then 2 when n <= 17 then 3 when n <= 41 then 4 else 5 + n % 4 end as job_n,
  ((case when n <= 41 then n else 18 + (n - 42) / 7 end) % 8) + 1 as cc_n,
  n % 3 + 1 as loc_n,
  date '2018-01-01' + (n * 37) % 2500 as hire_date
from generate_series(1, 209) n;
update staff set manager_k = null where n = 1;

insert into person (id, public_id, preferred_name, legal_name, work_email)
select pg_temp.uid('person', n), 'P-' || lpad(n::text, 6, '0'), 'Demo Person ' || n,
       jsonb_build_object('given', 'Demo', 'family', 'Person ' || n), 'person' || n || '@demo.invalid'
from staff;

insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
select pg_temp.uid('position', n), 'POS-' || lpad(n::text, 6, '0'), pg_temp.uid('job', job_n),
       pg_temp.uid('sup', org_k), pg_temp.uid('location', loc_n), 'filled', daterange(hire_date, null)
from staff;

update org_unit o set manager_position_id = pg_temp.uid('position', s.n)
from staff s where s.n <= 41 and o.id = pg_temp.uid('sup', s.org_k);

insert into employment (id, person_id, worker_number, worker_type, status, hire_date, original_hire_date)
select pg_temp.uid('employment', n), pg_temp.uid('person', n), 'W' || lpad(n::text, 5, '0'),
       case when n % 10 = 0 then 'contingent' else 'employee' end, 'active', hire_date, hire_date
from staff;

insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('hire', 1, true,
   '{"type":"object","required":["person","position_id","hire_date","worker_type"]}',
   '[{"key":"approve","type":"approval","role":"manager"},{"key":"commit","type":"system","handler":"hire.commit"}]');

insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code)
select 'worker.hired', 'employment', pg_temp.uid('employment', n), hire_date, hire_date::timestamptz,
       jsonb_build_object('worker_number', 'W' || lpad(n::text, 5, '0'), 'position', 'POS-' || lpad(n::text, 6, '0')),
       'seed', 'demo_load'
from staff order by n;

insert into assignment (employment_id, position_id, job_profile_id, supervisory_org_id, manager_employment_id,
                        time_type, fte, location_id, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', s.n), pg_temp.uid('position', s.n), pg_temp.uid('job', s.job_n), pg_temp.uid('sup', s.org_k),
       case when s.manager_k is not null then pg_temp.uid('employment', s.manager_k) end,
       'full_time', 1.0, pg_temp.uid('location', s.loc_n), daterange(s.hire_date, null),
       tstzrange(s.hire_date::timestamptz, null), e.id
from staff s join event_log e on e.subject_id = pg_temp.uid('employment', s.n) and e.event_type = 'worker.hired'
order by s.n;

insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', s.n), x.org_unit_id, x.org_type, daterange(s.hire_date, null),
       tstzrange(s.hire_date::timestamptz, null), e.id
from staff s
join event_log e on e.subject_id = pg_temp.uid('employment', s.n) and e.event_type = 'worker.hired'
cross join lateral (values
  ('company', pg_temp.uid('org_company', case when s.cc_n <= 5 then 2 else 3 end)),
  ('cost_center', pg_temp.uid('cost_center', s.cc_n))) x(org_type, org_unit_id)
order by s.n, x.org_type;


-- HR-002: pay grades on the job profiles and a base salary for everyone, from the hire date (GBP, annual).
-- Not counted in expected_counts.csv: an upgraded database keeps its own pay data.
-- Skipped when the core is older than migration 0026 (tests that seed part-way through the migrations).
do $hr002$ begin
if to_regclass('pay_grade') is null then
  return;
end if;
  insert into pay_grade (code, currency, frequency, min_amount, mid_amount, max_amount) values
    ('G1', 'GBP', 'annual', 28000, 34000, 40000), ('G2', 'GBP', 'annual', 36000, 45000, 54000),
    ('G3', 'GBP', 'annual', 50000, 62000, 74000), ('G4', 'GBP', 'annual', 70000, 87000, 104000),
    ('G5', 'GBP', 'annual', 100000, 125000, 150000), ('G6', 'GBP', 'annual', 150000, 200000, 250000);
  update job_profile set pay_grade = case code when 'CEO' then 'G6' when 'DIR' then 'G5' when 'HEAD' then 'G4'
    when 'LEAD' then 'G3' when 'ENG' then 'G2' when 'ANL' then 'G2' when 'CON' then 'G2' else 'G1' end;

  insert into compensation (employment_id, component, amount, currency, frequency, pay_grade, valid_during, recorded_during, event_id)
  select pg_temp.uid('employment', s.n), 'base', round(g.mid_amount * (0.90 + (s.n % 5) * 0.05), -2), 'GBP', 'annual', g.code,
         daterange(s.hire_date, null), tstzrange(s.hire_date::timestamptz, null), e.id
  from staff s
  join job_profile j on j.id = pg_temp.uid('job', s.job_n)
  join pay_grade g on g.code = j.pay_grade
  join event_log e on e.subject_id = pg_temp.uid('employment', s.n) and e.event_type = 'worker.hired'
  order by s.n;
end $hr002$;

commit;
