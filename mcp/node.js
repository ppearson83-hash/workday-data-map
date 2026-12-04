// Node http adapter for the read-only map MCP server (POST /mcp), used by the local viewer (local/serve.mjs) and the
// Playwright server (e2e/serve.mjs). The site itself serves /mcp from the Cloudflare Worker (worker/index.js).
import { handleHttp, loadMap, clientKey } from './server.js';

loadMap(); // warm the bundle at cold start

export default async function handler(req, res) {
  let body = req.body;
  if (body === undefined && req.method === 'POST') {
    const chunks = []; let n = 0;
    for await (const c of req) { n += c.length; if (n > 64_000) break; chunks.push(c); }
    body = n > 64_000 ? 'x'.repeat(64_001) : Buffer.concat(chunks).toString('utf8'); // oversize -> 413
  }
  // Only a proxy-set x-real-ip is read; x-forwarded-for never is (SEC-017).
  const ip = clientKey(req.headers, 'node');
  const out = handleHttp({ method: req.method, body, ip });
  console.log(JSON.stringify(out.log));
  for (const [k, v] of Object.entries(out.headers)) res.setHeader(k, v);
  res.statusCode = out.status;
  res.end(out.body);
}
