// INT-039: the prebuilt HubSpot connector. Customers become Companies and, when the pack's people scope is signed,
// workers become Contacts, through the HubSpot CRM v3 API. It is the same five calls as every target (../adapter.js)
// and reads staged rows only. What it writes is data, in ../../config/targets/hubspot.json: the HubSpot objects, the
// properties and the staged blueprint columns they come from.
//
// Records are matched on a unique Workday id property (workday_customer_number, workday_worker_number), set up once
// in the account. A new record is written by batch upsert on that property, so a create sent twice still makes one
// record; a changed one is one PATCH with only the properties that changed; a rerun of the same rows writes nothing.
// A leaving worker is marked workday_active=false, never deleted. Records without the Workday id are never touched.
//
// Sign-in is the access token of a private app (HUBSPOT_TOKEN) with the CRM object scopes. The token only ever goes to
// api.hubapi.com, and the client is read-only unless the run has --apply and MIGRATE_WRITE_ENABLED is 1 or true.
// Every call returns counts, codes and statuses, never record values.
import { readFileSync } from 'node:fs';
import { checkAdapter } from '../adapter.js';
import { planEntity, applyPlan } from '../plan.js';
import { loadRegister, scopeProblems } from '../peoplescope.js';
import { STAGER_READS } from '../stage.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
export const loadHubSpotPack = (path = new URL('../../config/targets/hubspot.json', import.meta.url)) => JSON.parse(readFileSync(path, 'utf8'));
const fail = (code, message) => Object.assign(new Error(message), { code });

// The one host the token goes to. It is fixed, not a setting, so no setting can send it anywhere else.
export const HUBSPOT_API = 'https://api.hubapi.com';
const OBJECTS = new Set(['companies', 'contacts']);
const NAME = /^[a-z][a-z0-9_]{0,99}$/;

export function hubspotConfig(env = process.env, pack = loadHubSpotPack()) {
  const c = {
    token: env.HUBSPOT_TOKEN,
    writeEnabled: ['1', 'true'].includes(String(env.MIGRATE_WRITE_ENABLED)),
    pageSize: Math.min(Math.max(Number(env.HUBSPOT_PAGE_SIZE) || pack.page_size || 100, 1), 100),
    // HubSpot's free and starter private apps take 100 calls per 10 seconds: writes are spaced to stay under it.
    writeGapMs: Math.max(Number(env.HUBSPOT_WRITE_GAP_MS ?? pack.write_gap_ms ?? 120) || 0, 0),
  };
  if (!c.token) throw fail('hubspot_not_configured', 'HubSpot is not configured (missing HUBSPOT_TOKEN)');
  return c;
}

// A record id from HubSpot is a number. One goes into a URL path only when it is one.
export const plainHsId = id => typeof id === 'string' && /^[0-9]{1,20}$/.test(id);
function idPath(id) {
  if (!plainHsId(id)) throw Object.assign(new Error('HubSpot returned a record id that is not a number'), { code: 'bad_target_id', bcCode: 'bad_target_id' });
  return id;
}
function objectPath(object) {
  if (!OBJECTS.has(object)) throw fail('bad_pack', `the HubSpot connector writes companies and contacts only, not ${object}`);
  return object;
}
// A HubSpot error carries a category such as VALIDATION_ERROR or CONFLICT; the message can quote a value, so only
// the category (or the status) becomes the code.
const category = j => (typeof j?.category === 'string' && /^[A-Z_]{1,40}$/.test(j.category) ? j.category : null);

export class HubSpotClient {
  constructor(cfg, { fetch: f = globalThis.fetch, readOnly = true, sleep: s = sleep, maxRetries = 4, maxPages = 10_000 } = {}) {
    this.cfg = cfg; this.fetch = f; this.readOnly = readOnly; this.sleep = s; this.maxRetries = maxRetries; this.maxPages = maxPages;
    this.requests = 0; this.writes = 0; this.lastWrite = 0;
  }
  assertWritable(method) {
    if (method === 'GET') return;
    if (this.readOnly) throw fail('read_only', `read-only HubSpot client refused ${method}`);
    if (!this.cfg.writeEnabled) throw fail('writes_disabled', 'writes are disabled (MIGRATE_WRITE_ENABLED is not 1 or true)');
  }
  async request(method, path, { body, query } = {}) {
    this.assertWritable(method);
    const url = new URL(`${HUBSPOT_API}${path}`);
    if (url.origin !== HUBSPOT_API) throw fail('bad_path', 'a HubSpot path left api.hubapi.com');
    for (const [k, v] of Object.entries(query || {})) if (v !== undefined) url.searchParams.set(k, String(v));
    for (let attempt = 0; ; attempt++) {
      if (method !== 'GET' && this.cfg.writeGapMs) {
        const wait = this.lastWrite + this.cfg.writeGapMs - Date.now();
        if (wait > 0) await this.sleep(wait);
        this.lastWrite = Date.now();
      }
      this.requests++;
      const res = await this.fetch(url.toString(), {
        method,
        headers: { Authorization: `Bearer ${this.cfg.token}`, Accept: 'application/json', ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
        body: body === undefined ? undefined : JSON.stringify(body),
        // A redirect would resend the token to another host: refuse it.
        redirect: 'error',
      });
      if (res.status >= 300 && res.status < 400) throw Object.assign(new Error(`HubSpot ${method} was redirected (${res.status})`), { status: res.status, bcCode: 'redirected' });
      // A 429 is refused before anything is done, so any call may wait and resend it. A gateway error is retried for
      // reads only: a write that failed at the gateway may have been committed.
      const retry = res.status === 429 || (method === 'GET' && [502, 503, 504].includes(res.status));
      if (retry && attempt < this.maxRetries) {
        // Retry-After, when HubSpot sends it, says how long; a daily limit asks for longer than a run should wait.
        const ra = Number(res.headers?.get?.('retry-after'));
        if (Number.isFinite(ra) && ra > 60) throw Object.assign(new Error(`HubSpot ${method} rate limited for ${ra}s`), { status: 429, bcCode: 'RATE_LIMITS' });
        await this.sleep(Number.isFinite(ra) && ra > 0 ? ra * 1000 : Math.min(30_000, 1000 * 2 ** attempt)); continue;
      }
      if (method !== 'GET') this.writes++;
      if (res.status === 204) return { status: 204, body: null };
      const text = await res.text();
      let json; try { json = text ? JSON.parse(text) : null; } catch { json = null; }
      if (!res.ok) throw Object.assign(new Error(`HubSpot ${method} ${res.status}`), { status: res.status, bcCode: category(json) || `http_${res.status}` });
      // A batch call answers 207 when some inputs failed: that is a failure for this one-record write.
      if (res.status === 207 || (Array.isArray(json?.errors) && json.errors.length)) {
        throw Object.assign(new Error(`HubSpot ${method} ${res.status}: batch input refused`), { status: 207, bcCode: category(json?.errors?.[0]) || 'batch_error' });
      }
      return { status: res.status, body: json };
    }
  }
  // Every record of an object with the named properties, following paging.next.after.
  async list(object, properties) {
    const out = [];
    let after;
    for (let page = 0; page < this.maxPages; page++) {
      const { body } = await this.request('GET', `/crm/v3/objects/${objectPath(object)}`, { query: { limit: this.cfg.pageSize, after, properties: properties.join(','), archived: 'false' } });
      // A page without a results list, or a cursor that does not move, would end in a partial list: stop instead.
      if (!Array.isArray(body?.results)) throw fail('hubspot_bad_page', `HubSpot ${object} list returned no results list`);
      out.push(...body.results);
      const next = body.paging?.next?.after;
      if (!next) return out;
      if (next === after) throw fail('hubspot_bad_page', `HubSpot ${object} list cursor did not move`);
      after = next;
    }
    throw fail('hubspot_too_many_pages', `HubSpot ${object} list did not end within ${this.maxPages} pages`);
  }
  // Whether a property exists on an object, for inspect.
  async hasProperty(object, name) {
    if (!NAME.test(name)) throw fail('bad_pack', `not a HubSpot property name: ${name}`);
    try { await this.request('GET', `/crm/v3/properties/${objectPath(object)}/${name}`); return true; } catch (e) { if (e.status === 404) return false; throw e; }
  }
  // Create or update by the unique Workday id property: one record per key however often it is sent.
  async upsert(object, idProperty, key, properties) {
    if (!NAME.test(idProperty)) throw fail('bad_pack', `not a HubSpot property name: ${idProperty}`);
    const r = await this.request('POST', `/crm/v3/objects/${objectPath(object)}/batch/upsert`, { body: { inputs: [{ idProperty, id: String(key), properties }] } });
    if (!Array.isArray(r.body?.results) || r.body.results.length !== 1) throw Object.assign(new Error('HubSpot upsert did not return one record'), { status: r.status, bcCode: 'batch_error' });
    return r;
  }
  // Update by the Workday id, not the internal id read at plan time: if someone cleared or changed the record's
  // Workday id since, the write finds no record and fails, instead of changing a record that is no longer ours.
  // The internal id is still checked, so a plan holding a bad one is refused before any call.
  async update(object, id, properties, { idProperty, key } = {}) {
    idPath(id);
    if (!NAME.test(idProperty || '') || key == null || key === '') throw fail('bad_pack', 'a HubSpot update needs the Workday id property and key');
    // A key of only dots would be resolved as a path step by the URL, so it is never put in one.
    if (/^\.+$/.test(String(key))) throw Object.assign(new Error('a Workday key of only dots cannot be addressed'), { code: 'key_not_addressable', bcCode: 'key_not_addressable' });
    return this.request('PATCH', `/crm/v3/objects/${objectPath(object)}/${encodeURIComponent(String(key))}`, { body: { properties }, query: { idProperty } });
  }
}

function packEntity(pack, id) {
  const e = pack.entities.find(x => x.id === id);
  if (!e) throw fail('not_in_connector', `the HubSpot connector has no mapping for ${id}`);
  objectPath(e.target.resource);
  for (const n of [e.target.key, ...e.staging_fields.map(f => f.dst)]) if (!NAME.test(n)) throw fail('bad_pack', `not a HubSpot property name: ${n}`);
  return { id: e.id, target: e.target, fields: e.staging_fields };
}

// The record view planEntity and applyPlan expect (list, create, update). HubSpot returns every property as a
// string, which the planner's comparison already treats the same as the staged value.
function view(hs, e, cache) {
  const t = e.target, names = [...new Set([t.key, ...e.fields.map(f => f.dst)])];
  const keyOf = cache.keyOf ||= new Map();
  const pick = p => Object.fromEntries(Object.entries(p).filter(([k]) => names.includes(k)).map(([k, v]) => [k, v == null ? '' : String(v)]));
  return {
    async list() {
      cache.rows ||= (await hs.list(t.resource, names))
        .map(r => ({ ...Object.fromEntries(names.map(n => [n, r.properties?.[n] ?? undefined])), id: r.id }))
        .filter(r => r[t.key] != null && r[t.key] !== '');
      for (const r of cache.rows) keyOf.set(r.id, String(r[t.key]));
      return cache.rows;
    },
    create: (_resource, payload) => {
      const props = pick(payload); delete props[t.key];
      return hs.upsert(t.resource, t.key, payload[t.key], props);
    },
    update: (_resource, id, _etag, payload) => hs.update(t.resource, id, pick(payload), { idProperty: t.key, key: keyOf.get(id) }),
  };
}

export function hubspot(client, pack = loadHubSpotPack()) {
  return checkAdapter({
    // Check the token can read before any source read, so an account that cannot be reached stops the run early.
    async open() { await client.request('GET', `/crm/v3/objects/companies`, { query: { limit: 1, archived: 'false' } }); },
    capabilities() {
      return { target: pack.target,
        entities: Object.fromEntries(pack.entities.map(e => [e.id, { resource: e.target.resource, key: e.target.key, fields: e.staging_fields.map(f => f.dst), from_staging: true }])),
        cannot: pack.cannot };
    },
    // Counts per object, and the properties the pack needs that the account does not have yet.
    async inspect() {
      const out = { objects: {}, setup_missing: [] };
      for (const object of [...new Set(pack.entities.map(e => e.target.resource))]) {
        try {
          for (const s of (pack.setup || []).filter(x => x.object === object)) if (!(await client.hasProperty(object, s.field))) out.setup_missing.push(`${object}.${s.field}`);
          const key = pack.entities.find(e => e.target.resource === object).target.key;
          const rows = out.setup_missing.includes(`${object}.${key}`) ? null : await client.list(object, [key]);
          out.objects[object] = rows ? { count: rows.length, linked: rows.filter(r => r.properties?.[key]).length } : { count: null };
        } catch (e) { out.objects[object] = { error: true, http_status: e.status || null, code: e.bcCode || e.code || null }; }
      }
      out.status = Object.values(out.objects).some(o => o.error) ? 'unreachable' : out.setup_missing.length ? 'setup_needed' : 'ok';
      return out;
    },
    async plan(entity, rows) {
      const e = packEntity(pack, entity.id);
      const p = await planEntity(e, rows, view(client, e, {}), { crosswalks: pack.crosswalks || {} });
      p.counts.in_target = p.counts.in_bc; delete p.counts.in_bc;
      return p;
    },
    async apply(entity, plan) {
      const e = packEntity(pack, entity.id);
      // Each update is addressed by the Workday key the plan matched, not by the internal id alone.
      const done = await applyPlan(e, plan, view(client, e, { keyOf: new Map(plan.actions.filter(a => a.id).map(a => [a.id, String(a.key)])) }));
      done.failed = done.failed.map(f => ({ key: f.key, action: f.action, status: f.status, code: f.code || null }));
      return done;
    },
    async reconcile(entity, keys) {
      const e = packEntity(pack, entity.id);
      const have = new Set((await view(client, e, {}).list()).map(r => String(r[e.target.key])));
      const missing = keys.filter(k => !have.has(k));
      return { check: 'count', entity: e.id, status: missing.length ? 'fail' : 'pass', source: keys.length, in_target: keys.length - missing.length, missing: missing.length };
    },
  });
}

// The pipeline config for a HubSpot run: only the entities the pack maps, with this pack's own people scope, checked
// against the sensitivity register like the other targets.
export function hubspotRunConfig(cfg, pack = loadHubSpotPack(), only) {
  const ids = pack.entities.map(e => e.id);
  const unknown = (only || []).filter(id => !ids.includes(id));
  if (unknown.length) throw fail('not_in_connector', `the HubSpot connector has no mapping for ${unknown.join(', ')}`);
  // Whether an entity carries people is decided by the HubSpot object the pack writes, not by the Business Central
  // config: an entity mapped to contacts is checked and held to the sign-off like workers, whatever its id.
  const people = new Set((pack.people_scope?.person_resources || []).map(r => r.toLowerCase()));
  const mark = e => { const p = pack.entities.find(x => x.id === e.id); return p && people.has(p.target.resource.toLowerCase()) ? { ...e, person_data: true } : e; };
  const v = { entities: cfg.entities.filter(e => ids.includes(e.id)).map(e => ({ ...mark(e), fields: [], staging_fields: pack.entities.find(p => p.id === e.id).staging_fields })) };
  const outside = scopeProblems(v, pack.people_scope, loadRegister(), STAGER_READS);
  if (outside.length) throw fail('people_scope_problem', `HubSpot people scope: ${outside.join('; ')}`);
  return { cfg: { ...cfg, entities: cfg.entities.map(mark), people_scope: pack.people_scope }, entities: only?.length ? only : ids };
}
