// Business Central client (API v2.0 + automation API). Entra client-credentials token.
// Read-only by construction when `readOnly` is true: anything but GET throws before any request.
const SCOPE = 'https://api.businesscentral.dynamics.com/.default';
const API = 'https://api.businesscentral.dynamics.com/v2.0';
const esc = s => String(s).replace(/'/g, "''");
const sleep = ms => new Promise(r => setTimeout(r, ms));

export function bcConfig(env = process.env) {
  const c = {
    tenant: env.BC_TENANT_ID, clientId: env.BC_CLIENT_ID, clientSecret: env.BC_CLIENT_SECRET,
    environment: env.BC_ENVIRONMENT, company: env.BC_COMPANY_NAME,
    allowed: (env.MIGRATE_ALLOWED_ENVIRONMENTS || '').split(',').map(s => s.trim()).filter(Boolean),
    writeEnabled: ['1', 'true'].includes(String(env.MIGRATE_WRITE_ENABLED)),
  };
  const missing = ['tenant', 'clientId', 'clientSecret', 'environment'].filter(k => !c[k]);
  if (missing.length) throw new Error(`Business Central is not configured (missing ${missing.join(', ')})`);
  return c;
}

export class BcClient {
  constructor(cfg, { fetch: f = globalThis.fetch, readOnly = true, sleep: s = sleep, maxRetries = 5 } = {}) {
    this.cfg = cfg; this.fetch = f; this.readOnly = readOnly; this.sleep = s; this.maxRetries = maxRetries;
    this.requests = 0; this.writes = 0; this.token = null; this.companyId = cfg.companyId || null;
  }
  assertWritable(method) {
    if (method === 'GET') return;
    if (this.readOnly) throw new Error(`read-only Business Central client refused ${method}`);
    // MIGRATION RULE MIG-03 (migrate/PLAYBOOK.md)
    if (!this.cfg.writeEnabled) throw new Error('writes are disabled (MIGRATE_WRITE_ENABLED is not 1 or true)');
    if (!this.cfg.allowed.includes(this.cfg.environment)) throw new Error(`environment "${this.cfg.environment}" is not on MIGRATE_ALLOWED_ENVIRONMENTS`);
  }
  async auth() {
    if (this.token && this.token.exp > Date.now() + 60_000) return this.token.value;
    const res = await this.fetch(`https://login.microsoftonline.com/${this.cfg.tenant}/oauth2/v2.0/token`, {
      method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ grant_type: 'client_credentials', client_id: this.cfg.clientId, client_secret: this.cfg.clientSecret, scope: SCOPE }),
    });
    const j = await res.json().catch(() => ({}));
    if (!res.ok || !j.access_token) throw new Error(`Entra token request failed (${res.status} ${j.error || ''})`);
    this.token = { value: j.access_token, exp: Date.now() + (j.expires_in || 3600) * 1000 };
    return this.token.value;
  }
  // Non-secret claims of the current token, for diagnosing a rejected sign-in (which app, which API, which roles).
  claims() {
    try { const c = JSON.parse(Buffer.from(this.token.value.split('.')[1], 'base64url').toString()); return { aud: c.aud, appid: c.appid || c.azp, tid: c.tid, roles: c.roles || [] }; }
    catch { return null; }
  }
  base(api = 'v2.0') { return `${API}/${this.cfg.tenant}/${encodeURIComponent(this.cfg.environment)}/api/${api}`; }
  async request(method, url, { body, headers = {}, raw = false } = {}) {
    this.assertWritable(method);
    for (let attempt = 0; ; attempt++) {
      const token = await this.auth();
      this.requests++;
      const res = await this.fetch(url, {
        method,
        headers: { Authorization: `Bearer ${token}`, Accept: 'application/json', ...(body !== undefined && !raw ? { 'Content-Type': 'application/json' } : {}), ...headers },
        body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
      });
      // MIGRATION RULE MIG-07 (migrate/PLAYBOOK.md)
      // A write that timed out at the gateway may still have been committed, so only GETs retry on 503/504.
      if ((res.status === 429 || (method === 'GET' && (res.status === 503 || res.status === 504))) && attempt < this.maxRetries) {
        const ra = Number(res.headers?.get?.('retry-after'));
        await this.sleep(Number.isFinite(ra) && ra > 0 ? ra * 1000 : Math.min(30_000, 1000 * 2 ** attempt));
        continue;
      }
      if (method !== 'GET') this.writes++;
      if (res.status === 204) return null;
      const text = await res.text();
      let json; try { json = text ? JSON.parse(text) : null; } catch { json = null; }
      if (!res.ok) {
        const e = new Error(`BC ${method} ${res.status}: ${json?.error?.message || text.slice(0, 300)}`);
        e.status = res.status; e.bcCode = json?.error?.code; throw e;
      }
      return json;
    }
  }
  async companies() { return (await this.request('GET', `${this.base()}/companies`)).value; }
  async useCompany(name = this.cfg.company) {
    const list = await this.companies();
    const hit = list.find(c => c.name === name || c.displayName === name);
    if (!hit) throw new Error(`company "${name}" not found in environment ${this.cfg.environment}`);
    this.companyId = hit.id; return hit;
  }
  co(api) { if (!this.companyId) throw new Error('no company selected'); return `${this.base(api)}/companies(${this.companyId})`; }
  // GET every page of a collection.
  async list(resource, { filter, select, expand, top, api } = {}) {
    const q = new URLSearchParams();
    if (filter) q.set('$filter', filter); if (select) q.set('$select', select); if (expand) q.set('$expand', expand); if (top) q.set('$top', String(top));
    let url = `${this.co(api)}/${resource}${[...q].length ? '?' + q : ''}`;
    const out = [];
    while (url) {
      const page = await this.request('GET', url);
      out.push(...(page.value || []));
      if (top && out.length >= top) break;
      url = page['@odata.nextLink'] || null;
    }
    return out;
  }
  findByKey(resource, keyField, key, opts) { return this.list(resource, { ...opts, filter: `${keyField} eq '${esc(key)}'` }).then(v => v[0] || null); }
  create(resource, payload, { api } = {}) { return this.request('POST', `${this.co(api)}/${resource}`, { body: payload }); }
  update(resource, id, etag, payload, { api } = {}) { return this.request('PATCH', `${this.co(api)}/${resource}(${id})`, { body: payload, headers: { 'If-Match': etag || '*' } }); }
  remove(resource, id, { api } = {}) { return this.request('DELETE', `${this.co(api)}/${resource}(${id})`); }
  // Many writes in few round trips (OData JSON batch, 100 operations each). ops: [{ method, path, body }] with
  // path relative to the company. Returns each response body in order. Stops at the first failure; a throttled
  // operation is retried from where the batch stopped, so nothing is sent twice.
  async batch(ops, { api, size = 100 } = {}) {
    const out = [], prefix = this.co(api).slice(this.base(api).length + 1);
    for (let start = 0, attempt = 0; start < ops.length;) {
      const chunk = ops.slice(start, start + size);
      for (const o of chunk) this.assertWritable(o.method);
      const res = await this.request('POST', `${this.base(api)}/$batch`, { body: { requests: chunk.map((o, i) => ({ id: String(i), method: o.method, url: `${prefix}/${o.path}`, headers: { 'Content-Type': 'application/json', ...(o.method === 'POST' ? {} : { 'If-Match': '*' }) }, ...(o.body === undefined ? {} : { body: o.body }) })) } });
      const byId = new Map((res?.responses || []).map(r => [r.id, r]));
      let done = 0;
      for (; done < chunk.length; done++) {
        const r = byId.get(String(done));
        if (!r || r.status >= 400) break;
        out.push(r.body ?? null);
      }
      this.writes += Math.max(0, done - 1);
      if (done < chunk.length) {
        const r = byId.get(String(done));
        // Resume after a throttled operation only if the server really stopped there; otherwise a resend would duplicate.
        const laterDone = chunk.some((_o, i) => i > done && byId.get(String(i))?.status < 400);
        if (r && r.status === 429 && !laterDone && attempt < this.maxRetries) { await this.sleep(Math.min(30_000, 1000 * 2 ** attempt)); attempt++; start += done; continue; }
        const e = new Error(`BC batch ${chunk[done].method} ${chunk[done].path.replace(/\([^)]*\)/g, '()')} ${r ? r.status : 'no response'}: ${r?.body?.error?.message || ''}`.slice(0, 400));
        e.status = r?.status; throw e;
      }
      start += chunk.length; attempt = 0;
    }
    return out;
  }
  action(resource, id, name, { api, body } = {}) { return this.request('POST', `${this.co(api)}/${resource}(${id})/Microsoft.NAV.${name}`, { body }); }
}
export const odataString = esc;
