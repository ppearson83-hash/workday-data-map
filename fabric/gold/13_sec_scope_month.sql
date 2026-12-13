-- Dated row scope (FAB-012): the assignment slices and months of each person a viewer may see person by person
-- under an org grant. The dated tables (fact_assignment, fact_leave_request, fact_worker_event) are filtered to these
-- assignment and month pairs; dim_worker shows the people named here. Leavers past the 24-month line are left out
-- (scope_month_base).
select viewer_email, role_code, employment_id, assignment_id, month_start from scope_month_base where not aged_out
