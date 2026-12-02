-- One row per legal company.
select c.id as company_id, c.code as company_code, c.name as company_name, c.base_currency, c.country,
       c.parent_id as parent_company_id
from core_company c
