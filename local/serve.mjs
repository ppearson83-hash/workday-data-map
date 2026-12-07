#!/usr/bin/env node
// Local viewer for the whole repo: `npm run local`, then open http://localhost:4000/hub
// Runs only on your machine (binds 127.0.0.1). It serves the full repo, including private
// files that the public site never serves (backlog/, blueprint/, docs/, kb/), so never
// deploy this file. The site serves only public/ from pipeline/publish.mjs (SEC-003).
//   /            data map explorer (index.html + app.js + data/)
//   /hub         index of every page and document
//   /backlog/status/   project status page
//   /mcp         the read-only map MCP server (mcp/node.js)
//   /private/activity  agents, delegated access and per-person timeline (ACT-005), built on request from the
//                capture or private store named by ACTIVITY_SOURCE; output goes to a temp folder, never the repo
//   /private/catalog-text.json  Workday's own column descriptions (MAP-032) from PIPELINE_SOURCE_DIR, shown in the
//                explorer under our summaries; the public site never has them
//   /private/apps.json  the owner's own apps linked to operations and tables (MAP-025), from APPS_LINKS
//   /private/underground.json  the implementer-only component list per service (MAP-040) from IMPLEMENTATION_CATALOG_DIR,
//                shown in the map's underground; the public site has counts only
//   /private/integrations.json  the tenant's own integrations (INTEGRATION_INVENTORY, written by integrations/build.py), pinned
//                to the underground stations they use
//   /api/nl2sql  plain-English SQL box; on only when ANTHROPIC_API_KEY is in your environment (nl2sql/server.mjs)
//   *.md         rendered as readable pages; folders get a file listing
import http from 'node:http';
import { createReadStream, statSync, readdirSync, readFileSync, mkdtempSync } from 'node:fs';
import { execFile } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import handler from '../mcp/node.js';
import { handleNl2Sql } from '../nl2sql/server.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PORT = Number(process.env.PORT || 4000);
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json',
  '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png', '.parquet': 'application/octet-stream',
  '.arrow': 'application/vnd.apache.arrow.stream', '.gz': 'application/gzip', '.csv': 'text/plain; charset=utf-8',
  '.sql': 'text/plain; charset=utf-8', '.py': 'text/plain; charset=utf-8', '.yaml': 'text/plain; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8', '.sh': 'text/plain; charset=utf-8' };
const SKIP = new Set(['node_modules', 'public', 'test-results', 'playwright-report']);

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const page = (title, body) => `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title><style>
:root{--bg:#fff;--fg:#1a1a1a;--mut:#666;--line:#e5e5e5;--code:#f5f5f4;--link:#1d4ed8}
@media (prefers-color-scheme:dark){:root{--bg:#111;--fg:#eee;--mut:#999;--line:#333;--code:#1c1c1c;--link:#93b4ff}}
body{background:var(--bg);color:var(--fg);font:15px/1.6 system-ui,sans-serif;max-width:920px;margin:0 auto;padding:24px 16px}
a{color:var(--link)}nav{color:var(--mut);font-size:13px;margin-bottom:16px}h1,h2,h3{line-height:1.25}
pre,code{background:var(--code);font:13px/1.5 ui-monospace,monospace}pre{padding:12px;overflow:auto;border-radius:6px}code{padding:1px 4px;border-radius:4px}pre code{padding:0}
table{border-collapse:collapse;display:block;overflow:auto}td,th{border:1px solid var(--line);padding:4px 8px;text-align:left}
ul.files{list-style:none;padding:0}ul.files li{padding:2px 0}.mut{color:var(--mut)}
</style></head><body><nav><a href="/hub">Hub</a> · <a href="/">Data map</a> · <a href="/backlog/status/">Project status</a></nav>${body}</body></html>`;

// Small Markdown renderer: headings, lists, code blocks, tables, links, bold, inline code.
function md(src) {
  const inline = (t) => esc(t).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, a, h) => `<a href="${/^(https?:|mailto:|[#/.]|[\w-]+(\/|\.|#|$))/i.test(h) && !/^[\w-]+:/.test(h.replace(/^(https?|mailto):/i, '')) ? h : '#'}">${a}</a>`);
  const out = []; const lines = src.split('\n'); let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) { const b = []; i++; while (i < lines.length && !/^```/.test(lines[i])) b.push(lines[i++]); i++; out.push(`<pre><code>${esc(b.join('\n'))}</code></pre>`); continue; }
    const h = /^(#{1,6})\s+(.*)/.exec(l); if (h) { out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); i++; continue; }
    if (/^\|/.test(l)) { const rows = []; while (i < lines.length && /^\|/.test(lines[i])) rows.push(lines[i++]);
      const cells = (r) => r.replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      const body = rows.filter((r) => !/^\|[\s:|-]+\|?$/.test(r));
      out.push('<table>' + body.map((r, n) => `<tr>${cells(r).map((c) => n ? `<td>${inline(c)}</td>` : `<th>${inline(c)}</th>`).join('')}</tr>`).join('') + '</table>'); continue; }
    if (/^\s*([-*]|\d+\.)\s+/.test(l)) { const ol = /^\s*\d+\./.test(l); const items = [];
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*([-*]|\d+\.)\s+/, ''));
      out.push(`<${ol ? 'ol' : 'ul'}>${items.map((t) => `<li>${inline(t)}</li>`).join('')}</${ol ? 'ol' : 'ul'}>`); continue; }
    if (!l.trim()) { i++; continue; }
    const p = []; while (i < lines.length && lines[i].trim() && !/^(#|```|\||\s*([-*]|\d+\.)\s)/.test(lines[i])) p.push(lines[i++]);
    if (!p.length) p.push(lines[i++]);
    out.push(`<p>${inline(p.join(' '))}</p>`);
  }
  return out.join('\n');
}

function listing(rel, dir) {
  const items = readdirSync(dir, { withFileTypes: true }).filter((d) => !d.name.startsWith('.') && !SKIP.has(d.name))
    .sort((a, b) => (b.isDirectory() - a.isDirectory()) || a.name.localeCompare(b.name));
  const base = rel.endsWith('/') ? rel : rel + '/';
  return page(rel, `<h1>${esc(rel)}</h1><ul class="files">${rel !== '/' ? '<li><a href="../">../</a></li>' : ''}${items.map((d) =>
    `<li><a href="${esc(base + encodeURIComponent(d.name))}${d.isDirectory() ? '/' : ''}">${esc(d.name)}${d.isDirectory() ? '/' : ''}</a></li>`).join('')}</ul>`);
}

// ACT-005: per-person data, so local only. ACTIVITY_SOURCE is a capture.json or a private store folder
// (the daily timeline store); activity/build.py refuses to write real output inside the repo.
const ACTIVITY_OUT = mkdtempSync(path.join(os.tmpdir(), 'wdmap-activity-'));
function activityPage(res) {
  const src = process.env.ACTIVITY_SOURCE;
  const help = (msg) => { res.writeHead(200, { 'content-type': TYPES['.html'], 'cache-control': 'no-store' });
    res.end(page('Agents and activity', `<h1>Agents and activity</h1><p>${msg}</p><p>Start the viewer with <code>ACTIVITY_SOURCE=&lt;private store or capture.json&gt; npm run local</code>. ` +
      `For made-up sample data use <code>ACTIVITY_SOURCE=activity/fixtures/synthetic_capture.json</code>.</p>`)); };
  if (!src) return help('No capture is set, so there is nothing to show.');
  execFile('python3', ['-m', 'activity.build', path.resolve(ROOT, src), '--out', ACTIVITY_OUT], { cwd: ROOT, timeout: 120000 }, (err, _out, stderr) => {
    if (err) return help(`The build failed: <code>${esc(String(stderr || err.message).trim().split('\n').pop())}</code>`);
    res.writeHead(200, { 'content-type': TYPES['.html'], 'cache-control': 'no-store' });
    res.end(readFileSync(path.join(ACTIVITY_OUT, 'activity.html')));
  });
}

const HUB = [
  ['Pages', [['/private/activity', 'Agents and activity', 'Workday agents in use, delegated API access and a per-person timeline (private, local only)'],['/', 'Data map explorer', 'tables, columns, relationships, domains and APIs (DuckDB in the browser)'],
    ['/backlog/status/', 'Project status', 'backlog progress, workstreams and what is waiting on you'],
    ['/mcp', 'Map MCP endpoint', 'the read-only MCP server (POST JSON-RPC; used by Claude, not a page)']]],
  ['Docs', [['/README.md', 'README'], ['/docs/PLAYBOOK.md', 'Playbook'], ['/docs/BUILD_LOG.md', 'Build log'], ['/LESSONS.md', 'Lessons learned'],
    ['/BACKLOG.md', 'Backlog (full list)'], ['/backlog/OPERATING_MODEL.md', 'Operating model']]],
  ['Tenant health', [['/backlog/health/README.md', 'Health module'], ['/backlog/health/SCORE.md', 'Score design'], ['/backlog/health/checks/', 'Check definitions']]],
  ['Blueprints', [['/blueprint/README.md', 'Blueprint overview'], ['/blueprint/hr/', 'HR'], ['/blueprint/finance/', 'Finance'], ['/blueprint/psa/', 'PSA'], ['/blueprint/check/collisions.md', 'Schema collision check']]],
  ['Other', [['/mcp/LIVE.md', 'Live tenant MCP'], ['/engine/', 'Integration engine'], ['/kb/', 'Knowledge-base tooling'], ['/', 'Browse the whole repo', '', '/?files']]],
];
const hub = () => page('Workday data map, local', `<h1>Workday data map, local</h1><p class="mut">Everything in your copy of the repo, served from ${esc(ROOT)}. Pull the latest with <code>git pull</code>, then reload.</p>` +
  HUB.map(([h, rows]) => `<h2>${h}</h2><ul>${rows.filter(([u]) => exists(u)).map(([u, t, d, href]) => `<li><a href="${href || u}">${t}</a>${d ? ` <span class="mut">${d}</span>` : ''}</li>`).join('')}</ul>`).join(''));
function exists(u) { try { statSync(path.join(ROOT, u.split('?')[0])); return true; } catch { return u === '/mcp' || u === '/private/activity'; } }

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (url.pathname === '/mcp' || url.pathname === '/api/mcp') return handler(req, res);
  if (url.pathname === '/api/nl2sql') {
    let body = '';
    for await (const c of req) { body += c; if (body.length > 4000) break; }
    const out = await handleNl2Sql({ method: req.method, body }, { ANTHROPIC_API_KEY: process.env.ANTHROPIC_API_KEY, NL2SQL_CLAUDE_MODEL: process.env.NL2SQL_CLAUDE_MODEL });
    res.writeHead(out.status, out.headers); return res.end(out.body);
  }
  const send = (code, type, body) => { res.writeHead(code, { 'content-type': type }); res.end(body); };
  if (url.pathname === '/health' || url.pathname === '/health/') {
    res.writeHead(302, { Location: 'https://workday-data-map.wdmap.workers.dev/health', 'Cache-Control': 'no-store' });
    return res.end();
  }
  if (url.pathname === '/hub' || url.pathname === '/hub/') return send(200, TYPES['.html'], hub());
  if (url.pathname === '/private/activity' || url.pathname === '/private/activity/') return activityPage(res);
  // MAP-032: Workday's own column text, from the private store only (pipeline/run.sh writes it beside the exports).
  // The public site carries our summaries; the explorer shows this text under them when it is served here.
  if (url.pathname === '/private/catalog-text.json') {
    const f = process.env.PIPELINE_SOURCE_DIR && path.join(process.env.PIPELINE_SOURCE_DIR, 'catalog_descriptions.json');
    try { return send(200, TYPES['.json'], readFileSync(f)); } catch { return send(404, 'text/plain', 'set PIPELINE_SOURCE_DIR to the private store'); }
  }
  if (url.pathname === '/private/integrations.json') {
    const f = process.env.INTEGRATION_INVENTORY;
    try { return send(200, TYPES['.json'], readFileSync(f)); } catch { return send(404, 'text/plain', 'set INTEGRATION_INVENTORY to the private integrations overlay.json (integrations/build.py)'); }
  }
  // MAP-025: the owner's own apps and the operations they call (appmap/apps.py scan writes apps_links.json privately)
  if (url.pathname === '/private/apps.json') {
    const f = process.env.APPS_LINKS;
    try { return send(200, TYPES['.json'], readFileSync(f)); } catch { return send(404, 'text/plain', 'set APPS_LINKS to the private apps_links.json (appmap/apps.py scan)'); }
  }
  if (url.pathname === '/private/underground.json') {
    const f = process.env.IMPLEMENTATION_CATALOG_DIR && path.join(process.env.IMPLEMENTATION_CATALOG_DIR, 'underground_detail.json');
    try { return send(200, TYPES['.json'], readFileSync(f)); } catch { return send(404, 'text/plain', 'set IMPLEMENTATION_CATALOG_DIR to the private implementation catalogue (run underground/implementer.py first)'); }
  }
  let rel; try { rel = decodeURIComponent(url.pathname); } catch { return send(400, 'text/plain', 'bad request'); }
  const file = path.resolve(ROOT, '.' + rel);
  const parts = path.relative(ROOT, file).split(path.sep);
  if ((file !== ROOT && !file.startsWith(ROOT + path.sep)) || parts.some((p) => p.startsWith('.') || SKIP.has(p))) return send(404, 'text/plain', 'not found');
  let st; try { st = statSync(file); } catch { return send(404, TYPES['.html'], page('Not found', `<h1>Not found</h1><p>${esc(rel)} is not in this repo. Try the <a href="/hub">hub</a>.</p>`)); }
  if (st.isDirectory()) {
    if (!rel.endsWith('/')) { res.writeHead(301, { location: rel + '/' }); return res.end(); }
    const idx = path.join(file, 'index.html');
    if (!url.searchParams.has('files')) { try { statSync(idx); return serveFile(req, res, idx, statSync(idx)); } catch {} }
    return send(200, TYPES['.html'], listing(rel, file));
  }
  if (file.endsWith('.md') && !url.searchParams.has('raw')) return send(200, TYPES['.html'], page(path.basename(file), md(readFileSync(file, 'utf8'))));
  return serveFile(req, res, file, st);
}).listen(PORT, '127.0.0.1', () => console.log(`\nWorkday data map running locally.\n  Hub:            http://localhost:${PORT}/hub\n  Data map:       http://localhost:${PORT}/\n  Project status: http://localhost:${PORT}/backlog/status/\nPress Ctrl+C to stop.\n`));

function serveFile(req, res, file, st) {
  // DuckDB-WASM reads Parquet with HTTP range requests.
  const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range || '');
  const headers = { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream', 'accept-ranges': 'bytes', 'cache-control': 'no-cache' };
  if (range) {
    const start = range[1] === '' ? Math.max(0, st.size - Number(range[2])) : Number(range[1]);
    const end = range[1] !== '' && range[2] !== '' ? Math.min(Number(range[2]), st.size - 1) : st.size - 1;
    if (start > end || start >= st.size) { res.writeHead(416, { 'content-range': `bytes */${st.size}` }); return res.end(); }
    res.writeHead(206, { ...headers, 'content-range': `bytes ${start}-${end}/${st.size}`, 'content-length': end - start + 1 });
    return req.method === 'HEAD' ? res.end() : createReadStream(file, { start, end }).pipe(res);
  }
  res.writeHead(200, { ...headers, 'content-length': st.size });
  return req.method === 'HEAD' ? res.end() : createReadStream(file).pipe(res);
}
