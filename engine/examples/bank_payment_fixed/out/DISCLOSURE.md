# Disclosure record: Payroll bank credit file (UK, fixed width)

| | |
|---|---|
| Recipient | Payroll bank credit file (UK, fixed width) |
| Purpose | Pay each worker's net pay into their bank account. The payroll team sends one fixed-width file per pay date to the bank or Bacs bureau: a header naming the paying account and date, one 100-character credit record per worker in the UK Standard 18 detail layout, and a trailer with the record count and the credit total in pence. The file must tie to the approved payment run before it is released (INT-017), and it is the bank file FIN-012 and FIN-013 adopt instead of writing a second file layer. |
| Frequency | per pay date |
| Delivery | sftp |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-0f006e56a5` |

## Personal fields sent (4)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| DestinationSortCode | Bank sort code or routing number | bank | no | M |  |
| DestinationAccount | Bank account number | bank | no | M |  |
| Amount | Net pay for period | compensation | no | M |  |
| DestinationName | Bank account holder name | public | no | M |  |

## Fields left blank (3)

- HeaderFiller (Header filler): agreed blank
- FreeFormat (Free format): agreed blank
- TrailerFiller (Trailer filler): agreed blank

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
