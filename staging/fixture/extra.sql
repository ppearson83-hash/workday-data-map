-- Extra synthetic rows for the staging fixture (INT-029), loaded after blueprint/core/seed. Fictional: no tenant data.
-- Deterministic: every value is arithmetic on the person's number, so each run gives the same rows.
-- Gives the analytics targets (fabric/) statutory columns to protect: date of birth and legal sex for every person.
begin;
insert into person_statutory (person_id, date_of_birth, legal_sex, source)
select p.id,
       date '1960-01-01' + ((substr(p.public_id, 3)::int * 397) % 14600),
       case when substr(p.public_id, 3)::int % 2 = 0 then 'female' else 'male' end,
       'synthetic fixture'
from person p;
commit;

-- Role assignments, so the analytics roles have someone in them (SEC-005 model, synthetic):
-- every supervisory org's manager position gets manager over its subtree; POS-000002 is HR admin (all),
-- POS-000003 an HR partner over its own org and below, POS-000004 payroll (all), POS-000005 security admin (all).
begin;
insert into role_assignment (id, position_id, role_code, scope, org_unit_id, valid_during)
select md5('role_assignment:manager:' || o.id)::uuid, o.manager_position_id, 'manager', 'org_subtree', o.id, daterange('2020-01-01', null)
from org_unit o where o.org_type = 'supervisory' and o.manager_position_id is not null;
insert into role_assignment (id, position_id, role_code, scope, org_unit_id, valid_during)
select md5('role_assignment:' || v.pos || ':' || v.role_code)::uuid, p.id, v.role_code, v.scope, null, daterange('2020-01-01', null)
from (values ('POS-000002', 'hr_admin', 'all'), ('POS-000003', 'hr_partner', 'org_subtree'),
             ('POS-000004', 'payroll_admin', 'all'), ('POS-000005', 'security_admin', 'all')) v(pos, role_code, scope)
join position p on p.public_id = v.pos;
commit;
