// Tenant Atlas (AI-040): map-first routing, provenance on every result, signed history ingest and access-checked
// history reads, the /atlas/mcp resource. Workday is mocked; nothing here needs the network.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { handleLive, _setFetch, seal, config } from '../live.js';
import { memorySessionNamespace } from '../sessions.js';
import { _resetRateLimit, loadMap } from '../server.js';
import { ATLAS_TOOLS, ACCESS_LEVELS, needOf, sourcesFor, signIngest, verifyIngest, handleIngest, _setIngestOidcVerifier, INGEST_AUDIENCE, memoryHistoryNamespace, HistoryCore, checkPayload, summarise, apiOf } from '../atlas.js';
import SOURCES from '../atlas_sources.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const KEY = 'fake-atlas-ingest-key-'.repeat(2);
let HISTORY, SESSIONS;
const BASE = { LIVE_SEALING_KEY: 'test-'.repeat(8), WORKDAY_CLIENT_ID: 'wd-client', WORKDAY_CLIENT_SECRET: 'wd-secret-for-tests', WORKDAY_TENANT_URL: 'https://impl.example.myworkday.com/acme_dev', WORKDAY_SERVICES_HOST: 'impl-services1.example.myworkday.com', PUBLIC_BASE_URL: 'https://map.test', ATLAS_INGEST_KEY: KEY };
const envWith = (extra = {}) => ({ ...BASE, get LIVE_SESSIONS() { return SESSIONS; }, get ATLAS_HISTORY() { return HISTORY; }, ...extra });
const calls = [];
const SEEN = { allSecurityGroups: 984, allActiveEmployees: 40 }; // what the signed-in person can see, by WQL alias

beforeEach(() => {
  HISTORY = memoryHistoryNamespace(); SESSIONS = memorySessionNamespace(); calls.length = 0; _resetRateLimit();
  _setFetch(async (url, opts = {}) => {
    const u = new URL(url); calls.push({ path: u.pathname, method: opts.method || 'GET', query: u.searchParams.get('query') });
    const ok = (o) => ({ ok: true, status: 200, text: async () => JSON.stringify(o) });
    if (u.pathname === '/ccx/api/common/v1/acme_dev/workers/me') return ok({ id: 'owner1', descriptor: 'Owner' });
    if (u.pathname === '/ccx/api/wql/v1/acme_dev/data') {
      const alias = (u.searchParams.get('query').match(/FROM\s+([A-Za-z0-9_]+)/) || [])[1];
      if (!(alias in SEEN)) return { ok: false, status: 400, text: async () => '{"error":"invalid data source"}' };
      return ok({ total: SEEN[alias], data: [{ workdayID: 'x' }] });
    }
    return { ok: false, status: 404, text: async () => '{"error":"not found"}' };
  });
});

async function token(env) {
  const cfg = config(env), now = Math.floor(Date.now() / 1000), sid = 'atlas-session-' + Math.random().toString(36).slice(2, 12);
  await cfg.sessions.get(cfg.sessions.idFromName('tenant:' + cfg.tenant)).open({ sid, actor: 'unknown', agent: 'test', scope: 'tenant.read', created_at: now, expires_at: now + 3600 });
  return seal(cfg, 'access', { c: 'x', wa: 'WDA1', we: now + 600, sid, sc: 'r', sx: now + 3600, rg: 1 }, 600);
}
async function tool(env, name, args, p = '/atlas/mcp') {
  const t = await token(env);
  const r = await handleLive({ method: 'POST', route: 'mcp', path: p, query: {}, ip: 't', headers: { 'content-type': 'application/json', authorization: `Bearer ${t}` }, body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: args } }) }, env);
  assert.equal(r.status, 200, r.body);
  const res = JSON.parse(r.body).result;
  return { isError: res.isError, text: res.content[0].text, json: res.isError ? null : JSON.parse(res.content[0].text) };
}
const at = (hoursAgo) => new Date(Date.now() - hoursAgo * 3600_000).toISOString().replace(/\.\d+Z$/, 'Z');
function payload(run, when, value, extra = {}) {
  return { schema: 'atlas-points/1', run, at: when,
    series: [{ metric: 'rows:all_security_groups', label: 'All Security Groups', domain: 'security', wql_source: 'allSecurityGroups' },
      { metric: 'rows:all_active_employees', label: 'All Active Employees', domain: 'people', wql_source: 'allActiveEmployees' },
      { metric: 'rows:sign_ons', label: 'Sign-ons', domain: 'activity' }],
    points: [{ metric: 'rows:all_security_groups', value }, { metric: 'rows:all_active_employees', value: 66 }, { metric: 'rows:sign_ons', value: 56 }], ...extra };
}
async function ingest(env, p, sig) {
  const body = JSON.stringify(p);
  return handleIngest({ method: 'POST', body, headers: { 'x-atlas-signature': sig ?? signIngest(KEY, body) } }, env);
}

test('need is read from the question by keywords when not given', () => {
  assert.equal(needOf({ question: 'How has the number of security groups changed since last week?' }), 'trend');
  assert.equal(needOf({ question: 'how many suppliers are there' }), 'count');
  assert.equal(needOf({ question: 'who can see worker pay' }), 'security');
  assert.equal(needOf({ question: 'which fields does worker have' }), 'structure');
  assert.equal(needOf({ question: 'list the cost centers' }), 'records');
  assert.equal(needOf({ need: 'count', question: 'trend' }), 'count');
});

test('known sources stay in step with the daily snapshot and name real catalog tables', () => {
  const daily = JSON.parse(readFileSync(path.join(ROOT, 'timeline/requests/daily.json'), 'utf8')).items
    .filter(i => i.source && !String(i.filter || '').includes('{'))
    .map(i => ({ name: i.name, source: i.source, domain: i.domain, filter: i.filter || null }));
  assert.deepEqual(SOURCES.map(({ tables, ...s }) => s), daily, 'regenerate mcp/atlas_sources.js from timeline/requests/daily.json');
  const m = loadMap();
  for (const s of SOURCES) for (const t of s.tables) assert.ok(m.idx.table.has(t), `${s.name}: ${t} is not a catalog table`);
  assert.equal(sourcesFor('security groups')[0].name, 'all_security_groups');
  assert.equal(sourcesFor('worker')[0].source, 'allActiveEmployees');
  assert.equal(sourcesFor('zzzz').length, 0);
});

test('structure and security questions are answered from the map with no Workday call', async () => {
  const env = envWith();
  const s = await tool(env, 'atlas_route', { topic: 'worker', need: 'structure' });
  assert.equal(s.json.answer_from, 'map');
  assert.equal(s.json.workday_calls_estimate, 0);
  assert.equal(s.json.steps[0].tool, 'describe_table');
  assert.equal(s.json.provenance.workday_calls, 0);
  const sec = await tool(env, 'atlas_route', { topic: 'worker', question: 'who can see workers?' });
  assert.equal(sec.json.need, 'security');
  assert.equal(sec.json.steps[0].tool, 'who_can_see');
  assert.ok(sec.json.access.securing_domains.length > 0);
  assert.ok(sec.json.access.typical_groups.length > 0);
  assert.equal(calls.length, 0, 'no Workday request at all');
});

test('count: stored history answers first; without it the plan is one WQL call on the known data source', async () => {
  const env = envWith();
  let r = await tool(env, 'atlas_route', { topic: 'security groups', need: 'count' });
  assert.equal(r.json.answer_from, 'tenant');
  assert.deepEqual(r.json.steps.map(s => s.tool), ['tenant_wql_query']);
  assert.equal(r.json.steps[0].arguments.query, 'SELECT workdayID FROM allSecurityGroups');
  assert.equal(r.json.workday_calls_estimate, 1);
  assert.equal((await ingest(env, payload('run1', at(3), 984))).status, 200);
  r = await tool(env, 'atlas_route', { topic: 'security groups', need: 'count' });
  assert.equal(r.json.steps[0].tool, 'atlas_history');
  r = await tool(env, 'atlas_route', { topic: 'security groups', need: 'trend' });
  assert.equal(r.json.answer_from, 'history');
  assert.equal(r.json.workday_calls_estimate, 0);
  assert.deepEqual(r.json.steps[0].arguments, { metric: 'rows:all_security_groups' });
  assert.equal(calls.length, 0);
});

test('provenance: map answers say map and 0 calls; live answers count calls, name the API and the securing domains', async () => {
  const env = envWith();
  const map = await tool(env, 'find_object', { query: 'worker', limit: 2 });
  assert.equal(map.json.provenance.answered_from, 'map');
  assert.equal(map.json.provenance.workday_calls, 0);
  const live = await tool(env, 'tenant_wql_query', { query: 'SELECT workdayID FROM allActiveEmployees', limit: 1 });
  assert.equal(live.json.provenance.answered_from, 'tenant');
  assert.equal(live.json.provenance.workday_calls, 1);
  assert.deepEqual(live.json.provenance.apis, ['GET WQL data']);
  assert.match(live.json.provenance.acting_as, /signed-in person/);
  assert.match(live.json.provenance.visibility, /Securing domains for this data \(map\): .+/);
  assert.equal(apiOf('POST', 'https://h/ccx/service/acme_dev/Human_Resources/v45.0'), 'POST SOAP Human_Resources');
  assert.equal(apiOf('GET', 'https://h/ccx/api/staffing/v6/acme_dev/jobProfiles'), 'GET REST staffing/v6');
});

test('ingest: signed, checked and de-duplicated; anything else is refused before the store', async () => {
  const env = envWith();
  const p = payload('run1', at(30), 980);
  assert.deepEqual(JSON.parse((await ingest(env, p)).body), { stored: 3, duplicate: false });
  assert.deepEqual(JSON.parse((await ingest(env, p)).body), { stored: 0, duplicate: true });
  assert.equal((await ingest(env, p, 't=1,v1=' + '0'.repeat(64))).status, 401);
  const body = JSON.stringify(p);
  assert.equal(verifyIngest(KEY, signIngest(KEY, body, Date.now() - 600_000), body), 'stale_signature');
  assert.equal(verifyIngest(KEY, signIngest(KEY, body), body + ' '), 'bad_signature');
  assert.equal((await ingest(envWith({ ATLAS_INGEST_KEY: '' }), p)).status, 503);
  assert.equal((await ingest(envWith({ ATLAS_HISTORY: undefined }), p)).status, 503);
  for (const bad of [{ ...p, run: 'a b' }, { ...p, at: 'yesterday' }, { ...p, points: [{ metric: 'rows:other', value: 1 }] }, { ...p, points: [{ metric: 'rows:sign_ons', value: -1 }] },
    { ...p, series: [{ ...p.series[0], wql_source: 'x; DROP' }] }, { ...p, series: [{ ...p.series[0], label: '<script>' }] }]) {
    assert.equal((await ingest(env, { ...bad, run: bad.run === 'a b' ? 'a b' : 'r' + Math.random().toString(36).slice(2, 8) })).status, 400);
  }
  assert.equal((await handleIngest({ method: 'GET', body: '', headers: {} }, env)).status, 405);
});

test('ingest by OIDC (CONN-002 step 3): only tenant-daily.yml on main in tenant-read, no HMAC key needed', async () => {
  const good = { job_workflow_ref: 'ppearson83-hash/workday-data-map/.github/workflows/tenant-daily.yml@refs/heads/main', environment: 'tenant-read', event_name: 'schedule' };
  let claims = good, seen = null;
  _setIngestOidcVerifier(async (token, opts) => { seen = opts; if (token !== 'oidc-ok') throw new Error('signature'); return claims; });
  try {
    const env = envWith({ ATLAS_INGEST_KEY: '' });  // the key is not needed for the OIDC route
    const send = (p, tok = 'oidc-ok') => handleIngest({ method: 'POST', body: JSON.stringify(p), headers: { authorization: `Bearer ${tok}` } }, env);
    assert.deepEqual(JSON.parse((await send(payload('oidc1', at(30), 980))).body), { stored: 3, duplicate: false });
    assert.equal(seen.audience, INGEST_AUDIENCE);
    assert.equal(seen.workflow, '.github/workflows/tenant-daily.yml');
    assert.equal((await send(payload('oidc2', at(30), 980), 'forged')).status, 401);
    for (const bad of [{ environment: 'tenant-write' }, { event_name: 'push' }, { event_name: 'pull_request' },
      { job_workflow_ref: 'ppearson83-hash/workday-data-map/.github/workflows/reuse.yml@refs/heads/main' }]) {
      claims = { ...good, ...bad };
      assert.equal((await send(payload('oidc3', at(30), 980))).status, 401, JSON.stringify(bad));
    }
    claims = good;
    assert.equal((await send(payload('oidc4', at(30), 980), 'x'.repeat(7000))).status, 401);
  } finally { _setIngestOidcVerifier(null); }
});

test('history: the owner role reads every series with a summary, no Workday call beyond who is signed in', async () => {
  const env = envWith({ AUDIT_READERS: 'owner1' });
  await ingest(env, payload('run1', at(50), 980));
  await ingest(env, payload('run2', at(26), 990));
  await ingest(env, payload('run3', at(2), 984));
  const list = await tool(env, 'atlas_history', {});
  assert.deepEqual(list.json.series.map(s => s.metric), ['rows:sign_ons', 'rows:all_active_employees', 'rows:all_security_groups']);
  const h = await tool(env, 'atlas_history', { metric: 'all_security_groups' });
  assert.equal(h.json.metric, 'rows:all_security_groups');
  assert.deepEqual(h.json.points.map(p => p.value), [980, 990, 984]);
  assert.equal(h.json.summary.change, 4);
  assert.equal(h.json.summary.largest_moves[0].change, 10);
  assert.equal(h.json.summary.stale, false);
  assert.match(h.json.visible_because, /owner role/);
  assert.equal(h.json.provenance.answered_from, 'history');
  assert.deepEqual(calls.map(c => c.path), ['/ccx/api/common/v1/acme_dev/workers/me']);
  const own = await tool(env, 'atlas_history', { metric: 'rows:sign_ons' });
  assert.equal(own.json.returned, 3);
});

test('history: outside the owner role a series opens only when your own sign-in sees all of its rows', async () => {
  const env = envWith(); // no AUDIT_READERS
  await ingest(env, payload('run1', at(2), 984));
  const ok = await tool(env, 'atlas_history', { metric: 'rows:all_security_groups' });
  assert.ok(!ok.isError, ok.text);
  assert.match(ok.json.visible_because, /sees all 984 rows of allSecurityGroups/);
  assert.equal(ok.json.provenance.workday_calls, 1);
  const partial = await tool(env, 'atlas_history', { metric: 'rows:all_active_employees' }); // sees 40 of 66
  assert.equal(partial.isError, true);
  assert.match(partial.text, /more or fewer rows than your sign-in sees/);
  assert.ok(!/66/.test(partial.text), 'the refusal never says the stored count');
  const none = await tool(env, 'atlas_history', { metric: 'rows:sign_ons' });
  assert.equal(none.isError, true);
  assert.match(none.text, /owner role only/);
  assert.ok(!calls.some(c => /sign/i.test(c.query || '')), 'no probe for a series without a data source');
  const missing = await tool(env, 'atlas_history', { metric: 'rows:nothing_here' });
  assert.equal(missing.isError, true);
  const noStore = await tool(envWith({ ATLAS_HISTORY: undefined }), 'atlas_history', {});
  assert.match(noStore.text, /no history store/);
});

test('/atlas/mcp is its own protected resource on the same sign-in; /live/mcp keeps working', async () => {
  const env = envWith();
  const pr = JSON.parse((await handleLive({ method: 'GET', route: 'pr-metadata', path: '/.well-known/oauth-protected-resource/atlas/mcp', query: {}, headers: {} }, env)).body);
  assert.equal(pr.resource, 'https://map.test/atlas/mcp');
  assert.match(pr.resource_name, /Tenant Atlas/);
  const old = JSON.parse((await handleLive({ method: 'GET', route: 'pr-metadata', path: '/.well-known/oauth-protected-resource/live/mcp', query: {}, headers: {} }, env)).body);
  assert.equal(old.resource, 'https://map.test/live/mcp');
  const ch = await handleLive({ method: 'POST', route: 'mcp', path: '/atlas/mcp', query: {}, headers: {}, body: '{}' }, env);
  assert.equal(ch.status, 401);
  assert.match(ch.headers['WWW-Authenticate'], /oauth-protected-resource\/atlas\/mcp/);
  const t = await token(env);
  const init = await handleLive({ method: 'POST', route: 'mcp', path: '/atlas/mcp', query: {}, ip: 't', headers: { authorization: `Bearer ${t}`, 'content-type': 'application/json' }, body: '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' }, env);
  const info = JSON.parse(init.body).result;
  assert.equal(info.serverInfo.name, 'tenant-atlas');
  assert.match(info.instructions, /^Tenant Atlas: .*Map first: call atlas_route/);
  const list = await handleLive({ method: 'POST', route: 'mcp', path: '/live/mcp', query: {}, ip: 't', headers: { authorization: `Bearer ${t}`, 'content-type': 'application/json' }, body: '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' }, env);
  assert.deepEqual(JSON.parse(list.body).result.tools.slice(0, 2).map(x => x.name), ATLAS_TOOLS.map(x => x.name));
  for (const tl of ATLAS_TOOLS) { assert.equal(tl.annotations.readOnlyHint, true); assert.equal(tl.annotations.openWorldHint, false); }
});

test('Worker wiring: /atlas routes, the AtlasHistory Durable Object and its migration', () => {
  const w = readFileSync(path.join(ROOT, 'worker/index.js'), 'utf8');
  assert.match(w, /'\/atlas\/mcp': 'mcp'/);
  assert.match(w, /p === '\/atlas\/ingest'/);
  assert.match(w, /export class AtlasHistory extends DurableObject/);
  const wr = readFileSync(path.join(ROOT, 'wrangler.jsonc'), 'utf8');
  assert.match(wr, /"\/atlas\/\*"/);
  assert.match(wr, /\{ "name": "ATLAS_HISTORY", "class_name": "AtlasHistory" \}/);
  assert.match(wr, /\{ "tag": "v4-atlas-history", "new_sqlite_classes": \["AtlasHistory"\] \}/);
});

test('HistoryCore runs on real SQLite: upsert by run, points in order, list with counts', async (t) => {
  let sqlite; try { sqlite = await import('node:sqlite'); } catch { return t.skip('node:sqlite needs Node 22+'); }
  const db = new sqlite.DatabaseSync(':memory:');
  const core = new HistoryCore((q, ...args) => (/^\s*(SELECT)/i.test(q) ? db.prepare(q).all(...args) : (db.prepare(q).run(...args), [])));
  assert.deepEqual(core.ingest(payload('r1', '2026-12-01T05:20:00Z', 980)), { stored: 3, duplicate: false });
  assert.deepEqual(core.ingest(payload('r1', '2026-12-01T05:20:00Z', 980)), { stored: 0, duplicate: true });
  core.ingest(payload('r2', '2026-12-02T05:20:00Z', 990));
  assert.deepEqual(core.points('rows:all_security_groups', null).map(p => p.value), [980, 990]);
  assert.deepEqual(core.points('rows:all_security_groups', '2026-12-02T00:00:00Z').map(p => p.value), [990]);
  const l = core.list({ domain: 'security' });
  assert.equal(l.length, 1); assert.equal(l[0].points, 2); assert.equal(l[0].last_at, '2026-12-02T05:20:00Z');
});

test('summary handles a flat series and payload checks keep series text plain', () => {
  assert.equal(summarise([]), null);
  const s = summarise([{ at: at(1), value: 5 }, { at: at(0), value: 5 }]);
  assert.equal(s.change, 0); assert.equal(s.days_with_change, 0);
  assert.throws(() => checkPayload({ schema: 'atlas-points/2' }), /schema/);
});

test('live steps carry the underground access level; ids and names match underground/levels.json when it is there', async () => {
  const env = envWith();
  const r = await tool(env, 'atlas_route', { topic: 'worker', need: 'records' });
  assert.equal(r.json.steps.find(s => s.tool === 'tenant_wql_query').access_level.id, 'rest');
  const soap = r.json.alternatives.find(s => s.tool === 'tenant_soap_get');
  if (soap) assert.equal(soap.access_level.id, 'soap');
  assert.equal(r.json.access.access_level.id, 'rest');
  const f = path.join(ROOT, 'underground/levels.json');
  let levels; try { levels = JSON.parse(readFileSync(f, 'utf8')).levels; } catch { return; }
  for (const [id, l] of Object.entries(ACCESS_LEVELS)) {
    const i = levels.findIndex(x => x.id === id);
    assert.ok(i >= 0, `${id} is not a level in underground/levels.json`);
    assert.equal(levels[i].name, l.name); assert.equal(i + 1, l.depth);
  }
});

test('a full WQL page with provenance stays inside the live size limit', async () => {
  const env = envWith();
  _setFetch(async (url) => ({ ok: true, status: 200, text: async () => JSON.stringify({ total: 5000, data: Array.from({ length: 200 }, (_, i) => ({ workdayID: 'w' + i, note: 'x'.repeat(400) })) }) }));
  const t = await token(env);
  const r = await handleLive({ method: 'POST', route: 'mcp', path: '/atlas/mcp', query: {}, ip: 't', headers: { 'content-type': 'application/json', authorization: `Bearer ${t}` }, body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'tenant_wql_query', arguments: { query: 'SELECT workdayID FROM allActiveEmployees', limit: 200 } } }) }, env);
  assert.ok(Buffer.byteLength(r.body) <= 48_000, String(Buffer.byteLength(r.body)));
  assert.ok(JSON.parse(JSON.parse(r.body).result.content[0].text).provenance);
});
