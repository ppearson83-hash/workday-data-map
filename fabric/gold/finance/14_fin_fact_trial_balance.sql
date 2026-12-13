-- Trial balance per company, period and account, summed from the posted journal lines (FAB-004): never copied from the
-- source's derived trial_balance table, so the model's figures are the journal lines' by construction. CI also checks
-- that they equal the source's trial_balance.
select j.company_id, j.fiscal_period_id, l.ledger_account_id,
       sum(l.debit) as debit, sum(l.credit) as credit, sum(l.debit) - sum(l.credit) as balance
from finance_journal_line l
join finance_journal j on j.id = l.journal_id
group by j.company_id, j.fiscal_period_id, l.ledger_account_id
