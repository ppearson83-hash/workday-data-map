// Talking to a connected tenant (CONN-001): its endpoints, the OAuth token calls, and the "Test connection" probe.
// Every URL is built from the connection's checked hosts and tenant name; nothing here takes a URL from a request.
// Secrets go only to the tenant's own token endpoint (Basic auth) or in the WS-Security header of a SOAP call to the
// tenant's own services host, and never into a log line, an error message or a page.
import { createHash, randomBytes } from 'node:crypto';

// Tenant hosts only (no marketing or community sites on workday.com): <name>[.wdNNN].myworkday.com or
// .myworkdaygov.com, and the implementation hosts [wdN-]impl[-servicesN].workday.com.
export const HOST = /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.wd\d{1,4})?\.(?:myworkday|myworkdaygov)\.com|(?:wd\d{1,4}-)?impl(?:-services\d{1,2})?\.workday\.com)$/;
/** The sign-in and services hosts must be in the same data centre: everything after the first label matches. */
export const sameDataCentre = (a, b) => String(a).slice(String(a).indexOf('.')) === String(b).slice(String(b).indexOf('.'));
export const TENANT = /^[A-Za-z0-9_]{1,64}$/;
export const CALLBACK_PATH = '/oauth/workday/callback'; // the same redirect URI the live MCP's API client already has
export const SOAP_VERSION = 'v45.0';
const TIMEOUT_MS = 15_000;

let _fetch = (...a) => fetch(...a);
export function _setWorkdayFetch(f) { _fetch = f; }

export class WorkdayAuthError extends Error {
  constructor(code, status) { super(code); this.code = code; this.status = status || 0; }
}

/** The services host most tenants use for a given sign-in host: <name>.<dc>.myworkday.com -> <name>-services1.<dc>.myworkday.com. A suggestion only. */
export function suggestServicesHost(uiHost) {
  const m = String(uiHost || '').match(/^([a-z0-9-]+)(\..+)$/);
  return m && HOST.test(uiHost) && !m[1].endsWith('-services1') ? `${m[1]}-services1${m[2]}` : '';
}

export function endpoints(c) {
  return {
    authorize: `https://${c.ui_host}/${c.tenant}/authorize`,
    token: `https://${c.services_host}/ccx/oauth2/${c.tenant}/token`,
    rest: `https://${c.services_host}/ccx/api`,
    soap: `https://${c.services_host}/ccx/service/${c.tenant}`,
  };
}

export function pkcePair() {
  const verifier = randomBytes(32).toString('base64url');
  return { verifier, challenge: createHash('sha256').update(verifier).digest('base64url') };
}

export function authorizeUrl(c, clientId, base, state, challenge) {
  const q = { response_type: 'code', client_id: clientId, redirect_uri: base + CALLBACK_PATH, state };
  if (challenge) Object.assign(q, { code_challenge: challenge, code_challenge_method: 'S256' });
  return `${endpoints(c).authorize}?${new URLSearchParams(q)}`;
}

/** POST to the tenant's token endpoint. Returns {access, refresh, expires_in}; throws WorkdayAuthError with a short code. */
export async function tokenCall(c, clientId, clientSecret, params) {
  let r;
  try {
    r = await _fetch(endpoints(c).token, {
      method: 'POST', redirect: 'manual', signal: AbortSignal.timeout(TIMEOUT_MS),
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json', Authorization: 'Basic ' + Buffer.from(`${clientId}:${clientSecret}`).toString('base64') },
      body: new URLSearchParams(params).toString(),
    });
  } catch { throw new WorkdayAuthError('token_endpoint_unreachable'); }
  let j = {}; try { j = JSON.parse(await r.text()); } catch {}
  if (!r.ok || typeof j.access_token !== 'string') {
    // Only Workday's error code, from a fixed set, ever reaches the page; never its description (it can echo input).
    const code = ['invalid_grant', 'invalid_client', 'unauthorized_client', 'invalid_request', 'invalid_scope'].includes(j.error) ? j.error : `http_${r.status}`;
    throw new WorkdayAuthError(code, r.status);
  }
  return { access: j.access_token, refresh: typeof j.refresh_token === 'string' ? j.refresh_token : null, expires_in: Number(j.expires_in) || 3600 };
}

const xmlEsc = (s) => String(s).replace(/[<>&"']/g, (ch) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&apos;' }[ch]));
/** Integration System User name as WS-Security expects it: user@tenant (left alone if it already names the tenant). */
export const isuUsername = (user, tenant) => (String(user).includes('@') ? String(user) : `${user}@${tenant}`);

/** A SOAP envelope with a WS-Security UsernameToken (password text over TLS, as Workday's ISU sign-in expects). */
export function soapEnvelope(user, password, tenant, bodyXml) {
  return '<?xml version="1.0" encoding="UTF-8"?>'
    + '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wsse="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
    + `<env:Header><wsse:Security env:mustUnderstand="1"><wsse:UsernameToken><wsse:Username>${xmlEsc(isuUsername(user, tenant))}</wsse:Username>`
    + `<wsse:Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordText">${xmlEsc(password)}</wsse:Password>`
    + `</wsse:UsernameToken></wsse:Security></env:Header><env:Body>${bodyXml}</env:Body></env:Envelope>`;
}

/**
 * Probe a connection with its opened secrets. Returns {ok, note, refresh?} where `note` is a short fixed sentence for
 * the page and `refresh` is a rotated refresh token to store (when Workday issued a new one). Never throws.
 *  - oauth_code / refresh_token: refresh -> access token, then GET common/v1/{tenant}/workers/me.
 *  - isu_password: SOAP Get_Server_Timestamp (Integrations) with the ISU's WS-Security sign-in. Workday refuses a bad
 *    name or password with an authentication fault; any other answer means the sign-in itself worked.
 */
export async function probe(c, s) {
  try {
    if (c.method === 'isu_password') {
      const body = soapEnvelope(s.username, s.password, c.tenant, `<wd:Get_Server_Timestamp_Request xmlns:wd="urn:com.workday/bsvc" wd:version="${SOAP_VERSION}"/>`);
      let r;
      try { r = await _fetch(`${endpoints(c).soap}/Integrations/${SOAP_VERSION}`, { method: 'POST', redirect: 'manual', signal: AbortSignal.timeout(TIMEOUT_MS), headers: { 'Content-Type': 'text/xml; charset=utf-8', Accept: 'text/xml' }, body }); }
      catch { return { ok: false, note: 'Could not reach the tenant\'s services host.' }; }
      const text = (await r.text()).slice(0, 20_000);
      if (r.ok) return { ok: true, note: 'Signed in as the Integration System User (SOAP).' };
      if (/authenticationError|invalid user ?name or password|Invalid username or password/i.test(text) || r.status === 401) return { ok: false, note: 'Workday refused the user name or password.' };
      if (/<faultcode>/i.test(text)) return { ok: true, note: 'Signed in as the Integration System User; the probe call itself was refused, so check the user\'s security group.' };
      return { ok: false, note: `Workday answered HTTP ${r.status}. Check the services host and tenant name.` };
    }
    if (!s.refresh_token) return { ok: false, note: c.method === 'oauth_code' ? 'Not authorised yet. Press Authorise.' : 'No refresh token stored.' };
    const t = await tokenCall(c, s.client_id, s.client_secret, { grant_type: 'refresh_token', refresh_token: s.refresh_token });
    const refresh = t.refresh && t.refresh !== s.refresh_token ? t.refresh : undefined;
    let r;
    try { r = await _fetch(`${endpoints(c).rest}/common/v1/${c.tenant}/workers/me`, { redirect: 'manual', signal: AbortSignal.timeout(TIMEOUT_MS), headers: { Authorization: `Bearer ${t.access}`, Accept: 'application/json' } }); }
    catch { return { ok: true, refresh, person: null, note: 'Token refreshed; the workers/me check could not reach Workday, so whose token it is is unknown.' }; }
    await r.body?.cancel?.().catch(() => {});
    // person: Workday answered workers/me, so the token belongs to a worker (a person), not an integration user.
    // Only a 200 proves it; any other answer proves nothing (it may just be a missing scope), so it stays null.
    if (r.ok) return { ok: true, refresh, person: true, note: 'Token refreshed. It belongs to a worker (a person): workers/me answered.' };
    // 403/404: Workday says no worker stands behind it (or the scope is missing): not a person as far as we can tell.
    // Anything else (5xx, 429, 401, a redirect) proves nothing either way: inconclusive.
    if (r.status === 403 || r.status === 404) return { ok: true, refresh, person: false, note: `Token refreshed; workers/me answered HTTP ${r.status}, so no worker stands behind it.` };
    return { ok: true, refresh, person: null, note: `Token refreshed; workers/me answered HTTP ${r.status}, so whose token it is is unknown.` };
  } catch (e) {
    if (e instanceof WorkdayAuthError) {
      if (e.code === 'invalid_grant') return { ok: false, note: 'Workday refused the refresh token (expired or revoked). Authorise again or paste a new one.' };
      if (e.code === 'invalid_client' || e.code === 'unauthorized_client') return { ok: false, note: 'Workday refused the API client id or secret.' };
      if (e.code === 'token_endpoint_unreachable') return { ok: false, note: 'Could not reach the tenant\'s token endpoint.' };
      return { ok: false, note: `Workday's token endpoint said ${e.code}.` };
    }
    return { ok: false, note: 'The test failed unexpectedly.' };
  }
}
