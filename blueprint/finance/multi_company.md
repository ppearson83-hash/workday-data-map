# Multi-company: intercompany, eliminations, consolidation and currency (FIN-015)

**Decision:** keep **one company per journal**. Model an intercompany transaction as one balanced journal in each company, linked by `journal.intercompany_group_id`, and name the other company on each intercompany line in `journal_line.intercompany_company_id`. Consolidation, translation and eliminations are **derived** from posted journals. They are not stored as separate ledgers. This lets multi-company be added later without rewriting the journal tables. The columns it needs are already in `blueprint/finance/schema.sql`, and `blueprint/finance/tests/test_multi_company.py` checks they stay there.

Each claim below is marked **[catalog]** (it is in the Finance knowledge base snapshot, `kb/snapshot/finance`) or **[inferred]** (our design, with no catalog evidence of the behaviour).

## 1. What the foundation reserves now

| Need | Column | Status |
|---|---|---|
| Company on every line | `journal.company_id`, and `journal_line.company_id` (set from the journal by `fin_journal_line_account`, a different company is refused) | in schema |
| Transaction currency | `journal_line.currency` + `journal_line.txn_amount` | in schema |
| Ledger (base) currency | `journal_line.base_amount` in `company.base_currency` | in schema |
| Rates by type and date | `currency_rate (from_ccy, to_ccy, rate_type, effective_on)` | in schema (FIN-005) |
| Intercompany partner | `journal_line.intercompany_company_id` (must differ from the line's company) | reserved, unused until the build item below |
| One intercompany transaction across companies | `journal.intercompany_group_id` | reserved, unused until the build item below |
| Company hierarchy for consolidation | `company.parent_id` (shared core) | in schema |

The partner is a column, not a row in `dimension_value`. It is the one dimension that the elimination logic has to read, and Workday also keeps it as a separate field on dozens of objects **[catalog]**: `intercompany_affiliate` and `intercompany_affiliate_as_company` appear on 41 Finance tables, including `supplier_invoice_line`, `customer_invoice_line`, `bank_statement_line` and `ad_hoc_project_transaction`.

## 2. The Workday objects, as the catalog has them

| Object | Columns | Stub? | What it tells us |
|---|---|---|---|
| `intercompany_transaction` | 3 | stub | Nothing beyond its id **[catalog]**. |
| `elimination_rule` | 3 | stub | That elimination rules exist, but not their shape **[catalog]**. |
| `intercompany_profile` | 3 | stub | Profiles exist and can be read and written (`Get_/Put_Intercompany_Profile`) **[catalog]**. Their fields (the due-to and due-from accounts per company pair) are **[inferred]**. |
| `intercompany_receipt` | 3 | stub | Nothing beyond its id **[catalog]**. |
| `currency_rate_type` | 3 | stub | Rate types exist (`Get_/Put_Currency_Rate_Type`) **[catalog]**. Ours is `currency_rate.rate_type` text. |
| `book` | 3 | stub | Workday has books (parallel accounting) **[catalog]**. Not reserved: one book until there is a real need **[inferred]**. |
| `year_end_close_rule` | 3 | stub | Nothing beyond its id **[catalog]**. |
| `intercompany_contract_1` | 81 | full | An intercompany sale between companies is a customer contract with `intercompany_contract_sold_to_company`, `intercompany_affiliate` and `currency_for_reporting_transaction` **[catalog]**. |
| `intercompany_payment` | 59 | full | One company pays on behalf of another, with its own settlement fields **[catalog]**. |

The column counts come from `kb/snapshot/finance/data_model/tables.csv`, and the test checks them against it.

## 3. Operations and processes

**Operations that exist [catalog]** (`kb/snapshot/finance/apis/operations.csv`), 21 of them for consolidation, translation and intercompany:
- Translation: `Get_/Put_Translation_Adjustment_Journal(s)`, `Get_/Put_Beginning_Balance_Translation_Amounts`, `Get_/Put_Ledger_Currency_Mapping(s)`, `Get_Currency_Conversion_Rates`, `Put_Currency_Conversion_Rate` and `Import_Currency_Conversion_Rates`.
- Consolidation: `Get_/Put_Consolidation_Details_of_Company_Hierarchy`, `Get_/Put_Consolidation_Data_Mapping_Definition(s)` and `Get_/Put_Consolidation_Data_Mapping_Table(s)`.
- Intercompany: `Get_/Put_Intercompany_Profile(s)`, `Get_/Put_Intercompany_Balancing_Rule(s)_for_Balancing_Worktag`, `Get_Intercompany_Customer_Contract`, `Submit_Intercompany_Customer_Contract` and `Get_/Submit_Intercompany_Contract_Billing_Schedule(s)`.

**Processes that exist [catalog]**: 26 intercompany business processes in `business_processes.csv`. Examples are `accounting_journal_intercompany_event`, `supplier_invoice_intercompany_event`, `customer_invoice_intercompany_event`, `bank_account_transfer_intercompany_event`, `direct_intercompany_netting_transaction_group_event`, `asset_intercompany_transfer_in/out_event`, plus the `consolidation` task ("Translate & Consolidate").

**Behaviour that is inferred** (there are no column-level catalog details for any of these):
- How Workday picks the due-to and due-from accounts, which we assume comes from the intercompany profile per company pair.
- How an elimination rule matches balances.
- When translation runs, and which rate type applies to which account type: we assume the closing rate for balance sheet accounts, the average rate for profit and loss, and historical rates for equity.
- How netting groups settle.

## 4. Consolidation, translation and bank balances are derived

- **Consolidation** (KG-06: the knowledge base has no consolidation tables): consolidated figures are a query over posted `journal_line` for the companies under a `company.parent_id` node. Lines that carry an `intercompany_company_id` inside that node are eliminated. No consolidation table is stored **[inferred, design]**.
- **Translation**: translated balances are `base_amount` times a dated `currency_rate` of the chosen rate type. The translation difference is posted as a journal (Workday's translation adjustment journal **[catalog]**), so it is reproducible like any other posting.
- **Bank balances** (KG-07: the knowledge base has no bank balance table): a bank balance is the sum of `bank_statement_line` for the statement balance, or of the bank account's ledger account lines for the book balance. It is not stored **[inferred, design]**.

## 5. Proposed build item

**FIN-028: Post intercompany journals and an eliminated consolidation view** (effort M, P2, depends on FIN-006, FIN-008 and FIN-014's company hierarchy use)

- *Outcome:* `fin_post_intercompany(document)` takes one balanced intercompany request. It writes one journal per company through `fin_post_journal_core`, with a shared `intercompany_group_id`, due-to and due-from lines from an `intercompany_profile (company_id, partner_company_id, due_to_account_id, due_from_account_id)` table, and `intercompany_company_id` on those lines. `v_consolidated_balance(parent_company, period, rate_type)` sums the subtree, translates it into the parent's currency, and eliminates matched intercompany lines.
- *Acceptance criteria:*
  1. Posting a 1,000 USD recharge from company A to company B writes two journals with the same group id. Each balances in its own company, A has a due-from line and B a due-to line, and each line names the other company.
  2. If either company's period is closed, nothing is written for either company (one transaction).
  3. The consolidated balance for A and B's parent shows 0 on the due-to and due-from accounts and the original expense once, and it equals the sum of the two trial balances minus the eliminated lines.
  4. With B in EUR and a dated closing rate, the consolidated view translates B's balances at that rate. A missing rate is an error, never a silent 1.0.
  5. A person needs the posting role in both companies, and an agent can only dry-run, as in FIN-006.
