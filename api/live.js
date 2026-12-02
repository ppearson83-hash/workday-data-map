// Vercel serverless entry for the live, sign-in-protected tenant MCP endpoint and its OAuth routes.
// Routes arrive via vercel.json rewrites as /api/live?route=<name>; see mcp/LIVE.md.
import { handleLive, config } from '../mcp/live.js';
import { isHealthState, healthCallback } from '../health/auth.mjs';
import { loadMap } from '../mcp/server.js';

loadMap(); // warm the bundle at cold start
const ROUTES = new Set(['mcp', 'register', 'authorize', 'callback', 'token', 'as-metadata', 'pr-metadata']);

const PATHS = { '/live/mcp': 'mcp', '/oauth/register': 'register', '/oauth/authorize': 'authorize', '/oauth/workday/callback': 'callback', '/oauth/token': 'token' };
function byPath(p) {
  if (PATHS[p]) return PATHS[p];
  if (p.startsWith('/.well-known/oauth-authorization-server') || p === '/.well-known/openid-configuration') return 'as-metadata';
  if (p.startsWith('/.well-known/oauth-protected-resource')) return 'pr-metadata';
  return '';
}

export default async function handler(req, res) {
  const url = new URL(req.url, 'http://x');
  const query = Object.fromEntries(url.searchParams);
  const route = String(req.query?.route || query.route || byPath(url.pathname));
  delete query.route;
  let body;
  try { body = req.body; } catch { body = '\u0000invalid'; } // Vercel parses JSON/form bodies lazily and throws on bad JSON
  if (body === undefined && req.method === 'POST') {
    const chunks = []; let n = 0;
    for await (const c of req) { n += c.length; if (n > 64_000) break; chunks.push(c); }
    body = n > 64_000 ? 'x'.repeat(64_001) : Buffer.concat(chunks).toString('utf8');
  }
  const ip = String(req.headers['x-real-ip'] || req.headers['x-vercel-forwarded-for'] || req.headers['x-forwarded-for'] || '').split(',')[0].trim() || 'unknown';
  let out;
  try {
    // The Tenant health page (/health) signs in through the same Workday callback; its state is a sealed 'hstate'.
    if (route === 'callback' && isHealthState(config(), query.state)) out = await healthCallback({ query, headers: req.headers, ip }, config());
    else out = ROUTES.has(route)
      ? await handleLive({ method: req.method, route, query, body, headers: req.headers, ip })
      : { status: 404, headers: { 'Content-Type': 'application/json' }, body: '{"error":"not_found"}' };
  } catch (e) {
    console.error('live handler error', route, e?.message);
    out = { status: 500, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: '{"error":"server_error"}' };
  }
  for (const [k, v] of Object.entries(out.headers)) res.setHeader(k, v);
  res.statusCode = out.status;
  res.end(out.body);
}
