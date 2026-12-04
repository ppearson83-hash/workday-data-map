// Local stand-in for the deployed site, used by the Playwright smoke tests on pull requests:
// serves public/ (or the repo root) as static files and routes /mcp and /api/mcp to the map MCP server.
import http from 'node:http';
import { createReadStream, statSync, existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import handler from '../mcp/node.js';

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
// After SEC-003 the site serves only public/ (built from pipeline/publish.json); mirror that when it exists.
const ROOT = process.env.STATIC_ROOT ? path.resolve(process.env.STATIC_ROOT) : existsSync(path.join(REPO, 'public')) ? path.join(REPO, 'public') : REPO;
const PORT = Number(process.env.PORT || 4173);
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json',
  '.css': 'text/css', '.md': 'text/markdown; charset=utf-8', '.svg': 'image/svg+xml', '.parquet': 'application/octet-stream',
  '.arrow': 'application/vnd.apache.arrow.stream', '.gz': 'application/gzip', '.csv': 'text/csv' };

// SEC-013: apply the '/*' rules of public/_headers (written by pipeline/publish.mjs from publish.json), as Cloudflare does, so the tests run under the real Content-Security-Policy.
const HEADERS = {};
{
  const f = existsSync(path.join(ROOT, '_headers')) ? path.join(ROOT, '_headers') : path.join(REPO, '_headers');
  if (existsSync(f)) {
    let on = false;
    for (const line of readFileSync(f, 'utf8').split('\n')) {
      if (!line.trim() || line.trim().startsWith('#')) continue;
      if (!/^\s/.test(line)) { on = line.trim() === '/*'; continue; }
      const i = line.indexOf(':');
      if (on && i > 0) HEADERS[line.slice(0, i).trim().toLowerCase()] = line.slice(i + 1).trim();
    }
  }
}

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname === '/mcp' || url.pathname === '/api/mcp') return handler(req, res);
  let rel;
  try { rel = decodeURIComponent(url.pathname); } catch { res.writeHead(400, { 'content-type': 'text/plain' }); return res.end('bad request'); }
  if (rel.endsWith('/')) rel += 'index.html';
  const file = path.resolve(ROOT, '.' + rel);
  const inside = file.startsWith(ROOT + path.sep);
  const hidden = path.relative(ROOT, file).split(path.sep).some(p => p.startsWith('.') || p === 'node_modules');
  let st; try { st = inside && !hidden && statSync(file); } catch { st = null; }
  if (!st || !st.isFile()) { res.writeHead(404, { 'content-type': 'text/plain' }); return res.end('not found'); }
  // DuckDB-WASM reads Parquet with HTTP range requests.
  const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range || '');
  const headers = { ...HEADERS, 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'accept-ranges': 'bytes' };
  if (range) {
    let start = range[1] === '' ? Math.max(0, st.size - Number(range[2])) : Number(range[1]);
    let end = range[1] !== '' && range[2] !== '' ? Math.min(Number(range[2]), st.size - 1) : st.size - 1;
    if (start > end || start >= st.size) { res.writeHead(416, { 'content-range': `bytes */${st.size}` }); return res.end(); }
    res.writeHead(206, { ...headers, 'content-range': `bytes ${start}-${end}/${st.size}`, 'content-length': end - start + 1 });
    return req.method === 'HEAD' ? res.end() : createReadStream(file, { start, end }).pipe(res);
  }
  res.writeHead(200, { ...headers, 'content-length': st.size });
  return req.method === 'HEAD' ? res.end() : createReadStream(file).pipe(res);
}).listen(PORT, '127.0.0.1', () => console.log(`serving ${ROOT} on http://127.0.0.1:${PORT}`));
