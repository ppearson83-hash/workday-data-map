// INT-041: the generic SCIM 2.0 connector (RFC 7643, RFC 7644). One adapter for any app that takes users over SCIM:
// identity providers, chat and ticketing tools, and the many SaaS apps that only offer SCIM for provisioning. It is the
// same five calls as every target (../adapter.js) and reads staged rows only. What it writes is data, in
// ../../config/targets/scim.json: the User attributes and the staged blueprint columns they come from.
//
// Workers are matched on externalId (the Workday worker number), so a rerun of the same rows writes nothing and a
// changed row sends only the attributes that changed, as one SCIM PATCH. A leaver is set active=false, never deleted.
//
// Sign-in is a bearer token the app issues for provisioning (SCIM_TOKEN). The client is read-only unless the run has
// --apply and MIGRATE_WRITE_ENABLED is 1 or true, and the token only ever goes to a host on SCIM_ALLOWED_HOSTS, for
// reads as much as writes. Every call returns counts, codes and statuses, never record values.
import { readFileSync } from 'node:fs';
import { checkAdapter } from '../adapter.js';
import { planEntity, applyPlan } from '../plan.js';
import { loadRegister, scopeProblems } from '../peoplescope.js';
import { STAGER_READS } from '../stage.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
export const loadScimPack = (path = new URL('../../config/targets/scim.json', import.meta.url)) => JSON.parse(readFileSync(path, 'utf8'));

const CORE_USER = 'urn:ietf:params:scim:schemas:core:2.0:User';
const PATCH_OP = 'urn:ietf:params:scim:api:messages:2.0:PatchOp';
// The flat names the pack maps to, and where each lives in a SCIM User. Nothing else is ever read or written.
export const USER_ATTRS = {
  externalId: { path: 'externalId', read: u => u.externalId },
  userName: { path: 'userName', read: u => u.userName },
  givenName: { path: 'name.givenName', read: u => u.name?.givenName },
  familyName: { path: 'name.familyName', read: u => u.name?.familyName },
  email: { path: 'emails', read: u => (u.emails || []).find(e => e?.primary)?.value ?? u.emails?.[0]?.value },
  title: { path: 'title', read: u => u.title },
  active: { path: 'active', read: u => u.active },
};
const fail = (code, message) => Object.assign(new Error(message), { code });

export function scimConfig(env = process.env, pack = loadScimPack()) {
  const c = {
    baseUrl: String(env.SCIM_BASE_URL || '').replace(/\/+$/, ''), token: env.SCIM_TOKEN,
    allowedHosts: (env.SCIM_ALLOWED_HOSTS || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean),
    writeEnabled: ['1', 'true'].includes(String(env.MIGRATE_WRITE_ENABLED)),
    pageSize: Math.min(Math.max(Number(env.SCIM_PAGE_SIZE) || pack.page_size || 100, 1), 1000),
  };
  const missing = [['baseUrl', 'SCIM_BASE_URL'], ['token', 'SCIM_TOKEN']].filter(([k]) => !c[k]).map(([, n]) => n);
  if (missing.length) throw fail('scim_not_configured', `SCIM is not configured (missing ${missing.join(', ')})`);
  let url;
  try { url = new URL(c.baseUrl); } catch { throw fail('scim_not_configured', 'SCIM_BASE_URL is not a URL'); }
  if (url.protocol !== 'https:') throw fail('scim_not_configured', 'SCIM_BASE_URL must be an https URL');
  if (url.username || url.password || url.search || url.hash) throw fail('scim_not_configured', 'SCIM_BASE_URL must be a plain base URL (no user, query or fragment)');
  if (!c.allowedHosts.includes(url.host.toLowerCase())) throw fail('app_not_allowed', 'the SCIM_BASE_URL host is not on SCIM_ALLOWED_HOSTS');
  return c;
}

// A user id comes from the app. It goes into a URL path only when it is a plain id, so an id such as ".." can never
// move a write to another path on the same host.
export const plainId = id => typeof id === 'string' && /^[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,127}$/.test(id) && id !== '.' && id !== '..';
function userPath(id) {
  if (!plainId(id)) throw Object.assign(new Error('the app returned a user id that is not a plain id'), { code: 'bad_target_id', bcCode: 'bad_target_id' });
  return encodeURIComponent(id);
}

export class ScimClient {
  constructor(cfg, { fetch: f = globalThis.fetch, readOnly = true, sleep: s = sleep, maxRetries = 4, maxPages = 10_000 } = {}) {
    this.cfg = cfg; this.fetch = f; this.readOnly = readOnly; this.sleep = s; this.maxRetries = maxRetries; this.maxPages = maxPages;
    this.requests = 0; this.writes = 0;
  }
  host() { return new URL(this.cfg.baseUrl).host.toLowerCase(); }
  assertAllowed(method) {
    // Checked on every call, reads included: the token goes nowhere that is not listed.
    if (!this.cfg.allowedHosts.includes(this.host())) throw fail('app_not_allowed', 'this SCIM host is not on SCIM_ALLOWED_HOSTS');
    if (method === 'GET') return;
    if (this.readOnly) throw fail('read_only', `read-only SCIM client refused ${method}`);
    if (!this.cfg.writeEnabled) throw fail('writes_disabled', 'writes are disabled (MIGRATE_WRITE_ENABLED is not 1 or true)');
  }
  async request(method, path, { body, query } = {}) {
    this.assertAllowed(method);
    const url = new URL(`${this.cfg.baseUrl}${path}`);
    for (const [k, v] of Object.entries(query || {})) url.searchParams.set(k, String(v));
    for (let attempt = 0; ; attempt++) {
      this.requests++;
      const res = await this.fetch(url.toString(), {
        method,
        headers: { Authorization: `Bearer ${this.cfg.token}`, Accept: 'application/scim+json, application/json', ...(body !== undefined ? { 'Content-Type': 'application/scim+json' } : {}) },
        body: body === undefined ? undefined : JSON.stringify(body),
        // A redirect would resend the token to another host: refuse it.
        redirect: 'error',
      });
      if (res.status >= 300 && res.status < 400) throw Object.assign(new Error(`SCIM ${method} was redirected (${res.status})`), { status: res.status, bcCode: 'redirected' });
      // Only reads retry on throttling or a gateway error: a write that failed at the gateway may have been committed.
      if (method === 'GET' && [429, 502, 503, 504].includes(res.status) && attempt < this.maxRetries) { await this.sleep(Math.min(30_000, 1000 * 2 ** attempt)); continue; }
      if (method !== 'GET') this.writes++;
      if (res.status === 204) return { status: 204, body: null };
      const text = await res.text();
      let json; try { json = text ? JSON.parse(text) : null; } catch { json = null; }
      if (!res.ok) {
        // A SCIM error carries scimType (uniqueness, invalidValue, mutability ...); the code is that or the status.
        const code = (typeof json?.scimType === 'string' && /^[A-Za-z]{1,40}$/.test(json.scimType) && json.scimType) || `http_${res.status}`;
        throw Object.assign(new Error(`SCIM ${method} ${res.status}: ${code}`), { status: res.status, bcCode: code });
      }
      return { status: res.status, body: json };
    }
  }
  // Every User, page by page (startIndex is 1-based). A server that ignores count still ends: the walk follows
  // how many Resources each page returned and stops at totalResults, an empty page or maxPages.
  async listUsers() {
    const out = [];
    let start = 1;
    for (let page = 0; page < this.maxPages; page++) {
      const { body } = await this.request('GET', '/Users', { query: { startIndex: start, count: this.cfg.pageSize } });
      const got = Array.isArray(body?.Resources) ? body.Resources : [];
      out.push(...got);
      const total = Number(body?.totalResults);
      if (!got.length || (Number.isFinite(total) && out.length >= total)) return out;
      start += got.length;
    }
    throw fail('scim_too_many_pages', `SCIM user list did not end within ${this.maxPages} pages`);
  }
  serviceProviderConfig() { return this.request('GET', '/ServiceProviderConfig').then(r => r.body); }
  getUser(id) { return this.request('GET', `/Users/${userPath(id)}`).then(r => r.body); }
  createUser(user) { return this.request('POST', '/Users', { body: user }); }
  patchUser(id, operations) { return this.request('PATCH', `/Users/${userPath(id)}`, { body: { schemas: [PATCH_OP], Operations: operations } }); }
}

// A SCIM User reduced to the flat names the pack uses. Every name is present (undefined when the app has none), so
// the planner compares each one, and an attribute the app dropped is sent again.
export function fromScim(u) {
  return { ...Object.fromEntries(Object.entries(USER_ATTRS).map(([k, a]) => [k, a.read(u)])), id: u.id };
}
const emails = v => [{ value: v, type: 'work', primary: true }];
// A whole new User from a planned payload.
export function toScim(p) {
  const u = { schemas: [CORE_USER] };
  for (const k of ['externalId', 'userName', 'title', 'active']) if (k in p) u[k] = p[k];
  if ('givenName' in p || 'familyName' in p) u.name = { ...('givenName' in p ? { givenName: p.givenName } : {}), ...('familyName' in p ? { familyName: p.familyName } : {}) };
  if ('email' in p) u.emails = emails(p.email);
  return u;
}
// The changed attributes as PATCH operations. The email list goes as a whole list (the one shape every server takes),
// built from the user's current list: the address the pack reads (the primary one, else the first) is replaced and
// every other address the user has in the app is kept.
export function patchOps(changes, current = []) {
  return Object.entries(changes).map(([k, v]) => {
    const a = USER_ATTRS[k];
    if (!a) throw fail('bad_pack', `not a mapped SCIM attribute: ${k}`);
    return { op: 'replace', path: a.path, value: k === 'email' ? mergeEmails(current, v) : v };
  });
}
export function mergeEmails(current, value) {
  const list = Array.isArray(current) ? current.filter(e => e && typeof e === 'object') : [];
  const i = list.findIndex(e => e.primary);
  const drop = i >= 0 ? i : 0;
  // Only the plain sub-attributes go back (an app may refuse read-only extras), and never the new address twice.
  const same = e => String(e.value ?? '').toLowerCase() === String(value).toLowerCase();
  const others = list.filter((e, j) => j !== drop && !same(e))
    .map(e => ({ ...Object.fromEntries(['value', 'type', 'display'].filter(k => k in e).map(k => [k, e[k]])), primary: false }));
  return [...emails(value), ...others];
}

function packEntity(pack, id) {
  const e = pack.entities.find(x => x.id === id);
  if (!e) throw fail('not_in_connector', `the SCIM connector has no mapping for ${id}`);
  for (const n of [e.target.key, ...e.staging_fields.map(f => f.dst)]) if (!(n in USER_ATTRS)) throw fail('bad_pack', `not a mapped SCIM attribute: ${n}`);
  if (e.target.resource !== 'User') throw fail('bad_pack', 'the SCIM connector writes Users only');
  return { id: e.id, target: e.target, fields: e.staging_fields };
}

// The record view planEntity and applyPlan expect (list, create, update). Users with no externalId are not ours
// and are never listed, compared or touched.
function view(scim, e, cache) {
  return {
    async list() {
      cache.users ||= (await scim.listUsers()).map(fromScim).filter(u => u[e.target.key] != null && u[e.target.key] !== '');
      return cache.users;
    },
    create: (_resource, payload) => scim.createUser(toScim(payload)),
    async update(_resource, id, _etag, payload) {
      userPath(id);
      // A changed work email needs the user's current list, read just before the write, so no other address is lost.
      const current = 'email' in payload ? (await scim.getUser(id))?.emails : [];
      return scim.patchUser(id, patchOps(payload, current));
    },
  };
}

export function scim(client, pack = loadScimPack()) {
  return checkAdapter({
    // Read the app's capabilities before any source read, so an app that cannot be reached stops the run early.
    async open() { await client.serviceProviderConfig(); },
    capabilities() {
      return { target: pack.target,
        entities: Object.fromEntries(pack.entities.map(e => [e.id, { resource: e.target.resource, key: e.target.key, fields: e.staging_fields.map(f => f.dst), from_staging: true }])),
        cannot: pack.cannot };
    },
    // Counts only: users in the app, how many carry a Workday worker number, and whether the app takes PATCH.
    async inspect() {
      const out = { objects: {} };
      let patch = null;
      try { patch = (await client.serviceProviderConfig())?.patch?.supported ?? null; } catch (e) { out.service_provider_config = { error: true, http_status: e.status || null }; }
      try {
        const users = await client.listUsers();
        out.objects.User = { count: users.length, linked: users.filter(u => u.externalId != null && u.externalId !== '').length };
      } catch (e) { out.objects.User = { error: true, http_status: e.status || null, code: e.bcCode || e.code || null }; }
      out.patch_supported = patch;
      // Updates go as PATCH: an app that says it has none can still take new users, so it is flagged, not refused.
      out.status = out.objects.User.error ? 'unreachable' : patch === false ? 'patch_unsupported' : 'ok';
      return out;
    },
    async plan(entity, rows) {
      const e = packEntity(pack, entity.id);
      const p = await planEntity(e, rows, view(client, e, {}), { crosswalks: pack.crosswalks || {} });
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

// The pipeline config for a SCIM run: the employee entity only, with this pack's own people scope, checked against
// the sensitivity register like the other targets.
export function scimRunConfig(cfg, pack = loadScimPack(), only) {
  const ids = pack.entities.map(e => e.id);
  const unknown = (only || []).filter(id => !ids.includes(id));
  if (unknown.length) throw fail('not_in_connector', `the SCIM connector has no mapping for ${unknown.join(', ')}`);
  const v = { entities: cfg.entities.filter(e => ids.includes(e.id)).map(e => ({ ...e, fields: [], staging_fields: pack.entities.find(p => p.id === e.id).staging_fields })) };
  const outside = scopeProblems(v, pack.people_scope, loadRegister(), STAGER_READS);
  if (outside.length) throw fail('people_scope_problem', `SCIM people scope: ${outside.join('; ')}`);
  return { cfg: { ...cfg, people_scope: pack.people_scope }, entities: only?.length ? only : ids };
}
