// AI-013: the routing lint, route(), the local-model client and the plain-English box's routing. No network, no model.
//   node --test ai/test/router.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { CONFIG, CLASSES, lint, route, requireModel, modelsOff, tierModels, ModelsOff } from '../router.mjs';
import { repoAllowed } from '../check.mjs';
import { localClient, modelClient, isLocalModel } from '../../evals/model_client.mjs';
import { handleNl2Sql, pickProvider, WORKERS_AI_MODEL, WORKERS_AI_RATE } from '../../nl2sql/server.mjs';
import { loadConfig } from '../../evals/release/run.mjs';
import { tierRows, tiersMarkdown, cardFile } from '../../evals/release/tiers.mjs';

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

test('the tier scorecard gives score and cost per class for each tier from the side-by-side cards', () => {
  const coder = CONFIG.tiers['free-coder'], general = CONFIG.tiers['free-general'];
  const cards = {
    [cardFile('/x', 'sql', coder.model)]: { date: '2026-12-04', score: 0.8, passed: 4, scored: 5, usage: { input_tokens: 17000, output_tokens: 700 } },
    [cardFile('/x', 'sql', general.model)]: { date: '2026-12-04', score: 0.6, passed: 3, scored: 5, usage: { input_tokens: 17000, output_tokens: 700 } },
    [cardFile('/x', 'act', general.model)]: { date: '2026-12-04', score: 1, passed: 4, scored: 4, usage: { input_tokens: 4000, output_tokens: 400 } },
  };
  const rows = tierRows({ dir: '/x', read: (f) => cards[f] ?? null });
  const sql = rows.filter((r) => r.class === 'text_to_sql');
  const c = sql.find((r) => r.tier === 'free-coder'), g = sql.find((r) => r.tier === 'free-general');
  assert.equal(c.chosen, true);
  assert.equal(c.neurons, Math.round((17000 * coder.rate[0] + 700 * coder.rate[1]) / 1e6));
  assert.equal(g.neurons_per_case, Math.round((17000 * general.rate[0] + 700 * general.rate[1]) / 1e6 / 5));
  assert.equal(sql.find((r) => r.tier === 'local').run, false);
  const drafting = rows.filter((r) => r.class === 'drafting');
  assert.ok(drafting.some((r) => r.no_model && r.chosen));
  assert.equal(drafting.find((r) => r.tier === 'free-general').score, 1);
  const md = tiersMarkdown(rows);
  assert.match(md, /\| text_to_sql \| sql \| free-coder \| .* \| yes \| 80\.0% \| 4\/5 \|/);
  assert.match(md, /not run/);
});
