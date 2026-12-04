// AI-039: POST /api/eval-model runs one turn of the evals on the site's free Workers AI model, so the live evals need
// no paid model key and no new secret. Only the evals workflow on main may call it: the caller sends the GitHub
// Actions OIDC token for this repository (audience EVAL_AUDIENCE), and the Worker checks its signature against
// GitHub's published keys and its claims (issuer, audience, expiry, repository, workflow file, main branch).
//
// Request:  Authorization: Bearer <OIDC token>
//           {model, messages: [{role, content}], tools?: [{name, description, parameters}], max_tokens?}
// Response: {ok, model, response, tool_calls, usage} (Workers AI's own fields, passed through)
// Limits: models from EVAL_MODELS only, at most MAX_TOKENS out, BODY_MAX in. The free plan's daily allowance is the
// overall cap; past it the model call fails and the eval reports the run as skipped.
// Logs: model, outcome and time only. Never the prompt, the answer or the token.
import { redactMessages, redactedCount } from '../../security/wall/redact.mjs';

import { budgetFrom, tagsInWords, underBudget } from '../../nl2sql/budget.mjs';

export const EVAL_AUDIENCE = 'tenant-atlas-evals';
export const EVAL_REPOSITORY = 'ppearson83-hash/workday-data-map';
// GitHub's numeric ids for the repository and its owner: a renamed or re-registered name does not carry them.
export const EVAL_REPOSITORY_ID = '1479868042';
export const EVAL_OWNER_ID = '244404155';
export const EVAL_WORKFLOW = '.github/workflows/evals.yml';
// Add a model here, with its rate below, and in architecture/modules.json. The second one is the model the
// plain-English SQL box runs (nl2sql/server.mjs), so AI-008's suites can be scored on both, side by side.
export const EVAL_MODELS = ['@cf/meta/llama-3.3-70b-instruct-fp8-fast', '@cf/qwen/qwen2.5-coder-32b-instruct'];
export const DEFAULT_EVAL_MODEL = EVAL_MODELS[0];
// Workers AI price per model in neurons per million tokens [input, output], for the evals' allowance share (AI-044).
export const EVAL_RATES = { [EVAL_MODELS[0]]: [26_668, 204_805], [EVAL_MODELS[1]]: [60_000, 90_909] };
export const BODY_MAX = 400_000;
// AI-013: the global model switch (imports are hoisted; kept here, away from the header other changes touch).
import { modelsOff } from '../../ai/router.mjs';
const MAX_TOKENS = 2048;
const ISSUER = 'https://token.actions.githubusercontent.com';
const JWKS_URL = `${ISSUER}/.well-known/jwks`;
const JWKS_TTL_MS = 60 * 60 * 1000;
const JWKS_REFETCH_MS = 5 * 60 * 1000; // an unknown kid refetches at most this often

const HEAD = { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
const reply = (status, obj, log) => ({ status, headers: HEAD, body: JSON.stringify(obj), log });

const b64urlBytes = (s) => {
  const b = atob(s.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((s.length + 3) % 4));
  return Uint8Array.from(b, (c) => c.charCodeAt(0));
};
const b64urlJson = (s) => JSON.parse(new TextDecoder().decode(b64urlBytes(s)));

let jwksCache = null; // { at, keys }
export function resetJwksCache() { jwksCache = null; }

async function githubKey(kid, fetchImpl, now) {
  for (let attempt = 0; attempt < 2; attempt++) {
    // An unknown kid refetches once (GitHub rotates keys), but not more than every few minutes.
    if (!jwksCache || now - jwksCache.at > JWKS_TTL_MS || (attempt === 1 && now - jwksCache.at > JWKS_REFETCH_MS)) {
      const r = await fetchImpl(JWKS_URL, { signal: AbortSignal.timeout(5000) });
      if (!r.ok) throw new Error(`jwks ${r.status}`);
      jwksCache = { at: now, keys: (await r.json()).keys || [] };
    }
    const k = jwksCache.keys.find((x) => x.kid === kid && x.kty === 'RSA');
    if (k) return k;
  }
  return null;
}

// The claims this endpoint needs. Checked once on the unverified token (so a stranger's token costs no key fetch)
// and again after the signature.
function checkClaims(claims, { now, repository, workflow, audience }) {
  const t = Math.floor(now / 1000);
  const aud = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  if (claims.iss !== ISSUER) throw new Error('iss');
  if (!aud.includes(audience)) throw new Error('aud');
  if (!(claims.exp > t) || (claims.nbf && claims.nbf > t + 60)) throw new Error('expired');
  if (claims.repository !== repository) throw new Error('repository');
  if (repository === EVAL_REPOSITORY && (String(claims.repository_id) !== EVAL_REPOSITORY_ID || String(claims.repository_owner_id) !== EVAL_OWNER_ID)) throw new Error('repository_id');
  if (claims.ref !== 'refs/heads/main') throw new Error('ref');
  // The workflow file that asked for the token, on main: another workflow, or a branch's copy, is refused.
  if (claims.workflow_ref !== `${repository}/${workflow}@refs/heads/main`) throw new Error('workflow');
}

// Returns the token's claims when it is a valid GitHub Actions OIDC token for the evals workflow on main; else throws.
export async function verifyGithubOidc(token, { fetchImpl = globalThis.fetch, now = Date.now(),
  repository = EVAL_REPOSITORY, workflow = EVAL_WORKFLOW, audience = EVAL_AUDIENCE } = {}) {
  const parts = String(token || '').split('.');
  if (parts.length !== 3) throw new Error('malformed');
  const header = b64urlJson(parts[0]), claims = b64urlJson(parts[1]);
  if (header.alg !== 'RS256' || !header.kid) throw new Error('alg');
  checkClaims(claims, { now, repository, workflow, audience });
  const jwk = await githubKey(header.kid, fetchImpl, now);
  if (!jwk) throw new Error('kid');
  const key = await crypto.subtle.importKey('jwk', { kty: 'RSA', n: jwk.n, e: jwk.e, alg: 'RS256', ext: true },
    { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']);
  const ok = await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, b64urlBytes(parts[2]),
    new TextEncoder().encode(`${parts[0]}.${parts[1]}`));
  if (!ok) throw new Error('signature');
  checkClaims(claims, { now, repository, workflow, audience });
  return claims;
}

function cleanMessages(messages) {
  if (!Array.isArray(messages) || !messages.length || messages.length > 200) return null;
  const out = [];
  for (const m of messages) {
    if (!m || !['system', 'user', 'assistant', 'tool'].includes(m.role) || typeof m.content !== 'string') return null;
    out.push({ role: m.role, content: m.content });
  }
  return out;
}

function cleanTools(tools) {
  if (tools == null) return [];
  if (!Array.isArray(tools) || tools.length > 64) return null;
  const out = [];
  for (const t of tools) {
    if (!t || typeof t.name !== 'string' || !/^[A-Za-z0-9_.-]{1,64}$/.test(t.name)) return null;
    out.push({ name: t.name, description: String(t.description || '').slice(0, 4000), parameters: t.parameters || { type: 'object', properties: {} } });
  }
  return out;
}

// Transport-agnostic, like handleNl2Sql: worker/index.js calls it with the AI binding in env.
export async function handleEvalModel({ method, body, headers = {}, limited = false }, env = {}, fetchImpl = globalThis.fetch, now = Date.now()) {
  if (method !== 'POST') return reply(405, { error: 'method_not_allowed' });
  if (limited) return reply(429, { error: 'rate_limited' }, { eval_model: 'limited' });
  if (!env.AI) return reply(501, { error: 'not_configured' }, { eval_model: 'off' });
  // AI-013: model calls off (AI_MODELS=off on the Worker, or ai/routing.json models: off) stop the evals' calls too;
  // the runner reports the suite as skipped
  if (modelsOff({ env })) return reply(503, { error: 'model_unavailable', detail: 'model calls are off (AI_MODELS=off or ai/routing.json models: off)' }, { eval_model: 'models_off' });
  const auth = headers.authorization || headers.Authorization || '';
  const m = /^Bearer\s+(\S+)$/.exec(auth);
  if (!m) return reply(401, { error: 'unauthorized' }, { eval_model: 'no_token' });
  let claims;
  try { claims = await verifyGithubOidc(m[1], { fetchImpl, now }); }
  catch (e) { return reply(401, { error: 'unauthorized' }, { eval_model: 'refused', why: String(e?.message || 'invalid').slice(0, 20) }); }
  if (typeof body === 'string' && body.length > BODY_MAX) return reply(413, { error: 'too_large' });
  let req;
  try { req = JSON.parse(body || '{}'); } catch { return reply(400, { error: 'bad_json' }); }
  const model = req.model || DEFAULT_EVAL_MODEL;
  if (!EVAL_MODELS.includes(model)) return reply(400, { error: 'model_not_allowed', models: EVAL_MODELS });
  const cleaned = cleanMessages(req.messages), rawTools = cleanTools(req.tools);
  if (!cleaned || !rawTools) return reply(400, { error: 'bad_request' });
  // SEC-010: bank and national ID values are taken out before anything reaches the model, from the messages and the
  // tool definitions alike; the log gets the count only.
  const { messages, found } = redactMessages(cleaned);
  const { messages: tools, found: toolFound } = redactMessages(rawTools);
  const redacted = redactedCount(found) + redactedCount(toolFound);
  const max_tokens = Math.min(Math.max(Number(req.max_tokens) || 1024, 16), MAX_TOKENS);
  const t0 = now;
  try {
    // AI-044: the 'eval' share of the free daily allowance (nl2sql/budget.mjs); a spent share is a skip (503).
    // AI-043: tagged with the GitHub event that started the run, so the nightly's reserve holds and a spent share
    // names its spender.
    const tag = typeof claims?.event_name === 'string' && /^[a-z_]{1,32}$/.test(claims.event_name) ? claims.event_name : 'other';
    const r = await underBudget(budgetFrom(env), 'eval', EVAL_RATES[model], { promptText: JSON.stringify(messages) + JSON.stringify(tools), maxOut: max_tokens, tag },
      () => env.AI.run(model, { messages, ...(tools.length ? { tools } : {}), max_tokens, temperature: 0 }), now);
    if (r.refused) return reply(503, { error: 'model_unavailable', detail: `eval share of the daily free allowance used (${r.refused.used} of ${r.refused.cap < r.refused.share ? `${r.refused.cap} open to a ${tag} run, ${r.refused.share}` : r.refused.share} neurons; today by event: ${tagsInWords(r.refused.tags) || 'none'}); resets in ${r.refused.resets}` },
      { eval_model: 'budget', model, ms: Date.now() - t0 });
    const out = r.out;
    const choice = out?.choices?.[0]?.message;
    const response = typeof out?.response === 'string' ? out.response : (choice?.content ?? '');
    const calls = out?.tool_calls ?? choice?.tool_calls ?? [];
    const tool_calls = calls.map((c) => ({
      name: c.name ?? c.function?.name,
      arguments: (() => { const a = c.arguments ?? c.function?.arguments ?? {}; if (typeof a !== 'string') return a; try { return JSON.parse(a); } catch { return {}; } })(),
    })).filter((c) => typeof c.name === 'string');
    return reply(200, { ok: true, model, response, tool_calls, usage: out?.usage ?? null },
      { eval_model: 'ok', model, ms: Date.now() - t0, ...(redacted ? { redacted } : {}) });
  } catch (e) {
    // Only a capacity error (the free daily allowance used up, or the model overloaded) is "skipped today" (503).
    // Anything else, such as a prompt over the model's context window, is an error the eval must show (502).
    const msg = String(e?.message || '');
    const capacity = /neuron|allowance|quota|capacity|rate.?limit|too many requests|429|overloaded|unavailable/i.test(msg);
    return capacity
      ? reply(503, { error: 'model_unavailable', detail: msg.slice(0, 200) }, { eval_model: 'capacity', model, ms: Date.now() - t0 })
      : reply(502, { error: 'model_error', detail: msg.slice(0, 200) }, { eval_model: 'model_error', model, ms: Date.now() - t0 });
  }
}
