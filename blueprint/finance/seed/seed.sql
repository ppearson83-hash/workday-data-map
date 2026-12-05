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
    ('1250', 'Contract assets (unbilled revenue)', 'asset', '1000', false, '13500'),
    ('2000', 'Accounts payable', 'liability', '2000S', false, '22100'),
    ('2100', 'Net pay payable', 'liability', '2000S', false, '23100'),
    ('2110', 'Employee withholdings payable', 'liability', '2000S', false, '23200'),
    ('2120', 'Employer payroll taxes payable', 'liability', '2000S', false, '23300'),
    ('2130', 'Pension contributions payable', 'liability', '2000S', false, '23400'),
    ('2200', 'VAT output tax', 'liability', '2000S', false, '24100'),
    ('2210', 'VAT input tax', 'liability', '2000S', false, '24200'),
    ('2350', 'Contract liabilities (deferred revenue)', 'liability', '2000S', false, '25500'),
    ('3100', 'Retained earnings', 'equity', '3000', true, '31100'),
    ('4000', 'Services revenue', 'revenue', '4000S', false, '44100'),
    ('6000', 'Salaries', 'expense', '6000S', false, '61100'),
    ('6010', 'Employer payroll taxes', 'expense', '6000S', false, '61200'),
    ('6020', 'Employer pension contributions', 'expense', '6000S', false, '61300'),
    ('6050', 'Labour cost charged to projects', 'expense', '6000S', false, '61500'),
    ('6055', 'Labour cost allocated to projects', 'expense', '6000S', false, '61600'),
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
  select d, x.dim, x.role from unnest(array['requisition', 'purchase_order', 'supplier_invoice', 'expense_report', 'spend_authorization']) d,
       (values ('cost_center', 'cost_center_manager'), ('project', 'project_manager')) x(dim, role);

-- FIN-007: a project, two categories, and the posting rules for customer and supplier invoices.
insert into dimension_value (dimension_type, code, name, project_id, valid_from)
  values ('project', 'PRJ-001', 'Example implementation project', '5eed0000-0000-4000-8000-0000000000a1', '2020-01-01');
insert into category (kind, code, name) values
  ('revenue', 'consulting', 'Consulting services'), ('spend', 'software', 'Software subscriptions');
insert into fin_posting_rule (rule_code, version, event_type, basis, condition, side, account_code, dimensions, reason) values
  ('ar_revenue', 1, 'customer_invoice.approved', 'line', '{}', 'credit', '4000', '{project,cost_center}', 'Seed: invoice lines to services revenue'),
  ('ar_control', 1, 'customer_invoice.approved', 'total', '{}', 'debit', '1200', '{}', 'Seed: invoice total to receivables'),
  ('ap_software', 1, 'supplier_invoice.approved', 'line', '{"category": "software"}', 'debit', '6400', '{project,cost_center}', 'Seed: software spend'),
  ('ap_control', 1, 'supplier_invoice.approved', 'total', '{}', 'credit', '2000', '{}', 'Seed: invoice total to payables');
-- FIN-010: a customer receipt debits the bank's ledger account and credits receivables.
insert into fin_posting_rule (rule_code, version, event_type, basis, condition, side, account_code, dimensions, reason) values
  ('ar_receipt_bank', 1, 'customer_payment.received', 'line', '{"bank_ledger": "1100"}', 'debit', '1100', '{}', 'Seed: receipts into the 1100 bank'),
  ('ar_receipt_control', 1, 'customer_payment.received', 'total', '{}', 'credit', '1200', '{}', 'Seed: receipt clears receivables'),
  ('ap_payment_bank', 1, 'supplier_payment.made', 'line', '{"bank_ledger": "1100"}', 'credit', '1100', '{}', 'Seed: payments out of the 1100 bank (FIN-012)'),
  ('ap_payment_control', 1, 'supplier_payment.made', 'total', '{}', 'debit', '2000', '{}', 'Seed: a payment run clears payables (FIN-012)');

-- FIN-020: UK VAT codes and rates (PSA's NONE and STD20 included), tax rules, and the rules for a PSA invoice void
-- (the approved entries with the sides swapped).
insert into fin_tax_code (code, jurisdiction, name, treatment, recoverable_pct) values
  ('NONE', 'GB', 'No VAT (outside the scope)', 'outside_scope', 100), ('STD20', 'GB', 'Standard rate', 'standard', 100),
  ('RED5', 'GB', 'Reduced rate', 'reduced', 100), ('ZERO', 'GB', 'Zero rate', 'zero', 100), ('EXEMPT', 'GB', 'Exempt', 'exempt', 100),
  ('STD20NR', 'GB', 'Standard rate, not reclaimable (for example business entertainment)', 'standard', 0);
insert into fin_tax_rate (code, valid_from, rate_pct, reason) values
  ('NONE', '2000-01-01', 0, 'Seed'), ('STD20', '2011-01-04', 20, 'Seed: UK standard rate'), ('RED5', '2011-01-04', 5, 'Seed'),
  ('ZERO', '2000-01-01', 0, 'Seed'), ('EXEMPT', '2000-01-01', 0, 'Seed'), ('STD20NR', '2011-01-04', 20, 'Seed');
insert into fin_posting_rule (rule_code, version, event_type, basis, condition, side, account_code, dimensions, reason) values
  ('ar_tax', 1, 'customer_invoice.approved', 'tax', '{}', 'credit', '2200', '{}', 'Seed: output VAT'),
  ('ap_tax', 1, 'supplier_invoice.approved', 'tax', '{}', 'debit', '2210', '{}', 'Seed: reclaimable input VAT'),
  ('ar_void_revenue', 1, 'customer_invoice.voided', 'line', '{}', 'debit', '4000', '{project,cost_center}', 'Seed: a void reverses revenue'),
  ('ar_void_tax', 1, 'customer_invoice.voided', 'tax', '{}', 'debit', '2200', '{}', 'Seed: a void reverses output VAT'),
  ('ar_void_control', 1, 'customer_invoice.voided', 'total', '{}', 'credit', '1200', '{}', 'Seed: a void reverses the receivable');

-- FIN-013: payroll results by category, and labour cost moved from cost centers to projects.
insert into fin_posting_rule (rule_code, version, event_type, basis, condition, side, account_code, dimensions, reason) values
  ('pr_gross', 1, 'payroll_result.imported', 'line', '{"category": "gross_pay"}', 'debit', '6000', '{cost_center}', 'Seed: salaries by cost center'),
  ('pr_er_tax', 1, 'payroll_result.imported', 'line', '{"category": "employer_tax"}', 'debit', '6010', '{cost_center}', 'Seed: employer taxes by cost center'),
  ('pr_er_pension', 1, 'payroll_result.imported', 'line', '{"category": "employer_pension"}', 'debit', '6020', '{cost_center}', 'Seed: employer pension by cost center'),
  ('pr_net', 1, 'payroll_result.imported', 'line', '{"category": "net_pay"}', 'credit', '2100', '{}', 'Seed: net pay owed to workers'),
  ('pr_withholdings', 1, 'payroll_result.imported', 'line', '{"category": "employee_withholdings"}', 'credit', '2110', '{}', 'Seed: employee tax and deductions owed'),
  ('pr_er_tax_payable', 1, 'payroll_result.imported', 'line', '{"category": "employer_tax_payable"}', 'credit', '2120', '{}', 'Seed: employer taxes owed'),
  ('pr_er_pension_payable', 1, 'payroll_result.imported', 'line', '{"category": "employer_pension_payable"}', 'credit', '2130', '{}', 'Seed: pension owed'),
  ('pr_project_labour', 1, 'payroll_result.allocated', 'line', '{"category": "project_labour"}', 'debit', '6050', '{cost_center,project}', 'Seed: labour cost to projects'),
  ('pr_labour_allocated', 1, 'payroll_result.allocated', 'line', '{"category": "labour_allocated"}', 'credit', '6055', '{cost_center}', 'Seed: labour cost out of cost centers');

-- PSA-008: revenue.recognized moves the difference between billed and recognised revenue into the contract asset or
-- liability. Each event line is one entry: which balance it moves and in which direction.
insert into fin_posting_rule (rule_code, version, event_type, basis, condition, side, account_code, dimensions, reason) values
  ('rev_asset_up', 1, 'revenue.recognized', 'line', '{"entry": "contract_asset", "direction": "increase"}', 'debit', '1250', '{project}', 'Seed: recognised ahead of billing'),
  ('rev_asset_down', 1, 'revenue.recognized', 'line', '{"entry": "contract_asset", "direction": "decrease"}', 'credit', '1250', '{project}', 'Seed: unbilled revenue now billed'),
  ('rev_liability_up', 1, 'revenue.recognized', 'line', '{"entry": "contract_liability", "direction": "increase"}', 'credit', '2350', '{project}', 'Seed: billed ahead of recognition'),
  ('rev_liability_down', 1, 'revenue.recognized', 'line', '{"entry": "contract_liability", "direction": "decrease"}', 'debit', '2350', '{project}', 'Seed: deferred revenue now earned'),
  ('rev_revenue_up', 1, 'revenue.recognized', 'line', '{"entry": "revenue", "direction": "increase"}', 'credit', '4000', '{project}', 'Seed: revenue recognised beyond billing'),
  ('rev_revenue_down', 1, 'revenue.recognized', 'line', '{"entry": "revenue", "direction": "decrease"}', 'debit', '4000', '{project}', 'Seed: billing not yet earned');

commit;
