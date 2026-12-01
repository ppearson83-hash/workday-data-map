# SEC-002: autonomy policy

**Decided on 2026-12-01 under the owner's standing approval to take the recommended option.** The owner can reverse it; nothing built yet depends on it irreversibly.

## Decision

Three tiers, one per command:

- **draft_only**: an agent may only draft.
- **rule_completed**: a named deterministic rule with a threshold may complete the step. No model is in the decision. Each completion is logged with the rule id, sampled for human review, and each process has a kill switch. Applies to in-policy time entries, in-policy expenses, reminders and prefill.
- **human_only**: anything touching pay, hire or termination, bank details, role assignment, journals, payments, invoices sent to customers and revenue recognition.

An agent is never the deciding actor in any tier.

## Rejected alternative

The PSA knowledge base's auto-approval of invoices and revenue. Rejected because those are money-out and reported-revenue decisions.

## Still to do (SEC-002 acceptance criteria)

The seed autonomy_policy file with one tier per command, the script that fails when a command has no tier, and the edits to the PSA knowledge base.
