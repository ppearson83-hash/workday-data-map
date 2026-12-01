// Vercel serverless entry for the read-only map MCP server (POST /mcp or /api/mcp).
import { handleHttp, loadMap } from '../mcp/server.js';

loadMap(); // warm the bundle at cold start

export default async function handler(req, res) {
  let body = req.body;
  if (body === undefined && req.method === 'POST') {
    const chunks = []; let n = 0;
    for await (const c of req) { n += c.length; if (n > 64_000) break; chunks.push(c); }
    body = n > 64_000 ? 'x'.repeat(64_001) : Buffer.concat(chunks).toString('utf8'); // oversize -> 413
  }
  // On Vercel, x-real-ip / x-vercel-forwarded-for are set by the platform from the connecting address.
  const ip = String(req.headers['x-real-ip'] || req.headers['x-vercel-forwarded-for'] || req.headers['x-forwarded-for'] || '').split(',')[0].trim() || 'unknown';
  const out = handleHttp({ method: req.method, body, ip });
  for (const [k, v] of Object.entries(out.headers)) res.setHeader(k, v);
  res.statusCode = out.status;
  res.end(out.body);
}
