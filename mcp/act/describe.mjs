// AI-010: the target system describes itself to an agent, from the live database catalogue.
//
//   await describe(db, session, 'employment')   // one table: comments, columns the caller may see, classes, keys,
//                                                // effective dating, Workday source, and the commands that write it
//   await catalog(db, session)                   // every table, and every write command with its routing
//
// The table and column text comes from the database (core_describe, core_catalog_tables; migration 0037), so a
// comment added there changes the answer with no code or prompt change. Columns of a class the caller holds no grant
// on are left out by the database, not here. This module adds what lives outside the database: the Workday crosswalk
// (kb/snapshot/hr/data/target_schema_mapping.csv) and the registry's description of each command.
// session is { person_id, via_agent }, as for the act engine and the trace gateway.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { asSession } from './trace.mjs';
import { ROOT } from './db.mjs';
import { loadRegistry } from './registry/registry.mjs';

export const CROSSWALK = path.join(ROOT, 'kb', 'snapshot', 'hr', 'data', 'target_schema_mapping.csv');
export const NO_WORKDAY = 'no Workday equivalent';

// A small CSV reader: quoted fields, doubled quotes, commas and newlines inside quotes.
export function parseCsv(text) {
  const rows = []; let row = [], f = '', q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) { if (c === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += c; }
    else if (c === '"') q = true;
    else if (c === ',') { row.push(f); f = ''; }
    else if (c === '\n' || c === '\r') { if (c === '\r' && text[i + 1] === '\n') i++; row.push(f); rows.push(row); row = []; f = ''; }
    else f += c;
  }
  if (f !== '' || row.length) { row.push(f); rows.push(row); }
  const [head, ...body] = rows.filter((r) => r.some((x) => x !== ''));
  return body.map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ''])));
}

/** Target table -> the Workday objects it comes from (a target cell can name several tables). */
export function loadCrosswalk(file = CROSSWALK) {
  const map = new Map();
  for (const r of parseCsv(fs.readFileSync(file, 'utf8'))) {
    for (const t of r.target_table.match(/[a-z][a-z0-9_]*/g) || []) {
      if (!map.has(t)) map.set(t, []);
      map.get(t).push({ workday: r.workday_table_or_object, notes: r.target_columns_notes, rule: r.transform_rule });
    }
  }
  return map;
}

// Commands that write the table: the tables each command module declares in `writes` (the engine refuses any
// other, WRITE_NOT_DECLARED), plus the records every submit writes through the engine.
export const ENGINE_WRITES = ['bp_instance', 'bp_task', 'event_log', 'outbox'];
let declared, registry;
const entries = () => (registry ??= Object.fromEntries(loadRegistry().map((e) => [e.id, e])));
async function commandsFor(table) {
  declared ??= await Promise.all(Object.values(entries()).map(async (c) =>
    ({ id: c.id, writes: (await import(pathToFileURL(path.join(ROOT, c.implementation)).href)).default.writes || [] })));
  return declared.filter((c) => ENGINE_WRITES.includes(table) || c.writes.includes(table)).map((c) => c.id).sort();
}

let crosswalk;
const bare = (t) => t.split('.').pop();

/** One table as the caller may see it, or { ok: false, code: 'NOT_FOUND' }. */
export async function describe(db, session, table) {
  const d = (await asSession(db, session, (tx) => tx.query('select core_describe($1) as d', [String(table)]))).rows[0].d;
  if (!d) return { ok: false, code: 'NOT_FOUND', message: `no table ${table} in the target schema` };
  crosswalk ??= loadCrosswalk();
  const name = bare(d.table);
  const src = crosswalk.get(name);
  return { ok: true, ...d,
    workday_source: src ? src.map((s) => s.workday) : NO_WORKDAY,
    workday_mapping: src || undefined,
    commands: await commandsFor(name) };
}

/** Every table (with how many columns the caller may see) and every write command with its routing. */
export async function catalog(db, session) {
  const { tables, routes } = await asSession(db, session, async (tx) => ({
    tables: (await tx.query('select * from core_catalog_tables()')).rows,
    routes: (await tx.query('select * from core_catalog_commands()')).rows,
  }));
  const commands = routes.map((r) => {
    const reg = entries()[r.command_id];
    return { id: r.command_id, tier: r.tier, rule: r.rule_id || undefined, max_rows: r.max_rows ?? undefined,
      max_amount: r.max_amount == null ? undefined : Number(r.max_amount),
      accountable_role: r.accountable_role || undefined, kill_switch: r.kill_switch || undefined,
      ...(reg ? { title: reg.title, summary: reg.summary, approval: reg.approval } : {}) };
  });
  return { ok: true, tables, commands };
}

/** MCP tool definitions (read-only). */
export const DESCRIBE_TOOLS = [
  { name: 'describe_table',
    description: 'Describe one table of the target HR, Finance and PSA system from its live catalogue: what it holds, each column you may see with its type, comment and sensitivity class, keys, effective-dating rules, its Workday source object and the commands that write it. Columns of a class you cannot read for other people are left out and counted. Read-only.',
    inputSchema: { type: 'object', additionalProperties: false, required: ['table'],
      properties: { table: { type: 'string', pattern: '^([a-z_][a-z0-9_]*\\.)?[a-z_][a-z0-9_]*$', description: 'Table name, optionally schema-qualified (psa.project).' } } } },
  { name: 'list_catalog',
    description: 'List every table of the target system with its comment and how many of its columns you may see, and every write command with its autonomy tier, rule and limits. Read-only.',
    inputSchema: { type: 'object', additionalProperties: false, properties: {} } },
];
