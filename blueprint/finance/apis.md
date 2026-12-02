# Workday Financials APIs: knowledge base

Files in this folder:
- `web_service_operations.csv` / `.json`: 1,347 SOAP operations across 8 services. Columns: service, version, operation, operation_type, business_object, bp_triggered, bp_basis (stated/inferred), subarea, read_only, description (paraphrased), security_domain (only where Workday text says so), security_domain_hint (derived from the naming pattern, so check it), evidence, source_url.
- `rest_endpoints.csv`: 256 REST endpoints from 18 finance and platform REST services. Columns: api, version, method, path, resource, subarea, description, secured_by, source_url.

## Sources and how sure we are
| Source | Used for | Notes |
|---|---|---|
| Workday API catalog behind the connected Workday MCP (2026 tenant build, 4,571 tools) | Current operation list and descriptions for every SOAP service | Main source. Every operation tagged `mcp_catalog_2026` exists today. It gives no WWS version number. |
| Resource_Management WSDL v45.2 (public GitHub mirror) | Version check and descriptions for 346 RM operations | Tagged `wsdl_v45.2`. |
| Generated C# clients from WWS v29 WSDLs (AnmolPanchal/Workday.WebServices) | Older operation names | 37 operations appear only here (`version = v29 legacy`). They are probably renamed or retired. |
| Workday REST service manifest `services2026.30.json`, as copied in polymetrics-ai/cli | Every REST method and path | 907 endpoints in total. 256 of them are finance or platform related. |
| Ballerina OpenAPI connectors (generated from Workday's OpenAPI) | REST descriptions and "Secured by" domains for accountsPayable, customerAccounts, expense and common | 46 endpoints have a stated domain. |
| community.workday.com (`productionapi/`, `restapi/`) | Canonical `source_url` | **Blocked:** robots disallow it and the egress proxy refuses it. The URLs follow Workday's pattern but were not fetched. |

## Services and operation counts per subarea (SOAP)
| Service | Total | Main subareas (count) |
|---|---|---|
| Financial_Management | 418 | gl_accounting 189, tax 71, worktags 45, projects_grants 27, banking 20, ar 18, company_org 16, budgets 13, procurement 7, assets 6, ap 4 |
| Resource_Management | 364 | procurement 138, ap_suppliers 68, expenses 53, projects_grants 41, assets 39, company_org 6, worktags 4 |
| Revenue_Management | 298 | ar_customers 187, projects_grants (awards/grants) 66, banking 14, ap 9, procurement 8 |
| Cash_Management | 106 | banking_settlement 88, projects_grants (donor/investment pools) 16 |
| Inventory | 86 | inventory 86 |
| Settlement_Services | 39 | banking_settlement 39 (settlement runs, payments, returns, escheatment, direct-debit mandates) |
| Integrations | 34 | integration_platform (Launch_Integration, Launch_EIB, Get_Event_Detail, Get/Put_References, BP approve/deny/cancel/rescind) |
| Professional_Services_Automation | 2 | expenses |

Totals by operation type: Get 594, Put 476, Submit 135, Import 53, Cancel 47, Other 28, BP actions 6, Delete 4, Correct 2, Launch 2.
Workday has no separate "Budgets" or "Assets" SOAP service. Budget operations sit in Financial_Management. Business assets and projects sit in Resource_Management. Awards and grants sit in Revenue_Management.

## Naming patterns (SOAP, `urn:com.workday/bsvc`)
- **Get_X**: read. `Request_References` fetches specific instances by ID. `Request_Criteria` filters, for example by company or date range. `Response_Filter` handles paging and time travel (`As_Of_Effective_Date`, `As_Of_Entry_DateTime`, `Page`, `Count`, max 999). `Response_Group` switches parts of the response on or off (`Include_Reference`, `Include_Attachment_Data`, ...).
- **Put_X**: upsert of master or setup data, with no business process. The `Add_Only` flag stops it overwriting. The response returns the reference.
- **Submit_X**: creates or updates a transaction and starts its business process (BP), for example Submit_Supplier_Invoice → *Supplier Invoice*, Submit_Customer_Invoice → *Customer Invoice Event*, Submit_Accounting_Journal → *Accounting Journals*. It usually carries `Business_Process_Parameters` (`Auto_Complete`, `Comment_Data`) and a `Submit` flag (false = save as draft).
- **Import_X / Bulk_Import_X**: high-volume variants of Submit or Put that run asynchronously as a background process. Track them with Integrations `Get_Import_Processes` and `Get_Import_Process_Messages`.
- **Cancel_X / Correct_X / Close_X**: change the lifecycle of an existing transaction. Generic BP control (approve, deny, rescind, send back, reassign) lives in Integrations.
- **References**: every object is identified by a `WID` (32-hex Workday ID) or by `ID type="<Reference_ID_Type>"`, for example `Supplier_ID`, `Company_Reference_ID`, `Ledger_Account_ID`, `Spend_Category_ID`, `Cost_Center_Reference_ID`. Integration IDs (`Integration_ID_Data`, sourced from an Integration System) let an external system keep its own keys. `Get_References` and `Put_Reference` let you list or rename Reference IDs.
- **Worktags**: financial dimensions (Cost Center, Fund, Grant, Project, Region, custom). On transactions they appear as a `Worktags_Reference` list, so a line can be tagged with any dimension without a schema change.
- **Generic pattern**: "Get_Workday_Account"-style operations (HR service) and Get_Event_Detail and Get_References (Integrations) work across every functional area.

## Authentication and security
- **SOAP**: `https://<host>/ccx/service/<tenant>/<Service>/v<NN.N>`, secured with WS-Security UsernameToken (`user@tenant` + password) or x509. The version is in the URL, and old versions stay supported for about 3 years.
- **REST**: `https://<host>/ccx/api/<service>/v<N>/<tenant>/...`. OAuth 2.0 through a registered API Client. For integrations this means an API Client for Integrations with a non-expiring refresh token tied to an ISU. Scopes are functional areas, for example "Supplier Accounts", "Expenses" or "Customer Accounts".
- **ISU (Integration System User)**: a non-human account added to an *Integration System Security Group* (unconstrained or constrained by organisation). It inherits nothing by default:
  - *Domain security policies* grant Get (view) and Put (modify) on domains such as `Process: Supplier Invoice - Request` or `View: Supplier Invoice Request`. The REST "Secured by" lines in `rest_endpoints.csv` are real examples.
  - *Business process security policies* grant who can initiate, approve or cancel each BP that a Submit_ starts.
  - Activate pending security policy changes, and set the ISU's password policy (no expiry, UI sessions disabled).
- Workday web service docs list "Secured by" domains for each operation. Those pages could not be reached here, so the SOAP `security_domain` column holds only the 4 domains stated in descriptions. `security_domain_hint` gives the conventional Process / Set Up / View domain family to check in a tenant.

## Essential operations for a migration or sync, per subarea
| Subarea | Master/setup (load first) | Transactions | Read back / reconcile |
|---|---|---|---|
| company_org | Put_Company_Organization, Put_Company_Accounting_Details, Put_Company_Hierarchy (Core Implementation svc), Put_Business_Entity_Contact | (none) | Get_Company_Organizations, Get_Company_Accounting_Details |
| worktags | Put_Cost_Center, Put_Fund, Put_Fund_Hierarchy, Put_Custom_Worktag, Put_Program_Hierarchy | (none) | Get_Cost_Centers, Get_Regions, Get_Default_Values_for_Worktags, REST POST /worktag/v1/validateWorktags |
| gl_accounting | Put_Account_Set (ledger accounts are loaded *inside* account sets; there is no Put_Ledger_Account), Put_Ledger_Account_Summary, Put_Account_Posting_Rule_Set, Put_Fiscal_Year, Put_Ledger, Put_Ledger_Year_and_Ledger_Periods, Put_Currency_Conversion_Rates | Submit_Accounting_Journal / Import_Accounting_Journal | Get_Journals, Get_Account_Sets, Get_Ledgers, Get_Fiscal_Years, Get_Currency_Conversion_Rates |
| ap_suppliers | Put_Supplier / Submit_Supplier, Put_Supplier_Category, Put_Payment_Term | Submit_Supplier_Invoice (or Import_), Submit_Supplier_Invoice_Adjustment, REST /accountsPayable/v1/supplierInvoiceRequests | Get_Suppliers, Get_Supplier_Invoices |
| procurement | Put_Resource_Category (Spend Category), Put_Purchase_Item, Put_Internal_Catalog, Import_Catalog_Load | Submit_Requisition, Submit_Purchase_Order, Submit_Receipt, Submit_Supplier_Contract | Get_Purchase_Orders, Get_Receipts; REST /procurement/v5/* |
| expenses | Put_Expense_Item, Put_Expense_Credit_Card, Import_Credit_Card_Transactions | Submit_Expense_Report, Submit_Spend_Authorization; REST /expense/v1/reports/{ID}/submit | Get_Expense_Reports |
| ar_customers | Put_Customer / Submit_Customer, Put_Revenue_Category, Put_Payment_Term | Submit_Customer_Invoice (Import_ for volume), Put_Customer_Payment, Submit_Customer_Contract, Submit_Billing_Schedule, Submit_Revenue_Recognition_Schedule | Get_Customers, Get_Customer_Invoices, Get_Customer_Payments, REST /customerAccounts/v1/* |
| banking_settlement | Put_Financial_Institution, Put_Bank_Account / Submit_Bank_Account, Put_Payment_Type, Put_Payment_Integration | Submit_Ad_Hoc_Payment, Submit_Bank_Account_Transfer, Import_Bank_Statement, Submit_Settlement_Run | Get_Payments, Get_Bank_Statements, Get_Settlement_Runs |
| assets | Put_Asset_Book_Rules, Put_Asset_Pooling_Rule, Update_Asset_Book_Configuration | Register_Asset (Bulk_Import_ for volume), Place_Asset_in_Service, Transfer_Asset, Dispose_Asset, Adjust_Asset_Cost | Get_Assets, Get_Asset_Book_Configurations |
| budgets | Put_Budget_Template, Put_Budget_Check_Options_Set | Import_Budget, Import_Budget_Amendment | Get_Budget_Structures, Get_Budget_Templates, REST POST /budgets/v1/runBudgetCheck |
| projects_grants | Submit_Project, Put_Basic_Project, Put_Grant, Put_Project_Plan | Submit_Award, Submit_Award_Amendment, Put_Ad_Hoc_Project_Transaction, REST /projects/v3/* | Get_Projects, Get_Awards |
| inventory | Put_Inventory_Storage_Location, Put_Item_Lot | Submit_Inventory_Adjustment / Move / Pick / Put-Away | Get_Inventory_Balance, Get_Inventory_Transactions |
| tax | Put_Transaction_Tax_Rate, Put_Transaction_Tax_Code, Put_Withholding_Tax_Code, Put_Company_Tax_Details | (handled on the invoice lines) | Get_Transaction_Tax_Codes, Get_Transaction_Tax_Rates, REST finTaxPublic electronicReportingRuns |
(All names were checked against the CSV. Load in dependency order: org → worktags → COA/account sets → fiscal calendar → parties → open items (AP/AR) → opening balances as journals.)

## AI-native API design notes (for the new, free-to-run Finance system)
1. **Resource-oriented core, not verb-per-object.** Instead of more than 1,300 SOAP verbs, use about 40 resources (`/companies`, `/accounts`, `/dimensions`, `/parties`, `/invoices`, `/payments`, `/journal-entries`, `/bank-transactions`, `/assets`, `/budgets`) with standard `GET/POST/PATCH`. Use JSON Schema or OpenAPI 3.1 as the single source of truth. Put a GraphQL read layer, or PostgREST over Postgres (free), on top for joins across objects.
2. **Business processes as explicit state machines.** A `Submit_*` becomes `POST /invoices` (draft) followed by `POST /invoices/{id}:submit`. The workflow state (`draft → submitted → approved → posted → paid`) is a field, and allowed transitions are published through `GET /invoices/{id}/actions`. Agents can then discover what to do next.
3. **Event stream as the integration contract.** Every state change emits a CloudEvent (`invoice.approved`, `journal.posted`) to an append-only outbox table, delivered through webhooks or SSE. This replaces polling Get_* with `As_Of_Entry_DateTime`. Postgres LISTEN/NOTIFY or a free NATS server is enough.
4. **Effective dating and bitemporality built in.** Each master record has `valid_from/valid_to` (business time) and `recorded_at` (system time). Query with `?as_of=` and `?known_at=`, which matches Workday's Effective vs Entry moments. Posted ledger entries are immutable, and corrections are reversing entries.
5. **Idempotency and external IDs.** Every write takes an `Idempotency-Key`. Each resource also accepts `external_ids: {system: id}`, which replaces Integration IDs, so syncs are safe to retry. Use UUIDv7 for ordering, with natural keys (`account_code`) as unique secondary keys.
6. **Dimensions as data.** Store worktags as a typed key-value set on each line (`dimensions: {cost_center: "CC100", fund: "F01"}`), validated against dimension rules in a table, not in code. That gives one `validate` endpoint (the equivalent of `/worktag/v1/validateWorktags`).
7. **Policy-based security, readable by agents.** Replace the domain and BP-policy matrix with roles and attribute policies (for example Postgres RLS, or OPA/Cedar). Expose `GET /me/permissions?resource=invoice&action=approve`. Agents act as service principals with scoped, short-lived tokens. Segregation of duties is checked at transition time, and every action is audited with `actor_type=agent|human`.
8. **MCP tools for agents.** Generate MCP tools from the OpenAPI spec, but keep them task-shaped and few: `search_records`, `get_record`, `draft_transaction`, `validate_transaction`, `submit_for_approval`, `explain_balance`, `run_report(sql_view)`. Every write tool supports `dry_run=true`, which returns the journal impact and the policy checks, and it needs a human approval token above set thresholds.
9. **Reporting via SQL views, not report-as-a-service.** Publish read-only SQL views (`v_trial_balance`, `v_ap_aging`) for agents and BI tools (Metabase or DuckDB, both free). This replaces RaaS and WQL.
10. **Bulk import endpoints** (`POST /imports` with NDJSON, returning a job with per-row errors) replace the Import_/Bulk_Import_ and EIB patterns.

## Gaps
- The per-operation "Secured by" domains on Workday's SOAP HTML pages could not be fetched (blocked). The REST domains are partial (46 of 256).
- The exact WWS version for each operation is known only for Resource_Management (v45.2). For the other services, the catalog shows what exists in a 2026 tenant.
- REST descriptions for procurement, projects and revenue are generated from method and path, because no public spec text was reachable.
- Request and response fields of every operation in the essential-operations table (FIN-017) are in `kb/snapshot/finance/apis/op_fields.csv`, read from the published v45.2 service schemas, and `op_field_map.csv` maps them to the columns of `schema.sql`.
