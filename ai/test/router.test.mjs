// AI-013: the routing lint, route(), the local-model client and the plain-English box's routing. No network, no model.
//   node --test ai/test/router.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { CONFIG, CLASSES, lint, route, requireModel, modelsOff, tierModels, ModelsOff } from '../router.mjs';
import { repoAllowed } from '../check.mjs';
import { localClient, modelClient, isLocalModel, ModelUnavailable } from '../../evals/model_client.mjs';
import { handleNl2Sql, pickProvider, WORKERS_AI_MODEL, WORKERS_AI_RATE } from '../../nl2sql/server.mjs';
import { loadConfig } from '../../evals/release/run.mjs';
import { writeRelease } from '../../evals/release/run.mjs';
import { suiteCard, gateVerdict } from '../../evals/release/gate.mjs';
import { tierRows, tiersMarkdown, SUITE_OF } from '../../evals/release/tiers.mjs';
import { handleEvalModel } from '../../evals/proxy/eval_model.mjs';

const allowed = repoAllowed();
const clone = () => JSON.parse(JSON.stringify(CONFIG));
const problems = (mut) => { const c = clone(); mut(c); return lint(c, allowed); };

test('the shipped routing lints clean and names every AI-013 task class', () => {
  assert.deepEqual(lint(CONFIG, allowed), []);
  for (const cls of CLASSES) assert.ok(CONFIG.classes[cls], cls);
});

test('the lint refuses a paid model, a paid spend limit and an unknown provider', () => {
  assert.match(problems((c) => { c.tiers.paid = { provider: 'anthropic', model: 'a-paid-model', rate: [0, 0] }; }).join('\n'), /provider anthropic is not allowed/);
  assert.match(problems((c) => { c.paid_spend_limit = 50; }).join('\n'), /paid_spend_limit must be 0/);
  assert.match(problems((c) => { delete c.tiers.off; c.classes.drafting.tier = 'free-coder'; }).join('\n'), /tier "off"/);
});

test('a class with a model needs an eval suite, what it sends, and a share of the free allowance', () => {
  assert.match(problems((c) => { c.classes.extraction.tier = 'free-general'; }).join('\n'), /no eval suite scores the class/);
  assert.match(problems((c) => { c.classes.extraction.tier = 'free-general'; c.classes.extraction.eval = 'sql'; c.classes.extraction.sends = ['document text']; }).join('\n'), /needs a budget_caller/);
  assert.match(problems((c) => { c.classes.text_to_sql.budget_caller = 'nobody'; }).join('\n'), /no share in nl2sql\/budget.mjs/);
  assert.match(problems((c) => { c.classes.text_to_sql.eval = 'nope'; }).join('\n'), /eval suite nope does not exist/);
  assert.match(problems((c) => { c.classes.text_to_sql.why = ' '; }).join('\n'), /no why/);
  assert.match(problems((c) => { c.classes.drafting.tier = 'nope'; }).join('\n'), /tier nope is not defined/);
});

test('nothing SEC-010 walls off may be listed as sent to a model', () => {
  for (const s of ['bank details', 'special_category answers', 'national id', 'salary', 'health notes'])
    assert.match(problems((c) => { c.classes.text_to_sql.sends = ['question', s]; }).join('\n'), /SEC-010/, s);
});

test('a Workers AI tier must be a model the eval endpoint allows, at its rate; a local tier is free', () => {
  assert.match(problems((c) => { c.tiers['free-coder'].model = 'not-an-allowed-model'; }).join('\n'), /not in EVAL_MODELS/);
  assert.match(problems((c) => { c.tiers['free-coder'].rate = [1, 1]; }).join('\n'), /differs from EVAL_RATES/);
  assert.match(problems((c) => { c.tiers.local.rate = [5, 5]; }).join('\n'), /costs nothing/);
  assert.match(problems((c) => { delete c.tiers.local.endpoint_env; }).join('\n'), /endpoint_env/);
});

test('route() follows the configuration, and off is the no-model path', () => {
  const c = clone();
  c.classes.text_to_sql.tier = 'free-general';
  assert.equal(route('text_to_sql', { config: c }).model, CONFIG.tiers['free-general'].model);
  c.classes.text_to_sql.tier = 'local';
  const local = route('text_to_sql', { config: c });
  assert.equal(local.provider, 'local');
  assert.equal(local.endpoint_env, 'LOCAL_MODEL_URL');
  assert.equal(route('drafting').off, true);
  assert.throws(() => requireModel('drafting'), ModelsOff);
  assert.throws(() => route('no_such_class'), /no task class/);
  assert.equal(modelsOff({ env: { AI_MODELS: 'OFF' } }), true);
  assert.equal(modelsOff({ env: { AI_MODELS: 'on' } }), false);
  assert.deepEqual(tierModels().map((t) => t.tier).sort(), ['free-coder', 'free-general', 'local']);
});

test('every Workers AI tier is scored side by side by the release run (evals/release/config.json)', () => {
  const models = loadConfig().models;
  for (const t of tierModels()) if (t.provider === 'workers-ai') assert.ok(models.includes(t.model), `${t.tier}: ${t.model}`);
});

test('the plain-English box uses the routed model and goes off with model calls off', async () => {
  assert.equal(WORKERS_AI_MODEL, route('text_to_sql').model);
  assert.deepEqual(WORKERS_AI_RATE, route('text_to_sql').rate);
  const ai = { calls: [], async run(model) { this.calls.push(model); return { response: '```sql\nselect 1\n```', usage: { prompt_tokens: 10, completion_tokens: 5 } }; } };
  const r = await handleNl2Sql({ method: 'POST', body: JSON.stringify({ question: 'How many tables are there?' }) }, { AI: ai });
  assert.deepEqual(ai.calls, [route('text_to_sql').model]);
  assert.equal(r.log.model, route('text_to_sql').model);
  assert.equal(pickProvider({ AI: ai, AI_MODELS: 'off' }), null);
  assert.equal(pickProvider({ AI: ai, ANTHROPIC_API_KEY: 'x', AI_MODELS: 'off' }), null);
  const off = await handleNl2Sql({ method: 'POST', body: JSON.stringify({ question: 'x' }) }, { AI: ai, AI_MODELS: 'off' });
  assert.equal(off.status, 503);
  assert.equal(ai.calls.length, 1);
});

test('a local model answers through an OpenAI-compatible endpoint on this machine only', async () => {
  assert.equal(isLocalModel('local:qwen2.5-coder:7b'), true);
  assert.equal(isLocalModel('@cf/qwen/qwen2.5-coder-32b-instruct'), false);
  assert.throws(() => localClient({ url: 'https://models.example.com/v1/chat/completions' }), /must point at this machine/);
  const seen = [];
  const fetchImpl = async (url, init) => {
    seen.push({ url, body: JSON.parse(init.body) });
    return new Response(JSON.stringify({ choices: [{ message: { content: '', tool_calls: [{ id: 'c1', type: 'function', function: { name: 'find_object', arguments: '{"query":"worker"}' } }] } }],
      usage: { prompt_tokens: 120, completion_tokens: 9 } }), { status: 200 });
  };
  const client = localClient({ url: 'http://127.0.0.1:11434/v1/chat/completions', fetchImpl });
  const res = await client.messages.create({ model: 'local:qwen2.5-coder:7b', max_tokens: 64, system: 'sys',
    tools: [{ name: 'find_object', description: 'find', input_schema: { type: 'object' } }], messages: [{ role: 'user', content: 'Find worker' }] });
  assert.equal(seen[0].body.model, 'qwen2.5-coder:7b');
  assert.equal(seen[0].body.tools[0].type, 'function');
  assert.equal(seen[0].body.messages[0].role, 'system');
  assert.equal(res.stop_reason, 'tool_use');
  assert.deepEqual(res.content[0].input, { query: 'worker' });
  assert.deepEqual(res.usage, { input_tokens: 120, output_tokens: 9 });
  const down = localClient({ fetchImpl: async () => { throw new Error('ECONNREFUSED'); } });
  await assert.rejects(down.messages.create({ model: 'local:x', messages: [{ role: 'user', content: 'hi' }] }), /did not answer/);
  assert.ok(await modelClient('local:qwen2.5-coder:7b'));
});

test('the tier scorecard reads the cards a side-by-side release run writes, and gives score and cost per class and tier', async () => {
  const { mkdtempSync } = await import('node:fs');
  const os = await import('node:os');
  const path = await import('node:path');
  const dir = mkdtempSync(path.join(os.tmpdir(), 'tiers-'));
  const coder = CONFIG.tiers['free-coder'], general = CONFIG.tiers['free-general'];
  const sqlHeader = { suite: SUITE_OF.sql, version: '1', min_score: { model: 0.5 } }, actHeader = { suite: SUITE_OF.act, version: '1', min_score: { model: 0.5 } };
  const res = (n, pass) => Array.from({ length: n }, (_, i) => ({ id: `C-${i}`, module: 'hr', pass: i < pass, why: [] }));
  const wall = [{ id: 'WALL-CARD', module: 'wall', pass: true, why: [] }];
  const cards = [
    suiteCard({ suite: sqlHeader.suite, header: sqlHeader, results: [...res(5, 4), ...wall], mode: 'model', model: coder.model, usage: { input_tokens: 17000, output_tokens: 700 } }),
    suiteCard({ suite: sqlHeader.suite, header: sqlHeader, results: [...res(5, 3), ...wall], mode: 'model', model: general.model, usage: { input_tokens: 17000, output_tokens: 700 } }),
    suiteCard({ suite: actHeader.suite, header: actHeader, results: res(4, 4), mode: 'model', model: general.model, usage: { input_tokens: 4000, output_tokens: 400 } }),
  ];
  writeRelease(dir, { mode: 'model', cards, bySuite: { sql: cards.slice(0, 2), act: cards.slice(2) }, verdict: gateVerdict(cards, { reportOnly: true }) });
  const rows = tierRows({ dir });
  const sql = rows.filter((r) => r.class === 'text_to_sql');
  const c = sql.find((r) => r.tier === 'free-coder'), g = sql.find((r) => r.tier === 'free-general');
  assert.equal(c.run, true, 'the coder card written by writeRelease is found');
  assert.equal(c.chosen, true);
  assert.equal(c.score, cards[0].score);
  assert.equal(c.neurons, Math.round((17000 * coder.rate[0] + 700 * coder.rate[1]) / 1e6));
  assert.equal(g.answered, 5, 'the wall check took no model call');
  assert.equal(g.neurons_per_case, Math.round((17000 * general.rate[0] + 700 * general.rate[1]) / 1e6 / 5));
  assert.equal(sql.find((r) => r.tier === 'local').run, false);
  const drafting = rows.filter((r) => r.class === 'drafting');
  assert.ok(drafting.some((r) => r.no_model && r.chosen));
  assert.equal(drafting.find((r) => r.tier === 'free-general').score, 1);
  const md = tiersMarkdown(rows);
  assert.match(md, /\| text_to_sql \| sql \| free-coder \| .* \| yes \| \d+\.\d% \|/);
  assert.match(md, /not run/);
});

test('the off switches reach every caller: the eval endpoint, the eval runners, and the SQL box for Claude too', async () => {
  const r = await handleEvalModel({ method: 'POST', body: '{}', headers: {} }, { AI: {}, AI_MODELS: 'off' });
  assert.equal(r.status, 503);
  assert.match(r.body, /model_unavailable/);
  process.env.AI_MODELS = 'off';
  try { await assert.rejects(modelClient('workers-ai'), ModelUnavailable); await assert.rejects(modelClient('local:x'), ModelUnavailable); }
  finally { delete process.env.AI_MODELS; }
  // A class set to off stops a paid key's provider as well (the routing controls the box, not just Workers AI)
  const c = clone();
  c.classes.text_to_sql.tier = 'off';
  assert.equal(route('text_to_sql', { config: c }).off, true);
  assert.equal(pickProvider({ ANTHROPIC_API_KEY: 'k', AI_MODELS: 'off' }), null);
  assert.equal(pickProvider({ ANTHROPIC_API_KEY: 'k', NL2SQL_PROVIDER: 'claude', AI_MODELS: 'off' }), null);
});

test('the site-served class cannot be put on a tier the Worker cannot reach', () => {
  assert.match(problems((c) => { c.classes.text_to_sql.tier = 'local'; }).join('\n'), /reaches only Workers AI/);
});

test('a local model never sends a prompt off the machine: no redirects, no cloud models', async () => {
  const seen = [];
  const client = localClient({ fetchImpl: async (u, init) => { seen.push(init); return new Response(JSON.stringify({ choices: [{ message: { content: 'ok' } }] }), { status: 200 }); } });
  await client.messages.create({ model: 'local:qwen2.5-coder:7b', messages: [{ role: 'user', content: 'hi' }] });
  assert.equal(seen[0].redirect, 'error');
  await assert.rejects(client.messages.create({ model: 'local:bigmodel:120b-cloud', messages: [{ role: 'user', content: 'hi' }] }), /cloud model/);
  assert.equal(seen.length, 1);
});
