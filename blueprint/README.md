# Blueprint: free-to-run, AI-native HR, Finance and PSA

This is the starting point for building a separate HR, Finance or PSA system on a database that costs nothing to run at small scale. It uses Workday's data model, business processes, APIs and security, mapped in this explorer, as **evidence of what a full system needs**. It copies the concepts, not Workday's physical shape, UI or branding.

Each area has its own detailed design (tabs below), written by a separate research thread from the catalog, Workday's API catalog, Workday docs and read-only looks at a Workday tenant (tenant values are kept out of everything published; see the publish boundary in the repository README). This page sets the rules they share.

## What the map shows

| | HR | Finance | PSA |
|---|---|---|---|
| Catalog tables in the area | ~400 | ~370 | ~65 (plus billing and revenue tables shared with Finance) |
| Business processes mapped | 40 | 163 | 40 |
| Proposed core tables (Postgres) | 35 | 30 | 41 |

Three findings drive the design:

1. **Most Workday tables are thin.** About 60-75% of tables in each area are lookups or stubs with an id and a name. A rebuild replaces hundreds of them with one reference-code table.
2. **A few hubs carry everything.** `worker` (referenced by 150 tables), `company` (124), `location`, `cost_center`, `customer`, `supplier` and `project` are the backbone. Get these right and everything else hangs off them.
3. **Configuration is the real product.** Business process definitions, security policies and posting rules live in the tenant, not in the data model. A free system has to make that configuration simple, versioned and readable by agents, or it won't be maintainable.

## One shared core, three modules

All three designs independently arrived at the same foundation. It is now published as **the shared core** (Core tab, `blueprint/core`, HR-001): person, org_unit with closure, company, currency, ref_code, employment and the bitemporal assignment, event_log, the outbox and processes as data, as versioned migrations with a demo organisation and tests. The three area schemas load on top of it, and CI fails if one redefines a core table. The rest of this table (dimension_value, role_assignment, audit_log) still lives in its area.

The foundation, as first sketched:

| Shared table | Replaces in Workday | Used by |
|---|---|---|
| `party` / `person` | Worker, pre-hire, candidate, customer contact, supplier contact as separate objects | HR, Finance (payees, customers, suppliers), PSA (resources) |
| `org_unit` + `org_closure` | 9 organization types (company, cost center, region, supervisory, ...) | All three: approvals route to roles on org units |
| `company`, `currency`, `fiscal_period` | Same | Finance and PSA directly, HR through cost allocation |
| `ref_code` | Hundreds of lookup tables | All three |
| `dimension_value` (+ rules) | Worktags (a 137-column block repeated on 90 tables) | Finance lines, PSA time and expenses, HR costing |
| `event_log` (append-only) + `outbox` | Business process event tables, `*_proposed` / `*_previous` columns, integrations | All three: current state is a projection of events |
| `approval_policy` / `bp_definition` (versioned) | Business process definitions and BP security policies configured in the tenant | All three |
| `role_assignment` + Postgres row-level security | ~1,000 security domains and dozens of security groups | All three |
| `audit_log` with `actor_type = human / agent` | Audit trails | All three |

Then each module adds its own tables: employment, assignment, compensation and time off for HR; ledger accounts, journals, documents and payments for Finance; projects, contracts, time entries, billing and revenue schedules for PSA. A worker's time entry on a project becomes a billable transaction in PSA and a journal line in Finance, all as events against the same core.

## AI-native design: what changes compared with Workday

| Workday | AI-native rebuild | Why it helps agents |
|---|---|---|
| Current-state rows with history in event tables | **Event log as the source of truth**, effective-dated projections, bitemporal where it matters (effective time and recorded time) | Agents can explain "what changed, when, and why" and replay or simulate changes safely |
| Business processes configured as steps, conditions and routing in the tenant | **Processes as data plus one small state machine** per document type; subprocesses become event handlers; every transition supports `dry_run` | An agent can propose a hire, invoice or project change, show its full effect, and stop at the human approval step |
| ~1,000 security domains and BP policies | **Policy as code**: ~10 roles with scopes (self, org subtree, company, all), sensitivity classes per table, enforced by Postgres row-level security | The same rules apply to people and agents. An agent acts with the requesting person's identity, never a superuser key |
| Thousands of SOAP operations (Get / Put / Submit / Import per object) | **~20-40 REST resources plus task-level MCP tools** (`draft_transaction`, `validate`, `explain`, `submit_for_approval`, `query_view`) | Small, intent-shaped tools with under ~30 inputs are far easier for an agent to use correctly than a 860 KB Hire schema |
| Reports (RaaS, WQL) | **Read-only SQL views**, plus Parquet + DuckDB for analytics (like this explorer) | Agents query the same governed views as people |
| Field descriptions in a separate catalog | **Metadata in the database**: every table and column has a description and sensitivity class (`COMMENT ON` + `field_sensitivity`) | Agents, humans and the API generator read one source; this explorer is built the same way |
| People keying, coding and matching | **Agents propose, humans approve exceptions**: invoice capture, coding suggestions, bank matching, staffing suggestions, timesheet checks | Humans spend time on judgement, not data entry |
| Search by exact name | **Embeddings** (pgvector) on documents, job profiles, skills, notes | Natural-language search and matching (people to projects, skills to roles) |

## Free stack

- **Database:** Postgres on Supabase Free (500 MB, pauses after a week idle) or Neon Free. Fully offline alternative: SQLite or DuckDB.
- **API:** PostgREST/Supabase auto-API with row-level security, plus a small worker for state machines, posting rules and the event outbox.
- **App and docs:** Vercel (Hobby is free for personal, non-commercial use; a team or commercial use needs Pro).
- **Agent access:** a read-only MCP server over the knowledge base first (tables, processes, APIs, security), then task-level write tools with `dry_run` and approval gates.

## Suggested order

1. Shared core (party, org_unit, company, ref_code, event_log, roles and RLS, audit).
2. Pick one module for a first slice. **PSA is the smallest closed loop**: project, assignment, time entry, billable transaction, invoice. It touches HR (people) and Finance (invoice, journal) only lightly.
3. Add the MCP server so agents can read the map and the new system's metadata.
4. Grow the other modules on the same core.

## Caveats

- Area grouping of catalog tables is heuristic. Business process and security mappings mix Workday documentation, general knowledge and the names of Workday-delivered BP types; security group assignments read from a tenant are not published. Each row carries a `source`.
- The catalog has no journal, ledger or balance tables. The Finance GL design comes from docs and APIs.
- Free tiers change; check limits before going live.
