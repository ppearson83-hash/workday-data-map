-- Fiscal periods per company with their close status (open, closing, closed).
select p.id as fiscal_period_id, p.company_id, p.year as fiscal_year, p.period as fiscal_period, p.starts_on,
       p.ends_on, p.status as period_status, p.year * 100 + p.period as year_period
from finance_fiscal_period p
