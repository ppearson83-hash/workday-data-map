# Finance knowledge base (Workday Financials -> free, AI-native Finance)

Built 2026-12-01 from the Core Workday Catalog export, doc.workday.com (incl. Workday Education course manuals), Workday's operation list (tool catalog metadata + public WSDL mirrors), and read-only security reports in the demo tenant. Conforms to KB contract v1.0 (`kb/kb-contract.md` in workday-data-map): `python3 -m kb.validate` exits 0. Start with `kb_manifest.json`.

## Start here
| File | What it is |
|---|---|
| `kb_manifest.json` | Generated manifest: every file, rows, hash, primary key, key columns |
| `finance_chain.csv` | Joined chain: table -> business process -> operation -> table domains + BP initiators (docs) and tenant initiating/approval groups (2,156 rows) |
| `index.json` | File list, join keys, counts |
| `ai_native_design.md` | What to keep from Workday, what to replace, and the minimal free stack |
| `data_model/` | 684 tables (585 finance_core, 74 shared, 25 psa_owned), 14,180 columns, 11,625 relationships, `entities.json` (core per subdomain), `data_model.md` (patterns + mermaid ER), `postgres_schema.sql` (free core schema, ~30 tables) |
| `business_processes/` | 176 BPs/tasks (from docs and the tenant; ids registered in `kb/bp_registry.csv`), BP -> table map, `lifecycle.md` (how BPs work + procure-to-pay, order-to-cash, record-to-report, expense, asset chains) |
| `apis/` | 1,395 operations that resolve to the API catalog (1,306 SOAP, 89 REST, method/path in `http_method`/`rest_path`), 184 more in `operations_unresolved.csv` (legacy or not in the catalog), op -> table map, `apis.md` (naming patterns, ISU security, essential ops per subdomain, AI-native API notes) |
| `security/` | 1,008 domains (catalog + tenant), table -> domain map (table and column level), BP security (docs + tenant), security groups |
| `tenant/` | Raw tenant reads: 3,628 domain permission rows over 640 domains, 124 BP policies, 318 BP policy steps, 153 security groups, how to repeat |
| `scripts/` | Generators (`classify_finance.py`, `build_finance_kb.py`, `build_bp_kb.py`, `build_apis.py`, then `assemble_finance_kb.py` and `conform_contract.py`) |

## Finance spine
- Record-to-report: company -> ledger_account / account set -> (operational documents via account posting rules) -> journal -> period close -> consolidation. Journals are API-only (`Financial_Management.Submit_Accounting_Journal`, `Get_Journals`).
- Procure-to-pay: supplier -> requisition -> purchase_order -> receipt -> supplier_invoice_document (+ match) -> settlement run -> payment -> bank reconciliation.
- Cash and bank: bank_account, bank_statement_line, ad hoc bank transaction, bank account transfer, settlement_run, payment_*.
- AR cash application: customer -> customer_invoice_document -> customer_payment_application / overpayment / refund / write-off (billing and revenue recognition are psa_owned).
- Budgets: plan_structure / plan_entry_line / budget_amendment / position_budget (budget header itself is a stub or API-only).
- Expenses: spend authorization -> expense_report -> credit card transactions -> settlement.

## Key findings
1. The catalog is structure without the ledger: no journal, ledger or balance tables, and 515 of 684 Finance tables (75%) are id-only stubs (business_asset, project, award, fiscal_schedule, all tax tables). Those structures come from the API layer.
2. Worktags are a 137-column block repeated on 90 tables (4,023 FK edges) and 1,046 polymorphic `*_as_worktag` columns. A new system should store dimensions as rows or JSON, validated by rules.
3. Approvals route to roles derived from the transaction (Cost Center Manager, Fund Manager, Project Manager, Management Chain), so a rebuild needs org hierarchies with role assignments, not named approvers.
4. Some tenant security is row-level by one attribute (bank account, spend category, reconciliation type), which maps straight to Postgres row-level security.
5. Every BP can be started by web service and integration groups hold Get/Put; agents should get their own scoped service accounts the same way.

## Known gaps
- BP definitions (step order, conditions, approval chains) were not opened in the tenant; only BP security policies were read.
- Security domain per SOAP operation is mostly a pattern-based hint (`security_domain_hint`); REST has real "Secured by" for 46 endpoints.
- Op -> table mapping hits a catalog table for ~31% of operations (many API objects have no catalog table).
- Tenant: Projects, Grants, Revenue and Asset Tracking areas not queried; setup objects (companies, ledgers, worktag types) not captured.
