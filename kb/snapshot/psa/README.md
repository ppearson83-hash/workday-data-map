# PSA knowledge base (Workday -> free, AI-native PSA)

Built 2026-12-01 from the Core Workday Catalog export, doc.workday.com, and Workday's own operation list (read-only metadata). Every row carries a `source` (catalog / workday_docs / public_api_directory / inferred).

## Start here
| File | What it is |
|---|---|
| `psa_chain.csv` | The joined chain: table -> business process -> web service op -> security domains + BP initiators/approvers (349 rows) |
| `index.json` | File list, join keys, counts (machine-readable entry point for the explorer) |
| `bp_aliases.csv` | Maps the slightly different BP ids used by the API and security parts to the canonical list |
| `data_model/` | 143 tables, 4,630 columns, 3,128 relationships, `entities.json`, `data_model.md` (chains + mermaid ER), `postgres_schema.sql` (41-table free schema) |
| `business_processes/` | 36 BPs/tasks/jobs, 276 BP->table links, `lifecycle.md` (quote-to-cash, staff-to-bill), `ai_native_notes.md` |
| `apis/` | 223 ops (214 verified), 489 op->table links, `apis.md`, `api_design_ai_native.md` (REST + events + 19 agent tools) |
| `security/` | 418 domains (90 PSA), table->domain map, BP security, 28 group types, `security.md` (8-role RBAC + RLS model) |
| `source/` | Flattened catalog (`psa_catalog.csv` subset, `full_catalog_flat.csv`) |
| `scripts/` | Generators used to build the above |

## The PSA spine (how Workday hangs together)
- Sell: opportunity -> customer_contract -> customer_contract_line (rate sheet / fixed fee / milestones)
- Plan: project -> project_plan_phase -> project_plan_task; budgets via plan_structure/plan_entry_line
- Staff: project_role + unnamed_resource -> Project Resource Request -> assignment; project_resource_plan, resource_forecast_line
- Do: time_block (Enter Time), expense lines, ad_hoc_project_transaction
- Bill: two paths that meet in customer_invoice_line. Fixed/milestone: contract line -> billing_schedule -> billing_installment. T&M: time/expense/ad hoc -> **billing_line** (the hub) -> invoice proposal
- Recognise: revenue_recognition_schedule -> revenue_recognition_installment (same template/schedule/installment pattern as billing)

## Key findings
1. The catalog is structure, not content: `project` has only ids (no name/status/dates), `time_block` has no worker/project link, 63 tables are id-only stubs. Header fields must come from APIs/reports.
2. `billing_line` is where all billable activity meets; a free system should have one `billable_transaction` table.
3. Billing and revenue use the same template -> schedule -> installment -> approve engine; build one generic schedule engine.
4. Several brief names are not real Workday names (no "Project Event": it is Create/Edit Project via `Submit_Project`; roles are `Put_Project_Worker_Role`; contracts are `Submit_Customer_Contract`).
5. No bulk read API for billable transactions, invoice proposals, utilisation or budget-vs-actual: these need RaaS reports or Data Lake.
6. Security: project roles are assigned on project/project hierarchy, but time is secured by worker/org; PM approval of time comes from routing, not domain access.
7. Missing from the catalog entirely: time sheet, rate sheet lines, project actuals ledger, skills/capacity, payments.

## AI-native design (recommended for the free system)
- **Data**: ~40 lean Postgres tables (Supabase free tier or DuckDB for local), `attributes jsonb` instead of 200-column tables, one `ai_embedding` side table (pgvector) for semantic search over projects, roles, people, contracts.
- **Writes as commands + events**: every change is a command (with dry-run and idempotency key) that appends to `event_log`; approval is a status on the record plus an `approval_task`, not a separate BP engine.
- **Agents draft, humans approve exceptions**: natural-language time entry, staffing suggestions ranked by skills/availability, auto-drafted invoices from unbilled work, contract creation from uploaded documents, margin/forecast alerts.
- **MCP tool surface** (see `apis/api_design_ai_native.md`): e.g. `log_time`, `propose_staffing`, `draft_invoice`, each mapped back to Workday ops for migration.
- **Security**: 8 roles (consultant, project_manager, resource_manager, billing_specialist, revenue_accountant, finance_admin, customer_portal, ai_agent) with row-level security on project/org/customer membership; agents act on behalf of a named person, get the intersection of permissions, can only create drafts, and every action is audited.

## Confidence
Catalog-derived facts are authoritative. Op names: 214/223 verified. BP names verified against docs; most step flows and security group assignments are inferred and should be checked in the demo tenant.
