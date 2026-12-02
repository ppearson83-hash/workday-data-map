# SEC-001: agent identity model

**Decided by Phill on 2026-12-01.**

## Decision

Agents act as the signed-in person. The person authenticates by OAuth or direct login, and the agent uses that person's session. An agent never has more rights than the person it is working for, and never holds a service-role or superuser key.

## Rejected alternative

Every agent as its own principal with its own permissions, intersected with the requesting person's rights (the PSA knowledge base model). Rejected because it needs a token-minting step and custom claims in every row-level security policy.

## What has to change to agree with this

- `psa-kb/security/security.md` section 3, "Separate identity": rewrite to the signed-in-person model.
- `hr-kb/docs/ai-native-design.md` and `hr-kb/docs/security-model.md` section 5.6 already describe this model and stand.
- Backlog items that assumed an agent principal (SEC-005, SEC-006, SEC-007, SEC-012, SEC-016, SEC-020, AI-011, AI-015, PSA-002) are to be read against this decision.

## Still open, following from the decision

1. **Audit.** With the person's own session, an agent's action looks the same as the person's. Proposed: every write records `via_agent` (agent name or null) alongside the person, set by the tool layer, so the audit trail can tell them apart without a separate identity.
2. **Unattended jobs.** Scheduled work (nightly sync, payroll export) has no signed-in person. It needs either a named service account with narrow grants, or to be out of scope for now.
   **Closed by SEC-029 (core migration 0028):** each job runs as a registered service account (`service_account`) with one named owner, a list of tables and commands, row and amount ceilings, an expiry date and a secret rotation date. `event_log.actor_service` references the register, and an unknown or expired account is refused. A job's login belongs to `core_service`, which cannot log in by itself and is never given special category or security tables. `core_service_gate` refuses human_only commands and anything over a ceiling, and a service session never decides a step. `core_service_account_review` lists every account for the owner review. See blueprint/core/design.md, "Unattended jobs".

Both are carried in SEC-001's remaining acceptance criteria.
