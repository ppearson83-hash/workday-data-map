// Private, signed-in Tenant health page (TH-014 / TH-012 first slice), served by the Cloudflare Worker
// (worker/index.js). Runs are chunked so that each request stays inside a free Worker's limits (50 outbound fetches,
// little CPU, no file system): the browser drives a run batch by batch. See health/README.md "Chunked runs".
//   GET  /health          page (no valid session: 302 to Workday sign-in, see auth.mjs)
//   POST /health/run      {}                   -> plan {run, run_id, as_of, checks: [ids], packs}. `run` is a sealed run
//                                                token (session, as_of, run id), valid RUN_TTL_S: the whole-run deadline.
//                         {run, checks: [ids]} -> runs those checks in order through the four read tools only, within
//                                                BATCH.calls Workday calls, and returns {as_of, results, remaining, ...};
//                                                the browser sends `remaining` next.
//   POST /health/score    {run, results: {id: {status}}, history, parameters?} -> {meta, score, moved, trend, checks}: scores the
//                         statuses with score.mjs against the trimmed catalogue, no Workday call. The browser builds the
//                         snapshot from meta plus the results it collected. History comes from the browser (statuses and
//                         each run's parameter set only) and is never stored here: the private store is TH-011.
//                         `parameters` is the run's parameter set (materiality, currency, who set it and when); it comes
//                         back as meta.parameter_set, and `moved` is refused when the previous run used another one.
//                         `sim` is what the page needs to re-score in the browser (whatif.mjs: the what-if simulator).
//   POST /health/score    {import: <snapshot file JSON>, history} -> {history, imported, dropped, local_dropped, trimmed, trend, sim}:
//                         the history adapter (history.mjs). Merges an imported snapshot file into the browser's
//                         snapshots, validated and capped here, and scores the trend. No run token, no Workday call.
//   POST /health/signout  clears the session cookie
// No file system and no environment reads here or in what this imports from health/: packs and catalogue are generated ES modules
// (pipeline/health_modules.py) and configuration comes in as handleHealth's `env` argument.
import { randomBytes } from 'node:crypto';
import { config, seal, unseal, healthReadTool, HEALTH_READ_TOOLS, isToolError, isTenantError } from '../mcp/live.js';
import { rateLimited } from '../mcp/server.js';
import { runCheck, MAX_ROWS } from './runner.mjs';
import { score, explain, sameParameterSet, SCORING_VERSION, DEFAULT_CONFIG } from './score.mjs';
import { parseHistory, parseStatuses, parseParameters, importHistory, HISTORY_MAX } from './history.mjs';
import { simModel, simScore } from './whatif.mjs';
import { pyErr, pyRound } from './pycompat.mjs';
import { startSignIn, readSession, messagePage as page, SECURITY_HEADERS, clearSession, readCookie, SESSION_COOKIE } from './auth.mjs';
import { pageHtml } from './page.mjs';
import PACKS from './packs/index.mjs';
import CATALOGUE from './catalogue.mjs';

/** Explicit allow-list: the only tools a pack may reach. Anything else is refused before any Workday request. */
export const READ_TOOLS = new Set(['tenant_wql_query', 'tenant_soap_get', 'tenant_rest_get', 'tenant_run_report']);
if (![...READ_TOOLS].every((t) => HEALTH_READ_TOOLS.includes(t))) throw new Error('health READ_TOOLS must be live read tools');
/** One batch request: at most `calls` Workday calls (hard: the call past it fails the check with CallBudgetExceeded),
 *  at most `maxChecks` checks, no new check once the next one might not fit the calls left or after `softMs`,
 *  or once `softRows` rows were read (keeps CPU per request low on the Workers free plan), and no Workday call after
 *  `deadlineMs` (DeadlineExceeded; with the 25 s call timeout this stays inside a 60 s function limit). */
export const BATCH = { calls: 45, maxChecks: 15, softMs: 20_000, deadlineMs: 30_000, softRows: 1_500 };
/** Per session and window: runs started (plan calls), POSTs to run and score, and checks run (runs x runnable checks). */
export const RUN_LIMIT = { runs: 4, requests: 40, windowMs: 10 * 60_000 };
export const RUN_TTL_S = 600;
const BODY_MAX = 200_000, PAGE = 200;
export { parseHistory, parseStatuses, parseParameters };
/** Optional catalogue fields passed through to the page with each check (the insight text: why a check matters, who it hits, what to do). */
const CHECK_TEXT = ['domain', 'why_it_matters', 'business_risk', 'affected', 'next_step', 'source', 'impact_area'];

export const loadPacks = () => PACKS;
export const loadCatalogue = () => CATALOGUE;

/** Upper bound on the Workday calls one check makes (runner.mjs reads pages of 200 rows up to max_rows, plus the join). */
export function maxCalls(chk) {
  const pages = (n) => Math.max(1, Math.ceil((Number.isFinite(n) ? n : MAX_ROWS) / PAGE));
  if (chk.failing) return 1 + (chk.population ? 1 : 0);
  const rows = chk.max_rows ?? MAX_ROWS;
  return pages(rows) + (chk.join ? pages(chk.join.max_rows ?? rows) : 0);
}

const plans = new WeakMap();
/** Runnable checks in run order (packs in order, checks in pack order); a repeated id keeps its first pack. */
export function planOf(packs) {
  let p = plans.get(packs);
  if (!p) {
    const byId = new Map();
    for (const pk of packs) for (const c of pk.checks) if (!byId.has(c.id)) byId.set(c.id, { pack: pk, chk: c });
    p = { byId, ids: [...byId.keys()] };
    plans.set(packs, p);
  }
  return p;
}

// per-session limiter (in memory, per instance; sessions are stateless sealed cookies)
const windows = new Map();
function limitWindow(sid, now = Date.now()) {
  for (const [k, v] of windows) if (now - v.start >= RUN_LIMIT.windowMs) windows.delete(k);
  let w = windows.get(sid);
  if (!w) { w = { start: now, runs: 0, requests: 0, checks: 0 }; windows.set(sid, w); }
  return w;
}
export function _resetRunLimit() { windows.clear(); }

const json = (status, obj, extra = {}) => ({ status, headers: { ...SECURITY_HEADERS, 'Content-Type': 'application/json', ...extra }, body: JSON.stringify(obj) });

/** runner `call` backed by the live read tools; returns {total, rows, next_cursor} with rows = untrusted_record. */
export function tenantCall(ctx, state) {
  return async (tool, args) => {
    if (!READ_TOOLS.has(tool)) throw pyErr('RefusedTool', `${tool} is not an allowed read tool`);
    if (state.expired) throw pyErr('SignInExpired', 'sign-in expired');
    if (Date.now() > state.deadline) throw pyErr('DeadlineExceeded', 'batch took too long');
    if (state.calls >= state.budget) throw pyErr('CallBudgetExceeded', 'too many calls in one request');
    state.calls++;
    const a = { ...args };
    const lim = Number.isInteger(a.limit) ? Math.min(Math.max(a.limit, 1), 200) : 50;
    delete a.limit;
    if (tool === 'tenant_soap_get') a.count = Math.min(lim, 100); else a.limit = lim;
    let env;
    try { env = await healthReadTool(tool, a, ctx); }
    catch (e) {
      if (isTenantError(e)) { if (e.status === 401) state.expired = true; throw pyErr('SignInExpired', 'Workday refused the sign-in'); }
      if (isToolError(e)) { if (/401 Unauthorized/.test(e.message)) state.unauthorized++; throw pyErr('ToolError', e.message); }
      throw e;
    }
    state.answered++;
    state.rows = (state.rows || 0) + env.rows.length;
    const rows = env.rows.map((r) => (r.untrusted_record && typeof r.untrusted_record === 'object' ? r.untrusted_record : {}));
    let total = env.total;
    if (typeof total !== 'number') {
      if (env.next_cursor) throw pyErr('UnknownTotal', 'Workday did not give a total');
      total = (env.offset || 0) + env.returned;
    }
    return { total, rows, next_cursor: env.next_cursor };
  };
}

const isObj = (v) => !!v && typeof v === 'object' && !Array.isArray(v);

/** Start a run: the runnable check ids in order, the run date and a sealed run token bound to this session. */
export function planRun(session, cfg, { packs = PACKS, now = new Date() } = {}) {
  const asOf = now.toISOString().slice(0, 10);
  const runId = `${asOf}-${randomBytes(4).toString('hex')}`;
  const run = seal(cfg, 'hrun', { sid: session.sid, as_of: asOf, run_id: runId, at: now.toISOString() }, RUN_TTL_S, now.getTime());
  const { ids } = planOf(packs);
  return { run, run_id: runId, as_of: asOf, checks: ids, packs: packs.map((p) => ({ pack: p.pack, title: p.title || p.pack, checks: p.checks.map((c) => c.id) })),
    budget: { calls_per_request: BATCH.calls, checks_per_request: BATCH.maxChecks }, expires_in: RUN_TTL_S };
}

/** Run the given checks in order until the next one might not fit this request; the rest come back in `remaining`. */
export async function runBatch(session, cfg, run, ids, { packs = PACKS, catalogue = CATALOGUE, maxChecks = BATCH.maxChecks, settings = null } = {}) {
  const state = { deadline: Date.now() + BATCH.deadlineMs, budget: BATCH.calls, calls: 0, rows: 0, expired: false, unauthorized: 0, answered: 0 };
  const call = tenantCall({ cfg, wdAccess: session.wa, session: session.sid }, state);
  const { byId } = planOf(packs);
  const titles = new Map(catalogue.checks.map((c) => [c.id, c.title]));
  const t0 = Date.now(), results = {};
  let i = 0;
  for (; i < ids.length; i++) {
    const { pack, chk } = byId.get(ids[i]);
    if (i > 0 && (i >= maxChecks || state.calls + maxCalls(chk) > state.budget || state.rows >= BATCH.softRows || Date.now() - t0 > BATCH.softMs)) break;
    const { id, ...rest } = await runCheck(chk, call, run.as_of, settings); // a check over the budget ends as error, never a crash
    if (state.expired) return { expired: true };
    results[id] = { ...rest, pack: pack.pack, title: chk.title || titles.get(id) || id };
  }
  return { run_id: run.run_id, as_of: run.as_of, results, remaining: ids.slice(i), calls: state.calls, answered: state.answered, unauthorized_calls: state.unauthorized };
}

/** Score the statuses of a finished run. Same scoring as one-request runs: against the checks a pack can run. */
export function scoreRun(run, results, history, { packs = PACKS, catalogue = CATALOGUE, parameters = null } = {}) {
  const meta = { run_id: run.run_id, extracted_at: run.at, as_of: run.as_of, scoring_version: SCORING_VERSION, catalogue_version: catalogue.catalogue_version,
    parameter_set: parameters, packs: packs.map((p) => ({ pack: p.pack, title: p.title || p.pack, checks: p.checks.length })) };
  const snapshot = { ...meta, results };
  // Coverage measures how much of what we can run actually ran; how much of the full catalogue is runnable is
  // reported separately (catalogue_reach).
  const runnable = planOf(packs).byId;
  const scoredChecks = catalogue.checks.filter((c) => runnable.has(c.id));
  const scoredCatalogue = { catalogue_version: catalogue.catalogue_version, checks: scoredChecks };
  const scored = score(scoredCatalogue, snapshot, history);
  // Top-severity checks no pack can run yet are outside the score and its 'not tested' cap: name them so nobody
  // reads the score as covering them.
  scored.catalogue_reach = { runnable: scoredChecks.length, total: catalogue.checks.length,
    top_severity_not_runnable: catalogue.checks.filter((c) => c.severity === DEFAULT_CONFIG.caps.severity && !runnable.has(c.id)).map((c) => c.id) };
  const prev = history[history.length - 1];
  // History is re-scored here under today's catalogue and scoring version, so only the parameter set can differ.
  const refused = "The previous run used a different parameter set (materiality or currency). Restate it under this run's parameter set to compare.";
  const moved = !history.length ? null
    : !sameParameterSet(prev.parameter_set, parameters) ? { refused: 'parameter_set', from: null, to: scored.score, delta: null, uncapped_delta: null, moves: [], notes: [refused] }
    : explain(scoredCatalogue, prev, snapshot, history.slice(0, -1));
  // Trend for the chart: every snapshot the browser kept, scored under today's catalogue and scoring version, so a
  // changed catalogue never shows up as a fall in health (SCORE.md). A point whose own versions differ is `restated`.
  const sim = simModel(DEFAULT_CONFIG, scoredChecks);
  const trend = [...trendOf(history, sim, meta.catalogue_version, parameters),
    pointOf(meta.catalogue_version, parameters)(snapshot, { ...scored, pillars: Object.fromEntries(Object.entries(scored.pillars).map(([k, v]) => [k, v.score])) })];
  // What the page shows next to a result: catalogue text (definitions, never tenant data) and, for runnable checks,
  // the threshold rule of the pack. Queries stay on the server.
  const checks = Object.fromEntries(catalogue.checks.map((c) => {
    const o = { title: c.title, pillar: c.pillar, severity: c.severity, fix_hint: c.fix_hint || null };
    const r = runnable.get(c.id)?.chk;
    if (!r) return [c.id, o]; // not runnable: never shown with a result, so its text stays out of the answer
    for (const k of CHECK_TEXT) if (c[k] !== undefined && c[k] !== null && c[k] !== '') o[k] = c[k];
    o.rule = { metric: r.metric ?? null, green_max: r.green_max ?? null, amber_max: r.amber_max ?? null };
    return [c.id, o];
  }));
  return { meta, score: scored, moved, trend, checks, sim };
}

/** One trend point from a snapshot and its score. `restated`: taken under another catalogue, scoring version or parameter set. */
const pointOf = (catalogueVersion, parameters) => (snap, sc) => ({ run_id: snap.run_id ?? null, extracted_at: snap.extracted_at ?? null, score: sc.score, uncapped: sc.uncapped, cap: sc.cap, coverage: sc.coverage, band: sc.band,
  pillars: sc.pillars,
  restated: (!!snap.catalogue_version && snap.catalogue_version !== catalogueVersion) || (!!snap.scoring_version && snap.scoring_version !== SCORING_VERSION) || !sameParameterSet(snap.parameter_set, parameters) });

/** Trend points of a history (oldest first), each snapshot scored under today's catalogue and scoring version with
 *  the snapshots before it as its history. Scored with simScore() (whatif.mjs): the same numbers as score(), which
 *  mcp/test/health.test.js checks point by point, at a small fraction of its CPU (score() also builds the framework
 *  table, the not-tested list and the rest for every snapshot), so a longer history fits a Worker's ~10 ms. */
export function trendOf(history, sim, catalogueVersion, parameters) {
  const point = pointOf(catalogueVersion, parameters), streak = {};
  return history.map((h) => {
    const statuses = {};
    for (const [id, r] of Object.entries(h.results)) statuses[id] = r.status;
    const sc = simScore(sim.config, sim.checks, statuses, streak);
    for (const c of sim.checks) streak[c[0]] = statuses[c[0]] === 'red' ? (streak[c[0]] || 0) + 1 : 0;
    return point(h, { ...sc, coverage: pyRound(sc.coverage, 3) });
  });
}

/** The trend of a history with no new run (after an import). Parameter sets are compared with the newest snapshot's. */
export function scoreHistory(history, { packs = PACKS, catalogue = CATALOGUE } = {}) {
  const runnable = planOf(packs).byId;
  const sim = simModel(DEFAULT_CONFIG, catalogue.checks.filter((c) => runnable.has(c.id)));
  return { trend: trendOf(history, sim, catalogue.catalogue_version, history.length ? history[history.length - 1].parameter_set : null), sim };
}

function readBody(req) {
  let body = req.body;
  if (typeof Buffer !== 'undefined' && Buffer.isBuffer(body)) body = body.toString('utf8');
  if (body instanceof Uint8Array) body = new TextDecoder().decode(body);
  if (body === undefined || body === null || body === '') return { body: {} };
  if (typeof body !== 'string') return isObj(body) ? { body } : { error: json(400, { error: 'bad_json' }) };
  if (body.length > BODY_MAX) return { error: json(413, { error: 'too_large' }) };
  try { body = JSON.parse(body); } catch { return { error: json(400, { error: 'bad_json' }) }; }
  return isObj(body) ? { body } : { error: json(400, { error: 'bad_json' }) };
}

// req: { method, route, query, body, headers, ip }; env: the configuration object (the Worker's env on
// Cloudflare, a plain object in tests). opts is for tests: {packs, catalogue, now}.
/** The tenant's own ids and names the packs refer to as {{tenant:<key>}} (TH-034): the HEALTH_TENANT_SETTINGS secret,
 *  a JSON object of key to value. Never in the repository; a check whose setting is missing is skipped. */
export function tenantSettings(env) {
  // HEALTH_TENANT_SETTINGS describe the Worker's own tenant, never a connection's (CONN-003).
  const raw = env?.LIVE_CONNECTION ? null : env?.HEALTH_TENANT_SETTINGS;
  if (!raw) return null;
  const obj = (x) => x && typeof x === 'object' && !Array.isArray(x);
  try { const v = JSON.parse(raw); const s = obj(v) ? (v.settings ?? v) : null; return obj(s) ? s : null; } catch { return null; }
}

export async function handleHealth(req, env, opts = {}) {
  const cfg = config(env || {});
  const { method, route } = req;
  const CLEAR_SESSION = clearSession(cfg);
  const messagePage = (st, t, m, h = {}) => page(st, t, m, h, cfg.prefix || '');
  if (!cfg.ok) return messagePage(503, 'Tenant health is not configured', cfg.problem?.startsWith('sealing_key') ? 'LIVE_SEALING_KEY is not set (or is unusable) on this server, so no sign-in can be issued.' : 'The Workday sign-in is not configured on this server yet.');
  if (rateLimited('health:' + (req.ip || 'unknown'))) return json(429, { error: 'rate_limited' }, { 'Retry-After': '60' });
  const session = readSession(cfg, req.headers);
  const hadCookie = readCookie(req.headers, SESSION_COOKIE) !== null;

  if (route === 'page') {
    if (method !== 'GET' && method !== 'HEAD') return json(405, { error: 'method_not_allowed' }, { Allow: 'GET' });
    if (!session) return startSignIn(cfg, hadCookie ? [CLEAR_SESSION] : []);
    const nonce = randomBytes(16).toString('base64');
    return { status: 200, headers: { ...SECURITY_HEADERS, 'Content-Type': 'text/html; charset=utf-8',
      'Content-Security-Policy': `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` },
      body: pageHtml(nonce, cfg.prefix || '') };
  }

  if (route === 'run' || route === 'score' || route === 'signout') {
    if (method !== 'POST') return json(405, { error: 'method_not_allowed' }, { Allow: 'POST' });
    const origin = req.headers?.origin;
    if (origin ? origin !== cfg.base : req.headers?.['sec-fetch-site'] !== 'same-origin') return json(403, { error: 'cross_origin' });
    if (route === 'signout') return messagePage(200, 'Signed out', 'You are signed out of Tenant health on this browser. Your browser still keeps your earlier snapshots; clear them on the page if you want.', { 'Set-Cookie': [CLEAR_SESSION] });
    if (!session) return json(401, { error: 'sign_in_required' }, hadCookie ? { 'Set-Cookie': [CLEAR_SESSION] } : {});
    if (String(req.headers?.['content-type'] || '').split(';')[0].trim().toLowerCase() !== 'application/json') return json(415, { error: 'json_required' });
    const { body, error } = readBody(req);
    if (error) return error;
    const packs = opts.packs || PACKS, catalogue = opts.catalogue || CATALOGUE, now = opts.now || new Date();
    const plan = planOf(packs);
    const w = limitWindow(session.sid, now.getTime());
    const limited = (what) => json(429, { error: 'rate_limited', error_description: `At most ${what} per ${RUN_LIMIT.windowMs / 60000} minutes.` }, { 'Retry-After': '120' });
    if (++w.requests > RUN_LIMIT.requests) return limited(`${RUN_LIMIT.requests} requests`);
    const isPlan = route === 'run' && body.checks === undefined;
    if (route === 'score' && body.import !== undefined) {
      const merged = importHistory(body.import, body.history ?? [], plan.byId);
      if (!merged) return json(400, { error: 'bad_import', error_description: 'import must be a snapshot {run_id, extracted_at, results: {check id: {status}}}, a list of them, or {snapshots: [...]}.' });
      return json(200, { history: merged.snapshots, imported: merged.imported, dropped: merged.dropped, local_dropped: merged.local_dropped, trimmed: merged.trimmed, ...scoreHistory(merged.snapshots, { packs, catalogue }) });
    }
    let run = null;
    if (!isPlan) {
      run = unseal(cfg, 'hrun', body.run, now.getTime());
      if (!run || run.sid !== session.sid) return json(409, { error: 'run_expired', error_description: `A run lasts at most ${RUN_TTL_S / 60} minutes. Start a new run.` });
    }

    if (route === 'score') {
      const results = parseStatuses(body.results, plan.byId, true);
      if (!results) return json(400, { error: 'bad_results', error_description: 'results must be {runnable check id: {status}}.' });
      const history = parseHistory(body.history);
      if (!history) return json(400, { error: 'bad_history', error_description: `history must be up to ${HISTORY_MAX} snapshots of {results: {check id: {status}}}.` });
      const parameters = parseParameters(body.parameters);
      if (parameters === undefined) return json(400, { error: 'bad_parameters', error_description: 'parameters must be {materiality: {overall, per_company}, currency, set_by, set_at}.' });
      return json(200, scoreRun(run, results, history, { packs, catalogue, parameters }));
    }

    if (isPlan) {
      if (++w.runs > RUN_LIMIT.runs) return limited(`${RUN_LIMIT.runs} runs`);
      return json(200, planRun(session, cfg, { packs, now }));
    }
    const ids = body.checks;
    if (!Array.isArray(ids) || !ids.length || ids.length > plan.ids.length || new Set(ids).size !== ids.length || !ids.every((id) => typeof id === 'string' && plan.byId.has(id)))
      return json(400, { error: 'bad_checks', error_description: 'checks must be distinct runnable check ids from the plan.' });
    const left = RUN_LIMIT.runs * plan.ids.length - w.checks;
    if (left <= 0) return limited(`${RUN_LIMIT.runs * plan.ids.length} checks`);
    const out = await runBatch(session, cfg, run, ids, { packs, catalogue, maxChecks: Math.min(BATCH.maxChecks, left), settings: tenantSettings(env) });
    if (out.expired) return json(401, { error: 'sign_in_required' }, { 'Set-Cookie': [CLEAR_SESSION] });
    w.checks += Object.keys(out.results).length;
    return json(200, out);
  }
  return json(404, { error: 'not_found' });
}
