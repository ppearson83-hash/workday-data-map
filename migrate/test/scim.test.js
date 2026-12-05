// INT-041: the generic SCIM 2.0 connector against a fake SCIM server. No network, no secrets.
import test from 'node:test';
import assert from 'node:assert/strict';
import { ScimClient, scim, scimConfig, loadScimPack, scimRunConfig, toScim, patchOps, fromScim, mergeEmails } from '../src/targets/scim.js';
import { checkAdapter } from '../src/adapter.js';
import { scopeHash, scopeProblems, loadRegister, signedOff } from '../src/peoplescope.js';

const BASE = 'https://acme.scim.example/scim/v2';
const env = { SCIM_BASE_URL: BASE, SCIM_TOKEN: 'tok', SCIM_ALLOWED_HOSTS: 'acme.scim.example', MIGRATE_WRITE_ENABLED: 'true', SCIM_PAGE_SIZE: '2' };

// A SCIM server in memory: /ServiceProviderConfig, paged /Users, POST with userName uniqueness, and PATCH replace on
// the paths the adapter sends. `ignoreCount` returns 3 users a page whatever count asked for, as some servers do.
export function fakeScim({ users = [], patch = true, ignoreCount = false, fail = {}, throttleOnce = false } = {}) {
  const db = users.map((u, i) => ({ id: `u${i + 1}`, ...u })), log = [];
  let n = db.length, throttled = !throttleOnce;
  const res = (status, body) => ({ ok: status < 400, status, json: async () => body, text: async () => (body == null ? '' : JSON.stringify(body)) });
  const err = (status, scimType) => res(status, { schemas: ['urn:ietf:params:scim:api:messages:2.0:Error'], status: String(status), ...(scimType ? { scimType } : {}), detail: 'refused' });
  const fetch = async (url, init = {}) => {
    const method = init.method || 'GET', u = new URL(url);
    log.push(`${method} ${u.pathname}`);
    assert.equal(init.redirect, 'error');
    if (init.headers?.Authorization !== 'Bearer tok') return err(401);
    const path = u.pathname.replace('/scim/v2', '');
    if (path === '/ServiceProviderConfig') return res(200, { patch: { supported: patch }, filter: { supported: true } });
    if (path === '/Users' && method === 'GET') {
      if (!throttled) { throttled = true; return err(429); }
      const start = Number(u.searchParams.get('startIndex') || 1), count = ignoreCount ? 3 : Number(u.searchParams.get('count') ?? 100);
      const page = db.slice(start - 1, start - 1 + count);
      return res(200, { schemas: ['urn:ietf:params:scim:api:messages:2.0:ListResponse'], totalResults: db.length, startIndex: start, itemsPerPage: page.length, Resources: page });
    }
    if (path === '/Users' && method === 'POST') {
      const b = JSON.parse(init.body);
      if (fail[b.externalId]) return err(400, fail[b.externalId]);
      if (db.some(x => x.userName === b.userName)) return err(409, 'uniqueness');
      const rec = { ...b, id: `u${++n}` }; db.push(rec); return res(201, rec);
    }
    let m;
    if ((m = /^\/Users\/([^/]+)$/.exec(path)) && method === 'GET') {
      const cur = db.find(x => x.id === decodeURIComponent(m[1]));
      return cur ? res(200, cur) : err(404);
    }
    if ((m = /^\/Users\/([^/]+)$/.exec(path)) && method === 'PATCH') {
      if (!patch) return err(501);
      const cur = db.find(x => x.id === decodeURIComponent(m[1]));
      if (!cur) return err(404);
      const b = JSON.parse(init.body);
      assert.deepEqual(b.schemas, ['urn:ietf:params:scim:api:messages:2.0:PatchOp']);
      for (const op of b.Operations) {
        assert.equal(op.op, 'replace');
        if (op.path === 'name.givenName' || op.path === 'name.familyName') cur.name = { ...(cur.name || {}), [op.path.slice(5)]: op.value };
        else cur[op.path] = op.value;
      }
      return res(200, cur);
    }
    return err(404);
  };
  return { fetch, db, log, writes: () => log.filter(l => !l.startsWith('GET')) };
}

const staged = [
  { worker_number: '21001', given: 'Ada', family: 'Lin', work_email: 'Ada@Example.test', business_title: 'Payroll Lead', status: 'active' },
  { worker_number: '21002', given: 'Bo', family: 'Ng', work_email: '', status: 'terminated' },
  { worker_number: '21003', given: '', family: 'Mensah', work_email: 'kofi@example.test', status: 'on_leave' },
  { worker_number: '21004', given: 'Ines', family: 'Roe', work_email: 'ines@example.test', status: 'terminated' },
];
const employee = { id: 'employee' };
const client = (fake, opt = {}) => new ScimClient(scimConfig(env), { fetch: fake.fetch, readOnly: false, sleep: async () => {}, ...opt });

test('the SCIM pack maps only staged columns to known User attributes and is a complete five-call adapter', () => {
  const pack = loadScimPack();
  const cap = checkAdapter(scim(client(fakeScim()), pack)).capabilities();
  assert.deepEqual([cap.target, cap.entities.employee.resource, cap.entities.employee.key], ['scim', 'User', 'externalId']);
  const blueprint = new Set(['worker_number', 'given', 'family', 'work_email', 'business_title', 'status']);
  for (const f of pack.entities[0].staging_fields) assert.ok(blueprint.has(f.src), `${f.dst} reads ${f.src}`);
  assert.throws(() => scimConfig({}), e => e.code === 'scim_not_configured' && /SCIM_BASE_URL, SCIM_TOKEN/.test(e.message));
  assert.throws(() => scimConfig({ ...env, SCIM_BASE_URL: 'http://acme.scim.example/scim/v2' }), e => e.code === 'scim_not_configured');
  assert.throws(() => scimConfig({ ...env, SCIM_BASE_URL: 'https://u:p@acme.scim.example/scim/v2' }), e => e.code === 'scim_not_configured');
  assert.throws(() => scimConfig({ ...env, SCIM_ALLOWED_HOSTS: 'other.example' }), e => e.code === 'app_not_allowed');
});

test('the SCIM people scope passes the sensitivity register and ships unsigned', async () => {
  const { loadConfig } = await import('../src/run.js');
  const { STAGER_READS } = await import('../src/stage.js');
  const pack = loadScimPack(), cfg = loadConfig();
  const emp = cfg.entities.find(e => e.id === 'employee');
  const v = { entities: [{ ...emp, fields: [], staging_fields: pack.entities[0].staging_fields }] };
  assert.deepEqual(scopeProblems(v, pack.people_scope, loadRegister(), STAGER_READS), []);
  // A staged field mapped to an excluded column is caught by the register check, not only the allow list.
  const wider = { ...pack.people_scope, entities: { employee: { ...pack.people_scope.entities.employee, fields: { ...pack.people_scope.entities.employee.fields, title: 'core.compensation.amount' } } } };
  const reg = new Map([...loadRegister(), ['core.compensation.amount', 'compensation']]);
  assert.deepEqual(scopeProblems(v, wider, reg, STAGER_READS), ['entity employee: staged field title maps to core.compensation.amount, class compensation, which is excluded']);
  // Each customer's HR owner signs it for the app they name; until then no real load runs.
  assert.equal(pack.people_scope.sign_off, null);
  assert.equal(signedOff(pack.people_scope), false);
  assert.notEqual(scopeHash(pack.people_scope), cfg.people_scope.sign_off.scope);
  const { cfg: run, entities } = scimRunConfig(cfg, pack);
  assert.deepEqual([run.people_scope.target, entities], ['scim', ['employee']]);
  assert.throws(() => scimRunConfig(cfg, pack, ['customer']), e => e.code === 'not_in_connector');
});

test('plan, apply and a rerun that writes nothing; changes go as PATCH; leavers are deactivated, never deleted', async () => {
  // One user already in the app with no externalId: never matched, never touched.
  const fake = fakeScim({ users: [{ userName: 'admin@example.test', name: { familyName: 'Admin' }, active: true }], throttleOnce: true });
  const a = scim(client(fake));
  await a.open();
  const ins = await a.inspect();
  assert.deepEqual([ins.status, ins.patch_supported, ins.objects.User], ['ok', true, { count: 1, linked: 0 }]);

  const p1 = await a.plan(employee, staged);
  // 21002 has no work email, so no userName: rejected, not sent.
  assert.deepEqual(p1.counts, { source: 4, create: 3, update: 0, skip: 0, reject: 1, in_target: 0 });
  assert.deepEqual(p1.rejects.map(r => r.code), ['required']);
  assert.equal(fake.writes().length, 0, 'a plan writes nothing');
  const d1 = await a.apply(employee, p1);
  assert.deepEqual([d1.create, d1.update, d1.failed], [3, 0, []]);
  const byExt = x => fake.db.find(u => u.externalId === x);
  assert.deepEqual([byExt('21001').userName, byExt('21001').name, byExt('21001').emails, byExt('21001').title, byExt('21001').active],
    ['ada@example.test', { givenName: 'Ada', familyName: 'Lin' }, [{ value: 'ada@example.test', type: 'work', primary: true }], 'Payroll Lead', true]);
  assert.deepEqual([byExt('21003').active, byExt('21003').name, 'title' in byExt('21003')], [true, { familyName: 'Mensah' }, false], 'on leave stays active; blanks are not sent');
  assert.equal(byExt('21004').active, false, 'a leaver loads as inactive');
  assert.deepEqual(await a.reconcile(employee, p1.actions.map(x => x.key)), { check: 'count', entity: 'employee', status: 'pass', source: 3, in_target: 3, missing: 0 });

  // Same rows again, across pages of 2: nothing to write.
  const before = fake.writes().length;
  const p2 = await a.plan(employee, staged);
  assert.deepEqual([p2.counts.skip, p2.counts.create, p2.counts.update, p2.counts.in_target], [3, 0, 0, 3]);
  await a.apply(employee, p2);
  assert.equal(fake.writes().length, before, 'a rerun writes nothing');

  // Ada leaves and changes title: one PATCH with only those two attributes. Nobody is deleted.
  const moved = staged.map(r => (r.worker_number === '21001' ? { ...r, status: 'terminated', business_title: 'Advisor' } : r));
  const p3 = await a.plan(employee, moved);
  assert.deepEqual([p3.counts.update, p3.counts.skip], [1, 2]);
  assert.deepEqual(Object.keys(p3.actions.find(x => x.action === 'update').payload).sort(), ['active', 'title']);
  const d3 = await a.apply(employee, p3);
  assert.deepEqual([d3.update, d3.failed], [1, []]);
  assert.deepEqual([byExt('21001').active, byExt('21001').title, fake.db.length], [false, 'Advisor', 4]);
  assert.ok(!fake.log.some(l => l.startsWith('DELETE')));
  assert.equal(fake.db[0].externalId, undefined, 'the app\'s own user is untouched');
});

test('a refused create is reported as a code, never a value; a server that ignores count still pages to the end', async () => {
  const fake = fakeScim({ ignoreCount: true, fail: { '21003': 'invalidValue' }, users: [{ userName: 'ines@example.test', externalId: 'other' }] });
  const a = scim(client(fake));
  const p = await a.plan(employee, staged);
  const d = await a.apply(employee, p);
  // 21003 is refused by the server; 21004's userName is already taken by another user.
  assert.deepEqual(d.failed, [{ key: '21003', action: 'create', status: 400, code: 'invalidValue' }, { key: '21004', action: 'create', status: 409, code: 'uniqueness' }]);
  assert.ok(!JSON.stringify(d).includes('@'), 'no email in the result');
  const r = await a.reconcile(employee, p.actions.map(x => x.key));
  assert.deepEqual([r.status, r.missing], ['fail', 2]);
  // 6 users in pages of 3 whatever count asked for.
  for (let i = 0; i < 4; i++) fake.db.push({ id: `x${i}`, userName: `x${i}@example.test`, externalId: `9${i}` });
  assert.equal((await client(fake).listUsers()).length, 6);
});

test('the client is read-only unless asked, writes need MIGRATE_WRITE_ENABLED, and the token goes to listed hosts only', async () => {
  const fake = fakeScim();
  const ro = scim(new ScimClient(scimConfig(env), { fetch: fake.fetch, sleep: async () => {} }));
  const p = await ro.plan(employee, staged);
  const d = await ro.apply(employee, p);
  assert.deepEqual([d.create, d.failed.length], [0, 3]);
  assert.equal(fake.writes().length, 0);
  const off = new ScimClient(scimConfig({ ...env, MIGRATE_WRITE_ENABLED: '' }), { fetch: fake.fetch, readOnly: false });
  await assert.rejects(off.createUser({}), e => e.code === 'writes_disabled');
  const moved = new ScimClient({ ...scimConfig(env), baseUrl: 'https://evil.example/scim/v2' }, { fetch: fake.fetch });
  const n = fake.log.length;
  await assert.rejects(moved.listUsers(), e => e.code === 'app_not_allowed');
  assert.equal(fake.log.length, n, 'nothing was sent');
  // An app with no PATCH is flagged by inspect.
  assert.equal((await scim(client(fakeScim({ patch: false }))).inspect()).status, 'patch_unsupported');
});

test('User shapes: create body, PATCH operations and the flat read-back agree', () => {
  const p = { externalId: '1', userName: 'a@x.test', givenName: 'A', familyName: 'B', email: 'a@x.test', title: 'T', active: true };
  const u = toScim(p);
  assert.deepEqual(fromScim({ ...u, id: 'z' }), { ...p, id: 'z' });
  assert.deepEqual(patchOps({ givenName: 'C', email: 'c@x.test' }), [{ op: 'replace', path: 'name.givenName', value: 'C' }, { op: 'replace', path: 'emails', value: [{ value: 'c@x.test', type: 'work', primary: true }] }]);
  assert.throws(() => patchOps({ password: 'x' }), e => e.code === 'bad_pack');
});

test('a changed work email keeps every other address the user has in the app', async () => {
  const personal = { value: 'ada.home@example.test', type: 'home' };
  const fake = fakeScim({ users: [{ externalId: '21001', userName: 'ada@example.test', name: { givenName: 'Ada', familyName: 'Lin' }, title: 'Payroll Lead', active: true,
    emails: [personal, { value: 'ada@example.test', type: 'work', primary: true }] }] });
  const a = scim(client(fake));
  const rows = [{ ...staged[0], work_email: 'ada.lin@example.test' }];
  const p = await a.plan(employee, rows);
  assert.deepEqual(Object.keys(p.actions[0].payload).sort(), ['email', 'userName']);
  assert.deepEqual((await a.apply(employee, p)).failed, []);
  assert.deepEqual(fake.db[0].emails, [{ value: 'ada.lin@example.test', type: 'work', primary: true }, { ...personal, primary: false }]);
  assert.deepEqual(mergeEmails(undefined, 'x@y.test'), [{ value: 'x@y.test', type: 'work', primary: true }]);
  assert.deepEqual(mergeEmails([{ value: 'a@y.test', primary: true }, { value: 'X@y.test', type: 'other' }, { value: 'b@y.test', type: 'home', $ref: 'r', display: 'B' }], 'x@y.test'),
    [{ value: 'x@y.test', type: 'work', primary: true }, { value: 'b@y.test', type: 'home', display: 'B', primary: false }]);
});

test('a user id from the app that is not a plain id is never put in a URL', async () => {
  const fake = fakeScim({ users: [{ externalId: '21001', userName: 'ada@example.test', name: { familyName: 'Lin' }, active: true }] });
  fake.db[0].id = '..';
  const a = scim(client(fake));
  const p = await a.plan(employee, [staged[0]]);
  assert.equal(p.counts.update, 1);
  const d = await a.apply(employee, p);
  assert.deepEqual(d.failed, [{ key: '21001', action: 'update', status: undefined, code: 'bad_target_id' }]);
  assert.equal(fake.writes().length, 0);
});
