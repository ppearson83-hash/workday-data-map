# Backlog inbox

Ideas sent in by other threads between iterations. The product managers turn these into items at the next refresh.

## 2026-12-01, from "Get the Workday CLI installer" (Workday Developer CLI, wdcli v1.9.43)
- Data map: `wdcli app list/info/versions/builds` to add Phill's Extend and integration apps as an "apps" layer.
- AI platform or assessment: `wdcli tenant token` for a short-lived tenant token for read-only REST calls from local pipeline runs. Never commit tokens.
- Data map: `wdcli app download` to read app source and link apps to operations to tables.
- Integration: `wdcli app validate/deploy/promote` in CI if the blueprint ever ships an Extend app.

- (thread "Serve Finance from the map MCP", 2026-12-01) Finance has no docs-sourced approve or view security groups in the published KB snapshot (the master approvers were tenant reads), so AI-017 acceptance criterion 1 (approve/view) cannot be met until the Finance KB gets docs-sourced approvers. Needs a backlog item at the next refresh.

- (thread "Publish the shared HR core schema", 2026-12-01) Follow-up for AI-002: core_app can still set recorded_during and event_log.recorded_at itself on insert; the write contract should set both on the server. HR-001 unblocks AI-002, HR-003, PSA-001 and FIN-005 (next steps in blueprint/core/design.md).

- (thread guarding live tenant writes, 2026-12-01) Follow-up after PR #35: single use of confirm tokens and idempotency keys is per Worker isolate only; needs a shared store (KV). Fold into AI-025 or a new item at the next refresh.

- (thread building the golden-question evals, 2026-12-02) "Project Event" cannot be a negative eval case: the Finance KB uses it as the display name of create_project while the PSA KB says it is not real. Data map module to reconcile.

- (thread building the map view, 2026-12-02) The area heuristic puts Finance tables such as purchase_order and supplier invoices under HR. Data map module to fix the area assignment.

- (thread building the process map, 2026-12-02) Follow-ups after MAP-028: (1) tenant-verified lanes as a local, private overlay from tenant business process steps; (2) embed the process map as the process layer of the map view (MAP-026); (3) align its styles with the shared design system (AI-030); (4) replace pattern-only steps for about 84 Finance processes that have only a delivered type name; (5) per-process cycle time and approval rate insights from tenant history, private only.
- SEC-002/SEC-001 residue: PSA master-KB text edits (security.md s3, ai_native_notes.md) need their own kb.refresh PR. SEC-004 follow-ups: person_sensitive split migration in core (after SEC-027) and class display in explorer/MCP (MAP-012).
- Fixed a dependency loop: AI-002 waited on SEC-006 and SEC-006 waited on AI-002. The contract (AI-002) comes first; SEC-006 enforces it. Check for other loops at the next refresh.
- AI-030 merged (PR #45); criterion 3 (explorer, health and process map pages load the shared tokens) is left to the owning modules, so AI-030 stays in progress until they adopt it. Security asked for AI-001 to reference SEC-017 as the rule that now governs the anonymous endpoint.
- Iteration 4 note must quote the FIN-025 decision (PR #66): the five triggers that end free hosting and their end conditions, plus the one already fired (Vercel deploy cap, 2026-12-01). Owner sign-off on it is still pending. AI-028 acceptance criteria still mention migration 0008 in places; next free core migration number is 0012 as of 2026-12-02.

## Dependency loops removed on 2026-12-02

The decision pack (AI-029) found one loop of 52 open items and five loops of two. No item inside a loop could ever show as ready. Rule used: inside a loop, a higher-priority item no longer waits on a lower-priority one; the seven equal-priority pairs were settled by hand (the data or foundation item goes first, the view or consumer waits). Removed waits, written as item: no longer waits on.

- AI-007: SEC-010
- ASM-003: SEC-010
- ASM-009: HR-018
- FIN-003: MAP-015
- FIN-006: SEC-006, SEC-007
- FIN-008: SEC-007
- FIN-011: PSA-012
- FIN-013: FIN-007, HR-010
- FIN-016: MAP-016, SEC-007
- FIN-020: FIN-007
- HR-003: AI-004, SEC-009
- HR-004: HR-010
- HR-007: SEC-010
- HR-008: MAP-016
- HR-011: AI-009, SEC-006, SEC-008, SEC-011
- HR-024: SEC-011
- INT-017: FIN-012
- INT-019: HR-008
- MAP-014: AI-015
- PSA-004: SEC-006
- PSA-005: FIN-010, FIN-020
- PSA-006: AI-009
- SEC-005: HR-002
- SEC-009: MAP-012
- SEC-011: SEC-015
- SEC-012: AI-008
- SEC-013: MAP-010
- SEC-016: HR-009
- At the next refresh, have each PM confirm these and add a loop check to build_backlog.py (done below if present).
- Data map: kb/snapshot/finance/data_model/postgres_schema.sql no longer matches blueprint/finance/schema.sql (drifted after HR-001 and again with FIN-018). Add a re-sync item, or a CI check that the snapshot and the blueprint schema agree, at the next refresh.
- INT-006 finding (PR #75): the tenant's Semimonthly pay frequency has no PAPDIS code. Open point for the payroll owner and the provider; add to the integration open questions at the next refresh. Pension assessment category cannot be checked until INT-010.
- Idea from the map view thread (2026-12-02): link the Map tab's transit lines to the process map at #flows/bp:<bp_id>.
- From the Assessment thread (2026-12-02): anyone writing ASM-002 check SQL should use kb/library/assessment/checks.csv (the keyed catalogue), not the copy in project files; its computed map_support differs from the hand label on 14 of the 62 checks.
- From Security on closing SEC-025 (2026-12-02): anchor the write ledger's hash chain outside the store (export the latest hash on a schedule, or key the chain); today someone with the Cloudflare account could cut the newest records. Fold into SEC-007 at the next refresh.
- Tenant health PR #130 (2026-12-02) shipped a credit-report style /health page at the owner's request (factors, what-if simulator, next best fix, streaks, 36-run history). It overlaps TH-013 (trend view and board one-pager); reconcile at the next refresh.
- Finance KB gaps that need no row (2026-12-02): KG-06 (consolidation stubs) and KG-07 (no bank balance table) are design decisions for the Finance app: derive both from journals and statement lines, and say so in the blueprint design doc. KG-05 (no documented approver for payment_stop_void) waits for per-process docs.
