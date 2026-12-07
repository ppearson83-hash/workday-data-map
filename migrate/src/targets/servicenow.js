// INT-040: the prebuilt ServiceNow connector. Workers become users (the sys_user table) through the Table API, so
// service desk tickets, approvals and asset records can name the right person. It is the same five calls as every
// target (../adapter.js) and reads staged rows only. What it writes is data, in ../../config/targets/servicenow.json:
// the sys_user fields and the staged blueprint columns they come from.
//
// Workers are matched on employee_number (the Workday worker number), so a rerun of the same rows writes nothing and
// a changed row sends only the fields that changed, as one PATCH. A leaver is set active=false, never deleted. Users
// the instance already has without an employee number are never listed, matched or changed.
//
// Sign-in is the OAuth 2.0 client credentials grant of an inbound OAuth application (Washington DC release and later).
// The client is read-only unless the run has --apply and MIGRATE_WRITE_ENABLED is 1 or true, and the token and client
// secret only ever go to the instance host on SN_ALLOWED_HOSTS. Every call returns counts, codes and statuses, never
// record values.
import { readFileSync } from 'node:fs';
import { checkAdapter } from '../adapter.js';
import { planEntity, applyPlan, planHash } from '../plan.js';
import { loadRegister, scopeProblems } from '../peoplescope.js';
import { STAGER_READS } from '../stage.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
export const loadServiceNowPack = (path = new URL('../../config/targets/servicenow.json', import.meta.url)) => JSON.parse(readFileSync(path, 'utf8'));
const fail = (code, message) => Object.assign(new Error(message), { code });

// The sys_user fields the pack may write. Nothing else is ever read or written. The Table API returns every value as
// a string, so active is read back as a boolean for the planner to compare.
export const USER_FIELDS = ['employee_number', 'user_name', 'first_name', 'last_name', 'email', 'title', 'active'];
const TABLE = 'sys_user';
// The key filter is fixed text, never built from a value: only users with an employee number are ours.
const OURS = 'employee_numberISNOTEMPTY';

export function snConfig(env = process.env, pack = loadServiceNowPack()) {
  const c = {
    instanceUrl: String(env.SN_INSTANCE_URL || '').replace(/\/+$/, ''), clientId: env.SN_CLIENT_ID, clientSecret: env.SN_CLIENT_SECRET,
    allowedHosts: (env.SN_ALLOWED_HOSTS || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean),
    writeEnabled: ['1', 'true'].includes(String(env.MIGRATE_WRITE_ENABLED)),
    pageSize: Math.min(Math.max(Number(env.SN_PAGE_SIZE) || pack.page_size || 200, 1), 10_000),
  };
  const missing = [['instanceUrl', 'SN_INSTANCE_URL'], ['clientId', 'SN_CLIENT_ID'], ['clientSecret', 'SN_CLIENT_SECRET']].filter(([k]) => !c[k]).map(([, n]) => n);
  if (missing.length) throw fail('servicenow_not_configured', `ServiceNow is not configured (missing ${missing.join(', ')})`);
  let url;
  try { url = new URL(c.instanceUrl); } catch { throw fail('servicenow_not_configured', 'SN_INSTANCE_URL is not a URL'); }
  if (url.protocol !== 'https:') throw fail('servicenow_not_configured', 'SN_INSTANCE_URL must be an https URL');
  if (url.username || url.password || url.search || url.hash || (url.pathname && url.pathname !== '/')) throw fail('servicenow_not_configured', 'SN_INSTANCE_URL must be the instance root, like https://dev12345.service-now.com');
  if (!c.allowedHosts.includes(url.host.toLowerCase())) throw fail('instance_not_allowed', 'the SN_INSTANCE_URL host is not on SN_ALLOWED_HOSTS');
  c.instanceUrl = url.origin;
  return c;
}

// A sys_id is 32 hex characters. One from the instance goes into a URL path only when it is one.
export const plainSysId = id => typeof id === 'string' && /^[0-9a-f]{32}$/.test(id);
function userPath(id) {
  if (!plainSysId(id)) throw Object.assign(new Error('the instance returned a sys_id that is not 32 hex characters'), { code: 'bad_target_id', bcCode: 'bad_target_id' });
  return id;
}

export class ServiceNowClient {
  constructor(cfg, { fetch: f = globalThis.fetch, readOnly = true, sleep: s = sleep, maxRetries = 4, maxPages = 10_000 } = {}) {
    this.cfg = cfg; this.fetch = f; this.readOnly = readOnly; this.sleep = s; this.maxRetries = maxRetries; this.maxPages = maxPages;
    this.requests = 0; this.writes = 0; this.token = null;
  }
  host() { return new URL(this.cfg.instanceUrl).host.toLowerCase(); }
  // Checked before every call, sign-in and reads included: the secret and the token go nowhere that is not listed.
  assertAllowed(method) {
    if (!this.cfg.allowedHosts.includes(this.host())) throw fail('instance_not_allowed', 'this ServiceNow instance is not on SN_ALLOWED_HOSTS');
    if (method === 'GET') return;
    if (this.readOnly) throw fail('read_only', `read-only ServiceNow client refused ${method}`);
    if (!this.cfg.writeEnabled) throw fail('writes_disabled', 'writes are disabled (MIGRATE_WRITE_ENABLED is not 1 or true)');
  }
  async auth({ fresh = false } = {}) {
    if (this.token && !fresh) return this.token;
    this.assertAllowed('GET');
    const res = await this.fetch(`${this.cfg.instanceUrl}/oauth_token.do`, {
      method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json' },
      body: new URLSearchParams({ grant_type: 'client_credentials', client_id: this.cfg.clientId, client_secret: this.cfg.clientSecret }),
      // A redirect would resend the client secret to another host: refuse it.
      redirect: 'error',
    });
    if (res.status >= 300 && res.status < 400) throw Object.assign(new Error(`ServiceNow token request was redirected (${res.status})`), { status: res.status, code: 'servicenow_sign_in_failed' });
    const j = await res.json().catch(() => ({}));
    const err = typeof j.error === 'string' && /^[a-z_]{1,40}$/.test(j.error) ? j.error : '';
    if (!res.ok || typeof j.access_token !== 'string' || !j.access_token) throw Object.assign(new Error(`ServiceNow token request failed (${res.status} ${err})`.trim()), { status: res.status, code: 'servicenow_sign_in_failed' });
    this.token = j.access_token;
    return this.token;
  }
  async request(method, path, { body, query } = {}) {
    this.assertAllowed(method);
    await this.auth();
    const url = new URL(`${this.cfg.instanceUrl}/api/now/table/${TABLE}${path}`);
    for (const [k, v] of Object.entries(query || {})) url.searchParams.set(k, String(v));
    for (let attempt = 0; ; attempt++) {
      this.requests++;
      const res = await this.fetch(url.toString(), {
        method,
        headers: { Authorization: `Bearer ${this.token}`, Accept: 'application/json', ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
        body: body === undefined ? undefined : JSON.stringify(body),
        redirect: 'error',
      });
      if (res.status >= 300 && res.status < 400) throw Object.assign(new Error(`ServiceNow ${method} was redirected (${res.status})`), { status: res.status, bcCode: 'redirected' });
      // An expired token is refused before anything is done, so sign in again once and resend, writes included.
      if (res.status === 401 && attempt === 0) { await this.auth({ fresh: true }); continue; }
      // Only reads retry on throttling or a gateway error: a write that failed at the gateway may have been committed.
      if (method === 'GET' && [429, 502, 503, 504].includes(res.status) && attempt < this.maxRetries) { await this.sleep(Math.min(30_000, 1000 * 2 ** attempt)); continue; }
      if (method !== 'GET') this.writes++;
      const text = await res.text();
      let json; try { json = text ? JSON.parse(text) : null; } catch { json = null; }
      if (!res.ok) {
        // The Table API error message can quote a record value, so only the status goes into the code.
        throw Object.assign(new Error(`ServiceNow ${method} ${res.status}`), { status: res.status, bcCode: `http_${res.status}` });
      }
      // A missing header reads as null, which Number() would make 0: only an all-digit value is a total.
      const h = res.headers?.get?.('x-total-count');
      return { status: res.status, body: json, total: typeof h === 'string' && /^\d+$/.test(h) ? Number(h) : NaN };
    }
  }
  // Every user with an employee number, page by page in sys_id order. A server that caps the limit still ends: the
  // walk follows how many rows each page returned and stops at X-Total-Count, an empty page or maxPages.
  async listUsers() {
    const out = [], fields = ['sys_id', ...USER_FIELDS].join(',');
    let offset = 0;
    for (let page = 0; page < this.maxPages; page++) {
      const { body, total } = await this.request('GET', '', { query: { sysparm_query: `${OURS}^ORDERBYsys_id`, sysparm_fields: fields, sysparm_limit: this.cfg.pageSize, sysparm_offset: offset, sysparm_exclude_reference_link: 'true' } });
      const got = Array.isArray(body?.result) ? body.result : [];
      out.push(...got);
      // X-Total-Count says when the list is done; without it, a short page is the last one.
      if (!got.length || (Number.isFinite(total) ? out.length >= total : got.length < this.cfg.pageSize)) return out;
      offset += got.length;
    }
    throw fail('servicenow_too_many_pages', `ServiceNow user list did not end within ${this.maxPages} pages`);
  }
  // Counts only, for inspect: all users, and those with an employee number.
  async countUsers(query) {
    const r = await this.request('GET', '', { query: { ...(query ? { sysparm_query: query } : {}), sysparm_fields: 'sys_id', sysparm_limit: 1 } });
    return Number.isFinite(r.total) ? r.total : null;
  }
  createUser(record) { return this.request('POST', '', { body: record }); }
  updateUser(id, changes) { return this.request('PATCH', `/${userPath(id)}`, { body: changes }); }
}

// A sys_user row reduced to the pack's fields. active comes back as "true" or "false".
export function fromServiceNow(r) {
  const out = Object.fromEntries(USER_FIELDS.map(k => [k, r[k]]));
  if (typeof out.active === 'string') out.active = out.active === 'true';
  return { ...out, id: r.sys_id };
}

function packEntity(pack, id) {
  const e = pack.entities.find(x => x.id === id);
  if (!e) throw fail('not_in_connector', `the ServiceNow connector has no mapping for ${id}`);
  if (e.target.resource !== TABLE) throw fail('bad_pack', 'the ServiceNow connector writes sys_user only');
  if (e.target.key !== 'employee_number') throw fail('bad_pack', 'the ServiceNow connector matches users on employee_number');
  for (const n of e.staging_fields.map(f => f.dst)) if (!USER_FIELDS.includes(n)) throw fail('bad_pack', `not a mapped sys_user field: ${n}`);
  return { id: e.id, target: e.target, fields: e.staging_fields };
}

// The record view planEntity and applyPlan expect (list, create, update).
function view(sn, e, cache) {
  const only = new Set(e.fields.map(f => f.dst));
  const pick = p => Object.fromEntries(Object.entries(p).filter(([k]) => only.has(k)));
  return {
    // Keys are trimmed, as the staged ones are, so " 21001" on the instance still matches 21001.
    async list() {
      cache.users ||= (await sn.listUsers()).map(fromServiceNow)
        .map(u => ({ ...u, employee_number: typeof u.employee_number === 'string' ? u.employee_number.trim() : u.employee_number }))
        .filter(u => u.employee_number != null && u.employee_number !== '');
      return cache.users;
    },
    create: (_resource, payload) => sn.createUser(pick(payload)),
    update: (_resource, id, _etag, payload) => sn.updateUser(id, pick(payload)),
  };
}

export function servicenow(client, pack = loadServiceNowPack()) {
  return checkAdapter({
    // Sign in before any source read, so an instance that cannot be reached stops the run early.
    async open() { await client.auth(); },
    capabilities() {
      return { target: pack.target,
        entities: Object.fromEntries(pack.entities.map(e => [e.id, { resource: e.target.resource, key: e.target.key, fields: e.staging_fields.map(f => f.dst), from_staging: true }])),
        cannot: pack.cannot };
    },
    // Counts only: users on the instance, and how many carry an employee number.
    async inspect() {
      const out = { objects: {} };
      try {
        out.objects.sys_user = { count: await client.countUsers(), linked: await client.countUsers(OURS) };
      } catch (e) { out.objects.sys_user = { error: true, http_status: e.status || null, code: e.bcCode || e.code || null }; }
      out.status = out.objects.sys_user.error ? 'unreachable' : 'ok';
      return out;
    },
    async plan(entity, rows) {
      const e = packEntity(pack, entity.id);
      const cache = {};
      const p = await planEntity(e, rows, view(client, e, cache), { crosswalks: pack.crosswalks || {} });
      // ServiceNow does not hold employee_number unique. A number on two users is refused, not left to one of them.
      const seen = new Set(), dup = new Set();
      for (const u of cache.users) (seen.has(u.employee_number) ? dup : seen).add(u.employee_number);
      const bad = p.actions.filter(x => dup.has(x.key));
      if (bad.length) { p.actions = p.actions.filter(x => !dup.has(x.key)); for (const x of bad) { p.counts[x.action]--; p.counts.reject++; p.rejects.push({ code: 'duplicate_in_target', detail: x.key }); } p.hash = planHash(p.entity, p.actions); }
      p.counts.in_target = p.counts.in_bc; delete p.counts.in_bc;
      return p;
    },
    async apply(entity, plan) {
      const e = packEntity(pack, entity.id), done = await applyPlan(e, plan, view(client, e, {}));
      done.failed = done.failed.map(f => ({ key: f.key, action: f.action, status: f.status, code: f.code || null }));
      return done;
    },
    async reconcile(entity, keys) {
      const e = packEntity(pack, entity.id);
      const have = new Set((await view(client, e, {}).list()).map(u => String(u.employee_number)));
      const missing = keys.filter(k => !have.has(k));
      return { check: 'count', entity: e.id, status: missing.length ? 'fail' : 'pass', source: keys.length, in_target: keys.length - missing.length, missing: missing.length };
    },
  });
}

// The pipeline config for a ServiceNow run: the employee entity only, with this pack's own people scope, checked
// against the sensitivity register like the other targets.
export function servicenowRunConfig(cfg, pack = loadServiceNowPack(), only) {
  const ids = pack.entities.map(e => e.id);
  const unknown = (only || []).filter(id => !ids.includes(id));
  if (unknown.length) throw fail('not_in_connector', `the ServiceNow connector has no mapping for ${unknown.join(', ')}`);
  const v = { entities: cfg.entities.filter(e => ids.includes(e.id)).map(e => ({ ...e, fields: [], staging_fields: pack.entities.find(p => p.id === e.id).staging_fields })) };
  const outside = scopeProblems(v, pack.people_scope, loadRegister(), STAGER_READS);
  if (outside.length) throw fail('people_scope_problem', `ServiceNow people scope: ${outside.join('; ')}`);
  return { cfg: { ...cfg, people_scope: pack.people_scope }, entities: only?.length ? only : ids };
}
