// Tenant health page tests: sign-in, session cookie edge cases, the read-tool allow-list and chunked runs (plan,
// batches within the call budget, scoring), with Workday mocked.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { _setFetch, seal, config, healthReadTool, handleLive } from '../live.js';
import { _resetRateLimit } from '../server.js';
import fs from 'node:fs';
import { handleHealth, _resetRunLimit, loadPacks, loadCatalogue, READ_TOOLS, parseHistory, BATCH, RUN_LIMIT, RUN_TTL_S, maxCalls } from '../../health/server.mjs';
import { score, explain } from '../../health/score.mjs';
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
    `${SESSION_COOKIE}=${seal(config({ ...ENV, WORKDAY_CLIENT_SECRET: 'other' }), 'hsess', { sid: 's', wa: 'WDA1', we: 0 }, 600)}`]) {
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
  for (const h of [[{ results: { 'HC-D-001': { status: 'GREEN' } } }], [{ results: { '<script>': { status: 'red' } } }], 'x', Array(13).fill(prev)])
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
  assert.ok(page.includes("unauthorized > 0 && answered === 0") && page.includes("fetch('/health/signout'"));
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
  for (const f of ['server.mjs', 'auth.mjs', 'runner.mjs', 'score.mjs', 'scoring.mjs', 'pycompat.mjs', 'page.mjs', 'catalogue.mjs', 'packs/index.mjs']) {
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

test('page script: drives a chunked run (plan, batches, score) and stores a snapshot of the same shape', async () => {
  const vm = await import('node:vm');
  const cookie = await signIn();
  const html = (await H('page', { headers: { cookie } })).body;
  const script = html.match(/<script nonce="[^"]+">([\s\S]*?)<\/script>/)[1];
  const els = new Map();
  const mk = (tag) => ({ tag, children: [], style: {}, attrs: {}, hidden: false, disabled: false, textContent: '', listeners: {},
    appendChild(c) { this.children.push(c); return c; }, replaceChildren() { this.children = []; }, setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(t, f) { this.listeners[t] = f; }, remove() {}, click() {} });
  const document = { getElementById: (id) => { if (!els.has(id)) els.set(id, mk(id)); return els.get(id); }, createElement: mk, createTextNode: (t) => ({ t }), body: mk('body') };
  const store = new Map(), posted = [];
  const localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) };
  const fetch = async (path, o) => {
    const route = { '/health/run': 'run', '/health/score': 'score', '/health/signout': 'signout' }[path];
    posted.push(route === 'run' ? (JSON.parse(o.body).checks ? 'batch' : 'plan') : route);
    const r = await H(route, { method: o.method, body: o.body, headers: { cookie, 'content-type': o.headers?.['Content-Type'], origin: 'https://map.test' } }, OPTS);
    return { ok: r.status < 300, status: r.status, json: async () => JSON.parse(r.body) };
  };
  vm.runInNewContext(script, { document, localStorage, fetch, setTimeout, Blob: class {}, URL });
  els.get('run').listeners.click();
  for (let i = 0; i < 100 && els.get('run').disabled; i++) await new Promise((r) => setTimeout(r, 5));
  assert.match(els.get('status').textContent, /^Done: 3 checks, 2 read calls\./);
  assert.deepEqual(posted, ['plan', 'batch', 'score']);
  const [snap] = JSON.parse(store.get('wdmap-health-history'));
  assert.deepEqual(Object.keys(snap), ['run_id', 'extracted_at', 'as_of', 'scoring_version', 'catalogue_version', 'parameter_set', 'packs', 'results']);
  assert.deepEqual(Object.keys(snap.results), ['HC-D-001', 'HC-C-001', 'HC-C-002']);
  assert.deepEqual(Object.keys(snap.results['HC-D-001']), ['status', 'metric', 'population', 'failing', 'evidence', 'pack', 'title']);
  assert.notEqual(els.get('dnum').textContent, '');
});
