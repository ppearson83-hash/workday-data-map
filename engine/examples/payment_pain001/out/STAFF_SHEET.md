# What we share with Supplier payment file (ISO 20022 pain.001 credit transfer)

**Why:** Pay the suppliers in an approved payment run. Finance approves a payment run (the preparer and the releaser are different people and the run is locked once released, FIN-012); this file asks the paying bank to make one credit transfer per payment. It is generated only: nothing here connects to a bank or moves money (SEC-002). A person uploads the file through the bank's own channel, under the bank's own approval rules.

**How often:** per released payment run.

**How long they keep it:** still being agreed with them; ask HR.

## What we send about you

- **Work admin details:** End to end id, Instd amt, Pay currency, Ustrd
- **Contact details:** Cdtr
- **Bank details:** IBAN

## What we do not send

They have a place for these, but we leave them empty:

- BIC or SWIFT code

## If something is wrong

The details come from your HR record. Check and correct them in the HR self-service app under your personal information. If you cannot change something yourself, ask HR; the next file sends the corrected value.
