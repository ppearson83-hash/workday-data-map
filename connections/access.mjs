// Who may use the Connections page (CONN-001): Cloudflare Access in front of /connections, checked again here.
// Access signs every request it lets through with a JWT in the Cf-Access-Jwt-Assertion header. The Worker verifies it
// itself (RS256 against the team's published keys, the application's AUD tag, issuer, expiry) and then requires the
// email to be on CONNECTIONS_OWNERS. So a gap in the Access policy (say "Everyone" with email codes) still does not
// let anyone else in, and a request that reaches the Worker without passing Access (the workers.dev address, or a
// path Access does not cover) has no valid header and is refused. Anything missing or unreadable fails closed.
// Docs: https://developers.cloudflare.com/cloudflare-one/identity/authorization-cookie/validating-json/
export const TEAM_DOMAIN = /^[a-z0-9][a-z0-9-]{0,62}\.cloudflareaccess\.com$/;
export const AUD_TAG = /^[a-f0-9]{64}$/;
const CLOCK_SKEW_S = 60, JWKS_TTL_MS = 10 * 60_000, JWKS_RETRY_MS = 60_000, JWKS_GRACE_MS = 60 * 60_000;

let _fetch = (...a) => fetch(...a);
export function _setAccessFetch(f) { _fetch = f; }
let jwks = { team: '', at: 0, tried: 0, keys: new Map() };
export function _resetJwks() { jwks = { team: '', at: 0, tried: 0, keys: new Map() }; }

const b64json = (s) => JSON.parse(Buffer.from(s, 'base64url').toString('utf8'));

async function keyFor(team, kid, now) {
  if (jwks.team !== team) jwks = { team, at: 0, tried: 0, keys: new Map() };
  const stale = now - jwks.at > JWKS_TTL_MS;
  // Refetch when stale or on an unknown kid, at most once a minute (the first fetch is never held back).
  if ((stale || !jwks.keys.has(kid)) && (jwks.tried === 0 || now - jwks.tried > JWKS_RETRY_MS)) {
    jwks.tried = now;
    try {
      const r = await _fetch(`https://${team}/cdn-cgi/access/certs`, { headers: { Accept: 'application/json' }, signal: AbortSignal.timeout(8000) });
      if (!r.ok) throw new Error('access_certs_unavailable');
      const j = await r.json();
      const keys = new Map();
      for (const k of Array.isArray(j?.keys) ? j.keys : []) {
        if (k?.kty !== 'RSA' || typeof k.kid !== 'string') continue;
        keys.set(k.kid, await crypto.subtle.importKey('jwk', { kty: 'RSA', n: k.n, e: k.e, alg: 'RS256', ext: true }, { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']));
      }
      // An answer from the team is authoritative, even an empty key list (keys withdrawn: refuse everything).
      jwks = { team, at: now, tried: now, keys };
    } catch { /* keep the last good keys for a grace period, below */ }
  }
  if (now - jwks.at > JWKS_GRACE_MS) return null; // no good keys recently: fail closed
  return jwks.keys.get(kid) || null;
}

/**
 * Verify the Access header. `cfg` = {team, aud, owners: Set of lower-case emails}. Returns {email} or {error}.
 * Errors are short codes for the log; the page shows one generic message whatever the reason.
 */
export async function verifyAccess(headers, cfg, now = Date.now()) {
  if (!cfg?.team || !cfg?.aud || !cfg?.owners?.size) return { error: 'access_not_configured' };
  const tok = String(headers?.['cf-access-jwt-assertion'] || '');
  const parts = tok.split('.');
  if (parts.length !== 3 || tok.length > 8000) return { error: 'no_access_token' };
  let head, claims;
  try { head = b64json(parts[0]); claims = b64json(parts[1]); } catch { return { error: 'bad_token' }; }
  if (head?.alg !== 'RS256' || typeof head.kid !== 'string') return { error: 'bad_alg' };
  const key = await keyFor(cfg.team, head.kid, now);
  if (!key) return { error: 'unknown_key' };
  const ok = await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, Buffer.from(parts[2], 'base64url'), Buffer.from(`${parts[0]}.${parts[1]}`));
  if (!ok) return { error: 'bad_signature' };
  const t = Math.floor(now / 1000);
  if (claims.iss !== `https://${cfg.team}`) return { error: 'bad_issuer' };
  const aud = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  if (!aud.includes(cfg.aud)) return { error: 'bad_audience' };
  if (!(Number(claims.exp) > t - CLOCK_SKEW_S)) return { error: 'expired' };
  if (claims.nbf != null && Number(claims.nbf) > t + CLOCK_SKEW_S) return { error: 'not_yet_valid' };
  const email = String(claims.email || '').trim().toLowerCase();
  if (!email || !cfg.owners.has(email)) return { error: 'not_an_owner' };
  return { email };
}
