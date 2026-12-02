// AI-005: the event catalogue covers every event the reference stack writes, each maps to a registry command or is
// marked system-emitted, and reading from a cursor twice returns the same ordered events.
//   npm ci --prefix mcp/act && node --test mcp/act/test/events.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { openReferenceDb, uid } from '../db.mjs';
import { loadPolicy } from '../policy.mjs';
import { createActServer } from '../engine.mjs';
import { REFERENCE_COMMANDS } from '../commands/index.mjs';
import { signInEveryone } from '../trace.mjs';
import { loadRegistry } from '../registry/registry.mjs';
import { ENVELOPE } from '../registry/api.mjs';
import { readEvents, MAX_LIMIT } from '../events.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const catalogue = JSON.parse(fs.readFileSync(path.join(HERE, '..', 'registry', 'generated', 'events.json'), 'utf8'));
const openapi = JSON.parse(fs.readFileSync(path.join(HERE, '..', 'registry', 'generated', 'openapi.json'), 'utf8'));
const byType = new Map(catalogue.events.map((e) => [e.type, e]));
const registry = loadRegistry();

test('every catalogue event has a schema version and an example, and maps to a registry command or is system-emitted', () => {
  const ids = new Set(registry.map((e) => e.id));
  assert.ok(catalogue.version && catalogue.events.length > 20);
  for (const e of catalogue.events) {
    assert.ok(Number.isInteger(e.version) && e.version >= 1, `${e.type}: version`);
    assert.equal(e.dataschema, `urn:tenant-atlas:events:${e.type}:v${e.version}`);
    assert.ok(e.example && typeof e.example === 'object', `${e.type}: example`);
    if (e.emitted_by === 'command') {
      assert.ok(ids.has(e.command), `${e.type}: ${e.command} is not a registry command`);
      for (const k of e.data_schema.required) assert.ok(k in e.example, `${e.type}: example lacks ${k}`);
    } else assert.equal(e.emitted_by, 'system', `${e.type}: neither a command nor system-emitted`);
  }
  for (const id of ids) assert.ok(catalogue.events.some((e) => e.command === id), `${id} has no events in the catalogue`);
});

test('every command in the registry has a dry-run and a submit operation, and events are readable from a cursor', () => {
  for (const e of registry) {
    const [m, n] = e.id.split('/');
    assert.ok(openapi.paths[`/commands/${m}/${n}/dry-run`]?.post, `${e.id} dry-run`);
    assert.ok(openapi.paths[`/commands/${m}/${n}/submit`]?.post, `${e.id} submit`);
  }
  assert.equal(openapi.openapi, '3.1.0');
  assert.deepEqual(openapi.paths['/events'].get.parameters.map((p) => p.name), ['after', 'limit', 'type']);
});

test('every event type a schema or an act command can write is in the catalogue (static scan)', async () => {
  const ROOT = path.join(HERE, '..', '..', '..');
  const sqlFiles = [];
  const walk = (d) => { for (const f of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, f.name);
    if (f.isDirectory()) { if (!['node_modules', 'tests', 'out'].includes(f.name)) walk(p); } else if (f.name.endsWith('.sql')) sqlFiles.push(p);
  } };
  walk(path.join(ROOT, 'blueprint'));
  sqlFiles.push(path.join(HERE, '..', 'schema.sql'));
  const found = new Map();
  for (const f of sqlFiles) {
    const s = fs.readFileSync(f, 'utf8').replace(/--[^\n]*/g, '');
    for (const m of s.matchAll(/core_append_event\s*\(|insert\s+into\s+event_log\b/gi)) {
      // The event type is the first quoted dotted name of the call or insert (a CASE may name two).
      const head = s.slice(m.index, m.index + 400).split(/;\s*\n/)[0];
      for (const t of head.matchAll(/'([a-z_]+(?:\.[a-z_]+){1,2})'/g))
        if (!/^(fin|psa|public|core|hr)\./.test(t[1])) found.set(t[1], path.relative(ROOT, f));
    }
  }
  // Every act command module, registered or not: the engine writes <event_prefix>.<outcome> for its tier.
  const tiers = Object.fromEntries(fs.readFileSync(path.join(ROOT, 'security', 'autonomy', 'commands.csv'), 'utf8')
    .trim().split('\n').slice(1).map((l) => l.split(',')).map((c) => [c[0], c]));
  const appCommands = [];
  for (const app of fs.readdirSync(path.join(ROOT, 'apps'))) {
    const dir = path.join(ROOT, 'apps', app, 'act');
    if (!fs.existsSync(dir)) continue;
    for (const f of fs.readdirSync(dir).filter((f) => f.endsWith('.mjs'))) {
      const src = fs.readFileSync(path.join(dir, f), 'utf8');
      if (!/event_prefix:/.test(src) || !/export default/.test(src)) continue;
      appCommands.push((await import(pathToFileURL(path.join(dir, f)).href)).default);
    }
  }
  assert.ok(appCommands.length >= 3, 'found the PSA app commands');
  for (const c of [...REFERENCE_COMMANDS, ...appCommands]) {
    const row = tiers[c.policy_id || c.id];
    const tier = row?.find((x) => ['draft_only', 'human_only', 'rule_completed'].includes(x));
    const outs = tier === 'rule_completed' ? ['submitted', 'completed'] : ['drafted', 'submitted'];
    for (const o of outs) found.set(`${c.event_prefix}.${o}`, c.id);
  }
  assert.ok(found.size > 20);
  const missing = [...found].filter(([t]) => !byType.has(t)).map(([t, f]) => `${t} (${f})`);
  assert.deepEqual(missing, [], `event types missing from mcp/act/registry/events/system.json or the registry: ${missing.join(', ')}`);
});

async function stack() {
  const db = await openReferenceDb();
  await signInEveryone(db);
  const server = createActServer({ db, policy: loadPolicy(), commands: REFERENCE_COMMANDS, env: {} });
  const me = { person_id: await uid(db, 'person', 42), via_agent: 'act-reference-agent' };
  // Each registry command's valid example, dry-run and submit, by the person the kit uses.
  for (const c of REFERENCE_COMMANDS) {
    const input = c.conformance?.valid;
    if (!input) continue;
    const d = await server.dryRun(me, { command: c.id, input });
    if (d.error) continue;
    await server.submit(me, { command: c.id, input, dry_run_token: d.dry_run_token, idempotency_key: `events-test-${c.id}` });
  }
  return { db, me, server };
}

test('every event type the reference stack writes is in the catalogue', async () => {
  const { db } = await stack();
  try {
    const types = (await db.query(`select distinct event_type from event_log order by 1`)).rows.map((r) => r.event_type);
    assert.ok(types.some((t) => t.startsWith('time_entry.')), 'the commands wrote events');
    const missing = types.filter((t) => !byType.has(t));
    assert.deepEqual(missing, [], `event types missing from mcp/act/registry/events/system.json or the registry: ${missing.join(', ')}`);
  } finally { await db.close(); }
});

test('reading from a cursor twice returns the same ordered events; pages join up with no gap or repeat', async () => {
  const { db, me } = await stack();
  try {
    // An HR administrator over everyone, so the pages hold many events.
    await db.query(`insert into role_assignment (position_id, role_code, scope)
      select a.position_id, 'hr_admin', 'all' from employment e join assignment a on a.employment_id = e.id
       where e.person_id = $1 and upper_inf(a.recorded_during) and a.valid_during @> current_date limit 1`, [me.person_id]);
    const admin = { person_id: me.person_id };
    assert.ok((await readEvents(db, admin, { after: '0', limit: MAX_LIMIT })).events.length > 20);
    const first = await readEvents(db, admin, { after: '0', limit: 7 });
    const again = await readEvents(db, admin, { after: '0', limit: 7 });
    assert.deepEqual(again, first);
    assert.equal(first.events.length, 7);
    const ids = first.events.map((e) => Number(e.id));
    assert.deepEqual([...ids].sort((a, b) => a - b), ids, 'in id order');
    const next = await readEvents(db, admin, { after: first.next_cursor, limit: 7 });
    assert.ok(Number(next.events[0].id) > ids.at(-1));
    // Read everything in pages and once in one go: the same events.
    let cursor = '0'; const paged = [];
    for (;;) { const p = await readEvents(db, admin, { after: cursor, limit: 50 }); if (!p.events.length) break; paged.push(...p.events); cursor = p.next_cursor; }
    const all = await readEvents(db, admin, { after: '0', limit: MAX_LIMIT });
    assert.deepEqual(paged.slice(0, all.events.length).map((e) => e.id), all.events.map((e) => e.id));
    assert.equal((await readEvents(db, admin, { after: cursor })).next_cursor, cursor, 'at the end the cursor stays');
  } finally { await db.close(); }
});

test('events are CloudEvents in the catalogue envelope, filtered by type and by what the reader may see', async () => {
  const { db, me } = await stack();
  try {
    const page = await readEvents(db, me, { after: '0', limit: MAX_LIMIT, types: 'time_entry.completed,time_entry.submitted' });
    assert.ok(page.events.length >= 1);
    for (const ev of page.events) {
      for (const k of ENVELOPE.required) assert.ok(k in ev, `${ev.id}: ${k}`);
      for (const k of Object.keys(ev)) assert.ok(k in ENVELOPE.properties, `${ev.id}: ${k} is not in the envelope`);
      assert.equal(ev.specversion, '1.0');
      assert.equal(ev.actortype, 'agent');
      assert.equal(ev.viaagent, 'act-reference-agent');
      assert.equal(ev.dataschema, byType.get(ev.type).dataschema);
    }
    // Row-level security: another worker sees fewer events than exist.
    const other = { person_id: await uid(db, 'person', 7) };
    const total = Number((await db.query('select count(*) from event_log')).rows[0].count);
    const seen = (await readEvents(db, other, { after: '0', limit: MAX_LIMIT })).events.length;
    assert.ok(seen < total, `${seen} of ${total}`);
    // A rule's completion names the rule in the envelope.
    const done = page.events.find((ev) => ev.type === 'time_entry.completed');
    if (done) assert.ok(done.ruleid && done.ruleversion, 'ruleid and ruleversion on a rule completion');
    // A signed-in person cannot append an event that looks like a command outcome (only the act engine writes those).
    const sub = (await db.query('select auth_user_id from person where id = $1', [me.person_id])).rows[0].auth_user_id;
    const emp = (await db.query('select id from employment where person_id = $1 limit 1', [me.person_id])).rows[0].id;
    for (const type of ['time_off_request.completed', 'worker.hire.submitted', 'time_entry.drafted']) {
      await assert.rejects(db.transaction(async (tx) => {
        await tx.query(`select set_config('request.jwt.claims', $1, true)`, [JSON.stringify({ sub })]);
        await tx.exec('set local role core_app');
        await tx.query(`select core_append_event($1, 'employment', $2, current_date, $3)`,
          [type, emp, JSON.stringify({ command: 'hr/request_time_off', tier: 'rule_completed' })]);
      }), /act engine only/, type);
    }
  } finally { await db.close(); }
});

test('bad cursors and limits are refused', async () => {
  const { db, me } = await stack();
  try {
    for (const q of [{ after: '-1' }, { after: 'abc' }, { after: '12' }, { after: '1-x' }, { limit: 0 }, { limit: MAX_LIMIT + 1 }, { types: "x'; drop" }])
      await assert.rejects(readEvents(db, me, q), (e) => e.code === 'INPUT_INVALID', JSON.stringify(q));
    await assert.rejects(readEvents(db, {}, {}), (e) => e.code === 'NOT_SIGNED_IN');
  } finally { await db.close(); }
});
