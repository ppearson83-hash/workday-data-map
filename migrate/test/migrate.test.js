import test from 'node:test';
import assert from 'node:assert/strict';
import { code, transformRow, transformAll, money } from '../src/transforms.js';
import { BcClient } from '../src/bc.js';
import { WorkdayClient, fillParams } from '../src/workday.js';
import { planEntity, applyPlan } from '../src/plan.js';
import { loadPeriod, shapeLines, checkLines, periodsBetween, periodEnd, batchCode } from '../src/journals.js';
import { reconcilePeriod, reconcileCounts } from '../src/reconcile.js';
import { fakeBc, bcCfg } from './fake_bc.js';

const customer = { id: 'customer', target: { resource: 'customers', key: 'number' }, fields: [
  { dst: 'number', src: 'Customer_ID', ops: [['code', 20], ['required', 'Customer_ID']] },
  { dst: 'displayName', src: 'Customer_Name', ops: ['trim', ['truncate', 100]] },
  { dst: 'currencyCode', src: 'Currency', ops: [['map', 'currency']] },
] };
const ctx = { crosswalks: { currency: { USD: '', GBP: 'GBP' } } };
const rows = [
  { Customer_ID: 'cust-001', Customer_Name: '  Acme   Corp ', Currency: 'USD' },
  { Customer_ID: 'cust-002', Customer_Name: 'Globex', Currency: 'GBP' },
];
const client = (fake, opts = {}) => { const c = new BcClient(bcCfg, { fetch: fake.fetch, readOnly: false, sleep: async () => {}, ...opts }); c.companyId = 'co-1'; return c; };

test('code() keeps short codes and makes long ones unique and stable', () => {
  assert.equal(code('cust-001'), 'CUST-001');
  const a = code('Customer_With_A_Very_Long_Reference_ID_1'), b = code('Customer_With_A_Very_Long_Reference_ID_2');
  assert.equal(a.length, 20); assert.notEqual(a, b); assert.equal(a, code('Customer_With_A_Very_Long_Reference_ID_1'));
  assert.equal(code('ab', 10), 'AB');
});

test('transformRow maps, rejects with a typed reason, and hashes deterministically', () => {
  const r = transformRow(customer, rows[0], ctx);
  assert.deepEqual(r.payload, { number: 'CUST-001', displayName: 'Acme Corp', currencyCode: '' });
  assert.equal(r.hash, transformRow(customer, { ...rows[0] }, ctx).hash);
  assert.equal(transformRow(customer, { Customer_Name: 'x', Currency: 'USD' }, ctx).reject.code, 'required');
  assert.equal(transformRow(customer, { ...rows[0], Currency: 'XXX' }, ctx).reject.code, 'unmapped_value');
  assert.equal(money('1,234.565'), 1234.57);
});

test('transformAll flags two different rows that land on the same key', () => {
  const { records, rejects } = transformAll(customer, [...rows, { ...rows[0], Customer_Name: 'Other' }], ctx);
  assert.equal(records.length, 2); assert.equal(rejects[0].code, 'duplicate_key');
});

test('plan then apply creates; second plan is all skips and writes nothing', async () => {
  const fake = fakeBc(); const bc = client(fake);
  const p1 = await planEntity(customer, rows, bc, ctx);
  assert.deepEqual([p1.counts.create, p1.counts.update, p1.counts.skip], [2, 0, 0]);
  const done = await applyPlan(customer, p1, bc);
  assert.equal(done.create, 2); assert.equal(done.failed.length, 0);
  const before = fake.writes().length;
  const p2 = await planEntity(customer, rows, bc, ctx);
  assert.deepEqual([p2.counts.create, p2.counts.update, p2.counts.skip], [0, 0, 2]);
  await applyPlan(customer, p2, bc);
  assert.equal(fake.writes().length, before);
  const p3 = await planEntity(customer, [{ ...rows[0], Customer_Name: 'Acme Corporation' }, rows[1]], bc, ctx);
  assert.equal(p3.counts.update, 1); assert.deepEqual(p3.actions.find(a => a.action === 'update').payload, { displayName: 'Acme Corporation' });
  assert.notEqual(p1.hash, p3.hash);
});

test('a read-only client refuses writes before any request; writes need the allow-list and the switch', async () => {
  const fake = fakeBc(); const ro = client(fake, { readOnly: true });
  await assert.rejects(() => ro.create('customers', { number: 'X' }), /read-only/);
  assert.equal(fake.log.length, 0);
  const off = new BcClient({ ...bcCfg, writeEnabled: false }, { fetch: fake.fetch, readOnly: false }); off.companyId = 'co-1';
  await assert.rejects(() => off.create('customers', {}), /disabled/);
  const wrongEnv = new BcClient({ ...bcCfg, environment: 'Production' }, { fetch: fake.fetch, readOnly: false }); wrongEnv.companyId = 'co-1';
  await assert.rejects(() => wrongEnv.create('customers', {}), /MIGRATE_ALLOWED_ENVIRONMENTS/);
  assert.equal(fake.writes().length, 0);
});

test('429 is retried', async () => {
  const fake = fakeBc(); fake.throttleNext(2); const bc = client(fake);
  assert.deepEqual(await bc.list('customers'), []);
});

const jan = [
  { account: '1000', postingDate: '2020-01-10', documentNumber: 'JE-1', description: 'Sale', amount: 100.10, dimensions: { COSTCENTER: 'CC1' } },
  { account: '4000', postingDate: '2020-01-10', documentNumber: 'JE-1', description: 'Sale', amount: -100.10, dimensions: { COSTCENTER: 'CC1' } },
  { account: '1000', postingDate: '2020-01-20', documentNumber: 'JE-2', description: 'Rent', amount: -40 },
  { account: '6000', postingDate: '2020-01-20', documentNumber: 'JE-2', description: 'Rent', amount: 25 },
  { account: '6000', postingDate: '2020-01-20', documentNumber: 'JE-2', description: 'Rent', amount: 15 },
];
const jcfg = { grain: 'journal', doc_prefix: 'JE', batch_prefix: 'WD' };

test('period helpers', () => {
  assert.deepEqual(periodsBetween('2019-11', '2020-02'), ['2019-11', '2019-12', '2020-01', '2020-02']);
  assert.equal(periodEnd('2020-02'), '2020-02-29'); assert.equal(batchCode('WD', '2020-01'), 'WD202001');
});

test('shapeLines nets by journal and by period without losing a cent', () => {
  const j = shapeLines(jan, { grain: 'journal', period: '2020-01' });
  assert.equal(j.length, 4); assert.equal(j.reduce((s, l) => s + l.amountCents, 0), 0);
  const p = shapeLines(jan, { grain: 'period', period: '2020-01' });
  assert.equal(p.find(l => l.account === '6000').amountCents, 4000); assert.equal(p[0].postingDate, '2020-01-31');
  assert.equal(checkLines(shapeLines([jan[0]], { grain: 'line' }), '2020-01')[0].code, 'period_unbalanced');
});

test('loadPeriod posts once, reconciles, and a rerun does not post again', async () => {
  const fake = fakeBc(); const bc = client(fake);
  const dry = await loadPeriod(bc, '2020-01', jan, jcfg, { dimensionIds: { COSTCENTER: 'dim-1' }, dryRun: true });
  assert.equal(dry.status, 'would_post'); assert.equal(fake.writes().length, 0);
  const r = await loadPeriod(bc, '2020-01', jan, jcfg, { dimensionIds: { COSTCENTER: 'dim-1' } });
  assert.equal(r.status, 'posted'); assert.equal(fake.db.generalLedgerEntries.length, 4); assert.equal(fake.db.dimensionSetLines.length, 2);
  const writes = fake.writes().length;
  const again = await loadPeriod(bc, '2020-01', jan, jcfg, { dimensionIds: { COSTCENTER: 'dim-1' } });
  assert.equal(again.status, 'already_posted'); assert.equal(fake.writes().length, writes);
  const rec = await reconcilePeriod(bc, '2020-01', [{ account: '1000', debit: 100.10, credit: 40 }, { account: '4000', debit: 0, credit: 100.10 }, { account: '6000', debit: 40, credit: 0 }], { docPrefix: 'JE' });
  assert.equal(rec.status, 'pass');
  const bad = await reconcilePeriod(bc, '2020-01', [{ account: '1000', debit: 100.10, credit: 40 }, { account: '4000', debit: 0, credit: 100.10 }, { account: '6000', debit: 41, credit: 0 }], { docPrefix: 'JE' });
  assert.equal(bad.status, 'fail'); assert.deepEqual(bad.differences, [{ account: '6000', expected: 41, actual: 40, difference: -1 }]);
});

test('an unbalanced or mis-dated period is rejected with no writes', async () => {
  const fake = fakeBc(); const bc = client(fake);
  const r = await loadPeriod(bc, '2020-01', jan.slice(0, 4), jcfg);
  assert.equal(r.status, 'rejected'); assert.ok(r.problems.some(p => p.code === 'period_unbalanced')); assert.equal(fake.writes().length, 0);
  const r2 = await loadPeriod(bc, '2020-02', jan, jcfg);
  assert.ok(r2.problems.some(p => p.code === 'date_outside_period'));
  const r3 = await loadPeriod(bc, '2020-01', jan, jcfg, { knownAccounts: new Set(['1000', '4000']) });
  assert.ok(r3.problems.some(p => p.code === 'unknown_account'));
});

test('a failed post leaves an unposted batch that the next run rebuilds, never duplicates', async () => {
  const fake = fakeBc({ failPostOnce: true }); const bc = client(fake);
  await assert.rejects(() => loadPeriod(bc, '2020-01', jan, jcfg, { dimensionIds: { COSTCENTER: 'd' } }));
  assert.equal(fake.db.generalLedgerEntries.length, 0); assert.equal(fake.db.journalLines.length, 4);
  const r = await loadPeriod(bc, '2020-01', jan, jcfg, { dimensionIds: { COSTCENTER: 'd' } });
  assert.equal(r.status, 'posted'); assert.equal(fake.db.generalLedgerEntries.length, 4); assert.equal(fake.db.journals.length, 1);
});

test('reconcileCounts reports what is missing', async () => {
  const fake = fakeBc(); const bc = client(fake);
  await applyPlan(customer, await planEntity(customer, rows.slice(0, 1), bc, ctx), bc);
  const r = await reconcileCounts(bc, customer, ['CUST-001', 'CUST-002']);
  assert.equal(r.status, 'fail'); assert.deepEqual(r.missing_keys, ['CUST-002']);
});

test('the Workday client can only read', async () => {
  const calls = [];
  const f = async (url, o = {}) => { calls.push({ url, method: o.method || 'GET', body: String(o.body || '') }); return { ok: true, status: 200, json: async () => ({ access_token: 'x', expires_in: 3600 }), text: async () => JSON.stringify({ data: [{ a: 1 }], total: 1 }) }; };
  const wd = new WorkdayClient({ tenantUrl: 'https://h/t', tenant: 't', servicesHost: 's.example', clientId: 'c', clientSecret: 's', refreshToken: 'r', soapVersion: 'v45.0' }, { fetch: f });
  assert.deepEqual(await wd.wql('SELECT a FROM b'), [{ a: 1 }]);
  await assert.rejects(() => wd.wql('DELETE x'), /SELECT/);
  await assert.rejects(() => wd.wql('SELECT a FROM b; SELECT 2'), /SELECT/);
  await assert.rejects(() => wd.soapGet('Financial_Management', 'Put_Journal'), /Get_/);
  await assert.rejects(() => wd.soapGet('Financial_Management', 'Get_Journals', { criteriaXml: '<wd:Submit_X_Request/>' }), /criteria/);
  await assert.rejects(() => wd.rest('common/v1', '../x'), /unsafe/);
  await assert.rejects(() => wd.send('https://s.example/ccx/api/x', { method: 'POST' }), /refused/);
  await assert.rejects(() => wd.send('https://s.example/ccx/service/t/Financial_Management/v45.0', { method: 'POST', body: '<env:Envelope><env:Body><wd:Submit_Journal_Request/></env:Body></env:Envelope>' }), /refused/);
  await wd.soapGet('Financial_Management', 'Get_Journals');
  for (const c of calls) assert.ok(c.method === 'GET' || c.url.includes('/oauth2/') || (c.url.includes('/ccx/service/') && /<wd:Get_Journals_Request/.test(c.body)), c.url);
  assert.throws(() => fillParams("x = '{company}'", { company: "a' OR 1=1" }), /unsafe/);
  assert.equal(fillParams('{company}/{period}', { company: 'C1', period: '2020-01' }), 'C1/2020-01');
});

test('journals without a number are numbered per period in a stable order, keeping the source id', async () => {
  const { periodLines, loadConfig } = await import('../src/run.js');
  const cfg = loadConfig(); cfg.params = { company: 'c1', posted_status: 's1' };
  const row = (id, j, date, acct, dr, cr) => ({ workdayID: id, journal: { id: j, descriptor: 'J' }, accountingDate: date, cf_RPTLRVJournalLineLedgerAccountID: acct,
    ledgerBudgetDebitAmount: { value: String(dr), currency: 'USD' }, ledgerBudgetCreditAmount: String(cr), cf_RPTLRVJournalLineCostCenterRefID: acct === '6000' ? '34000' : undefined });
  const rows = [row('l3', 'jb', '2021-10-05', '6000', 10.1, 0), row('l4', 'jb', '2021-10-05', '2000', 0, 10.1), row('l1', 'ja', '2021-10-09', '6000', 5, 0), row('l2', 'ja', '2021-10-09', '2000', 0, 5)];
  let asked;
  const wd = { wql: async q => { asked = q; return rows; } };
  const a = await periodLines(wd, cfg, '2021-10');
  assert.match(asked, /company in \(c1\).*journalStatus in \(s1\).*"2021-10-01".*"2021-10-31"/);
  assert.equal(a.rejects.length, 0);
  const docs = ls => Object.fromEntries(ls.map(l => [l.externalDocumentNumber, l.documentNumber]));
  assert.deepEqual(docs(a.lines), { jb: 'WD-202110-00001', ja: 'WD-202110-00002' });
  assert.deepEqual(a.lines.find(l => l.account === '6000').dimensions, { COSTCENTER: '34000' });
  wd.wql = async () => [...rows].reverse();
  const b = await periodLines(wd, cfg, '2021-10');
  assert.deepEqual(docs(b.lines), docs(a.lines));
  const shaped = shapeLines(a.lines, { grain: 'journal', period: '2021-10' });
  assert.deepEqual(checkLines(shaped, '2021-10'), []);
  assert.equal(shaped[0].externalDocumentNumber, 'jb');
  assert.equal(shaped.length, 4);
});

import { gunzipSync } from 'node:zlib';
import { elementName, packageXml, packageFile, desired, missing, packageTables } from '../src/setup.js';

test('setup: package names, file format and only-missing records', async () => {
  assert.equal(elementName('G/L Account'), 'GLAccount');
  assert.equal(elementName('No.'), 'No');
  assert.equal(elementName('Income/Balance'), 'IncomeBalance');
  const cfg = { setup: {
    accounts: { source: { kind: 'inline', rows: [{ identifier: '1000', accountName: 'Cash & Bank', ledgerAccountType: { descriptor: 'Asset' } }, { identifier: '4000', accountName: 'Sales', ledgerAccountType: { descriptor: 'Income' } }, { identifier: '9', accountName: 'Odd', ledgerAccountType: { descriptor: 'Other' } }] },
      fields: [{ dst: 'number', src: 'identifier', ops: [['code', 20]] }, { dst: 'displayName', src: 'accountName' }, { dst: 'type', src: 'ledgerAccountType.descriptor' }],
      categories: { Asset: { category: 'Assets', income_balance: 'Balance Sheet' }, Income: { category: 'Income', income_balance: 'Income Statement' } } },
    dimensions: [{ code: 'COSTCENTER', name: 'Cost Center', source: { kind: 'inline', rows: [{ ref: '10000', name: 'CEO' }] }, fields: [{ dst: 'code', src: 'ref' }, { dst: 'displayName', src: 'name' }] }],
    periods: { from: '2021-11', to: '2022-02', fiscal_year_start_month: 1 } } };
  const want = await desired(null, cfg);
  assert.deepEqual(want.rejects.map(r => r.code), ['unmapped_account_type']);
  assert.deepEqual(want.periods.filter(p => p.newFiscalYear).map(p => p.startingDate), ['2022-01-01']);
  const todo = missing(want, { accounts: new Set(['1000']), dimensions: new Set(), values: new Set(), periods: new Set(['2021-11-01']) });
  assert.deepEqual(todo.accounts.map(a => a.number), ['4000']);
  assert.equal(todo.periods.length, 3);
  const xml = packageXml('WDSETUP', packageTables({ ...todo, accounts: want.accounts }));
  assert.match(xml, /<GLAccountList><TableID>15<\/TableID><PackageCode>WDSETUP<\/PackageCode><GLAccount><No>1000<\/No><Name>Cash &amp; Bank<\/Name><AccountType>Posting<\/AccountType><IncomeBalance>Balance Sheet<\/IncomeBalance>/);
  assert.match(xml, /<DimensionValue><DimensionCode>COSTCENTER<\/DimensionCode><Code>10000<\/Code>/);
  const raw = gunzipSync(packageFile(xml));
  assert.deepEqual([...raw.subarray(0, 2)], [0xff, 0xfe]);
  assert.equal(raw.subarray(2).toString('utf16le'), xml);
});

test('batch: sends in chunks, returns bodies in order and stops at the first failure', async () => {
  const fake = fakeBc(); const bc = client(fake);
  const made = await bc.batch([1, 2, 3, 4, 5].map(n => ({ method: 'POST', path: 'customers', body: { number: `C${n}` } })), { size: 2 });
  assert.deepEqual(made.map(m => m.number), ['C1', 'C2', 'C3', 'C4', 'C5']);
  assert.equal(fake.log.filter(l => l.url.endsWith('$batch')).length, 3);
  await assert.rejects(bc.batch([{ method: 'POST', path: 'customers', body: { number: 'C6' } }, { method: 'POST', path: 'nothing', body: {} }, { method: 'POST', path: 'customers', body: { number: 'C7' } }]), /BC batch POST nothing 404/);
  assert.deepEqual(fake.db.customers.map(c => c.number), ['C1', 'C2', 'C3', 'C4', 'C5', 'C6']);
  const ro = new BcClient(bcCfg, { fetch: fake.fetch, readOnly: true }); ro.companyId = 'co-1';
  await assert.rejects(ro.batch([{ method: 'DELETE', path: 'customers(x)' }]), /read-only/);
});

test('batch: a throttled operation resumes from where the server stopped, and never resends when it did not stop', async () => {
  const fake = fakeBc(); const bc = client(fake);
  const ops = [1, 2, 3, 4].map(n => ({ method: 'POST', path: 'customers', body: { number: `C${n}` } }));
  fake.throttleOp(2);
  assert.deepEqual((await bc.batch(ops)).map(m => m.number), ['C1', 'C2', 'C3', 'C4']);
  assert.deepEqual(fake.db.customers.map(c => c.number), ['C1', 'C2', 'C3', 'C4']);
  fake.throttleOp(1, { continueAfter: true });
  await assert.rejects(bc.batch(ops.map(o => ({ ...o, body: { number: 'D' + o.body.number } }))), /BC batch POST customers 429/);
  assert.equal(fake.db.customers.filter(c => c.number.startsWith('D')).length, 3, 'nothing resent');
});

test('writes are not retried on a gateway timeout, reads are', async () => {
  let n = 0;
  const f = async (url, o = {}) => { if (url.includes('login.microsoftonline.com')) return { ok: true, status: 200, json: async () => ({ access_token: 't', expires_in: 3600 }) }; n++; return { ok: false, status: 504, headers: { get: () => null }, text: async () => 'gateway' }; };
  const bc = new BcClient(bcCfg, { fetch: f, readOnly: false, sleep: async () => {}, maxRetries: 2 }); bc.companyId = 'co-1';
  await assert.rejects(bc.create('customers', { number: 'X' }), /504/); assert.equal(n, 1);
  n = 0; await assert.rejects(bc.list('customers'), /504/); assert.equal(n, 3);
});

test('history guards: bad period ranges, documents without the prefix, and a batch that is not what was planned', async () => {
  assert.throws(() => periodsBetween('2021/10', '2021-10'), /YYYY-MM/);
  assert.throws(() => periodsBetween('2022-01', '2021-10'), /empty/);
  const lines = [{ account: '1000', postingDate: '2021-10-05', documentNumber: 'WD-202110-00001', amount: 10, dimensions: {} }, { account: '2000', postingDate: '2021-10-05', documentNumber: 'WD-202110-00001', amount: -10, dimensions: {} }];
  assert.deepEqual(checkLines(shapeLines(lines.map(l => ({ ...l, documentNumber: 'X1' }))), '2021-10', null, 'WD').map(p => p.code), ['document_without_prefix', 'document_without_prefix']);
  const fake = fakeBc(); const bc = client(fake);
  fake.duplicateNextLine();
  const r = await loadPeriod(bc, '2021-10', lines, { grain: 'journal', doc_prefix: 'WD' }, { knownAccounts: new Set(['1000', '2000']) });
  assert.equal(r.status, 'batch_differs');
  assert.equal(fake.db.generalLedgerEntries.length, 0, 'nothing posted');
  const again = await loadPeriod(bc, '2021-10', lines, { grain: 'journal', doc_prefix: 'WD' }, { knownAccounts: new Set(['1000', '2000']) });
  assert.equal(again.status, 'posted'); assert.equal(fake.db.generalLedgerEntries.length, 2);
});

test('masters: blank grouped rows are skipped and counted, half-filled rows are rejected, reports hold no values', async () => {
  const { masters } = await import('../src/run.js');
  const entity = { id: 'customer', source: { kind: 'inline', skip_blank: ['id', 'customer'], rows: [
    { debit: 1 }, { id: 'C-1', customer: { descriptor: 'Acme' } }, { customer: { descriptor: 'No Id Ltd' } },
  ] }, target: { resource: 'customers', key: 'number' }, fields: [
    { dst: 'number', src: 'id', ops: [['code', 20], ['required', 'customer id']] },
    { dst: 'displayName', src: 'customer.descriptor', ops: ['trim'] },
  ] };
  const fake = fakeBc();
  const bc = client(fake); bc.useCompany = async () => {};
  const dry = await masters({ bc, wd: {} }, { entities: [entity] }, {});
  assert.equal(dry.status, 'has_rejects');
  assert.equal(dry.steps[0].skipped_blank, 1);
  assert.deepEqual(dry.steps[0].source_fields, ['customer', 'id']);
  assert.ok(!JSON.stringify(dry).includes('Acme'));
  const stopped = await masters({ bc, wd: {} }, { entities: [entity] }, { apply: true });
  assert.equal(stopped.status, 'stopped');
  assert.equal(stopped.steps[0].source_fields, undefined);
  entity.source.rows.pop();
  const ok = await masters({ bc, wd: {} }, { entities: [entity] }, { apply: true });
  assert.equal(ok.status, 'ok');
  assert.equal(ok.steps[0].applied.create, 1);
});

test('open items: sides, credit notes and rejects, with no values in the reject report', async () => {
  const { planOpenItems } = await import('../src/openitems.js');
  const kind = { account_type: 'Vendor', sign: -1, fields: { party: 'supplier.id', document: 'invoiceNumber', date: 'invoiceDate', amount: 'openAmount', signed_amount: 'invoiceAmountWithSign' } };
  const row = (n, wid, open, signed, date = '2026-03-31') => ({ invoiceNumber: n, supplier: { id: wid, descriptor: 'Secret Name' }, invoiceDate: date, openAmount: { value: open }, invoiceAmountWithSign: { value: signed } });
  const { lines, rejects } = planOpenItems(kind, [row('SINV-1', 'w1', '100.10', '500'), row('SADJ-2', 'w1', '40', '-40'), row('SINV-3', 'nobody', '5', '5'), row('SINV-1', 'w1', '1', '1'), row('SINV-4', 'w1', '0', '9'), row('SINV-5', 'w1', '9', '9', 'soon')], new Map([['w1', 'S-1']]), '2000');
  assert.deepEqual(lines.map(l => [l.accountNumber, l.documentNumber, l.amountCents, l.control]), [['S-1', 'SINV-1', -10010, '2000'], ['S-1', 'SADJ-2', 4000, '2000']]);
  assert.deepEqual(rejects, { unknown_party: 1, duplicate_document: 1, zero_open_amount: 1, bad_date: 1 });
  assert.ok(!JSON.stringify(rejects).includes('Secret'));
  const named = planOpenItems({ ...kind, fields: { ...kind.fields, party_name: 'supplier.descriptor' } }, [row('SINV-3', 'nobody', '5', '5')], new Map(), '2000');
  assert.equal(named.lines.length, 1);
  assert.deepEqual([...named.newParties], [[named.lines[0].accountNumber, 'Secret Name']]);
  assert.match(named.lines[0].accountNumber, /^W-NOBODY$/);
  assert.deepEqual(planOpenItems(kind, [row('WD-202603-00001', 'w1', '5', '5')], new Map([['w1', 'S-1']]), '2000', 'WD').rejects, { document_looks_like_history: 1 });
});

test('open items: dry run writes nothing, apply posts once, a rerun posts nothing, a clashing document stops', async () => {
  const { openItems } = await import('../src/openitems.js');
  const inv = (n, wid, open) => ({ n, p: { id: wid, descriptor: 'A Payee' }, d: '2026-03-31', open: { value: open } });
  const kind = (id, type, sign, resource, account, rows) => ({ id, account_type: type, sign, bc_resource: resource, control_account_name: account,
    group_table: { id: 93, name: 'Vendor Posting Group', account_field: 'Payables Account' }, party_table: { id: 23, name: 'Vendor', group_field: 'Vendor Posting Group' },
    parties: { source: { kind: 'inline', rows: [{ wid: 'w1', no: 'P-1' }] }, id: 'wid', number: 'no' }, source: { kind: 'inline', rows },
    fields: { party: 'p.id', party_name: 'p.descriptor', document: 'n', date: 'd', amount: 'open' } });
  const cfg = { setup: { accounts: { source: { kind: 'inline', rows: [{ identifier: '2000', accountName: 'Accounts Payable' }, { identifier: '1200', accountName: 'Receivable' }] } } },
    open_items: { package_code: 'WDOPEN', posting_group: 'WD', journal_code: 'WDOPEN', kinds: [
      kind('payables', 'Vendor', -1, 'vendors', 'Accounts Payable', [inv('SINV-1', 'w1', '100'), inv('SINV-2', 'w9', '50.5')]),
      kind('receivables', 'Customer', 1, 'customers', 'Receivable', [inv('CINV-1', 'w1', '70')])] } };
  const db = { vendors: [{ number: 'P-1' }], customers: [{ number: 'P-1' }], gl: [], lines: [], writes: 0, posts: 0 };
  const bc = { sleep: async () => {}, useCompany: async () => {}, co: () => 'x', request: async () => { db.writes++; return {}; }, remove: async () => { db.writes++; },
    list: async (r, o = {}) => r === 'vendors' ? db.vendors : r === 'customers' ? db.customers : r === 'generalLedgerEntries' ? db.gl.filter(e => o.filter.includes(`'${e.documentNumber}'`))
      : r === 'configurationPackages' ? [{ importStatus: 'Completed', applyStatus: 'Completed', numberOfErrors: 0, numberOfTables: 4 }] : db.lines,
    findByKey: async () => ({ id: 'j1' }), create: async (r, body) => { db.writes++; if (db[r]) db[r].push(body); return { id: 'p1', ...body }; },
    batch: async ops => { for (const op of ops) { db.writes++; if (op.method === 'POST') db.lines.push(op.body); } return ops.map(() => ({})); },
    action: async (_r, _id, name) => { db.writes++; if (name !== 'post') return; db.posts++;
      for (const l of db.lines) for (const amt of [l.amount, -l.amount]) db.gl.push({ documentNumber: l.documentNumber, accountNumber: l.balancingAccountNumber, debitAmount: amt > 0 ? amt : 0, creditAmount: amt < 0 ? -amt : 0 });
      db.lines = []; } };
  const dry = await openItems({ bc, wd: {} }, cfg, {});
  assert.equal(dry.status, 'would_post'); assert.equal(db.writes, 0); assert.equal(dry.kinds[0].parties_to_create, 1);
  assert.ok(!JSON.stringify(dry).includes('A Payee'));
  const done = await openItems({ bc, wd: {} }, cfg, { apply: true });
  assert.equal(done.status, 'posted'); assert.equal(done.posted, 3); assert.equal(db.vendors.length, 2);
  const again = await openItems({ bc, wd: {} }, cfg, { apply: true });
  assert.equal(again.status, 'already_posted'); assert.equal(db.posts, 1);
  db.gl.find(e => e.documentNumber === 'CINV-1').accountNumber = '9999';
  const clash = await openItems({ bc, wd: {} }, cfg, { apply: true });
  assert.equal(clash.status, 'stopped'); assert.equal(clash.document_number_in_use, 1); assert.equal(db.posts, 1);
  cfg.open_items.kinds[1].source.rows = [inv('SINV-1', 'w1', '70')];
  assert.equal((await openItems({ bc, wd: {} }, cfg, {})).duplicate_documents_across_kinds, 1);
  cfg.open_items.kinds[0].control_account_name = 'Nope';
  assert.equal((await openItems({ bc, wd: {} }, cfg, {})).kinds[0].status, 'no_single_control_account');
});

test('sync: stops at the first step that is not clean, reports failures without their text, and only loads months that have ended', async () => {
  const { sync } = await import('../src/run.js');
  const ran = [];
  const step = (name, status, fail) => [name, async () => { ran.push(name); if (fail) throw new Error('Vendor "Secret Name" rejected: details'); return { status }; }];
  const cfg = { history: { from: '2021-10', to: '2021-10' } };
  const ok = await sync({}, cfg, { steps: [step('a', 'ok'), step('b', 'already_posted')] });
  assert.equal(ok.status, 'ok');
  const stopped = await sync({}, cfg, { steps: [step('a', 'ok'), step('b', 'has_rejects'), step('c', 'ok')] });
  assert.deepEqual([stopped.status, stopped.stopped_at, ran.includes('c')], ['stopped', 'b', false]);
  const failed = await sync({}, cfg, { steps: [step('a', 'ok', true)] });
  assert.equal(failed.steps[0].status, 'failed');
  assert.ok(!JSON.stringify(failed).includes('Secret'));
  const { syncWindow } = await import('../src/run.js');
  const w = (now, sync, from = '2021-10') => syncWindow({ sync, history: { from } }, new Date(now));
  assert.deepEqual(w('2026-12-02T05:00:00Z', { months_back: 3, settle_days: 0 }), { from: '2026-09', to: '2026-11' });
  assert.deepEqual(w('2026-12-02T05:00:00Z', { months_back: 3, settle_days: 10 }), { from: '2026-08', to: '2026-10' });
  assert.deepEqual(w('2026-02-15T00:00:00Z', { months_back: 3, settle_days: 10 }), { from: '2025-11', to: '2026-01' });
  assert.deepEqual(w('2027-01-01T00:00:00Z', { months_back: 0, settle_days: 0 }, '2026-11'), { from: '2026-12', to: '2026-12' });
  assert.equal(failed.steps[0].http_status, null);
});

test('ledger map: one shape shared with the Finance export, applied to accounts and dimensions, and refused when it would merge accounts', async () => {
  const { validateLedgerMap, mapAccount, mapDimension, loadLedgerMap } = await import('../src/ledgermap.js');
  const { loadConfig } = await import('../src/run.js');
  const { readFileSync } = await import('node:fs');
  // Both files validate with the same rules: migrate's own map and the Finance app's Business Central example.
  const finance = JSON.parse(readFileSync(new URL('../../blueprint/finance/ledger_target/business_central.json', import.meta.url), 'utf8'));
  assert.deepEqual(validateLedgerMap(finance), []);
  const cfg = loadConfig();
  assert.deepEqual(validateLedgerMap(cfg.ledger_map), []);
  // Every dimension the pipeline loads or posts is named by type and has a Business Central code in the map.
  const types = [...cfg.setup.dimensions.map(d => d.type), ...cfg.history.fields.filter(f => f.dst.startsWith('dim:')).map(f => f.dst.slice(4))];
  assert.ok(types.length >= 2 && types.every(t => /^[A-Z0-9_]+$/.test(mapDimension(cfg.ledger_map, t))));
  assert.equal(mapAccount(cfg.ledger_map, '2000'), '2000');
  assert.equal(mapAccount(finance, '2000'), '22100');
  assert.throws(() => mapAccount(finance, '9999'), /no Business Central account/);
  assert.throws(() => mapDimension(finance, 'region'), /region/);
  const merge = { account_map: { _default: 'same_code', 1200: '13100' }, dimension_map: {} };
  assert.throws(() => mapAccount(merge, '13100'), /same code as a mapped target/);
  assert.equal(mapAccount(undefined, '2000'), '2000');
  assert.match(validateLedgerMap({ account_map: { 1: '100', 2: '100' }, dimension_map: { a: 'bad code!' } }).join('|'), /both map to 100.*not a Business Central code/);
  assert.throws(() => loadLedgerMap(new URL('../config/pipeline.json', import.meta.url)), /not valid/);
  assert.equal(mapAccount({ account_map: { 2000: '2100' }, dimension_map: {} }, 2000), '2100');
  assert.match(validateLedgerMap({ account_map: { _x: '100', abc: '200' }, dimension_map: {} }).join('|'), /underscore.*not an account code the pipeline produces/);
});

test('employee status: a missing active flag rejects the row instead of terminating the person', () => {
  const spec = { dst: 'status', ops: [['employee_status', 'activeStatus', 'onLeave']] };
  const one = row => transformRow({ fields: [{ dst: 'number', src: 'id' }, spec], target: { key: 'number' } }, { id: '1', ...row });
  assert.equal(one({ activeStatus: true, onLeave: false }).payload.status, 'Active');
  assert.equal(one({ activeStatus: true, onLeave: true }).payload.status, 'Inactive');
  assert.equal(one({ activeStatus: false }).payload.status, 'Terminated');
  assert.equal(one({}).reject.code, 'required');
});

test('data dictionary: every loaded field has a row, and dropped or renamed blueprint columns do not count', async () => {
  const { build, stagingColumns } = await import('../tools/dictionary.mjs');
  const { problems, rows } = build();
  assert.deepEqual(problems, []);
  assert.ok(rows.length > 30);
  const cols = stagingColumns({ core: [
    'create table a (\n  id uuid primary key, -- note );\n  name text\n);\ncreate table b  (id uuid);\nalter table a\n  add column x int,\n  add column y text;',
    'alter table a drop column name;\nalter table a rename column x to z;\ndrop table b;' ] });
  assert.deepEqual([...cols].sort(), ['core.a.id', 'core.a.y', 'core.a.z']);
});

test('in Actions the full result is sealed and only statuses, codes, dates and counts are printed', async () => {
  const { emit, emitError } = await import('../cli.mjs');
  const { mkdtempSync, readFileSync: rf } = await import('node:fs');
  const dir = mkdtempSync('/tmp/mg-seal-');
  const r = { status: 'ok', mode: 'dry_run', accounts: [{ name: 'Cash', number: '1000' }], periods: [{ period: '2021-10', lines: 12, debit: 1234.5, status: 'pass' }],
    open_total: 99, to_create: { accounts: 3 }, package: { import_status: 'Completed', import_error: 'Customer ACME missing' }, note: 'ACME Ltd', 'ACME Ltd': 1 };
  const shown = emit(r, { MIGRATE_SEAL_DIR: dir });
  assert.deepEqual(shown, { status: 'ok', mode: 'dry_run', accounts: { rows: '1-9' }, periods: { rows: '1-9' }, to_create: { accounts: '1-9' }, package: {}, key_7: '1-9', sealed: true });
  assert.ok(!JSON.stringify(shown).includes('ACME') && !JSON.stringify(shown).includes('1234'));
  assert.deepEqual(JSON.parse(rf(`${dir}/result.json`, 'utf8')), r);
  assert.equal(emit(r, {}), r);
  const e = Object.assign(new Error('BC POST 400: company "ACME" not found'), { status: 400, code: 'BadRequest' });
  assert.equal(emitError(e, { MIGRATE_SEAL_DIR: dir }), 'failed: http_status=400 code=BadRequest (message sealed)');
  assert.match(rf(`${dir}/result.json`, 'utf8'), /ACME/);
  assert.match(emitError(e, {}), /ACME/);
});

test('people scope: worker fields outside the allow list or in an excluded class stop the config, and a real load needs a sign-off for exactly this scope', async () => {
  const { loadScope, loadRegister, scopeProblems, signedOff, scopeHash } = await import('../src/peoplescope.js');
  const { loadConfig, masters } = await import('../src/run.js');
  const cfg = loadConfig(), committed = loadScope(), scope = { ...committed, sign_off: null }, register = loadRegister();
  // A sign-off in the committed file must be for the scope as it now stands.
  if (committed.sign_off) assert.equal(signedOff(committed), true);
  assert.deepEqual(scopeProblems(cfg, scope, register), []);
  const seeded = (dst, src, col) => { const c = structuredClone(cfg), s = structuredClone(scope); const e = c.entities.find(x => x.id === 'employee'); e.fields.push({ dst, src }); if (col) { s.entities.employee.fields[dst] = col; s.entities.employee.workday_fields.push(src); } return scopeProblems(c, s, register); };
  assert.match(seeded('birthDate', 'dateOfBirth').join(' '), /field birthDate is not on the people scope allow list.*Workday field dateOfBirth/);
  assert.match(seeded('birthDate', 'dateOfBirth', 'core.person_sensitive.date_of_birth').join(' '), /excluded/);
  assert.match(seeded('socialSecurityNumber', 'nationalID', 'core.person_identity.id_value').join(' '), /class gov_id, which is excluded/);
  assert.match(seeded('salary', 'totalBasePay', 'core.made_up.salary').join(' '), /no sensitivity class \(treated as excluded\)/);
  const hidden = structuredClone(cfg); hidden.entities.find(x => x.id === 'employee').source.query = hidden.entities.find(x => x.id === 'employee').source.query.replace('SELECT ', 'SELECT dateOfBirth, ');
  assert.match(scopeProblems(hidden, scope, register).join(' '), /Workday field dateOfBirth is not on the people scope allow list/);
  assert.equal(signedOff(scope), false);
  const ok = { by: 'HR owner', date: '2026-12-02', record: 'decision 1', scope: scopeHash(scope) };
  assert.equal(signedOff({ ...scope, sign_off: ok }), true);
  assert.equal(signedOff({ ...scope, sign_off: { ...ok, date: '2026-99-99' } }), false);
  assert.equal(signedOff({ ...scope, sign_off: { ...ok, record: '' } }), false);
  // Switching detection off voids the sign-off, and an employee entity sent to another target is still a person entity.
  assert.equal(signedOff({ ...scope, person_resources: [], sign_off: ok }), false);
  const elsewhere = structuredClone(cfg); const moved = elsewhere.entities.find(x => x.id === 'employee'); moved.id = 'contact_copy'; moved.target.resource = 'contacts';
  assert.match(scopeProblems(elsewhere, { ...scope, person_resources: [] }, register).join(' '), /contact_copy moves worker data but is not in the people scope/);
  const nested = structuredClone(cfg); nested.entities.find(x => x.id === 'employee').fields[1].src = 'employeeID.dateOfBirth';
  assert.match(scopeProblems(nested, scope, register).join(' '), /reads a nested value/);
  const noScope = await masters({ bc: { useCompany: async () => {} }, wd: null }, { ...cfg, people_scope: undefined }, { entities: ['employee'], apply: true });
  assert.equal(noScope.reason, 'people_scope_not_loaded');
  const widened = structuredClone(scope); widened.sign_off = ok; widened.entities.employee.fields.birthDate = 'core.person.legal_name';
  assert.equal(signedOff(widened), false);
  const r = await masters({ bc: { useCompany: async () => {} }, wd: null }, { ...cfg, people_scope: scope }, { entities: ['employee'], apply: true });
  assert.deepEqual([r.status, r.reason, r.stopped_at], ['stopped', 'people_scope_not_signed_off', 'employee']);
});

test('staging path: workers go through the blueprint tables and the target maps only from staged columns', async () => {
  const { masters, loadConfig } = await import('../src/run.js');
  const { STAGERS, READERS, stageSql, stableId } = await import('../src/stage.js');
  const people = [
    { employeeID: '21001', legalName_FirstName: 'Ada', legalName_LastName: "O'Neil", email_PrimaryWork: 'ada@demo.invalid', businessTitle: 'Clerk', hireDate: '2020-01-05', activeStatus: true, onLeave: false },
    { employeeID: '21002', legalName_FirstName: 'Bo', legalName_LastName: 'Lin', hireDate: '2019-02-02', terminationDate1: '2024-03-01', activeStatus: false },
    { employeeID: '21003', legalName_FirstName: 'Cy', legalName_LastName: 'Ng', activeStatus: true, onLeave: true },
    { employeeID: '21003', legalName_FirstName: 'Cy', legalName_LastName: 'Ng', activeStatus: true },
    { employeeID: '21004', legalName_LastName: 'NoFlag' },
  ];
  const staged = STAGERS.employee(people);
  assert.deepEqual(staged.rejects, { duplicate_employee_id: 1, no_active_flag: 1 });
  // INT-042 (core 0060): the profile title is staged now, not listed as something the blueprint cannot hold.
  assert.deepEqual(staged.cannot_map, []);
  assert.deepEqual(staged.tables.employment.map(e => e.business_title), ['Clerk', null, null]);
  assert.equal(STAGERS.employee([{ employeeID: '21020', legalName_LastName: 'Long', activeStatus: true, businessTitle: 'é'.repeat(300) }]).tables.employment[0].business_title.length, 255);
  assert.equal(staged.tables.person[0].id, stableId('person', '21001'));
  assert.deepEqual(STAGERS.employee(structuredClone(people)), staged);
  assert.match(stageSql(staged.tables), /'Ada O''Neil'/);
  assert.deepEqual(staged.tables.employment.map(e => e.status), ['active', 'terminated', 'on_leave']);
  // The same hand-over the real path does through Postgres and the staging writer, without the database.
  const stage = (e, rows, opt) => { const s = STAGERS[e.id](rows, opt); return { rows: READERS[e.id]({ 'core.person': s.tables.person, 'core.employment': s.tables.employment.map(x => ({ ...x, hire_date: x.hire_date, termination_date: x.termination_date })) }), info: { run_id: opt.runId, tables: {}, stage_rejects: s.rejects, cannot_map: s.cannot_map } }; };
  const cfg = loadConfig(); const employee = { ...cfg.entities.find(x => x.id === 'employee'), source: { kind: 'inline', rows: people.slice(0, 3) } };
  const fake = fakeBc(); const bc = client(fake); bc.useCompany = async () => {};
  const direct = await masters({ bc, wd: {} }, { ...cfg, entities: [employee] }, {});
  const viaStaging = await masters({ bc, wd: {} }, { ...cfg, entities: [employee] }, { via: 'staging', stage });
  assert.deepEqual(viaStaging.steps[0].counts, direct.steps[0].counts);
  assert.deepEqual(viaStaging.steps[0].staging.cannot_map, []);
  // A row the stager refuses stops a real load, as a rejected row does on the direct route.
  const bad = [{ ...people[0] }, { employeeID: '21009', legalName_LastName: 'Day', activeStatus: true, hireDate: '05/01/2020' }, { employeeID: '21010', legalName_LastName: 'Twin', activeStatus: true, email_PrimaryWork: 'ADA@demo.invalid' }, { employeeID: '21011', legalName_LastName: 'Feb', activeStatus: true, hireDate: '2020-02-30' }];
  assert.deepEqual(STAGERS.employee(bad).rejects, { bad_date: 2, work_email_already_used: 1 });
  // A date with anything after it is bad, not cut short.
  assert.deepEqual(STAGERS.employee([{ employeeID: '21012', legalName_LastName: 'Tail', activeStatus: true, hireDate: "2020-01-05'; x" }, { employeeID: '21013', legalName_LastName: 'Tail', activeStatus: true, hireDate: '9999-12-31xyz' }]).rejects, { bad_date: 2 });
  // A mistyped route stops; it does not quietly take the direct route.
  await assert.rejects(masters({ bc, wd: {} }, { ...cfg, entities: [employee] }, { via: 'Staging', apply: true }), e => e.code === 'unknown_route');
  const before = fake.db.employees.length;
  const stopped = await masters({ bc, wd: {} }, { ...cfg, people_scope: { ...cfg.people_scope }, entities: [{ ...employee, source: { kind: 'inline', rows: bad } }] }, { via: 'staging', stage, apply: true });
  assert.deepEqual([stopped.status, stopped.stopped_at, fake.db.employees.length], ['stopped', 'employee', before]);
  assert.equal(stopped.steps[0].rejects.staging_bad_date, 2);
  const { scopeProblems, loadRegister } = await import('../src/peoplescope.js');
  const widened = structuredClone(cfg); widened.entities.find(x => x.id === 'employee').staging_fields.push({ dst: 'birthDate', src: 'date_of_birth' });
  assert.match(scopeProblems(widened, cfg.people_scope, loadRegister(), { employee: ['employeeID', 'dateOfBirth'] }).join(' '), /staged field birthDate is not on the people scope allow list.*Workday field dateOfBirth/);
  const noPath = await masters({ bc, wd: {} }, { ...cfg, entities: [{ ...cfg.entities.find(x => x.id === 'vendor'), id: 'not_staged', staging_fields: undefined, source: { kind: 'inline', rows: [] } }] }, { via: 'staging', stage });
  assert.equal(noPath.reason, 'entity_has_no_staging_path');
});

test('staging path: currencies, customers and suppliers go through the blueprint tables', async () => {
  const { masters, loadConfig } = await import('../src/run.js');
  const { STAGERS, READERS, STAGED_TABLES, stageSql, stableId } = await import('../src/stage.js');
  const cfg = loadConfig();
  // Every master entity now has a stager, a reader, staged tables and a staged mapping.
  for (const e of cfg.entities) assert.ok(STAGERS[e.id] && READERS[e.id] && STAGED_TABLES[e.id] && e.staging_fields, e.id);
  const money = [{ id: 'usd', descriptor: 'US Dollar' }, { id: 'USD', descriptor: 'Again' }, { id: 'EURO', descriptor: 'Euro' }, { id: 'GBP' }, { descriptor: 'No code' }];
  const cur = STAGERS.currency(money);
  assert.deepEqual(cur.tables.currency, [{ code: 'USD', name: 'US Dollar' }]);
  assert.deepEqual(cur.rejects, { duplicate_currency_code: 1, not_an_iso_currency_code: 1, no_currency_name: 1, no_currency_code: 1 });
  const custs = [{ id: 'C-1', customer: { descriptor: "Dunn's  Supplies" } }, { id: 'C-1', customer: { descriptor: 'Twice' } }, { id: 'C-2' }, { customer: { descriptor: 'No id' } }];
  const cu = STAGERS.customer(custs);
  assert.deepEqual(cu.rejects, { duplicate_party_id: 1, no_party_name: 1, no_party_id: 1 });
  // The same row twice is one party, not a conflict (as on the direct route).
  assert.deepEqual(STAGERS.customer([custs[0], structuredClone(custs[0])]), STAGERS.customer([custs[0]]));
  assert.deepEqual([cu.tables.external_ref[0].internal_id, cu.tables.party[0].created_at], [cu.tables.party[0].id, '1970-01-01T00:00:00Z']);
  assert.match(stageSql(cur.tables), /insert into "currency" \("code", "name"\) values \('USD', 'US Dollar'\);/);
  assert.deepEqual(cu.tables.party.map(p => [p.id, p.party_number, p.name, p.roles]), [[stableId('party:customer', 'C-1'), 'C-1', "Dunn's Supplies", '{customer}']]);
  assert.deepEqual(STAGERS.customer(structuredClone(custs)), cu);
  assert.match(stageSql(cu.tables), /'Dunn''s Supplies', '\{customer\}', '\[1970-01-01,\)'/);
  // One supplier is one party, whichever of the two supplier sources it was seen in.
  const v = STAGERS.vendor([{ supplierID: 'S-1', supplierName: 'Acme' }]), vl = STAGERS.vendor_ledger([{ id: 'S-1', supplier: { descriptor: 'Acme' } }]);
  assert.deepEqual(vl.tables, v.tables);
  // A reader takes only its own role, from the JSON text the writer returns or from a list.
  assert.deepEqual(READERS.vendor({ 'core.party': [{ party_number: 'A', name: 'a', roles: '["supplier"]' }, { party_number: 'B', name: 'b', roles: '["customer"]' }, { party_number: 'C', name: 'c', roles: ['supplier', 'customer'] }] }).map(p => p.party_number), ['A', 'C']);
  // The hand-over without the database: the writer returns roles as JSON text.
  const stage = (e, rows, opt) => { const s = STAGERS[e.id](rows); return { rows: READERS[e.id]({ 'core.currency': s.tables.currency, 'core.party': (s.tables.party || []).map(p => ({ ...p, roles: JSON.stringify(p.roles.slice(1, -1).split(',')) })) }), source_rows: rows.length, info: { run_id: opt.runId, tables: {}, stage_rejects: s.rejects, cannot_map: s.cannot_map } }; };
  const inline = (id, rows) => ({ ...cfg.entities.find(x => x.id === id), source: { kind: 'inline', rows } });
  const good = [inline('currency', [money[0]]), inline('customer', [custs[0]]), inline('vendor', [{ supplierID: 'S-1', supplierName: 'Acme' }]), inline('vendor_ledger', [{ id: 'S-1', supplier: { descriptor: 'Renamed' } }, { id: 'S-9', supplier: { descriptor: 'Ledger only' } }])];
  const a = fakeBc(), b = fakeBc(); const bcA = client(a), bcB = client(b); bcA.useCompany = bcB.useCompany = async () => {};
  const direct = await masters({ bc: bcA, wd: {} }, { ...cfg, entities: good }, { apply: true });
  const staged = await masters({ bc: bcB, wd: {} }, { ...cfg, entities: good }, { via: 'staging', stage, apply: true });
  assert.equal(staged.status, 'ok');
  assert.deepEqual(staged.steps.map(s => s.counts), direct.steps.map(s => s.counts));
  // Both routes leave the target holding the same records; an existing vendor keeps its name.
  const held = db => [db.currencies, db.customers, db.vendors].map(t => t.map(r => [r.code || r.number, r.displayName]).sort());
  assert.deepEqual(held(b.db), held(a.db));
  assert.deepEqual(held(b.db)[2], [['S-1', 'Acme'], ['S-9', 'Ledger only']]);
  // A refused row stops a real load on the staged route.
  const c = fakeBc(); const bcC = client(c); bcC.useCompany = async () => {};
  const stopped = await masters({ bc: bcC, wd: {} }, { ...cfg, entities: [inline('customer', custs)] }, { via: 'staging', stage, apply: true });
  assert.deepEqual([stopped.status, stopped.stopped_at, c.db.customers.length, stopped.steps[0].rejects.staging_no_party_name], ['stopped', 'customer', 0, 1]);
});

test('staging path: a period of journals goes through the blueprint ledger and comes back as the same ledger lines', async () => {
  const { periodLines, history, loadConfig } = await import('../src/run.js');
  const { stageJournals, readJournals, stageSql, stableId } = await import('../src/stage.js');
  const cfg = loadConfig(); cfg.params = { company: 'c1', posted_status: 's1' };
  const row = (id, j, date, acct, dr, cr, memo) => ({ workdayID: id, journal: { id: j, descriptor: 'J' }, accountingDate: date, cf_RPTLRVJournalLineLedgerAccountID: acct, lineMemo: memo,
    ledgerBudgetDebitAmount: { value: String(dr), currency: 'USD' }, ledgerBudgetCreditAmount: String(cr), cf_RPTLRVJournalLineCostCenterRefID: acct === '6000' ? '34000' : undefined });
  const rows = [row('l3', 'jb', '2021-10-05', '6000', 10.1, 0, 'pay'), row('l4', 'jb', '2021-10-05', '2000', 0, 10.1), row('l5', 'jb', '2021-10-05', '2000', 0, 0), row('l1', 'ja', '2021-10-09', '6000', 5, 0), row('l2', 'ja', '2021-10-09', '2000', 0, 5)];
  const wd = { wql: async () => rows };
  const chart = [{ number: '6000', displayName: 'Salaries', type: 'Expense' }, { number: '2000', displayName: "Payables 'AP'", type: 'Liability' }, { number: '9000', displayName: 'Odd', type: 'Statistical' }];
  // The hand-over without the database: the staged tables in the shape the staging run returns them.
  const stage = (payloads, opt) => { const s = stageJournals(payloads, opt); return { lines: Object.keys(s.rejects).length ? [] : readJournals({ 'finance.journal': s.tables.journal, 'finance.journal_line': s.tables.journal_line.map(l => ({ ...l, debit: `${l.debit}00`, credit: `${l.credit}00` })), 'finance.ledger_account': s.tables.ledger_account, 'core.external_ref': s.tables.external_ref }), info: { stage_rejects: s.rejects, cannot_map: s.cannot_map, left_out: s.left_out, tables: {} } }; };
  const staging = { stage, chart, currency: 'USD', yearStartMonth: 1, runId: 't' };
  const direct = await periodLines(wd, cfg, '2021-10');
  const staged = await periodLines(wd, cfg, '2021-10', {}, staging);
  assert.equal(staged.rejects.length, 0);
  // Same accounts, dates, document numbers, dimensions and amounts; the memo has no blueprint column and is reported.
  const shape = ls => shapeLines(ls, { grain: 'journal', period: '2021-10' }).map(l => [l.documentNumber, l.externalDocumentNumber, l.postingDate, l.account, l.amountCents, l.dimensions]);
  assert.deepEqual(shape(staged.lines), shape(direct.lines));
  assert.equal(shape(staged.lines).length, 4);
  assert.deepEqual(staged.staged.cannot_map.map(c => [c.source_field, c.rows]), [['lineMemo', 1]]);
  assert.deepEqual(staged.staged.left_out, { zero_amount_lines: 1 });
  // What is staged: stable ids, one debit or credit per line, the source key kept, nothing dated by the clock.
  const payloads = rows.map(r => ({ _line: r.workdayID, account: r.cf_RPTLRVJournalLineLedgerAccountID, postingDate: r.accountingDate, journalKey: r.journal.id, amount: Number(r.ledgerBudgetDebitAmount.value) - Number(r.ledgerBudgetCreditAmount), 'dim:cost_center': r.cf_RPTLRVJournalLineCostCenterRefID }));
  const s = stageJournals(payloads, { chart, period: '2021-10', currency: 'usd' });
  assert.deepEqual(stageJournals(structuredClone(payloads).reverse(), { chart, period: '2021-10', currency: 'usd' }).tables.journal, s.tables.journal);
  assert.deepEqual(s.tables.journal.map(j => [j.id, j.accounting_date, j.posted_at]), [[stableId('journal', 'ja'), '2021-10-09', '1970-01-01T00:00:00Z'], [stableId('journal', 'jb'), '2021-10-05', '1970-01-01T00:00:00Z']]);
  assert.deepEqual(s.tables.journal_line.find(l => l.id === stableId('journal_line', 'l3')), { id: stableId('journal_line', 'l3'), journal_id: stableId('journal', 'jb'), ledger_account_id: stableId('ledger_account', '6000'), debit: '10.10', credit: '0.00', currency: 'USD', base_amount: '10.10', dimensions: '{"cost_center":"34000"}' });
  assert.deepEqual(s.tables.fiscal_period.map(p => [p.year, p.period, p.starts_on, p.ends_on]), [[2021, 10, '2021-10-01', '2021-10-31']]);
  assert.deepEqual(s.tables.ledger_account.map(a => [a.code, a.account_type]), [['6000', 'expense'], ['2000', 'liability']]);
  const sql = stageSql(s.tables);
  assert.ok(sql.indexOf('insert into "ledger_account"') < sql.indexOf('insert into "journal"') && sql.indexOf('insert into "journal"') < sql.indexOf('insert into "journal_line"'));
  assert.match(sql, /'Payables ''AP'''/);
  // What the ledger would refuse is refused before the build, one count per journal.
  const j = (key, ls) => ls.map(([id, account, postingDate, amount]) => ({ _line: id, account, postingDate, journalKey: key, amount }));
  const bad = [...j('unbal', [['a1', '6000', '2021-10-01', 5], ['a2', '2000', '2021-10-01', -4]]), ...j('nochart', [['b1', '7777', '2021-10-01', 5], ['b2', '2000', '2021-10-01', -5]]),
    ...j('type', [['c1', '9000', '2021-10-01', 5], ['c2', '2000', '2021-10-01', -5]]), ...j('late', [['d1', '6000', '2021-11-01', 5], ['d2', '2000', '2021-11-01', -5]]),
    ...j('twodates', [['e1', '6000', '2021-10-01', 5], ['e2', '2000', '2021-10-02', -5]]), ...j('baddate', [['f1', '6000', '2021-10-01x', 5], ['f2', '2000', '2021-10-01x', -5]]),
    ...j('dupline', [['g1', '6000', '2021-10-01', 5], ['g1', '2000', '2021-10-01', -5]]), ...j('fine', [['h1', '6000', '2021-10-01', 5], ['h2', '2000', '2021-10-01', -5]])];
  const refused = stageJournals(bad, { chart, period: '2021-10', currency: 'USD' });
  assert.deepEqual(refused.rejects, { bad_date: 1, duplicate_line_id: 1, date_outside_period: 1, account_not_in_chart: 1, journal_with_two_dates: 1, unknown_account_type: 1, journal_not_balanced: 1 });
  assert.equal(refused.tables.journal.length, 1);
  assert.deepEqual(stageJournals(payloads, { chart, period: '2021-10', currency: '' }).rejects, { no_base_currency: 1 });
  // A refused journal stops the period on the staged route, with only a code in the report.
  const stopped = await periodLines({ wql: async () => [row('x1', 'jx', '2021-10-05', '6000', 3, 0), row('x2', 'jx', '2021-10-05', '2000', 0, 2)] }, cfg, '2021-10', {}, staging);
  assert.deepEqual([stopped.lines.length, stopped.rejects.map(r => r.code)], [0, ['staging_journal_not_balanced']]);
  await assert.rejects(history({ bc: { useCompany: async () => {} }, wd }, cfg, { via: 'stagin' }), e => e.code === 'unknown_route');
});

test('staging path: history numbers documents as the direct route does and never posts a period with a refused journal', async () => {
  const { periodLines, history, loadConfig } = await import('../src/run.js');
  const { stageJournals, readJournals } = await import('../src/stage.js');
  const cfg = loadConfig(); cfg.params = { company: 'c1', posted_status: 's1' }; cfg.history.control = undefined;
  const row = (id, j, date, acct, dr, cr) => ({ workdayID: id, journal: { id: j, descriptor: 'J' }, accountingDate: date, cf_RPTLRVJournalLineLedgerAccountID: acct,
    ledgerBudgetDebitAmount: String(dr), ledgerBudgetCreditAmount: String(cr), cf_RPTLRVJournalLineCostCenterRefID: acct === '6000' ? 'a\tb' : undefined });
  const longKey = 'journal-key-that-is-longer-than-twenty-characters';
  // The first journal has only zero lines: it is left out of staging but still takes the first document number.
  const good = [row('z1', 'j0', '2021-10-01', '6000', 0, 0), row('z2', 'j0', '2021-10-01', '2000', 0, 0), row('l1', longKey, '2021-10-05', '6000', 10.1, 0), row('l2', longKey, '2021-10-05', '2000', 0, 10.1), row('l3', 'jc', '2021-10-09', '6000', 5, 0), row('l4', 'jc', '2021-10-09', '2000', 0, 5)];
  const chartRows = [{ identifier: '6000', accountName: 'Salaries', ledgerAccountType: { descriptor: 'Expense' } }, { identifier: '2000', accountName: 'Payables', ledgerAccountType: { descriptor: 'Liability' } }];
  let rows = good, built = 0;
  const wd = { wql: async q => (/FROM ledgerAccounts/.test(q) ? chartRows : rows) };
  const stage = (payloads, opt) => { built++; const s = stageJournals(payloads, opt); return { lines: Object.keys(s.rejects).length ? [] : readJournals({ 'finance.journal': s.tables.journal, 'finance.journal_line': s.tables.journal_line, 'finance.ledger_account': s.tables.ledger_account, 'core.external_ref': s.tables.external_ref }), info: { stage_rejects: s.rejects, cannot_map: s.cannot_map, left_out: s.left_out, tables: {} } }; };
  const chart = chartRows.map(a => ({ number: a.identifier, displayName: a.accountName, type: a.ledgerAccountType.descriptor }));
  const shape = ls => shapeLines(ls, { grain: 'journal', period: '2021-10' }).map(l => [l.documentNumber, l.externalDocumentNumber, l.postingDate, l.account, l.amountCents, l.dimensions]);
  const direct = await periodLines(wd, cfg, '2021-10');
  const staged = await periodLines(wd, cfg, '2021-10', {}, { stage, chart, currency: 'USD', runId: 't' });
  assert.deepEqual(shape(staged.lines), shape(direct.lines));
  assert.deepEqual([...new Set(staged.lines.map(l => l.documentNumber))], ['WD-202110-00002', 'WD-202110-00003']);
  // Without per-period numbering the staged document number is still the direct route's code for the key.
  const plain = { ...cfg, history: { ...cfg.history, doc_sequence: false } };
  assert.deepEqual(shape((await periodLines(wd, plain, '2021-10', {}, { stage, chart, currency: 'USD', runId: 't' })).lines), shape((await periodLines(wd, plain, '2021-10')).lines));
  // The whole command: a dry run plans the period, a real run posts it once, both through the stage step.
  const fake = fakeBc(); const bc = client(fake); bc.useCompany = async () => {};
  fake.db.accounts = [{ number: '6000' }, { number: '2000' }]; fake.db.dimensions = [{ id: 'dim-1', code: 'COSTCENTER' }];
  built = 0;
  // INT-024: a real load needs the verified independent control; without one nothing is written.
  const noControl = await history({ bc, wd }, cfg, { from: '2021-10', to: '2021-10', via: 'staging', stage, apply: true });
  assert.deepEqual([noControl.status, noControl.reason, fake.writes().length], ['stopped', 'no_verified_control', 0]);
  cfg.history.control = { verified: true, source: { kind: 'inline', rows: [{ account: '6000', debit: '15.10', credit: '0' }, { account: '2000', debit: '0', credit: '15.10' }] },
    fields: [{ dst: 'account', src: 'account' }, { dst: 'debit', src: 'debit' }, { dst: 'credit', src: 'credit' }] };
  const dry = await history({ bc, wd }, cfg, { from: '2021-10', to: '2021-10', via: 'staging', stage });
  assert.deepEqual([dry.via, dry.status, dry.periods[0].status, dry.periods[0].staging.left_out.zero_amount_lines, built, fake.writes().length], ['staging', 'ok', 'would_post', 2, 1, 0]);
  const done = await history({ bc, wd }, cfg, { from: '2021-10', to: '2021-10', via: 'staging', stage, apply: true });
  assert.deepEqual([done.status, done.periods[0].status, fake.db.generalLedgerEntries.length], ['ok', 'posted', 4]);
  // A journal the ledger would refuse stops the period: nothing more is written.
  const other = fakeBc(); const bc2 = client(other); bc2.useCompany = async () => {}; other.db.accounts = fake.db.accounts; other.db.dimensions = fake.db.dimensions;
  rows = [...good, row('x1', 'jx', '2021-10-20', '6000', 3, 0), row('x2', 'jx', '2021-10-20', '2000', 0, 2)];
  const stopped = await history({ bc: bc2, wd }, cfg, { from: '2021-10', to: '2021-10', via: 'staging', stage, apply: true });
  assert.deepEqual([stopped.status, stopped.stopped_at, stopped.periods[0].rejects, other.writes().length], ['stopped', '2021-10', { staging_journal_not_balanced: 1 }, 0]);
  // A chart row that cannot be read stops before any period.
  const noChart = await history({ bc: bc2, wd: { wql: async q => (/FROM ledgerAccounts/.test(q) ? [{ accountName: 'No id' }] : rows) } }, cfg, { from: '2021-10', to: '2021-10', via: 'staging', stage, apply: true });
  assert.deepEqual([noChart.status, noChart.stopped_at, other.writes().length], ['stopped', 'chart_of_accounts', 0]);
});

test('staging path: open items go through the blueprint document table and post the same lines', async () => {
  const { openItems } = await import('../src/openitems.js');
  const { stageOpenItems, readOpenItems, stageSql, stableId } = await import('../src/stage.js');
  const inv = (n, wid, open, signed) => ({ n, p: { id: wid, descriptor: "O'Payee" }, d: '2026-03-31', open: { value: open }, s: signed });
  const kind = (id, type, sign, resource, account, rows) => ({ id, account_type: type, sign, bc_resource: resource, control_account_name: account,
    group_table: { id: 93, name: 'Vendor Posting Group', account_field: 'Payables Account' }, party_table: { id: 23, name: 'Vendor', group_field: 'Vendor Posting Group' },
    parties: { source: { kind: 'inline', rows: [{ wid: 'w1', no: 'P-1' }] }, id: 'wid', number: 'no' }, source: { kind: 'inline', rows },
    fields: { party: 'p.id', party_name: 'p.descriptor', document: 'n', date: 'd', amount: 'open', signed_amount: 's' } });
  const make = () => ({ history: { base_currency: 'USD' }, setup: { accounts: { source: { kind: 'inline', rows: [{ identifier: '2000', accountName: 'Accounts Payable' }, { identifier: '1200', accountName: 'Receivable' }] } } },
    open_items: { package_code: 'WDOPEN', posting_group: 'WD', journal_code: 'WDOPEN', kinds: [
      kind('payables', 'Vendor', -1, 'vendors', 'Accounts Payable', [inv('SINV-1', 'w1', '100', '100'), inv('SINV-2', 'w9', '50.5', '-50.5')]),
      kind('receivables', 'Customer', 1, 'customers', 'Receivable', [inv('CINV-1', 'w1', '70', '70')])] } });
  const fakeTarget = () => { const db = { vendors: [{ number: 'P-1' }], customers: [{ number: 'P-1' }], gl: [], lines: [], posted: [], writes: 0 };
    return { db, bc: { sleep: async () => {}, useCompany: async () => {}, co: () => 'x', request: async () => { db.writes++; return {}; }, remove: async () => { db.writes++; },
      list: async (r, o = {}) => r === 'vendors' ? db.vendors : r === 'customers' ? db.customers : r === 'generalLedgerEntries' ? db.gl.filter(e => o.filter.includes(`'${e.documentNumber}'`))
        : r === 'configurationPackages' ? [{ importStatus: 'Completed', applyStatus: 'Completed', numberOfErrors: 0, numberOfTables: 4 }] : db.lines,
      findByKey: async () => ({ id: 'j1' }), create: async (r, body) => { db.writes++; if (db[r]) db[r].push(body); return { id: 'p1', ...body }; },
      batch: async ops => { for (const op of ops) { db.writes++; if (op.method === 'POST') db.lines.push(op.body); } return ops.map(() => ({})); },
      action: async (_r, _id, name) => { db.writes++; if (name !== 'post') return; db.posted.push(...db.lines);
        for (const l of db.lines) for (const amt of [l.amount, -l.amount]) db.gl.push({ documentNumber: l.documentNumber, accountNumber: l.balancingAccountNumber, debitAmount: amt > 0 ? amt : 0, creditAmount: amt < 0 ? -amt : 0 });
        db.lines = []; } } }; };
  // The hand-over without the database: staged tables in the shape the staging run returns them.
  let staged = 0;
  const stage = (k, lines, opt) => { staged++; const s = stageOpenItems(k, lines, opt); return { lines: Object.keys(s.rejects).length ? [] : readOpenItems({ 'finance.document': s.tables.document.map(d => ({ ...d, total: `${d.total}00` })), 'core.party': s.tables.party }, k, opt.control), info: { stage_rejects: s.rejects, cannot_map: s.cannot_map, tables: {} } }; };
  const a = fakeTarget(), b = fakeTarget();
  const direct = await openItems({ bc: a.bc, wd: {} }, make(), { apply: true });
  const dry = await openItems({ bc: b.bc, wd: {} }, make(), { via: 'staging', stage });
  assert.deepEqual([dry.via, dry.status, b.db.writes, staged], ['staging', 'would_post', 0, 2]);
  assert.ok(!JSON.stringify(dry).includes('Payee'));
  const viaStaging = await openItems({ bc: b.bc, wd: {} }, make(), { via: 'staging', stage, apply: true });
  assert.deepEqual([viaStaging.status, viaStaging.posted], [direct.status, direct.posted]);
  // Both routes post the same documents to the same parties for the same amounts (a credit note keeps its sign).
  const posted = db => db.posted.map(l => [l.documentNumber, l.accountType, l.accountNumber, l.amount, l.balancingAccountNumber, l.postingDate]).sort();
  assert.deepEqual(posted(b.db), posted(a.db));
  assert.deepEqual(posted(b.db).map(l => l[3]), [70, -100, 50.5]);
  // What is staged: one document per open item with the open amount, its party by number, stable ids.
  const k = make().open_items.kinds[0];
  const s = stageOpenItems(k, [{ accountNumber: 'P-1', postingDate: '2026-03-31', documentNumber: 'SINV-1', amountCents: -10000 }, { accountNumber: 'P-1', postingDate: '2026-03-31', documentNumber: 'SINV-1', amountCents: -1 },
    { accountNumber: 'P-1', postingDate: '31/03/2026', documentNumber: 'SINV-3', amountCents: -1 }, { accountNumber: 'P-1', postingDate: '2026-03-31', documentNumber: 'SINV-4', amountCents: 0 }], { currency: 'usd' });
  assert.deepEqual(s.rejects, { duplicate_document: 1, bad_date: 1, zero_open_amount: 1 });
  assert.deepEqual(s.tables.document, [{ id: stableId('document:supplier_invoice', 'SINV-1'), doc_type: 'supplier_invoice', company_id: stableId('company', 'source'), party_id: stableId('party:supplier', 'P-1'), number: 'SINV-1', doc_date: '2026-03-31', currency: 'USD', total: '-100.00', state: 'posted', created_by_type: 'integration', created_at: '1970-01-01T00:00:00Z' }]);
  assert.deepEqual(s.tables.party.map(p => [p.party_number, p.name, p.roles]), [['P-1', 'P-1', '{supplier}']]);
  assert.ok(stageSql(s.tables).indexOf('insert into "party"') < stageSql(s.tables).indexOf('insert into "document"'));
  assert.deepEqual(stageOpenItems({ account_type: 'Bank' }, [], { currency: 'USD' }).rejects, { unknown_open_item_kind: 1 });
  // A refused item stops before anything is written; a mistyped route stops too.
  const c = fakeTarget();
  const refuse = (kd, lines, opt) => ({ lines: [], info: { stage_rejects: { bad_date: 1 }, cannot_map: [], tables: {} } });
  const stopped = await openItems({ bc: c.bc, wd: {} }, make(), { via: 'staging', stage: refuse, apply: true });
  assert.deepEqual([stopped.status, stopped.kinds[0].status, stopped.kinds[0].rejects, c.db.writes], ['stopped', 'rejected', { staging_bad_date: 1 }, 0]);
  await assert.rejects(openItems({ bc: c.bc, wd: {} }, make(), { via: 'stage' }), e => e.code === 'unknown_route');
});

test('staging path: open items read back from the run must be exactly the items staged', async () => {
  const { openItemsThroughStaging } = await import('../src/run.js');
  const { stageOpenItems } = await import('../src/stage.js');
  const { mkdtempSync, writeFileSync, chmodSync, rmSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const dir = mkdtempSync(`${tmpdir()}/mg-test-`);
  try {
    // A stand-in for the database build: it hands back whatever rows file the test prepared.
    const build = `${dir}/build.sh`; writeFileSync(build, '#!/bin/sh\ncp "$FAKE_ROWS" "$1/rows.json"\n'); chmodSync(build, 0o755);
    const kinds = { v: { id: 'payables', account_type: 'Vendor' }, c: { id: 'receivables', account_type: 'Customer' } };
    const lines = [{ accountNumber: 'P-1', postingDate: '2026-03-31', documentNumber: 'SINV-1', amountCents: -10000 }, { accountNumber: 'P-2', postingDate: '2026-02-28', documentNumber: 'SINV-2', amountCents: 5050 }];
    const rows = (kind, change = t => t) => { const s = stageOpenItems(kind, lines, { currency: 'USD' }); const tables = change({ 'finance.document': structuredClone(s.tables.document), 'core.party': structuredClone(s.tables.party) });
      writeFileSync(`${dir}/rows.json`, JSON.stringify({ run_id: 't', tables, manifest: { 'finance.document': { rows: tables['finance.document'].length, sha256: 'x' } } })); process.env.FAKE_ROWS = `${dir}/rows.json`; };
    const go = kind => openItemsThroughStaging(kind, lines, { currency: 'USD', control: '2000', runId: 't', build });
    rows(kinds.v);
    assert.deepEqual(go(kinds.v).lines.map(l => [l.documentNumber, l.accountType, l.accountNumber, l.postingDate, l.amountCents, l.control]), [['SINV-1', 'Vendor', 'P-1', '2026-03-31', -10000, '2000'], ['SINV-2', 'Vendor', 'P-2', '2026-02-28', 5050, '2000']]);
    rows(kinds.c);
    assert.deepEqual(go(kinds.c).lines.map(l => l.accountType), ['Customer', 'Customer']);
    const refuses = change => { rows(kinds.v, change); assert.throws(() => go(kinds.v), e => e.code === 'staging_readback_mismatch'); };
    // Amounts swapped between two documents keep the count and the total, and are still refused.
    refuses(t => { const [a, b] = t['finance.document']; [a.total, b.total] = [b.total, a.total]; return t; });
    refuses(t => { const [a, b] = t['finance.document']; [a.party_id, b.party_id] = [b.party_id, a.party_id]; return t; });
    refuses(t => { t['finance.document'][0].doc_date = '2026-03-30'; return t; });
    refuses(t => { t['finance.document'].pop(); return t; });
    refuses(t => { t['finance.document'][0].doc_type = 'customer_invoice'; return t; });
    refuses(t => { t['core.party'].pop(); return t; });
    // Refused items are never built: the stand-in build is not even asked.
    process.env.FAKE_ROWS = `${dir}/missing.json`;
    assert.deepEqual(openItemsThroughStaging(kinds.v, [{ ...lines[0], postingDate: '2026-02-30' }], { currency: 'USD', control: '2000', runId: 't', build }).info.stage_rejects, { bad_date: 1 });
  } finally { delete process.env.FAKE_ROWS; rmSync(dir, { recursive: true, force: true }); }
});

test('a second target needs only an adapter of five calls: the same staged rows load into it with the same stops', async () => {
  const { masters, loadConfig } = await import('../src/run.js');
  const { STAGERS, READERS } = await import('../src/stage.js');
  const { TARGET_CALLS, checkAdapter, businessCentral } = await import('../src/adapter.js');
  assert.deepEqual(TARGET_CALLS, ['capabilities', 'inspect', 'plan', 'apply', 'reconcile']);
  assert.throws(() => checkAdapter({ capabilities() {}, plan() {} }), e => e.code === 'adapter_incomplete' && /inspect, apply, reconcile/.test(e.message));
  // A made-up target that keeps records in memory. It maps staged (blueprint) columns itself and knows nothing of Workday.
  const store = { employee: new Map(), customer: new Map() }; const calls = [];
  const key = { employee: r => r.worker_number, customer: r => r.party_number };
  const shape = { employee: r => ({ no: r.worker_number, name: `${r.given} ${r.family}`.trim(), state: r.status }), customer: r => ({ no: r.party_number, name: r.name }) };
  const other = {
    capabilities: () => ({ target: 'memory', entities: { employee: {}, customer: {} }, cannot: [] }),
    inspect: async () => Object.fromEntries(Object.entries(store).map(([k, m]) => [k, { count: m.size }])),
    plan: async (e, rows) => { calls.push(`plan:${e.id}`); const rejects = rows.filter(r => !key[e.id](r)).map(() => ({ code: 'required' }));
      const actions = rows.filter(r => key[e.id](r)).map(r => { const k = key[e.id](r), now = JSON.stringify(shape[e.id](r)), cur = store[e.id].get(k); return { action: !cur ? 'create' : cur === now ? 'skip' : 'update', key: k, body: now }; });
      const counts = { source: rows.length, create: 0, update: 0, skip: 0, reject: rejects.length, in_target: store[e.id].size }; for (const a of actions) counts[a.action]++;
      return { entity: e.id, counts, actions, rejects, hash: String(actions.length) }; },
    apply: async (e, plan) => { calls.push(`apply:${e.id}`); const done = { create: 0, update: 0, failed: [] }; for (const a of plan.actions) if (a.action !== 'skip') { store[e.id].set(a.key, a.body); done[a.action]++; } return done; },
    reconcile: async (e, keys) => { calls.push(`reconcile:${e.id}`); const missing = keys.filter(k => !store[e.id].has(k)); return { status: missing.length ? 'fail' : 'pass', source: keys.length, in_target: store[e.id].size, missing: missing.length }; },
  };
  const stage = (e, rows, opt) => { const s = STAGERS[e.id](rows); return { rows: READERS[e.id]({ 'core.person': s.tables.person, 'core.employment': s.tables.employment, 'core.party': (s.tables.party || []).map(p => ({ ...p, roles: JSON.stringify(p.roles.slice(1, -1).split(',')) })) }), source_rows: rows.length, info: { run_id: opt.runId, tables: {}, stage_rejects: s.rejects, cannot_map: s.cannot_map } }; };
  const { scopeHash, signedOff } = await import('../src/peoplescope.js');
  const base = loadConfig();
  // The sign-off names its recipient: this one is signed for the made-up target, with its own scope id.
  const forMemory = { ...base.people_scope, recipient: 'A made-up target used in tests', target: 'memory' };
  forMemory.sign_off = { by: 'Test owner', date: '2026-01-01', record: 'test', scope: scopeHash(forMemory) };
  assert.equal(signedOff(forMemory), true);
  const cfg = { ...base, people_scope: forMemory };
  const inline = (id, rows) => ({ ...cfg.entities.find(x => x.id === id), source: { kind: 'inline', rows } });
  const people = [{ employeeID: '21001', legalName_FirstName: 'Ada', legalName_LastName: 'Lin', activeStatus: true }, { employeeID: '21002', legalName_LastName: 'Ng', activeStatus: false }];
  const ents = [inline('customer', [{ id: 'C-1', customer: { descriptor: 'Dunn' } }]), inline('employee', people)];
  // No Business Central client at all: the source side and staging do not need one.
  const dry = await masters({ bc: null, wd: {} }, { ...cfg, entities: ents }, { via: 'staging', stage, target: other });
  assert.deepEqual([dry.status, dry.steps.map(s => [s.entity, s.counts.create]), store.employee.size, calls], ['ok', [['customer', 1], ['employee', 2]], 0, ['plan:customer', 'plan:employee']]);
  const done = await masters({ bc: null, wd: {} }, { ...cfg, entities: ents }, { via: 'staging', stage, target: other, apply: true });
  assert.deepEqual([done.status, done.steps.map(s => [s.applied.create, s.reconcile.status]), JSON.parse(store.employee.get('21002'))], ['ok', [[1, 'pass'], [2, 'pass']], { no: '21002', name: 'Ng', state: 'terminated' }]);
  const again = await masters({ bc: null, wd: {} }, { ...cfg, entities: ents }, { via: 'staging', stage, target: other, apply: true });
  assert.deepEqual(again.steps.map(s => [s.counts.create, s.counts.update, s.counts.skip]), [[0, 0, 1], [0, 0, 2]]);
  // The stops belong to the framework, not the adapter: a row refused at staging never reaches the target's apply.
  calls.length = 0;
  const stopped = await masters({ bc: null, wd: {} }, { ...cfg, entities: [inline('employee', [...people, { employeeID: '21003', legalName_LastName: 'NoFlag' }])] }, { via: 'staging', stage, target: other, apply: true });
  assert.deepEqual([stopped.status, stopped.steps[0].rejects, calls, store.employee.size], ['stopped', { staging_no_active_flag: 1 }, ['plan:employee'], 2]);
  // So does the people gate: without a signed-off scope no worker reaches any target.
  const unsigned = await masters({ bc: null, wd: {} }, { ...cfg, people_scope: { ...cfg.people_scope, sign_off: undefined }, entities: [inline('employee', people)] }, { via: 'staging', stage, target: other, apply: true });
  assert.deepEqual([unsigned.reason, calls, store.employee.size], ['people_scope_not_signed_off', ['plan:employee'], 2]);
  // The Business Central sign-off does not carry over: the committed scope names Business Central, not this target.
  const elsewhere = await masters({ bc: null, wd: {} }, { ...cfg, people_scope: base.people_scope, entities: [inline('employee', people)] }, { via: 'staging', stage, target: other, apply: true });
  assert.deepEqual([elsewhere.status, elsewhere.reason, calls, store.employee.size], ['stopped', 'people_scope_names_another_target', ['plan:employee'], 2]);
  const peek = await masters({ bc: null, wd: {} }, { ...cfg, people_scope: base.people_scope, entities: [inline('employee', people)] }, { via: 'staging', stage, target: other });
  assert.deepEqual([peek.reason, calls], ['people_scope_names_another_target', ['plan:employee']]);
  // Nor does a sign-off for another target open Business Central: the default target stops the same way, before any read.
  const quiet = fakeBc(); const qbc = client(quiet); let opened = 0; qbc.useCompany = async () => { opened++; };
  const wrong = await masters({ bc: qbc, wd: {} }, { ...cfg, entities: [inline('employee', people)] }, { via: 'staging', stage, apply: true });
  assert.deepEqual([wrong.reason, opened, quiet.writes().length], ['people_scope_names_another_target', 1, 0]);
  // Another target never takes the direct route: it would see source-shaped rows and skip the staging rules.
  for (const via of [undefined, 'direct']) await assert.rejects(masters({ bc: null, wd: {} }, { ...cfg, entities: [inline('employee', people)] }, { via, target: other, apply: true }), e => e.code === 'target_needs_staging');
  assert.deepEqual([calls, store.employee.size], [['plan:employee'], 2]);
  // Business Central is the same five calls, and says what it takes without holding any record.
  const fake = fakeBc(); const bc = client(fake); bc.useCompany = async () => {};
  const cap = businessCentral(bc, cfg).capabilities();
  assert.deepEqual([cap.target, cap.entities.employee.resource, cap.entities.employee.from_staging, cap.entities.employee.staged_fields.includes('jobTitle')], ['business_central', 'employees', true, false]);
  assert.deepEqual(Object.keys(await businessCentral(bc, cfg).inspect()).sort(), ['currencies', 'customers', 'employees', 'vendors']);
});

test('verify compares every loaded record field by field and finds a person by name hash, printing no value', async () => {
  const { masters, loadConfig } = await import('../src/run.js');
  const { verify, nameHash } = await import('../src/verify.js');
  const { publicCopy, run } = await import('../cli.mjs');
  const fake = fakeBc(); const bc = client(fake, { write: true }); const cfg = loadConfig();
  const long = 'Maximiliana-Alexandrina-Josephine-Marie';   // longer than the 30 characters the target keeps
  const people = [{ employeeID: '31001', legalName_FirstName: 'Ada', legalName_LastName: 'Lin', businessTitle: 'Planner', hireDate: '2020-03-02', activeStatus: true },
    { employeeID: '31002', legalName_FirstName: 'Bo', legalName_LastName: 'Ng', activeStatus: false, terminationDate1: '2021-05-31' },
    { employeeID: '31003', legalName_FirstName: long, legalName_LastName: 'Okoro', activeStatus: true },
    { employeeID: '31004', legalName_FirstName: 'Bo', legalName_LastName: 'Ng', activeStatus: true }];
  const emp = cfg.entities.find(x => x.id === 'employee');
  const one = { ...cfg, entities: [{ ...emp, source: { kind: 'inline', rows: people } }] };
  assert.equal(nameHash('  ADA   Lin '), nameHash('Ada Lin'));
  assert.notEqual(nameHash('Ada Lin', 'k1'), nameHash('Ada Lin'));
  // Before the load every record is missing and the person is in the source only.
  const before = await verify({ bc, wd: {} }, one, { person: nameHash('Ada Lin') });
  assert.deepEqual([before.status, before.steps[0].records.missing_in_target, before.steps[0].person], ['fail', 4, { keyed: false, in_source: 1, refused_in_source: 0, in_target: 0, every_compared_field_equal: false, same_name_only_in_target: 0, status: 'fail' }]);
  assert.equal((await masters({ bc, wd: {} }, one, { apply: true })).status, 'ok');
  const writes = fake.writes().length;
  const ro = client(fake);   // a read-only client is all verify needs
  const after = await verify({ bc: ro, wd: {} }, one, { person: nameHash('ada lin') });
  assert.deepEqual([after.status, after.steps[0].records, after.steps[0].person],
    ['pass', { source_rows: 4, source: 4, rejected: 0, in_target: 4, missing_in_target: 0, every_compared_field_equal: 4, with_a_difference: 0, only_in_target: 0 }, { keyed: false, in_source: 1, refused_in_source: 0, in_target: 1, every_compared_field_equal: true, same_name_only_in_target: 0, status: 'pass' }]);
  assert.deepEqual([after.steps[0].fields.surname, after.steps[0].fields.jobTitle], [{ same: 4, different: 0, not_compared: 0 }, { same: 1, different: 0, not_compared: 0 }]);
  // A name the target had to shorten is still found by its full name; two people with one name are each checked.
  assert.deepEqual((await verify({ bc: ro, wd: {} }, one, { person: nameHash(`${long} Okoro`) })).steps[0].person, { keyed: false, in_source: 1, refused_in_source: 0, in_target: 1, every_compared_field_equal: true, same_name_only_in_target: 0, status: 'pass' });
  assert.deepEqual((await verify({ bc: ro, wd: {} }, one, { person: nameHash('Bo Ng') })).steps[0].person, { keyed: false, in_source: 2, refused_in_source: 0, in_target: 2, every_compared_field_equal: true, same_name_only_in_target: 0, status: 'pass' });
  // With a key, only the keyed hash finds anyone.
  assert.equal((await verify({ bc: ro, wd: {} }, one, { person: nameHash('Ada Lin', 'k1'), nameKey: 'k1' })).steps[0].person.status, 'pass');
  assert.equal((await verify({ bc: ro, wd: {} }, one, { person: nameHash('Ada Lin'), nameKey: 'k1' })).steps[0].person.in_source, 0);
  // A change in the target shows as one field on one record. The person's own verdict fails, inside the step only.
  fake.db.employees.find(r => r.number === '31001').jobTitle = 'Someone else';
  const drift = await verify({ bc: ro, wd: {} }, one, { person: nameHash('Ada Lin') });
  assert.deepEqual([drift.status, drift.steps[0].records.with_a_difference, drift.steps[0].fields.jobTitle.different, drift.steps[0].person.status], ['fail', 1, 1, 'fail']);
  // A load through staging sends no job title, so that route does not compare it; a create-only field is left alone too.
  const staged = await verify({ bc: ro, wd: {} }, one, { via: 'staging', person: nameHash('Ada Lin') });
  assert.deepEqual([staged.status, staged.steps[0].fields.jobTitle, staged.steps[0].person.status], ['pass', { same: 0, different: 0, not_compared: 1 }, 'pass']);
  const fixed = { ...cfg, entities: [{ ...emp, target: { ...emp.target, create_only: ['jobTitle'] }, source: { kind: 'inline', rows: people } }] };
  assert.equal((await verify({ bc: ro, wd: {} }, fixed)).status, 'pass');
  await assert.rejects(verify({ bc: ro, wd: {} }, one, { via: 'sideways' }), e => e.code === 'unknown_route');
  // Someone who is not there does not change the overall status: a guessed hash cannot be confirmed from a public log.
  fake.db.employees.find(r => r.number === '31001').jobTitle = 'Planner';
  fake.db.employees.push({ id: 'x', number: '39999', givenName: 'Old', surname: 'Entry' });
  const absent = await verify({ bc: ro, wd: {} }, one, { person: nameHash('No Body') });
  assert.deepEqual([absent.steps[0].person, absent.steps[0].records.only_in_target, absent.status], [{ keyed: false, in_source: 0, refused_in_source: 0, in_target: 0, every_compared_field_equal: null, same_name_only_in_target: 0, status: 'fail' }, 1, 'pass']);
  assert.equal((await verify({ bc: ro, wd: {} }, one, { person: nameHash('Old Entry') })).steps[0].person.same_name_only_in_target, 1);
  // A row the load would refuse (no family name is fine here: the second row reuses a number) is never compared with another person's record.
  const clash = { ...cfg, entities: [{ ...emp, source: { kind: 'inline', rows: [...people, { employeeID: '31001', legalName_FirstName: 'Cy', legalName_LastName: 'Roe', activeStatus: true }] } }] };
  const cy = (await verify({ bc: ro, wd: {} }, clash, { person: nameHash('Cy Roe') })).steps[0].person;
  assert.deepEqual([cy.in_source + cy.refused_in_source, cy.in_target <= cy.in_source, cy.status === 'pass' && cy.in_source === 0], [1, true, false]);
  // A name instead of a hash, the hash of nothing, an entity with no names, an unknown entity.
  await assert.rejects(verify({ bc: ro, wd: {} }, one, { person: 'Ada Lin' }), e => e.code === 'person_not_a_hash' && !/Ada/.test(e.message));
  await assert.rejects(verify({ bc: ro, wd: {} }, one, { person: nameHash('') }), e => e.code === 'person_not_a_hash');
  const cust = { ...cfg, entities: [{ ...cfg.entities.find(x => x.id === 'customer'), source: { kind: 'inline', rows: [] } }] };
  assert.equal((await verify({ bc: ro, wd: {} }, cust, { entities: ['customer'], person: nameHash('Ada Lin') })).reason, 'person_needs_an_entity_with_names');
  assert.equal((await verify({ bc: ro, wd: {} }, one, { entities: ['nope'] })).reason, 'no_such_entity');
  // It writes nothing, and neither the report nor its public copy holds a name, a title, a number or the hash.
  assert.equal(fake.writes().length, writes);
  const text = JSON.stringify(drift) + JSON.stringify(publicCopy(drift));
  for (const v of ['Ada', 'Lin', 'Planner', 'Someone', '31001', nameHash('Ada Lin')]) assert.equal(text.includes(v), false, v);
  assert.equal(JSON.stringify(publicCopy(drift)).includes('person'), false);
  // name-hash is for a person's own machine and needs a name.
  assert.deepEqual(await run('name-hash', { name: 'Ada Lin' }, {}), { status: 'ok', keyed: false, person: nameHash('Ada Lin') });
  assert.equal((await run('name-hash', { name: 'Ada Lin' }, { MIGRATE_NAME_KEY: 'k1' })).person, nameHash('Ada Lin', 'k1'));
  for (const [args, env] of [[{ name: 'Ada Lin' }, { GITHUB_ACTIONS: 'true' }], [{ name: 'Ada Lin' }, { MIGRATE_SEAL_DIR: '/tmp/x' }], [{ name: true }, {}], [{}, {}]]) await assert.rejects(run('name-hash', args, env), e => e.code === 'name_hash_is_local_only');
});

test('approval processes: each in-scope process ends as a workflow plan or a cannot-map entry, from tenant evidence only', async () => {
  const { readProcesses, stageProcesses, readStaged, planApprovals, approvals, loadApprovalConfig, loadApprovalTarget } = await import('../src/approvals.js');
  const { publicCopy, run } = await import('../cli.mjs');
  const real = loadApprovalConfig(), bc = loadApprovalTarget();
  // Made-up processes, groups and counts. Step and group vocabulary follows the source system's delivered words.
  const acfg = { ...real, in_scope: [['Bill Event', 'supplier_invoice'], ['Order Event', 'purchase_order'], ['Sale Event', 'customer_invoice'], ['Ledger Event', 'journal'], ['Trip Event', 'expense_report'],
    ['Payee Event', 'supplier'], ['Buyer Event', 'customer'], ['Gone Event', 'payment'], ['Asleep Event', 'customer_credit']].map(([process, subject]) => ({ process, subject })) };
  const d = (process, name, steps, more = {}) => ({ businessProcessType: { descriptor: process }, defaultDefinition: true, inactive: false, ruleBasedDefinition: false, initiatingSecurityGroups: [{ descriptor: 'Clerk' }], businessProcessSteps: steps.map(([k, t]) => ({ descriptor: `${name} step ${k} - ${t}` })), ...more });
  const D = '(Default Definition)';
  const definitions = [
    d('Bill Event', `Bill Event ${D}`, [['f', 'Approval'], ['a', 'Initiation'], ['d', 'Approval'], ['e', 'Approval'], ['g', 'Action'], ['h', 'Service [Post It]'], ['i', 'Consolidated Approval']]),
    d('Order Event', `Order Event ${D}`, [['a', 'Initiation'], ['b', 'Approval Chain'], ['c', 'Approval']]),
    d('Sale Event', `Sale Event ${D}`, [['a', 'Initiation'], ['b.a', 'Approval'], ['b.b', 'Approval'], ['c', 'To Do']]),
    d('Ledger Event', `Ledger Event ${D}`, [['a', 'Initiation'], ['b', 'Approval']]),
    d('Ledger Event', 'Ledger Event for North', [['a', 'Initiation'], ['b', 'Approval']], { defaultDefinition: false }),
    d('Trip Event', `Trip Event ${D}`, [['a', 'Initiation'], ['b', 'Approval']]),
    d('Payee Event', `Payee Event ${D}`, [['a', 'Initiation'], ['b', 'Action'], ['', 'Action  Something Picked Later']]),
    d('Asleep Event', `Asleep Event ${D}`, [['a', 'Initiation'], ['b', 'Approval']], { inactive: true }),
    d('Buyer Event', `Buyer Event ${D}`, [['a', 'Initiation'], ['b', 'Approval'], ['c', 'Wibble']]),
  ];
  const h = (name, order1, type, groups, n = 1) => Array.from({ length: n }, () => ({ businessProcessDefinition: { descriptor: name }, order1, stepType: { descriptor: type }, workflowStepSecurityGroup: groups.map(g => ({ descriptor: g })) }));
  const history = [...h(`Bill Event ${D}`, 'd', 'Approval', ['Cost Lead'], 7), ...h(`Bill Event ${D}`, 'd', 'Approval', ['Deputy'], 2), ...h(`Bill Event ${D}`, 'f', 'Approval', ['Finance Head'], 3),
    ...h(`Bill Event ${D}`, 'g', 'Approval', ['Old Group'], 4), ...h(`Bill Event ${D}`, 'a', 'Initiation', ['Clerk'], 9), ...h(`Order Event ${D}`, 'b', 'Approval Chain', ['Manager'], 2), ...h(`Order Event ${D}`, 'c', 'Approval', ['Manager'], 1),
    ...h(`Sale Event ${D}`, 'b', 'Approval', ['Finance Head'], 5), ...h('Ledger Event for North', 'b', 'Approval', ['Ledger Lead'], 2), ...h(`Trip Event ${D}`, 'b', 'Approval', ['Manager'], 6),
    ...h(`Buyer Event ${D}`, 'b', 'Approval', ['Sales Lead', 'Credit Lead'], 1)];
  const read = readProcesses(definitions, history, acfg);
  const bill = read.processes[0];
  assert.deepEqual([read.rejects, read.history_steps_not_in_definition, bill.steps.map(s => s.key), bill.steps.find(s => s.key === 'd').roles, bill.steps.find(s => s.key === 'd').other_routes, bill.steps.find(s => s.key === 'e').roles],
    [[], 1, ['a', 'd', 'e', 'f', 'g', 'h', 'i'], ['Cost Lead'], [{ roles: ['Deputy'], observed: 2 }], []]);
  assert.deepEqual(read.processes[6].steps.map(s => [s.key, s.source_type]), [['a', 'initiation'], ['b', 'action'], ['unlettered_1', 'action']]);
  assert.equal(readProcesses([{ businessProcessType: { descriptor: 'X' }, businessProcessSteps: [{ descriptor: 'no letter here' }] }, { businessProcessSteps: [] }], [], acfg).rejects.length, 2);
  // Staged as blueprint rows: one per definition, a variant under its own key, initiators reported as having no column.
  const staged = stageProcesses(read.processes, acfg);
  assert.deepEqual([staged.tables.bp_definition.map(r => [r.bp_type, r.version, r.active]).slice(3, 5), staged.rejects, staged.cannot_map[0].definitions], [[['workday_ledger_event', 1, true], ['workday_ledger_event--ledger_event_for_north', 1, false]], {}, 9]);
  assert.deepEqual(JSON.parse(staged.tables.bp_definition[0].steps).slice(0, 2).map(s => [s.key, s.type, s.role, s.condition, s.evidence]), [['d', 'approval', 'Cost Lead', null, 'tenant_history'], ['e', 'approval', null, null, 'tenant_definition']]);
  assert.deepEqual(stageProcesses([...read.processes, read.processes[0]], acfg).rejects, { duplicate_definition: 1 });
  // The plan is made from what staging holds. A database returns jsonb as text with its keys in another order.
  const shuffle = v => JSON.stringify(JSON.parse(v), (_k, x) => (x && typeof x === 'object' && !Array.isArray(x) ? Object.fromEntries(Object.keys(x).sort().reverse().map(k => [k, x[k]])) : x));
  const asRun = s => ({ run_id: 'r1', manifest: { 'core.bp_definition': { rows: s.tables.bp_definition.length + 1 } }, tables: { 'core.bp_definition': [{ bp_type: 'seed_of_the_blueprint', version: 1, active: true, input_schema: '{}', steps: '[]' }, ...s.tables.bp_definition.map(r => ({ ...r, active: String(r.active), steps: shuffle(r.steps), input_schema: shuffle(r.input_schema) }))] } });
  const wd = { wql: async q => (/FROM businessProcessDefinitions/.test(q) ? definitions : history) };
  const cfg = { approvals: acfg, params: {} };
  const report = await approvals({ wd }, cfg, { stage: s => asRun(s), today: new Date('2026-01-10T12:00:00Z') });
  assert.deepEqual([report.status, report.mode, report.route, report.target, report.source, report.counts], ['ok', 'plan_only', 'staging', 'business_central',
    { definitions: 9, history_rows: history.length, processes: 9, unreadable: 0, history_steps_not_in_definition: 1, history_from: '2000-01-01', refused_in_scope: 0 }, { in_scope: 9, workflows: 4, workflow_steps: 6, cannot_map_processes: 5, cannot_map_steps: 7, gaps: 12, variants: 1 }]);
  const wf = Object.fromEntries(report.workflows.map(w => [w.process, w]));
  assert.deepEqual(wf['Bill Event'].steps.map(s => [s.sequence, s.source_step, s.approver_type, s.group, s.evidence.source, s.evidence.observed]), [[1, 'd', 'Workflow User Group', 'Cost Lead', 'tenant_history', 7], [2, 'f', 'Workflow User Group', 'Finance Head', 'tenant_history', 3]]);
  assert.deepEqual([wf['Bill Event'].record, wf['Bill Event'].create.api, wf['Bill Event'].sources], ['purchase invoice', false, ['tenant_definition', 'tenant_history']]);
  assert.deepEqual(wf['Order Event'].steps.map(s => [s.source_step, s.approver_kind, s.approver_type, s.approver_limit_type]), [['b', 'line_manager_chain', 'Approver', 'Approver Chain'], ['c', 'line_manager', 'Approver', 'Direct Approver']]);
  assert.deepEqual(wf['Sale Event'].steps.map(s => [s.source_step, s.group, s.evidence.shared_letter]), [['b.a, b.b', 'Finance Head', true]]);
  assert.deepEqual(wf['Buyer Event'].steps.map(s => s.group), ['Credit Lead or Sales Lead']);
  const why = (process, level) => report.cannot_map.filter(c => c.process === process && c.level === level).map(c => [c.reason, c.step].filter(Boolean).join(':')).sort();
  assert.deepEqual(why('Bill Event', 'step'), ['approver_not_observed:e', 'step_type_has_no_equivalent:g', 'step_type_has_no_equivalent:h', 'step_type_has_no_equivalent:i']);
  assert.deepEqual(why('Bill Event', 'gap'), ['role_is_resolved_per_organisation_in_source:d', 'role_is_resolved_per_organisation_in_source:f', 'step_also_routed_to_another_group:d', 'step_conditions_not_readable']);
  assert.deepEqual(why('Sale Event', 'gap'), ['alternative_steps_become_one_approval:b.b', 'role_is_resolved_per_organisation_in_source:b.a', 'step_conditions_not_readable']);
  assert.deepEqual([why('Ledger Event', 'process'), why('Ledger Event', 'variant'), report.cannot_map.find(c => c.level === 'variant').approvers_observed], [['no_approver_could_be_mapped'], ['definition_for_one_organisation_or_purpose'], ['Ledger Lead']]);
  assert.deepEqual([why('Trip Event', 'process'), why('Payee Event', 'process'), why('Gone Event', 'process'), why('Asleep Event', 'process')], [['no_target_workflow_for_this_record'], ['no_approval_step_in_source'], ['not_in_source'], ['inactive_in_source']]);
  // A step type the config does not know is never guessed: it is reported as having no equivalent.
  assert.deepEqual(why('Buyer Event', 'step'), ['step_type_has_no_equivalent:c']);
  // Never neither: every in-scope process is a workflow or a process-level cannot-map entry, and never both.
  const made = new Set(report.workflows.map(w => w.process)), refused = new Set(report.cannot_map.filter(c => c.level === 'process').map(c => c.process));
  for (const w of acfg.in_scope) assert.equal(made.has(w.process) !== refused.has(w.process), true, w.process);
  // The direct route gives the same plan without a staging run, and says which route ran.
  const direct = await approvals({ wd }, cfg, { via: 'direct', today: new Date('2026-01-10T12:00:00Z') });
  assert.deepEqual([direct.route, direct.staging, direct.counts, direct.workflows], ['direct', undefined, report.counts, report.workflows]);
  // The source is asked for history up to tomorrow, and only for configuration columns.
  const asked = []; await approvals({ wd: { wql: async q => { asked.push(q); return []; } } }, cfg, { via: 'direct', today: new Date('2026-01-10T12:00:00Z') });
  assert.deepEqual([asked.length, /eventRecordStartMoment = "2000-01-01T00:00:00Z", eventRecordEndMoment = "2026-01-11T00:00:00Z"/.test(asked[1]), /worker|person|subject|comment|completedBy|initiator\b/i.test(asked.join(' '))], [2, true, false]);
  // Stops: a definition lost or changed on the way through staging, a step that cannot be read, creating workflows, a bad route.
  await assert.rejects(approvals({ wd }, cfg, { stage: s => { const r = asRun(s); r.tables['core.bp_definition'].pop(); return r; } }), e => e.code === 'staging_readback_mismatch');
  await assert.rejects(approvals({ wd }, cfg, { stage: s => { const r = asRun(s); r.tables['core.bp_definition'][1].steps = '[]'; return r; } }), e => e.code === 'staging_readback_mismatch');
  // An unreadable step stops the run when its process is in scope, and is only counted when it is not.
  const withBad = name => ({ wql: async q => (/Definitions/.test(q) ? [...definitions, { businessProcessType: { descriptor: name }, businessProcessSteps: [{ descriptor: 'unreadable' }] }] : history) });
  const broken = await approvals({ wd: withBad('Gone Event') }, cfg, { via: 'direct' }), elsewhere = await approvals({ wd: withBad('Something Else') }, cfg, { via: 'direct' });
  assert.deepEqual([broken.status, broken.reason, broken.source.unreadable, elsewhere.status, elsewhere.source.unreadable, elsewhere.source.refused_in_scope], ['stopped', 'source_definitions_refused', 1, 'ok', 1, 0]);
  // Nothing read is not a finding: a source user without access must not produce a report that says nothing exists.
  const empty = await approvals({ wd: { wql: async () => [] } }, cfg, { via: 'direct' }), noHistory = await approvals({ wd: { wql: async q => (/Definitions/.test(q) ? definitions : []) } }, cfg, { via: 'direct' });
  assert.deepEqual([empty.status, empty.reason, noHistory.status, noHistory.reason], ['stopped', 'no_definitions_read', 'stopped', 'no_step_history_read']);
  // A process with only a second definition says so; a chain routed to a role group loses its chain and says so;
  // a step label that happens to contain " step 2 - " is not split there; a name with no Latin letters still gets a key.
  const few = [d('Ledger Event', 'Ledger Event for North', [['a', 'Initiation'], ['b', 'Approval Chain']], { defaultDefinition: false }), d('Bill Event', `Bill Event ${D}`, [['a', 'Initiation'], ['b', 'Approval Chain'], ['c', 'Action  Review step 2 - final'], ['e.e2', 'To Do'], ['d1', 'Action']]), d('请假', `请假 ${D}`, [['a', 'Initiation']])];
  const fewRead = readProcesses(few, [...h(`Bill Event ${D}`, 'b', 'Approval Chain', ['Cost Lead'], 2)], acfg), fewStaged = stageProcesses(fewRead.processes, acfg);
  assert.deepEqual([fewRead.rejects, fewRead.processes[1].steps.map(s => [s.key, s.source_type]), /^workday_[0-9a-f]{12}$/.test(fewStaged.tables.bp_definition[2].bp_type), fewStaged.rejects], [[], [['a', 'initiation'], ['b', 'approval_chain'], ['c', 'action'], ['d1', 'action'], ['e.e2', 'todo']], true, {}]);
  const fewPlan = planApprovals(readStaged(fewStaged.tables), acfg, bc);
  assert.deepEqual([fewPlan.cannot_map.find(c => c.process === 'Ledger Event' && c.level === 'process').reason, fewPlan.cannot_map.filter(c => c.process === 'Bill Event' && c.level === 'gap').map(c => c.reason).sort()],
    ['only_non_default_definitions_in_source', ['approval_chain_becomes_one_approval', 'role_is_resolved_per_organisation_in_source', 'step_conditions_not_readable']]);
  // Each planned step records where its approver came from, and a manager step says the target's user setup decides who that is.
  assert.deepEqual([why('Order Event', 'gap'), report.cannot_map.find(c => c.reason === 'no_approver_could_be_mapped').source, report.workflows.every(w => w.steps.every(s => s.evidence.source === 'tenant_history' && s.evidence.observed > 0))],
    [['manager_comes_from_target_user_setup:b', 'manager_comes_from_target_user_setup:c', 'step_conditions_not_readable'], 'tenant_history', true]);
  await assert.rejects(approvals({ wd }, cfg, { target: true }), e => e.code === 'unknown_target');
  await assert.rejects(approvals({ wd }, cfg, { via: 'direct', target: ['a'] }), e => e.code === 'unknown_target');
  // Rows that came back without what the plan depends on stop the run: no process type, or history with no group on any step.
  const blankType = await approvals({ wd: { wql: async q => (/Definitions/.test(q) ? [...definitions, { businessProcessSteps: [] }] : history) } }, cfg, { via: 'direct' });
  const blankGroups = await approvals({ wd: { wql: async q => (/Definitions/.test(q) ? definitions : history.map(r => ({ ...r, workflowStepSecurityGroup: [] }))) } }, cfg, { via: 'direct' });
  assert.deepEqual([blankType.status, blankType.reason, blankGroups.status, blankGroups.reason], ['stopped', 'definitions_without_a_process_type', 'stopped', 'no_usable_step_history']);
  // A step label that reads like a second step marker is refused, never read as another definition.
  const twoNames = readProcesses([{ businessProcessType: { descriptor: 'Bill Event' }, businessProcessSteps: [{ descriptor: 'Def step a - Initiation' }, { descriptor: 'Def step b - Approval by step c - Someone' }] }], [], acfg);
  assert.deepEqual([twoNames.rejects, twoNames.processes[0].steps.map(s => s.key)], [[{ code: 'steps_disagree_on_definition_name', process: 'Bill Event' }], ['a']]);
  // The manager's own manager is one level further up than the target's direct approver, and the plan says so.
  const up = planApprovals(readStaged(stageProcesses(readProcesses([d('Order Event', `Order Event ${D}`, [['a', 'Initiation'], ['b', 'Approval']])], h(`Order Event ${D}`, 'b', 'Approval', ["Manager's Manager"]), acfg).processes, acfg).tables), acfg, bc);
  assert.equal(up.cannot_map.some(c => c.reason === 'second_level_manager_becomes_direct_approver' && c.step === 'b'), true);
  await assert.rejects(approvals({ wd }, cfg, { apply: true, stage: s => asRun(s) }), e => e.code === 'approvals_plan_only');
  await assert.rejects(approvals({ wd }, cfg, { via: 'sideways' }), e => e.code === 'unknown_route');
  await assert.rejects(approvals({ wd }, cfg, { target: '../x' }), e => e.code === 'unknown_target');
  await assert.rejects(run('approvals', { apply: true }, {}), e => e.code === 'approvals_plan_only');
  // A target the plan knows nothing special about: only what its file says it can hold is planned.
  const other = { target: 'memory', subjects: { journal: { record: 'journal', event: 'asked' } }, step_types: ['approval'], approvers: { line_manager: { approver_type: 'boss' } }, create_route: { api: true, how: 'api' } };
  const alt = planApprovals(readStaged(staged.tables), { ...acfg, in_scope: [{ process: 'Order Event', subject: 'journal' }, { process: 'Bill Event', subject: 'journal' }] }, other);
  assert.deepEqual([alt.workflows.map(w => [w.process, w.steps.map(s => s.source_step), w.create.api]), alt.cannot_map.filter(c => c.level === 'process').map(c => [c.process, c.reason]), alt.cannot_map.filter(c => c.reason === 'approver_kind_has_no_equivalent').length],
    [[['Order Event', ['c'], true]], [['Bill Event', 'no_approver_could_be_mapped']], 2]);
  // The shipped config: every in-scope subject is either one the target file knows or reported; names are the source system's delivered words.
  assert.equal(real.in_scope.length, new Set(real.in_scope.map(w => w.process)).size);
  assert.deepEqual(Object.keys(bc.approvers).sort(), ['line_manager', 'line_manager_chain', 'role_group']);
  // The public copy of the report names no process, group or step.
  const pub = JSON.stringify(publicCopy(report));
  for (const v of ['Bill', 'Cost Lead', 'Finance Head', 'Ledger', 'purchase invoice', 'Workflow User Group']) assert.equal(pub.includes(v), false, v);
  assert.deepEqual(JSON.parse(pub).counts.workflows, '1-9');
});

test('the public copy of a result never prints an exact count (SEC-048)', async () => {
  const { publicCopy, band } = await import('../cli.mjs');
  assert.deepEqual([0, 1, 9, 10, 66, 99, 100, 4321, 999999, 1000000, 123456789, -66].map(band), [0, '1-9', '1-9', '10-99', '10-99', '10-99', '100-999', '1000-9999', '100000-999999', '1000000+', '1000000+', '10-99']);
  const pub = publicCopy({ status: 'ok', steps: [{ entity: 'employee', loaded: 66, rejected: 0, rows: [{ a: 1 }, { a: 2 }, { a: 3 }], sizes: [66, 0, 1250] }], counts: { nested: { people: 66 } }, ok: true });
  assert.deepEqual(pub, { status: 'ok', steps: { rows: '1-9' }, counts: { nested: { people: '10-99' } }, ok: true });
  assert.deepEqual(publicCopy({ sizes: [66, 0, 1250, 70] }), { sizes: ['10-99', '1000-9999', 0] });
  // A list printed item by item would give its length away: lists of different lengths with the same values print the same.
  const flags = n => publicCopy({ rows: Array.from({ length: n }, (_, i) => (i % 2 ? 'fail' : 'pass')), mixed: Array.from({ length: n }, (_, i) => (i % 2 ? { n: i + 1 } : true)) });
  assert.deepEqual(flags(4), flags(8));
  assert.deepEqual(flags(4), { rows: ['fail', 'pass'], mixed: [true, { n: '1-9' }] });
  // No whole number other than zero survives anywhere in a public copy.
  const walk = x => (x && typeof x === 'object' ? Object.values(x).every(walk) : !(Number.isInteger(x) && x !== 0));
  assert.equal(walk(publicCopy({ a: 5, b: [7, { c: 8 }], d: { e: [{ f: 9 }], g: 12 } })), true);
});

// ---------- INT-023: one staged chart of accounts for every loader ----------
import { STAGERS as STAGERS23, READERS as READERS23, STAGED_TABLES as TABLES23 } from '../src/stage.js';
import { setup as setup23 } from '../src/setup.js';
import { stageEntity, SHARED_ENTITIES } from '../src/run.js';
import { stagedAccounts } from '../cli.mjs';

const chart23 = [
  { identifier: '1000', accountName: 'Cash', ledgerAccountType: { descriptor: 'Asset' } },
  { identifier: '1000', accountName: 'Cash', ledgerAccountType: { descriptor: 'Asset' } },     // same account twice: one
  { identifier: '4000', accountName: 'Sales', ledgerAccountType: { descriptor: 'Income' } },
  { identifier: '5000', accountName: '', ledgerAccountType: { descriptor: 'Expense' } },        // no name: the code stands in
];

test('INT-023: the chart of accounts stages to ledger_account with its Workday key, and reads back in the source shape', () => {
  const s = STAGERS23.account(chart23);
  assert.deepEqual(s.rejects, {});
  assert.deepEqual(s.tables.ledger_account.map(a => [a.code, a.name, a.account_type]), [['1000', 'Cash', 'asset'], ['4000', 'Sales', 'revenue'], ['5000', '5000', 'expense']]);
  assert.deepEqual(s.tables.external_ref.map(r => [r.object, r.external_id]), [['ledger_account', '1000'], ['ledger_account', '4000'], ['ledger_account', '5000']]);
  assert.deepEqual(TABLES23.account, ['finance.ledger_account', 'core.external_ref']);
  const back = READERS23.account({ 'finance.ledger_account': s.tables.ledger_account });
  assert.deepEqual(back[1], { identifier: '4000', accountName: 'Sales', ledgerAccountType: { descriptor: 'Income' } });
  const bad = STAGERS23.account([{ identifier: '' }, { identifier: '1', accountName: 'A', ledgerAccountType: { descriptor: 'Asset' } }, { identifier: '1', accountName: 'B', ledgerAccountType: { descriptor: 'Asset' } }, { identifier: '2', accountName: 'X', ledgerAccountType: { descriptor: 'Memo' } }]);
  assert.deepEqual(bad.rejects, { no_account_id: 1, duplicate_account_id: 1, unknown_account_type: 1 });
});

test('INT-023: setup from a staged copy never asks Workday and reports the shared reconciliation', async () => {
  const s = STAGERS23.account(chart23);
  const staged = stagedAccounts('/private/run', (dir, tables) => {
    assert.equal(dir, '/private/run'); assert.deepEqual(tables, TABLES23.account);
    return { run_id: 'r1', tables: { 'finance.ledger_account': s.tables.ledger_account }, manifest: { 'finance.ledger_account': { rows: 3, sha256: 'ab'.repeat(32) } } };
  });
  const cfg = { setup: { accounts: { source: { kind: 'wql', query: 'never run' }, fields: [{ dst: 'number', src: 'identifier', ops: [['code', 20]] }, { dst: 'displayName', src: 'accountName' }, { dst: 'type', src: 'ledgerAccountType.descriptor' }],
    categories: { Asset: { category: 'Assets', income_balance: 'Balance Sheet' }, Income: { category: 'Income', income_balance: 'Income Statement' }, Expense: { category: 'Expense', income_balance: 'Income Statement' } } } } };
  const fake = fakeBc(); const bc = new BcClient(bcCfg, { fetch: fake.fetch, readOnly: true }); bc.companyId = 'co-1'; bc.useCompany = async () => {};
  fake.db.accounts = [{ number: '1000', accountType: 'Posting', blocked: false, directPosting: true }]; fake.db.dimensions = []; fake.db.dimensionValues = []; fake.db.accountingPeriods = [];
  const wd = { wql: async () => { throw new Error('Workday must not be asked'); } };
  const r = await setup23({ bc, wd }, cfg, { staged });
  assert.equal(r.status, 'ok');
  assert.deepEqual(r.reconciliation, { shape: 'staging-reconciliation/1', entity: 'account', target: 'business_central', mode: 'dry_run', run_id: 'r1', table: 'finance.ledger_account',
    source_rows: 3, source_sha256: 'ab'.repeat(32), to_create: 2, to_update: 0, unchanged: 1, rejected: {}, balanced: true });
});

test('INT-023: stage takes only a shared entity and a plain run id, and keeps nothing when the extract is rejected', async () => {
  assert.deepEqual(Object.keys(SHARED_ENTITIES), ['account', 'organization', 'draft_document']);
  await assert.rejects(stageEntity({ wd: null }, {}, { entity: 'worker', runId: 'r1' }), /no shared staged entity/);
  await assert.rejects(stageEntity({ wd: null }, { setup: { accounts: { source: { kind: 'inline', rows: [] } } } }, { entity: 'account', runId: '../x' }), /run id/);
  let kept = 0;
  const r = await stageEntity({ wd: null }, { setup: { accounts: { source: { kind: 'inline', rows: [{ identifier: '9', accountName: 'X', ledgerAccountType: { descriptor: 'Memo' } }] } } } },
    { entity: 'account', runId: 'r1', keep: () => { kept++; return '/nowhere'; } });
  assert.equal(r.status, 'rejected'); assert.deepEqual(r.stage_rejects, { unknown_account_type: 1 }); assert.equal(kept, 0);
  // Rows from Workday are never labelled synthetic (the label would lift the private-store rule).
  await assert.rejects(stageEntity({ wd: null }, { setup: { accounts: { source: { kind: 'wql', query: 'x' } } } }, { entity: 'account', runId: 'r1', source: 'synthetic:x' }), /inline source/);
});

test('INT-023: a staged chart that does not reconcile is rejected, never applied', async () => {
  // a100 and A100 become one Business Central account: two staged rows, one account, so the run does not balance.
  const rows = [{ identifier: 'a100', accountName: 'Cash', ledgerAccountType: { descriptor: 'Asset' } }, { identifier: 'A100', accountName: 'Cash', ledgerAccountType: { descriptor: 'Asset' } }];
  const cfg = { setup: { accounts: { source: { kind: 'wql', query: 'never run' }, fields: [{ dst: 'number', src: 'identifier', ops: [['code', 20]] }, { dst: 'displayName', src: 'accountName' }, { dst: 'type', src: 'ledgerAccountType.descriptor' }],
    categories: { Asset: { category: 'Assets', income_balance: 'Balance Sheet' } } } } };
  const fake = fakeBc(); const bc = new BcClient(bcCfg, { fetch: fake.fetch, readOnly: true }); bc.companyId = 'co-1'; bc.useCompany = async () => {};
  fake.db.accounts = []; fake.db.dimensions = []; fake.db.dimensionValues = []; fake.db.accountingPeriods = [];
  const r = await setup23({ bc, wd: null }, cfg, { apply: true, staged: { rows, runId: 'r1', table: 'finance.ledger_account', manifestEntry: { rows: 2, sha256: 'x' } } });
  assert.equal(r.reconciliation.balanced, false); assert.equal(r.status, 'rejected'); assert.equal(r.package, undefined);
});

test('INT-026: cutover-extract maps open items from any source kind, stops on a status it cannot map, and keeps the items private', async () => {
  const { inflightExtract, shapeItem } = await import('../src/inflight.js');
  const cfg = { cutover: { sources: {
    job_change: { source: { kind: 'inline', rows: [{ id: 'JC1', st: 'In Progress', mgr: { id: 'M1' }, by: 'M1', emp: 'E9', pos: { id: 'P2' }, eff: '2026-07-15T00:00:00' }] },
                  fields: { workday_id: 'id', status: 'st', awaiting: 'mgr', requester: 'by', subject: 'emp' },
                  request: { position: 'pos', effective_date: 'eff' }, status_map: { 'In Progress': 'in_progress' } },
    delegation: { source: { kind: 'inline', rows: [{ id: 'D1', st: 'in_progress', a: 'M1', b: 'M2', f: '2026-06-01', t: '2026-08-01' }] },
                  fields: { workday_id: 'id', status: 'st', delegator: 'a', delegate: 'b', from: 'f', to: 't' } } } } };
  const written = {};
  const r = await inflightExtract({ wd: null }, cfg, { runId: 'go-live', keep: id => `/private/${id}`, write: (f, body) => { written[f] = JSON.parse(body); } });
  assert.deepEqual([r.status, r.extracted, r.by_kind], ['ok', 2, { job_change: 1, delegation: 1 }]);
  assert.ok(!JSON.stringify(r).includes('M1'));                                  // the report carries counts only
  const doc = written['/private/go-live/open_items.json'];
  assert.equal(doc.source, 'workday:open_items');
  assert.deepEqual(doc.items[0], { kind: 'job_change', workday_id: 'JC1', status: 'in_progress', awaiting: 'M1', requester: 'M1', subject: 'E9',
                                   request: { position: 'P2', effective_date: '2026-07-15' } });
  assert.deepEqual(doc.items[1], { kind: 'delegation', workday_id: 'D1', status: 'in_progress', delegator: 'M1', delegate: 'M2', from: '2026-06-01', to: '2026-08-01' });
  // A status the map does not name is never guessed: nothing is written.
  const bad = { cutover: { sources: { requisition: { source: { kind: 'inline', rows: [{ id: 'R', st: 'Successfully Completed' }] }, fields: { workday_id: 'id', status: 'st' } } } } };
  const none = {};
  const rb = await inflightExtract({ wd: null }, bad, { runId: 'x', keep: id => id, write: (f, b) => { none[f] = b; } });
  assert.deepEqual([rb.status, rb.unmapped_statuses, Object.keys(none).length], ['rejected', ['requisition: Successfully Completed'], 0]);
  await assert.rejects(inflightExtract({ wd: null }, { cutover: { sources: { timesheet: {} } } }, { runId: 'x' }), e => e.code === 'unknown_kind');
  await assert.rejects(inflightExtract({ wd: null }, cfg, { runId: '../x' }), e => e.code === 'bad_run_id');
  assert.equal(shapeItem('requisition', { s: 'Approved' }, { fields: { status: 's' }, status_map: { Approved: 'approved' } }).item.status, 'approved');
});
