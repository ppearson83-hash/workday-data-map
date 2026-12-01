# Finance knowledge base - shared conventions
Goal: blueprint for a free-to-run, AI-native Finance system, derived from Workday Financials.
Chain to capture: data object -> business process -> API (web service op) -> security domain/group.
Follows KB contract v1.0 (workday-data-map kb/kb-contract.md); multi-value cells use ' | '. Values that are not catalog tables live in object_id / to_object / api_objects / *_api_only columns, never in key columns.
IDs to use everywhere (join keys between files):
  table ids = catalog snake_case table name (e.g. supplier_invoice_line)
  bp ids    = snake_case of Workday BP name (e.g. supplier_invoice_event), registered in kb/bp_registry.csv (aliases in kb/bp_aliases.csv, source_kb=finance)
  op ids    = <Service>.<Operation> resolving to data/apis.parquet (e.g. Financial_Management.Submit_Accounting_Journal); REST method/path in http_method / rest_path
  domain ids= exact Workday security domain name (e.g. "Process: Supplier Invoice - View")
Subdomains: company_org, gl_accounting, worktags, ap_suppliers, ar_customers, banking_settlement, assets, budgets, expenses,
  procurement, inventory, projects_grants, tax, payroll_accounting, shared (+ platform areas on operations only).
Scope column: finance_core | shared_context (worker, location, currency...) | psa_owned (billing, revenue recognition, customer contracts, projects: design these in psa-kb).
Every row carries source = catalog | workday_docs | public_api_directory | tenant | inferred.
Tables flagged table_in_catalog=false (e.g. journal_entry, ledger) exist only as API/doc objects; the catalog has no GL journal or balance tables.
Tenant data (tenant/, tenant_* columns) comes from read-only reports in the demo tenant odpimpl/zjgldxrbhk_extdev; group lists there are truncated after ~5 names per domain.
/mnt/project-files is a network mount: write only in your own subfolder, re-read files ~10s after writing.
