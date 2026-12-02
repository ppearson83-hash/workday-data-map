// PSA-002: the PSA act commands, a server for them on the AI-002 engine, and the two databases they are tested on.
//   - psaServer(db) is the conformance kit's makeServer: the reference database plus three weeks of draft time for
//     the kit's worker (person 42), so submit_timesheet has a week inside the rule, one outside it, and a variant, and
//     a weekly forecast on PRJ-001 for prefill_week (PSA-013).
//   - openPsaDb() is the PSA demo practice (blueprint/psa/seed) on the shared core, for the free-text fixture.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { PGlite } from '@electric-sql/pglite';
import { btree_gist } from '@electric-sql/pglite/contrib/btree_gist';
import { pgcrypto } from '@electric-sql/pglite/contrib/pgcrypto';
import { createActServer } from '../../../mcp/act/engine.mjs';
import { loadPolicy } from '../../../mcp/act/policy.mjs';
import logTime from './log_time.mjs';
import submitTimesheet from './submit_timesheet.mjs';
import prefillWeek from './prefill_week.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..', '..', '..');
const read = (p) => fs.readFileSync(path.join(ROOT, p), 'utf8');
const EXTENSIONS = { btree_gist, pgcrypto };

export const PSA_COMMANDS = [logTime, submitTimesheet, prefillWeek];

/** For runConformance(command, { makeServer: psaServer }). */
export async function psaServer(db, { command, env }) {
  await db.exec(`insert into time_entry (employment_id, project_id, work_date, hours, status, comment)
    select md5('employment:42')::uuid, p.id, d::date, case when d::date = date '2026-11-18' then 10 else 7 end, 'draft', 'kit week'
    from project p, generate_series(date '2026-11-09', date '2026-11-27', interval '1 day') d
    where p.code = 'PRJ-001' and extract(isodow from d) <= 5`);
  // PSA-013: a weekly forecast on that assignment from 2026-11-02 (45 hours in the first week), for prefill_week.
  await db.exec(`insert into resource_allocation (resource_assignment_id, period_start, hours)
    select ra.id, w::date, case when w::date = date '2026-11-02' then 45 else 37.5 end
    from resource_assignment ra join project p on p.id = ra.project_id, generate_series(date '2026-11-02', date '2026-12-07', interval '7 days') w
    where p.code = 'PRJ-001' and ra.employment_id = md5('employment:42')::uuid`);
  return createActServer({ db, policy: loadPolicy(), commands: [command], env });
}

let image;
async function build() {
  const db = new PGlite({ extensions: EXTENSIONS });
  const mig = 'blueprint/core/migrations';
  for (const f of fs.readdirSync(path.join(ROOT, mig)).filter((f) => /^\d+_.*\.sql$/.test(f)).sort()) await db.exec(read(`${mig}/${f}`));
  // SEC-006: the autonomy policy as security/autonomy says it now (migrate.sh applies the same files).
  const pol = 'blueprint/core/policy';
  for (const f of fs.readdirSync(path.join(ROOT, pol)).filter((f) => f.endsWith('.sql')).sort()) await db.exec(read(`${pol}/${f}`));
  await db.exec(read('blueprint/psa/schema.sql'));
  await db.exec('set search_path = public');
  await db.exec(read('mcp/act/schema.sql'));
  await db.exec(read('blueprint/psa/seed/seed.sql'));
  await db.exec(`insert into bp_definition (bp_type, version, active, input_schema, steps) values ('enter_time', 1, true,
    '{"type":"object"}', '[{"key":"approve","type":"approval","role":"Project Manager","rule":"R-TIME-001"}]')`);
  const dump = await db.dumpDataDir('none');
  await db.close();
  return dump;
}

/** A fresh copy of the PSA demo practice, with search_path psa, public. */
export async function openPsaDb() {
  image ??= build();
  const db = new PGlite({ loadDataDir: await image, extensions: EXTENSIONS });
  await db.waitReady;
  await db.exec('set search_path = psa, public');
  return db;
}

export const psaDemoServer = (db, env = {}) => createActServer({ db, policy: loadPolicy(), commands: PSA_COMMANDS, env });

/** The signed-in session for PSA demo consultant n (person id as blueprint/psa/seed makes it). */
export const consultant = (n, via_agent = 'claude') => ({ person_id: md5uuid(`psa:person:${n}`), via_agent });
import crypto from 'node:crypto';
function md5uuid(s) {
  const h = crypto.createHash('md5').update(s).digest('hex');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
