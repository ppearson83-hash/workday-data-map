// Sign-in for the private Tenant health page (/health). Same Workday API client, sealing and callback URL as the
// live MCP (mcp/live.js): /health sends the browser to Workday sign-in with a sealed 'hstate'; Workday returns to
// /oauth/workday/callback, where the Worker hands health states to healthCallback(). The Workday access token then
// lives only inside a sealed, HttpOnly, Secure, SameSite=Lax cookie scoped to /health for at most an hour; no refresh
// token is kept, nothing is stored server-side, and no token ever appears in a URL or a log line.
// Kept small on purpose: the live MCP route imports it, so it must not pull in the runner, packs or scoring.
import { createHash, randomBytes, timingSafeEqual } from 'node:crypto';
import { seal, unseal, workdayAuthorizeUrl, exchangeWorkdayCode } from '../mcp/live.js';
import { rateLimited } from '../mcp/server.js';

export const SESSION_COOKIE = 'wdmap_health';
export const BIND_COOKIE = 'wdmap_hbind';
export const SESSION_TTL = 3600, STATE_TTL = 600;
export const SECURITY_HEADERS = { 'Cache-Control': 'no-store', Pragma: 'no-cache', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY' };
const COOKIE_ATTRS = 'HttpOnly; Secure; SameSite=Lax';
export const CLEAR_SESSION = `${SESSION_COOKIE}=; Path=/health; Max-Age=0; ${COOKIE_ATTRS}`;
// CONN-003: a connection's health page lives under /t/<id>/health, with its cookie scoped there and sealed under the
// connection's own issuer key (mcp/live.js key()), so it never opens for another tenant.
export const clearSession = (cfg) => `${SESSION_COOKIE}=; Path=${cfg?.prefix || ''}/health; Max-Age=0; ${COOKIE_ATTRS}`;
const CLEAR_BIND = `${BIND_COOKIE}=; Path=/oauth/workday; Max-Age=0; ${COOKIE_ATTRS}`;

const s256 = (v) => createHash('sha256').update(v).digest('base64url');
const eq = (a, b) => { const x = Buffer.from(String(a)), y = Buffer.from(String(b)); return x.length === y.length && timingSafeEqual(x, y); };
const esc = (s) => String(s).replace(/[<>&"']/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&#39;' }[c]));

export function readCookie(headers = {}, name) {
  for (const part of String(headers.cookie || '').split(';')) { const i = part.indexOf('='); if (i > 0 && part.slice(0, i).trim() === name) return part.slice(i + 1).trim(); }
  return null;
}

export function messagePage(status, title, msg, extraHeaders = {}, prefix = '') { return page(status, title, msg, extraHeaders, prefix); }
function page(status, title, msg, extraHeaders = {}, prefix = '') {
  return { status, headers: { ...SECURITY_HEADERS, 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'", ...extraHeaders },
    body: `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${esc(title)}</title><body style="font:16px system-ui;max-width:36rem;margin:3rem auto;padding:0 1rem"><h1 style="font-size:1.3rem">${esc(title)}</h1><p>${esc(msg)}</p><p><a href="${esc(prefix)}/health">Back to Tenant health</a></p></body>` };
}

/** 302 to the tenant's Workday sign-in, bound to this browser by a short-lived cookie whose hash is sealed in the state. */
export function startSignIn(cfg, extraCookies = []) {
  const nonce = randomBytes(18).toString('base64url');
  const st = seal(cfg, 'hstate', { b: s256(nonce) }, STATE_TTL);
  const state = cfg.conn ? `${cfg.conn}.${st}` : st; // the shared callback routes it back to this connection
  return { status: 302, headers: { ...SECURITY_HEADERS, Location: workdayAuthorizeUrl(cfg, state),
    'Set-Cookie': [...extraCookies, `${BIND_COOKIE}=${nonce}; Path=/oauth/workday; Max-Age=${STATE_TTL}; ${COOKIE_ATTRS}`] }, body: '' };
}

/** True when a Workday callback state was issued by /health (not by the MCP connector's /oauth/authorize). */
export const isHealthState = (cfg, state) => !!(cfg.ok && typeof state === 'string' && state && unseal(cfg, 'hstate', state));

export async function healthCallback(req, cfg) {
  const q = req.query || {};
  const messagePage = (st, t, m, h = {}) => page(st, t, m, h, cfg.prefix || '');
  if (rateLimited('health:' + (req.ip || 'unknown'))) return messagePage(429, 'Too many requests', 'Too many sign-in attempts from this address. Wait a minute and try again.', { 'Retry-After': '60' });
  const st = unseal(cfg, 'hstate', q.state);
  if (!st) return messagePage(400, 'Sign-in expired', 'This sign-in link expired or was changed. Open Tenant health again to sign in.');
  const nonce = readCookie(req.headers, BIND_COOKIE);
  if (!nonce || !eq(s256(nonce), st.b)) return messagePage(400, 'Start from this browser', 'This sign-in was not started in this browser. Open Tenant health here to sign in.', { 'Set-Cookie': [CLEAR_BIND] });
  if (q.error || !q.code) return messagePage(400, 'Sign-in did not complete', `Workday sign-in did not complete${q.error ? ` (${String(q.error).slice(0, 60)})` : ''}.`, { 'Set-Cookie': [CLEAR_BIND] });
  let t;
  try { t = await exchangeWorkdayCode(cfg, String(q.code)); }
  catch { return messagePage(502, 'Workday did not sign you in', 'Workday did not issue a token. Check the API client redirect URI and scopes, then try again.', { 'Set-Cookie': [CLEAR_BIND] }); }
  const now = Math.floor(Date.now() / 1000), ttl = Math.max(60, Math.min(SESSION_TTL, t.wdExp - now));
  const sess = seal(cfg, 'hsess', { sid: randomBytes(12).toString('base64url'), wa: t.access, we: t.wdExp }, ttl);
  const pre = cfg.prefix || '';
  return { status: 302, headers: { ...SECURITY_HEADERS, Location: `${pre}/health`, 'Set-Cookie': [CLEAR_BIND, `${SESSION_COOKIE}=${sess}; Path=${pre}/health; Max-Age=${ttl}; ${COOKIE_ATTRS}`] }, body: '' };
}

/** The signed-in session from the cookie, or null (missing, tampered, expired, or another token type). */
export function readSession(cfg, headers) {
  const v = readCookie(headers, SESSION_COOKIE);
  if (!v || v.length > 3800 || !/^[A-Za-z0-9_-]+$/.test(v)) return null;
  const s = unseal(cfg, 'hsess', v);
  return s && typeof s.sid === 'string' && typeof s.wa === 'string' ? s : null;
}
