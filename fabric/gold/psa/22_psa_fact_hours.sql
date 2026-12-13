-- Hours by project, person and month, from the project ledger's time transactions (approved time; a reversal carries a
-- negative quantity, so sums net it out). cost_amount is one person's cost (class compensation): only a role with the
-- compensation grant sees it, so a project manager never does.
select t.project_id, t.employment_id, cast(date_trunc('month', t.txn_date) as date) as month_start,
       sum(t.quantity) as hours,
       sum(case when t.is_billable then t.quantity else 0 end) as billable_hours,
       sum(t.cost_amount) as cost_amount
from psa_project_transaction t
where t.source_type = 'time'
group by t.project_id, t.employment_id, cast(date_trunc('month', t.txn_date) as date)
