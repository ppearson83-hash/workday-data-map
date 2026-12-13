-- Posted journal lines, with the journal's company, period, date and source, and the line's cost centre: the code of
-- its cost_center dimension and that dimension value's org unit (FAB-011 filters by the unit, never by code). No memo
-- (free text) and no poster.
select l.id as journal_line_id, l.journal_id, j.company_id, j.fiscal_period_id, l.ledger_account_id,
       j.accounting_date, j.journal_source, {{json_text(l.dimensions, cost_center)}} as cost_center,
       dv.org_unit_id as cost_center_id, l.currency,
       l.debit, l.credit, l.base_amount
from finance_journal_line l
join finance_journal j on j.id = l.journal_id
left join finance_dimension_value dv
  on dv.dimension_type = 'cost_center' and dv.code = {{json_text(l.dimensions, cost_center)}}
