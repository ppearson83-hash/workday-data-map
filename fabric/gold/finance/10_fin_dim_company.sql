-- Companies (shared core). Finance facts relate to this table on company_id, and each Finance role filters it (and every
-- other table with a company_id) to the companies in fin_sec_scope.
select c.id as company_id, c.code as company_code, c.name as company_name, c.base_currency
from core_company c
