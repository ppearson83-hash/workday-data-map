-- Extra synthetic rows for the staging fixture (INT-029), loaded after blueprint/core/seed. Fictional: no tenant data.
-- Deterministic: every value is arithmetic on the person's number, so each run gives the same rows.
-- Gives the analytics targets (fabric/) statutory columns to protect: date of birth and legal sex for every person.
begin;
-- n is the person's number (P-000123), or for other seeds' ids (the PSA seed's) a number hashed from the id.
insert into person_statutory (person_id, date_of_birth, legal_sex, source)
select p.id,
       date '1960-01-01' + ((n * 397) % 14600),
       case when n % 2 = 0 then 'female' else 'male' end,
       'synthetic fixture'
from (select id, case when public_id ~ '^P-[0-9]+$' then substr(public_id, 3)::int
                      else ('x' || substr(md5(public_id), 1, 7))::bit(28)::int % 100000 end as n
      from person) p;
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

-- Finance readers (FAB-004, FAB-011). In one database the finance tables point at core companies; the fixture loads
-- finance into its own database, so its company (from blueprint/finance/seed) is added to core here with the same id,
-- as a company org unit. POS-000006 approves invoices for that company only; POS-000007 is a revenue accountant over
-- DEMO-HOLD, a company with no people and no finance rows, so the Finance model must show that person no company's
-- rows (only the one shared chart of accounts). POS-000008 approves invoices for one cost centre of DEMO-SVC, CC900
-- (FAB-011): it sees that centre's journal lines only, never the company's trial balance.
begin;
insert into company (id, code, name, base_currency, country, valid_during)
values ('5eed0000-0000-4000-8000-000000000001', 'DEMO-SVC', 'Demo Services Inc', 'USD', 'US', daterange('2020-01-01', null)),
       (md5('company:DEMO-HOLD')::uuid, 'DEMO-HOLD', 'Demo Holdings Ltd', 'USD', 'US', daterange('2020-01-01', null));
insert into org_unit (id, org_type, code, name, company_id, valid_during)
select md5('org_unit:company:' || c.code)::uuid, 'company', c.code, c.name, c.id, daterange('2020-01-01', null)
from company c where c.code in ('DEMO-SVC', 'DEMO-HOLD');
insert into org_unit (id, org_type, code, name, company_id, parent_id, valid_during)
values (md5('org_unit:cost_center:CC900')::uuid, 'cost_center', 'CC900', 'Cost center 900',
        '5eed0000-0000-4000-8000-000000000001', md5('org_unit:company:DEMO-SVC')::uuid, daterange('2020-01-01', null));
insert into role_assignment (id, position_id, role_code, scope, org_unit_id, valid_during)
select md5('role_assignment:' || v.pos || ':' || v.role_code)::uuid, p.id, v.role_code, 'org', o.id, daterange('2020-01-01', null)
from (values ('POS-000006', 'invoice_approver', 'DEMO-SVC'), ('POS-000007', 'revenue_accountant', 'DEMO-HOLD'),
             ('POS-000008', 'invoice_approver', 'CC900')) v(pos, role_code, org)
join position p on p.public_id = v.pos
join org_unit o on o.org_type in ('company', 'cost_center') and o.code = v.org;
commit;

-- A manager whose own tree changed (FAB-012). Team 44's manager seat is vacant. POS-000228 (team 49's lead) covered
-- team 44 as well until 2026-06-30; POS-000233 has covered it since 2026-11-02. The Fabric dated scope follows who
-- covers an org today: the holder of POS-000233 sees team 44's past months (its leaver included), the holder of
-- POS-000228 sees none of them any more.
begin;
insert into role_assignment (id, position_id, role_code, scope, org_unit_id, valid_during)
select md5('role_assignment:' || v.pos || ':manager:SUP-044')::uuid, p.id, 'manager', 'org_subtree', o.id, v.during
from (values ('POS-000228', daterange('2024-01-01', '2026-07-01')),
             ('POS-000233', daterange('2026-11-02', null))) v(pos, during)
join position p on p.public_id = v.pos
join org_unit o on o.code = 'SUP-044';
commit;
