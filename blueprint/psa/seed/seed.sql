-- Demo consulting practice for PSA (PSA-001). Fictional: no tenant data.
-- Runs on a database migrated with blueprint/core/migrate.sh and blueprint/psa/migrate.sh, with or without the core
-- demo organisation (blueprint/core/seed.sh). Rerunnable: ids are md5 hashes of a label and a number, every insert
-- skips rows that already exist, and dates are fixed, so a second run adds nothing.
-- 1 company, 1 practice with 3 teams, 60 consultants (person + employment + team membership + worker_profile),
-- 4 delivery roles, 5 customers each with a rate card and a contract, 20 projects (4 per customer, one T&M contract
-- line each), 2 phases and 4 tasks per project, 3 consultants per project, and 8 weeks of time (2026-09-07 to
-- 2026-10-30): weeks 1-7 approved, week 8 submitted and waiting in the core inbox (bp_task) for the project manager.
-- Run through blueprint/psa/seed.sh, which checks the row counts against seed/expected_counts.csv.

begin;
set local search_path = psa, public;
set local client_min_messages = warning;

create or replace function pg_temp.uid(label text, n int) returns uuid language sql immutable
  as $$ select md5('psa:' || label || ':' || n)::uuid $$;

insert into currency (code, name, minor_units) values ('GBP', 'Pound sterling', 2) on conflict do nothing;

insert into company (id, code, name, base_currency, country, valid_during)
values (pg_temp.uid('company', 1), 'DEMO-CONSULT', 'Demo Consulting Ltd', 'GBP', 'GB', daterange('2018-01-01', null))
on conflict do nothing;

insert into org_unit (id, org_type, code, name, company_id, parent_id, valid_during)
values (pg_temp.uid('practice', 1), 'practice', 'PRAC-CONSULT', 'Consulting practice', pg_temp.uid('company', 1), null,
        daterange('2018-01-01', null))
on conflict do nothing;
insert into org_unit (id, org_type, code, name, company_id, parent_id, valid_during)
select pg_temp.uid('team', t.n), 'team', 'TEAM-' || t.code, t.name || ' team', pg_temp.uid('company', 1),
       pg_temp.uid('practice', 1), daterange('2018-01-01', null)
from (values (1, 'ADV', 'Advisory'), (2, 'DEL', 'Delivery'), (3, 'TEC', 'Technology')) t(n, code, name)
on conflict do nothing;

-- Grades: 1 analyst (24), 2 consultant (18), 3 senior consultant (12), 4 engagement manager (6).
create temp table consultant on commit drop as
select n,
  case when n <= 24 then 1 when n <= 42 then 2 when n <= 54 then 3 else 4 end as grade,
  1 + (n - 1) % 3 as team_n,
  (array['Alex','Bea','Cal','Dee','Eli','Fay','Gus','Hal','Ivy','Jo','Kit','Lou'])[1 + (n - 1) % 12] as given,
  (array['Archer','Brook','Carter','Dale','Ellis'])[1 + (n - 1) / 12] as family,
  date '2019-01-07' + ((n * 53) % 2000) as hire_date
from generate_series(1, 60) n;

insert into person (id, public_id, preferred_name, legal_name, work_email)
select pg_temp.uid('person', n), 'PSA-P-' || lpad(n::text, 3, '0'), given || ' ' || family,
       jsonb_build_object('given', given, 'family', family), 'consultant' || lpad(n::text, 2, '0') || '@demo-consulting.invalid'
from consultant
on conflict do nothing;

insert into employment (id, person_id, worker_number, worker_type, status, hire_date, original_hire_date)
select pg_temp.uid('employment', n), pg_temp.uid('person', n), 'PSA-' || lpad(n::text, 4, '0'), 'employee', 'active',
       hire_date, hire_date
from consultant
on conflict do nothing;

insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code)
select 'worker.hired', 'employment', pg_temp.uid('employment', c.n), c.hire_date, c.hire_date::timestamptz,
       jsonb_build_object('worker_number', 'PSA-' || lpad(c.n::text, 4, '0'), 'team', 'TEAM-' || (array['ADV','DEL','TEC'])[c.team_n]),
       'seed', 'demo_load'
from consultant c
where not exists (select 1 from event_log e where e.subject_id = pg_temp.uid('employment', c.n) and e.event_type = 'worker.hired')
order by c.n;

insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', c.n), pg_temp.uid('team', c.team_n), 'team', daterange(c.hire_date, null),
       tstzrange(c.hire_date::timestamptz, null), e.id
from consultant c
join event_log e on e.subject_id = pg_temp.uid('employment', c.n) and e.event_type = 'worker.hired'
where not exists (select 1 from org_assignment o where o.employment_id = pg_temp.uid('employment', c.n) and o.org_type = 'team');

insert into worker_profile (employment_id, weekly_capacity_hours, cost_rate, cost_currency, location, bio)
select pg_temp.uid('employment', n), 37.5, (array[32, 45, 62, 85])[grade], 'GBP',
       case when n % 4 = 0 then 'Manchester' else 'London' end,
       (array['Analyst', 'Consultant', 'Senior consultant', 'Engagement manager'])[grade] || ' in the '
         || (array['advisory', 'delivery', 'technology'])[team_n] || ' team.'
from consultant
on conflict do nothing;

insert into project_role (id, name, category, default_bill_rate, default_cost_rate, currency)
select pg_temp.uid('role', r.g), r.name, 'delivery', r.bill, r.cost, 'GBP'
from (values (1, 'Analyst', 95, 32), (2, 'Consultant', 130, 45), (3, 'Senior consultant', 170, 62),
             (4, 'Engagement manager', 220, 85)) r(g, name, bill, cost)
on conflict do nothing;

-- Customers are core parties with the customer role (PSA-021); their PSA account facts are in customer_account.
-- A database seeded before PSA-021 already holds these customers as parties with random ids (PSA-020 created them),
-- so pg_temp.customer(n) is the existing customer party of that name, else the hashed id.
create temp table seed_customer (n int primary key, name text, category text) on commit drop;
insert into seed_customer values (1, 'Northwind Retail', 'retail'), (2, 'Bluefin Insurance', 'financial_services'),
  (3, 'Meridian Health Trust', 'public_sector'), (4, 'Atlas Logistics', 'logistics'), (5, 'Kestrel Energy', 'energy'),
  (6, 'Acme Manufacturing', 'manufacturing');
insert into party (id, party_number, name, roles, status, default_currency, payment_terms_days)
select pg_temp.uid('customer', c.n), 'C-P' || lpad(c.n::text, 6, '0'), c.name, array['customer'], 'active', 'GBP', 30
from seed_customer c
where not exists (select 1 from party p where p.name = c.name and 'customer' = any(p.roles))
on conflict do nothing;
create or replace function pg_temp.customer(n int) returns uuid language sql stable
  as $$ select coalesce((select p.id from party p join seed_customer c on c.name = p.name and c.n = $1
                         where 'customer' = any(p.roles) order by p.party_number limit 1), pg_temp.uid('customer', $1)) $$;
insert into customer_account (party_id, category, billing_email)
select pg_temp.customer(c.n), c.category, 'accounts' || c.n || '@customer.invalid'
from seed_customer c
on conflict do nothing;

insert into service_item (id, name, line_type, unit, unit_price, revenue_category)
values (pg_temp.uid('service', 1), 'Consulting time', 'time_and_materials', 'hour', null, 'professional_services')
on conflict do nothing;

-- One rate card per customer: the role's standard bill rate less a customer discount of 0, 5, 10, 0 or 5 per cent.
insert into rate_card (id, name, currency, valid_from)
select pg_temp.uid('rate_card', n), 'Rate card ' || n, 'GBP', date '2026-01-01' from generate_series(1, 5) n
on conflict do nothing;
insert into rate_card_line (id, rate_card_id, project_role_id, service_item_id, rate, unit)
select pg_temp.uid('rate_line', (c - 1) * 4 + g), pg_temp.uid('rate_card', c), pg_temp.uid('role', g), pg_temp.uid('service', 1),
       round((array[95, 130, 170, 220])[g] * (1 - (array[0, 5, 10, 0, 5])[c] / 100.0), 2), 'hour'
from generate_series(1, 5) c, generate_series(1, 4) g
on conflict do nothing;

insert into customer_contract (id, contract_number, name, company_id, customer_id, status, currency, effective_date,
                               end_date, signed_date, payment_terms_days, salesperson_person_id)
select pg_temp.uid('contract', n), 'CC-' || lpad(n::text, 4, '0'), 'Framework agreement ' || n, pg_temp.uid('company', 1),
       pg_temp.customer(n), 'approved', 'GBP', date '2026-07-01', date '2027-06-30', date '2026-06-20', 30,
       pg_temp.uid('person', 54 + n)
from generate_series(1, 5) n
on conflict do nothing;

-- Project k (1-20) belongs to customer 1 + (k - 1) / 4 and is managed by engagement manager 55 + (k - 1) % 6.
insert into project (id, code, name, company_id, customer_id, contract_id, manager_person_id, org_unit_id, status,
                     billing_type, currency, start_date, end_date, budget_hours, health)
select pg_temp.uid('project', k), 'PRJ-' || lpad(k::text, 3, '0'),
       (array['Discovery', 'Implementation', 'Data migration', 'Optimisation'])[1 + (k - 1) % 4] || ' for customer ' || (1 + (k - 1) / 4),
       pg_temp.uid('company', 1), pg_temp.customer(1 + (k - 1) / 4), pg_temp.uid('contract', 1 + (k - 1) / 4),
       pg_temp.uid('person', 55 + (k - 1) % 6), pg_temp.uid('team', 1 + (k - 1) % 3), 'active', 'time_and_materials', 'GBP',
       date '2026-09-07', date '2026-12-18', 3 * 37.5 * 15, (array['green', 'green', 'amber', 'green', 'red'])[1 + (k - 1) % 5]
from generate_series(1, 20) k
on conflict do nothing;

insert into contract_line (id, contract_id, line_number, service_item_id, line_type, project_id, rate_card_id,
                           revenue_treatment, start_date, end_date)
select pg_temp.uid('contract_line', k), pg_temp.uid('contract', 1 + (k - 1) / 4), 1 + (k - 1) % 4, pg_temp.uid('service', 1),
       'time_and_materials', pg_temp.uid('project', k), pg_temp.uid('rate_card', 1 + (k - 1) / 4), 'as_billed',
       date '2026-09-07', date '2026-12-18'
from generate_series(1, 20) k
on conflict do nothing;

insert into project_phase (id, project_id, name, sort_order, start_date, end_date)
select pg_temp.uid('phase', (k - 1) * 2 + p), pg_temp.uid('project', k), (array['Design', 'Build'])[p], p,
       case p when 1 then date '2026-09-07' else date '2026-10-05' end,
       case p when 1 then date '2026-10-02' else date '2026-12-18' end
from generate_series(1, 20) k, generate_series(1, 2) p
on conflict do nothing;

insert into project_task (id, project_id, phase_id, name, sort_order, estimated_hours)
select pg_temp.uid('task', ((k - 1) * 2 + p - 1) * 2 + t), pg_temp.uid('project', k), pg_temp.uid('phase', (k - 1) * 2 + p),
       (array['Workshops', 'Design document', 'Configuration', 'Testing'])[(p - 1) * 2 + t], t, 200
from generate_series(1, 20) k, generate_series(1, 2) p, generate_series(1, 2) t
on conflict do nothing;

-- Consultant n (1-54) works on project 1 + (n - 1) % 20 with the role of their grade; engagement managers 55-60
-- manage their projects and book no time here. 54 delivery consultants cover the 20 projects 2 or 3 deep.
insert into resource_assignment (id, project_id, employment_id, project_role_id, booking_type, source)
select pg_temp.uid('assignment', n), pg_temp.uid('project', 1 + (n - 1) % 20), pg_temp.uid('employment', n),
       pg_temp.uid('role', grade), 'hard', 'manual'
from consultant where n <= 54
on conflict do nothing;

-- Engagement managers are assigned to the projects they manage, so every consultant has an assignment.
insert into resource_assignment (id, project_id, employment_id, project_role_id, booking_type, source)
select pg_temp.uid('assignment', 100 + k), pg_temp.uid('project', k), pg_temp.uid('employment', 55 + (k - 1) % 6),
       pg_temp.uid('role', 4), 'hard', 'manual'
from generate_series(1, 20) k
on conflict do nothing;

-- 8 weekly timesheets per consultant who books time (n <= 54): 432 timesheets, 5 entries a week, 2,160 entries.
insert into timesheet (id, employment_id, period_start, period_end, status, submitted_at, approved_by_person_id, approved_at)
select pg_temp.uid('timesheet', (c.n - 1) * 8 + w), pg_temp.uid('employment', c.n),
       date '2026-09-07' + 7 * (w - 1), date '2026-09-07' + 7 * (w - 1) + 4,
       case when w < 8 then 'approved' else 'submitted' end,
       (date '2026-09-07' + 7 * (w - 1) + 4)::timestamptz + interval '17 hours',
       case when w < 8 then pg_temp.uid('person', 55 + (c.n - 1) % 20 % 6) end,
       case when w < 8 then (date '2026-09-07' + 7 * w)::timestamptz + interval '10 hours' end
from consultant c, generate_series(1, 8) w
where c.n <= 54
on conflict do nothing;

insert into time_entry (id, timesheet_id, employment_id, project_id, task_id, project_role_id, work_date, hours,
                        time_type, is_billable, status, comment, source)
select pg_temp.uid('time', ((c.n - 1) * 8 + w - 1) * 5 + d), pg_temp.uid('timesheet', (c.n - 1) * 8 + w),
       pg_temp.uid('employment', c.n), pg_temp.uid('project', k), pg_temp.uid('task', ((k - 1) * 2 + ph - 1) * 2 + 1 + d % 2),
       pg_temp.uid('role', c.grade), date '2026-09-07' + 7 * (w - 1) + (d - 1), 7.5, 'project', true,
       case when w < 8 then 'approved' else 'submitted' end,
       (array['Workshops', 'Design document', 'Configuration', 'Testing'])[(ph - 1) * 2 + 1 + d % 2] || ', week ' || w,
       'manual'
from consultant c
cross join generate_series(1, 8) w
cross join generate_series(1, 5) d
cross join lateral (select 1 + (c.n - 1) % 20 as k, case when w <= 4 then 1 else 2 end as ph) x
where c.n <= 54
on conflict do nothing;

-- Timesheet approval as a core process: one definition, and for each week-8 timesheet an instance with an open
-- approval task for the project manager role (the core inbox), so PSA approvals are bp_task rows.
insert into bp_definition (bp_type, version, active, input_schema, steps)
values ('psa_timesheet_approval', 1, true,
        '{"type":"object","required":["timesheet_id"],"properties":{"timesheet_id":{"type":"string","format":"uuid"}}}',
        '[{"key":"approve","type":"approval","role":"project_manager"}]')
on conflict do nothing;
insert into bp_instance (id, bp_type, bp_version, subject_type, subject_id, initiator_person_id, input, status, effective_date, created_at)
select pg_temp.uid('bp_instance', c.n), 'psa_timesheet_approval', 1, 'timesheet', pg_temp.uid('timesheet', (c.n - 1) * 8 + 8),
       pg_temp.uid('person', c.n), jsonb_build_object('timesheet_id', pg_temp.uid('timesheet', (c.n - 1) * 8 + 8)),
       'in_progress', date '2026-10-30', timestamptz '2026-10-30 17:00+00'
from consultant c where c.n <= 54
on conflict do nothing;
insert into bp_task (id, bp_instance_id, step_key, step_type, assignee_role, assignee_person_id, status, due_at, created_at)
select pg_temp.uid('bp_task', c.n), pg_temp.uid('bp_instance', c.n), 'approve', 'approval', 'project_manager',
       pg_temp.uid('person', 55 + (c.n - 1) % 20 % 6), 'open', timestamptz '2026-11-03 17:00+00', timestamptz '2026-10-30 17:00+00'
from consultant c where c.n <= 54
on conflict do nothing;

-- PSA-010 skills profile. 12 skills; every consultant holds 3 of them (level by grade); each project uses 2.
insert into skill (id, name, category)
select pg_temp.uid('skill', v.k), v.name, v.category
from (values (1, 'Workday HCM', 'platform'), (2, 'Workday Financials', 'platform'), (3, 'Workday Integrations', 'platform'),
             (4, 'Data migration', 'technical'), (5, 'Reporting and analytics', 'technical'), (6, 'Testing', 'technical'),
             (7, 'Change management', 'business'), (8, 'Process design', 'business'), (9, 'Project management', 'delivery'),
             (10, 'Payroll', 'domain'), (11, 'Revenue recognition', 'domain'), (12, 'Security configuration', 'platform')) v(k, name, category)
on conflict do nothing;

insert into worker_skill (employment_id, skill_id, proficiency, source, last_confirmed_at)
select pg_temp.uid('employment', c.n), pg_temp.uid('skill', 1 + (c.n * 7 + j * 5) % 12),
       least(5, c.grade + (j = 0)::int)::smallint, 'self', timestamptz '2026-06-01 09:00+00' + (c.n || ' days')::interval
from consultant c cross join generate_series(0, 2) j
on conflict do nothing;

insert into project_skill (project_id, skill_id, proficiency)
select pg_temp.uid('project', k), pg_temp.uid('skill', 1 + (k * 3 + j * 4) % 12), (2 + j)::smallint
from generate_series(1, 20) k cross join generate_series(0, 1) j
on conflict do nothing;

-- One resource manager: the first engagement manager.
insert into staffing_role (person_id, role) values (pg_temp.uid('person', 55), 'resource_manager') on conflict do nothing;

-- Forecast allocations for the next 6 weeks (from 2026-11-02): grade 1 fully booked, grade 2 half, others free.
insert into resource_allocation (id, resource_assignment_id, period_start, hours)
select pg_temp.uid('allocation', (c.n - 1) * 6 + w), pg_temp.uid('assignment', c.n), date '2026-11-02' + 7 * (w - 1),
       case c.grade when 1 then 37.5 when 2 then 18.75 else 0 end
from consultant c cross join generate_series(1, 6) w
where c.n <= 54 and c.grade <= 2
on conflict do nothing;

-- Three open staffing requests, ranked by the rules ranking (top 10 each), so ranked consultants have a history to read.
insert into resource_request (id, project_id, project_role_id, status, start_date, end_date, hours, required_skills)
select pg_temp.uid('request', r), pg_temp.uid('project', r), pg_temp.uid('role', 2 + r % 2), 'open',
       date '2026-11-02', date '2026-12-11', 120,
       jsonb_build_array(jsonb_build_object('skill', (array['Workday HCM', 'Data migration', 'Workday Financials'])[r], 'min', 3),
                         jsonb_build_object('skill', (array['Testing', 'Reporting and analytics', 'Revenue recognition'])[r], 'min', 2))
from generate_series(1, 3) r
on conflict do nothing;
do $$ begin
  perform psa.rank_resource_request(md5('psa:request:' || r)::uuid)
  from generate_series(1, 3) r
  where not exists (select 1 from staffing_ranking x where x.resource_request_id = md5('psa:request:' || r)::uuid);
end $$;

-- PSA-002 time entry. Consultant 1 (Alex Archer) also works on a second customer project, so free text has two
-- projects to choose between, and every worker can book internal time to the internal project, which needs no
-- assignment (a project with no customer is internal).
-- Acme Manufacturing (customer 6) is seeded with the other customers above.
insert into project (id, code, name, company_id, customer_id, manager_person_id, org_unit_id, status, billing_type, currency,
                     start_date, end_date, budget_hours)
values (pg_temp.uid('project', 21), 'PRJ-021', 'Acme discovery', pg_temp.uid('company', 1), pg_temp.customer(6),
        pg_temp.uid('person', 56), pg_temp.uid('team', 1), 'active', 'time_and_materials', 'GBP', date '2026-11-02', date '2026-12-18', 150),
       (pg_temp.uid('project', 22), 'INT-001', 'Internal time', pg_temp.uid('company', 1), null,
        pg_temp.uid('person', 55), pg_temp.uid('practice', 1), 'active', 'non_billable', 'GBP', date '2026-01-01', date '2027-12-31', null)
on conflict do nothing;
insert into project_phase (id, project_id, name, sort_order, start_date, end_date)
values (pg_temp.uid('phase', 41), pg_temp.uid('project', 21), 'Discovery', 1, date '2026-11-02', date '2026-12-18'),
       (pg_temp.uid('phase', 42), pg_temp.uid('project', 22), 'Internal', 1, date '2026-01-01', date '2027-12-31')
on conflict do nothing;
insert into project_task (id, project_id, phase_id, name, sort_order, estimated_hours, is_billable)
select pg_temp.uid('task', t.n), pg_temp.uid('project', t.p), pg_temp.uid('phase', t.ph), t.name, t.n, t.est, t.p = 21
from (values (81, 21, 41, 'Discovery workshops', 150), (82, 22, 42, 'Training', null), (83, 22, 42, 'Admin', null),
             (84, 22, 42, 'Team meetings', null), (85, 22, 42, 'Presales', null), (86, 22, 42, 'Recruiting', null)) t(n, p, ph, name, est)
on conflict do nothing;
insert into resource_assignment (id, project_id, employment_id, project_role_id, task_id, booking_type, source)
values (pg_temp.uid('assignment', 201), pg_temp.uid('project', 21), pg_temp.uid('employment', 1), pg_temp.uid('role', 1),
        pg_temp.uid('task', 81), 'hard', 'manual')
on conflict do nothing;

-- PSA-018 project span. Engagement manager 55 runs PRJ-001, 007, 013 and 019 (11 consultants). Three more join
-- PRJ-019 and consultant 7 also joins PRJ-013 (counted once): 14 project members. Five consultants report to 55 in
-- the line, two of whom (1 and 21) are also project members: 5 direct reports, combined span 17.
insert into resource_assignment (id, project_id, employment_id, project_role_id, booking_type, source)
select pg_temp.uid('assignment', 300 + x.n), pg_temp.uid('project', x.k), pg_temp.uid('employment', x.n), pg_temp.uid('role', 1), 'hard', 'manual'
from (values (2, 19), (3, 19), (4, 19), (7, 13)) x(n, k)
on conflict do nothing;
insert into assignment (employment_id, manager_employment_id, valid_during, recorded_during, event_id)
select pg_temp.uid('employment', c.n), pg_temp.uid('employment', 55), daterange(date '2026-09-01', null),
       tstzrange(timestamptz '2026-09-01', null), e.id
from consultant c
join event_log e on e.subject_id = pg_temp.uid('employment', c.n) and e.event_type = 'worker.hired'
where c.n in (1, 21, 22, 23, 24)
  and not exists (select 1 from assignment a where a.employment_id = pg_temp.uid('employment', c.n));

commit;
