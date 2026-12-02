-- Demo organisation for the shared core (HR-001). Fictional: no tenant data.
-- Deterministic: ids are md5 hashes of a label and a number, dates are arithmetic, so every run gives the same rows.
-- 3 companies, 3 locations, 8 cost centers, a supervisory tree 4 levels deep (1 + 4 + 12 + 24 orgs),
-- 209 people each with one position, employment, assignment, company and cost center membership and a hire event.
-- Then the HR-023 awkward cases (people 210..234 in a division of their own): see the section near the end and
-- seed/cases.json, which holds the expected answer for each.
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

-- ====================================================================================================================
-- HR-023 AWKWARD CASES. Everything below this line is the named edge cases; people 1..209 above are not changed.
-- (tests/test_employment_status.py cuts the file at the line above to seed a pre-0014 schema with the base only.)
-- The expected answer for every case is in seed/cases.json and is checked by tests/test_seed_cases.py.
-- PSA-001 and AI-014: extend this section (next free numbers: person 235, sup 50, extra employment/position 306).
--
-- One new division under the executive office holds them all, so no existing team changes size:
--   sup 42 division (director 210) > sup 43 department (head 211) > teams
--   sup 44  vacant manager seat (POS-000303 is open); members 220..227, the people cases
--   sup 45  manager of one: lead 212, one report 213
--   sup 46  manager on leave: lead 214 (on leave from 2026-10-05, delegates to 212 until 2027-01-29); reports 215, 216
--   sup 47  lead 218 (also project manager of PRJ-AURORA); report 219; 217 until 2026-10-14; 231 from 2099-02-01
--   sup 48  lead 230; reports 231 (until 2099-01-31), 232 (works on PRJ-AURORA); 217 from 2026-10-15; 222's second job
--   sup 49  small team: lead 228 and reports 229, 233, 234 (4 people: below the small-cell threshold of 5)
-- Dates are fixed, never relative to today: past dates are before 2026-12-01, "future" dates are in 2099, so the
-- answers do not change with the day the seed is run. Ids use the same md5(label:number) scheme as above.
-- Statuses that are not 'active' are written with the HR-022 process functions (0014), each given its event.
-- The delegation row is inserted directly: inbox_delegate() (0020) needs a signed-in person (a token mapped to
-- person.auth_user_id), which a seed run by the owner does not have. The row and its event are what it would write.

insert into ref_code (domain, code, label) values ('time_type', 'term_time', 'Term time');

insert into org_unit (id, org_type, code, name, company_id, parent_id, valid_during)
select pg_temp.uid('sup', k), 'supervisory', 'SUP-' || lpad(k::text, 3, '0'), name, pg_temp.uid('company', 1),
       pg_temp.uid('sup', parent_k), daterange('2015-01-01', null)
from (values (42, 1, 'Division 42 (HR-023 cases)'), (43, 42, 'Department 43 (HR-023 cases)'),
             (44, 43, 'Team 44 (vacant manager seat)'), (45, 43, 'Team 45 (manager of one)'),
             (46, 43, 'Team 46 (manager on leave)'), (47, 43, 'Team 47'), (48, 43, 'Team 48'),
             (49, 43, 'Team 49 (small team)')) o(k, parent_k, name)
order by k;

-- A project as a matrix org: its manager is the project manager, who is nobody's line manager through it.
insert into org_unit (id, org_type, code, name, company_id, valid_during) values
  (pg_temp.uid('matrix', 1), 'matrix', 'PRJ-AURORA', 'Project Aurora', pg_temp.uid('company', 1), daterange('2026-01-05', null));

-- One row per new person: their primary employment (employment n, position n).
create temp table case_staff as
select n, org_k, job_n, (org_k % 8) + 1 as cc_n, n % 3 + 1 as loc_n, hire_date, original_hire_date, status, time_type, fte
from (values
  (210, 42, 2, date '2019-01-07', date '2019-01-07', 'active',   'full_time', 1.0),   -- division director
  (211, 43, 3, date '2019-06-03', date '2019-06-03', 'active',   'full_time', 1.0),   -- department head
  (212, 45, 4, date '2020-02-03', date '2020-02-03', 'active',   'full_time', 1.0),   -- manager of one; delegate of 214
  (213, 45, 5, date '2023-09-04', date '2023-09-04', 'active',   'full_time', 1.0),   -- the one report
  (214, 46, 4, date '2020-05-04', date '2020-05-04', 'active',   'full_time', 1.0),   -- manager on leave (set below)
  (215, 46, 6, date '2022-01-10', date '2022-01-10', 'active',   'full_time', 1.0),
  (216, 46, 7, date '2022-08-01', date '2022-08-01', 'active',   'full_time', 1.0),
  (217, 47, 8, date '2023-03-06', date '2023-03-06', 'active',   'full_time', 1.0),   -- changes manager mid-month
  (218, 47, 4, date '2020-09-07', date '2020-09-07', 'active',   'full_time', 1.0),   -- team lead and project manager
  (219, 47, 5, date '2024-01-08', date '2024-01-08', 'active',   'full_time', 1.0),
  (220, 44, 6, date '2021-03-01', date '2021-03-01', 'active',   'full_time', 1.0),   -- leaver (terminated below)
  (221, 44, 7, date '2025-02-03', date '2019-04-01', 'active',   'full_time', 1.0),   -- rehire (earlier employment 301)
  (222, 44, 8, date '2022-05-02', date '2022-05-02', 'active',   'part_time', 0.5),   -- two employments (second is 302)
  (223, 44, 5, date '2023-01-09', date '2023-01-09', 'active',   'part_time', 0.6),   -- part-time
  (224, 44, 6, date '2023-09-01', date '2023-09-01', 'active',   'term_time', 0.75),  -- term-time
  (225, 44, 7, date '2021-11-01', date '2021-11-01', 'active',   'full_time', 1.0),   -- long leave (set below)
  (226, 44, 8, date '2099-01-05', date '2099-01-05', 'pre_hire', 'full_time', 1.0),   -- pre-hire, not started
  (227, 44, 5, date '2026-03-02', date '2026-03-02', 'active',   'part_time', 0.8),   -- retro-dated correction (1.0 -> 0.8)
  (228, 49, 4, date '2021-06-07', date '2021-06-07', 'active',   'full_time', 1.0),   -- small team lead
  (229, 49, 6, date '2024-04-08', date '2024-04-08', 'active',   'full_time', 1.0),
  (230, 48, 4, date '2020-11-02', date '2020-11-02', 'active',   'full_time', 1.0),   -- team lead
  (231, 48, 7, date '2022-10-03', date '2022-10-03', 'active',   'full_time', 1.0),   -- future-dated transfer
  (232, 48, 8, date '2023-05-08', date '2023-05-08', 'active',   'full_time', 1.0),   -- on the project; line manager 230
  (233, 49, 5, date '2024-07-01', date '2024-07-01', 'active',   'full_time', 1.0),
  (234, 49, 6, date '2025-01-06', date '2025-01-06', 'active',   'full_time', 1.0)
) s(n, org_k, job_n, hire_date, original_hire_date, status, time_type, fte);

insert into person (id, public_id, preferred_name, legal_name, work_email)
select pg_temp.uid('person', n), 'P-' || lpad(n::text, 6, '0'), 'Demo Person ' || n,
       jsonb_build_object('given', 'Demo', 'family', 'Person ' || n), 'person' || n || '@demo.invalid'
from case_staff order by n;

-- Positions: one per person, then the five that no person number names.
insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, fte, status, valid_during)
select pg_temp.uid('position', n), 'POS-' || lpad(n::text, 6, '0'), pg_temp.uid('job', job_n),
       pg_temp.uid('sup', org_k), pg_temp.uid('location', loc_n), fte,
       case n when 220 then 'open' when 226 then 'open' when 217 then 'closed' else 'filled' end,
       case n when 217 then daterange(hire_date, '2026-10-15')            -- left when 217 moved team
              when 226 then daterange('2026-11-02', null)                 -- opened for the pre-hire
              else daterange(hire_date, null) end
from case_staff order by n;
insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, fte, status, valid_during)
select pg_temp.uid('position', n), 'POS-' || lpad(n::text, 6, '0'), pg_temp.uid('job', job_n),
       pg_temp.uid('sup', org_k), pg_temp.uid('location', n % 3 + 1), fte, status, valid_during
from (values
  (301, 44, 7, 1.0, 'closed', daterange('2019-04-01', '2022-10-01')),   -- the rehire's first job
  (302, 48, 8, 0.5, 'filled', daterange('2024-09-02', null)),           -- 222's second job
  (303, 44, 4, 1.0, 'open',   daterange('2019-06-03', null)),           -- team 44's manager seat: never filled
  (304, 48, 8, 1.0, 'filled', daterange('2026-10-15', null)),           -- 217 after the move
  (305, 47, 7, 1.0, 'open',   daterange('2099-02-01', null))            -- 231 after the future transfer
) p(n, org_k, job_n, fte, status, valid_during) order by n;

update org_unit o set manager_position_id = pg_temp.uid('position', m.pos_n)
from (values (42, 210), (43, 211), (44, 303), (45, 212), (46, 214), (47, 218), (48, 230), (49, 228)) m(k, pos_n)
where o.id = pg_temp.uid('sup', m.k);
update org_unit set manager_position_id = pg_temp.uid('position', 218) where id = pg_temp.uid('matrix', 1);

-- Employments: the primary one per person, then the rehire's first (301) and the second concurrent job (302).
-- All start as active (or pre_hire); terminations and leave follow once their events exist.
create temp table case_emp as
select n as emp_n, n as person_n, hire_date, original_hire_date, status, true as is_primary from case_staff
union all select 301, 221, date '2019-04-01', date '2019-04-01', 'active', true    -- primary in its own period
union all select 302, 222, date '2024-09-02', date '2022-05-02', 'active', false;

insert into employment (id, person_id, worker_number, worker_type, status, hire_date, original_hire_date, is_primary)
select pg_temp.uid('employment', emp_n), pg_temp.uid('person', person_n), 'W' || lpad(emp_n::text, 5, '0'),
       'employee', status, hire_date, original_hire_date, is_primary
from case_emp order by emp_n;

-- Events, in a fixed order so their ids are the same on every run. payload.seed_key names each one.
insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code)
select case when emp_n = 226 then 'worker.pre_hire_created' else 'worker.hired' end, 'employment',
       pg_temp.uid('employment', emp_n), hire_date,
       (case when emp_n = 226 then date '2026-11-02' else hire_date end)::timestamptz,
       jsonb_strip_nulls(jsonb_build_object('seed_key', 'hire:' || emp_n, 'worker_number', 'W' || lpad(emp_n::text, 5, '0'),
                                            'rehire', case when emp_n = 221 then true end)),
       'seed', 'demo_load'
from case_emp order by emp_n;

insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code)
select event_type, 'employment', pg_temp.uid('employment', emp_n), effective_date, recorded::timestamptz,
       jsonb_build_object('seed_key', seed_key) || payload, 'seed', 'demo_load'
from (values
  (1, 'term:301',     'worker.terminated',    301, date '2022-09-30', date '2022-09-01', '{"reason":"resignation"}'::jsonb),
  (2, 'leave:225',    'worker.leave_started', 225, date '2026-07-06', date '2026-06-22', '{"expected_return":"2027-07-05"}'),
  (3, 'term:220',     'worker.terminated',    220, date '2026-08-31', date '2026-08-03', '{"reason":"resignation"}'),
  (4, 'leave:214',    'worker.leave_started', 214, date '2026-10-05', date '2026-09-28', '{"expected_return":"2027-02-01"}'),
  (5, 'transfer:217', 'worker.transferred',   217, date '2026-10-15', date '2026-10-12', '{"from":"SUP-047","to":"SUP-048"}'),
  (6, 'transfer:231', 'worker.transferred',   231, date '2099-02-01', date '2026-11-16', '{"from":"SUP-048","to":"SUP-047"}'),
  (7, 'project:232',  'worker.org_assigned',  232, date '2026-01-05', date '2026-01-05', '{"org":"PRJ-AURORA"}')
) e(seq, seed_key, event_type, emp_n, effective_date, recorded, payload) order by seq;

-- The retro-dated correction: 227 was hired on 2026-03-02 and recorded at 1.0 FTE; on 2026-06-15 the hire was
-- corrected to 0.8 FTE part-time from the start. The event corrects the hire event.
insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code,
                       corrects_event_id)
select 'worker.hire_corrected', 'employment', pg_temp.uid('employment', 227), date '2026-03-02', date '2026-06-15'::timestamptz,
       '{"seed_key":"correct:227","field":"fte","before":1.0,"after":0.8}', 'seed', 'demo_load', e.id
from event_log e where e.payload ->> 'seed_key' = 'hire:227';

-- The delegation event, as inbox_delegate() writes it: the delegator is the actor. actor_service 'seed' is added so
-- an audit query can tell every seed row from one a person wrote (the check on event_log allows both).
insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_person_id,
                       actor_service, reason_code)
values ('inbox.delegated', 'person', pg_temp.uid('person', 214), '2026-10-05', date '2026-09-28'::timestamptz,
        jsonb_build_object('seed_key', 'delegate:214', 'delegate', pg_temp.uid('person', 212),
                           'from', '2026-10-05', 'to', '2027-01-29', 'bp_types', null),
        pg_temp.uid('person', 214), 'seed', 'demo_load');

create temp table case_event as
select payload ->> 'seed_key' as seed_key, id from event_log where payload ? 'seed_key';

-- Assignment versions. valid_* is business time, rec_* is when the database believed it (rec_to null = current).
-- A change closes the version it replaces in recorded time and writes the new ones, as design.md says.
create temp table case_asg as
select * from (values
  -- seq emp  pos  org  mgr  time_type    fte   valid_from          valid_to            rec_from            rec_to              event
  ( 1, 210, 210, 42,   1, 'full_time', 1.0,  date '2019-01-07', null::date,        date '2019-01-07', null::date,        'hire:210'),
  ( 2, 211, 211, 43, 210, 'full_time', 1.0,  date '2019-06-03', null,              date '2019-06-03', null,              'hire:211'),
  ( 3, 212, 212, 45, 211, 'full_time', 1.0,  date '2020-02-03', null,              date '2020-02-03', null,              'hire:212'),
  ( 4, 213, 213, 45, 212, 'full_time', 1.0,  date '2023-09-04', null,              date '2023-09-04', null,              'hire:213'),
  ( 5, 214, 214, 46, 211, 'full_time', 1.0,  date '2020-05-04', null,              date '2020-05-04', null,              'hire:214'),
  ( 6, 215, 215, 46, 214, 'full_time', 1.0,  date '2022-01-10', null,              date '2022-01-10', null,              'hire:215'),
  ( 7, 216, 216, 46, 214, 'full_time', 1.0,  date '2022-08-01', null,              date '2022-08-01', null,              'hire:216'),
  -- 217 changes manager mid-month: team 47 (lead 218) to team 48 (lead 230) on 2026-10-15, entered on 2026-10-12.
  ( 8, 217, 217, 47, 218, 'full_time', 1.0,  date '2023-03-06', null,              date '2023-03-06', date '2026-10-12', 'hire:217'),
  ( 9, 217, 217, 47, 218, 'full_time', 1.0,  date '2023-03-06', date '2026-10-15', date '2026-10-12', null,              'hire:217'),
  (10, 217, 304, 48, 230, 'full_time', 1.0,  date '2026-10-15', null,              date '2026-10-12', null,              'transfer:217'),
  (11, 218, 218, 47, 211, 'full_time', 1.0,  date '2020-09-07', null,              date '2020-09-07', null,              'hire:218'),
  (12, 219, 219, 47, 218, 'full_time', 1.0,  date '2024-01-08', null,              date '2024-01-08', null,              'hire:219'),
  -- 220 leaves: last day 2026-08-31, entered on 2026-08-03. Team 44's seat is vacant, so the manager is 211.
  (13, 220, 220, 44, 211, 'full_time', 1.0,  date '2021-03-01', null,              date '2021-03-01', date '2026-08-03', 'hire:220'),
  (14, 220, 220, 44, 211, 'full_time', 1.0,  date '2021-03-01', date '2026-09-01', date '2026-08-03', null,              'term:220'),
  (15, 221, 221, 44, 211, 'full_time', 1.0,  date '2025-02-03', null,              date '2025-02-03', null,              'hire:221'),
  (16, 222, 222, 44, 211, 'part_time', 0.5,  date '2022-05-02', null,              date '2022-05-02', null,              'hire:222'),
  (17, 223, 223, 44, 211, 'part_time', 0.6,  date '2023-01-09', null,              date '2023-01-09', null,              'hire:223'),
  (18, 224, 224, 44, 211, 'term_time', 0.75, date '2023-09-01', null,              date '2023-09-01', null,              'hire:224'),
  (19, 225, 225, 44, 211, 'full_time', 1.0,  date '2021-11-01', null,              date '2021-11-01', null,              'hire:225'),
  -- 226 has not started: the assignment begins with the employment, in 2099.
  (20, 226, 226, 44, 211, 'full_time', 1.0,  date '2099-01-05', null,              date '2026-11-02', null,              'hire:226'),
  -- 227: recorded at 1.0 FTE until the correction of 2026-06-15, 0.8 from the hire date since.
  (21, 227, 227, 44, 211, 'full_time', 1.0,  date '2026-03-02', null,              date '2026-03-02', date '2026-06-15', 'hire:227'),
  (22, 227, 227, 44, 211, 'part_time', 0.8,  date '2026-03-02', null,              date '2026-06-15', null,              'correct:227'),
  (23, 228, 228, 49, 211, 'full_time', 1.0,  date '2021-06-07', null,              date '2021-06-07', null,              'hire:228'),
  (24, 229, 229, 49, 228, 'full_time', 1.0,  date '2024-04-08', null,              date '2024-04-08', null,              'hire:229'),
  (25, 230, 230, 48, 211, 'full_time', 1.0,  date '2020-11-02', null,              date '2020-11-02', null,              'hire:230'),
  -- 231 moves from team 48 to team 47 on 2099-02-01, entered on 2026-11-16: a future-dated transfer.
  (26, 231, 231, 48, 230, 'full_time', 1.0,  date '2022-10-03', null,              date '2022-10-03', date '2026-11-16', 'hire:231'),
  (27, 231, 231, 48, 230, 'full_time', 1.0,  date '2022-10-03', date '2099-02-01', date '2026-11-16', null,              'hire:231'),
  (28, 231, 305, 47, 218, 'full_time', 1.0,  date '2099-02-01', null,              date '2026-11-16', null,              'transfer:231'),
  (29, 232, 232, 48, 230, 'full_time', 1.0,  date '2023-05-08', null,              date '2023-05-08', null,              'hire:232'),
  (30, 233, 233, 49, 228, 'full_time', 1.0,  date '2024-07-01', null,              date '2024-07-01', null,              'hire:233'),
  (31, 234, 234, 49, 228, 'full_time', 1.0,  date '2025-01-06', null,              date '2025-01-06', null,              'hire:234'),
  -- The rehire's first employment: 2019-04-01 to 2022-09-30, resignation entered on 2022-09-01.
  (32, 301, 301, 44, 211, 'full_time', 1.0,  date '2019-04-01', null,              date '2019-04-01', date '2022-09-01', 'hire:301'),
  (33, 301, 301, 44, 211, 'full_time', 1.0,  date '2019-04-01', date '2022-10-01', date '2022-09-01', null,              'term:301'),
  -- 222's second job, at the same time as the first: team 48, so a different manager.
  (34, 302, 302, 48, 230, 'part_time', 0.5,  date '2024-09-02', null,              date '2024-09-02', null,              'hire:302')
) a(seq, emp_n, pos_n, org_k, mgr_n, time_type, fte, valid_from, valid_to, rec_from, rec_to, seed_key);

insert into assignment (employment_id, position_id, job_profile_id, supervisory_org_id, manager_employment_id,
                        time_type, fte, location_id, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', a.emp_n), pg_temp.uid('position', a.pos_n), p.job_profile_id, pg_temp.uid('sup', a.org_k),
       pg_temp.uid('employment', a.mgr_n), a.time_type, a.fte, p.location_id, daterange(a.valid_from, a.valid_to),
       tstzrange(a.rec_from::timestamptz, a.rec_to::timestamptz), e.id
from case_asg a
join position p on p.id = pg_temp.uid('position', a.pos_n)
join case_event e on e.seed_key = a.seed_key
order by a.seq;

-- Company and cost center for every new employment, for as long as it runs; then 232's project membership.
-- An employment that ended (220, 301) has two versions, like its assignment: open-ended as recorded from the hire
-- until the termination was entered, then ending on the last day as recorded since, under the termination event.
insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', m.emp_n), x.org_unit_id, x.org_type, daterange(m.hire_date, v.valid_to),
       tstzrange(v.rec_from::timestamptz, v.rec_to::timestamptz), e.id
from (select c.emp_n, c.hire_date,
             case c.emp_n when 220 then date '2026-09-01' when 301 then date '2022-10-01' end as end_date,
             case c.emp_n when 220 then date '2026-08-03' when 301 then date '2022-09-01' end as end_entered,
             case c.emp_n when 226 then date '2026-11-02' else c.hire_date end as recorded,
             (case c.emp_n when 301 then 44 when 302 then 48 else s.org_k end % 8) + 1 as cc_n
      from case_emp c join case_staff s on s.n = c.person_n) m
cross join lateral (
  select 1 as version, null::date as valid_to, m.recorded as rec_from, m.end_entered as rec_to, 'hire:' || m.emp_n as seed_key
  union all
  select 2, m.end_date, m.end_entered, null, 'term:' || m.emp_n where m.end_date is not null) v
join case_event e on e.seed_key = v.seed_key
cross join lateral (values
  ('company', pg_temp.uid('org_company', case when m.cc_n <= 5 then 2 else 3 end)),
  ('cost_center', pg_temp.uid('cost_center', m.cc_n))) x(org_type, org_unit_id)
order by m.emp_n, v.version, x.org_type;
insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', 232), pg_temp.uid('matrix', 1), 'matrix', daterange('2026-01-05', null),
       tstzrange(date '2026-01-05'::timestamptz, null), id
from case_event where seed_key = 'project:232';

-- Status changes through the HR-022 functions, oldest first. Each takes the event that caused it; the version it
-- writes is recorded now (0014 allows no other recorded time), so only the business dates are historic.
do $$
declare ev jsonb := (select jsonb_object_agg(seed_key, id) from case_event);
begin
  perform employment_terminate(pg_temp.uid('employment', 301), date '2022-09-30', (ev ->> 'term:301')::bigint);
  perform employment_status_set(pg_temp.uid('employment', 225), 'on_leave', date '2026-07-06', (ev ->> 'leave:225')::bigint,
                                date '2027-07-05');
  perform employment_terminate(pg_temp.uid('employment', 220), date '2026-08-31', (ev ->> 'term:220')::bigint);
  perform employment_status_set(pg_temp.uid('employment', 214), 'on_leave', date '2026-10-05', (ev ->> 'leave:214')::bigint,
                                date '2027-02-01');
end $$;

-- 214 hands their approvals to 212 from the first day of leave to 2027-01-29 inclusive.
insert into task_delegation (delegator_person_id, delegate_person_id, valid_during, created_at, event_id)
select pg_temp.uid('person', 214), pg_temp.uid('person', 212), daterange('2026-10-05', '2027-01-29', '[]'),
       date '2026-09-28'::timestamptz, id
from case_event where seed_key = 'delegate:214';

-- HR-017 CATEGORIES BEGIN (seed.sh runs this section alone on a database seeded before 0038)
-- HR-017: categories of work of equal value (four criteria each) and each job profile's category, from 2015, approved
-- by person 1. Every active profile then has family, level, grade and category, so hr_job_profiles_incomplete() is empty.
do $hr017$ begin
  if to_regclass('worker_category') is not null then
    insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code)
    select 'worker_category.changed', 'worker_category', null, date '2015-01-01', date '2015-01-01'::timestamptz,
           jsonb_build_object('code', c.code, 'name', c.name, 'approved_by', pg_temp.uid('person', 1)), 'seed', 'demo_load'
    from (values ('EXEC', 'Executive leadership'), ('MGMT', 'People management'), ('PROF', 'Professional knowledge work'),
                 ('OPER', 'Operational specialist work')) c(code, name);
    insert into worker_category (code, name, skills, effort, responsibility, working_conditions, scoring_note, approved_by,
                                 event_id, valid_during)
    select c.code, c.name, c.skills, c.effort, c.responsibility, c.conditions, c.note, pg_temp.uid('person', 1),
           (select max(e.id) from event_log e where e.event_type = 'worker_category.changed' and e.payload ->> 'code' = c.code),
           daterange('2015-01-01', null)
    from (values
      ('EXEC', 'Executive leadership', 'Sets strategy across functions; broad commercial and regulatory knowledge',
       'Sustained high mental effort; long and irregular hours', 'Accountable for the whole organisation or a division, its budget and people',
       'Office and travel; public and board exposure', 'Scored 5/5/5/3 on the demo scheme (skills, effort, responsibility, conditions)'),
      ('MGMT', 'People management', 'Leads a team or department; planning, coaching and budget skills',
       'High mental effort; competing priorities', 'Accountable for a team''s output, people decisions and a cost budget',
       'Office or hybrid; occasional travel', 'Scored 4/4/4/2'),
      ('PROF', 'Professional knowledge work', 'Degree-level or equivalent specialist knowledge (engineering, finance, consulting)',
       'High mental effort; deadlines', 'Own work products and advice to clients or colleagues; no direct reports',
       'Office, hybrid or client site', 'Scored 3/3/3/2: engineers, analysts and consultants are work of equal value'),
      ('OPER', 'Operational specialist work', 'Specialist procedural knowledge of one operational area',
       'Moderate mental and some physical effort', 'Own tasks to set standards; no budget',
       'Office or site; some shift work', 'Scored 2/2/2/3')) c(code, name, skills, effort, responsibility, conditions, note);
    insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code)
    select 'job_profile.category_changed', 'job_profile', j.id, date '2015-01-01', date '2015-01-01'::timestamptz,
           jsonb_build_object('job_profile', j.code, 'category', m.cat), 'seed', 'demo_load'
    from job_profile j join (values ('CEO', 'EXEC'), ('DIR', 'EXEC'), ('HEAD', 'MGMT'), ('LEAD', 'MGMT'), ('ENG', 'PROF'),
                                    ('ANL', 'PROF'), ('CON', 'PROF'), ('SPC', 'OPER')) m(code, cat) on m.code = j.code;
    insert into job_profile_category (job_profile_id, category_code, event_id, valid_during)
    select e.subject_id, e.payload ->> 'category', e.id, daterange('2015-01-01', null)
    from event_log e where e.event_type = 'job_profile.category_changed';
  end if;
end $hr017$;
-- HR-017 CATEGORIES END

-- HR-005: post the leave plan's grants that are due for everyone seeded (a daily job does this afterwards).
do $hr005$ begin
  if to_regprocedure('leave_accrue(date, uuid)') is not null then
    execute 'select leave_accrue()';
  end if;
end $hr005$;

commit;
