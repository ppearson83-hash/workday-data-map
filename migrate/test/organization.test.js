// INT-045: supervisory organisations through staging (core.org_unit), for connectors that hold departments.
// Synthetic rows only (SEC-003). The database test runs only where Postgres is reachable through PG* variables.
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { STAGERS, READERS, STAGED_TABLES, stableId, stageSql } from '../src/stage.js';

const tree = [
  { code: 'ORG-3', name: 'Payroll', parent_code: 'ORG-2' },
  { code: 'ORG-1', name: 'Northwind Group', parent_code: '' },
  { code: 'ORG-2', name: "Finance & People's Ops", parent_code: 'ORG-1' },
  { code: 'ORG-4', name: 'Sales', parent_code: 'ORG-1' },
];

test('organisations stage parents first into core.org_unit, keyed like the HR and cutover loaders', () => {
  const s = STAGERS.organization(tree);
  assert.deepEqual(s.rejects, {});
  assert.deepEqual(s.tables.org_unit.map(o => o.code), ['ORG-1', 'ORG-2', 'ORG-4', 'ORG-3'], 'every parent comes before its children');
  const pay = s.tables.org_unit.find(o => o.code === 'ORG-3');
  assert.deepEqual([pay.id, pay.parent_id, pay.org_type], [stableId('org_unit', 'ORG-3'), stableId('org_unit', 'ORG-2'), 'supervisory']);
  assert.equal(s.tables.org_unit[0].parent_id, null);
  // One 'organization' namespace, as core 0047 and the cutover loader (0062) look org units up.
  assert.deepEqual(s.tables.external_ref[0], { system: 'workday', object: 'organization', external_id: 'ORG-1', internal_id: stableId('org_unit', 'ORG-1') });
  // No person data: no manager, no members.
  assert.ok(s.tables.org_unit.every(o => !('manager_position_id' in o)));
  assert.deepEqual(STAGERS.organization(structuredClone(tree)), s, 'the same rows stage to the same bytes');
  assert.match(stageSql(s.tables), /insert into "org_unit" .*'Finance & People''s Ops'/);
  assert.deepEqual(STAGED_TABLES.organization, ['core.org_unit', 'core.external_ref']);
  // Read back parents first whatever order the run returns rows in, with the parent's code.
  assert.deepEqual(READERS.organization({ 'core.org_unit': [...s.tables.org_unit].reverse() }), [
    { org_code: 'ORG-1', name: 'Northwind Group', parent_code: '' }, { org_code: 'ORG-2', name: "Finance & People's Ops", parent_code: 'ORG-1' },
    { org_code: 'ORG-4', name: 'Sales', parent_code: 'ORG-1' }, { org_code: 'ORG-3', name: 'Payroll', parent_code: 'ORG-2' }]);
  // Other org types in the same table are not read as supervisory organisations.
  assert.equal(READERS.organization({ 'core.org_unit': [...s.tables.org_unit, { id: 'x', org_type: 'location', code: 'L1', name: 'HQ', parent_id: null }] }).length, 4);
});

test('a bad org tree is refused by code, never by value: missing parents, loops, duplicates and blanks', () => {
  const bad = [
    ...tree,
    { code: 'ORG-1', name: 'Northwind Group', parent_code: '' },            // the same row twice is one org
    { code: 'ORG-4', name: 'Sales renamed', parent_code: 'ORG-1' },          // two names for one code
    { code: 'ORG-9', name: 'Orphan', parent_code: 'ORG-404' },               // parent not in the rows
    { code: 'ORG-10', name: 'Under orphan', parent_code: 'ORG-9' },          // its subtree goes with it
    { code: 'L-A', name: 'Loop A', parent_code: 'L-B' }, { code: 'L-B', name: 'Loop B', parent_code: 'L-A' },
    { code: 'SELF', name: 'Self', parent_code: 'SELF' },
    { code: '', name: 'No code' }, { code: 'ORG-11', name: '  ' },
  ];
  const s = STAGERS.organization(bad);
  assert.deepEqual(s.rejects, { duplicate_org_code: 1, org_parent_not_in_rows: 2, org_parent_loop: 2, org_is_its_own_parent: 1, no_org_code: 1, no_org_name: 1 });
  assert.deepEqual(s.tables.org_unit.map(o => o.code), ['ORG-1', 'ORG-2', 'ORG-4', 'ORG-3']);
  assert.ok(!JSON.stringify(s.rejects).includes('ORG'), 'rejects carry codes only');
});

const pg = () => { try { execFileSync('psql', ['-X', '-q', '-d', 'postgres', '-c', 'select 1'], { stdio: 'ignore' }); return !!process.env.PGHOST; } catch { return false; } };

test('organisations build into a real staging run that passes the INT-029 contract and reads back the same', { skip: !pg() && 'no Postgres on PGHOST' }, async () => {
  const { buildRun } = await import('../src/run.js');
  const keep = mkdtempSync(`${tmpdir()}/mg-org-`);
  try {
    const s = STAGERS.organization(tree);
    const run = buildRun(s, { runId: 'org-test', source: 'synthetic:organization', tables: STAGED_TABLES.organization, keep: `${keep}/run` });
    assert.deepEqual(READERS.organization(run.tables), READERS.organization({ 'core.org_unit': s.tables.org_unit }));
    assert.equal(run.manifest['core.org_unit'].rows, 4);
    execFileSync('python3', ['-m', 'staging.validate', `${keep}/run`], { cwd: new URL('../..', import.meta.url), stdio: 'pipe' });
  } finally { rmSync(keep, { recursive: true, force: true }); }
});
