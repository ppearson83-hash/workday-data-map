// INT-037: every connector pack is valid, and the public connector list is built from them and up to date.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { validatePack, loadPacks, connectorList, stagedColumns } from '../src/packs.js';

test('the staged columns come from the stager', () => {
  const s = stagedColumns();
  assert.ok(s.employee.includes('worker_number') && s.employee.includes('business_title'));
  assert.deepEqual(s.customer.sort(), ['name', 'party_number']);
});

test('every pack in migrate/config/targets is a valid connector pack', () => {
  const packs = loadPacks();
  assert.ok(packs.length >= 2);
  for (const { file, pack } of packs) assert.deepEqual(validatePack(pack), [], file);
  const schema = JSON.parse(readFileSync(new URL('../config/targets/pack.schema.json', import.meta.url), 'utf8'));
  for (const { file, pack } of packs) for (const k of schema.required) assert.ok(k in pack, `${file} lacks ${k}`);
});

test('the validator refuses a tenant field, an unmapped key and a scope for another target', () => {
  const { pack } = loadPacks().find(p => p.pack.target === 'salesforce');
  const copy = JSON.parse(JSON.stringify(pack));
  copy.entities[0].staging_fields[0].src = 'legalName_FirstName';
  copy.entities[0].target.key = 'Nope__c';
  copy.people_scope.target = 'business_central';
  const p = validatePack(copy);
  assert.ok(p.some(m => /source legalName_FirstName is not a staged column/.test(m)), p.join('\n'));
  assert.ok(p.some(m => /the key Nope__c is one of the mapped fields/.test(m)));
  assert.ok(p.some(m => /people_scope names this target/.test(m)));
  assert.deepEqual(validatePack(null), ['a pack is a JSON object']);
});

test('migrate/connectors.json is up to date (run node migrate/tools/build_connectors.mjs) and carries no tenant data', () => {
  const built = connectorList();
  const committed = JSON.parse(readFileSync(new URL('../connectors.json', import.meta.url), 'utf8'));
  assert.deepEqual(committed, built);
  assert.deepEqual(built.connectors.map(c => c.id).slice(0, 1), ['business_central']);
  for (const c of built.connectors) assert.ok(c.entities.length && c.cannot.length, c.id);
  // Types and field names only: no URLs other than a public sign-up page, no hosts, ids or secrets.
  const text = JSON.stringify(built);
  assert.ok(!/my\.salesforce\.com|workday\.com|@|[A-Z]+_SECRET|[A-Z]+_TOKEN\b|Bearer [A-Za-z0-9]/.test(text.replace(/https:\/\/developer\.salesforce\.com\/signup/g, '')), 'tenant-looking value in the list');
});
