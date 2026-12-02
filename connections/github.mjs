// GitHub sign-in for the Connections page (CONN-001, the free lock): an alternative to Cloudflare Access that needs no
// Zero Trust team and no payment method. The owner registers a GitHub OAuth App (free) whose callback is
// <site>/connections/github/callback, and lists who may sign in on CONNECTIONS_GITHUB_OWNERS.
//
//   GET /connections/signin           starts the sign-in: a sealed state bound to this browser by a short cookie, PKCE
//   GET /connections/github/callback  GitHub returns here; the code is exchanged, GET /user says who it is, and the
//                                     token is revoked at once (it has no scopes and is never stored)
//   POST /connections/signout         clears the session cookie
//
// The session is a cookie sealed under the connections key (type 'csess', 8 hours, __Host- prefixed, HttpOnly, Secure,
// SameSite=Lax). Every request re-checks that the GitHub account is still on CONNECTIONS_GITHUB_OWNERS, so removing an
// entry locks that account out at once. Rotating CONNECTIONS_SEALING_KEY signs everyone out.
// Owners are matched ONLY by GitHub's numeric account id, which never changes. A login name is not accepted (a login can
// be renamed and then registered by someone else): such an entry is ignored and named as a configuration problem.
// Sign out records the session id as used in the registry, so a signed-out cookie stops working at once.
import { createHash, randomBytes, timingSafeEqual } from 'node:crypto';
import { seal, unseal } from '../mcp/live.js';

export const GH_CALLBACK_PATH = '/connections/github/callback';
export const SESSION_COOKIE = '__Host-wdmap_csess';
export const GH_BIND_COOKIE = 'wdmap_gbind';
export const SESSION_TTL = 8 * 3600, GH_STATE_TTL = 600;
const COOKIE_ATTRS = 'HttpOnly; Secure; SameSite=Lax';
const TIMEOUT_MS = 10_000;
export const GH_CLIENT_ID = /^[A-Za-z0-9._-]{8,64}$/;
const LOGIN = /^[a-z0-9](?:[a-z0-9-]{0,38})$/;
const UA = 'workday-data-map-connections';

let _fetch = (...a) => fetch(...a);
export function _setGithubFetch(f) { _fetch = f; }

const s256 = (v) => createHash('sha256').update(v).digest('base64url');
const eq = (a, b) => { const x = Buffer.from(String(a)), y = Buffer.from(String(b)); return x.length === y.length && timingSafeEqual(x, y); };
export const cookieOf = (headers, name) => (String(headers?.cookie || '').split(';').map((p) => p.trim()).find((p) => p.startsWith(name + '=')) || '').slice(name.length + 1);

/** CONNECTIONS_GITHUB_OWNERS: comma list of numeric GitHub account ids. Anything else is ignored and reported. */
export function githubConfig(env = {}) {
  const ids = new Set(); let ignored = 0;
  for (const raw of String(env.CONNECTIONS_GITHUB_OWNERS || '').split(',')) {
    const x = raw.trim();
    if (/^[1-9][0-9]{0,15}$/.test(x)) ids.add(x); else if (x) ignored++;
  }
  const clientId = String(env.GITHUB_OAUTH_CLIENT_ID || '').trim();
  const clientSecret = String(env.GITHUB_OAUTH_CLIENT_SECRET || '');
  const problems = [];
  if (!GH_CLIENT_ID.test(clientId)) problems.push('GITHUB_OAUTH_CLIENT_ID');
  if (clientSecret.length < 20) problems.push('GITHUB_OAUTH_CLIENT_SECRET');
  if (!ids.size) problems.push(ignored ? 'CONNECTIONS_GITHUB_OWNERS (numeric GitHub account ids only)' : 'CONNECTIONS_GITHUB_OWNERS');
  return { configured: problems.length === 0, problems, clientId, clientSecret, ids, ignored };
}

/** Whether an account id is on the owner list. */
export const isGithubOwner = (gh, id) => !!gh?.configured && gh.ids.has(String(id));

/** The signed-in owner from the session cookie, or null. Re-checks the owner list every time. */
export function sessionOwner(cfg, headers) {
  if (!cfg.github?.configured || !cfg.sealKey) return null;
  const tok = cookieOf(headers, SESSION_COOKIE);
  if (!tok || tok.length > 2000) return null;
  const s = unseal(cfg, 'csess', tok);
  if (!s || !/^[1-9][0-9]{0,15}$/.test(String(s.u))) return null;
  return isGithubOwner(cfg.github, s.u) ? { ident: `github:${s.u}`, display: `${s.l} on GitHub`, githubId: String(s.u), sid: String(s.sid || '') } : null;
}

export const clearSession = `${SESSION_COOKIE}=; Path=/; Max-Age=0; ${COOKIE_ATTRS}`;
const clearGhBind = `${GH_BIND_COOKIE}=; Path=/connections/github; Max-Age=0; ${COOKIE_ATTRS}`;

/** GET /connections/signin: redirect to GitHub with a state bound to this browser. No scopes are asked for. */
export function startSignin(cfg) {
  const nonce = randomBytes(24).toString('base64url');
  const verifier = randomBytes(32).toString('base64url');
  const state = seal(cfg, 'gstate', { b: s256(nonce), v: verifier }, GH_STATE_TTL);
  const q = new URLSearchParams({ client_id: cfg.github.clientId, redirect_uri: cfg.base + GH_CALLBACK_PATH, state, allow_signup: 'false',
    code_challenge: s256(verifier), code_challenge_method: 'S256' });
  return { location: `https://github.com/login/oauth/authorize?${q}`, cookie: `${GH_BIND_COOKIE}=${nonce}; Path=/connections/github; Max-Age=${GH_STATE_TTL}; ${COOKIE_ATTRS}` };
}

/**
 * GET /connections/github/callback. Returns {ok:true, cookie, owner} or {ok:false, status, title, msg, reason}.
 * Always clears the binding cookie (the caller adds clearGhBind). A state is used once.
 */
export async function finishSignin(cfg, req) {
  const q = req.query || {};
  const st = unseal(cfg, 'gstate', q.state);
  if (!st) return { ok: false, status: 400, title: 'Sign-in expired', msg: 'This sign-in expired or was changed. Start again.', reason: 'bad_state' };
  const nonce = cookieOf(req.headers, GH_BIND_COOKIE);
  if (!nonce || !eq(s256(nonce), st.b)) return { ok: false, status: 400, title: 'Start from this browser', msg: 'This sign-in was not started in this browser. Start again.', reason: 'bad_binding' };
  if (q.error || !q.code) return { ok: false, status: 403, title: 'Not signed in', msg: 'GitHub did not sign you in.', reason: 'github_error' };
  let token;
  try {
    const r = await _fetch('https://github.com/login/oauth/access_token', { method: 'POST', redirect: 'manual', signal: AbortSignal.timeout(TIMEOUT_MS),
      headers: { Accept: 'application/json', 'Content-Type': 'application/x-www-form-urlencoded', 'User-Agent': UA },
      body: new URLSearchParams({ client_id: cfg.github.clientId, client_secret: cfg.github.clientSecret, code: String(q.code).slice(0, 200), redirect_uri: cfg.base + GH_CALLBACK_PATH, code_verifier: st.v }).toString() });
    const j = await r.json().catch(() => ({}));
    token = r.ok && typeof j.access_token === 'string' ? j.access_token : null;
  } catch { token = null; }
  if (!token) return { ok: false, status: 502, title: 'Not signed in', msg: 'GitHub did not complete the sign-in. Try again.', reason: 'token_failed' };
  // Claimed only now (after GitHub accepted the code), so junk callbacks cost no registry writes; still before any session.
  let claimed = false;
  try { claimed = await cfg.store.claimState('gh:' + s256(String(q.state)), st.exp); } catch { claimed = false; } // revoked below either way
  let user = null;
  try {
    const r = await _fetch('https://api.github.com/user', { redirect: 'manual', signal: AbortSignal.timeout(TIMEOUT_MS), headers: { Authorization: `Bearer ${token}`, Accept: 'application/vnd.github+json', 'User-Agent': UA } });
    const j = r.ok ? await r.json().catch(() => null) : null;
    if (j && Number.isSafeInteger(j.id) && j.id > 0 && typeof j.login === 'string' && LOGIN.test(j.login.toLowerCase())) user = { id: String(j.id), login: j.login };
  } catch { user = null; }
  // The token was only needed to learn who signed in: revoke it now (best effort; it has no scopes either way).
  let revokeFailed = null;
  try {
    const rv = await _fetch(`https://api.github.com/applications/${encodeURIComponent(cfg.github.clientId)}/token`, { method: 'DELETE', redirect: 'manual', signal: AbortSignal.timeout(TIMEOUT_MS),
      headers: { Authorization: 'Basic ' + Buffer.from(`${cfg.github.clientId}:${cfg.github.clientSecret}`).toString('base64'), Accept: 'application/vnd.github+json', 'User-Agent': UA, 'Content-Type': 'application/json' },
      body: JSON.stringify({ access_token: token }) });
    if (!rv.ok) revokeFailed = rv.status || 'error';
  } catch { revokeFailed = 'unreachable'; }
  if (revokeFailed) console.log(JSON.stringify({ audit: 'tenant_connection', action: 'github_token_revoke_failed', status: revokeFailed }));
  if (!claimed) return { ok: false, status: 400, title: 'Sign-in already used', msg: 'This sign-in was already used. Start again.', reason: 'replayed' };
  if (!user) return { ok: false, status: 502, title: 'Not signed in', msg: 'GitHub did not say who signed in. Try again.', reason: 'user_failed' };
  if (!isGithubOwner(cfg.github, user.id)) return { ok: false, status: 403, title: 'Not allowed', msg: 'This GitHub account is not one of this deployment\'s owners.', reason: 'not_an_owner', ident: `github:${user.id}` };
  const sess = seal(cfg, 'csess', { u: user.id, l: user.login, sid: randomBytes(9).toString('base64url') }, SESSION_TTL);
  return { ok: true, owner: { ident: `github:${user.id}`, githubId: user.id }, cookie: `${SESSION_COOKIE}=${sess}; Path=/; Max-Age=${SESSION_TTL}; ${COOKIE_ATTRS}` };
}

export { clearGhBind };
