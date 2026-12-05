// INT-032: one company per run, with its own target company, ledger map and staging run ids.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, cpSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { resolveCompany, companyRunId, COMPANY_COMMANDS } from '../src/company.js';
import { loadConfig } from '../src/run.js';
import { mapAccount } from '../src/ledgermap.js';
import { fillParams } from '../src/workday.js';
import { run, stagedAccounts } from '../cli.mjs';

const TWO = { MIGRATE_COMPANIES: JSON.stringify({ usa: { company: 'WD-CO-USA', BC_COMPANY_NAME: 'Target USA' },
                                                   can: { company: 'WD-CO-CAN', BC_COMPANY_NAME: 'Target Canada' } }) };

test('a run refuses to start without exactly one source company and one target company', async () => {
  const code = f => { try { f(); return 'started'; } catch (e) { return e.code; } };
  assert.equal(code(() => resolveCompany(TWO, {})), 'one_company_per_run');                    // several, none named
  assert.ok(!/usa|can/.test((() => { try { resolveCompany(TWO, {}); } catch (e) { return e.message; } })()));  // keys stay out of logs
  assert.equal(code(() => resolveCompany({ MIGRATE_PARAMS: { company: 'A' }, BC_COMPANY_NAME: 'T' }, { company: true })), 'one_company_per_run');  // "--company --apply"
  assert.equal(code(() => resolveCompany(TWO, { company: 'mex' })), 'one_company_per_run');     // not in the settings
  assert.equal(code(() => resolveCompany({ MIGRATE_PARAMS: { company: 'A,B' }, BC_COMPANY_NAME: 'T' })), 'one_company_per_run');
  assert.equal(code(() => resolveCompany({ MIGRATE_PARAMS: { company: 'A B' }, BC_COMPANY_NAME: 'T' })), 'one_company_per_run');
  assert.equal(code(() => resolveCompany({ MIGRATE_PARAMS: {}, BC_COMPANY_NAME: 'T' })), 'one_company_per_run');
  assert.equal(code(() => resolveCompany({ MIGRATE_PARAMS: { company: 'A' } })), 'one_company_per_run');   // no target company
  assert.equal(code(() => resolveCompany({ MIGRATE_PARAMS: { company: 'A' }, BC_COMPANY_NAME: 'T' })), 'started');  // one of each
  assert.equal(code(() => resolveCompany({ MIGRATE_PARAMS: { company: 'A' } }, {}, { target: 'salesforce' })), 'started');
  // The CLI refuses before it builds a client or reads Workday, for every command that touches a company's records.
  for (const command of COMPANY_COMMANDS) await assert.rejects(run(command, {}, { ...TWO }), e => e.code === 'one_company_per_run', command);
});

test('two companies never mix: each query names only its own company, and each run writes its own manifest folder', () => {
  const usa = resolveCompany(TWO, { company: 'usa' }), can = resolveCompany(TWO, { company: 'can' });
  assert.deepEqual([usa.targetCompany, can.targetCompany], ['Target USA', 'Target Canada']);
  const cfg = JSON.parse(readFileSync(new URL('../config/pipeline.json', import.meta.url), 'utf8'));
  const queries = JSON.stringify(cfg).match(/"query":"(?:[^"\\]|\\.)*\{company\}(?:[^"\\]|\\.)*"/g).map(q => JSON.parse(`{${q}}`).query);
  assert.ok(queries.length >= 4);
  const fill = (q, co) => fillParams(q, new Proxy({ ...co.params }, { get: (o, k) => (k in o ? o[k] : 'x') }));
  for (const q of queries) {
    assert.ok(fill(q, usa).includes('WD-CO-USA') && !fill(q, usa).includes('WD-CO-CAN'));
    assert.ok(fill(q, can).includes('WD-CO-CAN') && !fill(q, can).includes('WD-CO-USA'));
  }
  const env = { GITHUB_RUN_ID: '42' };
  assert.deepEqual([companyRunId('usa', env), companyRunId('can', env)], ['usa-gh-42', 'can-gh-42']);   // separate store folders
  assert.equal(companyRunId('usa', {}, new Date('2026-12-05T10:00:00Z')), 'usa-run-2026-12-05');
});

test('each company can point at its own ledger map of the shared shape', () => {
  const dir = mkdtempSync(join(tmpdir(), 'int032-'));
  cpSync(new URL('../config/', import.meta.url), dir, { recursive: true });
  const shared = JSON.parse(readFileSync(join(dir, 'ledger_map.json'), 'utf8'));
  writeFileSync(join(dir, 'ledger_map.can.json'), JSON.stringify({ ...shared, account_map: { ...(shared.account_map || {}), 1000: '10000' } }));
  const env = { MIGRATE_COMPANIES: { can: { company: 'WD-CO-CAN', BC_COMPANY_NAME: 'Target Canada', ledger_map_file: 'ledger_map.can.json' } } };
  const can = resolveCompany(env, { company: 'can' }, { configDir: dir });
  const path = pathToFileURL(join(dir, 'pipeline.json'));
  assert.equal(mapAccount(loadConfig(path, { ledgerMapFile: can.ledgerMapFile }).ledger_map, '1000'), '10000');
  assert.equal(mapAccount(loadConfig(path).ledger_map, '1000'), mapAccount(shared, '1000'));
  // Only a ledger_map.<name>.json in the config folder: no paths, nothing outside it.
  for (const f of ['../secrets.json', 'other.json', 'ledger_map.missing.json']) {
    const bad = { MIGRATE_COMPANIES: { can: { ...env.MIGRATE_COMPANIES.can, ledger_map_file: f } } };
    assert.throws(() => resolveCompany(bad, { company: 'can' }, { configDir: dir }), e => e.code === 'one_company_per_run', f);
  }
});

test("setup from a staged run takes only that company's run", () => {
  const read = runId => () => ({ run_id: runId, tables: { account: [] }, manifest: {} });
  assert.throws(() => stagedAccounts('x', read('can-gh-42'), 'usa'), e => e.code === 'one_company_per_run');
  assert.throws(() => stagedAccounts('x', read('usage-gh-42'), 'usa'), e => e.code === 'one_company_per_run');
  assert.equal(stagedAccounts('x', read('usa-gh-42'), 'usa').runId, 'usa-gh-42');
});

test('a company key never prefixes another company key in a run id', () => {
  const env = { MIGRATE_COMPANIES: { 'usa-x': { company: 'WD-X', BC_COMPANY_NAME: 'X' } } };
  assert.throws(() => resolveCompany(env, { company: 'usa-x' }), e => e.code === 'one_company_per_run');
});
