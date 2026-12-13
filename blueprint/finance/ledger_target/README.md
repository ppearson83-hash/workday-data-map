# Keep-your-ledger mode (FIN-019)

**Decision this note makes:** the posting engine does not write to "the ledger". It writes one **journal export record** to a **ledger target**. The target is either the built-in ledger (`blueprint/finance/schema.sql`) or an external accounting package. Business Central is the first external target (INT-022). Owner open question 2 ("is the new ledger the statutory system of record, or does it run beside an existing one?") then becomes a per-company setting, `ledger_target = builtin | business_central`, not a redesign.

Files in this folder:

| File | What it is |
|---|---|
| `journal_export.schema.json` | The contract: JSON Schema for one export record. |
| `ledger_target.py` | `check(record)` (every reason a record must not be sent), `export_id(key)` and `bc_plan(record)` (the Business Central lines it becomes). Pure functions, no network. |
| `business_central.json` | Field-by-field mapping to Business Central API v2.0. Each field is marked `docs`, `docs+migrate` or `assumed`, with an example account and dimension map. |
| `examples/*.json` | The record filled in for three events: a PSA customer invoice, a payroll cost journal and an approved supplier invoice. |
| `../tests/test_ledger_target.py` | Checks the examples, refuses broken records, checks the mapping marks its sources, and checks the FIN table below covers every Finance item. |

Check the examples and print the Business Central plan:

    python3 blueprint/finance/ledger_target/ledger_target.py blueprint/finance/ledger_target/examples/*.json

## 1. The ledger target interface

Every target implements the same six operations. The posting engine (FIN-006, FIN-007) only knows these.

| Operation | Built-in ledger | Business Central |
|---|---|---|
| `send(record)` | Insert `journal` and `journal_line` in one transaction. The FIN-018 triggers enforce balance, open period and immutability. | Duplicate check, stage lines in the export batch, compare the staged totals, post, read the entries back (section 4). |
| `status(export_id)` | `journal` row with that export id | `generalLedgerEntries` filtered on `documentNumber` |
| `accounts()` | `ledger_account` | `accounts` (number, accountType, blocked, directPosting) |
| `dimensions()` | `dimension_type`, `dimension_value` | `dimensions`, `dimensionValues` |
| `period_status(date)` | `fiscal_period.status` | `accountingPeriods.closed`, then the post action's answer (section 3) |
| `balances(period)` | `v_trial_balance` | `trialBalance` with `dateFilter` |

The built-in ledger needs one addition when FIN-006 builds it: a unique `export_id` on `journal`. Then a retried record is refused there too, the same way it is in Business Central.

## 2. The export record

One balanced journal in base currency. All amounts are decimal strings (`"2400.00"`), never floats. The full rules are in `journal_export.schema.json`, and `check()` adds the rules a schema cannot express.

| Part | Fields | Rule |
|---|---|---|
| Identity | `idempotency_key`, `export_id`, `supersedes` | The key is `<source kind>:<source document id>:v<version>`. A retry sends the same key. `export_id` is `FL` plus 12 base32 characters of the key's SHA-256, so it fits Business Central's 20-character document number. |
| Header | `company_code`, `accounting_date`, `period`, `journal_source`, `source_document {kind, id, number}`, `base_currency`, `memo`, `reverses_export_id`, `posted_by_type` | The date is inside the period. The key names the source document id. `posted_by_type` has no default, as in FIN-018. |
| Lines (2 or more) | `line_no`, `account` (our code), `debit`, `credit`, `description`, `txn_currency`, `txn_amount`, `party`, `dimensions {type: value}` | Exactly one of debit and credit is non-zero. Debits equal credits. |

The three filled examples (synthetic company `DEMO-US`, no tenant data):

**PSA customer invoice** (`examples/psa_customer_invoice.json`, key `customer_invoice:6f1c…8e11:v1`, export `FLKING3LRUCIU5`)

| Line | Account | Debit | Credit | Dimensions |
|---|---|---|---|---|
| 1 | 1200 Receivables (customer C-0042) | 12,000.00 | | customer_group SERVICES |
| 2 | 4000 Services revenue | | 7,500.00 | project P-1001, cost_center CC300, customer_group SERVICES |
| 3 | 4000 Services revenue | | 4,500.00 | project P-1002, cost_center CC300, customer_group SERVICES |

**Payroll cost journal** (`examples/payroll_cost_journal.json`, key `payroll_result:2b9e…3a21:v1`, export `FLZROCUPI33BDL`, sent by the FIN-013 import as `integration`)

| Line | Account | Debit | Credit | Dimensions |
|---|---|---|---|---|
| 1 | 6000 Salaries | 50,000.00 | | cost_center CC100 |
| 2 | 6000 Salaries | 30,000.00 | | cost_center CC200 |
| 3 | 6010 Employer payroll taxes | 3,825.00 | | cost_center CC100 |
| 4 | 6010 Employer payroll taxes | 2,295.00 | | cost_center CC200 |
| 5 | 2100 Net pay payable | | 60,000.00 | |
| 6 | 2110 Employee withholdings payable | | 20,000.00 | |
| 7 | 2120 Employer payroll taxes payable | | 6,120.00 | |

**Approved supplier invoice** (`examples/supplier_invoice.json`, key `supplier_invoice:9a8b…7c6d:v1`, export `FLNEWY2ACFPFPS`)

| Line | Account | Debit | Credit | Dimensions |
|---|---|---|---|---|
| 1 | 6400 Software subscriptions | 2,000.00 | | cost_center CC200 |
| 2 | 6400 Software subscriptions | 400.00 | | cost_center CC100 |
| 3 | 2000 Payables (supplier S-0107) | | 2,400.00 | |

## 3. Source of truth in external mode

| Thing | Source of truth | What our app keeps |
|---|---|---|
| Chart of accounts | **The external ledger.** Accounts are created there. | A read-only copy, refreshed before each export run, plus our account map (our code to theirs). An export naming a missing, blocked, non-posting or no-direct-posting account is refused before sending, using the same test as `migrate/src/setup.js`. |
| Dimensions and values | **Shared.** We own the dimension types and values on our documents (project, cost center). The external ledger owns its dimension codes. | The dimension map. A missing value is created in the external ledger by the setup step, never by the export. |
| Period status | **The external ledger.** | `accountingPeriods.closed` (fiscal year closed) is read before sending. Business Central's posting window (General Ledger Setup "Allow Posting From/To") has no API v2.0 resource that we found, so the post action's refusal is the final answer. Our documents still have their own approval and state rules. |
| Balances and trial balance | **The external ledger.** | Our export totals per period and account, used to reconcile (section 7). |
| Customer and supplier sub-ledgers, open items, payments | **Our app.** | Receivable and payable lines post to control accounts in the external ledger. |
| Source documents and approvals | **Our app.** | |

## 4. Delivery, rejection and retry without a duplicate

The outbox row for the posting event stays unprocessed until its record is **delivered**. Each attempt is logged with its status and the ledger's message. One worker per company holds a lock while it uses the export batch, because staging clears the batch.

```
pending ──check() fails──────────────────────────────▶ rejected (contract)
pending ──mapping gap────────────────────────────────▶ rejected (mapping_missing)
pending ──1. entries with documentNumber = export_id?
            ├─ yes, totals match ───────────────────▶ delivered (already_posted)
            ├─ yes, totals differ ──────────────────▶ held (posted_differs): a person decides
            └─ no ─▶ 2. clear unposted lines in batch FINEXPORT, stage lines and dimensions
                     3. staged lines and totals equal the plan? no ─▶ held (batch_differs)
                     4. post
                        ├─ 204, entries read back match ─▶ delivered
                        ├─ 429, 5xx or timeout ──────────▶ retrying: back to step 1, never straight to post
                        └─ 400 posting error ────────────▶ rejected (ledger): the ledger's message is shown
```

- **Why no duplicate:** every attempt starts with step 1. A post that timed out but committed is found by its document number and marked delivered. This is the same rerun guard `migrate/src/journals.js` uses for the history load, and the Business Central client already refuses to retry a write on 503 or 504.
- **How a rejection is surfaced:** a rejected or held record is an item in the finance exceptions inbox, showing the source document, the export id, the ledger's message, and which side must change (our mapping, or the external ledger's posting window or account).
- **Retry after a fix:** when the mapping or the external ledger is fixed, the person presses retry. The same key goes back in at step 1.
- **When the journal itself must change** (for example, its date falls in a period that is now closed): the source document gets a new version, so the key becomes `…:v2` with `supersedes` set to the v1 key. Version 2 is sent only after step 1 shows v1 never posted. Version 1 is then marked superseded.
- **A correction after delivery** is never an edit. It is a reversing record (`journal_source = reversal`, `reverses_export_id` set) plus a new one, the same rule as the built-in ledger.

## 5. Mapping to Business Central

Full detail is in `business_central.json`. Its sources are the API v2.0 resource pages on Microsoft Learn (read 2026-12-02) and the `migrate/` code, which already loads journal lines and dimensions into the sandbox.

| Export field | Business Central field | Source |
|---|---|---|
| (constant) | `journalLine.accountType = 'G/L Account'` | docs+migrate |
| `lines[].account` via the account map | `journalLine.accountNumber` | docs+migrate |
| `header.accounting_date` | `journalLine.postingDate` | docs+migrate |
| `export_id` | `journalLine.documentNumber` (and the duplicate check on `generalLedgerEntry.documentNumber`) | docs+migrate; the 20-character limit is assumed (not on the API page) |
| `header.source_document.number` | `journalLine.externalDocumentNumber` | docs+migrate; the 35-character limit is assumed |
| `debit - credit` | `journalLine.amount` (positive is a debit) | docs+migrate |
| `lines[].description` | `journalLine.description` | docs+migrate; the 100-character limit is assumed |
| `idempotency_key` | `journalLine.comment` | assumed |
| `line_no × 10000` | `journalLine.lineNumber` | assumed |
| `lines[].dimensions` via the dimension map | `dimensionSetLine {id, valueCode}` under the journal line | docs+migrate |
| (batch) | `journal.code = FINEXPORT`, then the bound action `journals({id})/Microsoft.NAV.post` | code: docs; 10-character limit: assumed; post: docs+migrate |
| `txn_currency`, `txn_amount` | **none**: `journalLine` has no currency property | docs |
| `party` | **none** on a G/L line | by design |
| `posted_by_type` | **none**: Business Central records the integration user | docs |
| Read back | `accounts`, `dimensions`, `dimensionValues`, `accountingPeriods {closed, dateLocked}`, `trialBalance` (amounts are typed string), `generalLedgerEntries` | docs (+migrate for accounts, dimensions, entries) |

INT-024: one account and dimension mapping file per company, shared by the migration pipeline and this export. The company's ledger map (`migrate/config/ledger_map*.json`) is that file; `load_ledger_map(<file>)` makes it the mapping `bc_plan` uses, and `map_account` / `map_dimension` resolve codes with the migration's own rules (including `_default: "same_code"`). The export's command reads `migrate/config/ledger_map.json` by default (`--ledger-map <file>` for another company); the maps in `business_central.json` are only an example in the same shape. `migrate/test/tbcontrol.test.js` fails if the two sides resolve any account or dimension differently.

## 6. Which Finance items each mode needs

"Reduced" means the item still ships in keep-your-ledger mode, but smaller.

| Item | Title | Keep-your-ledger | What changes in keep-your-ledger mode |
|---|---|---|---|
| FIN-001 | Score the Finance KB against a question set | needed | Mode-independent. |
| FIN-002 | Finance coverage and gap inventory | needed | Mode-independent. |
| FIN-003 | Lineage chain, source document to ledger and payment | reduced | The chain ends at the export id. The ledger leg is a read of external entries by document number. |
| FIN-004 | Cost model by headcount band | needed | Done. External mode adds the package's own licence, which the owner supplies. |
| FIN-005 | Foundation schema: accounts, fiscal calendar, dimensions | reduced | Accounts and periods become a synced read-only copy plus the account map. Dimensions stay ours. |
| FIN-006 | Journal and posting engine, manual journals to trial balance | reduced | Posting produces export records. Manual journals and the trial balance live in the external ledger. |
| FIN-007 | Account posting rules from sub-ledger events | needed | This is what turns documents into export records. |
| FIN-008 | Fiscal period status and hard period locks | reduced | Becomes a read of the external period status plus handling of its refusal. |
| FIN-009 | Close checklist and agent-drafted close pack | reduced | Covers our sub-ledgers, an empty export queue and the reconciliation. The ledger close happens in the package. |
| FIN-010 | AR cash application and aging | needed | The receivables sub-ledger stays ours. |
| FIN-011 | AP first slice: capture, match, approval | needed | The payables sub-ledger stays ours. |
| FIN-012 | Bank interfaces and bank reconciliation | reduced | Payment files out stay ours. Reconciling the G/L cash account moves to the package. |
| FIN-013 | Payroll cost interface | needed | Posts through the export, like any other event. |
| FIN-014 | Budgets and position-based headcount budget | reduced | Actuals come from the external trial balance. |
| FIN-015 | Multi-company research | not needed | Intercompany, eliminations and consolidation stay in the package. |
| FIN-016 | Reproducible closed balances and ledger reconciliation before cutover | reduced | Becomes a per-period reconciliation of export totals against external entries. Reproducibility cannot be guaranteed (section 7). |
| FIN-017 | Request and response fields map layer | needed | Mode-independent. Done: `kb/snapshot/finance/apis/op_fields.csv` and `op_field_map.csv`. |
| FIN-018 | Control holes in the published schema | reduced | The ledger triggers govern the built-in target only. In external mode, `check()` and the document controls apply. |
| FIN-019 | Keep-your-ledger mode | needed | This note. Next comes the worker. |
| FIN-020 | Indirect tax | reduced | Tax is calculated on our documents. Returns are filed from the package. |
| FIN-021 | Approvals routed to dated role holders | needed | Mode-independent. It is the one approvals inbox. |
| FIN-022 | Budget, actuals and commitments at approval | reduced | Actuals are a cached external balance, minutes old. |
| FIN-023 | Event log back-dating and migration role | needed | Mode-independent. |
| FIN-024 | Approving and viewing groups in the Finance KB | needed | Mode-independent. |
| FIN-025 | Events that end free hosting | needed | Done. |
| FIN-026 | Link Finance operations to their business processes | needed | Mode-independent: KB research. |
| FIN-027 | Payroll operations for Finance in the KB | needed | Mode-independent: KB research. |
| FIN-028 | Intercompany journals and eliminated consolidation | not needed | The external ledger owns intercompany and consolidation. |
| FIN-029 | Cash position per bank account from statement lines | reduced | Statement balances stay ours. The book side becomes the external ledger's cash account balance. |
| FIN-030 | Consolidation eliminations as a design decision | not needed | The external ledger owns eliminations. |
| FIN-031 | Default approvers where Workday documents none | needed | Mode-independent. It feeds the one approvals inbox. |
| FIN-032 | Harden finance approvals (void, re-route, draft start) | needed | Mode-independent. Part of the one approvals inbox. |
| FIN-033 | Approvals fail closed, one resolver pass, server-set creator | needed | Mode-independent. Part of the one approvals inbox. |
| FIN-034 | Least-privilege finance loader login | needed | Mode-independent. Loads the chart of accounts into the blueprint ledger. |
| FIN-035 | Per-company close controls: second controller, no skipping checked tasks | needed | Mode-independent. Tightens the FIN-009 period close. |
| PSA-008 | Revenue recognition with a contract asset and liability roll-forward | needed | PSA sends `revenue.recognized` through the outbox like an invoice. Its journal (`journal_source` `revenue_recognition`) has no control account: each line moves contract assets (1250), contract liabilities (2350) or revenue (4000), so the account map needs those two balance sheet accounts. The roll-forward stays in PSA. |

**The first shippable slice in keep-your-ledger mode is an approved supplier invoice posted to Business Central.** It needs:

- FIN-019: the export worker.
- FIN-005, reduced: chart sync and the account and dimension maps.
- FIN-007: the supplier-invoice posting rules.
- FIN-011: AP capture and approval.
- FIN-008, reduced: the period status read.

The second slice adds the PSA customer invoice (FIN-010) and the payroll cost journal (FIN-013). Both use the same worker.

## 7. What is lost in external mode

1. **Drill-down from balance to source document.** A Business Central entry carries the export id, the source document number and the line description. Getting back to the document, its approvals, the customer or supplier, and the transaction currency needs our app. A person who works only in the package sees less.
2. **Reproducible closed balances (FIN-016).** Users of the package can reopen the posting window or post manual journals into a month we consider closed. We cannot prevent this. At each close we keep a snapshot of the external trial balance and our export totals, and report any later drift. This detects a change but cannot stop one.
3. **Ledger controls.** The FIN-018 triggers (immutable rows, balance at commit, the actor type with no default) do not govern the package. The package's own permissions and audit apply there.
4. **Foreign-currency detail.** Business Central receives base-currency amounts only.
5. **Prevention becomes detection.** A period can close in the package between our check and the post, so the result is a rejection to handle, not a rule that stops it.
6. **Live numbers at approval (FIN-022)** use a cached balance, not the ledger at that moment.
7. **One-question answers for agents.** An "explain this balance" tool must read both systems.

The trade is explicit: external mode gives statutory accounts in a ledger the auditors already accept, and gives up drill-down depth and closed-period guarantees. The built-in mode keeps both, and the record and interface are the same either way.
