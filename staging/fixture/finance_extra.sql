-- Extra synthetic finance rows for the staging fixture (FAB-004), loaded into the finance database after its seed.
-- Fictional: no tenant data. Three balanced manual journals in the open period (December 2026), so the Fabric
-- Finance model has a trial balance to check against the journal lines. Fixed ids keep every run the same.
begin;
insert into journal (id, company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type, memo)
select v.id::uuid, '5eed0000-0000-4000-8000-000000000001', p.id, 'manual', date '2026-12-01', 'human', v.memo
from (values ('5eed0000-0000-4000-8000-00000000fa01', 'Fixture: services revenue'),
             ('5eed0000-0000-4000-8000-00000000fa02', 'Fixture: software expense'),
             ('5eed0000-0000-4000-8000-00000000fa03', 'Fixture: customer receipt')) v(id, memo)
join fiscal_period p on p.company_id = '5eed0000-0000-4000-8000-000000000001' and date '2026-12-01' between p.starts_on and p.ends_on;
-- Cost centre CC900 of the finance company, the same org unit as in core (staging/fixture/extra.sql), as finance
-- holds it: an org unit and its cost_center dimension value.
insert into org_unit (id, org_type, code, name, company_id, valid_during)
values (md5('org_unit:cost_center:CC900')::uuid, 'cost_center', 'CC900', 'Cost center 900',
        '5eed0000-0000-4000-8000-000000000001', daterange('2020-01-01', null));
insert into dimension_value (id, dimension_type, code, name, org_unit_id, company_id, valid_from)
values ('5eed0000-0000-4000-8000-00000000fc01', 'cost_center', 'CC900', 'Cost center 900', md5('org_unit:cost_center:CC900')::uuid,
        '5eed0000-0000-4000-8000-000000000001', '2020-01-01');
-- The software expense journal carries cost centre CC900 (FAB-011: a cost-centre reader sees only these two lines).
insert into journal_line (id, journal_id, ledger_account_id, debit, credit, currency, base_amount, dimensions)
select v.id::uuid, v.journal_id::uuid, a.id, v.debit, v.credit, 'USD', v.debit - v.credit,
       case when v.journal_id = '5eed0000-0000-4000-8000-00000000fa02' then '{"cost_center": "CC900"}'::jsonb else '{}'::jsonb end
from (values ('5eed0000-0000-4000-8000-00000000fb01', '5eed0000-0000-4000-8000-00000000fa01', '1200', 12000, 0),
             ('5eed0000-0000-4000-8000-00000000fb02', '5eed0000-0000-4000-8000-00000000fa01', '4000', 0, 12000),
             ('5eed0000-0000-4000-8000-00000000fb03', '5eed0000-0000-4000-8000-00000000fa02', '6000', 850, 0),
             ('5eed0000-0000-4000-8000-00000000fb04', '5eed0000-0000-4000-8000-00000000fa02', '2000', 0, 850),
             ('5eed0000-0000-4000-8000-00000000fb05', '5eed0000-0000-4000-8000-00000000fa03', '1100', 5000, 0),
             ('5eed0000-0000-4000-8000-00000000fb06', '5eed0000-0000-4000-8000-00000000fa03', '1200', 0, 5000))
     v(id, journal_id, code, debit, credit)
join ledger_account a on a.code = v.code;
commit;
