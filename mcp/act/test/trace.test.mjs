// AI-011: every agent run is traced (core 0032), model calls stop at the budget while the task stays doable without
// the model, cost per accepted draft comes from trace and event-log rows, and no special-category text reaches the
// trace store.
//   npm ci --prefix mcp/act && node --test mcp/act/test/trace.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { openReferenceDb, uid } from '../db.mjs';
import { loadPolicy } from '../policy.mjs';
import { createActServer } from '../engine.mjs';
import { REFERENCE_COMMANDS } from '../commands/index.mjs';
import { startRun, checkBudget, budgetUsed, signInEveryone, BudgetExceeded, rowCount } from '../trace.mjs';
import { runDemo, tracedCommand, standInModel, DEMO_PRICE, AGENT } from '../trace_demo.mjs';
import { openTraceStore, TRACE_FIELDS } from '../../../evals/trace_store.mjs';
import { runModel } from '../../../evals/lib.mjs';

const enterTime = REFERENCE_COMMANDS.find((c) => c.id === 'psa/enter_time');
const base = { model: 'demo-model', model_version: 'demo-model-1', prompt_version: 'p-1', tool_schema_version: 't-1', process: 'test', price: DEMO_PRICE };

async function setup({ keepShippedBudget = false } = {}) {
  const db = await openReferenceDb();
  await signInEveryone(db);
  const session = { person_id: await uid(db, 'person', 42), via_agent: AGENT };
  if (!keepShippedBudget) await db.query(`delete from model_budget`);   // these tests set their own budgets
  return { db, session, server: createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} }) };
}

// A stand-in for an MCP map server and a model that asks for one tool call and then answers.
const fakeMap = { label: 'fake', async listTools() { return [{ name: 'find_object', description: 'find', inputSchema: { type: 'object' } }]; },
  async call() { return { ok: true, text: JSON.stringify({ results: [{ ref: 'table:worker' }, { ref: 'table:position' }] }), bytes: 80 }; } };
function scriptedModel(answer = '{"exists": true, "ids": ["table:worker"]}') {
  return { messages: { async create({ messages }) {
    const asked = messages.some((m) => Array.isArray(m.content) && m.content.some((b) => b.type === 'tool_result'));
    return asked
      ? { content: [{ type: 'text', text: answer }], stop_reason: 'end_turn', usage: { input_tokens: 900, output_tokens: 40 } }
      : { content: [{ type: 'tool_use', id: 't1', name: 'find_object', input: { query: 'worker' } }], stop_reason: 'tool_use', usage: { input_tokens: 700, output_tokens: 20 } };
  } } };
}

test('after an eval run, the trace store has one complete trace per case, with no null model or cost', async () => {
  const db = await openReferenceDb();
  try {
    await db.query(`delete from model_budget`);   // priced stand-in model: lift the shipped free-only budget
    const store = await openTraceStore({ db, model: 'demo-model', model_version: 'demo-model-1', prompt_version: 'map-answer-1',
      process: 'eval:map', price: DEMO_PRICE, tools: await fakeMap.listTools() });
    const cases = ['MAP-001', 'MAP-002', 'MAP-003'].map((id) => ({ id, module: 'map', question: `Which object is ${id}?`, expect: ['table:worker'] }));
    const results = await runModel(fakeMap, cases, { model: 'demo-model', trace: store.tracer, anthropic: scriptedModel() });
    const t = await store.report(results);
    assert.deepEqual(t.problems, []);
    assert.equal(t.traces.length, 3);
    for (const tr of t.traces) {
      for (const f of TRACE_FIELDS) assert.notEqual(tr[f], null, `${tr.case_ref}.${f}`);
      assert.equal(tr.model, 'demo-model');
      assert.equal(tr.outcome, 'passed');
      assert.equal(tr.input_tokens, 1600);
      assert.equal(Number(tr.cost), (1600 * 3 + 60 * 15) / 1e6);
      assert.equal(tr.tool_calls.length, 1);
      assert.equal(tr.tool_calls[0].tool, 'find_object');
      assert.equal(tr.tool_calls[0].row_count, 2);
      assert.ok(tr.tool_calls[0].latency_ms >= 0);
    }
    assert.deepEqual(t.traces.map((x) => x.case_ref).sort(), ['MAP-001', 'MAP-002', 'MAP-003']);
  } finally { await db.close(); }
});

test('a budget below current spend stops the next model call with a named error; the task still completes without the model', async () => {
  const { db, session, server } = await setup();
  try {
    assert.equal(await budgetUsed(db), null, 'no budget ships with a figure');
    const run = await startRun(db, session, { ...base, process: 'psa/enter_time' });
    const model = run.wrapModel(standInModel());
    await model.messages.create({});                                   // spends 0.0081
    await db.query(`insert into model_budget (scope, monthly_limit, note) values ('tenant', 0.005, 'test')`);
    await assert.rejects(model.messages.create({}), (e) => e instanceof BudgetExceeded && e.code === 'MODEL_BUDGET_EXCEEDED' && /tenant model budget/.test(e.message));
    await run.finish('budget_refused');
    await assert.rejects(startRun(db, session, base), (e) => e.code === 'MODEL_BUDGET_EXCEEDED');
    assert.ok(await budgetUsed(db) > 1);
    // The same task through the non-model path: the person calls the command directly.
    const me = { person_id: session.person_id };
    const d = await server.dryRun(me, { command: enterTime.id, input: enterTime.conformance.valid });
    const s = await server.submit(me, { command: enterTime.id, input: enterTime.conformance.valid, dry_run_token: d.dry_run_token, idempotency_key: 'ai011-no-model-1' });
    assert.ok(['completed', 'awaiting_approval'].includes(s.status), JSON.stringify(s));
  } finally { await db.close(); }
});

test('a priced model that reports no usage is not recorded as free, and a budget used up mid-run stops the next call', async () => {
  const { db, session } = await setup();
  try {
    const run = await startRun(db, session, base);
    const noUsage = { messages: { create: async () => ({ content: [], stop_reason: 'end_turn' }) } };
    await assert.rejects(run.wrapModel(noUsage).messages.create({}), /no token usage/);
    const spent = Number((await db.query('select core_model_spend() as s')).rows[0].s);
    await db.query(`insert into model_budget (scope, monthly_limit) values ('tenant', $1)`, [spent + 0.001]);
    const model = run.wrapModel(standInModel());
    await model.messages.create({});                                   // records 0.0081: the budget is now used up
    await assert.rejects(model.messages.create({}), (e) => e.code === 'MODEL_BUDGET_EXCEEDED');
    await run.finish('budget_refused');
  } finally { await db.close(); }
});

test('the shipped budget allows free models only: no paid model call is made, free runs and the commands still work', async () => {
  const { db, session } = await setup({ keepShippedBudget: true });
  try {
    const shipped = (await db.query(`select monthly_limit, allow_free from model_budget where scope = 'tenant'`)).rows;
    assert.deepEqual(shipped.map((r) => [Number(r.monthly_limit), r.allow_free]), [[0, true]]);
    const FREE = { input_per_mtok: 0, output_per_mtok: 0, currency: 'USD' };
    let called = 0;
    const paidModel = { messages: { create: async () => { called += 1; return { content: [], usage: { input_tokens: 1000, output_tokens: 100 } }; } } };
    // A paid run is refused before it opens.
    await assert.rejects(startRun(db, session, base), (e) => e.code === 'MODEL_BUDGET_EXCEEDED' && /no more paid model spend/.test(e.message));
    // A paid run opened before the budget was set to 0 makes no further paid call.
    await db.query(`update model_budget set monthly_limit = 1 where scope = 'tenant'`);
    const open = await startRun(db, session, base);
    const client = open.wrapModel(paidModel);
    await client.messages.create({});
    await db.query(`update model_budget set monthly_limit = 0 where scope = 'tenant'`);
    await assert.rejects(client.messages.create({}), (e) => e.code === 'MODEL_BUDGET_EXCEEDED');
    assert.equal(called, 1);
    await open.finish('budget_refused');
    // Paid spend this month does not stop free models.
    const free = await startRun(db, session, { ...base, price: FREE });
    await free.wrapModel(standInModel()).messages.create({});
    await free.finish('answered');
    assert.equal(Number((await db.query(`select cost from agent_run where id = $1`, [free.id])).rows[0].cost), 0);
    // allow_free = false stops free models too.
    await db.query(`update model_budget set allow_free = false where scope = 'tenant'`);
    await assert.rejects(startRun(db, session, { ...base, price: FREE }), (e) => e.code === 'MODEL_BUDGET_EXCEEDED' && /free models included/.test(e.message));
  } finally { await db.close(); }
});

test('a person budget stops that person only', async () => {
  const { db, session } = await setup();
  try {
    const other = { person_id: await uid(db, 'person', 3), via_agent: AGENT };
    await db.query(`insert into model_budget (scope, person_id, monthly_limit) values ('person', $1, 0.001)`, [session.person_id]);
    const mine = await startRun(db, session, base);
    await mine.wrapModel(standInModel()).messages.create({});          // 0.0081 > 0.001
    await mine.finish('answered');
    await assert.rejects(checkBudget(db, session), (e) => e.code === 'MODEL_BUDGET_EXCEEDED' && /person model budget/.test(e.message));
    await assert.rejects(startRun(db, session, base), (e) => e.code === 'MODEL_BUDGET_EXCEEDED');
    await checkBudget(db, other);
    const r = await startRun(db, other, base);
    await r.finish('answered');
  } finally { await db.close(); }
});

test('cost per accepted draft by process, for the demo company, from trace and event-log rows', async () => {
  const db = await openReferenceDb();
  try {
    const rows = await runDemo(db);
    const by = Object.fromEntries(rows.map((r) => [r.process, r]));
    assert.equal(Number(by['psa/enter_time'].runs), 3);
    assert.equal(Number(by['psa/enter_time'].drafts), 2);
    assert.equal(Number(by['psa/enter_time'].accepted), 2);         // one by rule R-TIME-001, one approved by the project manager
    assert.equal(Number(by['psa/enter_time'].cost_per_accepted_draft), 0.01215);
    assert.equal(Number(by['hr/hire'].accepted), 0);
    assert.equal(by['hr/hire'].cost_per_accepted_draft, null);
    // Every draft event points at its traced run.
    const ev = (await db.query(`select count(*)::int as n from event_log where agent_run_id is not null`)).rows[0].n;
    assert.equal(ev, 3);
  } finally { await db.close(); }
});

test('prompt and response bodies with special-category fields never reach the trace store', async () => {
  const { db, session, server } = await setup();
  try {
    const secret = 'Ethnicity-ZQX-Marker';
    const prompt = { category: 'ethnicity', value: secret, purpose: 'equality_monitoring' };   // fields tagged special_category
    const echo = { messages: { create: async (req) => ({ content: [{ type: 'text', text: `value: ${secret} ${JSON.stringify(req)}` }],
      stop_reason: 'end_turn', usage: { input_tokens: 10, output_tokens: 10 } }) } };
    const run = await startRun(db, session, { ...base, process: 'psa/enter_time', case_ref: `case ${secret} with spaces` });
    await run.wrapModel(echo).messages.create({ messages: [{ role: 'user', content: JSON.stringify(prompt) }] });
    await run.tool(`lookup ${secret}`, async () => ({ ok: false, code: `bad ${secret}`, text: secret }));
    const s = { ...session, agent_run_id: run.id };
    const input = { ...enterTime.conformance.valid, comment: `Equality survey: ${secret}` };
    const d = await server.dryRun(s, { command: enterTime.id, input });
    await run.tool('act_submit', () => server.submit(s, { command: enterTime.id, input, dry_run_token: d.dry_run_token, idempotency_key: 'ai011-sc-1' }));
    await run.finish('completed');
    const dump = JSON.stringify((await db.query(`select (select json_agg(r) from agent_run r) as runs,
      (select json_agg(c) from agent_tool_call c) as calls`)).rows[0]);
    assert.ok(!dump.includes(secret), 'a special-category value reached the trace store');
    assert.ok(!dump.includes('ethnicity'), 'a special-category field reached the trace store');
    // And the table itself refuses free text, whoever writes it.
    await assert.rejects(db.query(`update agent_run set process = 'value: ethnicity Example' where id = $1`, [run.id]), /agent_run|closed run|check/);
    await assert.rejects(db.query(`insert into agent_tool_call (run_id, seq, tool, latency_ms, row_count, ok, error_code)
      values ($1, 99, 'x', 1, 0, false, 'Ethnicity: Example group')`, [run.id]), /check constraint/);
  } finally { await db.close(); }
});

test('a run is closed once, and only its own session records on it', async () => {
  const { db, session } = await setup();
  try {
    const run = await startRun(db, session, base);
    const other = { person_id: await uid(db, 'person', 3), via_agent: AGENT };
    const theirs = await startRun(db, other, base);
    await assert.rejects(startRunTool(db, session, theirs.id), /not this session/);
    await run.finish('answered');
    await assert.rejects(startRunTool(db, session, run.id), /already closed/);
    await theirs.finish('answered');
  } finally { await db.close(); }
});

async function startRunTool(db, session, runId) {
  const { asSession } = await import('../trace.mjs');
  return asSession(db, session, (tx) => tx.query(`select core_record_agent_tool_call($1, 'x', 1, 0, true, null)`, [runId]));
}

test('row counts come from the result shape', () => {
  assert.equal(rowCount([1, 2, 3]), 3);
  assert.equal(rowCount({ rows: [1] }), 1);
  assert.equal(rowCount({ text: '{"results":[1,2]}' }), 2);
  assert.equal(rowCount(null), 0);
});
