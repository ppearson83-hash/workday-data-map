// Tenant connection credentials at rest (CONN-001). Each connection's secrets (API client secret, refresh token, or an
// Integration System User's password) are one AES-256-GCM blob, sealed under a key derived (HKDF) from
// LIVE_SEALING_KEY for this purpose only. The connection id, auth method, tenant and both hosts are the additional
// authenticated data, so a blob cannot be moved to another connection, another method, or a changed host or tenant:
// it simply stops opening. Unlike the live MCP's tokens (mcp/live.js seal()), the key is not tied to the public
// address, so moving the Worker's URL does not lose stored credentials. Rotating LIVE_SEALING_KEY does: every
// connection then shows "needs credentials" and is set up again.
import { hkdfSync, randomBytes, createCipheriv, createDecipheriv } from 'node:crypto';

export const SEAL_PREFIX = 'c1.';
const keys = new Map();
function credKey(sealKey) {
  if (!sealKey) throw new Error('LIVE_SEALING_KEY is not set');
  let k = keys.get(sealKey);
  if (!k) { k = Buffer.from(hkdfSync('sha256', sealKey, 'workday-data-map/connections/v1', 'tenant-credentials', 32)); keys.clear(); keys.set(sealKey, k); }
  return k;
}
const aadOf = (b) => Buffer.from([b.id, b.method, b.tenant, b.ui_host, b.services_host].map((x) => String(x ?? '')).join('\n'), 'utf8');

/** Seal `secrets` (a plain object) for the connection described by `binding` ({id, method, tenant, ui_host, services_host}). */
export function sealCreds(sealKey, binding, secrets) {
  const iv = randomBytes(12);
  const c = createCipheriv('aes-256-gcm', credKey(sealKey), iv);
  c.setAAD(aadOf(binding));
  const body = Buffer.concat([c.update(JSON.stringify(secrets), 'utf8'), c.final()]);
  return SEAL_PREFIX + Buffer.concat([iv, body, c.getAuthTag()]).toString('base64url');
}

/** The secrets, or null when the blob is missing, changed, sealed under another key or for another binding. */
export function openCreds(sealKey, binding, blob) {
  try {
    if (typeof blob !== 'string' || !blob.startsWith(SEAL_PREFIX)) return null;
    const b = Buffer.from(blob.slice(SEAL_PREFIX.length), 'base64url');
    if (b.length < 29) return null;
    const d = createDecipheriv('aes-256-gcm', credKey(sealKey), b.subarray(0, 12));
    d.setAAD(aadOf(binding));
    d.setAuthTag(b.subarray(b.length - 16));
    const v = JSON.parse(Buffer.concat([d.update(b.subarray(12, b.length - 16)), d.final()]).toString('utf8'));
    return v && typeof v === 'object' && !Array.isArray(v) ? v : null;
  } catch { return null; }
}
