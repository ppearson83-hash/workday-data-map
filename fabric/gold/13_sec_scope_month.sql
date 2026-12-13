-- Dated row scope (FAB-012): the assignment slices and months of each person a viewer may see person by person
-- under an org grant, as slice_month_key (assignment id * 1,000,000 + YYYYMM). The dated tables (fact_assignment,
-- fact_leave_request, fact_worker_event) are filtered to these keys; dim_worker shows the people named here. Leavers
-- past the 24-month line are left out (scope_month_base).
select viewer_email, role_code, employment_id, slice_month_key from scope_month_base where not aged_out
