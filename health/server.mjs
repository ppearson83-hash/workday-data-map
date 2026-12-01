// Private, signed-in Tenant health page (TH-014 / TH-012 first slice), served by api/health.js.
//   GET  /health          page (no valid session: 302 to Workday sign-in, see auth.mjs)
//   POST /health/run      runs every pack in health/packs/ (not example.json) with runner.mjs through the four
//                         read tools only, scores the snapshot with score.mjs against health/catalogue.json (trimmed, scrubbed copy of the catalogue),
//                         and returns {snapshot, score, moved, checks}. History comes from the browser in the body
//                         (statuses only) and is never stored here: the private store is TH-011.
//   POST /health/signout  clears the session cookie
import fs from 'node:fs';
import { randomBytes } from 'node:crypto';
import { config, healthReadTool, HEALTH_READ_TOOLS, isToolError, isTenantError } from '../mcp/live.js';
import { rateLimited } from '../mcp/server.js';
import { runPack } from './runner.mjs';
import { score, explain, VALID_STATUS, SCORING_VERSION } from './score.mjs';
import { pyErr } from './pycompat.mjs';
import { startSignIn, readSession, messagePage, SECURITY_HEADERS, CLEAR_SESSION, readCookie, SESSION_COOKIE } from './auth.mjs';
import { pageHtml } from './page.mjs';

/** Explicit allow-list: the only tools a pack may reach. Anything else is refused before any Workday request. */
export const READ_TOOLS = new Set(['tenant_wql_query', 'tenant_soap_get', 'tenant_rest_get', 'tenant_run_report']);
if (![...READ_TOOLS].every((t) => HEALTH_READ_TOOLS.includes(t))) throw new Error('health READ_TOOLS must be live read tools');
export const RUN_LIMIT = { runs: 4, windowMs: 10 * 60_000 };
const RUN_DEADLINE_MS = 50_000, MAX_CALLS = 400, HISTORY_MAX = 12;

const PACKS_DIR = new URL('./packs/', import.meta.url);
const CATALOGUE = new URL('./catalogue.json', import.meta.url);
export function loadPacks() {
  return fs.readdirSync(PACKS_DIR).filter((f) => f.endsWith('.json') && f !== 'example.json').sort()
    .map((f) => JSON.parse(fs.readFileSync(new URL(f, PACKS_DIR), 'utf8')));
}
export const loadCatalogue = () => JSON.parse(fs.readFileSync(CATALOGUE, 'utf8'));

// per-session run limiter (in memory, per instance; sessions are stateless sealed cookies)
const runs = new Map();
function runLimited(sid, now = Date.now()) {
  for (const [k, v] of runs) if (now - v.start >= RUN_LIMIT.windowMs) runs.delete(k);
  let w = runs.get(sid);
  if (!w) { w = { start: now, n: 0 }; runs.set(sid, w); }
  return ++w.n > RUN_LIMIT.runs;
}
export function _resetRunLimit() { runs.clear(); }

const json = (status, obj, extra = {}) => ({ status, headers: { ...SECURITY_HEADERS, 'Content-Type': 'application/json', ...extra }, body: JSON.stringify(obj) });

/** runner `call` backed by the live read tools; returns {total, rows, next_cursor} with rows = untrusted_record. */
export function tenantCall(ctx, state) {
  return async (tool, args) => {
    if (!READ_TOOLS.has(tool)) throw pyErr('RefusedTool', `${tool} is not an allowed read tool`);
    if (state.expired) throw pyErr('SignInExpired', 'sign-in expired');
    if (Date.now() > state.deadline) throw pyErr('DeadlineExceeded', 'run took too long');
    if (++state.calls > MAX_CALLS) throw pyErr('CallBudgetExceeded', 'too many calls in one run');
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
    const rows = env.rows.map((r) => (r.untrusted_record && typeof r.untrusted_record === 'object' ? r.untrusted_record : {}));
    let total = env.total;
    if (typeof total !== 'number') {
      if (env.next_cursor) throw pyErr('UnknownTotal', 'Workday did not give a total');
      total = (env.offset || 0) + env.returned;
    }
    return { total, rows, next_cursor: env.next_cursor };
  };
}

const ID_RE = /^[A-Z]{1,6}(-[A-Za-z0-9]{1,10}){1,4}$/;
/** History from the browser: [{run_id, extracted_at, results: {id: {status}}}], oldest first. Statuses only. */
export function parseHistory(h) {
  if (h === undefined || h === null) return [];
  if (!Array.isArray(h) || h.length > HISTORY_MAX) return null;
  const out = [];
  for (const s of h) {
    if (!s || typeof s !== 'object' || !s.results || typeof s.results !== 'object' || Array.isArray(s.results)) return null;
    const e = Object.entries(s.results);
    if (e.length > 500) return null;
    const results = {};
    for (const [id, r] of e) {
      if (!ID_RE.test(id) || !r || !VALID_STATUS.has(r.status)) return null;
      results[id] = { status: r.status };
    }
    const str = (v, n) => (typeof v === 'string' && v.length <= n ? v : null);
    out.push({ run_id: str(s.run_id, 64), extracted_at: str(s.extracted_at, 40), results });
  }
  return out;
}

export async function runHealth(session, cfg, { packs = loadPacks(), catalogue = loadCatalogue(), history = [], now = new Date() } = {}) {
  const state = { deadline: Date.now() + RUN_DEADLINE_MS, calls: 0, expired: false, unauthorized: 0, answered: 0 };
  const call = tenantCall({ cfg, wdAccess: session.wa, session: session.sid }, state);
  const asOf = now.toISOString().slice(0, 10);
  const ran = await Promise.all(packs.map((p) => runPack(p, call, asOf))); // packs in parallel, checks in order
  // Workday says 401 both for an expired sign-in and for a resource outside the client's scopes: if nothing at all
  // answered, treat it as an expired sign-in and send the person back through sign-in.
  if (state.expired || (state.unauthorized > 0 && state.answered === 0)) return { expired: true };
  const byId = new Map(catalogue.checks.map((c) => [c.id, c]));
  const results = {};
  for (const [i, r] of ran.entries()) {
    for (const res of r.results) {
      const { id, ...rest } = res;
      results[id] = { ...rest, pack: packs[i].pack, title: packs[i].checks.find((c) => c.id === id)?.title || byId.get(id)?.title || id };
    }
  }
  const snapshot = { run_id: `${asOf}-${randomBytes(4).toString('hex')}`, extracted_at: now.toISOString(), as_of: asOf,
    scoring_version: SCORING_VERSION, catalogue_version: catalogue.catalogue_version,
    packs: packs.map((p) => ({ pack: p.pack, title: p.title || p.pack, checks: p.checks.length })), results };
  // Score against the checks that have a runnable implementation in a pack, so coverage measures how much of what
  // we can run actually ran; how much of the full catalogue is runnable is reported separately (catalogue_reach).
  const runnable = new Set(packs.flatMap((p) => p.checks.map((c) => c.id)));
  const scoredChecks = catalogue.checks.filter((c) => runnable.has(c.id));
  const scored = score(scoredChecks, snapshot, history);
  scored.catalogue_reach = { runnable: scoredChecks.length, total: catalogue.checks.length };
  const moved = history.length ? explain(scoredChecks, history[history.length - 1], snapshot, history.slice(0, -1)) : null;
  const checks = Object.fromEntries(catalogue.checks.map((c) => [c.id, { title: c.title, pillar: c.pillar, severity: c.severity, fix_hint: c.fix_hint || null }]));
  return { snapshot, score: scored, moved, checks, calls: state.calls, unauthorized_calls: state.unauthorized };
}

// req: { method, route, query, body, headers, ip }
export async function handleHealth(req, env = process.env, opts = {}) {
  const cfg = config(env);
  const { method, route } = req;
  if (!cfg.ok) return messagePage(503, 'Tenant health is not configured', 'The Workday sign-in is not configured on this server yet.');
  if (rateLimited('health:' + (req.ip || 'unknown'))) return json(429, { error: 'rate_limited' }, { 'Retry-After': '60' });
  const session = readSession(cfg, req.headers);
  const hadCookie = readCookie(req.headers, SESSION_COOKIE) !== null;

  if (route === 'page') {
    if (method !== 'GET' && method !== 'HEAD') return json(405, { error: 'method_not_allowed' }, { Allow: 'GET' });
    if (!session) return startSignIn(cfg, hadCookie ? [CLEAR_SESSION] : []);
    const nonce = randomBytes(16).toString('base64');
    return { status: 200, headers: { ...SECURITY_HEADERS, 'Content-Type': 'text/html; charset=utf-8',
      'Content-Security-Policy': `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` },
      body: pageHtml(nonce) };
  }

  if (route === 'run' || route === 'signout') {
    if (method !== 'POST') return json(405, { error: 'method_not_allowed' }, { Allow: 'POST' });
    const origin = req.headers?.origin;
    if (origin ? origin !== cfg.base : req.headers?.['sec-fetch-site'] !== 'same-origin') return json(403, { error: 'cross_origin' });
    if (route === 'signout') return messagePage(200, 'Signed out', 'You are signed out of Tenant health on this browser. Your browser still keeps your earlier snapshots; clear them on the page if you want.', { 'Set-Cookie': [CLEAR_SESSION] });
    if (!session) return json(401, { error: 'sign_in_required' }, hadCookie ? { 'Set-Cookie': [CLEAR_SESSION] } : {});
    if (String(req.headers?.['content-type'] || '').split(';')[0].trim().toLowerCase() !== 'application/json') return json(415, { error: 'json_required' });
    let body = req.body;
    if (Buffer.isBuffer(body)) body = body.toString('utf8');
    if (typeof body === 'string') { if (body.length > 200_000) return json(413, { error: 'too_large' }); try { body = body ? JSON.parse(body) : {}; } catch { return json(400, { error: 'bad_json' }); } }
    const history = parseHistory(body?.history);
    if (!history) return json(400, { error: 'bad_history', error_description: `history must be up to ${HISTORY_MAX} snapshots of {results: {check id: {status}}}.` });
    if (runLimited(session.sid)) return json(429, { error: 'rate_limited', error_description: `At most ${RUN_LIMIT.runs} runs per ${RUN_LIMIT.windowMs / 60000} minutes.` }, { 'Retry-After': '120' });
    const out = await runHealth(session, cfg, { history, ...opts });
    if (out.expired) return json(401, { error: 'sign_in_required' }, { 'Set-Cookie': [CLEAR_SESSION] });
    return json(200, out);
  }
  return json(404, { error: 'not_found' });
}
