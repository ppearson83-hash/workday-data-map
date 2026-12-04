# Supplier payment file source

- **Layout:** ISO 20022 pain.001.001.09 (CustomerCreditTransferInitiationV09), validated against the published schema
  in `engine/schemas/iso20022/` (see its SOURCE.md). The spec uses the elements most banks need for a plain credit
  transfer: group header (message id, creation time, count, control sum, initiating party), one payment information
  block (run id, TRF, execution date, debtor name, IBAN and BIC) and one credit transfer per payment (end-to-end id,
  amount and currency, creditor name and IBAN, unstructured remittance).
- **Not checked against any bank's implementation guide.** Before using it with a real bank, agree with them:
  - the schema version they take (09 is current for SEPA; some banks still take 03);
  - which optional elements they need (creditor agent BIC for cross-border payments, charge bearer, postal addresses
    for payments outside the EEA, structured remittance);
  - their character set (SEPA's restricted Latin set may need the `unaccent` transform on names);
  - whether a duplicate message id is refused, which is why the message id is the payment run id.
- **Input:** the Finance module's released payment run, from `fin_payment_run_file_input(run_id)`; the contract is in
  `engine/ie/payment_run.py`.
- **Test data:** every bank detail is synthetic. IBANs have check digits 00, which no real IBAN has, and bank code
  ZZZZ; the committed test output masks them (INT-017).
