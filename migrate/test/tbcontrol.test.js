// INT-024: the independent trial balance control blocks the load. A difference stops the period and the next
// one until it is zero or signed off by a named person who is not the account running the load; every run writes
// a reconciliation by company, account and period with balances and counts only; and the ledger map resolves every
// account the same way in the migration and in the FIN-019 journal export.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync, cpSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { fakeBc, bcCfg } from './fake_bc.js';
import { BcClient } from '../src/bc.js';
import { loadConfig, history, reconcile, sync } from '../src/run.js';
import { validateSignoffs, judge, loadSignoffs, entrySpans, runner, gitAuthors, committedVerdict } from '../src/tbsignoff.js';
import { run as cliRun } from '../cli.mjs';
import { mapAccount, mapDimension } from '../src/ledgermap.js';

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
const signoff = (over = {}) => ({ company: 'usa', period: '2021-10', account: '6000', difference: '-0.01', signed_by: 'Finance controller', signed_by_account: 'controller-login', date: '2021-12-01', reason: 'Rounding in a Workday adjustment journal, agreed with the auditor', committed_by: [{ name: 'Controller', login: 'controller-login' }], ...over });
const LOADER = { account: 'loader-login', verified: true };

test('a seeded one-cent difference stops the period and the next one, naming company, account and period', async () => {
  const { cfg, fake, bc } = setupRun();
  const wd = workday({ '2021-10': { 6000: 1 } });
  const first = await history({ bc, wd }, cfg, { from: '2021-10', to: '2021-11', apply: true, runBy: LOADER });
  assert.deepEqual([first.status, first.stopped_at, first.reason], ['stopped', '2021-10', 'trial_balance_differs']);
  assert.deepEqual(first.unreconciled, [{ company: 'usa', period: '2021-10', account: '6000', difference: -0.01, why: 'not_signed_off' }]);
  assert.equal(first.periods[0].trial_balance.status, 'fail');
  assert.ok(fake.db.generalLedgerEntries.every(e => e.postingDate.startsWith('2021-10')), 'November is not posted');
  // The next run, starting at November, is refused before it writes anything.
  const before = fake.writes().length;
  const next = await history({ bc, wd }, cfg, { from: '2021-11', to: '2021-11', apply: true, runBy: LOADER });
  assert.deepEqual([next.status, next.stopped_at, next.reason, next.unreconciled[0].account, fake.writes().length], ['stopped', '2021-10', 'previous_period_unreconciled', '6000', before]);
  // A dry run still plans November: only a real load is blocked.
  assert.equal((await history({ bc, wd }, cfg, { from: '2021-11', to: '2021-11' })).periods[0].status, 'would_post');
});

test('only a sign-off for the exact difference, by someone other than the account running the load, lets it go on', async () => {
  const { cfg, fake, bc } = setupRun();
  const wd = workday({ '2021-10': { 6000: 1 } });
  await history({ bc, wd }, cfg, { from: '2021-10', to: '2021-10', apply: true, runBy: LOADER });
  const go = (signoffs, runBy = LOADER) => { cfg.tb_signoffs = signoffs; return history({ bc, wd }, cfg, { from: '2021-11', to: '2021-11', apply: true, runBy }); };
  const why = async (...a) => (await go(...a)).unreconciled[0].why;
  assert.equal(await why([signoff({ difference: '-0.02' })]), 'signed_difference_differs');
  // The runner's own sign-off never counts, whatever the case or spacing.
  assert.equal(await why([signoff({ signed_by_account: ' Loader-Login ', committed_by: [{ name: 'x', login: 'loader-login' }] })]), 'signer_ran_the_load');
  // No runner, or one only typed into a setting, accepts no sign-off.
  assert.equal(await why([signoff()], null), 'run_by_unknown');
  assert.equal(await why([signoff()], { account: 'someone', verified: false }), 'run_by_unknown');
  assert.equal(await why([signoff({ company: 'can' })]), 'not_signed_off');
  // The entry must have been committed by the account it names: a runner writing a sign-off in another's name fails.
  assert.equal(await why([signoff({ committed_by: [{ name: 'Loader', login: 'loader-login' }] })]), 'signoff_not_committed_by_signer');
  assert.equal(await why([signoff({ committed_by: [{ name: 'Controller', login: 'controller-login' }, { name: 'Loader', login: 'loader-login' }] })]), 'signoff_not_committed_by_signer');
  assert.equal(await why([signoff({ committed_by: null })]), 'signoff_unverified');
  assert.ok(fake.db.generalLedgerEntries.every(e => e.postingDate.startsWith('2021-10')));
  // Every matching sign-off is looked at: the runner's own one listed first does not hide a valid second one.
  const ok = await go([signoff({ signed_by_account: 'loader-login', committed_by: [{ name: 'L', login: 'loader-login' }] }), signoff()]);
  assert.equal(ok.status, 'ok');
  assert.equal(ok.periods[0].status, 'posted');
  // The run record says how the runner is known and which role signed what, but holds no login.
  assert.deepEqual(ok.reconciliation.run_by, { source: 'actions', verified: true });
  assert.deepEqual(ok.reconciliation.signed_off, [{ company: 'usa', period: '2021-10', account: '6000', difference: -0.01, signed_by: 'Finance controller', date: '2021-12-01', reason: signoff().reason }]);
  assert.doesNotMatch(JSON.stringify(ok.reconciliation), /login/);
  // A matching author name without a noreply login does NOT count: anyone can set their profile name.
  assert.equal(await why([signoff({ committed_by: [{ name: 'Controller-Login', login: null }] })]), 'signoff_unverified');
  // Nor does the name when the login says it was someone else.
  assert.equal(await why([signoff({ committed_by: [{ name: 'controller-login', login: 'loader-login' }] })]), 'signoff_not_committed_by_signer');
});

test('the reconciliation: one row per company, account and period, balances and counts only', async () => {
  const { cfg, bc } = setupRun();
  const r = await history({ bc, wd: workday() }, cfg, { from: '2021-10', to: '2021-11', apply: true, runBy: LOADER });
  assert.equal(r.status, 'ok');
  assert.equal(r.reconciliation.shape, 'ledger-reconciliation/1');
  assert.deepEqual(r.reconciliation.rows, [
    { company: 'usa', period: '2021-10', account: '2000', workday_movement: -10, loaded_movement: -10, difference: 0 },
    { company: 'usa', period: '2021-10', account: '6000', workday_movement: 10, loaded_movement: 10, difference: 0 },
    { company: 'usa', period: '2021-11', account: '2000', workday_movement: -20, loaded_movement: -20, difference: 0 },
    { company: 'usa', period: '2021-11', account: '6000', workday_movement: 20, loaded_movement: 20, difference: 0 }]);
  for (const x of r.reconciliation.rows) assert.deepEqual(Object.keys(x), ['company', 'period', 'account', 'workday_movement', 'loaded_movement', 'difference']);
  // The reconcile command reports the same rows and the same verdict on a difference.
  const rec = await reconcile({ bc, wd: workday({ '2021-11': { 2000: -100 } }) }, cfg, { from: '2021-10', to: '2021-11', runBy: LOADER });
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
    history: async (c, cf, o) => ({ status: 'ok', periods: [], reconciliation: { rows: [{ company: 'usa', period: '2021-11', account: '6000', workday_movement: 20, loaded_movement: 20, difference: 0 }], signed_off: [], run_by: o.runBy } }),
    openItems: async () => ({ status: 'already_posted', lines: 3, already_posted: 3, kinds: [{ kind: 'payables', lines: 2, open_total: 150.5, net_total: -150.5 }, { kind: 'receivables', lines: 1, open_total: 99, net_total: 99 }] }),
  };
  const r = await sync({}, { ...cfg, sync: { months_back: 1, settle_days: 0 } }, { apply: true, now, runBy: LOADER, fns });
  assert.equal(r.status, 'ok');
  assert.equal(r.reconciliation.open_items_status, 'already_posted');
  assert.deepEqual(r.reconciliation.open_items, [{ kind: 'payables', items: 2, open_total: 150.5, net_total: -150.5 }, { kind: 'receivables', items: 1, open_total: 99, net_total: 99 }]);
  assert.equal(r.reconciliation.rows.length, 1);
  assert.deepEqual(r.reconciliation.run_by, { source: 'actions', verified: true });
  // An open items step that throws shows as failed, never as "nothing open".
  const broken = await sync({}, { ...cfg, sync: { months_back: 1, settle_days: 0 } }, { apply: true, now, runBy: LOADER, fns: { ...fns, openItems: async () => { throw new Error('boom'); } } });
  assert.deepEqual([broken.status, broken.reconciliation.open_items_status, broken.reconciliation.open_items], ['stopped', 'failed', []]);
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

test('a non-empty sign-off file loads through loadConfig (a file URL), and a repeated or mismatched list is refused', () => {
  const dir = mkdtempSync(`${tmpdir()}/tbc-`);
  try {
    cpSync(fileURLToPath(new URL('../config', import.meta.url)), dir, { recursive: true });
    const entry = { ...signoff() }; delete entry.committed_by;
    writeFileSync(`${dir}/tb_signoffs.json`, JSON.stringify({ _about: 'x', signoffs: [entry] }, null, 2));
    const cfg = loadConfig(pathToFileURL(`${dir}/pipeline.json`));
    assert.equal(cfg.tb_signoffs.length, 1);
    assert.equal(cfg.tb_signoffs[0].committed_by, null, 'not in git: nobody vouched for it');
    // A second "signoffs" list: JSON.parse keeps the last, the line scan reads the first. Refused.
    writeFileSync(`${dir}/tb_signoffs.json`, `{"signoffs": [${JSON.stringify(entry)}],\n "signoffs": [${JSON.stringify({ ...entry, reason: 'forged' })}]}`);
    assert.throws(() => loadSignoffs(`${dir}/tb_signoffs.json`), /appears more than once/);
    assert.throws(() => loadConfig(pathToFileURL(`${dir}/pipeline.json`)), /appears more than once/);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('every period is checked: an empty period with Workday movement and an earlier unreconciled period both stop the load', async () => {
  const { cfg, fake, bc } = setupRun();
  cfg.history = { ...cfg.history, from: '2021-09', to: '2021-11' };
  // September has no lines to load, but Workday's trial balance shows a movement there (an extract filter dropped it).
  const r = await history({ bc, wd: workday({ '2021-09': { 6000: 500 } }) }, cfg, { from: '2021-09', to: '2021-11', apply: true, runBy: LOADER });
  assert.deepEqual([r.status, r.stopped_at, r.reason, r.periods[0].status], ['stopped', '2021-09', 'trial_balance_differs', 'empty']);
  assert.equal((fake.db.generalLedgerEntries || []).length, 0, 'nothing after the empty period is posted');
  // A later run starting in November checks September and October too, not only October.
  const next = await history({ bc, wd: workday({ '2021-09': { 6000: 500 } }) }, cfg, { from: '2021-11', to: '2021-11', apply: true, runBy: LOADER });
  assert.deepEqual([next.reason, next.stopped_at], ['previous_period_unreconciled', '2021-09']);
});

test('history and reconcile carry open payables and receivables, and say so when reading them fails', async () => {
  const { cfg, bc } = setupRun();
  cfg.open_items = { ...(cfg.open_items || {}), kinds: [{ id: 'payables' }] };
  const openItemsFn = async () => ({ status: 'already_posted', kinds: [{ kind: 'payables', lines: 4, open_total: 40, net_total: -40 }] });
  const h = await history({ bc, wd: workday() }, cfg, { from: '2021-10', to: '2021-11', apply: true, runBy: LOADER, openItemsFn });
  assert.deepEqual([h.reconciliation.open_items_status, h.reconciliation.open_items], ['already_posted', [{ kind: 'payables', items: 4, open_total: 40, net_total: -40 }]]);
  const rec = await reconcile({ bc, wd: workday() }, cfg, { from: '2021-10', to: '2021-11', runBy: LOADER, openItemsFn: async () => { const e = new Error('x'); e.status = 500; throw e; } });
  assert.deepEqual([rec.reconciliation.open_items_status, rec.reconciliation.open_items], ['failed', []]);
});

test('the runner comes from Actions; a typed name never allows a real ledger load', async () => {
  assert.deepEqual(runner({ GITHUB_ACTIONS: 'true', GITHUB_ACTOR: 'first', GITHUB_TRIGGERING_ACTOR: 'rerunner' }), { account: 'rerunner', verified: true });
  assert.deepEqual(runner({ GITHUB_ACTIONS: 'true', GITHUB_ACTOR: 'first' }), { account: 'first', verified: true });
  assert.deepEqual(runner({ GITHUB_ACTIONS: 'true' }), { account: null, verified: false });
  assert.deepEqual(runner({ MIGRATE_RUN_BY: 'me', GITHUB_ACTOR: 'spoofed' }), { account: 'me', verified: false });
  for (const command of ['history', 'sync']) await assert.rejects(cliRun(command, { apply: true }, { MIGRATE_RUN_BY: 'me', MIGRATE_PARAMS: { company: 'WD-CO' }, BC_COMPANY_NAME: 'Test Co' }), e => e.code === 'run_by_unknown');
});

test('a sign-off entry is tied to the commit that wrote it (git blame)', () => {
  const raw = '{\n  "_about": "x",\n  "signoffs": [\n    {\n      "reason": "a } { \\" brace"\n    },\n    { "company": "b" }\n  ]\n}\n';
  assert.deepEqual(entrySpans(raw), [[4, 6], [7, 7]]);
  const dir = mkdtempSync(`${tmpdir()}/tbg-`);
  try {
    const git = (...a) => execFileSync('git', a, { cwd: dir, stdio: ['ignore', 'pipe', 'ignore'] }).toString();
    git('init', '-q');
    const file = `${dir}/tb_signoffs.json`;
    const entry = { ...signoff() }; delete entry.committed_by;
    writeFileSync(file, JSON.stringify({ _about: 'x', signoffs: [entry] }, null, 2));
    // Not committed yet: nobody can be shown to have written it.
    assert.equal(loadSignoffs(file)[0].committed_by, null);
    git('add', '.'); git('-c', 'user.name=Controller', '-c', 'user.email=123+controller-login@users.noreply.github.com', 'commit', '-qm', 'sign');
    const [s] = loadSignoffs(file);
    assert.ok(s.committed_by.every(a => a.login === 'controller-login'));
    assert.equal(judge([{ account: '6000', difference: -0.01 }], { company: 'usa', period: '2021-10', signoffs: [s], runBy: LOADER }).accepted.length, 1);
    // An edit by the runner (here: changing the reason) makes the entry no longer the signer's alone.
    writeFileSync(file, JSON.stringify({ _about: 'x', signoffs: [{ ...entry, reason: 'changed by the loader' }] }, null, 2));
    git('-c', 'user.name=Loader', '-c', 'user.email=456+loader-login@users.noreply.github.com', 'commit', '-qam', 'edit');
    const [t] = loadSignoffs(file);
    assert.equal(judge([{ account: '6000', difference: -0.01 }], { company: 'usa', period: '2021-10', signoffs: [t], runBy: LOADER }).open[0].why, 'signoff_not_committed_by_signer');
    // An author NAME set to the signer's login proves nothing: anyone can set their profile name.
    writeFileSync(file, JSON.stringify({ _about: 'x', signoffs: [{ ...entry, reason: 'name pretends to be the signer' }] }, null, 2));
    git('-c', 'user.name=controller-login', '-c', 'user.email=loader-login@example.invalid', 'commit', '-qam', 'spoof');
    const [u] = loadSignoffs(file);
    assert.equal(committedVerdict(u), 'unknown');
    assert.equal(judge([{ account: '6000', difference: -0.01 }], { company: 'usa', period: '2021-10', signoffs: [u], runBy: LOADER }).open[0].why, 'signoff_unverified');
    // The same name with a noreply login of someone else is another account.
    assert.equal(committedVerdict({ ...u, committed_by: [{ name: 'controller-login', login: 'loader-login' }] }), 'other');
    // A shallow or missing history cannot vouch for anyone.
    assert.equal(gitAuthors(`${tmpdir()}/no-such-dir-${process.pid}/f.json`), null);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('the ledger map resolves every account the same way in the migration and in the FIN-019 export', () => {
  const repo = fileURLToPath(new URL('../..', import.meta.url));
  const files = { migrate: `${repo}/migrate/config/ledger_map.json`, finance: `${repo}/blueprint/finance/ledger_target/business_central.json` };
  const dir = mkdtempSync(`${tmpdir()}/lm-`);
  try {
    files.listed = `${dir}/listed.json`; writeFileSync(files.listed, JSON.stringify({ account_map: { _default: 'same_code', 1200: '13100' }, dimension_map: {} }));
    files.strict = `${dir}/strict.json`; writeFileSync(files.strict, JSON.stringify({ account_map: { 1000: '10000' }, dimension_map: {} }));
    const accounts = ['1000', '1200', '2000', '6000', '9999', '13100', '_about', '_default'];
    const dims = ['cost_center', 'project', 'customer_group', 'unknown', '_about'];
    for (const [name, file] of Object.entries(files)) {
      const map = JSON.parse(execFileSync('python3', [`${repo}/blueprint/finance/ledger_target/ledger_target.py`, '--resolve', file, ...accounts, '--', ...dims]).toString());
      const json = JSON.parse(execFileSync('cat', [file]).toString());
      const safe = fn => v => { try { return fn(json, v); } catch { return null; } };
      assert.deepEqual(map.accounts, Object.fromEntries(accounts.map(a => [a, safe(mapAccount)(a)])), `${name} resolves accounts differently`);
      assert.deepEqual(map.dimensions, Object.fromEntries(dims.map(d => [d, safe(mapDimension)(d)])), `${name} resolves dimensions differently`);
    }
  } finally { rmSync(dir, { recursive: true, force: true }); }
  // The export's own command reads the shared company map, not the example map in business_central.json.
  const out = execFileSync('python3', [`${repo}/blueprint/finance/ledger_target/ledger_target.py`, `${repo}/blueprint/finance/ledger_target/examples/payroll_cost_journal.json`]).toString();
  assert.match(out, /"accountNumber": "6000"/);
  assert.doesNotMatch(out, /"accountNumber": "61100"/);
});
