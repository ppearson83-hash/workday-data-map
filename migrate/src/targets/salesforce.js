// INT-038: the prebuilt Salesforce connector. A target adapter (the five calls in ../adapter.js) that reads staged
// rows only and writes them through the Salesforce REST API. What it writes is data, in ../../config/targets/salesforce.json:
// each entity names a Salesforce object, the external-ID field that matches a record to its Workday source, and a
// field map from staged blueprint columns. Records are written by upsert on that external ID, so a create that is
// sent twice still makes one record, and a rerun of the same rows writes nothing.
//
// Sign-in is the OAuth 2.0 client credentials flow of an External Client App. The client is read-only unless the
// run has --apply, MIGRATE_WRITE_ENABLED is 1 or true, and the org's host is on SF_ALLOWED_HOSTS, so a run can
// never write to an org nobody listed. Every call returns counts, codes and statuses, never record values.
import { readFileSync } from 'node:fs';
import { checkAdapter } from '../adapter.js';
import { planEntity, applyPlan } from '../plan.js';
import { loadRegister, scopeProblems } from '../peoplescope.js';
import { STAGER_READS } from '../stage.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
export const loadSalesforcePack = (path = new URL('../../config/targets/salesforce.json', import.meta.url)) => JSON.parse(readFileSync(path, 'utf8'));

const NAME = /^[A-Za-z][A-Za-z0-9_]*$/;
const soqlString = s => String(s).replace(/\\/g, '\\\\').replace(/'/g, "\\'");

export function sfConfig(env = process.env, pack = loadSalesforcePack()) {
  const c = {
    loginUrl: String(env.SF_LOGIN_URL || '').replace(/\/+$/, ''), clientId: env.SF_CLIENT_ID, clientSecret: env.SF_CLIENT_SECRET,
    apiVersion: env.SF_API_VERSION || pack.api_version || 'v62.0',
    allowedHosts: (env.SF_ALLOWED_HOSTS || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean),
    writeEnabled: ['1', 'true'].includes(String(env.MIGRATE_WRITE_ENABLED)),
  };
  const missing = [['loginUrl', 'SF_LOGIN_URL'], ['clientId', 'SF_CLIENT_ID'], ['clientSecret', 'SF_CLIENT_SECRET']].filter(([k]) => !c[k]).map(([, n]) => n);
  if (missing.length) throw Object.assign(new Error(`Salesforce is not configured (missing ${missing.join(', ')})`), { code: 'salesforce_not_configured' });
  if (!/^https:\/\//.test(c.loginUrl)) throw Object.assign(new Error('SF_LOGIN_URL must be an https URL (the org\'s My Domain)'), { code: 'salesforce_not_configured' });
  // Every host the token can reach is named: the login host and, after sign-in, the org's instance host.
  if (!c.allowedHosts.includes(new URL(c.loginUrl).host.toLowerCase())) throw Object.assign(new Error('the SF_LOGIN_URL host is not on SF_ALLOWED_HOSTS'), { code: 'org_not_allowed' });
  if (!/^v\d+\.\d$/.test(c.apiVersion)) throw Object.assign(new Error('SF_API_VERSION must look like v62.0'), { code: 'salesforce_not_configured' });
  return c;
}

export class SalesforceClient {
  constructor(cfg, { fetch: f = globalThis.fetch, readOnly = true, sleep: s = sleep, maxRetries = 4 } = {}) {
    this.cfg = cfg; this.fetch = f; this.readOnly = readOnly; this.sleep = s; this.maxRetries = maxRetries;
    this.requests = 0; this.writes = 0; this.token = null; this.instance = null;
  }
  async auth({ fresh = false } = {}) {
    if (this.token && !fresh) return this.token;
    const res = await this.fetch(`${this.cfg.loginUrl}/services/oauth2/token`, {
      method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ grant_type: 'client_credentials', client_id: this.cfg.clientId, client_secret: this.cfg.clientSecret }),
      // A redirect would resend the client secret to another host: refuse it.
      redirect: 'error',
    });
    if (res.status >= 300 && res.status < 400) throw Object.assign(new Error(`Salesforce token request was redirected (${res.status})`), { status: res.status, code: 'salesforce_sign_in_failed' });
    const j = await res.json().catch(() => ({}));
    if (!res.ok || !j.access_token || !j.instance_url) throw Object.assign(new Error(`Salesforce token request failed (${res.status} ${j.error || ''})`), { status: res.status, code: 'salesforce_sign_in_failed' });
    if (!/^https:\/\//.test(j.instance_url)) throw Object.assign(new Error('Salesforce returned an instance URL that is not https'), { code: 'salesforce_sign_in_failed' });
    // The bearer token only ever goes to a host someone listed, for reads as much as writes.
    if (!this.cfg.allowedHosts.includes(new URL(j.instance_url).host.toLowerCase())) throw Object.assign(new Error('the org instance host is not on SF_ALLOWED_HOSTS'), { code: 'org_not_allowed' });
    this.token = j.access_token; this.instance = j.instance_url.replace(/\/+$/, '');
    return this.token;
  }
  host() { return this.instance ? new URL(this.instance).host.toLowerCase() : null; }
  // MIGRATION RULE MIG-03 (migrate/PLAYBOOK.md)
  assertWritable(method) {
    if (method === 'GET') return;
    if (this.readOnly) throw Object.assign(new Error(`read-only Salesforce client refused ${method}`), { code: 'read_only' });
    if (!this.cfg.writeEnabled) throw Object.assign(new Error('writes are disabled (MIGRATE_WRITE_ENABLED is not 1 or true)'), { code: 'writes_disabled' });
    if (!this.cfg.allowedHosts.includes(this.host())) throw Object.assign(new Error('this Salesforce org is not on SF_ALLOWED_HOSTS'), { code: 'org_not_allowed' });
  }
  base() { return `${this.instance}/services/data/${this.cfg.apiVersion}`; }
  async request(method, path, { body } = {}) {
    await this.auth();
    this.assertWritable(method);
    const url = path.startsWith('/services/') ? `${this.instance}${path}` : `${this.base()}${path}`;
    for (let attempt = 0; ; attempt++) {
      this.requests++;
      const res = await this.fetch(url, {
        method, headers: { Authorization: `Bearer ${this.token}`, Accept: 'application/json', ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
        body: body === undefined ? undefined : JSON.stringify(body),
        redirect: 'error',
      });
      if (res.status >= 300 && res.status < 400) throw Object.assign(new Error(`Salesforce ${method} was redirected (${res.status})`), { status: res.status, sfCode: 'REDIRECTED', bcCode: 'REDIRECTED' });
      // An expired session is refused before anything is done, so sign in again once and resend, writes included.
      if (res.status === 401 && attempt === 0) { await this.auth({ fresh: true }); continue; }
      if (res.status === 204) { if (method !== 'GET') this.writes++; return { status: 204, body: null }; }
      const text = await res.text();
      let json; try { json = text ? JSON.parse(text) : null; } catch { json = null; }
      const first = Array.isArray(json) ? json[0] : json;
      // Only reads retry on throttling or a gateway error: a write that failed at the gateway may have been committed.
      // Salesforce signals its API limit as 403 REQUEST_LIMIT_EXCEEDED, not 429.
      const limited = res.status === 403 && first?.errorCode === 'REQUEST_LIMIT_EXCEEDED';
      if (method === 'GET' && ([429, 502, 503, 504].includes(res.status) || limited) && attempt < this.maxRetries) { await this.sleep(Math.min(30_000, 1000 * 2 ** attempt)); continue; }
      if (method !== 'GET') this.writes++;
      if (!res.ok) throw Object.assign(new Error(`Salesforce ${method} ${res.status}: ${first?.errorCode || ''} ${first?.message || text.slice(0, 200)}`.trim()), { status: res.status, sfCode: first?.errorCode || null, bcCode: first?.errorCode || null });
      return { status: res.status, body: json };
    }
  }
  // Every row of a SOQL query, following nextRecordsUrl.
  async query(soql) {
    const out = [];
    let path = `/query?q=${encodeURIComponent(soql)}`;
    while (path) {
      const { body } = await this.request('GET', path);
      out.push(...(body?.records || []));
      path = body?.done === false && body.nextRecordsUrl ? body.nextRecordsUrl : null;
    }
    return out;
  }
  async count(soqlCount) { return (await this.request('GET', `/query?q=${encodeURIComponent(soqlCount)}`)).body?.totalSize ?? 0; }
  async describe(object) { return (await this.request('GET', `/sobjects/${object}/describe`)).body; }
  // Create or update by external ID: one record per key however often it is sent. The key goes in the URL, not the body.
  upsert(object, keyField, key, payload) {
    const body = { ...payload }; delete body[keyField];
    return this.request('PATCH', `/sobjects/${object}/${keyField}/${encodeURIComponent(key)}`, { body });
  }
  update(object, id, payload) { return this.request('PATCH', `/sobjects/${object}/${encodeURIComponent(id)}`, { body: payload }); }
}

// The pack's entity for a pipeline entity, checked so that only plain field names reach a SOQL query.
function packEntity(pack, id) {
  const e = pack.entities.find(x => x.id === id);
  if (!e) throw Object.assign(new Error(`the Salesforce connector has no mapping for ${id}`), { code: 'not_in_connector' });
  for (const n of [e.target.resource, e.target.key, ...e.staging_fields.map(f => f.dst)]) if (!NAME.test(n)) throw Object.assign(new Error(`not a Salesforce name: ${n}`), { code: 'bad_pack' });
  return { id: e.id, target: e.target, fields: e.staging_fields };
}

// The record view planEntity and applyPlan expect (list, create, update), over one Salesforce object.
function view(sf, e) {
  const t = e.target, names = [...new Set([t.key, ...e.fields.map(f => f.dst)])];
  return {
    async list() {
      const rows = await sf.query(`SELECT Id, ${names.join(', ')} FROM ${t.resource} WHERE ${t.key} != null`);
      return rows.map(r => ({ ...Object.fromEntries(names.map(n => [n, r[n]])), id: r.Id }));
    },
    create: (_resource, payload) => sf.upsert(t.resource, t.key, payload[t.key], payload),
    update: (_resource, id, _etag, payload) => sf.update(t.resource, id, payload),
  };
}

export function salesforce(sf, pack = loadSalesforcePack()) {
  const ctx = { crosswalks: pack.crosswalks || {} };
  return checkAdapter({
    // Sign in before any source read, so an org that cannot be reached stops the run early.
    async open() { await sf.auth(); },
    capabilities() {
      return { target: pack.target,
        entities: Object.fromEntries(pack.entities.map(e => [e.id, { resource: e.target.resource, key: e.target.key, fields: e.staging_fields.map(f => f.dst), from_staging: true }])),
        cannot: pack.cannot };
    },
    // Counts per object, and the custom fields the pack needs that the org does not have yet.
    async inspect() {
      const out = { objects: {}, setup_missing: [] };
      for (const object of [...new Set(pack.entities.map(e => e.target.resource))]) {
        try {
          const have = new Set(((await sf.describe(object))?.fields || []).map(f => f.name));
          for (const s of pack.setup.filter(x => x.object === object)) if (!have.has(s.field)) out.setup_missing.push(`${object}.${s.field}`);
          const key = pack.entities.find(e => e.target.resource === object).target.key;
          out.objects[object] = have.has(key) ? { count: await sf.count(`SELECT COUNT() FROM ${object} WHERE ${key} != null`) } : { count: null };
        } catch (e) { out.objects[object] = { error: true, http_status: e.status || null, code: e.sfCode || null }; }
      }
      out.status = out.setup_missing.length ? 'setup_needed' : 'ok';
      return out;
    },
    async plan(entity, rows) {
      const e = packEntity(pack, entity.id);
      const p = await planEntity(e, rows, view(sf, e), ctx);
      // The key goes in the upsert URL: one with a slash, or only dots, cannot be addressed there, so it is refused.
      const bad = p.actions.filter(x => x.action !== 'skip' && (/\//.test(x.key) || /^\.+$/.test(x.key)));
      if (bad.length) { p.actions = p.actions.filter(x => !bad.includes(x)); for (const x of bad) { p.counts[x.action]--; p.counts.reject++; p.rejects.push({ code: 'key_not_addressable', detail: x.key }); } }
      p.counts.in_target = p.counts.in_bc; delete p.counts.in_bc;
      return p;
    },
    async apply(entity, plan) {
      const e = packEntity(pack, entity.id), done = await applyPlan(e, plan, view(sf, e));
      done.failed = done.failed.map(f => ({ key: f.key, action: f.action, status: f.status, code: f.code || null }));
      return done;
    },
    async reconcile(entity, keys) {
      const e = packEntity(pack, entity.id);
      // Read back in chunks of 200 keys, so the query stays well inside SOQL's length limit.
      const have = new Set();
      for (let i = 0; i < keys.length; i += 200) {
        const chunk = keys.slice(i, i + 200).map(k => `'${soqlString(k)}'`).join(', ');
        for (const r of await sf.query(`SELECT ${e.target.key} FROM ${e.target.resource} WHERE ${e.target.key} IN (${chunk})`)) have.add(String(r[e.target.key]));
      }
      const missing = keys.filter(k => !have.has(k));
      return { check: 'count', entity: e.id, status: missing.length ? 'fail' : 'pass', source: keys.length, in_target: have.size, missing: missing.length };
    },
  });
}

// The pipeline config for a Salesforce run: the same entities and sources, with this pack's own people scope
// (checked against the sensitivity register like the Business Central one) and only the entities the pack maps.
export function salesforceConfig(cfg, pack = loadSalesforcePack(), only) {
  const ids = pack.entities.map(e => e.id);
  const unknown = (only || []).filter(id => !ids.includes(id));
  if (unknown.length) throw Object.assign(new Error(`the Salesforce connector has no mapping for ${unknown.join(', ')}`), { code: 'not_in_connector' });
  const view = { entities: cfg.entities.filter(e => ids.includes(e.id)).map(e => ({ ...e, fields: [], staging_fields: pack.entities.find(p => p.id === e.id).staging_fields })) };
  const outside = scopeProblems(view, pack.people_scope, loadRegister(), STAGER_READS);
  if (outside.length) throw Object.assign(new Error(`Salesforce people scope: ${outside.join('; ')}`), { code: 'people_scope_problem' });
  return { cfg: { ...cfg, people_scope: pack.people_scope }, entities: only?.length ? only : ids };
}
