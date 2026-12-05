// CONN-001 tests: sealing, Cloudflare Access checks, the registry, the page and every action, the Authorise round trip,
// and that no secret ever comes back out in a page, a redirect or a log line.
import test from 'node:test';
import assert from 'node:assert/strict';
import { generateKeyPairSync, createSign } from 'node:crypto';
import { sealCreds, openCreds, keyId, tenantPin } from '../seal.mjs';
import { verifyAccess, _setAccessFetch, _resetJwks } from '../access.mjs';
import { ConnectionsCore } from '../store.mjs';
import { handleConnections, connectionsConfig, isConnectionsState, connectionsCallback, BIND_COOKIE, _resetLimits, jobEligibility, personHashes, isPersonToken } from '../server.mjs';
import { _setGithubFetch, SESSION_COOKIE, GH_BIND_COOKIE, GH_CALLBACK_PATH } from '../github.mjs';
import { _setWorkdayFetch, soapEnvelope, suggestServicesHost, HOST } from '../workday.mjs';
import { _setFetch as _setLiveFetch } from '../../mcp/live.js';
import { handleBroker, refusal, verifyCaller, _setOidcVerifier, _resetBroker, BROKER_WORKFLOWS, RUN_CALL_CAP, RUN_BYTES_CAP, RAW_BYTES_MAX, _setRawFetch } from '../broker.mjs';
import { splitConnectionPath, stateConnection, connectionEnv, liveOffered, _resetLiveCache, CACHE_MS } from '../live.mjs';

// Tamper with a sealed value for certain: flip one bit inside the GCM tag (the last 16 decoded bytes). Editing the
// base64url text tail is not enough, since its last characters can carry ignored padding bits.
function flipTag(v) {
  const i = v.lastIndexOf('.'), head = v.slice(0, i + 1), b = Buffer.from(v.slice(i + 1), 'base64url');
  b[b.length - 8] ^= 0x01;
  return head + b.toString('base64url');
}
const SEAL = 'k'.repeat(40);
const OLD_SEAL = 'o'.repeat(40);
const KEYS = { current: SEAL };
const open = (c) => openCreds(KEYS, c, c.creds)?.secrets;
const TEAM = 'wdmap.cloudflareaccess.com';
const AUD = 'a'.repeat(64);
const BASE = 'https://workday-data-map.wdmap.workers.dev';
const OWNER = 'owner@example.com';
const SECRETS = { client_secret: 'fake-client-secret-1', refresh_token: 'fake-refresh-token-2', password: 'fake-isu-password-3', rotated: 'fake-rotated-token-4', code: 'fake-wd-code-5', access: 'fake-access-token-6' };

const { privateKey, publicKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
const jwk = { ...publicKey.export({ format: 'jwk' }), kid: 'k1', alg: 'RS256' };
const other = generateKeyPairSync('rsa', { modulusLength: 2048 });
function jwt(claims, { kid = 'k1', key = privateKey } = {}) {
  const enc = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
  const head = enc({ alg: 'RS256', kid, typ: 'JWT' });
  const now = Math.floor(Date.now() / 1000);
  const body = enc({ iss: `https://${TEAM}`, aud: [AUD], email: OWNER, exp: now + 600, iat: now, nbf: now, ...claims });
  const sig = createSign('RSA-SHA256').update(`${head}.${body}`).sign(key).toString('base64url');
  return `${head}.${body}.${sig}`;
}

// The registry runs on the Durable Object's SQLite. Node 22's built-in node:sqlite runs the same SQL here; on an
// older Node (CI's pipeline job pins 20) the tests run against MemoryStore, which keeps the same contract, so every
// test still runs. The SQL itself is then checked wherever node:sqlite exists (locally and on Node 22 jobs).
let DatabaseSync = null; const FORCE_MEMORY = process.env.CONN_TEST_MEMORY === '1';
try { ({ DatabaseSync } = await import('node:sqlite')); } catch { /* older Node */ }

class MemoryStore {
  constructor() { this.rows = new Map(); this.hist = []; this.used = new Map(); this.seq = 0; }
  now() { return new Date().toISOString(); }
  pub(r) { const { creds, ...o } = r; return { ...o, has_creds: creds != null }; }
  log(conn, action, by, note = null) { this.hist.push({ seq: ++this.seq, at: this.now(), conn, action, by: by ?? null, note }); this.hist = this.hist.slice(-200); }
  list() { return [...this.rows.values()].sort((a, b) => (a.label + a.id).localeCompare(b.label + b.id)).map((r) => this.pub(r)); }
  get(id) { const r = this.rows.get(id); return r ? { ...r } : null; }
  upsert(row, by) {
    const old = this.rows.get(row.id), t = this.now();
    if (old && row.expect !== undefined && old.creds !== row.expect) return null;
    const creds = row.creds === undefined ? old?.creds ?? null : row.creds;
    const base = old || { created_at: t, is_default: this.rows.size === 0, last_test_at: null, last_test_note: null };
    const { note, expect, reset_checks: reset, ...fields } = row;
    this.rows.set(row.id, { person_check: null, ...base, ...fields, settings: row.settings ?? null, creds, updated_at: t, updated_by: by ?? null });
    if (reset) this.rows.get(row.id).person_check = null;
    this.log(row.id, old ? 'updated' : 'added', by, note ?? null);
    return this.pub(this.rows.get(row.id));
  }
  setCreds(id, binding, creds, status, by, action = 'credentials_set', expect = undefined) {
    const r = this.rows.get(id);
    if (!r || ['method', 'tenant', 'ui_host', 'services_host'].some((k) => r[k] !== binding[k])) return false;
    if (expect !== undefined && r.creds !== expect) return false;
    Object.assign(r, { creds, status, updated_at: this.now(), updated_by: by ?? null });
    this.log(id, action, by);
    return true;
  }
  markPerson(id, by, hashes = [], action = 'person_detected') { this.pt ??= new Set(); for (const h of hashes) if (/^pt_[A-Za-z0-9_-]{43}$/.test(h)) this.pt.add(h); const r = this.rows.get(id); if (!r) return false; r.person_check = 'person'; this.log(id, action, by); return true; }
  isPersonToken(hashes = []) { return hashes.some((h) => this.pt?.has(h)); }
  brokerBegin(r, cap, byteCap = Infinity) {
    this.br ??= new Map(); const k = r.run + '#' + r.attempt;
    const bound = [...this.br.values()].find((x) => x.run === r.run);
    if (!this.br.has(k)) this.br.set(k, { run: r.run, attempt: r.attempt, conn: bound ? bound.conn : r.conn, workflow: r.workflow, calls: 0, rows: 0, bytes: 0, refusals: 0, last_refusal: null });
    const row = this.br.get(k);
    const code = bound && bound.conn !== r.conn ? 'run_bound_to_other_connection' : row.calls >= cap ? 'run_call_cap' : row.bytes >= byteCap ? 'run_byte_cap' : null;
    if (code) { this.brokerRefuse(r, code); return { ok: false, code }; }
    row.calls++; return { ok: true };
  }
  brokerEnd(run, attempt, rows, bytes = 0) { const x = this.br?.get(run + '#' + attempt); if (x) { x.rows += rows; x.bytes = (x.bytes || 0) + bytes; } }
  brokerRefuse(r, code) { this.br ??= new Map(); const k = r.run + '#' + r.attempt; if (!this.br.has(k)) this.br.set(k, { run: r.run, attempt: r.attempt, conn: r.conn, workflow: r.workflow, calls: 0, rows: 0, refusals: 0 }); const x = this.br.get(k); x.refusals++; x.last_refusal = code; }
  brokerRuns(conn = null) { return [...(this.br?.values() || [])].filter((x) => !conn || x.conn === conn); }
  recordTest(id, status, note, by, person = null, expect = undefined) {
    const r = this.rows.get(id);
    if (!r || (expect !== undefined && r.creds !== expect)) return false;
    Object.assign(r, { status, last_test_at: this.now(), last_test_note: String(note || '').slice(0, 300) });
    if (r.person_check !== 'person' && person != null) r.person_check = person;
    this.log(id, status === 'ready' ? 'test_passed' : 'test_failed', by);
    return true;
  }
  setDefault(id, by) { if (!this.rows.has(id)) return false; for (const r of this.rows.values()) r.is_default = r.id === id; this.log(id, 'made_default', by); return true; }
  remove(id, by) { if (!this.rows.delete(id)) return false; this.log(id, 'deleted', by); return true; }
  isClaimed(h) { const e = this.used.get(h); return e !== undefined && e >= Math.floor(Date.now() / 1000); }
  claimState(h, exp) { const t = Math.floor(Date.now() / 1000); for (const [k, e] of this.used) if (e < t) this.used.delete(k); if (this.used.has(h)) return false; this.used.set(h, exp); return true; }
  history(limit = 30) { return this.hist.slice(-limit).reverse().map(({ seq, ...h }) => h); }
}

function sqlStore() {
  if (!DatabaseSync || FORCE_MEMORY) return new MemoryStore();
  const db = new DatabaseSync(':memory:');
  return new ConnectionsCore((q, ...args) => {
    const st = db.prepare(q);
    return /^\s*(SELECT|WITH|PRAGMA)/i.test(q) ? st.all(...args) : (st.run(...args), []);
  });
}

const workdayCalls = [];
let workdayHandler = null;
function setup({ envExtra = {} } = {}) {
  _resetLimits(); _resetJwks(); workdayCalls.length = 0;
  _setAccessFetch(async (url) => { assert.equal(url, `https://${TEAM}/cdn-cgi/access/certs`); return new Response(JSON.stringify({ keys: [jwk] }), { status: 200 }); });
  _setWorkdayFetch(async (url, init = {}) => { workdayCalls.push({ url: String(url), init }); return workdayHandler(String(url), init); });
  const store = sqlStore();
  const env = { CONNECTIONS_SEALING_KEY: SEAL, LIVE_SEALING_KEY: 'l'.repeat(40), ACCESS_TEAM_DOMAIN: TEAM, ACCESS_AUD: AUD, CONNECTIONS_OWNERS: `${OWNER}, other@example.com`, PUBLIC_BASE_URL: BASE, TENANT_CONNECTIONS: store, ...envExtra };
  const cfg = connectionsConfig(env);
  return { store, env, cfg, call: (method, path, { body, query = {}, headers = {}, token = jwt({}) } = {}) => handleConnections({ method, path, query, body, ip: '1.2.3.4', headers: { 'cf-access-jwt-assertion': token, ...(method === 'POST' ? { origin: BASE, 'content-type': 'application/x-www-form-urlencoded' } : {}), ...headers } }, { __cfg: cfg }) };
}
const formToken = (html) => html.match(/name="form" value="([^"]+)"/)[1];
const post = async (t, path, fields) => {
  const page = await t.call('GET', '/connections');
  return t.call('POST', path, { body: new URLSearchParams({ form: formToken(page.body), ...fields }).toString() });
};
const location = (r) => new URL(r.headers.Location, BASE);
const noSecrets = (text) => { for (const v of Object.values(SECRETS)) assert.ok(!String(text).includes(v), `leaked ${v}`); };

const DEMO = { label: 'Demo tenant', env_kind: 'demo', ui_host: 'impl.wd119.myworkday.com', services_host: 'impl-services1.wd119.myworkday.com', tenant: 'demo_t1' };
const OWNED = { owner_of_record: 'Integration owner', grant: 'ISSG_Map: Get on Job Information' };

function tokenOk({ refresh = SECRETS.refresh_token } = {}) {
  return new Response(JSON.stringify({ access_token: SECRETS.access, refresh_token: refresh, expires_in: 3600 }), { status: 200 });
}

// ---------------------------------------------------------------- sealing
test('sealed credentials open only for the same connection, method, tenant and hosts', () => {
  const b = { id: 'c_000000000001', method: 'refresh_token', tenant: 't', ui_host: 'a.myworkday.com', services_host: 'b.myworkday.com' };
  const blob = sealCreds(SEAL, b, { refresh_token: 'x' });
  assert.deepEqual(openCreds(KEYS, b, blob), { secrets: { refresh_token: 'x' }, stale: false });
  for (const k of Object.keys(b)) assert.equal(openCreds(KEYS, { ...b, [k]: b[k] + 'z' }, blob), null, k);
  assert.equal(openCreds({ current: 'j'.repeat(40) }, b, blob), null);
  assert.equal(openCreds(KEYS, b, flipTag(blob)), null);
  assert.ok(blob.startsWith(`c2.${keyId(SEAL)}.`));
  assert.deepEqual(openCreds({ current: 'n'.repeat(40), old: SEAL }, b, blob), { secrets: { refresh_token: 'x' }, stale: true });
  assert.ok(!blob.includes('refresh_token'));
});

// ---------------------------------------------------------------- access
test('Access: a valid owner token passes; everything else fails closed', async () => {
  const t = setup();
  const cfg = t.cfg.access;
  assert.deepEqual(await verifyAccess({ 'cf-access-jwt-assertion': jwt({}) }, cfg), { email: OWNER });
  assert.deepEqual(await verifyAccess({ 'cf-access-jwt-assertion': jwt({ email: 'OWNER@example.com' }) }, cfg), { email: OWNER });
  const bad = [
    [{}, 'no_access_token'],
    [{ 'cf-access-jwt-assertion': jwt({ email: 'stranger@example.com' }) }, 'not_an_owner'],
    [{ 'cf-access-jwt-assertion': jwt({ aud: ['b'.repeat(64)] }) }, 'bad_audience'],
    [{ 'cf-access-jwt-assertion': jwt({ iss: 'https://evil.cloudflareaccess.com' }) }, 'bad_issuer'],
    [{ 'cf-access-jwt-assertion': jwt({ exp: Math.floor(Date.now() / 1000) - 3600 }) }, 'expired'],
    [{ 'cf-access-jwt-assertion': jwt({}, { key: other.privateKey }) }, 'bad_signature'],
    [{ 'cf-access-jwt-assertion': jwt({}, { kid: 'nope' }) }, 'unknown_key'],
    [{ 'cf-access-jwt-assertion': 'a.b.c' }, 'bad_token'],
  ];
  for (const [h, code] of bad) assert.equal((await verifyAccess(h, cfg)).error, code);
  const none = Buffer.from(JSON.stringify({ alg: 'none', kid: 'k1' })).toString('base64url') + '.' + jwt({}).split('.')[1] + '.';
  assert.equal((await verifyAccess({ 'cf-access-jwt-assertion': none }, cfg)).error, 'bad_alg');
  assert.equal((await verifyAccess({ 'cf-access-jwt-assertion': jwt({}) }, { ...cfg, owners: new Set() })).error, 'access_not_configured');
});

test('the page answers 503 naming the missing settings, and 403 without Access', async () => {
  const r = await handleConnections({ method: 'GET', path: '/connections', headers: {} }, { CONNECTIONS_SEALING_KEY: 'short' });
  assert.equal(r.status, 503);
  assert.deepEqual(connectionsConfig({ CONNECTIONS_SEALING_KEY: 'short' }).problems, ['CONNECTIONS_SEALING_KEY', 'GITHUB_OAUTH_CLIENT_ID', 'GITHUB_OAUTH_CLIENT_SECRET', 'CONNECTIONS_GITHUB_OWNERS', 'ACCESS_TEAM_DOMAIN (or Cloudflare Access instead)', 'ACCESS_AUD (or Cloudflare Access instead)', 'CONNECTIONS_OWNERS (or Cloudflare Access instead)', 'TENANT_CONNECTIONS']);
  // the public sees a generic page; a verified owner is told which settings are missing
  assert.ok(!/CONNECTIONS_SEALING_KEY|ACCESS_AUD/.test(r.body));
  const t = setup();
  const half = connectionsConfig({ ...t.env, TENANT_CONNECTIONS: null });
  const anon = await handleConnections({ method: 'GET', path: '/connections', headers: {} }, { __cfg: half });
  assert.ok(!/TENANT_CONNECTIONS/.test(anon.body));
  const own = await handleConnections({ method: 'GET', path: '/connections', headers: { 'cf-access-jwt-assertion': jwt({}) } }, { __cfg: half });
  assert.equal(own.status, 503);
  assert.match(own.body, /TENANT_CONNECTIONS/);
  assert.equal((await t.call('GET', '/connections', { token: '' })).status, 403);
  assert.equal((await t.call('GET', '/connections', { token: jwt({ email: 'x@example.com' }) })).status, 403);
  const ok = await t.call('GET', '/connections');
  assert.equal(ok.status, 200);
  assert.match(ok.headers['Content-Security-Policy'], /default-src 'none'/);
  assert.match(ok.headers['Content-Security-Policy'], /form-action 'self'/);
  assert.equal(ok.headers['Cache-Control'], 'no-store');
  // no-referrer would make browsers send Origin: null on the page's own POSTs, which the Origin check refuses
  assert.equal(ok.headers['Referrer-Policy'], 'same-origin');
  assert.ok(!/<script/i.test(ok.body));
});

test('the connections key must be its own: not the live, Workday or audit secret', () => {
  for (const k of ['LIVE_SEALING_KEY', 'WORKDAY_CLIENT_SECRET', 'AUDIT_PSEUDONYM_KEY', 'CONNECTIONS_SEALING_KEY_OLD']) {
    assert.ok(connectionsConfig({ CONNECTIONS_SEALING_KEY: SEAL, [k]: SEAL }).problems.includes('CONNECTIONS_SEALING_KEY'), k);
  }
  assert.ok(connectionsConfig({ LIVE_SEALING_KEY: SEAL }).problems.includes('CONNECTIONS_SEALING_KEY'));
});

// ---------------------------------------------------------------- POST guards
test('POSTs need this site\'s Origin and a fresh form token for the same owner', async () => {
  const t = setup();
  const page = await t.call('GET', '/connections');
  const body = new URLSearchParams({ form: formToken(page.body), ...DEMO, ...OWNED, method: 'isu_password', username: 'isu', password: SECRETS.password }).toString();
  assert.equal((await t.call('POST', '/connections/save', { body, headers: { origin: 'https://evil.example' } })).status, 403);
  assert.equal((await t.call('POST', '/connections/save', { body, headers: { origin: '' } })).status, 403);
  const other = await t.call('POST', '/connections/save', { body, token: jwt({ email: 'other@example.com' }) });
  assert.equal(location(other).searchParams.get('m'), 'form_expired');
  const noForm = await t.call('POST', '/connections/save', { body: new URLSearchParams({ ...DEMO }).toString() });
  assert.equal(location(noForm).searchParams.get('m'), 'form_expired');
  assert.equal(t.store.list().length, 0);
});

// ---------------------------------------------------------------- direct login (ISU)
test('direct login: saved sealed, probed with WS-Security on the tenant\'s own host, never shown', async () => {
  const t = setup();
  workdayHandler = async () => new Response('<env:Envelope><env:Body><wd:Get_Server_Timestamp_Response/></env:Body></env:Envelope>', { status: 200 });
  const r = await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'isu_password', username: 'ISU_Map', password: SECRETS.password });
  assert.equal(r.status, 303);
  assert.equal(location(r).searchParams.get('m'), 'saved_tested');
  noSecrets(r.headers.Location);
  assert.equal(workdayCalls.length, 1);
  assert.equal(workdayCalls[0].url, 'https://impl-services1.wd119.myworkday.com/ccx/service/demo_t1/Integrations/v45.0');
  assert.match(workdayCalls[0].init.body, /<wsse:Username>ISU_Map@demo_t1<\/wsse:Username>/);
  const [c] = t.store.list();
  assert.equal(c.status, 'ready');
  assert.equal(c.has_creds, true);
  assert.ok(!('creds' in c));
  const raw = t.store.get(c.id).creds;
  assert.ok(raw.startsWith('c2.') && !raw.includes(SECRETS.password));
  const page = await t.call('GET', '/connections');
  noSecrets(page.body);
  assert.match(page.body, /stored \(encrypted\)/);
  // a bad password is reported as such
  workdayHandler = async () => new Response('<faultcode>SOAP-ENV:Client.authenticationError</faultcode><faultstring>invalid username or password</faultstring>', { status: 500 });
  const tr = await post(t, '/connections/test', { id: c.id });
  assert.equal(location(tr).searchParams.get('m'), 'test_failed');
  assert.equal(t.store.list()[0].status, 'failing');
  assert.match(t.store.list()[0].last_test_note, /refused the user name or password/);
});

test('soap envelope escapes the user name and password', () => {
  const x = soapEnvelope('a<b', 'p&"<>', 't', '<x/>');
  assert.match(x, /a&lt;b@t/);
  assert.match(x, /p&amp;&quot;&lt;&gt;/);
});

// ---------------------------------------------------------------- refresh token
test('refresh token: tested on save, a rotated token is stored, and Workday errors stay short codes', async () => {
  const t = setup();
  workdayHandler = async (url, init) => {
    if (url.endsWith('/token')) {
      assert.equal(init.headers.Authorization, 'Basic ' + Buffer.from(`cid-1:${SECRETS.client_secret}`).toString('base64'));
      assert.match(init.body, new RegExp(`refresh_token=${SECRETS.refresh_token}`));
      return tokenOk({ refresh: SECRETS.rotated });
    }
    assert.equal(url, 'https://impl-services1.wd119.myworkday.com/ccx/api/common/v1/demo_t1/workers/me');
    return new Response('{"id":"x"}', { status: 200 });
  };
  const r = await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'refresh_token', client_id: 'cid-1', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token });
  assert.equal(location(r).searchParams.get('m'), 'saved_tested');
  const c = t.store.get(t.store.list()[0].id);
  assert.equal(open(c).refresh_token, SECRETS.rotated);
  assert.equal(c.status, 'ready');
  workdayHandler = async () => new Response(JSON.stringify({ error: 'invalid_grant', error_description: `echo ${SECRETS.refresh_token}` }), { status: 400 });
  const tr = await post(t, '/connections/test', { id: c.id });
  assert.equal(location(tr).searchParams.get('m'), 'test_failed');
  noSecrets(t.store.list()[0].last_test_note);
  assert.match(t.store.list()[0].last_test_note, /refused the refresh token/);
});

test('editing keeps secrets only while the tenant, hosts and method stay the same', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 200 }));
  await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'refresh_token', client_id: 'cid-1', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token });
  const id = t.store.list()[0].id;
  await post(t, '/connections/save', { id, ...DEMO, label: 'Renamed', ...OWNED, method: 'refresh_token', client_id: 'cid-1' });
  let c = t.store.get(id);
  assert.equal(c.label, 'Renamed');
  assert.equal(open(c).client_secret, SECRETS.client_secret);
  // a different API client drops the old secret and token
  await post(t, '/connections/save', { id, ...DEMO, ...OWNED, method: 'refresh_token', client_id: 'cid-2' });
  c = t.store.get(id);
  assert.equal(c.creds, null);
  assert.equal(c.status, 'needs_credentials');
  await post(t, '/connections/save', { id, ...DEMO, ...OWNED, method: 'refresh_token', client_id: 'cid-2', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token });
  // pointing the connection at another host drops every stored secret: they never follow it
  workdayCalls.length = 0;
  const r = await post(t, '/connections/save', { id, ...DEMO, services_host: 'other-services1.wd119.myworkday.com', ...OWNED, method: 'refresh_token', client_id: 'cid-2' });
  assert.equal(location(r).searchParams.get('m'), 'saved');
  c = t.store.get(id);
  assert.equal(c.creds, null);
  assert.equal(workdayCalls.length, 0);
  assert.ok(t.store.history().some((h) => String(h.note).startsWith('binding changed: secrets cleared')));
});

test('inputs are checked: hosts must be Workday hosts, names and secrets are bounded', async () => {
  const t = setup();
  const bad = [
    [{ ui_host: 'evil.example.com' }, 'bad_host'], [{ services_host: 'x.myworkday.com.evil.io' }, 'bad_host'],
    [{ ui_host: 'user@impl.myworkday.com' }, 'bad_host'], [{ tenant: '../x' }, 'bad_tenant'], [{ label: '<script>' }, 'bad_label'],
    [{ env_kind: 'prod' }, 'bad_kind'], [{ method: 'magic' }, 'bad_method'],
    [{ ...OWNED, method: 'isu_password', username: 'a b' }, 'bad_username'], [{ ...OWNED, method: 'isu_password', username: 'u', password: 'a\nb' }, 'bad_secret'],
  ];
  for (const [over, code] of bad) {
    const r = await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'isu_password', ...over });
    assert.equal(location(r).searchParams.get('m'), code, JSON.stringify(over));
  }
  assert.equal(t.store.list().length, 0);
  assert.ok(HOST.test('wd5-impl-services1.myworkday.com'));
  assert.equal(suggestServicesHost('impl.wd119.myworkday.com'), 'impl-services1.wd119.myworkday.com');
});

// ---------------------------------------------------------------- Authorise
test('Authorise: redirect to the tenant\'s sign-in, bound to the browser; callback stores the refresh token sealed', async () => {
  const t = setup();
  await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret, pkce: 'on' });
  const [c] = t.store.list();
  assert.equal(c.status, 'needs_authorise');
  const page = await t.call('GET', '/connections');
  assert.match(page.headers['Content-Security-Policy'], /form-action 'self' https:\/\/impl\.wd119\.myworkday\.com/);
  const a = await post(t, '/connections/authorise', { id: c.id });
  assert.equal(a.status, 303);
  const loc = new URL(a.headers.Location);
  assert.equal(loc.origin + loc.pathname, 'https://impl.wd119.myworkday.com/demo_t1/authorize');
  assert.equal(loc.searchParams.get('client_id'), 'cid-1');
  assert.equal(loc.searchParams.get('redirect_uri'), `${BASE}/oauth/workday/callback`);
  assert.equal(loc.searchParams.get('code_challenge_method'), 'S256');
  noSecrets(a.headers.Location);
  const state = loc.searchParams.get('state');
  const nonce = a.headers['Set-Cookie'][0].match(new RegExp(`${BIND_COOKIE}=([^;]+)`))[1];
  assert.match(a.headers['Set-Cookie'][0], /HttpOnly; Secure; SameSite=Lax/);
  assert.ok(isConnectionsState(t.cfg, state));
  assert.ok(!isConnectionsState(t.cfg, 'x' + state));
  // another browser (no bind cookie) cannot finish it
  const stolen = await connectionsCallback({ query: { state, code: SECRETS.code }, headers: {}, ip: '9.9.9.9' }, t.cfg);
  assert.equal(stolen.status, 400);
  assert.equal(workdayCalls.length, 0);
  workdayHandler = async (url, init) => {
    assert.equal(url, 'https://impl-services1.wd119.myworkday.com/ccx/oauth2/demo_t1/token');
    const p = new URLSearchParams(init.body);
    assert.equal(p.get('grant_type'), 'authorization_code');
    assert.equal(p.get('code'), SECRETS.code);
    assert.equal(p.get('redirect_uri'), `${BASE}/oauth/workday/callback`);
    assert.ok(p.get('code_verifier')?.length >= 43);
    return tokenOk();
  };
  const cb = await connectionsCallback({ query: { state, code: SECRETS.code }, headers: { cookie: `${BIND_COOKIE}=${nonce}` }, ip: '1.2.3.4' }, t.cfg);
  assert.equal(cb.status, 303);
  assert.equal(location(cb).searchParams.get('m'), 'authorised');
  noSecrets(JSON.stringify(cb));
  const stored = t.store.get(c.id);
  assert.equal(stored.status, 'ready');
  assert.equal(open(stored).refresh_token, SECRETS.refresh_token);
  assert.equal(open(stored).client_secret, SECRETS.client_secret);
  noSecrets((await t.call('GET', '/connections')).body);
});

test('Authorise: a connection edited during sign-in, or a token without a refresh token, stores nothing', async () => {
  const t = setup();
  await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret });
  const id = t.store.list()[0].id;
  const start = async () => {
    const a = await post(t, '/connections/authorise', { id });
    return { state: new URL(a.headers.Location).searchParams.get('state'), cookie: `${BIND_COOKIE}=${a.headers['Set-Cookie'][0].match(new RegExp(`${BIND_COOKIE}=([^;]+)`))[1]}` };
  };
  workdayHandler = async () => tokenOk({ refresh: null });
  let s = await start();
  let cb = await connectionsCallback({ query: { state: s.state, code: 'c' }, headers: { cookie: s.cookie } }, t.cfg);
  assert.equal(location(cb).searchParams.get('m'), 'no_refresh_token');
  s = await start();
  await post(t, '/connections/save', { id, ...DEMO, tenant: 'other_t', method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret });
  workdayHandler = async () => tokenOk();
  cb = await connectionsCallback({ query: { state: s.state, code: 'c' }, headers: { cookie: s.cookie } }, t.cfg);
  assert.equal(location(cb).searchParams.get('m'), 'changed_during_sign_in');
  const c = t.store.get(id);
  assert.equal(open(c).refresh_token, undefined);
});

test('the site\'s own API client works only for its own tenant and hosts', async () => {
  const t = setup({ envExtra: { WORKDAY_TENANT_URL: 'https://impl.wd119.myworkday.com/demo_t1', WORKDAY_SERVICES_HOST: 'impl-services1.wd119.myworkday.com', WORKDAY_CLIENT_ID: 'site-client', WORKDAY_CLIENT_SECRET: SECRETS.client_secret } });
  const bad = await post(t, '/connections/save', { ...DEMO, tenant: 'other_t', method: 'oauth_code', worker_client: 'on' });
  assert.equal(location(bad).searchParams.get('m'), 'worker_client_mismatch');
  const ok = await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', worker_client: 'on' });
  assert.equal(location(ok).searchParams.get('m'), 'saved_authorise');
  const a = await post(t, '/connections/authorise', { id: t.store.list()[0].id });
  assert.equal(new URL(a.headers.Location).searchParams.get('client_id'), 'site-client');
  assert.equal(new URL(a.headers.Location).searchParams.get('code_challenge'), null);
  noSecrets((await t.call('GET', '/connections')).body);
});

// ---------------------------------------------------------------- default, delete, history
test('default and delete; delete needs the tenant name typed; history records who, never values', async () => {
  const t = setup();
  workdayHandler = async () => new Response('<ok/>', { status: 200 });
  await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'isu_password', username: 'u1', password: SECRETS.password });
  await post(t, '/connections/save', { ...DEMO, label: 'Second', tenant: 'demo_t2', ...OWNED, method: 'isu_password', username: 'u2', password: SECRETS.password });
  const [a, b] = t.store.list();
  assert.equal(t.store.list().filter((c) => c.is_default).length, 1);
  await post(t, '/connections/default', { id: b.id });
  assert.equal(t.store.list().find((c) => c.is_default).id, b.id);
  const no = await post(t, '/connections/delete', { id: a.id, confirm: 'wrong' });
  assert.equal(location(no).searchParams.get('m'), 'delete_confirm');
  const yes = await post(t, '/connections/delete', { id: a.id, confirm: a.tenant });
  assert.equal(location(yes).searchParams.get('m'), 'deleted');
  assert.equal(t.store.list().length, 1);
  const h = t.store.history();
  assert.ok(h.some((x) => x.action === 'deleted' && x.by === OWNER));
  noSecrets(JSON.stringify(h));
});

test('log lines carry an owner pseudonym, never an email or a secret', async () => {
  const t = setup();
  const lines = [];
  const orig = console.log;
  console.log = (x) => lines.push(String(x));
  try {
    workdayHandler = async () => new Response('<ok/>', { status: 200 });
    await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'isu_password', username: 'u1', password: SECRETS.password });
    await t.call('GET', '/connections', { token: jwt({ email: 'stranger@example.com' }) });
  } finally { console.log = orig; }
  assert.ok(lines.length >= 2);
  for (const l of lines) { noSecrets(l); assert.ok(!l.includes('@example.com'), l); }
});

// ---------------------------------------------------------------- security review fixes (PR #227)
test('hosts: only tenant hosts, sign-in and services host in the same data centre', async () => {
  for (const h of ['www.workday.com', 'blog.workday.com', 'community.workday.com']) assert.ok(!HOST.test(h), h);
  for (const h of ['wd2-impl.workday.com', 'wd2-impl-services1.workday.com', 'acme.wd5.myworkday.com', 'wd5-services1.myworkday.com']) assert.ok(HOST.test(h), h);
  const t = setup();
  const r = await post(t, '/connections/save', { ...DEMO, ...OWNED, services_host: 'impl-services1.wd5.myworkday.com', method: 'isu_password', username: 'u', password: SECRETS.password });
  assert.equal(location(r).searchParams.get('m'), 'bad_host_pair');
});

test('unattended credentials need an owner of record and a grant; Authorise does not', async () => {
  const t = setup();
  const a = await post(t, '/connections/save', { ...DEMO, method: 'isu_password', username: 'u', password: SECRETS.password });
  assert.equal(location(a).searchParams.get('m'), 'needs_owner_of_record');
  const b = await post(t, '/connections/save', { ...DEMO, owner_of_record: 'HR systems lead', grant: '', method: 'refresh_token', client_id: 'c' });
  assert.equal(location(b).searchParams.get('m'), 'needs_grant');
  const c = await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret });
  assert.equal(location(c).searchParams.get('m'), 'saved_authorise');
  workdayHandler = async () => new Response('<ok/>', { status: 200 });
  await post(t, '/connections/save', { ...DEMO, tenant: 'demo_t2', ...OWNED, method: 'isu_password', username: 'u', password: SECRETS.password });
  const page = (await t.call('GET', '/connections')).body;
  assert.match(page, /Owner of record: Integration owner/);
  assert.match(page, /interactive use only/);
  assert.match(page, /unattended service account/);
  assert.ok(t.store.history().some((h) => /owner of record: Integration owner; grant: ISSG_Map/.test(h.note || '')));
  // the site's own API client is for signing people in only, never for an unattended connection
  const t2 = setup({ envExtra: { WORKDAY_TENANT_URL: 'https://impl.wd119.myworkday.com/demo_t1', WORKDAY_SERVICES_HOST: 'impl-services1.wd119.myworkday.com', WORKDAY_CLIENT_ID: 'site-client', WORKDAY_CLIENT_SECRET: SECRETS.client_secret } });
  await post(t2, '/connections/save', { ...DEMO, ...OWNED, method: 'refresh_token', worker_client: 'on', client_id: 'own', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token });
  assert.equal(JSON.parse(t2.store.list()[0].settings).worker_client, false);
});

test('key rotation: blobs under the old key still open, are re-sealed on use, and Re-seal all finishes the job', async () => {
  const t = setup();
  workdayHandler = async () => new Response('<ok/>', { status: 200 });
  await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'isu_password', username: 'u1', password: SECRETS.password });
  await post(t, '/connections/save', { ...DEMO, tenant: 'demo_t2', ...OWNED, method: 'isu_password', username: 'u2', password: SECRETS.password });
  const NEW = 'n'.repeat(40);
  const cfg2 = connectionsConfig({ ...t.env, CONNECTIONS_SEALING_KEY: NEW, CONNECTIONS_SEALING_KEY_OLD: SEAL });
  assert.ok(cfg2.ok);
  const call2 = (method, path, body) => handleConnections({ method, path, body, ip: '1.2.3.4', headers: { 'cf-access-jwt-assertion': jwt({}), ...(method === 'POST' ? { origin: BASE, 'content-type': 'application/x-www-form-urlencoded' } : {}) } }, { __cfg: cfg2 });
  const page = await call2('GET', '/connections');
  assert.match(page.body, /rotation is in progress/);
  const [a] = t.store.list();
  await call2('POST', '/connections/test', new URLSearchParams({ form: formToken(page.body), id: a.id }).toString());
  assert.ok(t.store.get(a.id).creds.startsWith(`c2.${keyId(NEW)}.`));
  const r = await call2('POST', '/connections/reseal', new URLSearchParams({ form: formToken(page.body) }).toString());
  assert.equal(location(r).searchParams.get('m'), 'resealed');
  for (const c of t.store.list()) {
    const full = t.store.get(c.id);
    assert.ok(full.creds.startsWith(`c2.${keyId(NEW)}.`));
    assert.equal(openCreds({ current: NEW }, full, full.creds).secrets.password, SECRETS.password);
  }
});

test('callback: a state is used once, the initiator must still be an owner, and the cookie is always cleared', async () => {
  const t = setup();
  await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret });
  const id = t.store.list()[0].id;
  const start = async () => {
    const a = await post(t, '/connections/authorise', { id });
    return { state: new URL(a.headers.Location).searchParams.get('state'), cookie: `${BIND_COOKIE}=${a.headers['Set-Cookie'][0].match(new RegExp(`${BIND_COOKIE}=([^;]+)`))[1]}` };
  };
  const clears = (r) => assert.ok((r.headers['Set-Cookie'] || []).some((x) => x.startsWith(`${BIND_COOKIE}=;`) && /Max-Age=0/.test(x)), JSON.stringify(r.headers));
  workdayHandler = async () => tokenOk();
  let s = await start();
  const first = await connectionsCallback({ query: { state: s.state, error: 'access_denied' }, headers: { cookie: s.cookie } }, t.cfg);
  clears(first);
  const replay = await connectionsCallback({ query: { state: s.state, code: 'c' }, headers: { cookie: s.cookie } }, t.cfg);
  assert.equal(replay.status, 400);
  assert.match(replay.body, /already used/);
  clears(replay);
  clears(await connectionsCallback({ query: { state: 'nope', code: 'c' }, headers: {} }, t.cfg));
  s = await start();
  const removed = connectionsConfig({ ...t.env, CONNECTIONS_OWNERS: 'other@example.com' });
  const r = await connectionsCallback({ query: { state: s.state, code: 'c' }, headers: { cookie: s.cookie } }, removed);
  assert.equal(r.status, 403);
  clears(r);
  assert.equal(workdayCalls.length, 0);
});

test('a refresh token rotated by another request is not overwritten (compare-and-swap)', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 200 }));
  await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'refresh_token', client_id: 'cid-1', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token });
  const id = t.store.list()[0].id;
  workdayHandler = async (url) => {
    if (url.endsWith('/token')) {
      // while this request is with Workday, another one stores its own rotated token
      const c = t.store.get(id);
      t.store.setCreds(id, c, sealCreds(SEAL, c, { client_secret: SECRETS.client_secret, refresh_token: 'fake-other-rotation-7' }), 'ready', 'x');
      return tokenOk({ refresh: SECRETS.rotated });
    }
    return new Response('{}', { status: 200 });
  };
  const r = await post(t, '/connections/test', { id });
  assert.equal(location(r).searchParams.get('m'), 'test_failed');
  assert.equal(open(t.store.get(id)).refresh_token, 'fake-other-rotation-7');
});

test('the connections rate limit is its own: public /mcp traffic cannot use it up', async () => {
  const { rateLimited } = await import('../../mcp/server.js');
  const t = setup();
  for (let i = 0; i < 1300; i++) rateLimited('anon-' + i);
  assert.equal((await t.call('GET', '/connections')).status, 200);
});

// ---------------------------------------------------------------- security review round 2 (before CONN-002)
test('job eligibility: only attested service accounts whose test passed and that no test found to be a person', async () => {
  const t = setup();
  // a refresh token that turns out to be a person's: workers/me answers
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{"id":"w1"}', { status: 200 }));
  await post(t, '/connections/save', { ...DEMO, ...OWNED, service_account: 'on', method: 'refresh_token', client_id: 'cid-1', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token });
  const id = t.store.list()[0].id;
  let c = t.store.list()[0];
  assert.equal(c.status, 'ready');
  assert.equal(c.person_check, 'person');
  assert.deepEqual(jobEligibility(c).eligible, false);
  assert.match(jobEligibility(c).reason, /person/);
  // re-saving with the same secrets keeps the finding; it is not cleared by an edit
  await post(t, '/connections/save', { id, ...DEMO, ...OWNED, label: 'Renamed', service_account: 'on', method: 'refresh_token', client_id: 'cid-1' });
  assert.equal(jobEligibility(t.store.list()[0]).eligible, false);
  // a new token that is not a worker's, attested as a service account, is eligible
  // (Workday hands back the same new token, not the person's one: L1 remembers that one wherever it appears.)
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk({ refresh: 'fake-new-isu-token-8' }) : new Response('{}', { status: 404 }));
  await post(t, '/connections/save', { id, ...DEMO, ...OWNED, service_account: 'on', method: 'refresh_token', client_id: 'cid-1', refresh_token: 'fake-new-isu-token-8' });
  c = t.store.list()[0];
  assert.equal(jobEligibility(c).eligible, true, jobEligibility(c).reason);
  // without the attestation it is not
  await post(t, '/connections/save', { id, ...DEMO, ...OWNED, method: 'refresh_token', client_id: 'cid-1' });
  assert.equal(jobEligibility(t.store.list()[0]).eligible, false);
  assert.match((await t.call('GET', '/connections')).body, /Not for unattended jobs: not attested as a service account/);
  // Authorise is never eligible
  assert.equal(jobEligibility({ method: 'oauth_code', status: 'ready', settings: '{"service_account":true}' }).eligible, false);
});

test('save is compare-and-swap: it cannot put back a token a test rotated meanwhile', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 404 }));
  await post(t, '/connections/save', { ...DEMO, ...OWNED, method: 'refresh_token', client_id: 'cid-1', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token });
  const id = t.store.list()[0].id;
  const realGet = t.store.get.bind(t.store);
  let once = true;
  t.store.get = (x) => {
    const r = realGet(x);
    if (once && r) { once = false; const c = realGet(x); t.store.setCreds(x, c, sealCreds(SEAL, c, { client_secret: SECRETS.client_secret, refresh_token: SECRETS.rotated }), 'ready', 'x'); }
    return r;
  };
  const r = await post(t, '/connections/save', { id, ...DEMO, ...OWNED, label: 'Renamed', method: 'refresh_token', client_id: 'cid-1' });
  t.store.get = realGet;
  assert.equal(location(r).searchParams.get('m'), 'changed_meanwhile');
  assert.equal(open(t.store.get(id)).refresh_token, SECRETS.rotated);
});

test('an empty key list from Access is authoritative: cached keys are dropped, every token is refused', async () => {
  const t = setup();
  const tok = jwt({ exp: Math.floor(Date.now() / 1000) + 7200 });
  assert.deepEqual(await verifyAccess({ 'cf-access-jwt-assertion': tok }, t.cfg.access), { email: OWNER });
  _setAccessFetch(async () => new Response(JSON.stringify({ keys: [] }), { status: 200 }));
  // 11 minutes on, the cache is stale and the team now publishes no keys
  assert.equal((await verifyAccess({ 'cf-access-jwt-assertion': tok }, t.cfg.access, Date.now() + 11 * 60_000)).error, 'unknown_key');
  // whereas an unreachable team keeps the last good keys for the grace period
  _resetJwks();
  _setAccessFetch(async () => new Response(JSON.stringify({ keys: [jwk] }), { status: 200 }));
  await verifyAccess({ 'cf-access-jwt-assertion': tok }, t.cfg.access);
  _setAccessFetch(async () => new Response('down', { status: 503 }));
  assert.deepEqual(await verifyAccess({ 'cf-access-jwt-assertion': tok }, t.cfg.access, Date.now() + 11 * 60_000), { email: OWNER });
});

// ---------------------------------------------------------------- security review round 3
const RT = (extra = {}) => ({ ...DEMO, ...OWNED, service_account: 'on', method: 'refresh_token', client_id: 'cid-1', ...extra });

test('a person check that cannot finish is inconclusive, never eligible (network error, 503, 429)', async () => {
  for (const meAnswer of [() => { throw new TypeError('network'); }, () => new Response('', { status: 503 }), () => new Response('', { status: 429 }), () => new Response('', { status: 401 }), () => new Response('', { status: 302, headers: { Location: 'https://x.invalid/' } })]) {
    const t = setup();
    workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : meAnswer());
    await post(t, '/connections/save', RT({ client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
    const c = t.store.list()[0];
    assert.equal(c.status, 'ready');
    assert.equal(c.person_check, 'inconclusive');
    assert.equal(jobEligibility(c).eligible, false);
    assert.match(jobEligibility(c).reason, /could not confirm/);
  }
});

test('the person mark is sticky: a later "no worker" answer does not clear it; new secrets do', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 200 }));
  await post(t, '/connections/save', RT({ client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  const id = t.store.list()[0].id;
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 404 }));
  await post(t, '/connections/test', { id });
  assert.equal(t.store.list()[0].person_check, 'person');
  assert.equal(jobEligibility(t.store.list()[0]).eligible, false);
  // an edit that keeps the secrets keeps the mark
  await post(t, '/connections/save', RT({ id, label: 'Renamed', client_secret: '', refresh_token: '' }));
  assert.equal(t.store.list()[0].person_check, 'person');
  // L1: the mark follows the token. Another API client with the same token typed again keeps it, though this test's
  // workers/me now answers 404 (which can also mean a missing scope)
  await post(t, '/connections/save', RT({ id, client_id: 'cid-2', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  assert.equal(t.store.list()[0].person_check, 'person');
  assert.equal(jobEligibility(t.store.list()[0]).eligible, false);
  // a different token clears it
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk({ refresh: 'fake-other-token-9' }) : new Response('{}', { status: 404 }));
  await post(t, '/connections/save', RT({ id, client_id: 'cid-2', client_secret: SECRETS.client_secret, refresh_token: 'fake-other-token-9' }));
  assert.equal(t.store.list()[0].person_check, 'not_worker');
  assert.equal(jobEligibility(t.store.list()[0]).eligible, true);
});

test('a save racing a test cannot drop the person mark, and a stale test cannot overwrite the save', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 404 }));
  await post(t, '/connections/save', RT({ client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  const id = t.store.list()[0].id;
  assert.equal(jobEligibility(t.store.list()[0]).eligible, true);
  const page = await t.call('GET', '/connections');
  const form = formToken(page.body);
  // the test finds a person while the owner's save (same secrets, new owner of record) lands in between
  let saveDone;
  workdayHandler = async (url) => {
    if (url.endsWith('/token') && saveDone) return tokenOk();
    if (url.endsWith('/token')) {
      saveDone = true;
      await t.call('POST', '/connections/save', { body: new URLSearchParams({ form, ...RT({ id, owner_of_record: 'New owner', client_secret: '', refresh_token: '' }) }).toString() });
      return tokenOk();
    }
    return new Response('{}', { status: 200 });
  };
  await t.call('POST', '/connections/test', { body: new URLSearchParams({ form, id }).toString() });
  assert.ok(saveDone);
  const c = t.store.list()[0];
  assert.equal(c.person_check, 'person', 'the person finding survives the race');
  assert.equal(JSON.parse(c.settings).owner_of_record, 'New owner', 'the save survives the race');
  assert.equal(jobEligibility(c).eligible, false);
});

test('a test whose secrets were replaced meanwhile is dropped, not recorded against the new ones', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk({ refresh: null }) : new Response('{}', { status: 404 }));
  await post(t, '/connections/save', RT({ client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  const id = t.store.list()[0].id;
  assert.equal(t.store.list()[0].person_check, 'not_worker');
  const page = await t.call('GET', '/connections');
  const form = formToken(page.body);
  // The outer test's workers/me answers 503 (inconclusive) only after new secrets were saved and tested (404).
  let raced = false;
  workdayHandler = async (url) => {
    if (url.endsWith('/token')) return tokenOk({ refresh: null });
    if (!raced) {
      raced = true;
      await t.call('POST', '/connections/save', { body: new URLSearchParams({ form, ...RT({ id, refresh_token: 'fake-refresh-token-10' }) }).toString() });
      return new Response('{}', { status: 503 });
    }
    return new Response('{}', { status: 404 });
  };
  const blobAfterSave = () => t.store.get(id).creds;
  await t.call('POST', '/connections/test', { body: new URLSearchParams({ form, id }).toString() });
  assert.ok(raced);
  const c = t.store.list()[0];
  assert.equal(c.person_check, 'not_worker', 'the stale inconclusive result was not stored over the new secrets\' result');
  assert.ok(blobAfterSave());
  assert.ok(t.store.history().filter((h) => h.action === 'test_passed').length >= 2);
});

test('eligibility needs a passing last test; the attestation is in history; ISU relies on the attestation alone', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 404 }));
  await post(t, '/connections/save', RT({ client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  const id = t.store.list()[0].id;
  assert.equal(jobEligibility(t.store.list()[0]).eligible, true);
  workdayHandler = async () => new Response(JSON.stringify({ error: 'invalid_grant' }), { status: 400 });
  await post(t, '/connections/test', { id });
  assert.equal(t.store.list()[0].status, 'failing');
  assert.equal(jobEligibility(t.store.list()[0]).eligible, false);
  assert.match(jobEligibility(t.store.list()[0]).reason, /last test did not pass/);
  assert.ok(t.store.history().some((h) => /attested: an Integration System User, not a person/.test(h.note || '')));
  workdayHandler = async () => new Response('<ok/>', { status: 200 });
  await post(t, '/connections/save', { ...DEMO, tenant: 'demo_t3', ...OWNED, service_account: 'on', method: 'isu_password', username: 'u', password: SECRETS.password });
  const isu = t.store.list().find((c) => c.tenant === 'demo_t3');
  assert.equal(jobEligibility(isu).eligible, true);
  assert.match(jobEligibility(isu).reason, /no technical person check/);
});

test('a person found by a test is marked even when the result itself is dropped by a racing save (L2)', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk({ refresh: null }) : new Response('{}', { status: 404 }));
  await post(t, '/connections/save', RT({ client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  const id = t.store.list()[0].id;
  const form = formToken((await t.call('GET', '/connections')).body);
  let raced = false;
  workdayHandler = async (url) => {
    if (url.endsWith('/token')) return tokenOk({ refresh: null });
    if (!raced) {
      raced = true;
      await t.call('POST', '/connections/save', { body: new URLSearchParams({ form, ...RT({ id, refresh_token: 'fake-refresh-token-11' }) }).toString() });
      return new Response('{}', { status: 200 });
    }
    return new Response('{}', { status: 404 });
  };
  await t.call('POST', '/connections/test', { body: new URLSearchParams({ form, id }).toString() });
  assert.ok(raced);
  assert.equal(t.store.list()[0].person_check, 'person', 'erring on the safe side: a person was seen, so the connection is not job-eligible');
  assert.equal(jobEligibility(t.store.list()[0]).eligible, false);
});

test('a refresh-token connection whose person check never ran is not eligible', () => {
  const row = { method: 'refresh_token', status: 'ready', person_check: null, settings: JSON.stringify({ service_account: true }) };
  assert.equal(jobEligibility(row).eligible, false);
  assert.equal(jobEligibility({ ...row, person_check: 'not_worker' }).eligible, true);
});

// ---------------------------------------------------------------- GitHub sign-in (the free lock, no Zero Trust)
const GH = { GITHUB_OAUTH_CLIENT_ID: 'Iv1.fakeclient01', GITHUB_OAUTH_CLIENT_SECRET: 'fake-github-client-secret-000000', CONNECTIONS_GITHUB_OWNERS: '4242, 5151' };
const GH_ONLY = { ACCESS_TEAM_DOMAIN: '', ACCESS_AUD: '', CONNECTIONS_OWNERS: '', ...GH };
function ghSetup(user = { id: 4242, login: 'Phill-Owner' }, extra = {}) {
  const t = setup({ envExtra: { ...GH_ONLY, ...extra } });
  const calls = [];
  _setGithubFetch(async (url, init = {}) => {
    calls.push({ url: String(url), init });
    if (String(url) === 'https://github.com/login/oauth/access_token') return new Response(JSON.stringify({ access_token: 'fake-gh-token-1', token_type: 'bearer', scope: '' }), { status: 200 });
    if (String(url) === 'https://api.github.com/user') return new Response(JSON.stringify(user), { status: 200 });
    if (String(url).startsWith('https://api.github.com/applications/')) return new Response(null, { status: 204 });
    return new Response('', { status: 404 });
  });
  const raw = (method, path, { query = {}, cookie = '', body, headers = {} } = {}) => handleConnections({ method, path, query, body, ip: '1.2.3.4', headers: { ...(cookie ? { cookie } : {}), ...(method === 'POST' ? { origin: BASE, 'content-type': 'application/x-www-form-urlencoded' } : {}), ...headers } }, { __cfg: t.cfg });
  return { ...t, calls, raw };
}
const setCookies = (r) => [].concat(r.headers['Set-Cookie'] || []);
const cookieVal = (r, name) => { const c = setCookies(r).find((x) => x.startsWith(name + '=')); return c ? c.slice(name.length + 1).split(';')[0] : null; };
async function ghSignIn(t) {
  const s = await t.raw('GET', '/connections/signin');
  const loc = new URL(s.headers.Location);
  const bind = cookieVal(s, GH_BIND_COOKIE);
  const cb = await t.raw('GET', GH_CALLBACK_PATH, { query: { code: 'fake-gh-code', state: loc.searchParams.get('state') }, cookie: `${GH_BIND_COOKIE}=${bind}` });
  return { s, loc, bind, cb, session: cookieVal(cb, SESSION_COOKIE) };
}

test('GitHub lock: works without any Access setting; signed-out visitors get only a sign-in link', async () => {
  const t = ghSetup();
  assert.equal(t.cfg.ok, true);
  const anon = await t.raw('GET', '/connections');
  assert.equal(anon.status, 200);
  assert.match(anon.body, /href="\/connections\/signin"/);
  assert.ok(!/Demo tenant|name="form"/.test(anon.body));
  assert.equal((await t.raw('POST', '/connections/save', { body: 'x=1' })).status, 403);
});

test('GitHub lock: sign-in asks for no scopes, uses PKCE and a browser-bound state; the token is revoked, a session cookie set', async () => {
  const t = ghSetup();
  const { loc, cb, session, s } = await ghSignIn(t);
  assert.equal(loc.origin + loc.pathname, 'https://github.com/login/oauth/authorize');
  assert.equal(loc.searchParams.get('redirect_uri'), BASE + GH_CALLBACK_PATH);
  assert.equal(loc.searchParams.get('scope'), null);
  assert.equal(loc.searchParams.get('code_challenge_method'), 'S256');
  assert.match(setCookies(s)[0], /Path=\/connections\/github; Max-Age=600; HttpOnly; Secure; SameSite=Lax/);
  assert.equal(cb.status, 303);
  assert.equal(cb.headers.Location, '/connections?m=signed_in');
  assert.ok(session);
  assert.match(setCookies(cb).find((c) => c.startsWith(SESSION_COOKIE)), /^__Host-wdmap_csess=[^;]+; Path=\/; Max-Age=28800; HttpOnly; Secure; SameSite=Lax$/);
  const ex = t.calls.find((c) => c.url.endsWith('/access_token'));
  assert.match(ex.init.body, /code_verifier=/);
  assert.ok(t.calls.some((c) => c.url === 'https://api.github.com/applications/Iv1.fakeclient01/token' && c.init.method === 'DELETE'), 'token revoked');
  for (const r of [s, cb]) assert.ok(!JSON.stringify(r).includes('fake-gh-token-1') && !JSON.stringify(r).includes(GH.GITHUB_OAUTH_CLIENT_SECRET));
  const page = await t.raw('GET', '/connections', { cookie: `${SESSION_COOKIE}=${session}` });
  assert.equal(page.status, 200);
  assert.match(page.body, /Signed in as Phill-Owner on GitHub/);
  assert.match(page.body, /action="\/connections\/signout"/);
  // and it can act: POST with the form token, Origin and the session
  const form = formToken(page.body);
  const saved = await t.raw('POST', '/connections/save', { cookie: `${SESSION_COOKIE}=${session}`, body: new URLSearchParams({ form, ...DEMO, method: 'oauth_code', client_id: 'cid-1' }).toString() });
  assert.equal(saved.status, 303);
  assert.equal(t.store.list().length, 1);
  assert.equal(t.store.history()[0].by, 'github:4242');
});

test('GitHub lock: other accounts, replays, other browsers and tampered cookies are refused', async () => {
  const stranger = ghSetup({ id: 999, login: 'stranger' });
  const a = await ghSignIn(stranger);
  assert.equal(a.cb.status, 403);
  assert.equal(a.session, null);
  assert.ok(setCookies(a.cb).some((c) => c.startsWith(GH_BIND_COOKIE + '=;')));
  const t = ghSetup();
  const s = await t.raw('GET', '/connections/signin');
  const state = new URL(s.headers.Location).searchParams.get('state');
  assert.equal((await t.raw('GET', GH_CALLBACK_PATH, { query: { code: 'c', state } })).status, 400, 'no binding cookie');
  assert.equal((await t.raw('GET', GH_CALLBACK_PATH, { query: { code: 'c', state }, cookie: `${GH_BIND_COOKIE}=other` })).status, 400, 'other browser');
  const bind = cookieVal(s, GH_BIND_COOKIE);
  assert.equal((await t.raw('GET', GH_CALLBACK_PATH, { query: { code: 'c', state }, cookie: `${GH_BIND_COOKIE}=${bind}` })).status, 303);
  assert.equal((await t.raw('GET', GH_CALLBACK_PATH, { query: { code: 'c', state }, cookie: `${GH_BIND_COOKIE}=${bind}` })).status, 400, 'state used once');
  assert.equal((await t.raw('GET', GH_CALLBACK_PATH, { query: { code: 'c', state: flipTag(state) }, cookie: `${GH_BIND_COOKIE}=${bind}` })).status, 400, 'tampered state');
  for (const bad of ['x', 'A'.repeat(60)]) {
    const r = await t.raw('GET', '/connections', { cookie: `${SESSION_COOKIE}=${bad}` });
    assert.match(r.body, /Sign in with GitHub/);
    assert.ok(setCookies(r).some((c) => c.startsWith(SESSION_COOKIE + '=;')), 'a bad session cookie is cleared');
  }
});

test('GitHub lock: removing the account from the owner list locks out its live session; sign-out clears it', async () => {
  const t = ghSetup();
  const { session } = await ghSignIn(t);
  const cookie = `${SESSION_COOKIE}=${session}`;
  const removed = connectionsConfig({ ...t.env, ...GH_ONLY, CONNECTIONS_GITHUB_OWNERS: '5151' });
  const r = await handleConnections({ method: 'GET', path: '/connections', headers: { cookie }, ip: '1.2.3.4' }, { __cfg: removed });
  assert.match(r.body, /Sign in with GitHub/);
  const page = await t.raw('GET', '/connections', { cookie });
  const out = await t.raw('POST', '/connections/signout', { cookie, body: new URLSearchParams({ form: formToken(page.body) }).toString() });
  assert.equal(out.status, 303);
  assert.ok(setCookies(out).some((c) => /^__Host-wdmap_csess=; Path=\/; Max-Age=0/.test(c)));
  // a copy of the signed-out cookie no longer works (its session id is recorded as ended)
  assert.match((await t.raw('GET', '/connections', { cookie })).body, /Sign in with GitHub/);
});

test('GitHub lock: owners are numeric ids only; a login name is never accepted', async () => {
  const cfg = connectionsConfig({ CONNECTIONS_SEALING_KEY: SEAL, TENANT_CONNECTIONS: {}, ...GH_ONLY, CONNECTIONS_GITHUB_OWNERS: 'Someone-Else' });
  assert.ok(cfg.problems.includes('CONNECTIONS_GITHUB_OWNERS (numeric GitHub account ids only)'));
  const t = ghSetup({ id: 7777, login: 'Someone-Else' }, { CONNECTIONS_GITHUB_OWNERS: '4242, Someone-Else' });
  const { cb, session } = await ghSignIn(t);
  assert.equal(cb.status, 403);
  assert.equal(session, null);
});

test('GitHub lock: the Workday Authorise callback needs the same, not signed-out, GitHub session', async () => {
  const t = ghSetup();
  const { session } = await ghSignIn(t);
  const cookie = `${SESSION_COOKIE}=${session}`;
  const page = await t.raw('GET', '/connections', { cookie });
  const form = formToken(page.body);
  await t.raw('POST', '/connections/save', { cookie, body: new URLSearchParams({ form, ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret }).toString() });
  const id = t.store.list()[0].id;
  const start = async () => { const go = await t.raw('POST', '/connections/authorise', { cookie, body: new URLSearchParams({ form, id }).toString() }); return { state: new URL(go.headers.Location).searchParams.get('state'), bind: cookieVal(go, BIND_COOKIE) }; };
  workdayHandler = async () => tokenOk();
  const a = await start();
  assert.equal((await connectionsCallback({ query: { code: SECRETS.code, state: a.state }, headers: { cookie: `${BIND_COOKIE}=${a.bind}` }, ip: '1.2.3.4' }, t.cfg)).status, 403, 'no session');
  const b = await start();
  const ok = await connectionsCallback({ query: { code: SECRETS.code, state: b.state }, headers: { cookie: `${BIND_COOKIE}=${b.bind}; ${cookie}` }, ip: '1.2.3.4' }, t.cfg);
  assert.equal(ok.headers.Location, `/connections?m=authorised&c=${id}`);
  const c = await start();
  await t.raw('POST', '/connections/signout', { cookie, body: new URLSearchParams({ form }).toString() });
  assert.equal((await connectionsCallback({ query: { code: SECRETS.code, state: c.state }, headers: { cookie: `${BIND_COOKIE}=${c.bind}; ${cookie}` }, ip: '1.2.3.4' }, t.cfg)).status, 403, 'signed out meanwhile');
});

test('both locks set up: Access AND the GitHub session are each required', async () => {
  const t = ghSetup(undefined, { ACCESS_TEAM_DOMAIN: TEAM, ACCESS_AUD: AUD, CONNECTIONS_OWNERS: OWNER });
  assert.ok(t.cfg.access.configured && t.cfg.github.configured);
  const { session } = await ghSignIn(t);
  const cookie = `${SESSION_COOKIE}=${session}`;
  assert.equal((await t.raw('GET', '/connections', { cookie })).status, 403, 'GitHub alone');
  assert.equal((await t.raw('GET', '/connections', { cookie, headers: { 'cf-access-jwt-assertion': jwt({ email: 'x@example.com' }) } })).status, 403, 'GitHub + a non-owner Access token');
  assert.match((await t.raw('GET', '/connections', { headers: { 'cf-access-jwt-assertion': jwt({}) } })).body, /Sign in with GitHub/, 'Access alone');
  const both = await t.raw('GET', '/connections', { cookie, headers: { 'cf-access-jwt-assertion': jwt({}) } });
  assert.equal(both.status, 200);
  assert.match(both.body, /Signed in as Phill-Owner on GitHub/);
});

test('GitHub lock: GET only; a failed token revoke is logged; junk callbacks claim nothing', async () => {
  const t = ghSetup();
  assert.equal((await t.raw('HEAD', GH_CALLBACK_PATH)).status, 405);
  assert.equal((await t.raw('HEAD', '/connections/signin')).status, 405);
  const s = await t.raw('GET', '/connections/signin');
  const state = new URL(s.headers.Location).searchParams.get('state');
  const bind = cookieVal(s, GH_BIND_COOKIE);
  _setGithubFetch(async () => new Response('{}', { status: 400 }));
  assert.equal((await t.raw('GET', GH_CALLBACK_PATH, { query: { code: 'junk', state }, cookie: `${GH_BIND_COOKIE}=${bind}` })).status, 502);
  _setGithubFetch(async (url) => String(url).endsWith('/access_token') ? new Response(JSON.stringify({ access_token: 'fake-gh-token-1' }), { status: 200 })
    : String(url).endsWith('/user') ? new Response(JSON.stringify({ id: 4242, login: 'phill' }), { status: 200 }) : new Response('', { status: 500 }));
  const logs = []; const orig = console.log; console.log = (x) => logs.push(String(x));
  let ok;
  try { ok = await t.raw('GET', GH_CALLBACK_PATH, { query: { code: 'real', state }, cookie: `${GH_BIND_COOKIE}=${bind}` }); } finally { console.log = orig; }
  assert.equal(ok.status, 303, 'the junk callback did not use up the state');
  assert.ok(logs.some((l) => /github_token_revoke_failed/.test(l)));
  assert.ok(!logs.some((l) => l.includes('fake-gh-token-1')));
});

test('with no lock set up at all, the page answers 503, never 500', async () => {
  const cfg = connectionsConfig({ CONNECTIONS_SEALING_KEY: SEAL, TENANT_CONNECTIONS: sqlStore() });
  assert.equal(cfg.ok, false);
  const r = await handleConnections({ method: 'GET', path: '/connections', headers: { 'cf-access-jwt-assertion': jwt({}) } }, { __cfg: cfg });
  assert.equal(r.status, 503);
  assert.ok(!/GITHUB_OAUTH/.test(r.body));
});

test('GitHub lock: a successful token revoke logs nothing', async () => {
  const t = ghSetup();
  const logs = []; const orig = console.log; console.log = (x) => logs.push(String(x));
  try { assert.equal((await ghSignIn(t)).cb.status, 303); } finally { console.log = orig; }
  assert.ok(!logs.some((l) => /revoke_failed/.test(l)));
  assert.ok(t.calls.some((c) => c.url.includes('/applications/') && c.init.method === 'DELETE'));
});

// ---------------------------------------------------------------- CONN-003: live tenant tools per connection
test('CONN-003: connection paths and sign-in states are recognised exactly', () => {
  const id = 'c_0123456789ab';
  assert.deepEqual(splitConnectionPath(`/t/${id}/live/mcp`), { conn: id, rest: '/live/mcp' });
  assert.deepEqual(splitConnectionPath(`/t/${id}/oauth/token`), { conn: id, rest: '/oauth/token' });
  assert.deepEqual(splitConnectionPath(`/.well-known/oauth-authorization-server/t/${id}`), { conn: id, rest: '/.well-known/oauth-authorization-server' });
  assert.deepEqual(splitConnectionPath(`/.well-known/oauth-protected-resource/t/${id}/live/mcp`), { conn: id, rest: '/.well-known/oauth-protected-resource/live/mcp' });
  for (const p of ['/t/c_0123/live/mcp', `/t/${id}`, `/t/${id.toUpperCase()}/live/mcp`, '/live/mcp', `/x/t/${id}/live/mcp`, `/t/${id}x/live/mcp`]) assert.equal(splitConnectionPath(p), null, p);
  assert.deepEqual(stateConnection(`${id}.abc.def`), { conn: id, state: 'abc.def' });
  for (const s of ['abc', `${id}.`, `c_01.abc`, undefined, 'x'.repeat(5000)]) assert.equal(stateConnection(s), null, String(s).slice(0, 20));
});

test('CONN-003: only an Authorise connection the owner offers is served, with its own tenant and client', async () => {
  const t = setup(); _resetLiveCache();
  await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret, live: 'on' });
  await post(t, '/connections/save', { ...DEMO, label: 'Not offered', method: 'oauth_code', client_id: 'cid-2', client_secret: SECRETS.client_secret });
  await post(t, '/connections/save', { ...DEMO, label: 'Refresh token', method: 'refresh_token', client_id: 'cid-3', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token, live: 'on', ...OWNED });
  const rows = await t.store.list();
  const by = (l) => rows.find((r) => r.label === l);
  const offered = by('Demo tenant'), not = by('Not offered'), rt = by('Refresh token');
  assert.ok(offered && not && rt);
  assert.equal(liveOffered(await t.store.get(offered.id)), true);
  assert.equal(JSON.parse((await t.store.get(rt.id)).settings).live, false, 'live is only ever set for an Authorise connection');
  const env = await connectionEnv(t.env, offered.id, 'ip1');
  assert.equal(env.WORKDAY_TENANT_URL, `https://${DEMO.ui_host}/${DEMO.tenant}`);
  assert.equal(env.WORKDAY_SERVICES_HOST, DEMO.services_host);
  assert.equal(env.WORKDAY_CLIENT_ID, 'cid-1');
  assert.equal(env.WORKDAY_CLIENT_SECRET, SECRETS.client_secret);
  assert.equal(env.LIVE_CONNECTION, offered.id);
  for (const id of [not.id, rt.id, 'c_ffffffffffff']) assert.equal(await connectionEnv(t.env, id, 'ip1'), null, id);
  // The page shows the connector URL for an offered connection only.
  const page = (await t.call('GET', '/connections')).body;
  assert.ok(page.includes(`${BASE}/t/${offered.id}/live/mcp`));
  assert.ok(!page.includes(`/t/${not.id}/live/mcp`));
  noSecrets(page);
});

test('CONN-003: taking a connection off stops it within the cache time; random ids are rate limited', async () => {
  const t = setup(); _resetLiveCache();
  await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret, live: 'on' });
  const [c] = await t.store.list();
  const now = Date.now();
  assert.ok(await connectionEnv(t.env, c.id, 'ip2', now));
  await post(t, '/connections/save', { id: c.id, ...DEMO, method: 'oauth_code', client_id: 'cid-1' });
  assert.equal(liveOffered(await t.store.get(c.id)), false, 'unticked');
  assert.ok(await connectionEnv(t.env, c.id, 'ip2', now + 1000), 'still cached');
  assert.equal(await connectionEnv(t.env, c.id, 'ip2', now + CACHE_MS + 1), null, 'gone after the cache time');
  _resetLimits(); _resetLiveCache();
  const get = t.store.get.bind(t.store); let reads = 0;
  t.store.get = (...a) => { reads++; return get(...a); };
  for (let i = 0; i < 200; i++) assert.equal(await connectionEnv(t.env, `c_${String(i).padStart(12, '0')}`, 'ip3', now), null);
  assert.ok(reads > 0 && reads < 100, `registry reads from one address are capped (${reads})`);
  assert.equal(await connectionEnv(t.env, c.id, 'ip3', now), null, 'that address is refused for a while, even for a real id');
});

test('CONN-003: a worker-client connection is served only while it still matches the Worker\'s own client', async () => {
  const wc = { WORKDAY_TENANT_URL: `https://${DEMO.ui_host}/${DEMO.tenant}`, WORKDAY_SERVICES_HOST: DEMO.services_host, WORKDAY_CLIENT_ID: 'worker-cid', WORKDAY_CLIENT_SECRET: 'fake-worker-secret-7' };
  const t = setup({ envExtra: wc }); _resetLiveCache();
  await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', worker_client: 'on', live: 'on' });
  const [c] = await t.store.list();
  const env = await connectionEnv(t.env, c.id, 'ip4');
  assert.equal(env.WORKDAY_CLIENT_ID, 'worker-cid');
  _resetLiveCache();
  assert.equal(await connectionEnv({ ...t.env, WORKDAY_SERVICES_HOST: 'other-services1.wd119.myworkday.com' }, c.id, 'ip4'), null);
});

test('CONN-003: a tenant name offered on two different hosts is refused, since sessions and ledgers key by name', async () => {
  const wc = { WORKDAY_TENANT_URL: `https://base.wd1.myworkday.com/${DEMO.tenant}`, WORKDAY_SERVICES_HOST: 'base-services1.wd1.myworkday.com', WORKDAY_CLIENT_ID: 'worker-cid', WORKDAY_CLIENT_SECRET: 'fake-worker-secret-7' };
  const t = setup({ envExtra: wc }); _resetLiveCache();
  await post(t, '/connections/save', { ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret, live: 'on' });
  const [c] = await t.store.list();
  assert.equal(await connectionEnv(t.env, c.id, 'ip5'), null, 'same name as the Worker\'s own tenant on other hosts');
  const t2 = setup(); _resetLiveCache();
  await post(t2, '/connections/save', { ...DEMO, method: 'oauth_code', client_id: 'cid-1', client_secret: SECRETS.client_secret, live: 'on' });
  const [a] = await t2.store.list();
  assert.ok(await connectionEnv(t2.env, a.id, 'ip5'));
  await post(t2, '/connections/save', { ...DEMO, label: 'Twin', ui_host: 'twin.wd5.myworkday.com', services_host: 'twin-services1.wd5.myworkday.com', method: 'oauth_code', client_id: 'cid-2', client_secret: SECRETS.client_secret, live: 'on' });
  _resetLiveCache();
  const twin = (await t2.store.list()).find((r) => r.label === 'Twin');
  assert.equal(await connectionEnv(t2.env, a.id, 'ip5'), null);
  assert.equal(await connectionEnv(t2.env, twin.id, 'ip5'), null);
});

// ---------------------------------------------------------------- L1: the person mark follows the token
test('L1: a token found to be a person\'s is marked again wherever it is pasted, and is never stored in clear', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{"id":"w1"}', { status: 200 }));
  await post(t, '/connections/save', RT({ client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  const [a] = t.store.list();
  assert.equal(a.person_check, 'person');
  const hashes = personHashes(t.cfg, a, SECRETS.refresh_token);
  assert.equal(hashes.length, 1);
  assert.equal(await t.store.isPersonToken(hashes), true);
  assert.ok(!hashes[0].includes(SECRETS.refresh_token));
  // the same token in a NEW connection, whose test can no longer see the worker (403: e.g. a client without the scope)
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 403 }));
  await post(t, '/connections/save', RT({ label: 'Second', client_id: 'cid-2', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  const b = t.store.list().find((r) => r.label === 'Second');
  assert.equal(b.person_check, 'person');
  assert.equal(jobEligibility(b).eligible, false);
  assert.ok(t.store.history().some((h) => h.conn === b.id && h.action === 'person_token_reused'));
  assert.equal(await isPersonToken(t.cfg, t.store, b, SECRETS.refresh_token), true, 'a broker can ask the same question (CONN-002)');
  // the same token string on ANOTHER tenant is not touched
  const other = { ...a, tenant: 'other_t' };
  assert.equal(await isPersonToken(t.cfg, t.store, other, SECRETS.refresh_token), false);
  // the mark survives a sealing key rotation (the old key's hash still matches) and moves to the new key on the next find
  const rotated = connectionsConfig({ ...t.env, CONNECTIONS_SEALING_KEY: 'n'.repeat(40), CONNECTIONS_SEALING_KEY_OLD: SEAL });
  assert.equal(await isPersonToken(rotated, t.store, a, SECRETS.refresh_token), true);
  assert.equal(await isPersonToken(connectionsConfig({ ...t.env, CONNECTIONS_SEALING_KEY: 'n'.repeat(40) }), t.store, a, SECRETS.refresh_token), false, 'keyed: another key cannot test a token');
});

test('L1: a token already marked on another connection is marked by a plain test, and a rotation keeps the mark', async () => {
  const t = setup();
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk() : new Response('{}', { status: 404 }));
  await post(t, '/connections/save', RT({ client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  await post(t, '/connections/save', RT({ label: 'Twin', client_secret: SECRETS.client_secret, refresh_token: SECRETS.refresh_token }));
  const twin = t.store.list().find((r) => r.label === 'Twin'), first = t.store.list().find((r) => r.label !== 'Twin');
  assert.equal(first.person_check, 'not_worker');
  // the twin's test finds the person; the first connection's next test is marked from the denylist although Workday says 404
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk({ refresh: SECRETS.rotated }) : new Response('{"id":"w1"}', { status: 200 }));
  await post(t, '/connections/test', { id: twin.id });
  assert.equal(await t.store.isPersonToken(personHashes(t.cfg, twin, SECRETS.rotated)), true, 'the rotated token is remembered too');
  workdayHandler = async (url) => (url.endsWith('/token') ? tokenOk({ refresh: 'fake-after-rotation-10' }) : new Response('{}', { status: 404 }));
  await post(t, '/connections/test', { id: first.id });
  assert.equal(t.store.get(first.id).person_check, 'person');
  assert.equal(await t.store.isPersonToken(personHashes(t.cfg, first, 'fake-after-rotation-10')), true, 'a marked connection\'s rotated token stays marked');
});

// ---------------------------------------------------------------- CONN-002: the read-only broker for Actions jobs
const B_REPO = 'ppearson83-hash/workday-data-map';
const B_SECRET = { client_secret: 'fake-client-secret-1', refresh_token: 'fake-refresh-token-2' };
const B_C = { id: 'c_0123456789ab', label: 'Svc', env_kind: 'demo', ui_host: 'impl.wd119.myworkday.com', services_host: 'impl-services1.wd119.myworkday.com', tenant: 'demo_t1' };
// The OIDC signature is verifyGithubOidc's job (tested with the evals proxy); here a stand-in applies the same claim checks.
const B_GOOD = { iss: 'https://token.actions.githubusercontent.com', repository: B_REPO, ref: 'refs/heads/main', workflow_ref: `${B_REPO}/.github/workflows/capture.yml@refs/heads/main`,
  job_workflow_ref: `${B_REPO}/.github/workflows/capture.yml@refs/heads/main`, environment: 'tenant-read', event_name: 'workflow_dispatch', run_id: '9001', run_attempt: '1', sha: 'a'.repeat(40), actor_id: '1' };
const btok = (claims = {}) => 'h.' + Buffer.from(JSON.stringify({ ...B_GOOD, ...claims })).toString('base64url') + '.s';
_setOidcVerifier(async (token, { workflow, audience }) => {
  const c = JSON.parse(Buffer.from(token.split('.')[1], 'base64url').toString());
  assert.equal(audience, 'workday-data-map-broker');
  if (c.ref !== 'refs/heads/main') throw new Error('ref');
  if (c.workflow_ref !== `${B_REPO}/${workflow}@refs/heads/main`) throw new Error('workflow');
  return c;
});

const bsent = [];
function bsetup({ settings = {}, person_check = 'not_worker', method = 'refresh_token', status = 'ready', jobs = ['capture.yml'] } = {}) {
  _resetLimits(); _resetBroker(); bsent.length = 0;
  const store = sqlStore();
  const add = (row, sec = B_SECRET) => {
    store.upsert({ ...row, method, status, settings: JSON.stringify({ client_id: 'cid-1', owner_of_record: 'HR systems lead', grant: 'ISSG_Map', service_account: true, jobs, ...settings }), creds: sealCreds(SEAL, { ...row, method }, sec) }, 'owner');
    if (person_check === 'person') store.markPerson(row.id, 'test');
    else if (person_check) store.recordTest(row.id, status, 'test', 'test', person_check);
  };
  add(B_C);
  const env = { CONNECTIONS_SEALING_KEY: SEAL, LIVE_SEALING_KEY: 'l'.repeat(40), TENANT_CONNECTIONS: store, PUBLIC_BASE_URL: 'https://map.test', CONNECTIONS_GITHUB_OWNERS: '1', GITHUB_OAUTH_CLIENT_ID: 'Iv1.fakeclient01', GITHUB_OAUTH_CLIENT_SECRET: 'x'.repeat(40) };
  const tokenHandler = async (url, init) => {
    bsent.push({ url: String(url), method: init.method || 'GET', body: init.body });
    return new Response(JSON.stringify({ access_token: 'fake-access-3', refresh_token: B_SECRET.refresh_token, expires_in: 3600 }), { status: 200 });
  };
  _setWorkdayFetch(tokenHandler);
  _setLiveFetch(async (url, opts = {}) => {
    bsent.push({ url: String(url), method: opts.method || 'GET', body: opts.body, auth: opts.headers?.Authorization });
    const u = new URL(url);
    if (u.pathname.endsWith('/data')) return { ok: true, status: 200, text: async () => JSON.stringify({ total: 2, data: [{ workdayID: 'p1' }, { workdayID: 'p2' }] }) };
    if (u.pathname.includes('/ccx/service/')) return { ok: true, status: 200, text: async () => '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><wd:Get_Locations_Response xmlns:wd="urn:com.workday/bsvc"><wd:Response_Results><wd:Total_Results>0</wd:Total_Results><wd:Total_Pages>1</wd:Total_Pages></wd:Response_Results><wd:Response_Data/></wd:Get_Locations_Response></env:Body></env:Envelope>' };
    return { ok: true, status: 200, text: async () => JSON.stringify({ data: [{ id: 'x' }], total: 1 }) };
  });
  const call = (body, claims = {}, extra = {}) => handleBroker({ method: 'POST', ip: '9.9.9.9', headers: { authorization: 'Bearer ' + btok(claims), 'content-type': 'application/json', ...extra }, body: JSON.stringify({ connection: B_C.id, tenant: B_C.tenant, tool: 'wql', args: { query: 'SELECT workdayID FROM allWorkers', limit: 10 }, ...body }) }, env);
  return { store, env, call, add };
}
const bcode = (r) => JSON.parse(r.body).error;

test('CONN-002 broker: a read goes through: the Worker makes one GET on the connection\'s own host and returns rows, no token', async () => {
  const t = bsetup();
  const logs = []; const orig = console.log; console.log = (l) => logs.push(l);
  let r; try { r = await t.call({}); } finally { console.log = orig; }
  assert.equal(r.status, 200, r.body);
  assert.equal(r.headers['Cache-Control'], 'no-store');
  const j = JSON.parse(r.body);
  assert.equal(j.rows.length, 2);
  assert.ok(!r.body.includes('fake-access-3') && !r.body.includes(B_SECRET.refresh_token) && !r.body.includes(B_SECRET.client_secret), 'no secret in the reply');
  const reads = bsent.filter((x) => !x.url.endsWith('/token'));
  assert.equal(reads.length, 1);
  assert.equal(reads[0].method, 'GET');
  assert.ok(reads[0].url.startsWith(`https://${B_C.services_host}/ccx/api/wql/v1/${B_C.tenant}/data?`));
  const line = JSON.parse(logs.find((l) => String(l).includes('"audit":"broker"')));
  assert.equal(line.status, 'ok'); assert.equal(line.rows, 2); assert.equal(line.source, 'wql:allWorkers'); assert.equal(line.run_id, '9001');
  assert.ok(!JSON.stringify(logs).includes('fake-'), 'no secret in the log');
  assert.ok(!JSON.stringify(logs).includes('SELECT'), 'no query text in the log');
  const [run] = t.store.brokerRuns(B_C.id);
  assert.equal(run.calls, 1); assert.equal(run.rows, 2); assert.equal(run.workflow, 'capture.yml');
  // the access token is cached per connection: a second call makes no token request
  await t.call({}); assert.equal(bsent.filter((x) => x.url.endsWith('/token')).length, 1);
});

test('CONN-002 broker: callers: only main, an allow-listed workflow (also as the job workflow), tenant-read and a known event', async () => {
  const t = bsetup();
  const cases = {
    'a branch': { ref: 'refs/heads/feature', workflow_ref: `${B_REPO}/.github/workflows/capture.yml@refs/heads/feature` },
    'another workflow': { workflow_ref: `${B_REPO}/.github/workflows/ci.yml@refs/heads/main`, job_workflow_ref: `${B_REPO}/.github/workflows/ci.yml@refs/heads/main` },
    'a reusable workflow standing in': { job_workflow_ref: `${B_REPO}/.github/workflows/other.yml@refs/heads/main` },
    'tenant-write': { environment: 'tenant-write' },
    'no environment': { environment: undefined },
    'a pull request': { event_name: 'pull_request' },
    'pull_request_target': { event_name: 'pull_request_target' },
    'an unknown event': { event_name: 'issue_comment' },
  };
  for (const [name, claims] of Object.entries(cases)) assert.equal((await t.call({}, claims)).status, 401, name);
  assert.equal((await handleBroker({ method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' }, t.env)).status, 401, 'no token');
  assert.equal((await handleBroker({ method: 'GET', headers: {} }, t.env)).status, 405);
  for (const w of BROKER_WORKFLOWS) assert.equal((await verifyCaller(btok({ workflow_ref: `${B_REPO}/.github/workflows/${w}@refs/heads/main`, job_workflow_ref: `${B_REPO}/.github/workflows/${w}@refs/heads/main` }))).workflow, w);
  assert.equal(bsent.length, 0, 'nothing reached Workday');
});

test('CONN-002 broker: connections: Authorise, inconclusive, a person, a reused person token, an unticked workflow and ISU are refused', async () => {
  for (const [name, opts, want] of [
    ['oauth_code', { method: 'oauth_code' }, 'not_eligible'],
    ['inconclusive', { person_check: 'inconclusive' }, 'not_eligible'],
    ['never checked', { person_check: null }, 'not_eligible'],
    ['a person', { person_check: 'person' }, 'not_eligible'],
    ['not attested', { settings: { service_account: false } }, 'not_eligible'],
    ['last test failed', { status: 'failing' }, 'not_eligible'],
    ['workflow not ticked', { jobs: ['tenant-daily.yml'] }, 'not_allowed_for_workflow'],
    ['no jobs ticked', { jobs: [] }, 'not_allowed_for_workflow'],
    ['isu (not served in step 1)', { method: 'isu_password' }, 'method_not_served'],
  ]) {
    const t = bsetup(opts);
    const r = await t.call({});
    assert.equal(r.status, 403, name); assert.equal(bcode(r), want, name);
    assert.equal(bsent.length, 0, `${name}: nothing reached Workday`);
    assert.equal(t.store.brokerRuns(B_C.id)[0]?.refusals, 1, `${name}: the refusal is on the run's row`);
  }
  // L1: a token found to be a person's elsewhere is refused although this row says not_worker
  const t = bsetup();
  t.store.markPerson('c_ffffffffffff', 'x', personHashes(connectionsConfig(t.env), B_C, B_SECRET.refresh_token));
  assert.equal(bcode(await t.call({})), 'not_eligible');
  assert.equal((await t.call({ connection: 'c_eeeeeeeeeeee' })).status, 403, 'unknown connection');
});

test('CONN-002 broker: a run is bound to one connection and its own tenant; a re-run attempt may only use the same connection', async () => {
  const t = bsetup();
  t.add({ ...B_C, id: 'c_222222222222', label: 'Other' });
  assert.equal((await t.call({})).status, 200);
  assert.equal(bcode(await t.call({ connection: 'c_222222222222' })), 'run_bound_to_other_connection');
  assert.equal(bcode(await t.call({ connection: 'c_222222222222' }, { run_attempt: '2' })), 'run_bound_to_other_connection');
  assert.equal((await t.call({}, { run_attempt: '2' })).status, 200);
  assert.equal(bcode(await t.call({ tenant: 'other_tenant' }, { run_id: '9002' })), 'tenant_mismatch');
  // the cap per run
  for (let i = 0; i < RUN_CALL_CAP; i++) t.store.brokerBegin({ run: '9001', attempt: 1, conn: B_C.id, workflow: 'capture.yml' }, RUN_CALL_CAP);
  assert.equal(bcode(await t.call({})), 'run_call_cap');
});

test('CONN-002 broker: read-only: no write shape gets through, and SOAP is a catalogue Get_ with a Worker-built envelope', async () => {
  const t = bsetup();
  for (const args of [{ query: 'DELETE FROM x' }, { query: 'SELECT a FROM b; SELECT c FROM d' }]) assert.equal(bcode(await t.call({ args })), 'rule');
  assert.equal(bcode(await t.call({ tool: 'rest', args: { service: 'common', version: 'v1', resource: '../../x' } })), 'rule');
  assert.equal(bcode(await t.call({ tool: 'rest', args: { service: 'common', version: 'v1', resource: 'workers', method: 'DELETE' } })), 'rule', 'no method argument exists');
  assert.equal(bcode(await t.call({ tool: 'rest', args: { service: 'https://evil.example', version: 'v1', resource: 'x' } })), 'rule', 'no host argument');
  assert.equal(bcode(await t.call({ tool: 'write', args: {} })), 'bad_request');
  assert.equal(bcode(await t.call({ tool: 'soap_get', args: { service: 'Human_Resources', operation: 'Put_Location', request_xml: '' } })), 'rule');
  assert.equal(bcode(await t.call({ tool: 'soap_get', args: { service: 'Human_Resources', operation: 'Get_Locations', request_xml: '<!DOCTYPE x [<!ENTITY e "x">]><wd:A/>' } })), 'rule');
  assert.equal(bcode(await t.call({ tool: 'soap_get', args: { service: 'Human_Resources', operation: 'Get_Locations', request_xml: '<x:Evil/>' } })), 'rule', 'only wd: elements');
  assert.equal(bcode(await t.call({ tool: 'soap_get', args: { service: 'Human_Resources', operation: 'Get_Locations', request_xml: '<Evil/>' } })), 'rule');
  const ok = await t.call({ tool: 'soap_get', args: { service: 'Human_Resources', operation: 'Get_Locations' } });
  assert.equal(ok.status, 200, ok.body);
  for (const m of ['PUT', 'PATCH', 'DELETE']) assert.equal((await handleBroker({ method: m, headers: {} }, t.env)).status, 405, m);
  // every request that left the Worker: the token POST, GETs, and SOAP Get_ POSTs only
  for (const x of bsent) {
    if (x.url.endsWith(`/ccx/oauth2/${B_C.tenant}/token`)) { assert.equal(x.method, 'POST'); continue; }
    assert.ok(x.url.startsWith(`https://${B_C.services_host}/`), x.url);
    if (x.method === 'POST') assert.match(x.body, /<wd:Get_[A-Za-z_]+_Request /); else assert.equal(x.method, 'GET');
  }
});

test('CONN-002 broker: refusal() holds person_check === not_worker on its own, even past an eligible-looking row', async () => {
  const t = bsetup();
  const cfg = connectionsConfig(t.env);
  const base = { ...B_C, method: 'refresh_token', status: 'ready', creds: 'x', settings: JSON.stringify({ client_id: 'cid-1', owner_of_record: 'o', grant: 'g', service_account: true, jobs: ['capture.yml'] }) };
  assert.equal(await refusal(cfg, t.store, { ...base, person_check: 'not_worker' }, 'capture.yml', B_SECRET), null);
  // jobEligibility() is bypassed here by a row whose method passes it but whose person_check would not: only the
  // broker's own line refuses these (defence in depth).
  for (const pc of ['inconclusive', null, 'person', 'something_new']) {
    assert.equal(await refusal(cfg, t.store, { ...base, person_check: pc, method: 'refresh_token' }, 'capture.yml', B_SECRET, { skipEligibility: true }), 'not_eligible', String(pc));
  }
});

// ---- CONN-002 step 2: bulk pass-through tools, the tenant pin and report_owner (Security notes on step 2) ----
function rawSetup(opts = {}, reply = () => new Response('{"total":1,"data":[{"workdayID":"p1"}]}', { status: 200, headers: { 'content-type': 'application/json', 'x-wd-internal': 'leak' } })) {
  const t = bsetup({ settings: { report_owner: 'wd-owner01', ...(opts.settings || {}) }, ...opts });
  const raw = [];
  _setRawFetch(async (url, init) => { raw.push({ url: String(url), method: init.method, auth: init.headers?.Authorization }); return reply(String(url)); });
  const rcall = (tool, args, extra = {}) => t.call({ tool, args, ...extra });
  return { ...t, raw, rcall };
}
const WQ = 'SELECT workdayID FROM allWorkers';

test('CONN-002 step 2: wql_data passes Workday\'s body through as JSON text with only the broker\'s headers, one GET, bytes counted', async () => {
  const t = rawSetup();
  const logs = []; const orig = console.log; console.log = (l) => logs.push(l);
  let r; try { r = await t.rcall('wql_data', { query: WQ, limit: 1000, offset: 2000 }); } finally { console.log = orig; _setRawFetch(null); }
  assert.equal(r.status, 200, r.body);
  assert.equal(r.body, '{"total":1,"data":[{"workdayID":"p1"}]}');
  assert.equal(r.headers['Content-Type'], 'application/json'); assert.equal(r.headers['Cache-Control'], 'no-store');
  assert.ok(!Object.keys(r.headers).some((k) => k.toLowerCase().startsWith('x-wd')), 'no Workday header passes through');
  assert.equal(t.raw.length, 1); assert.equal(t.raw[0].method, 'GET');
  const u = new URL(t.raw[0].url);
  assert.equal(u.host, B_C.services_host); assert.equal(u.pathname, `/ccx/api/wql/v1/${B_C.tenant}/data`);
  assert.deepEqual([u.searchParams.get('query'), u.searchParams.get('limit'), u.searchParams.get('offset')], [WQ, '1000', '2000']);
  const line = JSON.parse(logs.find((l) => String(l).includes('"audit":"broker"')));
  assert.equal(line.bytes, r.body.length); assert.equal(line.source, 'wql:allWorkers');
  assert.ok(!JSON.stringify(line).includes('p1') && !JSON.stringify(line).includes(B_C.tenant), 'no row or tenant in the log');
  assert.equal(t.store.brokerRuns(B_C.id)[0].bytes, r.body.length);
});

test('CONN-002 step 2: every wql_data page passes checkRead, and limit/offset are integers in range', async () => {
  const t = rawSetup();
  try {
    for (const args of [{ query: 'DELETE FROM x', limit: 10 }, { query: 'SELECT a FROM b; SELECT c FROM d', limit: 10 }, { query: WQ, limit: 0 }, { query: WQ, limit: 10001 },
      { query: WQ, limit: '10' }, { query: WQ, limit: 1.5 }, { query: WQ, limit: 10, offset: -1 }, { query: WQ, limit: 10, extra: 1 }])
      assert.equal(bcode(await t.rcall('wql_data', args)), 'rule', JSON.stringify(args));
    assert.equal(t.raw.length, 0, 'nothing reached Workday');
  } finally { _setRawFetch(null); }
});

test('CONN-002 step 2: wql_meta ids are one plain segment (no dots, slashes or %-escapes) and the path has its fixed shape', async () => {
  const t = rawSetup();
  try {
    for (const id of ['..', '.', 'a/b', 'a.b', '%2e%2e', 'a%2Fb', 'a?b', 'x'.repeat(101), '']) assert.equal(bcode(await t.rcall('wql_meta', { id })), 'rule', id);
    assert.equal(bcode(await t.rcall('wql_meta', { part: 'fields' })), 'rule', 'part needs an id');
    assert.equal(bcode(await t.rcall('wql_meta', { id: 'abc', part: 'other' })), 'rule');
    assert.equal(t.raw.length, 0);
    assert.equal((await t.rcall('wql_meta', { id: 'f2a$9-x_~', part: 'fields', limit: 100, offset: 100 })).status, 200);
    assert.equal((await t.rcall('wql_meta', { alias: 'allWorkers' })).status, 200);
    assert.deepEqual(t.raw.map((x) => new URL(x.url).pathname + new URL(x.url).search), [
      `/ccx/api/wql/v1/${B_C.tenant}/dataSources/f2a%249-x_~/fields?limit=100&offset=100`, `/ccx/api/wql/v1/${B_C.tenant}/dataSources?alias=allWorkers`]);
  } finally { _setRawFetch(null); }
});

test('CONN-002 step 2: report_data fills only the report_owner placeholder; a job-supplied other owner is refused', async () => {
  const t = rawSetup();
  try {
    assert.equal((await t.rcall('report_data', { owner: '{{tenant:report_owner}}', report: 'TB_Org', params: { Effective_as_of: '2026-01-01' } })).status, 200);
    assert.equal((await t.rcall('report_data', { owner: 'wd-owner01', report: 'TB_Org' })).status, 200, 'the same name is the same owner');
    const u = new URL(t.raw[0].url);
    assert.equal(u.pathname, `/ccx/service/customreport2/${B_C.tenant}/wd-owner01/TB_Org`);
    assert.equal(u.searchParams.get('format'), 'json'); assert.equal(u.searchParams.get('Effective_as_of'), '2026-01-01');
    for (const args of [{ owner: 'someone_else', report: 'TB_Org' }, { owner: '{{tenant:other}}', report: 'TB_Org' }, { owner: '{{tenant:report_owner}}', report: '../x' },
      { owner: '{{tenant:report_owner}}', report: 'TB_Org', params: { format: 'csv' } }, { owner: '{{tenant:report_owner}}', report: 'TB_Org', params: { Format: 'csv' } }])
      assert.equal(bcode(await t.rcall('report_data', args)), 'rule', JSON.stringify(args));
    const none = rawSetup({ settings: { report_owner: undefined } });
    assert.equal(bcode(await none.rcall('report_data', { owner: '{{tenant:report_owner}}', report: 'TB_Org' })), 'rule', 'no report_owner set: refused');
    assert.equal(none.raw.length, 0);
  } finally { _setRawFetch(null); }
});

test('CONN-002 step 2: a Workday error or an oversized body returns a fixed code, never Workday\'s text; the per-run byte cap holds', async () => {
  let t = rawSetup({}, () => new Response('Invalid tenant demo_t1 secret detail', { status: 400 }));
  try {
    const r = await t.rcall('wql_data', { query: WQ, limit: 10 });
    assert.equal(r.status, 502); assert.deepEqual(JSON.parse(r.body), { error: 'workday_error', workday_status: 400 });
    t = rawSetup({}, () => new Response('x'.repeat(RAW_BYTES_MAX + 1), { status: 200 }));
    assert.equal(bcode(await t.rcall('wql_data', { query: WQ, limit: 10 })), 'too_large');
    t = rawSetup({}, () => new Response('{}', { status: 200, headers: { 'content-length': String(RAW_BYTES_MAX + 1) } }));
    assert.equal(bcode(await t.rcall('wql_data', { query: WQ, limit: 10 })), 'too_large');
    t = rawSetup();
    assert.equal((await t.rcall('wql_data', { query: WQ, limit: 10 })).status, 200);
    t.store.brokerEnd('9001', 1, 0, RUN_BYTES_CAP);
    assert.equal(bcode(await t.rcall('wql_data', { query: WQ, limit: 10 })), 'run_byte_cap');
    assert.equal(t.raw.length, 1);
  } finally { _setRawFetch(null); }
});

test('CONN-002 step 2: the tenant pin (current or old key) stands in for the tenant name; a wrong pin is refused', async () => {
  const t = rawSetup();
  try {
    const c = t.store.get(B_C.id);
    const pin = tenantPin(SEAL, c);
    assert.match(pin, /^tp_[A-Za-z0-9_-]{22}$/);
    assert.equal((await t.call({ tenant: undefined, pin, tool: 'wql_data', args: { query: WQ, limit: 10 } })).status, 200);
    assert.equal(bcode(await t.call({ tenant: undefined, pin: 'tp_' + 'A'.repeat(22), tool: 'wql_data', args: { query: WQ, limit: 10 } })), 'tenant_mismatch');
    assert.equal(bcode(await t.call({ tenant: undefined, pin: tenantPin('z'.repeat(40), c), tool: 'wql_data', args: { query: WQ, limit: 10 } })), 'tenant_mismatch');
    assert.notEqual(tenantPin('n'.repeat(40), c), pin, 'a new sealing key gives a new pin');
    // During a rotation the old key's pin is still accepted.
    t.env.CONNECTIONS_SEALING_KEY_OLD = SEAL; t.env.CONNECTIONS_SEALING_KEY = 'n'.repeat(40);
    t.store.upsert({ ...c, creds: sealCreds('n'.repeat(40), { ...B_C, method: 'refresh_token' }, B_SECRET) }, 'owner');
    assert.equal((await t.call({ tenant: undefined, pin, tool: 'wql_data', args: { query: WQ, limit: 10 } }, { run_id: '9002' })).status, 200);
    assert.equal((await t.call({ tenant: undefined, pin: tenantPin('n'.repeat(40), c), tool: 'wql_data', args: { query: WQ, limit: 10 } }, { run_id: '9003' })).status, 200);
    assert.equal(bcode(await t.call({ tenant: undefined, pin: 'nonsense', tool: 'wql_data', args: { query: WQ, limit: 10 } })), 'bad_request');
  } finally { _setRawFetch(null); }
});

test('CONN-002 step 2: the Durable Object passes every broker argument on (the byte cap and bytes)', async () => {
  const src = (await import('node:fs')).readFileSync(new URL('../../worker/index.js', import.meta.url), 'utf8');
  assert.match(src, /async brokerBegin\(\.\.\.a\) \{ return this\.core\.brokerBegin\(\.\.\.a\); \}/);
  assert.match(src, /async brokerEnd\(\.\.\.a\) \{ return this\.core\.brokerEnd\(\.\.\.a\); \}/);
});
