-- AI-002 reference data for the four worked examples. Fictional, deterministic, no tenant data.
-- Loads after blueprint/core (migrations + seed), blueprint/hr, blueprint/psa and blueprint/finance schemas.
-- People are the core seed's Demo Person n: person 18 leads team SUP-018, people 42..48 sit in that team,
-- person 6, a department head, stands in for the Accountant role.

set search_path = public, psa;                  -- PSA tables live in schema psa (PSA-017)

create or replace function pg_temp.uid(label text, n int) returns uuid language sql immutable
  as $$ select md5(label || ':' || n)::uuid $$;

-- Process definitions for the commands (hire is in the core seed).
insert into bp_definition (bp_type, version, active, input_schema, steps) values
  ('request_time_off', 1, true, '{"type":"object","required":["plan_code","start_date","end_date"]}',
   '[{"key":"approve","type":"approval","role":"Manager","rule":"R-TOFF-001"}]'),
  ('enter_time', 1, true, '{"type":"object","required":["project_code","work_date","hours"]}',
   '[{"key":"approve","type":"approval","role":"Project Manager","rule":"R-TIME-001"}]'),
  ('accounting_journal_event', 1, true, '{"type":"object","required":["company_code","accounting_date","lines"]}',
   '[{"key":"approve","type":"approval","role":"Accountant"},{"key":"post","type":"system","handler":"journal.post"}]');

-- Who holds a role that is not a manager relationship. A stand-in until SEC-005 role assignment exists.
create table fixture_role_holder (role text not null, person_id uuid not null references person, primary key (role, person_id));
insert into fixture_role_holder values ('Accountant', pg_temp.uid('person', 6));

-- HR: paid time off, 20 days accrued on 2026-01-01 for the team SUP-018 (people 18 and 42..48).
insert into time_off_plan (code, name, unit) values ('PTO', 'Paid time off', 'days');
with accrued as (
  insert into event_log (event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_service, reason_code)
  select 'time_off.accrued', 'employment', pg_temp.uid('employment', n), date '2026-01-01', timestamptz '2026-01-01',
         '{"plan_code":"PTO","quantity":20}', 'seed', 'annual_accrual'
  from (select 18 n union all select generate_series(42, 48)) s
  returning id, subject_id)
insert into time_off_ledger (employment_id, plan_code, entry_type, quantity, effective_date, event_id)
select subject_id, 'PTO', 'accrual', 20, date '2026-01-01', id from accrued;

-- PSA: a worker profile for each employment (PSA-001: workers are core employments), 37.5 hours a week, bill rate 150.
insert into worker_profile (employment_id, weekly_capacity_hours, cost_rate, cost_currency, attributes)
select pg_temp.uid('employment', n), 37.5, 60, 'GBP', '{"bill_rate":150}' from generate_series(1, 209) n;
insert into project (id, code, name, company_id, manager_person_id, status, billing_type, currency, start_date, end_date)
values (pg_temp.uid('project', 1), 'PRJ-001', 'Demo implementation', pg_temp.uid('company', 2), pg_temp.uid('person', 18),
        'active', 'time_and_materials', 'GBP', date '2026-01-01', date '2027-12-31');
insert into resource_assignment (project_id, employment_id)
select pg_temp.uid('project', 1), pg_temp.uid('employment', n) from generate_series(42, 48) n;

-- Finance: fiscal year 2026 for Demo Group UK with twelve periods, all open, and two ledger accounts.
-- A period belongs to a fiscal year and lies inside it (FIN-005).
insert into fiscal_year (id, company_id, code, starts_on, ends_on)
values (pg_temp.uid('fiscal_year', 2026), pg_temp.uid('company', 2), 'FY2026', date '2026-01-01', date '2026-12-31');
insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on, status)
select pg_temp.uid('company', 2), pg_temp.uid('fiscal_year', 2026), 2026, m, make_date(2026, m, 1),
       (make_date(2026, m, 1) + interval '1 month - 1 day')::date, 'open'
from generate_series(1, 12) m;
insert into ledger_account (code, name, account_type, valid_from) values
  ('6100', 'Travel expense', 'expense', date '2020-01-01'),
  ('2100', 'Accrued liabilities', 'liability', date '2020-01-01');

-- HR-030: open positions in SUP-018 for the hr/hire examples (an engineer and a contingent consultant). A hire is
-- into a position (core 0026), and the core seed's SUP-018 positions are all filled.
insert into position (public_id, job_profile_id, supervisory_org_id, location_id, fte, status, valid_during)
select v.pid, j.id, o.id, p.location_id, 1.0, 'open', daterange('2026-01-01', null)
from (values ('POS-900001', 'ENG'), ('POS-900002', 'CON')) v(pid, jp)
join job_profile j on j.code = v.jp
join org_unit o on o.code = 'SUP-018' and o.org_type = 'supervisory'
left join position p on p.public_id = 'POS-000044';

-- HR-030: who may start a hire (core 0026 bp_action_policy hire/initiate). Person 3, the requester in the hire examples,
-- is the HR partner for SUP-018 through the position they hold today.
insert into role_assignment (position_id, role_code, scope, org_unit_id, valid_during)
select a.position_id, 'hr_partner', 'org_subtree', o.id, daterange('2026-01-01', null)
from employment e
join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
join org_unit o on o.code = 'SUP-018' and o.org_type = 'supervisory'
where e.person_id = pg_temp.uid('person', 3) and a.position_id is not null
limit 1;
