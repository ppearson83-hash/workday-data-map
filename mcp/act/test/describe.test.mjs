// AI-010: the describe tool reads the live catalogue, hides what the caller may not see, names the Workday source,
// and the catalogue check fails on any table or column with no comment or no class.
//   npm ci --prefix mcp/act && node --test mcp/act/test/describe.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { openReferenceDb } from '../db.mjs';
import { signInEveryone } from '../trace.mjs';
import { describe, catalog, NO_WORKDAY, DESCRIBE_TOOLS } from '../describe.mjs';
import { catalogGaps, judge, readBaseline } from '../catalog_check.mjs';

// A worker with a current position and no role beyond the implicit ones (employee_self, all_staff).
async function setup() {
  const db = await openReferenceDb();
  await signInEveryone(db);
  const { person_id, position_id } = (await db.query(`
    select e.person_id, a.position_id from employment e
      join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)
     where e.status = 'active' order by e.person_id limit 1`)).rows[0];
  return { db, session: { person_id, via_agent: 'describe-test-agent' }, position_id };
}
const names = (d) => d.columns.map((c) => c.name);

test('describe is read from the live catalogue: a new comment shows with no code change', async () => {
  const { db, session } = await setup();
  try {
    const before = await describe(db, session, 'person');
    assert.equal(before.ok, true);
    assert.equal(before.table, 'public.person');
    assert.ok(before.comment && before.columns.every((c) => c.comment && c.class), 'every shown column has a comment and a class');
    await db.exec(`comment on column person.public_id is 'Changed in the database by the test.'`);
    const after = await describe(db, session, 'person');
    assert.equal(after.columns.find((c) => c.name === 'public_id').comment, 'Changed in the database by the test.');
  } finally { await db.close(); }
});

test('a caller without a pay grant over others sees no pay columns; one with it does', async () => {
  const { db, session, position_id } = await setup();
  try {
    const plain = await describe(db, session, 'compensation');
    assert.deepEqual(names(plain), [], 'every compensation column is pay data');
    assert.ok(plain.columns_hidden > 0 && /cannot read/.test(plain.hidden_reason));
    // Keys, references and dating never name a hidden column.
    assert.equal(plain.primary_key, undefined);
    assert.equal(plain.references, undefined);
    assert.ok(!plain.dating?.effective_dated && !plain.dating?.rule, JSON.stringify(plain.dating));
    const special = await describe(db, session, 'person_special_category');
    if (special.ok) { assert.deepEqual(special.columns, []); assert.equal(special.primary_key, undefined); assert.equal(special.references, undefined); }
    const listed = (await catalog(db, session)).tables.find((t) => t.table_name === 'compensation');
    assert.equal(listed.columns_shown, 0);
    await db.query(`insert into role_assignment (position_id, role_code, scope) values ($1, 'payroll_admin', 'all')`, [position_id]);
    const payroll = await describe(db, session, 'compensation');
    assert.equal(payroll.columns_hidden, 0);
    assert.ok(names(payroll).includes('amount') || payroll.columns.some((c) => c.class === 'compensation'));
    assert.ok(payroll.columns.every((c) => c.class !== 'special_category'));
  } finally { await db.close(); }
});

test('effective dating, keys and references come from the catalogue', async () => {
  const { db, session, position_id } = await setup();
  try {
    // An HR administrator over everyone sees the employment columns these are worked out from.
    await db.query(`insert into role_assignment (position_id, role_code, scope) values ($1, 'hr_admin', 'all')`, [position_id]);
    const d = await describe(db, session, 'assignment');
    assert.equal(d.dating.effective_dated, true);
    assert.equal(d.dating.bitemporal, true);
    assert.match(d.dating.rule, /upper_inf\(recorded_during\)/);
    assert.deepEqual(d.primary_key, ['id']);
    assert.ok(d.references.includes('public.employment'));
    assert.equal(d.row_security, true);
  } finally { await db.close(); }
});

test('each table names its Workday source object, or says there is none', async () => {
  const { db, session } = await setup();
  try {
    assert.ok((await describe(db, session, 'person')).workday_source.includes('person'));
    assert.equal((await describe(db, session, 'model_budget')).workday_source, NO_WORKDAY);
    const proj = await describe(db, session, 'psa.project');
    assert.equal(proj.table, 'psa.project');
    assert.ok(Array.isArray(proj.workday_source) || proj.workday_source === NO_WORKDAY);
  } finally { await db.close(); }
});

test('the catalogue lists the write commands with the routing the database enforces', async () => {
  const { db, session } = await setup();
  try {
    const c = await catalog(db, session);
    const hire = c.commands.find((x) => x.id === 'hr/hire');
    assert.equal(hire.tier, 'human_only');
    assert.equal(hire.title, 'Hire');
    assert.ok(c.tables.length > 100);
    assert.deepEqual((await describe(db, session, 'person')).commands.includes('hr/hire'), true);
  } finally { await db.close(); }
});

test('unknown tables and odd input are refused; a signed-out caller gets nothing', async () => {
  const { db, session } = await setup();
  try {
    assert.equal((await describe(db, session, 'no_such_table')).code, 'NOT_FOUND');
    assert.equal((await describe(db, session, 'pg_catalog.pg_authid')).code, 'NOT_FOUND');
    await assert.rejects(describe(db, session, "person; drop table person"), /not a table name/);
    // As the application role with no signed-in person: nothing is described or listed.
    await db.transaction(async (tx) => {
      await tx.exec('set local role core_app');
      assert.equal((await tx.query('select count(*)::int as n from core_catalog_tables()')).rows[0].n, 0);
      assert.equal((await tx.query('select count(*)::int as n from core_catalog_commands()')).rows[0].n, 0);
    });
    await assert.rejects(db.transaction(async (tx) => {
      await tx.exec('set local role core_app');
      await tx.query(`select core_describe('person')`);
    }), /sign in first/);
    // Commands come from what each command declares it writes, plus the engine's own records.
    assert.deepEqual((await describe(db, session, 'currency')).commands, []);
    assert.ok((await describe(db, session, 'event_log')).commands.includes('hr/hire'));
    assert.equal(DESCRIBE_TOOLS.length, 2);
  } finally { await db.close(); }
});

test('the catalogue check names a new column with no comment or class, and a fixed baseline line', async () => {
  const { db } = await setup();
  try {
    const baseline = readBaseline();
    assert.deepEqual(judge(await catalogGaps(db), baseline), [], 'the shipped schema passes');
    await db.exec(`alter table person add column nickname_test text`);
    const errs = judge(await catalogGaps(db), baseline);
    assert.ok(errs.some((e) => e.startsWith('public.person.nickname_test: no comment')));
    assert.ok(errs.some((e) => e.startsWith('public.person.nickname_test: no sensitivity class')));
    const [schema, table, column] = baseline.find((o) => o.split('.').length === 3).split('.');
    await db.exec(`comment on column ${schema}.${table}.${column} is 'Now commented.'`);
    assert.ok(judge(await catalogGaps(db), baseline).some((e) => e.includes(`${schema}.${table}.${column}: has a comment now`)));
  } finally { await db.close(); }
});
