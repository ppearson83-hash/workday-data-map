#!/usr/bin/env node
// AI-011: cost per accepted draft by process, for the demo company, from trace and event-log rows only.
//   node mcp/act/trace_demo.mjs [--out FILE.md]
// Builds the reference database, runs four traced agent runs through the act engine (a time entry the rule
// completes, one a project manager approves, a run that drafts nothing, and a hire draft nobody has accepted yet),
// then reads core_cost_per_accepted_draft. The model is a stand-in that reports token usage; its price is a
// placeholder (the shipped budget allows free models only, so the demo lifts it in its own throwaway database).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { openReferenceDb, uid } from './db.mjs';
import { loadPolicy } from './policy.mjs';
import { createActServer } from './engine.mjs';
import { REFERENCE_COMMANDS } from './commands/index.mjs';
import { startRun, signInEveryone } from './trace.mjs';

export const DEMO_PRICE = { input_per_mtok: 3, output_per_mtok: 15, currency: 'USD' };
export const AGENT = 'act-reference-agent';

// A stand-in model: every call reports the same usage.
export const standInModel = (usage = { input_tokens: 1200, output_tokens: 300 }) =>
  ({ messages: { create: async () => ({ content: [{ type: 'text', text: 'ok' }], stop_reason: 'end_turn', usage }) } });

export async function decideAs(db, person_id, task_id, decision) {
  return db.transaction(async (tx) => {
    const sub = (await tx.query(`select auth_user_id from person where id = $1`, [person_id])).rows[0].auth_user_id;
    await tx.query(`select set_config('request.jwt.claims', $1, true)`, [JSON.stringify({ sub })]);
    await tx.exec('set local role core_app');
    await tx.query(`select core_decide_task($1, $2, 'demo decision')`, [task_id, decision]);
  });
}

/** One traced agent run: the model is called once, then the command is dry-run and (optionally) submitted. */
export async function tracedCommand(db, server, session, { process, input, key, submit = true, price = DEMO_PRICE }) {
  const run = await startRun(db, session, { model: 'demo-model', model_version: 'demo-model-1', prompt_version: 'act-agent-1',
    tool_schema_version: 'act-registry-1', process, price });
  await run.wrapModel(standInModel()).messages.create({});
  const s = { ...session, agent_run_id: run.id };
  const d = await run.tool('act_dry_run', () => server.dryRun(s, { command: process, input }));
  let r = null;
  if (submit && !d.error) r = await run.tool('act_submit', () => server.submit(s, { command: process, input, dry_run_token: d.dry_run_token, idempotency_key: key }));
  await run.finish(!submit ? 'abandoned' : r?.status === 'completed' ? 'completed' : r?.status === 'draft_saved' ? 'drafted' : r?.error ? 'error' : 'submitted');
  return { run, d, r };
}

export async function runDemo(db) {
  await signInEveryone(db);
  // The shipped budget allows free models only (no paid services). The demo prices its stand-in model with a
  // placeholder to show the arithmetic, so it lifts that budget in its own throwaway database.
  await db.query(`delete from model_budget where scope = 'tenant' and monthly_limit = 0`);
  const server = createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} });
  const session = { person_id: await uid(db, 'person', 42), via_agent: AGENT };
  const byId = Object.fromEntries(REFERENCE_COMMANDS.map((c) => [c.id, c]));
  const time = byId['psa/enter_time'].conformance, hire = byId['hr/hire'].conformance;
  await tracedCommand(db, server, session, { process: 'psa/enter_time', input: time.valid, key: 'ai011-demo-time-1' });
  const b = await tracedCommand(db, server, session, { process: 'psa/enter_time', input: time.out_of_policy, key: 'ai011-demo-time-2' });
  const task = (await db.query(`select assignee_person_id from bp_task where id = $1`, [b.r.task_id])).rows[0];
  await decideAs(db, task.assignee_person_id, b.r.task_id, 'approved');
  await tracedCommand(db, server, session, { process: 'psa/enter_time', input: time.variant, key: 'ai011-demo-time-3', submit: false });
  // The hire is drafted for person 3, the HR partner for SUP-018 (fixtures), who may start one (HR-030).
  await tracedCommand(db, server, { ...session, person_id: await uid(db, 'person', 3) }, { process: 'hr/hire', input: hire.valid, key: 'ai011-demo-hire-1' });
  return (await db.query(`select process, cost_currency, runs, drafts, accepted, cost, cost_per_accepted_draft
    from core_cost_per_accepted_draft order by process`)).rows;
}

export function reportMarkdown(rows) {
  return ['## Cost per accepted draft by process (demo company, AI-011)', '',
    'From agent_run and event_log only. A draft is accepted when a rule completed it or a person approved its process. Prices are a placeholder.', '',
    '| Process | Runs | Drafts | Accepted | Cost | Cost per accepted draft |', '|---|---|---|---|---|---|',
    ...rows.map((r) => `| ${r.process} | ${r.runs} | ${r.drafts} | ${r.accepted} | ${r.cost_currency} ${Number(r.cost).toFixed(6)} | ${r.cost_per_accepted_draft == null ? 'none accepted' : `${r.cost_currency} ${Number(r.cost_per_accepted_draft).toFixed(6)}`} |`), ''].join('\n');
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const db = await openReferenceDb();
  const md = reportMarkdown(await runDemo(db));
  await db.close();
  const i = process.argv.indexOf('--out');
  if (i > 0) fs.writeFileSync(process.argv[i + 1], md);
  console.log(md);
}
