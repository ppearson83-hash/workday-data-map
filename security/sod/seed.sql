-- SEC-009 demo: conflicting holders for the standing report (v_sod_conflict). Fictional: no tenant data.
-- Runs after blueprint/core/seed.sh (people and positions 201 to 205). Rerunnable: every insert skips existing rows.
-- Dates are relative to today so the overrides are current when the demo is loaded.
begin;
create or replace function pg_temp.uid(label text, n int) returns uuid language sql immutable
  as $$ select md5(label || ':' || n)::uuid $$;

-- 1. A small team: person 201 sets up rate cards and approves invoices under a 30-day override approved by person 202.
--    The roles end when the override does.
insert into sod_override (id, rule_code, person_id, reason, approved_by_person_id, valid_during)
values (pg_temp.uid('sod_override', 1), 'rate_card_and_invoice', pg_temp.uid('person', 201),
        'Two-person finance team until the new billing hire starts', pg_temp.uid('person', 202),
        daterange(current_date - 5, current_date + 25))
on conflict do nothing;
insert into role_assignment (id, position_id, role_code, scope, valid_during) values
  (pg_temp.uid('sod_role', 1), pg_temp.uid('position', 201), 'billing_admin', 'all', daterange(current_date - 5, current_date + 25)),
  (pg_temp.uid('sod_role', 2), pg_temp.uid('position', 201), 'invoice_approver', 'all', daterange(current_date - 5, current_date + 25))
on conflict do nothing;

-- 2. A pair added after the roles were given: person 203 assigns roles and approves project time. The pair is added
--    afterwards as rows (no migration), so the report shows the conflict at once, with no override.
insert into role_assignment (id, position_id, role_code, scope) values
  (pg_temp.uid('sod_role', 3), pg_temp.uid('position', 203), 'security_admin', 'all'),
  (pg_temp.uid('sod_role', 4), pg_temp.uid('position', 203), 'project_manager', 'all')
on conflict do nothing;
insert into sod_duty values ('approve_time', 'Approve project time') on conflict do nothing;
insert into sod_role_duty values ('project_manager', 'approve_time') on conflict do nothing;
insert into sod_rule (code, kind, duty_a, duty_b, description)
values ('roles_and_time', 'toxic_pair', 'assign_roles', 'approve_time', 'Assign roles and approve project time')
on conflict do nothing;

-- 3. An agent: the nightly payroll export both changes bank details and runs payroll, under a 14-day override for
--    the agent, owned by person 204 and approved by person 202.
insert into sod_override (id, rule_code, agent, reason, approved_by_person_id, valid_during)
values (pg_temp.uid('sod_override', 2), 'bank_and_payroll', 'payroll-export',
        'Bank file import moves to the treasury job next sprint', pg_temp.uid('person', 202),
        daterange(current_date - 1, current_date + 13))
on conflict do nothing;
insert into sod_agent_duty (agent, owner_person_id, duty_code, valid_during) values
  ('payroll-export', pg_temp.uid('person', 204), 'run_payroll', daterange(current_date - 1, current_date + 13)),
  ('payroll-export', pg_temp.uid('person', 204), 'change_bank_details', daterange(current_date - 1, current_date + 13))
on conflict do nothing;

-- 4. An override that has expired: person 205 held hr_admin and payroll_admin during month-end cover. The override
--    and the roles it allowed ended ten days ago, so person 205 is not in the report.
insert into sod_override (id, rule_code, person_id, reason, approved_by_person_id, valid_during)
values (pg_temp.uid('sod_override', 3), 'bank_and_payroll', pg_temp.uid('person', 205), 'Month-end cover',
        pg_temp.uid('person', 202), daterange(current_date - 40, current_date - 10))
on conflict do nothing;
insert into role_assignment (id, position_id, role_code, scope, valid_during) values
  (pg_temp.uid('sod_role', 5), pg_temp.uid('position', 205), 'hr_admin', 'all', daterange(current_date - 40, current_date - 10)),
  (pg_temp.uid('sod_role', 6), pg_temp.uid('position', 205), 'payroll_admin', 'all', daterange(current_date - 40, current_date - 10))
on conflict do nothing;
commit;
