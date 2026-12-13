// AI-022: does a deployed /mcp serve this commit's map? Calls initialize and tools/list on <base>/mcp and compares
// serverInfo.map_version with mcp/data/map.json.gz (as committed) and the tool names with TOOLS in mcp/server.js and
// the tool table in mcp/README.md. Prints one line per check and, in Actions, a job summary; exits 1 on a mismatch.
//   node mcp/check_deploy.mjs https://workday-data-map.wdmap.workers.dev
// Used after every production deploy (deploy-cloudflare.yml), daily against production (e2e.yml), and in CI against
// a plain node server (mcp/test/node_http.test.mjs).
import { readFileSync, appendFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadMap, TOOLS } from './server.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));

/** What this checkout promises: the map version, the bundle's hash and the tool names (code and README). */
export function expected() {
  const gz = readFileSync(path.join(HERE, 'data', 'map.json.gz'));
  const readme = readFileSync(path.join(HERE, 'README.md'), 'utf8');
  const documented = [...readme.matchAll(/^\| `([a-z_]+)` \|/gm)].map((m) => m[1]);
  return {
    map_version: loadMap().version,
    bundle_sha256: createHash('sha256').update(gz).digest('hex').slice(0, 16),
    tools: TOOLS.map((t) => t.name).sort(),
    documented: [...new Set(documented)].sort(),
  };
}

async function rpc(url, method, params, fetchImpl) {
  const r = await fetchImpl(url, {
    method: 'POST',
    headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream', 'user-agent': 'workday-data-map-deploy-check/1.0' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
    signal: AbortSignal.timeout(20_000),
  });
  const text = await r.text();
  if (r.status !== 200) throw new Error(`${method}: HTTP ${r.status} ${text.slice(0, 200)}`);
  const body = JSON.parse(text);
  if (body.error) throw new Error(`${method}: ${JSON.stringify(body.error).slice(0, 200)}`);
  return body.result;
}

/** Returns { ok, checks: [{name, ok, want, got}], live: {...} }. */
export async function checkDeploy(base, { fetchImpl = globalThis.fetch, want = expected() } = {}) {
  const url = base.replace(/\/+$/, '') + '/mcp';
  const init = await rpc(url, 'initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'deploy-check', version: '1' } }, fetchImpl);
  const list = await rpc(url, 'tools/list', {}, fetchImpl);
  const live = { map_version: init?.serverInfo?.map_version ?? null, tools: (list?.tools || []).map((t) => t.name).sort() };
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const checks = [
    { name: 'map_version equals the committed mcp/data/map.json.gz', ok: live.map_version === want.map_version, want: want.map_version, got: live.map_version },
    { name: 'tool list equals TOOLS in mcp/server.js', ok: same(live.tools, want.tools), want: want.tools.join(', '), got: live.tools.join(', ') },
    { name: 'tool list equals the table in mcp/README.md', ok: same(live.tools, want.documented), want: want.documented.join(', '), got: live.tools.join(', ') },
  ];
  return { ok: checks.every((c) => c.ok), url, checks, live, want };
}

export function summary(r, sha = process.env.GITHUB_SHA || '') {
  const lines = [`## /mcp deploy check: ${r.ok ? 'matches this commit' : '**MISMATCH**'}`, '',
    `${r.url} at ${new Date().toISOString()}${sha ? `, commit ${sha.slice(0, 7)}` : ''}; bundle sha256 ${r.want.bundle_sha256}`, '',
    '| Check | Result | Expected | Live |', '|---|---|---|---|',
    ...r.checks.map((c) => `| ${c.name} | ${c.ok ? 'pass' : '**fail**'} | ${c.want} | ${c.got} |`)];
  return lines.join('\n') + '\n';
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const base = process.argv[2];
  if (!base) { console.error('usage: node mcp/check_deploy.mjs <base url>'); process.exit(2); }
  let r;
  try { r = await checkDeploy(base); } catch (e) {
    const msg = `/mcp at ${base} did not answer: ${e.message}`;
    console.error(`::error title=/mcp deploy check::${msg}`);
    if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, `## /mcp deploy check: **no answer**\n\n${msg}\n`);
    process.exit(1);
  }
  const s = summary(r);
  console.log(s);
  if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, s);
  if (!r.ok) {
    for (const c of r.checks.filter((x) => !x.ok)) console.error(`::error title=/mcp deploy check::${c.name}: expected ${c.want}, live ${c.got}`);
    process.exit(1);
  }
}
