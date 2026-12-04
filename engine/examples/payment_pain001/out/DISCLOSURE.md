# Disclosure record: Supplier payment file (ISO 20022 pain.001 credit transfer)

| | |
|---|---|
| Recipient | Supplier payment file (ISO 20022 pain.001 credit transfer) |
| Purpose | Pay the suppliers in an approved payment run. Finance approves a payment run (the preparer and the releaser are different people and the run is locked once released, FIN-012); this file asks the paying bank to make one credit transfer per payment. It is generated only: nothing here connects to a bank or moves money (SEC-002). A person uploads the file through the bank's own channel, under the bank's own approval rules. |
| Frequency | per released payment run |
| Delivery | portal_upload |
| Retention at the recipient | ⚠ Not recorded yet: agree it in the data processing terms with the recipient |
| Map version | `map-5158ae5021` |

## Personal fields sent (6)

| Supplier field | What it is | Sensitivity class | Special category | Required by supplier | Why sent (if optional) |
|---|---|---|---|---|---|
| EndToEndId | End to end id | internal | no | M |  |
| InstdAmt | Instd amt | internal | no | M |  |
| Ccy | Pay currency | internal | no | M |  |
| Cdtr | Cdtr | contact | no | M |  |
| CdtrAcct | IBAN | bank | no | M |  |
| Ustrd | Ustrd | internal | no | O | The supplier matches the payment to its invoices by these references |

## Fields left blank (1)

- CdtrAgt (BIC or SWIFT code): agreed blank

Classes come from the security design (`out/security/summary.json`, SEC-023). Built from the same mapping as the FDD.
