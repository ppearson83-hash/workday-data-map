# INT-022: what the Business Central route is for

**Decided by the owner on 2026-12-02, on a decision card in the migration thread.** The owner picked the recommended option.

## Decision

Proof plus keep-your-ledger rung. The Workday to Business Central pipeline proves the Workday extractor end to end, and it stays as a supported route for customers who keep a commercial ledger. It is not sold on its own.

## Where it sits on the adoption ladder

It sits with keep-your-ledger mode (FIN-019). Business Central is the first named external ledger target, so FIN-019 and INT-024 share its account and dimension mapping instead of writing a second one.

## Rejected alternatives

- A paid migration service: a second product line with its own buyer, pricing and support scope.
- Proof of the extractor only: no customer-facing route, and the items that build on it dropped.

## Still to do

The one page (buyer, no separate charge, what we will not support, effect on FIN-019, INT-018, INT-019, INT-023 and INT-024) is `migrate/PURPOSE.md`, on the follow-up pull request. INT-022 closes when that page is on main.
