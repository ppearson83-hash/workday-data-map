// INT-037: the connector pack. A prebuilt connector is a target adapter (the five INT-029 calls in ./adapter.js)
// plus one pack: a JSON file in ../config/targets/ that says which objects it writes, maps each field from a staged
// blueprint column, lists what it cannot carry, how it signs in and which free test org proves it. The shape is
// ../config/targets/pack.schema.json; validatePack checks it and the rules a JSON schema cannot (every source is a
// staged column, the people scope names this target). CI runs it on every pack (test/packs.test.js).
//
// connectorList builds the public list of connectors (../connectors.json) from the packs, with Business Central
// described as the first one from its own pipeline config, so how it runs does not change. It holds types and field
// names only, never tenant data (SEC-003).
import { readFileSync, readdirSync } from 'node:fs';
import { READERS } from './stage.js';
import { loadScope, signedOff } from './peoplescope.js';

const here = p => new URL(p, import.meta.url);
const TARGETS = here('../config/targets/');

// The columns a staging run hands each entity, read off the stager's own readers with one synthetic row each, so
// the list follows the stager and is never kept by hand.
export function stagedColumns() {
  const run = {
    'core.person': [{ id: 'p', legal_name: '{}', work_email: '' }],
    'core.employment': [{ person_id: 'p', worker_type: 'employee', worker_number: '1', status: 'active' }],
    'core.currency': [{ code: 'X', name: 'X' }],
    'core.party': [{ party_number: '1', name: 'X', roles: ['customer', 'supplier'] }],
    'core.org_unit': [{ id: 'o', org_type: 'supervisory', code: 'O1', name: 'X', parent_id: null }],
  };
  const out = {};
  for (const id of ['employee', 'currency', 'organization', 'customer', 'vendor', 'vendor_ledger']) out[id] = Object.keys(READERS[id](run)[0] || {});
  return out;
}

const SLUG = /^[a-z][a-z0-9_]{1,40}$/;
const str = v => typeof v === 'string' && v.trim() !== '';
const strList = v => Array.isArray(v) && v.every(str);

// Every reason a pack is not a valid connector pack. Empty means it is one.
export function validatePack(pack, staged = stagedColumns()) {
  const p = [], at = (cond, msg) => { if (!cond) p.push(msg); };
  if (!pack || typeof pack !== 'object') return ['a pack is a JSON object'];
  at(SLUG.test(pack.target || ''), 'target is a lower-case slug');
  for (const k of ['name', 'api', 'test_org']) at(str(pack[k]), `${k} is a non-empty string`);
  at(pack.auth && str(pack.auth.kind) && strList(pack.auth.settings) && strList(pack.auth.secrets), 'auth has kind, settings and secrets');
  at(strList(pack.cannot) && pack.cannot.length > 0, 'cannot lists at least one thing the connector does not carry');
  at(Array.isArray(pack.entities) && pack.entities.length > 0, 'entities lists at least one entity');
  for (const e of pack.entities || []) {
    const id = e?.id || '?';
    at(staged[id], `entity ${id} is not a staged entity (${Object.keys(staged).join(', ')})`);
    at(str(e?.label), `entity ${id} has a label`);
    at(str(e?.target?.resource) && str(e?.target?.key), `entity ${id} names target.resource and target.key`);
    at(Array.isArray(e?.staging_fields) && e.staging_fields.length > 0, `entity ${id} maps at least one field`);
    const dst = new Set();
    for (const f of e?.staging_fields || []) {
      at(str(f?.dst) && !dst.has(f.dst), `entity ${id}: each field has a unique dst`); dst.add(f?.dst);
      // The map comes from the data map: a source is a staged blueprint column, never a tenant field.
      at(staged[id]?.includes(f?.src), `entity ${id}.${f?.dst}: source ${f?.src} is not a staged column of ${id}`);
      at(f?.ops === undefined || Array.isArray(f.ops), `entity ${id}.${f?.dst}: ops is a list`);
    }
    at(dst.has(e?.target?.key), `entity ${id}: the key ${e?.target?.key} is one of the mapped fields`);
  }
  const ps = pack.people_scope;
  at(ps && ps.target === pack.target, 'people_scope names this target, so no other target\'s sign-off carries over');
  for (const e of pack.entities || []) if (e?.id === 'employee') at(ps?.entities?.employee, 'a pack that moves workers lists them in its people scope');
  return p;
}

export const packFiles = () => readdirSync(TARGETS).filter(f => f.endsWith('.json') && f !== 'pack.schema.json').sort();
export const loadPacks = () => packFiles().map(f => ({ file: `migrate/config/targets/${f}`, pack: JSON.parse(readFileSync(new URL(f, TARGETS), 'utf8')) }));

const fieldsOf = e => e.staging_fields.map(f => ({ field: f.dst, from: f.src }));

// The public list: Business Central first, from its pipeline config, then every pack in file order.
export function connectorList(packs = loadPacks(), pipeline = JSON.parse(readFileSync(here('../config/pipeline.json'), 'utf8'))) {
  const bc = {
    id: 'business_central', name: 'Dynamics 365 Business Central', kind: 'migration target', status: 'live',
    api: 'Business Central API v2.0, plus RapidStart packages for setup', auth: 'oauth2_client_credentials',
    test_org: 'Business Central sandbox environment', code: 'migrate/src/adapter.js',
    entities: pipeline.entities.filter(e => e.staging_fields).map(e => ({ id: e.id, writes: e.target.resource, key: e.target.key, fields: fieldsOf(e) })),
    cannot: ['Line memos on ledger history', 'Invoice totals and payments on open items', 'Approval workflows: mapped to a build list for a person, not created'],
    people_scope_signed: signedOff(loadScope()),
  };
  const list = [bc];
  for (const { file, pack } of packs) {
    list.push({
      id: pack.target, name: pack.name, kind: 'prebuilt connector', status: pack.status || 'built',
      api: pack.api, auth: pack.auth.kind, test_org: pack.test_org, code: file,
      entities: pack.entities.map(e => ({ id: e.id, label: e.label, writes: e.target.resource, key: e.target.key, fields: fieldsOf(e) })),
      setup: (pack.setup || []).map(s => ({ object: s.object, field: s.field, why: s.why })),
      cannot: pack.cannot, people_scope_signed: !!pack.people_scope?.sign_off,
    });
  }
  return { _about: 'Built by node migrate/tools/build_connectors.mjs from migrate/config/targets/*.json and migrate/config/pipeline.json (INT-037). Types and field names only, no tenant data.', connectors: list };
}
