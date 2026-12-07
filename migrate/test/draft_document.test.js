// INT-043: finance documents still in approval are staged as blueprint drafts and read back for the cutover loader.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { STAGERS, READERS, STAGED_TABLES, stableId } from '../src/stage.js';

const line = (doc, no, amount, extra = {}) => ({ document_id: doc, document_type: 'Supplier Invoice', document_number: `N-${doc}`, company_id: 'CO-1',
  supplier_id: 'SUP-1', document_date: '2026-11-20', due_date: '2026-12-20', currency: 'usd', line_number: String(no), line_amount: amount,
  line_memo: 'Fictional widgets', ledger_account: '6000', dim_cost_center: 'CC-10', ...extra });

const ROWS = [
  line('INV-1', 2, '25.50'), line('INV-1', 1, '100.00'),
  { ...line('EXP-1', 1, '40.00'), document_type: { descriptor: 'Expense Report' }, supplier_id: '', worker_id: 'W-77', dim_cost_center: 'CC-20', 'dim:project': 'P-7' },
  line('INV-2', 1, '10.00'), { ...line('INV-2', 2, '5.00'), currency: 'EUR' },          // its lines disagree on the header
  { ...line('JRN-1', 1, '1.00'), document_type: 'Journal' },                            // not a type that is carried
  { ...line('INV-3', 1, '1.00'), supplier_id: '' },                                      // a supplier invoice with no supplier
  line('INV-4', 1, '1.00'), line('INV-4', 1, '2.00'),                                    // the same line twice
];

test('drafts stage as blueprint documents with their lines, and anything unreadable is refused whole', () => {
  const { tables, rejects } = STAGERS.draft_document(ROWS);
  assert.deepEqual(rejects, { document_lines_disagree: 2, not_a_carried_document_type: 1, no_supplier: 1 });
  assert.deepEqual(tables.document.map(d => [d.doc_type, d.state, d.total, d.currency]), [['expense_report', 'draft', '40.00', 'USD'], ['supplier_invoice', 'draft', '125.50', 'USD']]);
  assert.deepEqual(tables.document_line.map(l => [l.document_id === stableId('document', 'INV-1'), l.line_no]), [[false, 1], [true, 1], [true, 2]]);
  assert.deepEqual(tables.company.map(c => c.code), ['CO-1']);
  assert.deepEqual(STAGED_TABLES.draft_document, ['core.company', 'finance.document', 'finance.document_line']);
});

test('the reader gives each draft back with the Workday codes the cutover loader resolves', () => {
  const { tables } = STAGERS.draft_document(ROWS);
  const run = { 'core.company': tables.company, 'finance.document': tables.document, 'finance.document_line': [...tables.document_line].reverse() };
  const docs = READERS.draft_document(run);
  assert.deepEqual(docs.map(d => d.workday_id), ['EXP-1', 'INV-1']);
  assert.deepEqual(docs[1].document, { doc_type: 'supplier_invoice', company_workday_id: 'CO-1', party_workday_id: 'SUP-1', number: 'N-INV-1',
    doc_date: '2026-11-20', due_date: '2026-12-20', currency: 'USD',
    lines: [{ line_no: 1, amount: '100.00', description: 'Fictional widgets', account_code: '6000', dimensions: [{ dimension_type: 'cost_center', value_code: 'CC-10', share: 1 }] },
            { line_no: 2, amount: '25.50', description: 'Fictional widgets', account_code: '6000', dimensions: [{ dimension_type: 'cost_center', value_code: 'CC-10', share: 1 }] }] });
  assert.equal(docs[0].document.party_workday_id, 'W-77');
  assert.deepEqual(docs[0].document.lines[0].dimensions.map(x => x.dimension_type), ['cost_center', 'project']);
  // A staged copy whose lines no longer match what was staged is refused, never loaded half.
  run['finance.document_line'] = run['finance.document_line'].slice(1);
  assert.throws(() => READERS.draft_document(run), e => e.code === 'staging_readback_mismatch');
});
