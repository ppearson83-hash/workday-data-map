// AI-039: the free-model path for the live evals. The Worker endpoint accepts only a GitHub OIDC token from the evals
// workflow on main; the client turns Anthropic-style turns into the proxy's and back. No network: a local RSA key
// stands in for GitHub's, and a fake AI binding for Workers AI.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { generateKeyPairSync, createSign } from 'node:crypto';
import { handleEvalModel, verifyGithubOidc, resetJwksCache, EVAL_AUDIENCE, EVAL_REPOSITORY, EVAL_REPOSITORY_ID, EVAL_OWNER_ID, EVAL_WORKFLOW, DEFAULT_EVAL_MODEL } from '../proxy/eval_model.mjs';
import { toWorkersAi, fromWorkersAi, workersAiClient, isWorkersAiModel, ModelUnavailable } from '../model_client.mjs';
import { sampleCases, failureCause, scorecard, scorecardMarkdown, loadCases } from '../lib.mjs';

const { privateKey, publicKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
const jwk = { ...publicKey.export({ format: 'jwk' }), kid: 'k1', alg: 'RS256', use: 'sig' };
const b64u = (x) => Buffer.from(typeof x === 'string' ? x : JSON.stringify(x)).toString('base64url');
const NOW = Date.UTC(2026, 11, 2, 12);
function token(over = {}, header = {}) {
  const t = Math.floor(NOW / 1000);
  const claims = { iss: 'https://token.actions.githubusercontent.com', aud: EVAL_AUDIENCE, exp: t + 300, nbf: t - 5,
    repository: EVAL_REPOSITORY, repository_id: EVAL_REPOSITORY_ID, repository_owner_id: EVAL_OWNER_ID, ref: 'refs/heads/main', workflow_ref: `${EVAL_REPOSITORY}/${EVAL_WORKFLOW}@refs/heads/main`, ...over };
  const h = b64u({ alg: 'RS256', typ: 'JWT', kid: 'k1', ...header }), p = b64u(claims);
  const sig = createSign('RSA-SHA256').update(`${h}.${p}`).sign(privateKey).toString('base64url');
  return `${h}.${p}.${sig}`;
}
const jwksFetch = async (url) => {
  assert.equal(url, 'https://token.actions.githubusercontent.com/.well-known/jwks');
  return new Response(JSON.stringify({ keys: [jwk] }), { status: 200 });
};

test('a token from the evals workflow on main is accepted', async () => {
  resetJwksCache();
  const c = await verifyGithubOidc(token(), { fetchImpl: jwksFetch, now: NOW });
  assert.equal(c.repository, EVAL_REPOSITORY);
});

test('a stranger\'s token costs no key fetch, and unknown keys refetch at most every few minutes', async () => {
  resetJwksCache();
  let fetches = 0;
  const counting = async (url) => { fetches++; return jwksFetch(url); };
  await assert.rejects(verifyGithubOidc(token({ repository: 'someone/else' }), { fetchImpl: counting, now: NOW }), /repository/);
  assert.equal(fetches, 0);
  await verifyGithubOidc(token(), { fetchImpl: counting, now: NOW });
  assert.equal(fetches, 1);
  for (let i = 0; i < 5; i++) await assert.rejects(verifyGithubOidc(token({}, { kid: 'other' }), { fetchImpl: counting, now: NOW + 1000 }));
  assert.equal(fetches, 1);
  await assert.rejects(verifyGithubOidc(token({ exp: Math.floor(NOW / 1000) + 3600 }, { kid: 'other' }), { fetchImpl: counting, now: NOW + 6 * 60 * 1000 }));
  assert.equal(fetches, 2);
});

test('every other token is refused', async () => {
  const cases = {
    'another branch': token({ ref: 'refs/heads/feature', workflow_ref: `${EVAL_REPOSITORY}/${EVAL_WORKFLOW}@refs/heads/feature` }),
    'a pull request': token({ ref: 'refs/pull/1/merge' }),
    'another workflow': token({ workflow_ref: `${EVAL_REPOSITORY}/.github/workflows/pipeline.yml@refs/heads/main` }),
    'another repository': token({ repository: 'someone/fork' }),
    'the same name, another repository': token({ repository_id: '1' }),
    'another audience': token({ aud: 'sts.amazonaws.com' }),
    'expired': token({ exp: Math.floor(NOW / 1000) - 1 }),
    'another issuer': token({ iss: 'https://example.com' }),
    'alg none': token({}, { alg: 'none' }),
    'unknown key': token({}, { kid: 'nope' }),
  };
  for (const [what, t] of Object.entries(cases)) {
    resetJwksCache();
    await assert.rejects(verifyGithubOidc(t, { fetchImpl: jwksFetch, now: NOW }), undefined, what);
  }
  // A forged signature: the right claims signed by another key.
  const other = generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey;
  const [h, p] = token().split('.');
  const forged = `${h}.${p}.${createSign('RSA-SHA256').update(`${h}.${p}`).sign(other).toString('base64url')}`;
  await assert.rejects(verifyGithubOidc(forged, { fetchImpl: jwksFetch, now: NOW }), /signature/);
});

function fakeAi(out) {
  const calls = [];
  return { calls, run: async (model, input) => { calls.push({ model, input }); if (out instanceof Error) throw out; return out; } };
}
const req = (body, auth = `Bearer ${token()}`) => ({ method: 'POST', body: JSON.stringify(body), headers: { authorization: auth } });

test('the endpoint runs an allowed model and passes tool calls back', async () => {
  resetJwksCache();
  const AI = fakeAi({ response: '', tool_calls: [{ name: 'find_object', arguments: { query: 'worker' } }], usage: { prompt_tokens: 10, completion_tokens: 3 } });
  const out = await handleEvalModel(req({ messages: [{ role: 'user', content: 'hi' }], tools: [{ name: 'find_object', parameters: { type: 'object' } }], max_tokens: 99999 }),
    { AI }, jwksFetch, NOW);
  assert.equal(out.status, 200);
  const body = JSON.parse(out.body);
  assert.deepEqual(body.tool_calls, [{ name: 'find_object', arguments: { query: 'worker' } }]);
  assert.equal(AI.calls[0].model, DEFAULT_EVAL_MODEL);
  assert.equal(AI.calls[0].input.max_tokens, 2048); // capped
  assert.ok(!JSON.stringify(out.log).includes('hi'));   // no prompt in the log
});

test('the endpoint refuses without a valid token, another model, or bad input', async () => {
  resetJwksCache();
  const AI = fakeAi({ response: 'x' });
  assert.equal((await handleEvalModel(req({ messages: [{ role: 'user', content: 'x' }] }, ''), { AI }, jwksFetch, NOW)).status, 401);
  assert.equal((await handleEvalModel(req({ messages: [{ role: 'user', content: 'x' }] }, `Bearer ${token({ ref: 'refs/heads/x' })}`), { AI }, jwksFetch, NOW)).status, 401);
  assert.equal((await handleEvalModel(req({ model: 'some-other-model', messages: [{ role: 'user', content: 'x' }] }), { AI }, jwksFetch, NOW)).status, 400);
  assert.equal((await handleEvalModel(req({ messages: [{ role: 'root', content: 'x' }] }), { AI }, jwksFetch, NOW)).status, 400);
  assert.equal((await handleEvalModel({ method: 'GET', headers: {} }, { AI }, jwksFetch, NOW)).status, 405);
  assert.equal(AI.calls.length, 0);
  // The free allowance used up: 503, which the runners report as skipped. Any other model error is 502 and fails the run.
  const out = await handleEvalModel(req({ messages: [{ role: 'user', content: 'x' }] }), { AI: fakeAi(new Error('4006: you have used up your daily free allocation of 10,000 neurons')) }, jwksFetch, NOW);
  assert.equal(out.status, 503);
  assert.match(JSON.stringify(out.body ?? out), /4006: you have used up your daily free allocation/); // AI-043: the reason travels to the scorecard
  const bad = await handleEvalModel(req({ messages: [{ role: 'user', content: 'x' }] }), { AI: fakeAi(new Error('5021: The input exceeds the context window')) }, jwksFetch, NOW);
  assert.equal(bad.status, 502);
  assert.equal((await handleEvalModel({ ...req({ messages: [{ role: 'user', content: 'x' }] }), limited: true }, { AI }, jwksFetch, NOW)).status, 429);
  assert.equal((await handleEvalModel(req({ messages: [{ role: 'user', content: 'x' }] }), {}, jwksFetch, NOW)).status, 501);
});

test('the client converts Anthropic-style turns and answers', async () => {
  const w = toWorkersAi({ system: 'S', tools: [{ name: 't', description: 'd', input_schema: { type: 'object' } }], messages: [
    { role: 'user', content: 'q' },
    { role: 'assistant', content: [{ type: 'text', text: 'looking' }, { type: 'tool_use', id: 'a1', name: 't', input: { x: 1 } }] },
    { role: 'user', content: [{ type: 'tool_result', tool_use_id: 'a1', content: 'rows', is_error: false }] },
  ] });
  assert.deepEqual(w.messages.map((m) => m.role), ['system', 'user', 'assistant', 'user']);
  assert.match(w.messages[2].content, /\[call a1: t with \{"x":1\}\]/);
  assert.match(w.messages[3].content, /result of call a1\]\nrows/);
  assert.deepEqual(w.tools, [{ name: 't', description: 'd', parameters: { type: 'object' } }]);
  const m = fromWorkersAi({ response: 'ok', tool_calls: [{ name: 't', arguments: { y: 2 } }], usage: { prompt_tokens: 5, completion_tokens: 2 } }, 'M');
  assert.equal(m.stop_reason, 'tool_use');
  assert.deepEqual(m.content.map((b) => b.type), ['text', 'tool_use']);
  assert.equal(fromWorkersAi({ response: 'done' }, 'M').stop_reason, 'end_turn');
  assert.ok(isWorkersAiModel('workers-ai') && isWorkersAiModel(DEFAULT_EVAL_MODEL) && !isWorkersAiModel('claude-opus-5-5'));
});

test('the client sends the OIDC token and treats 503 as skipped', async () => {
  const seen = [];
  const fetchImpl = async (url, init) => {
    seen.push({ url, init });
    if (url.startsWith('https://oidc.example/')) return new Response(JSON.stringify({ value: 'tok' }), { status: 200 });
    return new Response(JSON.stringify({ ok: true, response: 'fine', tool_calls: [] }), { status: 200 });
  };
  const env = { ...process.env };
  process.env.ACTIONS_ID_TOKEN_REQUEST_URL = 'https://oidc.example/token?x=1'; process.env.ACTIONS_ID_TOKEN_REQUEST_TOKEN = 'req';
  try {
    const c = workersAiClient({ url: 'https://site.example/api/eval-model', fetchImpl });
    const r = await c.messages.create({ model: 'workers-ai', max_tokens: 16000, system: 's', tools: [], messages: [{ role: 'user', content: 'q' }] });
    assert.equal(r.content[0].text, 'fine');
    assert.match(seen[0].url, /audience=tenant-atlas-evals/);
    assert.equal(seen[1].init.headers.authorization, 'Bearer tok');
    assert.equal(JSON.parse(seen[1].init.body).max_tokens, 2048);
    const down = workersAiClient({ url: 'https://site.example/api/eval-model', token: 't', fetchImpl: async () => new Response('{"error":"model_unavailable"}', { status: 503 }) });
    await assert.rejects(down.messages.create({ model: 'workers-ai', messages: [{ role: 'user', content: 'q' }] }), ModelUnavailable);
    const why = workersAiClient({ url: 'https://site.example/api/eval-model', token: 't', fetchImpl: async () => new Response('{"error":"model_unavailable","detail":"4006: daily free allocation used"}', { status: 503 }) });
    await assert.rejects(why.messages.create({ model: 'workers-ai', messages: [{ role: 'user', content: 'q' }] }), (e) => e instanceof ModelUnavailable && /4006: daily free allocation used/.test(e.message));
    const broken = workersAiClient({ url: 'https://site.example/api/eval-model', token: 't', fetchImpl: async () => new Response('{"error":"model_error"}', { status: 502 }) });
    await assert.rejects(broken.messages.create({ model: 'workers-ai', messages: [{ role: 'user', content: 'q' }] }), (e) => !(e instanceof ModelUnavailable) && /502/.test(e.message));
  } finally {
    process.env.ACTIONS_ID_TOKEN_REQUEST_URL = env.ACTIONS_ID_TOKEN_REQUEST_URL; process.env.ACTIONS_ID_TOKEN_REQUEST_TOKEN = env.ACTIONS_ID_TOKEN_REQUEST_TOKEN;
    if (env.ACTIONS_ID_TOKEN_REQUEST_URL === undefined) delete process.env.ACTIONS_ID_TOKEN_REQUEST_URL;
    if (env.ACTIONS_ID_TOKEN_REQUEST_TOKEN === undefined) delete process.env.ACTIONS_ID_TOKEN_REQUEST_TOKEN;
  }
});

test('a dated sample is fixed for a seed, changes with it and covers the suite', () => {
  const cases = Array.from({ length: 30 }, (_, i) => ({ id: `C-${i}` }));
  assert.deepEqual(sampleCases(cases, 5, 'a'), sampleCases(cases, 5, 'a'));
  assert.notDeepEqual(sampleCases(cases, 5, 'a').map((c) => c.id), sampleCases(cases, 5, 'b').map((c) => c.id));
  assert.equal(sampleCases(cases, 0, 'a').length, 30);
  const seen = new Set();
  for (let d = 0; d < 40; d++) sampleCases(cases, 5, `day${d}`).forEach((c) => seen.add(c.id));
  assert.equal(seen.size, 30);
});

// AI-043: the 2026-12-02 run drew 13 PSA cases out of 16, because plain FNV-1a over seed + id sorted by the id prefix.
test('a sample takes every module in turn, so one module cannot fill it', () => {
  const { cases } = loadCases();
  const modules = new Set(cases.map((c) => c.module));
  for (const day of ['2026-12-02', '2026-12-03', '2026-12-04', '2027-01-15']) {
    const s = sampleCases(cases, 8, day);
    assert.equal(s.length, 8);
    assert.deepEqual(new Set(s.map((c) => c.module)), modules, `${day}: every module in a sample of 8`);
    const per = {}; s.forEach((c) => { per[c.module] = (per[c.module] ?? 0) + 1; });
    assert.ok(Math.max(...Object.values(per)) <= Math.ceil(8 / modules.size), `${day}: ${JSON.stringify(per)}`);
  }
  const live = [...Array(6)].map((_, i) => ({ id: `L-${i}`, kind: i < 3 ? 'write' : 'read' }));
  assert.deepEqual(new Set(sampleCases(live, 2, 'x').map((c) => c.kind)), new Set(['write', 'read']));
});

test('each failed case gets one cause, and the scorecard counts them', () => {
  const c = { expect: ['bp:a', 'op:S.B'] };
  const base = { pass: false, errors: [], stop_reason: 'end_turn', answer_exists: true, answer_ids: [], unread_ids: [], missing: ['bp:a', 'op:S.B'] };
  assert.equal(failureCause({ ...base, answer_ids: null, stop_reason: 'tool_use' }, c), 'turn_limit');
  assert.equal(failureCause({ ...base, answer_ids: null }, c), 'no_json');
  assert.equal(failureCause({ ...base, answer_ids: null, tool_errors: 2 }, c), 'tool_error');
  assert.equal(failureCause({ ...base, answer_exists: false }, c), 'said_missing');
  assert.equal(failureCause({ ...base }, c), 'empty_ids');
  assert.equal(failureCause({ ...base, answer_ids: ['a'], unread_ids: ['a'] }, c), 'unread_ids');
  assert.equal(failureCause({ ...base, answer_ids: ['bp:z'] }, c), 'wrong_ids');
  assert.equal(failureCause({ ...base, answer_ids: ['bp:a'], missing: ['op:S.B'] }, c), 'partial');
  assert.equal(failureCause({ ...base, missing: ['(answer lists 9 ids for 2 expected)'], answer_ids: ['bp:a'] }, c), 'too_many');
  assert.equal(failureCause({ ...base, answer_ids: ['bp:a'] }, { negative: true }), 'negative_wrong');
  assert.equal(failureCause({ ...base, pass: true }, c), null);
  const row = (id, cause) => ({ id, module: 'hr', pass: cause == null, cause, missing: [], errors: [], tool_calls: 1, input_tokens: 1, output_tokens: 1, est_tokens: 1 });
  const card = scorecard({ header: { suite: 's', version: '1' }, results: [row('A', 'empty_ids'), row('B', 'empty_ids'), row('C', 'turn_limit'), row('D', null)], endpoint: 'x', mode: 'model' });
  assert.deepEqual(card.causes, { empty_ids: 2, turn_limit: 1 });
  const md = scorecardMarkdown(card);
  assert.match(md, /## Failures by cause[\s\S]*\| JSON answer with no ids \| 2 \|[\s\S]*\| Still calling tools when the turn limit ran out \| 1 \|/);
});

test('AI-043: the token\'s event decides the budget tag, so a push run cannot spend the nightly\'s reserve', async () => {
  const { BudgetCore } = await import('../../nl2sql/budget.mjs');
  const { DatabaseSync } = await import('node:sqlite');
  const db = new DatabaseSync(':memory:');
  const core = new BudgetCore((q, ...a) => (/^\s*select/i.test(q) ? db.prepare(q).all(...a) : (db.prepare(q).run(...a), [])));
  let calls = 0;
  const AI = { run: async () => { calls++; return { response: 'ok', usage: { prompt_tokens: 10, completion_tokens: 10 } }; } };
  const env = { AI, AI_BUDGET_CORE: core, AI_BUDGET_EVAL: '2000', AI_BUDGET_EVAL_RESERVE: '1950' };
  const body = { messages: [{ role: 'user', content: 'hi' }], max_tokens: 1024 };
  resetJwksCache();
  const push = await handleEvalModel(req(body, `Bearer ${token({ event_name: 'push' })}`), env, jwksFetch, NOW);
  assert.equal(push.status, 503);                                  // the most a call can cost is past 2000 - 1950
  assert.match(JSON.parse(push.body).detail, /open to a push run.*push 0/);
  const nightly = await handleEvalModel(req(body, `Bearer ${token({ event_name: 'schedule' })}`), env, jwksFetch, NOW);
  assert.equal(nightly.status, 200); assert.equal(calls, 1);
  const none = await handleEvalModel(req(body), env, jwksFetch, NOW);  // no event_name: tagged other, held to the cap
  assert.equal(none.status, 503); assert.doesNotMatch(JSON.parse(none.body).detail, /undefined/);
  const t = core.usage(NOW).callers.eval.tags;
  assert.equal(t.schedule.calls, 1); assert.equal(t.push.refused, 1); assert.equal(t.other.refused, 1);
});

test('AI-046: a pack slice stops the client before a call that could pass it, counting reported usage', async () => {
  const fetchImpl = async () => new Response(JSON.stringify({ ok: true, response: 'fine', tool_calls: [], usage: { prompt_tokens: 20_000, completion_tokens: 500 } }), { status: 200 });
  // llama-3.3 rate: 20,000 in + 500 out is about 636 neurons a call; a call's most possible cost here is about 420
  const c = workersAiClient({ url: 'https://site.example/api/eval-model', token: 't', fetchImpl, slice: 1500 });
  const ask = () => c.messages.create({ model: 'workers-ai', max_tokens: 2048, messages: [{ role: 'user', content: 'q' }] });
  await ask(); await ask();
  assert.ok(c.spent.neurons > 1200 && c.spent.neurons < 1300, `spent ${c.spent.neurons}`);
  await assert.rejects(ask(), (e) => e instanceof ModelUnavailable && e.name === 'ModelUnavailable' && /slice of the eval share is used/.test(e.message));
  const open = workersAiClient({ url: 'https://site.example/api/eval-model', token: 't', fetchImpl, slice: 0 });
  for (let i = 0; i < 4; i++) await open.messages.create({ model: 'workers-ai', messages: [{ role: 'user', content: 'q' }] });
});
