// AI-005: the event catalogue covers every event the reference stack writes, each maps to a registry command or is
// marked system-emitted, and reading from a cursor twice returns the same ordered events.
//   npm ci --prefix mcp/act && node --test mcp/act/test/events.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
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
    assert.ok((await readEvents(db, admin, { after: '0', limit: MAX_LIMIT, settle_ms: 0 })).events.length > 20);
    const first = await readEvents(db, admin, { after: '0', limit: 7, settle_ms: 0 });
    const again = await readEvents(db, admin, { after: '0', limit: 7, settle_ms: 0 });
    assert.deepEqual(again, first);
    assert.equal(first.events.length, 7);
    const ids = first.events.map((e) => Number(e.id));
    assert.deepEqual([...ids].sort((a, b) => a - b), ids, 'in id order');
    const next = await readEvents(db, admin, { after: first.next_cursor, limit: 7, settle_ms: 0 });
    assert.ok(Number(next.events[0].id) > ids.at(-1));
    // Read everything in pages and once in one go: the same events.
    let cursor = '0'; const paged = [];
    for (;;) { const p = await readEvents(db, admin, { after: cursor, limit: 50, settle_ms: 0 }); if (!p.events.length) break; paged.push(...p.events); cursor = p.next_cursor; }
    const all = await readEvents(db, admin, { after: '0', limit: MAX_LIMIT, settle_ms: 0 });
    assert.deepEqual(paged.slice(0, all.events.length).map((e) => e.id), all.events.map((e) => e.id));
    assert.equal((await readEvents(db, admin, { after: cursor, settle_ms: 0 })).next_cursor, cursor, 'at the end the cursor stays');
  } finally { await db.close(); }
});

test('events are CloudEvents in the catalogue envelope, filtered by type and by what the reader may see', async () => {
  const { db, me } = await stack();
  try {
    const page = await readEvents(db, me, { after: '0', limit: MAX_LIMIT, settle_ms: 0, types: 'time_entry.completed,time_entry.submitted' });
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
    const seen = (await readEvents(db, other, { after: '0', limit: MAX_LIMIT, settle_ms: 0 })).events.length;
    assert.ok(seen < total, `${seen} of ${total}`);
    // A fresh event is held back until it settles.
    assert.equal((await readEvents(db, me, { after: page.next_cursor, settle_ms: 60_000 })).events.length, 0);
  } finally { await db.close(); }
});

test('bad cursors and limits are refused', async () => {
  const { db, me } = await stack();
  try {
    for (const q of [{ after: '-1' }, { after: 'abc' }, { limit: 0 }, { limit: MAX_LIMIT + 1 }, { types: "x'; drop" }])
      await assert.rejects(readEvents(db, me, q), (e) => e.code === 'INPUT_INVALID', JSON.stringify(q));
    await assert.rejects(readEvents(db, {}, {}), (e) => e.code === 'NOT_SIGNED_IN');
  } finally { await db.close(); }
});
