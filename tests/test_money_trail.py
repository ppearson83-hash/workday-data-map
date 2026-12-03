"""MAP-015: the money trail (explorer/view-lineage.js) is drawn from the published map. Every step it names is a catalog
table, the ledger operation is in the chain, and the hops the acceptance criteria rely on have keys in relationships."""
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
VIEW = (ROOT / 'explorer/view-lineage.js').read_text()
TABLES = set(pd.read_parquet(ROOT / 'data/tables.parquet').table_name)
REL = pd.read_parquet(ROOT / 'data/relationships.parquet')
CHAIN = pd.read_parquet(ROOT / 'data/chain.parquet')


def steps(chain):
    body = VIEW[VIEW.index(f'  {chain}: {{'):]
    body = body[:body.index('{ ledger: true }')]
    return re.findall(r"table: '(\w+)'", body)


def joined(a, b):
    return bool(((REL.from_table == a) & (REL.to_table == b) | (REL.from_table == b) & (REL.to_table == a)).any())


def test_every_step_is_a_catalog_table():
    for c in ('o2c', 'p2p'):
        s = steps(c)
        assert len(s) >= 5 and set(s) <= TABLES, (c, set(s) - TABLES)


def test_invoice_line_has_keys_up_and_down():
    s = steps('o2c')
    i = s.index('customer_invoice_line')
    assert joined(s[i - 1], s[i]) and joined(s[i], s[i + 1])


def test_ledger_operation_is_in_the_chain_and_has_no_table():
    op = re.search(r"LEDGER_OP = '([\w.]+)'", VIEW).group(1)
    assert op == 'Financial_Management.Submit_Accounting_Journal'
    assert (CHAIN.op_id == op).any()
    assert not {'journal_entry', 'accounting_journal', 'journal'} & TABLES  # the catalog has no journal table to end on


def test_p2p_has_at_least_one_gap_today():
    # The page counts gaps; this pins the known one so a catalog change that closes it is noticed.
    s = steps('p2p')
    gaps = [(a, b) for a, b in zip(s, s[1:]) if not joined(a, b)]
    assert ('receipt_line', 'supplier_invoice_line') in gaps
