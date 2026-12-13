// AI-022: the map MCP runs off the hosting platform. mcp/server.js is served by a plain node http server (mcp/node.js,
// no Cloudflare or Vercel packages), and the deploy check (mcp/check_deploy.mjs) and every tool are exercised over HTTP.
import test, { after, before } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import handler from '../node.js';
import { checkDeploy, expected, summary } from '../check_deploy.mjs';

const MCP = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
let server, base;
before(async () => {
  server = http.createServer((req, res) => (new URL(req.url, 'http://x').pathname === '/mcp' ? handler(req, res) : (res.statusCode = 404, res.end())));
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${server.address().port}`;
});
after(() => server.close());

let id = 1;
async function rpc(method, params) {
  const r = await fetch(base + '/mcp', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ jsonrpc: '2.0', id: id++, method, params }) });
  assert.equal(r.status, 200);
  const b = await r.json();
  assert.equal(b.error, undefined, JSON.stringify(b.error));
  return b.result;
}

test('mcp/node.js and server.js import nothing from a hosting platform', () => {
  const seen = new Set(), stack = ['node.js'];
  while (stack.length) {
    const f = stack.pop(); if (seen.has(f)) continue; seen.add(f);
    const src = readFileSync(path.join(MCP, f), 'utf8');
    for (const [, spec] of src.matchAll(/(?:^|\n)\s*import[^'"]*['"]([^'"]+)['"]/g)) {
      assert.ok(!/wrangler|cloudflare|vercel/i.test(spec), `${f} imports ${spec}`);
      if (spec.startsWith('./')) stack.push(path.normalize(spec));
      else assert.ok(spec.startsWith('node:'), `${f} imports a package (${spec}); the plain-node server must need none`);
    }
  }
  assert.ok(seen.has('server.js'));
});

test('the deploy check passes against the plain node server', async () => {
  const r = await checkDeploy(base);
  assert.ok(r.ok, summary(r));
  assert.equal(r.live.map_version, expected().map_version);
});

test('every tool answers over HTTP from the plain node server', async () => {
  const tools = (await rpc('tools/list', {})).tools.map((t) => t.name);
  const args = {
    find_object: { query: 'worker' }, describe_table: { table: 'worker' }, trace_chain: { start: 'Hire' },
    list_operations_for: { target: 'worker' }, who_can_see: { target: 'worker' }, compare_to_target_schema: { workday_table: 'worker' },
    list_checks: {}, explain_check: { check_id: 'ORG-01' }, search_map: { query: 'worker phone' },
  };
  assert.deepEqual(tools.sort(), Object.keys(args).sort());
  for (const name of tools) {
    const r = await rpc('tools/call', { name, arguments: args[name] });
    assert.equal(r.isError, false, `${name}: ${JSON.stringify(r).slice(0, 300)}`);
  }
});

test('a stale or different deployment fails the check, naming what differs', async () => {
  const want = expected();
  const fake = (version, tools) => async (_u, init) => {
    const m = JSON.parse(init.body).method;
    const result = m === 'initialize' ? { serverInfo: { name: 'workday-data-map', map_version: version } } : { tools: tools.map((name) => ({ name })) };
    return new Response(JSON.stringify({ jsonrpc: '2.0', id: 1, result }), { status: 200 });
  };
  let r = await checkDeploy('https://example.invalid', { fetchImpl: fake('map-0000000000', want.tools) });
  assert.equal(r.ok, false);
  assert.deepEqual(r.checks.filter((c) => !c.ok).map((c) => c.name), ['map_version equals the committed mcp/data/map.json.gz']);
  r = await checkDeploy('https://example.invalid', { fetchImpl: fake(want.map_version, [...want.tools, 'write_tenant']) });
  assert.equal(r.checks.filter((c) => !c.ok).length, 2);
  assert.match(summary(r), /MISMATCH/);
});
