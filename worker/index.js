// Cloudflare Worker entry: serves the same routes as api/*.js on Vercel (see docs/HOSTING.md).
// Static files come from public/ (built by pipeline/publish.mjs, SEC-003) through the ASSETS binding;
// only the paths in wrangler.jsonc assets.run_worker_first reach this code.
//   /mcp                                  read-only map MCP (mcp/server.js)
//   /live/mcp, /oauth/*, /.well-known/*   live tenant MCP and its OAuth proxy (mcp/live.js)
// Secrets and tenant settings are Worker secrets/variables (env), never in the repo.
import mapGz from '../mcp/data/map.json.gz';
import { handleHttp, loadMapFromGzip } from '../mcp/server.js';
import { handleLive } from '../mcp/live.js';

loadMapFromGzip(new Uint8Array(mapGz)); // global scope: counts against the 1 s startup limit, not per-request CPU

const BODY_MAX = 64_000;
const LIVE = { '/live/mcp': 'mcp', '/oauth/register': 'register', '/oauth/authorize': 'authorize', '/oauth/workday/callback': 'callback', '/oauth/token': 'token' };
function liveRoute(p) {
  if (LIVE[p]) return LIVE[p];
  if (p.startsWith('/.well-known/oauth-authorization-server') || p === '/.well-known/openid-configuration') return 'as-metadata';
  if (p.startsWith('/.well-known/oauth-protected-resource')) return 'pr-metadata';
  return '';
}

async function readBody(request) {
  if (request.method !== 'POST') return undefined;
  const buf = new Uint8Array(await request.arrayBuffer());
  return buf.length > BODY_MAX ? 'x'.repeat(BODY_MAX + 1) : new TextDecoder().decode(buf); // oversize -> 413 in the handlers
}

function send(out, method) {
  const h = new Headers();
  for (const [k, v] of Object.entries(out.headers || {})) {
    if (Array.isArray(v)) for (const x of v) h.append(k, x); else h.set(k, v);
  }
  const noBody = method === 'HEAD' || [204, 304].includes(out.status) || (out.status >= 300 && out.status < 400 && !out.body);
  return new Response(noBody ? null : out.body, { status: out.status, headers: h });
}

const notFound = { status: 404, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: '{"error":"not_found"}' };
const serverError = { status: 500, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: '{"error":"server_error"}' };

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const p = url.pathname;
    // CF-Connecting-IP is set by Cloudflare from the connecting address and cannot be spoofed by the client.
    const ip = request.headers.get('cf-connecting-ip') || 'unknown';
    try {
      if (p === '/mcp' || p === '/api/mcp') {
        return send(handleHttp({ method: request.method, body: await readBody(request), ip }), request.method);
      }
      const route = liveRoute(p);
      if (route) {
        const query = Object.fromEntries(url.searchParams);
        const headers = Object.fromEntries(request.headers);
        const out = await handleLive({ method: request.method, route, query, body: await readBody(request), headers, ip }, { ...env, PUBLIC_BASE_URL: env.PUBLIC_BASE_URL || url.origin });
        return send(out, request.method);
      }
    } catch (e) {
      console.error('worker handler error', p, e?.name); // never the message: it could quote tenant data
      return send(serverError, request.method);
    }
    if (p.startsWith('/api/') || p.startsWith('/live/') || p.startsWith('/oauth/') || p.startsWith('/.well-known/')) return send(notFound, request.method);
    return env.ASSETS.fetch(request);
  },
};
