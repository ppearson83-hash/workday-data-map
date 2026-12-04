# What we share with Payroll bank credit file (UK, fixed width)

**Why:** Pay each worker's net pay into their bank account. The payroll team sends one fixed-width file per pay date to the bank or Bacs bureau: a header naming the paying account and date, one 100-character credit record per worker in the UK Standard 18 detail layout, and a trailer with the record count and the credit total in pence. The file must tie to the approved payment run before it is released (INT-017), and it is the bank file FIN-012 and FIN-013 adopt instead of writing a second file layer.

**How often:** per pay date.

**How long they keep it:** still being agreed with them; ask HR.

## What we send about you

- **Name and basic details:** Bank account holder name
- **Pay and pension details:** Net pay for period
- **Bank details:** Bank sort code or routing number, Bank account number

## What we do not send

They have a place for these, but we leave them empty:

- Header filler
- Free format
- Trailer filler

## If something is wrong

The details come from your HR record. Check and correct them in the HR self-service app under your personal information. If you cannot change something yourself, ask HR; the next file sends the corrected value.
