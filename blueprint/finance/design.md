# Finance, redesigned AI-native (what to keep from Workday, what to drop)

This is the opinionated summary. Evidence is in the KB files; detail in `business_processes/lifecycle.md` (BP mechanics) and `apis/apis.md` (API notes).

## What Workday teaches us (keep)
1. **One ledger, many sub-ledgers.** Operational documents (supplier invoice, customer invoice, payment, receipt, asset event) never write the GL directly. They create *operational journals* through *account posting rules* (e.g. spend category -> ledger account). Only the Accounting Journal Event writes accounting journals directly. Keep this: it is what makes drill-down and audit work.
2. **Worktags = dimensions.** Every line carries cost center, fund, project, grant, region, custom worktags 01-15, etc. In the catalog this is a 137-column "worktag block" repeated on 90 tables (4,023 FK edges). The concept is right; the physical shape is not.
3. **Header -> line -> split.** Requisition, PO, receipt, supplier invoice and customer invoice all follow document -> line -> split (split = spread a line across dimensions).
4. **Routing to roles on organizations, not to people.** Approvals go to "Cost Center Manager of the line's cost center", so org changes don't break workflow.
5. **Effective vs entry time.** Workday keeps both; a free system should too (bitemporal).

## What to drop or replace
| Workday mechanism | AI-native replacement |
|---|---|
| 76+ configurable BP definitions with steps/conditions in the tenant | One generic state machine per document type (`draft -> submitted -> approved -> posted -> paid/closed`, `canceled`, `reversed`), transitions and approval rules as **policy-as-code** in the repo (versioned, testable) |
| Domain security policies x BP security policies x ~1,000 domains | ~10 roles + attribute rules (company, cost center, amount) enforced by Postgres **row-level security**; segregation of duties checked at each transition; `actor_type = human / agent` on every audit row |
| 137 worktag FK columns per line | `line_dimension(line_id, dimension_type, value_id)` or a `dimensions jsonb` column, validated by a `dimension_rule` table (which worktags are required/allowed per account/spend category) |
| 1,347 SOAP verbs (Get/Put/Submit/Import/Cancel per object) | ~40 REST resources + `:submit / :approve / :post / :reverse` actions, an event outbox (CloudEvents), and a handful of task-shaped **MCP tools** for agents (`draft_transaction`, `validate`, `explain_balance`, `submit_for_approval`, `run_sql_view`) with `dry_run` that returns the journal impact |
| EIB / Import_ ops | `POST /imports` (NDJSON) -> job with per-row errors |
| RaaS / WQL custom reports | Read-only SQL views (`v_trial_balance`, `v_ap_aging`, `v_cash_position`) over Postgres, or Parquet + DuckDB for the static explorer |
| Humans keying invoices, coding lines, matching bank lines | Agents propose (OCR -> draft invoice, suggest spend category + dimensions from history, 3-way match, bank-line matching, accrual suggestions); humans review **exceptions only**, above thresholds or where policy says so |

## Minimal free stack
Postgres (Supabase free tier or self-hosted) + PostgREST/RLS for the API, a small worker for posting rules and the event outbox, DuckDB/Parquet for analytics and the Vercel explorer. Ledger entries are append-only; corrections are reversing entries; balances are views or materialized snapshots per period.

What it costs to run: `cost_model/README.md` (FIN-004), by headcount band, with sourced prices. "Free" means free software; production hosting starts at about $31 a month without model calls.

## Posting as a pure function
`post(document, posting_rules, period_status) -> [journal_line]` with no side effects. Agents and humans can call it in dry-run, tests can snapshot it, and audit can recompute any balance from documents + rules. This single design choice replaces most of Workday's accounting configuration surface.

## Core tables to build first (see `data_model/postgres_schema.sql`)
company, currency, fiscal_period, ledger_account (+ account_set hierarchy), dimension_type / dimension_value / dimension_rule, party (supplier, customer, worker-as-payee, one table with roles), journal + journal_line (+ line_dimension), posting_rule, document + document_line (typed: requisition, purchase_order, receipt, supplier_invoice, customer_invoice, expense_report), payment, bank_account, bank_statement_line, reconciliation_match, asset + asset_event, budget + budget_line, approval_policy, workflow_event (append-only), audit_log.

## Known blind spots in the Workday evidence
- The catalog has **no journal, ledger or balance tables**; they exist only as API objects (`Financial_Management.Get_Journals`, `Submit_Accounting_Journal`). The GL design above is therefore from docs + APIs, not the data catalog.
- 75% of Finance tables are attribute-less stubs (business_asset, project, award, fiscal_schedule, every tax table).
- Billing, revenue recognition, customer contracts and projects are marked `scope = psa_owned` and are designed in the PSA KB.

## Foundation (FIN-005)
The settled base that posting code builds on, in `schema.sql` (foundation section), with `crosswalk.csv` naming the Workday KB table and column behind every foundation column, and `seed/seed.sql` (one company, a starter chart, twelve periods).
- **Shared, not copied.** Company, currency, org_unit, person and employment come from the shared core. `party` (supplier, customer, payee) moved into the core in migration `0016_party.sql`, so a customer is one row for Finance and PSA.
- **Fiscal calendar.** `fiscal_year` and `fiscal_period` reject overlapping dates for one company (exclusion constraints), and a period must lie inside its year.
- **Chart of accounts.** Every account has a type. Summary accounts (`is_posting` false) replace Workday's account summaries, and a journal line on a summary account, or on an account outside its valid dates, is refused.
- **Dimensions.** A dimension value that is a core object points at it: cost center to `org_unit`, worker to `employment`, customer and supplier to `party`. A project points at PSA's project (no foreign key, because Finance loads without PSA). Approval routing will read dated role holders on the org_unit (FIN-021), so `dimension_value` has no manager column.
- **Keep-your-ledger.** `ledger_target_setting` picks the target per company, and `ledger_account.external_code` and `dimension_type.external_code` are the account and dimension maps (FIN-019).
- **Out of scope for version 1.** Tax codes are still the free-text `document_line.tax_code`, which FIN-020 replaces with a dated tax code table. Adjustment periods are not included.

## Period status and locks (FIN-008)

- `fiscal_period.status` is the general-ledger lock. `fiscal_period_ledger_status` adds a separate lock per sub-ledger (ap, ar, assets, payroll). A journal takes its sub-ledger from `fin_journal_ledger(journal_source)`, so closing AP refuses supplier-invoice journals while manual journals in the same period still post.
- A refused post names the period and company, for example `fiscal period 2026-11 of company DEMO-US is closed for AP`.
- People change status only through `fin_close_period(period, ledger, reason)` and `fin_reopen_period(period, ledger, reason)`. They need the `finance_controller` role for that company (scope all, or an org or org subtree that is or contains the company's own org unit, checked by `fin_controls_company`; a cost center alone is not enough), must be a signed-in person (not an agent), and a reopen from closed needs a reason (trimmed, at most 500 characters). When `period_control_setting.reopen_needs_second_person` is on, the person who closed the period cannot reopen it.
- Every change writes an `event_log` row (`fiscal_period.reopened` or `fiscal_period.status_changed`, with the reason as rationale) and an append-only `fiscal_period_status_change` row. `v_fiscal_period_status_history` lists them with company, period, actor and time.

## Posting engine, first slice (FIN-006)

- One command posts a journal: `fin_post_journal(document, dry_run)`. The document is the FIN-019 journal export record (`ledger_target/journal_export.schema.json`), so a manual journal, an import and later the sub-ledger feeds (FIN-007) all send the same shape.
- The lines come from the pure function `fin_post_plan(document, posting_rules, period_status)`. It is declared immutable and reads nothing. It returns the planned lines, the period, the totals, warnings (no memo, a closing period, an account debited and credited in one journal) and errors (unbalanced, fewer than two lines, a closed period or sub-ledger, a category with no posting rule). The command adds the chart-of-accounts checks (unknown, summary or out-of-date accounts) and a reversal check.
- Dry-run returns that plan plus the export id and the ledger target, and writes nothing.
- The idempotency key is `<source kind>:<source id>:v<n>`. A second post with the same key returns the first journal and posts nothing. `fin_export_id(key)` gives the same export id as `ledger_target.export_id()`.
- The ledger target is per company (`ledger_target_setting`). Builtin writes `journal` and `journal_line`, where the FIN-018 triggers still enforce balance, open period and immutability. An external target (Business Central) queues the full export record in `journal_export_outbox` for the INT-022 sender. The caller does not change.
- Corrections are reversals only. `fin_reverse_journal(journal, reason)` posts the swapped lines with `reverses_journal_id` set, and a journal is reversed at most once.
- `trial_balance` is updated as lines post. `fin_rebuild_trial_balance()` throws it away and rebuilds it from the journal, with identical figures.
- Who can post: application sessions need a signed-in person with `finance_accountant` (or `finance_controller`) for the company. An agent may dry-run but not post. A load posts as `integration` and the owner posts as `system`. A person's post is also an event in `event_log` (`journal.posted` or `journal.reversed`).
- Safety rules from the security review:
  - Idempotency keys and export ids are unique per company.
  - Only `fin_reverse_journal` can set a reversal. It builds the key and mirrors the lines itself, within the same company. `fin_post_journal` refuses `reverses_export_id`, `reversal:` keys and the `reversal` source.
  - Amounts must be finite, and `journal_line` refuses NaN.
  - Free text is capped: memo 500, description 100, dimensions 20 pairs of 40/60 characters. `journal_source` must be on the contract's list.
  - The outbox record is rebuilt field by field, never copied from the caller. `supersedes` must name an earlier version of the same source document in the same company.
  - A load needs an open load batch. The batch id is stored, and the load writes an event as `finance_journal_load`.
  - `journal_export_outbox` and `trial_balance` have row-level security on, and their rights are revoked from public.
  - A line is limited to 1e12, and `txn_amount` gets the same finite-number checks.
  - `supersedes` must name a lower version that no other record has superseded.
  - People post manual, allocation and revaluation journals, and loads post manual and payroll journals. Other sub-ledger sources wait for the FIN-007 feeds. Payroll imports (FIN-013) post their payroll and allocation journals through the sub-ledger path.

## Multi-company (FIN-015)

The design is in `multi_company.md`: one company per journal, intercompany as linked journals, and consolidation and translation derived from posted lines. `journal_line.company_id` is set from the journal. `journal.intercompany_group_id` and `journal_line.intercompany_company_id` are reserved.
- Consolidation is derived from posted journals: there are no consolidation tables (KG-06).
- Bank balances are derived from statement lines (statement balance) and the bank account's ledger lines (book balance): there is no bank balance table (KG-07).

## Intercompany journals and the consolidated view (FIN-028)

- `fin_post_intercompany({idempotency_key, header, companies: [{company_code, lines}, {company_code, lines}]}, dry_run)` posts one journal per company in one transaction, with a shared `intercompany_group_id`. The two companies' lines must leave equal and opposite differences. The function adds the balancing due-from line (debit) or due-to line (credit) from `intercompany_profile` for the company pair, and names the partner on it. Any partner a caller puts on a line is dropped.
- If either company's period is closed, or either side fails, nothing is written for either company.
- One idempotency key covers both sides. A retry returns the same group. A key that either company already used for anything else is refused, so a group can never hold one side only. A replay with the same key returns the original group even if the payload differs, as `fin_post_journal` does.
- Role checks run first, and an unknown company gets the same refusal as one out of reach, so refusals don't reveal which companies exist. The consolidated view is human-only (SEC-002): agent sessions are refused.
- Partners can only be named through this path: `fin_post_journal` refuses lines with `intercompany_company`.
- Both companies must share a base currency for now. Cross-currency intercompany is refused, because its due-to and due-from need a revaluation rule (later item).
- A person needs `finance_accountant` in both companies. Agents can dry-run only. Loads are refused.
- Reversals go through `fin_reverse_intercompany(group, reason)`, which mirrors every journal in the group under a new group. `fin_reverse_journal` refuses intercompany journals, so one side can never be reversed alone.
- `fin_consolidated_balance(parent_code, year, period, rate_type)` sums the parent's subtree for the parent's period. It translates each company's `base_amount` at the latest rate of that type on or before the period end, and reports intercompany lines whose partner is inside the subtree as `eliminated_net` instead of `net`. A missing rate is an error that names the company; it never falls back to 1.0. The caller needs the role in every company of the subtree.
- Translation differences are not posted yet. They will be a translation adjustment journal (multi_company.md section 4).

## Finance lineage chain (FIN-003)

`lineage/finance_lineage.csv` traces a document through procure-to-pay (`p2p`), cash application (`cash_app`) and record-to-report (`r2r`), one row per hop. Each row starts with the `psa_chain.csv` columns for the hop's target table, then the hop columns: `flow, step, from_table, via_column, to_table, direction, hop_source, hop_confidence, ledger_link, chain_kb`. `lineage/build.py` writes it, and `build.py --check` fails if the file is stale or a catalog hop has gone from `relationships.csv`.
- From `supplier_invoice_line` you can follow hops back to the purchase order line, the receipt and the requisition, and forward to the payment application, `supplier_payment` and `settlement_run`.
- From `customer_payment_for_invoices` you can follow hops through `customer_payment_application` to `customer_invoice_document`, the same `table_id` the PSA chain uses, and on to revenue installments.
- Every Workday-to-Workday hop is a catalog relationship with confidence `high`. The catalog has no journal table (KG-06), so hops into the ledger end at this blueprint's `journal`, matched on `journal.source_document`, and are marked `hop_source=blueprint, hop_confidence=inferred, ledger_link=inferred`.
- The requisition is reached at header level (`receipt.requisitions`, `requisition.purchase_orders`). The catalog has no requisition line to purchase order line link.

## Approvals routed to dated role holders (FIN-021)

- **Holders** are shared-core role assignments: `role_assignment` with `scope = 'segment'` and `segment = {"dimension_value_id": ...}` on a position, dated by `valid_during`. The person is whoever sits in the position on the date (`approver_holder`) and is an active employee.
  - Finance adds the role names `cost_center_manager`, `fund_manager`, `region_costing_manager` and `budget_owner`, and reuses `project_manager`.
  - Finance has no holder table of its own, and a segment assignment grants no data access.
  - These roles, and the `finance_controller` fallback, carry the SEC-009 duty `approve_finance_document`. The toxic pair `roles_and_finance_approval` stops a security_admin from making themselves an approver.
- **Routes**: `fin_approval_route (doc_type, dimension_type, role_code)` says which role approves which dimension. The seed routes cost centers and projects for requisitions, purchase orders, supplier invoices and expense reports.
- **Resolver**: `fin_resolve_approvers(document, on_date)` returns, for every line and every routed value on it (including split shares), the approver on the routing date.
  - Submission routes by the holders **today**, not on `doc_date`, so back-dating a document cannot pick a former holder. Both dates are recorded on the workflow event.
  - Asking about another date (`fin_document_approvers(document, date)`, `fin_dimension_role_holder`) answers for that date.
- **Who never approves**: the submitter, the document's creator and the worker on a worker party. The process records one of them as its subject, so the inbox and SEC-009 refuse them even as a delegate. `fin_decide` refuses every one of them, as the decider or as the person decided for, and the document does not count an approval decided by or for any of them, even one made in the plain inbox.
- **Fallback** (stated) applies when a value has no active holder, or its holder may not approve:
  1. The holder of the same role on the nearest parent value **in the same company**.
  2. The holder of `finance_controller` for the document's company, when exactly one active person holds it. Two controllers are never resolved by picking one: the value is reported as having no fallback.
  3. Otherwise the submission is refused. It never goes to an administrator.
  - The submission is also refused when two people hold one role on one value, or a value belongs to another company. A line dimension from another company is refused when it is written, and a parent chain that loops is an error.
- **Submit**: `fin_submit_for_approval(document)` posts one HR-003 inbox task per approver, whose diff lists only that approver's lines and shares.
  - It binds the process to the document in `fin_document_approval`, with a hash of what was routed, so a process anyone else starts cannot stand in for it.
  - It writes a `workflow_event` whose `detail` lists the tasks and every fallback used. The task's `fallback_reason` takes the shared HR-026 code (`vacant`, `manager_terminated` or `manager_is_initiator`), and its summary gives the route.
- **Frozen**: a submitted document is frozen. Its header, lines and dimensions change only as a draft. Approval also checks the hash.
- **Lifecycle**: state moves only draft to submitted or canceled, submitted to approved or draft, approved to posted or canceled, posted to paid, reversed or closed, and paid to closed or reversed. Into and out of submitted it moves only with its bound approval process (in progress, approved, or denied or cancelled). This holds for the table owner too. A new document starts as a draft; only a history load as `core_loader` may insert one at a later state (FIN-032).
- **Approvals that do not count** (FIN-032): an approved task decided by or for a person the document is for, or by an assignee who was no longer an approver of the document on the day they decided, does not count. The process is cancelled and the document goes back to draft for fresh routing, and the workflow event (`void_approval`) lists why. Submission records, per task, which line values it was asked about (`fin_document_approval.routed`), and the check is per line value, so keeping one of two cost centers does not cover the one that moved. When an assignee no longer approves every value they were asked about, `fin_decide` takes no decision (a send-back or denial included): the process is cancelled and the document goes back to draft (`reroute` event) to be submitted to today's holders. Any sync does the same for an open task whose holder moved. Voided tasks are marked cancelled. A caller who may not act on a task is refused before anything else. Approval dates are UTC days: the functions pin `timezone = UTC`. A task with no recorded coverage counts as moved on (fails closed), and submission resolves approvers once, so the tasks, fallbacks and coverage come from the same rows (FIN-033).
- **Creator** (FIN-033): for an app session the server sets `created_by` (the signed-in person) and `created_by_type` (human, or agent when an agent acts) on insert, and refuses to change them.
- **Decide**:
  - Approvers decide with `fin_decide(task, decision)`, which calls `inbox_decide` (delegation and segregation of duties apply) and then moves the document. When every task is approved the document becomes `approved`. A denial or a send-back returns it to `draft`, and a send-back cancels the process so a resubmission is routed afresh. All of these write a `workflow_event`.
  - A decision made in the plain inbox (`inbox_decide`) is picked up by `fin_sync_document_approval(document)`, which the inbox or anyone on the process can call, but not from an agent session. Finance adds no trigger to core tables.
- **Vacancy report**: `fin_approval_vacancies(on_date)` lists dimension values with a routed role and no active holder (vacant, inactive or ambiguous), with where their approvals go instead. Each company's values show only to people with a finance role in that company.
- **Agents** cannot submit or decide (SEC-002). Submitting needs `finance_accountant` or `finance_controller` for the document's company.
- **Expense reports**: R-EXP-001 (rule-completed expense reports) has no path here yet. Expense reports are approved by people like the other types.

## Sub-ledger events post through posting rules (FIN-007)

- **One intake**: `fin_accept_subledger_event(envelope)` takes a CloudEvents 1.0 envelope (AI-005) whose data is the posting contract: company, accounting date, currency, source document, party, total and lines (amount, category, description, dimensions by code). Amounts are positive; the rules pick the side. The intake checks the currency, the amounts and every dimension code, and accepts each (source, id) once. Only a producing service (an owner session) can call it; a person or an agent cannot inject events. Only customer_invoice.* and supplier_invoice.* events are accepted, rules can only name those types, and one source document is accepted once (a second event for the same document, under any id or source, is refused). Dimension values must be valid on the accounting date.
- **Producers**: Finance's own approved supplier invoices become `supplier_invoice.approved` events when the poster runs (`fin_emit_document_event`; a line split on one dimension type becomes one event line per share). Customer invoices come from PSA-005: PSA writes `customer_invoice.approved` and `.voided` envelopes to `core.outbox`, and the poster's relay hands each new one to the intake (FIN-020). The FIN-007 stub is deleted.
- **Rules as data**: `fin_posting_rule` holds one row per rule version. A rule is one journal entry: per event line (`basis line`) or once per event (`basis total`, the control account), when the line or header contains its `condition`, post to `account_code` on `side`, carrying the named line dimensions. Rules are append-only, so a change is a new version and every journal keeps the versions that built it (`fin_journal_posting_rules`). Only a finance_controller for all companies changes rules (`fin_set_posting_rule`); an agent's request is refused and logged in `fin_posting_rule_refusal`, and the table refuses writes from an agent session even for the owner.
- **Posting**: `fin_post_subledger_events(dry_run)` plans each pending event against the current rules (`fin_subledger_plan`, pure), checks it with the FIN-006 engine, and posts one journal per event (key `subledger:<event>:v1`) through the engine's sub-ledger path. Customer and supplier invoice journals can be posted only this way. Agents can only dry-run.
- **Exceptions**: an event a rule does not cover, or the engine refuses (closed period, retired account), posts nothing and is listed by `fin_posting_exceptions()` with the reason; one bad event never stops the run for the others. The next run retries it, so a fixed rule clears it. New events go first, then exceptions in the order they were last tried, so a run limit works through the whole list rather than retrying the same oldest ones.
- **Reconciliation**: `fin_subledger_reconciliation(company, as_of)` compares, per control account, the signed total of every accepted event with the account's ledger balance. A posted event counts on the account of the rule version that posted it, so a rule change does not move history; an unposted event counts where today's rules would post it. An unposted event or a journal on a control account that no event explains shows as a difference. Sub-ledger journals are not reversed with `fin_reverse_journal`; the sub-ledger corrects with its own event.
- **Correcting a posted invoice**: a posted invoice is never re-posted or edited. Because one source document is accepted once, a correction is a new document (a credit note, or a cancelling invoice and a new one) that sends its own event and posts its own journal. Rules for credit notes come with the producer that issues them. Built-in ledger only in this slice.

## AR cash application and aging (FIN-010, first slice)

- **Payments**: a person with finance_accountant or finance_controller records a customer payment (`fin_ar_record_payment`), from a bank statement line or by hand. It becomes a `customer_payment.received` event and posts through the FIN-007 rules as a settlement journal: the bank's ledger account (rule matched on the line's `bank_ledger`) against the receivables control account. So receipts share the exception list and the control-account reconciliation with invoices, and a receipt journal is not reversed around its event. Each statement line becomes one payment at most, and every receipt carries an idempotency key unique in its company, so a retry returns the first payment. A receipt backed by a statement line posts at once; one with no bank evidence posts only after a second person approves it (`fin_ar_approve_payment`), so one person cannot record, apply and clear a receipt alone. Producers cannot send `customer_payment` events through the intake: only Finance creates them. A receipt dated in a closed period is moved forward into an open one with `fin_ar_redate_payment` (the received date stays).
- **Applications**: `fin_ar_apply(payment, invoice, amount)` settles one invoice at a time, full or part, and never more than the invoice's open amount or the payment's unapplied amount. What is left of a payment is held on account and shows as a negative open item. Applying moves no money in the ledger (both sides already sit on receivables), so it writes no journal. Rows are append-only: `fin_ar_unapply(application, reason)` adds a reversing row and the original stays as it was. Short payment is a part application; write-offs, dunning and collections worklists are the second slice, and credit memos and rebills stay with PSA billing.
- **Agent proposals**: an agent (or the built-in `fin_ar_suggest_matches`, which only looks up the customer's open invoice numbers in the text) proposes matches as drafts. Each draft quotes the exact remittance text it rests on, which must be found in the payment's remittance and name the invoice number. Remittance, reference and evidence are classed as contact detail, and an agent reviewing proposals sees only the quoted evidence. Only a person confirms (`fin_ar_decide_match`), and the amounts are checked again then. Remittance text is stored verbatim as data and never copied into a journal (SEC-012).
- **Aging and DSO**: `fin_ar_aging(company, as_of)` buckets open invoices by days past due (due = invoice date plus the customer's payment terms, 30 days when none are set) and lists on-account cash. Its total equals the receivables control account when only invoices and receipts post there; `fin_subledger_reconciliation` shows anything else. `fin_ar_dso` returns days sales outstanding (open receivables over customer invoices in the last 90 days, times 90) with its written definition and the query behind it.
- **Not yet**: other currencies, customer refunds, and payment files from the bank (FIN-012).

## Accounts payable, first slice (FIN-011)

- **Suppliers, POs and receipts**: a person with a finance role sets up a supplier (`fin_ap_create_supplier`), raises a purchase order (`fin_ap_create_po`, a draft document FIN-021 approves like any other) and records what was received (`fin_ap_receive`, a receipt document whose lines point at the PO lines). Who set up each supplier is kept in `fin_supplier_origin`, and that person is one of the people a supplier's first invoice is "for" (`fin_document_people`), so they cannot approve it (SEC-009). If nobody else can approve, submission stops with the usual "no approver" message.
- **Invoices**: `fin_ap_capture_invoice` drafts a supplier invoice. Lines that name a PO line are matched with `fin_ap_match_invoice`: per line the unit price against the PO price, and the quantity billed on that PO line by every live invoice against what was received (three-way) or ordered (two-way, nothing received yet). Every line of an invoice against a PO must name a PO line and be priced as quantity times unit price (a line that is not is an exception whatever its size), receipts never exceed the ordered quantity plus the quantity tolerance, and billing is checked against the lesser of received and ordered. A line fails when it is over a percentage tolerance and the amount over is above the company's floor (`fin_ap_tolerance`; 2% price, 0% quantity, 5.00 by default). The match result lists each line with the failing test and the amount over. An invoice that names a PO cannot be submitted until its latest match is matched, or a finance controller (a person, not party to the invoice) accepts the exception with a reason (`fin_ap_accept_exception`). Matches are fingerprinted (amounts, quantities, prices, PO lines, categories and dimensions), so an invoice edited or recoded after its match must be matched again. `fin_ap_match_exceptions` is the worklist.
- **Duplicates**: the same supplier and number (ignoring case, spaces and punctuation), whatever the total, is refused in any state but canceled, naming the first document. A lock per supplier stops two inserts racing.
- **Read from a document**: an agent may draft an invoice from a supplier's file, but only with the file's location and SHA-256 and the fields it read, kept in `fin_ap_capture` (append-only). `fin_ap_capture_review` shows the source and the extracted fields beside the draft. Extracted text is data, never instructions (SEC-012). An agent cannot submit, match, accept or approve.
- **Posting and project costs**: an approved invoice goes through `fin_emit_document_event` to one balanced journal (FIN-007). When any line is coded to a project, the same transaction queues one `project_cost.incurred` message in `core.outbox` (source `/finance/ap`, the project id and code, amount and date per line) for PSA actuals; a repeat call queues nothing more. `fin_ap_payable` lists approved, unpaid invoices per supplier.
- **Not yet**: tax on supplier invoices (FIN-020), payment runs (FIN-012), credit notes, and a function for controllers to set tolerances (today the defaults apply unless an administrator loads a row).

## Indirect tax (FIN-020, first slice: UK VAT)

Scope: [tax_scope.md](tax_scope.md) (first jurisdiction, what is in and out).

- **Codes and dated rates**: `fin_tax_code` (treatment, reclaimable share) and `fin_tax_rate` (rate from a date, append-only). `fin_tax_rate_on(code, date)` gives the rate in force. `document_line.tax_code` now references `fin_tax_code`.
- **Supplier invoices**: `fin_emit_document_event` works out tax per line (or per split share) at the rate on the invoice date. The event line carries `net_amount`, `tax_code`, `tax_rate`, `tax_amount` (reclaimable) and `tax_nonrecoverable`. The line's `amount`, which posts to cost, includes the non-reclaimable part.
- **Customer invoices**: PSA-005 sends `tax_code`, `tax_rate` and `tax_amount` per line, plus `tax_total` and `gross_total`. The intake checks the totals. The plan checks every line's tax against Finance's dated rate, and a mismatch goes on the exception list.
- **Posting**: a third rule basis, `tax`, posts each line's `tax_amount` to the tax control account (seed: `ar_tax` credits 2200 and `ap_tax` debits 2210). The event `total` is now what is owed (lines plus tax); `net_total` and `tax_total` split it. So the control account entry, AR open items, aging and the reconciliation all use the gross amount.
- **Voids and the relay**: `fin_relay_psa_invoices` runs inside the poster. It reads PSA's outbox rows not yet accepted, hands them to the intake in outbox order (only rows carrying the matching event PSA's invoice command wrote for a signed-in person; a row a service account queued is refused), and records any refusal once in `fin_relay_refusal` (listed by `fin_relay_refusals()`). It never marks outbox rows processed. A `customer_invoice.voided` event must reverse the whole of one accepted invoice, once. Its rules are the approved rules with the sides swapped, and AR treats the voided amount as settled (`fin_ar_voided`). A PSA project code Finance has no dimension value for is added from PSA's `project` table, when present.
- **Return**: `fin_tax_return(company, from, to)` gives UK boxes 1 to 9 (2, 8 and 9 are 0) from posted events, voids negative. Beside them it shows the movement on the accounts the current tax rules use, over every journal in the range, and `ties`. A manual journal to a VAT account shows as a difference. `fin_tax_return_lines(company, from, to, box)` lists the invoice lines behind boxes 1, 4, 6 and 7.
- **Where the structures come from**: the catalog's tax tables are id-only stubs, so nothing is copied from them. Taken from the shape of the Financial_Management tax operations: tax code (`Put_Transaction_Tax_Code` / `Get_Transaction_Tax_Codes`), dated tax rate (`Put_Transaction_Tax_Rate` / `Get_Transaction_Tax_Rates`), and the reclaimable share (the recoverability on Workday's tax rate). New, with no Workday source: the `tax` posting-rule basis, the tax fields on sub-ledger event lines, the relay refusal list, and the return-to-ledger tie. Left out: `Put_Withholding_Tax_Code`, `Put_Company_Tax_Details` (registration numbers stay on `party.tax_id`) and the electronic reporting runs.

## Payroll cost interface (FIN-013, first slice)

Payroll stays with an outside provider. Finance takes its results back once per pay period, posts the cost, and charges labour to projects. The outbound payroll export and payslips belong to HR.

- **The file**: [payroll/spec.yaml](payroll/spec.yaml) is an inbound integration engine spec: a header with the pay period, one line per worker (gross, net, employer tax, employer pension) and a trailer with the record count, headcount and totals, plus the engine's sidecar control file. `payroll/load.py` checks the file with the engine's own validator and turns it into the payload for `fin_payroll_import`. A sample is beside it.
- **Import, whole or not at all**: `fin_payroll_import` checks the trailer's records, headcount, gross, employer cost and net against the lines, and against the provider's own pay result totals when they are sent (`source_totals`). Any difference refuses the whole file and stores nothing. The same file (by SHA-256) is never imported twice, and periods of one company may not overlap.
- **Re-import**: a second file for an imported period is refused unless it names the import it replaces and gives a reason. When the replacement posts, the posted import's payroll journal and project allocation are reversed (each reversal points to the journal it reverses), the old import is marked superseded with its reversal journals, and the new journal posts. People cannot reverse payroll journals any other way (`fin_reverse_journal` refuses sub-ledger journals).
- **Matching to HR**: each worker is matched to an HR employment by employee ID, and to the cost center HR has for them on the pay date (`org_assignment`). Exceptions (`fin_payroll_exceptions`) list workers in the file but not in HR, workers with no cost center, and active workers of the company missing from the file. Their cost still posts, with no cost center, so the journal always equals the file.
- **Posting**: `fin_payroll_post` posts one `payroll` journal on the pay date through posting rules held as data (event type `payroll_result.imported`; seed rules `pr_*`). Salaries (6000), employer taxes (6010) and employer pension (6020) are debited per cost center. Net pay (2100), employee withholdings (gross less net, 2110), employer taxes (2120) and pension (2130) are credited as company totals. An agent can dry-run it, but only a person with a finance role posts.
- **Project allocation**: `fin_payroll_allocate` shares each worker's labour cost (gross plus employer cost) over their approved or billed PSA time in the period: project hours over all approved hours. An `allocation` journal (event type `payroll_result.allocated`) debits 6050 with the cost center and project and credits 6055 with the cost center. Time not on a project stays in the cost center. A PSA project Finance has no dimension value for is added from PSA's `project` table. The result is kept per cost center and project (`fin_payroll_allocation`).
- **Who sees pay**: `fin_payroll_line` holds individual pay and no application role can read it. `fin_payroll_lines(import)` returns only the lines of workers whose compensation the caller may read (`core_can_employment_read(..., 'compensation')`, for example `payroll_admin`). A finance role alone sees none. Journals, the import header and the allocation hold totals per cost center or project only. A cost center or project with a single worker still shows that worker's cost, as any departmental ledger does.
- **Where the structures come from**: the catalog's `payroll_result` is a three-column stub, so nothing is copied from it. Shaped from the Payroll Interface operations (`Import_External_Payroll_Results`, `Get_Payroll_Results`) and the pay result concepts in the engine (`payroll.gross_pay`, `payroll.net_pay`, `payroll.pay_period_start`). New, with no Workday source: the replacement chain, the exception list and the project allocation.

## Gaps closed by design (FIN-029, FIN-030, FIN-031)

The Finance knowledge base had three gaps that more Workday research cannot close. Each is now a design decision in the
blueprint. The KB question scores cite the blueprint object (`blueprint:` and `default_approver:` items in
`kb_quality/build.py`) and the answer source is `inference`, never Workday.

- **Cash position (FIN-029, KG-07).** Workday's catalog has no bank balance table, so nothing is migrated.
  `fin_bank_balance(as_of)` and `v_bank_account_balance` derive it per bank account:
  - The statement balance is the sum of statement lines up to the date. Load the opening balance as the first line.
  - The book balance is the sum of posted lines on the bank's ledger account in its currency.
  - A difference or an unmatched line is what reconciliation works through.
- **Consolidation eliminations (FIN-030, KG-06).** `elimination_rule` and `intercompany_transaction` are catalog stubs.
  The blueprint needs neither: `fin_consolidated_balance` (FIN-028) eliminates intercompany lines whose partner sits
  inside the consolidated subtree, so no elimination setup is migrated.
- **Approvers Workday does not document (FIN-031, KG-05).** For the processes the KB lists with no documented approver
  (211 of 268), `approval_defaults.csv` gives a default approving role, matched on the process id. For example,
  stopping or voiding a payment goes to `finance_controller`. Each row says it is a blueprint default, not Workday's.
  An area replaces a default by writing its own policy in `approval_policy`. The inbox already refuses a self-approval
  (HR-003). A tenant read of the business process policy would say what a customer actually uses, and it stays private
  (SEC-003).
