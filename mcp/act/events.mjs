// AI-005: read the event stream from a cursor, as CloudEvents 1.0 (GET /events?after=<cursor>&limit=<n>).
//
//   const page = await readEvents(db, { person_id, via_agent }, { after: '0', limit: 100 })
//   // page.events: CloudEvents in event_log id order; page.next_cursor: pass it as `after` to read on
//
// The cursor is the event_log id of the last event read. The reader runs as the signed-in person (core_app with their
// claims), so row-level security decides which events they see. Reading the same cursor twice returns the same
// events in the same order: event_log is append-only (core 0005), and only events older than `settle_ms` are
// returned, so a transaction still in flight (whose id is lower than one already committed) cannot appear later
// behind a cursor that has moved past it. The reference stack (one PGlite connection) uses settle_ms 0.
import { SOURCE } from './registry/api.mjs';

export const MAX_LIMIT = 500;
export const DEFAULT_SETTLE_MS = 5000;

function badRequest(message) { const e = new Error(message); e.code = 'INPUT_INVALID'; return e; }

/** Run fn as the signed-in person (and their agent, if any), with the application's grants. */
async function asReader(db, session, fn) {
  if (!session?.person_id) { const e = new Error('The request has no signed-in person.'); e.code = 'NOT_SIGNED_IN'; throw e; }
  const auth = (await db.query(`select auth_user_id as a from person where id = $1`, [session.person_id])).rows[0]?.a;
  if (!auth) { const e = new Error('The person has no sign-in.'); e.code = 'NOT_SIGNED_IN'; throw e; }
  return db.transaction(async (tx) => {
    await tx.query(`select set_config('request.jwt.claims', $1, true)`,
      [JSON.stringify({ sub: auth, ...(session.via_agent ? { via_agent: session.via_agent } : {}) })]);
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
    dataschema: `urn:tenant-atlas:events:${r.event_type}:v1`,
    effectivedate: r.effective_date instanceof Date ? r.effective_date.toISOString().slice(0, 10) : s(r.effective_date)?.slice(0, 10),
    actortype: r.actor_service ? 'service' : r.via_agent ? 'agent' : 'person',
    actorid: s(r.actor_service ?? r.actor_person_id),
    viaagent: s(r.via_agent), causationid: s(r.parent_event_id), correctsid: s(r.corrects_event_id),
    rescindsid: s(r.rescinds_event_id), bpinstanceid: s(r.bp_instance_id),
    data: r.payload ?? {},
  };
  for (const k of Object.keys(ev)) if (ev[k] === undefined) delete ev[k];
  return ev;
}

/** A page of events after the cursor. */
export async function readEvents(db, session, { after = '0', limit = 100, types = null, settle_ms = DEFAULT_SETTLE_MS } = {}) {
  const a = String(after);
  if (!/^[0-9]{1,18}$/.test(a)) throw badRequest('after must be an event id (digits), 0 for the start');
  const n = Number(limit);
  if (!Number.isInteger(n) || n < 1 || n > MAX_LIMIT) throw badRequest(`limit must be 1 to ${MAX_LIMIT}`);
  const t = types == null ? null : (Array.isArray(types) ? types : String(types).split(',')).map((x) => x.trim()).filter(Boolean);
  if (t && !t.every((x) => /^[a-z_]+(\.[a-z_]+)+$/.test(x))) throw badRequest('type must be event types such as time_entry.completed');
  const rows = await asReader(db, session, (tx) => tx.query(
    `select id, event_type, subject_type, subject_id, effective_date, recorded_at, payload, actor_person_id, actor_service,
            via_agent, parent_event_id, corrects_event_id, rescinds_event_id, bp_instance_id
       from event_log
      where id > $1::bigint and ($3::text[] is null or event_type = any($3))
        and recorded_at <= now() - make_interval(secs => $4::float8 / 1000)
      order by id limit $2`, [a, n, t, Math.max(0, Number(settle_ms) || 0)]));
  const events = rows.rows.map(toCloudEvent);
  return { events, next_cursor: events.length ? events[events.length - 1].id : a };
}
