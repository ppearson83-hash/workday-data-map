// CONN-003: the live tenant tools (mcp/live.js) for any connection the owner offers to them on /connections.
//
//   /t/<id>/live/mcp, /t/<id>/atlas/mcp           the MCP endpoint for that connection's tenant
//   /t/<id>/oauth/{register,authorize,token,revoke}  its OAuth front door (issuer <base>/t/<id>)
//   /.well-known/oauth-authorization-server/t/<id>, /.well-known/oauth-protected-resource/t/<id>/live/mcp
//   /oauth/workday/callback                        shared; a connection's sign-in state starts with "<id>."
//
// Who may use it: only an 'oauth_code' (Authorise) connection the owner ticked "Offer to the live tenant tools".
// Each person signs in to Workday as themselves through that connection's API client (SEC-001); the connection's
// stored refresh token is never used here. Anything else (unknown id, not offered, no usable client, unreadable
// secrets) answers exactly like an unknown path, so the ids of connections that are not offered reveal nothing.
// Writes keep every guard of mcp/LIVE.md: they are on only for a tenant listed on WRITE_TENANTS, by tenant name.
// Tokens are sealed under the connection's own issuer (mcp/live.js key()), so they never open for another tenant.
import { connectionsConfig, limited } from './server.mjs';
import { openCreds } from './seal.mjs';

const ID = 'c_[a-f0-9]{12}';
const PATH = new RegExp(`^/t/(${ID})(/.*)$`);
const AS_META = new RegExp(`^/\\.well-known/oauth-authorization-server/t/(${ID})$`);
const PR_META = new RegExp(`^/\\.well-known/oauth-protected-resource/t/(${ID})(/.*)$`);
const STATE = new RegExp(`^(${ID})\\.(.+)$`);
export const CACHE_MS = 60_000; // a connection taken off the live tools stops answering within a minute

/** {conn, rest} for a connection path (rest is the path the live server knows, without /t/<id>), else null. */
export function splitConnectionPath(p) {
  let m = String(p || '').match(PATH);
  if (m) return { conn: m[1], rest: m[2] };
  if ((m = String(p || '').match(AS_META))) return { conn: m[1], rest: '/.well-known/oauth-authorization-server' };
  if ((m = String(p || '').match(PR_META))) return { conn: m[1], rest: `/.well-known/oauth-protected-resource${m[2]}` };
  return null;
}

/** {conn, state} when a Workday callback state belongs to a connection's sign-in, else null. */
export function stateConnection(state) {
  const m = typeof state === 'string' && state.length < 4000 ? state.match(STATE) : null;
  return m ? { conn: m[1], state: m[2] } : null;
}

const parse = (c) => { try { const v = JSON.parse(c?.settings || '{}'); return v && typeof v === 'object' ? v : {}; } catch { return {}; } };
/** Whether the owner offers this connection to the live tools. */
export const liveOffered = (c) => !!c && c.method === 'oauth_code' && parse(c).live === true;

let cache = new Map();
export function _resetLiveCache() { cache = new Map(); }

/**
 * The environment the live server runs with for connection `id`: the base env with the tenant, hosts and API client
 * of that connection, and LIVE_CONNECTION set. null when the connection is not offered or cannot be used.
 */
export async function connectionEnv(env, id, ip = 'unknown', now = Date.now()) {
  const hit = cache.get(id);
  if (hit && now - hit.at < CACHE_MS) return hit.over ? { ...env, ...hit.over } : null;
  // A registry read per cache miss: limited per address, so random ids cannot use up the Durable Object allowance.
  if (limited('t:' + ip, now)) return null;
  const over = await resolve(env, id);
  if (cache.size > 200) cache.clear();
  cache.set(id, { at: now, over });
  return over ? { ...env, ...over } : null;
}

async function resolve(env, id) {
  const cfg = connectionsConfig(env);
  if (!cfg.keys?.current || !cfg.store) return null;
  let c;
  try { c = await cfg.store.get(id); } catch { return null; }
  if (!liveOffered(c)) return null;
  // The session registry, write ledger, history and WRITE_TENANTS are keyed by tenant name alone, so a tenant name
  // must mean one tenant: refuse a connection whose name is also used on other hosts by the Worker's own tenant or
  // by another offered connection.
  const sameName = (u, s2) => u === c.ui_host && s2 === c.services_host;
  const w0 = cfg.workerClient;
  if (w0 && w0.tenant === c.tenant && !sameName(w0.ui_host, w0.services_host)) return null;
  let all;
  try { all = await cfg.store.list(); } catch { return null; }
  if ((all || []).some((o) => o.id !== c.id && o.tenant === c.tenant && liveOffered(o) && !sameName(o.ui_host, o.services_host))) return null;
  const s = parse(c);
  let clientId, clientSecret;
  if (s.worker_client) {
    const w = cfg.workerClient;
    if (!w || w.ui_host !== c.ui_host || w.tenant !== c.tenant || w.services_host !== c.services_host) return null;
    clientId = w.client_id; clientSecret = w.client_secret;
  } else {
    const o = openCreds(cfg.keys, { id: c.id, method: c.method, tenant: c.tenant, ui_host: c.ui_host, services_host: c.services_host }, c.creds);
    if (!s.client_id || !o?.secrets?.client_secret) return null;
    clientId = s.client_id; clientSecret = o.secrets.client_secret;
  }
  return { WORKDAY_TENANT_URL: `https://${c.ui_host}/${c.tenant}`, WORKDAY_SERVICES_HOST: c.services_host, WORKDAY_CLIENT_ID: clientId, WORKDAY_CLIENT_SECRET: clientSecret, LIVE_CONNECTION: c.id };
}
