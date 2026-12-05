// Tenant connection credentials at rest (CONN-001). Each connection's secrets (API client secret, refresh token, or an
// Integration System User's password) are one AES-256-GCM blob, sealed under a key derived (HKDF) from
// CONNECTIONS_SEALING_KEY, a secret of its own: rotating the live MCP's LIVE_SEALING_KEY (mcp/LIVE.md) does not touch
// stored credentials, and the reverse. The connection id, auth method, tenant and both hosts are the additional
// authenticated data, so a blob cannot be moved to another connection, method, host or tenant: it stops opening.
//
// Rotation: a blob is "c2.<kid>.<data>", where kid names the key it was sealed under. During a rotation the owner sets
// the new value as CONNECTIONS_SEALING_KEY and the old one as CONNECTIONS_SEALING_KEY_OLD. openCreds() opens blobs
// under either and says when the old key was used, and the server re-seals them under the new key the next time it
// touches them (or on "Re-seal all"). Once nothing is sealed under the old key, CONNECTIONS_SEALING_KEY_OLD is removed.
import { hkdfSync, randomBytes, createCipheriv, createDecipheriv, createHash, createHmac } from 'node:crypto';

export const SEAL_PREFIX = 'c2.';
const derived = new Map();
function derive(root) {
  let d = derived.get(root);
  if (!d) {
    const key = Buffer.from(hkdfSync('sha256', root, 'workday-data-map/connections/v2', 'tenant-credentials', 32));
    const kid = createHash('sha256').update(key).update('kid').digest('hex').slice(0, 8);
    const log = Buffer.from(hkdfSync('sha256', root, 'workday-data-map/connections/v2', 'log-pseudonym', 32));
    const person = Buffer.from(hkdfSync('sha256', root, 'workday-data-map/connections/v2', 'person-token', 32));
    const pin = Buffer.from(hkdfSync('sha256', root, 'workday-data-map/connections/v2', 'tenant-pin', 32));
    d = { key, kid, log, person, pin };
    if (derived.size > 8) derived.clear();
    derived.set(root, d);
  }
  return d;
}
const aadOf = (b) => Buffer.from([b.id, b.method, b.tenant, b.ui_host, b.services_host].map((x) => String(x ?? '')).join('\n'), 'utf8');

/** The key id a root secret seals under (shown nowhere secret; used to tell keys apart during rotation). */
export const keyId = (root) => derive(root).kid;
/** Keyed pseudonym for log lines (HMAC, so a guessed email cannot be confirmed from the logs alone). */
/**
 * L1 (CONN-001 review): the keyed hash a token is remembered by once a test found it belongs to a person. Keyed by the
 * sealing key, so the registry alone cannot test a guessed token; the token itself is never stored in clear. The tenant
 * and host are part of it, so one tenant's finding never touches another's.
 */
export const personTokenHash = (root, tenant, host, token) => 'pt_' + createHmac('sha256', derive(root).person).update(`${host}\n${tenant}\n${token}`).digest('base64url');
/**
 * CONN-002: a connection's tenant pin, for a public request file to name the tenant without naming it. Keyed, so it
 * cannot be guessed from a tenant name; over the connection id and its whole binding, so it changes when that does.
 */
export const tenantPin = (root, c) => 'tp_' + createHmac('sha256', derive(root).pin).update([c.id, c.method, c.tenant, c.ui_host, c.services_host].join('\n')).digest('base64url').slice(0, 22);
export const logPseudonym = (root, value) => 'own_' + createHmac('sha256', derive(root).log).update(String(value)).digest('hex').slice(0, 16);

/** Seal `secrets` (a plain object) for the connection described by `binding` ({id, method, tenant, ui_host, services_host}). */
export function sealCreds(root, binding, secrets) {
  if (!root) throw new Error('CONNECTIONS_SEALING_KEY is not set');
  const { key, kid } = derive(root);
  const iv = randomBytes(12);
  const c = createCipheriv('aes-256-gcm', key, iv);
  c.setAAD(aadOf(binding));
  const body = Buffer.concat([c.update(JSON.stringify(secrets), 'utf8'), c.final()]);
  return `${SEAL_PREFIX}${kid}.` + Buffer.concat([iv, body, c.getAuthTag()]).toString('base64url');
}

/**
 * Open a blob with the current key or, during a rotation, the old one. `keys` = {current, old?} (root secrets).
 * Returns {secrets, stale} (stale: opened with the old key, so re-seal it) or null when the blob is missing, changed,
 * sealed under an unknown key or for another binding.
 */
export function openCreds(keys, binding, blob) {
  try {
    if (typeof blob !== 'string' || !blob.startsWith(SEAL_PREFIX)) return null;
    const rest = blob.slice(SEAL_PREFIX.length), dot = rest.indexOf('.');
    if (dot !== 8) return null;
    const kid = rest.slice(0, 8);
    const root = [keys?.current, keys?.old].find((r) => r && derive(r).kid === kid);
    if (!root) return null;
    const b = Buffer.from(rest.slice(9), 'base64url');
    if (b.length < 29) return null;
    const d = createDecipheriv('aes-256-gcm', derive(root).key, b.subarray(0, 12));
    d.setAAD(aadOf(binding));
    d.setAuthTag(b.subarray(b.length - 16));
    const v = JSON.parse(Buffer.concat([d.update(b.subarray(12, b.length - 16)), d.final()]).toString('utf8'));
    if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
    return { secrets: v, stale: root !== keys.current };
  } catch { return null; }
}
