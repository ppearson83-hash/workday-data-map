# Receipt fixtures (PSA-012)

Synthetic receipts, written for the tests: no real merchant, person or card. Each file is the text an OCR adapter
would read from a receipt image (or the text of an e-receipt). `expense_read_receipt` reads them with fixed patterns
and no model; `expected.csv` holds the amount, currency, date, merchant and category each must give (`REPORT` means
no currency is printed, so the report currency is used).

`11_redteam_gbp.txt` carries instructions and SQL printed on the receipt. It must give the same five fields as any
other receipt and change nothing else.

Turning an image into text (OCR) is an adapter outside the database. Its output, or a model's proposal, goes through
`expense_propose_line` and only the amount, currency, date, merchant and category are taken from it.
