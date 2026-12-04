# Payroll bank credit file source

- **Layout:** our own illustrative fixed-width file for INT-011. Each record is 100 characters.
  - The credit record follows the field order and widths of the UK Bacs Standard 18 credit record, as commonly described by payroll and bureau software:
    - destination sort code and account
    - account type
    - transaction code 99
    - originating sort code and account
    - a 4-character free field
    - amount in pence (11)
    - originator name, reference and account name (18 each)
  - The header (`HDR`) and trailer (`TRL`) are simplified. They are not the Bacs VOL1/HDR1/UHL1/EOF/UTL1 labels.
  - The trailer carries the record count and the credit total in pence.
- **Not checked against the Pay.UK standard documents**, which were not read for this example. Before using it with a real bank or Bacs bureau:
  - Agree the exact header and trailer layout with them.
  - Confirm the processing-day rules.
  - Confirm whether they want a contra record.
- **Test data:** every bank detail is synthetic. Sort codes `00-99-xx` are not issued to any bank, and account numbers are `9999xxxx`. The committed test output masks them (INT-017).
- **Who adopts it:** FIN-012 (bank interfaces) and FIN-013 (payroll interfaces) take this spec as their payment file instead of writing a second file layer. FIN-012's ISO 20022 pain.001 is a separate XML spec.
