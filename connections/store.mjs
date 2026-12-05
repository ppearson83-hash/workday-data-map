// The tenant connection registry (CONN-001): one row per Workday tenant this deployment can connect to, in a SQLite
// Durable Object (TenantConnections in worker/index.js, binding TENANT_CONNECTIONS, one object named 'registry').
// A row holds the tenant's hosts and name, how it signs in, a status, and its secrets as ONE sealed blob
// (connections/seal.mjs); the Durable Object never sees a secret in clear. list() leaves the blob out. A short change
// history (who did what, when; never a value) is kept beside it, newest 200 rows.
// use: what a credential may be used for (backlog/decisions/CONN-001-connection-credentials.md). 'interactive' = only
// for the person who signed in, while they use this site; never a source of tokens for jobs. 'unattended' = a named
// service account with a recorded owner and grant, which the main-only tenant-write jobs may use (CONN-002).
export const METHODS = Object.freeze({
  oauth_code: { label: 'Authorise (Workday sign-in)', secrets: ['client_secret'], needs: ['client_id'], use: 'interactive' },
  refresh_token: { label: 'API Client for Integrations and refresh token', secrets: ['client_secret', 'refresh_token'], needs: ['client_id', 'owner_of_record', 'grant'], use: 'unattended' },
  isu_password: { label: 'Direct login (Integration System User)', secrets: ['password'], needs: ['username', 'owner_of_record', 'grant'], use: 'unattended' },
});
export const KINDS = Object.freeze(['demo', 'sandbox', 'implementation', 'test', 'production']);
export const STATUSES = Object.freeze(['needs_credentials', 'needs_authorise', 'untested', 'ready', 'failing']);
const COLS = ['id', 'label', 'env_kind', 'ui_host', 'services_host', 'tenant', 'method', 'settings', 'status', 'last_test_at',
  'last_test_note', 'person_check', 'is_default', 'created_at', 'updated_at', 'updated_by'];
// person_check (refresh-token connections only): what the last test found about whose token it is. 'person' (workers/me
// answered: a worker's token) is sticky until the secrets change; 'not_worker' (403/404); 'inconclusive' (network,
// 5xx, 429). Written only by tests (recordTest, markPerson) and cleared only by a save that changes the secrets, so
// a save and a test racing cannot drop or forge it. See connections/eligibility.mjs.
const HISTORY_KEEP = 200;

export class ConnectionsCore {
  /** `sql(query, ...args)` returns an array of row objects (Durable Object: sql.exec(...).toArray()). */
  constructor(sql) {
    this.sql = sql;
    sql(`CREATE TABLE IF NOT EXISTS connections (id TEXT PRIMARY KEY, label TEXT NOT NULL, env_kind TEXT NOT NULL,
      ui_host TEXT NOT NULL, services_host TEXT NOT NULL, tenant TEXT NOT NULL, method TEXT NOT NULL, creds TEXT,
      settings TEXT, status TEXT NOT NULL, last_test_at TEXT, last_test_note TEXT, is_default INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT, person_check TEXT)`);
    if (!sql('PRAGMA table_info(connections)').some((c) => c.name === 'person_check')) sql('ALTER TABLE connections ADD COLUMN person_check TEXT');
    // L1: keyed hashes of refresh tokens a test found to be a person's (connections/seal.mjs personTokenHash). The mark
    // follows the token, not the row: pasting the same token again, into any connection, marks it again at once.
    sql('CREATE TABLE IF NOT EXISTS person_tokens (h TEXT PRIMARY KEY, at TEXT NOT NULL, conn TEXT NOT NULL)');
    // CONN-002: one row per Actions run attempt that used (or was refused by) the read broker, shown on the page.
    sql(`CREATE TABLE IF NOT EXISTS broker_runs (run TEXT NOT NULL, attempt INTEGER NOT NULL, conn TEXT NOT NULL, workflow TEXT NOT NULL,
      sha TEXT, tenant TEXT, first_at TEXT NOT NULL, last_at TEXT NOT NULL, calls INTEGER NOT NULL DEFAULT 0, rows INTEGER NOT NULL DEFAULT 0,
      refusals INTEGER NOT NULL DEFAULT 0, last_refusal TEXT, PRIMARY KEY (run, attempt))`);
    // Step 2: bytes passed through per run attempt (the per-run byte cap). Added to a table created before it.
    if (!sql('PRAGMA table_info(broker_runs)').some((c) => c.name === 'bytes')) sql('ALTER TABLE broker_runs ADD COLUMN bytes INTEGER NOT NULL DEFAULT 0');
    // One-time use of an Authorise sign-in state (hash only), kept until the state would have expired anyway.
    sql('CREATE TABLE IF NOT EXISTS used_states (h TEXT PRIMARY KEY, exp INTEGER NOT NULL)');
    sql(`CREATE TABLE IF NOT EXISTS history (seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, conn TEXT NOT NULL,
      action TEXT NOT NULL, by TEXT, note TEXT)`);
  }
  now() { return new Date().toISOString(); }
  log(conn, action, by, note = null) {
    this.sql('INSERT INTO history (at, conn, action, by, note) VALUES (?, ?, ?, ?, ?)', this.now(), conn, action, by ?? null, note);
    this.sql('DELETE FROM history WHERE seq <= (SELECT MAX(seq) FROM history) - ?', HISTORY_KEEP);
  }
  /** Every connection, without the sealed secrets. */
  list() { return this.sql(`SELECT ${COLS.join(', ')}, creds IS NOT NULL AS has_creds FROM connections ORDER BY label, id`).map(clean); }
  /** One connection WITH its sealed blob (the Worker opens it; nothing else should ask for it). */
  get(id) { const r = this.sql('SELECT * FROM connections WHERE id = ?', id)[0]; return r ? { ...clean(r), creds: r.creds ?? null } : null; }
  /** Insert or update the plain fields. `creds` undefined keeps the stored blob; null clears it. */
  /** `row.expect` (optional): store only if the row still holds that sealed blob (compare-and-swap); else returns null. */
  upsert(row, by) {
    const t = this.now(), old = this.get(row.id);
    if (old && row.expect !== undefined && old.creds !== row.expect) return null;
    const creds = row.creds === undefined ? old?.creds ?? null : row.creds;
    if (old) {
      this.sql(`UPDATE connections SET label = ?, env_kind = ?, ui_host = ?, services_host = ?, tenant = ?, method = ?, creds = ?,
        settings = ?, status = ?, updated_at = ?, updated_by = ? WHERE id = ?`, row.label, row.env_kind, row.ui_host, row.services_host,
        row.tenant, row.method, creds, row.settings ?? null, row.status, t, by ?? null, row.id);
      if (row.reset_checks) this.sql('UPDATE connections SET person_check = NULL WHERE id = ?', row.id);
    } else {
      const first = this.sql('SELECT COUNT(*) AS n FROM connections')[0].n === 0;
      this.sql(`INSERT INTO connections (id, label, env_kind, ui_host, services_host, tenant, method, creds, settings, status, is_default,
        created_at, updated_at, updated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`, row.id, row.label, row.env_kind,
        row.ui_host, row.services_host, row.tenant, row.method, creds, row.settings ?? null, row.status, first ? 1 : 0, t, t, by ?? null);
    }
    this.log(row.id, old ? 'updated' : 'added', by, row.note ?? null);
    return clean(this.sql(`SELECT ${COLS.join(', ')}, creds IS NOT NULL AS has_creds FROM connections WHERE id = ?`, row.id)[0]);
  }
  /**
   * Replace the sealed blob only if the row still has the binding the blob was sealed for (no race with an edit) and,
   * when `expect` is given, still holds that exact blob (compare-and-swap: two refreshes racing cannot both store).
   */
  setCreds(id, binding, creds, status, by, action = 'credentials_set', expect = undefined) {
    const r = this.get(id);
    if (!r || ['method', 'tenant', 'ui_host', 'services_host'].some((k) => r[k] !== binding[k])) return false;
    if (expect !== undefined && r.creds !== expect) return false;
    this.sql('UPDATE connections SET creds = ?, status = ?, updated_at = ?, updated_by = ? WHERE id = ?', creds, status, this.now(), by ?? null, id);
    this.log(id, action, by);
    return true;
  }
  /**
   * A test found the token is a person's: mark it, whatever else happens (only ever adds the mark), and remember the
   * token's keyed hashes (`hashes`) so the same token is marked again wherever it is pasted.
   */
  markPerson(id, by, hashes = [], action = 'person_detected') {
    const t = this.now();
    for (const h of hashes) if (typeof h === 'string' && /^pt_[A-Za-z0-9_-]{43}$/.test(h)) this.sql('INSERT OR IGNORE INTO person_tokens (h, at, conn) VALUES (?, ?, ?)', h, t, id);
    if (!this.get(id)) return false;
    this.sql("UPDATE connections SET person_check = 'person' WHERE id = ?", id);
    this.log(id, action, by);
    return true;
  }
  /** Whether any of these keyed token hashes was found to be a person's. */
  isPersonToken(hashes = []) {
    return hashes.some((h) => typeof h === 'string' && this.sql('SELECT 1 AS x FROM person_tokens WHERE h = ?', h).length > 0);
  }
  /**
   * Store a test result. `expect` (optional): only if the row still holds the blob the test used (a save in between
   * means the result is about other secrets, so it is dropped). `person` ('not_worker' | 'inconclusive' | null = not
   * checked) never replaces a 'person' mark.
   */
  recordTest(id, status, note, by, person = null, expect = undefined) {
    const r = this.get(id);
    if (!r || (expect !== undefined && r.creds !== expect)) return false;
    this.sql(`UPDATE connections SET status = ?, last_test_at = ?, last_test_note = ?,
      person_check = CASE WHEN person_check = 'person' THEN 'person' WHEN ? IS NULL THEN person_check ELSE ? END WHERE id = ?`,
      status, this.now(), String(note || '').slice(0, 300), person, person, id);
    this.log(id, status === 'ready' ? 'test_passed' : 'test_failed', by);
    return true;
  }
  setDefault(id, by) {
    if (!this.get(id)) return false;
    this.sql('UPDATE connections SET is_default = CASE WHEN id = ? THEN 1 ELSE 0 END', id);
    this.log(id, 'made_default', by);
    return true;
  }
  remove(id, by) {
    if (!this.get(id)) return false;
    this.sql('DELETE FROM connections WHERE id = ?', id);
    this.log(id, 'deleted', by);
    return true;
  }
  /** True the first time a state hash is claimed; false on any replay before `exp` (unix seconds). */
  claimState(h, exp) {
    const t = Math.floor(Date.now() / 1000);
    this.sql('DELETE FROM used_states WHERE exp < ?', t);
    if (this.sql('SELECT h FROM used_states WHERE h = ?', h).length) return false;
    this.sql('INSERT INTO used_states (h, exp) VALUES (?, ?)', h, exp);
    return true;
  }
  /** True while a hash is claimed and not yet expired (used for signed-out GitHub sessions). Does not claim. */
  isClaimed(h) { return this.sql('SELECT h FROM used_states WHERE h = ? AND exp >= ?', h, Math.floor(Date.now() / 1000)).length > 0; }
  /**
   * CONN-002: count one broker call for a run attempt, binding the run to one connection. A run (any attempt) stays
   * bound to the first connection it used; a call for another connection, or past the run's call cap, is refused and
   * counted as a refusal. Returns {ok: true} or {ok: false, code}.
   */
  brokerBegin(r, cap, byteCap = Infinity) {
    const t = this.now();
    const bound = this.sql('SELECT conn FROM broker_runs WHERE run = ? LIMIT 1', r.run)[0];
    const row = this.sql('SELECT calls, bytes FROM broker_runs WHERE run = ? AND attempt = ?', r.run, r.attempt)[0];
    if (!row) this.sql('INSERT INTO broker_runs (run, attempt, conn, workflow, sha, tenant, first_at, last_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
      r.run, r.attempt, bound ? bound.conn : r.conn, r.workflow, r.sha ?? null, r.tenant ?? null, t, t);
    const code = bound && bound.conn !== r.conn ? 'run_bound_to_other_connection' : (row?.calls || 0) >= cap ? 'run_call_cap' : (row?.bytes || 0) >= byteCap ? 'run_byte_cap' : null;
    if (code) { this.brokerRefuse(r, code); return { ok: false, code }; }
    this.sql('UPDATE broker_runs SET calls = calls + 1, last_at = ? WHERE run = ? AND attempt = ?', t, r.run, r.attempt);
    return { ok: true };
  }
  brokerEnd(run, attempt, rows, bytes = 0) {
    this.sql('UPDATE broker_runs SET rows = rows + ?, bytes = bytes + ?, last_at = ? WHERE run = ? AND attempt = ?', Math.max(0, Number(rows) || 0), Math.max(0, Number(bytes) || 0), this.now(), run, attempt);
  }
  /** A refused call: counted on the run's row (created if needed, under the connection it named). */
  brokerRefuse(r, code) {
    const t = this.now();
    this.sql(`INSERT INTO broker_runs (run, attempt, conn, workflow, sha, tenant, first_at, last_at, refusals, last_refusal) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
      ON CONFLICT (run, attempt) DO UPDATE SET refusals = refusals + 1, last_refusal = excluded.last_refusal, last_at = excluded.last_at`,
      r.run, r.attempt, r.conn || '-', r.workflow || '-', r.sha ?? null, r.tenant ?? null, t, t, String(code).slice(0, 60));
    this.sql('DELETE FROM broker_runs WHERE rowid NOT IN (SELECT rowid FROM broker_runs ORDER BY last_at DESC LIMIT 2000)');
  }
  /** The latest broker runs of one connection (or all), newest first. */
  brokerRuns(conn = null, limit = 50) {
    const n = Math.min(Math.max(1, limit), 200);
    return conn ? this.sql('SELECT * FROM broker_runs WHERE conn = ? ORDER BY last_at DESC LIMIT ?', conn, n) : this.sql('SELECT * FROM broker_runs ORDER BY last_at DESC LIMIT ?', n);
  }
  history(limit = 30) { return this.sql('SELECT at, conn, action, by, note FROM history ORDER BY seq DESC LIMIT ?', Math.min(Math.max(1, limit), HISTORY_KEEP)); }
}

function clean(r) {
  const o = {};
  for (const k of COLS) o[k] = r[k] ?? null;
  o.is_default = !!Number(r.is_default);
  if ('has_creds' in r) o.has_creds = !!Number(r.has_creds);
  return o;
}
