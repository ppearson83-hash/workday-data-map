-- Posted journal lines, with the journal's company, period, date and source. No memo (free text) and no poster.
select l.id as journal_line_id, l.journal_id, j.company_id, j.fiscal_period_id, l.ledger_account_id,
       j.accounting_date, j.journal_source, l.currency, l.debit, l.credit, l.base_amount
from finance_journal_line l
join finance_journal j on j.id = l.journal_id
