// Cloudflare Worker entry: serves the same routes as api/*.js on Vercel (see docs/HOSTING.md).
// Static files come from public/ (built by pipeline/publish.mjs, SEC-003) through the ASSETS binding;
// only the paths in wrangler.jsonc assets.run_worker_first reach this code.
//   /mcp                                  read-only map MCP (mcp/server.js)
//   /atlas/mcp, /live/mcp, /oauth/*,      Tenant Atlas connector (map first, history, live tenant) and its OAuth proxy
//   /.well-known/*                        (mcp/live.js, mcp/atlas.js); /live/mcp is the older name of the same server
//   /atlas/ingest                         signed daily history points from the timeline job (mcp/atlas.js, AI-040)
//   /api/nl2sql                           plain-English question -> one read-only SQL for the explorer (nl2sql/server.mjs)
//   /api/ledger-head                      the write ledger's latest hash, for the audit-anchor workflow on main (SEC-007)
//   /api/tb-ledger                        POST: a Tenant Build run's write records, from the tenant-build workflow on main (TB-014)
//   /health, /health/run|score|signout    private Tenant health page (health/server.mjs); its Workday sign-in
//                                         returns on /oauth/workday/callback and goes to health/auth.mjs
//   /broker/v1/read                       read-only broker for Actions jobs on main, GitHub OIDC (connections/broker.mjs)
//   /t/<connection>/...                    live tenant tools for a connection offered on /connections (connections/live.mjs)
//   /connections, /connections/*          owner-only Tenant connections page, GitHub sign-in or Cloudflare Access (connections/server.mjs);
//                                         its Authorise sign-in also returns on /oauth/workday/callback
// Secrets and tenant settings are Worker secrets/variables (env), never in the repo.
import mapGz from '../mcp/data/map.json.gz';
import { callTool, handleHttp, loadMapFromGzip, clientKey, sharedLimited } from '../mcp/server.js';
import { handleLive, config } from '../mcp/live.js';
import { handleHealth } from '../health/server.mjs';
import { handleNl2Sql } from '../nl2sql/server.mjs';
import { handleEvalModel, verifyGithubOidc, BODY_MAX as EVAL_BODY_MAX } from '../evals/proxy/eval_model.mjs';
import { isHealthState, healthCallback } from '../health/auth.mjs';
import { DurableObject } from 'cloudflare:workers';
import { LedgerCore, handleLedgerHead, ANCHOR_AUDIENCE, ANCHOR_WORKFLOW, handleTbLedger, tbClaimsOk, TB_LEDGER_AUDIENCE, TB_LEDGER_WORKFLOW } from '../mcp/ledger.js';
import { SessionCore } from '../mcp/sessions.js';
import { HistoryCore, handleIngest } from '../mcp/atlas.js';
import { ConnectionsCore } from '../connections/store.mjs';
import { BudgetCore, budgetFrom } from '../nl2sql/budget.mjs';
import { handleConnections, connectionsConfig, isConnectionsState, connectionsCallback } from '../connections/server.mjs';
import { splitConnectionPath, stateConnection, connectionEnv } from '../connections/live.mjs';
import { handleBroker, BROKER_PATH, BODY_MAX as BROKER_BODY_MAX } from '../connections/broker.mjs';
import { dispatchDue } from '../.github/cron/dispatch.mjs';

// Durable Object behind the WRITE_LEDGER binding (SEC-025): the append-only store of live tenant write records.
// Its only methods are append, appendMany (TB-014), find, verify and head (mcp/ledger.js); nothing here can change or delete a record, and the
// SQLite triggers refuse UPDATE and DELETE too. One object per tenant (idFromName('tenant:<name>')). It lives in this
// file because the publish boundary allows one file in worker/.
export class WriteLedger extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    const sql = ctx.storage.sql;
    this.core = new LedgerCore((q, ...args) => sql.exec(q, ...args).toArray());
  }
  async append(record) { return this.core.append(record); }
  async appendMany(records, opts) { return this.core.appendMany(records, opts); }
  async find(filter) { return this.core.find(filter); }
  async verify() { return this.core.verify(); }
  async head() { return this.core.head(); }
}

// Durable Object behind the AI_BUDGET binding (AI-044): one object for the Worker (idFromName('allowance')) that
// shares the Workers AI free daily allowance between /api/nl2sql and /api/eval-model (nl2sql/budget.mjs). Counts
// per UTC day and caller only: no question text, no caller identity.
export class AiBudget extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    const sql = ctx.storage.sql;
    this.core = new BudgetCore((q, ...args) => sql.exec(q, ...args).toArray());
  }
  async take(caller, share, maxNeurons, now, opts) { return this.core.take(caller, share, maxNeurons, now, opts); }
  async settle(caller, day, maxNeurons, actual, tag) { return this.core.settle(caller, day, maxNeurons, actual, tag); }
  async usage(now) { return this.core.usage(now); }
}

// Durable Object behind the LIVE_SESSIONS binding (SEC-026): the registry of live endpoint sign-ins, one row per
// session (mcp/sessions.js), so one session can be ended without touching the others. One object per tenant
// (idFromName('tenant:<name>')). Durable Object storage is strongly consistent: a session ended here is refused by the
// next request. It holds session ids, account pseudonyms, scope and times, never a token.
export class LiveSessions extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.core = new SessionCore(ctx.storage);
  }
  async open(row) { return this.core.open(row); }
  async get(sid) { return this.core.get(sid); }
  async check(sid) { return this.core.check(sid); }
  async revoke(sid, by) { return this.core.revoke(sid, by); }
  async list(filter) { return this.core.list(filter); }
}

// Durable Object behind the ATLAS_HISTORY binding (AI-040): Tenant Atlas history, counts per source per day from the
// daily read-only snapshot (mcp/atlas.js). One object per tenant (idFromName('tenant:<name>')). Points only, no records.
export class AtlasHistory extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    const sql = ctx.storage.sql;
    this.core = new HistoryCore((q, ...args) => sql.exec(q, ...args).toArray());
  }
  async ingest(p) { return this.core.ingest(p); }
  async list(filter) { return this.core.list(filter); }
  async points(metric, since, limit) { return this.core.points(metric, since, limit); }
}

// Durable Object behind the TENANT_CONNECTIONS binding (CONN-001): the registry of Workday tenants this deployment can
// connect to (connections/store.mjs). One object, idFromName('registry'). Each row's secrets are one sealed blob
// (connections/seal.mjs) that this object cannot open; list() leaves the blob out.
export class TenantConnections extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    const sql = ctx.storage.sql;
    this.core = new ConnectionsCore((q, ...args) => sql.exec(q, ...args).toArray());
  }
  async list() { return this.core.list(); }
  async get(id) { return this.core.get(id); }
  async upsert(row, by) { return this.core.upsert(row, by); }
  async setCreds(id, binding, creds, status, by, action, expect) { return this.core.setCreds(id, binding, creds, status, by, action, expect); }
  async claimState(h, exp) { return this.core.claimState(h, exp); }
  async isClaimed(h) { return this.core.isClaimed(h); }
  async markPerson(id, by, hashes, action) { return this.core.markPerson(id, by, hashes, action); }
  async isPersonToken(hashes) { return this.core.isPersonToken(hashes); }
  // Every argument is passed on (step 2 added the byte cap and bytes): a wrapper that names them can drop one.
  async brokerBegin(...a) { return this.core.brokerBegin(...a); }
  async brokerEnd(...a) { return this.core.brokerEnd(...a); }
  async brokerRefuse(r, code) { return this.core.brokerRefuse(r, code); }
  async brokerRuns(conn, limit) { return this.core.brokerRuns(conn, limit); }
  async recordTest(id, status, note, by, person, expect) { return this.core.recordTest(id, status, note, by, person, expect); }
  async setDefault(id, by) { return this.core.setDefault(id, by); }
  async remove(id, by) { return this.core.remove(id, by); }
  async history(limit) { return this.core.history(limit); }
}

// Global scope counts against the 1 s startup limit, not the 10 ms per-request CPU limit: load the map and warm the
// search code here so the first find_object on a fresh isolate isn't paying for JIT compilation.
loadMapFromGzip(new Uint8Array(mapGz));
for (const q of ['worker', 'er', 'hire']) callTool('find_object', { query: q });

const BODY_MAX = 64_000, HEALTH_BODY_MAX = 200_000, TB_BODY_MAX = 200_000;
const HEALTH = { '/health': 'page', '/health/': 'page', '/health/run': 'run', '/health/score': 'score', '/health/signout': 'signout' };
const LIVE = { '/live/mcp': 'mcp', '/atlas/mcp': 'mcp', '/oauth/register': 'register', '/oauth/authorize': 'authorize', '/oauth/workday/callback': 'callback', '/oauth/token': 'token', '/oauth/revoke': 'revoke' };
function liveRoute(p) {
  if (LIVE[p]) return LIVE[p];
  if (p.startsWith('/.well-known/oauth-authorization-server') || p === '/.well-known/openid-configuration') return 'as-metadata';
  if (p.startsWith('/.well-known/oauth-protected-resource')) return 'pr-metadata';
  return '';
}

// Read at most BODY_MAX + 1 bytes, like the Vercel entries: never buffer a large body (free plan isolates have 128 MB).
async function readBody(request, max = BODY_MAX) {
  if (request.method !== 'POST') return undefined;
  const tooBig = 'x'.repeat(max + 1); // oversize -> 413 in the handlers
  if (Number(request.headers.get('content-length') || 0) > max) return tooBig;
  if (!request.body) return '';
  const reader = request.body.getReader();
  const parts = []; let n = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    n += value.length;
    if (n > max) { reader.cancel().catch(() => {}); return tooBig; }
    parts.push(value);
  }
  const buf = new Uint8Array(n); let o = 0;
  for (const x of parts) { buf.set(x, o); o += x.length; }
  return new TextDecoder().decode(buf);
}

function send(out, method) {
  const h = new Headers();
  for (const [k, v] of Object.entries(out.headers || {})) {
    if (Array.isArray(v)) for (const x of v) h.append(k, x); else h.set(k, v);
  }
  const noBody = method === 'HEAD' || [204, 304].includes(out.status) || (out.status >= 300 && out.status < 400 && !out.body);
  return new Response(noBody ? null : out.body, { status: out.status, headers: h });
}

const notFound = { status: 404, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: '{"error":"not_found"}' };
const serverError = { status: 500, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: '{"error":"server_error"}' };

export default {
  // CI-002: GitHub never fires `schedule` here, so the Worker's cron (wrangler.jsonc triggers) starts the scheduled
  // workflows with workflow_dispatch (.github/cron/dispatch.mjs). No token, no calls.
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(dispatchDue(env, controller.scheduledTime).catch((e) => console.log(JSON.stringify({ cron: 'error', message: String(e && e.message) }))));
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    const p = url.pathname;
    // CF-Connecting-IP is set by Cloudflare from the connecting address; X-Forwarded-For is never read (SEC-017).
    const ip = clientKey(request.headers, 'cloudflare');
    try {
      if (p === '/mcp' || p === '/api/mcp') {
        const body = await readBody(request);
        const limited = request.method === 'POST' && await sharedLimited(env, ip);
        // AI-019: MCP_MISS_LOG=on adds the normalised query, outcome and paging offset to the line (off until the owner decides).
        const out = handleHttp({ method: request.method, body, ip, limited, missLog: env.MCP_MISS_LOG === 'on' });
        console.log(JSON.stringify(out.log)); // per-tool counts; no address or arguments; the normalised query only when the miss log is on (mcp/README.md)
        return send(out, request.method);
      }
      if (p === '/api/nl2sql') {
        // AI-032: its own limits (NL2SQL_RATE_*), tighter than /mcp because each call runs a model
        let limited = false;
        if (request.method === 'POST') try {
          if (env.NL2SQL_RATE_CLIENT && !(await env.NL2SQL_RATE_CLIENT.limit({ key: ip })).success) limited = true;
          else if (env.NL2SQL_RATE_ALL && !(await env.NL2SQL_RATE_ALL.limit({ key: 'all' })).success) limited = true;
        } catch { /* binding missing: the model provider's own limits still apply */ }
        const out = await handleNl2Sql({ method: request.method, body: await readBody(request, 4_000), limited }, env);
        if (out.log) console.log(JSON.stringify(out.log)); // provider, outcome, ms; no question, SQL or address
        return send(out, request.method);
      }
      if (p === '/api/ai-budget' && (request.method === 'GET' || request.method === 'HEAD')) {
        // AI-043: today's use of the free Workers AI allowance by caller and by what started the call. Counts only:
        // no question, prompt or caller identity. Rate limited like /mcp, because each read is a Durable Object call
        // and the budget's own requests must not be crowded out.
        const head = { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
        if (await sharedLimited(env, ip)) return send({ status: 429, headers: head, body: JSON.stringify({ error: 'rate_limited' }) }, request.method);
        const b = budgetFrom(env);
        const body = b ? { ...(await b.usage()), shares: b.shares } : { error: 'not_configured' };
        return send({ status: b ? 200 : 501, headers: head, body: JSON.stringify(body) }, request.method);
      }
      if (p === BROKER_PATH) {
        // CONN-002: read-only broker for Actions jobs on main (GitHub OIDC); the Worker makes each Workday read itself.
        return send(await handleBroker({ method: request.method, body: await readBody(request, BROKER_BODY_MAX), headers: Object.fromEntries(request.headers), ip }, { ...env, PUBLIC_BASE_URL: env.PUBLIC_BASE_URL || url.origin }), request.method);
      }
      if (p === '/api/eval-model') {
        // AI-039: one eval turn on the free Workers AI model, for the evals workflow on main only (GitHub OIDC).
        let limited = false;
        if (request.method === 'POST') try {
          if (env.EVAL_RATE_ALL && !(await env.EVAL_RATE_ALL.limit({ key: 'all' })).success) limited = true;
        } catch { /* binding missing: the token check and the free allowance still apply */ }
        const out = await handleEvalModel({ method: request.method, body: await readBody(request, EVAL_BODY_MAX), headers: Object.fromEntries(request.headers), limited }, env);
        if (out.log) console.log(JSON.stringify(out.log)); // model, outcome, ms; no prompt, answer or token
        return send(out, request.method);
      }
      const cfgEnv = { ...env, PUBLIC_BASE_URL: env.PUBLIC_BASE_URL || url.origin };
      if (p === '/api/ledger-head') {
        // SEC-007: the head hash only, to the audit-anchor workflow on main (GitHub OIDC, no secret).
        const out = await handleLedgerHead({ method: request.method, headers: Object.fromEntries(request.headers) },
          { ledger: env.WRITE_LEDGER || null, tenant: config(cfgEnv).tenant },
          (t) => verifyGithubOidc(t, { workflow: ANCHOR_WORKFLOW, audience: ANCHOR_AUDIENCE }));
        console.log(JSON.stringify(out.log)); // outcome only; no token or hash
        return send(out, request.method);
      }
      if (p === '/api/tb-ledger') {
        // TB-014: a Tenant Build run's write records, from the tenant-build workflow on main only (GitHub OIDC, no secret).
        const out = await handleTbLedger({ method: request.method, headers: Object.fromEntries(request.headers), body: await readBody(request, TB_BODY_MAX) },
          { ledger: env.WRITE_LEDGER || null, tenant: config(cfgEnv).tenant, owner: String(env.TB_SERVICE_OWNER || 'Integration owner').slice(0, 60) },
          async (t) => tbClaimsOk(await verifyGithubOidc(t, { workflow: TB_LEDGER_WORKFLOW, audience: TB_LEDGER_AUDIENCE })));
        console.log(JSON.stringify(out.log)); // outcome only; no token, key or record
        return send(out, request.method);
      }
      const hroute = HEALTH[p];
      if (hroute) {
        const out = await handleHealth({ method: request.method, route: hroute, query: {}, body: await readBody(request, HEALTH_BODY_MAX), headers: Object.fromEntries(request.headers), ip }, cfgEnv);
        return send(out, request.method);
      }
      if (p === '/atlas/ingest') {
        const out = await handleIngest({ method: request.method, body: await readBody(request), headers: Object.fromEntries(request.headers) }, env);
        return send(out, request.method);
      }
      if (p === '/connections' || p === '/connections/' || p.startsWith('/connections/')) {
        const out = await handleConnections({ method: request.method, path: p, query: Object.fromEntries(url.searchParams), body: await readBody(request, 16_000), headers: Object.fromEntries(request.headers), ip }, cfgEnv);
        return send(out, request.method);
      }
      // CONN-003: the live tenant tools for a connection offered on /connections (connections/live.mjs).
      const split = splitConnectionPath(p);
      if (split) {
        const hroute = HEALTH[split.rest];
        const route = hroute ? '' : liveRoute(split.rest);
        const cenv = hroute || (route && route !== 'callback') ? await connectionEnv(cfgEnv, split.conn, ip) : null;
        if (!cenv) return send(notFound, request.method);
        if (hroute) return send(await handleHealth({ method: request.method, route: hroute, query: {}, body: await readBody(request, HEALTH_BODY_MAX), headers: Object.fromEntries(request.headers), ip }, cenv), request.method);
        const out = await handleLive({ method: request.method, route, path: split.rest, query: Object.fromEntries(url.searchParams), body: await readBody(request), headers: Object.fromEntries(request.headers), ip }, cenv);
        return send(out, request.method);
      }
      const route = liveRoute(p);
      if (route) {
        const query = Object.fromEntries(url.searchParams);
        const headers = Object.fromEntries(request.headers);
        const cfg = config(cfgEnv);
        const ccfg = route === 'callback' ? connectionsConfig(cfgEnv) : null;
        const sc = route === 'callback' ? stateConnection(query.state) : null;
        const scEnv = sc ? await connectionEnv(cfgEnv, sc.conn, ip) : null;
        if (sc && !scEnv) return send(notFound, request.method);
        const out = sc && isHealthState(config(scEnv), sc.state)
          ? await healthCallback({ query: { ...query, state: sc.state }, headers, ip }, config(scEnv))
          : sc
          ? await handleLive({ method: request.method, route, path: p, query: { ...query, state: sc.state }, body: undefined, headers, ip }, scEnv)
          : route === 'callback' && isConnectionsState(ccfg, query.state)
          ? await connectionsCallback({ query, headers, ip }, ccfg)
          : route === 'callback' && isHealthState(cfg, query.state)
          ? await healthCallback({ query, headers, ip }, cfg)
          : await handleLive({ method: request.method, route, path: p, query, body: await readBody(request), headers, ip }, cfgEnv);
        return send(out, request.method);
      }
    } catch (e) {
      console.error('worker handler error', p, e?.name); // never the message: it could quote tenant data
      return send(serverError, request.method);
    }
    if (p.startsWith('/api/') || p.startsWith('/live/') || p.startsWith('/atlas/') || p.startsWith('/oauth/') || p.startsWith('/.well-known/')) return send(notFound, request.method);
    return env.ASSETS.fetch(request);
  },
};
