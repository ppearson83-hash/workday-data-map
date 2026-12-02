// Tenant connections (CONN-001): choose which Workday tenants this deployment can reach and how each one signs in.
//   GET  /connections            the page (connections/page.mjs)
//   POST /connections/save       add or edit a connection; secrets typed here are sealed at once and never shown again
//   POST /connections/test       probe a connection with its stored secrets (connections/workday.mjs probe())
//   POST /connections/authorise  start the Workday OAuth sign-in for an 'oauth_code' connection
//   POST /connections/default    make a connection the default one
//   POST /connections/delete     delete a connection and its secrets
//   POST /connections/reseal     re-seal every stored blob under the current key (after a key rotation)
//   GET  /oauth/workday/callback Workday returns here; worker/index.js hands states sealed as 'cstate' to connectionsCallback()
// Every /connections request needs Cloudflare Access AND an email on CONNECTIONS_OWNERS (connections/access.mjs).
// Every POST also needs this site's Origin and a form token sealed for the signed-in owner. Nothing missing or
// unreadable is ever treated as allowed. No secret, token or Workday message text reaches a page, a URL or a log.
import { createHash, randomBytes, timingSafeEqual } from 'node:crypto';
import { seal, unseal } from '../mcp/live.js';
import { verifyAccess, TEAM_DOMAIN, AUD_TAG } from './access.mjs';
import { sealCreds, openCreds, logPseudonym } from './seal.mjs';
import { METHODS, KINDS } from './store.mjs';
import { HOST, TENANT, CALLBACK_PATH, sameDataCentre, authorizeUrl, tokenCall, pkcePair, probe, WorkdayAuthError } from './workday.mjs';
import { pageHtml, messagePage, MESSAGES } from './page.mjs';

export const SEALING_KEY_MIN = 32;
export const STATE_TTL = 600, FORM_TTL = 3600;
export const BIND_COOKIE = 'wdmap_cbind';
const BODY_MAX = 16_000;
const COOKIE_ATTRS = 'HttpOnly; Secure; SameSite=Lax';
const CLEAR_BIND = `${BIND_COOKIE}=; Path=/oauth/workday; Max-Age=0; ${COOKIE_ATTRS}`;
export const SECURITY_HEADERS = Object.freeze({ 'Cache-Control': 'no-store', Pragma: 'no-cache', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY' });
const CLIENT_ID = /^[A-Za-z0-9_.~-]{1,200}$/;
const USERNAME = /^[A-Za-z0-9_.@+-]{1,128}$/;
const LABEL = /^[\p{L}\p{N} _.,()&/-]{1,80}$/u;
const SECRET_MAX = 4096;
const OWNER_OF_RECORD = /^[\p{L}\p{N} _.,()&/'-]{2,80}$/u;
const GRANT_MAX = 400;

// Its own limiter, apart from the public /mcp's (whose global window anonymous traffic can fill): per key only,
// per isolate. RATE.requests a minute per owner and per address; the callback has its own key per address.
export const RATE = Object.freeze({ requests: 60, windowMs: 60_000 });
const hits = new Map();
export function limited(key, now = Date.now()) {
  let w = hits.get(key);
  if (!w || now - w.start >= RATE.windowMs) {
    if (!w && hits.size >= 5000) for (const [k, v] of hits) if (now - v.start >= RATE.windowMs) hits.delete(k);
    w = { start: now, n: 0 }; hits.set(key, w);
  }
  return ++w.n > RATE.requests;
}
export function _resetLimits() { hits.clear(); }

const s256 = (v) => createHash('sha256').update(v).digest('base64url');
const eq = (a, b) => { const x = Buffer.from(String(a)), y = Buffer.from(String(b)); return x.length === y.length && timingSafeEqual(x, y); };
const bindingOf = (c) => ({ id: c.id, method: c.method, tenant: c.tenant, ui_host: c.ui_host, services_host: c.services_host });
const clientSame = (a, b) => !!a.worker_client === !!b.worker_client && (a.client_id || '') === (b.client_id || '') && (a.username || '') === (b.username || '');
const parseSettings = (c) => { try { const v = JSON.parse(c?.settings || '{}'); return v && typeof v === 'object' ? v : {}; } catch { return {}; } };

export function connectionsConfig(env = {}) {
  // CONN-001: a sealing key of its own, so rotating the live MCP's LIVE_SEALING_KEY never touches stored credentials
  // (and the reverse). CONNECTIONS_SEALING_KEY_OLD is accepted for opening only, during a rotation (seal.mjs).
  const sealSecret = String(env.CONNECTIONS_SEALING_KEY || '');
  const oldSecret = String(env.CONNECTIONS_SEALING_KEY_OLD || '');
  const others = [env.LIVE_SEALING_KEY, env.WORKDAY_CLIENT_SECRET, env.AUDIT_PSEUDONYM_KEY].filter(Boolean).map(String);
  const sealOk = sealSecret.length >= SEALING_KEY_MIN && !others.includes(sealSecret) && sealSecret !== oldSecret;
  const team = String(env.ACCESS_TEAM_DOMAIN || '').trim().toLowerCase().replace(/^https:\/\//, '').replace(/\/+$/, '');
  const aud = String(env.ACCESS_AUD || '').trim().toLowerCase();
  const owners = new Set(String(env.CONNECTIONS_OWNERS || '').split(',').map((x) => x.trim().toLowerCase()).filter((x) => /^[^@\s]+@[^@\s]+$/.test(x)));
  const ns = env.TENANT_CONNECTIONS || null;
  const problems = [];
  if (!sealOk) problems.push('CONNECTIONS_SEALING_KEY');
  if (!TEAM_DOMAIN.test(team)) problems.push('ACCESS_TEAM_DOMAIN');
  if (!AUD_TAG.test(aud)) problems.push('ACCESS_AUD');
  if (!owners.size) problems.push('CONNECTIONS_OWNERS');
  if (!ns) problems.push('TENANT_CONNECTIONS');
  // The Worker's own API client (the live MCP's) may be used for a connection to the SAME tenant on the SAME hosts.
  const m = String(env.WORKDAY_TENANT_URL || '').replace(/\/+$/, '').match(/^https:\/\/([a-z0-9.-]+)\/([A-Za-z0-9_]+)$/);
  const svc = String(env.WORKDAY_SERVICES_HOST || '').replace(/^https:\/\//, '').replace(/\/+$/, '');
  const workerClient = m && env.WORKDAY_CLIENT_ID && env.WORKDAY_CLIENT_SECRET && HOST.test(svc)
    ? { ui_host: m[1], tenant: m[2], services_host: svc, client_id: env.WORKDAY_CLIENT_ID, client_secret: env.WORKDAY_CLIENT_SECRET } : null;
  return {
    ok: problems.length === 0, problems,
    sealKey: sealOk ? sealSecret : null, // also seals the sign-in state and form tokens (mcp/live.js seal(), own types)
    keys: { current: sealOk ? sealSecret : null, old: sealOk && oldSecret.length >= SEALING_KEY_MIN ? oldSecret : null },
    base: (env.PUBLIC_BASE_URL || 'https://workday-data-map.wdmap.workers.dev').replace(/\/+$/, ''),
    access: { team, aud, owners },
    store: ns && typeof ns.idFromName === 'function' ? ns.get(ns.idFromName('registry')) : ns,
    workerClient,
  };
}

function html(status, body, nonce, extra = {}, formHosts = []) {
  const forms = ["'self'", ...new Set(formHosts.map((h) => `https://${h}`))].join(' ');
  return { status, headers: { ...SECURITY_HEADERS, 'Content-Type': 'text/html; charset=utf-8',
    'Content-Security-Policy': `default-src 'none'; style-src 'nonce-${nonce}'; img-src data:; base-uri 'none'; form-action ${forms}; frame-ancestors 'none'`, ...extra }, body };
}
const page = (status, title, msg, extra) => { const n = randomBytes(16).toString('base64'); return html(status, messagePage(title, msg, n), n, extra); };
const back = (m, id) => ({ status: 303, headers: { ...SECURITY_HEADERS, Location: `/connections?m=${encodeURIComponent(m)}${id ? `&c=${encodeURIComponent(id)}` : ''}` }, body: '' });
const audit = (cfg, action, id, email, extra = {}) => console.log(JSON.stringify({ audit: 'tenant_connection', action, conn: id || null, by: email && cfg.keys?.current ? logPseudonym(cfg.keys.current, email) : null, ...extra }));
const clearBind = (r) => ({ ...r, headers: { ...r.headers, 'Set-Cookie': [CLEAR_BIND] } });

/** A connection's opened secrets ({} when none or unreadable). A blob still under the old key is re-sealed now. */
async function secretsOf(cfg, store, c, by) {
  const o = openCreds(cfg.keys, bindingOf(c), c.creds);
  if (!o) return {};
  if (o.stale) {
    const blob = sealCreds(cfg.keys.current, bindingOf(c), o.secrets);
    if (await store.setCreds(c.id, bindingOf(c), blob, c.status, by, 'resealed', c.creds)) c.creds = blob;
  }
  return o.secrets;
}

function parseForm(body, headers) {
  if (typeof body !== 'string' || body.length > BODY_MAX) return null;
  if (!/^application\/x-www-form-urlencoded\b/i.test(String(headers['content-type'] || ''))) return null;
  const out = {};
  for (const [k, v] of new URLSearchParams(body)) if (!(k in out)) out[k] = v;
  return out;
}

/** Where the client id and secret for an oauth_code or refresh_token connection come from. */
function clientFor(cfg, c, settings, secrets) {
  if (settings.worker_client) {
    const w = cfg.workerClient;
    if (!w || w.ui_host !== c.ui_host || w.tenant !== c.tenant || w.services_host !== c.services_host) return null;
    return { id: w.client_id, secret: w.client_secret };
  }
  return settings.client_id && secrets?.client_secret ? { id: settings.client_id, secret: secrets.client_secret } : null;
}

/**
 * May an unattended job (CONN-002) use this connection? Only a service-account kind (ISU or API Client for
 * Integrations), whose last test passed, that the owner attested is a service account, and where no test has found it
 * to be a person's token (backlog/decisions/CONN-001-connection-credentials.md). Anything unknown is "no".
 */
export function jobEligibility(c) {
  const s = typeof c?.settings === 'string' ? parseSettings(c) : c?.settings || {};
  if (METHODS[c?.method]?.use !== 'unattended') return { eligible: false, reason: 'Authorise tokens are for interactive use only' };
  if (s.person_detected) return { eligible: false, reason: 'a test found this token belongs to a person (workers/me answered)' };
  if (!s.service_account) return { eligible: false, reason: 'not attested as a service account' };
  if (c.status !== 'ready') return { eligible: false, reason: 'the last test did not pass' };
  return { eligible: true, reason: 'service account, last test passed' };
}

function statusAfterSave(c, settings, secrets, cfg) {
  if (c.method === 'isu_password') return settings.username && secrets.password ? 'untested' : 'needs_credentials';
  const client = clientFor(cfg, c, settings, secrets);
  if (!client) return 'needs_credentials';
  if (c.method === 'oauth_code') return secrets.refresh_token ? 'untested' : 'needs_authorise';
  return secrets.refresh_token ? 'untested' : 'needs_credentials';
}

/** Run the probe and store the result (and a rotated refresh token). */
async function runTest(cfg, store, c, email) {
  const settings = parseSettings(c), binding = bindingOf(c);
  const secrets = await secretsOf(cfg, store, c, email);
  let res;
  if (c.method === 'isu_password') {
    res = settings.username && secrets.password ? await probe(c, { username: settings.username, password: secrets.password }) : { ok: false, note: 'No user name or password stored.' };
  } else {
    const client = clientFor(cfg, c, settings, secrets);
    res = client ? await probe(c, { client_id: client.id, client_secret: client.secret, refresh_token: secrets.refresh_token }) : { ok: false, note: 'No API client is set up for this connection.' };
  }
  // Compare-and-swap on the blob we read: if another request rotated the token meanwhile, ours is not stored over it.
  if (res.refresh && !(await store.setCreds(c.id, binding, sealCreds(cfg.keys.current, binding, { ...secrets, refresh_token: res.refresh }), 'ready', email, 'refresh_token_rotated', c.creds))) {
    res = { ok: false, note: 'Another request changed this connection at the same time. Test again.' };
  }
  // Once a test shows the token is a person's, the connection is never job-eligible until its secrets change.
  if (res.person === true && !settings.person_detected) await store.setSettings(c.id, JSON.stringify({ ...settings, person_detected: true }), email, 'person_detected');
  const status = res.ok ? 'ready' : (c.method === 'oauth_code' && !secrets.refresh_token ? 'needs_authorise' : 'failing');
  await store.recordTest(c.id, status, res.note, email);
  audit(cfg, res.ok ? 'test_passed' : 'test_failed', c.id, email);
  return res.ok;
}

async function save(cfg, store, f, email) {
  const id = f.id ? String(f.id) : 'c_' + randomBytes(6).toString('hex');
  if (!/^c_[a-f0-9]{12}$/.test(id)) return back('bad_request');
  const ui = String(f.ui_host || '').trim().toLowerCase(), sv = String(f.services_host || '').trim().toLowerCase();
  const tenant = String(f.tenant || '').trim(), label = String(f.label || '').trim(), method = String(f.method || ''), kind = String(f.env_kind || '');
  if (!LABEL.test(label)) return back('bad_label', f.id);
  if (!HOST.test(ui) || !HOST.test(sv)) return back('bad_host', f.id);
  if (!sameDataCentre(ui, sv)) return back('bad_host_pair', f.id);
  if (!TENANT.test(tenant)) return back('bad_tenant', f.id);
  if (!METHODS[method]) return back('bad_method', f.id);
  if (!KINDS.includes(kind)) return back('bad_kind', f.id);
  const old = f.id ? await store.get(id) : null;
  if (f.id && !old) return back('not_found');
  const c = { id, label, env_kind: kind, ui_host: ui, services_host: sv, tenant, method };
  const binding = bindingOf(c);
  // Secrets stay only while the binding (method, tenant, hosts) is unchanged: stored secrets never follow a connection
  // to another host or tenant. A changed binding starts from empty, so they must be typed again.
  const same = old && ['method', 'tenant', 'ui_host', 'services_host'].every((k) => old[k] === binding[k]);
  const prev = same ? await secretsOf(cfg, store, old, email) : {};
  const prevSettings = same ? parseSettings(old) : {};
  const settings = {};
  const typed = {};
  for (const k of ['client_secret', 'refresh_token', 'password']) {
    const v = typeof f[k] === 'string' ? f[k].trim() : '';
    if (v.length > SECRET_MAX || /[\r\n]/.test(v)) return back('bad_secret', f.id);
    if (v) typed[k] = v;
  }
  // Unattended credentials (an ISU, an API Client for Integrations) need an accountable owner and their grant on
  // record (backlog/decisions/CONN-001-connection-credentials.md). They are shown on the page and kept in history.
  if (METHODS[method].use === 'unattended') {
    const owner = String(f.owner_of_record ?? prevSettings.owner_of_record ?? '').trim();
    const grant = String(f.grant ?? prevSettings.grant ?? '').trim().replace(/\s+/g, ' ');
    if (!OWNER_OF_RECORD.test(owner)) return back('needs_owner_of_record', f.id);
    if (grant.length < 3 || grant.length > GRANT_MAX || /[<>]/.test(grant)) return back('needs_grant', f.id);
    settings.owner_of_record = owner; settings.grant = grant;
    settings.service_account = f.service_account === 'on';
  }
  const secrets = { ...prev };
  if (method === 'isu_password') {
    const u = String(f.username || prevSettings.username || '').trim();
    if (u && !USERNAME.test(u)) return back('bad_username', f.id);
    if (u) settings.username = u;
    if (prevSettings.username && u !== prevSettings.username) delete secrets.password; // a password belongs to its user
    if (typed.password) secrets.password = typed.password;
    delete secrets.client_secret; delete secrets.refresh_token;
  } else {
    settings.worker_client = method === 'oauth_code' && f.worker_client === 'on'; // the site's client signs people in; never for unattended use
    if (settings.worker_client) {
      const w = cfg.workerClient;
      if (!w || w.ui_host !== ui || w.tenant !== tenant || w.services_host !== sv) return back('worker_client_mismatch', f.id);
    } else {
      const cid = String(f.client_id || prevSettings.client_id || '').trim();
      if (cid && !CLIENT_ID.test(cid)) return back('bad_client_id', f.id);
      if (cid) settings.client_id = cid;
    }
    // A client secret and a refresh token belong to one API client: a different client drops both.
    const clientKey = (x) => (x.worker_client ? 'worker' : x.client_id || '');
    if (same && clientKey(prevSettings) !== clientKey(settings)) { delete secrets.client_secret; delete secrets.refresh_token; }
    if (!settings.worker_client && typed.client_secret) secrets.client_secret = typed.client_secret;
    if (settings.worker_client) delete secrets.client_secret;
    if (method === 'refresh_token' && typed.refresh_token) secrets.refresh_token = typed.refresh_token;
    settings.pkce = method === 'oauth_code' && f.pkce === 'on';
    delete secrets.password;
  }
  // What a test found about whose token this is holds while the secrets are the same ones.
  if (prevSettings.person_detected && ['refresh_token', 'password'].every((k) => secrets[k] === prev[k]) && clientSame(prevSettings, settings)) settings.person_detected = true;
  const status = statusAfterSave(c, settings, secrets, cfg);
  const creds = Object.keys(secrets).length ? sealCreds(cfg.keys.current, binding, secrets) : null;
  const notes = [];
  if (old && !same) notes.push('binding changed: secrets cleared');
  if (settings.owner_of_record && (settings.owner_of_record !== prevSettings.owner_of_record || settings.grant !== prevSettings.grant)) notes.push(`owner of record: ${settings.owner_of_record}; grant: ${settings.grant}`.slice(0, 480));
  // Compare-and-swap on the blob this save started from, so it cannot put back a token a test rotated meanwhile.
  const saved = await store.upsert({ ...c, settings: JSON.stringify(settings), creds, status, note: notes.join('; ') || null, ...(old ? { expect: old.creds } : {}) }, email);
  if (!saved) return back('changed_meanwhile', id);
  audit(cfg, old ? 'updated' : 'added', id, email, old && !same ? { secrets_cleared: true } : {});
  if (status === 'untested') { const ok = await runTest(cfg, store, await store.get(id), email); return back(ok ? 'saved_tested' : 'saved_test_failed', id); }
  return back(status === 'needs_authorise' ? 'saved_authorise' : 'saved', id);
}

async function authorise(cfg, store, f, email) {
  const c = await store.get(String(f.id || ''));
  if (!c) return back('not_found');
  if (c.method !== 'oauth_code') return back('not_oauth', c.id);
  const settings = parseSettings(c);
  const secrets = await secretsOf(cfg, store, c, email);
  const client = clientFor(cfg, c, settings, secrets);
  if (!client) return back('needs_client', c.id);
  const nonce = randomBytes(18).toString('base64url');
  const pk = settings.pkce ? pkcePair() : null;
  const state = seal(cfg, 'cstate', { c: c.id, h: s256(JSON.stringify(bindingOf(c))), b: s256(nonce), e: email, ...(pk ? { v: pk.verifier } : {}) }, STATE_TTL);
  audit(cfg, 'authorise_started', c.id, email);
  return { status: 303, headers: { ...SECURITY_HEADERS, Location: authorizeUrl(c, client.id, cfg.base, state, pk?.challenge), 'Set-Cookie': [`${BIND_COOKIE}=${nonce}; Path=/oauth/workday; Max-Age=${STATE_TTL}; ${COOKIE_ATTRS}`] }, body: '' };
}

/** True when a Workday callback's state was sealed by /connections/authorise. */
export function isConnectionsState(cfg, state) {
  return !!(cfg?.sealKey && typeof state === 'string' && state && state.length < 4000 && unseal(cfg, 'cstate', state));
}

/**
 * GET /oauth/workday/callback for a connections sign-in. Stores the refresh token sealed; shows nothing of it.
 * Every answer clears the browser-binding cookie; a state is used once (claimed in the registry) and only while the
 * person who started it is still an owner.
 */
export async function connectionsCallback(req, cfg) {
  const q = req.query || {};
  if (!cfg.ok) { console.log(JSON.stringify({ audit: 'tenant_connection', action: 'not_configured', problems: cfg.problems })); return clearBind(page(503, 'Not available', 'Tenant connections are not available on this deployment.')); }
  if (limited('cb:' + (req.ip || 'unknown'))) return clearBind(page(429, 'Too many requests', 'Wait a minute and try again.', { 'Retry-After': '60' }));
  const st = unseal(cfg, 'cstate', q.state);
  if (!st) return clearBind(page(400, 'Sign-in expired', 'This sign-in link expired or was changed. Start again from Connections.'));
  const nonce = (String(req.headers?.cookie || '').split(';').map((p) => p.trim()).find((p) => p.startsWith(BIND_COOKIE + '=')) || '').slice(BIND_COOKIE.length + 1);
  if (!nonce || !eq(s256(nonce), st.b)) return clearBind(page(400, 'Start from this browser', 'This sign-in was not started in this browser. Start again from Connections.'));
  if (!cfg.access.owners.has(st.e)) { audit(cfg, 'authorise_refused', st.c, null, { reason: 'not_an_owner' }); return clearBind(page(403, 'Not allowed', 'Only the deployment\'s owners can authorise a connection.')); }
  if (!(await cfg.store.claimState(s256(String(q.state)), st.exp))) return clearBind(page(400, 'Sign-in already used', 'This sign-in was already used. Start again from Connections.'));
  if (q.error || !q.code) { audit(cfg, 'authorise_failed', st.c, st.e, { reason: 'workday_error' }); return clearBind(back('authorise_refused', st.c)); }
  const c = await cfg.store.get(st.c);
  if (!c || c.method !== 'oauth_code' || s256(JSON.stringify(bindingOf(c))) !== st.h) return clearBind(back('changed_during_sign_in', st.c));
  const binding = bindingOf(c), settings = parseSettings(c);
  const secrets = await secretsOf(cfg, cfg.store, c, st.e);
  const client = clientFor(cfg, c, settings, secrets);
  if (!client) return clearBind(back('needs_client', c.id));
  let t;
  try {
    const params = { grant_type: 'authorization_code', code: String(q.code).slice(0, 2000), redirect_uri: cfg.base + CALLBACK_PATH };
    if (st.v) params.code_verifier = st.v;
    t = await tokenCall(c, client.id, client.secret, params);
  } catch (e) {
    audit(cfg, 'authorise_failed', c.id, st.e, { reason: e instanceof WorkdayAuthError ? e.code : 'error' });
    return clearBind(back('authorise_token_failed', c.id));
  }
  if (!t.refresh) { audit(cfg, 'authorise_failed', c.id, st.e, { reason: 'no_refresh_token' }); return clearBind(back('no_refresh_token', c.id)); }
  const okSet = await cfg.store.setCreds(c.id, binding, sealCreds(cfg.keys.current, binding, { ...secrets, refresh_token: t.refresh }), 'ready', st.e, 'authorised', c.creds);
  if (!okSet) return clearBind(back('changed_during_sign_in', c.id));
  await cfg.store.recordTest(c.id, 'ready', 'Authorised: Workday issued a refresh token.', st.e);
  audit(cfg, 'authorised', c.id, st.e);
  return clearBind(back('authorised', c.id));
}

/** Re-seal every blob still under CONNECTIONS_SEALING_KEY_OLD. Returns how many were re-sealed and how many are unreadable. */
async function resealAll(cfg, store, email) {
  let resealed = 0, unreadable = 0;
  for (const row of await store.list()) {
    if (!row.has_creds) continue;
    const c = await store.get(row.id);
    const o = openCreds(cfg.keys, bindingOf(c), c.creds);
    if (!o) { unreadable++; continue; }
    if (o.stale && await store.setCreds(c.id, bindingOf(c), sealCreds(cfg.keys.current, bindingOf(c), o.secrets), c.status, email, 'resealed', c.creds)) resealed++;
  }
  audit(cfg, 'resealed_all', null, email, { resealed, unreadable });
  return { resealed, unreadable };
}

export async function handleConnections(req, env) {
  const cfg = env && env.__cfg ? env.__cfg : connectionsConfig(env);
  const path = String(req.path || '').replace(/\/+$/, '') || '/connections';
  if (!cfg.ok) {
    // The missing settings are named only to a verified owner (when Access itself is configured); anyone else gets a
    // generic page. The log always has the list.
    console.log(JSON.stringify({ audit: 'tenant_connection', action: 'not_configured', problems: cfg.problems }));
    const accessReady = !cfg.problems.some((p) => ['ACCESS_TEAM_DOMAIN', 'ACCESS_AUD', 'CONNECTIONS_OWNERS'].includes(p));
    const owner = accessReady && !(await verifyAccess(req.headers || {}, cfg.access)).error;
    return page(503, 'Not available', owner ? `Missing or unusable Worker settings: ${cfg.problems.join(', ')}. See connections/README.md.` : 'Tenant connections are not available on this deployment.');
  }
  const who_ = await verifyAccess(req.headers || {}, cfg.access);
  if (who_.error) { console.log(JSON.stringify({ audit: 'tenant_connection', action: 'refused', reason: who_.error })); return page(403, 'Not allowed', 'This page is only for the deployment\'s owners, signed in through Cloudflare Access.'); }
  const email = who_.email;
  if (limited('owner:' + email) || limited('ip:' + (req.ip || 'unknown'))) return page(429, 'Too many requests', 'Wait a minute and try again.', { 'Retry-After': '60' });
  const store = cfg.store;
  if (req.method === 'GET' || req.method === 'HEAD') {
    if (path !== '/connections') return page(404, 'Not found', 'There is no such page.');
    const list = await store.list();
    const nonce = randomBytes(16).toString('base64');
    const form = seal(cfg, 'cform', { e: email }, FORM_TTL);
    const m = MESSAGES[req.query?.m] ? req.query.m : null;
    const focus = /^c_[a-f0-9]{12}$/.test(String(req.query?.c || '')) ? req.query.c : null;
    const body = pageHtml({ list: list.map((c) => ({ ...c, settings: parseSettings(c) })), history: await store.history(30), nonce, form, email, message: m, focus,
      base: cfg.base, callback: cfg.base + CALLBACK_PATH, rotating: !!cfg.keys.old,
      workerClient: cfg.workerClient ? { ui_host: cfg.workerClient.ui_host, tenant: cfg.workerClient.tenant, services_host: cfg.workerClient.services_host } : null });
    return html(200, body, nonce, {}, list.filter((c) => c.method === 'oauth_code').map((c) => c.ui_host));
  }
  if (req.method !== 'POST') return { status: 405, headers: { ...SECURITY_HEADERS, Allow: 'GET, POST' }, body: '' };
  const origin = String(req.headers?.origin || '');
  if (origin !== cfg.base) return page(403, 'Not allowed', 'Changes must come from this site\'s own page.');
  const f = parseForm(req.body, req.headers || {});
  if (!f) return page(400, 'Bad request', 'The form could not be read.');
  const tok = unseal(cfg, 'cform', f.form);
  if (!tok || tok.e !== email) return back('form_expired');
  const action = path.slice('/connections/'.length);
  if (action === 'save') return save(cfg, store, f, email);
  if (action === 'authorise') return authorise(cfg, store, f, email);
  if (action === 'reseal') { const r = await resealAll(cfg, store, email); return back(r.unreadable ? 'resealed_some_unreadable' : 'resealed'); }
  const c = await store.get(String(f.id || ''));
  if (!c) return back('not_found');
  if (action === 'test') { const ok = await runTest(cfg, store, c, email); return back(ok ? 'test_passed' : 'test_failed', c.id); }
  if (action === 'default') { await store.setDefault(c.id, email); audit(cfg, 'made_default', c.id, email); return back('made_default', c.id); }
  if (action === 'delete') {
    if (f.confirm !== c.tenant) return back('delete_confirm', c.id);
    await store.remove(c.id, email); audit(cfg, 'deleted', c.id, email); return back('deleted');
  }
  return page(404, 'Not found', 'There is no such action.');
}
