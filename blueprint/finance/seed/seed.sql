-- FIN-005 seed: one company, a starter chart of accounts, fiscal year 2026 with twelve periods, and the posting
-- dimensions. Synthetic data only. Run after blueprint/core/migrate.sh and blueprint/finance/schema.sql:
--   psql -v ON_ERROR_STOP=1 -f blueprint/finance/seed/seed.sql
-- The account codes are the ones used by the keep-your-ledger examples (blueprint/finance/ledger_target).
begin;

insert into currency (code, name, minor_units) values ('USD', 'US Dollar', 2) on conflict do nothing;
insert into company (id, code, name, base_currency, country)
  values ('5eed0000-0000-4000-8000-000000000001', 'DEMO-US', 'Demo Services Inc', 'USD', 'US');

insert into fiscal_year (id, company_id, code, starts_on, ends_on)
  values ('5eed0000-0000-4000-8000-0000000000f1', '5eed0000-0000-4000-8000-000000000001', 'FY2026', '2026-01-01', '2026-12-31');
insert into fiscal_period (company_id, fiscal_year_id, year, period, starts_on, ends_on, status)
  select '5eed0000-0000-4000-8000-000000000001', '5eed0000-0000-4000-8000-0000000000f1', 2026, m,
         make_date(2026, m, 1), (make_date(2026, m, 1) + interval '1 month - 1 day')::date,
         case when m < 12 then 'closed' else 'open' end
  from generate_series(1, 12) m;

-- Summary accounts (is_posting false) first, then posting accounts under them.
insert into ledger_account (code, name, account_type, is_posting, valid_from) values
  ('1000', 'Assets', 'asset', false, '2020-01-01'),
  ('2000S', 'Liabilities', 'liability', false, '2020-01-01'),
  ('3000', 'Equity', 'equity', false, '2020-01-01'),
  ('4000S', 'Revenue', 'revenue', false, '2020-01-01'),
  ('6000S', 'Operating expenses', 'expense', false, '2020-01-01');
insert into ledger_account (code, name, account_type, parent_id, is_retained_earnings, valid_from, external_code)
  select v.code, v.name, v.type, p.id, v.re, '2020-01-01', v.ext
  from (values
    ('1100', 'Cash at bank', 'asset', '1000', false, '11100'),
    ('1200', 'Accounts receivable', 'asset', '1000', false, '13100'),
    ('2000', 'Accounts payable', 'liability', '2000S', false, '22100'),
    ('2100', 'Net pay payable', 'liability', '2000S', false, '23100'),
    ('2110', 'Employee withholdings payable', 'liability', '2000S', false, '23200'),
    ('2120', 'Employer payroll taxes payable', 'liability', '2000S', false, '23300'),
    ('3100', 'Retained earnings', 'equity', '3000', true, '31100'),
    ('4000', 'Services revenue', 'revenue', '4000S', false, '44100'),
    ('6000', 'Salaries', 'expense', '6000S', false, '61100'),
    ('6010', 'Employer payroll taxes', 'expense', '6000S', false, '61200'),
    ('6400', 'Software subscriptions', 'expense', '6000S', false, '64100')
  ) v(code, name, type, parent, re, ext)
  join ledger_account p on p.code = v.parent;

insert into dimension_type (code, name, is_hierarchical, source, external_code) values
  ('cost_center', 'Cost center', true, 'org_unit', 'DEPARTMENT'),
  ('project', 'Project', false, 'project', 'PROJECT'),
  ('customer', 'Customer', false, 'party', null),
  ('supplier', 'Supplier', false, 'party', null),
  ('worker', 'Worker', false, 'employment', null),
  ('customer_group', 'Customer group', false, 'own', 'CUSTOMERGROUP');

insert into org_unit (id, org_type, code, name, company_id) values
  ('5eed0000-0000-4000-8000-0000000000c0', 'cost_center', 'CC100', 'Delivery', '5eed0000-0000-4000-8000-000000000001'),
  ('5eed0000-0000-4000-8000-0000000000c1', 'cost_center', 'CC200', 'Operations', '5eed0000-0000-4000-8000-000000000001'),
  ('5eed0000-0000-4000-8000-0000000000c2', 'cost_center', 'CC300', 'Consulting', '5eed0000-0000-4000-8000-000000000001');
insert into dimension_value (dimension_type, code, name, org_unit_id, company_id, valid_from)
  select 'cost_center', code, name, id, company_id, '2020-01-01' from org_unit
  where id in ('5eed0000-0000-4000-8000-0000000000c0', '5eed0000-0000-4000-8000-0000000000c1', '5eed0000-0000-4000-8000-0000000000c2');

insert into party (id, party_number, name, roles, default_currency, payment_terms_days) values
  ('5eed0000-0000-4000-8000-0000000000e1', 'C-0042', 'Example Customer LLC', '{customer}', 'USD', 30),
  ('5eed0000-0000-4000-8000-0000000000e2', 'S-0107', 'Example Software Co', '{supplier}', 'USD', 30);
insert into dimension_value (dimension_type, code, name, party_id, valid_from) values
  ('customer', 'C-0042', 'Example Customer LLC', '5eed0000-0000-4000-8000-0000000000e1', '2020-01-01'),
  ('supplier', 'S-0107', 'Example Software Co', '5eed0000-0000-4000-8000-0000000000e2', '2020-01-01');
insert into dimension_value (dimension_type, code, name, valid_from) values
  ('customer_group', 'SERVICES', 'Services customers', '2020-01-01');

-- FIN-021: cost center lines go to the cost center manager and project lines to the project manager.
insert into fin_approval_route (doc_type, dimension_type, role_code)
  select d, x.dim, x.role from unnest(array['requisition', 'purchase_order', 'supplier_invoice', 'expense_report']) d,
       (values ('cost_center', 'cost_center_manager'), ('project', 'project_manager')) x(dim, role);

commit;
