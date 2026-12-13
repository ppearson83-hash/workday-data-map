-- Projects (PSA). Every PSA fact relates to this table on project_id, and the PSA role filters it (and every other
-- table with a project_id) to the projects in psa_sec_scope.
select p.id as project_id, p.code as project_code, p.name as project_name, p.company_id, p.status as project_status,
       p.billing_type, p.start_date, p.end_date, p.budget_hours
from psa_project p
