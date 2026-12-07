// Write ledger (SEC-025): one append-only record per live tenant write, outside the runtime logs.
//
// The store is a Cloudflare Durable Object with its own SQLite database (worker/index.js, binding WRITE_LEDGER).
// The Worker reaches it only through append() and find(): there is no method that changes or deletes a record, and
// the table's triggers refuse UPDATE and DELETE as well. Every record carries the hash of the one before it, so a record
// changed or removed in the middle breaks the chain that verify() checks. The chain is not keyed, so someone with the
// Cloudflare account who drops the triggers could cut the latest records or rewrite every later hash. SEC-007 anchors
// it: GET /api/ledger-head (handleLedgerHead below) returns the latest hash and nothing else, only to the audit-anchor
// workflow on main (its GitHub OIDC token, no secret), which publishes it beside the core chain's head every day. A
// rewrite after that no longer contains the published hash.
//
// What a record holds (field names follow the core event_log, blueprint/core/migrations/0005):
//   recorded_at, event_type (tenant_write.previewed | .refused | .sending | .sent | .failed), actor_person_id (a stable
//   pseudonym of the signed-in Workday account, never the name), actor_service (null: a person acted), via_agent (the
//   MCP client the person came through), tenant, tool, operation, tier, method, target, subject_refs (the worker or
//   supplier references the request names, e.g. "Worker Employee_ID=21001"), outcome, request_sha256, idempotency_key,
//   session, prev_hash, hash. Never the request body, a token or a value from a Workday record.
import { createHash, createHmac } from 'node:crypto';

const FIELDS_V1 = ['recorded_at', 'event_type', 'actor_person_id', 'actor_service', 'via_agent', 'tenant', 'tool', 'operation',
  'tier', 'method', 'target', 'subject_refs', 'outcome', 'request_sha256', 'idempotency_key', 'session'];
// AI-025 added: op_id (contract form, kb/kb-contract.md), reason (what the caller said the write is for) and
// workday_event_ref (the WID Workday returned for an accepted write).
const FIELDS_V2 = ['op_id', 'reason', 'workday_event_ref'];
export const LEDGER_FIELDS = [...FIELDS_V1, ...FIELDS_V2];
// TB-014 added the read-back outcomes Tenant Build records after each write (verified, verify_failed, and
// awaiting_process for a draft that waits on a business process).
export const EVENT_TYPES = ['tenant_write.previewed', 'tenant_write.refused', 'tenant_write.sending', 'tenant_write.sent', 'tenant_write.failed',
  'tenant_write.verified', 'tenant_write.verify_failed', 'tenant_write.awaiting_process'];

// The SQLite schema, run by the Durable Object on start. security/tests/test_write_ledger.py runs the same statements
// in SQLite and shows an insert works while UPDATE and DELETE fail.
export const LEDGER_SCHEMA = [
  `CREATE TABLE IF NOT EXISTS write_record (
     seq INTEGER PRIMARY KEY AUTOINCREMENT,
     recorded_at TEXT NOT NULL, event_type TEXT NOT NULL, actor_person_id TEXT NOT NULL, actor_service TEXT, via_agent TEXT,
     tenant TEXT NOT NULL, tool TEXT NOT NULL, operation TEXT, tier TEXT, method TEXT, target TEXT, subject_refs TEXT NOT NULL,
     outcome TEXT NOT NULL, request_sha256 TEXT, idempotency_key TEXT, session TEXT, prev_hash TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
     op_id TEXT, reason TEXT, workday_event_ref TEXT)`,
  `CREATE INDEX IF NOT EXISTS write_record_actor ON write_record (actor_person_id, recorded_at)`,
  `CREATE TRIGGER IF NOT EXISTS write_record_no_update BEFORE UPDATE ON write_record BEGIN SELECT RAISE(ABORT, 'write_record is append-only'); END`,
  `CREATE INDEX IF NOT EXISTS write_record_event_ref ON write_record (workday_event_ref)`,
  `CREATE INDEX IF NOT EXISTS write_record_idem ON write_record (idempotency_key)`,
  `CREATE TRIGGER IF NOT EXISTS write_record_no_delete BEFORE DELETE ON write_record BEGIN SELECT RAISE(ABORT, 'write_record is append-only'); END`,
];
const GENESIS = 'genesis';

// Stable pseudonym of a Workday account: HMAC of the Workday ID under the audit key. Whoever holds the key (the owner,
// see mcp/LIVE.md) can tell which account made a record by computing the pseudonym of a known Workday ID.
export function pseudonym(key, workdayId) {
  return 'wdp_' + createHmac('sha256', key).update('workday-account:' + String(workdayId)).digest('hex').slice(0, 24);
}

// Fields added later join the hash only when set, so records written before them still verify.
export function canonical(rec) {
  return JSON.stringify([...FIELDS_V1.map(k => [k, rec[k] ?? null]), ...FIELDS_V2.filter(k => rec[k] != null).map(k => [k, rec[k]])]);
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
  constructor(exec) {
    this.exec = exec;
    exec(LEDGER_SCHEMA[0]);
    // A store created before AI-025 gets the new columns (ADD COLUMN changes no existing record).
    const have = new Set(exec('PRAGMA table_info(write_record)').map(r => r.name));
    for (const c of FIELDS_V2) if (!have.has(c)) exec(`ALTER TABLE write_record ADD COLUMN ${c} TEXT`);
    for (const s of LEDGER_SCHEMA.slice(1)) exec(s);
  }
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
  // TB-014: several records in one call (one Durable Object subrequest). A record whose idempotency_key is already
  // stored is skipped, so a run posted twice is recorded once.
  // With {prefix, cap}, at most cap records whose idempotency_key starts with prefix are ever stored.
  appendMany(inputs, { prefix = null, cap = Infinity } = {}) {
    let appended = 0, skipped = 0, capped = false;
    // A range, not LIKE: SQLite's LIKE ignores case and can't use the index, so it would scan the whole ledger.
    // prefix ends in ':' and ';' is the next character, so the range is exactly the keys that start with prefix.
    let have = prefix ? this.exec('SELECT COUNT(*) AS n FROM write_record WHERE idempotency_key >= ? AND idempotency_key < ?',
      String(prefix), String(prefix).slice(0, -1) + ';')[0]?.n ?? 0 : 0;
    for (const r of inputs) {
      if (r.idempotency_key && this.exec('SELECT seq FROM write_record WHERE idempotency_key = ? LIMIT 1', String(r.idempotency_key)).length) { skipped++; continue; }
      if (have >= cap) { capped = true; break; }
      this.append(r); appended++; have++;
    }
    return { appended, skipped, capped };
  }
  // Filters: actor_person_id, subject (substring of a subject reference), since (ISO time), event_type, outcome,
  // limit (max 200).
  find(f = {}) {
    const where = [], args = [];
    if (f.actor_person_id) { where.push('actor_person_id = ?'); args.push(String(f.actor_person_id)); }
    // LIKE wildcards in the search text are escaped, not dropped: references such as Employee_ID hold underscores.
    if (f.subject) { where.push("subject_refs LIKE ? ESCAPE '\\'"); args.push('%' + String(f.subject).replace(/[\\%_]/g, c => '\\' + c) + '%'); }
    if (f.since) { where.push('recorded_at >= ?'); args.push(String(f.since)); }
    if (f.event_ref) { where.push('workday_event_ref = ?'); args.push(String(f.event_ref)); }
    if (f.idempotency_key) { where.push('idempotency_key = ?'); args.push(String(f.idempotency_key)); }
    if (f.event_type) { where.push('event_type = ?'); args.push(String(f.event_type)); }
    if (f.outcome) { where.push('outcome = ?'); args.push(String(f.outcome)); }
    const limit = Math.max(1, Math.min(200, Number(f.limit) || 50));
    const rows = this.exec(`SELECT * FROM write_record ${where.length ? 'WHERE ' + where.join(' AND ') : ''} ORDER BY seq DESC LIMIT ${limit}`, ...args);
    return rows.map(r => ({ ...r, subject_refs: safeJson(r.subject_refs) }));
  }
  // The latest hash only ('genesis' before the first record): no seq, count, time or field, so publishing it says
  // nothing about the tenant's records.
  head() {
    const last = this.exec('SELECT hash FROM write_record ORDER BY seq DESC LIMIT 1')[0];
    return { hash: last ? last.hash : GENESIS };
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
    if (/^PRAGMA table_info/i.test(s)) return LEDGER_FIELDS.map(name => ({ name }));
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
    if (/^SELECT COUNT\(\*\) AS n FROM write_record WHERE idempotency_key >= \? AND idempotency_key < \?/i.test(s)) {
      return [{ n: rows.filter(r => r.idempotency_key != null && r.idempotency_key >= args[0] && r.idempotency_key < args[1]).length }];
    }
    if (/^SELECT seq FROM write_record WHERE idempotency_key = \?/i.test(s)) return rows.filter(r => r.idempotency_key === args[0]).slice(0, 1).map(r => ({ seq: r.seq }));
    if (/^SELECT \* FROM write_record ORDER BY seq$/i.test(s)) return rows.map(r => ({ ...r }));
    if (/^SELECT \* FROM write_record/i.test(s)) {
      let out = rows.slice();
      let i = 0;
      if (/actor_person_id = \?/.test(s)) { const v = args[i++]; out = out.filter(r => r.actor_person_id === v); }
      if (/subject_refs LIKE \?/.test(s)) { const v = args[i++].slice(1, -1).replace(/\\(.)/g, '$1'); out = out.filter(r => String(r.subject_refs).includes(v)); }
      if (/recorded_at >= \?/.test(s)) { const v = args[i++]; out = out.filter(r => r.recorded_at >= v); }
      if (/workday_event_ref = \?/.test(s)) { const v = args[i++]; out = out.filter(r => r.workday_event_ref === v); }
      if (/idempotency_key = \?/.test(s)) { const v = args[i++]; out = out.filter(r => r.idempotency_key === v); }
      if (/event_type = \?/.test(s)) { const v = args[i++]; out = out.filter(r => r.event_type === v); }
      if (/outcome = \?/.test(s)) { const v = args[i++]; out = out.filter(r => r.outcome === v); }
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
        appendMany: async (r, o) => { if (unavailable) throw new Error('ledger unavailable'); return core.appendMany(r, o); },
        verify: async () => core.verify(),
        head: async () => { if (unavailable) throw new Error('ledger unavailable'); return core.head(); },
      };
    },
    _core: (id) => stores.get(id),
  };
}

// ---------------------------------------------------------------- the head, for the anchor (SEC-007)
// GET /api/ledger-head on the Worker. Only the audit-anchor workflow on main may read it: the caller sends that
// workflow's GitHub Actions OIDC token (audience ANCHOR_AUDIENCE), checked by verify (worker/index.js passes
// verifyGithubOidc with ANCHOR_WORKFLOW). No secret: nothing the app holds can mint that token, and the answer is the
// head hash alone. Transport-agnostic, like handleEvalModel.
export const ANCHOR_AUDIENCE = 'tenant-atlas-audit-anchor';
export const ANCHOR_WORKFLOW = '.github/workflows/audit-anchor.yml';
export async function handleLedgerHead({ method, headers = {} }, { ledger, tenant } = {}, verify) {
  const reply = (status, body, log) => ({ status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: JSON.stringify(body), log: { ledger_head: log } });
  if (method !== 'GET') return reply(405, { error: 'method_not_allowed' }, 'method');
  const m = /^Bearer\s+(\S+)$/.exec(headers.authorization || headers.Authorization || '');
  if (!m) return reply(401, { error: 'unauthorized' }, 'no_token');
  try { await verify(m[1]); } catch { return reply(401, { error: 'unauthorized' }, 'refused'); }
  if (!ledger || !tenant) return reply(501, { error: 'not_configured' }, 'off');
  const { hash } = await ledger.get(ledger.idFromName('tenant:' + tenant)).head();
  return reply(200, { ok: true, head: hash }, 'ok');
}

// ---------------------------------------------------------------- Tenant Build runs (TB-014)
// POST /api/tb-ledger on the Worker. Tenant Build (tenantbuild/, run by .github/workflows/tenant-build.yml on main)
// keeps its own hash-chained ledger for each run; this appends that run's write records to the tenant's write ledger,
// so one store holds every write to a tenant, whether a person made it through the live endpoint or Tenant Build made
// it with the integration system user. Only that workflow on main may call it (its GitHub OIDC token, audience
// TB_LEDGER_AUDIENCE; no secret). The body is the run ledger's lines; this maps them, keeps only known fields, and never
// takes a field value from the tenant (the run ledger holds keys, hashes and outcomes only). Each record's
// idempotency_key is built from the token's own run_id and run_attempt, so a job can record only its own run, a repost
// is skipped, and a re-run attempt's real writes are kept. A run attempt stores at most TB_LEDGER_RUN_MAX records.
export const TB_LEDGER_AUDIENCE = 'tenant-atlas-tb-ledger';
export const TB_LEDGER_WORKFLOW = '.github/workflows/tenant-build.yml';
export const TB_LEDGER_MAX = 200;          // lines per post
export const TB_LEDGER_RUN_MAX = 5000;     // lines per run attempt in all, so a looping job can't flood the ledger
export const TB_ACTOR_SERVICE = 'tenant-build (integration system user)';
// What verifyGithubOidc does not check for this caller: the job's own workflow file (a reusable workflow can't stand in)
// the event (tenant-build.yml runs only as workflow_run; a re-run keeps that) and the job's environment.
export function tbClaimsOk(c, repository = 'ppearson83-hash/workday-data-map') {
  if (c?.job_workflow_ref !== `${repository}/${TB_LEDGER_WORKFLOW}@refs/heads/main`) throw new Error('job_workflow');
  if (c?.event_name !== 'workflow_run') throw new Error('event');
  // the job that holds the write credentials: tenant-build.yml's only job names this environment
  if (c?.environment !== 'tenant-write') throw new Error('environment');
  return c;
}
const TB_EVENTS = { sending: 'tenant_write.sending', sent: 'tenant_write.sent', failed: 'tenant_write.failed',
  verified: 'tenant_write.verified', verify_failed: 'tenant_write.verify_failed', awaiting_process: 'tenant_write.awaiting_process' };
const REF = /^[A-Za-z0-9_-]{1,100}$/, FIELD = /^[A-Za-z0-9_]{1,60}$/;
// The write operations Tenant Build may send (tenantbuild/ops.json; a test keeps the two lists equal).
export const TB_OPERATIONS = ["Human_Resources.Put_Location", "Human_Resources.Put_Job_Family", "Human_Resources.Put_Job_Family_Group", "Human_Resources.Add_Update_Organization", "Human_Resources.Submit_Job_Profile"];
export function tenantFingerprint(tenant) { return createHash('sha256').update(String(tenant)).digest('hex').slice(0, 12); }

// One run-ledger line -> a write record, or null when the line is not one Tenant Build writes.
export function tbRecord(line, { tenant, runId, attempt = '1', tiers = {}, owner = null }) {
  const ev = TB_EVENTS[line?.event];
  if (!ev || !TB_OPERATIONS.includes(line.operation)) return null;
  if (typeof line.key !== 'string' || !REF.test(line.key) || !/^[0-9a-f]{64}$/.test(String(line.hash))) return null;
  const op = line.operation.split('.')[1];
  const object = op.replace(/^(Put|Submit|Add_Update|Create)_/, '');
  let outcome = null;
  // an HTTP status or a fault code only: free text from a Workday fault never reaches the ledger
  if (line.event === 'sent' || line.event === 'failed') outcome = /^[A-Za-z0-9_.:-]{1,20}$/.test(String(line.outcome ?? '')) ? String(line.outcome) : 'unrecognised';
  if (line.event === 'verify_failed') outcome = 'mismatched: ' + (Array.isArray(line.mismatched) ? line.mismatched.filter(f => FIELD.test(f)).join(',') : '');
  if (line.event === 'verified') outcome = 'ok';
  if (line.event === 'awaiting_process') outcome = 'awaiting_process';
  if (line.event === 'sending') outcome = /^(create|update)$/.test(line.action) ? line.action : 'sending';
  return {
    recorded_at: /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(line.recorded_at) ? line.recorded_at : null,
    event_type: ev, actor_person_id: 'unknown', actor_service: owner ? `${TB_ACTOR_SERVICE}, owner ${owner}` : TB_ACTOR_SERVICE, via_agent: null, tenant, tool: 'tenant_build',
    operation: line.operation, tier: tiers[line.operation] ?? (/^(rule_completed|draft_only)$/.test(line.tier) ? line.tier : null), method: 'soap', target: null,
    subject_refs: [`${object} ${line.key}`], outcome,
    request_sha256: /^[0-9a-f]{64}$/.test(String(line.request_sha256)) ? line.request_sha256 : null,
    idempotency_key: `tb:${runId}:${attempt}:${line.hash.slice(0, 16)}`, session: `tenant-build run ${runId} attempt ${attempt}`,
    op_id: null, reason: typeof line.rule === 'string' && /^R-[A-Z0-9-]{1,30}$/.test(line.rule) ? `rule ${line.rule}` : null,
    workday_event_ref: typeof line.workday_ref === 'string' && /^[0-9a-f]{32}$/.test(line.workday_ref) ? line.workday_ref : null,
  };
}

export async function handleTbLedger({ method, headers = {}, body }, { ledger, tenant, tiers, owner } = {}, verify) {
  const reply = (status, b, log) => ({ status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }, body: JSON.stringify(b), log: { tb_ledger: log } });
  if (method !== 'POST') return reply(405, { error: 'method_not_allowed' }, 'method');
  const m = /^Bearer\s+(\S+)$/.exec(headers.authorization || headers.Authorization || '');
  if (!m) return reply(401, { error: 'unauthorized' }, 'no_token');
  let claims;
  try { claims = await verify(m[1]); } catch { return reply(401, { error: 'unauthorized' }, 'refused'); }
  const runId = String(claims?.run_id ?? ''), attempt = String(claims?.run_attempt ?? '');
  if (!/^\d{1,20}$/.test(runId) || !/^\d{1,4}$/.test(attempt)) return reply(401, { error: 'unauthorized' }, 'no_run_id');
  if (!ledger || !tenant) return reply(501, { error: 'not_configured' }, 'off');
  if (String(body || '').length > 200_000) return reply(413, { error: 'body_too_large' }, 'too_large');
  let req;
  try { req = JSON.parse(body || ''); } catch { return reply(400, { error: 'bad_json' }, 'bad_json'); }
  if (!req || !Array.isArray(req.lines)) return reply(400, { error: 'lines_missing' }, 'bad_body');
  if (req.lines.length > TB_LEDGER_MAX) return reply(413, { error: `at most ${TB_LEDGER_MAX} lines per post` }, 'too_many');
  if (req.tenant !== tenantFingerprint(tenant)) return reply(409, { error: 'tenant_mismatch' }, 'tenant');
  const recs = req.lines.map(l => tbRecord(l, { tenant, runId, attempt, tiers, owner })).filter(Boolean);
  const out = await ledger.get(ledger.idFromName('tenant:' + tenant)).appendMany(recs, { prefix: `tb:${runId}:${attempt}:`, cap: TB_LEDGER_RUN_MAX });
  if (out.capped) return reply(413, { error: `at most ${TB_LEDGER_RUN_MAX} lines per run`, appended: out.appended, skipped: out.skipped }, 'run_cap');
  return reply(200, { ok: true, appended: out.appended, skipped: out.skipped, ignored: req.lines.length - recs.length }, 'ok');
}

// ---------------------------------------------------------------- event_log shape (AI-025)
// A ledger record as a row of the core event_log (blueprint/core/migrations/0005): same column names and types, so
// records load into a core database with a plain INSERT. The account pseudonym becomes a stable uuid
// (personUuid); the loader adds one person row per uuid, which stays pseudonymous until someone with the audit key
// matches it to a Workday ID. A record whose person wasn't known yet carries actor_service instead. Loading these with
// their own recorded_at is a load (FIN-023): run it as a core_loader login inside core_open_load_batch.
export const EVENT_LOG_COLUMNS = ['event_type', 'subject_type', 'subject_id', 'effective_date', 'recorded_at', 'payload', 'previous',
  'reason_code', 'actor_person_id', 'actor_service', 'via_agent', 'rationale', 'bp_instance_id', 'parent_event_id', 'corrects_event_id', 'rescinds_event_id',
  'load_batch_id', 'idempotency_key', 'rule_id', 'rule_version', 'agent_run_id'];
export function personUuid(pseudo) {
  const h = createHash('sha256').update('ledger-person:' + pseudo).digest('hex');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-5${h.slice(13, 16)}-${(8 | (parseInt(h[16], 16) & 3)).toString(16)}${h.slice(17, 20)}-${h.slice(20, 32)}`;
}
export function toEventLog(r) {
  const known = /^wdp_[0-9a-f]{24}$/.test(String(r.actor_person_id));
  const refs = Array.isArray(r.subject_refs) ? r.subject_refs : safeJson(r.subject_refs);
  return {
    event_type: r.event_type, subject_type: 'tenant_write', subject_id: null,
    effective_date: String(r.recorded_at).slice(0, 10), recorded_at: r.recorded_at,
    payload: { tenant: r.tenant, tool: r.tool, op_id: r.op_id ?? null, operation: r.operation, tier: r.tier, method: r.method, target: r.target,
      subject_refs: refs, outcome: r.outcome, workday_event_ref: r.workday_event_ref ?? null, request_sha256: r.request_sha256,
      idempotency_key: r.idempotency_key, session: r.session, actor_pseudonym: known ? r.actor_person_id : null, ledger_seq: r.seq ?? null, ledger_hash: r.hash ?? null },
    previous: null,
    reason_code: String(r.outcome || '').split(':')[0] || null,
    actor_person_id: known ? personUuid(r.actor_person_id) : null,
    actor_service: known ? null : 'live-mcp (person not identified)',
    via_agent: r.via_agent ?? null, rationale: r.reason ?? null,
    bp_instance_id: null, parent_event_id: null, corrects_event_id: null, rescinds_event_id: null,
    // FIN-023 (core 0013): set by the database from the open load batch. Rows that keep their own recorded_at must
    // be inserted by a core_loader login after core_open_load_batch(run_by, source).
    load_batch_id: null,
    // AI-028 (core 0017). The ledger's own idempotency key stays in the payload: a retried write has the same key and
    // its own record, and the core column allows one event per key and actor.
    idempotency_key: null, rule_id: null, rule_version: null, agent_run_id: null,
  };
}
