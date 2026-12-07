// INT-045: staged supervisory organisations become ServiceNow departments (cmn_department), against a fake instance.
// Synthetic rows only (SEC-003): no network, no secrets. The masters run through a real staging build runs only where
// Postgres is reachable through PG* variables.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { ServiceNowClient, servicenow, snConfig, loadServiceNowPack, servicenowRunConfig, fromDepartment } from '../src/targets/servicenow.js';
import { STAGERS, READERS } from '../src/stage.js';
import { loadConfig, masters } from '../src/run.js';

const INSTANCE = 'https://dev00000.service-now.example';
const env = { SN_INSTANCE_URL: INSTANCE, SN_CLIENT_ID: 'cid', SN_CLIENT_SECRET: 'sec', SN_ALLOWED_HOSTS: 'dev00000.service-now.example', MIGRATE_WRITE_ENABLED: 'true', SN_PAGE_SIZE: '2' };

let seq = 0;
const sysId = () => (++seq).toString(16).padStart(32, 'b');

// The Table API on cmn_department, as the instance answers it: values as strings, a reference (parent) as the
// referenced record's sys_id, X-Total-Count on lists. Any other table is refused, so a stray write would show.
function fakeInstance({ departments = [], fail = {} } = {}) {
  const db = departments.map(d => ({ sys_id: sysId(), ...d })), log = [];
  const res = (status, body, headers = {}) => ({ ok: status < 400, status, headers: new Headers(headers), json: async () => body, text: async () => (body == null ? '' : JSON.stringify(body)) });
  const asStrings = r => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, v == null ? '' : String(v)]));
  const fetch = async (url, init = {}) => {
    const method = init.method || 'GET', u = new URL(url);
    log.push(`${method} ${u.pathname}`);
    if (u.pathname === '/oauth_token.do') return res(200, { access_token: 'tok1' });
    // Users have their own tests; here the instance has none.
    if (method === 'GET' && u.pathname === '/api/now/table/sys_user') return res(200, { result: [] }, { 'x-total-count': '0' });
    if (!u.pathname.startsWith('/api/now/table/cmn_department')) return res(400, null);
    const id = u.pathname.slice('/api/now/table/cmn_department/'.length);
    if (method === 'GET' && !id) {
      const q = u.searchParams.get('sysparm_query') || '';
      const rows = (q.startsWith('idISNOTEMPTY') ? db.filter(d => d.id) : db).sort((a, b) => (a.sys_id < b.sys_id ? -1 : 1));
      const off = Number(u.searchParams.get('sysparm_offset') || 0), lim = Number(u.searchParams.get('sysparm_limit') || 10000);
      const fields = (u.searchParams.get('sysparm_fields') || '').split(',').filter(Boolean);
      return res(200, { result: rows.slice(off, off + lim).map(r => asStrings(Object.fromEntries(fields.map(f => [f, r[f]])))) }, { 'x-total-count': String(rows.length) });
    }
    const b = init.body ? JSON.parse(init.body) : {};
    if (b.parent && !db.some(d => d.sys_id === b.parent)) return res(400, { error: { message: `Invalid reference ${b.parent}` } });
    if (method === 'POST' && !id) {
      if (fail[b.id]) return res(fail[b.id], { error: { message: `Insert of ${b.name} failed` } });
      const rec = { ...b, sys_id: sysId() }; db.push(rec); return res(201, { result: asStrings(rec) });
    }
    if (method === 'PATCH' && id) {
      const cur = db.find(x => x.sys_id === id);
      if (!cur) return res(404, null);
      Object.assign(cur, b); return res(200, { result: asStrings(cur) });
    }
    return res(405, null);
  };
  return { fetch, db, log, writes: () => log.filter(l => !l.startsWith('GET') && !l.endsWith('/oauth_token.do')) };
}

const client = fake => new ServiceNowClient(snConfig(env), { fetch: fake.fetch, readOnly: false, sleep: async () => {} });
const organization = { id: 'organization' };
// What the staging run hands the connector: the reader's rows, parents first.
const tree = [
  { code: 'ORG-3', name: 'Payroll', parent_code: 'ORG-2' }, { code: 'ORG-1', name: 'Northwind Group', parent_code: '' },
  { code: 'ORG-2', name: 'Finance', parent_code: 'ORG-1' }, { code: 'ORG-4', name: 'Sales', parent_code: 'ORG-1' },
];
const stagedRows = t => READERS.organization({ 'core.org_unit': STAGERS.organization(t).tables.org_unit });

test('the pack maps staged organisations to cmn_department on id, and the run config reads them from staged_sources', () => {
  const pack = loadServiceNowPack();
  const cap = servicenow(client(fakeInstance()), pack).capabilities();
  assert.deepEqual(cap.entities.organization, { resource: 'cmn_department', key: 'id', fields: ['id', 'name', 'parent'], from_staging: true });
  assert.ok(!pack.people_scope.entities.organization, 'departments are not worker data');
  const cfg = loadConfig();
  assert.ok(!cfg.entities.some(e => e.id === 'organization'), 'Business Central does not run organisations');
  const { cfg: run, entities } = servicenowRunConfig(cfg, pack);
  assert.deepEqual(entities, ['organization', 'employee'], 'departments run ahead of users');
  const org = run.entities.find(e => e.id === 'organization');
  assert.deepEqual([org.source, org.target, org.fields], [cfg.staged_sources.organization.source, { resource: 'cmn_department', key: 'id' }, []]);
  assert.deepEqual(servicenowRunConfig(cfg, pack, ['organization']).entities, ['organization']);
  assert.throws(() => servicenowRunConfig({ ...cfg, staged_sources: {} }, pack), e => e.code === 'no_source');
  assert.deepEqual(fromDepartment({ sys_id: 's', id: 'ORG-1', name: 'N', parent: '', dept_head: 'never' }), { code: 'ORG-1', name: 'N', parent: '', id: 's' });
});

test('departments are created parents first, a rerun writes nothing, and a move is one PATCH of the parent', async () => {
  // The instance's own department (no id) is never listed, matched or changed. ORG-1 is already there, renamed.
  const fake = fakeInstance({ departments: [{ name: 'IT' }, { id: 'ORG-1', name: 'Northwind' }] });
  const a = servicenow(client(fake));
  const ins = await a.inspect();
  assert.deepEqual([ins.status, ins.objects.cmn_department], ['ok', { count: 2, linked: 1 }]);
  const rows = stagedRows(tree);
  const p1 = await a.plan(organization, rows);
  assert.deepEqual(p1.counts, { source: 4, create: 3, update: 1, skip: 0, reject: 0, in_target: 1 });
  assert.deepEqual(p1.actions.find(x => x.action === 'update').payload, { name: 'Northwind Group' });
  assert.equal(fake.writes().length, 0, 'a plan writes nothing');
  const d1 = await a.apply(organization, p1);
  assert.deepEqual([d1.create, d1.update, d1.failed], [3, 1, []]);
  const byId = x => fake.db.find(d => d.id === x);
  // Payroll's parent, Finance, was created in the same apply: it is found by its code.
  assert.deepEqual([byId('ORG-2').parent, byId('ORG-3').parent, byId('ORG-4').parent], [byId('ORG-1').sys_id, byId('ORG-2').sys_id, byId('ORG-1').sys_id]);
  assert.equal(byId('ORG-1').parent, undefined, 'an update sends only what changed');
  assert.deepEqual(await a.reconcile(organization, p1.actions.map(x => x.key)), { check: 'count', entity: 'organization', status: 'pass', source: 4, in_target: 4, missing: 0 });

  const before = fake.writes().length;
  const p2 = await a.plan(organization, rows);
  assert.deepEqual([p2.counts.skip, p2.counts.create, p2.counts.update], [4, 0, 0], 'parents read back as codes, so nothing differs');
  await a.apply(organization, p2);
  assert.equal(fake.writes().length, before, 'a rerun writes nothing');

  const moved = stagedRows(tree.map(r => (r.code === 'ORG-3' ? { ...r, parent_code: 'ORG-4' } : r)));
  const p3 = await a.plan(organization, moved);
  assert.deepEqual(p3.actions.filter(x => x.action === 'update').map(x => [x.key, x.payload]), [['ORG-3', { parent: 'ORG-4' }]]);
  await a.apply(organization, p3);
  assert.equal(byId('ORG-3').parent, byId('ORG-4').sys_id);
  assert.deepEqual([fake.db[0].name, 'id' in fake.db[0], fake.db.length], ['IT', false, 5]);
  assert.ok(!fake.log.some(l => l.startsWith('DELETE')));
});

test('a parent not on the instance fails that department by code, sending nothing; a parent that is not ours is replaced', async () => {
  const fake = fakeInstance({ departments: [{ name: 'IT' }] });
  fake.db.push({ sys_id: sysId(), id: 'ORG-4', name: 'Sales', parent: fake.db[0].sys_id });
  const a = servicenow(client(fake));
  // ORG-2 names ORG-1, which neither the rows nor the instance have.
  const p = await a.plan(organization, [{ org_code: 'ORG-2', name: 'Finance', parent_code: 'ORG-1' }, { org_code: 'ORG-4', name: 'Sales', parent_code: '' }]);
  assert.deepEqual(p.actions.map(x => [x.key, x.action]), [['ORG-2', 'create'], ['ORG-4', 'update']]);
  const d = await a.apply(organization, p);
  assert.deepEqual(d.failed, [{ key: 'ORG-2', action: 'create', status: undefined, code: 'parent_not_found' }]);
  assert.ok(!fake.log.includes('POST /api/now/table/cmn_department'), 'nothing was sent for it');
  assert.equal(fake.db.find(x => x.id === 'ORG-4').parent, '', 'Sales moves out from under the instance\'s own department');
  // A refused create reports the status, never the message, which can quote a name.
  const f2 = fakeInstance({ fail: { 'ORG-1': 403 } });
  const d2 = await servicenow(client(f2)).apply(organization, await servicenow(client(f2)).plan(organization, stagedRows(tree.slice(1, 2))));
  assert.deepEqual(d2.failed, [{ key: 'ORG-1', action: 'create', status: 403, code: 'http_403' }]);
});

test('a department id on two departments is refused, not written to one of them, nor used as a parent', async () => {
  const fake = fakeInstance({ departments: [{ id: 'ORG-1', name: 'A' }, { id: ' ORG-1', name: 'B' }] });
  const p = await servicenow(client(fake)).plan(organization, stagedRows(tree.slice(1, 2)));
  assert.deepEqual([p.rejects.map(r => r.code), p.actions.length, p.counts.reject], [['duplicate_in_target'], 0, 1]);
  // Nor is either of them used as a parent.
  const kids = await servicenow(client(fake)).plan(organization, [{ org_code: 'ORG-2', name: 'Finance', parent_code: 'ORG-1' }]);
  const d = await servicenow(client(fake)).apply(organization, kids);
  assert.deepEqual(d.failed.map(f => f.code), ['parent_not_found']);
});

test('a masters run carries staged organisations to departments, through a stager and reader, rejects first', async () => {
  const pack = loadServiceNowPack(), fake = fakeInstance();
  const { cfg, entities } = servicenowRunConfig(loadConfig(), pack, ['organization']);
  const wd = { wql: async () => tree.map(r => ({ ...r })) };
  // The stager and reader without a database: the database build is the next test.
  const stage = (e, rows) => { const s = STAGERS[e.id](rows); return { rows: READERS[e.id]({ 'core.org_unit': s.tables.org_unit }), source_rows: rows.length, info: { stage_rejects: s.rejects } }; };
  const r = await masters({ wd }, cfg, { entities, apply: true, via: 'staging', target: servicenow(client(fake), pack), stage });
  assert.equal(r.status, 'ok');
  assert.deepEqual([r.steps[0].applied.create, r.steps[0].reconcile.status], [4, 'pass']);
  // A broken tree stops before anything is written.
  const f2 = fakeInstance();
  const bad = { wql: async () => [...tree, { code: 'ORG-9', name: 'Orphan', parent_code: 'ORG-404' }] };
  const r2 = await masters({ wd: bad }, cfg, { entities, apply: true, via: 'staging', target: servicenow(client(f2), pack), stage });
  assert.deepEqual([r2.status, r2.steps[0].rejects.staging_org_parent_not_in_rows, f2.writes().length], ['stopped', 1, 0]);
});

const pg = () => { try { execFileSync('psql', ['-X', '-q', '-d', 'postgres', '-c', 'select 1'], { stdio: 'ignore' }); return !!process.env.PGHOST; } catch { return false; } };

test('the same run through a real staging build writes the same departments', { skip: !pg() && 'no Postgres on PGHOST' }, async () => {
  const pack = loadServiceNowPack(), fake = fakeInstance();
  const { cfg, entities } = servicenowRunConfig(loadConfig(), pack, ['organization']);
  const r = await masters({ wd: { wql: async () => tree.map(x => ({ ...x })) } }, cfg, { entities, apply: true, via: 'staging', runId: 'sn-org-test', target: servicenow(client(fake), pack) });
  assert.equal(r.status, 'ok');
  assert.equal(r.steps[0].staging.tables['core.org_unit'].rows, 4);
  assert.deepEqual(fake.db.map(d => d.id).sort(), ['ORG-1', 'ORG-2', 'ORG-3', 'ORG-4']);
});
