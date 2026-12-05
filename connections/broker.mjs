// CONN-002: the read-only broker for GitHub Actions jobs. A job never receives a Workday token: it sends one read call
// here and the Worker makes that single Workday read itself, with the connection's sealed credentials.
//
//   POST /broker/v1/read   Authorization: Bearer <GitHub Actions OIDC token, audience workday-data-map-broker>
//                          {"connection": "c_...", "tenant": "<the run's tenant name>", "tool": "wql|rest|report|soap_get", "args": {...}}
//
// Read-only is enforced here, not intended: only the four read tools exist, their arguments pass the shared rules
// (tenant_access/rules.mjs via mcp/live.js), every URL is built from the connection's own services host, SOAP is a
// catalogue Get_ with an envelope built by the Worker, and no code path sends PUT, PATCH, DELETE or any other POST.
// Design agreed with the Security thread 2026-12-05 (connections/README.md, "Read broker for Actions jobs").
import { createHash } from 'node:crypto';
import { verifyGithubOidc, EVAL_REPOSITORY } from '../evals/proxy/eval_model.mjs';
import { config as liveConfig, healthReadTool, isToolError, isTenantError } from '../mcp/live.js';
import { connectionsConfig, isPersonToken, limited } from './server.mjs';
import { jobEligibility, BROKER_WORKFLOWS } from './eligibility.mjs';
import { openCreds, sealCreds, logPseudonym } from './seal.mjs';
import { tokenCall, WorkdayAuthError } from './workday.mjs';

export const BROKER_PATH = '/broker/v1/read';
export const BROKER_AUDIENCE = 'workday-data-map-broker';
export const BROKER_ENVIRONMENT = 'tenant-read';
export { BROKER_WORKFLOWS };
const EVENTS = new Set(['workflow_dispatch', 'schedule', 'workflow_run', 'push']);
export const TOOLS = Object.freeze({ wql: 'tenant_wql_query', rest: 'tenant_rest_get', report: 'tenant_run_report', soap_get: 'tenant_soap_get' });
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
  const tool = b && Object.hasOwn(TOOLS, b.tool) ? b.tool : null;
  if (!b || typeof b !== 'object' || !tool || !/^c_[a-f0-9]{12}$/.test(String(b.connection)) || !/^[A-Za-z0-9_]{1,64}$/.test(String(b.tenant))
    || !b.args || typeof b.args !== 'object' || Array.isArray(b.args)) return refuse(400, 'bad_request');
  const cfg = connectionsConfig(env);
  if (!cfg.keys?.current || !cfg.store) return refuse(503, 'not_configured');
  const run = { run: who.run, attempt: who.attempt, conn: b.connection, workflow: who.workflow, sha: who.sha, tenant: b.tenant };
  const log = (status, extra = {}) => console.log(JSON.stringify({ audit: 'broker', status, run_id: who.run, run_attempt: who.attempt, workflow: who.workflow, sha: who.sha,
    actor: who.actor ? logPseudonym(cfg.keys.current, 'github:' + who.actor) : null, conn: b.connection, tool, source: sourceOf(tool, b.args), ...extra }));
  const no = async (status, code) => { try { await cfg.store.brokerRefuse(run, code); } catch {} log('refused', { code }); return refuse(status, code); };

  let c; try { c = await cfg.store.get(b.connection); } catch { return refuse(503, 'registry_unavailable'); }
  if (c && c.tenant !== b.tenant) return no(403, 'tenant_mismatch'); // the run's own tenant pin (Security point 4)
  const secrets = c ? openCreds(cfg.keys, { id: c.id, method: c.method, tenant: c.tenant, ui_host: c.ui_host, services_host: c.services_host }, c.creds)?.secrets : null;
  const why = await refusal(cfg, cfg.store, c, who.workflow, secrets);
  if (why) return no(403, why);
  // SOAP: every element is a wd: child of the request root (the envelope and root are built by mcp/live.js).
  if (tool === 'soap_get' && /<\/?(?!wd:)[A-Za-z_]/.test(String(b.args.request_xml || ''))) return no(400, 'rule');
  const begun = await cfg.store.brokerBegin(run, RUN_CALL_CAP);
  if (!begun.ok) { log('refused', { code: begun.code }); return refuse(403, begun.code); }

  const t0 = Date.now();
  let access;
  try { access = await accessFor(cfg, cfg.store, c, secrets, now); }
  catch (e) { log('failed', { code: 'token' }); return refuse(502, e instanceof WorkdayAuthError ? 'workday_sign_in_failed' : 'workday_unreachable'); }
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
