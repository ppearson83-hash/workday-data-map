// AI-009: the saved-question library reruns from its stored SQL with no model call, as each person, and policy
// questions get a plain out-of-scope answer.   npm ci --prefix mcp/act && node --test ask/test/library.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { openDemoDb, personId } from '../demo_db.mjs';
import { answer, rerun, isPolicyQuestion, POLICY_REASON } from '../answer.mjs';

const LIB = JSON.parse(fs.readFileSync(new URL('../library.json', import.meta.url), 'utf8'));
const db = await openDemoDb();
const MANAGER = await personId(db, 'P-000238'), EMPLOYEE = await personId(db, 'P-000300');
const noModel = () => { throw new Error('the model must not be called'); };
test.after(() => db.close());

test('every saved question reruns as a manager and as an employee, with no model call, each seeing their own rows', async () => {
  const ids = new Set();
  for (const q of LIB.questions) {
    assert.ok(!ids.has(q.id), `duplicate id ${q.id}`); ids.add(q.id);
    const m = await rerun(db, MANAGER, q);
    assert.equal(m.status, 'answered', `${q.id} as the manager: ${m.reason ?? ''}`);
    assert.equal(m.model, null, 'no model wrote the SQL');
    assert.ok(m.sql && m.views.length && m.notes.length, `${q.id} shows its SQL, views and notes`);
    const e = await rerun(db, EMPLOYEE, q);
    assert.ok(['answered', 'cannot_see'].includes(e.status), `${q.id} as the employee: ${e.status} ${e.reason ?? ''}`);
    for (const v of Object.keys(e.visible ?? {})) assert.ok(e.visible[v] <= m.visible[v], `${q.id}: the employee sees no more ${v} rows than the manager`);
  }
  // the model argument is ignored when the SQL is stored
  const again = await answer(db, { person_id: MANAGER, question: LIB.questions[0].question, sql: LIB.questions[0].sql, model: noModel });
  assert.equal(again.status, 'answered');
});

test('a policy question is out of scope, said plainly, and no model is called', async () => {
  for (const q of ['What is our parental leave policy?', 'Am I allowed to carry over holiday?', 'How many days am I entitled to?']) {
    assert.ok(isPolicyQuestion(q), q);
    const r = await answer(db, { person_id: EMPLOYEE, question: q, model: noModel });
    assert.equal(r.status, 'out_of_scope'); assert.equal(r.kind, 'policy'); assert.equal(r.reason, POLICY_REASON);
  }
  for (const q of ['How many people are on leave?', 'What is the average base pay by team?', 'Who joined in the last 12 months?',
    'How many people are eligible for retirement?', 'What are the rules for counting FTE?'])
    assert.ok(!isPolicyQuestion(q), q);
});

test('the manager sees strictly more rows than the employee on the headcount question', async () => {
  const q = LIB.questions.find((x) => x.id === 'headcount-by-status');
  const m = await rerun(db, MANAGER, q), e = await rerun(db, EMPLOYEE, q);
  assert.ok(e.visible.rpt_headcount < m.visible.rpt_headcount, `employee ${e.visible.rpt_headcount}, manager ${m.visible.rpt_headcount}`);
});

test('one identity: a sub that is not the sign-in of person_id runs nothing', async () => {
  const sub = (await db.query('select auth_user_id from person where id = $1', [MANAGER])).rows[0].auth_user_id;
  const q = LIB.questions[0];
  const ok = await answer(db, { person_id: MANAGER, sub, question: q.question, sql: q.sql });
  assert.equal(ok.status, 'answered');
  const bad = await answer(db, { person_id: EMPLOYEE, sub, question: q.question, sql: q.sql });
  assert.notEqual(bad.status, 'answered');
  assert.match(JSON.stringify(bad), /does not belong to that person/);
});
