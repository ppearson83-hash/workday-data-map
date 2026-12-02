// Write ledger (SEC-025): one append-only record per live tenant write, outside the runtime logs.
//
// The store is a Cloudflare Durable Object with its own SQLite database (worker/index.js, binding WRITE_LEDGER).
// The Worker reaches it only through append() and find(): there is no method that changes or deletes a record, and
// the table's triggers refuse UPDATE and DELETE as well. Every record carries the hash of the one before it, so a record
// changed or removed in the middle breaks the chain that verify() checks. The chain is not keyed and not anchored
// outside the store: someone with the Cloudflare account who drops the triggers could cut the latest records or
// rewrite every later hash. Exporting the latest hash elsewhere (follow-up) closes that.
//
// What a record holds (field names follow the core event_log, blueprint/core/migrations/0005):
//   recorded_at, event_type (tenant_write.previewed | .refused | .sending | .sent | .failed), actor_person_id (a stable
//   pseudonym of the signed-in Workday account, never the name), actor_service (null: a person acted), via_agent (the
//   MCP client the person came through), tenant, tool, operation, tier, method, target, subject_refs (the worker or
//   supplier references the request names, e.g. "Worker Employee_ID=21001"), outcome, request_sha256, idempotency_key,
//   session, prev_hash, hash. Never the request body, a token or a value from a Workday record.
import { createHash, createHmac } from 'node:crypto';

export const LEDGER_FIELDS = ['recorded_at', 'event_type', 'actor_person_id', 'actor_service', 'via_agent', 'tenant', 'tool', 'operation',
  'tier', 'method', 'target', 'subject_refs', 'outcome', 'request_sha256', 'idempotency_key', 'session'];
export const EVENT_TYPES = ['tenant_write.previewed', 'tenant_write.refused', 'tenant_write.sending', 'tenant_write.sent', 'tenant_write.failed'];

// The SQLite schema, run by the Durable Object on start. security/tests/test_write_ledger.py runs the same statements
// in SQLite and shows an insert works while UPDATE and DELETE fail.
export const LEDGER_SCHEMA = [
  `CREATE TABLE IF NOT EXISTS write_record (
     seq INTEGER PRIMARY KEY AUTOINCREMENT,
     recorded_at TEXT NOT NULL, event_type TEXT NOT NULL, actor_person_id TEXT NOT NULL, actor_service TEXT, via_agent TEXT,
     tenant TEXT NOT NULL, tool TEXT NOT NULL, operation TEXT, tier TEXT, method TEXT, target TEXT, subject_refs TEXT NOT NULL,
     outcome TEXT NOT NULL, request_sha256 TEXT, idempotency_key TEXT, session TEXT, prev_hash TEXT NOT NULL, hash TEXT NOT NULL UNIQUE)`,
  `CREATE INDEX IF NOT EXISTS write_record_actor ON write_record (actor_person_id, recorded_at)`,
  `CREATE TRIGGER IF NOT EXISTS write_record_no_update BEFORE UPDATE ON write_record BEGIN SELECT RAISE(ABORT, 'write_record is append-only'); END`,
  `CREATE TRIGGER IF NOT EXISTS write_record_no_delete BEFORE DELETE ON write_record BEGIN SELECT RAISE(ABORT, 'write_record is append-only'); END`,
];
const GENESIS = 'genesis';

// Stable pseudonym of a Workday account: HMAC of the Workday ID under the audit key. Whoever holds the key (the owner,
// see mcp/LIVE.md) can tell which account made a record by computing the pseudonym of a known Workday ID.
export function pseudonym(key, workdayId) {
  return 'wdp_' + createHmac('sha256', key).update('workday-account:' + String(workdayId)).digest('hex').slice(0, 24);
}

export function canonical(rec) {
  return JSON.stringify(LEDGER_FIELDS.map(k => [k, rec[k] ?? null]));
}
export function chainHash(prevHash, rec) {
  return createHash('sha256').update(prevHash + '\n' + canonical(rec)).digest('hex');
}

// Shape and check a record before it is stored: known event type, no free text beyond the fixed fields.
export function makeRecord(r) {
  const rec = {};
  for (const k of LEDGER_FIELDS) rec[k] = r[k] ?? null;
  if (!EVENT_TYPES.includes(rec.event_type)) throw new Error('ledger: unknown event_type');
  if (!/^wdp_[0-9a-f]{24}$|^unknown$/.test(String(rec.actor_person_id))) throw new Error('ledger: actor_person_id must be a pseudonym');
  if (!Array.isArray(rec.subject_refs)) rec.subject_refs = [];
  rec.subject_refs = rec.subject_refs.map(x => String(x).slice(0, 120)).slice(0, 20);
  for (const k of LEDGER_FIELDS) if (typeof rec[k] === 'string') rec[k] = rec[k].slice(0, 200);
  rec.recorded_at = rec.recorded_at || new Date().toISOString();
  return rec;
}

// The core of the store, over a minimal SQL interface: exec(sql, ...params) -> array of row objects.
export class LedgerCore {
  constructor(exec) { this.exec = exec; for (const s of LEDGER_SCHEMA) exec(s); }
  append(input) {
    const rec = makeRecord(input);
    const last = this.exec('SELECT hash FROM write_record ORDER BY seq DESC LIMIT 1')[0];
    const prev_hash = last ? last.hash : GENESIS;
    const hash = chainHash(prev_hash, rec);
    this.exec(`INSERT INTO write_record (${LEDGER_FIELDS.join(', ')}, prev_hash, hash) VALUES (${LEDGER_FIELDS.map(() => '?').join(', ')}, ?, ?)`,
      ...LEDGER_FIELDS.map(k => k === 'subject_refs' ? JSON.stringify(rec[k]) : rec[k]), prev_hash, hash);
    const row = this.exec('SELECT seq FROM write_record WHERE hash = ?', hash)[0];
    return { seq: row?.seq ?? null, hash, recorded_at: rec.recorded_at };
  }
  // Filters: actor_person_id, subject (substring of a subject reference), since (ISO time), limit (max 200).
  find(f = {}) {
    const where = [], args = [];
    if (f.actor_person_id) { where.push('actor_person_id = ?'); args.push(String(f.actor_person_id)); }
    // LIKE wildcards in the search text are escaped, not dropped: references such as Employee_ID hold underscores.
    if (f.subject) { where.push("subject_refs LIKE ? ESCAPE '\\'"); args.push('%' + String(f.subject).replace(/[\\%_]/g, c => '\\' + c) + '%'); }
    if (f.since) { where.push('recorded_at >= ?'); args.push(String(f.since)); }
    const limit = Math.max(1, Math.min(200, Number(f.limit) || 50));
    const rows = this.exec(`SELECT * FROM write_record ${where.length ? 'WHERE ' + where.join(' AND ') : ''} ORDER BY seq DESC LIMIT ${limit}`, ...args);
    return rows.map(r => ({ ...r, subject_refs: safeJson(r.subject_refs) }));
  }
  // Recompute the chain from the first record: returns the seq of the first record that doesn't match, or null.
  verify() {
    let prev = GENESIS;
    for (const r of this.exec('SELECT * FROM write_record ORDER BY seq')) {
      const rec = { ...r, subject_refs: safeJson(r.subject_refs) };
      if (r.prev_hash !== prev || chainHash(prev, rec) !== r.hash) return { ok: false, broken_at: r.seq };
      prev = r.hash;
    }
    return { ok: true, broken_at: null };
  }
}
function safeJson(s) { try { return JSON.parse(s); } catch { return []; } }

// In-memory SQL stand-in with the same append-only rule, for tests and local runs (never used on the Worker).
export function memoryExec() {
  const rows = [];
  return function exec(sql, ...args) {
    const s = sql.trim();
    if (/^CREATE /i.test(s)) return [];
    if (/^(UPDATE|DELETE)\b/i.test(s)) throw new Error('write_record is append-only');
    if (/^INSERT INTO write_record/i.test(s)) {
      const cols = s.match(/\(([^)]*)\)\s*VALUES/i)[1].split(',').map(x => x.trim());
      const row = { seq: rows.length + 1 };
      cols.forEach((c, i) => { row[c] = args[i] ?? null; });
      if (rows.some(r => r.hash === row.hash)) throw new Error('UNIQUE constraint failed: write_record.hash');
      rows.push(row); return [];
    }
    if (/^SELECT hash FROM write_record ORDER BY seq DESC LIMIT 1/i.test(s)) return rows.length ? [{ hash: rows.at(-1).hash }] : [];
    if (/^SELECT seq FROM write_record WHERE hash = \?/i.test(s)) return rows.filter(r => r.hash === args[0]).map(r => ({ seq: r.seq }));
    if (/^SELECT \* FROM write_record ORDER BY seq$/i.test(s)) return rows.map(r => ({ ...r }));
    if (/^SELECT \* FROM write_record/i.test(s)) {
      let out = rows.slice();
      let i = 0;
      if (/actor_person_id = \?/.test(s)) { const v = args[i++]; out = out.filter(r => r.actor_person_id === v); }
      if (/subject_refs LIKE \?/.test(s)) { const v = args[i++].slice(1, -1).replace(/\\(.)/g, '$1'); out = out.filter(r => String(r.subject_refs).includes(v)); }
      if (/recorded_at >= \?/.test(s)) { const v = args[i++]; out = out.filter(r => r.recorded_at >= v); }
      const lim = Number(s.match(/LIMIT (\d+)/)[1]);
      return out.reverse().slice(0, lim).map(r => ({ ...r }));
    }
    throw new Error('memoryExec: unsupported SQL ' + s.slice(0, 60));
  };
}

// A namespace object shaped like the Durable Object binding (idFromName / get -> stub with append and find), over
// LedgerCore with memoryExec. Tests use it; a broken one (unavailable: true) shows writes stop when the store fails.
export function memoryLedgerNamespace({ unavailable = false } = {}) {
  const stores = new Map();
  return {
    idFromName: (n) => n,
    get: (id) => {
      if (!stores.has(id)) stores.set(id, new LedgerCore(memoryExec()));
      const core = stores.get(id);
      return {
        append: async (r) => { if (unavailable) throw new Error('ledger unavailable'); return core.append(r); },
        find: async (f) => { if (unavailable) throw new Error('ledger unavailable'); return core.find(f); },
        verify: async () => core.verify(),
      };
    },
    _core: (id) => stores.get(id),
  };
}
