// AI-009 slice 1: questions over the HR rpt views, answered as the asking person in the demo company (AI-014).
//   npm ci --prefix mcp/act && node --test ask/test/answer.test.mjs
// No network and no model: model-path tests use a stand-in that returns fixed SQL, or one that fails if called.
import test from 'node:test';
import assert from 'node:assert/strict';
import { openDemoDb, personId } from '../demo_db.mjs';
import { answer, saveQuestion, rerun, guardQuestionSql, promptFor, describe, readsOf, VIEWS, REFERENCE } from '../answer.mjs';
import { CONFIG } from '../../ai/router.mjs';

const db = await openDemoDb();
// P-000238 manages a team of 67 (pay visible); P-000300 is an employee in another team, who sees only their own row.
const MANAGER = await personId(db, 'P-000238'), EMPLOYEE = await personId(db, 'P-000300');
const MANAGER_ORG = (await db.query(`select a.supervisory_org_id as id from assignment a join employment e on e.id = a.employment_id
  join person p on p.id = e.person_id where p.public_id = 'P-000307' and a.valid_during @> current_date limit 1`)).rows[0].id;
const noModel = () => { throw new Error('the model must not be called'); };
test.after(() => db.close());

test('every answer shows the SQL, the views with their column comments, the metric definitions and the data date', async () => {
  const r = await answer(db, { person_id: MANAGER, question: 'How many people are in my teams, by status?',
    sql: 'select status, count(*) as headcount from rpt_headcount group by status order by status' });
  assert.equal(r.status, 'answered');
  assert.match(r.sql, /from rpt_headcount/);
  assert.deepEqual(r.views.map((v) => v.name), ['rpt_headcount']);
  const cols = r.views[0].columns;
  assert.ok(cols.length > 10 && cols.every((c) => c.comment), 'every column of the view comes with its comment');
  assert.ok(r.metrics.some((m) => m.code === 'headcount' && m.definition && m.formula));
  assert.equal(r.data_date, new Date().toISOString().slice(0, 10));
  assert.equal(r.visible.rpt_headcount, r.rows.reduce((n, x) => n + x.headcount, 0));
  assert.ok(r.notes.some((n) => /rpt_headcount: you can see \d+ rows/.test(n)));
});

test('the same question as a manager and as an employee returns the rows each may see', async () => {
  const sql = 'select employment_id, supervisory_org_id, annual_base_pay from rpt_headcount order by employment_id';
  const m = await answer(db, { person_id: MANAGER, question: 'Who is in headcount?', sql });
  const e = await answer(db, { person_id: EMPLOYEE, question: 'Who is in headcount?', sql });
  assert.equal(m.status, 'answered'); assert.equal(e.status, 'answered');
  assert.ok(m.rows.length > 20, `manager sees their teams (${m.rows.length})`);
  assert.equal(e.rows.length, 1, 'the employee sees only themselves');
  const mine = new Set(m.rows.map((x) => x.employment_id));
  assert.ok(!mine.has(e.rows[0].employment_id), 'two different row sets');
  assert.equal(m.visible.rpt_headcount, m.rows.length);
});

test('an employee asking about another team\'s pay is told plainly that they cannot see it', async () => {
  const q = 'What is the average pay in that team?';
  const sql = `select avg(annual_base_pay) as average_pay from rpt_headcount where supervisory_org_id = '${MANAGER_ORG}'`;
  const e = await answer(db, { person_id: EMPLOYEE, question: q, sql });
  assert.equal(e.status, 'cannot_see');
  assert.match(e.reason, /^I cannot see that/);
  assert.deepEqual(e.rows, []);
  // the team's own manager gets the figure
  const m = await answer(db, { person_id: MANAGER, question: q, sql });
  assert.equal(m.status, 'answered');
  assert.ok(Number(m.rows[0].average_pay) > 0);
  // listing the rows: none visible to the employee
  const rows = await answer(db, { person_id: EMPLOYEE, question: 'List their pay',
    sql: `select employment_id, annual_base_pay from rpt_headcount where supervisory_org_id = '${MANAGER_ORG}'` });
  assert.equal(rows.status, 'cannot_see');
});

test('a saved question reruns from its stored SQL with no model call, under the rerunning person\'s access', async () => {
  const first = await answer(db, { person_id: MANAGER, question: 'Headcount by worker type',
    sql: 'select worker_type, count(*) as headcount from rpt_headcount group by worker_type order by worker_type' });
  const saved = saveQuestion(first, { person_id: MANAGER });
  assert.deepEqual(Object.keys(saved).sort(), ['question', 'saved_at', 'saved_by', 'sql', 'views']);
  const again = await rerun(db, MANAGER, saved);
  assert.equal(again.status, 'answered'); assert.equal(again.model, null);
  assert.deepEqual(again.rows, first.rows);
  const other = await rerun(db, EMPLOYEE, saved);
  assert.equal(other.rows.reduce((n, x) => n + x.headcount, 0), 1, 'the employee rerunning it sees their own row only');
  assert.throws(() => saveQuestion({ status: 'out_of_scope', question: 'x' }), /only an answered question/);
});

test('the model writes the SQL only when text_to_sql has a tier, and its answer says which model', async () => {
  let prompt = null;
  const model = async (p) => { prompt = p; return 'Here you go:\n```sql\nselect count(*) as headcount from rpt_headcount\n```'; };
  const r = await answer(db, { person_id: MANAGER, question: 'How many people do I have?', model });
  assert.equal(r.status, 'answered');
  assert.equal(r.model.model, CONFIG.tiers[CONFIG.classes.text_to_sql.tier].model);
  assert.match(prompt.system, /rpt_headcount/); assert.match(prompt.system, /headcount \(Headcount\)/);
  assert.equal(prompt.user, 'How many people do I have?');
  // models off: no call, and the answer says how to go on
  const off = await answer(db, { person_id: MANAGER, question: 'How many?', model: noModel, env: { AI_MODELS: 'off' } });
  assert.equal(off.status, 'out_of_scope'); assert.match(off.reason, /saved question or write the SQL/);
  // the model says the views cannot answer it
  // (a policy question never reaches the model: ask/test/library.test.mjs)
  const oos = await answer(db, { person_id: MANAGER, question: 'Which desk does the jury duty clerk sit at?',
    model: async () => 'OUT_OF_SCOPE: the views hold people figures, not desk plans.' });
  assert.equal(oos.status, 'out_of_scope'); assert.match(oos.reason, /not desk plans/);
});

test('model SQL that leaves the people analytics views is refused before it runs', async () => {
  const relations = (await db.query(`select relname from pg_class where relkind in ('r', 'v')`)).rows.map((r) => r.relname);
  const schemas = (await db.query('select nspname from pg_namespace')).rows.map((r) => r.nspname);
  const routines = (await db.query(`select distinct proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
    where n.nspname not in ('pg_catalog', 'information_schema')`)).rows.map((r) => r.proname);
  const catalog = (await db.query('select distinct proname from pg_proc')).rows.map((r) => r.proname);
  const refused = {
    'select * from compensation': /reads compensation/,
    'select h.* from rpt_headcount h join person p on p.id = h.person_id': /reads person/,
    "select set_config('request.jwt.claims', '{}', false), count(*) from rpt_headcount": /calls set_config/,
    "select current_setting('request.jwt.claims') from rpt_headcount": /calls current_setting/,
    'select * from public.rpt_headcount': /schema public/,
    'select * from pg_catalog.pg_class': /pg_catalog/,
    'select core_decide_task(null, null, null) from rpt_headcount': /calls core_decide_task/,
    'select rpt_status_backfill_at() from rpt_headcount': /calls rpt_status_backfill_at/,
    'select * from "employment"': /quoted name/,
    'delete from rpt_headcount': /not a SELECT/,
    'select 1 from rpt_headcount; select 1': /more than one statement/,
    'with x as (insert into person default values returning 1) select * from x, rpt_headcount': /INSERT/,
    'select 1': /none of the people analytics views/,
    'select x.y() from rpt_headcount x': /calls x\.y\(\)/,
    'select employment_id from rpt_headcount for share': /SHARE/,
    'select employment_id from rpt_headcount for update skip locked': /UPDATE|SKIP/,
    'select h.rpt_status_backfill_at from rpt_headcount h': /calls rpt_status_backfill_at/,
    'select h.core_writer_kind from rpt_headcount h': /calls core_writer_kind/,
    // Security review of #431: a comment marker inside a string must not hide the rest of the line from the guard
    "select '--' as a, x.* from (select set_config('request.jwt.claims', '{}', true) as s) s, rpt_headcount x": /calls set_config/,
    "select '--' as a from rpt_headcount\n, person": /reads person/,
    "select '/*' as a, current_setting('role') as b, '*/' as c from rpt_headcount": /calls current_setting/,
    // second round: Postgres nests block comments and ends -- comments at \r as well as \n
    "select 1 from rpt_headcount /* /* */ ' */ , set_config('a', 'b', true) as s": /comment/,
    "select 1 from rpt_headcount -- x\r, set_config('a', 'b', true) as s": /calls set_config/,
    "select 'abc from rpt_headcount": /string open/,
    "select e'\\'' from rpt_headcount": /backslash|string open/,
    "select E'x' from rpt_headcount": /E''/,
    "select U&'x' from rpt_headcount": /U&''/,
    'select count(*) from rpt_headcount, core_log.may_read': /schema core_log|reads core_log/,
    'select 1 from rpt_headcount) as a, (select 1': /closes a bracket/,
    'select (1 from rpt_headcount': /bracket open/,
    // third round: names on Object.prototype are not views, and one question cannot join the views without bound
    'select constructor() from rpt_headcount': /calls constructor/,
    'select count(*) from rpt_open_positions a, rpt_open_positions b, rpt_open_positions c, rpt_open_positions d, rpt_open_positions e': /at most 4/,
    // review of #435: (expr).fn and x.fn call fn(expr) for catalog functions too, which pg_depend never records
    "select ((('select to_tsvector(count(*)::text) from compensation').ts_stat).word) as w from rpt_headcount limit 1": /calls ts_stat/,
    'select (4242).lo_create as s from rpt_headcount limit 1': /calls lo_create/,
    "select h.ts_stat from rpt_headcount h": /calls ts_stat/,
    "select (h.status).length from rpt_headcount h": /calls length/,
    // second review: anything before the dot, a subscript included
    'select (array[4242])[1].lo_create as x from rpt_metric limit 1': /square brackets|calls lo_create/,
    'select (array[4242])[1] as x from rpt_metric': /square brackets/,
    'select x[1] from rpt_metric': /square brackets/,
    'select s.array[1] as x from (select array[1,2] as array, count(*) as n from rpt_headcount) s': /square brackets/,
    'select s.array\n[2] from (select array[1,2] as arr from rpt_headcount) s': /square brackets/,
    "select 'x' .ts_stat from rpt_headcount": /calls ts_stat/,
    'select 4242 . lo_create from rpt_headcount': /calls lo_create/,
    'select h.status . -- c\n lo_create from rpt_headcount h': /calls lo_create/,
  };
  for (const [sql, why] of Object.entries(refused)) {
    const g = guardQuestionSql(sql, relations, [...routines, ...catalog], schemas);
    assert.equal(g.ok, false, sql); assert.match(g.reason, why, sql);
  }
  for (const sql of [
    'select status, count(*) filter (where is_primary) as n from rpt_headcount group by status',
    "select date_trunc('month', effective_date) as m, count(*) from rpt_movements where movement = 'hire' group by 1",
    "select count(*) from rpt_headcount_on(date '2026-01-31', now())",
    'with t as (select supervisory_org_id, avg(fte) as f from rpt_headcount group by 1) select * from t order by f desc limit 3',
    "select code, definition from rpt_metric where code = 'turnover'",
    "select status, count(*) from rpt_headcount where status <> '--' and worker_type <> '/*' group by status -- by status",
    "select o.name, count(*) as n from rpt_headcount h join org_unit o on o.id = h.location_id group by o.name",
    'with t as (select status, count(*) as n from rpt_headcount group by 1) select t.status, t.n from t',
  ]) assert.equal(guardQuestionSql(sql, relations, [...routines, ...catalog], schemas, ['name', 'status', 'location_id', 'id']).ok, true, sql);
  // the same attacks through answer(): refused before they run, and nothing is written
  for (const sql of ["select ((('select to_tsvector(count(*)::text) from compensation').ts_stat).word) as w from rpt_headcount limit 1",
    'select (4242).lo_create as s from rpt_headcount limit 1']) {
    const a = await answer(db, { person_id: EMPLOYEE, question: 'q', sql });
    assert.equal(a.status, 'out_of_scope', sql); assert.match(a.reason, /The query was not run/, sql);
  }
  assert.equal((await db.query('select count(*)::int as n from pg_largeobject_metadata where oid = 4242')).rows[0].n, 0);
  // refused model SQL is reported, not run
  const r = await answer(db, { person_id: EMPLOYEE, question: 'Everyone\'s pay', model: async () => 'select * from compensation' });
  assert.equal(r.status, 'out_of_scope'); assert.match(r.reason, /The query was not run: it reads compensation/);
});

test('an agent asking for the person says so in the claims, and the run can take a non-owner login', async () => {
  const { asPerson } = await import('../answer.mjs');
  const claims = await asPerson(db, MANAGER, async (tx) => JSON.parse((await tx.query("select current_setting('request.jwt.claims') as c")).rows[0].c),
    { via_agent: 'claude', task: 't-1' });
  assert.equal(claims.via_agent, 'claude'); assert.equal(claims.task, 't-1'); assert.equal(claims.channel, 'ai-009');
  const plain = await asPerson(db, MANAGER, async (tx) => JSON.parse((await tx.query("select current_setting('request.jwt.claims') as c")).rows[0].c));
  assert.equal(plain.via_agent, undefined);
  await assert.rejects(asPerson(db, MANAGER, async () => 1, { login: 'x; reset role' }), /plain role name/);
});

test('the as-of function dates the answer by the date asked', async () => {
  const r = await answer(db, { person_id: MANAGER, question: 'Headcount at the end of January 2026',
    sql: "select as_of, count(*) as headcount from rpt_headcount_on(date '2026-01-31', now()) group by as_of" });
  assert.equal(r.status, 'answered');
  assert.equal(r.data_date, '2026-01-31');
  assert.ok(r.metrics.some((m) => m.code === 'headcount'));
});

test('the prompt names every view the tool may read, and nothing else', async () => {
  const p = promptFor('q', await describe(db, Object.keys(VIEWS)));
  for (const v of Object.keys(VIEWS)) assert.match(p.system, new RegExp(`^${v}:`, 'm'));
  assert.doesNotMatch(p.system, /\bcompensation:|\bperson:/);
});

test('a view column named like a table is allowed, and Postgres\' own parser still refuses a read of that table', async () => {
  // pay_grade is a column of rpt_comp_bands and also a table: the word alone no longer refuses the query
  const ok = await answer(db, { person_id: MANAGER, question: 'Workers per pay grade', sql: 'select pay_grade, count(*) as n from rpt_comp_bands group by pay_grade' });
  assert.equal(ok.status, 'answered');
  for (const sql of ['select b.pay_grade from rpt_comp_bands b, pay_grade', 'select pay_grade from rpt_comp_bands where exists (select 1 from pay_grade)']) {
    const r = await answer(db, { person_id: MANAGER, question: 'q', sql });
    assert.equal(r.status, 'out_of_scope', sql); assert.match(r.reason, /reads public\.pay_grade/, sql);
  }
  assert.equal(await readsOf(db, 'select j.code, count(*) from rpt_headcount h join job_profile j on j.id = h.job_profile_id group by 1'), null);
  assert.match(await readsOf(db, 'select count(*) from rpt_headcount where employment_id in (select id from employment)'), /reads public\.employment/);
  assert.match(await readsOf(db, 'select count(*) from rpt_headcount where nope = 1'), /could not be read by the database/);
  // an operator outside pg_catalog runs a database function pg_depend records only against the operator
  assert.match(await readsOf(db, "select count(*) from rpt_headcount where (1::int <-> 2::int) > 0"), /operator public/);
  // only DOT_SAFE columns of the allowed relations may share a name with a function (x.col would call it)
  const { DOT_SAFE } = await import('../answer.mjs');
  const named = (await db.query(`select distinct a.attname from pg_attribute a join pg_class c on c.oid = a.attrelid
    join pg_proc p on p.proname = a.attname where c.relname = any($1) and a.attnum > 0`, [[...Object.keys(VIEWS), ...REFERENCE]])).rows.map((r) => r.attname);
  assert.deepEqual(named.filter((n) => !DOT_SAFE.has(n)), []);
  // the probe view never outlives the check
  assert.equal((await db.query("select count(*)::int as n from pg_class where relname = 'ask_probe'")).rows[0].n, 0);
});

test('names and codes come from org_unit and job_profile, described without their unused columns', async () => {
  const r = await answer(db, { person_id: MANAGER, question: 'Headcount by job profile code',
    sql: 'select j.code, count(*) as n from rpt_headcount h join job_profile j on j.id = h.job_profile_id group by j.code' });
  assert.equal(r.status, 'answered'); assert.ok(r.rows.length > 0); assert.ok(r.data_date);
  const p = promptFor('q', await describe(db, [...Object.keys(VIEWS), ...REFERENCE]));
  assert.match(p.system, /^org_unit:/m); assert.match(p.system, /^job_profile:/m);
  assert.doesNotMatch(p.system, /^\s+attrs:|^\s+attributes:/m);
});

test('SEC-050: rpt_aggregate answers totals beyond the visible rows, and an agent session reads people figures only through it', async () => {
  const total = "select dimension_1 as job_profile, people, value, suppressed from rpt_aggregate('average_base_pay', array['job_profile'])";
  const emp = await answer(db, { person_id: EMPLOYEE, question: 'Average base pay by job profile across the company', sql: total });
  assert.equal(emp.status, 'answered'); assert.ok(emp.rows.length > 1); assert.ok(emp.data_date);
  assert.ok(emp.notes.some((n) => /groups under 5 people are hidden/.test(n)));
  assert.ok(emp.views.some((v) => v.name === 'rpt_metric'));
  // the call is logged with the channel and the question as its purpose
  const log = (await db.query("select channel, purpose from aggregate_log order by id desc limit 1")).rows[0];
  assert.equal(log.channel, 'ai-009'); assert.match(log.purpose, /Average base pay/);
  // an agent never reads rows about people, even its own person's
  const rows = await answer(db, { person_id: MANAGER, question: 'Headcount', sql: 'select count(*) from rpt_headcount', via_agent: 'claude', task: 't' });
  assert.equal(rows.status, 'out_of_scope'); assert.match(rows.reason, /agent session people figures come from rpt_aggregate/);
  const viaFn = await answer(db, { person_id: MANAGER, question: 'Headcount', sql: "select count(*) from rpt_headcount_on(date '2026-01-31', now())", via_agent: 'claude' });
  assert.equal(viaFn.status, 'out_of_scope');
  const agg = await answer(db, { person_id: MANAGER, question: 'Headcount by company', sql: "select * from rpt_aggregate('headcount', array['company'])", via_agent: 'claude', task: 't' });
  assert.equal(agg.status, 'answered'); assert.ok(agg.rows.some((r) => r.dimension_1 === '(total)'));
  // rpt_aggregate's own refusal is shown as it is: an agent is suppressed, and a suppressed reader gets no filters
  const refused = await answer(db, { person_id: MANAGER, question: 'q', sql: `select * from rpt_aggregate('headcount', array['location'], '{"company": "X"}'::jsonb)`, via_agent: 'claude' });
  assert.equal(refused.status, 'out_of_scope'); assert.match(refused.reason, /^I cannot answer that this way: filters need a reader who sees every row/);
  // the agent prompt points at rpt_aggregate and lists no view with a row per person
  const p = promptFor('q', { ...(await describe(db, ['rpt_open_positions', 'rpt_metric'])), aggregate: true, agent: true });
  assert.match(p.system, /agent session: never read rows about people/); assert.doesNotMatch(p.system, /^rpt_headcount:/m);
});

test('a question with a NUL or an emoji at the 200th character still runs (the claims stay valid JSON)', async () => {
  for (const question of ['nul \u0000 here', 'x'.repeat(199) + '\u{1F600}']) {
    const r = await answer(db, { person_id: MANAGER, question, sql: 'select count(*) as n from rpt_headcount' });
    assert.equal(r.status, 'answered', JSON.stringify(question));
  }
});
