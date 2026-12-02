"""FIN-003: the Finance lineage chain, source document to ledger and payment.

Writes finance_lineage.csv: one row per hop between Workday objects, for procure-to-pay (p2p), cash application
(cash_app) and record-to-report (r2r). Each row has every psa_chain.csv column describing the hop's target table
(table_id = to_table), followed by the hop columns:

  flow, step, from_table, via_column, to_table, direction, hop_source, hop_confidence, ledger_link, chain_kb

- A hop with hop_source 'catalog' is a row in kb/snapshot/finance/data_model/relationships.csv (from_table, from_column,
  to_table). The build fails if that row is missing, so a KB refresh can't silently break the chain.
- The catalog has no journal table (KG-06), so hops into the ledger end at this blueprint's journal table. Those rows
  have hop_source 'blueprint' and hop_confidence 'inferred'.
- Hops into or out of the ledger (the blueprint's journal) have ledger_link 'inferred'; every other row has 'none'.
- chain_kb says which KB chain the business process columns came from: 'psa' rows share table_id with psa_chain.csv.
- Business process and operation columns come from the Finance chain (kb/snapshot/finance/finance_chain.csv), or the PSA chain
  for PSA-owned tables. bp_approvers is redacted in the Finance snapshot, so it is left empty for Finance rows.

Run:  python3 blueprint/finance/lineage/build.py          (rewrites the csv)
      python3 blueprint/finance/lineage/build.py --check  (fails if the csv is stale or a catalog hop is gone)
"""
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
KB = ROOT / 'kb' / 'snapshot'
OUT = Path(__file__).with_name('finance_lineage.csv')
PSA_COLUMNS = next(csv.reader(open(KB / 'psa' / 'psa_chain.csv')))
HOP_COLUMNS = ['flow', 'step', 'from_table', 'via_column', 'to_table', 'direction', 'hop_source', 'hop_confidence', 'ledger_link',
               'chain_kb']
LEDGER = 'journal'  # blueprint/finance/schema.sql; journal.source_document names the Workday document

# (flow, from_table, via_column, to_table, direction). Order is the walk a reviewer follows.
HOPS = [
    # procure-to-pay: back from the invoice line to the requisition, forward to payment, settlement and the ledger
    ('p2p', 'supplier_invoice_line', 'supplier_invoice_document', 'supplier_invoice_document', 'header'),
    ('p2p', 'supplier_invoice_line', 'purchase_order_line', 'purchase_order_line', 'back'),
    ('p2p', 'supplier_invoice_line', 'mr_uncancelled_receipts_related_to_supplier_invoice_lines', 'receipt', 'back'),
    ('p2p', 'purchase_order_line', 'purchase_order', 'purchase_order', 'header'),
    ('p2p', 'purchase_order_line', 'approved_receipt_lines', 'receipt_line', 'forward'),
    ('p2p', 'receipt_line', 'receipt_for_receipt_line_distribution', 'receipt', 'header'),
    ('p2p', 'receipt', 'purchase_orders', 'purchase_order', 'back'),
    ('p2p', 'receipt', 'requisitions', 'requisition', 'back'),
    ('p2p', 'requisition', 'purchase_orders', 'purchase_order', 'forward'),
    ('p2p', 'requisition_line_dds', 'requisition_for_requisition_line', 'requisition', 'header'),
    ('p2p', 'supplier_invoice_document', 'supplier_invoice_payments', 'supplier_payment_application', 'forward'),
    ('p2p', 'supplier_payment_application', 'supplier_payment', 'supplier_payment', 'forward'),
    ('p2p', 'supplier_payment_application', 'remittable_document_reference_for_supplier_invoice', 'supplier_invoice_document', 'back'),
    ('p2p', 'supplier_invoice_document', 'any_non_canceled_settlement_runs', 'settlement_run', 'forward'),
    ('p2p', 'supplier_payment', 'any_non_canceled_settlement_runs', 'settlement_run', 'forward'),
    ('p2p', 'settlement_run', 'payments', 'supplier_payment', 'back'),
    ('p2p', 'supplier_invoice_document', 'source_document', LEDGER, 'ledger'),
    ('p2p', 'supplier_payment', 'source_document', LEDGER, 'ledger'),
    # cash application: payment to its applications to the PSA customer invoice, and on to revenue
    ('cash_app', 'customer_payment_for_invoices', 'customer_payment_applications', 'customer_payment_application', 'forward'),
    ('cash_app', 'customer_payment_application', 'customer_invoice_document', 'customer_invoice_document', 'forward'),
    ('cash_app', 'customer_invoice_document', 'customer_invoice_lines', 'customer_invoice_line', 'forward'),
    ('cash_app', 'revenue_recognition_schedule', 'customer_invoice_lines_for_revenue_recognition_schedule', 'customer_invoice_line', 'back'),
    ('cash_app', 'revenue_recognition_installment', 'revenue_installment_lines_for_revenue_installment',
     'revenue_recognition_installment_line', 'forward'),
    ('cash_app', 'customer_invoice_document', 'source_document', LEDGER, 'ledger'),
    ('cash_app', 'customer_payment_for_invoices', 'source_document', LEDGER, 'ledger'),
    ('cash_app', 'revenue_recognition_installment', 'source_document', LEDGER, 'ledger'),
    # record-to-report: journal lines to accounts and the period they post into
    ('r2r', LEDGER, 'journal_line.ledger_account_id', 'ledger_account', 'forward'),
    ('r2r', LEDGER, 'fiscal_period_id', 'ledger_period_status', 'forward'),
]


# The business process to show for a table whose name doesn't start with its process's name.
PREFERRED_BP = {'ledger_account': 'accounting_journal', 'ledger_period_status': 'period_close', 'settlement_run': 'settlement_run',
                'supplier_payment': 'settlement_run', 'supplier_payment_application': 'settlement_run',
                'customer_payment_for_invoices': 'customer_payment', 'customer_payment_application': 'customer_payment'}


def read(path):
    return list(csv.DictReader(open(path, newline='')))


def chain_row(table, fin, psa, scope):
    """The chain row that best describes a table: a create row of its own business process if there is one.
    PSA-owned tables (tables.csv scope psa_owned) use the PSA chain; everything else uses the Finance chain first."""
    order = ((psa, 'psa'), (fin, 'finance')) if scope == 'psa_owned' else ((fin, 'finance'), (psa, 'psa'))
    fallback = (None, None)
    for rows, area in order:
        rs = [r for r in rows if r['table_id'] == table]
        if rs and fallback[0] is None:
            fallback = (rs[0], area)
        rs = [r for r in rs if r.get('bp_id')]   # a row with a business process beats one without, from either chain
        if not rs:
            continue
        stem = PREFERRED_BP.get(table, '_'.join(table.split('_')[:2]))
        writes = ('Submit_', 'Put_', 'Import_', 'Create_')
        rs.sort(key=lambda r: (not r.get('bp_id', '').startswith(stem), r.get('bp_access') != 'create',
                               not any(w in r.get('op_id', '') for w in writes), r.get('bp_id', ''), r.get('op_id', '')))
        return rs[0], area
    return fallback


def build():
    rels = {(r['from_table'], r['from_column'], r['to_table']) for r in read(KB / 'finance' / 'data_model' / 'relationships.csv')}
    tables = {r['table_id']: r for r in read(KB / 'finance' / 'data_model' / 'tables.csv')}
    fin, psa = read(KB / 'finance' / 'finance_chain.csv'), read(KB / 'psa' / 'psa_chain.csv')
    out, missing, steps = [], [], {}
    for flow, src, via, dst, direction in HOPS:
        steps[flow] = steps.get(flow, 0) + 1
        ledger = dst == LEDGER or src == LEDGER
        if ledger:
            source, confidence, link = 'blueprint', 'inferred', 'inferred'
        elif (src, via, dst) in rels:
            source, confidence, link = 'catalog', 'high', 'none'
        else:
            missing.append(f'{src}.{via} -> {dst}')
            continue
        row = {c: '' for c in PSA_COLUMNS}
        row['table_id'] = dst
        t = tables.get(dst, {})
        row['subdomain'], row['importance'], row['table_domains'] = t.get('subdomain', ''), t.get('importance', ''), t.get('security_domains', '')
        c, area = chain_row(dst, fin, psa, t.get('scope', ''))
        if c:
            for k in ('bp_id', 'bp_access', 'bp_kind', 'op_id', 'op_candidate', 'op_confidence', 'bp_initiators', 'bp_approvers'):
                if k in c and not (k == 'bp_approvers' and area == 'finance'):
                    row[k] = c[k]
            row['subdomain'] = row['subdomain'] or c.get('subdomain', '')
            row['importance'] = row['importance'] or c.get('importance', '')
            row['table_domains'] = row['table_domains'] or c.get('table_domains', '')
        if dst == LEDGER:
            row['subdomain'], row['importance'] = 'ledger', 'core'
        row.update(flow=flow, step=str(steps[flow]), from_table=src, via_column=via, to_table=dst, direction=direction,
                   hop_source=source, hop_confidence=confidence, ledger_link=link, chain_kb=area or '')
        out.append(row)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=PSA_COLUMNS + HOP_COLUMNS, lineterminator='\n')
    w.writeheader()
    w.writerows(out)
    return buf.getvalue(), missing


def main():
    text, missing = build()
    if missing:
        sys.exit('catalog hops missing from relationships.csv: ' + '; '.join(missing))
    if '--check' in sys.argv:
        if not OUT.exists() or OUT.read_text() != text:
            sys.exit(f'{OUT.relative_to(ROOT)} is stale: run python3 blueprint/finance/lineage/build.py')
        header = next(csv.reader(io.StringIO(text)))
        assert header[:len(PSA_COLUMNS)] == PSA_COLUMNS, 'columns must start with the psa_chain.csv columns'
        print(f'finance lineage OK: {text.count(chr(10)) - 1} hops')
        return
    OUT.write_text(text)
    print(f'wrote {OUT.relative_to(ROOT)}: {text.count(chr(10)) - 1} hops')


if __name__ == '__main__':
    main()
