// The public read-only map MCP endpoint answers JSON-RPC over HTTP POST /mcp.
import { test, expect } from '@playwright/test';

const SOURCES = ['catalog', 'public_api_directory', 'workday_docs', 'inferred'];
const TOOLS = ['find_object', 'describe_table', 'trace_chain', 'list_operations_for', 'who_can_see', 'compare_to_target_schema', 'list_checks', 'explain_check', 'search_map'];
let id = 1;
async function rpc(request, method, params) {
  const res = await request.post('/mcp', {
    headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream' },
    data: { jsonrpc: '2.0', id: id++, method, params },
  });
  expect(res.status(), await res.text()).toBe(200);
  const body = await res.json();
  expect(body.error, JSON.stringify(body.error)).toBeUndefined();
  return body.result;
}
function rowsOf(result) {
  expect(result.isError).toBe(false);
  const payload = result.structuredContent ?? JSON.parse(result.content[0].text);
  return payload.rows;
}

test('initialize names the server', async ({ request }) => {
  const r = await rpc(request, 'initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'e2e', version: '1' } });
  expect(r.serverInfo.name).toBe('workday-data-map');
});

test('tools/list returns the documented read-only tools', async ({ request }) => {
  const r = await rpc(request, 'tools/list', {});
  expect(r.tools.map(t => t.name).sort()).toEqual([...TOOLS].sort());
});

test('find_object returns rows tagged with a known source', async ({ request }) => {
  const rows = rowsOf(await rpc(request, 'tools/call', { name: 'find_object', arguments: { query: 'worker' } }));
  expect(rows.length).toBeGreaterThan(0);
  for (const row of rows) {
    expect(row.id).toBeTruthy();
    expect(SOURCES).toContain(row.source);
  }
});

test('describe_table returns tagged columns for a hub table', async ({ request }) => {
  const found = rowsOf(await rpc(request, 'tools/call', { name: 'find_object', arguments: { query: 'worker', kinds: ['table'] } }));
  expect(found.length).toBeGreaterThan(0);
  const rows = rowsOf(await rpc(request, 'tools/call', { name: 'describe_table', arguments: { table: found[0].id } }));
  expect(rows.length).toBeGreaterThan(0);
  for (const row of rows) expect(SOURCES).toContain(row.source);
});

test('GET /mcp is not a data endpoint', async ({ request }) => {
  const res = await request.get('/mcp');
  expect(res.status()).toBeGreaterThanOrEqual(400);
});
