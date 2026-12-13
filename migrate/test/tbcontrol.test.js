// INT-024: the independent trial balance control blocks the load. A difference stops the period and the next
// one until it is zero or signed off by a named person who is not the account running the load; every run writes
// a reconciliation by company, account and period with balances and counts only; and the ledger map resolves every
// account the same way in the migration and in the FIN-019 journal export.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { fakeBc, bcCfg } from './fake_bc.js';
import { BcClient } from '../src/bc.js';
import { loadConfig, history, reconcile, sync } from '../src/run.js';
import { validateSignoffs, judge, loadSignoffs } from '../src/tbsignoff.js';
import { mapAccount } from '../src/ledgermap.js';

const client = fake => { const c = new BcClient(bcCfg, { fetch: fake.fetch, readOnly: false, sleep: async () => {} }); c.companyId = 'co-1'; return c; };
const row = (id, j, date, acct, dr, cr) => ({ workdayID: id, journal: { id: j, descriptor: 'J' }, accountingDate: date, cf_RPTLRVJournalLineLedgerAccountID: acct,
  ledgerBudgetDebitAmount: String(dr), ledgerBudgetCreditAmount: String(cr) });
const LINES = [row('a1', 'ja', '2021-10-05', '6000', 10, 0), row('a2', 'ja', '2021-10-05', '2000', 0, 10),
  row('b1', 'jb', '2021-11-05', '6000', 20, 0), row('b2', 'jb', '2021-11-05', '2000', 0, 20)];

// A Workday double: the history query gets the period's lines; the control query (SUM) gets Workday's own totals
// by account, plus a seeded offset in cents per period and account.
function workday(offset = {}) {
  return { wql: async q => {
    const [, from, to] = /accountingDate >= "([^"]+)" AND accountingDate <= "([^"]+)"/.exec(q);
    const lines = LINES.filter(r => r.accountingDate >= from && r.accountingDate <= to);
    if (!/SUM\(/.test(q)) return lines;
    const byAcct = new Map();
    for (const r of lines) { const t = byAcct.get(r.cf_RPTLRVJournalLineLedgerAccountID) || { d: 0, c: 0 }; t.d += Math.round(Number(r.ledgerBudgetDebitAmount) * 100); t.c += Math.round(Number(r.ledgerBudgetCreditAmount) * 100); byAcct.set(r.cf_RPTLRVJournalLineLedgerAccountID, t); }
    for (const [acct, c] of Object.entries(offset[from.slice(0, 7)] || {})) { const t = byAcct.get(acct) || { d: 0, c: 0 }; t.d += c; byAcct.set(acct, t); }
    return [...byAcct].map(([account, t]) => ({ account, debit: (t.d / 100).toFixed(2), credit: (t.c / 100).toFixed(2) }));
  } };
}
function setupRun() {
  const cfg = loadConfig(); cfg.params = { company: 'c1', posted_status: 's1' }; cfg.company = 'usa';
  cfg.history = { ...cfg.history, from: '2021-10', to: '2021-11' };
  const fake = fakeBc(); const bc = client(fake); bc.useCompany = async () => {};
  fake.db.accounts = [{ number: '6000' }, { number: '2000' }]; fake.db.dimensions = [{ id: 'dim-1', code: 'COSTCENTER' }];
  return { cfg, fake, bc };
}
const signoff = (over = {}) => ({ company: 'usa', period: '2021-10', account: '6000', difference: '-0.01', signed_by: 'Finance controller', signed_by_account: 'controller-login', date: '2021-12-01', reason: 'Rounding in a Workday adjustment journal, agreed with the auditor', ...over });

test('a seeded one-cent difference stops the period and the next one, naming company, account and period', async () => {
  const { cfg, fake, bc } = setupRun();
  const wd = workday({ '2021-10': { 6000: 1 } });
  const first = await history({ bc, wd }, cfg, { from: '2021-10', to: '2021-11', apply: true, runBy: 'loader-login' });
  assert.deepEqual([first.status, first.stopped_at, first.reason], ['stopped', '2021-10', 'trial_balance_differs']);
  assert.deepEqual(first.unreconciled, [{ company: 'usa', period: '2021-10', account: '6000', difference: -0.01, why: 'not_signed_off' }]);
  assert.equal(first.periods[0].trial_balance.status, 'fail');
  assert.ok(fake.db.generalLedgerEntries.every(e => e.postingDate.startsWith('2021-10')), 'November is not posted');
  // The next run, starting at November, is refused before it writes anything.
  const before = fake.writes().length;
  const next = await history({ bc, wd }, cfg, { from: '2021-11', to: '2021-11', apply: true, runBy: 'loader-login' });
  assert.deepEqual([next.status, next.stopped_at, next.reason, next.unreconciled[0].account, fake.writes().length], ['stopped', '2021-10', 'previous_period_unreconciled', '6000', before]);
  // A dry run still plans November: only a real load is blocked.
  assert.equal((await history({ bc, wd }, cfg, { from: '2021-11', to: '2021-11' })).periods[0].status, 'would_post');
});

test('only a sign-off for the exact difference, by someone other than the account running the load, lets it go on', async () => {
  const { cfg, fake, bc } = setupRun();
  const wd = workday({ '2021-10': { 6000: 1 } });
  await history({ bc, wd }, cfg, { from: '2021-10', to: '2021-10', apply: true, runBy: 'loader-login' });
  const go = (signoffs, runBy) => { cfg.tb_signoffs = signoffs; return history({ bc, wd }, cfg, { from: '2021-11', to: '2021-11', apply: true, runBy }); };
  assert.equal((await go([signoff({ difference: '-0.02' })], 'loader-login')).unreconciled[0].why, 'signed_difference_differs');
  assert.equal((await go([signoff({ signed_by_account: 'Loader-Login' })], 'loader-login')).unreconciled[0].why, 'signer_ran_the_load');
  assert.equal((await go([signoff()], undefined)).unreconciled[0].why, 'run_by_unknown');
  assert.equal((await go([signoff({ company: 'can' })], 'loader-login')).unreconciled[0].why, 'not_signed_off');
  assert.ok(fake.db.generalLedgerEntries.every(e => e.postingDate.startsWith('2021-10')));
  const ok = await go([signoff()], 'loader-login');
  assert.equal(ok.status, 'ok');
  assert.equal(ok.periods[0].status, 'posted');
  // The run record names who ran it and who signed what.
  assert.equal(ok.reconciliation.run_by, 'loader-login');
  assert.deepEqual(ok.reconciliation.signed_off, [{ company: 'usa', period: '2021-10', account: '6000', difference: -0.01, signed_by: 'Finance controller', signed_by_account: 'controller-login', date: '2021-12-01', reason: signoff().reason }]);
});

test('the reconciliation: one row per company, account and period, balances and counts only', async () => {
  const { cfg, bc } = setupRun();
  const r = await history({ bc, wd: workday() }, cfg, { from: '2021-10', to: '2021-11', apply: true, runBy: 'loader-login' });
  assert.equal(r.status, 'ok');
  assert.equal(r.reconciliation.shape, 'ledger-reconciliation/1');
  assert.deepEqual(r.reconciliation.rows, [
    { company: 'usa', period: '2021-10', account: '2000', workday_balance: -10, loaded_balance: -10, difference: 0 },
    { company: 'usa', period: '2021-10', account: '6000', workday_balance: 10, loaded_balance: 10, difference: 0 },
    { company: 'usa', period: '2021-11', account: '2000', workday_balance: -20, loaded_balance: -20, difference: 0 },
    { company: 'usa', period: '2021-11', account: '6000', workday_balance: 20, loaded_balance: 20, difference: 0 }]);
  for (const x of r.reconciliation.rows) assert.deepEqual(Object.keys(x), ['company', 'period', 'account', 'workday_balance', 'loaded_balance', 'difference']);
  // The reconcile command reports the same rows and the same verdict on a difference.
  const rec = await reconcile({ bc, wd: workday({ '2021-11': { 2000: -100 } }) }, cfg, { from: '2021-10', to: '2021-11', runBy: 'loader-login' });
  assert.deepEqual([rec.status, rec.reconciliation.unreconciled.map(u => [u.period, u.account, u.difference])], ['fail', [['2021-11', '2000', 1]]]);
  // A real load with no verified control is refused.
  cfg.history.control = { ...cfg.history.control, verified: false };
  assert.equal((await history({ bc, wd: workday() }, cfg, { apply: true })).reason, 'no_verified_control');
});

test('the scheduled run carries the reconciliation with open payables and receivables counts and totals', async () => {
  const { cfg } = setupRun();
  const now = new Date('2021-12-20T00:00:00Z');
  const fns = {
    setup: async () => ({ status: 'ok' }), masters: async () => ({ status: 'ok', steps: [] }),
    history: async (c, cf, o) => ({ status: 'ok', periods: [], reconciliation: { rows: [{ company: 'usa', period: '2021-11', account: '6000', workday_balance: 20, loaded_balance: 20, difference: 0 }], signed_off: [], run_by: o.runBy } }),
    openItems: async () => ({ status: 'already_posted', lines: 3, already_posted: 3, kinds: [{ kind: 'payables', lines: 2, open_total: 150.5 }, { kind: 'receivables', lines: 1, open_total: 99 }] }),
  };
  const r = await sync({}, { ...cfg, sync: { months_back: 1, settle_days: 0 } }, { apply: true, now, runBy: 'loader-login', fns });
  assert.equal(r.status, 'ok');
  assert.deepEqual(r.reconciliation.open_items, [{ kind: 'payables', items: 2, open_total: 150.5 }, { kind: 'receivables', items: 1, open_total: 99 }]);
  assert.equal(r.reconciliation.rows.length, 1);
  assert.equal(r.reconciliation.run_by, 'loader-login');
});

test('sign-off file: every field is required, the difference is exact and non-zero, and a bad file stops the config', () => {
  assert.deepEqual(validateSignoffs({ signoffs: [signoff()] }), []);
  const bad = validateSignoffs({ signoffs: [{ ...signoff(), signed_by: ' ', difference: '0', period: '2021-13', date: 'soon' }] }).join(' | ');
  for (const k of ['signed_by is required', 'difference must be', 'period must be', 'date must be']) assert.match(bad, new RegExp(k));
  assert.deepEqual(validateSignoffs({}), ['signoffs must be a list']);
  assert.deepEqual(judge([], { company: 'usa', period: '2021-10' }), { accepted: [], open: [] });
  const dir = mkdtempSync(`${tmpdir()}/tbs-`);
  try {
    writeFileSync(`${dir}/tb_signoffs.json`, JSON.stringify({ signoffs: [{ ...signoff(), reason: '' }] }));
    assert.throws(() => loadSignoffs(`${dir}/tb_signoffs.json`), /reason is required/);
    assert.deepEqual(loadSignoffs(`${dir}/none.json`), []);
  } finally { rmSync(dir, { recursive: true, force: true }); }
  assert.deepEqual(loadConfig().tb_signoffs, []);
});

test('the ledger map resolves every account the same way in the migration and in the FIN-019 export', () => {
  const repo = fileURLToPath(new URL('../..', import.meta.url));
  const files = { migrate: `${repo}/migrate/config/ledger_map.json`, finance: `${repo}/blueprint/finance/ledger_target/business_central.json` };
  const dir = mkdtempSync(`${tmpdir()}/lm-`);
  try {
    files.listed = `${dir}/listed.json`; writeFileSync(files.listed, JSON.stringify({ account_map: { _default: 'same_code', 1200: '13100' }, dimension_map: {} }));
    files.strict = `${dir}/strict.json`; writeFileSync(files.strict, JSON.stringify({ account_map: { 1000: '10000' }, dimension_map: {} }));
    const accounts = ['1000', '1200', '2000', '6000', '9999', '13100', '_about', '_default'];
    for (const [name, file] of Object.entries(files)) {
      const map = JSON.parse(execFileSync('python3', [`${repo}/blueprint/finance/ledger_target/ledger_target.py`, '--resolve', file, ...accounts]).toString());
      const m = (map0 => a => { try { return mapAccount(map0, a); } catch { return null; } })(JSON.parse(execFileSync('cat', [file]).toString()));
      assert.deepEqual(map, Object.fromEntries(accounts.map(a => [a, m(a)])), `${name} resolves differently`);
    }
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
