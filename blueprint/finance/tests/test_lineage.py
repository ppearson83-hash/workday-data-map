"""FIN-003: the Finance lineage chain links source documents to payment and the ledger without gaps."""
import csv
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LINEAGE = ROOT / 'blueprint' / 'finance' / 'lineage'
ROWS = list(csv.DictReader(open(LINEAGE / 'finance_lineage.csv', newline='')))
PSA = list(csv.DictReader(open(ROOT / 'kb' / 'snapshot' / 'psa' / 'psa_chain.csv', newline='')))


def reachable(start):
    """Tables a reviewer reaches from start, following hops both ways (back to sources, forward to payments)."""
    edges = defaultdict(set)
    for r in ROWS:
        edges[r['from_table']].add(r['to_table'])
        edges[r['to_table']].add(r['from_table'])
    seen, todo = {start}, [start]
    while todo:
        for nxt in edges[todo.pop()] - seen:
            seen.add(nxt)
            todo.append(nxt)
    return seen


def test_the_file_is_fresh_and_has_the_psa_chain_columns():
    r = subprocess.run([sys.executable, str(LINEAGE / 'build.py'), '--check'], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    header = next(csv.reader(open(LINEAGE / 'finance_lineage.csv')))
    assert header[:len(PSA[0])] == list(PSA[0])


def test_a_supplier_invoice_line_reaches_its_requisition_and_its_payment():
    reach = reachable('supplier_invoice_line')
    for table in ('requisition', 'purchase_order', 'purchase_order_line', 'receipt', 'receipt_line',
                  'supplier_invoice_document', 'supplier_payment', 'settlement_run', 'journal'):
        assert table in reach, table


def test_a_customer_payment_reaches_the_psa_customer_invoice():
    reach = reachable('customer_payment_for_invoices')
    assert {'customer_payment_application', 'customer_invoice_document', 'customer_invoice_line'} <= reach
    assert 'customer_invoice_document' in {r['table_id'] for r in PSA}       # the same table_id joins the PSA chain


def test_every_hop_says_where_it_comes_from_and_ledger_hops_are_inferred():
    for r in ROWS:
        assert r['hop_source'] in ('catalog', 'blueprint') and r['hop_confidence'] in ('high', 'inferred'), r
        is_ledger = 'journal' in (r['from_table'], r['to_table'])
        assert r['ledger_link'] == ('inferred' if is_ledger else 'none'), r
        assert (r['hop_source'] == 'blueprint') == is_ledger, r
    assert {r['flow'] for r in ROWS} == {'p2p', 'cash_app', 'r2r'}
