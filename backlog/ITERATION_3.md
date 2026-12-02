# Iteration 3 refresh (2026-12-01)

What now exists, for personas and product managers. Read this before changing anything.

## Finished since the last refresh
- HR-001 Shared core schema is on main: blueprint/core/migrations (person, org_unit with closure, company, currency, employment, bitemporal assignment, append-only event_log, bp_* tables, outbox). Design and next steps for AI-002, HR-003, PSA-001 and FIN-005 are in blueprint/core/design.md.
- MAP-017 HR, PSA and Finance knowledge base snapshots all validate against the KB contract with 0 errors, and CI fails on any contract error.
- MAP-011 The explorer, the MCP bundle and the validator read one KB snapshot (kb/snapshot/).
- AI-017 The map MCP serves Finance and contract ids. Open gap: Finance has no documentation-sourced approve or view security groups, so that part of its acceptance criteria is unmet.
- Earlier: AI-001, MAP-001, MAP-002, HR-020, SEC-003, INT-001.
- A live tenant MCP (read and write as the signed-in person), a spec-to-integration engine, a tenant health check catalogue with a score design, and a local viewer also exist. A Workday to Business Central migration pipeline and tenant health check packs are in open pull requests.

## Decisions made
- SEC-001: agents act as the signed-in person. SEC-002: rule-based auto-approval is allowed inside a written autonomy policy (see backlog/decisions/).
- Hosting stays on the free Vercel plan; only main deploys.

## Known problems to fix in this refresh
- Many depends_on values are free text. Product managers must replace each with item ids (or move the text into the problem statement).
- backlog/INBOX.md holds ideas and gaps from build threads. Each product manager turns the ones in their area into items or folds them into existing items.
- Keep P0 to items that unblock others; do not raise the P0 count.

## Question for personas
Here is what now exists. What do you want next, and what did we get wrong?
