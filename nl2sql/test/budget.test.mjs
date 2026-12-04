// AI-044: the daily allowance split. BudgetCore runs on node:sqlite here, the same SQL the Durable Object runs.
import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { BudgetCore, budgetFrom, underBudget, neurons, sharesFrom, resetsInWords, DEFAULT_SHARES, DAILY_ALLOWANCE, capFor, reservesFrom, tagsInWords } from '../budget.mjs';
import { handleNl2Sql } from '../server.mjs';
import { EVAL_RATES, DEFAULT_EVAL_MODEL } from '../../evals/proxy/eval_model.mjs';

const core = () => {
  const db = new DatabaseSync(':memory:');
  return new BudgetCore((q, ...args) => {
    const st = db.prepare(q);
    return /^\s*select/i.test(q) ? st.all(...args) : (st.run(...args), []);
  });
};
const T = Date.UTC(2026, 11, 3, 22, 30);
import { WORKERS_AI_RATE as QWEN } from '../server.mjs';

test('shares fit inside the free allowance', () => {
  assert.ok(Object.values(DEFAULT_SHARES).reduce((a, b) => a + b, 0) <= DAILY_ALLOWANCE);
  assert.deepEqual(sharesFrom({ AI_BUDGET_NL2SQL: '1000', AI_BUDGET_EVAL: 'x' }), { ...DEFAULT_SHARES, nl2sql: 1000 });
  assert.deepEqual(sharesFrom({ AI_BUDGET_EVAL: '' }), DEFAULT_SHARES); // empty means unset, not 0
});

test('a call with no rate is charged the dearest rate', () => {
  assert.ok(neurons(null, 1000, 1000) >= neurons(QWEN, 1000, 1000));
  assert.ok(neurons(undefined, 1000, 1000) >= neurons(EVAL_RATES[DEFAULT_EVAL_MODEL], 1000, 1000));
});

test('take refuses past the share, settle records the real cost, days are separate', () => {
  const c = core();
  assert.equal(c.take('nl2sql', 100, 60, T).ok, true);
  assert.equal(c.take('nl2sql', 100, 60, T).ok, false); // 60 held + 60 > 100
  c.settle('nl2sql', '2026-12-03', 60, 10);
  assert.equal(c.take('nl2sql', 100, 60, T).ok, true); // 10 spent + 60 <= 100
  assert.equal(c.take('eval', 100, 60, T).ok, true); // another caller has its own share
  assert.equal(c.take('nl2sql', 100, 60, T + 2 * 3600e3).ok, true); // next UTC day
  const u = c.usage(T);
  assert.equal(u.callers.nl2sql.refused, 1);
  assert.equal(u.callers.nl2sql.neurons, 10);
});

test('underBudget skips the call when the share is spent and charges a failed call what it held', async () => {
  const c = core();
  const b = budgetFrom({ AI_BUDGET_CORE: c, AI_BUDGET_NL2SQL: '20' });
  let ran = 0;
  const r = await underBudget(b, 'nl2sql', QWEN, { promptText: 'x'.repeat(4000), maxOut: 800 }, async () => { ran++; return {}; }, T);
  assert.ok(r.refused); assert.equal(ran, 0);
  assert.match(r.refused.resets, /hour|minute/);
  const b2 = budgetFrom({ AI_BUDGET_CORE: c });
  await assert.rejects(underBudget(b2, 'eval', QWEN, { promptText: 'hi', maxOut: 100 }, async () => { throw new Error('down'); }, T));
  const used = c.usage(T).callers.eval;
  assert.equal(used.calls, 1); assert.ok(used.neurons >= 0);
  const ok = await underBudget(b2, 'eval', QWEN, { promptText: 'hi', maxOut: 100 }, async () => ({ response: 'x', usage: { prompt_tokens: 1000, completion_tokens: 100 } }), T);
  assert.equal(ok.out.response, 'x');
  assert.equal(c.usage(T).callers.eval.calls, 2);
});

test('a failed settle keeps the answer', async () => {
  const b = { take: async () => ({ ok: true, day: '2026-12-03' }), settle: async () => { throw new Error('do down'); } };
  const r = await underBudget(b, 'eval', QWEN, { promptText: 'hi', maxOut: 10 }, async () => ({ response: 'kept' }), T);
  assert.equal(r.out.response, 'kept');
});

test('no binding means no budget (calls run as before)', async () => {
  assert.equal(budgetFrom({}), null);
  const r = await underBudget(null, 'eval', QWEN, { promptText: '', maxOut: 1 }, async () => ({ response: 'y' }));
  assert.equal(r.out.response, 'y');
});

test('resetsInWords counts to midnight UTC', () => {
  assert.equal(resetsInWords(T), 'about an hour');
  assert.equal(resetsInWords(Date.UTC(2026, 11, 3, 23, 59)), '1 minute');
});

test('/api/nl2sql answers 503 daily_limit without calling the model when its share is spent', async () => {
  let ran = 0;
  const env = { AI: { run: async () => { ran++; return { response: 'SELECT 1' }; } }, AI_BUDGET_CORE: core(), AI_BUDGET_NL2SQL: '0' };
  const res = await handleNl2Sql({ method: 'POST', body: JSON.stringify({ question: 'how many modules?' }) }, env);
  assert.equal(res.status, 503);
  assert.equal(JSON.parse(res.body).error, 'daily_limit');
  assert.match(JSON.parse(res.body).message, /resets in/);
  assert.equal(ran, 0);
});

test('AI-043: a push run leaves the reserve to the nightly, and a refusal names who spent the share', async () => {
  const c = core();
  const b = budgetFrom({ AI_BUDGET_CORE: c, AI_BUDGET_EVAL: '1000', AI_BUDGET_EVAL_RESERVE: '400' });
  const call = (tag, cost) => underBudget(b, 'eval', [0, 1e6], { promptText: '', maxOut: cost, tag },
    async () => ({ usage: { prompt_tokens: 0, completion_tokens: cost } }), T);
  assert.ok((await call('push', 500)).out);
  const refused = (await call('push', 200)).refused;               // 500 + 200 > 1000 - 400
  assert.ok(refused); assert.equal(refused.cap, 600); assert.equal(refused.share, 1000);
  assert.deepEqual(refused.tags.push, { calls: 1, refused: 1, neurons: 500, held: 0 });
  assert.match(tagsInWords(refused.tags), /^push 500$/);
  assert.ok((await call('schedule', 450)).out);                     // the nightly may use the reserve
  assert.ok((await call('workflow_dispatch', 40)).out);
  assert.ok((await call('schedule', 20)).refused);                  // but never past the share
  const u = c.usage(T).callers.eval;
  assert.equal(u.neurons, 990);
  assert.deepEqual(Object.keys(u.tags).sort(), ['push', 'schedule', 'workflow_dispatch']);
  // A caller with no reserve (nl2sql) has its whole share whatever the tag.
  assert.equal(capFor({ nl2sql: 2500 }, reservesFrom({}), 'nl2sql', 'push'), 2500);
  assert.equal(capFor({ eval: 7000 }, reservesFrom({}), 'eval', 'push'), 5000);
  assert.equal(capFor({ eval: 7000 }, reservesFrom({}), 'eval', undefined), 5000);
  assert.equal(capFor({ eval: 7000 }, reservesFrom({}), 'eval', 'schedule'), 7000);
});

test('AI-043: a hold that is never settled shows under its tag', () => {
  const c = core();
  assert.equal(c.take('eval', 1000, 300, T, { tag: 'schedule' }).ok, true);
  assert.deepEqual(c.usage(T).callers.eval.tags.schedule, { calls: 0, refused: 0, neurons: 0, held: 300 });
  assert.equal(c.usage(T).callers.eval.held, 300);
});
