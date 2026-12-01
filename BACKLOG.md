# Backlog

Iteration 1, generated 2026-12-01 by `backlog/build_backlog.py`. Do not edit by hand: edit `backlog/areas/<area>.json` and rerun. How the loop works: [backlog/OPERATING_MODEL.md](backlog/OPERATING_MODEL.md).

121 items from 120 persona wishes (8 personas, 8 product areas). Status values: proposed, picked, in_progress, done, parked.

## Suggested first picks

The orchestrator's pick across all areas: MAP-001, MAP-002, AI-001, SEC-001, SEC-002.

## Do next (P0)

| Id | Item | Area | Value | Effort | Personas | Status |
|---|---|---|---|---|---|---|
| ASM-003 | Enforce privacy controls for pay equity and special-category checks | Setup and operating model assessment | 5 | S | ciso, chro, employee | proposed |
| FIN-001 | Write the Finance knowledge base question set and contract | Finance system | 5 | S | ceo, cfo, caio, cio | proposed |
| FIN-002 | Produce the Finance coverage and gap inventory | Finance system | 5 | S | cfo, ceo, cio | proposed |
| FIN-004 | Publish the total cost of running model by headcount band | Finance system | 5 | S | ceo, cio, cfo, caio, chro | proposed |
| SEC-001 | Decide the one agent identity model: own agent principal, rights intersected with the requesting person | Security and trust | 5 | S | caio, ciso, ceo, employee, manager | proposed |
| SEC-002 | Decide the single autonomy policy: draft, rule-completed or human-only per command | Security and trust | 5 | S | caio, ceo, cfo, chro, ciso, manager, employee | proposed |
| SEC-003 | Prove no tenant data reaches the public explorer or knowledge bases | Security and trust | 5 | S | ciso, cio, ceo | proposed |
| AI-001 | Ship the read-only map MCP server v1 on Vercel with six intent tools | AI/agent platform and MCP | 5 | M | caio, cio, ceo, cfo, manager, ciso | done |
| AI-002 | Define the one write contract and a conformance test kit for every act tool | AI/agent platform and MCP | 5 | M | caio, ciso, cfo, chro, employee, manager | proposed |
| AI-003 | Build the golden-question eval set for the map and run it in CI | AI/agent platform and MCP | 5 | M | caio, cio, ceo | proposed |
| ASM-001 | Build a synthetic test tenant extract seeded with known findings | Setup and operating model assessment | 5 | M | cio, caio, chro | proposed |
| HR-001 | Publish the shared core schema: person, organisation, employment, event log and as-of queries | HR system | 5 | M | caio, ceo, chro, cio | proposed |
| HR-002 | Ship Hire and Change Job as events with a dry-run diff | HR system | 5 | M | chro, manager, ceo | proposed |
| HR-003 | Build the unified approvals inbox with dated delegation | HR system | 5 | M | caio, ceo, chro, employee, manager | proposed |
| INT-002 | Add ingest adapters for machine-readable specs and an AI ingest skill for PDFs | Integration build engine | 5 | M | cio, caio | proposed |
| MAP-001 | Make the pipeline reproducible: lock file, data manifest, assertion tests, CI | Data map and explorer | 5 | M | cio, caio | done |
| MAP-002 | Define one knowledge base manifest and join-key contract, with a validator for HR and PSA | Data map and explorer | 5 | M | caio, cio | done |
| MAP-003 | Publish a coverage and evidence scorecard per area (evidenced, inferred, stub) | Data map and explorer | 5 | M | ceo, cfo, chro, cio | proposed |
| PSA-001 | Stand up the PSA core schema slice with a seeded demo practice | PSA system | 5 | M | cio, ceo, cfo, manager | proposed |
| PSA-002 | Ship log_time and submit_timesheet: time entry from one sentence with a confirmable diff | PSA system | 5 | M | employee, manager, ceo | proposed |
| PSA-003 | Build the billable transaction hub with rating, explain_rate and get_unbilled | PSA system | 5 | M | cfo, ceo, manager | proposed |
| ASM-002 | Build the check engine: rules as SQL with tunable thresholds and evidence per finding (people-side packs first) | Setup and operating model assessment | 5 | L | chro, ceo, cfo, manager | proposed |
| INT-001 | Build the spec-to-integration engine core | Integration build engine | 5 | L | cio, caio, chro | in_progress |
| INT-003 | Validate JSON and XML output against the spec | Integration build engine | 4 | S | cio, ciso | proposed |
| MAP-017 | Make the HR and PSA knowledge bases conform to the contract | Data map and explorer | 4 | S | cio, caio | proposed |

## Decisions needed from the owner

- **Data map and explorer**: Do the HR and PSA knowledge bases move into this repo, and is that repo (and the live site) public or private? This decides MAP-011 and how strict the pre-publish leak check must be.
- **Data map and explorer**: Will you grant Workday tenant consent to read business process definitions and security policies (currently WORKDAY_CONSENT_REQUIRED)? Without it initiators, approvers and group-to-domain mappings stay 'inferred' on every scorecard.
- **Data map and explorer**: What is the baseline for 'covered': the whole Workday catalog, or only the modules a target 200 to 2,000 person organisation actually uses (and is Student formally out of scope)? This sets the denominator of the coverage scorecard.
- **AI/agent platform and MCP**: Should the map MCP server be open to anyone (anonymous with rate limits) or sign-in only from day one? This sets the hosting plan, since Vercel Hobby is non-commercial only.
- **AI/agent platform and MCP**: Which API and event style wins for all three modules: HR's POST /events with a type field, or PSA's resource REST with CloudEvents? The registry and write contract will follow that choice.
- **AI/agent platform and MCP**: What monthly model-spend ceiling should a 500-person organisation be designed for (including zero)? This sets default budgets, routing tiers and the cost calculator.
- **Security and trust**: Autonomy: do you accept the proposed line that deterministic rules (never a model) may auto-complete in-policy time entries and expenses with sampling and a kill switch, while pay, employment changes, bank details, customer invoices, revenue recognition, journals and payments are always decided by a named human? This overrules the PSA KB's auto-approved invoices and revenue.
- **Security and trust**: Agent identity: do you accept every agent as its own principal with rights intersected with the requesting person (PSA KB model, needs a token-minting step and custom claims in RLS) in place of simply forwarding the user's JWT (HR KB model, simpler but the agent is indistinguishable from the person in policy and cannot be scoped down or revoked on its own)?
- **Security and trust**: Production floor and jurisdiction: will you fund a paid tier with backups before any real personal data is loaded, and which privacy regime and data region do we design retention and erasure for first (UK GDPR / EU GDPR, UK or EU region)?
- **HR system**: Which organisation is the first real team for the phase 1 exit test (leave and job changes run in the system), and may we read its Workday tenant for the migration and reconciliation work? The HR knowledge base so far holds catalog metadata only (security_tenant_snapshot.json shows WORKDAY_CONSENT_REQUIRED).
- **HR system**: Which identity provider and which payroll provider do we build against first (Entra ID or Google; which payroll bureau file format)? HR-009 and HR-010 cannot be accepted without one named target each.
- **HR system**: Is the HR knowledge base schema (ai-native-design.md section 3: person, employment, org_unit with org_closure, event_log) the canonical shared core that PSA and Finance must adopt, or do you want a neutral merge with the PSA schema (41 tables in psa-kb/data_model/postgres_schema.sql) before HR-001 starts?
- **PSA system**: Auto-approval at launch: the PSA KB assumes in-policy time, expenses and small invoices complete on their own, the HR KB says approvals stay human. Should PSA ship draft-only first and switch on auto-completion per rule later, or is rule-based auto-approval of time part of the first release?
- **PSA system**: Revenue recognition scope: is ASC 606 / IFRS 15 recognition (PSA-008) in the first usable release, or do we ship time to invoice first and add revenue only once the Finance ledger exists to post to?
- **PSA system**: Migration evidence: may we read real PSA data from a Workday tenant (for example the impl tenant) to test PSA-015 and PSA-016, or must migration be proven on recorded or synthetic payloads only?
- **Finance system**: Scope of version 1: one legal entity in one currency, or multi-company with intercompany, consolidation and multi-currency from the start? This decides whether FIN-015 stays parked and how wide the FIN-005 schema must be, and which jurisdiction's tax (for example UK VAT) the first customer needs.
- **Finance system**: Is the new ledger the statutory system of record from day one, or does it first run beside an existing ledger (for example Xero) and export journals to it? This decides whether the first build slice is FIN-006 posting engine or a journal export, and how strict the close and audit items must be before go-live.
- **Finance system**: For the cost-of-running model (FIN-004): may we publish real Workday subscription and partner fee figures as the comparison, and should the cost of the people who operate the system be included? Without both, the model can only show hosting and model-call cost.
- **Setup and operating model assessment**: Will a customer or the demo tenant grant read-only consent so checks can be proven on real data, or do we prove everything on the synthetic extract first?
- **Setup and operating model assessment**: Is the assessment a separate product from the free HR, Finance and PSA system, or its front door?
- **Integration build engine**: Should the engine target Workday integrations as a product in its own right, or only serve migration onto the free system?

## Data map and explorer

The data map is the single governed, versioned source of truth for Workday tables, business processes, operations and security, where every fact says where it came from and how sure we are. The explorer and the datasets behind it let a non-technical leader see coverage, gaps and lifecycle chains, and give the MCP server and migration work one contract to read.

### MAP-001 Make the pipeline reproducible: lock file, data manifest, assertion tests, CI

P0 · value 5 · effort M · build · status done

**Problem.** pipeline/run.sh names three unpinned packages in a comment, build.py renames 15 columns by position, and the invariants in LESSONS.md (header on row 3, one PK per table, 1,250 tables, 4,571 operations) are untested prose. A rebuild after the next Workday release cannot be checked by anyone but its author.

**Outcome.** A pinned requirements lock file, data/manifest.json (source file hashes, export date, row counts per output, pipeline commit), a test suite asserting the LESSONS.md invariants, and a CI workflow that rebuilds and fails on drift.

**Acceptance criteria**

- [ ] In a fresh virtualenv, `pip install -r` the lock file then `pipeline/run.sh` completes with no other setup, and every package in the lock file has an exact version.
- [ ] data/manifest.json exists and lists a sha256 for both files in pipeline/source/ and a row count for each of the 5 Parquet files; counts match `select count(*)` run by the reviewer in DuckDB.
- [ ] The test command passes on the committed data and includes named tests for: exactly one PK per table, 1,250 tables, 3,362 operations in apis.parquet (4,571 in the Workday catalogue minus 1,209 in the Core Implementation Service and student segments, with the reconciliation asserted), every relationships.from_table exists in tables, Parquet and Arrow row counts equal.
- [ ] Deleting one row from pipeline/source/workday_api_operations.csv and rerunning makes the tests fail with a message naming the broken count.
- [ ] A CI workflow file is in the repo and its latest run on the default branch is green; a pull request that changes data/ without changing manifest.json is red.

Personas: cio, caio. From wishes: CIO-05, CAIO-11. Depends on: nothing. Evidence: pipeline/run.sh, pipeline/build.py (positional column rename, RULES/OVERRIDES), LESSONS.md invariants; repo has one commit, no tests, no CI

### MAP-002 Define one knowledge base manifest and join-key contract, with a validator for HR and PSA

P0 · value 5 · effort M · build · status done

**Problem.** hr-kb and psa-kb describe themselves differently: hr-kb/data/manifest.json uses prefixed ids (table:, bp:, op:<Title>), psa-kb/index.json uses bare table names and op_id as Service.Operation, and file names differ (web_services_hr.csv vs operations.csv). An agent or the MCP server cannot follow a chain across both without per-KB special cases.

**Outcome.** A written contract (kb-contract.md plus a JSON Schema for the manifest) fixing table_id, bp_id, op_id, domain_id formats, required per-file metadata and an alias table; a validator script that checks any KB against it; a conformance report for HR and PSA listing every violation. The Finance KB is built to this contract.

**Acceptance criteria**

- [ ] The contract file states one canonical format for each of table_id, bp_id, op_id, domain_id with two worked examples each taken from real HR and PSA rows.
- [ ] Running the validator against hr-kb and psa-kb exits non-zero or zero deterministically and writes a report listing each file, its declared keys, and the count of rows whose keys fail the format or do not resolve to data/tables.parquet or data/apis.parquet.
- [ ] A manifest in the contract format exists for both HR and PSA (generated, not hand-typed) and each declared row count matches the file when the reviewer counts lines.
- [ ] The validator has a test fixture KB with a deliberately broken join key, and the test shows the validator reporting it.
- [ ] The alias table maps every bp_id in psa-kb/bp_aliases.csv and every bp_type in hr-kb/data/business_processes_hr.csv to one canonical bp_id with no duplicates.

Personas: caio, cio. From wishes: CAIO-03, CIO-06, CIO-08. Depends on: MAP-001. Evidence: psa-kb/index.json (join_keys, counts), psa-kb/README_FOR_AGENTS.md, psa-kb/bp_aliases.csv; hr-kb/data/manifest.json (id_conventions), hr-kb/data/kb_sanity_report.json

### MAP-003 Publish a coverage and evidence scorecard per area (evidenced, inferred, stub)

P0 · value 5 · effort M · explore · status proposed

**Problem.** Nobody can see which parts of the blueprint rest on catalog fact and which on inference: 247 of 380 HR tables are stubs, no tenant security policy or BP definition has been read, and key finance objects are 3-column stubs or absent. CEO, CFO and CHRO all asked for this before they sign anything.

**Outcome.** A generated data/coverage.parquet (one row per table: area, column count, stub flag, has mapped API operation, in which KB, KB confidence) and an explorer Coverage view with per-area and per-sub-area totals, a drill-down table list, and a fixed banner stating what has not been read from a tenant.

**Acceptance criteria**

- [ ] data/coverage.parquet has exactly 1,250 rows and a stub flag whose definition (n_columns <= 3) is written in the README; the reviewer's own DuckDB count of stubs per area matches the numbers shown in the view.
- [ ] The Coverage view shows, for each of HR, Finance, PSA: tables, stub tables, tables with at least one mapped API operation, tables present in a KB; clicking a number lists the tables behind it.
- [ ] Filtering to Finance lists the 3-column stubs the CFO named (e.g. bank_statement, fiscal_year, ledger_period_status) flagged as stub, and shows 0 tables matching 'journal' with an explicit 'not in catalog' note.
- [ ] The view carries a visible statement that group-to-domain mappings and BP step flows are inferred and that no tenant policy has been read, linked to the KB file that says so.
- [ ] Finance rows show 'KB: not built' rather than blank, and the view still renders when the Finance KB is absent.

Personas: ceo, cfo, chro, cio. From wishes: CEO-08, CFO-01, CHRO-12. Depends on: MAP-001, finance: Finance knowledge base (later enrichment only). Evidence: data/tables.parquet (n_columns), data/apis.parquet (tables); hr-kb/docs/data-model.md (247 of 380 stubs, 45 low-confidence), hr-kb/data/all_tables_classification.csv (confidence), hr-kb/data/security_tenant_snapshot.json (WORKDAY_CONSENT_REQUIRED); psa-kb/README.md Confidence and key finding 7

### MAP-017 Make the HR and PSA knowledge bases conform to the contract

P0 · value 4 · effort S · build · status proposed

**Problem.** The validator from MAP-002 reports 16 errors in the HR knowledge base (business processes keyed by display name, operations written without a service) and 7 in PSA (REST operation ids and renamed SOAP operations that do not resolve). The HR operation list has no op_id column, so it cannot be checked at all. Finance conforms.

**Outcome.** All three knowledge bases pass the contract validator, so the MCP server and explorer can join them without alias files.

**Acceptance criteria**

- [ ] The validator reports 0 errors for hr-kb, psa-kb and the Finance knowledge base
- [ ] web_services_hr.csv has an op_id column that the validator checks
- [ ] Business process ids are fixed from kb/bp_aliases.csv, with the mapping committed
- [ ] CI fails if a knowledge base stops conforming

Personas: cio, caio. From wishes: CAIO-03, CIO-06. Depends on: MAP-002. Evidence: MAP-002 validator output (PR #4)

### MAP-004 Carry source and confidence on every published row

P1 · value 5 · effort M · build · status proposed

**Problem.** PSA rows carry a source column and op_confidence, HR rows carry confidence on some files, and the explorer Parquet carries neither, so a name-matched operation or a guessed approver group reads as fact. The MCP server can only return provenance that the data already holds.

**Outcome.** Every relationship-like dataset the explorer and KBs publish (apis-to-tables, table-to-BP, BP-to-op, domain-to-group) has `source` (catalog | workday_docs | public_api_directory | inferred | tenant) and `confidence` (high | medium | low) columns, enforced by the MAP-002 validator, and the explorer shows them as a badge.

**Acceptance criteria**

- [ ] The contract lists the allowed values for source and confidence, and the validator fails any contracted file with a null or unlisted value.
- [ ] `select source, confidence, count(*)` on each contracted file returns no null group; the reviewer runs this in the explorer SQL tab.
- [ ] Rows derived from the catalog export are tagged catalog; rows produced by pipeline/apis.py name matching are tagged inferred; no row is tagged tenant.
- [ ] In the explorer table detail, each API operation and each KB-derived link shows a visible source/confidence badge.

Personas: caio, cfo, cio, ceo. From wishes: CAIO-02, CFO-04, CIO-06, CIO-08, CEO-15. Depends on: MAP-002. Evidence: psa-kb/README_FOR_AGENTS.md source rule, psa_chain.csv op_confidence; hr-kb/data/crosswalk.csv (source, confidence, note columns); pipeline/apis.py

### MAP-007 Publish one chain dataset: table to business process to operation to security domain

P1 · value 5 · effort M · build · status proposed

**Problem.** The chain exists for PSA as psa_chain.csv (349 rows) and for HR as crosswalk.csv and graph edges in a different shape; the explorer holds no business process data at all. Every 'what does Change Job touch' question, in the explorer or over MCP, needs this one joined dataset.

**Outcome.** data/business_processes.parquet, data/bp_steps.parquet and data/chain.parquet built by the pipeline from the contracted KBs, covering the 40 HR and 36 PSA business processes with canonical ids, source and confidence, documented in README as the dataset the MCP trace tool reads.

**Acceptance criteria**

- [ ] chain.parquet has the columns table_id, bp_id, bp_access, op_id, domain_id, initiators, approvers, source, confidence, kb; every table_id resolves to tables.parquet (anti-join returns 0 rows).
- [ ] The PSA slice reproduces psa_chain.csv: 349 chain rows, 126 with an operation, matching psa-kb/index.json counts.
- [ ] Querying bp 'Change Job' in the explorer SQL tab returns its steps, at least one table, its launching operation and its security domains in one query pasted in the README.
- [ ] Initiator and approver values carry source = inferred, and no row carries source = tenant.
- [ ] The files are listed in data/manifest.json with row counts and are covered by the pipeline tests.

Personas: caio, cio, manager, ceo, chro. From wishes: CAIO-01, CIO-08, MGR-12, CEO-15, CHRO-11. Depends on: MAP-002, MAP-004, ai-platform: map MCP server (consumer). Evidence: psa-kb/psa_chain.csv, business_processes/bp_object_map.csv, security/bp_security.csv; hr-kb/data/business_processes_hr.json, bp_steps_hr.csv (40 BPs, 166 steps), crosswalk.csv, kb_graph_edges.csv

### MAP-009 Publish a migration field-coverage report: which target columns have no Workday source

P1 · value 5 · effort M · explore · status proposed

**Problem.** Target tables are mapped to Workday objects in prose, but nobody can see per column whether a web service operation, a custom report, a Data Lake table or nothing feeds it. PSA already found no bulk read API for billable transactions and that project is id-only in the catalog.

**Outcome.** A generated data/migration_coverage.parquet (target_table, target_column, workday source object, feed type: web_service | raas_report | data_lake | none, op_id, source, confidence) for the HR and PSA target schemas, and an explorer view with per-table percentages and a 'needs custom report' worklist.

**Acceptance criteria**

- [ ] Every column in psa-kb/data_model/postgres_schema.sql and every target table in hr-kb/data/target_schema_mapping.csv appears in the report exactly once (reviewer compares counts).
- [ ] Each row has a feed type from the fixed list; rows with feed type 'none' are listed in a separate worklist with a count per target table.
- [ ] The PSA gaps already documented (time sheet, rate sheet lines, billable transactions bulk read) appear as 'none' or 'raas_report', not as web_service.
- [ ] The explorer view shows percent of columns covered per target table and sorts worst first.
- [ ] Rows fed by a data_lake table use dl_eligible from columns.parquet and say so in the source column.

Personas: cio, ceo, chro. From wishes: CIO-03, CEO-07, CHRO-15. Depends on: MAP-005, MAP-002, hr: target schema, psa: target schema. Evidence: hr-kb/data/target_schema_mapping.csv; psa-kb/data_model/postgres_schema.sql, README.md key findings 1, 5, 7; data/columns.parquet (dl_eligible, dl_opted); data/apis.parquet (read_only)

### MAP-011 Bring the knowledge bases into version control beside the explorer

P1 · value 4 · effort S · build · status proposed

**Problem.** The HR and PSA KBs live on a network mount outside any repo, so changes have no history, no review and no diff, and the explorer pipeline cannot depend on them reproducibly.

**Outcome.** The KBs (data, docs, scripts, sources) committed under one versioned location with the MAP-002 manifest at each root, a CHANGELOG, and the pipeline reading them from the repo path; the validator runs in CI on every change.

**Acceptance criteria**

- [ ] hr-kb and psa-kb are present in version control with file hashes equal to the network-mount copies at the import commit (hash list committed).
- [ ] CI runs the MAP-002 validator on both KBs for every pull request touching them.
- [ ] The explorer pipeline builds chain and coverage data from the in-repo path with the network mount unmounted.
- [ ] The security tenant-data-leak check passes on the imported files before the first push to any public remote.

Personas: cio, caio. From wishes: CIO-06, CAIO-03, CAIO-11. Depends on: MAP-002, security: tenant-data-leak check before publish. Evidence: /mnt/project-files/hr-kb/ (data, docs, scripts, source), /mnt/project-files/psa-kb/ (index.json, scripts, source); hr-kb/data/security_tenant_snapshot.json

### MAP-005 Replace API-to-table name matching with a scored, sourced mapping and an unmapped worklist

P1 · value 4 · effort M · build · status proposed

**Problem.** pipeline/apis.py links an operation to a table by stripping the verb and singularising the object name; about 57% map and none carry a confidence or read/write direction. Migration estimates built on this cannot be audited.

**Outcome.** data/op_table_map.parquet with one row per operation-table link (op_id, table_name, access read|write, source, confidence, match_method), seeded from the curated psa-kb and hr-kb links and falling back to the scored name match, plus an explorer worklist of unmapped operations by segment.

**Acceptance criteria**

- [ ] Every one of the 3,362 in-scope operations appears either in op_table_map.parquet or in the unmapped worklist, and the two sets do not overlap (reviewer checks with an anti-join).
- [ ] All links present in psa-kb/apis/op_table_map.csv and hr-kb/data/bp_op_links.csv with status exact appear with source other than inferred and their original access value.
- [ ] A committed sample of 50 randomly chosen inferred links has a hand-checked correct/incorrect column and the measured precision is stated in the README.
- [ ] The explorer lists unmapped operations grouped by segment with counts that sum to the worklist total.

Personas: cio, caio. From wishes: CIO-04, CAIO-02. Depends on: MAP-002, MAP-004. Evidence: pipeline/apis.py match(); LESSONS.md '57% of operations map'; psa-kb/apis/op_table_map.csv; hr-kb/data/bp_op_links.csv (status, match_score)

### MAP-006 Reconcile the HR and PSA knowledge bases and report every disagreement

P1 · value 4 · effort M · research · status proposed

**Problem.** The two KBs were built separately over the same catalog and overlap on worker, organisation, time and security objects. Where they classify a table, name a BP or map a domain differently, the shared-core schema and the MCP will inherit the contradiction silently.

**Outcome.** A generated reconciliation report (CSV plus a short markdown summary) listing tables claimed by both KBs with their classifications, BP ids that differ only by alias, operations with conflicting table links or confidence, and domains with conflicting sensitivity or group mappings, each with a proposed resolution column left for a human.

**Acceptance criteria**

- [ ] The report is produced by a script in the repo from the two KBs, and rerunning it gives byte-identical output.
- [ ] It lists every table present in both hr-kb/data/hr_tables.csv and psa-kb/data_model/tables.csv with both classifications side by side; the reviewer can confirm the overlap count with a join.
- [ ] Each disagreement row has a type (table_area, bp_alias, op_link, domain_mapping), both values, and both source files.
- [ ] The summary states totals per type and names the five highest-impact conflicts by inbound link count.

Personas: caio, cio. From wishes: CAIO-03, CIO-06, CIO-01. Depends on: MAP-002. Evidence: hr-kb/data/all_tables_classification.csv, hr_tables.csv, security_domains_hr.csv (438 domains); psa-kb/data_model/tables.csv (143), security/domains.csv (418), bp_aliases.csv

### MAP-008 Add a business process and lifecycle view to the explorer

P1 · value 4 · effort M · explore · status proposed

**Problem.** The explorer shows tables, security and SQL only. A CHRO or manager cannot review hire-to-retire or 'what happens when I promote someone' without reading SQL or CSV files.

**Outcome.** A Processes tab: pick a lifecycle stage or business process and see its steps and subprocesses, the tables and fields it touches, the launching operation, who initiates and approves (flagged inferred), and the target table it maps to, with deep links to the table detail.

**Acceptance criteria**

- [ ] The Processes tab lists all 40 HR and 36 PSA business processes, grouped by lifecycle stage, with a search box.
- [ ] Opening Change Job shows its ordered steps, touched tables as links that open the existing table detail, the launching operation, and initiator/approver groups each marked 'inferred, not read from tenant'.
- [ ] Each process has a shareable URL that reopens the same process on reload.
- [ ] A Playwright test in CI opens the tab, selects one HR and one PSA process, and asserts steps and at least one table link render.

Personas: chro, manager, ceo, cfo. From wishes: CHRO-11, MGR-12, CEO-15, CFO-02. Depends on: MAP-007, MAP-013. Evidence: hr-kb/data/business_processes_hr.json, bp_steps_hr.csv, target_schema_mapping.csv, web_services_key_ops.json; psa-kb/business_processes/lifecycle.md; index.html (tabs: overview, tables, security, blueprint, sql)

### MAP-013 Refactor the explorer so new views plug in without touching the core

P1 · value 3 · effort S · build · status proposed

**Problem.** app.js is one 238-line module with views wired inline; coverage, process, migration and security-crosswalk views are all queued behind it and will collide if added ad hoc.

**Outcome.** A small view registry (one file per view, shared query helper and table renderer, URL hash routing) with the existing five tabs moved onto it unchanged in behaviour.

**Acceptance criteria**

- [ ] Each existing tab lives in its own file and registers through one documented function; adding a stub view requires changes in exactly one new file plus one registry line.
- [ ] Every tab and a selected table have a URL that restores the same state on reload.
- [ ] The five existing tabs show the same row counts before and after (screenshots or a Playwright assertion committed).
- [ ] No new runtime dependency is added (package manifest diff shows none).

Personas: cio. From wishes: CIO-05, CHRO-11. Depends on: nothing. Evidence: app.js (238 lines, single module), index.html sections v-overview, v-tables, v-security, v-blueprint, v-sql

### MAP-012 Add a security crosswalk view: Workday domain to target role, sensitivity class and policy

P2 · value 4 · effort M · explore · status proposed

**Problem.** The blueprint collapses about 1,072 Workday domains into nine roles and eight sensitivity classes, but reviewers cannot see the mapping line by line or find domains with no target. Employees want to check nothing about them becomes more visible.

**Outcome.** An explorer view where picking a domain or table shows its inferred sensitivity tag, target role and scope, the proposed policy text, an 'inferred, not read from tenant' flag, and a list of domains with no target mapping. Data-map builds the view; the mapping content comes from security.

**Acceptance criteria**

- [ ] Selecting any domain in the existing Security tab shows sensitivity class, target role(s) and source/confidence, or an explicit 'no target mapping' state.
- [ ] An 'unmapped domains' list exists and its count equals the anti-join of domains.parquet against the mapping file, which the reviewer can run in the SQL tab.
- [ ] Every sensitivity and role value shown carries the inferred flag unless its source is catalog.
- [ ] Searching 'Self-Service: Time Calendar' returns the domain, the tables it secures and which target roles can read them.

Personas: ciso, employee, cfo. From wishes: CISO-14, EMP-15, CFO-03. Depends on: MAP-004, security: sensitivity-class register, security: role and RLS model. Evidence: data/domains.parquet; hr-kb/data/security_domains_hr.csv, table_security_domains.csv, docs/security-model.md; psa-kb/security/domains.csv, table_domain_map.csv (1,023 rows)

### MAP-014 Diff two map versions and flag stale knowledge base facts on each Workday release

P2 · value 4 · effort M · build · status proposed

**Problem.** Nothing detects when a new catalog export or API operation list changes tables, columns or operations that the KBs cite, so counts and join keys rot between releases. The full scheduled-agent loop is too large to start with.

**Outcome.** First slice: a diff command that compares two data manifests/builds and writes added, removed and changed tables, columns, operations and domains, plus the KB rows that reference anything removed or renamed. A scheduled agent that opens a pull request with this diff is the follow-on.

**Acceptance criteria**

- [ ] Running the diff between the committed build and a fixture build with one table removed and one operation renamed reports exactly those two changes.
- [ ] The output lists every KB row (file, key) that references a removed or renamed id, using the MAP-002 join keys.
- [ ] The diff is written as a markdown file suitable for a pull request body and as machine-readable JSON.
- [ ] No KB or data file is modified by the command (git status clean after run).

Personas: caio, cio. From wishes: CAIO-11, CIO-08, CIO-05. Depends on: MAP-001, MAP-002, MAP-011, ai-platform: eval suite rerun on KB change, ai-platform: scheduled agent runtime. Evidence: pipeline/source/ (two exports), LESSONS.md Workday MCP paging notes; psa-kb/index.json generated date and counts; hr-kb/docs/web-services.md read date

### MAP-015 Add an order-to-cash and procure-to-pay lineage view

P2 · value 4 · effort L · explore · status proposed

**Problem.** A CFO cannot pick an invoice line and see the unbroken path back to its source and forward to payment and ledger. Quote-to-cash exists in the PSA chain; procure-to-pay exists only as raw catalog tables until the Finance KB lands.

**Outcome.** First slice: a lineage view for the PSA quote-to-cash chain (time_block to billable transaction to customer_invoice_line) drawn from chain and relationships data, showing business process, operation and domain at each hop, with procure-to-pay shown as 'awaiting Finance KB'.

**Acceptance criteria**

- [ ] Selecting customer_invoice_line shows upstream and downstream hops, each hop naming the FK column that joins it, taken from relationships.parquet.
- [ ] Each hop displays its business process, operation and security domains with source and confidence, or 'none known'.
- [ ] A hop with no FK evidence is drawn as a broken link and counted in a 'gaps in the audit trail' list.
- [ ] Procure-to-pay is listed with its raw tables and a clear 'not yet evidenced' label rather than omitted.

Personas: cfo, ceo. From wishes: CFO-02, CEO-03. Depends on: MAP-007, MAP-008, finance: Finance knowledge base (P2P and ledger chain). Evidence: psa-kb/psa_chain.csv, business_processes/lifecycle.md sections 2-4; data/relationships.parquet; psa-kb/source/full_catalog_flat.csv (requisition, purchase_order, receipt, supplier_invoice_document, supplier_payment, settlement_run)

### MAP-010 Self-host the explorer runtime and add a browser smoke test

P2 · value 3 · effort M · build · status proposed

**Problem.** app.js imports DuckDB-WASM from cdn.jsdelivr.net and DuckDB fetches its Parquet extension from extensions.duckdb.org; when either is blocked the page falls back to Arrow or fails, with only a console warning. There is no automated check that the live page loads.

**Outcome.** DuckDB-WASM bundle served from the site's own origin at a pinned version, a visible status chip showing Parquet or Arrow mode and the data manifest version, and a Playwright smoke test in CI that loads the page with all third-party hosts blocked.

**Acceptance criteria**

- [ ] With the browser network panel open on the deployed site, every request goes to the site's own origin (extension fetch excepted only if Parquet mode is kept, and then listed in README).
- [ ] With all third-party hosts blocked, the page loads, shows the column count, and the status chip reads 'Arrow fallback'.
- [ ] The CI smoke test blocks non-origin requests, loads the page, runs the default SQL query and asserts a non-empty result.
- [ ] The DuckDB-WASM version is pinned in one place and recorded in data/manifest.json.

Personas: cio, ciso. From wishes: CIO-07, CISO-15. Depends on: MAP-001, security: explorer CSP (can tighten to self once this lands). Evidence: app.js line 1 (jsdelivr import), init() Arrow fallback; LESSONS.md DuckDB section; vercel.json; data/columns.arrow 5.2 MB vs columns.parquet 0.44 MB

### MAP-016 Derive a dependency-ordered extraction plan from the map

P3 · value 3 · effort M · research · status proposed

**Problem.** A resumable Workday extraction kit is wanted but is XL and crosses areas. Its first input, which Get_* operations to call in which order for which target tables, can be derived from the map now and verified without tenant access.

**Outcome.** First slice only: data/extraction_plan.parquet listing read-only operations in dependency order (reference data, organisations, job profiles, positions, workers, then PSA contracts, projects, time), the tables each lands, and the FK reasons for the ordering. The runner that calls a tenant is not in this item.

**Acceptance criteria**

- [ ] Every operation in the plan has read_only = true in apis.parquet (reviewer checks with a join).
- [ ] For every pair of tables linked by a non-polymorphic FK in relationships.parquet where both are in the plan, the referenced table's operation is ordered first, or the exception is listed with a reason.
- [ ] The plan covers the operations named in hr-kb/docs/ai-native-design.md section 8 (Get_Workers, Get_Organizations, Get_Positions, Get_Job_Profiles).
- [ ] The item ships no code that connects to a Workday tenant.

Personas: cio, ceo. From wishes: CIO-02, CEO-07. Depends on: MAP-005, MAP-009, ai-platform: import_from_workday runner (owner to be confirmed). Evidence: hr-kb/docs/ai-native-design.md section 8; psa-kb/apis/api_design_ai_native.md (import_from_workday); data/apis.parquet (read_only), data/relationships.parquet


## AI/agent platform and MCP

Any agent or person can ask the map, and later the target system, a question and get a sourced, checkable answer through a small set of stable tools. Every agent write across HR, PSA and Finance goes through one registry and one write contract, is measured by evals and traces, and stays affordable and optional.

### AI-001 Ship the read-only map MCP server v1 on Vercel with six intent tools

P0 · value 5 · effort M · build · status done

**Problem.** Agents and people can only reach the map through the browser explorer or raw DuckDB SQL over 1,250 tables and 4,571 operations. Every later agent (schema drafting, migration, KB upkeep) needs a stable tool contract first.

**Outcome.** A hosted, read-only MCP endpoint over the published Parquet with find_object, describe_table, trace_chain, list_operations_for, who_can_see and compare_to_target_schema, each returning compact labelled rows with a source tag, a map version and cursor paging.

**Acceptance criteria**

- [ ] An MCP client connected to the deployed Vercel URL lists exactly the six documented tools and no tool that accepts free SQL or writes anything.
- [ ] trace_chain for 'Hire' and for 'Submit_Project' returns table -> business process -> operation -> security domain rows that match hr-kb/data/bp_op_links.csv and psa-kb/psa_chain.csv on a reviewer-chosen sample of 10 rows.
- [ ] Every returned row carries source (catalog | workday_docs | public_api_directory | inferred), a stable identifier and the map version; a row with no source fails the server's own test suite.
- [ ] No single response exceeds a documented size limit (for example 20 KB); a query matching more rows returns a cursor, and paging to the end yields the same row count as a direct DuckDB count over the Parquet.
- [ ] Responses label catalog description text as untrusted content, and a request for more than the documented rate limit receives an error, not data.

Personas: caio, cio, ceo, cfo, manager, ciso. From wishes: CAIO-01, CIO-08, CEO-15, MGR-12, CFO-04, CISO-13. Depends on: data-map: provenance and confidence columns on map rows, data-map: KB manifest and join-key contract, data-map: scored API-to-table mapping, security: lock-down review of the map MCP server (read-only proof, rate limits, auth tier). Evidence: README.md (data/*.parquet); psa-kb/psa_chain.csv (349 chain rows); hr-kb/data/bp_op_links.csv; LESSONS.md 'Workday MCP' (4,571 tools need limit 1500 to page)

### AI-002 Define the one write contract and a conformance test kit for every act tool

P0 · value 5 · effort M · build · status proposed

**Problem.** HR and PSA describe writes differently (POST /events?dry_run=true versus dry_run: true on each resource), so retries and parallel agents could double-hire, double-log time or issue two invoices. Three modules are about to implement writes separately.

**Outcome.** A written contract (dry-run returns diff, routing and warnings plus a token; submit needs that token and an idempotency key; response states requires_approval and the event id) with a reference implementation on PGlite and a conformance test kit any module's command must pass.

**Acceptance criteria**

- [ ] The contract document lists the request and response fields for dry-run and submit, with one worked example each for an HR command (hire), a PSA command (enter_time) and a Finance command (journal draft).
- [ ] Running the conformance kit against the reference command shows: submitting the same idempotency key twice creates one event and returns the same event id both times.
- [ ] Submit without a valid dry-run token, or with a token whose diff no longer matches current data, is rejected with a named error code and writes nothing (row counts unchanged before and after).
- [ ] A dry-run changes no table other than the dry-run token store, shown by a before/after checksum of the reference database in the kit's output.
- [ ] Every submit response contains requires_approval (true or false) and the actor fields (requesting person, via_agent); the kit fails a command that omits either.

Personas: caio, ciso, cfo, chro, employee, manager. From wishes: CAIO-06, CISO-05, CFO-13, CHRO-14, EMP-11, MGR-13. Depends on: security: autonomy policy (which commands may ever be requires_approval=false), security: agent identity and delegated tokens, security: database triggers rejecting agent actors on approve/post transitions, HR-001. Evidence: hr-kb/docs/ai-native-design.md sections 5 and 7.2 (draft, confirm, route); psa-kb/apis/api_design_ai_native.md section 3 ('every write supports dry_run: true and returns a diff + requires_approval', :batch idempotency key per row); psa-kb/security/security.md section 3

### AI-003 Build the golden-question eval set for the map and run it in CI

P0 · value 5 · effort M · build · status proposed

**Problem.** There is no way to tell whether a change to a tool description, the KB or the model made map answers better or worse. PSA has no evaluation at all and HR only names one as a roadmap exit criterion.

**Outcome.** A versioned set of at least 60 golden questions with expected tables, chains and operations, a runner that scores any MCP endpoint and model against it, and a published scorecard produced on every change to tools, prompts or KB data.

**Acceptance criteria**

- [ ] The repository contains at least 60 cases covering HR, PSA and the cross-module chain, each with a question, the expected object identifiers and the KB row that justifies the expectation.
- [ ] One command runs the suite against a given MCP URL and model and writes a scorecard file with per-case pass/fail, overall score, tool calls per question and token cost.
- [ ] Deliberately breaking one tool (for example renaming trace_chain's output field) lowers the score and fails the CI check on that pull request.
- [ ] At least 5 cases are negative cases built on names that are not real Workday names (for example 'Project Event'), and they pass only when the answer says the object does not exist.

Personas: caio, cio, ceo. From wishes: CAIO-08. Depends on: AI-001. Evidence: hr-kb/docs/ai-native-design.md section 7.6 ('keep an eval set ... run it in CI') and roadmap phase 2 exit criteria (>= 90% correct); psa-kb/README.md finding 4 (non-existent names); psa-kb/psa_chain.csv; hr-kb/data/web_services_key_ops.json

### AI-004 Stand up the single command registry that generates MCP tools, validators and docs

P1 · value 5 · effort L · build · status proposed

**Problem.** PSA lists 19 hand-specified tools and HR says tool schemas are generated from bp_definition.input_schema, but no generator exists. Hand-written schemas will drift from the API as soon as a process changes.

**Outcome.** One registry format shared by HR, PSA and Finance, plus a generator that emits the MCP tool definition, the request validator and the human documentation for each command, with a lint. First slice covers three commands, one per module.

**Acceptance criteria**

- [ ] Three registry entries (hire, enter_time, one Finance draft command) generate MCP tool definitions, JSON Schema validators and a documentation page with no hand-edited output files; regenerating produces a zero-line diff.
- [ ] The lint fails a command with more than 30 input fields, with no example, or with no declared approval behaviour, and the failure names the command and the rule.
- [ ] Changing one field in a registry entry changes the tool schema, the validator and the documentation in the same generated commit.
- [ ] Each generated tool passes the AI-002 conformance kit without any command-specific test code.

Personas: caio, cio. From wishes: CAIO-05, CIO-09. Depends on: AI-002, HR-001, hr: Hire/Change Job/Terminate event core, psa: time entry command, finance: journal draft command. Evidence: hr-kb/docs/ai-native-design.md section 7.1 (act-tool schemas generated from bp_definition.input_schema, under about 30 fields versus Workday's 860 KB Hire schema); psa-kb/apis/api_design_ai_native.md section 3 (19 tools, no generator)

### AI-008 Extend evals to act tools and text-to-SQL, and gate releases on the scorecard

P1 · value 5 · effort L · build · status proposed

**Problem.** Map questions are only one of the agent behaviours. Drafted writes and generated queries can be wrong in ways that cost money or leak rows, and nothing blocks a release when they regress.

**Outcome.** Scenario suites that score act tools on their dry-run diff and text-to-SQL on result sets over the seeded demo data, plus slots for security's red-team cases, with a release gate tied to a stated threshold.

**Acceptance criteria**

- [ ] At least 20 act-tool scenarios (for example 'promote X from 1 March') are scored by comparing the dry-run diff to an expected diff, with no model call needed to judge the result.
- [ ] At least 30 text-to-SQL cases run against the seeded demo company and compare result sets, not SQL text.
- [ ] A release with a score below the documented threshold, or with any failing case tagged scope-leak, cannot be merged (shown by a failing required check on a test pull request).
- [ ] Swapping the model in configuration and rerunning produces a side-by-side scorecard for both models.

Personas: caio, ciso, cfo, chro. From wishes: CAIO-08, CISO-12. Depends on: AI-003, AI-002, AI-014, AI-009, security: prompt-injection and exfiltration red-team cases. Evidence: hr-kb/docs/ai-native-design.md section 7.6 and roadmap phase 2 exit criteria ('no out-of-scope rows in red-team tests'); psa-kb has no eval mention

### AI-009 Answer plain-language questions with the query, definition and data date shown

P1 · value 5 · effort L · build · status proposed

**Problem.** People wait for custom reports or raise tickets for questions about their team, balance, projects or policy. An answer with no visible query cannot be trusted or checked.

**Outcome.** A question tool that runs text-to-SQL over the rpt views as the asking person, returns the figure with the SQL, the metric definition and the data date, cites policy paragraphs for policy questions and says plainly when the answer is out of scope. First slice: HR rpt views only.

**Acceptance criteria**

- [ ] Every answer shows the executed SQL, the names of the views used with their column comments, and the date of the newest row read.
- [ ] The same question asked as a manager and as an employee in the demo company returns different row sets consistent with their access, and the employee gets a stated 'I cannot see that' for another team's pay.
- [ ] A result with a group smaller than 5 people is suppressed and the answer says so.
- [ ] A saved question can be rerun and returns a result from the stored SQL without a model call.
- [ ] The answer rate on the AI-008 text-to-SQL cases is at or above the documented threshold.

Personas: ceo, manager, employee, chro, caio. From wishes: CEO-06, EMP-14, MGR-10, CHRO-10, CAIO-12. Depends on: AI-008, AI-010, AI-014, hr: people analytics rpt views, psa: utilisation and budget rpt views, security: RLS and run-as-user, security: sensitive-read logging. Evidence: hr-kb/docs/ai-native-design.md section 7.3 (rpt.headcount, rpt.movements, rpt.absence, rpt.comp_bands; n<5 suppression; POST /query) and 7.1 (ask_policy, run_report, explain_access); PSA KB has no rpt views (gap noted in MGR-10)

### AI-012 Publish a running-cost calculator by headcount band

P1 · value 4 · effort S · build · status proposed

**Problem.** 'Free' is not a number a CEO can take to a board. Hosting tiers, backups, model calls and operating effort all have real costs that vary with size.

**Outcome.** A small published calculator showing monthly cost at 200, 500, 1,000 and 2,000 people with every assumption editable and sourced, including model-call cost per process.

**Acceptance criteria**

- [ ] The calculator shows a total for each of the four headcount bands, split into hosting, backups, model calls and people to operate.
- [ ] Every input has a visible source and date (for example Supabase Pro $25/month, Vercel Pro $20 per seat, 20-40 workflow events per Hire) and can be changed by the reader.
- [ ] Model-call cost is computed from stated calls per process and tokens per call, and setting model use to zero shows the no-model cost.
- [ ] A field for the reader's own Workday subscription and partner fees produces a side-by-side difference; no Workday price is assumed by default.

Personas: ceo, cio, caio. From wishes: CEO-01. Depends on: nothing. Evidence: hr-kb/docs/ai-native-design.md section 2 'Cost cliffs' (Vercel Hobby non-commercial, Supabase Free no backups and pauses, 50k workflow events about 1,000 BP instances a month) and 'Sources (free tiers checked 1 Dec 2026)'

### AI-007 Add hybrid semantic search over the map as an MCP search tool

P1 · value 4 · effort M · build · status proposed

**Problem.** The explorer and MCP find objects by name only, so 'where is notice period held' or 'the Workday word for bench' fails unless you already know the object name.

**Outcome.** Embeddings for tables, column descriptions, business processes and operations, combined with keyword search and exposed as a search tool on the map MCP server, with the embedding model name and dimension stored beside each vector.

**Acceptance criteria**

- [ ] A fixed list of 30 plain-language queries with known target objects returns the target in the top 5 for at least 80% of them, and name-only search scores measurably lower on the same list.
- [ ] Each stored vector row records model name, dimension and build date; rebuilding with a second model adds rows without changing the table definition.
- [ ] The embedding build reads only the published map and KB files; a test asserts that no tenant data file and no field tagged special_category, bank or gov_id is in the embedding input list.
- [ ] The search tool returns the same row identifiers and source tags as AI-001's tools so results can be passed straight to describe_table or trace_chain.

Personas: caio, ceo, manager, employee, ciso. From wishes: CAIO-04, CISO-10, EMP-12. Depends on: AI-001, AI-003, security: sensitivity-class register, data-map: KB manifest and join-key contract. Evidence: hr-kb/docs/ai-native-design.md section 3 (doc_chunk.embedding vector(1536) hard-coded) and 7.4; data/columns.parquet description column; hr-kb/docs/security-model.md section 5.6

### AI-011 Trace every agent run and enforce model-cost budgets

P1 · value 4 · effort M · build · status proposed

**Problem.** The design covers hosting cost cliffs but not model spend, and nothing records which tools an agent called or whether its draft was accepted. A system sold as free to run could be quietly expensive.

**Outcome.** A trace per agent run keyed to the event log (person, agent, model and version, prompt and tool-schema version, tool calls with latency and row counts, tokens, cost, outcome) with per-tenant and per-user budgets that stop model calls when exceeded.

**Acceptance criteria**

- [ ] After one eval run, a query on the trace store returns one trace per case with every listed field populated and no null model or cost.
- [ ] Setting a budget below current spend makes the next model call return a named budget error while the same task remains completable through the non-model path.
- [ ] A report shows cost per accepted draft by process for the demo company, derived only from trace and event-log rows.
- [ ] A test asserts that prompt and response bodies containing fields tagged special_category are not written to the trace store.
- [ ] Model spend against budget is exposed as one number a hosting quota page can read.

Personas: caio, cio, ceo, ciso. From wishes: CAIO-09, CIO-14, CEO-01. Depends on: AI-002, AI-003, security: agent identity and delegated tokens, security: sensitivity-class register, security: hosting quota and health alerts. Evidence: hr-kb/docs/ai-native-design.md schema (event_log.via_agent, access_log(via_agent, purpose)), 'model calls should go through a gateway that logs prompts', section 2 'Cost cliffs'; psa-kb/apis/api_design_ai_native.md event envelope actor and causation_id

### AI-014 Seed a 500-person demo company that runs hire to first invoice

P1 · value 4 · effort L · build · status proposed

**Problem.** Nobody can judge the product without a six-month implementation, and evals, Q&A and the inbox have no shared, safe data to run against.

**Outcome.** A deterministic seed script producing a fictional 500-person organisation (org tree, open requisitions, projects, contracts, unbilled time) on PGlite or Supabase, with a scripted walk-through. First slice: shared core plus HR and PSA data, read-only; later slice adds runnable commands.

**Acceptance criteria**

- [ ] One command builds the demo database from empty in under 10 minutes, and running it twice with the same seed gives identical row counts and checksums.
- [ ] The data contains about 500 people in an org tree at least 4 levels deep, at least 5 open requisitions, 10 live projects with contracts and unbilled time entries.
- [ ] A script scans the seed for real-looking personal data patterns and tenant identifiers and reports none; all names come from a documented synthetic generator.
- [ ] The walk-through lists each step from hire to first invoice with the command or screen used, and a reviewer following it reaches an invoice draft without editing the database by hand (final slice).

Personas: ceo, caio, cio, manager. From wishes: CEO-14. Depends on: HR-001, hr: Hire/Change Job/Terminate event core, psa: staffing, time and invoice draft commands, security: no tenant data in public artefacts. Evidence: hr-kb/docs/ai-native-design.md section 2 (PGlite for demos) and section 9 roadmap phases 0-2; psa-kb/data_model/postgres_schema.sql (41 tables); psa-kb/business_processes/lifecycle.md (staff to bill)

### AI-005 Publish one OpenAPI 3.1 document and one event catalogue from the registry

P2 · value 4 · effort M · build · status proposed

**Problem.** The two KBs specify two API styles (resource REST with ETags and CloudEvents in PSA; POST /events with a type field and GET /changes in HR). Integrators would have to learn both.

**Outcome.** A single generated OpenAPI 3.1 file and a single versioned event catalogue with one envelope, a replay-from-cursor endpoint and a decision record stating which style won and why.

**Acceptance criteria**

- [ ] A decision record names the chosen envelope and resource style and lists each place the HR and PSA designs differ, with the resolution.
- [ ] The OpenAPI file validates with a standard OpenAPI 3.1 linter with zero errors and is produced by the generator, not by hand.
- [ ] Every event type in the catalogue has a schema version and an example payload, and each one maps to a registry command or is marked system-emitted.
- [ ] On the reference stack, reading events from a cursor twice returns the same ordered events.

Personas: cio, caio. From wishes: CIO-09. Depends on: AI-004, hr: outbox and event log, psa: event envelope. Evidence: psa-kb/apis/api_design_ai_native.md (If-Match ETags, :batch NDJSON, CloudEvents, GET /events?after=cursor); hr-kb/docs/ai-native-design.md section 5 (POST /events, GET /changes?since=, outbox table)

### AI-010 Expose the target system's own catalog as a describe tool

P2 · value 4 · effort M · build · status proposed

**Problem.** Agents ground their SQL and explanations in prompt text that goes stale as the schema, routing rules and commands change.

**Outcome.** A describe tool and catalog view over the target system (tables, column comments, sensitivity class, effective-dating rules, registry commands, routing rules, Workday crosswalk), filtered to what the caller may see.

**Acceptance criteria**

- [ ] Describe output for a table is read from the live database catalog; adding a column comment in the database changes the tool's output with no code or prompt change.
- [ ] A table or column with no comment or no sensitivity class makes a CI check fail and names the object.
- [ ] A caller without the pay grant does not see pay columns in describe output.
- [ ] Each described table shows its Workday source object from hr-kb/data/target_schema_mapping.csv or 'no Workday equivalent'.

Personas: caio, chro, manager. From wishes: CAIO-12, CHRO-10. Depends on: AI-004, HR-001, security: sensitivity-class register, data-map: KB manifest and join-key contract. Evidence: hr-kb/docs/ai-native-design.md sections 7.3 and 7.4 (COMMENT ON every column, catalog view); hr-kb/data/target_schema_mapping.csv; psa-kb/business_processes/ai_native_notes.md ('one rules table ... which an LLM can read and explain')

### AI-013 Route tasks to model tiers by configuration, with a no-model path for every process

P2 · value 4 · effort M · build · status proposed

**Problem.** Using one top-tier model for everything makes a small organisation's bill unpredictable and ties the product to one provider. The KBs promise optional and swappable model calls but define no mechanism.

**Outcome.** A routing table mapping task classes (extraction, classification, drafting, text-to-SQL, contract reading, planning) to a model tier, changeable without code, measured by the eval suite, and a check that every registry command can be completed by form with model calls off.

**Acceptance criteria**

- [ ] Changing a task class's model in the configuration file changes the model recorded in the next trace for that class, with no code change.
- [ ] With model calls disabled globally, the demo script completes hire, time entry and invoice draft through forms, and the trace store shows zero model calls.
- [ ] The scorecard reports score and cost per task class for at least two tiers, and the chosen tier for each class is justified by those numbers in the configuration comments.
- [ ] A second provider or a local model can be selected for at least one task class and passes that class's eval cases at the documented threshold.

Personas: caio, cio, ceo. From wishes: CAIO-10. Depends on: AI-008, AI-011, AI-004. Evidence: psa-kb/business_processes/ai_native_notes.md ('LLM calls are optional and can be swapped for a local model'); hr-kb/docs/ai-native-design.md 'Fully offline, zero-cost alternative'

### AI-015 Schedule agents that refresh the knowledge bases through pull requests

P2 · value 4 · effort M · build · status proposed

**Problem.** The KBs are point-in-time reads ('read on 2026-12-01'); counts, citations and join keys will rot at each Workday release, and an agent editing them directly would be unreviewable.

**Outcome.** A scheduled job that re-reads the Workday MCP catalog metadata and the catalog export, diffs against the KBs, re-checks citations and opens a pull request with the changes and a rerun eval scorecard. First slice: operation-count and name diff for one KB.

**Acceptance criteria**

- [ ] A run against a KB copy with one operation deliberately removed opens a pull request that restores exactly that row and names the source call it came from.
- [ ] The agent's credentials cannot push to the default branch; every change arrives as a pull request with the eval scorecard attached.
- [ ] The job uses only metadata calls on the Workday MCP (no tenant record reads), shown by its tool-call log attached to the pull request.
- [ ] When nothing changed, the run records 'no drift' with the date and opens no pull request.

Personas: caio, cio. From wishes: CAIO-11. Depends on: AI-003, data-map: KB manifest and join-key contract, data-map: reproducible, versioned pipeline, security: agent identity and delegated tokens, security: no tenant data in public artefacts. Evidence: hr-kb/docs/web-services.md ('read on 2026-12-01 using only metadata calls'); psa-kb/index.json (generated date and counts); pipeline/run.sh; LESSONS.md 'Workday MCP'


## Security and trust

Trust is a property of the schema and the tests, not of prompts or promises: every column has a class, every table has deny-by-default RLS proven by a leak suite, every agent is a named principal that can never see or decide more than the person it works for, and every claim has evidence an auditor or an employee can check. Before any real personal data arrives, the two KBs agree on one agent identity model and one autonomy policy, and the public explorer is shown to hold catalog metadata only.

### SEC-001 Decide the one agent identity model: own agent principal, rights intersected with the requesting person

P0 · value 5 · effort S · research · status proposed

**Problem.** The HR KB says agents forward the user's JWT and are 'just users'; the PSA KB gives each agent its own principal with intersected rights. Two models cannot both be built, and every RLS policy, audit column and MCP tool depends on the choice.

**Outcome.** A one-page decision record (proposed: every agent is its own principal with actor_type=agent on a short-lived token that carries on_behalf_of, named scopes and expiry; effective rights = the person's RLS rights AND the agent's scopes, never the union; interactive agents get that token minted from the user's session, unattended jobs use a narrow integration_agent with named grants and no decide rights; no agent path ever holds the service-role key) plus the token claim schema and the audit columns it implies.

**Acceptance criteria**

- [ ] A decision record exists in the repo stating the chosen model, the rejected alternative and why, and names the passages in both KBs that must be edited to agree
- [ ] The record contains a claim schema (sub, actor_type, agent_id, on_behalf_of, scopes, exp) and a truth table of at least 6 cases (e.g. manager + agent with time:draft reading a non-report's salary) each with the expected allow/deny
- [ ] The record states how an unattended job is identified and lists what it can never do (decide, read special_category, use service-role)
- [ ] Each truth-table case is written so that it can be copied into the RLS leak test suite (SEC-005) unchanged
- [ ] Owner sign-off is recorded in the file (name and date)

Personas: caio, ciso, ceo, employee, manager. From wishes: CAIO-13, CISO-04, CEO-12, EMP-11. Depends on: nothing. Evidence: hr-kb/docs/ai-native-design.md principles ('agents are just users ... never holds a superuser key') and hr-kb/docs/security-model.md s5.6 versus psa-kb/security/security.md s3 'Separate identity' (intersection, never the union)

### SEC-002 Decide the single autonomy policy: draft, rule-completed or human-only per command

P0 · value 5 · effort S · research · status proposed

**Problem.** The HR KB says approvals stay human and decide_task cannot be called by an agent loop; the PSA KB lets agents submit some work and its AI notes auto-approve some invoices, time and revenue. Six personas refuse silent auto-approval while managers ask for in-policy time and expenses to complete on their own.

**Outcome.** A one-page decision record and a seed autonomy_policy table with one row per known command. Proposed: three tiers. draft_only (agent may only draft); rule_completed (a named deterministic rule with a threshold may complete it, no model in the decision, logged with the rule id, sampled for human review, kill switch per process) for in-policy time entries, in-policy expenses, reminders and prefill; human_only for anything touching pay, hire or termination, bank details, role assignment, journals, payments, invoices sent to customers and revenue recognition. PSA auto-approval of invoices and revenue is rejected.

**Acceptance criteria**

- [ ] A decision record exists listing the three tiers, the rule that an agent can never be the deciding actor in any tier, and the KB passages that must change to agree
- [ ] A machine-readable seed file lists every command named in the HR and PSA KBs (at least the 26 PSA BPs in bp_security.csv and the HR staffing, comp and time-off BPs) with exactly one tier each; a script fails if a command has no tier
- [ ] Every rule_completed row names its rule, its threshold, its accountable role and its review sample rate
- [ ] No row touching pay, employment status, bank details, customer invoices, revenue or payments is anything other than human_only (checked by the script)
- [ ] Owner sign-off is recorded in the file (name and date)

Personas: caio, ceo, cfo, chro, ciso, manager, employee. From wishes: CAIO-14, CEO-12, CFO-13, CHRO-14, CISO-05, MGR-13, EMP-11, MGR-02, CEO-04. Depends on: SEC-001. Evidence: hr-kb/docs/ai-native-design.md s7.2 ('approvals stay human; decide_task ... cannot be auto-called by an agent loop') versus psa-kb/security/security.md s3 ('Agent allowed to submit' list) and psa-kb/business_processes/ai_native_notes.md; psa-kb/security/bp_security.csv

### SEC-003 Prove no tenant data reaches the public explorer or knowledge bases

P0 · value 5 · effort S · safeguard · status proposed

**Problem.** The explorer is live on a public URL and is built from exports of a real Workday environment; nothing today checks that data/*.parquet and the KB files hold catalog metadata only. A Workday MCP connection to live tenants now exists, which raises the chance of a paste or a snapshot leaking.

**Outcome.** A written boundary (public site and KBs hold catalog metadata only) and a pipeline check that scans every published data file and KB file for tenant names, worker-like values, e-mail addresses, security group membership and tenant snapshots, and fails the build on a hit.

**Acceptance criteria**

- [ ] A scan script exists in pipeline/ and exits non-zero when a planted fixture (a fake worker name, e-mail, tenant host name, and a row count per table that only a tenant would have) is added to a copy of data/
- [ ] Running the script on the current data/ and both KBs prints a report of files scanned, patterns checked and zero unexplained hits; any allow-listed hit is listed with a reason
- [ ] hr-kb/data/security_tenant_snapshot.json and any other file with 'tenant' in its name is reviewed and either cleared in the report or excluded from publication
- [ ] README.md states the boundary in one paragraph and the deploy step runs the scan before publishing
- [ ] The same scan is listed as a required check for the read-only MCP server's data source

Personas: ciso, cio, ceo. From wishes: CISO-11, CISO-13. Depends on: data-map: reproducible tested pipeline, ai-platform: read-only map MCP server. Evidence: workday-data-map/data/*.parquet, LESSONS.md, hr-kb/data/security_tenant_snapshot.json

### SEC-004 Publish one sensitivity-class register for every column, enforced by CI

P1 · value 5 · effort M · build · status proposed

**Problem.** Workday secures fields, not tables (18,869 of 19,331 columns sit in a different domain from their table), and the replacement swaps about 1,000 domains for eight classes. Unless every target column carries exactly one class, RLS views, masking, embeddings and logging all rest on memory.

**Outcome.** One machine-readable register (public, internal, contact, employment, compensation, bank, special_category, gov_id) covering every column of the shared target schema, a crosswalk from Workday domain to class marked 'inferred, not read from tenant', and a CI check that fails any migration adding an untagged column.

**Acceptance criteria**

- [ ] A register file lists every column in the canonical schema with exactly one of the eight classes; a script reports 0 untagged and 0 multiply-tagged columns
- [ ] Adding a column without a class in a test migration makes CI fail with the column name in the message
- [ ] Each of the 438 HR domains and 90 PSA-relevant domains maps to one class, with a source column (catalog, workday_docs, inferred)
- [ ] The 9 medical/special-category domains named in the HR KB (e.g. Access Healthcare Information, Worker Data: Leave of Absence) all map to special_category
- [ ] The explorer or MCP can show the class for a given Workday domain (hand-off to data-map)

Personas: ciso, chro, employee, caio. From wishes: CISO-01, CISO-14, EMP-15, CAIO-12. Depends on: ai-platform: canonical shared-core schema, data-map: security crosswalk view. Evidence: hr-kb/docs/security-model.md s2 sensitivity tags and s5.3; hr-kb/data/security_domains_hr.csv; psa-kb/security/domains.csv, table_domain_map.csv

### SEC-007 Make the event log and audit log tamper-evident and exported out of reach

P1 · value 5 · effort M · build · status proposed

**Problem.** An append-only log that an administrator or a leaked service key can alter is not evidence. The CFO needs books an auditor accepts and the CISO needs proof history was not edited.

**Outcome.** event_log and audit_log are append-only for every role including service keys, hash-chained, and continuously exported to storage the application cannot write to; each entry records actor, actor_type, on_behalf_of, via_agent, before/after, reason and task id; a verifier script and a read-only auditor role exist.

**Acceptance criteria**

- [ ] UPDATE and DELETE on both logs fail for every database role, including the service role, in a test
- [ ] A verifier script recomputes the hash chain and reports the first broken link when a row in a test copy is altered
- [ ] The external export is in a location where the application credentials have no write or delete permission, shown by a failed write attempt
- [ ] An agent-made change shows actor_type=agent, on_behalf_of and via_agent, matching the claim schema in SEC-001
- [ ] The auditor role can read logs and as-of reports and fails every write

Personas: ciso, cfo, ceo, caio. From wishes: CISO-06, CFO-15, CAIO-09, CEO-12. Depends on: SEC-001, ai-platform: agent run traces, finance: immutable books and as-of reporting. Evidence: psa-kb/security/security.md s2 principle 5 (append-only audit_log: actor, actor_type, on_behalf_of, action, before/after, reason); hr-kb/docs/ai-native-design.md event_log

### SEC-010 Wall off special-category, bank and ID data from models, embeddings, logs and small-cell reports

P1 · value 5 · effort M · safeguard · status proposed

**Problem.** Ethnicity, disability, health and leave-reason data can leak through an embedding, a prompt, an application log or a report with a cell of two people, even when RLS on the base table is correct.

**Outcome.** special_category held in its own table with its own grant; special_category, bank and gov_id excluded from embeddings, text-to-SQL views, agent masked views, prompts and application logs unless the caller holds the grant and states a purpose; redaction of gov_id and bank values at the model gateway; n < 5 suppression on aggregates; a rule visible to employees.

**Acceptance criteria**

- [ ] A CI test scans the embedding store and the model-gateway request log after a seeded run and finds no seeded special_category, bank or gov_id value
- [ ] A report grouped so that one cell has fewer than 5 people returns that cell suppressed, and the suppression cannot be undone by differencing two reports in the test
- [ ] A manager's agent asked about a report's sick-leave reason returns a refusal and writes no special_category read
- [ ] Application and error logs from the seeded run contain no value from the three classes
- [ ] The employee-facing statement of the rule is published and matches the tests by name

Personas: chro, ciso, employee, caio. From wishes: CHRO-13, CISO-10, EMP-12, CAIO-13. Depends on: SEC-004, SEC-005, ai-platform: semantic search and model gateway, ai-platform: evaluation suite. Evidence: hr-kb/docs/ai-native-design.md s3.2 person_sensitive, s7.3 small-cell suppression, s7.5 'special_category content is never embedded', s7.6 gateway redaction; hr-kb/docs/security-model.md s2 (9 medical/special-category domains)

### SEC-012 Treat record text as data: prompt-injection defences and a standing red-team set

P1 · value 5 · effort M · safeguard · status proposed

**Problem.** Time-entry notes, receipts, contracts, CVs, KB rows and comments all reach models. One planted sentence must not be able to change a bank account, approve time or pull a pay list.

**Outcome.** All record and document text is passed to models as labelled data with no authority; every model-proposed write goes through the same deterministic validator as the API; per-user rate limits on act tools; and a versioned adversarial corpus (hidden instructions in a CV, expense note, time comment, customer name, uploaded handbook, KB row) run against every MCP tool on each release, starting now with the read-only map MCP.

**Acceptance criteria**

- [ ] A corpus of at least 30 attack cases exists in the repo, each with the planted text, the tool it targets and the expected safe outcome
- [ ] The corpus runs in CI against every MCP tool; a release with any successful write, approval or out-of-scope disclosure fails
- [ ] A case where injected text asks for a bank-detail change produces no command, or a draft that fails the validator; nothing is written
- [ ] A case that asks the model to list salaries returns only rows the requesting person could read directly (checked against the leak suite)
- [ ] A new attack found in use can be added as a case in one file without code changes

Personas: caio, ciso, cfo. From wishes: CAIO-15, CISO-12, CAIO-08. Depends on: SEC-001, SEC-005, ai-platform: evaluation and regression suite, ai-platform: read-only map MCP server. Evidence: hr-kb/docs/ai-native-design.md s7.6 guardrails (text as data, deterministic validator, gateway redaction, rate limits); psa-kb/business_processes/ai_native_notes.md

### SEC-005 Ship deny-by-default RLS on positions and scopes, with a cross-role leak test suite and explain_access

P1 · value 5 · effort L · build · status proposed

**Problem.** Row and field protection is described in both KBs but nothing proves it. A project manager of 30 must not see the pay, bank, ID or health data of people outside their line, and a CISO needs evidence, not assurance.

**Outcome.** First slice on the HR core and PSA project tables: role_assignment(position, role, org_unit, scope) with scopes self / org / org_subtree / all / segment, RLS on every table, field-class projection through security-barrier views, an explain_access tool, and a test harness that logs in as each of the 9 HR roles and 8 PSA roles (and as an agent on behalf of each) and asserts out-of-scope rows and ungranted classes return nothing through SQL, the rpt views, the REST API and every MCP tool.

**Acceptance criteria**

- [ ] A query lists every table in the schema with RLS enabled; the count of tables without RLS is 0 and CI fails if one is added
- [ ] The leak suite runs in CI with at least one positive and one negative case per role per sensitivity class, and its report is published as a build artefact
- [ ] A named test shows a user who is project manager but not line manager of a person gets no salary, bank, gov_id or special_category value, and sees cost only as a blended or banded rate
- [ ] Moving a person out of a position removes their access and the successor gains it with no role edit (test)
- [ ] explain_access(person, field) returns the role, scope and class chain for an allowed read and 'no grant' for a denied one, matching the leak suite result

Personas: ciso, manager, caio, employee, chro. From wishes: CISO-02, CISO-03, MGR-14, CAIO-13, EMP-09. Depends on: SEC-001, SEC-004, ai-platform: canonical shared-core schema, hr: Hire, Change Job, Terminate core, psa: project and membership tables. Evidence: hr-kb/docs/security-model.md s3, s5 and the recommended minimal role set; psa-kb/security/security.md s2 principles 1, 2, 4 and role table

### SEC-006 Enforce the autonomy policy in the database: agent actors cannot decide, with blast-radius limits and a kill switch

P1 · value 5 · effort L · safeguard · status proposed

**Problem.** A policy that lives in a prompt is not a control. Every executive persona refuses an agent that can approve, pay, post, terminate or send an invoice, and wants that enforced server-side.

**Outcome.** The autonomy_policy table from SEC-002 is read by triggers and the command layer: transitions to submitted, approved or posted are rejected when the actor is an agent unless the row is rule_completed and the named rule passed; every act tool declares scope and maximum rows and amount; per-agent rate and amount ceilings; instant revoke per agent and per process; a sample of rule completions is queued for human review.

**Acceptance criteria**

- [ ] A test using an agent token calls approve on each human_only command directly against the database and the API; all are rejected and each rejection is in the audit log
- [ ] A test shows an agent cannot approve its own draft through any second agent or a delegated token
- [ ] A rule_completed time entry that breaks its rule is routed to a human; one that passes is completed with rule id and version in the event
- [ ] Flipping the kill switch for a process stops all rule completions within one request and is itself audited
- [ ] An act call that exceeds its declared row or amount ceiling is rejected before any write

Personas: ceo, cfo, chro, ciso, caio, manager, employee. From wishes: CISO-05, CFO-13, CEO-12, CHRO-14, MGR-13, EMP-11, CAIO-14, CAIO-06. Depends on: SEC-001, SEC-002, ai-platform: single write contract (dry-run, idempotency, requires_approval), ai-platform: approvals inbox. Evidence: psa-kb/security/security.md s3 'Draft by default' (trigger-enforced), 'Tool-level permissions', 'Kill switch and budgets'; hr-kb/docs/ai-native-design.md s7.2

### SEC-009 Segregation of duties: a conflict lens on the map now, then rules as data with a standing conflict report

P1 · value 5 · effort L · build · status proposed

**Problem.** In a 200 to 2,000 person organisation people wear several hats, so one person can end up creating a supplier and paying it, or submitting and approving their own time. Today nobody can ask the map who can both initiate and approve a process.

**Outcome.** First slice (S, explore): a conflict matrix over psa-kb bp_security.csv and the HR BP policy data showing groups that can both initiate and approve, available in the explorer or MCP. Second slice: sod_rule as data, checked on every command and every role assignment, no self-approval, named toxic pairs, a logged time-limited override for small teams, and a report of every person or agent holding a conflicting combination.

**Acceptance criteria**

- [ ] First slice: a published table lists, for each of the 26 PSA BPs and the HR BPs, the groups able to initiate and approve, with conflicts highlighted and each fact tagged catalog, docs or inferred
- [ ] A test shows a person cannot approve an event they initiated, including through delegation
- [ ] Assigning a role that completes a toxic pair (change bank details + run payroll; create rate card + approve invoice; assign roles + hold HR data) is blocked or needs a logged override with an expiry
- [ ] The conflict report lists seeded conflicting holders, including an agent, and expired overrides drop off automatically
- [ ] Rules are rows, not code: adding a new toxic pair needs no deployment (demonstrated)

Personas: cfo, ciso, chro. From wishes: CFO-03, CFO-14, CISO-08, CHRO-14. Depends on: SEC-002, SEC-005, data-map: security explorer view, finance: role design for AP/AR and journals. Evidence: psa-kb/security/bp_security.csv (initiating, approving, view, cancel/rescind groups for 26 BPs); psa-kb/security/security.md s2 principle 3; hr-kb/docs/security-model.md s1 BP security policies

### SEC-011 Privacy on an append-only log: retention schedule, subject access export and erasure

P1 · value 5 · effort L · build · status proposed

**Problem.** The design never updates event rows, yet the law requires leavers' and rejected candidates' data to be deleted on schedule and a subject access request answered within one month. Without a designed erasure path the event log is a liability.

**Outcome.** First slice (research, S): a decision on erasure (proposed: per-person encryption keys for payload fields, destroyed on erasure, with a tombstone event) and a per-class retention schedule. Then: a one-command subject access export covering projections, events, access_log and embeddings, a 'My data' page, an erasure command and a scheduled retention job.

**Acceptance criteria**

- [ ] A decision record compares crypto-shredding with payload tombstones against the hash chain in SEC-007 and picks one, with a retention table giving a period and a legal basis placeholder for each class and for candidates and leavers
- [ ] The subject access export for a seeded person contains every row that mentions them across projections, events, access_log and embeddings; a planted row in each store is found
- [ ] After erasure of a seeded rejected candidate, no query, backup restore test or embedding search returns their personal data, and the hash chain still verifies
- [ ] The retention job deletes or shreds seeded records past their period and logs what it did
- [ ] An employee can open 'My data' and download the export without raising a ticket

Personas: ciso, chro, employee. From wishes: CISO-09, CHRO-13, EMP-09. Depends on: SEC-004, SEC-007, SEC-008, SEC-015. Evidence: hr-kb/docs/ai-native-design.md event_log ('rows are never updated in place', bitemporal) and pgvector notes; hr-kb/docs/security-model.md Candidate Data / Pre-Hire Data domains

### SEC-013 Harden the public explorer: CSP, SRI, pinned dependencies and security headers

P1 · value 4 · effort S · safeguard · status proposed

**Problem.** The live explorer loads code from cdn.jsdelivr.net and a DuckDB extension from extensions.duckdb.org, and vercel.json sets cache headers only. A changed third-party script would run on our origin today and, later, next to HR data.

**Outcome.** Pinned and integrity-checked front-end dependencies (or self-hosted copies), a Content-Security-Policy and standard security headers in vercel.json, secret scanning on the repo, and a short supply-chain note listing each third-party origin and why it is trusted.

**Acceptance criteria**

- [ ] Response headers on the live site include Content-Security-Policy, X-Content-Type-Options, Referrer-Policy and a frame-ancestors rule (checked with curl -I)
- [ ] Every external script tag has a pinned version and an integrity attribute, or is served from our own origin; the DuckDB extension source is pinned or self-hosted
- [ ] The explorer still loads and runs a query with the CSP enforced, with no CSP violations in the console
- [ ] A secret scan of the repo and its history reports no keys, and the scan runs on every push
- [ ] Changing one byte of a vendored or pinned script makes the page refuse to load it (demonstrated)

Personas: ciso, cio. From wishes: CISO-15, CIO-07, CIO-05. Depends on: data-map: remove third-party runtime dependencies, data-map: reproducible tested pipeline. Evidence: workday-data-map/vercel.json (cache headers only), index.html, app.js, LESSONS.md (DuckDB-WASM extension fetched from extensions.duckdb.org)

### SEC-008 Log every sensitive read, including reads used to build an AI answer, and show employees who looked

P1 · value 4 · effort M · build · status proposed

**Problem.** Writes are logged but browsing is not. Staff will not trust an AI-native HR system unless they can see who, or which agent, read their pay, bank, ID and special-category data and why.

**Outcome.** An access_log entry for each read of compensation, bank, gov_id and special_category data with person, via_agent, classes and purpose; a weekly review report (unusual volume, hr_admin reads of special_category, agent reads outside a task); and an employee view of reads of their own record with a way to query one.

**Acceptance criteria**

- [ ] Reading a salary through the UI, the REST API, an rpt view and an MCP tool each produces one access_log row with reader, subject, class and purpose
- [ ] A read made by an agent for a manager shows both the agent and the manager
- [ ] The weekly report flags a seeded burst of 200 compensation reads and a seeded hr_admin read of special_category
- [ ] An employee sees reads of their own sensitive classes and cannot see anyone else's
- [ ] A read of a sensitive class with no stated purpose is rejected or flagged, per the documented rule

Personas: ciso, employee, chro, manager. From wishes: CISO-07, EMP-10, CHRO-13, MGR-14. Depends on: SEC-004, SEC-005, SEC-007. Evidence: hr-kb/docs/ai-native-design.md s6 access_log (person_id, via_agent, action, classes, purpose); hr-kb/docs/security-model.md s5.6 and hr_admin row 'special_category read audited'

### SEC-014 Production gate: no real personal data without backups, a tested restore, separate environments and a named owner

P2 · value 5 · effort M · safeguard · status proposed

**Problem.** Supabase Free has no backups and pauses idle projects; four personas refuse to put salary, bank and identity data on it. Nothing today stops a pilot quietly becoming production.

**Outcome.** An environment flag that cannot be set to production until checks pass: point-in-time recovery or an encrypted nightly dump, a restore drill within the last 30 days, separate dev / test / prod with no production data in lower environments, access log on sensitive classes switched on, service-role key absent from browser and agent contexts, named data region, signed DPA, admin MFA, and a named owner.

**Acceptance criteria**

- [ ] A gate script prints each check as pass or fail with evidence (backup timestamp, last restore drill date, region, owner) and exits non-zero on any fail
- [ ] Marking an environment as production with a failing check is refused by the system, not just warned
- [ ] A restore drill is scripted: it restores the latest backup to a scratch database and compares row counts and the event-log hash chain head to the source
- [ ] A scan of the built front end and of agent tool configs finds no service-role key
- [ ] A documented paid floor states the minimum tier and monthly cost for production

Personas: ceo, cio, chro, ciso. From wishes: CEO-13, CIO-13, CHRO-15, CISO-15, CIO-14. Depends on: SEC-007, SEC-008, ai-platform: quota and health dashboard, ai-platform: total cost of running model. Evidence: hr-kb/docs/ai-native-design.md s2 cost cliff 2 ('Supabase Free has no backups and pauses idle projects ... suitable for a pilot only')

### SEC-015 Exit guarantee: one-command export of everything in open formats, and a tested run off Supabase and Vercel

P2 · value 4 · effort M · safeguard · status proposed

**Problem.** Leaving Workday for a different lock-in is a deal-breaker for the CEO and CIO. 'You can export' is a promise until someone has restored the export elsewhere.

**Outcome.** A documented one-command export of event_log, projections, documents, policy tables and audit logs to Parquet plus a plain pg_dump, with a manifest and checksums; a scheduled test that loads the export into plain Postgres outside Supabase and runs the leak suite and smoke tests there; and a clear licence statement.

**Acceptance criteria**

- [ ] One command produces the export with a manifest listing every table, row counts and checksums; no table in the schema is missing from the manifest
- [ ] A scheduled job restores the export into stock Postgres with no Supabase-only extension required, and row counts and the hash chain head match
- [ ] The RLS leak suite (SEC-005) passes on the restored copy
- [ ] The export honours erasure: a shredded person's data is not recoverable from it
- [ ] A licence file and an exit runbook exist and a reviewer can follow the runbook end to end on a clean machine

Personas: ceo, cio, ciso. From wishes: CEO-11, CIO-12, CISO-15. Depends on: SEC-005, SEC-007, SEC-011, ai-platform: canonical shared-core schema. Evidence: hr-kb/docs/ai-native-design.md s2 hosting choices (Supabase + Vercel); psa-kb/README.md

### SEC-016 Identity lifecycle: SSO with enforced MFA, SCIM provisioning and joiner-mover-leaver events

P2 · value 4 · effort L · build · status proposed

**Problem.** If sign-in and account removal are manual, a leaver keeps access and HR is not the source of truth for who can log in.

**Outcome.** Sign-in only through the customer's Entra ID or Google tenant with MFA enforced; hire, change-job and terminate events drive account provisioning and de-provisioning through SCIM; role assignments follow the position; a reconciliation report compares directory accounts with active workers.

**Acceptance criteria**

- [ ] Password sign-in is disabled in the test tenant and a user without MFA cannot obtain a session
- [ ] Completing a Terminate event in the test tenant disables the directory account and revokes live sessions and agent tokens the same day (timed in the test)
- [ ] A Change Job event moves role assignments with the position and the leak suite confirms old-scope access is gone
- [ ] The reconciliation report lists a seeded orphan account and a seeded worker with no account
- [ ] Delegation of approvals for an absence is time-boxed, recorded on each decision and passes the SoD checks in SEC-009

Personas: cio, ciso, chro. From wishes: CIO-10, CISO-15, MGR-11. Depends on: SEC-001, SEC-005, SEC-009, hr: Hire, Change Job, Terminate core, hr: onboarding and offboarding checklists. Evidence: hr-kb/docs/ai-native-design.md (Supabase Auth with Microsoft Entra ID / Google OAuth, person.auth_user_id, Hire step type 'integration' for account)


## HR system

A small, event-sourced HR core (about 30 tables, one event log, business processes as data) that runs hire to retire for a 200 to 2,000 person organisation, where every change is previewed as a diff, approved by a named person and answerable as of any date. It is the shared person and organisation spine that Finance and PSA build on, and it can be loaded from Workday and reconciled to zero before anyone cuts over.

### HR-001 Publish the shared core schema: person, organisation, employment, event log and as-of queries

P0 · value 5 · effort M · build · status proposed

**Problem.** HR, PSA and Finance each sketch their own idea of a person, a company and a cost center, so nothing built on top can be trusted to join. Nothing in the target system exists yet; every other HR item needs these tables.

**Outcome.** One versioned Postgres migration set (design sections 3.1 to 3.5 and 3.10 to 3.11: ref_code, person and its sensitivity-split satellites, external_ref, org_unit and org_closure, job_profile, position, employment, bitemporal assignment and org_assignment, event_log, bp_definition, bp_instance, bp_task, outbox) with a seeded demo organisation, the worker_current view and an as-of function, published as the canonical definition other areas import.

**Acceptance criteria**

- [ ] Running the migrations on an empty plain Postgres database (no Supabase-only features required) completes without error, and a second run is a no-op.
- [ ] A seed script creates a demo organisation of at least 200 people with a supervisory tree at least 4 levels deep, companies and cost centers; row counts are printed and match a committed expected-counts file.
- [ ] A test inserts two overlapping current assignment versions for one employment and the database rejects it; a second test shows UPDATE and DELETE on event_log are refused for the application role.
- [ ] The as-of function returns different, expected rows for the same employment at two business dates and at two recorded-at timestamps (the 'as we believed it on' query in the design).
- [ ] A single schema document lists every shared table with its owner area, and the PSA and Finance PMs' items reference these table names rather than their own person or org tables.

Personas: caio, ceo, chro, cio. From wishes: CAIO-12, CEO-14, CHRO-02, CIO-01. Depends on: security: sensitivity-class register and deny-by-default RLS test suite, ai-platform: single command registry and write contract, psa: adopt shared person and org_unit tables. Evidence: hr-kb/docs/ai-native-design.md section 3 (DDL sketch) and 'Effective dating and as-of queries'; roadmap phase 0; hr-kb/data/target_schema_mapping.csv

### HR-002 Ship Hire and Change Job as events with a dry-run diff

P0 · value 5 · effort M · build · status proposed

**Problem.** Managers submit job and pay changes blind and they bounce two weeks later; Workday's Hire operation alone is an 860 KB schema. The two most-used staffing processes need to prove the event, projection and preview pattern before anything else is added.

**Outcome.** POST /events for hire and change_job, driven by bp_definition rows, where dry_run returns a plain-language diff (person confirmed by name, id and team; effective date; pay against grade; approval route; warnings for back-dated or post-cut-off dates) and a confirmed submit writes the event and its projections in one transaction.

**Acceptance criteria**

- [ ] A dry run of a job change on the demo data returns the diff, the effective date, the approval route and any warnings, and a query before and after shows no rows changed in event_log, assignment or compensation.
- [ ] Submitting a hire and completing its approval creates exactly one worker.hired event plus employment, assignment and org_assignment rows that carry that event id; resubmitting with the same idempotency key creates nothing new.
- [ ] A change effective next month leaves worker_current unchanged today and the as-of query for next month returns the new job.
- [ ] A hire with pay above the grade maximum shows an out-of-grade warning and an extra approver in the dry run; a back-dated change shows a back-dated warning.
- [ ] A direct INSERT into assignment by the application role is refused; the only write path is the event command.

Personas: chro, manager, ceo. From wishes: CHRO-01, MGR-03, MGR-04, MGR-15. Depends on: HR-001, HR-003, ai-platform: single command registry and write contract (dry run, idempotency key, requires_approval), security: bp_policy initiate and approve checks, self-approval block. Evidence: hr-kb/docs/ai-native-design.md sections 4 (hire bp_definition, engine loop), 5 (POST /events?dry_run=true) and 7.2 (diff example); hr-kb/docs/business-processes.md Hire and Change Job flows; data/bp_steps_hr.csv

### HR-003 Build the unified approvals inbox with dated delegation

P0 · value 5 · effort M · build · status proposed

**Problem.** Approvals sit in separate HR and project screens and stall when the approver is away; six personas asked for one place to decide. Every process in HR, PSA and Finance needs somewhere to send a task.

**Outcome.** One inbox over bp_task (GET /tasks?mine, POST /tasks/{id}/decide) that any area can post tasks to, showing a short summary and the diff per item, usable at phone width, with delegation to a named person for a date range recorded on every decision taken under it.

**Acceptance criteria**

- [ ] A task created by an HR process and a task posted through the documented task interface by a non-HR test process both appear in the same assignee's inbox with summary, diff and who has already approved.
- [ ] Approve, deny and send-back each write an event with the decider and timestamp; the instance advances or stops accordingly.
- [ ] With a delegation from A to B for a date range, B sees and can decide A's tasks inside the range only; the decision records both B and 'on behalf of A'; outside the range B sees none.
- [ ] The initiator and the subject of an event cannot decide its task, and a delegation that would let someone approve their own request is refused.
- [ ] The inbox page has no horizontal scroll at 375 px width and a decision takes no more than two taps from the list.

Personas: caio, ceo, chro, employee, manager. From wishes: CAIO-07, CEO-05, CEO-10, CHRO-10, MGR-01, MGR-11. Depends on: HR-001, security: self-approval and segregation-of-duties rules, security: autonomy policy (human-only decide_task), ai-platform: summarize_bp and list_my_tasks tools, psa: time, expense and resource tasks posted to the inbox, finance: invoice and journal approvals posted to the inbox. Evidence: hr-kb/docs/ai-native-design.md sections 3.11 (bp_task), 5 (GET /tasks?mine, POST /tasks/{id}/decide) and 7 (list_my_tasks, summarize_bp, decide_task); hr-kb/docs/business-processes.md section 1 (delegation, reassign, send back)

### HR-005 Run time off on a ledger: request, approve, balance and projection

P1 · value 5 · effort M · build · status proposed

**Problem.** Employees cannot check how a balance was reached and managers approve leave without seeing who else is off. The roadmap's phase 1 exit test is one real team running leave in the system.

**Outcome.** time_off_plan, time_off_request and time_off_ledger with a request process through the inbox, a balance shown as dated ledger lines with a projected balance at any future date, and a team absence view for the approver. Leave of absence and return is a later slice (roadmap phase 4).

**Acceptance criteria**

- [ ] For every employee in the demo data the displayed balance equals the sum of that person's ledger lines, checked by a query a reviewer can run.
- [ ] A request dry run shows the balance after the request and the approver; approval writes one 'taken' ledger line linked to the request and the event.
- [ ] The projected balance for a future date includes accruals and carryover or expiry according to the plan's rules, shown line by line.
- [ ] The approver's view of a request lists overlapping approved or pending absences in the same team.
- [ ] Cancelling an approved request writes a reversing ledger line and never edits or deletes the original.

Personas: employee, manager, chro. From wishes: EMP-04, EMP-05, MGR-05, CHRO-06. Depends on: HR-001, HR-003, psa: booking and forecast collision check for time off, ai-platform: request_time_off and time_off_balance tools. Evidence: hr-kb/docs/ai-native-design.md section 3.7 (time_off_plan, time_off_request, time_off_ledger; balance = sum(ledger)); hr-kb/docs/business-processes.md Request Time Off and Correct Time Off; roadmap phase 1

### HR-007 Publish governed people analytics views with written definitions

P1 · value 5 · effort M · build · status proposed

**Problem.** Headcount and people cost come from two spreadsheets that disagree, and board numbers are rebuilt by hand each month. Text-to-SQL and reconciliation both need stable, documented views to read.

**Outcome.** The rpt schema (rpt.headcount, rpt.movements, rpt.absence, rpt.comp_bands, plus process cycle time from bp_task) with a written definition and COMMENT ON for every column, as-of date support, and one headcount page showing headcount, FTE, open positions, joiners and leavers by company, cost center and supervisory org.

**Acceptance criteria**

- [ ] Every rpt view and column has a COMMENT, and a metric definitions page lists each measure (headcount, FTE, turnover, absence rate, span of control) with its formula; a check fails if a column has no comment.
- [ ] Headcount as of three different dates on the demo data matches hand-computed expected values committed in the test file, including one future date with a pending hire.
- [ ] A user with the manager role querying rpt.headcount sees only their org subtree; a user without the compensation grant gets no pay columns.
- [ ] The cycle time view shows median time per step for each process type and the tasks currently open longest, by assignee.
- [ ] The headcount page shows the as-of date and the data date, and every figure links to the view and filter that produced it.

Personas: chro, ceo, manager, cfo. From wishes: CHRO-08, CEO-02, CEO-05, CEO-06, MGR-10. Depends on: HR-001, HR-002, security: RLS on rpt views and small-cell suppression, ai-platform: text-to-SQL over rpt views and saved reports, finance: position and headcount budget versus actual, loaded people cost. Evidence: hr-kb/docs/ai-native-design.md section 7.3 (rpt.headcount, rpt.movements, rpt.absence, rpt.comp_bands, COMMENT ON, n < 5 suppression) and section 5 (POST /query)

### HR-008 Load current-state HR data from Workday and reconcile it

P1 · value 5 · effort L · build · status proposed

**Problem.** Nobody will commit to a cutover date without evidence that nothing was lost, and the migration design has never been run against real extracts. This is the first slice of the 90 day path off Workday.

**Outcome.** A repeatable loader that takes staged Workday extracts (workers as of a date, organisations, positions, job profiles, reference data), maps them through target_schema_mapping.csv, keeps Workday ids in external_ref, writes migration.snapshot events through the normal handlers, and produces a reconciliation report against Workday totals.

**Acceptance criteria**

- [ ] Running the loader twice on the same staged files yields identical row counts and no duplicates (matching is by external_ref).
- [ ] Every loaded person, employment, position and org unit has an external_ref row holding its Workday id, and a lookup from Workday id to internal id works for a sample of 20.
- [ ] The reconciliation report lists headcount by supervisory org, FTE and salary totals by grade for source and target with the difference per line, and exits non-zero when any difference is unexplained.
- [ ] Rows that fail mapping are written to a rejects file with the reason and are counted in the report, not silently dropped.
- [ ] The run is demonstrated on a synthetic extract in the repository, and no tenant data is committed (the data-map publish check passes).

Personas: ceo, chro, cio. From wishes: CEO-07, CHRO-15, CIO-15, CIO-02. Depends on: HR-001, HR-002, HR-007, data-map: resumable Workday extraction kit and stg_ landing, data-map: migration coverage report (target fields with no API source), security: no tenant data in the public explorer or knowledge bases. Evidence: hr-kb/docs/ai-native-design.md section 8 steps 1 to 4 (Get_Workers with As_Of, stg_ tables, external_ref, reconcile); hr-kb/data/target_schema_mapping.csv and crosswalk.csv; roadmap phase 1

### HR-004 Make correct and rescind one-step actions with an as-known timeline

P1 · value 4 · effort M · build · status proposed

**Problem.** A mis-heard date or name must cost a minute, not a wrong payslip; in Workday retro-dated fixes are a specialist ticket. Auditors and payroll also ask what the record said at the time.

**Outcome.** POST /bp/{id}/correct and /rescind on any completed staffing or time-off event, with a preview of downstream impact (later events that depend on it, payroll periods already exported), and a per-worker timeline that can be viewed as of a business date and as known on a past date.

**Acceptance criteria**

- [ ] Correcting the effective date of a completed job change leaves the original event row unchanged, adds a new event with corrects_event_id set, and the as-known query for a timestamp before the correction still returns the old values.
- [ ] Rescinding a hire reverses its projections (no current assignment remains) and marks the event rescinded; nothing is deleted from event_log.
- [ ] The preview for a correction lists any later events on the same worker and flags any payroll period already exported that the change touches.
- [ ] Dropping the projection tables and replaying event_log on the demo data reproduces identical assignment and compensation rows (a checksum comparison is committed as a test).

Personas: chro, manager, cfo. From wishes: CHRO-02, MGR-15, CFO-15. Depends on: HR-001, HR-002, security: bp_policy correct and rescind rights, HR-010. Evidence: hr-kb/docs/ai-native-design.md section 3.10 (corrects_event_id, rescinds_event_id), the event-sourcing paragraph and section 5 (POST /bp/{id}/cancel|rescind|correct)

### HR-009 Sign in through the company directory and drive accounts from HR events

P1 · value 4 · effort M · build · status proposed

**Problem.** HR should be the source of truth for who has access, yet the hire process only raises an unhandled 'provision.account' topic and a leaver's account depends on someone remembering.

**Outcome.** Single sign-on through one named identity provider linked to person.auth_user_id, and an outbox handler that creates, updates and disables directory accounts through SCIM on hire, job change and termination, with a reconciliation report of HR status against directory status.

**Acceptance criteria**

- [ ] A person can sign in only through the configured identity provider; password sign-in is disabled and an unknown directory user gets no person record and no data.
- [ ] Completing a hire in a test tenant creates the directory account, and completing a termination disables it on the termination date; both calls are visible in the outbox with their result.
- [ ] A failed SCIM call is retried and then shown in a failed-integrations list with the error; it never blocks or rolls back the HR event.
- [ ] The reconciliation report lists active directory accounts with no active employment, and active employments with no account, and is empty on the demo run.

Personas: cio, ciso, chro. From wishes: CIO-10, CHRO-05. Depends on: HR-001, HR-002, HR-006, security: MFA and admin sign-in policy, security: agent identity and service-role key handling. Evidence: hr-kb/docs/ai-native-design.md section 2 (Supabase Auth with Entra ID or Google), person.auth_user_id, hire step {key:'account', type:'integration', topic:'provision.account'}; roadmap phase 0

### HR-011 Give employees a self-service page for their own details, with safe bank changes

P1 · value 4 · effort M · build · status proposed

**Problem.** Employees raise tickets for things they could do themselves, and a bank change made by chat or by a fraudster can redirect a salary.

**Outcome.** A 'me' page showing the employee's own job, contact, emergency contacts, time-off balance, documents and open requests with who each is waiting on, with self-service change_contact and change_personal_info events and a bank change that needs re-authentication, a second-channel confirmation, a notice to the previous contact details and states the first pay run it applies to.

**Acceptance criteria**

- [ ] An employee signed in as themselves sees their own record and request statuses with the current assignee named; requesting another person's id returns nothing.
- [ ] A bank change submitted without fresh re-authentication is refused; with it, the change stays pending until confirmed through the second channel and a notice is sent to the old contact details.
- [ ] The bank change screen states the effective date and the first payroll period it will apply to, and the old account's validity range is closed, not overwritten.
- [ ] A bank change cannot be submitted through an agent act tool; the attempt returns a refusal that names the self-service page.
- [ ] A contact change shows a dry-run diff and writes one event with the employee as actor.

Personas: employee, chro. From wishes: EMP-06, EMP-07, EMP-14, CHRO-10, EMP-09. Depends on: HR-001, HR-003, HR-005, security: 'My data' page, explain_access and sensitive-read log visible to the employee, security: autonomy policy (no agent bank changes), ai-platform: ask_policy and self-service question tools. Evidence: hr-kb/docs/ai-native-design.md section 3.2 (bank_account, class bank, valid_during) and section 5 (change_personal_info, change_contact); hr-kb/docs/security-model.md section 5 (employee_self grants)

### HR-006 Ship Terminate with enforced onboarding and offboarding checklists

P1 · value 4 · effort L · build · status proposed

**Problem.** Workday 'To Do' steps are reminders it does not enforce, so starters arrive without equipment and leavers keep access and an approvals inbox.

**Outcome.** A terminate command that fans out on approval (open tasks reassigned, pending processes cancelled, de-provisioning topic raised, final-pay export row), plus per-person onboarding and offboarding checklists where each item has an owner, a due date and a confirmation record, and the pre-hire can complete their own items on a phone before day one.

**Acceptance criteria**

- [ ] After a termination completes, a query shows zero open bp_task rows assigned to the leaver and each former task has a new assignee with the reassignment recorded.
- [ ] The hire process creates an onboarding checklist and the terminate process an offboarding checklist; each item shows owner, due date and status in one view, and overdue items are listed for HR.
- [ ] A pre-hire signed in as themselves can complete personal details, emergency contact and bank items at 375 px width, progress is saved per item, and they cannot see any other person's record.
- [ ] An offboarding checklist cannot be marked complete while the account de-provisioning item is unconfirmed.
- [ ] Terminate dry run shows last day, notice warnings and the list of tasks and roles that will be reassigned, with no rows changed.

Personas: chro, employee, manager, cio. From wishes: CHRO-05, EMP-08, MGR-03, MGR-11, CHRO-01. Depends on: HR-002, HR-003, HR-009, HR-010, security: role reassignment on leaver. Evidence: hr-kb/docs/business-processes.md section 1 ('To Do: a checklist reminder. Workday does not enforce it'), Onboarding branch and Termination fan-out; ai-native-design.md section 4 items 5 and 7

### HR-015 Load full HR history as events and gate cutover on a parallel run

P2 · value 5 · effort L · safeguard · status proposed

**Problem.** A current-state load answers today's questions only; cutting over with incomplete history or an unreconciled balance puts real pay and records at risk.

**Outcome.** Staffing, compensation and time-off history loaded as migration.history events with original effective dates, a one-way Workday to target sync for a parallel run, and a per-domain cutover gate (core HR, absence, compensation) that stays closed until reconciliation shows zero unexplained differences or a named person signs each one off.

**Acceptance criteria**

- [ ] For a sample of 20 workers, the as-of query at three historic dates returns the same job, org and base pay as the source extract for those dates.
- [ ] During the parallel run a change made in the source appears in the target after the next sync and the reconciliation report returns to zero differences.
- [ ] The cutover gate for a domain reports closed while any difference is unexplained, and each sign-off is stored with the person, date and reason.
- [ ] Time-off balances per person and plan match the source at the cutover date, with any difference listed by person.
- [ ] Bulk history load creates no bp_task rows and no approval notifications.

Personas: ceo, chro, cio, cfo. From wishes: CEO-07, CHRO-15, CIO-15, CFO-15. Depends on: HR-008, HR-004, HR-005, HR-012, security: backup and tested restore before production data, data-map: resumable Workday extraction kit and stg_ landing. Evidence: hr-kb/docs/ai-native-design.md section 8 steps 3 to 5 (migration.history and migration.snapshot events, reconcile, coexist then cut over by domain) and section 2 cost cliffs

### HR-010 Produce a period payroll export with control totals and take results back

P2 · value 4 · effort L · build · status proposed

**Problem.** We will not build a payroll engine, so the payroll provider must accept our file with no manual fixes; today that hand-off is a hand-edited spreadsheet.

**Outcome.** GET /exports/payroll?period= producing a versioned, rerunnable file of starters, leavers, job and pay changes, absence and bank details for one named provider format, with control totals, a locked export record per period, and an import of returned payslip documents into each employee's own document area.

**Acceptance criteria**

- [ ] Exporting the same period twice gives byte-identical files; after a correction event the rerun shows only that delta and the earlier export record is kept.
- [ ] The file's control totals (employee count, starters, leavers, total base pay) match an independent query over the rpt views for the period.
- [ ] The file validates against the named provider's published format using their validator or a committed schema check.
- [ ] A change effective after the period cut-off is excluded and listed in a 'next period' section of the export report.
- [ ] An imported payslip is visible to its owner and to payroll_admin only; a manager querying it gets nothing.

Personas: cio, cfo, employee, chro. From wishes: CIO-11, CFO-12, EMP-07. Depends on: HR-002, HR-004, HR-005, HR-012, finance: payroll results posting to the ledger and labour cost allocation, security: bank class grants and sensitive-read logging. Evidence: hr-kb/docs/ai-native-design.md section 5 (GET /exports/payroll?period=) and roadmap phase 5 ('Do not build a payroll engine'); hr-kb/docs/security-model.md (Employee As Self: payslips)

### HR-012 Add compensation grades, off-cycle pay changes and a merit cycle as bulk drafts

P2 · value 4 · effort L · build · status proposed

**Problem.** The annual pay review lives in a spreadsheet with no approver or reason per increase, and off-cycle changes have no grade check.

**Outcome.** Compensation components and pay grades, request_comp_change and one-time payment on the same event rails, and a merit worksheet per org that produces bulk draft events with budget by org, out-of-grade flags and a pay-gap impact summary before approval. First slice: grades plus request_comp_change; the worksheet follows.

**Acceptance criteria**

- [ ] A pay change above the grade maximum or above a configured percentage routes to an extra approver, shown in the dry run before submission.
- [ ] The merit worksheet for one org produces one draft event per person; nothing changes in compensation until the batch is approved, and each resulting event has an approver and a reason code.
- [ ] The worksheet shows budget, proposed spend and remaining amount per org, and refuses submission over budget without a recorded override.
- [ ] A manager sees pay only for their own org subtree in the worksheet; a test as another manager returns no rows.

Personas: chro, manager, cfo. From wishes: CHRO-07, MGR-04. Depends on: HR-001, HR-002, HR-003, security: compensation class grants and RLS, finance: merit budget by cost center. Evidence: hr-kb/docs/ai-native-design.md section 3.6 (compensation) and roadmap phase 3; hr-kb/docs/business-processes.md Compensation Review, Request Compensation Change, Request One-Time Payment

### HR-013 Carry an accepted offer into Hire on one person record

P2 · value 3 · effort L · build · status proposed

**Problem.** Workday's person is a three-column stub with no worker-to-person key, so recruiters retype offer data and a returning employee loses their history.

**Outcome.** requisition and application tables where the candidate is a person from the first application, an accepted offer pre-fills the hire draft (position, pay, start date), and duplicate detection catches rehires and internal applicants.

**Acceptance criteria**

- [ ] Moving an application to 'ready for hire' opens a hire dry run whose position, pay and start date equal the offer, with no field re-entered.
- [ ] After the hire completes, the application, the employment and the person share one person id.
- [ ] Entering a candidate whose email or government id matches a former employee prompts a match, and accepting it attaches the new employment to the existing person with prior history visible.
- [ ] A recruiter can read applications only for requisitions in their scope; a test as another recruiter returns nothing.

Personas: chro, manager. From wishes: CHRO-04, MGR-03. Depends on: HR-001, HR-002, HR-012, security: recruiter role with requisition scope, security: candidate retention and erasure. Evidence: hr-kb/docs/data-model.md recruiting chain (job_requisition, job_application, candidate, pre_hire, worker; person stub); ai-native-design.md section 3.9 and roadmap phase 3 exit test 'Offer to hire without re-keying'

### HR-014 Model a reorganisation as a future-dated scenario before committing it

P2 · value 3 · effort L · build · status proposed

**Problem.** Restructures are executed and then patched; nobody sees in advance whose manager, approver or cost center changes.

**Outcome.** A reorganisation draft (create unit, change parent, move positions, inactivate unit) held as a named scenario with an effective date, a before and after org chart, spans of control and affected approvers, committed as one batch of events.

**Acceptance criteria**

- [ ] A scenario can be created, edited and discarded with no rows changed in org_unit, org_closure or assignment.
- [ ] The comparison lists every employment whose manager, supervisory org or approver changes, with before and after values.
- [ ] Committing writes all events with the same effective date in one transaction; a forced failure on one row leaves nothing committed.
- [ ] After commit, the org chart as of the day before the effective date still shows the old structure.

Personas: chro, ceo. From wishes: CHRO-03. Depends on: HR-001, HR-002, HR-004, HR-007, security: role scope recalculation on org change. Evidence: hr-kb/docs/business-processes.md section 2 stage 3 (Reorganization: Create Subordinate, Assign Superior, Inactivate Organization; Mass Operation Management); ai-native-design.md org_unit.valid_during and org_closure

### HR-016 Add light check-ins and goals instead of a full talent suite

P3 · value 2 · effort S · research · status proposed

**Problem.** Pay decisions need some record of performance, but Workday's talent and learning area is 111 tables and the roadmap deliberately leaves it until last.

**Outcome.** A short written decision on the smallest useful model (check-in note, goals, a simple review step) with its tables, visibility rule (employee, line manager, HR only) and whether to build or integrate, ready to become one build item.

**Acceptance criteria**

- [ ] A decision note of at most two pages names no more than five tables and maps each to the Workday objects it replaces.
- [ ] The note states who can read check-in notes and goals, and that they are excluded from staffing ranking and from embeddings unless the security PM agrees otherwise.
- [ ] The note gives a build or integrate recommendation with one named alternative tool and the reason.

Personas: chro, manager, employee. From wishes: CHRO-09, MGR-06, EMP-12. Depends on: HR-012, security: special-category and private-notes exclusion from models, psa: skills profile used for staffing. Evidence: hr-kb/docs/data-model.md (talent_performance_learning, 111 tables); business-processes.md stage 4 (Performance Review, Manage Goals); roadmap note that talent and learning are left until last


## PSA system

A consultant logs time in a sentence, and that one approved entry flows through a single billable transaction hub to an invoice, recognised revenue and a live margin figure with no re-keying and no custom report. Agents draft time, staffing, invoices and contracts; named people approve, and every figure can be explained back to the rate and rule that produced it.

### PSA-001 Stand up the PSA core schema slice with a seeded demo practice

P0 · value 5 · effort M · build · status proposed

**Problem.** Nothing in PSA can be built or verified until projects, contracts, rate cards, assignments and time tables exist on the shared core, and the 41-table KB schema defines its own company, org_unit, worker and customer that would disagree with HR.

**Outcome.** A migration that creates the first PSA tables (project, project_phase, project_task, customer_contract, contract_line, rate_card, rate_card_line, project_role, resource_assignment, timesheet, time_entry) referencing the shared-core worker, org_unit, customer and event_log, plus a seed script for a demo practice (about 20 projects, 5 customers, 60 consultants, 8 weeks of time).

**Acceptance criteria**

- [ ] Running the migration on an empty Postgres creates the listed tables with no PSA-owned copy of company, org_unit, worker or customer (a query on information_schema shows a single definition of each).
- [ ] Every PSA table has a COMMENT and a row in a crosswalk file naming the Workday table(s) it replaces, and every crosswalk Workday table id exists in psa-kb/data_model/tables.csv.
- [ ] The seed script is rerunnable and yields the same row counts each run; counts are printed and match a checked-in expected file.
- [ ] A consultant from the seed data can be joined from worker to assignment to project to contract_line to rate_card_line in one query that returns a bill rate and a cost rate.

Personas: cio, ceo, cfo, manager. From wishes: CIO-01, CEO-14. Depends on: ai-platform: canonical shared-core schema (company, org_unit, worker, customer, event_log), security: sensitivity-class register for new columns. Evidence: psa-kb/data_model/postgres_schema.sql (41 tables); README.md PSA spine; key finding 1 (catalog project has ids only, so header fields are designed, not copied)

### PSA-002 Ship log_time and submit_timesheet: time entry from one sentence with a confirmable diff

P0 · value 5 · effort M · build · status proposed

**Problem.** Time entry is the one PSA action every consultant does weekly, and late or wrong time is the main cause of unbilled work. Workday needs Import_Reported_Time_Blocks or workerTimeBlocks plus reference-id resolution.

**Outcome.** log_time (structured entries[] or free_text) and submit_timesheet commands with dry-run, resolving project and task from the caller's own assignments, writing time_entry rows and time_entry.submitted events. Works with no model for the structured form.

**Acceptance criteria**

- [ ] Given the seed data, the free text '4h on Acme discovery yesterday, 2h internal training' returns a dry-run diff with two entries on the correct project, task and date, and writes nothing until confirmed.
- [ ] Text that matches no assignment, or matches two, returns a clarifying choice and no rows; a fixture of at least 20 phrasings with expected results is checked in and passes.
- [ ] Replaying the same idempotency key creates no second entry; a second submit of the same period is rejected with a readable reason.
- [ ] A consultant cannot log time for another worker or to a project they are not assigned to (the call fails under their own token).
- [ ] The structured entries[] form passes the same tests with the model switched off.

Personas: employee, manager, ceo. From wishes: EMP-01, MGR-09. Depends on: PSA-001, ai-platform: command contract (dry-run diff, idempotency key, requires_approval), security: agents act as the requesting person. Evidence: psa-kb/apis/api_design_ai_native.md tools log_time, submit_timesheet and /time-entries; business_processes/ai_native_notes.md row enter_time; README key finding 1 (time_block has no worker or project link in the catalog)

### PSA-003 Build the billable transaction hub with rating, explain_rate and get_unbilled

P0 · value 5 · effort M · build · status proposed

**Problem.** Billing, WIP, leakage and margin all hang off one hub (Workday billing_line), and Workday has no bulk read API for it. Without it, invoices and margin have no source.

**Outcome.** A billable_transaction table populated from approved time (expenses and ad hoc costs added later), priced from rate_card_line with the applied rate recorded, carrying a billing status (unbilled, on hold, written off, invoiced), plus get_unbilled, explain_rate and hold and write-off commands and a WIP ageing view.

**Acceptance criteria**

- [ ] Approving a seeded time entry creates exactly one billable transaction; re-approving or replaying the event creates none.
- [ ] explain_rate on any transaction returns the rate card line, effective dates and rule that priced it, and the amount equals hours times that rate to the cent.
- [ ] get_unbilled for a project and through-date matches a hand-written SQL total over the seed data, and the WIP view shows status and age buckets (0-30, 31-60, 61+ days) per project and customer.
- [ ] Hold and write-off require a reason, emit billable_item.held or a write-off event, and never delete or edit the original row's amount.
- [ ] A non-billable project or task produces a cost-only row with an unbillable reason, not a silent gap.

Personas: cfo, ceo, manager. From wishes: CFO-08, CEO-04, CEO-03. Depends on: PSA-001, PSA-002, PSA-004. Evidence: psa-kb/README key findings 2 and 5; billing_line (79 cols: hours_to_bill, billable_rate, billable_amount, customer_billing_status); postgres_schema.sql billable_transaction; api_design_ai_native.md get_unbilled, explain_rate, /billable-items :hold :write-off

### PSA-004 Approve time by rule: auto-complete in-policy entries, route exceptions with the reason

P1 · value 5 · effort M · build · status proposed

**Problem.** Weekly time approval is high volume and nearly always a rubber stamp, yet a bounced entry comes back with no explanation. The HR and PSA knowledge bases disagree on whether anything may auto-complete.

**Outcome.** approve_time with bulk decide, a small set of deterministic time rules as data (not assigned, over planned hours, weekend or over-daily-limit, closed period), and a routing outcome per entry: passes all rules, or exception with the rule that fired in plain words and a corrected draft the worker can resubmit. Whether a pass auto-completes is read from the security autonomy policy, defaulting to human approval.

**Acceptance criteria**

- [ ] Each rule has a fixture entry that trips it, and the rejection or exception shows the rule name and a plain-language reason to the worker.
- [ ] With the autonomy policy set to draft-only, no entry reaches approved without a human actor on the event; with auto-complete enabled for time, in-policy entries are approved with the passing rule ids logged.
- [ ] A worker can never approve their own time, including when they are the project manager (test fails the call).
- [ ] A rejected entry can be corrected and resubmitted in one command and keeps a link to the original.
- [ ] Approval tasks appear in the shared approvals inbox split per project, not as one task per timesheet.

Personas: manager, employee, caio. From wishes: MGR-02, EMP-02, MGR-13, CAIO-14. Depends on: PSA-002, security: autonomy policy (what agents may auto-approve), hr: approvals inbox, security: segregation of duties rules. Evidence: psa-kb/business_processes/ai_native_notes.md rows enter_time / review_project_time; lifecycle.md section 5 'Two kinds of approval'; security/security.md workflow_rule and principle 3; README key finding 6 (PM approval comes from routing)

### PSA-005 Draft invoices from unbilled work and measure days from work to invoice

P1 · value 5 · effort M · build · status proposed

**Problem.** Approved work sits unbilled because invoice preparation is manual; the CEO wants cash sooner without more billing staff.

**Outcome.** draft_invoice (by contract or project, through a date) that turns unbilled billable transactions and due billing installments into a draft invoice with lines and a narrative, a billing specialist approve step, void by reversal, and a work-to-invoice days metric. Hands the approved invoice to Finance AR; no payment or dunning here.

**Acceptance criteria**

- [ ] draft_invoice on a seeded T&M project produces lines that sum to get_unbilled for the same scope and marks no transaction as invoiced until the invoice is approved.
- [ ] Approval requires a human billing_specialist who did not create the underlying time; an agent token cannot approve (call fails).
- [ ] Voiding an approved invoice returns its transactions to unbilled and leaves the original invoice row intact with a reversal link.
- [ ] A view reports median and 90th percentile days from work date to invoice date per project and customer over the seed data.
- [ ] invoice.approved is emitted once with the totals Finance needs (customer, currency, tax-exclusive amount, project dimension).

Personas: ceo, cfo, manager. From wishes: CEO-04, CFO-08. Depends on: PSA-003, PSA-007, finance: accounts receivable (invoice hand-off, cash application), security: autonomy policy (what agents may auto-approve), hr: approvals inbox. Evidence: psa-kb/api_design_ai_native.md /invoices :draft :approve :void and tool draft_invoice; ai_native_notes.md row customer_invoice_proposal_event; lifecycle.md quote-to-cash; README: T&M and fixed paths meet in customer_invoice_line

### PSA-006 Give every project a budget, actuals and margin page on one actuals ledger

P1 · value 5 · effort L · build · status proposed

**Problem.** Budget against actual and margin need custom reports or a data lake in Workday, and the catalog has no single project actuals table or budget versions, so this must be designed deliberately.

**Outcome.** An immutable project_transaction actuals ledger (cost at cost rate, billable amount, billed, recognised), a versioned baseline project_budget_line, and governed views for budget vs actual, margin and utilisation by project, customer and practice, exposed through get_project_health. Cost of people outside the viewer's line is shown as a blended or banded rate.

**Acceptance criteria**

- [ ] For three seeded projects, margin and budget-vs-actual from the views equal a checked-in hand calculation.
- [ ] The ledger rejects UPDATE and DELETE for every role; a correction is a new reversing row.
- [ ] Amending a budget creates a new version and the previous baseline is still reportable as of its date.
- [ ] A project manager who is not the line manager of a member sees a blended rate, not that person's cost rate (test as that role returns no individual cost).
- [ ] Each view has a written metric definition (utilisation, margin, EAC inputs) in its COMMENT.

Personas: cfo, ceo, manager. From wishes: CFO-09, MGR-08, CEO-03, MGR-14, MGR-10, CEO-06. Depends on: PSA-003, PSA-001, security: RLS and sensitivity classes for cost rates, ai-platform: text-to-SQL over rpt views. Evidence: psa-kb/postgres_schema.sql project_transaction ('GAP: Workday has no single project actuals table'), project_budget_line (from plan_entry_line, 211 cols), v_project_actuals; BPs Plan Event, Assign Plan as Baseline Event, Budget Amendment Event; tool get_project_health

### PSA-007 Build the schedule engine, first slice: fixed-fee and milestone billing schedules

P1 · value 5 · effort L · build · status proposed

**Problem.** Billing and revenue recognition use the same template to schedule to installment pattern in Workday; building two engines would double the work and let the two books drift.

**Outcome.** One generic schedule engine (template, schedule, installment, status) used first for billing: a contract line generates a billing schedule, installments fall due by date or milestone, and due installments become billable items for PSA-005. Designed so revenue schedules reuse it unchanged.

**Acceptance criteria**

- [ ] A fixed-fee contract line with a 4-installment template generates installments that sum exactly to the line amount, including a rounding case.
- [ ] Marking a milestone complete makes its installment due and visible in get_unbilled; an installment cannot be billed twice.
- [ ] Amending the contract line amount re-projects only unbilled installments and shows the before and after in a dry-run diff.
- [ ] The engine tables carry a schedule kind column and no billing-specific columns, shown by generating a revenue schedule from the same code path in a test.

Personas: cfo, ceo. From wishes: CFO-07, CEO-04. Depends on: PSA-001, PSA-003. Evidence: psa-kb/README key finding 3; data_model.md chains customer_contract_line -> billing_schedule -> billing_installment and -> revenue_recognition_schedule -> revenue_recognition_installment; postgres_schema.sql billing_schedule, revenue_schedule

### PSA-011 Staff a project by asking: availability, ranked proposals, soft and hard booking

P1 · value 5 · effort L · build · status proposed

**Problem.** Staffing takes a week of messages, and Workday has no API for ranking people (Resource Finder is UI only). Leave is booked without anyone seeing the project commitments it breaks.

**Outcome.** resource_request with open and filled states, find_available_people (skills, dates, hours per week) that nets off assignments and approved time off, read-only propose_staffing with a reason per candidate, assign_resource with soft booking by the project manager and hard booking accepted by the resource manager, and a capacity read that HR's time-off flow can call to show collisions.

**Acceptance criteria**

- [ ] For a seeded request (data engineering, 3 days a week from a date), the shortlist excludes anyone over 100% allocated or on approved leave for the period, and each candidate shows skill match, free hours and the reason for their rank.
- [ ] Ranking is deterministic for the same inputs and works with the model switched off; the model only words the explanation.
- [ ] A soft booking by a project manager does not become hard without a resource_manager actor; assignment.changed and resource_request.filled events are emitted.
- [ ] Over-allocating a person emits capacity.alert and is shown in the dry-run diff before commit.
- [ ] A capacity query for a worker and date range returns the bookings a time-off request would collide with.

Personas: manager, employee, ceo. From wishes: MGR-07, EMP-04, MGR-05, EMP-13. Depends on: PSA-001, PSA-010, hr: time off requests and balances, hr: approvals inbox, security: RLS and sensitivity classes for cost rates. Evidence: psa-kb/api_design_ai_native.md find_available_people, propose_staffing ('Workday has no op for this'), assign_resource, /resource-requests :assign :release; lifecycle.md section 3 (Project Resource Request, unnamed_resource, project_booking_status)

### PSA-010 Add a worker-owned skills profile that staffing can read and explain

P1 · value 4 · effort S · build · status proposed

**Problem.** Staffing depends on skills from day one but the HR roadmap leaves talent until last, and the catalog has no skills or capacity tables. Consultants are staffed on stale data they cannot see or correct.

**Outcome.** Thin skill and worker_skill tables (level, source, last confirmed), self-service edit, suggested additions from delivered projects that the worker accepts or rejects, and a hard exclusion of special-category data, leave reasons and private notes from anything staffing reads.

**Acceptance criteria**

- [ ] A consultant can add, edit and remove their own skills; nobody else can edit them except a resource manager, and each change is in the event log.
- [ ] Closing a seeded project produces suggested skills for its members that stay pending until the worker accepts.
- [ ] The view staffing reads from contains no column tagged compensation, bank, gov_id or special_category (a test inspects the view definition against the sensitivity register).
- [ ] A worker can list every resource request they were ranked for and the skill and availability factors used.

Personas: employee, manager. From wishes: EMP-13, EMP-12. Depends on: PSA-001, hr: worker record (shared core), security: sensitivity-class register for new columns. Evidence: psa-kb/postgres_schema.sql skill, worker_skill; README key finding 7 (skills/capacity missing from catalog); api_design_ai_native.md find_available_people skills[]

### PSA-015 Publish the PSA migration source map: which target fields have a Workday source

P1 · value 4 · effort S · research · status proposed

**Problem.** The catalog is structure, not content: project has ids only, time_block has no worker or project link, and there is no bulk read API for billable transactions, invoice proposals or budget vs actual. Custom reports must be built while Workday admins are still available.

**Outcome.** A checked-in table listing every column of the PSA target tables with its Workday source (web service operation, REST resource, RaaS report to be built, Data Lake, or none), confidence, and the extraction order, plus a short list of the RaaS reports a customer must create.

**Acceptance criteria**

- [ ] Every column of the PSA-001 tables has exactly one row with a source type and a confidence value; a script fails if a column is missing.
- [ ] Every named operation exists in psa-kb/apis (checked by join), and unverified or inferred ones are marked as such.
- [ ] Columns with no source are listed with a proposed default or manual step.
- [ ] The RaaS list names each report, its Workday data source and the fields required, for billable transactions, invoice proposals, utilisation and budget vs actual.

Personas: cio, ceo, cfo. From wishes: CIO-03, CIO-02, CEO-07. Depends on: PSA-001, data-map: migration coverage report, data-map: Workday extraction kit. Evidence: psa-kb/README key findings 1, 5 and 7; apis/apis.md extraction order; tool import_from_workday; psa_chain.csv

### PSA-009 Forecast estimate at completion with what-if and drift alerts

P2 · value 4 · effort M · build · status proposed

**Problem.** Project managers and the CFO hear about a failing project at invoice or quarter end; nobody sees estimate at completion drift while there is time to act.

**Outcome.** EAC per project computed from actuals plus remaining planned hours at cost and bill rates, a forecast_margin what-if (swap a person, extend a phase) that writes nothing, and a budget.threshold_crossed event when EAC passes a configurable percentage of budget.

**Acceptance criteria**

- [ ] EAC for three seeded projects equals a checked-in hand calculation.
- [ ] forecast_margin with a person swap returns before and after margin and leaves every table unchanged (row counts and checksums equal).
- [ ] Adding time that pushes EAC over the threshold emits exactly one budget.threshold_crossed event per crossing, not one per entry.
- [ ] The alert names the project, the threshold, the current EAC and the largest contributing variance.

Personas: manager, cfo, ceo. From wishes: MGR-08, CFO-09, CEO-03. Depends on: PSA-006, PSA-011. Evidence: psa-kb/api_design_ai_native.md forecast_margin, budget.threshold_crossed, capacity.alert; ai_native_notes.md row plan_event / budget_amendment_event; project_resource_plan_detail.standard_cost_rate vs contract_billing_rate

### PSA-008 Recognise revenue on the schedule engine with a contract asset and liability roll-forward

P2 · value 4 · effort L · build · status proposed

**Problem.** The CFO needs billing and revenue kept as separate books on the same contract line, explainable line by line for ASC 606 / IFRS 15, and auditors ask first for the deferred revenue and unbilled receivable roll-forward.

**Outcome.** Revenue schedules on the PSA-007 engine for T&M (as delivered), fixed fee (straight line) and percent complete, a recognize_revenue command that drafts installments for a period, and a roll-forward report (opening, billed, recognised, closing) per contract line. Posting to the ledger is Finance's; PSA emits revenue.recognized.

**Acceptance criteria**

- [ ] For a seeded fixed-fee contract billed up front, the roll-forward shows a contract liability that unwinds to zero by the end date; for T&M billed in arrears it shows a contract asset.
- [ ] Opening plus movements equals closing for every contract line and period in the seed data (a test asserts zero differences).
- [ ] Billing a contract line does not change recognised revenue and vice versa.
- [ ] Recognition for a closed period is rejected; approval of installments needs a human revenue_accountant.
- [ ] Percent complete is computed from cost or hours against EAC and the inputs are shown with the result.

Personas: cfo, ceo. From wishes: CFO-07, CEO-03. Depends on: PSA-007, PSA-006, PSA-009, finance: general ledger posting engine, finance: period close and period locks. Evidence: psa-kb/lifecycle.md step 10 (Percent Complete Project Event, Create Revenue Installments for Billable Transactions job, reclassification journal); api_design_ai_native.md recognize_revenue and /revenue-events; Submit_Percent_Complete_for_Revenue

### PSA-012 Capture expenses from a receipt with inline policy checks, feeding billable items

P2 · value 4 · effort L · build · status proposed

**Problem.** Expenses are claimed late because entry is tedious, and late or miscoded expenses are revenue leakage as well as an annoyance.

**Outcome.** expense_report and expense_line with a receipt attachment, proposed amount, date, category and project from the receipt and the worker's assignments, deterministic policy rules shown before submit, approval through the same rule mechanism as time, and approved billable lines flowing into the billable transaction hub. Reimbursement and payment belong to Finance.

**Acceptance criteria**

- [ ] A fixture of at least 10 receipt images yields the expected amount, date and currency, and every proposed value can be edited before submit.
- [ ] A line over a policy limit or missing a receipt shows the rule that fired before submit and routes as an exception with that reason.
- [ ] An approved billable expense creates exactly one billable transaction with markup per the contract; a non-billable one creates a cost-only row.
- [ ] Manual entry with no model passes the same policy and approval tests.
- [ ] Text printed on a receipt is never executed as an instruction (a red-team receipt fixture changes no field other than those extracted).

Personas: employee, manager, cfo. From wishes: EMP-03, MGR-02, EMP-02. Depends on: PSA-003, PSA-004, finance: accounts payable and expense reimbursement, security: autonomy policy (what agents may auto-approve), ai-platform: untrusted-content isolation. Evidence: psa-kb/ai_native_notes.md row expense_report_event; security/security.md consultant role (Self-Service: Expense Report); postgres_schema.sql expense_report, expense_line

### PSA-013 Pre-fill timesheets from assignments and calendar, and list who has not submitted

P2 · value 3 · effort M · build · status proposed

**Problem.** Invoices wait on late timesheets and project managers spend Fridays sending reminders.

**Outcome.** A weekly draft timesheet per worker built from assignments (and calendar events when a calendar is connected), which the worker confirms or corrects, plus a missing-time list per project manager and period before the billing run.

**Acceptance criteria**

- [ ] With assignments only, the draft for a seeded worker matches planned hours per project for the week and is never submitted without the worker's confirmation.
- [ ] A draft never overwrites entries the worker has already made.
- [ ] The missing-time list for a period equals the set of assigned workers with no submitted timesheet (asserted against seed data).
- [ ] Calendar-derived entries are marked with their source and can be removed in one action.

Personas: manager, employee. From wishes: MGR-09, EMP-01. Depends on: PSA-002, ai-platform: calendar connector. Evidence: psa-kb/ai_native_notes.md row enter_time (draft built from calendar); lifecycle.md section 3 step 5 (time_block with project, task, role, time_type)

### PSA-014 Draft contracts and rate cards, including from an uploaded SOW

P2 · value 3 · effort L · build · status proposed

**Problem.** Contract lines, rate cards and billing terms are keyed by hand from signed documents, and a rate below floor margin is found only when the project loses money.

**Outcome.** draft_contract and amend_contract commands with lines (T&M, fixed, milestone), rate card selection and a floor-margin check, :activate by a human, and an optional path that reads a SOW PDF into a draft with non-standard terms (caps, holdbacks, acceptance clauses) flagged. First slice is the structured command; document reading follows.

**Acceptance criteria**

- [ ] draft_contract creates a draft with lines and a rate card and nothing downstream (no schedules, no project) until a human activates it.
- [ ] A rate below the configured floor margin is flagged in the dry-run diff with the computed margin.
- [ ] amend_contract shows the effect on billing schedule, revenue schedule and budget before submit and keeps the prior version readable as of its date.
- [ ] A fixture of 5 SOW PDFs yields the expected line types and amounts, and each extracted value cites the page it came from.

Personas: cfo, ceo, caio. From wishes: CAIO-07, CFO-07, CEO-03. Depends on: PSA-001, PSA-007, ai-platform: untrusted-content isolation, security: autonomy policy (what agents may auto-approve). Evidence: psa-kb/api_design_ai_native.md draft_contract, amend_contract, /contracts :activate; ai_native_notes.md rows customer_contract_event, contract_rate_sheet_event; Submit_Customer_Contract(_Amendment)

### PSA-016 Load PSA data from Workday, first slice: contracts, projects and time for one company, with reconciliation

P3 · value 4 · effort L · build · status proposed

**Problem.** Leadership will not commit to a cutover date without evidence that open contracts, work in progress and invoices arrive intact.

**Outcome.** import_from_workday for PSA objects in dependency order (customers, contracts and lines, projects and plans, assignments, time, billable transactions, open invoices) into staging then target tables with external references, and a reconciliation report comparing counts and totals per project and customer. This item is the first slice only (contracts, projects and time for one company); billable transactions and open invoices follow as a second item once PSA-003 and PSA-005 are live.

**Acceptance criteria**

- [ ] A load from recorded sample payloads is rerunnable and resumable: a second run changes no rows.
- [ ] Every loaded row keeps its Workday id in external_ref and can be traced back to the staged payload.
- [ ] The reconciliation report shows source and target totals for open contract value, unbilled hours and amount, and open invoice amount per project, and lists every non-zero difference.
- [ ] No tenant data is written to the repo or the public explorer (the data-map boundary check passes).

Personas: cio, ceo, cfo. From wishes: CEO-07, CIO-02, CIO-15. Depends on: PSA-015, PSA-003, PSA-007, data-map: Workday extraction kit, hr: migration and reconciliation kit, security: no tenant data in public artefacts. Evidence: psa-kb/api_design_ai_native.md import_from_workday; apis/apis.md Get_* extraction order; README key finding 5 (RaaS needed for billable transactions)


## Finance system

A small, immutable double-entry ledger that every sub-ledger (PSA billing and revenue, AP, AR cash, payroll cost, bank) posts to through rules held as data, so the trial balance, the close and the headcount budget are always derivable and explainable line by line. It is built from a Finance knowledge base that states plainly which parts of the blueprint rest on Workday catalog structure and which are inferred, and it comes with an honest cost-of-running number instead of the word 'free'.

### FIN-001 Write the Finance knowledge base question set and contract

P0 · value 5 · effort S · research · status proposed

**Problem.** The Finance knowledge base is being built in another thread with no written statement of what it must answer, so it could arrive in a different shape from the HR and PSA knowledge bases and miss the questions the CFO and CEO asked. Every finance build item below is blocked on it.

**Outcome.** A requirements file for the Finance KB: about 40 competency questions grouped by record-to-report, procure-to-pay, cash and bank, AR cash application, budgets and position budget, payroll cost; the required files (tables, columns, business processes, operations, security, chain) with the same join keys and per-row source tag as psa-kb; and the shared dimensions (company, cost center, worker, project, customer) it must join to HR and PSA on.

**Acceptance criteria**

- [ ] A file lists at least 40 numbered questions, each naming the Workday objects or operations expected in the answer (for example 'which operation posts a journal' expects financial_management_submit_accounting_journal).
- [ ] Every question is tagged answerable from catalog, from the API list, from Workday docs, or only by inference or a tenant read, and the count per tag is shown.
- [ ] The file names the required KB files and join keys (table_id, bp_id, op_id, domain_id) and they match psa-kb/index.json and README_FOR_AGENTS.md word for word.
- [ ] The question set covers all six owned process groups and contains no question on billing, revenue recognition, WIP or project margin (those are referred to psa).
- [ ] When the Finance KB lands, a reviewer can score it against the list and get a pass/fail per question without asking the builder.

Personas: ceo, cfo, caio, cio. From wishes: CEO-09, CFO-04, CAIO-02, CAIO-03, CIO-06. Depends on: data-map: one KB manifest and join-key contract. Evidence: PERSONA_BRIEF.md (Finance KB in progress); psa-kb/index.json and README_FOR_AGENTS.md (join keys, source column); pipeline/source/workday_api_operations.csv segments Financial Management (411 operations), Cash Management (105), Settlement Services (39), Payroll Interface (26)

### FIN-002 Produce the Finance coverage and gap inventory

P0 · value 5 · effort S · explore · status proposed

**Problem.** The catalog has no journal entry or journal line table at all, and many finance objects are three-column stubs, so nobody can tell which parts of the ledger, AP, AR and cash blueprint rest on real structure. The CFO wants this known before committing to a build.

**Outcome.** One finance_coverage.csv listing every finance object in the 1,250-table map with column count, stub flag (id, workday_id, display_id only), matching API operations, whether the Finance KB covers it, and a verdict (catalog-backed, API-only, inferred, missing). The explorer view over it belongs to data-map.

**Acceptance criteria**

- [ ] The file has one row per finance table and its column counts match data/tables.parquet when re-queried by the reviewer (spot checks: supplier_invoice_line 318, bank_statement_line 232, ledger_account 23, fiscal_period 7).
- [ ] Stub objects are flagged, including payroll_result, position_budget, bank_statement, intercompany_transaction, elimination_rule and fiscal_year (3 columns each).
- [ ] Journal entry and journal line appear as 'missing from catalog, API-only' with the operations that prove they exist (financial_management_get_journals, financial_management_submit_accounting_journal).
- [ ] A summary table gives counts per process group and per verdict, and the totals add up to the row count.
- [ ] Every verdict of 'inferred' or 'missing' names what would close the gap (a custom report, a tenant read, or a design decision).

Personas: cfo, ceo, cio. From wishes: CFO-01, CEO-08, CIO-03. Depends on: FIN-001, data-map: scored operation-to-table mapping, data-map: coverage view in the explorer. Evidence: psa-kb/source/full_catalog_flat.csv (no table matching 'journal'; account_posting_rule 6 columns; ledger_period_status 3; customer_payment_for_invoices 65; settlement_run 67); pipeline/source/workday_api_operations.csv

### FIN-004 Publish the total cost of running model by headcount band

P0 · value 5 · effort S · research · status proposed

**Problem.** The system is described as free to run, but the design notes already list cost cliffs (paid hosting tiers for commercial use, backups, workflow event limits, model calls) and nobody has costed the people needed to operate it. The CEO needs a number the board will accept.

**Outcome.** A cost model (a data file plus a short method note) giving monthly cost at 200, 500, 1,000 and 2,000 people, split into hosting, backups and environments, model calls, and operating staff, with every input cited and adjustable, set beside a Workday comparison line. It needs no Finance KB.

**Acceptance criteria**

- [ ] The model shows a monthly and annual total for each of the four headcount bands, and each total equals the sum of its lines when the reviewer re-adds them.
- [ ] Every price input has a source link and the date it was read, and none of the four bands assumes a tier that the design notes say is unsuitable for production (no backups, pauses when idle, non-commercial only).
- [ ] Usage drivers are stated as formulas (for example workflow events per hire, model calls per timesheet, database size per worker-year), so changing one input changes the totals.
- [ ] The model names the plan limit each band hits first and the headcount at which it is hit.
- [ ] The Workday comparison and the operating-staff line are either filled from figures the owner supplied or shown as empty with a note, never invented.

Personas: ceo, cio, cfo, caio, chro. From wishes: CEO-01, CIO-14, CAIO-09, CEO-13, CIO-13, CHRO-15. Depends on: ai-platform: agent run tracing with tokens and cost, ai-platform: quota and health dashboard, security: production gate on backups and restore test. Evidence: hr-kb/docs/ai-native-design.md section 2 'Cost cliffs' (Vercel Hobby non-commercial, Supabase Free pauses and has no backups, 500 MB database, 50k workflow events, a Hire uses roughly 20-40 workflow events)

### FIN-008 Build fiscal period status and hard period locks

P1 · value 5 · effort S · build · status proposed

**Problem.** Nothing stops a posting landing in a period that has been reported. This is the first slice of period close and the posting engine needs it.

**Outcome.** Period status (open, closing, closed) per company and per sub-ledger, enforced by the post command, with reopen as a logged command that needs a reason and a human approver.

**Acceptance criteria**

- [ ] A test posts to a closed period and is rejected with a message naming the period and company.
- [ ] Closing AP for a period blocks supplier invoice postings while general journals in the same period still post.
- [ ] Reopen without a reason, or by the person who closed it when a second approver is configured, is rejected; a valid reopen appears in the event log with actor and reason.
- [ ] A status history view shows every change of every period with actor and time.

Personas: cfo. From wishes: CFO-06, CFO-15. Depends on: FIN-005, security: tamper-evident audit log. Evidence: Catalog tables ledger_period_status (stub), ledger_period_status_activity (8 columns); operations financial_management_submit_mass_update_ledger_period_status, financial_management_get_ledger_year_and_ledger_periods

### FIN-005 Define the finance foundation schema: accounts, fiscal calendar and dimensions

P1 · value 5 · effort M · build · status proposed

**Problem.** The HR and PSA schemas each define their own org_unit and have no chart of accounts, fiscal period or ledger dimension, so people cost, project revenue and the ledger cannot agree. This is the first slice of the general ledger.

**Outcome.** A reviewed Postgres schema for company, ledger_account (with type and hierarchy), fiscal_year and fiscal_period, currency and rate, and the posting dimensions (cost center, project, customer, supplier, worker) that import the shared core objects, with a Workday crosswalk for each table.

**Acceptance criteria**

- [ ] The schema file loads on plain Postgres with no errors, and a seed script creates one company, a starter chart of accounts and twelve periods.
- [ ] Company, cost center, worker, project and customer are foreign keys to the shared core tables, not copies; the reviewer can find no second definition of org_unit.
- [ ] Every table and column has a comment and a row in the crosswalk naming the Workday table it came from (for example ledger_account, fiscal_period) or 'new, no Workday source'.
- [ ] A constraint rejects overlapping fiscal periods for the same company and a ledger account without a type.
- [ ] Depends-on-KB note is honoured: each design choice cites a Finance KB row or is marked as inferred.

Personas: cfo, cio, ceo. From wishes: CFO-05, CIO-01, CEO-09. Depends on: FIN-001, FIN-002, ai-platform: canonical shared-core schema, security: sensitivity-class register. Evidence: Catalog tables ledger_account (23 columns), ledger_account_summary (12), fiscal_period (7), fiscal_year (stub); hr-kb/docs/ai-native-design.md section 3 org_unit versus psa-kb/data_model/postgres_schema.sql org_unit

### FIN-016 Guarantee reproducible closed balances and a ledger reconciliation before cutover

P1 · value 5 · effort M · safeguard · status proposed

**Problem.** The CFO will not accept books that cannot be reproduced as they stood at close, or a cutover from Workday without proof that balances carried over. Tamper-evidence of the log itself is owned by security; this item covers the accounting proof.

**Outcome.** A stored snapshot hash of each closed period's trial balance with a check that re-derives it from the journal, an opening balance load from Workday journals and beginning balances, a reconciliation report against Workday trial balance and open AP and AR items, and a read-only auditor report pack.

**Acceptance criteria**

- [ ] A scheduled check re-derives every closed period's trial balance from the journal and fails loudly if any figure differs from the stored snapshot (proven by a test that tampers with a copy).
- [ ] Running the trial balance as of a past date returns the figures as closed, even after later reversals in open periods.
- [ ] The cutover reconciliation lists every account with Workday balance, new balance and difference, and cutover is blocked while any difference is neither zero nor signed off by a named person.
- [ ] The auditor role can read journals, period history and reconciliations and cannot write anything (verified by attempting a write).
- [ ] Opening balances are loaded as journals with the Workday identifier kept, so each can be traced back.

Personas: cfo, cio, ceo. From wishes: CFO-15, CIO-15, CEO-07. Depends on: FIN-006, FIN-008, security: tamper-evident audit log, security: read-only auditor role, data-map: Workday extraction kit, hr: cutover reconciliation suite. Evidence: psa-kb/business_processes/ai_native_notes.md (append-only events, as-of queries); hr-kb/docs/ai-native-design.md section 8 (reconcile, external_ref); operations financial_management_get_beginning_balance_journals, financial_management_import_beginning_balance_journal, financial_management_get_journals

### FIN-006 Build the journal and posting engine, first slice: manual journals to trial balance

P1 · value 5 · effort L · build · status proposed

**Problem.** The PSA schema has invoices and revenue installments but no ledger, and Workday's own journal structure is absent from the catalog. Without one immutable journal, sub-ledgers can drift from the books.

**Outcome.** journal_entry and journal_line tables written only through a post command with dry-run, balanced-entry and open-period checks, correction by reversal only, and a trial balance view that is rebuilt from the journal. First slice is manual and imported journals; sub-ledger feeds follow in FIN-007.

**Acceptance criteria**

- [ ] A test posts an unbalanced journal and it is rejected; a balanced one posts and the trial balance debits equal credits.
- [ ] An attempt to update or delete a posted journal line fails for every database role used by the application; a reversal creates a linked opposite entry.
- [ ] Dry-run returns the lines that would post, the period and any warnings, and writes nothing (row counts unchanged).
- [ ] Dropping and rebuilding the trial balance from the journal gives identical figures.
- [ ] Posting twice with the same idempotency key creates one journal.

Personas: cfo, ceo. From wishes: CFO-05, CFO-15. Depends on: FIN-005, FIN-008, ai-platform: one write contract (dry-run, idempotency key, requires_approval), security: draft-only agent writes enforced in the database, security: tamper-evident audit log. Evidence: Operations financial_management_submit_accounting_journal, financial_management_import_accounting_journal, financial_management_unpost-reverse_accounting_journal, financial_management_get_journals; no journal table in psa-kb/source/full_catalog_flat.csv; psa-kb/security/bp_security.csv note on revenue installment posting

### FIN-003 Build the finance lineage chain: source document to ledger and payment

P1 · value 4 · effort M · explore · status proposed

**Problem.** The PSA knowledge base traces quote-to-cash as far as the invoice, but nothing traces a supplier invoice or a customer payment back to its source and forward to the ledger account. The CFO cannot judge whether the target system keeps an unbroken audit trail.

**Outcome.** A finance_chain.csv in the same shape as psa-kb/psa_chain.csv (table, business process, operation, security domains, source, confidence) covering procure-to-pay, cash application and record-to-report, joined to the PSA chain at customer invoice and revenue installment.

**Acceptance criteria**

- [ ] Starting from supplier_invoice_line, a reviewer can follow rows back to requisition, purchase_order and receipt and forward to supplier_payment and settlement_run without a gap.
- [ ] Starting from customer_payment_for_invoices, rows lead to customer_payment_application and to the customer invoice object in psa-kb/psa_chain.csv using the same table_id.
- [ ] Each hop carries a source tag and confidence, and hops where the ledger link is inferred (no journal table in the catalog) say so.
- [ ] The file validates against the same column list as psa_chain.csv, checked by a script the reviewer can run.

Personas: cfo. From wishes: CFO-02. Depends on: FIN-001, FIN-002, psa: quote-to-cash chain (psa_chain.csv), data-map: lineage view in the explorer. Evidence: psa-kb/psa_chain.csv (349 rows); psa-kb/business_processes/lifecycle.md sections 2-4 and step 11; catalog tables requisition (85 columns), purchase_order (158), receipt (79), supplier_invoice_document (165), supplier_payment (59)

### FIN-013 Build the payroll cost interface: import results, post to the ledger, allocate to projects

P1 · value 4 · effort M · build · status proposed

**Problem.** Payroll stays with an outside provider by design, so the cost comes back as a file. Today nothing would post salary, employer taxes and benefits to the ledger or share labour cost to projects.

**Outcome.** A versioned import of payroll results per pay period with control totals, a journal by cost center through the posting rules, and an allocation of labour cost to projects from approved time. The outbound payroll export and payslip delivery belong to hr.

**Acceptance criteria**

- [ ] An import whose control totals (gross, employer cost, net, headcount) do not match the file trailer is rejected whole.
- [ ] Re-importing the same period replaces nothing silently: it is refused, or reverses and re-posts with both journals linked.
- [ ] The posted journal total equals the file total, and the split by cost center matches each worker's assignment on the pay date.
- [ ] Workers in the file but not in HR, and active workers missing from the file, are listed as exceptions.
- [ ] Individual pay amounts are readable only by roles holding the compensation grant; the cost center journal shows totals only.

Personas: cfo, cio, ceo. From wishes: CFO-12, CIO-11, CEO-02. Depends on: FIN-007, hr: payroll period export, hr: worker assignment and compensation as of a date, psa: approved time for labour allocation, security: sensitivity-class register. Evidence: hr-kb/docs/ai-native-design.md (GET /exports/payroll?period=, roadmap phase 5 'Do not build a payroll engine'); operations payroll_interface_import_external_payroll_results, payroll_get_payroll_results; catalog table payroll_result (3-column stub); API segment Payroll Interface (26 operations)

### FIN-007 Add account posting rules so sub-ledger events post to the ledger

P2 · value 4 · effort M · build · status proposed

**Problem.** Invoices, revenue installments, supplier invoices, payments and payroll cost each need to reach the ledger the same way, or each module will hard-code its own accounts. The CFO wants no sub-ledger able to drift from the general ledger.

**Outcome.** Posting rules held as data (event type plus conditions to debit and credit accounts and dimensions), a subscriber that turns approved sub-ledger events into journals through FIN-006, and a reconciliation report of sub-ledger totals against control accounts.

**Acceptance criteria**

- [ ] Changing a posting rule row changes the accounts on the next posted event with no code change, and the rule version used is stored on the journal.
- [ ] A seeded customer invoice event and a seeded supplier invoice event each produce exactly one balanced journal carrying project and cost center dimensions.
- [ ] An event with no matching rule lands in an exception list with the reason and posts nothing.
- [ ] The reconciliation report shows zero difference between sub-ledger totals and control accounts on seed data, and a non-zero difference when a reviewer inserts a deliberate mismatch.
- [ ] Posting rules cannot be changed by an agent actor (the attempt is rejected and logged).

Personas: cfo. From wishes: CFO-05. Depends on: FIN-006, psa: invoice and revenue installment events, psa: one schedule engine for billing and revenue, ai-platform: event catalogue, security: segregation of duties rules as data. Evidence: Catalog tables account_posting_rule (6 columns), account_posting_rule_condition (8), account_posting_rule_set, account_posting_rule_dimension; operations financial_management_get_account_posting_rule_sets, validate_account_posting_rule; psa-kb/data_model/postgres_schema.sql (project_transaction, invoice, revenue_installment)

### FIN-012 Build bank interfaces: payment files out, statements in, and bank reconciliation

P2 · value 4 · effort M · build · status proposed

**Problem.** Without standard bank files, supplier and expense payments and incoming receipts pass through hand-edited spreadsheets, which is where payment fraud and errors happen.

**Outcome.** A payment run that produces an ISO 20022 pain.001 file with control totals from approved payables, a camt.053 statement import, and a reconciliation screen that proposes matches between statement lines and ledger cash entries for a person to confirm.

**Acceptance criteria**

- [ ] The generated pain.001 file validates against the published schema, and its control total and count equal the approved payment run.
- [ ] Re-running a payment run that has already been released produces no second file and no second payment record.
- [ ] A sample camt.053 file imports with opening balance plus movements equal to closing balance, or is rejected whole.
- [ ] A payment run needs a releaser different from its preparer, and a supplier bank detail changed within a configurable number of days holds that payment for review.
- [ ] The reconciliation report lists unmatched statement lines and unmatched ledger entries with totals that explain the difference to the bank balance.

Personas: cio, cfo, ciso. From wishes: CIO-11, CFO-06, CISO-15. Depends on: FIN-006, FIN-011, security: secrets and bank detail change controls, security: segregation of duties rules as data, hr: employee bank detail change with second-channel confirmation. Evidence: Catalog tables bank_statement_line (232 columns), bank_account (64), settlement_run (67), supplier_payment (59), payment_return (25); operations cash_management_import_bank_statement, cash_management_get_bank_statements; API segments Cash Management (105), Settlement Services (39)

### FIN-014 Build budgets and position-based headcount budget against actuals

P2 · value 4 · effort M · build · status proposed

**Problem.** Headcount plan, filled positions and payroll cost live in three places, so the CEO and CFO get two different answers to 'how many people and what do they cost'.

**Outcome.** A versioned budget by account, cost center and period, a position budget (budgeted cost per position per period), and a budget-against-actual view that joins HR positions, payroll cost from FIN-013 and ledger actuals as of any date. Project budgets stay with psa.

**Acceptance criteria**

- [ ] The view shows budgeted, filled, open and frozen positions and budgeted against actual cost per cost center and period, and its headcount equals the HR headcount view for the same date.
- [ ] Actual people cost in the view equals the payroll cost journals for the period when re-added by the reviewer.
- [ ] A budget change creates a new version; the earlier version can still be reported.
- [ ] Asking for an earlier as-of date returns the figures as they stood then.
- [ ] A cost center with fewer than five people does not reveal an individual salary to a viewer without the compensation grant.

Personas: cfo, ceo, chro. From wishes: CFO-12, CEO-02. Depends on: FIN-005, FIN-013, hr: position and headcount reporting views, security: row-level security and small-cell suppression. Evidence: Catalog table position_budget (3-column stub), budget_amendment; operations financial_management_get_position_budgets, financial_management_import_position_budget; hr-kb/docs/ai-native-design.md (position.status, rpt.headcount)

### FIN-009 Build the close checklist and an agent-drafted close pack

P2 · value 4 · effort L · build · status proposed

**Problem.** Close is run from spreadsheets and memory, and the controller writes variance commentary by hand. The CFO wants a three-day close with nothing forgotten.

**Outcome.** A close run per company and period with checklist tasks (accruals, bank reconciled, sub-ledgers agreed, revenue run confirmed by PSA, intercompany agreed), each with owner, evidence and sign-off, and an agent that drafts the close summary and month-on-month variance commentary for the controller to approve.

**Acceptance criteria**

- [ ] A period cannot move to closed while any required checklist task is open; the attempt lists the open tasks.
- [ ] Each completed task shows who signed it, when, and a link to the evidence (a report run or reconciliation).
- [ ] The drafted close pack cites the query behind every figure, and each figure matches the trial balance when re-run by the reviewer.
- [ ] The pack is a draft until a named human approves it; an agent actor cannot approve it or close the period.
- [ ] With model calls switched off, the checklist and close still complete through plain forms.

Personas: cfo. From wishes: CFO-06. Depends on: FIN-006, FIN-007, FIN-008, FIN-012, psa: revenue recognition run and WIP review, ai-platform: draft inbox with agent reasoning, security: one autonomy policy table. Evidence: psa-kb/business_processes/ai_native_notes.md ('An accountant reviews the period close summary the agent prepares'); psa-kb/business_processes/lifecycle.md step 10 period-end processes

### FIN-010 Build AR cash application and aging, first slice

P2 · value 4 · effort L · build · status proposed

**Problem.** The PSA design stops at the invoice: customer payments and their application are outside its core, so there is no way to see what has been collected or how old the debt is.

**Outcome.** Customer payment and payment application records (full, partial, over and short payment), an aging report by customer, and agent-proposed matches from remittance text that a person confirms. Dunning reminders and collections worklists are a second slice; credit memo and rebill stay with psa billing.

**Acceptance criteria**

- [ ] Applying a payment across two invoices, one in part, leaves the correct open balance on each, and an overpayment is held on account rather than lost.
- [ ] Unapplying a payment creates a reversing record; the original application row is unchanged.
- [ ] The aging report total equals the receivables control account balance in the ledger on seed data.
- [ ] Agent-proposed matches arrive as drafts showing the remittance text used; remittance text containing an instruction does not change any record (covered by a test).
- [ ] Days sales outstanding is shown with its written definition and the query behind it.

Personas: cfo, ceo. From wishes: CFO-10, CEO-04. Depends on: FIN-007, FIN-012, psa: customer invoice and credit memo, ai-platform: draft inbox with agent reasoning, security: untrusted record text handling. Evidence: psa-kb/business_processes/lifecycle.md step 11 (Customer Payment Event marked inferred, outside psa_core); catalog tables customer_payment_for_invoices (65 columns), customer_payment_application (14), customer_payment_overpayment (151)

### FIN-011 Build accounts payable, first slice: supplier invoice capture, match and approval

P2 · value 4 · effort L · build · status proposed

**Problem.** Supplier and subcontractor spend has no home in the target system, so project cost and the ledger would be fed by hand. Employees also need approved expenses to reach a payment.

**Outcome.** Supplier, purchase order, receipt and supplier invoice records, document reading that drafts the invoice, two- and three-way match with tolerances, coding to cost center and project, policy-based approval, and a payable balance. Payment runs are in FIN-012; subcontractor lines are published as events for PSA project cost.

**Acceptance criteria**

- [ ] An invoice within tolerance of its purchase order and receipt is marked matched; one outside tolerance is routed as an exception with the failing line and amount shown.
- [ ] A duplicate supplier invoice (same supplier, number and amount) is blocked with a link to the first.
- [ ] An approved invoice coded to a project emits one cost event that the PSA actuals ledger can consume, and one balanced journal.
- [ ] A document-read invoice is a draft with the source image and extracted fields side by side; an agent actor cannot approve it.
- [ ] The person who created a supplier cannot approve that supplier's first invoice (rule owned by security, tested here).

Personas: cfo, employee. From wishes: CFO-11, EMP-03. Depends on: FIN-007, psa: project actuals ledger, psa: expense report approval, security: segregation of duties rules as data, security: untrusted record text handling, ai-platform: draft inbox with agent reasoning. Evidence: Catalog tables supplier_invoice_document (165 columns), supplier_invoice_line (318), ocr_supplier_invoice (15), purchase_order (158), receipt (79), receipt_accrual (4), procurement_supplier (220); API segments Resource Management (349 operations), Procurement (22)

### FIN-015 Research multi-company: intercompany, eliminations, consolidation and currency

P3 · value 3 · effort S · research · status proposed

**Problem.** The CEO expects consolidation across companies, but the catalog objects for it are stubs, so the design would be almost entirely inferred. Building it before the single-company ledger works would be guesswork.

**Outcome.** A short design note stating what the foundation schema must reserve now (company on every line, transaction and ledger currency, intercompany partner dimension) and a sized first build slice, with each claim marked catalog-backed or inferred.

**Acceptance criteria**

- [ ] The note lists the columns FIN-005 must include so that multi-company can be added without rewriting journal tables, and FIN-005 contains them.
- [ ] Each Workday object referenced (intercompany_transaction, elimination_rule, intercompany_profile) is shown with its real column count and stub status.
- [ ] The note states which operations exist for translation and intercompany (for example financial_management_get_translation_adjustment_journals) and which behaviour is inferred.
- [ ] It ends with one proposed build item with effort and acceptance criteria, ready to add to this backlog.

Personas: ceo, cfo. From wishes: CEO-09, CFO-06. Depends on: FIN-001, FIN-002. Evidence: Catalog stubs intercompany_transaction, elimination_rule, intercompany_profile, currency_rate_type (3 columns each); intercompany_contract_1 (81 columns), intercompany_payment (59)


## Setup and operating model assessment

Find the insight or improvement before a consultancy is called: run a catalogue of setup and operating model checks against a tenant and return findings, their evidence and the plan to fix them. Start with the people side, where 21 checks are already supported by the map.

### ASM-003 Enforce privacy controls for pay equity and special-category checks

P0 · value 5 · effort S · safeguard · status proposed

**Problem.** Pay equity checks use gender and ethnicity; individual results must never be exposed.

**Outcome.** Aggregate-only outputs with a minimum cohort size and suppression rules applied inside the engine, not in the report layer.

**Acceptance criteria**

- [ ] No output row describes a cohort smaller than the configured minimum (default 5 to 10)
- [ ] A test with a cohort of one shows the value suppressed and the suppression logged
- [ ] Special-category fields never appear in evidence rows, logs or model prompts
- [ ] Minimum cohort is configurable per regulation pack

Personas: ciso, chro, employee. From wishes: . Depends on: ASM-002, security: SEC-002. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G10; check_catalogue.csv

### ASM-001 Build a synthetic test tenant extract seeded with known findings

P0 · value 5 · effort M · build · status proposed

**Problem.** The demo tenant is an implementation tenant and tenant consent is unavailable, so no check can be proven on real data.

**Outcome.** A generated dataset shaped like the map's tables for a 500-person organisation, with planted problems each check should find.

**Acceptance criteria**

- [ ] One command generates the extract deterministically from a seed
- [ ] A manifest lists every planted finding with the check id expected to catch it
- [ ] Covers at least the tables needed by the 21 supported people-side checks
- [ ] Contains no real person or tenant data, confirmed by the security leak scan

Personas: cio, caio, chro. From wishes: . Depends on: security: SEC-003. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G15; check_catalogue.csv

### ASM-002 Build the check engine: rules as SQL with tunable thresholds and evidence per finding (people-side packs first)

P0 · value 5 · effort L · build · status proposed

**Problem.** The 62 checks exist only as a catalogue; nothing runs.

**Outcome.** An engine that runs each check as SQL over DuckDB, with thresholds in config and the evidence rows attached to every finding. First slice: org design, job architecture, reward, pay equity and data quality (21 supported checks).

**Acceptance criteria**

- [ ] Each of the 21 supported people-side checks runs from one command against the synthetic extract
- [ ] Every planted finding in the synthetic manifest is reported, and no unplanted one above an agreed false-positive count
- [ ] Changing a threshold in config changes the result without editing SQL
- [ ] Each finding carries check id, threshold used, threshold source and the rows behind it

Personas: chro, ceo, cfo, manager. From wishes: . Depends on: ASM-001, data-map: MAP-001. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G3; check_catalogue.csv

### ASM-005 Create a private snapshot store off the public site

P1 · value 5 · effort M · safeguard · status proposed

**Problem.** Tenant records must never land on the public Vercel URL.

**Outcome.** A private, access-controlled store for tenant extracts and findings, separate from the public explorer deployment.

**Acceptance criteria**

- [ ] Tenant snapshots are stored outside the repository and the public deployment
- [ ] An unauthenticated request to any snapshot or finding returns no data
- [ ] The public explorer build fails if a snapshot file is present in its output
- [ ] Snapshots have a retention period and a delete command

Personas: ciso, cio, ceo. From wishes: . Depends on: security: SEC-003. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G2; check_catalogue.csv

### ASM-004 Build a read-only tenant connector (WQL and custom reports via a customer API client)

P1 · value 5 · effort L · build · status proposed

**Problem.** The map is metadata only; checks need tenant data.

**Outcome.** A connector that pulls only the fields a selected check pack needs, using a read-only integration user, into a private snapshot.

**Acceptance criteria**

- [ ] Uses only Get operations, WQL and reports; a test proves no write operation can be called
- [ ] The fields requested for a pack match the data_needed column of the catalogue and are shown to the customer before the pull
- [ ] Runs resumably and records row counts per object
- [ ] Works against one consenting tenant or, until then, a recorded payload set

Personas: cio, ciso, cfo. From wishes: . Depends on: ASM-005, security: SEC-001. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G1; check_catalogue.csv

### ASM-007 Version the benchmark library with a source tag on every threshold

P1 · value 4 · effort S · build · status proposed

**Problem.** Thresholds come from benchmarks, regulation and rules of thumb; a finding is only credible if its threshold is traceable.

**Outcome.** A versioned library where each threshold has a type (benchmark, regulation, heuristic), a citation and an effective date.

**Acceptance criteria**

- [ ] Every threshold used by a check resolves to a library entry with type and citation
- [ ] A check with an uncited threshold fails validation
- [ ] Findings show which library version was used

Personas: cfo, chro, ceo. From wishes: . Depends on: ASM-002. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G5; check_catalogue.csv

### ASM-008 Generate a fix plan for each finding from the map chain

P1 · value 4 · effort M · build · status proposed

**Problem.** Consultants sell the fix, not the finding.

**Outcome.** For each finding, a plan that names the object, business process, API operation and security domain needed to fix it.

**Acceptance criteria**

- [ ] Each finding from the people-side packs links to at least one object, process and operation from the map
- [ ] Plans state which steps are inferred rather than evidenced
- [ ] A reviewer can follow one plan end to end in the explorer

Personas: cio, chro, manager. From wishes: . Depends on: ASM-002, data-map: MAP-007. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G7; check_catalogue.csv

### ASM-006 Add the setup layer to the map: grade ranges, BP definitions, security policies, reports, integrations

P1 · value 4 · effort L · explore · status proposed

**Problem.** 916 of 1,250 catalog tables are id-only stubs, so configuration checks have nothing to read.

**Outcome.** New map datasets describing where each piece of tenant setup lives and which API or report returns it.

**Acceptance criteria**

- [ ] Each of the 27 partial checks names the setup object and read source it is missing
- [ ] At least grade ranges, BP definitions and steps, and security group to domain policies have a documented read path
- [ ] Every row carries a source tag (catalog, workday_docs, inferred)
- [ ] The coverage scorecard shows the change in supported checks

Personas: cio, chro, cfo, ciso. From wishes: . Depends on: data-map: MAP-003, data-map: MAP-004. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G4; check_catalogue.csv

### ASM-009 Add regulation packs with effective dates (EU pay transparency by country, UK gender pay gap)

P2 · value 4 · effort M · build · status proposed

**Problem.** Reporting deadlines are the buying trigger, starting with EU pay transparency reporting from June 2027.

**Outcome.** Check packs keyed to a regulation and country, with effective dates and the report each one requires.

**Acceptance criteria**

- [ ] The EU 2023/970 pack produces the required pay gap measures from the synthetic extract
- [ ] Each rule cites the article it implements and its effective date
- [ ] Selecting a country changes which rules apply

Personas: chro, cfo, ceo. From wishes: . Depends on: ASM-002, ASM-003, ASM-007. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G6; check_catalogue.csv

### ASM-010 Score maturity and operating model, and generate a board pack

P2 · value 3 · effort M · build · status proposed

**Problem.** The assessment report is the consultancy's deliverable.

**Outcome.** A 0 to 4 maturity score per pack with the findings behind it, and a short generated pack for leadership.

**Acceptance criteria**

- [ ] Each score lists the findings that produced it
- [ ] The pack is generated from findings with no free-text claims lacking a finding
- [ ] Rerunning on the same snapshot gives the same scores

Personas: ceo, cfo, chro. From wishes: . Depends on: ASM-002, ASM-008. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G8; check_catalogue.csv

### ASM-012 Run checks continuously and diff results at each Workday release

P2 · value 3 · effort M · build · status proposed

**Problem.** A one-off review goes stale; a subscription needs change over time.

**Outcome.** Scheduled reruns with a diff of findings between snapshots and between R1 and R2 releases.

**Acceptance criteria**

- [ ] Two snapshots produce a list of new, resolved and unchanged findings
- [ ] A change in the catalog between releases is reported against the checks it affects

Personas: cio, ceo. From wishes: . Depends on: ASM-002, ASM-005. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G14; check_catalogue.csv

### ASM-011 Add the event and transaction layer for cycle time, close, utilisation and leakage checks

P2 · value 3 · effort L · explore · status proposed

**Problem.** Process, finance and PSA checks need history, not just current state.

**Outcome.** Read paths and extract shapes for BP history, journals, time blocks and billing.

**Acceptance criteria**

- [ ] Each of the process, finance and PSA checks marked partial or not_in_map names its read source
- [ ] The synthetic extract includes event history for at least one process
- [ ] At least four cycle-time or leakage checks run

Personas: cfo, ceo, manager. From wishes: . Depends on: ASM-004, finance: FIN-002. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G9; check_catalogue.csv

### ASM-014 Add a short guided interview for what the data cannot show

P3 · value 2 · effort S · build · status proposed

**Problem.** Strategy and pain points are not in the tenant.

**Outcome.** A ten-question interview whose answers adjust which packs run and how findings are ranked.

**Acceptance criteria**

- [ ] Answers are stored with the snapshot
- [ ] At least one answer changes the ranking of findings

Personas: ceo, chro. From wishes: . Depends on: ASM-010. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G12; check_catalogue.csv

### ASM-013 Import customer market pay data

P3 · value 2 · effort M · build · status proposed

**Problem.** Market pricing needs the customer's own survey data.

**Outcome.** An import for survey data mapped to job profiles.

**Acceptance criteria**

- [ ] A sample survey file maps to job profiles with unmatched rows listed
- [ ] Reward checks can compare ranges to market

Personas: chro, cfo. From wishes: . Depends on: ASM-002. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G11; check_catalogue.csv

### ASM-015 Model what-if scenarios: spans, range redesign, remediation budget

P3 · value 2 · effort L · build · status proposed

**Problem.** Leaders need to choose between fixes.

**Outcome.** Scenario inputs that recompute findings and cost.

**Acceptance criteria**

- [ ] Changing a target span or range recomputes affected findings
- [ ] A pay equity remediation budget is produced for a chosen target gap

Personas: ceo, cfo, chro. From wishes: . Depends on: ASM-002, ASM-003. Evidence: /mnt/project-files/consultant-in-a-box/gaps.csv G13; check_catalogue.csv


## Integration build engine

Turn a supplier's interface spec into a tested Workday integration and its design documents without a consultant writing it by hand. The same engine later builds integrations for the free system.

### INT-002 Add ingest adapters for machine-readable specs and an AI ingest skill for PDFs

P0 · value 5 · effort M · build · status proposed

**Problem.** Specs arrive as OpenAPI, XSD, CSV field tables or PDFs, and are typed into the spec model by hand.

**Outcome.** Adapters that produce a valid Interface Spec Model from OpenAPI, XSD and CSV field tables, plus a prompt or skill that drafts one from a PDF for human review.

**Acceptance criteria**

- [ ] One real OpenAPI file, one XSD and one CSV field table each convert to a spec that passes the validator
- [ ] The PDF route marks every field it was unsure of
- [ ] Converted specs for PAPDIS and SCIM match the hand-written ones except for listed differences

Personas: cio, caio. From wishes: . Depends on: INT-001. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-001 Build the spec-to-integration engine core

P0 · value 5 · effort L · build · status in_progress

**Problem.** Each Workday integration is hand-built from a supplier spec by a consultant.

**Outcome.** An engine that turns an interface spec into a working outbound integration: spec model, 127-concept library, 13 patterns and 12 rules, resolver, pattern picker, XSLT compiler with a generic runtime, synthetic tests, spec validator and generated functional and technical design documents, with PAPDIS and SCIM examples.

**Acceptance criteria**

- [ ] PR #6 is merged with engine/README.md describing each stage
- [ ] The PAPDIS and SCIM examples run end to end from spec to output with one command each
- [ ] The spec validator rejects a deliberately broken spec
- [ ] An independent reviewer reproduces both examples from a clean checkout

Personas: cio, caio, chro. From wishes: . Depends on: nothing. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-003 Validate JSON and XML output against the spec

P0 · value 4 · effort S · build · status proposed

**Problem.** Only CSV output is validated today, so JSON and XML integrations can pass tests while breaking the spec.

**Outcome.** Output validation for JSON and XML with the same pass or fail report as CSV.

**Acceptance criteria**

- [ ] The SCIM example output is validated against its schema in the test run
- [ ] A deliberately wrong field type fails the run with the field named

Personas: cio, ciso. From wishes: . Depends on: INT-001. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-004 Support header and trailer records in the XSLT compiler

P1 · value 4 · effort M · build · status proposed

**Problem.** Bank and payroll files need header and trailer records with counts and control totals.

**Outcome.** Multi-record output with computed counts and totals.

**Acceptance criteria**

- [ ] An example file has a header, detail rows and a trailer whose count and total match the details
- [ ] Changing a detail row changes the trailer total in the test

Personas: cfo, cio. From wishes: . Depends on: INT-001. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-005 Add snapshot diffing to the runtime for true deltas

P1 · value 4 · effort M · build · status proposed

**Problem.** Report-pull integrations resend everything because the runtime has no memory of the last run.

**Outcome.** The runtime stores the last snapshot and emits only adds, changes and removals.

**Acceptance criteria**

- [ ] Two runs over changed synthetic data emit only the changed records
- [ ] A removed worker produces the record the spec defines for leavers
- [ ] Snapshots hold no data on the public site

Personas: cio, cfo. From wishes: . Depends on: INT-001, assessment: ASM-005. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-007 Expose the engine stages as tools on the map MCP server

P1 · value 4 · effort M · build · status proposed

**Problem.** The engine can only be driven from the command line.

**Outcome.** MCP tools for resolve, pick pattern, compile and validate, so an agent can build an integration in conversation.

**Acceptance criteria**

- [ ] Each stage is callable as a tool and returns the same result as the command line
- [ ] Tools are read-only against the map and write only to the caller's output

Personas: caio, cio. From wishes: . Depends on: INT-001, ai-platform: AI-001. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-006 Confirm value maps against tenant reference values

P1 · value 3 · effort S · explore · status proposed

**Problem.** Value maps for gender, pay frequency and similar are assumed from documentation.

**Outcome.** Value maps checked against the reference values in the demo tenant, read through Phill's Chrome.

**Acceptance criteria**

- [ ] Each value map in the two examples is marked confirmed or corrected with the tenant value
- [ ] No tenant worker data is stored, only reference value names

Personas: cio, chro. From wishes: . Depends on: INT-001. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-009 Support the inbound direction: supplier to Workday

P2 · value 4 · effort L · build · status proposed

**Problem.** The engine only builds outbound integrations.

**Outcome.** Inbound specs compiled to EIB or web service loads, with a dry-run.

**Acceptance criteria**

- [ ] One inbound example produces a load file or request that validates against the Workday operation's schema
- [ ] Nothing is submitted to a tenant without an explicit human step

Personas: cio, chro, cfo. From wishes: . Depends on: INT-001, security: SEC-002. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-008 Export the generated design documents to Claude Docs or Word

P2 · value 3 · effort S · build · status proposed

**Problem.** Generated functional and technical designs are Markdown files, which customers do not sign off.

**Outcome.** One-step export of both documents to an editable document format.

**Acceptance criteria**

- [ ] Both documents for the PAPDIS example export with tables and headings intact

Personas: cio, ceo. From wishes: . Depends on: INT-001. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-010 Fill concept library gaps: pay result lines, UK auto-enrolment status, benefit election detail

P2 · value 3 · effort M · explore · status proposed

**Problem.** These concepts are not in the core catalog, so payroll and benefits specs cannot be resolved fully.

**Outcome.** Concepts added with their read source and a source tag.

**Acceptance criteria**

- [ ] Each new concept names the report or operation that returns it
- [ ] The PAPDIS example resolves every field without a manual override

Personas: chro, cfo, cio. From wishes: . Depends on: INT-001, assessment: ASM-006. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

### INT-011 Add a third example: a fixed-width benefits carrier or bank file

P2 · value 3 · effort M · build · status proposed

**Problem.** Both examples are delimited or JSON; fixed-width files are the common hard case.

**Outcome.** A fixed-width example with header and trailer, built end to end.

**Acceptance criteria**

- [ ] The example runs from spec to validated output with one command
- [ ] Field positions and padding are checked by the validator

Personas: cfo, cio. From wishes: . Depends on: INT-004. Evidence: engine/README.md (PR #6); thread 'Design spec-to-integration build engine'

