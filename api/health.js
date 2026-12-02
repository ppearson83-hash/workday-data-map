// Vercel serverless entry for the private, signed-in Tenant health page. Routes arrive via vercel.json rewrites as
// /api/health?route=<page|run|score|signout>; the Workday callback stays on /oauth/workday/callback (api/live.js hands
// health sign-ins to health/auth.mjs). See health/README.md.
import { handleHealth } from '../health/server.mjs';

const ROUTES = new Set(['page', 'run', 'score', 'signout']);
const PATHS = { '/health': 'page', '/health/': 'page', '/health/run': 'run', '/health/score': 'score', '/health/signout': 'signout' };

export default async function handler(req, res) {
  const url = new URL(req.url, 'http://x');
  const route = String(req.query?.route || url.searchParams.get('route') || PATHS[url.pathname] || '');
  let body;
  if (req.method === 'POST') {
    const chunks = []; let n = 0;
    for await (const c of req) { n += c.length; if (n > 200_000) break; chunks.push(c); }
    body = n > 200_000 ? 'x'.repeat(200_001) : Buffer.concat(chunks).toString('utf8');
  }
  const ip = String(req.headers['x-real-ip'] || req.headers['x-vercel-forwarded-for'] || req.headers['x-forwarded-for'] || '').split(',')[0].trim() || 'unknown';
  let out;
  try {
    out = ROUTES.has(route)
      ? await handleHealth({ method: req.method, route, query: {}, body, headers: req.headers, ip }, process.env)
      : { status: 404, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: '{"error":"not_found"}' };
  } catch (e) {
    console.error('health handler error', route, e?.name); // never the message: it could quote tenant data
    out = { status: 500, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: '{"error":"server_error"}' };
  }
  for (const [k, v] of Object.entries(out.headers)) res.setHeader(k, v);
  res.statusCode = out.status;
  res.end(req.method === 'HEAD' ? '' : out.body);
}
