// INT-038: the prebuilt Salesforce connector against a fake Salesforce org. No network, no secrets.
import test from 'node:test';
import assert from 'node:assert/strict';
import { SalesforceClient, salesforce, sfConfig, loadSalesforcePack } from '../src/targets/salesforce.js';
import { checkAdapter } from '../src/adapter.js';
import { scopeHash, scopeProblems, loadRegister, signedOff } from '../src/peoplescope.js';

const INSTANCE = 'https://acme-dev-ed.develop.my.salesforce.com';
const env = { SF_LOGIN_URL: 'https://login.example', SF_CLIENT_ID: 'id', SF_CLIENT_SECRET: 'secret', SF_ALLOWED_HOSTS: 'login.example,acme-dev-ed.develop.my.salesforce.com', MIGRATE_WRITE_ENABLED: 'true' };

// A Salesforce org in memory: token, describe, SOQL (the shapes the adapter sends) and PATCH by Id or external ID.
export function fakeSalesforce({ fields = { Contact: ['Id', 'FirstName', 'LastName', 'Email', 'Title', 'Workday_Worker_Number__c', 'Workday_Active__c'], Account: ['Id', 'Name', 'Workday_Customer_Number__c'] }, pageSize = 2, fail = {} } = {}) {
  const db = { Contact: [], Account: [] }, log = [];
  let n = 0;
  const json = (status, body) => ({ ok: status < 400, status, json: async () => body, text: async () => (body == null ? '' : JSON.stringify(body)) });
  const fetch = async (url, init = {}) => {
    const method = init.method || 'GET', u = new URL(url);
    log.push(`${method} ${u.pathname}`);
    if (u.pathname === '/services/oauth2/token') {
      const p = new URLSearchParams(String(init.body));
      return p.get('client_secret') === 'secret' ? json(200, { access_token: 'tok', instance_url: INSTANCE }) : json(400, { error: 'invalid_client' });
    }
    if (init.headers?.Authorization !== 'Bearer tok') return json(401, [{ errorCode: 'INVALID_SESSION_ID', message: 'no' }]);
    let m;
    if ((m = /\/sobjects\/(\w+)\/describe$/.exec(u.pathname))) return json(200, { fields: (fields[m[1]] || []).map(name => ({ name })) });
    if (u.pathname.endsWith('/query') || /\/query\/next-/.test(u.pathname)) {
      let rows, offset = 0;
      if ((m = /next-(\w+)-(\d+)-(.*)$/.exec(u.pathname))) { offset = Number(m[2]); rows = JSON.parse(decodeURIComponent(m[3])); }
      else {
        const q = u.searchParams.get('q');
        const s = /^SELECT (.+) FROM (\w+) WHERE (\w+) (!= null|IN \((.*)\))$/.exec(q);
        if (!s) return json(400, [{ errorCode: 'MALFORMED_QUERY', message: q }]);
        const [, cols, obj, key, , list] = s;
        const want = list === undefined ? null : new Set([...list.matchAll(/'((?:[^'\\]|\\.)*)'/g)].map(x => x[1].replace(/\\(.)/g, '$1')));
        if (cols === 'COUNT()') return json(200, { totalSize: db[obj].filter(r => r[key] != null).length, done: true, records: [] });
        for (const c of cols.split(', ')) if (!fields[obj].includes(c)) return json(400, [{ errorCode: 'INVALID_FIELD', message: c }]);
        rows = db[obj].filter(r => r[key] != null && (!want || want.has(String(r[key])))).map(r => Object.fromEntries(cols.split(', ').map(c => [c, r[c] ?? null])));
      }
      const page = rows.slice(offset, offset + pageSize), done = offset + pageSize >= rows.length;
      return json(200, { totalSize: rows.length, done, records: page, ...(done ? {} : { nextRecordsUrl: `/services/data/v62.0/query/next-x-${offset + pageSize}-${encodeURIComponent(JSON.stringify(rows))}` }) });
    }
    if (method === 'PATCH' && (m = /\/sobjects\/(\w+)\/(\w+__c)\/(.+)$/.exec(u.pathname))) {
      const [, obj, key, raw] = m, value = decodeURIComponent(raw), body = JSON.parse(init.body);
      if (key in body) return json(400, [{ errorCode: 'INVALID_FIELD', message: 'external id in body' }]);
      if (fail[value]) return json(400, [{ errorCode: fail[value], message: 'refused' }]);
      const cur = db[obj].find(r => String(r[key]) === value);
      if (cur) { Object.assign(cur, body); return json(200, { id: cur.Id, success: true, created: false }); }
      const rec = { Id: `003${String(++n).padStart(3, '0')}`, ...body, [key]: value }; db[obj].push(rec);
      return json(201, { id: rec.Id, success: true, created: true });
    }
    if (method === 'PATCH' && (m = /\/sobjects\/(\w+)\/(\w+)$/.exec(u.pathname))) {
      const cur = db[m[1]].find(r => r.Id === m[2]);
      if (!cur) return json(404, [{ errorCode: 'NOT_FOUND', message: 'gone' }]);
      Object.assign(cur, JSON.parse(init.body)); return json(204, null);
    }
    return json(404, [{ errorCode: 'NOT_FOUND', message: u.pathname }]);
  };
  return { fetch, db, log, writes: () => log.filter(l => !l.startsWith('GET') && !l.includes('oauth2')) };
}

const staged = [
  { worker_number: '21001', given: 'Ada', family: 'Lin', work_email: 'ada@example.test', business_title: 'Payroll Lead', status: 'active' },
  { worker_number: '21002', given: '', family: 'Ng', work_email: '', status: 'terminated' },
  { worker_number: '21003', given: 'Kofi', family: 'Mensah', work_email: 'kofi@example.test', status: 'on_leave' },
];
const employee = { id: 'employee' }, customer = { id: 'customer' };

test('the Salesforce pack maps only staged columns and is a complete five-call adapter', () => {
  const pack = loadSalesforcePack();
  const a = checkAdapter(salesforce(new SalesforceClient(sfConfig(env)), pack));
  const cap = a.capabilities();
  assert.deepEqual([cap.target, cap.entities.employee.resource, cap.entities.employee.key, cap.entities.customer.resource], ['salesforce', 'Contact', 'Workday_Worker_Number__c', 'Account']);
  // Every mapped source is a staged (blueprint) column, never a Workday field name.
  const blueprint = new Set(['worker_number', 'given', 'family', 'work_email', 'business_title', 'status', 'party_number', 'name']);
  for (const e of pack.entities) for (const f of e.staging_fields) assert.ok(blueprint.has(f.src), `${e.id}.${f.dst} reads ${f.src}`);
  // Every custom field the pack writes is in the setup list Phill follows in the org.
  const custom = pack.entities.flatMap(e => e.staging_fields.map(f => [e.target.resource, f.dst])).filter(([, f]) => f.endsWith('__c'));
  for (const [o, f] of custom) assert.ok(pack.setup.some(s => s.object === o && s.field === f), `${o}.${f} missing from setup`);
  assert.throws(() => sfConfig({}), e => e.code === 'salesforce_not_configured' && /SF_LOGIN_URL, SF_CLIENT_ID, SF_CLIENT_SECRET/.test(e.message));
  assert.throws(() => sfConfig({ ...env, SF_LOGIN_URL: 'http://plain' }), e => e.code === 'salesforce_not_configured');
});

test('the Salesforce people scope passes the sensitivity register, and its own sign-off matches it', async () => {
  const { loadConfig } = await import('../src/run.js');
  const { STAGER_READS } = await import('../src/stage.js');
  const pack = loadSalesforcePack(), cfg = loadConfig();
  const emp = cfg.entities.find(e => e.id === 'employee');
  const view = { entities: [{ ...emp, fields: [], staging_fields: pack.entities.find(e => e.id === 'employee').staging_fields }] };
  assert.deepEqual(scopeProblems(view, pack.people_scope, loadRegister(), STAGER_READS), []);
  assert.equal(pack.people_scope.target, 'salesforce');
  // The project owner signed it for the demo org (2026-12-04); a customer's HR owner signs their own. Unsigned is refused.
  if (pack.people_scope.sign_off) assert.equal(signedOff(pack.people_scope), true);
  assert.equal(signedOff({ ...pack.people_scope, sign_off: null }), false);
  // The BC sign-off id does not match it.
  assert.notEqual(scopeHash(pack.people_scope), cfg.people_scope.sign_off.scope);
});

test('plan, apply and a rerun that writes nothing; leavers are updated, never deleted', async () => {
  const fake = fakeSalesforce();
  const sf = new SalesforceClient(sfConfig(env), { fetch: fake.fetch, readOnly: false });
  const a = salesforce(sf);
  await a.open();
  const ins = await a.inspect();
  assert.deepEqual([ins.status, ins.setup_missing, ins.objects.Contact.count], ['ok', [], 0]);

  const p1 = await a.plan(employee, staged);
  assert.deepEqual(p1.counts, { source: 3, create: 3, update: 0, skip: 0, reject: 0, in_target: 0 });
  assert.equal(fake.writes().length, 0, 'a plan writes nothing');
  const d1 = await a.apply(employee, p1);
  assert.deepEqual([d1.create, d1.update, d1.failed], [3, 0, []]);
  assert.deepEqual(fake.db.Contact.map(r => [r.Workday_Worker_Number__c, r.LastName, r.Workday_Active__c]), [['21001', 'Lin', true], ['21002', 'Ng', false], ['21003', 'Mensah', true]]);
  assert.equal(fake.db.Contact.find(r => r.Workday_Worker_Number__c === '21002').Email, undefined, 'a blank email is not sent');
  // INT-042: the profile title goes to Contact.Title; a blank one is not sent.
  assert.deepEqual(fake.db.Contact.map(r => r.Title), ['Payroll Lead', undefined, undefined]);
  assert.deepEqual(await a.reconcile(employee, p1.actions.map(x => x.key)), { check: 'count', entity: 'employee', status: 'pass', source: 3, in_target: 3, missing: 0 });

  // Same rows again: every record is a skip, across more than one page of SOQL results.
  const before = fake.writes().length;
  const p2 = await a.plan(employee, staged);
  assert.deepEqual([p2.counts.skip, p2.counts.create, p2.counts.update], [3, 0, 0]);
  assert.equal((await a.apply(employee, p2)).create, 0);
  assert.equal(fake.writes().length, before);

  // A leaver: the contact is updated in place by its Id, with only the changed field.
  const left = staged.map(r => (r.worker_number === '21001' ? { ...r, status: 'terminated' } : r));
  const p3 = await a.plan(employee, left);
  assert.deepEqual([p3.counts.update, p3.actions.find(x => x.action === 'update').payload], [1, { Workday_Active__c: false }]);
  await a.apply(employee, p3);
  assert.deepEqual([fake.db.Contact.length, fake.db.Contact[0].Workday_Active__c], [3, false]);
  assert.ok(!fake.log.some(l => l.startsWith('DELETE')));

  // A row the mapping refuses is a reject, and is never sent.
  const p4 = await a.plan(employee, [...staged, { worker_number: '21004', given: 'No', family: '', status: 'active' }]);
  assert.deepEqual(p4.rejects.map(r => r.code), ['required']);
  const p5 = await a.plan(employee, [{ worker_number: '21005', family: 'Odd', status: 'retired' }]);
  assert.deepEqual(p5.rejects.map(r => r.code), ['unmapped_value']);

  // Customers go to Accounts by their own external ID.
  const c = await a.plan(customer, [{ party_number: 'C-1', name: 'Dunn Ltd' }]);
  await a.apply(customer, c);
  assert.deepEqual(fake.db.Account.map(r => [r.Workday_Customer_Number__c, r.Name]), [['C-1', 'Dunn Ltd']]);
  await assert.rejects(a.plan({ id: 'vendor' }, []), e => e.code === 'not_in_connector');
});

test('a failed write is reported by code only, and reconcile fails on a missing key', async () => {
  const fake = fakeSalesforce({ fail: { 21002: 'DUPLICATES_DETECTED' } });
  const a = salesforce(new SalesforceClient(sfConfig(env), { fetch: fake.fetch, readOnly: false }));
  const done = await a.apply(employee, await a.plan(employee, staged));
  assert.deepEqual([done.create, done.failed], [2, [{ key: '21002', action: 'create', status: 400, code: 'DUPLICATES_DETECTED' }]]);
  const r = await a.reconcile(employee, ['21001', '21002', "it's"]);
  assert.deepEqual([r.status, r.in_target, r.missing], ['fail', 1, 2]);
});

test('writes need --apply, MIGRATE_WRITE_ENABLED and an org on SF_ALLOWED_HOSTS', async () => {
  const run = async (e, readOnly) => { const fake = fakeSalesforce(); const a = salesforce(new SalesforceClient(sfConfig(e), { fetch: fake.fetch, readOnly })); const d = await a.apply(employee, await a.plan(employee, staged)); return [d.create, d.failed.map(f => f.code), fake.writes().length]; };
  // The refusal happens in the client before any request leaves; applyPlan records each refused row.
  const refused = async (e, readOnly, code) => {
    const fake = fakeSalesforce(); const sf = new SalesforceClient(sfConfig(e), { fetch: fake.fetch, readOnly });
    await assert.rejects(sf.upsert('Contact', 'Workday_Worker_Number__c', '1', { LastName: 'X' }), x => x.code === code);
    assert.equal(fake.writes().length, 0);
  };
  await refused(env, true, 'read_only');
  await refused({ ...env, MIGRATE_WRITE_ENABLED: '' }, false, 'writes_disabled');
  await refused({ ...env, SF_ALLOWED_HOSTS: 'login.example' }, false, 'org_not_allowed');
  assert.deepEqual(await run(env, false), [3, [], 3]);
});

test('inspect names the custom fields the org still needs', async () => {
  const fake = fakeSalesforce({ fields: { Contact: ['Id', 'FirstName', 'LastName', 'Email'], Account: ['Id', 'Name'] } });
  const a = salesforce(new SalesforceClient(sfConfig(env), { fetch: fake.fetch }));
  const ins = await a.inspect();
  assert.deepEqual([ins.status, ins.setup_missing, ins.objects.Contact.count], ['setup_needed', ['Contact.Workday_Worker_Number__c', 'Contact.Workday_Active__c', 'Account.Workday_Customer_Number__c'], null]);
  const bad = new SalesforceClient(sfConfig({ ...env, SF_CLIENT_SECRET: 'wrong' }), { fetch: fake.fetch });
  await assert.rejects(salesforce(bad).open(), e => e.code === 'salesforce_sign_in_failed' && !/wrong/.test(e.message));
});

test('masters runs Workday rows through staging into Salesforce, with the same people gate as every target', async () => {
  const { masters, loadConfig } = await import('../src/run.js');
  const { STAGERS, READERS } = await import('../src/stage.js');
  const stage = (e, rows, opt) => { const s = STAGERS[e.id](rows); return { rows: READERS[e.id]({ 'core.person': s.tables.person, 'core.employment': s.tables.employment, 'core.party': (s.tables.party || []).map(p => ({ ...p, roles: JSON.stringify(p.roles.slice(1, -1).split(',')) })) }), source_rows: rows.length, info: { run_id: opt.runId, tables: {}, stage_rejects: s.rejects, cannot_map: s.cannot_map } }; };
  const pack = loadSalesforcePack(), base = loadConfig();
  const inline = (id, rows) => ({ ...base.entities.find(x => x.id === id), source: { kind: 'inline', rows } });
  const people = [{ employeeID: '21001', legalName_FirstName: 'Ada', legalName_LastName: 'Lin', activeStatus: true }, { employeeID: '21002', legalName_LastName: 'Ng', activeStatus: false }];
  const ents = [inline('customer', [{ id: 'C-1', customer: { descriptor: 'Dunn' } }]), inline('employee', people)];
  const fake = fakeSalesforce();
  const target = salesforce(new SalesforceClient(sfConfig(env), { fetch: fake.fetch, readOnly: false }), pack);
  // Shipped unsigned: a dry run shows the plan, a real load stops before any worker reaches Salesforce.
  const cfg = { ...base, people_scope: { ...pack.people_scope, sign_off: null }, entities: ents };
  const dry = await masters({ bc: null, wd: {} }, cfg, { via: 'staging', stage, target });
  assert.deepEqual([dry.status, dry.steps.map(s => [s.entity, s.counts.create])], ['ok', [['customer', 1], ['employee', 2]]]);
  const unsigned = await masters({ bc: null, wd: {} }, cfg, { via: 'staging', stage, target, apply: true });
  assert.deepEqual([unsigned.reason, fake.db.Contact.length, fake.db.Account.length], ['people_scope_not_signed_off', 0, 1]);
  // The Business Central sign-off does not open Salesforce.
  const bcScope = await masters({ bc: null, wd: {} }, { ...cfg, people_scope: base.people_scope }, { via: 'staging', stage, target, apply: true });
  assert.equal(bcScope.reason, 'people_scope_names_another_target');
  // Signed for Salesforce: the workers load and read back.
  const signed = { ...pack.people_scope, sign_off: null }; signed.sign_off = { by: 'Test owner', date: '2026-01-01', record: 'test', scope: scopeHash(signed) };
  const done = await masters({ bc: null, wd: {} }, { ...cfg, people_scope: signed }, { via: 'staging', stage, target, apply: true });
  assert.deepEqual([done.status, done.steps.map(s => [s.entity, s.applied.create, s.reconcile.status])], ['ok', [['customer', 0, 'pass'], ['employee', 2, 'pass']]]);
  assert.deepEqual(fake.db.Contact.map(r => [r.Workday_Worker_Number__c, r.Workday_Active__c]), [['21001', true], ['21002', false]]);
});

test('the CLI runs Salesforce without Business Central settings and refuses commands it has no target for', async () => {
  const { run } = await import('../cli.mjs');
  await assert.rejects(run('history', { target: 'salesforce' }, env), e => e.code === 'target_command_unsupported');
  await assert.rejects(run('masters', { target: 'salesforce' }, { MIGRATE_PARAMS: { company: 'WD-CO' } }), e => e.code === 'salesforce_not_configured');
  const { loadConfig } = await import('../src/run.js');
  const { salesforceConfig } = await import('../src/targets/salesforce.js');
  assert.throws(() => salesforceConfig(loadConfig(), loadSalesforcePack(), ['vendor']), e => e.code === 'not_in_connector');
  assert.deepEqual(salesforceConfig(loadConfig(), loadSalesforcePack()).entities, ['employee', 'customer']);
});

test('an expired session signs in again once; a read over the API limit waits and retries; odd keys are refused', async () => {
  const fake = fakeSalesforce();
  let expired = 1, limited = 1, tokens = 0;
  const fetch = async (url, init = {}) => {
    if (url.includes('/oauth2/')) tokens++;
    if (url.includes('/sobjects/Contact/Workday_Worker_Number__c/') && expired-- > 0) return { ok: false, status: 401, json: async () => [], text: async () => '[{"errorCode":"INVALID_SESSION_ID","message":"expired"}]' };
    if (url.includes('/query') && limited-- > 0) return { ok: false, status: 403, json: async () => [], text: async () => '[{"errorCode":"REQUEST_LIMIT_EXCEEDED","message":"limit"}]' };
    return fake.fetch(url, init);
  };
  const slept = [];
  const a = salesforce(new SalesforceClient(sfConfig(env), { fetch, readOnly: false, sleep: async ms => slept.push(ms) }));
  const p = await a.plan(employee, [...staged, { worker_number: 'A/B', family: 'Slash', status: 'active' }]);
  assert.deepEqual([p.counts.create, p.counts.reject, p.rejects.map(r => r.code), slept.length], [3, 1, ['key_not_addressable'], 1]);
  const d = await a.apply(employee, p);
  assert.deepEqual([d.create, d.failed, tokens, fake.db.Contact.length], [3, [], 2, 3]);
  assert.equal((await a.inspect()).objects.Contact.count, 3);
});

test('the secret and the token only go to listed hosts: no redirects, no unlisted login or instance host', async () => {
  assert.throws(() => sfConfig({ ...env, SF_ALLOWED_HOSTS: 'acme-dev-ed.develop.my.salesforce.com' }), e => e.code === 'org_not_allowed');
  const seen = [];
  // A login host that answers with a redirect: the client sends redirect 'error' and refuses any 3xx it is handed.
  const redirecting = async (url, init = {}) => { seen.push([url, init.redirect]); return { ok: false, status: 307, json: async () => ({}), text: async () => '' }; };
  await assert.rejects(new SalesforceClient(sfConfig(env), { fetch: redirecting }).auth(), e => e.code === 'salesforce_sign_in_failed' && /redirected/.test(e.message));
  assert.deepEqual(seen, [['https://login.example/services/oauth2/token', 'error']]);
  // A token response naming an instance nobody listed: refused before the token is kept or any read is sent.
  const calls = [];
  const elsewhere = async (url, init = {}) => { calls.push(url); return { ok: true, status: 200, json: async () => ({ access_token: 'tok', instance_url: 'https://x.example' }), text: async () => '' }; };
  const sf = new SalesforceClient(sfConfig(env), { fetch: elsewhere });
  await assert.rejects(salesforce(sf).plan(employee, staged), e => e.code === 'org_not_allowed');
  assert.deepEqual([calls.length, sf.token, sf.instance], [1, null, null]);
  // Every API request also refuses redirects.
  const fake = fakeSalesforce(); const modes = [];
  const a = salesforce(new SalesforceClient(sfConfig(env), { fetch: (u, i = {}) => { modes.push(i.redirect); return fake.fetch(u, i); } }));
  await a.inspect();
  assert.ok(modes.length > 1 && modes.every(m => m === 'error'));
});
