// INT-040: the prebuilt ServiceNow connector. Workers become users (the sys_user table) through the Table API, so
// service desk tickets, approvals and asset records can name the right person. It is the same five calls as every
// target (../adapter.js) and reads staged rows only. What it writes is data, in ../../config/targets/servicenow.json:
// the sys_user fields and the staged blueprint columns they come from.
//
// INT-045: supervisory organisations, staged once in core.org_unit, become departments (cmn_department), matched on
// the department id (the Workday organisation code). A parent is sent as the parent department's sys_id, looked up
// by its code; the staged rows come parents first, so a new parent is created before its children.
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
export const DEPARTMENT_FIELDS = ['id', 'name', 'parent'];
// The only tables the connector reads or writes, with their key and the filter for the records that are ours. The
// table name and the filter are fixed text, never built from a value: only users with an employee number, and
// departments with an id, are ours.
export const TABLES = {
  sys_user: { key: 'employee_number', fields: USER_FIELDS, ours: 'employee_numberISNOTEMPTY' },
  cmn_department: { key: 'id', fields: DEPARTMENT_FIELDS, ours: 'idISNOTEMPTY' },
};
const tableOf = t => { if (!Object.hasOwn(TABLES, t)) throw fail('bad_pack', `the ServiceNow connector does not write ${t}`); return t; };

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
function recordPath(id) {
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
  async request(method, path, { body, query, table = 'sys_user' } = {}) {
    tableOf(table);
    this.assertAllowed(method);
    await this.auth();
    const url = new URL(`${this.cfg.instanceUrl}/api/now/table/${table}${path}`);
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
  // Every record of ours in a table, page by page in sys_id order. A server that caps the limit still ends: the
  // walk follows how many rows each page returned and stops at X-Total-Count, an empty page or maxPages.
  async list(table) {
    const t = TABLES[tableOf(table)], out = [], fields = ['sys_id', ...t.fields].join(',');
    let offset = 0;
    for (let page = 0; page < this.maxPages; page++) {
      const { body, total } = await this.request('GET', '', { table, query: { sysparm_query: `${t.ours}^ORDERBYsys_id`, sysparm_fields: fields, sysparm_limit: this.cfg.pageSize, sysparm_offset: offset, sysparm_exclude_reference_link: 'true' } });
      const got = Array.isArray(body?.result) ? body.result : [];
      out.push(...got);
      // X-Total-Count says when the list is done; without it, a short page is the last one.
      if (!got.length || (Number.isFinite(total) ? out.length >= total : got.length < this.cfg.pageSize)) return out;
      offset += got.length;
    }
    throw fail('servicenow_too_many_pages', `ServiceNow ${table} list did not end within ${this.maxPages} pages`);
  }
  // Counts only, for inspect: all records in a table, or with ours=true those that are ours.
  async count(table, { ours = false } = {}) {
    const t = TABLES[tableOf(table)];
    const r = await this.request('GET', '', { table, query: { ...(ours ? { sysparm_query: t.ours } : {}), sysparm_fields: 'sys_id', sysparm_limit: 1 } });
    return Number.isFinite(r.total) ? r.total : null;
  }
  create(table, record) { return this.request('POST', '', { table, body: record }); }
  update(table, id, changes) { return this.request('PATCH', `/${recordPath(id)}`, { table, body: changes }); }
  listUsers() { return this.list('sys_user'); }
  countUsers(query) { return this.count('sys_user', { ours: query === TABLES.sys_user.ours }); }
  createUser(record) { return this.create('sys_user', record); }
  updateUser(id, changes) { return this.update('sys_user', id, changes); }
}

// A sys_user row reduced to the pack's fields. active comes back as "true" or "false".
export function fromServiceNow(r) {
  const out = Object.fromEntries(USER_FIELDS.map(k => [k, r[k]]));
  if (typeof out.active === 'string') out.active = out.active === 'true';
  return { ...out, id: r.sys_id };
}

// A cmn_department row reduced to the pack's fields: its own id field as code, the sys_id as id. parent is the
// parent's sys_id until the view swaps in its code.
export const fromDepartment = r => ({ code: r.id, name: r.name, parent: r.parent, id: r.sys_id });

function packEntity(pack, id) {
  const e = pack.entities.find(x => x.id === id);
  if (!e) throw fail('not_in_connector', `the ServiceNow connector has no mapping for ${id}`);
  const t = TABLES[tableOf(e.target.resource)];
  if (e.target.key !== t.key) throw fail('bad_pack', `the ServiceNow connector matches ${e.target.resource} on ${t.key}`);
  for (const n of e.staging_fields.map(f => f.dst)) if (!t.fields.includes(n)) throw fail('bad_pack', `not a mapped ${e.target.resource} field: ${n}`);
  return planned({ id: e.id, target: e.target, fields: e.staging_fields });
}

const trimmed = v => (typeof v === 'string' ? v.trim() : v);
const refuse = (code, message) => Object.assign(new Error(message), { code, bcCode: code });

// The planner keeps the instance's sys_id in `id`, so a department's own id field (its code) is planned as `code`
// and turned back into `id` only on the way out.
const DEPT_KEY = 'code';
const planned = e => (e.target.resource !== 'cmn_department' ? e : {
  ...e, target: { ...e.target, key: DEPT_KEY }, fields: e.fields.map(f => (f.dst === 'id' ? { ...f, dst: DEPT_KEY } : f)) });

// The record view planEntity and applyPlan expect (list, create, update). cache.rows holds the records of ours.
function view(sn, e, cache) {
  const only = new Set(e.fields.map(f => f.dst));
  const pick = p => Object.fromEntries(Object.entries(p).filter(([k]) => only.has(k)));
  const table = e.target.resource;
  if (table === 'sys_user') return {
    // Keys are trimmed, as the staged ones are, so " 21001" on the instance still matches 21001.
    async list() {
      cache.rows ||= (await sn.list(table)).map(fromServiceNow)
        .map(u => ({ ...u, employee_number: trimmed(u.employee_number) }))
        .filter(u => u.employee_number != null && u.employee_number !== '');
      return cache.rows;
    },
    create: (_resource, payload) => sn.create(table, pick(payload)),
    update: (_resource, id, _etag, payload) => sn.update(table, id, pick(payload)),
  };
  // Departments, keyed by their code. A parent goes to the instance as a sys_id and comes back as one; the view turns
  // it into the parent's code both ways, so the plan compares codes. The code-to-sys_id map is filled from the list
  // and from every create, so a parent created earlier in the same apply is found. A parent that is not on the
  // instance as one of ours fails that department with parent_not_found, never writing it under the wrong parent.
  async function list() {
    if (cache.rows) return cache.rows;
    const raw = (await sn.list(table)).map(fromDepartment).map(d => ({ ...d, code: trimmed(d.code) })).filter(d => d.code != null && d.code !== '');
    cache.bySys = new Map(raw.filter(d => plainSysId(d.id)).map(d => [d.id, d.code]));
    // A code on two departments names no parent: the plan refuses that code, and a child of it fails parent_not_found.
    const n = new Map();
    for (const d of raw) n.set(d.code, (n.get(d.code) || 0) + 1);
    cache.byCode = new Map(raw.filter(d => plainSysId(d.id) && n.get(d.code) === 1).map(d => [d.code, d.id]));
    // A parent that is not one of ours reads as a value no code can equal, so the plan moves it under the right one
    // (or to the top, for a staged organisation with no parent).
    cache.rows = raw.map(d => ({ ...d, parent: !d.parent ? '' : (cache.bySys.get(d.parent) ?? '(not ours)') }));
    return cache.rows;
  }
  async function out(payload) {
    await list();
    const p = pick(payload), body = {};
    if (DEPT_KEY in p) body.id = p[DEPT_KEY];
    if ('name' in p) body.name = p.name;
    if ('parent' in p) {
      if (p.parent === '' || p.parent == null) body.parent = '';
      else if (cache.byCode.has(p.parent)) body.parent = cache.byCode.get(p.parent);
      else throw refuse('parent_not_found', 'the parent department is not on the instance');
    }
    return body;
  }
  return {
    list,
    async create(_resource, payload) {
      const body = await out(payload), res = await sn.create(table, body);
      const sys = res?.body?.result?.sys_id;
      if (plainSysId(sys) && body.id) cache.byCode.set(body.id, sys);
      return res;
    },
    async update(_resource, id, _etag, payload) { return sn.update(table, id, await out(payload)); },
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
    // Counts only: records in each table the pack writes, and how many of them are ours (carry the key).
    async inspect() {
      const out = { objects: {} };
      for (const table of [...new Set(pack.entities.map(e => e.target.resource))]) {
        try { out.objects[table] = { count: await client.count(table), linked: await client.count(table, { ours: true }) }; }
        catch (e) { out.objects[table] = { error: true, http_status: e.status || null, code: e.bcCode || e.code || null }; }
      }
      out.status = Object.values(out.objects).some(o => o.error) ? 'unreachable' : 'ok';
      return out;
    },
    async plan(entity, rows) {
      const e = packEntity(pack, entity.id);
      const cache = {};
      const p = await planEntity(e, rows, view(client, e, cache), { crosswalks: pack.crosswalks || {} });
      // ServiceNow holds neither employee_number nor a department id unique. A key on two records is refused, not
      // left to one of them.
      const k = e.target.key, seen = new Set(), dup = new Set();
      for (const u of cache.rows) (seen.has(u[k]) ? dup : seen).add(u[k]);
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
      const have = new Set((await view(client, e, {}).list()).map(u => String(u[e.target.key])));
      const missing = keys.filter(k => !have.has(k));
      return { check: 'count', entity: e.id, status: missing.length ? 'fail' : 'pass', source: keys.length, in_target: keys.length - missing.length, missing: missing.length };
    },
  });
}

// The pipeline config for a ServiceNow run: the pack's entities, with this pack's own people scope, checked against
// the sensitivity register like the other targets. An entity the Business Central config does not carry, like
// organization, is read from the config's staged_sources; departments come first, ahead of the users.
export function servicenowRunConfig(cfg, pack = loadServiceNowPack(), only) {
  const ids = pack.entities.map(e => e.id);
  const unknown = (only || []).filter(id => !ids.includes(id));
  if (unknown.length) throw fail('not_in_connector', `the ServiceNow connector has no mapping for ${unknown.join(', ')}`);
  const extra = pack.entities.filter(p => !cfg.entities.some(e => e.id === p.id)).map(p => {
    const source = cfg.staged_sources?.[p.id]?.source;
    if (!source) throw fail('no_source', `the pipeline config has no staged source for ${p.id}`);
    return { id: p.id, source, target: { resource: p.target.resource, key: p.target.key } };
  });
  const entities = [...extra, ...cfg.entities].filter(e => ids.includes(e.id)).map(e => ({ ...e, fields: [], staging_fields: pack.entities.find(p => p.id === e.id).staging_fields }));
  const outside = scopeProblems({ entities }, pack.people_scope, loadRegister(), STAGER_READS);
  if (outside.length) throw fail('people_scope_problem', `ServiceNow people scope: ${outside.join('; ')}`);
  return { cfg: { ...cfg, entities, people_scope: pack.people_scope }, entities: only?.length ? only : entities.map(e => e.id) };
}
