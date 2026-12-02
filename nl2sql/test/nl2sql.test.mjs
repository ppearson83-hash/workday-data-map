// AI-NL2SQL: guard, prompt and handler tests (no network, no model). Run: node --test nl2sql/test/nl2sql.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { guardSql, extractSql, checkParsed, checkTables } from '../guard.mjs';
import { handleNl2Sql, pickProvider, SYSTEM, VIEWS, CLAUDE_MODEL } from '../server.mjs';

test('guard accepts read-only queries', () => {
  for (const s of [
    'select * from tbl limit 5',
    'SELECT area, count(*) FROM tbl GROUP BY ALL;',
    'with x as (select 1 a) select * from x',
    'from tbl select table_name',
    "select * from col where description ilike '%delete the row%'", // keywords inside strings are fine
    'select t.table_name from tbl t cross join unnest(t.domains) as u(d)',
    'select "update" from (select 1 as "update")',
  ]) assert.equal(guardSql(s).ok, true, s);
});

test('guard refuses writes, settings, files, URLs and stacked statements', () => {
  for (const s of [
    'delete from tbl', 'drop table tbl', 'insert into tbl values (1)', 'update tbl set area = 1',
    'select 1; drop table tbl', "select 1; select 2", 'pragma version', "set threads = 1", "attach 'x.db'",
    "copy tbl to 'x.csv'", "install httpfs", "load httpfs", "create table x as select 1",
    "select * from read_csv('https://evil.example/x.csv')", "select * from 'https://evil.example/x.csv'",
    "select * from tbl join 'secrets.parquet' using (x)", "select * from parquet_scan('x')", "select getenv('HOME')",
    "select * from query('drop table tbl')", 'select * from tbl join test_all_types() t on true', 'select * from sql_auto_complete(\'x\')', '', 'explain select 1', 'call pragma_version()',
  ]) assert.equal(guardSql(s).ok, false, s);
});

test('checkTables allows only the map views', () => {
  assert.equal(checkTables(['tbl', 'col'], VIEWS).ok, true);
  assert.equal(checkTables(['TBL'], VIEWS).ok, true);
  assert.equal(checkTables(['tbl', 'secret.csv'], VIEWS).ok, false);
  assert.equal(checkTables(['https://evil.example/x.parquet'], VIEWS).ok, false);
});

test('extractSql takes the first fenced block', () => {
  assert.equal(extractSql('Here:\n```sql\nselect 1\n```\nThat is it.'), 'select 1');
  assert.equal(extractSql('select 2'), 'select 2');
});

test('checkParsed allows only the map views, CTEs and unnest/range', () => {
  const base = (name, extra = {}) => ({ type: 'BASE_TABLE', table_name: name, schema_name: '', catalog_name: '', ...extra });
  const one = (node) => ({ error: false, statements: [{ node }] });
  assert.equal(checkParsed(one({ from_table: base('tbl') }), VIEWS).ok, true);
  assert.equal(checkParsed(one({ cte_map: { map: [{ key: 'x' }] }, from_table: base('x') }), VIEWS).ok, true);
  assert.equal(checkParsed(one({ from_table: base('x.csv') }), VIEWS).ok, false);
  assert.equal(checkParsed(one({ from_table: base('t', { schema_name: 'information_schema' }) }), VIEWS).ok, false);
  assert.equal(checkParsed(one({ from_table: { type: 'TABLE_FUNCTION', function: { function_name: 'read_csv' } } }), VIEWS).ok, false);
  assert.equal(checkParsed(one({ from_table: { type: 'TABLE_FUNCTION', function: { function_name: 'unnest' } } }), VIEWS).ok, true);
  assert.equal(checkParsed({ error: false, statements: [{}, {}] }, VIEWS).ok, false);
  assert.equal(checkParsed({ error: true, error_message: 'Only SELECT statements can be serialized to json!' }, VIEWS).ok, false);
});

test('prompt carries the schema and rules but no data rows', () => {
  for (const v of VIEWS) assert.match(SYSTEM, new RegExp(`^${v} \\(`, 'm'));
  assert.match(SYSTEM, /read-only SELECT/);
  assert.ok(SYSTEM.length < 20_000);
});

test('provider choice: Claude when a key is set, else Workers AI, else off', () => {
  assert.equal(pickProvider({}), null);
  assert.equal(pickProvider({ AI: {} }), 'workers-ai');
  assert.equal(pickProvider({ AI: {}, ANTHROPIC_API_KEY: 'k' }), 'claude');
  assert.equal(pickProvider({ AI: {}, ANTHROPIC_API_KEY: 'k', NL2SQL_PROVIDER: 'workers-ai' }), 'workers-ai');
  assert.equal(pickProvider({ AI: {}, NL2SQL_PROVIDER: 'off' }), null);
  assert.equal(pickProvider({ NL2SQL_PROVIDER: 'claude' }), null);
});

const post = (q) => ({ method: 'POST', body: JSON.stringify({ question: q }) });
const fakeAI = (text) => ({ calls: [], async run(model, input) { this.calls.push({ model, input }); return { response: text }; } });

test('GET says whether the box is on', async () => {
  assert.deepEqual(JSON.parse((await handleNl2Sql({ method: 'GET' }, {})).body), { enabled: false, provider: null });
  assert.equal(JSON.parse((await handleNl2Sql({ method: 'GET' }, { AI: fakeAI('') })).body).enabled, true);
});

test('Workers AI answer is cut to the SQL and guarded', async () => {
  const AI = fakeAI('Sure!\n```sql\nselect area, count(*) n from tbl group by all\n```');
  const out = await handleNl2Sql(post('tables per area'), { AI });
  const r = JSON.parse(out.body);
  assert.equal(out.status, 200);
  assert.equal(r.ok, true);
  assert.equal(r.sql, 'select area, count(*) n from tbl group by all');
  assert.equal(r.provider, 'workers-ai');
  assert.equal(AI.calls[0].input.messages[1].content, 'tables per area');
  assert.equal(JSON.stringify(out.log).includes('tables per area'), false, 'the log never holds the question');
});

test('a harmful model answer comes back unrun with a reason', async () => {
  const r = JSON.parse((await handleNl2Sql(post('x'), { AI: fakeAI('```sql\ndrop table tbl\n```') })).body);
  assert.equal(r.ok, false);
  assert.match(r.reason, /not a SELECT|DROP/);
});

test('bad input, limits and outages', async () => {
  const env = { AI: fakeAI('select 1') };
  assert.equal((await handleNl2Sql(post(''), env)).status, 400);
  assert.equal((await handleNl2Sql(post('x'.repeat(501)), env)).status, 400);
  assert.equal((await handleNl2Sql({ method: 'POST', body: '{' }, env)).status, 400);
  assert.equal((await handleNl2Sql({ method: 'POST', body: 'x'.repeat(4001) }, env)).status, 413);
  assert.equal((await handleNl2Sql({ ...post('x'), limited: true }, env)).status, 429);
  assert.equal((await handleNl2Sql(post('x'), {})).status, 503);
  assert.equal((await handleNl2Sql({ method: 'PUT' }, env)).status, 405);
  const down = { AI: { async run() { throw new Error('quota'); } } };
  assert.equal((await handleNl2Sql(post('x'), down)).status, 502);
});

test('Claude request: key in the header, schema in the system prompt, question as the only user text', async () => {
  let seen;
  const fetchImpl = async (url, init) => {
    seen = { url, init, body: JSON.parse(init.body) };
    return new Response(JSON.stringify({ model: CLAUDE_MODEL, stop_reason: 'end_turn', content: [{ type: 'text', text: '```sql\nselect count(*) from col\n```' }] }), { status: 200 });
  };
  const r = JSON.parse((await handleNl2Sql(post('how many columns'), { ANTHROPIC_API_KEY: 'test-key' }, fetchImpl)).body);
  assert.equal(r.ok, true);
  assert.equal(r.provider, 'claude');
  assert.equal(seen.url, 'https://api.anthropic.com/v1/messages');
  assert.equal(seen.init.headers['x-api-key'], 'test-key');
  assert.equal(seen.body.model, CLAUDE_MODEL);
  assert.deepEqual(seen.body.messages, [{ role: 'user', content: 'how many columns' }]);
  assert.equal(seen.body.system[0].text, SYSTEM);
  const refused = async () => new Response(JSON.stringify({ model: CLAUDE_MODEL, stop_reason: 'refusal', content: [] }), { status: 200 });
  assert.equal(JSON.parse((await handleNl2Sql(post('x'), { ANTHROPIC_API_KEY: 'k' }, refused)).body).ok, false);
  const err = async () => new Response('{}', { status: 529 });
  assert.equal((await handleNl2Sql(post('x'), { ANTHROPIC_API_KEY: 'k' }, err)).status, 502);
});
