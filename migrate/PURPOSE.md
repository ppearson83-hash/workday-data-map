# What the Business Central route is for (INT-022)

Owner decision, 2 December 2026: **proof of the extractor, plus a rung for customers who keep a commercial ledger.**
It is not a product sold on its own.

## Purpose

1. **Proof.** It shows the Workday extract, mapping, load order and reconciliation working end to end against a
   real commercial ledger, with no AI at run time. The first run loaded a chart of accounts, cost centres,
   accounting periods and general ledger history month by month, each month checked before the next.
2. **Keep-your-ledger rung.** A customer who leaves Workday for our HR or PSA blueprint but wants to keep, or
   move to, a commercial ledger can use the same extract with Business Central as the ledger target.

## Buyer and price

- Buyer: the finance lead of a customer already adopting a blueprint module. Nobody buys this route alone.
- Price: no separate charge. It is part of onboarding for customers on the keep-your-ledger rung; the customer
  pays for their own Business Central licence and partner.

## What we will not support

- Business Central setup beyond what a load needs (posting groups, tax, bank, inventory, manufacturing).
- Customisation, extensions or ongoing administration of the customer's Business Central.
- HR, payroll, compensation, benefits and talent data: Business Central has no home for them and they stay out.
- A live two-way sync. The route is a migration and, later, a one-way journal export.
- Other commercial ledgers, until a customer asks and the ledger-target interface (FIN-019) exists.

## Effect on other items

| Item | Effect |
|---|---|
| FIN-019 keep-your-ledger mode | Changed: Business Central is the first external ledger target; its account and dimension mapping and read-back checks are the reference for the interface. |
| INT-018 second target from the same spec | Unchanged. |
| INT-019 engine as migration extractor | Changed: the journal, ledger account and cost centre extracts proven here become the first finance specs to express in the engine. |
| INT-023 one staged extract for both loaders | First slice done: the chart of accounts is extracted once into the private store and read by this pipeline's setup and the blueprint finance loader, with one reconciliation shape; `workday.js` is the one migration extract client (staging/ENTITIES.md). |
| INT-024 block a load until balances reconcile | Done: a real load needs the verified independent control (Workday's trial balance by account); a difference stops the period and the next run until it is zero or signed off by a named person who is not the account running the load, and every run writes a reconciliation by company, account and period with the open payables and receivables totals. |

## Where it sits

On the adoption ladder it belongs with keep-your-ledger mode, not as a rung of its own.
