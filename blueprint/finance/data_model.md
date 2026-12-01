# Finance data model (from the Workday Core Catalog)

This is the data-model layer of the Finance knowledge base. It is taken from the Workday Data Cloud "Core Workday Catalog",
which has 1,250 tables and about 19.3k columns. Out of that catalog, **684 tables** are classified as Finance or shared.
They hold **14,180 columns**, **11,625 FK edges** and **466 security domains**.
Scripts: `scripts/classify_finance.py` (classification), then `scripts/build_finance_kb.py` (outputs).

| File | Grain |
|---|---|
| `finance_tables.csv` | 1 row per table: subarea, confidence, PK, FK count, security domains, inferred description, `is_stub` |
| `finance_columns.csv` | 1 row per column (Finance and shared tables only) |
| `finance_relationships.csv` | 1 row per FK column and target table (polymorphic FKs are expanded). It adds `polymorphic` and `worktag_block` flags |
| `finance_table_domains.csv` / `domain_summary.csv` | Pairs of table and security domain, plus a rollup per domain |
| `core_entities.json` | The 6-12 central tables in each subarea, with keys, main outbound refs and top referrers |

## Tables per subarea

| Subarea | Tables | Stubs* | Subarea | Tables | Stubs* |
|---|---|---|---|---|---|
| ar_customers | 104 | 75 | gl_accounting | 46 | 38 |
| procurement | 80 | 59 | inventory | 41 | 26 |
| banking_settlement | 77 | 59 | expenses | 38 | 28 |
| shared | 74 | 57 | worktags | 37 | 28 |
| projects_grants | 66 | 50 | tax | 24 | 23 |
| ap_suppliers | 49 | 37 | company_org | 18 | 9 |
| assets | 12 | 12 | budgets | 11 | 10 |
| payroll_accounting | 7 | 4 | **total** | **684** | **515** |

Confidence: 540 high, 123 medium, 21 low.
\*A **stub** has only `id`, `display_id` and `workday_id`. The catalog publishes it so other tables can point at it, but it has no attributes (see Caveats).

## Core entities per subarea (see `core_entities.json`; `(s)` = stub)
- **company_org**: company, cost_center, region, location, supervisory_organization, business_entity(s), organization_type(s)
- **gl_accounting**: ledger_account, account_set(s), book(s), fiscal_schedule(s), fiscal_year(s), fiscal_period, currency, currency_rate_type(s), accounting_adjustment_line(s), account_posting_rule_set(s), ledger_period_status(s), intercompany_profile(s)
- **worktags**: accounting_worktag_type(s), custom_worktag_01..15(s), fund, business_unit, program, custom_organization, initiative(s), allocation_pool(s), worktag_split_template_version(s)
- **ap_suppliers**: procurement_supplier, supplier_invoice_document, supplier_invoice_line, supplier_contract, supplier_contract_line, payment_terms, supplier_group(s), supplier_category(s), irs_1099_category(s)
- **ar_customers**: customer, customer_invoice_document, customer_invoice_line, customer_contract, customer_contract_line, customer_payment_for_invoices, revenue_category, sales_item, billing_schedule, revenue_recognition_schedule
- **banking_settlement**: bank_account, financial_institution(s), payment_type, settlement_run, bank_statement(s), bank_statement_line, ad_hoc_payment, supplier_payment, payment_group(s), miscellaneous_payment_request
- **procurement**: requisition, purchase_order, purchase_order_line, receipt, receipt_line, purchase_item, spend_category, commodity_code(s), catalog_item(s), unit_of_measure
- **expenses**: expense_report, expense_report_lines_and_itemizations, expense_item(s), credit_card_transaction, credit_card(s), spend_authorization, expense_payment
- **projects_grants**: project(s), project_task, project_phase, project_plan_task, award(s), award_contract_line(s), grant(s), gift, sponsor, funding_source(s)
- **inventory**: inventory_transaction(s), inventory_location_quantity, inventory_site_summary, inventory_stock_request(+_line), par_location, picking_list
- **tax**: tax_code(s), tax_rate(s), tax_authority(s), tax_applicability(s), tax_rate_application, line_tax_rate_application(s), tax_category(s)
- **budgets**: plan_entry_line, plan_structure(s), plan_period(s), budget_amendment(s), appropriation(s), position_budget(s), funds_availability(s)
- **assets**: business_asset(s), asset_class(s), asset_type(s), asset_registration_event(s), asset_disposal_event(s). Every assets table is a stub.
- **payroll_accounting**: payroll_payment, payroll_third_party_payment, pay_group, deduction_recipient(s), income_distribution_*_rule(s)
- **shared**: worker, person(s), position, business_process_definition, business_process_type, country(s), address, document_status(s), workflow_step

## ER diagram: the 26 most central Finance tables
Every edge below was checked against `finance_relationships.csv`. The diagram leaves out worktag-block edges, except `worktag_types`.
```mermaid
erDiagram
  COMPANY }o--|| CURRENCY : "currency"
  COMPANY }o--|| FISCAL_SCHEDULE : "fiscal_schedule"
  COMPANY }o--|| ACCOUNT_SET : "account_set"
  LEDGER_ACCOUNT }o--|| ACCOUNT_SET : "account_set"
  FISCAL_PERIOD }o--|| FISCAL_YEAR : "monetary_year"
  COST_CENTER }o--|| COMPANY : "superior_organization (org hierarchy)"
  WORKER }o--|| COST_CENTER : "cost_center"
  WORKER }o--|| POSITION : "position"
  SPEND_CATEGORY }o--o{ LEDGER_ACCOUNT : "ledger_account_or_summary"
  PROCUREMENT_SUPPLIER ||--o{ PURCHASE_ORDER : "supplier"
  PURCHASE_ORDER }o--|| COMPANY : "company_for_purchase_order"
  PURCHASE_ORDER }o--o| SUPPLIER_CONTRACT : "supplier_contract_on_business_document"
  PURCHASE_ORDER_LINE }o--|| PURCHASE_ORDER : "purchase_order"
  RECEIPT }o--|| PURCHASE_ORDER : "purchase_orders"
  SUPPLIER_INVOICE_DOCUMENT }o--|| PROCUREMENT_SUPPLIER : "supplier"
  SUPPLIER_INVOICE_DOCUMENT }o--|| COMPANY : "company"
  SUPPLIER_INVOICE_LINE }o--|| SUPPLIER_INVOICE_DOCUMENT : "supplier_invoice_document"
  SUPPLIER_INVOICE_LINE }o--o{ PURCHASE_ORDER_LINE : "purchase_order_line (FK[])"
  SUPPLIER_INVOICE_LINE }o--o| PROJECT : "project_worktag"
  SUPPLIER_INVOICE_LINE }o--o{ ACCOUNTING_WORKTAG_TYPE : "worktag_types (FK[])"
  CUSTOMER_CONTRACT }o--|| CUSTOMER : "bill_to_customer"
  CUSTOMER_INVOICE_DOCUMENT }o--|| CUSTOMER : "sold_to_customer"
  CUSTOMER_INVOICE_DOCUMENT }o--|| COMPANY : "company"
  CUSTOMER_INVOICE_LINE }o--|| CUSTOMER_INVOICE_DOCUMENT : "generated_customer_invoice"
  CUSTOMER_INVOICE_LINE }o--|| REVENUE_CATEGORY : "revenue_category"
  CUSTOMER_INVOICE_LINE }o--o| PROJECT : "billable_project"
  BANK_ACCOUNT }o--|| COMPANY : "legal_owning_company"
  BANK_ACCOUNT }o--|| CURRENCY : "account_currency"
  SUPPLIER_PAYMENT }o--|| BANK_ACCOUNT : "bank_account_1"
  SUPPLIER_PAYMENT }o--|| SETTLEMENT_RUN : "settlement_run"
  SETTLEMENT_RUN }o--o{ BANK_ACCOUNT : "bank_accounts (FK[])"
  EXPENSE_REPORT }o--|| WORKER : "expense_report_for_employee"
  EXPENSE_REPORT }o--|| COMPANY : "company"
```

## Notable patterns
1. **Worktags are polymorphic accounting dimensions.** 90 tables carry a common **"worktag block"**: 137 FK column names that each appear on at least 25 tables, such as `fund`, `program`, `grant`, `gift`, `cost_center`, `region`, `project`, `worktag_01..15`, `tax_code` and `sales_item`. Together they give 4,023 edges.
   As a result, worktag objects look very central in raw counts, because each one is referenced by about 40 tables. `core_entities.json` counts these separately in `inbound_via_worktag_block`.
   For a new system, **one `dimension_value(type, id)` table plus a `line_dimension` link (or a JSONB/struct column)** replaces those 137 columns.
2. **Polymorphic FKs.** 313 columns point at more than one table. This covers 1,046 `*_as_worktag` columns on 44 tables, and fields such as `payee` and `supplier`, which can be a supplier, ad-hoc payee, worker, student and so on. In total that is 4,797 expanded edges. Because of this, Finance lines also link to HR and student tables (pre_hire, student, ethnicity, job_profile and others).
3. **Multi-valued FKs (`FK[]`, ARRAY(BIGINT))**: 1,456 columns. Examples are `worktag_types`, `purchase_order_line` on invoice lines, and the `bank_accounts` of a settlement run. A relational rebuild needs a bridge table for each of these, or arrays (DuckDB/Parquet handle `LIST<BIGINT>` natively).
4. **Hierarchies are first-class tables**: location, project, fund, gift, grant, appropriation, spend/revenue category, allocation pool and business unit hierarchies. Organisations expose `superior_organization`, `organization_and_subordinates` and similar fields, which are pre-flattened closure sets.
5. **Effective dating is thin in this catalog.** Only 37 columns contain the word "effective", for example `effective_date` and `transaction_effective_moment`. The catalog shows the current state of each object, so history and versioning must be designed in.
6. **Currency**: 124 FK columns point to `currency`. Amounts are DECIMAL (962 columns, mostly `DECIMAL(26,6)` or `(18,3)`), and documents carry both transaction and reporting currency, for example `currency_for_reporting_transaction`.
7. **Header and line documents with splits**, for example `supplier_invoice_document` → `_line` → `_line_split`, `requisition_line_split`, `purchase_order_line_split` and `receipt_line_split`. A split spreads a line's amount across worktags.
8. **Security is assigned per table.** 466 domains such as `Process: Supplier Invoice - View` or `Set Up: Ledger and Book` are attached to tables (`finance_table_domains.csv`). `domain_summary.csv` shows which subareas each domain spans.

## Caveats
- **75% of Finance tables are stubs** (515 of 684). Key objects have no attributes in this catalog: business_asset, project, award, grant, accounting_adjustment_line, every custom_worktag_NN, fiscal_schedule and every tax table. Their structure has to come from the Workday SOAP/REST API docs (the `kb/apis` layer).
- **There are no journal or ledger-balance tables.** The catalog has no `journal_entry`, `journal_line`, `ledger` or balance table. GL postings are visible only as columns such as `customer_invoice_document.journal_entry`. There is also no `budget` or `budget_line` table, only `plan_entry_line`, `budget_amendment` and `position_budget`.
- Classification uses rules: table-name regexes first, then security-domain keywords, then manual overrides. Shared tables were also pulled in when 4 or more Finance tables reference them. Tables marked `low` (21) deserve a review, for example `account` (the bank account of a worker's payment election), `authority`, `pay_group`, `request*` and `disbursement_schedule`.
- **Student tables are excluded**, including student financials (student_charge, student_payment and so on), even though they settle through Finance settlement. **HR payroll tables are excluded** too (earning, deduction, payroll_result, tax authorities). Only payroll payments and settlement are kept.
- Some placements are judgement calls: payments (supplier_payment, intercompany_payment) sit in banking_settlement, `goods_delivery*` sits in inventory, fund/program/loan sit in worktags, and investor/investment_pool sit in projects_grants (endowments).
- The table descriptions in `finance_tables.csv` are generated from a template (business object, kind, subarea and counts). They are not Workday text. Column descriptions are Workday's own.
