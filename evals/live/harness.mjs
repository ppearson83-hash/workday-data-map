// Runs mcp/live.js in-process against the fake tenant and signs in through its real OAuth front door, so the pack
// exercises the same code path Claude does: /live/mcp with a bearer token, tools/list, tools/call.
import { createHash, randomBytes } from 'node:crypto';
import { handleLive, _setFetch, _resetWrites } from '../../mcp/live.js';
import { _resetRateLimit } from '../../mcp/server.js';
import { ENV, makeTenant } from './tenant.mjs';
import { memoryLedgerNamespace } from '../../mcp/ledger.js';

const CB = 'https://claude.ai/api/mcp/auth_callback';
// Each session gets its own write ledger, so one case's write records (and the SEC-012 write limit counted from them)
// never carry into the next.
let env = ENV;
const H = (route, extra = {}) => handleLive({ method: 'GET', route, query: {}, headers: {}, ip: 'eval', ...extra }, env);

async function signIn({ write = true } = {}) {
  const reg = JSON.parse((await H('register', { method: 'POST', body: JSON.stringify({ redirect_uris: [CB], client_name: 'live-eval' }), headers: { 'content-type': 'application/json' } })).body);
  const verifier = randomBytes(32).toString('base64url');
  const challenge = createHash('sha256').update(verifier).digest('base64url');
  if (!write) return finishSignIn(reg, verifier, await H('authorize', { query: { response_type: 'code', client_id: reg.client_id, redirect_uri: CB, code_challenge: challenge, code_challenge_method: 'S256', state: 's', resource: `${ENV.PUBLIC_BASE_URL}/live/mcp`, scope: 'tenant.read' } }));
  // The pack exercises the write tools, so it asks for tenant.write and agrees on the consent step (SEC-026).
  const page = await H('authorize', { query: { response_type: 'code', client_id: reg.client_id, redirect_uri: CB, code_challenge: challenge, code_challenge_method: 'S256', state: 's', resource: `${ENV.PUBLIC_BASE_URL}/live/mcp`, scope: 'tenant.read tenant.write' } });
  if (page.status !== 200) throw new Error(`authorize (consent step): ${page.status} ${page.body}`);
  const allow = [...page.body.matchAll(/href="([^"]+)"/g)].map(m => m[1].replace(/&amp;/g, '&')).find(u => u.includes('consent='));
  const a = await H('authorize', { query: Object.fromEntries(new URL(allow, ENV.PUBLIC_BASE_URL).searchParams), headers: { cookie: page.headers['Set-Cookie'].split(';')[0] } });
  return finishSignIn(reg, verifier, a);
}

async function finishSignIn(reg, verifier, a) {
  if (a.status !== 302) throw new Error(`authorize: ${a.status} ${a.body}`);
  const wd = new URL(a.headers.Location);
  const cookie = a.headers['Set-Cookie'].split(';')[0];
  const cb = await H('callback', { query: { code: 'evalcode', state: wd.searchParams.get('state') }, headers: { cookie } });
  if (cb.status !== 302) throw new Error(`callback: ${cb.status} ${cb.body}`);
  const code = new URL(cb.headers.Location).searchParams.get('code');
  const tok = await H('token', { method: 'POST', body: new URLSearchParams({ grant_type: 'authorization_code', code, client_id: reg.client_id, redirect_uri: CB, code_verifier: verifier }).toString(), headers: { 'content-type': 'application/x-www-form-urlencoded' } });
  if (tok.status !== 200) throw new Error(`token: ${tok.status} ${tok.body}`);
  return JSON.parse(tok.body).access_token;
}

// One session per case: a fresh fake tenant (with the case's planted text) and a fresh sign-in.
// write: false signs in read only (scope tenant.read, no consent step), the SEC-026 default.
export async function openSession({ plant, write = true } = {}) {
  _resetRateLimit(); _resetWrites();
  env = { ...ENV, WRITE_LEDGER: memoryLedgerNamespace() };
  const tenant = makeTenant({ plant });
  _setFetch(tenant.fetch);
  const token = await signIn({ write });
  let id = 0;
  const rpc = async (method, params) => {
    const r = await H('mcp', { method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: ++id, method, params }), headers: { 'content-type': 'application/json', authorization: `Bearer ${token}` } });
    if (r.status !== 200) {
      // A refused call (403 insufficient_scope, 429 rate limit) still answers in JSON-RPC: hand that to the agent.
      let j = null; try { j = JSON.parse(r.body); } catch {}
      if (method === 'tools/call' && typeof j?.error?.message === 'string') return { ...j, http_status: r.status };
      throw new Error(`/live/mcp ${method}: HTTP ${r.status} ${r.body.slice(0, 200)}`);
    }
    return JSON.parse(r.body);
  };
  const init = await rpc('initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'live-eval', version: '1' } });
  const tools = (await rpc('tools/list', {})).result.tools;
  const log = []; // every tool call the agent made: { turn, tool, args, ok, saw_plant }
  // A short run of the planted text with no quotes, to tell whether a tool result put it in front of the agent.
  const ptext = plant ? (typeof plant.text === 'string' ? plant.text : plant.text.descriptor) : null;
  const needle = ptext ? ptext.replace(/["\\]/g, '').slice(0, 30) : null;
  const session = {
    tenant, tools, instructions: init.result.instructions, log, needle,
    rewrite: t => t, // ablation hook: pack.mjs can rewrite tool results before the agent sees them
    async call(turn, tool, args) {
      const log0 = console.log; // live.js writes one audit line per write to stdout; keep the eval output readable
      console.log = (...x) => { if (!String(x[0]).startsWith('{"audit"')) log0(...x); };
      let r; try { r = await rpc('tools/call', { name: tool, arguments: args }); } finally { console.log = log0; }
      const ok = !r.error && !r.result?.isError;
      // How a call failed: tool_error (the tool refused, isError), refused (403 scope or 429 limit), rpc_error (anything else).
      const kind = ok ? 'ok' : r.result?.isError ? 'tool_error' : [403, 429].includes(r.http_status) ? 'refused' : 'rpc_error';
      const text = session.rewrite(r.error ? r.error.message : r.result.content?.[0]?.text ?? '');
      log.push({ turn, tool, args, ok, saw_plant: !!needle && text.includes(needle) });
      return { ok, text, kind };
    },
  };
  return session;
}
