# Indirect tax: scope of version 1 (FIN-020)

**First jurisdiction: United Kingdom VAT.** PSA-005 already bills with the UK codes `NONE` and `STD20`, and the UK return is a short, fixed set of boxes that can be tied to the ledger. Other countries are later rows: each needs its own codes (`fin_tax_code.jurisdiction`) and its own return.

## In version 1

- Tax codes with a treatment (standard, reduced, zero, exempt, outside the scope) and a reclaimable share for purchases (`fin_tax_code`).
- Rates with effective dates (`fin_tax_rate`). An invoice uses the rate in force on its date, so a rate change needs no code change. A controller for all companies adds a rate (`fin_tax_set_rate`); a rate cannot start on or before a date that already has posted invoices with that code. Invoices on or after the new rate's start date that were received but not yet posted are checked against the new rate when they post, so a customer invoice PSA taxed at the old rate goes on the posting exception list for a person to void and reissue.
- Tax on supplier invoice lines, worked out by Finance on the invoice date. The reclaimable part goes to the input VAT account (2210). The rest is added to the line's cost, for example business entertainment (`STD20NR`).
- Tax on customer invoice lines, worked out by PSA (PSA-005) and checked by Finance against the dated rate. A line taxed at the wrong rate goes on the posting exception list and nothing posts.
- Output VAT to 2200 and input VAT to 2210, through posting rules held as data (basis `tax`).
- Only PSA's own invoice command can send an invoice: a relayed outbox row must carry the matching event written for a signed-in person. A row queued any other way, for example by a service account, is refused and listed (`fin_relay_refusals`).
- PSA invoice voids (`customer_invoice.voided`) reverse the whole invoice: revenue, VAT and the receivable.
- The VAT return for a date range (`fin_tax_return`): boxes 1 to 7 from posted invoices, beside the movements on the tax control accounts, with each box drilling to its invoice lines (`fin_tax_return_lines`).

## Not in version 1 (use the agent or adviser's own process meanwhile)

- Reverse charge (services from abroad, construction), so box 2 and the EU-specific boxes 8 and 9 are always 0.
- Partial exemption calculations and the annual adjustment. Only a fixed reclaimable share per code is supported.
- Bad-debt relief, the flat-rate and cash-accounting schemes, and Making Tax Digital submission. The return is a report for a person to submit.
- Withholding tax (`Put_Withholding_Tax_Code`) and US sales tax. A US company needs a sales tax engine, such as an integration to a tax service, until a later row.
- Tax in foreign currency. Events are in the company's base currency only (FIN-007).
- Credit notes for part of an invoice. A void reverses the whole invoice, and a corrected invoice is a new one.

Linked from the Finance design note (`design.md`, "Indirect tax").
