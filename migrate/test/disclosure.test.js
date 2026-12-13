// INT-025 with INT-014: the disclosure record and staff sheet for Business Central list exactly the people scope's
// allow-listed fields, and are current (the engine renders the same pages: engine/tests/test_migrate_disclosure.py).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadConfig } from '../src/run.js';
import { loadRegister, scopeHash } from '../src/peoplescope.js';
import { record, staffMd } from '../src/disclosure.js';
import { disclosureFiles } from '../tools/people_scope.mjs';

const scope = loadConfig().people_scope, register = loadRegister();

test('the disclosure record lists exactly the allow-listed fields, with their register class', () => {
  const rec = record(scope, register);
  const allowed = Object.entries(scope.entities).flatMap(([e, a]) => Object.keys(a.fields).map(f => `${e}.${f}`));
  assert.deepEqual(rec.personal_fields.map(f => `${f.record}.${f.field_id}`), allowed);
  for (const f of rec.personal_fields) assert.ok(scope.allowed_classes.includes(f.class), `${f.field_id} class ${f.class}`);
  assert.equal(rec.map_version, scopeHash(scope));
  assert.equal(rec.blank_fields.length, scope.not_moved.length);
});

test('a field added to the scope without a plain label stops the build', () => {
  const wider = structuredClone(scope); wider.entities.employee.fields.extra = 'core.person.legal_name';
  assert.throws(() => record(wider, register), e => e.code === 'disclosure_problem' && /employee\.extra/.test(e.message));
});

test('an unclassified column shows as unclassified in the record, never left out', () => {
  const odd = structuredClone(scope); odd.entities.employee.fields.extra = 'core.made_up.thing'; odd.disclosure.labels.extra = 'Something';
  const f = record(odd, register).personal_fields.find(x => x.field_id === 'extra');
  assert.equal(f.class, null);
  assert.match(staffMd(record(odd, register)), /\*\*Unclassified:\*\* Something/);
});

test('the committed disclosure files are current', () => {
  for (const [name, text] of Object.entries(disclosureFiles()))
    assert.equal(readFileSync(new URL(`../${name}`, import.meta.url), 'utf8'), text, `migrate/${name} is stale: run node migrate/tools/people_scope.mjs`);
});
