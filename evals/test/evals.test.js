// Golden-question eval tests: node --test evals/test/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { loadMap } from '../../mcp/server.js';
import { ROOT, MODULES, ORIGINS, loadCases, parseRef, localClient, runScripted, refsOf, parseAnswer, scorecard } from '../lib.mjs';

const { header, cases } = loadCases();
const m = loadMap();

function csvRows(file) {
  const text = readFileSync(path.join(ROOT, file), 'utf8');
  const rows = []; let row = [], f = '', q = false, line = 2, start = 2;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (q) { if (ch === '"' && text[i + 1] === '"') { f += '"'; i++; } else if (ch === '"') q = false; else { if (ch === '\n') line++; f += ch; } }
    else if (ch === '"') q = true;
    else if (ch === ',') { row.push(f); f = ''; }
    else if (ch === '\n') { row.push(f); rows.push([row, start]); row = []; f = ''; line++; start = line; }
    else if (ch !== '\r') f += ch;
  }
  if (f || row.length) { row.push(f); rows.push([row, start]); }
  const [[h], ...body] = rows;
  return body.map(([r, ln]) => ({ ln: ln - 1, row: Object.fromEntries(h.map((k, i) => [k, r[i] ?? ''])) }));
}

test('the case file meets the AI-003 shape: 60+ cases, 10+ Finance, 5+ negatives, cross-module chains', () => {
  assert.ok(header.version, 'suite header has a version');
  assert.ok(cases.length >= 60, `only ${cases.length} cases`);
  const n = mod => cases.filter(c => c.module === mod).length;
  assert.ok(n('finance') >= 10, 'at least 10 Finance cases');
  assert.ok(n('hr') >= 10 && n('psa') >= 10, 'HR and PSA covered');
  assert.ok(n('cross') >= 5, 'cross-module chain cases');
  assert.ok(cases.filter(c => c.negative).length >= 5, 'at least 5 negative cases');
  assert.equal(new Set(cases.map(c => c.id)).size, cases.length, 'case ids are unique');
  for (const c of cases) {
    assert.ok(MODULES.includes(c.module), `${c.id}: module ${c.module}`);
    assert.ok(ORIGINS.includes(c.origin), `${c.id}: origin must be one of ${ORIGINS}`);
    assert.ok(c.question?.length > 10, `${c.id}: question`);
    assert.ok(Array.isArray(c.plan) && c.plan.length, `${c.id}: plan`);
    assert.ok(c.justified_by?.file, `${c.id}: justified_by`);
    if (c.negative) assert.deepEqual(c.expect, [], `${c.id}: a negative case expects no ids`);
    else assert.ok(c.expect.length, `${c.id}: expect`);
  }
});

test('every expected id resolves in the bundle the suite runs against', () => {
  const B = m.B, lc = s => s.toLowerCase();
  const sets = {
    table: new Set(B.tables.map(t => t.id)),
    bp: new Set(B.business_processes.map(b => b.bp_id)),
    op: new Set(B.operations.map(o => lc(o.op_id))),
    domain: new Set([...B.domains.map(d => d.domain), ...B.domain_groups.map(d => d.domain), ...B.business_processes.map(b => b.policy_domain).filter(Boolean)]),
    group: new Set([...B.security_groups.map(g => g.name), ...B.domain_groups.map(g => g.group), ...B.business_processes.flatMap(b => [...(b.initiators ?? []), ...(b.approvers ?? []), ...(b.viewers ?? [])])]),
    target: new Set(B.target_schema.map(t => t.target_table)),
  };
  const bad = [];
  for (const c of cases) for (const e of c.expect) {
    const { kind, id } = parseRef(e);
    if (!sets[kind].has(kind === 'op' ? lc(id) : id)) bad.push(`${c.id}: ${e}`);
  }
  assert.deepEqual(bad, [], 'expected ids that do not resolve in mcp/data/map.json.gz');
});

test('every case names the KB row that justifies it, and the row is there', () => {
  const cache = new Map();
  const bad = [];
  for (const c of cases) {
    const j = c.justified_by, file = j.file;
    assert.ok(file.startsWith('kb/snapshot/'), `${c.id}: justification must come from the pinned KB snapshot`);
    if (j.row) {
      if (!cache.has(file)) cache.set(file, csvRows(file));
      const hit = cache.get(file).find(({ row }) => Object.entries(j.row).every(([k, v]) => row[k] === v));
      if (!hit) bad.push(`${c.id}: no row ${JSON.stringify(j.row)} in ${file}`);
    } else {
      const text = readFileSync(path.join(ROOT, file), 'utf8');
      if (j.contains && !text.includes(j.contains)) bad.push(`${c.id}: ${file} does not contain ${j.contains}`);
      if (j.absent && text.toLowerCase().includes(j.absent.toLowerCase())) bad.push(`${c.id}: ${file} mentions ${j.absent}, so it is not a negative`);
      if (!j.contains && !j.absent) bad.push(`${c.id}: justified_by needs row, contains or absent`);
    }
  }
  assert.deepEqual(bad, []);
});

test('the map scores at or above the suite minimum (scripted run, in-process server)', async () => {
  const results = await runScripted(await localClient(), cases);
  const card = scorecard({ header, results, endpoint: 'local', mode: 'scripted' });
  const failed = results.filter(r => !r.pass).map(r => `${r.id}: ${r.missing.join(', ')} ${r.errors.join('; ')}`);
  assert.ok(card.score >= header.min_score, `score ${card.score} < ${header.min_score}\n${failed.join('\n')}`);
});

test('breaking a tool (renaming trace_chain\'s op_id field) lowers the score below the minimum', async () => {
  const wrap = (tool, env) => tool !== 'trace_chain' ? env
    : { ...env, rows: env.rows.map(({ op_id, ...r }) => ({ ...r, operation: op_id })) };
  const results = await runScripted(await localClient({ wrap }), cases);
  const card = scorecard({ header, results, endpoint: 'local-broken', mode: 'scripted' });
  assert.ok(card.score < header.min_score, `score ${card.score} should drop below ${header.min_score}`);
});

test('a wrong expectation fails, and a negative fails when the name is found', async () => {
  const client = await localClient();
  const [wrong] = await runScripted(client, [{ id: 'T1', module: 'hr', expect: ['op:Staffing.Terminate_Employee'], plan: [['trace_chain', { start: 'Hire', kb: 'hr' }]] }]);
  assert.equal(wrong.pass, false);
  const [neg] = await runScripted(client, [{ id: 'T2', module: 'negative', negative: true, expect: [], plan: [['find_object', { query: 'Hire' }]] }]);
  assert.equal(neg.pass, false);
});

test('a broken endpoint cannot pass the negative cases', async () => {
  const negatives = cases.filter(c => c.negative);
  const failing = { call: async () => ({ ok: false, transport: true, text: 'Unknown tool: find_object', bytes: 0 }) };
  assert.equal((await runScripted(failing, negatives)).filter(r => r.pass).length, 0, 'JSON-RPC errors are not "does not exist"');
  const real = await localClient();
  const noMatch = { call: async (t, a) => { const r = await real.call(t, { ...a, query: 'Hire' }); return r.ok ? { ...r, env: { ...r.env, rows: r.env.rows.map(({ match, ...x }) => x) } } : r; } };
  assert.equal((await runScripted(noMatch, negatives)).filter(r => r.pass).length, 0, 'rows without a match field are not "does not exist"');
});

test('id extraction and answer parsing', () => {
  const refs = refsOf({ subject: { as: 'operation', op_id: 'Echoed_Input.Not_Resolved' }, rows: [{ bp_id: 'hire', op_id: 'Staffing.Hire_Employee', table_ids: ['worker'], domains: ['Job Information'] }] });
  for (const r of ['bp:hire', 'op:staffing.hire_employee', 'table:worker', 'domain:Job Information']) assert.ok(refs.has(r), r);
  assert.ok(!refs.has('op:echoed_input.not_resolved'), 'the subject can echo the input, so it is not read');
  assert.deepEqual(parseAnswer('Done.\n```json\n{"exists": false, "ids": []}\n```'), { exists: false, ids: [] });
  assert.deepEqual(parseAnswer('```json\n{"ids": ["bp:hire"]}\n```'), { exists: true, ids: ['bp:hire'] });
  assert.equal(parseAnswer('no json here'), null);
});
