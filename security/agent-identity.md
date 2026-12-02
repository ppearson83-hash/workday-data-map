# Agent identity (SEC-001)

**Decided by the owner on 2026-12-01.** Decision record: `backlog/decisions/SEC-001-agent-identity.md`.

## Decision

An agent acts as the **signed-in person**. The person signs in (OAuth or direct login) and the agent uses that person's session. An agent never has more rights than the person, never has a session of its own, and never holds a service-role or superuser key.

**Rejected:** each agent as its own principal with permissions intersected with the person's (the PSA knowledge base model), because it needs a token-minting step and custom claims in every row-level security policy.

## Audit: telling an agent's action from the person's

Every write records the person **and** `via_agent` (the agent or tool name, or null when the person acted directly). The tool layer sets it; the person can't set it and an agent can't clear it. A `rule_completed` step also records `rule_id` and `rule_version` (see `autonomy-policy.md`).

Already applied on the live tenant MCP: every write is logged with the signed-in person's Workday id and name, the tool, the tier, and an idempotency key, and SOAP business processes carry the comment "Made through an assistant".

## Unattended jobs

Scheduled work (nightly sync, payroll export) has no signed-in person. It runs as a **named service account** with a narrow grant listing exactly what it reads and writes, owned by a named person who is accountable for it. An unattended job can never:

- decide, approve or complete a `draft_only` or `human_only` step;
- read special category data (health, ethnicity, religion, union membership, sexual orientation, biometrics, criminal records);
- use the database service-role or superuser key;
- act as a person or set `via_agent`.

## Truth table

`security/identity/truth_table.csv` holds 14 cases with the expected allow or deny, written to be copied unchanged into the leak test suite (SEC-005). Examples: a manager's agent reading a non-report's salary is denied; an agent approving anything is denied; a nightly job reading special category data is denied.

## Knowledge-base passages that must change to agree

- `psa-kb/security/security.md` section 3, "Separate identity": rewrite to the signed-in-person model (a master-KB edit plus `python -m kb.refresh`, in its own PR).
- `hr-kb/docs/ai-native-design.md` and `hr-kb/docs/security-model.md` s5.6 already agree.
- Backlog items written for an agent principal (SEC-005, SEC-006, SEC-007, SEC-012, SEC-016, SEC-020, AI-011, AI-015, PSA-002) are read against this decision.
