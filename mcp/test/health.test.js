// Tenant health page tests: sign-in, session cookie edge cases, the read-tool allow-list and chunked runs (plan,
// batches within the call budget, scoring), with Workday mocked.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { _setFetch, seal, config, healthReadTool, handleLive } from '../live.js';
import { _resetRateLimit } from '../server.js';
import fs from 'node:fs';
import { handleHealth, _resetRunLimit, loadPacks, loadCatalogue, READ_TOOLS, parseHistory, BATCH, RUN_LIMIT, RUN_TTL_S, maxCalls } from '../../health/server.mjs';
import { score, explain, SCORING_VERSION } from '../../health/score.mjs';
import { runCheck, fixtureCall } from '../../health/runner.mjs';
import { healthCallback, isHealthState, SESSION_COOKIE, BIND_COOKIE } from '../../health/auth.mjs';

const ENV = { LIVE_SEALING_KEY: 'test-'.repeat(8), WORKDAY_CLIENT_ID: 'wd-client', WORKDAY_CLIENT_SECRET: 'wd-secret-for-tests', WORKDAY_TENANT_URL: 'https://impl.example.myworkday.com/acme_dev', WORKDAY_SERVICES_HOST: 'impl-services1.example.myworkday.com', PUBLIC_BASE_URL: 'https://map.test' };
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
      if (q.includes('FROM manyRows')) return ok({ total: 100000, data: Array.from({ length: Number(u.searchParams.get('limit')) }, (_, i) => ({ workdayID: `m${i}` })) });
      // 10 rows; live.js reads from row 0 and slices each page, so return as many rows as asked for (up to 10)
      return ok({ total: 10, data: Array.from({ length: Math.min(10, Number(u.searchParams.get('limit'))) }, (_, i) => ({ workdayID: `p${i + 1}` })) });
    }
    if (u.pathname.endsWith('/customreport2/acme_dev/o/manyRows')) return ok({ Report_Entry: Array.from({ length: 10000 }, (_, i) => ({ workdayID: `m${i}` })) });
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
    `${SESSION_COOKIE}=${seal(config({ ...ENV, LIVE_SEALING_KEY: 'another-sealing-key-0123456789abcdefgh' }), 'hsess', { sid: 's', wa: 'WDA1', we: 0 }, 600)}`]) {
    const p = await H('page', { headers: { cookie: bad } });
    assert.equal(p.status, 302, bad);
    assert.match(cookieOf(p, SESSION_COOKIE), /Max-Age=0/, 'bad cookie is cleared');
    const r = await run(bad);
    assert.equal(r.status, 401);
  }
  assert.equal(calls.length, 1, 'only the sign-in token exchange reached Workday');
});

const post = (route, cookie, body = {}, extra = {}, opts) => H(route, { method: 'POST', body: JSON.stringify(body), headers: { cookie, 'content-type': 'application/json', origin: 'https://map.test', ...extra } }, opts);
/** What the page script does: plan, batches until nothing remains, then score. Returns everything it saw. */
async function fullRun(cookie, opts = OPTS, history = [], parameters = undefined) {
  const plan = JSON.parse((await run(cookie, {}, {}, opts)).body);
  const batches = [], results = {};
  let ids = plan.checks;
  while (ids.length) {
    const before = calls.length;
    const r = await run(cookie, { run: plan.run, checks: ids }, {}, opts);
    assert.equal(r.status, 200, r.body);
    const b = JSON.parse(r.body);
    batches.push({ ...b, fetches: calls.length - before, raw: r.body });
    Object.assign(results, b.results);
    assert.ok(b.remaining.length < ids.length, 'every batch makes progress');
    ids = b.remaining;
  }
  const before = calls.length;
  const statuses = Object.fromEntries(Object.entries(results).map(([k, v]) => [k, v.detail ? { status: v.status, detail: v.detail } : { status: v.status }]));
  const sr = await post('score', cookie, { run: plan.run, results: statuses, history, parameters }, {}, opts);
  assert.equal(sr.status, 200, sr.body);
  assert.equal(calls.length, before, 'scoring makes no Workday call');
  return { plan, batches, results, scored: JSON.parse(sr.body) };
}

test('plan: runnable check ids in order, a sealed run token, no Workday call', async () => {
  const cookie = await signIn(); calls.length = 0;
  const r = await run(cookie, {}, {}, OPTS);
  assert.equal(r.status, 200, r.body);
  const p = JSON.parse(r.body);
  assert.deepEqual(p.checks, ['HC-D-001', 'HC-C-001', 'HC-C-002']);
  assert.match(p.as_of, /^\d{4}-\d{2}-\d{2}$/);
  assert.deepEqual(p.packs, [{ pack: 't', title: 'Test pack', checks: ['HC-D-001', 'HC-C-001', 'HC-C-002'] }]);
  assert.equal(p.budget.calls_per_request, BATCH.calls);
  assert.ok(!r.body.includes('SELECT') && !r.body.includes('WDA1'), 'no queries and no token in the plan');
  assert.equal(calls.length, 0);
  const real = JSON.parse((await run(cookie, {})).body);
  assert.deepEqual(real.checks, loadPacks().flatMap((pk) => pk.checks.map((c) => c.id)));
});

test('run: allow-listed read tools only, scored, no tokens in the response', async () => {
  assert.deepEqual([...READ_TOOLS].sort(), ['tenant_rest_get', 'tenant_run_report', 'tenant_soap_get', 'tenant_wql_query']);
  const cookie = await signIn(); calls.length = 0;
  const { plan, batches, results, scored } = await fullRun(cookie);
  assert.equal(batches.length, 1);
  assert.deepEqual(batches[0].remaining, []);
  assert.equal(batches[0].as_of, plan.as_of);
  assert.deepEqual([results['HC-D-001'].status, results['HC-D-001'].failing, results['HC-D-001'].population, results['HC-D-001'].pack, results['HC-D-001'].title], ['amber', 2, 10, 't', 'wql rate']);
  assert.deepEqual([results['HC-C-001'].status, results['HC-C-001'].detail], ['error', 'RefusedTool']);
  assert.deepEqual([results['HC-C-002'].status, results['HC-C-002'].detail], ['error', 'RefusedTool']);
  assert.equal(calls.length, 2);
  assert.ok(calls.every((c) => c.method === 'GET' && c.url.pathname === '/ccx/api/wql/v1/acme_dev/data' && c.auth === 'Bearer WDA1'));
  assert.ok(!batches[0].raw.includes('WDA1') && !batches[0].raw.includes('x1'), 'no token and no raw ids, only hashes');
  assert.equal(typeof scored.score.coverage, 'number');
  assert.equal(scored.moved, null);
  assert.deepEqual(Object.keys(scored.meta), ['run_id', 'extracted_at', 'as_of', 'scoring_version', 'catalogue_version', 'parameter_set', 'packs']);
  assert.equal(scored.meta.run_id, plan.run_id);
  assert.equal(scored.meta.as_of, plan.as_of);
  await assert.rejects(healthReadTool('tenant_info', {}, { cfg: CFG, wdAccess: 'WDA1' }), /not a read tool/);
  await assert.rejects(healthReadTool('describe_table', { table: 'worker' }, { cfg: CFG, wdAccess: 'WDA1' }), /not a read tool/);
});

test('chunked score equals scoring the whole snapshot in one go (score semantics unchanged)', async () => {
  const cookie = await signIn();
  const prev = { run_id: 'p', extracted_at: '2026-11-01T00:00:00Z', results: { 'HC-D-001': { status: 'green' }, 'HC-C-001': { status: 'red' }, 'HC-C-002': { status: 'green' } } };
  const { results, scored } = await fullRun(cookie, OPTS, [prev]);
  const snapshot = { ...scored.meta, results };
  assert.deepEqual(scored.score, { ...score(CATALOGUE, snapshot, [prev]), catalogue_reach: { runnable: 3, total: 3, top_severity_not_runnable: [] } });
  assert.deepEqual(scored.moved, explain(CATALOGUE, prev, snapshot, []));
  assert.deepEqual([scored.score.catalogue_version, scored.score.scoring_version], [CATALOGUE.catalogue_version, scored.meta.scoring_version]);
});

test('score: not-tested output, parameter set stored with the run, and no comparison across parameter sets (TH-001)', async () => {
  const cookie = await signIn();
  const P = { materiality: { overall: 50000, per_company: { UK01: 10000 } }, currency: 'GBP', set_by: 'finance.controller', set_at: '2026-12-01T09:00:00Z' };
  const prev = { run_id: 'p', extracted_at: '2026-11-01T00:00:00Z', parameter_set: P, results: { 'HC-D-001': { status: 'green' }, 'HC-C-001': { status: 'green' }, 'HC-C-002': { status: 'green' } } };
  const same = (await fullRun(cookie, OPTS, [prev], { ...P, set_by: 'someone.else' })).scored;
  assert.deepEqual(same.meta.parameter_set, { ...P, set_by: 'someone.else' });
  assert.ok(same.moved.moves.length && !same.moved.refused);
  // the severity-5 check errored (refused tool): listed as not tested with its reason, and it caps
  assert.deepEqual(same.score.not_tested[0], { check: 'HC-C-001', pillar: 'config', severity: 5, status: 'error', reason: 'error: the query failed (RefusedTool)', caps: true });
  assert.deepEqual([same.score.cap, same.score.not_tested_cap_by], [669, ['HC-C-001']]);
  assert.equal(same.score.disclaimer, 'This score is a diagnostic of the checks that ran. It is not an audit opinion.');
  assert.ok(Array.isArray(same.score.frameworks) && typeof same.score.not_run.line === 'string');
  for (const params of [{ ...P, materiality: { overall: 1 } }, { ...P, currency: 'EUR' }, undefined]) {
    const { scored } = await fullRun(cookie, OPTS, [prev], params);
    assert.deepEqual([scored.moved.refused, scored.moved.delta, scored.moved.moves], ['parameter_set', null, []]);
    assert.match(scored.moved.notes[0], /different parameter set/);
  }
  _resetRunLimit();
  const plan = JSON.parse((await run(cookie, {}, {}, OPTS)).body);
  for (const bad of [{ ...P, currency: 'pounds' }, { ...P, set_at: 'now' }, 'x', { materiality: { overall: -1 } }])
    assert.equal((await post('score', cookie, { run: plan.run, results: {}, parameters: bad }, {}, OPTS)).status, 400);
  assert.equal((await post('score', cookie, { run: plan.run, results: {}, history: [{ parameter_set: { currency: 1 }, results: {} }] }, {}, OPTS)).status, 400);
  // a detail that is not an error class name never reaches the score output
  const odd = JSON.parse((await post('score', cookie, { run: plan.run, results: { 'HC-C-001': { status: 'error', detail: '<b>x</b> 123' } } }, {}, OPTS)).body);
  assert.equal(odd.score.not_tested.find((n) => n.check === 'HC-C-001').reason, 'error: the query failed');
  // severity-5 checks that no pack can run are named next to the reach
  const wide = { ...OPTS, catalogue: { ...CATALOGUE, checks: [...CATALOGUE.checks, { id: 'HC-C-009', title: 'C9', pillar: 'config', severity: 5 }] } };
  const reach = JSON.parse((await post('score', cookie, { run: plan.run, results: {} }, {}, wide)).body).score.catalogue_reach;
  assert.deepEqual(reach, { runnable: 3, total: 4, top_severity_not_runnable: ['HC-C-009'] });
});

test('batches: at most 45 Workday calls per request, the rest come back in remaining, a check over budget is an error', async () => {
  const cookie = await signIn(); calls.length = 0;
  // 12 checks of up to 10 pages each (population rows, 2000 max): each really takes 1 call here
  const many = { pack: 'm', title: 'Many', checks: Array.from({ length: 12 }, (_, i) => ({ id: `HC-D-1${String(i).padStart(2, '0')}`, population: { tool: 'tenant_wql_query', args: { query: `SELECT workdayID FROM w${i}` } }, fail_when: { field: 'workdayID', op: 'eq', value: 'zz' }, metric: 'count', green_max: 0, amber_max: 0 })) };
  // a check that keeps paging (a 10000-row report, max_rows 10000): it would need 50 calls. A report, not WQL:
  // live.js stops WQL paging at 2,000 rows with a ToolError before any budget is reached.
  const huge = { id: 'HC-D-200', population: { tool: 'tenant_run_report', args: { owner: 'o', report: 'manyRows' } }, fail_when: { field: 'workdayID', op: 'eq', value: 'zz' }, max_rows: 10000, metric: 'count', green_max: 0, amber_max: 0 };
  const big = { pack: 'b', title: 'Big', checks: [huge, ...many.checks.slice(0, 2).map((c) => ({ ...c, id: c.id.replace('HC-D-1', 'HC-D-3') }))] };
  const cat = { catalogue_version: 't', checks: [...many.checks, ...big.checks].map((c) => ({ id: c.id, title: c.id, pillar: 'data', severity: 2 })) };
  const opts = { packs: [big, many], catalogue: cat };
  const { plan, batches, results } = await fullRun(cookie, opts);
  assert.equal(plan.checks.length, 15);
  for (const b of batches) assert.ok(b.calls <= BATCH.calls && b.fetches <= BATCH.calls && b.fetches <= b.calls, `batch used ${b.fetches} fetches`);
  assert.deepEqual([results['HC-D-200'].status, results['HC-D-200'].detail], ['error', 'CallBudgetExceeded']);
  assert.deepEqual(Object.keys(batches[0].results), ['HC-D-200'], 'nothing else starts once the budget is spent');
  assert.equal(batches[0].calls, BATCH.calls);
  assert.deepEqual(batches[0].remaining, plan.checks.slice(1));
  assert.ok(batches.length >= 2, 'the over-budget check takes a batch of its own; at most 15 checks per batch');
  assert.deepEqual(Object.keys(results).sort(), [...plan.checks].sort());
  assert.ok(Object.values(results).filter((r) => r.status === 'green').length === 14);
  assert.equal(maxCalls(many.checks[0]), 10);
  assert.equal(maxCalls(PACK.checks[0]), 2);
  assert.equal(maxCalls({ population: {}, join: { max_rows: 400 } }), 12);
});

test('batches: run token, check ids and session are checked; no Workday call on a refused batch', async () => {
  const cookie = await signIn(), other = await signIn();
  const plan = JSON.parse((await run(cookie, {}, {}, OPTS)).body);
  calls.length = 0;
  const bad = async (c, body, opts = OPTS) => (await run(c, body, {}, opts)).status;
  assert.equal(await bad(cookie, { run: plan.run, checks: ['HC-X-999'] }), 400);
  assert.equal(await bad(cookie, { run: plan.run, checks: ['HC-D-001', 'HC-D-001'] }), 400);
  assert.equal(await bad(cookie, { run: plan.run, checks: [] }), 400);
  assert.equal(await bad(cookie, { run: plan.run, checks: 'HC-D-001' }), 400);
  assert.equal(await bad(cookie, { checks: ['HC-D-001'] }), 409, 'no run token');
  assert.equal(await bad(cookie, { run: plan.run.slice(0, -2) + 'AA', checks: ['HC-D-001'] }), 409, 'tampered run token');
  assert.equal(await bad(other, { run: plan.run, checks: ['HC-D-001'] }), 409, "another session's run");
  assert.equal(await bad(cookie, { run: plan.run, checks: ['HC-D-001'] }, { ...OPTS, now: new Date(Date.now() + (RUN_TTL_S + 1) * 1000) }), 409, 'whole-run deadline passed');
  assert.equal(await bad(cookie, { run: seal(CFG, 'hsess', { sid: 'x' }, 600), checks: ['HC-D-001'] }), 409, 'other sealed token type');
  assert.equal(calls.length, 0);
});

test('score: no Workday call, statuses of runnable checks only, run token and history validated', async () => {
  const cookie = await signIn();
  const plan = JSON.parse((await run(cookie, {}, {}, OPTS)).body);
  calls.length = 0;
  const sc = (body, extra = {}, opts = OPTS) => post('score', cookie, body, extra, opts);
  const ok = await sc({ run: plan.run, results: { 'HC-D-001': { status: 'red', evidence: ['x'] } } });
  assert.equal(ok.status, 200, ok.body);
  assert.equal(JSON.parse(ok.body).score.pillars.data.scored, 1);
  for (const results of [{ 'HC-X-999': { status: 'red' } }, { 'HC-D-001': { status: 'RED' } }, { 'HC-D-001': 'red' }, [], 'x', null])
    assert.equal((await sc({ run: plan.run, results })).status, 400, JSON.stringify(results));
  const prev = { results: { 'HC-D-001': { status: 'green' } } };
  for (const h of [[{ results: { 'HC-D-001': { status: 'GREEN' } } }], [{ results: { '<script>': { status: 'red' } } }], 'x', Array(37).fill(prev)])
    assert.equal((await sc({ run: plan.run, results: {}, history: h })).status, 400);
  assert.equal((await sc({ results: {} })).status, 409);
  assert.equal((await sc({ run: plan.run, results: {} }, {}, { ...OPTS, now: new Date(Date.now() + (RUN_TTL_S + 1) * 1000) })).status, 409);
  assert.equal((await sc({ run: plan.run, results: {} }, { origin: 'https://evil.test' })).status, 403);
  assert.equal((await sc({ run: plan.run, results: {} }, { 'content-type': 'text/plain' })).status, 415);
  assert.equal((await H('score', { method: 'POST', body: '{"run":', headers: { cookie, 'content-type': 'application/json', origin: 'https://map.test' } }, OPTS)).status, 400);
  assert.equal((await H('score', { method: 'POST', body: 'x'.repeat(200_001), headers: { cookie, 'content-type': 'application/json', origin: 'https://map.test' } }, OPTS)).status, 413);
  assert.equal((await post('score', 'wdmap_health=nope', { run: plan.run, results: {} }, {}, OPTS)).status, 401);
  assert.equal(calls.length, 0);
  assert.equal(parseHistory([{ results: { 'HC-D-001': { status: 'red', evidence: ['zzz'] } } }])[0].results['HC-D-001'].evidence, undefined);
});

test('run: what moved uses the history the browser sends', async () => {
  const cookie = await signIn();
  const prev = { run_id: 'p', extracted_at: '2026-11-01T00:00:00Z', results: { 'HC-D-001': { status: 'green' }, 'HC-C-001': { status: 'green' }, 'HC-C-002': { status: 'green' } } };
  const { scored } = await fullRun(cookie, OPTS, [prev]);
  assert.ok(scored.moved && scored.moved.moves.some((m) => m.check === 'HC-D-001' && m.from === 'green' && m.to === 'amber'));
});

test('run: POST JSON from this origin only, 401 from Workday ends the session', async () => {
  const cookie = await signIn();
  assert.equal((await H('run', { headers: { cookie } })).status, 405);
  assert.equal((await H('score', { headers: { cookie } })).status, 405);
  assert.equal((await run(cookie, {}, { origin: 'https://evil.test' }, OPTS)).status, 403);
  assert.equal((await run(cookie, {}, { 'content-type': 'text/plain' }, OPTS)).status, 415);
  assert.equal((await run(cookie, {}, { 'content-type': 'text/plain; x=application/json' }, OPTS)).status, 415);
  assert.equal((await run(cookie, {}, { origin: undefined }, OPTS)).status, 403);
  assert.equal((await run(cookie, {}, { origin: undefined, 'sec-fetch-site': 'same-origin' }, OPTS)).status, 200);
  assert.equal((await H('run', { method: 'POST', body: '[]', headers: { cookie, 'content-type': 'application/json', origin: 'https://map.test' } }, OPTS)).status, 400);
  const other = await signIn();
  const plan = JSON.parse((await run(other, {}, {}, OPTS)).body);
  wqlStatus = 401;
  // Workday's 401 may mean an expired sign-in or a resource outside the client's scopes: a batch reports the counts,
  // and the page treats a whole run with nothing answered as an expired sign-in (it posts /health/signout).
  const r = await run(other, { run: plan.run, checks: plan.checks }, {}, OPTS);
  assert.equal(r.status, 200);
  const b = JSON.parse(r.body);
  assert.deepEqual([b.answered, b.unauthorized_calls, b.results['HC-D-001'].status, b.results['HC-D-001'].detail], [0, 1, 'error', 'ToolError']);
  const page = (await H('page', { headers: { cookie: other } })).body;
  assert.ok(page.includes("unauthorized > 0 && answered === 0") && page.includes("fetch(HB + '/health/signout'"));
  // once Workday refused the session itself (TenantError 401), no further call is made
  const { tenantCall } = await import('../../health/server.mjs');
  const state = { deadline: Date.now() + 1000, budget: 45, calls: 0, expired: true, unauthorized: 0, answered: 0 };
  await assert.rejects(tenantCall({ cfg: CFG, wdAccess: 'WDA1' }, state)('tenant_wql_query', { query: 'SELECT 1' }), { name: 'SignInExpired' });
});

test('rate limit per session: runs started, requests and checks per window', async () => {
  const cookie = await signIn();
  const codes = [];
  for (let i = 0; i < RUN_LIMIT.runs + 1; i++) codes.push((await run(cookie, {}, {}, OPTS)).status);
  assert.deepEqual(codes, [200, 200, 200, 200, 429]);
  // checks: at most runs x runnable checks per window, however they are batched
  _resetRunLimit();
  const plan = JSON.parse((await run(cookie, {}, {}, OPTS)).body);
  let ran = 0, last = 200;
  for (let i = 0; i < 20 && last === 200; i++) {
    const r = await run(cookie, { run: plan.run, checks: plan.checks }, {}, OPTS);
    last = r.status;
    if (r.status === 200) ran += Object.keys(JSON.parse(r.body).results).length;
  }
  assert.equal(last, 429);
  assert.equal(ran, RUN_LIMIT.runs * plan.checks.length);
  // requests: a bounded number of POSTs per window, scoring included
  _resetRunLimit();
  const p2 = JSON.parse((await run(cookie, {}, {}, OPTS)).body);
  const st = [];
  for (let i = 0; i < RUN_LIMIT.requests; i++) st.push((await post('score', cookie, { run: p2.run, results: {} }, {}, OPTS)).status);
  assert.equal(st.filter((s) => s === 200).length, RUN_LIMIT.requests - 1);
  assert.equal(st[st.length - 1], 429);
  // another session has its own window
  const other = await signIn();
  assert.equal((await run(other, {}, {}, OPTS)).status, 200);
});

test('signout clears the cookie; unconfigured server answers 503', async () => {
  const cookie = await signIn();
  const r = await H('signout', { method: 'POST', headers: { cookie, origin: 'https://map.test' } });
  assert.equal(r.status, 200);
  assert.match(cookieOf(r, SESSION_COOKIE), /Max-Age=0/);
  const u = await handleHealth({ method: 'GET', route: 'page', query: {}, headers: {}, ip: 't' }, {});
  assert.equal(u.status, 503);
  const n = await handleHealth({ method: 'GET', route: 'page', query: {}, headers: {}, ip: 't' });
  assert.equal(n.status, 503, 'no env argument: not configured (never read from process.env)');
});

test('the page runs every pack except example.json, and packs use read tools only', () => {
  const packs = loadPacks();
  assert.ok(packs.every((p) => p.pack !== 'example'));
  for (const p of packs) for (const c of p.checks) for (const q of [c.population, c.failing, c.join?.query].filter(Boolean)) assert.ok(READ_TOOLS.has(q.tool), `${p.pack} ${c.id} ${q.tool}`);
});

test('generated modules equal the JSON files: packs (not example.json) and the trimmed catalogue', () => {
  const dir = new URL('../../health/packs/', import.meta.url);
  const files = fs.readdirSync(dir).filter((f) => f.endsWith('.json') && f !== 'example.json').sort();
  assert.ok(files.length >= 3);
  assert.deepEqual(loadPacks(), files.map((f) => JSON.parse(fs.readFileSync(new URL(f, dir), 'utf8'))));
  assert.deepEqual(loadCatalogue(), JSON.parse(fs.readFileSync(new URL('../../health/catalogue.json', import.meta.url), 'utf8')));
});

test('no fs and no process.env in what the health function imports from health/', () => {
  for (const f of ['server.mjs', 'auth.mjs', 'runner.mjs', 'score.mjs', 'whatif.mjs', 'history.mjs', 'scoring.mjs', 'pycompat.mjs', 'page.mjs', 'catalogue.mjs', 'packs/index.mjs']) {
    const src = fs.readFileSync(new URL(`../../health/${f}`, import.meta.url), 'utf8');
    const top = src.split(/\nif \(typeof process !== 'undefined'/)[0]; // the CLI block of runner.mjs/score.mjs never runs when imported
    assert.doesNotMatch(top, /node:fs|readFileSync|readdirSync|process\.env/, f);
  }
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

/** A small stand-in for the DOM, enough for the page script: elements keep their children, text and attributes. */
function fakeDom() {
  const els = new Map();
  const mk = (tag) => ({ tag, children: [], style: {}, attrs: {}, hidden: false, disabled: false, textContent: '', value: '', className: '', listeners: {},
    appendChild(c) { this.children.push(c); return c; }, replaceChildren() { this.children = []; this.textContent = ''; },
    insertBefore(c, ref) { const i = this.children.indexOf(ref); if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; },
    removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; }, get childNodes() { return this.children; },
    setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(t, f) { this.listeners[t] = f; }, remove() {}, click() {} });
  const document = { getElementById: (id) => { if (!els.has(id)) els.set(id, mk(id)); return els.get(id); }, createElement: mk, createElementNS: (ns, tag) => mk(tag),
    createTextNode: (t) => ({ textContent: String(t), children: [] }), body: mk('body'), documentElement: mk('html'),
    querySelectorAll: () => [], addEventListener() {} }; // enough for the design system's ui.js to wire up (no toggle, no tooltip targets)
  const text = (n) => (n.hidden ? '' : [n.textContent || '', ...(n.children || []).map(text)].join(' '));
  const find = (n, pred, out = []) => { if (pred(n)) out.push(n); for (const c of n.children || []) find(c, pred, out); return out; };
  return { els, document, text: (id) => text(els.get(id)).replace(/\s+/g, ' ').trim(), find: (id, pred) => find(els.get(id), pred) };
}
/** Load the served page's inline script into a fake DOM, wired to the real handler. */
async function loadPage(cookie, opts = OPTS, history = null) {
  const vm = await import('node:vm');
  const html = (await H('page', { headers: { cookie } })).body;
  const script = html.match(/<script nonce="[^"]+">([\s\S]*?)<\/script>/)[1];
  const dom = fakeDom(), store = new Map(), posted = [];
  if (history) store.set('wdmap-health-history', JSON.stringify(history));
  const localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) };
  const fetch = async (path, o) => {
    const route = { '/health/run': 'run', '/health/score': 'score', '/health/signout': 'signout' }[path];
    posted.push(route === 'run' ? (JSON.parse(o.body).checks ? 'batch' : 'plan') : route);
    const r = await H(route, { method: o.method, body: o.body, headers: { cookie, 'content-type': o.headers?.['Content-Type'], origin: 'https://map.test' } }, opts);
    return { ok: r.status < 300, status: r.status, json: async () => JSON.parse(r.body) };
  };
  vm.runInNewContext(script, { document: dom.document, localStorage, fetch, setTimeout, clearTimeout, Blob: class {}, URL, addEventListener() {} });
  const runChecks = async () => {
    dom.els.get('run').listeners.click();
    for (let i = 0; i < 200 && dom.els.get('run').disabled; i++) await new Promise((r) => setTimeout(r, 5));
  };
  return { ...dom, store, posted, runChecks, html };
}

test('page script: drives a chunked run (plan, batches, score) and stores a snapshot of the same shape', async () => {
  const cookie = await signIn();
  const { els, store, posted, runChecks, text, find, html } = await loadPage(cookie);
  await runChecks();
  assert.match(els.get('status').textContent, /^Done: 3 checks, 2 read calls\./);
  assert.deepEqual(posted, ['plan', 'batch', 'score']);
  assert.equal(els.get('runcard').hidden, true, 'the progress card goes away after the run');
  assert.match(text('steps'), /Test pack 3\/3 done/);
  // one amber, two errors: coverage is too thin to score, and the page says so in words
  assert.match(text('headline'), /^Not scored yet: only \d+% of the runnable checks returned a result, and a score needs 60%\.$/);
  assert.match(text('covx'), /2 checks did not return a result.*Error: the check asked for a tool outside the read-only allow-list \(2\): HC-C-001, HC-C-002/);
  const [snap] = JSON.parse(store.get('wdmap-health-history'));
  assert.deepEqual(Object.keys(snap), ['run_id', 'extracted_at', 'as_of', 'scoring_version', 'catalogue_version', 'parameter_set', 'packs', 'results']);
  assert.deepEqual(Object.keys(snap.results), ['HC-D-001', 'HC-C-001', 'HC-C-002']);
  // TH-001: not scored shows coverage, never a number or a pointer
  assert.match(els.get('gsvg').attrs['aria-label'], /^Not scored: coverage \d+% is under 60%$/);
  assert.match(`${els.get('gval').textContent} ${els.get('gband').textContent}`, /^\d+% coverage · not scored$/);
  assert.equal(els.get('gneedle').attrs.visibility, 'hidden', 'no pointer without a score');
  assert.match(text('gaugenote'), /^Coverage is \d+% of the runnable checks, by weight\. A score needs 60%, so no number is shown\.$/);
  assert.deepEqual(['sv-unc', 'sv-cap', 'sn-cap'].map((id) => els.get(id).textContent), ['Not scored', '669', 'HC-C-001 not tested']);
  assert.match(els.get('sn-cov').textContent, /^Under the 60% a score needs/);
  assert.equal(text('disclaimer'), 'This score is a diagnostic of the checks that ran. It is not an audit opinion.');
  assert.ok(html.includes('It is not an audit opinion.</footer>'));
  // the severity-5 check that errored is listed as not tested with its reason, and named as what caps the score
  assert.match(text('capx'), /669 the cap that will apply once this run is scored A severity-5 check that did not run is not a pass\..*Severity-5 checks not tested HC-C-001 /);
  assert.doesNotMatch(text('capx'), /Red severity-5 checks/);
  assert.match(text('nottested'), /^In this run HC-C-001 .* · severity 5 · error: the query failed \(RefusedTool\): the check asked for a tool outside the read-only allow-list · caps the score at 669 HC-C-002 .* · severity 2 · error: the query failed \(RefusedTool\)/);
  assert.match(text('nottested'), /People and payroll checks not run: none\. Critical checks we can't run yet None: every severity-5 check in the catalogue can run\.$/);
  assert.match(text('frameworks'), /^No check in this run is mapped to a framework\.$/);
  assert.ok(html.includes('>Data · 35% of the score</span>'));
  assert.deepEqual(['sv-p-data', 'sn-p-data'].map((id) => els.get(id).textContent), ['--', 'Not scored: coverage of the run is under 60%']);
  assert.match(text('trendtable'), /-- Not scored -- 669 \d+%/);
  assert.equal(find('trend', (n) => n.tag === 'circle' && /t-null/.test(n.attrs.class)).length, 1);
});

test('page script: framework table, people and payroll line, critical checks we cannot run yet, untested cap (TH-001)', async () => {
  const cookie = await signIn();
  const catalogue = { catalogue_version: 't3', checks: [
    { id: 'HC-C-001', title: 'C1', pillar: 'config', domain: 'payroll', severity: 5, frameworks: ['SOX 404 ITGC', 'SOC 1'] },
    { id: 'HC-D-001', title: 'D1', pillar: 'data', domain: 'hr_compliance', severity: 2, frameworks: ['SOX 404', 'GDPR Art 30'] },
    { id: 'HC-C-002', title: 'C2', pillar: 'config', domain: 'security', severity: 2, frameworks: ['Local labour law'] },
    ...['HC-C-003', 'HC-C-004', 'HC-D-002'].map((id) => ({ id, title: id, pillar: id[3] === 'C' ? 'config' : 'data', severity: 3 })),
    { id: 'HC-D-009', title: 'Payroll results outside tolerance', pillar: 'data', severity: 5 }, { id: 'HC-I-001', title: 'not critical', pillar: 'integration', severity: 4 }] };
  // HC-C-001 (severity 5) asks for a tool outside the allow-list, so it errors: everything that ran is green or amber
  const pack = { ...PACK2, checks: PACK2.checks.map((c) => (c.id === 'HC-C-001' ? { ...c, failing: { tool: 'tenant_info', args: {} } } : c)) };
  const { els, runChecks, text, find } = await loadPage(cookie, { packs: [pack], catalogue });
  await runChecks();
  assert.match(text('headline'), /^Fair, 669 out of 850\. Held at 669 by 1 severity-5 check not tested; without the cap it would be \d+\./);
  assert.match(els.get('gsvg').attrs['aria-label'], /^Health score 669 out of 850, band Fair, capped at 669$/);
  assert.equal(els.get('gneedle').attrs.visibility, 'visible');
  assert.deepEqual(['sv-cap', 'sn-cap'].map((id) => els.get(id).textContent), ['669', 'HC-C-001 not tested']);
  assert.match(text('capx'), /capped: \d+ points held back A severity-5 check that did not run is not a pass\. While one is not tested, the score cannot go above 669 \(the top of Fair\), even when every check that ran is green\. Severity-5 checks not tested HC-C-001 Leavers with a login$/);
  assert.match(text('fixes'), /These points count as soon as the cap lifts\. Until then the total stays at 669, held by 1 severity-5 check not tested\./);
  assert.match(text('nottested'), /^In this run HC-C-001 Leavers with a login · severity 5 · error: the query failed \(RefusedTool\): the check asked for a tool outside the read-only allow-list · caps the score at 669 People and payroll checks not run: Payroll: HC-C-001\./);
  assert.match(text('nottested'), /Critical checks we can't run yet 1 severity-5 check in the catalogue has no automated test yet\. The score does not cover it: do not read a good score as a pass on this\. HC-D-009 Payroll results outside tolerance$/);
  assert.equal(text('frameworks'), 'Framework Checks Tested Passed Amber Failed Not tested SOX 404 2 1 0 1 0 1 SOC 1 1 0 0 0 0 1 GDPR 1 1 0 1 0 0 Other 1 1 1 0 0 0 A check counts under every framework it gives evidence for. Counts cover the checks a pack can run, not the whole catalogue.');
  els.get('expand').listeners.click();
  assert.match(text('rows'), /a severity-5 check that was not tested, so it caps the score at 669/);
});

test('page script: history goes back with each snapshot\'s parameter set, and runs under another one are not compared (TH-001)', async () => {
  const cookie = await signIn();
  const P = { materiality: { overall: 50000, per_company: {} }, currency: 'GBP', set_by: 'finance.controller', set_at: '2026-11-01' };
  const prev = { run_id: 'p', extracted_at: '2026-11-01T00:00:00Z', as_of: '2026-11-01', scoring_version: SCORING_VERSION, catalogue_version: 't2', parameter_set: P, packs: [], results: GREEN6 };
  const { runChecks, text, find } = await loadPage(cookie, { packs: [PACK2], catalogue: CAT2(true) }, [prev]);
  await runChecks();
  assert.equal(text('movedlede'), 'Not compared with the last run.');
  assert.match(text('moved'), /^The previous run used a different parameter set \(materiality or currency\)\. Restate it under this run's parameter set to compare\.$/);
  assert.equal(find('trend', (n) => n.tag === 'rect' && /t-rest/.test(n.attrs.class)).length, 1, 'the earlier point is marked restated');
});

// Three checks that all answer, with and without the catalogue's "why" fields.
const WQL = (id, title, where, extra = {}) => ({ id, title, population: { tool: 'tenant_wql_query', args: { query: 'SELECT workdayID FROM allWorkers' } }, failing: { tool: 'tenant_wql_query', args: { query: `SELECT workdayID FROM allWorkers WHERE ${where} = true` } }, metric: 'count', green_max: 0, amber_max: 1, evidence_field: 'workdayID', ...extra });
const PACK2 = { pack: 'v', title: 'Visual pack', checks: [WQL('HC-C-001', 'Leavers with a login', 'bad'), WQL('HC-D-001', 'Unapproved journals', 'bad', { metric: 'rate', amber_max: 0.5 }), WQL('HC-C-002', 'Quiet check', 'ok', { green_max: 10, amber_max: 20 }),
  ...['HC-C-003', 'HC-C-004', 'HC-D-002'].map((id) => WQL(id, `Filler ${id}`, 'ok', { green_max: 10, amber_max: 20 }))] };
const WHY = { why_it_matters: 'WHY-TEXT a leaver can still sign in.', business_risk: 'RISK-TEXT failed leaver control.', affected: 'WHO-TEXT IT security', next_step: 'NEXT-TEXT disable the accounts.', source: 'SOURCE-TEXT SOX 404', impact_area: 'Security' };
const CAT2 = (why) => ({ catalogue_version: 't2', checks: [
  { id: 'HC-C-001', title: 'C1', pillar: 'config', domain: 'sox_controls', severity: 5, fix_hint: 'FIX-TEXT add a step.', ...(why ? WHY : {}) },
  { id: 'HC-D-001', title: 'D1', pillar: 'data', severity: 1 }, { id: 'HC-C-002', title: 'C2', pillar: 'config', severity: 2 },
  ...['HC-C-003', 'HC-C-004', 'HC-D-002'].map((id) => ({ id, title: id, pillar: id[3] === 'C' ? 'config' : 'data', severity: 5 })),
  { id: 'HC-I-001', title: 'not runnable', pillar: 'integration', severity: 4, ...WHY }] });
const GREEN6 = Object.fromEntries(PACK2.checks.map((c) => [c.id, { status: 'green' }]));

test('score answer: catalogue "why" fields and the threshold rule for runnable checks only, a restated trend, no queries', async () => {
  const cookie = await signIn();
  const opts = { packs: [PACK2], catalogue: CAT2(true) };
  const old = { run_id: 'o', extracted_at: '2026-10-01T00:00:00Z', catalogue_version: 't1', scoring_version: '1.0', results: GREEN6 };
  const prev = { ...old, run_id: 'p', extracted_at: '2026-11-01T00:00:00Z', catalogue_version: 't2', scoring_version: SCORING_VERSION, results: { ...GREEN6, ...Object.fromEntries(['HC-C-001', 'HC-C-002', 'HC-C-003', 'HC-C-004'].map((id) => [id, { status: 'error' }])) } };
  const { scored } = await fullRun(cookie, opts, [old, prev]);
  assert.deepEqual(scored.checks['HC-C-001'], { title: 'C1', pillar: 'config', severity: 5, fix_hint: 'FIX-TEXT add a step.', domain: 'sox_controls', ...WHY, rule: { metric: 'count', green_max: 0, amber_max: 1 } });
  assert.deepEqual(scored.checks['HC-D-001'], { title: 'D1', pillar: 'data', severity: 1, fix_hint: null, rule: { metric: 'rate', green_max: 0, amber_max: 0.5 } });
  assert.deepEqual(scored.checks['HC-I-001'], { title: 'not runnable', pillar: 'integration', severity: 4, fix_hint: null });
  assert.ok(!JSON.stringify(scored).includes('SELECT'), 'no query text reaches the page');
  assert.deepEqual(scored.trend.map((p) => [p.run_id, p.score, p.restated]), [['o', 850, true], ['p', null, false], [scored.meta.run_id, scored.score.score, false]]);
  assert.deepEqual(Object.keys(scored.trend[2]), ['run_id', 'extracted_at', 'score', 'uncapped', 'cap', 'coverage', 'band', 'pillars', 'restated']);
  assert.deepEqual([scored.trend[1].uncapped, scored.trend[1].band, scored.trend[1].coverage < 0.6], [null, 'Not scored', true], 'a thin run has its coverage and no number');
  // versions in history are optional, short and plain; anything else is dropped, not echoed
  assert.deepEqual(parseHistory([{ results: {}, catalogue_version: '0.1', scoring_version: '<b>' }])[0], { run_id: null, extracted_at: null, parameter_set: null, results: {}, catalogue_version: '0.1' });
});

for (const why of [true, false]) {
  test(`page script: insights, gauge, trend and drill-down render ${why ? 'with' : 'without'} the catalogue "why" fields`, async () => {
    const cookie = await signIn();
    const prev = { run_id: 'p', extracted_at: '2026-11-01T00:00:00Z', as_of: '2026-11-01', scoring_version: '1.0', catalogue_version: 't1', packs: [], results: GREEN6 };
    const { els, posted, runChecks, text, find, html } = await loadPage(cookie, { packs: [PACK2], catalogue: CAT2(why) }, [prev]);
    assert.ok(html.includes('id="results" class="ds-stack ds-stack--loose" hidden') && html.includes('id="runcard" hidden'), 'results and progress start hidden');
    await runChecks();
    assert.match(els.get('status').textContent, /^Done: 6 checks, 12 read calls\. 2 snapshot\(s\)/);
    assert.deepEqual(posted, ['plan', 'batch', 'score']);
    assert.equal(els.get('results').hidden, false);
    assert.equal(els.get('intro').hidden, true);
    // HC-C-001 (severity 5): 2 failing > amber_max 1 -> red and capped; HC-D-001: 2 of 10 = 20% -> amber
    assert.match(text('headline'), /^Fair, 669 out of 850\. Held at 669 by 1 severity-5 red check; without the cap it would be 7\d\d\. 2 checks lose \d+ points between them\.$/);
    assert.match(els.get('gsvg').attrs['aria-label'], /^Health score 669 out of 850, band Fair, capped at 669$/);
    assert.deepEqual([els.get('gval').textContent, els.get('gband').textContent], ['669', 'Fair']);
    assert.equal((html.match(/<path class="ds-b/g) || []).length, 5, 'five band segments, drawn by the design system');
    assert.deepEqual(find('gextra', (n) => n.attrs && n.attrs.class).map((n) => n.attrs.class), ['h-gcap', 'h-gghost'], 'cap mark and uncapped score');
    assert.match(text('bands'), /Poor 300–579 Fair 580–669 Good 670–739 Very good 740–799 Exceptional 800–850/);
    // top risks: every item says what we found, why it matters and what to do, with or without catalogue text
    const risks = text('risks');
    assert.match(risks, /Red Sev 5 · Critical Configuration HC-C-001 −\d+ pts Leavers with a login What we found Red: Outside the amber threshold\. Earns no credit\. Measured: 2 failing records \(2 of 10\)\./);
    assert.match(risks, why ? /Why it matters WHY-TEXT a leaver can still sign in\. What to do NEXT-TEXT disable the accounts\./ : /Why it matters \(general guidance\) Configuration checks look at who can do what.* severity 5 check.* What to do FIX-TEXT add a step\./);
    assert.match(risks, /Amber Sev 1 · Minor Data HC-D-001 −\d+ pts Unapproved journals What we found Amber: .*Measured: 20% of the population fails \(2 of 10\)\. Why it matters \(general guidance\) Data checks look at the records/);
    assert.equal(find('risks', (n) => n.tag === 'article' && /^ds-insight ds-insight--(critical|warning)$/.test(n.className)).length, 2);
    // fix first: points each fix recovers, the cap-lifting fix first
    const fixes = text('fixes');
    assert.match(fixes, /^1 Leavers with a login Red HC-C-001 \+\d+ pts/);
    assert.match(fixes, /Also clears the last severity-5 red, so the cap is lifted\. Score after: about \d+\./);
    assert.match(fixes, /2 Unapproved journals Amber HC-D-001 \+\d+ pts uncapped .*These points count as soon as the cap lifts/);
    assert.match(fixes, /All of these together: about 669 to 850 \(Exceptional\), with the cap lifted\./);
    assert.match(text('capx'), /cannot go above 669 \(the top of Fair\).*HC-C-001 Leavers with a login/);
    assert.match(text('covx'), /Coverage is 100%.*Every runnable check returned a result\..*6 of the 7 checks in the catalogue can run/);
    assert.ok(['Configuration · 40%', 'Data · 35%', 'Integration · 25%'].every((l) => html.includes(`>${l} of the score</span>`)));
    assert.match(els.get('sv-p-config').textContent, /^\d+$/);
    assert.match(text('p-config'), /1 red 3 green 4 of 4 checks scored · coverage 100%$/);
    assert.deepEqual(['sv-p-data', 'sn-p-data', 'sv-p-integration', 'sn-p-integration'].map((id) => els.get(id).textContent), ['825', 'Exceptional', '--', 'No runnable checks yet']);
    assert.deepEqual(['sv-cov', 'sv-cap', 'sn-cap'].map((id) => els.get(id).textContent), ['100%', '669', 'HC-C-001 red']);
    assert.match(`${els.get('sv-unc').textContent} ${els.get('sn-unc').textContent} ${els.get('sv-lost').textContent} ${els.get('sn-lost').textContent}`, /^7\d\d \d+ points held back by the cap\. \d+ 2 checks lose points on the uncapped score\.$/);
    // trend: the earlier snapshot is restated (taken under catalogue t1), and there is a table view
    assert.equal(find('trend', (n) => n.tag === 'rect' && /t-rest/.test(n.attrs.class)).length, 1);
    assert.equal(find('trend', (n) => n.tag === 'circle' && /t-dot/.test(n.attrs.class)).length, 1);
    assert.match(text('trendtable'), /2026-11-01 00:00 UTC 850 Exceptional 850 none 100% Restated/);
    // what moved: a diverging bar per check with signed points
    assert.match(text('movedlede'), /^Score 850 to 669 \(−\d+; uncapped −\d+\)/);
    assert.match(text('moved'), /Cap changed from none to 669; set because HC-C-001 turned red\./);
    assert.match(text('moved'), /Leavers with a login Green → Red HC-C-001 .*−\d+/);
    assert.equal(find('moved', (n) => n.attrs && n.attrs.class === 'h-down' && n.attrs['data-tip']).length, 2);
    // drill-down: grouped by pillar and severity; each line carries its why, and the top risk is open on the full insight
    const rows = text('rows');
    assert.match(rows, /^Configuration Sub-score \d+ · 1 red, 3 green Sev 5 · Critical 3 checks Leavers with a login HC-C-001 (WHY-TEXT|Configuration checks).* 2 \(2 of 10\) −\d+ pts Red /);
    assert.match(rows, /What we found Red: Outside the amber threshold\. Earns no credit\. Measured: 2 failing records \(2 of 10\)\. Why it matters/);
    assert.match(rows, /Result against the thresholds Green: up to 0 Amber: up to 1 Red: above 1 Marker: this run, 2 Costs \d+ points on the uncapped score · one of the severity-5 reds behind the cap · 2 evidence ids kept, hashed\./);
    if (why) assert.match(rows, /Why it matters WHY-TEXT.*What to do NEXT-TEXT disable the accounts\..*Business risk RISK-TEXT failed leaver control\. Who is affected WHO-TEXT IT security How to fix FIX-TEXT add a step\. Source SOURCE-TEXT SOX 404 Impact: Security Domain: sox controls Pack: v/);
    else { assert.match(rows, /Why it matters \(general guidance\) Configuration checks.*What to do FIX-TEXT add a step\..*Domain: sox controls Pack: v/); assert.doesNotMatch(rows, /Business risk|Who is affected|Source|Impact:/); }
    assert.match(rows, /Sev 2 · Low 1 check Quiet check HC-C-002 .* 10 \(10 of 10\) no points lost Green Data Sub-score 825 · 1 amber, 1 green Sev 5 · Critical 1 check Filler HC-D-002 HC-D-002 .* 10 \(10 of 10\) no points lost Green Sev 1 · Minor 1 check Unapproved journals HC-D-001 .* 20% \(2 of 10\) −\d+ pts Amber$/);
    assert.equal(find('rows', (n) => n.tag === 'details' && n.className === 'ds-check').length, 6);
    assert.equal(find('rows', (n) => n.tag === 'details' && n.open).length, 1, 'only the top risk starts open');
    assert.equal(text('fcount'), '6 checks');
    // filter by status, search, then expand everything: each row shows its own why
    const chip = (label) => find('fstatus', (n) => n.tag === 'button' && new RegExp(label).test(text0(n)))[0];
    chip('Amber').listeners.click();
    assert.equal(text('fcount'), '1 of 6 checks');
    assert.match(text('rows'), /^Data .*Unapproved journals HC-D-001/);
    chip('Amber').listeners.click();
    els.get('fsort').value = 'id'; els.get('fgroup').value = 'none'; els.get('fq').value = 'quiet'; els.get('fq').listeners.input();
    assert.match(text('rows'), /^Quiet check HC-C-002 /);
    els.get('fq').value = ''; els.get('fq').listeners.input();
    els.get('expand').listeners.click();
    assert.equal(find('rows', (n) => n.tag === 'article' && /^ds-insight /.test(n.className)).length, 6);
    assert.equal(find('rows', (n) => n.tag === 'details' && n.open).length, 6);
    assert.match(text('rows'), /Quiet check HC-C-002.*What we found Green: Within the green threshold\. Earns full credit\. Measured: 10 failing records \(10 of 10\)\. Why it matters \(general guidance\).*severity 2 check/);
    // a row opened by hand fills in its insight then, not before
    els.get('expand').listeners.click();
    const row = find('rows', (n) => n.tag === 'details')[1];
    assert.equal(find('rows', (n) => n.tag === 'article').length, 0);
    row.open = true; row.listeners.toggle();
    assert.equal(row.children.filter((n) => n.tag === 'article').length, 1);
  });
}
const text0 = (n) => [n.textContent || '', ...(n.children || []).map(text0)].join(' ');

test('page: on the shared design system (AI-030): its CSS and ui.js inline, gauge and stat tiles from its builders, findings in its insight markup', async () => {
  const { css, insight, checkRow } = await import('../../design/dist/design.mjs');
  const html = (await H('page', { headers: { cookie: await signIn() } })).body;
  const style = html.match(/<style nonce="[^"]+">([\s\S]*?)<\/style>/)[1], script = html.match(/<script nonce="[^"]+">([\s\S]*?)<\/script>/)[1];
  assert.ok(style.startsWith(css), 'the design system CSS, whole and first');
  assert.doesNotMatch(style.slice(css.length), /#[0-9a-f]{3,8}\b|rgba?\(|:root/i, 'page-only rules use tokens, never a colour of their own');
  assert.ok(html.includes('<body class="ds">') && html.includes('data-theme-toggle') && script.includes("'ds-theme'") && script.includes('data-tip'), 'ui.js: theme toggle and tooltips');
  // what the script fills in: the gauge and the stat tiles the builders drew when the module loaded
  for (const id of ['gsvg', 'gextra', 'gneedle', 'gval', 'gband', ...['scored', 'attention', 'cov', 'unc', 'cap', 'lost', 'p-config', 'p-data', 'p-integration'].flatMap((k) => [`sv-${k}`, `sn-${k}`]), 'p-config', 'p-data', 'p-integration'])
    assert.equal(html.split(`id="${id}"`).length - 1, 1, id);
  assert.equal((html.match(/class="ds-stat"/g) || []).length, 9);
  assert.match(script, /GEO = \{"cx":130,"cy":130,"r":96\}/, 'needle geometry read back from scoreGauge()');
  assert.doesNotMatch(script, /innerHTML|outerHTML|insertAdjacentHTML|document\.write/);
  // findings are built in the browser with the same classes insight() and checkRow() emit
  const made = checkRow({ status: 'critical', id: 'X-1', title: 't', found: 'f', why: 'w', todo: 'd' });
  const classes = new Set([...made.matchAll(/class="([^"]+)"/g)].flatMap((m) => m[1].split(/\s+/)));
  assert.ok(classes.size >= 12);
  for (const c of classes) assert.ok(script.includes(`'${c}`) || script.includes(` ${c}`) || script.includes(c.replace(/--[a-z]+$/, '--')), `${c} is not used by the page script`);
  for (const label of ['What we found', 'Why it matters', 'What to do']) assert.ok(insight({ title: 't', found: 'f', why: 'w', todo: 'd' }).includes(label) && script.includes(`'${label}'`), label);
  assert.throws(() => insight({ title: 't', found: 'f', todo: 'd' }), /why/); // the builder refuses a finding without a why; the page always has one (general guidance)
  // the DOM builders go in as their own source, with word-for-word copies of the private helpers they use
  const { badgeNode, insightNode, checkRowNode } = await import('../../design/dist/design.mjs');
  for (const fn of [badgeNode, insightNode, checkRowNode]) assert.ok(script.includes(String(fn)), fn.name);
  const charts = (await import('node:fs')).readFileSync(new URL('../../design/dist/charts.mjs', import.meta.url), 'utf8');
  for (const name of ['safeHref', 'el', 'proseNode']) {
    const m = new RegExp(`^const ${name} = .*?(?:;|\\n\\};)$`, 'ms').exec(charts);
    assert.ok(m && script.includes(m[0]), `the page's copy of ${name} matches design/dist/charts.mjs`);
  }
  assert.doesNotMatch(script, /\bel\('article'|\bel\('details', 'ds-check'|'ds-insight ds-insight--'/, 'findings come from the DOM builders, not built by hand');
});

test('page: self-contained (no external URL to load), nonce on the one style and the one script, no inline style or handler attributes', async () => {
  const cookie = await signIn();
  const r = await H('page', { headers: { cookie } });
  const nonce = r.headers['Content-Security-Policy'].match(/script-src 'nonce-([^']+)'/)[1];
  assert.equal(r.body.split(`nonce="${nonce}"`).length - 1, 2);
  assert.equal((r.body.match(/<script/g) || []).length, 1); assert.equal((r.body.match(/<style/g) || []).length, 1);
  const markup = r.body.replace(/<script[\s\S]*<\/script>/, '').replace(/<style[\s\S]*<\/style>/, '');
  assert.doesNotMatch(markup, /\sstyle=|\son[a-z]+=/i, 'the CSP has no unsafe-inline: styles and handlers must come from the nonce blocks');
  assert.doesNotMatch(r.body.replaceAll('http://www.w3.org/2000/svg', ''), /https?:\/\/|\ssrc=|<link|@import|[^A-Za-z]url\(/);
  const again = await H('page', { headers: { cookie } });
  assert.notEqual(again.headers['Content-Security-Policy'], r.headers['Content-Security-Policy'], 'a fresh nonce per response');
  assert.ok(!again.body.includes(nonce));
});

// ---- TH-001 credit-style page: history adapter, factors, what-if simulator, next best fix, progress.

test('score: an imported snapshot file is merged with the browser history, validated, de-duplicated and capped', async () => {
  const cookie = await signIn();
  const snap = (id, day, statuses) => ({ run_id: id, extracted_at: `2026-11-${String(day).padStart(2, '0')}T00:00:00Z`, catalogue_version: 't2', results: statuses });
  const with_ = (st) => ({ 'HC-D-001': { status: st }, 'HC-C-001': { status: 'green' }, 'HC-C-002': { status: 'green' } });
  const red = with_('red'), green = with_('green');
  const imp = (body) => post('score', cookie, body, {}, OPTS);
  calls.length = 0;
  // no run token needed: nothing is read from the tenant and nothing is stored
  const r = await imp({ import: [snap('b', 2, red), snap('a', 1, green)], history: [snap('c', 3, red)] });
  assert.equal(r.status, 200, r.body);
  const out = JSON.parse(r.body);
  assert.deepEqual(out.history.map((h) => h.run_id), ['a', 'b', 'c'], 'oldest first by extract time');
  assert.deepEqual([out.imported, out.dropped, out.trimmed], [2, 0, 0]);
  assert.deepEqual(out.trend.map((p) => [p.run_id, p.score !== null]), [['a', true], ['b', true], ['c', true]]);
  assert.ok(out.trend[0].score > out.trend[1].score, 'the green run scores above the red one');
  assert.ok(out.sim.checks.length > 0 && out.sim.config.scale.ceil === 850, 'the answer carries what the browser needs to re-score');
  assert.deepEqual(Object.keys(out.history[0]), ['run_id', 'extracted_at', 'parameter_set', 'results', 'catalogue_version']);
  // a later entry wins a run_id, other shapes are accepted, junk entries are dropped, and the newest 36 are kept
  const dup = JSON.parse((await imp({ import: { snapshots: [snap('c', 3, green), 'nonsense', { results: 5 }] }, history: [snap('c', 3, red)] })).body);
  assert.deepEqual([dup.history.length, dup.imported, dup.dropped, dup.history[0].results['HC-D-001'].status], [1, 1, 2, 'green']);
  const page = JSON.parse((await imp({ import: { snapshot: snap('p', 4, green) }, history: [] })).body);
  assert.deepEqual([page.history.length, page.imported], [1, 1]);
  const many = JSON.parse((await imp({ import: Array.from({ length: 40 }, (_, i) => snap('m' + i, 1 + (i % 28), red)), history: [] })).body);
  assert.deepEqual([many.history.length, many.imported, many.trimmed], [36, 40, 4]);
  // an entry that is not a snapshot (an unknown status, a different vocabulary) is dropped and counted, not fatal
  const skew = JSON.parse((await imp({ import: [{ results: { 'HC-D-001': { status: 'RED' } } }, snap('s', 5, red)], history: [] })).body);
  assert.deepEqual([skew.imported, skew.dropped, skew.history.length], [1, 1, 1]);
  // a file that is not of a known shape at all, or is too long, is refused
  for (const bad of ['x', 5, { nope: 1 }, Array(401).fill(snap('x', 1, red))])
    assert.equal((await imp({ import: bad, history: [] })).status, 400, JSON.stringify(bad).slice(0, 40));
  // a damaged local history is not the file's fault: its bad entries are dropped and counted apart
  const local = JSON.parse((await imp({ import: [snap('a', 1, red)], history: [{ results: 'x' }, snap('l', 2, red)] })).body);
  assert.deepEqual([local.imported, local.dropped, local.local_dropped, local.history.map((h) => h.run_id)], [1, 0, 1, ['a', 'l']]);
  // extract times are ISO only and compared as instants (an offset is not sorted as text); the rest is dropped
  const at = (id, t) => ({ ...snap(id, 1, red), extracted_at: t });
  const times = JSON.parse((await imp({ import: [at('late', '2026-11-01T01:00:00+02:00'), at('early', '2026-10-31T22:30:00Z'), at('mid', '2026-10-31T23:30:00Z'),
    at('words', 'last Tuesday'), at('none', undefined), at('num', 20261101)], history: [] })).body);
  assert.deepEqual([times.history.map((h) => h.run_id), times.imported, times.dropped], [['early', 'late', 'mid'], 3, 3]);
  // results for checks nothing here scores are left out, not a reason to refuse the run
  const extra = JSON.parse((await imp({ import: [{ ...snap('e', 1, red), results: { ...red, 'HC-Z-999': { status: 'green' }, 'not an id': 7 } }], history: [] })).body);
  assert.deepEqual([extra.imported, Object.keys(extra.history[0].results)], [1, ['HC-D-001', 'HC-C-001', 'HC-C-002']]);
  assert.equal(calls.length, 0, 'no Workday call');
});

test('page script: score factors, the what-if simulator, next best fix and the progress card (TH-001)', async () => {
  const cookie = await signIn();
  const run = (k) => ({ run_id: 'r' + k, extracted_at: `2026-0${k}-01T00:00:00Z`, as_of: `2026-0${k}-01`, scoring_version: SCORING_VERSION, catalogue_version: 't2', packs: [],
    results: { ...GREEN6, 'HC-C-001': { status: k < 3 ? 'red' : 'green' } } });
  const { els, store, runChecks, text, find } = await loadPage(cookie, { packs: [PACK2], catalogue: CAT2(true) }, [run(1), run(2), run(3)]);
  await runChecks();
  // the browser's own scoring agrees with the server's, so the simulator is shown
  assert.equal(els.get('simcard').hidden, false, 'the simulator is hidden when the browser and the server disagree');

  // factors: a grade on the score's own bands, an impact level, the points lost and the move since the last run
  const facs = text('faclist');
  assert.match(facs, /Access control Poor Medium impact −\d+ pts Who can sign in/);
  assert.match(facs, /1 of 1 check scored · worth up to \d+ points ▼ \d+ pts vs last run/, 'HC-C-001 went green then red again');
  assert.match(facs, /Simulate fixing this group \(1 check\)/);
  assert.match(facs, /Other checks Exceptional High impact −\d+ pts Checks whose impact area is not set/);
  assert.match(text('facnote'), /^A grade compares what a group earned with what it could earn, on the same five bands as the score\. Impact is the share of the score the group can move: (Access control|Data quality) is costing the most today \(\d+ points\)\.$/);

  // what-if: nothing ticked is today's score; ticking the top three moves the number, the band and the cap
  assert.match(text('simout'), new RegExp('^669 Fair No change from 669 today 0 fixes ticked of 2 cap 669, holding back \\d+ points$'));
  assert.match(text('simnote'), /^Nothing ticked, so this is today's score\./);
  const boxes = find('simrows', (n) => n.tag === 'input');
  assert.deepEqual(boxes.map((n) => n.attrs.id), ['sim-HC-C-001', 'sim-HC-D-001']);
  els.get('simtop').listeners.click();
  assert.match(text('simout'), /^850 Exceptional ▲ \+181 points from 669 today 2 fixes ticked of 2 no cap$/);
  assert.match(text('simnote'), /^The arithmetic is the server's, on today's results\./);
  els.get('simclear').listeners.click();
  assert.match(text('simout'), /^669 Fair No change/);
  // a single tick: the same points the "fix first" card promises
  const one = find('simrows', (n) => n.attrs && n.attrs.id === 'sim-HC-C-001')[0];
  one.checked = true; one.listeners.change();
  assert.match(text('simout'), /^838 Exceptional ▲ \+169 points from 669 today 1 fix ticked of 2 no cap$/, 'clearing the severity-5 red lifts the cap, so the rest of the points count');

  // next best fix: points for the work, with the effort named as an estimate
  assert.match(text('nbf'), /^1 Leavers with a login Red HC-C-001 Small job \(estimate\) \+\d+ pts/);
  assert.match(text('nbf'), /Sized small because 2 records to put right\. It also moves the cap, which is why it ranks here\. Effort is an estimate from the result, not a quote\./);

  // progress: a streak, reds cleared, the best score, milestones and badges, all from the snapshots kept here
  assert.match(text('streak'), /^Streak None yet the last run brought a new red Checks turned green 1 from red or amber, across the 4 runs kept here Best score 850 181 points above your first scored run$/);
  assert.match(text('milestones'), /Milestones Band today: Fair\. 1 points to Good\./);
  assert.match(text('milestones'), /First reached Exceptional on 2026-03-01 00:00 UTC\./);
  const badges = text('badges');
  assert.match(badges, /First run You have read the tenant once\./);
  assert.match(badges, /First fix A check that was red or amber came back green\./);
  assert.match(badges, /Ten fixes Turn 10 checks green in total \(1 so far\)\./);
  assert.match(badges, /No critical reds Clear every severity-5 red and get every severity-5 check to run\./);
  assert.match(badges, /All green Get every check that gives a result to green\.$/);
  assert.equal(find('badges', (n) => /h-badge on/.test(n.className)).length, 5, 'earned: first run, first fix, Good, Very good, 700 club');
  assert.equal(find('badges', (n) => / new/.test(n.className)).length, 5, 'all five are new the first time they are shown');
  assert.match(els.get('status').textContent, /New: First run, First fix, Into Good and 2 more badges\.$/);
  assert.ok(JSON.parse(store.get('wdmap-health-progress')).seen.fix1, 'what has been celebrated is remembered in this browser');

  // progress to the next band, under the gauge
  assert.match(text('nextband'), /^Progress to Good 1 point to Good \(670\), and the cap at 669 has to lift first: nothing above it counts\.$/);
  assert.match(text('trendsum'), /^Level over 4 scored runs, from 669 \(Fair\) to 669 \(Fair\)\. Best so far: 850\.$/);

  // clearing the history clears the progress too
  els.get('clear').listeners.click();
  assert.equal(store.get('wdmap-health-progress'), undefined);
  assert.match(els.get('status').textContent, /^History cleared in this browser: snapshots, streaks and badges\.$/);
});

test('page script: the simulator and the factors hold up when the run is not scored', async () => {
  const cookie = await signIn();
  const { els, text, find } = await loadPage(cookie);
  await runChecksOf(els);
  assert.match(text('headline'), /^Not scored yet/);
  assert.equal(els.get('simcard').hidden, false);
  assert.match(text('simout'), /^Not scored Not scored/);
  assert.match(text('simnote'), /^Today's run is not scored, and it still would not be with nothing ticked: coverage would be \d+%, and a score needs 60%\. Tick the checks that did not run\.$/);
  els.get('simtop').listeners.click();
  const boxes = find('simrows', (n) => n.tag === 'input');
  boxes.forEach((b) => { b.checked = true; b.listeners.change(); });
  assert.match(text('simnote'), /^Today's run is not scored, so there is nothing to compare with\. With these ticked, coverage would reach \d+% and the run would score \d+\.$/);
  // an untested severity-5 check is not "no critical reds", and a run with no green is not "all green"
  assert.equal(find('badges', (n) => /h-badge on/.test(n.className)).length, 1, 'only the first run badge');
  assert.match(text('nextband'), /^$/, 'no progress bar without a score');
  assert.match(text('faclist'), /^This run is not scored: coverage is under 60%\. The grades below cover only the checks that returned a result, so they are not a verdict on the tenant\. Other checks Poor High impact/);
  assert.match(text('streak'), /Best score --/);
});
const runChecksOf = async (els) => {
  els.get('run').listeners.click();
  for (let i = 0; i < 200 && els.get('run').disabled; i++) await new Promise((r) => setTimeout(r, 5));
};

test('page script: importing runs keeps today\'s run on the trend, sends the newest runs only, and has its own error words', async () => {
  const { HISTORY_MAX } = await import('../../health/history.mjs');
  const cookie = await signIn();
  const { els, store, posted, runChecks, text, html } = await loadPage(cookie, { packs: [PACK2], catalogue: CAT2(true) });
  assert.ok(html.includes(`MAX = ${HISTORY_MAX}, last = null;`), 'the page keeps exactly as many snapshots as the server takes');
  await runChecks();
  const today = JSON.parse(store.get('wdmap-health-history'))[0].run_id;
  els.get('clear').listeners.click(); // the browser no longer holds today's run
  const day = (i) => new Date(Date.UTC(2026, 0, 1 + i)).toISOString();
  const file = { snapshots: [...Array.from({ length: 50 }, (_, i) => ({ run_id: 'f' + i, extracted_at: day(i), results: GREEN6, secret: 'never sent' })), { results: GREEN6 }, 'junk'] };
  const pick = async (f) => {
    els.get('imp').files = [f]; els.get('imp').listeners.change();
    for (let i = 0; i < 100 && !els.get('impnote').textContent; i++) await new Promise((r) => setTimeout(r, 5));
  };
  await pick({ size: 10, text: async () => JSON.stringify(file) });
  assert.equal(posted[posted.length - 1], 'score');
  const kept = JSON.parse(store.get('wdmap-health-history'));
  assert.equal(kept.length, HISTORY_MAX);
  assert.equal(kept[kept.length - 1].run_id, today, 'today\'s run is still the newest point');
  assert.deepEqual([kept[0].run_id, kept[kept.length - 2].run_id], ['f15', 'f49'], 'the newest runs of the file, not its first 36');
  assert.ok(!store.get('wdmap-health-history').includes('never sent'));
  assert.match(text('impnote'), new RegExp(`^${HISTORY_MAX} runs read, 2 entries ignored \\(not a run, or no ISO extract time\\), 15 older runs left out to stay inside the ${HISTORY_MAX} this page keeps\\. ${HISTORY_MAX} runs kept here now\\. Today's score is unchanged`));
  assert.match(text('trendsum'), new RegExp(`over ${HISTORY_MAX} scored runs`));
  assert.match(text('streak'), new RegExp(`across the ${HISTORY_MAX} runs kept here`));
  els.get('impnote').textContent = '';
  await pick({ size: 10, text: async () => '{"nope": 1}' });
  assert.match(text('impnote'), /^That file is not a snapshot file\./);
  // a refused import says so in its own words, never "The run failed"
  const script = html.match(/<script nonce="[^"]+">([\s\S]*?)<\/script>/)[1];
  for (const words of ['The server could not read that file as snapshots.', 'That file is too large to import in one go.', 'Too many requests in the last few minutes. Wait a little, then choose the file again.', 'The import failed'])
    assert.ok(script.includes(words), words);
});

// CONN-003: Tenant health for a connection chosen on /connections, at /t/<id>/health.
test('a connection\'s health page signs in under its own prefix, and its cookie opens nowhere else', async () => {
  const CONN = 'c_0123456789ab', CE = { ...ENV, LIVE_CONNECTION: CONN, HEALTH_TENANT_SETTINGS: '{"x":1}' }, CC = config(CE);
  const CH = (route, extra = {}) => handleHealth({ method: 'GET', route, query: {}, headers: {}, ip: 't', ...extra }, CE);
  const start = await CH('page');
  assert.equal(start.status, 302);
  const st = new URL(start.headers.Location).searchParams.get('state');
  assert.ok(st.startsWith(`${CONN}.`), 'the shared callback can route it back');
  const inner = st.slice(CONN.length + 1);
  assert.equal(isHealthState(CFG, inner), false, 'the Worker\'s own health cannot open it');
  assert.equal(isHealthState(CC, inner), true);
  const bind = cookieOf(start, BIND_COOKIE).split(';')[0];
  const cb = await healthCallback({ query: { code: 'wdcode', state: inner }, headers: { cookie: bind }, ip: 't' }, CC);
  assert.equal(cb.status, 302);
  assert.equal(cb.headers.Location, `/t/${CONN}/health`);
  const set = cookieOf(cb, SESSION_COOKIE);
  assert.match(set, new RegExp(`Path=/t/${CONN}/health;`));
  const cookie = set.split(';')[0];
  const page = await CH('page', { headers: { cookie } });
  assert.equal(page.status, 200);
  assert.ok(page.body.includes(`action="/t/${CONN}/health/signout"`));
  assert.equal((await H('page', { headers: { cookie } })).status, 302, 'the cookie does not sign in to the Worker\'s own health');
  const out = await CH('signout', { method: 'POST', headers: { cookie, origin: 'https://map.test' } });
  assert.match(cookieOf(out, SESSION_COOKIE), new RegExp(`Path=/t/${CONN}/health;`));
  assert.ok(out.body.includes(`href="/t/${CONN}/health"`));
});

test('the public example uses the six fixture outcomes and the same score as a tenant run', async () => {
  const { sampleHealthReport } = await import('../../explorer/view-health-example.js');
  const html = sampleHealthReport();
  const ids = [...html.matchAll(/<div data-outcome="(\w+)"><details[\s\S]*?href="#health\/(HC-[A-Z]-\d+)"/g)];
  assert.equal(ids.length, 6);
  const expected = {};
  for (const pack of ['people_data', 'access_change', 'integration']) {
    Object.assign(expected, JSON.parse(fs.readFileSync(new URL('../../health/fixtures/' + pack + '.json', import.meta.url))).expected);
  }
  const results = Object.fromEntries(ids.map(([, outcome, id]) => {
    assert.equal(outcome, { red: 'critical', amber: 'warning', green: 'good' }[expected[id].status]);
    return [id, expected[id]];
  }));
  const catalogue = JSON.parse(fs.readFileSync(new URL('../../health/catalogue.json', import.meta.url))).checks;
  const actual = score(catalogue.filter(c => results[c.id]), { results });
  assert.ok(html.includes('class="ds-score__value">' + actual.score + '</div>'));
  assert.deepEqual(actual.reason_codes, ids.slice(0, 2).map(match => match[2]));
});
