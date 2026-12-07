// INT-040: the ServiceNow connector against a fake instance. No network, no secrets.
import test from 'node:test';
import assert from 'node:assert/strict';
import { ServiceNowClient, servicenow, snConfig, loadServiceNowPack, servicenowRunConfig, fromServiceNow, plainSysId } from '../src/targets/servicenow.js';
import { checkAdapter } from '../src/adapter.js';
import { validatePack } from '../src/packs.js';
import { scopeHash, scopeProblems, loadRegister, signedOff } from '../src/peoplescope.js';

const INSTANCE = 'https://dev00000.service-now.example';
const env = { SN_INSTANCE_URL: INSTANCE, SN_CLIENT_ID: 'cid', SN_CLIENT_SECRET: 'sec', SN_ALLOWED_HOSTS: 'dev00000.service-now.example', MIGRATE_WRITE_ENABLED: 'true', SN_PAGE_SIZE: '2' };

let seq = 0;
const sysId = () => (++seq).toString(16).padStart(32, 'a');

// A ServiceNow instance in memory: /oauth_token.do, and the Table API on sys_user with sysparm_offset paging,
// X-Total-Count, POST and PATCH. Values come back as strings, as the Table API returns them. `capLimit` returns at
// most that many rows a page whatever the limit asked for; `expireOnce` refuses the first token once.
function fakeInstance({ users = [], fail = {}, throttleOnce = false, capLimit = 0, expireOnce = false, noTotal = false } = {}) {
  const db = users.map(u => ({ sys_id: sysId(), active: 'true', ...u })), log = [];
  let throttled = !throttleOnce, tokens = 0, expired = !expireOnce;
  const res = (status, body, headers = {}) => ({ ok: status < 400, status, headers: new Headers(headers), json: async () => body, text: async () => (body == null ? '' : JSON.stringify(body)) });
  const asStrings = r => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, v == null ? '' : String(v)]));
  const ours = r => r.employee_number != null && r.employee_number !== '';
  const fetch = async (url, init = {}) => {
    const method = init.method || 'GET', u = new URL(url);
    log.push(`${method} ${u.pathname}`);
    assert.equal(init.redirect, 'error');
    if (u.pathname === '/oauth_token.do') {
      const b = new URLSearchParams(String(init.body));
      if (b.get('grant_type') !== 'client_credentials' || b.get('client_id') !== 'cid' || b.get('client_secret') !== 'sec') return res(401, { error: 'access_denied' });
      return res(200, { access_token: `tok${++tokens}`, token_type: 'Bearer', expires_in: 1799 });
    }
    if (!/^Bearer tok\d+$/.test(init.headers?.Authorization || '')) return res(401, { error: { message: 'User Not Authenticated' } });
    if (!expired) { expired = true; return res(401, { error: { message: 'token expired' } }); }
    // Departments (INT-045) have their own tests; here the instance has none.
    if (method === 'GET' && u.pathname === '/api/now/table/cmn_department') return res(200, { result: [] }, { 'x-total-count': '0' });
    assert.equal(u.pathname.startsWith('/api/now/table/sys_user'), true);
    const id = u.pathname.slice('/api/now/table/sys_user/'.length);
    if (method === 'GET' && !id) {
      if (!throttled) { throttled = true; return res(429, null); }
      const q = u.searchParams.get('sysparm_query') || '';
      const rows = (q.startsWith('employee_numberISNOTEMPTY') ? db.filter(ours) : db).sort((a, b) => (a.sys_id < b.sys_id ? -1 : 1));
      const off = Number(u.searchParams.get('sysparm_offset') || 0);
      const lim = Math.min(Number(u.searchParams.get('sysparm_limit') || 10000), capLimit || Infinity);
      const fields = (u.searchParams.get('sysparm_fields') || '').split(',').filter(Boolean);
      const page = rows.slice(off, off + lim).map(r => asStrings(fields.length ? Object.fromEntries(fields.map(f => [f, r[f]])) : r));
      return res(200, { result: page }, noTotal ? {} : { 'x-total-count': String(rows.length) });
    }
    if (method === 'POST' && !id) {
      const b = JSON.parse(init.body);
      if (fail[b.employee_number]) return res(fail[b.employee_number], { error: { message: `Operation against ${b.user_name} failed` } });
      if (db.some(x => x.user_name === b.user_name)) return res(403, { error: { message: `Unique key violation: ${b.user_name}` } });
      const rec = { ...b, sys_id: sysId() }; db.push(rec); return res(201, { result: asStrings(rec) });
    }
    if (method === 'PATCH' && id) {
      const cur = db.find(x => x.sys_id === id);
      if (!cur) return res(404, { error: { message: 'No Record found' } });
      Object.assign(cur, JSON.parse(init.body));
      return res(200, { result: asStrings(cur) });
    }
    return res(405, null);
  };
  return { fetch, db, log, writes: () => log.filter(l => !l.startsWith('GET') && !l.endsWith('/oauth_token.do')) };
}

const staged = [
  { worker_number: '21001', given: 'Ada', family: 'Lin', work_email: 'Ada@Example.test', business_title: 'Payroll Lead', status: 'active' },
  { worker_number: '21002', given: 'Bo', family: 'Ng', work_email: '', status: 'terminated' },
  { worker_number: '21003', given: '', family: 'Mensah', work_email: 'kofi@example.test', status: 'on_leave' },
  { worker_number: '21004', given: 'Ines', family: 'Roe', work_email: 'ines@example.test', status: 'terminated' },
];
const employee = { id: 'employee' };
const client = (fake, opt = {}) => new ServiceNowClient(snConfig(env), { fetch: fake.fetch, readOnly: false, sleep: async () => {}, ...opt });

test('the ServiceNow pack is a valid connector pack and a complete five-call adapter; settings are checked', () => {
  const pack = loadServiceNowPack();
  assert.deepEqual(validatePack(pack), []);
  const cap = checkAdapter(servicenow(client(fakeInstance()), pack)).capabilities();
  assert.deepEqual([cap.target, cap.entities.employee.resource, cap.entities.employee.key], ['servicenow', 'sys_user', 'employee_number']);
  assert.throws(() => snConfig({}), e => e.code === 'servicenow_not_configured' && /SN_INSTANCE_URL, SN_CLIENT_ID, SN_CLIENT_SECRET/.test(e.message));
  assert.throws(() => snConfig({ ...env, SN_INSTANCE_URL: 'http://dev00000.service-now.example' }), e => e.code === 'servicenow_not_configured');
  assert.throws(() => snConfig({ ...env, SN_INSTANCE_URL: 'https://u:p@dev00000.service-now.example' }), e => e.code === 'servicenow_not_configured');
  assert.throws(() => snConfig({ ...env, SN_INSTANCE_URL: `${INSTANCE}/api/now` }), e => e.code === 'servicenow_not_configured');
  assert.throws(() => snConfig({ ...env, SN_ALLOWED_HOSTS: 'other.example' }), e => e.code === 'instance_not_allowed');
  assert.equal(snConfig({ ...env, SN_INSTANCE_URL: `${INSTANCE}/` }).instanceUrl, INSTANCE);
});

test('the ServiceNow people scope passes the sensitivity register and ships unsigned', async () => {
  const { loadConfig } = await import('../src/run.js');
  const { STAGER_READS } = await import('../src/stage.js');
  const pack = loadServiceNowPack(), cfg = loadConfig();
  const emp = cfg.entities.find(e => e.id === 'employee');
  const v = { entities: [{ ...emp, fields: [], staging_fields: pack.entities[0].staging_fields }] };
  assert.deepEqual(scopeProblems(v, pack.people_scope, loadRegister(), STAGER_READS), []);
  assert.equal(pack.people_scope.sign_off, null);
  assert.equal(signedOff(pack.people_scope), false);
  assert.notEqual(scopeHash(pack.people_scope), cfg.people_scope.sign_off.scope);
  const { cfg: run, entities } = servicenowRunConfig(cfg, pack);
  assert.deepEqual([run.people_scope.target, entities], ['servicenow', ['organization', 'employee']]);
  assert.throws(() => servicenowRunConfig(cfg, pack, ['customer']), e => e.code === 'not_in_connector');
});

test('plan, apply and a rerun that writes nothing; changes go as one PATCH; leavers are deactivated, never deleted', async () => {
  // One user already on the instance with no employee number: never listed, matched or touched.
  const fake = fakeInstance({ users: [{ user_name: 'admin', last_name: 'Administrator' }], throttleOnce: true });
  const a = servicenow(client(fake));
  await a.open();
  const ins = await a.inspect();
  assert.deepEqual([ins.status, ins.objects.sys_user], ['ok', { count: 1, linked: 0 }]);

  const p1 = await a.plan(employee, staged);
  // 21002 has no work email, so no user ID: rejected, not sent.
  assert.deepEqual(p1.counts, { source: 4, create: 3, update: 0, skip: 0, reject: 1, in_target: 0 });
  assert.equal(fake.writes().length, 0, 'a plan writes nothing');
  const d1 = await a.apply(employee, p1);
  assert.deepEqual([d1.create, d1.update, d1.failed], [3, 0, []]);
  const byNo = x => fake.db.find(u => u.employee_number === x);
  const ada = byNo('21001');
  assert.deepEqual([ada.user_name, ada.first_name, ada.last_name, ada.email, ada.title, ada.active], ['ada@example.test', 'Ada', 'Lin', 'ada@example.test', 'Payroll Lead', true]);
  assert.deepEqual([byNo('21003').active, 'first_name' in byNo('21003'), 'title' in byNo('21003')], [true, false, false], 'on leave stays active; blanks are not sent');
  assert.equal(byNo('21004').active, false, 'a leaver loads as inactive');
  assert.deepEqual(await a.reconcile(employee, p1.actions.map(x => x.key)), { check: 'count', entity: 'employee', status: 'pass', source: 3, in_target: 3, missing: 0 });

  // Same rows again, across pages of 2, read back as strings: nothing to write.
  const before = fake.writes().length;
  const p2 = await a.plan(employee, staged);
  assert.deepEqual([p2.counts.skip, p2.counts.create, p2.counts.update, p2.counts.in_target], [3, 0, 0, 3]);
  await a.apply(employee, p2);
  assert.equal(fake.writes().length, before, 'a rerun writes nothing');

  // Ada leaves and changes title: one PATCH with only those two fields. Nobody is deleted.
  const moved = staged.map(r => (r.worker_number === '21001' ? { ...r, status: 'terminated', business_title: 'Advisor' } : r));
  const p3 = await a.plan(employee, moved);
  assert.deepEqual([p3.counts.update, p3.counts.skip], [1, 2]);
  assert.deepEqual(Object.keys(p3.actions.find(x => x.action === 'update').payload).sort(), ['active', 'title']);
  const d3 = await a.apply(employee, p3);
  assert.deepEqual([d3.update, d3.failed], [1, []]);
  assert.deepEqual([byNo('21001').active, byNo('21001').title, fake.db.length], [false, 'Advisor', 4]);
  assert.ok(!fake.log.some(l => l.startsWith('DELETE')));
  assert.equal(fake.db[0].employee_number, undefined, 'the instance\'s own user is untouched');
});

test('a refused create is reported as a status code, never the message, which can quote a value', async () => {
  const fake = fakeInstance({ fail: { '21003': 400 }, users: [{ user_name: 'ines@example.test', employee_number: 'other' }] });
  const a = servicenow(client(fake));
  const p = await a.plan(employee, staged);
  const d = await a.apply(employee, p);
  assert.deepEqual(d.failed, [{ key: '21003', action: 'create', status: 400, code: 'http_400' }, { key: '21004', action: 'create', status: 403, code: 'http_403' }]);
  assert.ok(!JSON.stringify(d).includes('@'), 'no email in the result');
  const r = await a.reconcile(employee, p.actions.map(x => x.key));
  assert.deepEqual([r.status, r.missing], ['fail', 2]);
});

test('paging ends whether the instance caps the limit or sends no total', async () => {
  const users = Array.from({ length: 7 }, (_, i) => ({ user_name: `u${i}@example.test`, employee_number: `9${i}` }));
  // Asks for 2 a page, gets 1: X-Total-Count still walks to the end.
  assert.equal((await client(fakeInstance({ users, capLimit: 1 })).listUsers()).length, 7);
  // No total: a short page is the last.
  assert.equal((await client(fakeInstance({ users, noTotal: true })).listUsers()).length, 7);
  const capped = new ServiceNowClient(snConfig(env), { fetch: fakeInstance({ users, capLimit: 1 }).fetch, sleep: async () => {}, maxPages: 3 });
  await assert.rejects(capped.listUsers(), e => e.code === 'servicenow_too_many_pages');
});

test('an expired token signs in again once; a bad secret stops at sign-in', async () => {
  const fake = fakeInstance({ users: [{ user_name: 'a', employee_number: '1' }], expireOnce: true });
  assert.equal((await client(fake).listUsers()).length, 1);
  assert.equal(fake.log.filter(l => l.endsWith('/oauth_token.do')).length, 2);
  const bad = new ServiceNowClient(snConfig({ ...env, SN_CLIENT_SECRET: 'wrong' }), { fetch: fakeInstance().fetch });
  await assert.rejects(servicenow(bad).open(), e => e.code === 'servicenow_sign_in_failed' && e.status === 401 && !/wrong/.test(e.message));
});

test('the client is read-only unless asked, writes need MIGRATE_WRITE_ENABLED, and the secret goes to the listed host only', async () => {
  const fake = fakeInstance();
  const ro = servicenow(new ServiceNowClient(snConfig(env), { fetch: fake.fetch, sleep: async () => {} }));
  const p = await ro.plan(employee, staged);
  const d = await ro.apply(employee, p);
  assert.deepEqual([d.create, d.failed.length, d.failed[0].code], [0, 3, null]);
  assert.equal(fake.writes().length, 0);
  const off = new ServiceNowClient(snConfig({ ...env, MIGRATE_WRITE_ENABLED: '' }), { fetch: fake.fetch, readOnly: false });
  await assert.rejects(off.createUser({}), e => e.code === 'writes_disabled');
  const moved = new ServiceNowClient({ ...snConfig(env), instanceUrl: 'https://evil.example' }, { fetch: fake.fetch });
  const n = fake.log.length;
  await assert.rejects(moved.auth(), e => e.code === 'instance_not_allowed');
  await assert.rejects(moved.listUsers(), e => e.code === 'instance_not_allowed');
  assert.equal(fake.log.length, n, 'nothing was sent');
});

test('a sys_id from the instance that is not 32 hex characters is never put in a URL', async () => {
  const fake = fakeInstance({ users: [{ user_name: 'ada@example.test', employee_number: '21001', last_name: 'Lin' }] });
  fake.db[0].sys_id = '../../sys_properties/x';
  const a = servicenow(client(fake));
  const p = await a.plan(employee, staged.slice(0, 1));
  assert.equal(p.counts.update, 1);
  const d = await a.apply(employee, p);
  assert.deepEqual(d.failed, [{ key: '21001', action: 'update', status: undefined, code: 'bad_target_id' }]);
  assert.ok(!fake.log.some(l => l.startsWith('PATCH')));
  assert.deepEqual([plainSysId('a'.repeat(32)), plainSysId('A'.repeat(32)), plainSysId('a'.repeat(31))], [true, false, false]);
  assert.deepEqual(fromServiceNow({ sys_id: 'x', employee_number: '1', active: 'false', password: 'never' }), { employee_number: '1', user_name: undefined, first_name: undefined, last_name: undefined, email: undefined, title: undefined, active: false, id: 'x' });
});

test('a worker number on two users is refused, not written to one of them; keys read back are trimmed', async () => {
  const fake = fakeInstance({ users: [
    { user_name: 'a1', employee_number: '21001', last_name: 'Lin' }, { user_name: 'a2', employee_number: '21001', last_name: 'Lin' },
    { user_name: 'kofi@example.test', employee_number: ' 21003', last_name: 'Mensah', email: 'kofi@example.test', active: 'true' }] });
  const a = servicenow(client(fake));
  const p = await a.plan(employee, [staged[0], staged[2]]);
  assert.deepEqual(p.rejects.map(r => r.code), ['duplicate_in_target']);
  assert.deepEqual([p.counts.reject, p.counts.create, p.actions.map(x => x.key)], [1, 0, ['21003']]);
  assert.equal(p.actions[0].action, 'skip', 'the trimmed key matched, so no duplicate is created');
  // With no X-Total-Count from a real Headers object, paging still walks past the first page.
  const many = Array.from({ length: 5 }, (_, i) => ({ user_name: `u${i}`, employee_number: `9${i}` }));
  assert.equal((await client(fakeInstance({ users: many, noTotal: true })).listUsers()).length, 5);
  assert.equal(await client(fakeInstance({ users: many, noTotal: true })).countUsers(), null);
});
