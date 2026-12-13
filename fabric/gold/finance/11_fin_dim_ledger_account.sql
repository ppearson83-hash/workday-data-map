-- Chart of accounts: one chart for all companies; summary accounts have is_posting false.
select a.id as ledger_account_id, a.code as account_code, a.name as account_name, a.account_type,
       a.parent_id as parent_account_id, a.is_posting
from finance_ledger_account a
