// INT-039: the HubSpot connector against a fake HubSpot. No network, no secrets.
import test from 'node:test';
import assert from 'node:assert/strict';
import { HubSpotClient, hubspot, hubspotConfig, loadHubSpotPack, hubspotRunConfig, plainHsId, HUBSPOT_API } from '../src/targets/hubspot.js';
import { checkAdapter } from '../src/adapter.js';
import { validatePack } from '../src/packs.js';
import { scopeHash, scopeProblems, loadRegister, signedOff } from '../src/peoplescope.js';

const env = { HUBSPOT_TOKEN: 'pat-test', MIGRATE_WRITE_ENABLED: 'true', HUBSPOT_PAGE_SIZE: '2', HUBSPOT_WRITE_GAP_MS: '0' };

// HubSpot in memory: objects listed with limit/after, properties as strings, batch upsert by a unique property, PATCH,
// and the property definitions inspect reads. Contacts hold email unique, as HubSpot does.
function fakeHubSpot({ records = {}, props = null, fail = {}, throttleOnce = false, batchErrorOn = null } = {}) {
  let n = 100;
  const db = { companies: [], contacts: [] }, log = [];
  for (const [o, rows] of Object.entries(records)) for (const p of rows) db[o].push({ id: String(++n), properties: { ...p } });
  const have = props || { companies: ['name', 'workday_customer_number'], contacts: ['firstname', 'lastname', 'email', 'jobtitle', 'workday_worker_number', 'workday_active'] };
  let throttled = !throttleOnce;
  const res = (status, body) => ({ ok: status < 400, status, headers: new Headers(), json: async () => body, text: async () => (body == null ? '' : JSON.stringify(body)) });
  const err = (status, category) => res(status, { status: 'error', category, message: 'Contact already exists. Existing ID: 1 email ada@example.test', correlationId: 'x' });
  const str = p => Object.fromEntries(Object.entries(p).map(([k, v]) => [k, v == null ? null : String(v)]));
  const fetch = async (url, init = {}) => {
    const method = init.method || 'GET', u = new URL(url);
    log.push(`${method} ${u.pathname}`);
    assert.equal(u.origin, HUBSPOT_API);
    assert.equal(init.redirect, 'error');
    if (init.headers?.Authorization !== 'Bearer pat-test') return err(401, 'INVALID_AUTHENTICATION');
    if (!throttled) { throttled = true; return err(429, 'RATE_LIMITS'); }
    let m;
    if ((m = /^\/crm\/v3\/properties\/(\w+)\/(\w+)$/.exec(u.pathname))) return have[m[1]]?.includes(m[2]) ? res(200, { name: m[2] }) : err(404, 'OBJECT_NOT_FOUND');
    if ((m = /^\/crm\/v3\/objects\/(\w+)$/.exec(u.pathname)) && method === 'GET') {
      const all = db[m[1]], lim = Number(u.searchParams.get('limit')), after = Number(u.searchParams.get('after') || 0);
      const names = (u.searchParams.get('properties') || '').split(',').filter(Boolean);
      const page = all.slice(after, after + lim).map(r => ({ id: r.id, properties: str(Object.fromEntries(names.map(k => [k, r.properties[k] ?? null]))), archived: false }));
      return res(200, { results: page, ...(after + lim < all.length ? { paging: { next: { after: String(after + lim) } } } : {}) });
    }
    if ((m = /^\/crm\/v3\/objects\/(\w+)\/batch\/upsert$/.exec(u.pathname)) && method === 'POST') {
      const { inputs } = JSON.parse(init.body);
      assert.equal(inputs.length, 1);
      const { idProperty, id, properties } = inputs[0];
      assert.ok(have[m[1]].includes(idProperty), 'the id property must exist');
      assert.ok(!(idProperty in properties), 'the key goes in id, not the properties');
      if (fail[id]) return err(400, fail[id]);
      if (id === batchErrorOn) return res(207, { status: 'COMPLETE', results: [], numErrors: 1, errors: [{ status: 'error', category: 'VALIDATION_ERROR', message: `bad ${id}` }] });
      const cur = db[m[1]].find(r => r.properties[idProperty] === id);
      if (m[1] === 'contacts' && properties.email && db.contacts.some(r => r !== cur && r.properties.email === properties.email)) return err(409, 'CONFLICT');
      if (cur) { Object.assign(cur.properties, properties); return res(200, { status: 'COMPLETE', results: [{ id: cur.id, new: false }] }); }
      const rec = { id: String(++n), properties: { ...properties, [idProperty]: id } }; db[m[1]].push(rec);
      return res(200, { status: 'COMPLETE', results: [{ id: rec.id, new: true }] });
    }
    if ((m = /^\/crm\/v3\/objects\/(\w+)\/([^/]+)$/.exec(u.pathname)) && method === 'PATCH') {
      const by = u.searchParams.get('idProperty'), key = decodeURIComponent(m[2]);
      assert.ok(by, 'updates are addressed by the Workday id property');
      const cur = db[m[1]].find(r => r.properties[by] === key);
      if (!cur) return err(404, 'OBJECT_NOT_FOUND');
      Object.assign(cur.properties, JSON.parse(init.body).properties);
      return res(200, { id: cur.id, properties: str(cur.properties) });
    }
    return err(405, 'MISSING_SCOPES');
  };
  return { fetch, db, log, writes: () => log.filter(l => !l.startsWith('GET')) };
}

const workers = [
  { worker_number: '21001', given: 'Ada', family: 'Lin', work_email: 'Ada@Example.test', business_title: 'Payroll Lead', status: 'active' },
  { worker_number: '21002', given: 'Bo', family: '', work_email: 'bo@example.test', status: 'terminated' },
  { worker_number: '21003', given: '', family: 'Mensah', work_email: 'kofi@example.test', status: 'on_leave' },
  { worker_number: '21004', given: 'Ines', family: 'Roe', work_email: '', status: 'terminated' },
];
const customers = [{ party_number: 'C-1', name: 'Northwind' }, { party_number: 'C-2', name: 'Contoso' }, { party_number: 'C-3', name: 'Fabrikam' }];
const employee = { id: 'employee' }, customer = { id: 'customer' };
const client = (fake, opt = {}) => new HubSpotClient(hubspotConfig(env), { fetch: fake.fetch, readOnly: false, sleep: async () => {}, ...opt });

test('the HubSpot pack is a valid connector pack and a complete five-call adapter; the token is required', () => {
  const pack = loadHubSpotPack();
  assert.deepEqual(validatePack(pack), []);
  const cap = checkAdapter(hubspot(client(fakeHubSpot()), pack)).capabilities();
  assert.deepEqual([cap.target, cap.entities.customer.resource, cap.entities.employee.key], ['hubspot', 'companies', 'workday_worker_number']);
  assert.throws(() => hubspotConfig({}), e => e.code === 'hubspot_not_configured');
  assert.equal(hubspotConfig({ HUBSPOT_TOKEN: 'x', HUBSPOT_PAGE_SIZE: '500' }).pageSize, 100, 'HubSpot pages hold at most 100');
});

test('the HubSpot people scope passes the sensitivity register and ships unsigned', async () => {
  const { loadConfig } = await import('../src/run.js');
  const { STAGER_READS } = await import('../src/stage.js');
  const pack = loadHubSpotPack(), cfg = loadConfig();
  const v = { entities: cfg.entities.filter(e => ['employee', 'customer'].includes(e.id)).map(e => ({ ...e, fields: [], staging_fields: pack.entities.find(p => p.id === e.id).staging_fields })) };
  assert.deepEqual(scopeProblems(v, pack.people_scope, loadRegister(), STAGER_READS), []);
  assert.equal(signedOff(pack.people_scope), false);
  assert.notEqual(scopeHash(pack.people_scope), cfg.people_scope.sign_off.scope);
  const { cfg: run, entities } = hubspotRunConfig(cfg, pack);
  assert.deepEqual([run.people_scope.target, entities], ['hubspot', ['customer', 'employee']]);
  assert.throws(() => hubspotRunConfig(cfg, pack, ['vendor']), e => e.code === 'not_in_connector');
});

test('inspect names the properties to set up first', async () => {
  const fake = fakeHubSpot({ props: { companies: ['name'], contacts: ['firstname', 'lastname', 'email', 'jobtitle'] } });
  const ins = await hubspot(client(fake)).inspect();
  assert.equal(ins.status, 'setup_needed');
  assert.deepEqual(ins.setup_missing, ['companies.workday_customer_number', 'contacts.workday_worker_number', 'contacts.workday_active']);
  const ok = await hubspot(client(fakeHubSpot({ records: { companies: [{ name: 'Own co' }] } }))).inspect();
  assert.deepEqual([ok.status, ok.objects.companies, ok.objects.contacts], ['ok', { count: 1, linked: 0 }, { count: 0, linked: 0 }]);
});

test('plan, apply and a rerun that writes nothing, across pages; changes go as one PATCH; leavers are marked, never deleted', async () => {
  // A company and a contact the account already has with no Workday id: never matched or changed.
  const fake = fakeHubSpot({ records: { companies: [{ name: 'Own co' }], contacts: [{ lastname: 'Owner', email: 'owner@example.test' }] }, throttleOnce: true });
  const a = hubspot(client(fake));
  await a.open();
  const pc = await a.plan(customer, customers);
  assert.deepEqual(pc.counts, { source: 3, create: 3, update: 0, skip: 0, reject: 0, in_target: 0 });
  assert.deepEqual((await a.apply(customer, pc)).failed, []);
  const pe = await a.plan(employee, workers);
  // 21002 has no family name: rejected. 21004 has no work email, which HubSpot does not need: it loads.
  assert.deepEqual([pe.counts.create, pe.counts.reject], [3, 1]);
  assert.equal(fake.writes().length, 3, 'a plan writes nothing');
  const de = await a.apply(employee, pe);
  assert.deepEqual([de.create, de.failed], [3, []]);
  const c = k => fake.db.contacts.find(r => r.properties.workday_worker_number === k)?.properties;
  assert.deepEqual(c('21001'), { firstname: 'Ada', lastname: 'Lin', email: 'ada@example.test', jobtitle: 'Payroll Lead', workday_active: 'true', workday_worker_number: '21001' });
  assert.deepEqual([c('21003').workday_active, 'firstname' in c('21003'), c('21004').workday_active, 'email' in c('21004')], ['true', false, 'false', false]);
  assert.deepEqual(await a.reconcile(employee, pe.actions.map(x => x.key)), { check: 'count', entity: 'employee', status: 'pass', source: 3, in_target: 3, missing: 0 });

  // Same rows again, read back as strings over pages of 2: nothing to write.
  const before = fake.writes().length;
  for (const [ent, rows] of [[customer, customers], [employee, workers]]) {
    const p = await a.plan(ent, rows);
    assert.deepEqual([p.counts.create, p.counts.update], [0, 0]);
    await a.apply(ent, p);
  }
  assert.equal(fake.writes().length, before, 'a rerun writes nothing');

  // Ada leaves and changes title: one PATCH with those two properties. Nothing is deleted.
  const moved = workers.map(r => (r.worker_number === '21001' ? { ...r, status: 'terminated', business_title: 'Advisor' } : r));
  const p3 = await a.plan(employee, moved);
  const up = p3.actions.find(x => x.action === 'update');
  assert.deepEqual(Object.keys(up.payload).sort(), ['jobtitle', 'workday_active']);
  assert.deepEqual((await a.apply(employee, p3)).failed, []);
  assert.deepEqual([c('21001').workday_active, c('21001').jobtitle, fake.db.contacts.length, fake.db.companies.length], ['false', 'Advisor', 4, 4]);
  assert.ok(!fake.log.some(l => l.startsWith('DELETE')));
  assert.equal(fake.db.contacts[0].properties.workday_worker_number, undefined, 'the account\'s own contact is untouched');
});

test('refused writes are reported as a category, never the message, which can quote a value', async () => {
  const fake = fakeHubSpot({ records: { contacts: [{ lastname: 'Other', email: 'kofi@example.test' }] }, fail: { '21004': 'VALIDATION_ERROR' }, batchErrorOn: '21001' });
  const a = hubspot(client(fake));
  const p = await a.plan(employee, workers);
  const d = await a.apply(employee, p);
  assert.deepEqual(d.failed, [
    { key: '21001', action: 'create', status: 207, code: 'VALIDATION_ERROR' },
    { key: '21003', action: 'create', status: 409, code: 'CONFLICT' },
    { key: '21004', action: 'create', status: 400, code: 'VALIDATION_ERROR' }]);
  assert.ok(!JSON.stringify(d).includes('@'), 'no email in the result');
  assert.deepEqual((await a.reconcile(employee, p.actions.map(x => x.key))).missing, 3);
});

test('the client is read-only unless asked, writes need MIGRATE_WRITE_ENABLED, and ids and objects are checked', async () => {
  const fake = fakeHubSpot();
  const ro = hubspot(new HubSpotClient(hubspotConfig(env), { fetch: fake.fetch, sleep: async () => {} }));
  const d = await ro.apply(customer, await ro.plan(customer, customers));
  assert.deepEqual([d.create, d.failed.length], [0, 3]);
  assert.equal(fake.writes().length, 0);
  const off = new HubSpotClient(hubspotConfig({ ...env, MIGRATE_WRITE_ENABLED: '' }), { fetch: fake.fetch, readOnly: false });
  await assert.rejects(off.upsert('companies', 'workday_customer_number', 'C-1', {}), e => e.code === 'writes_disabled');
  const w = client(fake);
  await assert.rejects(w.update('companies', '../../properties/companies', {}), e => e.code === 'bad_target_id');
  await assert.rejects(w.list('deals', ['x']), e => e.code === 'bad_pack');
  await assert.rejects(w.update('companies', '101', {}, { idProperty: 'workday_customer_number', key: '..' }), e => e.code === 'key_not_addressable');
  await assert.rejects(w.upsert('companies', 'bad name', 'C-1', {}), e => e.code === 'bad_pack');
  assert.ok(!fake.log.some(l => l.includes('deals') || l.includes('properties/companies')));
  assert.deepEqual([plainHsId('123'), plainHsId('12a'), plainHsId('')], [true, false, false]);
});

test('writes are spaced to stay under the rate limit', async () => {
  const waits = [];
  const fake = fakeHubSpot();
  const hs = new HubSpotClient(hubspotConfig({ ...env, HUBSPOT_WRITE_GAP_MS: '120' }), { fetch: fake.fetch, readOnly: false, sleep: async ms => { waits.push(ms); } });
  const a = hubspot(hs);
  await a.apply(customer, await a.plan(customer, customers));
  assert.equal(waits.length >= 2, true, 'the second and third writes waited');
  assert.ok(waits.every(ms => ms > 0 && ms <= 120));
});

test('an update finds its record by the Workday id, so a record whose id was cleared since the plan is not changed', async () => {
  const fake = fakeHubSpot({ records: { companies: [{ name: 'Old name', workday_customer_number: 'C-1' }] } });
  const a = hubspot(client(fake));
  const p = await a.plan(customer, customers.slice(0, 1));
  assert.equal(p.actions[0].action, 'update');
  fake.db.companies[0].properties.workday_customer_number = '';
  const d = await a.apply(customer, p);
  assert.deepEqual(d.failed, [{ key: 'C-1', action: 'update', status: 404, code: 'OBJECT_NOT_FOUND' }]);
  assert.equal(fake.db.companies[0].properties.name, 'Old name');
});

test('a page with no results list or a cursor that does not move stops the list; a long rate limit is not waited out', async () => {
  const page = body => async () => ({ ok: true, status: 200, headers: new Headers(), text: async () => JSON.stringify(body) });
  const hs = f => new HubSpotClient(hubspotConfig(env), { fetch: f, sleep: async () => {} });
  await assert.rejects(hs(page({ oops: 1 })).list('companies', ['name']), e => e.code === 'hubspot_bad_page');
  assert.equal((await hs(page({ results: [{ id: '1', properties: {} }] })).list('companies', ['name'])).length, 1);
  let calls = 0;
  const same = async () => ({ ok: true, status: 200, headers: new Headers(), text: async () => JSON.stringify({ results: [{ id: String(++calls), properties: {} }], paging: { next: { after: 'X' } } }) });
  await assert.rejects(hs(same).list('companies', ['name']), e => e.code === 'hubspot_bad_page');
  assert.equal(calls, 2);
  const daily = async () => ({ ok: false, status: 429, headers: new Headers({ 'retry-after': '3600' }), text: async () => '{}' });
  await assert.rejects(hs(daily).list('companies', ['name']), e => e.status === 429 && e.bcCode === 'RATE_LIMITS');
  // An upsert that does not answer with exactly one record is a failure.
  const empty = async () => ({ ok: true, status: 200, headers: new Headers(), text: async () => JSON.stringify({ status: 'COMPLETE', results: [] }) });
  const w = new HubSpotClient(hubspotConfig(env), { fetch: empty, readOnly: false, sleep: async () => {} });
  await assert.rejects(w.upsert('companies', 'workday_customer_number', 'C-1', {}), e => e.bcCode === 'batch_error');
});

test('an entity the pack writes to contacts is held to the people scope, whatever its id', async () => {
  const { loadConfig } = await import('../src/run.js');
  const { isPersonEntity } = await import('../src/peoplescope.js');
  const pack = loadHubSpotPack();
  const odd = { ...pack, entities: pack.entities.map(e => (e.id === 'customer' ? { ...e, target: { ...e.target, resource: 'contacts' } } : e)) };
  // Mapped to contacts, customer is checked against the people scope, which does not list it: refused.
  assert.throws(() => hubspotRunConfig(loadConfig(), odd), e => e.code === 'people_scope_problem' && /entity customer/.test(e.message));
  const { cfg: normal } = hubspotRunConfig(loadConfig(), pack);
  assert.equal(isPersonEntity(normal.entities.find(e => e.id === 'customer'), pack.people_scope), false);
});
