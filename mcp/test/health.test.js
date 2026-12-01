// Tenant health page tests: sign-in, session cookie edge cases and the read-tool allow-list, with Workday mocked.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { _setFetch, seal, config, healthReadTool, handleLive } from '../live.js';
import { _resetRateLimit } from '../server.js';
import { handleHealth, _resetRunLimit, loadPacks, READ_TOOLS, parseHistory } from '../../health/server.mjs';
import { runCheck, fixtureCall } from '../../health/runner.mjs';
import { healthCallback, isHealthState, SESSION_COOKIE, BIND_COOKIE } from '../../health/auth.mjs';

const ENV = { WORKDAY_CLIENT_ID: 'wd-client', WORKDAY_CLIENT_SECRET: 'wd-secret-for-tests', WORKDAY_TENANT_URL: 'https://impl.example.myworkday.com/acme_dev', WORKDAY_SERVICES_HOST: 'impl-services1.example.myworkday.com', PUBLIC_BASE_URL: 'https://map.test' };
const CFG = config(ENV);
const calls = [];
let wqlStatus = 200;

beforeEach(() => {
  _resetRateLimit(); _resetRunLimit(); calls.length = 0; wqlStatus = 200;
  _setFetch(async (url, opts = {}) => {
    const u = new URL(url); calls.push({ url: u, method: opts.method || 'GET', auth: opts.headers?.Authorization });
    const ok = (o) => ({ ok: true, status: 200, text: async () => JSON.stringify(o) });
    if (u.pathname === '/ccx/oauth2/acme_dev/token') {
      const p = new URLSearchParams(opts.body);
      return p.get('code') === 'wdcode' && p.get('redirect_uri') === 'https://map.test/oauth/workday/callback'
        ? ok({ access_token: 'WDA1', refresh_token: 'WDR1', expires_in: 3600 }) : { ok: false, status: 400, text: async () => '{"error":"invalid_grant"}' };
    }
    if (u.pathname === '/ccx/api/wql/v1/acme_dev/data') {
      if (wqlStatus === 401) return { ok: false, status: 401, text: async () => '{"error":"invalid token"}' };
      const q = u.searchParams.get('query');
      if (q.includes('WHERE bad')) return ok({ total: 2, data: [{ workdayID: 'x1' }, { workdayID: 'x2' }] });
      return ok({ total: 10, data: [{ workdayID: 'p1' }] });
    }
    return { ok: false, status: 404, text: async () => '{"error":"not found"}' };
  });
});

const H = (route, extra = {}, opts) => handleHealth({ method: 'GET', route, query: {}, headers: {}, ip: 't', ...extra }, ENV, opts);
const cookieOf = (res, name) => [].concat(res.headers['Set-Cookie'] || []).find((c) => c.startsWith(name + '='));

async function signIn() {
  const start = await H('page');
  const wd = new URL(start.headers.Location);
  const bind = cookieOf(start, BIND_COOKIE).split(';')[0];
  const cb = await healthCallback({ query: { code: 'wdcode', state: wd.searchParams.get('state') }, headers: { cookie: bind }, ip: 't' }, CFG);
  assert.equal(cb.status, 302);
  return cookieOf(cb, SESSION_COOKIE).split(';')[0];
}
const run = (cookie, body = {}, extra = {}, opts) => H('run', { method: 'POST', body: JSON.stringify(body), headers: { cookie, 'content-type': 'application/json', origin: 'https://map.test', ...extra } }, opts);

const PACK = { pack: 't', title: 'Test pack', checks: [
  { id: 'HC-D-001', title: 'wql rate', population: { tool: 'tenant_wql_query', args: { query: 'SELECT workdayID FROM allWorkers' } }, failing: { tool: 'tenant_wql_query', args: { query: 'SELECT workdayID FROM allWorkers WHERE bad = true' } }, metric: 'rate', green_max: 0, amber_max: 0.5, evidence_field: 'workdayID' },
  { id: 'HC-C-001', title: 'write tool', failing: { tool: 'tenant_soap_call', args: { service: 'Human_Resources', operation: 'Put_Worker' } }, metric: 'count', green_max: 0, amber_max: 0 },
  { id: 'HC-C-002', title: 'info tool', failing: { tool: 'tenant_info', args: {} }, metric: 'count', green_max: 0, amber_max: 0 },
] };
const CATALOGUE = { catalogue_version: 't', checks: [{ id: 'HC-D-001', title: 'D', pillar: 'data', severity: 3 }, { id: 'HC-C-001', title: 'C1', pillar: 'config', severity: 5 }, { id: 'HC-C-002', title: 'C2', pillar: 'config', severity: 2 }] };
const OPTS = { packs: [PACK], catalogue: CATALOGUE };

test('no cookie: /health redirects to Workday sign-in, bound to this browser, nothing cached', async () => {
  const r = await H('page');
  assert.equal(r.status, 302);
  const wd = new URL(r.headers.Location);
  assert.equal(wd.origin + wd.pathname, 'https://impl.example.myworkday.com/acme_dev/authorize');
  assert.equal(wd.searchParams.get('redirect_uri'), 'https://map.test/oauth/workday/callback');
  assert.equal(wd.searchParams.get('client_id'), 'wd-client');
  assert.ok(isHealthState(CFG, wd.searchParams.get('state')));
  assert.match(cookieOf(r, BIND_COOKIE), /^wdmap_hbind=[A-Za-z0-9_-]+; Path=\/oauth\/workday; Max-Age=600; HttpOnly; Secure; SameSite=Lax$/);
  assert.equal(r.headers['Cache-Control'], 'no-store');
  assert.equal(calls.length, 0);
});

test('callback: needs the starting browser, sets a sealed short-lived session cookie, no token in the URL', async () => {
  const start = await H('page');
  const state = new URL(start.headers.Location).searchParams.get('state');
  const forwarded = await healthCallback({ query: { code: 'wdcode', state }, headers: {} }, CFG);
  assert.equal(forwarded.status, 400, 'a sign-in link finished in another browser is refused');
  const wrongBind = await healthCallback({ query: { code: 'wdcode', state }, headers: { cookie: `${BIND_COOKIE}=nope` } }, CFG);
  assert.equal(wrongBind.status, 400);
  assert.equal(calls.length, 0, 'no token exchange without the bind cookie');
  const cb = await healthCallback({ query: { code: 'wdcode', state }, headers: { cookie: cookieOf(start, BIND_COOKIE).split(';')[0] } }, CFG);
  assert.equal(cb.status, 302);
  assert.equal(cb.headers.Location, '/health');
  const ck = cookieOf(cb, SESSION_COOKIE);
  assert.match(ck, /^wdmap_health=[A-Za-z0-9_-]+; Path=\/health; Max-Age=(\d+); HttpOnly; Secure; SameSite=Lax$/);
  assert.ok(Number(ck.match(/Max-Age=(\d+)/)[1]) <= 3600);
  assert.ok(!ck.includes('WDA1') && !ck.includes('WDR1') && !cb.headers.Location.includes('WDA1'));
  assert.match(cookieOf(cb, BIND_COOKIE), /Max-Age=0/, 'bind cookie is cleared');
  const bad = await healthCallback({ query: { code: 'wdcode', state: state.slice(0, -2) + 'AA' }, headers: { cookie: cookieOf(start, BIND_COOKIE).split(';')[0] } }, CFG);
  assert.equal(bad.status, 400, 'tampered state');
});

test('health and connector sign-ins do not cross: an MCP state is not a health state and vice versa', async () => {
  const live = seal(CFG, 'wdstate', { c: 'x', r: 'https://claude.ai/api/mcp/auth_callback', s: null, cc: 'x', b: 'x' }, 600);
  assert.equal(isHealthState(CFG, live), false);
  const start = await H('page');
  const hstate = new URL(start.headers.Location).searchParams.get('state');
  const r = await handleLive({ method: 'GET', route: 'callback', query: { code: 'wdcode', state: hstate }, headers: { cookie: cookieOf(start, BIND_COOKIE).split(';')[0] }, ip: 't' }, ENV);
  assert.equal(r.status, 400, 'the MCP callback never accepts a health state');
});

test('signed in: page is served with a nonce CSP and no-store; no Workday call until a run', async () => {
  const cookie = await signIn(); calls.length = 0;
  const r = await H('page', { headers: { cookie } });
  assert.equal(r.status, 200);
  assert.equal(r.headers['Cache-Control'], 'no-store');
  const csp = r.headers['Content-Security-Policy'];
  const nonce = csp.match(/script-src 'nonce-([^']+)'/)[1];
  assert.match(csp, /default-src 'none'/); assert.match(csp, /frame-ancestors 'none'/); assert.doesNotMatch(csp, /unsafe/);
  assert.ok(r.body.includes(`<script nonce="${nonce}">`));
  assert.equal(calls.length, 0);
});

test('tampered, foreign or expired cookies are rejected', async () => {
  const cookie = await signIn();
  const v = cookie.split('=')[1];
  const flipped = v.slice(0, 20) + (v[20] === 'A' ? 'B' : 'A') + v.slice(21);
  for (const bad of [`${SESSION_COOKIE}=${flipped}`, `${SESSION_COOKIE}=${v}x`, `${SESSION_COOKIE}=`,
    `${SESSION_COOKIE}=${seal(CFG, 'access', { c: 'x', wa: 'WDA1', we: 0 }, 600)}`,
    `${SESSION_COOKIE}=${seal(CFG, 'hsess', { sid: 's', wa: 'WDA1', we: 0 }, 600, Date.now() - 3_600_000)}`,
    `${SESSION_COOKIE}=${seal(config({ ...ENV, WORKDAY_CLIENT_SECRET: 'other' }), 'hsess', { sid: 's', wa: 'WDA1', we: 0 }, 600)}`]) {
    const p = await H('page', { headers: { cookie: bad } });
    assert.equal(p.status, 302, bad);
    assert.match(cookieOf(p, SESSION_COOKIE), /Max-Age=0/, 'bad cookie is cleared');
    const r = await run(bad);
    assert.equal(r.status, 401);
  }
  assert.equal(calls.length, 1, 'only the sign-in token exchange reached Workday');
});

test('run: allow-listed read tools only, scored, no tokens in the response', async () => {
  assert.deepEqual([...READ_TOOLS].sort(), ['tenant_rest_get', 'tenant_run_report', 'tenant_soap_get', 'tenant_wql_query']);
  const cookie = await signIn(); calls.length = 0;
  const r = await run(cookie, {}, {}, OPTS);
  assert.equal(r.status, 200, r.body);
  const out = JSON.parse(r.body), res = out.snapshot.results;
  assert.deepEqual([res['HC-D-001'].status, res['HC-D-001'].failing, res['HC-D-001'].population], ['amber', 2, 10]);
  assert.deepEqual([res['HC-C-001'].status, res['HC-C-001'].detail], ['error', 'RefusedTool']);
  assert.deepEqual([res['HC-C-002'].status, res['HC-C-002'].detail], ['error', 'RefusedTool']);
  assert.equal(calls.length, 2);
  assert.ok(calls.every((c) => c.method === 'GET' && c.url.pathname === '/ccx/api/wql/v1/acme_dev/data' && c.auth === 'Bearer WDA1'));
  assert.ok(!r.body.includes('WDA1') && !r.body.includes('x1'), 'no token and no raw ids, only hashes');
  assert.equal(typeof out.score.coverage, 'number');
  assert.equal(out.moved, null);
  await assert.rejects(healthReadTool('tenant_info', {}, { cfg: CFG, wdAccess: 'WDA1' }), /not a read tool/);
  await assert.rejects(healthReadTool('describe_table', { table: 'worker' }, { cfg: CFG, wdAccess: 'WDA1' }), /not a read tool/);
});

test('run: what moved uses the history the browser sends; bad history is refused', async () => {
  const cookie = await signIn();
  const prev = { run_id: 'p', extracted_at: '2026-11-01T00:00:00Z', results: { 'HC-D-001': { status: 'green' }, 'HC-C-001': { status: 'green' }, 'HC-C-002': { status: 'green' } } };
  const r = JSON.parse((await run(cookie, { history: [prev] }, {}, OPTS)).body);
  assert.ok(r.moved && r.moved.moves.some((m) => m.check === 'HC-D-001' && m.from === 'green' && m.to === 'amber'));
  for (const h of [[{ results: { 'HC-D-001': { status: 'GREEN' } } }], [{ results: { '<script>': { status: 'red' } } }], 'x', Array(13).fill(prev)]) {
    assert.equal((await run(cookie, { history: h }, {}, OPTS)).status, 400);
  }
  assert.equal(parseHistory([{ results: { 'HC-D-001': { status: 'red', evidence: ['zzz'] } } }])[0].results['HC-D-001'].evidence, undefined);
});

test('run: POST JSON from this origin only, rate-limited per session, 401 from Workday ends the session', async () => {
  const cookie = await signIn();
  assert.equal((await H('run', { headers: { cookie } })).status, 405);
  assert.equal((await run(cookie, {}, { origin: 'https://evil.test' }, OPTS)).status, 403);
  assert.equal((await run(cookie, {}, { 'content-type': 'text/plain' }, OPTS)).status, 415);
  assert.equal((await run(cookie, {}, { 'content-type': 'text/plain; x=application/json' }, OPTS)).status, 415);
  assert.equal((await run(cookie, {}, { origin: undefined }, OPTS)).status, 403);
  const codes = [];
  for (let i = 0; i < 5; i++) codes.push((await run(cookie, {}, {}, OPTS)).status);
  assert.deepEqual(codes, [200, 200, 200, 200, 429]);
  const other = await signIn();
  wqlStatus = 401;
  const r = await run(other, {}, {}, OPTS);
  assert.equal(r.status, 401);
  assert.match(cookieOf(r, SESSION_COOKIE), /Max-Age=0/);
});

test('signout clears the cookie; unconfigured server answers 503', async () => {
  const cookie = await signIn();
  const r = await H('signout', { method: 'POST', headers: { cookie, origin: 'https://map.test' } });
  assert.equal(r.status, 200);
  assert.match(cookieOf(r, SESSION_COOKIE), /Max-Age=0/);
  const u = await handleHealth({ method: 'GET', route: 'page', query: {}, headers: {}, ip: 't' }, {});
  assert.equal(u.status, 503);
});

test('the page runs every pack except example.json, and packs use read tools only', () => {
  const packs = loadPacks();
  assert.ok(packs.every((p) => p.pack !== 'example'));
  for (const p of packs) for (const c of p.checks) for (const q of [c.population, c.failing, c.join?.query].filter(Boolean)) assert.ok(READ_TOOLS.has(q.tool), `${p.pack} ${c.id} ${q.tool}`);
});

test('runner join: anti by instance id (lists match on any id), inner/left merge prefixed fields, guards', async () => {
  const left = [{ id: 'a', w: { descriptor: 'x', id: '1' } }, { id: 'b', w: { id: '2' } }, { id: 'c', w: [{ id: '9' }, { id: '3' }] }, { id: 'd', w: null }, { id: 'e', w: 1 }];
  const right = [{ k: [{ id: '1' }, { id: '5' }], flag: true }, { k: { id: '3' }, flag: false }, { k: '1', flag: false }];
  const fx = (total = right.length) => fixtureCall({ responses: [{ tool: 'tenant_rest_get', match: '/left', total: left.length, rows: left }, { tool: 'tenant_wql_query', match: 'right', total, rows: right }] });
  const chk = (join, extra = {}) => ({ id: 'J', population: { tool: 'tenant_rest_get', args: { path: '/left' } }, join: { query: { tool: 'tenant_wql_query', args: { query: 'right' } }, ...join }, metric: 'count', green_max: 0, amber_max: 1, evidence_field: 'id', ...extra });
  const anti = await runCheck(chk({ on: ['w', 'k'], how: 'anti' }), fx(), '2026-12-01');
  assert.deepEqual([anti.status, anti.failing, anti.population], ['red', 3, 5]); // b, d, and e (number 1 never matches "1")
  const inner = await runCheck(chk({ on: ['w', 'k'], how: 'inner', prefix: 'r_' }, { fail_when: { field: 'r_flag', op: 'eq', value: true }, metric: 'rate' }), fx(), '2026-12-01');
  assert.deepEqual([inner.status, inner.failing, inner.metric], ['amber', 1, 0.2]); // a matches two rows, one has flag; rate over population
  const lft = await runCheck(chk({ on: ['w', 'k'], how: 'left', prefix: 'r_' }, { fail_when: { field: 'r_flag', op: 'empty' } }), fx(), '2026-12-01');
  assert.equal(lft.failing, 3);
  assert.equal((await runCheck(chk({ on: ['w', 'k'], how: 'anti' }), fx(99), '2026-12-01')).detail, 'JoinTruncated');
  assert.equal((await runCheck(chk({ on: ['w', 'k'], how: 'outer' }), fx(), '2026-12-01')).detail, 'ValueError');
  assert.equal((await runCheck(chk({ on: 'w', query: { tool: 'tenant_soap_get', args: {} } }), fx(), '2026-12-01')).status, 'skipped');
});

test('render fills nested report params like runner.py', async () => {
  const { render } = await import('../../health/runner.mjs');
  assert.deepEqual(render({ owner: 'o', params: { From: '{{as_of-30d}}', To: '{{as_of}}', n: 3 } }, '2026-12-01'),
    { owner: 'o', params: { From: '2026-11-01', To: '2026-12-01', n: 3 } });
});
