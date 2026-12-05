// CONN-002: the read-only broker for GitHub Actions jobs. A job never receives a Workday token: it sends one read call
// here and the Worker makes that single Workday read itself, with the connection's sealed credentials.
//
//   POST /broker/v1/read   Authorization: Bearer <GitHub Actions OIDC token, audience workday-data-map-broker>
//                          {"connection": "c_...", "tenant": "<the run's tenant name>" | "pin": "tp_...", "tool": "...", "args": {...}}
//   tools: wql, rest, report, soap_get (the live server's read tools, rows as JSON) and, for bulk jobs (step 2),
//          wql_data, wql_meta, report_data (one GET each, Workday's body passed through, 5 MB per call, 500 MB per run).
//
// Read-only is enforced here, not intended: only these read tools exist, their arguments pass the shared rules
// (tenant_access/rules.mjs via mcp/live.js), every URL is built from the connection's own services host, SOAP is a
// catalogue Get_ with an envelope built by the Worker, and no code path sends PUT, PATCH, DELETE or any other POST.
// Design agreed with the Security thread 2026-12-05 (connections/README.md, "Read broker for Actions jobs").
import { createHash, timingSafeEqual } from 'node:crypto';
import { verifyGithubOidc, EVAL_REPOSITORY } from '../evals/proxy/eval_model.mjs';
import { config as liveConfig, healthReadTool, isToolError, isTenantError } from '../mcp/live.js';
import { connectionsConfig, isPersonToken, limited } from './server.mjs';
import { jobEligibility, BROKER_WORKFLOWS } from './eligibility.mjs';
import { openCreds, sealCreds, logPseudonym, tenantPin } from './seal.mjs';
import { checkRead, RuleError } from '../tenant_access/rules.mjs';
import { tokenCall, WorkdayAuthError } from './workday.mjs';

export const BROKER_PATH = '/broker/v1/read';
export const BROKER_AUDIENCE = 'workday-data-map-broker';
export const BROKER_ENVIRONMENT = 'tenant-read';
export { BROKER_WORKFLOWS };
const EVENTS = new Set(['workflow_dispatch', 'schedule', 'workflow_run', 'push']);
export const TOOLS = Object.freeze({ wql: 'tenant_wql_query', rest: 'tenant_rest_get', report: 'tenant_run_report', soap_get: 'tenant_soap_get' });
// Bulk pass-through reads for jobs such as capture (step 2): GET only, one Workday request per call, fixed path shapes
// on the connection's own host, Workday's JSON body passed through as text (not parsed, for the CPU limit) with the
// broker's own headers only. Each builder returns its one path (checked against its fixed shape) or throws RuleError.
const ID = /^[A-Za-z0-9_$~-]{1,100}$/; // one segment: no dots, slashes or %-escapes (Security, step 2)
const intIn = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
function onlyKeys(a, keys) { const extra = Object.keys(a).filter((k) => !keys.includes(k)); if (extra.length) throw new RuleError(`Unknown argument "${extra[0]}".`); }
const E = encodeURIComponent;
const SHAPES = [
  /^\/ccx\/api\/wql\/v1\/[A-Za-z0-9_]+\/data\?query=[^&#]+&limit=[0-9]+&offset=[0-9]+$/,
  /^\/ccx\/api\/wql\/v1\/[A-Za-z0-9_]+\/dataSources(\/(?:[A-Za-z0-9_~-]|%24)+(\/(fields|dataSourceFilters))?)?(\?[^#]*)?$/,
  /^\/ccx\/service\/customreport2\/[A-Za-z0-9_]+\/(?:[A-Za-z0-9_~-]|%24|%40)+\/(?:[A-Za-z0-9_~-]|%24)+\?([^#]*&)?format=json$/,
];
const shaped = (path) => { if (!SHAPES.some((r) => r.test(path))) throw new RuleError('shape'); return path; };
export const RAW = Object.freeze({
  wql_data(a, T) {
    onlyKeys(a, ['query', 'limit', 'offset']);
    checkRead('tenant_wql_query', { query: a.query }); // every page
    if (!intIn(a.limit, 1, 10000) || !intIn(a.offset ?? 0, 0, 100_000_000)) throw new RuleError('limit 1..10000, offset >= 0');
    return shaped(`/ccx/api/wql/v1/${E(T)}/data?` + new URLSearchParams({ query: a.query, limit: String(a.limit), offset: String(a.offset ?? 0) }));
  },
  wql_meta(a, T) {
    onlyKeys(a, ['id', 'part', 'alias', 'search', 'limit', 'offset']);
    if (a.id !== undefined && (typeof a.id !== 'string' || !ID.test(a.id))) throw new RuleError('id');
    if (a.part !== undefined && !['fields', 'dataSourceFilters'].includes(a.part)) throw new RuleError('part');
    if (a.part && a.id === undefined) throw new RuleError('part needs id');
    if (a.alias !== undefined && (typeof a.alias !== 'string' || !ID.test(a.alias))) throw new RuleError('alias');
    if (a.search !== undefined && (typeof a.search !== 'string' || a.search.length > 100)) throw new RuleError('search');
    if (a.limit !== undefined && !intIn(a.limit, 1, 100)) throw new RuleError('limit');
    if (a.offset !== undefined && !intIn(a.offset, 0, 1_000_000)) throw new RuleError('offset');
    const q = new URLSearchParams();
    if (a.alias !== undefined) q.set('alias', a.alias);
    if (a.search !== undefined) q.set('searchString', a.search);
    if (a.limit !== undefined) q.set('limit', String(a.limit));
    if (a.offset !== undefined) q.set('offset', String(a.offset));
    return shaped(`/ccx/api/wql/v1/${E(T)}/dataSources${a.id !== undefined ? '/' + E(a.id) : ''}${a.part ? '/' + a.part : ''}${q.size ? '?' + q : ''}`);
  },
  report_data(a, T, c) {
    onlyKeys(a, ['owner', 'report', 'params']);
    // The owner is the connection's report_owner setting: the job sends only the placeholder (or that same name).
    // No free-text owner from a job is used (Security, step 2).
    const ro = parse(c).report_owner;
    if (!ro || (a.owner !== '{{tenant:report_owner}}' && a.owner !== ro)) throw new RuleError('owner');
    checkRead('tenant_run_report', { owner: ro, report: a.report, ...(a.params !== undefined ? { params: a.params } : {}) });
    if (a.params && Object.keys(a.params).some((k) => k.toLowerCase() === 'format')) throw new RuleError('format');
    const q = new URLSearchParams({ ...(a.params || {}) }); q.set('format', 'json');
    return shaped(`/ccx/service/customreport2/${E(T)}/${E(ro)}/${E(a.report)}?${q}`);
  },
});
export const RAW_BYTES_MAX = 5 * 1024 * 1024; // per call
export const RUN_BYTES_CAP = 500 * 1024 * 1024; // per run attempt, recorded in broker_runs
let _rawFetch = (...x) => fetch(...x);
export function _setRawFetch(f) { _rawFetch = f || ((...x) => fetch(...x)); }
export const RUN_CALL_CAP = 3000;
export const BODY_MAX = 16_000;
const ACCESS_MAX_S = 600;
const HEADERS = { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', Pragma: 'no-cache', 'X-Content-Type-Options': 'nosniff' };

let _verify = (token, opts) => verifyGithubOidc(token, opts);
export function _setOidcVerifier(f) { _verify = f || ((token, opts) => verifyGithubOidc(token, opts)); }
let tokens = new Map(); // per isolate: connection id + sealed blob -> {access, exp}. Never keyed by the caller.
export function _resetBroker() { tokens = new Map(); }

const out = (status, body) => ({ status, headers: HEADERS, body: JSON.stringify(body) });
const refuse = (status, code) => out(status, { error: code }); // fixed codes only, never detail about a connection

function claimsOf(token) {
  try { return JSON.parse(Buffer.from(String(token).split('.')[1] || '', 'base64url').toString('utf8')); } catch { return null; }
}

/** Verify the caller: this repository, main, an allow-listed workflow (also as job_workflow_ref), tenant-read, a known event. */
export async function verifyCaller(token, now = Date.now()) {
  const pre = claimsOf(token);
  const wf = String(pre?.workflow_ref || '').match(/^[^@]*\/\.github\/workflows\/([A-Za-z0-9_.-]+)@refs\/heads\/main$/)?.[1];
  if (!wf || !BROKER_WORKFLOWS.includes(wf)) throw new Error('workflow');
  const claims = await _verify(token, { now, workflow: `.github/workflows/${wf}`, audience: BROKER_AUDIENCE });
  // A reusable workflow must not stand in: the job's own workflow is the same file on main (TB-014).
  if (claims.job_workflow_ref !== `${EVAL_REPOSITORY}/.github/workflows/${wf}@refs/heads/main`) throw new Error('job_workflow');
  if (claims.environment !== BROKER_ENVIRONMENT) throw new Error('environment');
  if (!EVENTS.has(claims.event_name)) throw new Error('event');
  if (!/^[0-9]{1,20}$/.test(String(claims.run_id)) || !/^[0-9]{1,4}$/.test(String(claims.run_attempt))) throw new Error('run');
  return { workflow: wf, run: String(claims.run_id), attempt: Number(claims.run_attempt), sha: String(claims.sha || '').slice(0, 40), actor: String(claims.actor_id || claims.actor || '') };
}

/** The run's pin matches the connection's (constant time), under the current or, during rotation, the old key. */
function pinMatches(keys, c, pin) {
  const got = Buffer.from(String(pin));
  return [keys.current, keys.old].filter(Boolean).some((k) => { const want = Buffer.from(tenantPin(k, c)); return want.length === got.length && timingSafeEqual(want, got); });
}

const parse = (c) => { try { const v = JSON.parse(c?.settings || '{}'); return v && typeof v === 'object' ? v : {}; } catch { return {}; } };

/** Why a connection may not serve this workflow, or null. The order is fixed so refusals say nothing beyond the code. */
export async function refusal(cfg, store, c, workflow, secrets, { skipEligibility = false } = {}) {
  if (!c) return 'not_eligible';
  if (c.method === 'oauth_code') return 'not_eligible'; // a person's sign-in is never a source of job reads, by design
  if (c.method !== 'refresh_token') return 'method_not_served'; // isu_password: step 2 (WS-Security / RaaS basic auth)
  if (!skipEligibility && !jobEligibility(c).eligible) return 'not_eligible'; // skipEligibility: tests only
  if (c.person_check !== 'not_worker') return 'not_eligible'; // 'person', 'inconclusive' and never checked are all refused
  if (!secrets?.refresh_token || await isPersonToken(cfg, store, c, secrets.refresh_token)) return 'not_eligible';
  const s = parse(c);
  if (!Array.isArray(s.jobs) || !s.jobs.includes(workflow)) return 'not_allowed_for_workflow';
  if (!s.client_id || !secrets.client_secret || s.worker_client) return 'not_eligible';
  return null;
}

/** An access token for the connection: cached per isolate and connection; a rotated refresh token is stored (CAS). */
async function accessFor(cfg, store, c, secrets, now) {
  const k = c.id + ':' + createHash('sha256').update(String(c.creds)).digest('base64url').slice(0, 16);
  const hit = tokens.get(k);
  if (hit && hit.exp > now + 30_000) return hit.access;
  const binding = { id: c.id, method: c.method, tenant: c.tenant, ui_host: c.ui_host, services_host: c.services_host };
  const t = await tokenCall(c, parse(c).client_id, secrets.client_secret, { grant_type: 'refresh_token', refresh_token: secrets.refresh_token });
  if (t.refresh && t.refresh !== secrets.refresh_token) {
    const blob = sealCreds(cfg.keys.current, binding, { ...secrets, refresh_token: t.refresh });
    if (!(await store.setCreds(c.id, binding, blob, c.status, 'broker', 'refresh_token_rotated', c.creds))) throw new WorkdayAuthError('changed_meanwhile');
  }
  if (tokens.size > 50) tokens.clear();
  tokens.set(k, { access: t.access, exp: now + Math.min(t.expires_in, ACCESS_MAX_S) * 1000 });
  return t.access;
}

/** Row count of a read result (the envelope's rows). */
const rowsOf = (r) => (Array.isArray(r?.rows) ? r.rows.length : 0);
/** The source a call reads, for the log: no argument values beyond the source's name. */
function sourceOf(tool, a) {
  if (tool === 'wql') return 'wql:' + (String(a.query || '').match(/\bfrom\s+([A-Za-z0-9_.~-]+)/i)?.[1] || '?');
  if (tool === 'rest') return `rest:${a.service}/${a.version}/${String(a.resource || '').split('/')[0]}`;
  if (tool === 'report') return `report:${a.owner}/${a.report}`;
  if (tool === 'wql_data') return 'wql:' + (String(a.query || '').match(/\bfrom\s+([A-Za-z0-9_.~-]+)/i)?.[1] || '?');
  if (tool === 'wql_meta') return `wql_meta:${a.part || (a.id !== undefined ? 'source' : 'list')}`;
  if (tool === 'report_data') return `report:${a.owner === '{{tenant:report_owner}}' ? 'owner' : a.owner}/${a.report}`;
  return `soap:${a.service}.${a.operation}`;
}

/** POST /broker/v1/read. env is the Worker env. */
export async function handleBroker(req, env, now = Date.now()) {
  if (req.method !== 'POST') return { status: 405, headers: { ...HEADERS, Allow: 'POST' }, body: JSON.stringify({ error: 'method_not_allowed' }) };
  if (limited('broker:' + (req.ip || 'unknown'), now)) return refuse(429, 'rate_limited');
  const auth = String(req.headers?.authorization || '');
  if (!auth.startsWith('Bearer ') || auth.length > 6000) return refuse(401, 'unauthorized');
  let who;
  try { who = await verifyCaller(auth.slice(7), now); } catch { return refuse(401, 'unauthorized'); }
  if (typeof req.body !== 'string' || req.body.length > BODY_MAX || !/^application\/json\b/i.test(String(req.headers?.['content-type'] || ''))) return refuse(400, 'bad_request');
  let b; try { b = JSON.parse(req.body); } catch { b = null; }
  const tool = b && (Object.hasOwn(TOOLS, b.tool) || Object.hasOwn(RAW, b.tool)) ? b.tool : null;
  // The run's tenant: its name, or the connection's keyed pin (so a public request file need not name the tenant).
  const pinned = b && (b.pin !== undefined ? typeof b.pin === 'string' && /^tp_[A-Za-z0-9_-]{22}$/.test(b.pin)
    : typeof b.tenant === 'string' && /^[A-Za-z0-9_]{1,64}$/.test(b.tenant));
  if (!b || typeof b !== 'object' || !tool || !/^c_[a-f0-9]{12}$/.test(String(b.connection)) || !pinned
    || !b.args || typeof b.args !== 'object' || Array.isArray(b.args)) return refuse(400, 'bad_request');
  const cfg = connectionsConfig(env);
  if (!cfg.keys?.current || !cfg.store) return refuse(503, 'not_configured');
  const run = { run: who.run, attempt: who.attempt, conn: b.connection, workflow: who.workflow, sha: who.sha, tenant: b.tenant ?? null };
  const log = (status, extra = {}) => console.log(JSON.stringify({ audit: 'broker', status, run_id: who.run, run_attempt: who.attempt, workflow: who.workflow, sha: who.sha,
    actor: who.actor ? logPseudonym(cfg.keys.current, 'github:' + who.actor) : null, conn: b.connection, tool, source: sourceOf(tool, b.args), ...extra }));
  const no = async (status, code) => { try { await cfg.store.brokerRefuse(run, code); } catch {} log('refused', { code }); return refuse(status, code); };

  let c; try { c = await cfg.store.get(b.connection); } catch { return refuse(503, 'registry_unavailable'); }
  // The run's own tenant pin (Security point 4): the name, or the keyed pin over the connection's whole binding.
  if (c && (b.pin !== undefined ? !pinMatches(cfg.keys, c, b.pin) : c.tenant !== b.tenant)) return no(403, 'tenant_mismatch');
  const secrets = c ? openCreds(cfg.keys, { id: c.id, method: c.method, tenant: c.tenant, ui_host: c.ui_host, services_host: c.services_host }, c.creds)?.secrets : null;
  const why = await refusal(cfg, cfg.store, c, who.workflow, secrets);
  if (why) return no(403, why);
  // SOAP: every element is a wd: child of the request root (the envelope and root are built by mcp/live.js).
  if (tool === 'soap_get' && /<\/?(?!wd:)[A-Za-z_]/.test(String(b.args.request_xml || ''))) return no(400, 'rule');
  const begun = await cfg.store.brokerBegin(run, RUN_CALL_CAP, RUN_BYTES_CAP);
  if (!begun.ok) { log('refused', { code: begun.code }); return refuse(403, begun.code); }

  const t0 = Date.now();
  let rawUrl = null;
  if (RAW[tool]) {
    try { rawUrl = `https://${c.services_host}` + RAW[tool](b.args, c.tenant, c); }
    catch (e) { if (e instanceof RuleError) { try { await cfg.store.brokerRefuse(run, 'rule'); } catch {} log('refused', { code: 'rule' }); return refuse(400, 'rule'); } throw e; }
  }
  let access;
  try { access = await accessFor(cfg, cfg.store, c, secrets, now); }
  catch (e) { log('failed', { code: 'token' }); return refuse(502, e instanceof WorkdayAuthError ? 'workday_sign_in_failed' : 'workday_unreachable'); }
  if (rawUrl) {
    let r, text;
    try {
      r = await _rawFetch(rawUrl, { method: 'GET', redirect: 'manual', headers: { Authorization: `Bearer ${access}`, Accept: 'application/json' }, signal: AbortSignal.timeout(280_000) });
      if (!r.ok) { try { r.body?.cancel?.(); } catch {} log('failed', { code: 'workday_error', workday_status: r.status }); return out(502, { error: 'workday_error', workday_status: r.status }); } // never Workday's text
      if (Number(r.headers?.get?.('content-length') || 0) > RAW_BYTES_MAX) { try { r.body?.cancel?.(); } catch {} log('failed', { code: 'too_large' }); return refuse(502, 'too_large'); }
      text = await r.text();
    } catch { log('failed', { code: 'workday_unreachable' }); return refuse(502, 'workday_unreachable'); }
    if (text.length > RAW_BYTES_MAX) { log('failed', { code: 'too_large' }); return refuse(502, 'too_large'); }
    try { await cfg.store.brokerEnd(who.run, who.attempt, 0, text.length); } catch {}
    log('ok', { bytes: text.length, ms: Date.now() - t0 });
    return { status: 200, headers: HEADERS, body: text };
  }
  // The live server's read tools, configured for this connection's tenant and services host only.
  const lcfg = liveConfig({ ...env, WORKDAY_TENANT_URL: `https://${c.ui_host}/${c.tenant}`, WORKDAY_SERVICES_HOST: c.services_host,
    WORKDAY_CLIENT_ID: parse(c).client_id, WORKDAY_CLIENT_SECRET: secrets.client_secret, LIVE_CONNECTION: c.id });
  if (!lcfg.ok) return refuse(503, 'not_configured');
  let result;
  try { result = await healthReadTool(TOOLS[tool], b.args, { cfg: lcfg, wdAccess: access }); }
  catch (e) {
    if (isToolError(e) && /^Workday returned|^Workday answered/.test(e.message)) { log('failed', { code: 'workday_error' }); return refuse(502, 'workday_error'); }
    if (isToolError(e)) { try { await cfg.store.brokerRefuse(run, 'rule'); } catch {} log('refused', { code: 'rule' }); return refuse(400, 'rule'); }
    if (isTenantError(e)) { log('failed', { code: 'token' }); return refuse(502, 'workday_sign_in_failed'); }
    log('failed', { code: 'error' }); return refuse(502, 'workday_unreachable');
  }
  const rows = rowsOf(result);
  try { await cfg.store.brokerEnd(who.run, who.attempt, rows); } catch {}
  log('ok', { rows, ms: Date.now() - t0 });
  return out(200, result);
}
