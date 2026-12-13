// AI-005: read the event stream from a cursor, as CloudEvents 1.0 (GET /events?after=<cursor>&limit=<n>).
//
//   const page = await readEvents(db, { person_id, via_agent, token }, { after: '0', limit: 100 })
//   // token: the claims of the token the HTTP layer verified (claims.mjs); the database's sign-in policy reads them
//   // page.events: CloudEvents; page.next_cursor: pass it as `after` to read on
//
// The reader runs as the signed-in person (core_app with their claims), so row-level security decides which events
// they see. The cursor is opaque: '<txid>-<id>' of the last event read, '0' for the start. event_log ids come from a
// sequence, so a transaction still in flight can hold a lower id than one already committed. Core 0036 records the
// writing transaction on every row (event_log.txid); the feed returns only rows written by transactions older than
// every transaction still running (pg_snapshot_xmin), ordered by (txid, id). A row that commits later always sorts
// after the cursor, so reading the same cursor twice returns the same events and pages join up with no gap.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { SOURCE } from './registry/api.mjs';
import { claimsOfSession } from './claims.mjs';

// The catalogue's schema version per event type, for dataschema. A type not in the catalogue gets no dataschema.
const CATALOGUE = path.join(path.dirname(fileURLToPath(import.meta.url)), 'registry', 'generated', 'events.json');
let versions = null;
function catalogueVersion(type) {
  versions ??= new Map(JSON.parse(fs.readFileSync(CATALOGUE, 'utf8')).events.map((e) => [e.type, e.version]));
  return versions.get(type);
}

export const MAX_LIMIT = 500;
export const START = '0';
const CURSOR = /^(0|[0-9]{1,20}-[0-9]{1,18})$/;

function badRequest(message) { const e = new Error(message); e.code = 'INPUT_INVALID'; return e; }

/** Run fn as the signed-in person (and their agent, if any), with the application's grants. */
async function asReader(db, session, fn) {
  if (!session?.person_id) { const e = new Error('The request has no signed-in person.'); e.code = 'NOT_SIGNED_IN'; throw e; }
  const auth = (await db.query(`select auth_user_id as a from person where id = $1`, [session.person_id])).rows[0]?.a;
  if (!auth) { const e = new Error('The person has no sign-in.'); e.code = 'NOT_SIGNED_IN'; throw e; }
  return db.transaction(async (tx) => {
    await tx.query(`select set_config('request.jwt.claims', $1, true)`,
      [JSON.stringify(claimsOfSession(auth, session))]);   // SEC-016: the verified token's issuer, methods and sign-in time go with it
    await tx.exec('set local role core_app');
    return fn(tx);
  });
}

/** One event_log row as a CloudEvents 1.0 structured event. */
export function toCloudEvent(r) {
  const s = (v) => (v == null ? undefined : String(v));
  const ev = {
    specversion: '1.0', id: String(r.id), source: SOURCE, type: r.event_type,
    subject: r.subject_id ? `${r.subject_type}/${r.subject_id}` : r.subject_type,
    time: new Date(r.recorded_at).toISOString(), datacontenttype: 'application/json',
    dataschema: catalogueVersion(r.event_type) ? `urn:tenant-atlas:events:${r.event_type}:v${catalogueVersion(r.event_type)}` : undefined,
    effectivedate: r.effective_date instanceof Date ? r.effective_date.toISOString().slice(0, 10) : s(r.effective_date)?.slice(0, 10),
    actortype: r.actor_service ? 'service' : r.via_agent ? 'agent' : r.actor_person_id ? 'person' : 'system',
    actorid: s(r.actor_service ?? r.actor_person_id),
    viaagent: s(r.via_agent), causationid: s(r.parent_event_id), correctsid: s(r.corrects_event_id),
    rescindsid: s(r.rescinds_event_id), bpinstanceid: s(r.bp_instance_id),
    ruleid: s(r.rule_id), ruleversion: s(r.rule_version),
    data: r.payload ?? {},
  };
  for (const k of Object.keys(ev)) if (ev[k] === undefined) delete ev[k];
  return ev;
}

/** A page of events after the cursor. */
export async function readEvents(db, session, { after = START, limit = 100, types = null } = {}) {
  const a = String(after);
  if (!CURSOR.test(a)) throw badRequest('after must be a cursor from next_cursor, or 0 for the start');
  const [cx, ci] = a === START ? ['0', '0'] : a.split('-');
  const n = Number(limit);
  if (!Number.isInteger(n) || n < 1 || n > MAX_LIMIT) throw badRequest(`limit must be 1 to ${MAX_LIMIT}`);
  const t = types == null ? null : (Array.isArray(types) ? types : String(types).split(',')).map((x) => x.trim()).filter(Boolean);
  if (t && !t.every((x) => /^[a-z_]+(\.[a-z_]+)+$/.test(x))) throw badRequest('type must be event types such as time_entry.completed');
  const rows = await asReader(db, session, (tx) => tx.query(
    `select id, txid::text as txid, event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_person_id,
            actor_service, via_agent, parent_event_id, corrects_event_id, rescinds_event_id, bp_instance_id, rule_id, rule_version
       from event_log
      where (txid, id) > ($1::xid8, $2::bigint) and txid < pg_snapshot_xmin(pg_current_snapshot())
        and ($4::text[] is null or event_type = any($4))
      order by event_log.txid, event_log.id limit $3`, [cx, ci, n, t]));
  const events = rows.rows.map(toCloudEvent);
  const last = rows.rows.at(-1);
  return { events, next_cursor: last ? `${last.txid}-${last.id}` : a };
}
