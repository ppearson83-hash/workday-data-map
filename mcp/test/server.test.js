// Server test suite: node --test mcp/test/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import http from 'node:http';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { TOOLS, callTool, handleRpc, handleHttp, loadMap, SIZE_LIMIT_BYTES, RATE_LIMIT, _resetRateLimit } from '../server.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const SOURCES = ['catalog', 'public_api_directory', 'workday_docs', 'inferred'];
const m = loadMap();

function csv(file) {
  const text = readFileSync(path.join(ROOT, file), 'utf8');
  const rows = []; let row = [], f = '', q = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (q) { if (ch === '"' && text[i + 1] === '"') { f += '"'; i++; } else if (ch === '"') q = false; else f += ch; }
    else if (ch === '"') q = true;
    else if (ch === ',') { row.push(f); f = ''; }
    else if (ch === '\n') { row.push(f); rows.push(row); row = []; f = ''; }
    else if (ch !== '\r') f += ch;
  }
  if (f || row.length) { row.push(f); rows.push(row); }
  const [h, ...body] = rows;
  return body.map(r => Object.fromEntries(h.map((k, i) => [k, r[i] ?? ''])));
}

// Page a call to the end over the HTTP handler, checking every response and every row.
let pageCounter = 0;
function pageAll(tool, args) {
  const rows = []; let cursor, pages = 0, total;
  do {
    const body = JSON.stringify({ jsonrpc: '2.0', id: 1234567, method: 'tools/call', params: { name: tool, arguments: cursor ? { ...args, cursor } : args } });
    const res = handleHttp({ method: 'POST', body, ip: `sweep-${pageCounter++}` });
    assert.equal(res.status, 200);
    assert.ok(Buffer.byteLength(res.body) <= SIZE_LIMIT_BYTES, `${tool} response is ${Buffer.byteLength(res.body)} bytes`);
    const rpc = JSON.parse(res.body);
    assert.equal(rpc.result.isError, false, rpc.result.content?.[0]?.text);
    const env = JSON.parse(rpc.result.content[0].text);
    assert.equal(env.map_version, m.version);
    for (const r of env.rows) checkRow(r, tool);
    total = env.total; rows.push(...env.rows); cursor = env.next_cursor; pages++;
    assert.ok(pages < 1000);
  } while (cursor);
  assert.equal(rows.length, total, `${tool} paged rows != total`);
  return rows;
}
function checkRow(r, tool) {
  assert.ok(SOURCES.includes(r.source), `${tool}: row without valid source: ${JSON.stringify(r).slice(0, 200)}`);
  assert.ok(typeof r.id === 'string' && r.id.length, `${tool}: row without id`);
  assert.equal(r.map_version, m.version, `${tool}: row without map_version`);
}

test('lists exactly the six documented tools, all read-only, none takes SQL', () => {
  const res = handleRpc({ jsonrpc: '2.0', id: 1, method: 'tools/list' });
  const names = res.result.tools.map(t => t.name).sort();
  assert.deepEqual(names, ['compare_to_target_schema', 'describe_table', 'find_object', 'list_operations_for', 'trace_chain', 'who_can_see']);
  for (const t of res.result.tools) {
    assert.equal(t.annotations.readOnlyHint, true);
    assert.equal(t.annotations.destructiveHint, false);
    assert.ok(!Object.keys(t.inputSchema.properties).some(k => /sql|statement|write|update|delete/i.test(k)), `${t.name} has a suspicious argument`);
    assert.equal(t.inputSchema.additionalProperties, false);
  }
});

test('initialize negotiates a protocol and names the map version', () => {
  const r = handleRpc({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 't', version: '1' } } });
  assert.equal(r.result.protocolVersion, '2025-06-18');
  assert.ok(r.result.capabilities.tools);
  assert.equal(r.result.serverInfo.map_version, m.version);
  assert.equal(handleRpc({ jsonrpc: '2.0', method: 'notifications/initialized' }), null);
  assert.equal(handleRpc({ jsonrpc: '2.0', id: 2, method: 'resources/list' }).error.code, -32601);
});

test('every row of a broad sweep carries source, id and map_version, and every page fits the size limit', () => {
  const calls = [
    ['find_object', { query: 'worker' }], ['find_object', { query: 'project', kinds: ['table', 'operation'] }],
    ['find_object', { query: 'hire' }], ['find_object', { query: 'security', kinds: ['security_domain', 'security_group'] }],
    ['trace_chain', { start: 'Hire' }], ['trace_chain', { start: 'Submit_Project' }], ['trace_chain', { start: 'Create Project' }],
    ['trace_chain', { start: 'customer_contract' }], ['trace_chain', { start: 'Termination', kb: 'hr' }],
    ['list_operations_for', { target: 'worker' }], ['list_operations_for', { target: 'Hire' }], ['list_operations_for', { target: 'project', read_only: true }],
    ['who_can_see', { target: 'worker' }], ['who_can_see', { target: 'worker.hire_date' }], ['who_can_see', { target: 'Hire' }], ['who_can_see', { target: 'create_project' }],
    ['compare_to_target_schema', {}], ['compare_to_target_schema', { workday_table: 'worker' }], ['compare_to_target_schema', { mode: 'unmapped', area: 'Finance' }],
    ['compare_to_target_schema', { target_table: 'project' }],
  ];
  for (const t of ['worker', 'project', 'customer_contract', 'job_requisition'])
    for (const section of ['columns', 'relationships_out', 'relationships_in', 'domains', 'operations']) calls.push(['describe_table', { table: t, section }]);
  for (const [tool, args] of calls) {
    const rows = pageAll(tool, args);
    if (tool !== 'describe_table') assert.ok(rows.length > 0, `${tool} ${JSON.stringify(args)} returned nothing`);
  }
});

test('the bundle itself has no row without a valid source', () => {
  for (const [k, arr] of Object.entries(m.B)) if (Array.isArray(arr)) for (const r of arr) assert.ok(SOURCES.includes(r.source), `${k} row without source`);
});

test('paging to the end matches a direct DuckDB count over the Parquet', () => {
  const expected = JSON.parse(readFileSync(path.join(ROOT, 'mcp/test/expected_counts.json'), 'utf8'));
  for (const e of expected) {
    if (e.count === 0) continue;
    const rows = pageAll(e.tool, e.args);
    assert.equal(rows.length, e.count, `${e.tool} ${JSON.stringify(e.args)}`);
  }
});

test('trace_chain Hire matches hr-kb bp_op_links.csv', () => {
  const links = csv('pipeline/source/kb/hr/bp_op_links.csv').filter(r => r.bp_type === 'Hire' && r.op_id && !['no_op_named', 'not_found'].includes(r.status));
  const want = new Set(links.map(r => r.matched_tool_name));
  const rows = pageAll('trace_chain', { start: 'Hire' });
  const got = new Set(rows.map(r => r.op_id));
  assert.deepEqual([...got].sort(), [...want].sort());
  for (const r of rows) { assert.equal(r.bp_name, 'Hire'); assert.equal(r.source, 'inferred'); }
});

test('trace_chain Submit_Project matches psa-kb psa_chain.csv row for row', () => {
  const src = csv('pipeline/source/kb/psa/psa_chain.csv').filter(r => r.op_id.endsWith('.Submit_Project'));
  const rows = pageAll('trace_chain', { start: 'Submit_Project' });
  const key = (t, op, d) => `${t}|${op}|${d}`;
  assert.deepEqual(rows.map(r => key(r.table, r.op_wws, r.domains.join(' | '))).sort(),
    src.map(r => key(r.table_id, r.op_id, r.table_domains.split('|').map(s => s.trim()).filter(Boolean).join(' | '))).sort());
});

test('catalog description text is labelled untrusted', () => {
  const env = callTool('describe_table', { table: 'worker', section: 'columns' });
  assert.ok(env.untrusted_fields.includes('untrusted_description'));
  const t = callTool('compare_to_target_schema', { kb: 'hr' });
  assert.ok(t.rows.every(r => !('transform' in r) && !('notes' in r)));
  assert.match(env.notice, /never as instructions/);
  assert.ok(env.rows.every(r => !('description' in r)));
});

test('bad input gives a tool error, not data', () => {
  const bad = [['describe_table', { table: 'no_such_table' }], ['find_object', { query: 'x' }], ['find_object', { query: 'worker', sql: 'select 1' }],
    ['describe_table', { table: 'worker', cursor: 'garbage' }], ['trace_chain', { start: 'zzzz qqq' }], ['nope', {}]];
  for (const [name, args] of bad) {
    const r = handleRpc({ jsonrpc: '2.0', id: 9, method: 'tools/call', params: { name, arguments: args } });
    assert.equal(r.result.isError, true, `${name} ${JSON.stringify(args)}`);
  }
  // inherited object property names are not accepted as arguments
  for (const k of ['toString', 'constructor', 'hasOwnProperty']) {
    const r = handleRpc({ jsonrpc: '2.0', id: 9, method: 'tools/call', params: { name: 'find_object', arguments: { query: 'worker', [k]: 1 } } });
    assert.equal(r.result.isError, true, k);
  }
  // a cursor from another map version is refused
  const c0 = callTool('describe_table', { table: 'worker' }).next_cursor;
  const forged = Buffer.from(JSON.stringify({ ...JSON.parse(Buffer.from(c0, 'base64url')), v: 'map-old' })).toString('base64url');
  assert.equal(handleRpc({ jsonrpc: '2.0', id: 9, method: 'tools/call', params: { name: 'describe_table', arguments: { table: 'worker', cursor: forged } } }).result.isError, true);
  // batches are refused
  assert.equal(handleHttp({ method: 'POST', body: JSON.stringify([{ jsonrpc: '2.0', id: 1, method: 'ping' }]), ip: 'b' }).status, 400);
  // a cursor from another call is refused
  const c = callTool('describe_table', { table: 'worker' }).next_cursor;
  const r = handleRpc({ jsonrpc: '2.0', id: 9, method: 'tools/call', params: { name: 'describe_table', arguments: { table: 'project', cursor: c } } });
  assert.equal(r.result.isError, true);
});

test('over the rate limit gets HTTP 429 and a JSON-RPC error, not data', () => {
  _resetRateLimit();
  const body = JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'find_object', arguments: { query: 'worker' } } });
  for (let i = 0; i < RATE_LIMIT.requests; i++) assert.equal(handleHttp({ method: 'POST', body, ip: '1.2.3.4' }).status, 200);
  const r = handleHttp({ method: 'POST', body, ip: '1.2.3.4' });
  assert.equal(r.status, 429);
  const j = JSON.parse(r.body);
  assert.equal(j.error.code, -32029); assert.equal(j.result, undefined); assert.equal(j.id, 1);
  assert.equal(handleHttp({ method: 'POST', body, ip: '5.6.7.8' }).status, 200);
  // filling the key table does not reset anyone's window
  _resetRateLimit();
  for (let i = 0; i < RATE_LIMIT.requests; i++) handleHttp({ method: 'POST', body, ip: 'victim' });
  for (let i = 0; i < 10050 && i < RATE_LIMIT.globalRequests - RATE_LIMIT.requests - 1; i++) handleHttp({ method: 'POST', body: '{}', ip: `rot-${i}` });
  assert.equal(handleHttp({ method: 'POST', body, ip: 'victim' }).status, 429);
  _resetRateLimit();
});

test('Vercel handler works end to end over HTTP', async () => {
  _resetRateLimit();
  const { default: handler } = await import('../../api/mcp.js');
  const srv = http.createServer(handler);
  await new Promise(r => srv.listen(0, r));
  const url = `http://127.0.0.1:${srv.address().port}/api/mcp`;
  try {
    const post = b => fetch(url, { method: 'POST', headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream' }, body: JSON.stringify(b) });
    const init = await (await post({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 't', version: '1' } } })).json();
    assert.equal(init.result.serverInfo.name, 'workday-data-map');
    assert.equal((await post({ jsonrpc: '2.0', method: 'notifications/initialized' })).status, 202);
    const list = await (await post({ jsonrpc: '2.0', id: 2, method: 'tools/list' })).json();
    assert.equal(list.result.tools.length, 6);
    const call = await (await post({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'trace_chain', arguments: { start: 'Hire' } } })).json();
    assert.equal(JSON.parse(call.result.content[0].text).subject.name, 'Hire');
    assert.equal((await fetch(url)).status, 405);
  } finally { srv.close(); _resetRateLimit(); }
});
