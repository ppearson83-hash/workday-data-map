// Server test suite: node --test mcp/test/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import http from 'node:http';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { TOOLS, callTool, handleRpc, handleHttp, loadMap, SIZE_LIMIT_BYTES, RATE_LIMIT, _resetRateLimit, anonToolViolations, ANON_RULE, clientKey, sharedLimited } from '../server.js';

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

test('lists exactly the documented tools, all read-only, none takes SQL', () => {
  const res = handleRpc({ jsonrpc: '2.0', id: 1, method: 'tools/list' });
  const names = res.result.tools.map(t => t.name).sort();
  assert.deepEqual(names, ['compare_to_target_schema', 'describe_table', 'explain_check', 'find_object', 'list_checks', 'list_operations_for', 'search_map', 'trace_chain', 'who_can_see']);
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
    ['trace_chain', { start: 'Accounting Journal Event' }], ['trace_chain', { start: 'ledger_account', kb: 'finance' }],
    ['who_can_see', { target: 'Accounting Journal Event', kb: 'finance' }], ['list_operations_for', { target: 'expense_report_event' }],
    ['compare_to_target_schema', { kb: 'finance' }], ['find_object', { query: 'journal', kinds: ['business_process', 'operation'] }],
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

const manifestRows = (kb, file) => JSON.parse(readFileSync(path.join(ROOT, `kb/snapshot/${kb}/kb_manifest.json`), 'utf8')).files.find(f => f.path === file).rows;

test('trace_chain Hire matches hr-kb bp_op_links.csv, with contract op ids', () => {
  const links = csv('kb/snapshot/hr/data/bp_op_links.csv').filter(r => r.bp_name === 'Hire');
  const want = links.filter(r => r.op_id && !['no_op_named', 'not_found'].includes(r.status)).map(r => r.op_id);
  const rows = pageAll('trace_chain', { start: 'Hire', kb: 'hr' });
  assert.equal(rows.length, links.length);
  assert.deepEqual([...new Set(rows.map(r => r.op_id).filter(Boolean))].sort(), [...new Set(want)].sort());
  for (const r of rows) { assert.equal(r.bp_name, 'Hire'); assert.equal(r.bp_id, 'hire'); assert.equal(r.source, 'inferred'); assert.equal(r.kb_conformant, true); }
});

test('trace_chain Submit_Project matches psa-kb psa_chain.csv row for row', () => {
  const src = csv('kb/snapshot/psa/psa_chain.csv').filter(r => r.op_id.endsWith('.Submit_Project'));
  const rows = pageAll('trace_chain', { start: 'Submit_Project', kb: 'psa' });
  const key = (t, op, d) => `${t}|${op}|${d}`;
  assert.deepEqual(rows.map(r => key(r.table_id, r.op_id, r.domains.join(' | '))).sort(),
    src.map(r => key(r.table_id, r.op_id, r.table_domains.split('|').map(s => s.trim()).filter(Boolean).join(' | '))).sort());
});

test('Finance: trace_chain for Accounting Journal Event and Expense Report Event matches finance_chain.csv row for row', () => {
  const fc = csv('kb/snapshot/finance/finance_chain.csv');
  for (const [start, bp] of [['Accounting Journal Event', 'accounting_journal_event'], ['Expense Report Event', 'expense_report_event'], ['expense_report_event', 'expense_report_event']]) {
    const rows = pageAll('trace_chain', { start, kb: 'finance' });
    const want = fc.filter(r => r.bp_id === bp);
    assert.ok(want.length > 0 && rows.length === want.length, `${start}: ${rows.length} rows, finance_chain.csv has ${want.length}`);
    const key = r => `${r.table_id || ''}|${r.object_id || ''}|${r.op_id || ''}|${r.bp_access ?? r.access ?? ''}`;
    assert.deepEqual(rows.map(r => key({ ...r, bp_access: r.access })).sort(), want.map(key).sort());
    for (const r of rows) { assert.equal(r.kb, 'finance'); assert.equal(r.bp_id, bp); assert.equal(r.kb_conformant, true); assert.ok(Array.isArray(r.fact_origin) && r.fact_origin.length); assert.equal(typeof r.in_workday_docs, 'boolean'); }
  }
});

test('Finance: who_can_see for a Finance business process returns its groups and policy domain', () => {
  const rows = pageAll('who_can_see', { target: 'Expense Report Event', kb: 'finance' });
  const sec = csv('kb/snapshot/finance/security/bp_security.csv').find(r => r.bp_id === 'expense_report_event');
  const init = sec.initiating_groups.split(' | ').filter(Boolean);
  assert.deepEqual(rows.filter(r => r.role === 'initiate').map(r => r.group).sort(), [...init].sort());
  assert.ok(rows.some(r => r.role === 'policy' && r.domain === sec.bp_policy_domain));
  const env = callTool('who_can_see', { target: 'accounting_journal_event' });
  assert.deepEqual(env.subject.kbs, ['finance']);
  // FIN-024: documented approve and view groups, with a note on how each was sourced
  for (const role of ['approve', 'view']) assert.ok(env.rows.some(r => r.role === role), `accounting_journal_event has ${role} groups`);
  assert.ok(env.subject.notes?.some(n => /approve groups named by the docs/.test(n)), 'subject says how Finance approve/view groups were sourced');
  assert.ok(!env.rows.some(r => r.group === 'none documented'), "'none documented' is not a group");
});

test('MAP-024: the four spend processes return documented approve and view groups labelled as delivered defaults, with citations', () => {
  const sec = csv('kb/snapshot/finance/security/bp_security.csv');
  for (const bp of ['requisition_event', 'expense_report_event', 'supplier_invoice_event', 'budget_amendment_event']) {
    const row = sec.find(r => r.bp_id === bp);
    const rows = pageAll('who_can_see', { target: bp, kb: 'finance' });
    for (const [role, col, url] of [['approve', 'approving_groups', 'approving_source_url'], ['view', 'view_groups', 'view_source_url']]) {
      const want = row[col].split(' | ').filter(g => g && g !== 'none documented').sort();
      const got = rows.filter(r => r.role === role && r.kind === 'security_group');
      if (!want.length) { assert.ok(rows.some(r => r.role === role && r.status === 'not_known' && r.reason), `${bp} ${role}: explicit gap`); continue; }
      assert.deepEqual(got.map(r => r.group).sort(), want, `${bp} ${role} groups`);
      for (const r of got) {
        assert.equal(r.label, 'delivered default, your tenant may differ');
        assert.equal(r.source, 'workday_docs');
        assert.ok(r.citation.length && r.citation.every(u => /^https:\/\/doc\.workday\.com\//.test(u)), `${bp} ${role} cites Workday docs`);
        assert.deepEqual(r.citation, row[url].split(' | ').filter(Boolean));
      }
    }
  }
});

test('chain rows per knowledge base equal the rows of its chain file, as read through the manifests', () => {
  const meta = m.B.meta.kb_chain_rows;
  for (const [kb, file] of [['hr', 'data/bp_op_links.csv'], ['psa', 'psa_chain.csv'], ['finance', 'finance_chain.csv']]) {
    const want = manifestRows(kb, file);
    assert.equal(m.B.chain.filter(c => c.kb === kb).length, want, kb);
    assert.equal(csv(`kb/snapshot/${kb}/${file}`).length, want, `${kb} manifest`);
    assert.deepEqual(meta[kb], { file, manifest_rows: want, bundle_rows: want });
  }
});

test('Finance and PSA ids appear character for character in their contract files', () => {
  const fc = csv('kb/snapshot/finance/finance_chain.csv');
  const fset = k => new Set(fc.map(r => r[k]).filter(Boolean));
  const [fb, fo, ft] = [fset('bp_id'), fset('op_id'), fset('table_id')];
  for (const c of m.B.chain.filter(c => c.kb === 'finance')) {
    if (c.bp_id) assert.ok(fb.has(c.bp_id), c.bp_id);
    if (c.op_id) assert.ok(fo.has(c.op_id), c.op_id);
    if (c.table_id) assert.ok(ft.has(c.table_id), c.table_id);
  }
  const pc = csv('kb/snapshot/psa/psa_chain.csv');
  const [po, pt] = [new Set(pc.map(r => r.op_id)), new Set(pc.map(r => r.table_id))];
  for (const c of m.B.chain.filter(c => c.kb === 'psa')) {
    if (c.op_id) assert.ok(po.has(c.op_id), c.op_id);
    assert.ok(pt.has(c.table_id), c.table_id);
    assert.equal(c.kb_conformant, true); // PSA conforms since MAP-017
  }
  // every bp_id the server returns is in the contract registry
  const reg = new Set(csv('kb/bp_registry.csv').map(r => r.bp_id));
  for (const b of m.B.business_processes) assert.ok(reg.has(b.bp_id), b.id);
  // every chain op_id the bundle resolved names an operation row (find_object ids work in trace_chain)
  for (const c of m.B.chain) if (c.catalog_op) assert.ok(c.kb !== 'hr' || m.idx.op.has(c.op_id), `${c.id}: ${c.op_id}`);
  // every operation id is in contract form and resolves back to its catalog tool
  for (const o of m.B.operations) assert.match(o.id, /^[A-Za-z][A-Za-z0-9]*(_[A-Za-z0-9]+)*\.[A-Za-z][A-Za-z0-9_-]*$/, o.id);
});

test('iteration 1 ids still work and name the contract id to use instead', () => {
  for (const [tool, args, use] of [
    ['trace_chain', { start: 'hr:create_job_requisition' }, 'create_job_requisition'],
    ['trace_chain', { start: 'psa:create_project' }, 'create_project'],
    ['trace_chain', { start: 'project_event' }, 'create_project'],
    ['trace_chain', { start: 'resource_management_submit_project' }, 'Resource_Management.Submit_Project'],
    ['trace_chain', { start: 'recruiting_create_job_requisition' }, 'Recruiting.Create_Job_Requisition'],
    ['who_can_see', { target: 'hr:hire' }, 'hire'],
    ['list_operations_for', { target: 'psa:create_project' }, 'create_project'],
    ['trace_chain', { start: 'psa:assign_roles' }, 'edit_project'],
    ['trace_chain', { start: 'edit_absenceManagement_workers_correctTimeOffEntry' }, 'Time_Off_and_Leave.Edit_AbsenceManagement_Workers_CorrectTimeOffEntry'],
  ]) {
    const env = callTool(tool, args);
    assert.ok(env.total > 0, `${tool} ${JSON.stringify(args)} returned nothing`);
    assert.equal(env.subject.input_alias?.use, use, `${tool} ${JSON.stringify(args)}`);
  }
  // contract ids are not flagged
  assert.equal(callTool('trace_chain', { start: 'Resource_Management.Submit_Project' }).subject.input_alias, undefined);
  assert.equal(callTool('trace_chain', { start: 'finance/accounting_journal_event' }).subject.input_alias, undefined);
});

test('the bundle carries no tenant-read field', () => {
  // SEC-003: kb.refresh strips tenant_* columns; this fails the build if one reaches the bundle under any name.
  const bad = [];
  const walk = (o, where) => {
    if (Array.isArray(o)) { for (const v of o) walk(v, where); return; }
    if (o && typeof o === 'object') for (const [k, v] of Object.entries(o)) { if (/tenant/i.test(k)) bad.push(`${where}.${k}`); walk(v, `${where}.${k}`); }
    else if (typeof o === 'string' && /\btenant\b/i.test(o) && /(source|origin|provenance)$/.test(where)) bad.push(`${where}: ${o.slice(0, 80)}`);
  };
  for (const [k, v] of Object.entries(m.B)) walk(v, k);
  assert.deepEqual([...new Set(bad)].slice(0, 20), []);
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

// ---------------------------------------------------------------- SEC-017: the anonymous endpoint stays public metadata only
test('anonymous tools: read-only, no files, documents, objects or free text over 100 characters', () => {
  assert.deepEqual(anonToolViolations(TOOLS), []);
  // A dummy tool that takes a document is refused, which shows the rule bites.
  const spec = { name: 'spec', annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    inputSchema: { type: 'object', additionalProperties: false, properties: { spec: { type: 'string', maxLength: 50000 } } } };
  const errs = anonToolViolations([spec]);
  assert.ok(errs.some(e => /spec\.spec: free text must have maxLength <= 100/.test(e)), errs.join('\n'));
  assert.ok(errs.some(e => /spec\.spec: argument name suggests/.test(e)), errs.join('\n'));
  const bad = (props, ann = {}) => anonToolViolations([{ name: 'x', annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false, ...ann }, inputSchema: { type: 'object', additionalProperties: false, properties: props } }]);
  assert.ok(bad({ q: { type: 'string', maxLength: 101 } }).length);                 // long free text
  assert.ok(bad({ q: { type: 'string' } }).length);                                  // uncapped free text
  assert.ok(bad({ q: { type: 'object' } }).length);                                  // object
  assert.ok(bad({ q: { type: 'array', items: { type: 'string' } } }).length);        // open list
  assert.ok(bad({ file: { type: 'string', maxLength: 10 } }).length);                // file by name
  assert.ok(bad({}, { readOnlyHint: false }).length);                                // not read-only
  assert.ok(bad({}, { destructiveHint: true }).length);
  assert.ok(bad({}, { openWorldHint: true }).length);                                // reaches past the map
  assert.deepEqual(bad({ q: { type: 'string', maxLength: 100 }, k: { type: 'string', enum: ['a'] }, n: { type: 'integer' } }), []);
  // and the server enforces the cap, not only the schema
  const r = handleRpc({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'describe_table', arguments: { table: 'x'.repeat(ANON_RULE.maxStringLength + 1) } } });
  assert.equal(r.result.isError, true);
});

test('anonymous server reads only mcp/data/map.json.gz', () => {
  const src = readFileSync(path.join(ROOT, 'mcp/server.js'), 'utf8');
  const code = src.replace(/\/\/[^\n]*|\/\*[\s\S]*?\*\//g, '');
  // every module the file names, in any import or export form
  const mods = [...code.matchAll(/\b(?:from|import)\s*\(?\s*['"`]([^'"`]+)['"`]/g)].map(x => x[1]);
  assert.deepEqual([...new Set(mods)].sort(), ['node:crypto', 'node:fs', 'node:path', 'node:url', 'node:zlib']);
  // node:fs gives exactly readFileSync, used once, on the map
  const fsImports = [...code.matchAll(/import\s*\{([^}]*)\}\s*from\s*['"]node:fs['"]/g)].map(x => x[1].trim());
  assert.deepEqual(fsImports, ['readFileSync']);
  assert.doesNotMatch(code, /import\s+\*\s+as|import\s+\w+\s*,?\s*(\{[^}]*\})?\s*from\s*['"]node:fs/, 'no namespace or default import of node:fs');
  assert.equal((code.match(/readFileSync/g) || []).length, 2, 'imported once, called once');
  assert.match(code, /readFileSync\(f\)/); assert.match(code, /path\.join\(here, 'data', 'map\.json\.gz'\)/);
  for (const banned of [/\bfetch\b/, /\bprocess\.\w|\bprocess\s*\[/, /\bglobalThis\b/, /\bimport\s*\(/, /\brequire\b/, /\beval\b/, /\bFunction\s*\(/,
    /\b(open|read|stat|exists|readdir|lstat|access)Sync\b/, /\bpromises\b/, /createReadStream|writeFile|appendFile/, /XMLHttpRequest|WebSocket|EventSource|\bnet\.|\bhttps?\./])
    assert.doesNotMatch(code, banned, `server.js must not use ${banned}`);
  assert.equal(ANON_RULE.source, 'mcp/data/map.json.gz');
});

test('the anonymous endpoint offers only tools: other MCP methods are refused', () => {
  const init = handleRpc({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 't', version: '1' } } });
  assert.deepEqual(Object.keys(init.result.capabilities), ['tools']);
  for (const method of ['resources/list', 'resources/read', 'resources/templates/list', 'prompts/list', 'prompts/get', 'completion/complete', 'logging/setLevel', 'sampling/createMessage'])
    assert.equal(handleRpc({ jsonrpc: '2.0', id: 2, method, params: { uri: 'file:///etc/passwd', name: 'x' } }).error.code, -32601, method);
  const src = readFileSync(path.join(ROOT, 'mcp/server.js'), 'utf8');
  assert.deepEqual([...src.matchAll(/^\s*case '([^']+)':/gm)].map(x => x[1]).filter(c => c.includes('/') || ['initialize', 'ping'].includes(c)).sort(), ['initialize', 'ping', 'tools/call', 'tools/list']);
});

test('a forged x-forwarded-for does not change the client key', () => {
  assert.equal(clientKey({ 'cf-connecting-ip': '203.0.113.7', 'x-forwarded-for': '198.51.100.1' }, 'cloudflare'), '203.0.113.7');
  assert.equal(clientKey(new Headers({ 'cf-connecting-ip': '203.0.113.7', 'x-forwarded-for': '198.51.100.1' }), 'cloudflare'), '203.0.113.7');
  assert.equal(clientKey({ 'x-forwarded-for': '198.51.100.1' }, 'cloudflare'), 'unknown');
  assert.equal(clientKey({ 'x-real-ip': '203.0.113.7', 'x-forwarded-for': '198.51.100.1' }, 'node'), '203.0.113.7');
  assert.equal(clientKey({ 'x-forwarded-for': '198.51.100.1' }, 'node'), 'unknown');
  // each forged value lands in the same bucket
  _resetRateLimit();
  const body = JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'ping' });
  let last;
  for (let i = 0; i <= RATE_LIMIT.requests; i++) last = handleHttp({ method: 'POST', body, ip: clientKey({ 'cf-connecting-ip': '203.0.113.9', 'x-forwarded-for': `10.0.0.${i}` }, 'cloudflare') });
  assert.equal(last.status, 429);
  _resetRateLimit();
  // both entry points use clientKey and never read x-forwarded-for themselves
  for (const f of ['worker/index.js', 'mcp/node.js']) {
    const src = readFileSync(path.join(ROOT, f), 'utf8');
    assert.match(src, /clientKey\((request\.headers|req\.headers), '(cloudflare|node)'\)/, f);
    assert.doesNotMatch(src, /headers(\.get\(|\[)'x-forwarded-for'/i, f);
  }
});

test('shared limiter: a refusal from either binding gives 429; a missing or broken binding falls back', async () => {
  const lim = ok => ({ calls: [], async limit(a) { this.calls.push(a); return { success: ok }; } });
  const c = lim(true), all = lim(true);
  assert.equal(await sharedLimited({ MCP_RATE_CLIENT: c, MCP_RATE_ALL: all }, '203.0.113.7'), false);
  assert.deepEqual(c.calls, [{ key: '203.0.113.7' }]); assert.deepEqual(all.calls, [{ key: 'all' }]);
  assert.equal(await sharedLimited({ MCP_RATE_CLIENT: lim(false), MCP_RATE_ALL: lim(true) }, 'k'), true);
  assert.equal(await sharedLimited({ MCP_RATE_CLIENT: lim(true), MCP_RATE_ALL: lim(false) }, 'k'), true);
  assert.equal(await sharedLimited({}, 'k'), false);
  assert.equal(await sharedLimited({ MCP_RATE_CLIENT: { limit() { throw new Error('x'); } } }, 'k'), false);
  _resetRateLimit();
  const r = handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 4, method: 'ping' }), ip: 'k', limited: true });
  assert.equal(r.status, 429); assert.equal(JSON.parse(r.body).id, 4);
});

test('CORS does not invite credentials, and the log line holds no address, arguments or query text', () => {
  const o = handleHttp({ method: 'OPTIONS', ip: 'x' });
  assert.doesNotMatch(o.headers['Access-Control-Allow-Headers'], /authorization|cookie/i);
  assert.equal(o.headers['Access-Control-Allow-Credentials'], undefined);
  _resetRateLimit();
  const body = JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'find_object', arguments: { query: 'secret phrase' } } });
  const r = handleHttp({ method: 'POST', body, ip: '203.0.113.7' });
  assert.deepEqual(r.log, { event: 'map_mcp', http: 'POST', rpc: 'tools/call', tool: 'find_object', status: 200 });
  assert.equal(handleHttp({ method: 'SECRETPHRASE', ip: 'x' }).log.http, 'other');
  const odd = handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'my secret phrase' } }), ip: '203.0.113.7' });
  assert.equal(odd.log.tool, 'unknown');
  assert.equal(handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'my secret phrase' }), ip: '203.0.113.7' }).log.rpc, 'other');
  for (const x of [r, odd]) assert.doesNotMatch(JSON.stringify(x.log), /203\.0\.113|secret/);
  _resetRateLimit();
});

test('Node handler (local viewer, e2e) works end to end over HTTP', async () => {
  _resetRateLimit();
  const { default: handler } = await import('../node.js');
  const srv = http.createServer(handler);
  await new Promise(r => srv.listen(0, r));
  const url = `http://127.0.0.1:${srv.address().port}/api/mcp`;
  try {
    const post = b => fetch(url, { method: 'POST', headers: { 'content-type': 'application/json', accept: 'application/json, text/event-stream' }, body: JSON.stringify(b) });
    const init = await (await post({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 't', version: '1' } } })).json();
    assert.equal(init.result.serverInfo.name, 'workday-data-map');
    assert.equal((await post({ jsonrpc: '2.0', method: 'notifications/initialized' })).status, 202);
    const list = await (await post({ jsonrpc: '2.0', id: 2, method: 'tools/list' })).json();
    assert.equal(list.result.tools.length, TOOLS.length);
    const call = await (await post({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'trace_chain', arguments: { start: 'Hire' } } })).json();
    assert.equal(JSON.parse(call.result.content[0].text).subject.name, 'Hire');
    assert.equal((await fetch(url)).status, 405);
  } finally { srv.close(); _resetRateLimit(); }
});

// ---------------------------------------------------------------- MAP-023: not known, with a reason
const REASONS = ['no_documentation_source', 'tenant_only_not_published'];
// FIN-024 documented approve/view groups for most Finance BPs; these two have none in the docs.
for (const target of ['Bank Statement Load', 'Consolidation']) {
  test(`MAP-023: who_can_see and trace_chain for ${target} say not_known with a reason for approve and view`, () => {
    const rows = pageAll('who_can_see', { target });
    const env = callTool('who_can_see', { target });
    for (const role of ['approve', 'view']) {
      const r = rows.filter(x => x.role === role);
      assert.equal(r.length, 1, `${role}: one explicit row`);
      assert.equal(r[0].status, 'not_known');
      assert.ok(REASONS.includes(r[0].reason), r[0].reason);
      assert.ok(r[0].reason_text, 'reason_text');
      assert.equal(env.subject.group_status.finance[role].status, 'not_known');
      assert.ok(REASONS.includes(env.subject.group_status.finance[role].reason));
    }
    assert.ok(rows.filter(x => x.role === 'initiate').every(x => x.status === 'known'));
    const tc = callTool('trace_chain', { start: target });
    for (const role of ['initiate', 'approve', 'view']) {
      const st = tc.subject.group_status?.finance?.[role];
      assert.ok(st, `trace_chain group_status.finance.${role} present`);
      if (st.status === 'known') assert.ok(st.groups.length > 0);
      else assert.ok(REASONS.includes(st.reason));
    }
    assert.equal(tc.subject.group_status.finance.approve.status, 'not_known');
    assert.equal(tc.subject.group_status.finance.view.status, 'not_known');
  });
}

test('MAP-023: no business process in the bundle has an empty group list without a status', () => {
  for (const b of m.B.business_processes) {
    for (const [role, key] of [['initiate', 'initiators'], ['approve', 'approvers'], ['view', 'viewers']]) {
      const st = b.group_status?.[role];
      assert.ok(st, `${b.id} ${role}: group_status missing`);
      if (b[key].length) assert.equal(st.status, 'known', `${b.id} ${role}`);
      else { assert.equal(st.status, 'not_known', `${b.id} ${role}`); assert.ok(REASONS.includes(st.reason), `${b.id} ${role}: ${st.reason}`); }
    }
    const env = callTool('who_can_see', { target: b.id, kb: b.kb });
    assert.equal(env.subject.as, 'business_process', b.id);
    const gs = env.subject.group_status;
    assert.ok(gs[b.kb], b.id);
    for (const role of ['initiate', 'approve', 'view']) {
      for (const kb of Object.keys(gs)) assert.ok(['known', 'not_known'].includes(gs[kb][role].status), `${b.id} ${kb} ${role}`);
    }
  }
});

// ---------------------------------------------------------------- AI-018 evidence grades: filter and sort
import { GRADES, gradeFromHops } from '../server.js';
test('AI-018: every chain row grade recomputes from its hops; at least two grades; counts printed', () => {
  const counts = {};
  for (const c of m.B.chain) {
    assert.equal(c.evidence_grade, gradeFromHops(c.hops), `${c.id}: grade ${c.evidence_grade} but hops give ${gradeFromHops(c.hops)}`);
    counts[c.evidence_grade] = (counts[c.evidence_grade] || 0) + 1;
  }
  console.log('AI-018 chain rows per evidence_grade:', JSON.stringify(counts));
  assert.ok(Object.keys(counts).length >= 2);
});
test('AI-018: trace_chain Hire with min_grade A returns fewer rows, all grade A, and total follows the filter', () => {
  const all = pageAll('trace_chain', { start: 'Hire' });
  const best = pageAll('trace_chain', { start: 'Hire', min_grade: 'A' });
  assert.ok(best.length < all.length, `A ${best.length} vs all ${all.length}`);
  assert.ok(best.every(r => r.evidence_grade === 'A'));
  assert.equal(callTool('trace_chain', { start: 'Hire', min_grade: 'A' }).total, best.length);
  const ranks = all.map(r => GRADES.indexOf(r.evidence_grade));
  assert.deepEqual(ranks, [...ranks].sort((x, y) => x - y), 'rows come best grade first');
});
test('AI-018: list_operations_for and describe_table operations filter and sort by grade; name matches never A or B', () => {
  for (const [tool, args] of [['list_operations_for', { target: 'worker' }], ['describe_table', { table: 'worker', section: 'operations' }], ['list_operations_for', { target: 'Hire' }]]) {
    const rows = pageAll(tool, args);
    assert.ok(rows.length && rows.every(r => GRADES.includes(r.evidence_grade)), `${tool} rows carry a grade`);
    const ranks = rows.map(r => GRADES.indexOf(r.evidence_grade));
    assert.deepEqual(ranks, [...ranks].sort((x, y) => x - y), `${tool} best grade first`);
    for (const g of GRADES) { const f = pageAll(tool, { ...args, min_grade: g }); assert.ok(f.every(r => GRADES.indexOf(r.evidence_grade) <= GRADES.indexOf(g))); }
  }
  const nameMatch = m.B.operations.filter(o => o.tables.length && /^name_/.test(o.table_match || 'name_match')).slice(0, 10);
  assert.equal(nameMatch.length, 10);
  for (const o of nameMatch) {
    const t = o.tables[0];
    const row = pageAll('describe_table', { table: t, section: 'operations' }).find(r => r.id === o.id);
    assert.ok(row && row.evidence_grade !== 'A' && row.evidence_grade !== 'B', `${o.id} name match graded ${row?.evidence_grade}`);
  }
  // Each operation carries the best grade any of its links has (catalog link or knowledge base chain).
  for (const [args, cands] of [[{ target: 'ad_hoc_payment' }, op => [...m.B.operations.filter(o => o.tables.includes('ad_hoc_payment') && o.id === op), ...(m.idx.chainByTable.get('ad_hoc_payment') || []).filter(c => c.op_id === op)]],
                               [{ target: 'customer_overpayment_event' }, op => m.B.chain.filter(c => c.bp_id === 'customer_overpayment_event' && c.op_id === op)]]) {
    const rows = pageAll('list_operations_for', args);
    assert.equal(new Set(rows.map(r => r.op_id || r.id)).size, rows.length, 'one row per operation');
    for (const r of rows) {
      const grades = cands(r.op_id || r.id).map(x => x.evidence_grade || gradeFromHops({ table: 'catalog', bp_to_op: x.table_match_source || 'inferred', op: x.source }));
      if (grades.length) assert.equal(r.evidence_grade, grades.sort()[0], `${args.target} ${r.id}: best grade`);
      if (r.evidence_grade === 'A') assert.notEqual(r.source, 'inferred', `${r.id}: grade A row says source inferred`);
    }
  }
  const err = handleRpc({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'describe_table', arguments: { table: 'worker', min_grade: 'A' } } });
  assert.equal(err.result.isError, true);
});

// ---------------------------------------------------------------- AI-020 list_checks and explain_check
test('AI-020: list_checks returns every catalogue check, packs and map_support counts match the catalogue', () => {
  const cat = csv('kb/library/assessment/checks.csv');
  const rows = pageAll('list_checks', {});
  assert.equal(rows.length, cat.length);
  assert.deepEqual(rows.map(r => r.check_id).sort(), cat.map(r => r.check_id).sort());
  assert.equal(new Set(rows.map(r => r.pack)).size, new Set(cat.map(r => r.pack)).size);
  const env = callTool('list_checks', {});
  const count = k => rows.reduce((o, r) => ((o[r[k]] = (o[r[k]] || 0) + 1), o), {});
  assert.deepEqual(env.subject.by_map_support, count('map_support'));
  for (const s of ['supported', 'partial', 'not_in_map']) assert.equal(pageAll('list_checks', { map_support: s }).length, count('map_support')[s] || 0);
  assert.equal(pageAll('list_checks', { pack: 'Org design' }).length, cat.filter(r => r.pack === 'Org design').length);
  assert.deepEqual([...TOOLS.find(t => t.name === 'list_checks').inputSchema.properties.pack.enum].sort(), [...new Set(cat.map(r => r.pack))].sort(), 'pack enum matches the catalogue');
  assert.deepEqual(callTool('list_checks', { map_support: 'partial' }).subject.by_map_support, count('map_support'), 'counts cover the whole catalogue');
  console.log(`AI-020: ${rows.length} checks in ${new Set(rows.map(r => r.pack)).size} packs; by map_support ${JSON.stringify(count('map_support'))}`);
});
test('AI-020: explain_check ORG-01 gives threshold and basis, resolvable columns and operations, and domains from who_can_see', () => {
  const env = callTool('explain_check', { check_id: 'ORG-01', limit: 200 });
  assert.ok(env.subject.untrusted_threshold && env.subject.untrusted_threshold_basis);
  assert.ok(env.untrusted_fields.includes('untrusted_threshold') && env.notice);
  assert.equal(env.subject.threshold_basis_type, 'benchmark');
  // Library entries come through the built checks' catalogue_ref and basis_ref (assessment/packs/*.json).
  const packs = ['people', 'controls', 'events', 'staff_side', 'data_config'].flatMap(f => JSON.parse(readFileSync(path.join(ROOT, 'assessment/packs', f + '.json'), 'utf8')).checks);
  for (const id of ['ORG-01', 'ORG-02', 'SEC-01', 'BP-02']) {
    const want = packs.filter(p => p.catalogue_ref === id && p.basis_ref).map(p => p.basis_ref).sort();
    assert.deepEqual(callTool('explain_check', { check_id: id }).subject.benchmarks.map(b => b.ref).sort(), want, id);
  }
  assert.ok(env.subject.benchmarks.length && env.subject.benchmarks.every(b => /^BM-/.test(b.ref) && b.untrusted_citation));
  assert.ok(env.untrusted_fields.includes('untrusted_citation'));
  const cols = env.rows.filter(r => r.kind === 'column');
  assert.ok(cols.length > 0);
  for (const c of cols.filter(c => c.resolved)) {
    const d = callTool('describe_table', { table: c.table, limit: 200 });
    assert.ok(pageAll('describe_table', { table: c.table }).some(r => r.id === c.id), `${c.id} is a describe_table column id`);
    assert.ok(d.subject.id === c.table);
    const who = pageAll('who_can_see', { target: c.id }).filter(r => r.kind === 'security_domain').map(r => r.domain);
    for (const dm of c.domains) assert.ok(who.includes(dm), `${c.id}: ${dm} also from who_can_see`);
    for (const dm of c.domains) assert.ok(env.rows.some(r => r.kind === 'security_domain' && r.domain === dm));
  }
  const ops = env.rows.filter(r => r.kind === 'operation');
  assert.ok(ops.length && ops.every(o => o.resolved));
  // Each resolved op_id is an operation id the other tools return (find_object finds it exactly).
  for (const o of ops) assert.ok(callTool('find_object', { query: o.id, kinds: ['operation'] }).rows.some(r => r.id === o.id && r.match === 'exact'), `${o.id} is a known operation`);
  assert.ok(env.rows.some(r => r.kind === 'wql' && r.read_source === 'WQL'));
});
test('AI-020: every check explains; unresolved needs are resolved=false and counted', () => {
  let unresolved = 0;
  for (const c of m.B.checks) {
    const rows = pageAll('explain_check', { check_id: c.check_id });
    for (const r of rows) {
      assert.ok(SOURCES.includes(r.source));
      if (['column', 'table', 'operation'].includes(r.kind)) assert.equal(typeof r.resolved, 'boolean');
      if (r.resolved === false) unresolved++;
      if (r.kind === 'column' && r.resolved) assert.ok(m.idx.col.has(r.id));
    }
  }
  console.log(`AI-020: unresolved columns, tables and operations across all checks: ${unresolved}`);
  const bad = handleRpc({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'explain_check', arguments: { check_id: 'NOPE-99' } } });
  assert.equal(bad.result.isError, true);
});
test('AI-020: the check tools take no file, tenant name or credential, and no tool writes or takes SQL', () => {
  for (const name of ['list_checks', 'explain_check']) {
    const t = TOOLS.find(x => x.name === name);
    assert.deepEqual(anonToolViolations([t]), []);
    assert.deepEqual(Object.keys(t.inputSchema.properties).filter(k => /tenant|file|credential|secret|token|password|sql/i.test(k)), []);
  }
  assert.ok(TOOLS.every(t => t.annotations.readOnlyHint === true && !/sql/i.test(JSON.stringify(t.inputSchema.properties))));
});

// ---------------------------------------------------------------- AI-019 typed results and the miss log
import { OUTPUT_SCHEMA, normaliseQuery, MISS_QUERY_MAX } from '../server.js';
import { report as missReport, drafts as missDrafts } from '../misslog.mjs';
// Small JSON Schema check for the keywords OUTPUT_SCHEMA uses (type, properties, required, items, enum, minimum).
function schemaErrors(s, v, at = '$') {
  const errs = [], types = [].concat(s.type || []);
  const typeOf = x => x === null ? 'null' : Array.isArray(x) ? 'array' : Number.isInteger(x) ? 'integer' : typeof x;
  if (types.length && !types.some(t => t === typeOf(v) || (t === 'number' && typeof v === 'number'))) return [`${at}: ${typeOf(v)} not ${types}`];
  if (s.enum && !s.enum.includes(v)) errs.push(`${at}: ${v} not in enum`);
  if (s.minimum !== undefined && v < s.minimum) errs.push(`${at}: below minimum`);
  if (typeOf(v) === 'object') {
    for (const k of s.required || []) if (!(k in v)) errs.push(`${at}.${k}: required`);
    for (const [k, p] of Object.entries(s.properties || {})) if (k in v && v[k] !== undefined) errs.push(...schemaErrors(p, v[k], `${at}.${k}`));
  }
  if (typeOf(v) === 'array' && s.items) v.forEach((x, i) => errs.push(...schemaErrors(s.items, x, `${at}[${i}]`)));
  return errs;
}
const sweep = [['find_object', { query: 'worker' }], ['describe_table', { table: 'worker' }], ['trace_chain', { start: 'Hire' }], ['list_operations_for', { target: 'worker' }],
  ['who_can_see', { target: 'Hire' }], ['compare_to_target_schema', {}], ['list_checks', {}], ['explain_check', { check_id: 'ORG-01' }], ['search_map', { query: 'vendor bills' }]];
test('AI-019: every tool declares an outputSchema; structuredContent validates and equals the unchanged text item', () => {
  const list = handleRpc({ jsonrpc: '2.0', id: 1, method: 'tools/list' }).result.tools;
  assert.ok(list.every(t => t.outputSchema === OUTPUT_SCHEMA));
  assert.deepEqual(new Set(sweep.map(s => s[0])), new Set(TOOLS.map(t => t.name)), 'the sweep covers every tool');
  for (const [name, args] of sweep) {
    const res = JSON.parse(handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 9, method: 'tools/call', params: { name, arguments: args } }), ip: 'typed' }).body).result;
    assert.equal(res.isError, false);
    assert.deepEqual(schemaErrors(OUTPUT_SCHEMA, res.structuredContent), [], name);
    assert.deepEqual(JSON.parse(res.content[0].text), JSON.parse(JSON.stringify(res.structuredContent)), `${name}: text item carries the same envelope`);
  }
});
test('AI-019: scripted run of 20 calls with 5 misses: the report lists the 5 normalised queries, counts, tool and paging depth', () => {
  const calls = [
    ...Array.from({ length: 11 }, (_, i) => ['find_object', { query: ['worker', 'job requisition', 'Hire', 'supplier invoice', 'ledger'][i % 5] }]),
    ['describe_table', { table: 'worker' }], ['describe_table', { table: 'worker' }, true], ['who_can_see', { target: 'worker' }],
    ['find_object', { query: 'Plover Quokka' }], ['find_object', { query: 'zzqx bench' }], ['trace_chain', { start: 'no such process' }],
    ['describe_table', { table: 'not_a_table' }], ['explain_check', { check_id: 'NOPE-1' }], ['who_can_see', { target: 'Hire' }],
  ];
  assert.equal(calls.length, 20);
  const lines = []; let cursor = null;
  for (const [name, a, next] of calls) {
    const args = next && cursor ? { ...a, cursor } : a;
    const out = handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: args } }), ip: '203.0.113.7', missLog: true });
    lines.push(out.log);
    if (name === 'describe_table' && !next && !cursor) cursor = JSON.parse(out.body).result.structuredContent?.next_cursor;
  }
  const rep = missReport(lines);
  assert.equal(rep.calls, 20);
  const want = [['find_object', 'plover quokka'], ['find_object', 'zzqx bench'], ['trace_chain', 'no such process'], ['describe_table', 'not a table'], ['explain_check', 'nope 1']];
  assert.deepEqual(rep.misses.map(r => [r.tool, r.q]).sort(), want.sort());
  for (const r of rep.misses) assert.ok(r.empty + r.errors === 1 && r.calls === 1);
  assert.ok(rep.by_query.some(r => r.tool === 'describe_table' && r.q === 'worker' && r.pages === 1 && r.max_offset > 0), 'paging depth per call');
  const d = missDrafts(rep);
  assert.equal(d.length, 5);
  assert.ok(d.every(c => c.origin === 'miss_log' && c.draft === true && c.expect.length === 0 && /from miss log/.test(c.question)));
  assert.equal(new Set(d.map(c => c.id)).size, 5);
  for (const c of d) { const [tool, args] = c.plan[0]; validateArgsOk(tool, args); }
});
test('AI-019: log records hold no address, header value, long or email-like or long-number query text', () => {
  const bad = ['someone@example.org', 'employee 12345678', '+44 20 7946 0000', 'x'.repeat(MISS_QUERY_MAX + 5), '4111,1111,1111,1111', '555/123/4567', '123_45_6789', 'jane.doe\uFF20example.com', 'jane dot doe at example.com'];
  for (const q of bad) assert.match(normaliseQuery(q), /^\[(redacted|too_long)\]$/);
  for (const q of [...bad, 'worker']) {
    const out = handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'find_object', arguments: { query: q.slice(0, 100) } } }), ip: '198.51.100.23', missLog: true });
    const text = JSON.stringify(out.log);
    assert.ok(!text.includes('198.51.100.23') && !text.includes('@') && !/\d{6,}/.test(text) && !text.includes('xxxxxxxxxx'), text);
    assert.deepEqual(Object.keys(out.log).sort(), ['event', 'http', 'miss_log', 'offset', 'outcome', 'q', 'rpc', 'status', 'tool']);
  }
  // Off by default: the line is the old one.
  const off = handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'find_object', arguments: { query: 'worker' } } }), ip: 'x' });
  assert.equal(off.log.q, undefined);
});
function validateArgsOk(tool, args) {
  const r = handleRpc({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: tool, arguments: args } }).result;
  assert.ok(!/Unknown argument/.test(r.content[0].text), `${tool} draft plan uses a real argument`);
}
test('AI-019: a rate-limited call is not counted as a miss', () => {
  _resetRateLimit();
  const body = JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'find_object', arguments: { query: 'worker' } } });
  const out = handleHttp({ method: 'POST', body, ip: 'rl', limited: true, missLog: true });
  assert.equal(out.status, 429);
  assert.equal(out.log.outcome, undefined);
  _resetRateLimit();
});
test('AI-019: /mcp pages count both copies; callTool without structured keeps the old page size', () => {
  const big = handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 'x'.repeat(5000), method: 'tools/call', params: { name: 'describe_table', arguments: { table: 'worker', limit: 200 } } }), ip: 'id' });
  assert.ok(Buffer.byteLength(big.body) <= SIZE_LIMIT_BYTES, `${Buffer.byteLength(big.body)} bytes with a long request id`);
  assert.ok(callTool('describe_table', { table: 'worker', limit: 200 }).returned > JSON.parse(big.body).result.structuredContent.returned);
});
test('AI-019: a miss record that cannot be built never fails the call', () => {
  for (const args of [null, 'text', [1, 2], { query: { nested: true } }]) {
    const out = handleHttp({ method: 'POST', body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'find_object', arguments: args } }), ip: 'z', missLog: true });
    assert.equal(out.status, 200);
    assert.ok(Buffer.byteLength(out.body) <= SIZE_LIMIT_BYTES);
  }
});

// ---------------------------------------------------------------- AI-007 search_map
import { words as searchWords, SEARCH_STOP } from '../server.js';
test('AI-007: search_map beats name-only search on the 30-query set (top 5), scores printed', () => {
  const [hdr, ...cases] = readFileSync(path.join(ROOT, 'evals/search/cases.jsonl'), 'utf8').trim().split('\n').map(l => JSON.parse(l));
  assert.equal(cases.length, 30);
  const key = r => `${r.kind}:${r.id}`;
  let sem = 0, name = 0;
  for (const c of cases) {
    if (c.targets.some(t => callTool('search_map', { query: c.query, limit: 5 }).rows.map(key).includes(t))) sem++;
    let n = []; try { n = callTool('find_object', { query: c.query, limit: 5, kinds: ['table', 'column', 'business_process', 'operation'] }).rows.map(key); } catch { /* no letters */ }
    if (c.targets.some(t => n.includes(t))) name++;
  }
  console.log(`AI-007: search_map top-5 ${sem}/${cases.length}, find_object ${name}/${cases.length} (target ${hdr.target_top5}, CI floor ${hdr.ci_floor_top5})`);
  assert.ok(sem / cases.length >= hdr.ci_floor_top5, `search_map ${sem}/30 is under the floor`);
  assert.ok(sem > name, 'name-only search scores lower');
});
test('AI-007: every model entry records model, dim and build date; vectors match tokens x dim; meta lists them', () => {
  const models = m.B.search.models;
  assert.ok(models.length >= 1);
  const keys = Object.keys(models[0]).sort();
  for (const x of models) {
    assert.deepEqual(Object.keys(x).sort(), keys, 'every model entry has the same fields');
    assert.ok(x.model && Number.isInteger(x.dim) && /^\d{4}-\d{2}-\d{2}$/.test(x.build_date));
    assert.equal(Buffer.from(x.vectors, 'base64').length, x.tokens.length * x.dim);
  }
  assert.deepEqual(m.B.meta.search_models, models.map(x => ({ model_id: x.model_id, dim: x.dim, build_date: x.build_date })));
  const env = callTool('search_map', { query: 'vendor bills' });
  assert.equal(env.subject.model_id, models[0].model_id);
  assert.equal(env.subject.dim, models[0].dim);
});
test('AI-007: the bundle\'s word ids per object follow the server\'s word rule', () => {
  const S = m.B.search, W = new Uint16Array(Buffer.from(S.doc_words, 'base64').buffer.slice(0)), O = new Uint32Array(new Uint8Array(Buffer.from(S.doc_offsets, 'base64')).buffer);
  const docs = [...m.B.tables.map(t => [t.id, t.business_object]), ...m.B.business_processes.map(b => [b.name]), ...m.B.operations.map(o => [o.id.slice(o.id.indexOf('.') + 1), o.object]), ...m.B.columns.map(c => [c.column, c.field])];
  assert.equal(O.length, docs.length + 1);
  assert.deepEqual(m.B.search.stop, [...SEARCH_STOP].sort(), 'one stop list in the bundle and the server');
  for (let i = 0; i < docs.length; i++) assert.deepEqual([...W.subarray(O[i], O[i + 1])].map(j => S.words[j]), docs[i].flatMap(searchWords), `doc ${i}`);
});
test('AI-007: search_map rows carry find_object ids that the other tools take', () => {
  const rows = callTool('search_map', { query: 'expense claims', limit: 20 }).rows;
  assert.ok(rows.length && rows.every(r => SOURCES.includes(r.source) && ['keyword', 'semantic', 'keyword+semantic'].includes(r.match)));
  for (const r of rows) {
    if (r.kind === 'table') assert.equal(callTool('describe_table', { table: r.id }).subject.id, r.id);
    if (r.kind === 'column') assert.ok(callTool('who_can_see', { target: r.id }).subject.id === r.id);
    if (r.kind === 'business_process') assert.ok(callTool('trace_chain', { start: r.id }).subject.bp_id === r.bp_id);
    if (r.kind === 'operation') assert.ok(callTool('find_object', { query: r.id, kinds: ['operation'] }).rows.some(x => x.id === r.id));
  }
  assert.deepEqual(anonToolViolations([TOOLS.find(t => t.name === 'search_map')]), []);
  const kindOnly = callTool('search_map', { query: 'expense claims', kinds: ['table'] }).rows;
  assert.ok(kindOnly.every(r => r.kind === 'table'));
});

// ---------------------------------------------------------------- AI-017 Finance approve and view answer
test('AI-017: who_can_see for Finance processes answers approve and view as labelled documented defaults or not_known, never empty', () => {
  for (const start of ['Accounting Journal Event', 'Expense Report Event']) assert.ok(callTool('trace_chain', { start, kb: 'finance' }).total > 0, start);
  let labelled = 0, notKnown = 0;
  for (const b of m.B.business_processes.filter(x => x.kb === 'finance')) {
    const rows = pageAll('who_can_see', { target: b.id, kb: 'finance' });
    for (const role of ['initiate', 'approve', 'view']) {
      const r = rows.filter(x => x.role === role);
      assert.ok(r.length, `${b.id} ${role}: an empty list would read as nobody`);
      for (const x of r) {
        if (x.kind === 'not_known') { assert.ok(x.reason && x.reason_text); notKnown++; }
        else if (role !== 'initiate') { assert.equal(x.source, 'workday_docs'); assert.match(x.label, /delivered default/); assert.ok(x.citation?.length); labelled++; }
      }
    }
  }
  console.log(`AI-017: Finance approve/view rows labelled from docs ${labelled}, not_known ${notKnown}`);
  assert.ok(labelled > 0);
});
