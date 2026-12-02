// Session registry (SEC-026): one row per sign-in on the live endpoint, so one session can be ended on its own.
//
// The store is a Cloudflare Durable Object with its own storage (worker/index.js, binding LIVE_SESSIONS), one object
// per tenant. It is strongly consistent: a session ended here is refused by the very next request, on any isolate.
// mcp/live.js asks it on every /live/mcp request and every refresh, and refuses when the session is unknown, ended or
// past its end, or when the store can't be reached.
//
// What a row holds: sid (random session id, also the `session` of write ledger records), actor (the pseudonym of the
// signed-in Workday account, mcp/ledger.js, or 'unknown'), agent (the MCP client's name), scope, created_at,
// expires_at, revoked_at, revoked_by. Never a token, a name or anything from a Workday record.
//
// The core runs over a small key-value interface (get, put, delete, list by prefix in key order or reversed), which Durable Object
// storage has and a Map can stand in for:
//   s:<sid>                 the row
//   a:<actor>:<sid>         index: sessions of one account
//   x:<expires_at>:<sid>    index: oldest end first, for clearing rows a day after their end
//   c:<created_at>:<sid>    index: by start, so the owner's list of every session is the newest ones

const SID = /^[A-Za-z0-9_-]{16,64}$/;
const ACTOR = /^wdp_[0-9a-f]{24}$|^unknown$/;
const KEEP_AFTER_END = 86400; // seconds a row stays after the session's end, so "ended" is still visible for a day
const pad = (n) => String(Math.floor(n)).padStart(12, '0');

export class SessionCore {
  constructor(store) { this.s = store; }

  async open(r, now = Math.floor(Date.now() / 1000)) {
    const row = { sid: String(r.sid || ''), actor: String(r.actor || 'unknown'), agent: String(r.agent || 'MCP client').slice(0, 80),
      scope: r.scope === 'tenant.read tenant.write' ? r.scope : 'tenant.read', created_at: Math.floor(r.created_at || now), expires_at: Math.floor(r.expires_at),
      revoked_at: null, revoked_by: null };
    if (!SID.test(row.sid)) throw new Error('sessions: bad session id');
    if (!ACTOR.test(row.actor)) throw new Error('sessions: actor must be a pseudonym');
    if (!(row.expires_at > now)) throw new Error('sessions: a session needs an end in the future');
    if (await this.s.get('s:' + row.sid)) throw new Error('sessions: session id already used');
    await this.#sweep(now);
    await this.s.put('s:' + row.sid, row);
    await this.s.put(`a:${row.actor}:${row.sid}`, 1);
    await this.s.put(`x:${pad(row.expires_at)}:${row.sid}`, row.actor);
    await this.s.put(`c:${pad(row.created_at)}:${row.sid}`, 1);
    return { sid: row.sid, expires_at: row.expires_at };
  }

  async get(sid) {
    if (!SID.test(String(sid))) return null;
    return (await this.s.get('s:' + sid)) || null;
  }

  // 'active', 'revoked', 'expired' or 'unknown'. Only 'active' lets a request through.
  async check(sid, now = Math.floor(Date.now() / 1000)) {
    const row = await this.get(sid);
    if (!row) return { state: 'unknown' };
    if (row.revoked_at) return { state: 'revoked' };
    if (!(row.expires_at > now)) return { state: 'expired' };
    return { state: 'active', scope: row.scope, expires_at: row.expires_at };
  }

  // Ends one session. Ending it again changes nothing (the first time and name stand). Returns the row, or null.
  async revoke(sid, by, now = Math.floor(Date.now() / 1000)) {
    const row = await this.get(sid);
    if (!row) return null;
    if (!row.revoked_at) { row.revoked_at = now; row.revoked_by = String(by || 'unknown').slice(0, 40); await this.s.put('s:' + row.sid, row); }
    return row;
  }

  // Sessions of one account (actor), or of every account when actor is left out; newest first, at most 200.
  async list({ actor, limit } = {}, now = Math.floor(Date.now() / 1000)) {
    const max = Math.max(1, Math.min(200, Number(limit) || 50));
    // One account: all of its sessions (a person has few). Every account: the newest `max` by start time.
    const keys = actor ? [...(await this.s.list({ prefix: `a:${actor}:`, limit: 200 })).keys()].map(k => k.slice(`a:${actor}:`.length))
      : [...(await this.s.list({ prefix: 'c:', reverse: true, limit: max })).keys()].map(k => k.replace(/^c:\d+:/, ''));
    const rows = [];
    for (const sid of keys) {
      const row = await this.s.get('s:' + sid);
      if (row) rows.push({ ...row, state: row.revoked_at ? 'revoked' : row.expires_at > now ? 'active' : 'expired' });
    }
    return rows.sort((a, b) => b.created_at - a.created_at).slice(0, max);
  }

  // Clear up to 20 rows whose session ended more than a day ago (bounded work per sign-in).
  async #sweep(now) {
    for (const [k, actor] of await this.s.list({ prefix: 'x:', limit: 20 })) {
      const [, exp, sid] = k.match(/^x:(\d+):(.*)$/) || [];
      if (!sid || Number(exp) + KEEP_AFTER_END > now) break; // key order is end order: the rest are newer
      const row = await this.s.get('s:' + sid);
      if (row) await this.s.delete(`c:${pad(row.created_at)}:${sid}`);
      await this.s.delete('s:' + sid); await this.s.delete(`a:${actor}:${sid}`); await this.s.delete(k);
    }
  }
}

// A Map behind the same interface, for tests and local runs (never used on the Worker).
export function memoryStore() {
  const m = new Map();
  return {
    get: async (k) => { const v = m.get(k); return v === undefined ? undefined : structuredClone(v); },
    put: async (k, v) => { m.set(k, structuredClone(v)); },
    delete: async (k) => m.delete(k),
    list: async ({ prefix = '', limit = 1000, reverse = false } = {}) => { const ks = [...m.keys()].filter(k => k.startsWith(prefix)).sort(); if (reverse) ks.reverse(); return new Map(ks.slice(0, limit).map(k => [k, structuredClone(m.get(k))])); },
    _keys: () => [...m.keys()],
  };
}

// A namespace object shaped like the Durable Object binding (idFromName / get -> stub). Tests use it; a broken one
// (unavailable: true) shows that requests are refused when the store can't be reached.
export function memorySessionNamespace({ unavailable = false } = {}) {
  const cores = new Map();
  const ns = {
    unavailable,
    idFromName: (n) => n,
    get: (id) => {
      if (!cores.has(id)) cores.set(id, new SessionCore(memoryStore()));
      const core = cores.get(id);
      const guard = (f) => async (...a) => { if (ns.unavailable) throw new Error('session store unavailable'); return f(...a); };
      return { open: guard((r, now) => core.open(r, now)), get: guard((sid) => core.get(sid)), check: guard((sid, now) => core.check(sid, now)),
        revoke: guard((sid, by, now) => core.revoke(sid, by, now)), list: guard((f, now) => core.list(f, now)) };
    },
  };
  return ns;
}
