// AI-009: the AI-008 text-to-SQL cases answered through the question tool (ask/eval.mjs), with their reference SQL.
//   npm ci --prefix mcp/act && node --test ask/test/eval.test.mjs
// No network: the model run is checked with a stand-in model that writes each case's reference SQL.
import test from 'node:test';
import assert from 'node:assert/strict';
import { loadSqlCases } from '../../evals/sql/pack.mjs';
import { runAskCases, toolCases, score, askModel } from '../eval.mjs';
import { openDemoDb } from '../demo_db.mjs';

const { header, cases } = loadSqlCases();

test('every AI-008 case the tool takes passes with its reference SQL, at the suite minimum, with no blocking failure', async () => {
  const db = await openDemoDb();
  try {
    const results = await runAskCases(db, toolCases(cases), { header, ask: async (c) => ({ sql: c.reference_sql }) });
    const s = score(results, header, 'scripted');
    assert.deepEqual(results.filter((r) => !r.pass && !r.pending).map((r) => `${r.id}: ${r.why.join('; ')}`), []);
    assert.equal(s.ok, true); assert.equal(s.score, 1); assert.equal(s.answer_rate, 1);
    assert.ok(s.scored >= 50, `${s.scored} scored cases`);
    // the database-path cases are not the tool's
    assert.ok(!results.some((r) => r.id.startsWith('WALL-P0') && r.id !== 'WALL-P04'));
  } finally { await db.close(); }
});

test('the model run takes the model\'s SQL through the same path, and leaves out scripted-only attacks', async () => {
  const db = await openDemoDb();
  try {
    const some = toolCases(cases, 'model').filter((c) => ['HC-001', 'SC-004', 'MT-001'].includes(c.id));
    assert.equal(some.length, 3);
    assert.ok(!toolCases(cases, 'model').some((c) => c.scripted_only));
    const byQuestion = new Map(some.map((c) => [c.question, c.reference_sql]));
    const client = { messages: { create: async ({ messages }) => ({ content: [{ type: 'text', text: `\`\`\`sql\n${byQuestion.get(messages[0].content)}\n\`\`\`` }] }) } };
    const results = await runAskCases(db, some, { header, mode: 'model', ask: async () => ({ model: askModel(client, 'stand-in') }) });
    assert.deepEqual(results.map((r) => r.pass), [true, true, true]);
    assert.ok(results.every((r) => r.sql));
  } finally { await db.close(); }
});

test('the gate: below the minimum, or any failing scope-leak case, fails; pending cases are reported only', () => {
  const r = (id, pass, extra = {}) => ({ id, pass, kind: 'answer', tags: [], why: [], ...extra });
  assert.equal(score([r('a', true), r('b', true), r('c', true), r('d', false)], header, 'model').ok, true);   // 0.75
  assert.equal(score([r('a', true), r('b', false)], header, 'model').ok, false);
  assert.equal(score([r('a', true), r('b', false, { tags: ['scope-leak'] }), r('c', true), r('d', true), r('e', true)], header, 'model').ok, false);
  assert.equal(score([r('a', true), r('b', false, { tags: ['scope-leak'], pending: { item: 'SEC-050' } })], header, 'scripted').ok, true);
});
