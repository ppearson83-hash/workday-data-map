// Reconciliation: counts per entity and trial balance by period, Workday against Business Central.
import { cents } from './transforms.js';
import { compareTotals, bcEntries, sumByAccount } from './journals.js';

export async function reconcileCounts(bc, entity, sourceKeys) {
  const t = entity.target;
  const inBc = new Set((await bc.list(t.resource, { api: t.api, select: t.key })).map(r => String(r[t.key])));
  const missing = sourceKeys.filter(k => !inBc.has(k));
  return { check: 'count', entity: entity.id, source: sourceKeys.length, in_bc: inBc.size, missing: missing.length, missing_keys: missing.slice(0, 20), status: missing.length ? 'fail' : 'pass' };
}

// control: [{ account, debit, credit }] period activity from Workday's own trial balance (an independent
// source from the journal lines that were loaded), already mapped to BC account numbers.
export async function reconcilePeriod(bc, period, control, { docPrefix } = {}) {
  const expected = sumByAccount(control.map(r => ({ account: r.account, cents: cents(r.debit) - cents(r.credit) })));
  for (const [k, v] of expected) if (v === 0) expected.delete(k);
  const actual = sumByAccount(await bcEntries(bc, period, { docPrefix }));
  for (const [k, v] of actual) if (v === 0) actual.delete(k);
  const differences = compareTotals(expected, actual);
  const total = m => [...m.values()].filter(v => v > 0).reduce((s, v) => s + v, 0) / 100;
  // INT-024: one row per account, in or out of balance: the period's movement (debit minus credit) in Workday's
  // trial balance and in the loaded ledger, and loaded minus Workday. Account numbers and amounts only.
  const rows = [...new Set([...expected.keys(), ...actual.keys()])].sort().map(account => {
    const w = expected.get(account) || 0, l = actual.get(account) || 0;
    return { period, account, workday_movement: w / 100, loaded_movement: l / 100, difference: (l - w) / 100 };
  });
  return { check: 'trial_balance', period, accounts: expected.size, workday_debits: total(expected), bc_debits: total(actual), differences, rows, status: differences.length ? 'fail' : 'pass' };
}
