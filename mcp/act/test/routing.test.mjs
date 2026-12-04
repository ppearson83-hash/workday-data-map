// AI-013: task classes route to model tiers by configuration, and every process has a no-model path.
//   npm ci --prefix mcp/act && node --test mcp/act/test/routing.test.mjs
// No network and no model: the "model" here is a stand-in that reports token usage, or one that fails the test if
// anything calls it.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { openReferenceDb, uid } from '../db.mjs';
import { loadPolicy } from '../policy.mjs';
import { createActServer } from '../engine.mjs';
import { REFERENCE_COMMANDS } from '../commands/index.mjs';
import { signInEveryone } from '../trace.mjs';
import { standInModel, AGENT, decideAs } from '../trace_demo.mjs';
import { startRoutedRun } from '../routed.mjs';
import { CONFIG, CLASSES, route } from '../../../ai/router.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REGISTRY = path.join(HERE, '..', 'registry', 'commands');
const withTier = (cls, tier) => ({ ...CONFIG, classes: { ...CONFIG.classes, [cls]: { ...CONFIG.classes[cls], tier } } });

async function setup() {
  const db = await openReferenceDb();
  await signInEveryone(db);
  return { db, person: await uid(db, 'person', 42),
    server: createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} }) };
}
const traceRows = async (db) => (await db.query(`select model, model_version, process, input_tokens, output_tokens, cost
  from agent_run order by started_at`)).rows;

test('changing a class\'s tier in the configuration changes the model the next trace records, with no code change', async () => {
  const { db, person } = await setup();
  try {
  const session = { person_id: person, via_agent: AGENT };
  const run1 = await startRoutedRun(db, session, { taskClass: 'text_to_sql', process: 'nl2sql/question', prompt_version: 'nl2sql-1', tool_schema_version: 'none' },
    { config: withTier('text_to_sql', 'free-coder') });
  await run1.wrapModel(standInModel()).messages.create({});
  await run1.finish('answered');
  const run2 = await startRoutedRun(db, session, { taskClass: 'text_to_sql', process: 'nl2sql/question', prompt_version: 'nl2sql-1', tool_schema_version: 'none' },
    { config: withTier('text_to_sql', 'free-general') });
  await run2.wrapModel(standInModel()).messages.create({});
  await run2.finish('answered');
  const rows = await traceRows(db);
  assert.equal(rows.length, 2);
  assert.equal(rows[0].model, CONFIG.tiers['free-coder'].model);
  assert.equal(rows[1].model, CONFIG.tiers['free-general'].model);
  assert.notEqual(rows[0].model, rows[1].model);
  assert.equal(run2.route.tier, 'free-general');
  // Free tiers: tokens are counted, nothing is paid
  for (const r of rows) { assert.equal(r.input_tokens, 1200); assert.equal(Number(r.cost), 0); }
  // A class set to off starts no run at all: the form is the path
  assert.equal(await startRoutedRun(db, session, { taskClass: 'text_to_sql', process: 'nl2sql/question', prompt_version: 'p', tool_schema_version: 't' },
    { config: withTier('text_to_sql', 'off') }), null);
  assert.equal((await traceRows(db)).length, 2);
  } finally { await db.close(); }
});

test('the shipped routing.json is what an unconfigured call uses', async () => {
  const shipped = JSON.parse(fs.readFileSync(path.join(HERE, '..', '..', '..', 'ai', 'routing.json'), 'utf8'));
  for (const cls of CLASSES) {
    const tier = shipped.tiers[shipped.classes[cls].tier];
    const r = route(cls);
    assert.equal(r.off, tier.provider === 'none', cls);
    if (!r.off) assert.equal(r.model, tier.model, cls);
  }
});

test('with model calls off, every registry command completes through its form and the trace store shows zero model calls', async () => {
  const { db, person, server } = await setup();
  try {
  const env = { AI_MODELS: 'off' };
  // Every class is off, so no call site can start a model run
  for (const cls of CLASSES) {
    assert.equal(route(cls, { env }).off, true, cls);
    assert.equal(await startRoutedRun(db, { person_id: person, via_agent: AGENT }, { taskClass: cls, process: 'x', prompt_version: 'p', tool_schema_version: 't' }, { env }), null, cls);
  }
  // Every command in the registry has a reference command, so the loop below covers the whole registry
  const registry = fs.readdirSync(REGISTRY).filter((f) => f.endsWith('.json')).map((f) => JSON.parse(fs.readFileSync(path.join(REGISTRY, f), 'utf8')).id).sort();
  const reference = REFERENCE_COMMANDS.map((c) => c.id).sort();
  assert.deepEqual(registry.filter((id) => !reference.includes(id)), [], 'a registry command with no reference command');
  assert.ok(registry.length >= 4);
  // The demo: a hire, a time entry, a finance draft (journal; the registry has no invoice command yet) and time off,
  // each filled in by the person (no agent) from the command's valid example and submitted: completed by its rule, or
  // waiting for the approver, who decides in the inbox (a person's decision, never a model's), and then completed
  const outcomes = {}, decided = {};
  for (const cmd of REFERENCE_COMMANDS) {
    // The person the command's own examples are for (hr/hire: person 3, who may start a hire, HR-030)
    const form = { person_id: cmd.conformance.session?.person ? await uid(db, 'person', cmd.conformance.session.person) : person, via_agent: null };
    const input = cmd.conformance.valid;
    const d = await server.dryRun(form, { command: cmd.id, input });
    assert.ok(!d.error, `${cmd.id} dry run: ${JSON.stringify(d.error)}`);
    const r = await server.submit(form, { command: cmd.id, input, dry_run_token: d.dry_run_token, idempotency_key: `ai013-form-${cmd.id}` });
    assert.ok(!r.error, `${cmd.id} submit: ${JSON.stringify(r.error)}`);
    assert.ok(['completed', 'awaiting_approval'].includes(r.status), `${cmd.id}: ${r.status}`);
    // Each approver decides their open task in the inbox, step by step, until the process ends (HR-030 lets the hire
    // through approval); a chain longer than five steps fails the test rather than looping
    decided[cmd.id] = 0;
    for (let step = 0; r.status === 'awaiting_approval'; step++) {
      const open = (await db.query(`select id, assignee_person_id from bp_task where bp_instance_id = $1 and status = 'open'`, [r.bp_instance_id])).rows;
      if (!open.length) break;
      assert.ok(step < 5, `${cmd.id}: more than five approval steps`);
      for (const t of open) {
        assert.ok(t.assignee_person_id, `${cmd.id}: an open task with no person to decide it`);
        await decideAs(db, t.assignee_person_id, t.id, 'approved'); decided[cmd.id]++;
      }
    }
    if (r.bp_instance_id) {
      const bp = (await db.query(`select status from bp_instance where id = $1`, [r.bp_instance_id])).rows[0];
      assert.ok(['completed', 'approved'].includes(bp.status), `${cmd.id}: process ended ${bp.status}`);
      outcomes[cmd.id] = bp.status;
    } else outcomes[cmd.id] = r.status;
  }
  for (const id of ['hr/hire', 'psa/enter_time']) assert.equal(outcomes[id], 'completed', id);
  assert.ok(decided['hr/hire'] > 0, 'the hire went through a person\'s approval (HR-030)');
  assert.ok(Object.keys(outcomes).some((id) => id.startsWith('finance/')), 'a finance draft');
  // The trace store: no agent run, no model call, no token
  const t = (await db.query(`select count(*)::int as runs, coalesce(sum(input_tokens + output_tokens), 0)::int as tokens from agent_run`)).rows[0];
  assert.deepEqual(t, { runs: 0, tokens: 0 });
  } finally { await db.close(); }
});

test('routing.json "models": "off" turns every class off, like AI_MODELS=off', () => {
  const off = { ...CONFIG, models: 'off' };
  for (const cls of CLASSES) assert.equal(route(cls, { config: off }).off, true, cls);
});
